import { SELF, env } from "cloudflare:test";
import { describe, expect, it } from "vitest";
import { ASK_SECONDS, LOGIN_SECONDS, NONCE_COOKIE, checkAsk, checkLogin, discordOf, finishLogin, startLogin, type Ask, type Fetcher } from "../src/discord";
import type { Env } from "../src/env";
import { base64url, fromBase64url, seal } from "../src/token";
import { ORIGIN, OWNER_ID, SECRET, create, login, now, roomId, token } from "./helpers";
import vectors from "./vectors/token.json";

const CALLBACK = `${ORIGIN}/auth/discord/callback`;
const CONFIGURED: Env = {
  ...(env as Env),
  DISCORD_CLIENT_ID: "1300000000000000001",
  DISCORD_CLIENT_SECRET: "client-secret",
  DISCORD_REDIRECT_URI: CALLBACK,
  DISCORD_URL: "https://discord.test",
};
const BIA = { id: "1500000000000000005", username: "bia", global_name: "Bia Souza", avatar: "b".repeat(32), email: "bia@example.com", verified: true };

interface Call {
  url: string;
  method: string;
  authorization: string;
  body: string;
}

function fakeDiscord(user: Record<string, unknown> = BIA, refuse = false): { fetcher: Fetcher; calls: Call[] } {
  const calls: Call[] = [];
  const fetcher: Fetcher = async (url, init = {}) => {
    const headers = new Headers(init.headers);
    calls.push({ url, method: init.method ?? "GET", authorization: headers.get("Authorization") ?? "", body: String(init.body ?? "") });
    if (url === "https://discord.test/api/v10/oauth2/token") {
      const form = new URLSearchParams(String(init.body));
      const granted = !refuse && form.get("code") === "the-code" && headers.get("Authorization") === `Basic ${btoa("1300000000000000001:client-secret")}`;
      return granted ? Response.json({ access_token: "the-token", token_type: "Bearer" }) : Response.json({ error: "invalid_grant" }, { status: 400 });
    }
    if (url === "https://discord.test/api/v10/users/@me" && headers.get("Authorization") === "Bearer the-token") return Response.json(user);
    return new Response(null, { status: 401 });
  };
  return { fetcher, calls };
}

async function started(room: string, at = now()): Promise<{ authorize: URL; state: string; nonce: string; cookie: string }> {
  const response = await startLogin(new Request(`${ORIGIN}/auth/discord?room=${room}`), CONFIGURED, at);
  const cookie = response.headers.get("Set-Cookie") ?? "";
  const authorize = new URL(response.headers.get("Location") ?? "");
  return { authorize, state: authorize.searchParams.get("state") ?? "", nonce: cookie.split(";")[0]!.split("=")[1] ?? "", cookie };
}

function back(params: Record<string, string>, nonce: string | null): Request {
  return new Request(`${CALLBACK}?${new URLSearchParams(params)}`, { headers: nonce === null ? {} : { Cookie: `theme=dark; ${NONCE_COOKIE}=${nonce}` } });
}

function payloadOf(sealed: string): Record<string, unknown> {
  return JSON.parse(new TextDecoder().decode(fromBase64url(sealed.split(".")[0]!)));
}

function sessionOf(response: Response): Record<string, unknown> {
  const location = new URL(response.headers.get("Location") ?? "");
  return payloadOf(new URLSearchParams(location.hash.slice(1)).get("discord") ?? "");
}

