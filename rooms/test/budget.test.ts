import { env, runInDurableObject } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GIGABYTE, turnBudget, type TurnBudget } from "../src/budget";
import { RELAYED, SOUND_BITRATE } from "../src/page/quality";
import type { Room } from "../src/room";
import { mint } from "../src/turn";
import { Client, OWNER_ID, create, guestOf, now, ownerOf, recordFetches, roomId, setClock, stubOf, token, type Recorded } from "./helpers";
import { runDurableObjectAlarm } from "cloudflare:test";

let recorded: Recorded[];

beforeEach(() => {
  recorded = recordFetches();
});

afterEach(() => {
  vi.restoreAllMocks();
});

function freshBudget() {
  return env.BUDGET.get(env.BUDGET.idFromName(`test-${roomId()}`));
}

async function withKey(stub: ReturnType<typeof freshBudget>, at?: number): Promise<void> {
  await runInDurableObject(stub, (instance: TurnBudget) => {
    const target = instance as unknown as { env: Record<string, string>; clock: () => number };
    target.env = { ...target.env, TURN_KEY_ID: "key", TURN_KEY_API_TOKEN: "secret", TURN_CAP_GB: "1", TURN_REVOKE_AT: "1.1" };
    if (at !== undefined) target.clock = () => at;
  });
}

function slowRevokes(): { asked: string[]; answer(): void } {
  const asked: string[] = [];
  let answer = () => {};
  const answered = new Promise<void>((done) => (answer = done));
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    asked.push(String(input).split("/").at(-2)!);
    await Promise.race([answered, new Promise((_done, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))))]);
    return new Response(null, { status: 200 });
  });
  return { asked, answer };
}

describe("the TURN budget", () => {
  it("allows TURN under the cap and refuses it at the cap", async () => {
    const budget = freshBudget();
    await withKey(budget);
    expect(await budget.allow()).toBe(true);
    await budget.add(0.99 * GIGABYTE);
    expect(await budget.allow()).toBe(true);
    await budget.add(0.01 * GIGABYTE);
    expect(await budget.allow()).toBe(false);
    expect((await budget.usage()).gb).toBe(1);
  });

  it("revokes every credential of the month at 110 percent of the cap", async () => {
    const budget = freshBudget();
    await withKey(budget);
    await budget.minted("u1", 3600);
    await budget.minted("u2", 3600);
    await budget.minted("u1", 3600);
    await budget.add(1.05 * GIGABYTE);
    expect(recorded.filter((entry) => entry.url.endsWith("/revoke"))).toHaveLength(0);
    await budget.add(0.06 * GIGABYTE);
    expect(recorded.filter((entry) => entry.url.endsWith("/revoke")).map((entry) => entry.url)).toEqual([
      "https://rtc.live.cloudflare.com/v1/turn/keys/key/credentials/u1/revoke",
      "https://rtc.live.cloudflare.com/v1/turn/keys/key/credentials/u2/revoke",
    ]);
    expect((await budget.usage()).revoked).toBe(true);
    await budget.add(GIGABYTE);
    expect(recorded.filter((entry) => entry.url.endsWith("/revoke"))).toHaveLength(2);
  });

  it("loses neither the bytes nor the credential that arrive while it revokes the month's, and hands out no other", async () => {
    const budget = freshBudget();
    await withKey(budget);
    await budget.minted("u1", 3600);
    const revoked = slowRevokes();
    const crossing = budget.add(1.2 * GIGABYTE);
    await vi.waitFor(() => expect(revoked.asked).toEqual(["u1"]));
    expect(await budget.allow()).toBe(false);
    const late = budget.minted("u2", 3600);
    await budget.add(0.3 * GIGABYTE);
    revoked.answer();
    await Promise.all([crossing, late]);
    expect(await budget.usage()).toMatchObject({ gb: 1.5, revoked: true });
    expect(revoked.asked).toEqual(["u1", "u2"]);
  });

  it("gives up on a revocation Cloudflare never answers and goes on with the others", async () => {
    const budget = freshBudget();
    await withKey(budget);
    for (let count = 0; count < 8; count += 1) await budget.minted(`u${count}`, 3600);
    vi.spyOn(AbortSignal, "timeout").mockImplementation(() => {
      const patience = new AbortController();
      setTimeout(() => patience.abort(), 20);
      return patience.signal;
    });
    const revoked = slowRevokes();
    const crossed = await Promise.race([budget.add(1.2 * GIGABYTE), new Promise((done) => setTimeout(done, 1000, "still waiting"))]);
    expect(crossed).toMatchObject({ gb: 1.2, revoked: true });
    expect(revoked.asked).toHaveLength(8);
  });

  it("revokes no credential that already expired, and forgets it, so a busy month still fits in the storage", async () => {
    const budget = freshBudget();
    const start = Date.UTC(2026, 11, 10);
    await withKey(budget, start);
    await budget.minted("old", 60);
    await withKey(budget, start + 61_000);
    await budget.minted("new", 60);
    expect(await runInDurableObject(budget, (_instance: TurnBudget, state) => state.storage.get("budget"))).toMatchObject({ credentials: [{ username: "new" }] });
    await budget.minted("newer", 3600);
    await withKey(budget, start + 200_000);
    await budget.add(1.2 * GIGABYTE);
    expect(recorded.map((entry) => entry.url.split("/").at(-2))).toEqual(["newer"]);
  });

  it("starts a new UTC month at zero", async () => {
    const budget = freshBudget();
    await withKey(budget, Date.UTC(2026, 11, 31, 23, 0));
    await budget.add(2 * GIGABYTE);
    expect(await budget.allow()).toBe(false);
    await withKey(budget, Date.UTC(2027, 0, 1, 0, 1));
    expect(await budget.usage()).toMatchObject({ month: "2027-01", gb: 0, revoked: false });
    expect(await budget.allow()).toBe(true);
  });

  it("counts the larger of the two ends of a relayed connection, once a minute", async () => {
    const room = await create();
    const shared = turnBudget(env);
    const before = (await shared.usage()).gb;
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana") });
    await owner.next("welcome");
    const guest = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    const guestPeer = (await guest.next("welcome")).you;
    await setClock(room, () => start + 240_000);
    owner.send({ t: "relay", peer: guestPeer, bytes: 0.05 * GIGABYTE });
    guest.send({ t: "relay", peer: "owner", bytes: 0.07 * GIGABYTE });
    await guest.settle();
    await runDurableObjectAlarm(stubOf(room));
    expect(Math.round(((await shared.usage()).gb - before) * 100) / 100).toBe(0.07);

    owner.send({ t: "relay", peer: guestPeer, bytes: 0.09 * GIGABYTE });
    await owner.settle();
    await setClock(room, () => start + 301_000);
    await runDurableObjectAlarm(stubOf(room));
    expect(Math.round(((await shared.usage()).gb - before) * 100) / 100).toBe(0.09);
  });
});

