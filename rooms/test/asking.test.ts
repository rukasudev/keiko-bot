import { runDurableObjectAlarm, runInDurableObject } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Room } from "../src/room";
import { Client, admin, create, guestOf, login, now, ownerOf, recordFetches, setClock, stubOf, token, type Recorded } from "./helpers";

const BIA = "1500000000000000005";
const KEY = /^[a-z2-7]{24}$/;

type Answer = Record<string, any>;

let recorded: Recorded[];

beforeEach(() => {
  recorded = recordFetches();
});

afterEach(() => {
  vi.restoreAllMocks();
});

async function ask(room: string, join: Answer): Promise<{ visitor: Client; ticket: string; key: string }> {
  const visitor = await Client.join(room, join);
  const { ticket, key } = await visitor.next("waiting");
  return { visitor, ticket, key };
}

async function denied(room: string, owner: Client, join: Answer): Promise<{ last: boolean; key: string }> {
  const { visitor, ticket, key } = await ask(room, join);
  owner.send({ t: "admit", ticket, allow: false });
  return { last: (await visitor.next("denied")).last, key };
}

async function admitted(room: string, owner: Client, join: Answer): Promise<{ guest: Client; key: string; you: string }> {
  const { visitor, ticket } = await ask(room, join);
  owner.send({ t: "admit", ticket, allow: true });
  const { key, you } = await visitor.next("welcome");
  return { guest: visitor, key, you };
}

async function refusal(room: string, join: Answer): Promise<Answer> {
  return (await Client.join(room, join)).next("refused");
}

async function peopleIn(room: string): Promise<{ people: number; waiting: string[] }> {
  const { people, waiting } = (await (await admin({ op: "get", room })).json()) as { people: number; waiting: Array<{ name: string }> };
  return { people, waiting: waiting.map(({ name }) => name) };
}

async function alarmAt(room: string, at: number): Promise<void> {
  await setClock(room, () => at);
  await runDurableObjectAlarm(stubOf(room));
}

async function vanish(room: string, name: string): Promise<void> {
  await runInDurableObject(stubOf(room), async (instance: Room, state) => {
    for (const ws of state.getWebSockets()) {
      if ((ws.deserializeAttachment() as { name?: string }).name === name) await instance.webSocketClose(ws, 1006);
    }
  });
}

describe("asking again after being removed", () => {
  it("holds a removed person who comes back with the Discord button until the owner says yes", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const bia = await Client.join(room, { token: await token(room, "guest", BIA, "Bia", { av: "b".repeat(32) }) });
    owner.send({ t: "remove", peer: (await bia.next("welcome")).you });
    await bia.next("removed");

    const link = await token(room, "guest", BIA, "Bia", { av: "b".repeat(32) });
    expect(await refusal(room, { token: link, quiet: true })).toEqual({ t: "refused", reason: "ask" });
    const { visitor, ticket } = await ask(room, { token: link });
    expect(await owner.next("knock")).toMatchObject({ ticket, name: "Bia", avatar: expect.stringContaining(`/avatars/${BIA}/`) });
    owner.send({ t: "admit", ticket, allow: true });
    await visitor.next("welcome");

    const again = await Client.join(room, { token: link });
    await again.next("welcome");
  });

  it("holds a removed visitor who typed a name, even with the room's proof of the first yes", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { guest, key, you } = await admitted(room, owner, { name: "Zé" });
    owner.send({ t: "remove", peer: you });
    await guest.next("removed");
    expect((await refusal(room, { key, quiet: true })).reason).toBe("ask");
    await ask(room, { key, name: "Zé" });
  });

  it("lets a removed person with a personal link ask in a room that is invite only, with no password, and keeps the ask when the owner saves the settings", async () => {
    const room = await create({ access: "invite", password: "pipoca" });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const bia = await Client.join(room, { token: link });
    owner.send({ t: "remove", peer: (await bia.next("welcome")).you });
    await bia.next("removed");

    const { visitor, ticket } = await ask(room, { token: link });
    owner.send({ t: "settings", subject: "Filme" });
    await owner.next("saved");
    owner.send({ t: "admit", ticket, allow: true });
    await visitor.next("welcome");
    expect((await refusal(room, { name: "Zé" })).reason).toBe("invite_only");
  });

  it("removes a person from every device: none of them comes back without a new yes", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const computer = await Client.join(room, { token: link });
    const first = await computer.next("welcome");
    const phone = await Client.join(room, { token: link });
    const second = await phone.next("welcome");
    owner.send({ t: "remove", peer: second.you });
    await phone.next("removed");
    for (const { key } of [first, second]) {
      expect((await refusal(room, { token: link, key, quiet: true })).reason).toBe("ask");
    }
  });
});

