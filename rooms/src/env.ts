import type { Room } from "./room";
import type { TurnBudget } from "./budget";
import type { SharingCount } from "./sharing";

export interface Env {
  ROOM: DurableObjectNamespace<Room>;
  BUDGET: DurableObjectNamespace<TurnBudget>;
  SHARING: DurableObjectNamespace<SharingCount>;
  ASSETS: Fetcher;
  ROOMS_SECRET?: string;
  TURN_KEY_ID?: string;
  TURN_KEY_API_TOKEN?: string;
  STUN_URL: string;
  TURN_CAP_GB: string;
  TURN_REVOKE_AT: string;
  UPDATE_SECONDS: string;
  KNOCK_SECONDS: string;
  IDLE_SECONDS: string;
  IDLE_WARNING_SECONDS: string;
  EMPTY_SECONDS: string;
  ICE_SERVERS: string;
  BOT_WEBHOOK_URL: string;
  DISCORD_CLIENT_ID?: string;
  DISCORD_CLIENT_SECRET?: string;
  DISCORD_REDIRECT_URI?: string;
  DISCORD_URL?: string;
  TEST_TOOLS?: string;
}

export function testTools(env: Env): boolean {
  return env.TEST_TOOLS === "1";
}

export function log(event: string, fields: Record<string, unknown> = {}): void {
  console.log(JSON.stringify({ event, ...fields }));
}
