import { runDurableObjectAlarm, runInDurableObject } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Room } from "../src/room";
import { checkSignature } from "../src/report";
import { checkToken } from "../src/token";
import {
  Client,
  OWNER_ID,
  SECRET,
  admin,
  create,
  guestOf,
  login,
  now,
  ownerOf,
  recordFetches,
  reportsOf,
  setClock,
  stubOf,
  token,
  type Recorded,
} from "./helpers";

let recorded: Recorded[];

beforeEach(() => {
  recorded = recordFetches();
});

afterEach(() => {
  vi.restoreAllMocks();
});

async function knock(room: string, name: string, password?: string): Promise<{ visitor: Client; ticket: string }> {
  const visitor = await Client.join(room, { name, password });
  const waiting = await visitor.next("waiting");
  return { visitor, ticket: waiting.ticket };
}

async function alarmAt(room: string, at: number, silent?: string[]): Promise<void> {
  await setClock(room, () => at, silent);
  await runDurableObjectAlarm(stubOf(room));
}

describe("entering a room", () => {
  it("holds a visitor of the public link until the owner approves from the page", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { visitor, ticket } = await knock(room, "Bia");
    expect(await owner.next("knock")).toMatchObject({ ticket, name: "Bia" });

    owner.send({ t: "admit", ticket, allow: true });
    const welcome = await visitor.next("welcome");
    expect(welcome).toMatchObject({ role: "guest", sharing: false });
    expect(welcome.roster.map((person: { name: string }) => person.name)).toEqual(["Ana", "Bia"]);
    expect(await owner.next("peer-joined")).toEqual({ t: "peer-joined", peer: welcome.you });
    expect((await visitor.next("ice")).servers).toEqual([{ urls: "stun:stun.cloudflare.com:3478" }]);
  });

  it("tells the admin API who waits", async () => {
    const room = await create();
    const { ticket } = await knock(room, "Caio");
    expect(((await (await admin({ op: "get", room })).json()) as { waiting: unknown }).waiting).toEqual([{ ticket, name: "Caio" }]);
  });

  it("tells a denied visitor and closes the socket", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { visitor, ticket } = await knock(room, "Duda");
    owner.send({ t: "admit", ticket, allow: false });
    await visitor.next("denied");
    expect(await visitor.closed).toBe(4006);
  });

  it("tells a visitor nobody answered after the knock window", async () => {
    const room = await create();
    const { visitor } = await knock(room, "Enzo");
    await alarmAt(room, Date.now() + 601_000);
    await visitor.next("unanswered");
    expect(await visitor.closed).toBe(4010);
  });

  it("asks for the password, refuses a wrong one and slows the sixth wrong try in a minute", async () => {
    const room = await create({ password: "pipoca" });
    for (let attempt = 0; attempt < 5; attempt++) {
      const wrong = await Client.join(room, { name: "Fê", password: "milho" });
      expect(await wrong.next("refused")).toMatchObject({ reason: "wrong_password" });
    }
    const sixth = await Client.join(room, { name: "Fê", password: "milho" });
    expect(await sixth.next("refused")).toMatchObject({ reason: "slow_down", retry_in: 60 });
    const meanwhile = await Client.join(room, { name: "Fê", password: "pipoca" });
    expect((await meanwhile.next("refused")).reason).toBe("slow_down");

    await setClock(room, () => Date.now() + 61_000);
    const right = await Client.join(room, { name: "Fê", password: "pipoca" });
    await right.next("waiting");
  });

  it("takes no more wrong guesses in a minute when they all arrive at once", async () => {
    const room = await create({ password: "pipoca" });
    const guessers = await Promise.all(Array.from({ length: 20 }, () => Client.open(room)));
    for (const guesser of guessers) guesser.send({ t: "join", name: "Fê", password: "milho" });
    const answers = await Promise.all(guessers.map((guesser) => guesser.next("refused")));
    expect(answers.filter((answer) => answer.reason === "wrong_password")).toHaveLength(5);
    expect(answers.filter((answer) => answer.reason === "slow_down")).toHaveLength(15);
  });

  it("drops the characters that hide a name or turn the text around it, and keeps an emoji made of several", async () => {
    const room = await create();
    const { visitor } = await knock(room, "\u202EaiB\u202C\u2066\u200B 👩‍💻");
    const waiting = ((await (await admin({ op: "get", room })).json()) as { waiting: Array<{ name: string }> }).waiting;
    expect(waiting.map((person) => person.name)).toEqual(["aiB 👩‍💻"]);
    visitor.ws.close(1000);

    const hidden = await Client.join(room, { name: "\u200B\u2060\u200E" });
    expect((await hidden.next("refused")).reason).toBe("bad_name");
  });

  it("asks for a name of 1 to 32 characters", async () => {
    const room = await create();
    expect((await (await Client.join(room, { name: "   " })).next("refused")).reason).toBe("bad_name");
    expect((await (await Client.join(room, { name: "x".repeat(33) })).next("refused")).reason).toBe("bad_name");
  });

  it("lets a personal link skip the password and the approval", async () => {
    const room = await create({ password: "pipoca" });
    const guest = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia", { av: "b".repeat(32) }) });
    const welcome = await guest.next("welcome");
    expect(welcome.roster).toEqual([
      expect.objectContaining({ name: "Bia", role: "guest", avatar: expect.stringContaining("/avatars/1500000000000000005/") }),
    ]);
  });

  it("lets a Discord sign-in knock with its Discord name and picture, which the owner sees and the room keeps once approved", async () => {
    const room = await create({ password: "pipoca" });
    const owner = await ownerOf(room);
    const picture = `https://cdn.discordapp.com/avatars/1500000000000000005/${"b".repeat(32)}.png?size=64`;
    const visitor = await Client.join(room, { discord: await login(room, "1500000000000000005", "Bia Souza", { av: "b".repeat(32) }), password: "pipoca" });
    const { ticket } = await visitor.next("waiting");
    expect(await owner.next("knock")).toMatchObject({ ticket, name: "Bia Souza", avatar: picture });

    owner.send({ t: "admit", ticket, allow: true });
    const welcome = await visitor.next("welcome");
    expect(welcome.roster).toContainEqual(expect.objectContaining({ name: "Bia Souza", role: "guest", avatar: picture }));
    visitor.send({ t: "chat", text: "oi" });
    await vi.waitFor(() =>
      expect(owner.messages).toContainEqual(expect.objectContaining({ t: "feed", item: expect.objectContaining({ kind: "chat", name: "Bia Souza", avatar: picture }) })),
    );
  });

  it("keeps the letter for a typed name and for a Discord account without a picture", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    await Client.join(room, { name: "Theo" });
    expect(await owner.next("knock")).toMatchObject({ name: "Theo", avatar: null });
    await Client.join(room, { discord: await login(room, "1600000000000000006", "davi") });
    expect(await owner.next("knock")).toMatchObject({ name: "davi", avatar: null });
  });

  it("asks a Discord sign-in for the password like a typed name, and refuses it in invite mode", async () => {
    const locked = await create({ password: "pipoca" });
    const wrong = await Client.join(locked, { discord: await login(locked, "1500000000000000005", "Bia"), password: "milho" });
    expect((await wrong.next("refused")).reason).toBe("wrong_password");
    const invite = await create({ access: "invite" });
    const refused = await Client.join(invite, { discord: await login(invite, "1500000000000000005", "Bia") });
    expect((await refused.next("refused")).reason).toBe("invite_only");
  });

  it("lets the owner's own Discord sign-in in as the owner, with no knock and no password, whoever the room lets in", async () => {
    for (const settings of [{ password: "pipoca" }, { access: "invite" }]) {
      const room = await create(settings);
      const owner = await Client.join(room, { discord: await login(room, OWNER_ID, "Ana Souza", { av: "a".repeat(32) }) });
      const welcome = await owner.next("welcome");
      expect(welcome.role).toBe("owner");
      expect(welcome.roster).toEqual([
        expect.objectContaining({ name: "Ana", role: "owner", avatar: expect.stringContaining(`/avatars/${OWNER_ID}/${"a".repeat(32)}`) }),
      ]);
    }
  });

  it("lets nobody in as the owner on the session's owner mark alone: someone else's account still knocks", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const visitor = await Client.join(room, { discord: await login(room, "1500000000000000005", "Bia", { owner: true }) });
    await visitor.next("waiting");
    expect(await owner.next("knock")).toMatchObject({ name: "Bia" });
  });

  it("gives the owner who signed in with Discord a link of their own, as the bot signs it, to come back with once the sign-in expired", async () => {
    const ends = now() + 6 * 3600;
    const room = await create({ expires_at: ends });
    const start = Date.now();
    await setClock(room, () => start);
    const session = await login(room, OWNER_ID, "Ana Souza", { av: "a".repeat(32), owner: true });
    const { token: link } = await (await Client.join(room, { discord: session })).next("welcome");
    const checked = await checkToken(SECRET, link, room, now());
    const iat = Math.floor(start / 1000);
    expect(checked).toEqual({ ok: true, claims: { v: 1, room, role: "owner", sub: OWNER_ID, name: "Ana", av: "a".repeat(32), iat, exp: ends + 3600 } });
    expect(checked.ok && Object.keys(checked.claims)).toEqual(["v", "room", "role", "sub", "name", "av", "iat", "exp"]);

    await setClock(room, () => start + 16 * 60_000);
    const back = await (await Client.join(room, { token: link, discord: session, quiet: true })).next("welcome");
    expect(back).toMatchObject({ role: "owner", roster: [{ name: "Ana", avatar: expect.stringContaining(`/avatars/${OWNER_ID}/`) }] });
    expect(back).not.toHaveProperty("token");

    const endless = await create({ plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null });
    await setClock(endless, () => start);
    const welcome = await (await Client.join(endless, { discord: await login(endless, OWNER_ID, "Ana") })).next("welcome");
    expect(await checkToken(SECRET, welcome.token, endless, iat)).toMatchObject({ ok: true, claims: { exp: iat + 7 * 86_400 } });
  });

  it("shows the owner's link to nobody but the owner", async () => {
    const room = await create();
    const bia = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    const caio = await Client.join(room, { discord: await login(room, "1600000000000000006", "Caio", { owner: true }) });
    const { ticket } = await caio.next("waiting");
    const owner = await Client.join(room, { discord: await login(room, OWNER_ID, "Ana") });
    const { token: link } = await owner.next("welcome");
    owner.send({ t: "admit", ticket, allow: true });
    owner.send({ t: "chat", text: "oi" });
    await vi.waitFor(() => expect(caio.messages.some(({ t, item }) => t === "feed" && item.text === "oi")).toBe(true));
    await alarmAt(room, Date.now() + 16_000);
    const told = JSON.stringify([bia.messages, caio.messages, await (await admin({ op: "get", room })).json(), recorded]);
    expect(link).toEqual(expect.any(String));
    expect(told).not.toContain(link);
    for (const guest of [bia, caio]) expect(guest.messages.find(({ t }) => t === "welcome")).not.toHaveProperty("token");
  });

  it("refuses a Discord sign-in that expired, is for another room or was forged, and never takes it as a personal link", async () => {
    const room = await create();
    const sessions = [
      await login(room, "1500000000000000005", "Bia", { exp: now() - 1 }),
      await login("zzzzzzzzzzzz", "1500000000000000005", "Bia"),
      (await login(room, "1500000000000000005", "Bia")).slice(0, -2) + "AA",
      await token(room, "guest", "1500000000000000005", "Bia"),
    ];
    for (const discord of sessions) {
      const visitor = await Client.join(room, { discord });
      expect((await visitor.next("refused")).reason).toBe("bad_login");
    }
    const asLink = await Client.join(room, { token: await login(room, "1500000000000000005", "Bia") });
    expect((await asLink.next("refused")).reason).toBe("bad_link");
  });

  it("refuses the public link in invite mode and takes a personal one", async () => {
    const room = await create({ access: "invite" });
    const visitor = await Client.join(room, { name: "Gil" });
    expect((await visitor.next("refused")).reason).toBe("invite_only");
    expect(await visitor.closed).toBe(4011);
    await guestOf(room, "1500000000000000005", "Bia");
  });

  it("refuses a token of another room, an owner token of someone else and a forged one", async () => {
    const room = await create();
    const other = await Client.join(room, { token: await token("zzzzzzzzzzzz", "guest", "1", "X") });
    expect((await other.next("refused")).reason).toBe("bad_link");
    const fakeOwner = await Client.join(room, { token: await token(room, "owner", "1999999999999999999", "Eve") });
    expect((await fakeOwner.next("refused")).reason).toBe("bad_link");
    const forged = await Client.join(room, { token: (await token(room, "guest", "1", "X")).slice(0, -2) + "AA" });
    expect((await forged.next("refused")).reason).toBe("bad_link");
  });

  it("keeps the seats, never counting the owner", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    await guestOf(room, "1500000000000000005", "Bia");
    const second = await Client.join(room, { token: await token(room, "guest", "1600000000000000006", "Caio") });
    expect((await second.next("refused")).reason).toBe("full");
    const visitor = await Client.join(room, { name: "Duda" });
    expect((await visitor.next("refused")).reason).toBe("full");
    expect(owner.has("replaced")).toBe(false);
  });

  it("tells the owner the room is full when approving past the seats", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    const { ticket } = await knock(room, "Lia");
    await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "admit", ticket, allow: true });
    expect(await owner.next("full")).toEqual({ t: "full", ticket });
  });

  it("refuses everyone once the room is over, telling whoever comes back why it ended", async () => {
    const room = await create({ expires_at: now() + 60 });
    await alarmAt(room, Date.now() + 61_000);
    const visitor = await Client.join(room, { name: "Rafa" });
    expect(await visitor.next("over")).toEqual({ t: "over", reason: "expired" });
    const bia = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    expect(await bia.next("over")).toEqual({ t: "over", reason: "expired" });
    expect(await bia.closed).toBe(4000);
  });

  it("closes a socket that never joins", async () => {
    const room = await create();
    const silent = await Client.open(room);
    silent.send({ t: "chat", text: "oi" });
    expect(await silent.closed).toBe(4008);
  });

  it("answers a ping without counting it as a message", async () => {
    const room = await create();
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    for (let ping = 0; ping < 60; ping++) bia.ws.send('{"t":"ping"}');
    await bia.next("pong");
    bia.send({ t: "chat", text: "still here" });
    expect((await bia.next("feed")).item.text).toBe("still here");
  });

  it("tells a socket of a room that does not exist that it is gone", async () => {
    const ghost = await Client.open("abcdefghijkl");
    await ghost.next("gone");
    expect(await ghost.closed).toBe(4004);
  });
});