describe("someone the owner takes out of the picks", () => {
  const CAIO = "1600000000000000006";
  const FRIENDS = "1700000000000000001";
  const FAMILY = "1700000000000000002";
  const picked = (room: string, users: string[], roles: string[] = []) => admin({ op: "update", room, invitees: { users, roles } });

  it("asks with the link they already had, and comes straight in once picked again", async () => {
    const room = await create({ access: "invite", password: "pipoca", invitees: { users: [BIA], roles: [] } });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    await picked(room, []);
    expect(await refusal(room, { token: link, quiet: true })).toEqual({ t: "refused", reason: "ask" });
    const { ticket } = await ask(room, { token: link });
    expect(await owner.next("knock")).toMatchObject({ ticket, name: "Bia" });

    await picked(room, [BIA]);
    await (await Client.join(room, { token: link })).next("welcome");
  });

  it("stays in when they are inside at that moment, and comes back only with a new yes", async () => {
    const room = await create({ access: "invite", invitees: { users: [BIA], roles: [] } });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const bia = await Client.join(room, { token: link });
    const { key } = await bia.next("welcome");
    await picked(room, []);
    bia.send({ t: "chat", text: "oi" });
    await vi.waitFor(() => expect(owner.messages.some(({ t, item }) => t === "feed" && item.text === "oi")).toBe(true));
    expect((await peopleIn(room)).people).toBe(2);

    await vanish(room, "Bia");
    expect((await refusal(room, { token: link, key, quiet: true })).reason).toBe("ask");
    expect((await refusal(room, { key, quiet: true })).reason).toBe("invite_only");
    const { visitor, ticket } = await ask(room, { token: link, key });
    owner.send({ t: "admit", ticket, allow: true });
    await visitor.next("welcome");
    await (await Client.join(room, { token: link, key, quiet: true })).next("welcome");
  });

  it("asks with a link signed before a role left the picks, unless they are picked by name or got a newer link", async () => {
    const room = await create({ access: "invite", invitees: { users: [CAIO], roles: [FRIENDS, FAMILY] } });
    const owner = await ownerOf(room);
    const before = { iat: now() - 60 };
    const old = await token(room, "guest", BIA, "Bia", before);
    await picked(room, [CAIO], [FAMILY]);

    expect((await refusal(room, { token: old, quiet: true })).reason).toBe("ask");
    await (await Client.join(room, { token: await token(room, "guest", CAIO, "Caio", before) })).next("welcome");
    await (await Client.join(room, { token: await token(room, "guest", "1800000000000000001", "Duda", { iat: now() + 1 }) })).next("welcome");

    const { visitor, ticket } = await ask(room, { token: old });
    owner.send({ t: "admit", ticket, allow: true });
    await visitor.next("welcome");
    await (await Client.join(room, { token: old })).next("welcome");
  });

  it("asks to come back once their role left the picks, even on the browser that was inside", async () => {
    const room = await create({ access: "invite", invitees: { users: [], roles: [FRIENDS] } });
    await ownerOf(room);
    const old = await token(room, "guest", BIA, "Bia", { iat: now() - 60 });
    const bia = await Client.join(room, { token: old });
    const { key } = await bia.next("welcome");
    await picked(room, [], []);
    await bia.settle();
    expect((await peopleIn(room)).people).toBe(2);

    await vanish(room, "Bia");
    expect((await refusal(room, { token: old, key, quiet: true })).reason).toBe("ask");
    expect((await refusal(room, { key, quiet: true })).reason).toBe("invite_only");
    const newer = await token(room, "guest", BIA, "Bia", { iat: now() + 1 });
    await (await Client.join(room, { token: newer, key })).next("welcome");
    await vanish(room, "Bia");
    await (await Client.join(room, { key, quiet: true })).next("welcome");
  });

  it("keeps every link when the owner only adds someone or a role", async () => {
    const room = await create({ access: "invite", invitees: { users: [], roles: [FRIENDS] } });
    const link = await token(room, "guest", BIA, "Bia", { iat: now() - 60 });
    await picked(room, [CAIO], [FRIENDS, FAMILY]);
    await (await Client.join(room, { token: link })).next("welcome");
  });
});