describe("signing in with Discord", () => {
  it("sends the visitor to Discord's authorize page with the app's id, identify alone, prompt none and a state, and keeps the nonce in an HttpOnly cookie", async () => {
    const room = await create();
    const { authorize, state, nonce, cookie } = await started(room);
    expect(`${authorize.origin}${authorize.pathname}`).toBe("https://discord.test/oauth2/authorize");
    expect(Object.fromEntries(authorize.searchParams)).toEqual({
      response_type: "code",
      client_id: "1300000000000000001",
      scope: "identify",
      state,
      redirect_uri: CALLBACK,
      prompt: "none",
    });
    expect(payloadOf(state)).toMatchObject({ room, nonce });
    expect(cookie).toBe(`${NONCE_COOKIE}=${nonce}; Path=/auth/discord; Max-Age=${ASK_SECONDS}; HttpOnly; SameSite=Lax`);
  });

  it("marks the cookie Secure when the redirect is https", async () => {
    const response = await startLogin(new Request("https://tela.keikobot.com/auth/discord?room=k7fq2m6xwd3p"), {
      ...CONFIGURED,
      DISCORD_REDIRECT_URI: "https://tela.keikobot.com/auth/discord/callback",
    });
    expect(response.headers.get("Set-Cookie")).toMatch(/; HttpOnly; SameSite=Lax; Secure$/);
  });

  it("moves a visitor on another host to the redirect's host first, so the cookie and the callback share one host", async () => {
    const response = await startLogin(new Request("https://keiko-rooms.example.workers.dev/auth/discord?room=k7fq2m6xwd3p"), {
      ...CONFIGURED,
      DISCORD_REDIRECT_URI: "https://tela.keikobot.com/auth/discord/callback",
    });
    expect(response.headers.get("Location")).toBe("https://tela.keikobot.com/auth/discord?room=k7fq2m6xwd3p");
    expect(response.headers.get("Set-Cookie")).toBeNull();
  });

  it.each(["DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_REDIRECT_URI"] as const)("is off without %s, so the page shows no button", async (missing) => {
    const partial = { ...CONFIGURED, [missing]: "" };
    expect(discordOf(partial)).toBeNull();
    expect((await startLogin(new Request(`${ORIGIN}/auth/discord?room=k7fq2m6xwd3p`), partial)).status).toBe(404);
    expect((await finishLogin(new Request(`${CALLBACK}?code=x&state=y`), partial)).status).toBe(404);
  });

  it("is off on a service without the Discord config, and says so on the room's face", async () => {
    const room = await create();
    expect(((await (await SELF.fetch(`${ORIGIN}/api/rooms/${room}`)).json()) as { discord: boolean }).discord).toBe(false);
    expect((await SELF.fetch(`${ORIGIN}/auth/discord?room=${room}`, { redirect: "manual" })).status).toBe(404);
    expect((await SELF.fetch(`${ORIGIN}/auth/discord/callback?code=x&state=y`, { redirect: "manual" })).status).toBe(404);
  });

  it("refuses a room address that is not a room", async () => {
    expect((await startLogin(new Request(`${ORIGIN}/auth/discord?room=../admin`), CONFIGURED)).status).toBe(404);
  });
});

describe("the state", () => {
  const ask: Ask = { v: 1, room: "k7fq2m6xwd3p", nonce: "n0nce", exp: 1_000 };

  it("holds for the visitor whose cookie carries its nonce, until it expires", () => {
    expect(checkAsk(ask, "n0nce", 999)).toBe(true);
    expect(checkAsk(ask, "n0nce", 1_000)).toBe(false);
    expect(checkAsk(ask, "another-visitor", 999)).toBe(false);
    expect(checkAsk(ask, null, 999)).toBe(false);
  });

  it("turns away a callback from another visitor's browser, before any call to Discord", async () => {
    const room = await create();
    const { state } = await started(room);
    const discord = fakeDiscord();
    for (const nonce of ["another-visitor", null]) {
      const response = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, discord.fetcher);
      expect(response.headers.get("Location")).toBe(`${ORIGIN}/${room}#discord=failed`);
    }
    expect(discord.calls).toEqual([]);
  });

  it("turns away a state that expired", async () => {
    const room = await create();
    const { state, nonce } = await started(room, now() - ASK_SECONDS - 1);
    const response = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, fakeDiscord().fetcher);
    expect(response.headers.get("Location")).toBe(`${ORIGIN}/${room}#discord=failed`);
  });

  it("answers 400 to a state the service did not sign", async () => {
    const forged = await seal("another-secret", "state", { v: 1, room: "k7fq2m6xwd3p", nonce: "n0nce", exp: now() + 60 });
    expect((await finishLogin(back({ code: "the-code", state: forged }, "n0nce"), CONFIGURED)).status).toBe(400);
    expect((await finishLogin(back({ code: "the-code", state: "nonsense" }, "n0nce"), CONFIGURED)).status).toBe(400);
  });
});