describe("inside a room", () => {
  it("broadcasts the roster as people come and go, with the event log", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    expect((await owner.next("feed")).item).toMatchObject({ kind: "joined", name: "Bia" });
    bia.ws.close(1000);
    expect(await owner.next("peer-left")).toMatchObject({ t: "peer-left" });
    await vi.waitFor(async () => {
      const roster = owner.messages.filter((message) => message.t === "roster").at(-1);
      expect(roster?.people.map((person: { name: string }) => person.name)).toEqual(["Ana"]);
    });
    expect(owner.messages.some((message) => message.t === "feed" && message.item.kind === "left" && message.item.name === "Bia")).toBe(true);
  });

  it("carries the chat to everyone and gives a late joiner the recent feed", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    bia.send({ t: "chat", text: "  oi, gente  " });
    await vi.waitFor(() => expect(owner.messages.some((message) => message.t === "feed" && message.item.text === "oi, gente")).toBe(true));
    await vi.waitFor(() => expect(bia.messages.some((message) => message.t === "feed" && message.item.kind === "chat")).toBe(true));
    bia.send({ t: "chat", text: "x".repeat(501) });

    const caio = await Client.join(room, { token: await token(room, "guest", "1600000000000000006", "Caio") });
    const welcome = await caio.next("welcome");
    expect(welcome.feed.map((item: { kind: string; name: string }) => `${item.kind} ${item.name}`)).toEqual([
      "joined Ana",
      "joined Bia",
      "chat Bia",
      "joined Caio",
    ]);
  });

  it("relays signals only between the owner and a guest", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    const biaPeer = (await bia.next("welcome")).you;
    const caio = await Client.join(room, { token: await token(room, "guest", "1600000000000000006", "Caio") });
    const caioPeer = (await caio.next("welcome")).you;
    const ownerPeer = owner.messages.find((message) => message.t === "roster")!.people[0].peer;

    owner.send({ t: "signal", to: biaPeer, data: { sdp: "offer" } });
    expect(await bia.next("signal")).toEqual({ t: "signal", from: ownerPeer, data: { sdp: "offer" } });
    bia.send({ t: "signal", to: ownerPeer, data: { sdp: "answer" } });
    expect(await owner.next("signal")).toEqual({ t: "signal", from: biaPeer, data: { sdp: "answer" } });
    bia.send({ t: "signal", to: caioPeer, data: { sdp: "sneaky" } });
    await caio.settle();
    expect(caio.has("signal")).toBe(false);
  });

  it("carries the offer and every candidate the owner sends to each viewer at once, and cuts off only a viewer who floods the room", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const viewers = await Promise.all(["Bia", "Caio", "Lia", "Rafa"].map(async (name, index) => {
      const viewer = await Client.join(room, { token: await token(room, "guest", `150000000000000000${index}`, name) });
      return { viewer, peer: (await viewer.next("welcome")).you as string };
    }));
    for (const { peer } of viewers) for (let part = 0; part < 30; part++) owner.send({ t: "signal", to: peer, data: { candidate: part } });
    for (const { viewer } of viewers) {
      await vi.waitFor(() => expect(viewer.messages.filter((message) => message.t === "signal")).toHaveLength(30));
    }

    const flood = viewers[0]!.viewer;
    for (let line = 0; line < 60; line++) flood.send({ t: "chat", text: `${line}` });
    expect(await flood.closed).toBe(1008);
    owner.send({ t: "chat", text: "still here" });
    await vi.waitFor(() => expect(owner.messages.some((message) => message.item?.text === "still here")).toBe(true));
  });

  it("stores nothing for a signal, and only what a message or a minute of sharing changed", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const guest = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    const peer = (await guest.next("welcome")).you;
    owner.send({ t: "sharing", on: true });
    await guest.next("sharing");
    await owner.settle();
    const written = await runInDurableObject(stubOf(room), (_instance: Room, state) => {
      const keys: string[] = [];
      const put = state.storage.put.bind(state.storage) as (entries: Record<string, unknown>) => Promise<void>;
      state.storage.put = ((entries: Record<string, unknown>) => {
        keys.push(...Object.keys(entries));
        return put(entries);
      }) as typeof state.storage.put;
      return keys;
    });

    for (let count = 0; count < 20; count += 1) owner.send({ t: "signal", to: peer, data: { candidate: { candidate: `candidate:${count}` } } });
    for (let count = 0; count < 20; count += 1) await guest.next("signal");
    await owner.settle();
    expect(written.splice(0)).toEqual([]);

    guest.send({ t: "chat", text: "oi" });
    await owner.settle();
    expect(written.splice(0)).toEqual(["meta", "feed"]);

    await alarmAt(room, Date.now() + 61_000);
    expect(new Set(written.splice(0))).toEqual(new Set(["meta"]));
  });

  it("lets only the owner admit, remove, change settings, share or end", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    const { visitor, ticket } = await knock(room, "Lia");
    const ownerPeer = owner.messages.find((message) => message.t === "roster")!.people[0].peer;
    bia.send({ t: "admit", ticket, allow: true });
    bia.send({ t: "remove", peer: ownerPeer });
    bia.send({ t: "settings", subject: "Hack" });
    bia.send({ t: "sharing", on: true });
    bia.send({ t: "end" });
    await bia.settle();
    expect(visitor.has("welcome")).toBe(false);
    expect(owner.has("removed") || owner.has("over") || owner.has("settings")).toBe(false);
    expect((await (await admin({ op: "get", room })).json())).toMatchObject({ subject: null, sharing: false });
  });

  it("lets the owner remove a guest", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    const biaPeer = (await owner.next("peer-joined")).peer;
    owner.send({ t: "remove", peer: biaPeer });
    await bia.next("removed");
    expect(await bia.closed).toBe(4007);
    await vi.waitFor(() =>
      expect(owner.messages.some((message) => message.t === "feed" && message.item.kind === "removed" && message.item.name === "Bia")).toBe(true),
    );
  });

  it("replaces the owner's first socket with the second", async () => {
    const room = await create();
    const first = await ownerOf(room);
    const second = await ownerOf(room);
    await first.next("replaced");
    expect(await first.closed).toBe(4005);
    expect(second.has("replaced")).toBe(false);
  });

  it("stops saying the screen is shared when the owner comes in again from a tab that shares nothing", async () => {
    const room = await create();
    const first = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    first.send({ t: "sharing", on: true });
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: true });

    const second = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana") });
    expect((await second.next("welcome")).sharing).toBe(false);
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: false });
    expect(await (await admin({ op: "get", room })).json()).toMatchObject({ sharing: false });
  });

  it("tells the guests when the owner shares, pauses and leaves", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "sharing", on: true });
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: true });
    owner.ws.close(1000);
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: false });
  });

  it("applies the owner's settings and shows them to everyone", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "settings", subject: "Noite de jogo", seats: 5, password: "osso" });
    await owner.next("saved");
    expect((await bia.next("settings")).room).toMatchObject({ subject: "Noite de jogo", seats: 5, password: true });
    owner.send({ t: "settings", seats: null });
    expect(await owner.next("settings-error")).toEqual({ t: "settings-error", code: "premium" });
    owner.send({ t: "settings", access: "open" });
    expect((await owner.next("settings-error")).code).toBe("bad_value");
  });

  it("shows the owner the new settings before saying they were saved", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    owner.send({ t: "settings", subject: "Filme" });
    await owner.next("saved");
    expect(owner.has("settings")).toBe(true);
  });

  it("starts a free room at 1080p and 60 fps, lets it pick Movimento and Nitidez and keeps 1440p at 30 fps for Premium", async () => {
    const free = await create();
    const owner = await Client.join(free, { token: await token(free, "owner", OWNER_ID, "Ana") });
    expect((await owner.next("welcome")).room.quality).toBe("1080p60");
    for (const quality of ["720p60", "1080p30"] as const) {
      owner.send({ t: "settings", quality });
      await owner.next("saved");
    }
    owner.send({ t: "settings", quality: "1440p30" });
    expect(await owner.next("settings-error")).toEqual({ t: "settings-error", code: "premium" });
    owner.send({ t: "settings", quality: "720p" });
    expect((await owner.next("settings-error")).code).toBe("bad_value");

    const premium = await create({ plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null });
    const premiumOwner = await ownerOf(premium);
    const bia = await guestOf(premium, "1500000000000000005", "Bia");
    premiumOwner.send({ t: "settings", quality: "1440p30" });
    await premiumOwner.next("saved");
    expect((await bia.next("settings")).room.quality).toBe("1440p30");
  });

  it("refuses the waiting visitors when the owner switches to invite only", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { visitor } = await knock(room, "Lia");
    owner.send({ t: "settings", access: "invite" });
    expect((await visitor.next("refused")).reason).toBe("invite_only");
  });
});