describe("a relayed connection", () => {
  const HOUR = 3600;
  const GETS = ((RELAYED.bitrate + SOUND_BITRATE) / 8) * HOUR;

  it("counts all a relayed viewer gets, sound included, and hardly more than that whatever a browser says", async () => {
    const shared = turnBudget(env);
    const countedOf = async (bytes: number) => {
      const room = await create();
      const before = (await shared.usage()).gb;
      const start = Date.now();
      await setClock(room, () => start);
      const owner = await ownerOf(room);
      owner.send({ t: "sharing", on: true });
      const guest = await guestOf(room, "1500000000000000005", "Bia");
      await owner.settle();
      await setClock(room, () => start + HOUR * 1000);
      guest.send({ t: "relay", peer: "owner", bytes });
      owner.send({ t: "relay", peer: "nobody", bytes: 1e15 });
      await guest.settle();
      await runDurableObjectAlarm(stubOf(room));
      return (await shared.usage()).gb - before;
    };
    expect(await countedOf(GETS)).toBeCloseTo(GETS / GIGABYTE, 2);
    expect(await countedOf(1e15)).toBeLessThan((GETS * 1.25) / GIGABYTE);
  });

  it("stops at its room's ceiling: the month counts nothing else from that room, its credentials are revoked and only its people get no more relay", async () => {
    const revoked: string[] = [];
    let minted = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/revoke")) revoked.push(url.split("/").at(-2)!);
      if (!url.endsWith("/generate-ice-servers")) return new Response(null, { status: 200 });

      minted += 1;
      return Response.json({ iceServers: [{ urls: ["turn:turn.cloudflare.com:3478"], username: `u${minted}`, credential: "c" }] }, { status: 201 });
    });
    const premium = { plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null, seats: null };
    const [room, other] = [await create(premium), await create(premium)];
    for (const each of [room, other]) {
      await runInDurableObject(stubOf(each), (instance: Room) => {
        const target = instance as unknown as { env: Record<string, string> };
        target.env = { ...target.env, TURN_KEY_ID: "key", TURN_KEY_API_TOKEN: "secret" };
      });
    }
    const shared = turnBudget(env);
    const before = (await shared.usage()).gb;
    let at = Date.now();
    await setClock(room, () => at);
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    const guests = [];
    for (let count = 0; count < 5; count += 1) guests.push(await guestOf(room, `150000000000000000${count}`, "Bia"));
    for (const person of [owner, ...guests]) expect((await person.next("ice")).servers).toEqual([expect.objectContaining({ username: expect.stringMatching(/^u\d$/) })]);
    expect(revoked).toEqual([]);

    for (const hours of [5, 6]) {
      at += hours * HOUR * 1000;
      for (const guest of guests) guest.send({ t: "relay", peer: "owner", bytes: 1e15 });
      await guests[0]!.settle();
      await runDurableObjectAlarm(stubOf(room));
      expect((await shared.usage()).gb - before).toBeCloseTo(20, 2);
    }
    expect(revoked.sort()).toEqual(["u1", "u2", "u3", "u4", "u5", "u6"]);
    const stun = [{ urls: "stun:stun.cloudflare.com:3478" }];
    expect((await (await Client.join(room, { token: await token(room, "guest", "1600000000000000006", "Caio", { exp: now() + 86_400 }) })).next("ice")).servers).toEqual(stun);
    expect((await (await ownerOf(other)).next("ice")).servers).toEqual([expect.objectContaining({ username: "u7" })]);
    expect(await shared.allow()).toBe(true);
  });
});