describe("the code exchange", () => {
  it("trades the code with the client secret, reads /users/@me with the token and hands the room a session in the fragment", async () => {
    const room = await create();
    const at = now();
    const { state, nonce } = await started(room, at);
    const discord = fakeDiscord();
    const response = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, discord.fetcher, at);

    expect(discord.calls.map((call) => `${call.method} ${call.url} ${call.authorization}`)).toEqual([
      `POST https://discord.test/api/v10/oauth2/token Basic ${btoa("1300000000000000001:client-secret")}`,
      "GET https://discord.test/api/v10/users/@me Bearer the-token",
    ]);
    expect(Object.fromEntries(new URLSearchParams(discord.calls[0]!.body))).toEqual({ grant_type: "authorization_code", code: "the-code", redirect_uri: CALLBACK });
    expect(response.status).toBe(302);
    expect(response.headers.get("Location")).toMatch(new RegExp(`^${ORIGIN}/${room}#discord=[\\w-]+\\.[\\w-]+$`));
    expect(response.headers.get("Set-Cookie")).toContain(`${NONCE_COOKIE}=; Path=/auth/discord; Max-Age=0`);
    expect(sessionOf(response)).toEqual({ v: 1, room, sub: BIA.id, name: "Bia Souza", av: BIA.avatar, exp: at + LOGIN_SECONDS });
  });

  it("marks the session as the room's owner's only when the account that signed in owns the room, never with the owner's id", async () => {
    const room = await create();
    const at = now();
    const signIn = async (where: string, user: Record<string, unknown>) => {
      const { state, nonce } = await started(where, at);
      return sessionOf(await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, fakeDiscord(user).fetcher, at));
    };

    expect(await signIn(room, { ...BIA, id: OWNER_ID, global_name: "Ana Souza" })).toEqual({
      v: 1,
      room,
      sub: OWNER_ID,
      name: "Ana Souza",
      av: BIA.avatar,
      exp: at + LOGIN_SECONDS,
      owner: true,
    });
    expect(await signIn(room, BIA)).not.toHaveProperty("owner");
    expect(await signIn(roomId(), { ...BIA, id: OWNER_ID })).not.toHaveProperty("owner");
  });

  it("keeps the username when there is no display name, and no picture when there is none", async () => {
    const room = await create();
    const { state, nonce } = await started(room);
    const response = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, fakeDiscord({ id: BIA.id, username: "bia", global_name: null, avatar: null }).fetcher);
    expect(sessionOf(response)).toMatchObject({ name: "bia", av: null });
  });

  it("sends the person back to the room with a failure when Discord refuses the code or cannot be reached", async () => {
    const room = await create();
    const { state, nonce } = await started(room);
    const refused = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, fakeDiscord(BIA, true).fetcher);
    expect(refused.headers.get("Location")).toBe(`${ORIGIN}/${room}#discord=failed`);
    const offline = await finishLogin(back({ code: "the-code", state }, nonce), CONFIGURED, () => Promise.reject(new Error("offline")));
    expect(offline.headers.get("Location")).toBe(`${ORIGIN}/${room}#discord=failed`);
  });

  it("takes a cancel on Discord's screen back to the join screen quietly", async () => {
    const room = await create();
    const { state, nonce } = await started(room);
    const discord = fakeDiscord();
    const response = await finishLogin(back({ error: "access_denied", state }, nonce), CONFIGURED, discord.fetcher);
    expect(response.headers.get("Location")).toBe(`${ORIGIN}/${room}`);
    expect(discord.calls).toEqual([]);
  });

  it("asks once more with the consent screen when Discord will not skip it", async () => {
    const room = await create();
    const { state, nonce } = await started(room);
    const again = await finishLogin(back({ error: "consent_required", state }, nonce), CONFIGURED);
    const authorize = new URL(again.headers.get("Location") ?? "");
    expect(authorize.pathname).toBe("/oauth2/authorize");
    expect(authorize.searchParams.has("prompt")).toBe(false);
    const second = authorize.searchParams.get("state")!;
    expect(payloadOf(second)).toMatchObject({ room, nonce, again: true });

    const given = await finishLogin(back({ error: "consent_required", state: second }, nonce), CONFIGURED);
    expect(given.headers.get("Location")).toBe(`${ORIGIN}/${room}#discord=failed`);
  });
});

describe("the session", () => {
  it.each(vectors.logins)("is sealed byte for byte as the shared vector the bot also signs, for $claims.name", async (vector) => {
    expect(await seal(vectors.secret, "discord", vector.claims)).toBe(vector.token);
    expect(await checkLogin(vectors.secret, vector.token, vector.claims.room, vector.claims.exp - 1)).toEqual(vector.claims);
  });

  it("holds for its room until it expires", async () => {
    const at = now();
    const session = await login("k7fq2m6xwd3p", BIA.id, "Bia", { av: BIA.avatar, exp: at + 60 });
    expect(await checkLogin(SECRET, session, "k7fq2m6xwd3p", at)).toMatchObject({ sub: BIA.id, name: "Bia", av: BIA.avatar });
    expect(await checkLogin(SECRET, session, "k7fq2m6xwd3p", at + 60)).toBeNull();
    expect(await checkLogin(SECRET, session, "zzzzzzzzzzzz", at)).toBeNull();
  });

  it("is never a personal link, and a personal link is never a session", async () => {
    const personal = await token("k7fq2m6xwd3p", "guest", BIA.id, "Bia");
    expect(await checkLogin(SECRET, personal, "k7fq2m6xwd3p", now())).toBeNull();
    const session = await login("k7fq2m6xwd3p", BIA.id, "Bia");
    expect(await checkLogin(SECRET, `${session.slice(0, -2)}AA`, "k7fq2m6xwd3p", now())).toBeNull();
    expect(await checkLogin("another-secret", session, "k7fq2m6xwd3p", now())).toBeNull();
  });

  it("cannot be marked as the owner's by editing it, nor by signing it with another secret", async () => {
    const session = await login("k7fq2m6xwd3p", BIA.id, "Bia");
    const marked = base64url(new TextEncoder().encode(JSON.stringify({ ...payloadOf(session), owner: true })));
    expect(await checkLogin(SECRET, `${marked}.${session.split(".")[1]}`, "k7fq2m6xwd3p", now())).toBeNull();
    const elsewhere = await seal("another-secret", "discord", { ...payloadOf(session), sub: OWNER_ID, owner: true });
    expect(await checkLogin(SECRET, elsewhere, "k7fq2m6xwd3p", now())).toBeNull();
  });
});
