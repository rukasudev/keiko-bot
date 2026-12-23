import { SELF, env, runDurableObjectAlarm, runInDurableObject } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Room } from "../src/room";
import { COUNT_FOR, LEASE_FOR, RENEW_EVERY, type SharingCount } from "../src/sharing";
import { Client, ORIGIN, admin, create, ownerOf, recordFetches, roomId, setClock, stubOf } from "./helpers";

beforeEach(() => {
  recordFetches();
});

afterEach(() => {
  vi.restoreAllMocks();
});

function freshCounter() {
  return env.SHARING.get(env.SHARING.idFromName(`test-${roomId()}`));
}

function theCounter() {
  return env.SHARING.get(env.SHARING.idFromName("sharing"));
}

async function counterAt(counter: ReturnType<typeof freshCounter>, at: () => number): Promise<void> {
  await runInDurableObject(counter, (instance: SharingCount) => {
    instance.clock = at;
  });
}

async function leaseOf(room: string): Promise<number | undefined> {
  return runInDurableObject(theCounter(), async (_instance: SharingCount, state) => (await state.storage.get<Record<string, number>>("leases"))?.[room]);
}

async function shared(owner: Client, on: boolean): Promise<void> {
  owner.send({ t: "sharing", on });
  await owner.settle();
}

describe("the count of people sharing their screen", () => {
  it("goes up once per room that shares and down when it stops, and never below zero", async () => {
    const counter = freshCounter();
    expect(await counter.count()).toBe(0);
    await counter.live("aaaaaaaaaaaa");
    await counter.live("aaaaaaaaaaaa");
    expect(await counter.count()).toBe(1);
    await counter.live("bbbbbbbbbbbb");
    expect(await counter.count()).toBe(2);
    await counter.stopped("aaaaaaaaaaaa");
    await counter.stopped("aaaaaaaaaaaa");
    await counter.stopped("cccccccccccc");
    expect(await counter.count()).toBe(1);
    await counter.stopped("bbbbbbbbbbbb");
    await counter.stopped("bbbbbbbbbbbb");
    expect(await counter.count()).toBe(0);
  });

  it("drops a room that stops renewing once its lease runs out, and keeps the one that renews", async () => {
    const counter = freshCounter();
    const start = Date.now();
    await counterAt(counter, () => start);
    await counter.live("aaaaaaaaaaaa");
    await counter.live("bbbbbbbbbbbb");
    await counterAt(counter, () => start + RENEW_EVERY);
    await counter.live("bbbbbbbbbbbb");
    await counterAt(counter, () => start + LEASE_FOR - 1);
    expect(await counter.count()).toBe(2);
    await counterAt(counter, () => start + LEASE_FOR);
    expect(await counter.count()).toBe(1);
    await counterAt(counter, () => start + RENEW_EVERY + LEASE_FOR);
    expect(await counter.count()).toBe(0);
    await counter.stopped("aaaaaaaaaaaa");
    expect(await counter.count()).toBe(0);
  });

  it("hears from a room when its owner shares, stops, leaves while sharing, and when the room ends", async () => {
    const room = await create();
    const owner = await ownerOf(room);
    expect(await leaseOf(room)).toBeUndefined();
    await shared(owner, true);
    expect(await leaseOf(room)).toBeGreaterThan(Date.now());
    await shared(owner, false);
    expect(await leaseOf(room)).toBeUndefined();

    await shared(owner, true);
    owner.ws.close(1000);
    await vi.waitFor(async () => expect(await leaseOf(room)).toBeUndefined());

    const back = await ownerOf(room);
    await shared(back, true);
    expect(await leaseOf(room)).toBeDefined();
    await admin({ op: "end", room });
    expect(await leaseOf(room)).toBeUndefined();
  });

  it("is renewed by a room every minute while it shares, so only a room that stops renewing falls out", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await shared(owner, true);
    const first = (await leaseOf(room))!;

    try {
      await counterAt(theCounter(), () => first);
      await setClock(room, () => start + RENEW_EVERY);
      await runDurableObjectAlarm(stubOf(room));
      expect(await leaseOf(room)).toBe(first + LEASE_FOR);

      await counterAt(theCounter(), () => first + LEASE_FOR - 1);
      await theCounter().count();
      expect(await leaseOf(room)).toBe(first + LEASE_FOR);
      await counterAt(theCounter(), () => first + LEASE_FOR);
      await theCounter().count();
      expect(await leaseOf(room)).toBeUndefined();
    } finally {
      await counterAt(theCounter(), () => Date.now());
    }
  });

  it("is asked again a minute later when it could not be told that a room stopped", async () => {
    const room = await create();
    const start = Date.now();
    await setClock(room, () => start);
    const owner = await ownerOf(room);
    await shared(owner, true);
    await setClock(room, () => start + RENEW_EVERY + 1000);
    const working = await runInDurableObject(stubOf(room), (instance: Room) => {
      const target = instance as unknown as { env: Record<string, unknown> };
      const kept = target.env;
      target.env = { ...kept, SHARING: { idFromName: (name: string) => name, get: () => ({ stopped: () => Promise.reject(new Error("unreachable")) }) } };
      return kept;
    });
    await shared(owner, false);
    await runDurableObjectAlarm(stubOf(room));
    const alarm = await runInDurableObject(stubOf(room), (_instance: Room, state) => state.storage.getAlarm());
    expect(alarm).toBeGreaterThan(start + RENEW_EVERY + 1000);

    await runInDurableObject(stubOf(room), (instance: Room) => {
      (instance as unknown as { env: Record<string, unknown> }).env = working;
    });
    await setClock(room, () => start + 2 * RENEW_EVERY + 1000);
    await runDurableObjectAlarm(stubOf(room));
    expect(await leaseOf(room)).toBeUndefined();
  });

  it("is read on a public address that answers the number alone, cached for a moment", async () => {
    const room = await create();
    await shared(await ownerOf(room), true);
    const response = await SELF.fetch(`${ORIGIN}/api/sharing`);
    expect(response.status).toBe(200);
    expect(response.headers.get("Content-Type")).toBe("application/json");
    expect(response.headers.get("Cache-Control")).toBe(`public, max-age=${COUNT_FOR / 1000}`);
    const body = await response.text();
    expect(body).toMatch(/^\d+$/);
    expect(JSON.parse(body)).toBeGreaterThanOrEqual(0);
    expect((await SELF.fetch(`${ORIGIN}/api/sharing`, { method: "POST" })).status).toBe(404);
  });
});