describe("the end of a room", () => {
  it("ends at its expiry, even with people inside", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    await alarmAt(room, (now() + 6 * 3600 + 1) * 1000);
    expect(await bia.next("over")).toEqual({ t: "over", reason: "expired" });
    expect(await owner.next("over")).toEqual({ t: "over", reason: "expired" });
    expect(await bia.closed).toBe(4000);
  });

  it("moves its end when the expiry is extended", async () => {
    const room = await create({ expires_at: now() + 3600 });
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    expect((await admin({ op: "update", room, expires_at: now() + 7200 })).status).toBe(200);
    await alarmAt(room, (now() + 3601) * 1000);
    await bia.settle();
    expect(bia.has("over")).toBe(false);
    expect((await admin({ op: "get", room })).status).toBe(200);
  });

  it("ends when the owner ends it, or with the reason the bot gives", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    owner.send({ t: "end" });
    expect((await owner.next("over")).reason).toBe("owner");

    const replaced = await create();
    const guest = await guestOf(replaced, "1500000000000000005", "Bia");
    await admin({ op: "end", room: replaced, reason: "replaced" });
    expect((await guest.next("over")).reason).toBe("replaced");
  });

  it("warns its owner after 15 minutes with nobody sharing and ends as idle 5 minutes later, telling the bot when", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    await alarmAt(room, start + 15 * 60_000);
    const warned = Math.floor((start + 15 * 60_000) / 1000);
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: warned + 300 });
    expect(bia.has("idle")).toBe(false);

    await alarmAt(room, (warned + 300) * 1000);
    expect(await owner.next("over")).toEqual({ t: "over", reason: "idle" });
    expect(await bia.next("over")).toEqual({ t: "over", reason: "idle" });
    expect(reportsOf(recorded, room, "room.ended").map((report) => report.body)).toEqual([expect.objectContaining({ reason: "idle", at: warned + 300 })]);
  });

  it("counts the 15 minutes again when its owner keeps it open or shares, and never while sharing", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await alarmAt(room, start + 15 * 60_000);
    await owner.next("idle");
    await setClock(room, () => start + 16 * 60_000);
    owner.send({ t: "keep" });
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: null });

    await alarmAt(room, start + 21 * 60_000);
    await owner.settle();
    expect(owner.has("over")).toBe(false);
    await alarmAt(room, start + 31 * 60_000);
    expect((await owner.next("idle")).closes_at).toBe(Math.floor((start + 31 * 60_000) / 1000) + 300);
    owner.send({ t: "sharing", on: true });
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: null });
    await alarmAt(room, start + 3 * 3600_000);
    await owner.settle();
    expect(owner.has("over")).toBe(false);
  });

  it("tells an owner who comes back during the warning when the room closes", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    await guestOf(room, "1500000000000000005", "Bia");
    await alarmAt(room, start + 15 * 60_000);
    const owner = await ownerOf(room);
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: Math.floor((start + 15 * 60_000) / 1000) + 300 });
  });

  it("refuses the test idle warning unless the service runs with its test tools, and with them gives the owner the real warning, kept open or ended as usual", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "test-idle" });
    await owner.settle();
    expect(owner.has("idle")).toBe(false);

    await runInDurableObject(stubOf(room), (instance: Room) => {
      const target = instance as unknown as { env: Record<string, string> };
      target.env = { ...target.env, TEST_TOOLS: "1" };
    });
    bia.send({ t: "test-idle" });
    owner.send({ t: "sharing", on: true });
    owner.send({ t: "test-idle" });
    owner.send({ t: "sharing", on: false });
    await owner.settle();
    expect(owner.has("idle")).toBe(false);
    owner.send({ t: "test-idle" });
    const warned = Math.floor(start / 1000);
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: warned + 300 });
    expect(bia.has("idle")).toBe(false);
    owner.send({ t: "keep" });
    expect(await owner.next("idle")).toEqual({ t: "idle", closes_at: null });

    owner.send({ t: "test-idle" });
    await owner.next("idle");
    await alarmAt(room, (warned + 300) * 1000);
    expect(await owner.next("over")).toEqual({ t: "over", reason: "idle" });
    expect(await bia.next("over")).toEqual({ t: "over", reason: "idle" });
  });

  it("ends as idle, with no warning, 10 minutes after the last person left or when nobody ever came in", async () => {
    const left = await create();
    const start = Date.now();
    await setClock(left, () => start);
    const owner = await ownerOf(left);
    await setClock(left, () => start + 2 * 60_000);
    owner.ws.close(1000);
    await vi.waitFor(async () => expect(((await (await admin({ op: "get", room: left })).json()) as { people: number }).people).toBe(0));
    await alarmAt(left, start + 11 * 60_000);
    expect((await admin({ op: "get", room: left })).status).toBe(200);
    await alarmAt(left, start + 12 * 60_000);
    expect((await admin({ op: "get", room: left })).status).toBe(404);

    const empty = await create();
    await alarmAt(empty, Date.now() + 10 * 60_000 + 1000);
    expect((await admin({ op: "get", room: empty })).status).toBe(404);
    for (const room of [left, empty]) expect(reportsOf(recorded, room, "room.ended").map((report) => report.body.reason)).toEqual(["idle"]);
  });

  it("takes an owner who has said nothing for 3 minutes, not even a ping, as gone, and lets them back in when they return", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "sharing", on: true });
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: true });
    await alarmAt(room, start + 179_000, ["Ana"]);
    expect(await (await admin({ op: "get", room })).json()).toMatchObject({ people: 2, sharing: true });

    await alarmAt(room, start + 181_000, ["Ana"]);
    expect(await owner.closed).toBe(4012);
    expect(await bia.next("sharing")).toEqual({ t: "sharing", on: false });
    expect(bia.messages.some(({ t, item }) => t === "feed" && item.kind === "left" && item.name === "Ana")).toBe(true);
    expect(await (await admin({ op: "get", room })).json()).toMatchObject({ people: 1, sharing: false });
    expect(bia.has("over")).toBe(false);

    const back = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana"), quiet: true });
    expect(await back.next("welcome")).toMatchObject({ role: "owner", roster: [{ name: "Ana" }, { name: "Bia" }] });
  });

  it("ends as idle a shared room whose owner's computer vanished, instead of spending the owner's day", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    await owner.settle();
    for (const minutes of [4, 14]) await alarmAt(room, start + minutes * 60_000, ["Ana"]);
    expect(reportsOf(recorded, room, "room.ended").map((report) => report.body)).toEqual([expect.objectContaining({ reason: "idle", minutes: 14 })]);
  });

  it("keeps the place in the line of a visitor whose connection went silent", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    const visitor = await Client.join(room, { name: "Lia" });
    const { ticket, key } = await visitor.next("waiting");
    await alarmAt(room, start + 181_000, ["Lia"]);
    expect(await owner.next("knock-left")).toEqual({ t: "knock-left", ticket });
    expect(await visitor.closed).toBe(4012);
    expect(await (await Client.join(room, { key, quiet: true })).next("waiting")).toEqual({ t: "waiting", ticket, key });
  });

  it("knows who is still there by the last ping of their page", async () => {
    const room = await create();
    const joined = Date.now() - 10 * 60_000;
    await runInDurableObject(stubOf(room), (instance: Room) => {
      instance.clock = () => joined;
    });
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    const caio = await guestOf(room, "1600000000000000006", "Caio");
    bia.ws.send('{"t":"ping"}');
    await bia.next("pong");
    await runInDurableObject(stubOf(room), (instance: Room) => {
      instance.clock = () => Date.now();
    });
    await runDurableObjectAlarm(stubOf(room));
    expect(await caio.closed).toBe(4012);
    expect(await (await admin({ op: "get", room })).json()).toMatchObject({ people: 1 });
    expect(bia.messages.some(({ t, item }) => t === "feed" && item.kind === "left" && item.name === "Caio")).toBe(true);
  });

  it("ends for everyone and tells the bot even when the TURN budget does not answer", async () => {
    const room = await create();
    await runInDurableObject(stubOf(room), (instance: Room) => {
      const target = instance as unknown as { env: Record<string, unknown> };
      const broken = { usage: () => Promise.reject(new Error("unreachable")), add: () => Promise.reject(new Error("unreachable")), allow: () => Promise.reject(new Error("unreachable")) };
      target.env = { ...target.env, TURN_KEY_ID: "key", TURN_KEY_API_TOKEN: "secret", BUDGET: { idFromName: (name: string) => name, get: () => broken } };
    });
    const owner = await ownerOf(room);
    const bia = await guestOf(room, "1500000000000000005", "Bia");
    expect((await bia.next("ice")).servers).toEqual([{ urls: "stun:stun.cloudflare.com:3478" }]);
    bia.send({ t: "relay", peer: "owner", bytes: 1000 });
    owner.send({ t: "end" });
    expect(await bia.next("over")).toEqual({ t: "over", reason: "owner" });
    await runDurableObjectAlarm(stubOf(room));
    expect(reportsOf(recorded, room, "room.ended")).toHaveLength(1);
  });

  it("forgets everything an hour after the end", async () => {
    const room = await create();
    await admin({ op: "end", room });
    await alarmAt(room, Date.now() + 3_601_000);
    const stored = await runInDurableObject(stubOf(room), async (_instance: Room, state) => (await state.storage.list()).size);
    expect(stored).toBe(0);
    expect((await admin({ op: "get", room })).status).toBe(404);
  });
});

