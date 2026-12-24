import type { RTCIceServerLike } from "./protocol";

export const TURN_API = "https://rtc.live.cloudflare.com/v1/turn/keys";
export const MAX_TTL_SECONDS = 86_400;
const ANSWER_WITHIN = 5_000;
const REVOKED_AT_ONCE = 6;

export interface TurnKey {
  id: string;
  token: string;
}

export interface Minted {
  servers: RTCIceServerLike[];
  username: string | null;
  seconds: number;
}

export interface Credential {
  username: string;
  until: number;
}

export async function mint(key: TurnKey, ttlSeconds: number): Promise<Minted | null> {
  const ttl = Math.max(60, Math.min(MAX_TTL_SECONDS, Math.floor(ttlSeconds)));
  try {
    const response = await fetch(`${TURN_API}/${key.id}/credentials/generate-ice-servers`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key.token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ ttl }),
      signal: AbortSignal.timeout(ANSWER_WITHIN),
    });
    if (!response.ok) {
      console.log(JSON.stringify({ event: "turn.mint_failed", status: response.status }));
      return null;
    }
    const answer = (await response.json()) as { iceServers?: RTCIceServerLike[] };
    const servers = answer.iceServers ?? [];
    const username = servers.find((server) => server.username)?.username ?? null;
    return { servers, username, seconds: ttl };
  } catch {
    console.log(JSON.stringify({ event: "turn.mint_failed", status: 0 }));
    return null;
  }
}

export async function revokeAll(key: TurnKey, credentials: Credential[]): Promise<number> {
  let failed = 0;
  for (let from = 0; from < credentials.length; from += REVOKED_AT_ONCE) {
    const answers = await Promise.all(credentials.slice(from, from + REVOKED_AT_ONCE).map(({ username }) => revoke(key, username)));
    failed += answers.filter((done) => !done).length;
  }
  return failed;
}

async function revoke(key: TurnKey, username: string): Promise<boolean> {
  try {
    const response = await fetch(`${TURN_API}/${key.id}/credentials/${encodeURIComponent(username)}/revoke`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key.token}` },
      signal: AbortSignal.timeout(ANSWER_WITHIN),
    });
    await response.body?.cancel();
    return response.ok;
  } catch {
    return false;
  }
}

export function kept(credentials: Credential[], added: Credential, now: number): Credential[] {
  const live = [...credentials, added].filter(({ until }) => until > now);
  return [...new Map(live.map((credential) => [credential.username, credential])).values()];
}

export function turnKey(env: { TURN_KEY_ID?: string; TURN_KEY_API_TOKEN?: string }): TurnKey | null {
  if (!env.TURN_KEY_ID || !env.TURN_KEY_API_TOKEN) return null;

  return { id: env.TURN_KEY_ID, token: env.TURN_KEY_API_TOKEN };
}