describe("the three asks", () => {
  it("counts every no, says on the third that it was the last and takes no fourth ask from that browser", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const first = await denied(room, owner, { name: "Zé" });
    expect(first).toEqual({ last: false, key: expect.stringMatching(KEY) });
    expect((await denied(room, owner, { name: "Zé", key: first.key })).last).toBe(false);
    expect((await denied(room, owner, { name: "Zeca", key: first.key })).last).toBe(true);

    for (const join of [{ name: "Zé", key: first.key }, { key: first.key, quiet: true }]) expect((await refusal(room, join)).reason).toBe("no_asks");
    await ask(room, { name: "Outra pessoa" });
  });

  it("counts a Discord account on any browser, and its browser too, so another name is not a way around", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const discord = await login(room, BIA, "Bia");
    const { key } = await denied(room, owner, { discord });
    await denied(room, owner, { discord, key });
    expect((await denied(room, owner, { discord, key })).last).toBe(true);
    expect((await refusal(room, { discord })).reason).toBe("no_asks");
    expect((await refusal(room, { name: "Outra", key })).reason).toBe("no_asks");
  });

  it("counts for a removed person the asks made after the removal", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const bia = await Client.join(room, { token: link });
    owner.send({ t: "remove", peer: (await bia.next("welcome")).you });
    await bia.next("removed");
    const { key } = await denied(room, owner, { token: link });
    await denied(room, owner, { token: link, key });
    expect((await denied(room, owner, { token: link, key })).last).toBe(true);
    expect((await refusal(room, { token: link, quiet: true })).reason).toBe("no_asks");
  });

  it("starts again after a yes", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { key } = await denied(room, owner, { name: "Zé" });
    await denied(room, owner, { name: "Zé", key });
    const { you } = await admitted(room, owner, { name: "Zé", key });
    owner.send({ t: "remove", peer: you });
    for (const last of [false, false, true]) expect((await denied(room, owner, { name: "Zé", key })).last).toBe(last);
  });

  it("counts an ask that was cancelled, and says so on the last one", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    let key: string | undefined;
    for (const spent of [false, false, true]) {
      const asked = await ask(room, { name: "Zé", key });
      key = asked.key;
      asked.visitor.send({ t: "cancel" });
      expect((await owner.next("knock-left")).ticket).toBe(asked.ticket);
      await asked.visitor.closed;
      expect(asked.visitor.messages.filter(({ t }) => t === "refused")).toEqual(spent ? [{ t: "refused", reason: "no_asks" }] : []);
    }
    expect((await refusal(room, { name: "Zé", key })).reason).toBe("no_asks");
  });

  it("does not count an ask nobody answered, with the visitor there or gone", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    let at = Date.now();
    let key: string | undefined;
    for (let turn = 0; turn < 3; turn += 1) {
      const asked = await ask(room, { name: "Zé", key });
      key = asked.key;
      await alarmAt(room, (at += 601_000));
      await asked.visitor.next("unanswered");
    }
    for (let turn = 0; turn < 3; turn += 1) {
      const asked = await ask(room, { name: "Zé", key });
      await vanish(room, "Zé");
      expect(asked.key).toBe(key);
      at += 601_000;
      await setClock(room, () => at);
    }
    await ask(room, { name: "Zé", key });
  });

  it("does not count an ask the owner closed by making the room invite only", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    let key: string | undefined;
    for (let turn = 0; turn < 4; turn += 1) {
      const asked = await ask(room, { name: "Zé", key });
      key = asked.key;
      owner.send({ t: "settings", access: "invite" });
      expect((await asked.visitor.next("refused")).reason).toBe("invite_only");
      owner.send({ t: "settings", access: "approval" });
      await owner.next("saved");
      await owner.next("saved");
    }
  });

  it("does not let asks that arrive together go past the third", async () => {
    const room = await create({ password: "pipoca" });
    const owner = await ownerOf(room);
    const join = { name: "Zé", password: "pipoca" };
    const { key } = await denied(room, owner, join);
    await denied(room, owner, { ...join, key });
    const together = await Promise.all([0, 1, 2].map(() => Client.open(room)));
    for (const visitor of together) visitor.send({ t: "join", ...join, key });
    await vi.waitFor(async () => expect((await peopleIn(room)).waiting).toEqual(["Zé"]));
    const { ticket } = await owner.next("knock");
    owner.send({ t: "admit", ticket: (await owner.next("knock").then(() => owner.next("knock"))).ticket ?? ticket, allow: false });
    await vi.waitFor(async () => expect((await peopleIn(room)).waiting).toEqual([]));
    expect((await refusal(room, { ...join, key })).reason).toBe("no_asks");
  });

  it("gives the asks back to someone the owner picks on Discord afterwards", async () => {
    const room = await create({ access: "approval" });
    const owner = await ownerOf(room);
    const discord = await login(room, BIA, "Bia");
    for (let turn = 0; turn < 3; turn += 1) await denied(room, owner, { discord });
    expect((await refusal(room, { discord })).reason).toBe("no_asks");
    await admin({ op: "update", room, invitees: { users: [BIA], roles: [] } });
    await ask(room, { discord });
  });

  it("lets in with the personal link someone the owner removed and then picked again on Discord", async () => {
    const room = await create({ access: "invite" });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const bia = await Client.join(room, { token: link });
    owner.send({ t: "remove", peer: (await bia.next("welcome")).you });
    await bia.next("removed");
    await admin({ op: "update", room, invitees: { users: [BIA], roles: [] } });
    await (await Client.join(room, { token: link })).next("welcome");
  });

  it("lets straight in someone the owner removed and then invites on Discord, still among the picks or not", async () => {
    const room = await create({ access: "invite", invitees: { users: [BIA], roles: [] } });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const bia = await Client.join(room, { token: link });
    owner.send({ t: "remove", peer: (await bia.next("welcome")).you });
    await bia.next("removed");
    expect((await refusal(room, { token: link, quiet: true })).reason).toBe("ask");
    await admin({ op: "update", room, invite: BIA });
    await (await Client.join(room, { token: link })).next("welcome");

    await admin({ op: "update", room, invitees: { users: [], roles: [] } });
    await vanish(room, "Bia");
    expect((await refusal(room, { token: link, quiet: true })).reason).toBe("ask");
    await admin({ op: "update", room, invite: BIA });
    await (await Client.join(room, { token: link })).next("welcome");
  });

  it("keeps the count when the room sleeps", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { key } = await denied(room, owner, { name: "Zé" });
    await denied(room, owner, { name: "Zé", key });
    await runInDurableObject(stubOf(room), (_instance: Room, state) =>
      state.storage.get(`guest:${key}`).then((guest) => expect(guest).toMatchObject({ asks: 2 })),
    );
  });
});