describe("the reports to the bot", () => {
  async function delivered(room: string, at?: number): Promise<void> {
    if (at !== undefined) await setClock(room, () => at);
    await runDurableObjectAlarm(stubOf(room));
  }

  async function started(room: string): Promise<void> {
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    await owner.settle();
  }

  it("sends room.started once, signed", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    owner.send({ t: "sharing", on: false });
    owner.send({ t: "sharing", on: true });
    await owner.settle();
    await delivered(room);
    const started = reportsOf(recorded, room, "room.started");
    expect(started).toHaveLength(1);
    expect(started[0]!.body).toMatchObject({ room, lc: "pt-br", plan: "free" });
    expect(Object.keys(started[0]!.body)).toEqual(["event", "room", "g", "ch", "lc", "plan", "at"]);
    expect(await checkSignature(SECRET, started[0]!.timestamp, started[0]!.raw, started[0]!.signature, now())).toBe(true);
  });

  it("tells the bot nothing about who waits to come in, so the queue never draws the invite again", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await delivered(room);
    recorded.length = 0;

    const { visitor, ticket } = await knock(room, "Lia");
    await delivered(room, start + 15_000);
    owner.send({ t: "admit", ticket, allow: false });
    await visitor.next("denied");
    await delivered(room, start + 40_000);
    expect(reportsOf(recorded, room).map((report) => report.body)).toEqual([]);
  });

  it("sends room.updated only when something changed, at most once per window", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "settings", subject: "Raide", seats: 5 });
    await owner.next("saved");
    await delivered(room);
    const first = reportsOf(recorded, room, "room.updated");
    expect(first).toHaveLength(1);
    expect(first[0]!.body).toMatchObject({ people: 2, sharing: false, password: false, access: "approval", seats: 5, subject: "Raide" });

    await guestOf(room, "1600000000000000006", "Caio");
    await delivered(room);
    expect(reportsOf(recorded, room, "room.updated")).toHaveLength(1);
    await delivered(room, start + 15_000);
    const second = reportsOf(recorded, room, "room.updated");
    expect(second).toHaveLength(2);
    expect(second[1]!.body.people).toBe(3);

    owner.send({ t: "settings", subject: "Raide" });
    await owner.next("saved");
    await delivered(room, start + 40_000);
    expect(reportsOf(recorded, room, "room.updated")).toHaveLength(2);
  });

  it("sends room.ended once with the minutes and the peak", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await guestOf(room, "1500000000000000005", "Bia");
    owner.send({ t: "sharing", on: true });
    await owner.settle();
    await setClock(room, () => start + 30 * 60_000);
    owner.send({ t: "end" });
    await owner.next("over");
    await admin({ op: "end", room });
    await delivered(room);
    const ended = reportsOf(recorded, room, "room.ended");
    expect(ended).toHaveLength(1);
    expect(ended[0]!.body).toMatchObject({ reason: "owner", minutes: 30, peak: 2, relayed: false, relay_cap_gb: 500 });
    expect(typeof ended[0]!.body.relay_month_gb).toBe("number");
  });

  it("retries a report the bot failed with a 500, then delivers it", async () => {
    const room = await create();
    vi.restoreAllMocks();
    let failures = 1;
    recorded = recordFetches((url, told) => (url.endsWith("/rooms") && told === room && failures-- > 0 ? 500 : 200));
    await started(room);
    await delivered(room);
    expect(reportsOf(recorded, room, "room.started")).toHaveLength(1);
    await delivered(room, Date.now() + 31_000);
    expect(reportsOf(recorded, room, "room.started")).toHaveLength(2);
    await delivered(room, Date.now() + 200_000);
    expect(reportsOf(recorded, room, "room.started")).toHaveLength(2);
  });

  it("never delivers how the room was after how it is, nor after its end", async () => {
    vi.restoreAllMocks();
    let down = true;
    recorded = recordFetches((url) => (url.endsWith("/rooms") && down ? 500 : 200));
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await delivered(room);
    down = false;
    await guestOf(room, "1500000000000000005", "Bia");
    await delivered(room, start + 15_000);
    await delivered(room, start + 31_000);
    expect(reportsOf(recorded, room, "room.updated").map((report) => report.body.people)).toEqual([1, 2]);

    down = true;
    await guestOf(room, "1600000000000000006", "Caio");
    await delivered(room, start + 46_000);
    down = false;
    owner.send({ t: "end" });
    await owner.next("over");
    await delivered(room, start + 47_000);
    await delivered(room, start + 120_000);
    const order = reportsOf(recorded, room).map((report) => report.body.event);
    expect(order.slice(-2)).toEqual(["room.updated", "room.ended"]);
  });

  it("gives up on a bot that never answers and tries the report again", async () => {
    const room = await create();
    vi.restoreAllMocks();
    vi.spyOn(AbortSignal, "timeout").mockImplementation(() => {
      const patience = new AbortController();
      setTimeout(() => patience.abort(), 20);
      return patience.signal;
    });
    vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) => new Promise((_answer, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted")))));
    await started(room);
    expect(await Promise.race([delivered(room), new Promise((done) => setTimeout(done, 1000, "still waiting"))])).toBeUndefined();

    vi.restoreAllMocks();
    recorded = recordFetches();
    await delivered(room, Date.now() + 31_000);
    expect(reportsOf(recorded, room, "room.started")).toHaveLength(1);
  });

  it("drops a report the bot refused with a 400", async () => {
    vi.restoreAllMocks();
    recorded = recordFetches(() => 400);
    const room = await create();
    await started(room);
    await delivered(room);
    await delivered(room, Date.now() + 700_000);
    expect(reportsOf(recorded, room, "room.started")).toHaveLength(1);
  });
});

