import { SELF, env } from "cloudflare:test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { admin as adminRoute } from "../src/admin";
import type { Env } from "../src/env";
import { ORIGIN, OWNER_ID, admin, create, createBody, now, recordFetches, roomId } from "./helpers";
import plans from "./vectors/limits.json";

beforeEach(() => {
  recordFetches();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the admin API", () => {
  it("refuses an unsigned call, a wrong secret and a stale clock", async () => {
    const room = roomId();
    const unsigned = await SELF.fetch(`${ORIGIN}/api/admin`, { method: "POST", body: JSON.stringify(createBody(room)) });
    expect(unsigned.status).toBe(403);
    expect((await admin(createBody(room), { secret: "wrong" })).status).toBe(403);
    expect((await admin(createBody(room), { timestamp: now() - 301 })).status).toBe(403);
  });

  it("answers 503 when the service has no secret", async () => {
    const request = new Request(`${ORIGIN}/api/admin`, { method: "POST", body: "{}" });
    const response = await adminRoute(request, { ...env, ROOMS_SECRET: undefined } as unknown as Env);
    expect(response.status).toBe(503);
  });

  it("creates a room once and answers 409 to the second create", async () => {
    const room = roomId();
    const first = await admin(createBody(room));
    expect(first.status).toBe(201);
    expect((await admin(createBody(room))).status).toBe(409);
  });

  it.each([
    ["the open access that no longer exists", { access: "open" }],
    ["more seats than the free plan", { seats: 25 }],
    ["unlimited seats on the free plan", { seats: null }],
    ["an expiry past the plan's six hours", { expires_at: now() + 6 * 3600 + 600 }],
    ["no expiry on the free plan", { expires_at: null }],
  ])("refuses with 422 %s", async (_label, overrides) => {
    expect((await admin(createBody(roomId(), overrides))).status).toBe(422);
  });

  it("refuses a malformed create with 400", async () => {
    expect((await admin(createBody(roomId(), { owner: { id: "ana", name: "Ana" } }))).status).toBe(400);
    expect((await admin({ op: "create", room: "NOT-A-ROOM" })).status).toBe(400);
  });

  it("opens a room for an owner whose Discord name has nothing anyone can see", async () => {
    const room = roomId();
    const response = await admin(createBody(room, { owner: { id: OWNER_ID, name: "\u3164\u3164" } }));
    expect(response.status).toBe(201);
    const face = (await (await SELF.fetch(`${ORIGIN}/api/rooms/${room}`)).json()) as { room: { owner: string } };
    expect(face.room.owner).toBe("Discord");
  });

  it("opens a premium room with unlimited seats and no expiry", async () => {
    const room = roomId();
    const response = await admin(
      createBody(room, { plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null, seats: null }),
    );
    expect(response.status).toBe(201);
    expect(await response.json()).toMatchObject({ seats: null, expires_at: null, plan: "premium" });
  });

  it.each(Object.entries(plans))("opens a %s room with the limits the bot sends and starts it at their best quality up to 1080p at 60 fps", async (plan, limits) => {
    const room = roomId();
    const body = createBody(room, { plan, limits, expires_at: limits.hours === null ? null : now() + limits.hours * 3600 });
    const response = await admin(body);
    expect(response.status).toBe(201);
    expect(((await response.json()) as { limits: unknown }).limits).toEqual(limits);
    const face = (await (await SELF.fetch(`${ORIGIN}/api/rooms/${room}`)).json()) as { room: { quality: string } };
    expect(face.room.quality).toBe(plan === "free" ? limits.quality : "1080p60");
  });

  it("defaults to approval, ten seats and no subject", async () => {
    const room = roomId();
    const body = createBody(room);
    delete body.access;
    const response = await admin(body);
    expect(await response.json()).toMatchObject({ access: "approval", seats: 10, subject: null });
  });

  it("never returns the password, only that there is one", async () => {
    const room = await create({ password: "pipoca" });
    const got = await admin({ op: "get", room });
    const text = await got.text();
    expect(JSON.parse(text)).toMatchObject({ password: true });
    expect(text).not.toContain("pipoca");
    expect(text).not.toContain("salt");
  });

  it("updates seats, subject and access, and refuses past the plan", async () => {
    const room = await create();
    const updated = await admin({
      op: "update",
      room,
      seats: 5,
      subject: "Noite de jogo",
      access: "invite",
      invitees: { users: ["1500000000000000005"], roles: [] },
    });
    expect(updated.status).toBe(200);
    expect(await updated.json()).toMatchObject({
      seats: 5,
      subject: "Noite de jogo",
      access: "invite",
    });
    expect((await admin({ op: "update", room, seats: 11 })).status).toBe(422);
    expect((await admin({ op: "update", room, expires_at: now() + 7 * 3600 })).status).toBe(422);
  });

  it("passes over the card an older bot still sends, whatever it holds, and saves the rest", async () => {
    const room = await create();
    for (const card of [{ channel: "1200000000000000003", message: "1318000000000000001" }, "no card"]) {
      const updated = await admin({ op: "update", room, subject: "Filme", card });
      expect(updated.status).toBe(200);
      const answer = (await updated.json()) as Record<string, unknown>;
      expect(answer.subject).toBe("Filme");
      expect(answer).not.toHaveProperty("card");
    }
  });

  it("takes everyone the owner picks, past the hundredth", async () => {
    const room = await create({ access: "invite" });
    const users = Array.from({ length: 1000 }, (_, at) => String(1500000000000000000n + BigInt(at)));
    const updated = await admin({ op: "update", room, invitees: { users, roles: [] } });
    expect(updated.status).toBe(200);
    expect(((await updated.json()) as { invitees: { users: string[] } }).invitees.users).toEqual(users);
  });

  it("adds one person to the picks with invite, so two yeses at once keep both and nobody is there twice", async () => {
    const [ana, bia, caio] = ["1500000000000000004", "1500000000000000005", "1600000000000000006"] as const;
    const room = await create({ access: "invite", invitees: { users: [ana], roles: ["1700000000000000001"] } });
    const answers = await Promise.all([bia, caio, bia].map((invite) => admin({ op: "update", room, invite })));
    expect(answers.map(({ status }) => status)).toEqual([200, 200, 200]);
    const got = (await (await admin({ op: "get", room })).json()) as { invitees: { users: string[]; roles: string[] } };
    expect(got.invitees.roles).toEqual(["1700000000000000001"]);
    expect([...got.invitees.users].sort()).toEqual([ana, bia, caio]);

    const both = await admin({ op: "update", room, invite: caio, invitees: { users: [bia], roles: [] } });
    expect(await both.json()).toMatchObject({ access: "invite", invitees: { users: [bia, caio], roles: [] } });
  });

  it.each([["ana"], [""], [15], [null], [["1500000000000000005"]]])("refuses with 400 an invite that is no Discord id (%j), and changes nothing", async (invite) => {
    const room = await create();
    const refused = await admin({ op: "update", room, subject: "Filme", invite });
    expect(refused.status).toBe(400);
    expect(await refused.json()).toEqual({ error: "bad_value" });
    expect(await (await admin({ op: "get", room })).json()).toMatchObject({ subject: null, invitees: { users: [], roles: [] } });
  });

  it("clears the subject and the password with null", async () => {
    const room = await create({ password: "pipoca", subject: "Raide" });
    const updated = await admin({ op: "update", room, password: null, subject: null });
    expect(await updated.json()).toMatchObject({ password: false, subject: null });
  });

  it("answers 404 to a room that never existed or is over", async () => {
    expect((await admin({ op: "get", room: roomId() })).status).toBe(404);
    const room = await create();
    expect((await admin({ op: "end", room })).status).toBe(200);
    expect((await admin({ op: "end", room })).status).toBe(200);
    expect((await admin({ op: "get", room })).status).toBe(404);
    expect((await admin({ op: "update", room, subject: "x" })).status).toBe(404);
  });

  it("shows a room's public face without secrets, and 404 for an unknown one", async () => {
    const room = await create({ password: "pipoca", subject: "Raide", server: { name: "Toca", icon: "a".repeat(32) } });
    const face = await SELF.fetch(`${ORIGIN}/api/rooms/${room}`);
    const text = await face.text();
    expect(JSON.parse(text)).toMatchObject({
      over: null,
      room: { owner: "Ana", subject: "Raide", password: true, server: { name: "Toca" } },
    });
    expect(JSON.parse(text).room.server.icon).toContain("cdn.discordapp.com/icons/1100000000000000002/");
    expect(text).not.toContain("pipoca");
    expect((await SELF.fetch(`${ORIGIN}/api/rooms/${roomId()}`)).status).toBe(404);
  });

  it("answers the health check and 404 for unknown API paths", async () => {
    expect(await (await SELF.fetch(`${ORIGIN}/healthz`)).text()).toBe("ok");
    expect((await SELF.fetch(`${ORIGIN}/api/nothing`)).status).toBe(404);
  });

  it("opens a socket only for an upgrade from the page's own origin", async () => {
    const room = await create();
    const url = `${ORIGIN}/api/rooms/${room}/socket`;
    expect((await SELF.fetch(url)).status).toBe(426);
    expect((await SELF.fetch(url, { headers: { Upgrade: "websocket" } })).status).toBe(403);
    expect((await SELF.fetch(url, { headers: { Upgrade: "websocket", Origin: "http://evil.test" } })).status).toBe(403);
    const ok = await SELF.fetch(url, { headers: { Upgrade: "websocket", Origin: ORIGIN } });
    expect(ok.status).toBe(101);
    ok.webSocket?.accept();
    ok.webSocket?.close();
  });
});