describe("coming back after the connection dropped", () => {
  it("lets in directly a visitor the owner approved, with no password and whoever the room lets in now", async () => {
    const room = await create({ password: "pipoca" });
    const owner = await ownerOf(room);
    const { key } = await admitted(room, owner, { name: "Bia", password: "pipoca" });
    await vanish(room, "Bia");
    owner.send({ t: "settings", access: "invite", password: "petisco" });
    await owner.next("saved");
    const welcome = await (await Client.join(room, { key, quiet: true })).next("welcome");
    expect(welcome.roster.map((person: { name: string }) => person.name)).toEqual(["Ana", "Bia"]);
    expect(welcome.key).toBe(key);
  });

  it("puts the return in the place of a connection the room still holds, so nobody shows up twice, even in a full room", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    const { guest, key, you } = await admitted(room, owner, { name: "Bia" });
    const joins = () => owner.messages.filter(({ t, item }) => t === "feed" && item.kind === "joined").length;
    await vi.waitFor(() => expect(joins()).toBe(1));
    await owner.next("peer-joined");

    const back = await Client.join(room, { key, quiet: true });
    const welcome = await back.next("welcome");
    expect(welcome.roster.map((person: { name: string }) => person.name)).toEqual(["Ana", "Bia"]);
    await guest.next("replaced");
    expect(await guest.closed).toBe(4005);
    expect(await owner.next("peer-left")).toEqual({ t: "peer-left", peer: you });
    expect(await owner.next("peer-joined")).toEqual({ t: "peer-joined", peer: welcome.you });
    expect(joins()).toBe(1);
    expect(owner.messages.some(({ t, item }) => t === "feed" && item.kind === "left")).toBe(false);
  });

  it("holds a person on one device at a time: the last one that opens their link stays, even in a full room", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    const link = await token(room, "guest", BIA, "Bia");
    const computer = await Client.join(room, { token: link });
    const first = await computer.next("welcome");
    const phone = await Client.join(room, { token: link });
    const second = await phone.next("welcome");
    expect(second.key).not.toBe(first.key);
    expect(second.roster.map((person: { name: string }) => person.name)).toEqual(["Ana", "Bia"]);
    await computer.next("replaced");
    expect(await computer.closed).toBe(4005);
    expect(await owner.next("peer-left")).toEqual({ t: "peer-left", peer: first.you });

    const back = await Client.join(room, { token: link, key: first.key });
    await back.next("welcome");
    await phone.next("replaced");
    expect((await peopleIn(room)).people).toBe(2);
  });

  it("moves to the device the owner approved whoever was already in with their Discord account", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    const { guest } = await admitted(room, owner, { discord: await login(room, BIA, "Bia") });
    const { ticket, visitor } = await ask(room, { discord: await login(room, BIA, "Bia") });
    owner.send({ t: "admit", ticket, allow: true });
    await visitor.next("welcome");
    await guest.next("replaced");
    expect((await peopleIn(room)).people).toBe(2);
  });

  it("does the same for a Discord guest whose link expired meanwhile", async () => {
    const room = await create();
    const bia = await Client.join(room, { token: await token(room, "guest", BIA, "Bia") });
    const { key } = await bia.next("welcome");
    const old = await token(room, "guest", BIA, "Bia", { exp: now() - 1 });
    const back = await Client.join(room, { token: old, key, quiet: true });
    expect((await back.next("welcome")).roster).toEqual([expect.objectContaining({ name: "Bia" })]);
    await bia.next("replaced");
    expect((await refusal(room, { token: old, quiet: true })).reason).toBe("bad_link");
  });

  it("answers that the room is full when someone took the seat meanwhile", async () => {
    const room = await create({ seats: 1 });
    const owner = await ownerOf(room);
    const { key } = await admitted(room, owner, { name: "Bia" });
    await vanish(room, "Bia");
    const caio = await guestOf(room, "1600000000000000006", "Caio");
    expect((await refusal(room, { key, quiet: true })).reason).toBe("full");
    caio.ws.close(1000);
    await vi.waitFor(async () => expect((await peopleIn(room)).people).toBe(1));
    await (await Client.join(room, { key, quiet: true })).next("welcome");
  });

  it("lets in whoever was approved while their connection was already gone", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const { ticket, key } = await ask(room, { name: "Bia" });
    owner.send({ t: "admit", ticket, allow: true });
    await owner.next("peer-joined");
    await (await Client.join(room, { key, quiet: true })).next("welcome");
    expect(await peopleIn(room)).toEqual({ people: 2, waiting: [] });
  });

  it("goes on with the ask of a visitor whose connection dropped while waiting: same ticket, no second notice", async () => {
    const room = await create({ password: "pipoca" });
    const owner = await ownerOf(room);
    const { ticket, key } = await ask(room, { name: "Bia", password: "pipoca" });
    const first = await owner.next("knock");
    expect(first).not.toHaveProperty("back");
    await vanish(room, "Bia");
    expect(await owner.next("knock-left")).toEqual({ t: "knock-left", ticket });
    for (let turn = 0; turn < 4; turn += 1) {
      const back = await Client.join(room, { key, quiet: true });
      expect(await back.next("waiting")).toEqual({ t: "waiting", ticket, key });
    }
    expect(await owner.next("knock")).toEqual({ ...first, back: true });
    expect(owner.has("knock")).toBe(false);
    expect((await peopleIn(room)).waiting).toEqual(["Bia"]);
    owner.send({ t: "admit", ticket, allow: false });
    await owner.next("knock-left");
    expect((await refusal(room, { key, quiet: true })).reason).toBe("ask");
  });

  it("takes an unknown proof as a new person, and never tells it to anyone else", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    const caio = await guestOf(room, "1600000000000000006", "Caio");
    const made = "a".repeat(24);
    const { guest, key } = await admitted(room, owner, { name: "Bia", key: made });
    expect(key).toMatch(KEY);
    expect(key).not.toBe(made);
    guest.send({ t: "chat", text: "oi" });
    await vi.waitFor(() => expect(caio.messages.some(({ t, item }) => t === "feed" && item.kind === "chat")).toBe(true));
    await alarmAt(room, Date.now() + 16_000);
    const told = JSON.stringify([owner.messages, caio.messages, await (await admin({ op: "get", room })).json(), recorded]);
    expect(told).toContain("Bia");
    expect(told).not.toContain(key);
  });
});