describe("a relayed viewer who leaves", () => {
  const relayOf = (room: string) => runInDurableObject(stubOf(room), async (_instance: Room, state) => ((await state.storage.get("meta")) as { relay: object }).relay);

  const leave = async (guest: Client) => {
    guest.send({ t: "chat", text: "tchau" });
    await guest.next("feed");
    guest.ws.close(1000);
    await guest.closed;
  };

  it("still leaves the viewers after them counted, however many came before", async () => {
    const room = await create({ plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null, seats: null });
    const shared = turnBudget(env);
    const before = (await shared.usage()).gb;
    let at = Date.now();
    await setClock(room, () => at);
    await ownerOf(room);
    for (let count = 0; count < 200; count += 1) {
      const guest = await guestOf(room, `15000000000000${count}`, "Bia");
      at += 1000;
      guest.send({ t: "relay", peer: "owner", bytes: 1000 });
      await leave(guest);
    }
    const last = await guestOf(room, "1600000000000000006", "Caio");
    at += 1000_000;
    last.send({ t: "relay", peer: "owner", bytes: 0.3 * GIGABYTE });
    await last.settle();
    await runDurableObjectAlarm(stubOf(room));
    expect((await shared.usage()).gb - before).toBeCloseTo(0.3, 2);
    expect(Object.keys(await relayOf(room))).toHaveLength(1);
  });

  it("is counted up to the last bytes they told, once, and starts from zero on the next connection", async () => {
    const room = await create();
    const shared = turnBudget(env);
    const before = (await shared.usage()).gb;
    const counted = async () => {
      await runDurableObjectAlarm(stubOf(room));
      return Math.round(((await shared.usage()).gb - before) * 100) / 100;
    };
    let at = Date.now();
    await setClock(room, () => at);
    const owner = await ownerOf(room);
    owner.send({ t: "sharing", on: true });
    const guest = await Client.join(room, { token: await token(room, "guest", "1500000000000000005", "Bia") });
    const { you } = await guest.next("welcome");
    at += 1000_000;
    guest.send({ t: "relay", peer: "owner", bytes: 0.1 * GIGABYTE });
    await guest.settle();
    expect(await counted()).toBe(0.1);
    guest.send({ t: "relay", peer: "owner", bytes: 0.2 * GIGABYTE });
    await leave(guest);
    at += 61_000;
    expect(await counted()).toBe(0.2);
    expect(await relayOf(room)).toEqual({});

    owner.send({ t: "relay", peer: you, bytes: 0.3 * GIGABYTE });
    const back = await guestOf(room, "1500000000000000005", "Bia");
    at += 1000_000;
    back.send({ t: "relay", peer: "owner", bytes: 0.1 * GIGABYTE });
    await back.settle();
    expect(await counted()).toBe(0.3);
  });
});

describe("the TURN credentials request", () => {
  it("gives up on Cloudflare after a while instead of leaving who came in with no way to connect", async () => {
    const patience = new AbortController();
    vi.spyOn(AbortSignal, "timeout").mockReturnValue(patience.signal);
    vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) => new Promise((_answer, reject) => init?.signal?.addEventListener("abort", () => reject(new Error("aborted")))));
    const minted = mint({ id: "key", token: "secret" }, 60);
    patience.abort();
    expect(await Promise.race([minted, new Promise((done) => setTimeout(done, 200, "still waiting"))])).toBeNull();
  });

  it("posts the documented request with the ttl capped at a day", async () => {
    vi.restoreAllMocks();
    const calls: Array<{ url: string; init: RequestInit | undefined }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init });
      return Response.json({ iceServers: [{ urls: "stun:x" }, { urls: ["turn:y"], username: "u9", credential: "c9" }] }, { status: 201 });
    });
    const minted = await mint({ id: "key-id", token: "key-token" }, 200_000);
    expect(minted?.username).toBe("u9");
    expect(calls[0]!.url).toBe("https://rtc.live.cloudflare.com/v1/turn/keys/key-id/credentials/generate-ice-servers");
    expect(calls[0]!.init?.method).toBe("POST");
    expect(new Headers(calls[0]!.init?.headers).get("Authorization")).toBe("Bearer key-token");
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ ttl: 86_400 });
  });

  it("gives nothing when Cloudflare refuses", async () => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("no", { status: 401 }));
    expect(await mint({ id: "k", token: "t" }, 3600)).toBeNull();
  });
});
