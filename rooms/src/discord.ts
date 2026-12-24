import type { Env } from "./env";
import { ROOM_ID, type LoginClaims } from "./protocol";
import { base64url, seal, unseal } from "./token";

export interface Discord {
  id: string;
  secret: string;
  redirect: URL;
  base: string;
  signing: string;
}

export interface Ask {
  v: 1;
  room: string;
  nonce: string;
  exp: number;
  again?: true;
}

export type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

export const LOGIN_SECONDS = 900;
export const ASK_SECONDS = 600;
export const NONCE_COOKIE = "keiko-discord";

const START = "/auth/discord";

export function discordOf(env: Env): Discord | null {
  const { DISCORD_CLIENT_ID: id, DISCORD_CLIENT_SECRET: secret, DISCORD_REDIRECT_URI: redirect, ROOMS_SECRET: signing } = env;
  if (!id || !secret || !redirect || !signing) return null;

  try {
    return { id, secret, redirect: new URL(redirect), base: (env.DISCORD_URL || "https://discord.com").replace(/\/$/, ""), signing };
  } catch {
    return null;
  }
}

export async function startLogin(request: Request, env: Env, nowSeconds = Math.floor(Date.now() / 1000)): Promise<Response> {
  const discord = discordOf(env);
  const room = new URL(request.url).searchParams.get("room") ?? "";
  if (!discord || !ROOM_ID.test(room)) return new Response("Not found", { status: 404 });

  const home = discord.redirect;
  if ((request.headers.get("Host") ?? new URL(request.url).host) !== home.host) return moved(`${home.origin}${START}?room=${room}`);

  const nonce = base64url(crypto.getRandomValues(new Uint8Array(16)));
  const state = await seal(discord.signing, "state", { v: 1, room, nonce, exp: nowSeconds + ASK_SECONDS } satisfies Ask);
  return moved(authorizeUrl(discord, state, "none"), nonceCookie(home, nonce, ASK_SECONDS));
}

export async function finishLogin(request: Request, env: Env, fetcher: Fetcher = fetch, nowSeconds = Math.floor(Date.now() / 1000)): Promise<Response> {
  const discord = discordOf(env);
  if (!discord) return new Response("Not found", { status: 404 });

  const url = new URL(request.url);
  const opened = await unseal<Ask>(discord.signing, "state", url.searchParams.get("state") ?? "");
  if (!opened.ok || !opened.payload || !ROOM_ID.test(String(opened.payload.room))) return new Response("Bad request", { status: 400 });

  const ask = opened.payload;
  const back = `${discord.redirect.origin}/${ask.room}`;
  const forget = nonceCookie(discord.redirect, "", 0);
  if (!checkAsk(ask, cookieOf(request, NONCE_COOKIE), nowSeconds)) return moved(`${back}#discord=failed`, forget);

  const error = url.searchParams.get("error");
  if (error === "access_denied") return moved(back, forget);
  if (error && !ask.again) return moved(authorizeUrl(discord, await seal(discord.signing, "state", { ...ask, again: true }), null));

  const code = url.searchParams.get("code");
  const person = !error && code ? await whoIs(discord, code, fetcher) : null;
  if (!person) return moved(`${back}#discord=failed`, forget);

  const owner = await env.ROOM.get(env.ROOM.idFromName(ask.room)).ownedBy(person.sub).catch(() => false);
  const login: LoginClaims = { v: 1, room: ask.room, ...person, exp: nowSeconds + LOGIN_SECONDS, ...(owner ? { owner: true } : {}) };
  return moved(`${back}#discord=${await seal(discord.signing, "discord", login)}`, forget);
}

export function checkAsk(ask: Ask, nonce: string | null, nowSeconds: number): boolean {
  return ask.v === 1 && typeof ask.exp === "number" && nowSeconds < ask.exp && typeof ask.nonce === "string" && Boolean(nonce) && ask.nonce === nonce;
}

export async function checkLogin(secret: string, token: string, room: string, nowSeconds: number): Promise<LoginClaims | null> {
  const opened = await unseal<LoginClaims>(secret, "discord", token);
  if (!opened.ok || !opened.payload || typeof opened.payload !== "object") return null;

  const login = opened.payload;
  if (login.v !== 1 || login.room !== room || typeof login.exp !== "number" || nowSeconds >= login.exp) return null;
  if (typeof login.sub !== "string" || typeof login.name !== "string") return null;

  return { ...login, av: typeof login.av === "string" ? login.av : null };
}

async function whoIs(discord: Discord, code: string, fetcher: Fetcher): Promise<Pick<LoginClaims, "sub" | "name" | "av"> | null> {
  try {
    const granted = await fetcher(`${discord.base}/api/v10/oauth2/token`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: `Basic ${btoa(`${discord.id}:${discord.secret}`)}` },
      body: new URLSearchParams({ grant_type: "authorization_code", code, redirect_uri: discord.redirect.href }).toString(),
    });
    if (!granted.ok) return null;

    const { access_token: token } = (await granted.json()) as { access_token?: unknown };
    if (typeof token !== "string" || !token) return null;

    const answer = await fetcher(`${discord.base}/api/v10/users/@me`, { headers: { Authorization: `Bearer ${token}` } });
    if (!answer.ok) return null;

    const user = (await answer.json()) as { id?: unknown; username?: unknown; global_name?: unknown; avatar?: unknown };
    const name = [user.global_name, user.username].find((value) => typeof value === "string" && value.trim());
    if (typeof user.id !== "string" || typeof name !== "string") return null;

    return { sub: user.id, name, av: typeof user.avatar === "string" ? user.avatar : null };
  } catch {
    return null;
  }
}

function authorizeUrl(discord: Discord, state: string, prompt: "none" | null): string {
  const query = new URLSearchParams({ response_type: "code", client_id: discord.id, scope: "identify", state, redirect_uri: discord.redirect.href });
  if (prompt) query.set("prompt", prompt);
  return `${discord.base}/oauth2/authorize?${query}`;
}

function nonceCookie(home: URL, value: string, seconds: number): string {
  const secure = home.protocol === "https:" ? "; Secure" : "";
  return `${NONCE_COOKIE}=${value}; Path=${START}; Max-Age=${seconds}; HttpOnly; SameSite=Lax${secure}`;
}

function cookieOf(request: Request, name: string): string | null {
  for (const part of (request.headers.get("Cookie") ?? "").split(";")) {
    const [key, ...value] = part.trim().split("=");
    if (key === name) return value.join("=") || null;
  }
  return null;
}

function moved(location: string, cookie?: string): Response {
  const headers = new Headers({ Location: location, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" });
  if (cookie) headers.set("Set-Cookie", cookie);
  return new Response(null, { status: 302, headers });
}