describe("the media path", () => {
  it("gives no ICE server when the test turns them off", async () => {
    const room = await create();
    await runInDurableObject(stubOf(room), (instance: Room) => {
      (instance as unknown as { env: Record<string, string> }).env = { ...(instance as unknown as { env: Record<string, string> }).env, ICE_SERVERS: "none" };
    });
    const owner = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana") });
    expect((await owner.next("ice")).servers).toEqual([]);
  });

  it("mints TURN for a participant only when a key is set, inside the budget", async () => {
    vi.restoreAllMocks();
    recorded = recordFetches();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      recorded.push({ url, timestamp: "", signature: "", body: {}, raw: "" });
      if (url.includes("generate-ice-servers")) {
        return Response.json({ iceServers: [{ urls: ["stun:stun.cloudflare.com:3478"] }, { urls: ["turn:turn.cloudflare.com:3478"], username: "u1", credential: "c1" }] }, { status: 201 });
      }
      return new Response(null, { status: 200 });
    });
    const room = await create();
    await runInDurableObject(stubOf(room), (instance: Room) => {
      const target = instance as unknown as { env: Record<string, string> };
      target.env = { ...target.env, TURN_KEY_ID: "key", TURN_KEY_API_TOKEN: "secret" };
    });
    const owner = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana") });
    const ice = await owner.next("ice");
    expect(ice.servers[1]).toMatchObject({ username: "u1", credential: "c1" });
    expect(recorded.filter((entry) => entry.url.includes("generate-ice-servers"))).toHaveLength(1);

    const visitor = await Client.join(room, { name: "Lia" });
    await visitor.next("waiting");
    expect(recorded.filter((entry) => entry.url.includes("generate-ice-servers"))).toHaveLength(1);
  });
});