describe("a long waiting line", () => {
  it("tells the owner only who arrived or left, and the people inside nothing", async () => {
    const room = await create({ seats: 5 });
    const owner = await ownerOf(room);
    const caio = await guestOf(room, "1600000000000000006", "Caio");
    await owner.next("peer-joined");
    await owner.settle();
    owner.messages.length = caio.messages.length = 0;

    const bia = await ask(room, { name: "Bia" });
    const duda = await ask(room, { name: "Duda" });
    duda.visitor.ws.close(1000);
    await owner.next("knock-left");
    expect(owner.messages).toEqual([
      { t: "knock", ticket: bia.ticket, name: "Bia", avatar: null, since: expect.any(Number) },
      { t: "knock", ticket: duda.ticket, name: "Duda", avatar: null, since: expect.any(Number) },
    ]);
    expect(caio.messages).toEqual([]);

    owner.messages.length = 0;
    owner.send({ t: "admit", ticket: bia.ticket, allow: true });
    expect(await owner.next("knock-left")).toEqual({ t: "knock-left", ticket: bia.ticket });
    expect(await owner.next("roster")).toEqual({ t: "roster", people: expect.arrayContaining([expect.objectContaining({ name: "Bia" })]) });
  });

  it("has no limit, and gives an owner who comes back everyone who waits", async () => {
    const room = await create();
    const names = Array.from({ length: 300 }, (_, at) => `Pessoa ${at}`);
    await Promise.all(names.map((name) => ask(room, { name })));
    const owner = await Client.join(room, { token: await token(room, "owner", "1400000000000000004", "Ana") });
    const { waiting } = await owner.next("welcome");
    expect(waiting.map((person: { name: string }) => person.name).sort()).toEqual([...names].sort());
    await alarmAt(room, Date.now() + 601_000);
    await vi.waitFor(() => expect(owner.messages.filter(({ t }) => t === "knock-left")).toHaveLength(300));
  });
});
