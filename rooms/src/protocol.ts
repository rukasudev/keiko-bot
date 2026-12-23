export type Access = "approval" | "invite";
export type Plan = "free" | "premium";
export type Locale = "pt-br" | "en-us";
export type Role = "owner" | "guest";
export type Quality = "720p60" | "1080p30" | "1080p60" | "1440p30";
export const QUALITIES: Quality[] = ["720p60", "1080p30", "1080p60", "1440p30"];
export const above = (quality: Quality, cap: Quality): boolean => QUALITIES.indexOf(quality) > QUALITIES.indexOf(cap);
export type EndReason = "expired" | "owner" | "replaced" | "idle";

export const ROOM_ID = /^[a-z2-7]{12}$/;
export const SNOWFLAKE = /^\d{1,20}$/;
export const DISCORD_HASH = /^(a_)?[0-9a-f]{32}$/;
export const NAME_MAX = 32;
export const SUBJECT_MAX = 80;
export const CHAT_MAX = 500;
export const PASSWORD_MAX = 64;
export const MAX_ASKS = 3;

export interface Limits {
  viewers: number | null;
  quality: Quality;
  hours: number | null;
}

export interface Person {
  peer: string;
  name: string;
  role: Role;
  avatar: string | null;
  since: number;
}

export interface Knocker {
  ticket: string;
  name: string;
  avatar: string | null;
  since: number;
}

export type FeedKind = "chat" | "joined" | "left" | "removed" | "sharing" | "paused";

export interface FeedItem {
  id: number;
  kind: FeedKind;
  name: string;
  at: number;
  peer?: string;
  text?: string;
  avatar?: string;
}

export interface PublicSettings {
  subject: string | null;
  access: Access;
  seats: number | null;
  quality: Quality;
  password: boolean;
  expires_at: number | null;
}

export interface RoomFace extends PublicSettings {
  owner: string;
  server: { name: string; icon: string | null };
  plan: Plan;
  limits: Limits;
  lc: Locale;
}

export type RefusalReason =
  | "invite_only"
  | "wrong_password"
  | "slow_down"
  | "bad_name"
  | "bad_link"
  | "bad_login"
  | "ask"
  | "no_asks"
  | "full";

export type SettingsError = "bad_value" | "premium" | "past_plan";

export type ClientMessage =
  | { t: "join"; token?: string; discord?: string; name?: string; password?: string; key?: string; quiet?: boolean }
  | { t: "cancel" }
  | { t: "chat"; text: string }
  | { t: "signal"; to: string; data: unknown }
  | { t: "sharing"; on: boolean }
  | { t: "admit"; ticket: string; allow: boolean }
  | { t: "remove"; peer: string }
  | {
      t: "settings";
      password?: string | null;
      access?: Access;
      seats?: number | null;
      quality?: Quality;
      subject?: string | null;
    }
  | { t: "end" }
  | { t: "keep" }
  | { t: "test-idle" }
  | { t: "relay"; peer: string; bytes: number };

export type ServerMessage =
  | { t: "lobby"; room: RoomFace; over: EndReason | null }
  | { t: "gone" }
  | {
      t: "welcome";
      you: string;
      key?: string;
      token?: string;
      role: Role;
      room: RoomFace;
      sharing: boolean;
      roster: Person[];
      waiting: Knocker[];
      feed: FeedItem[];
      now: number;
    }
  | { t: "ice"; servers: RTCIceServerLike[] }
  | { t: "roster"; people: Person[] }
  | { t: "peer-joined"; peer: string }
  | { t: "peer-left"; peer: string }
  | { t: "signal"; from: string; data: unknown }
  | { t: "sharing"; on: boolean }
  | ({ t: "knock"; back?: true } & Knocker)
  | { t: "knock-left"; ticket: string }
  | { t: "waiting"; ticket: string; key: string }
  | { t: "refused"; reason: RefusalReason; retry_in?: number }
  | { t: "denied"; last: boolean }
  | { t: "removed" }
  | { t: "unanswered" }
  | { t: "replaced" }
  | { t: "settings"; room: RoomFace }
  | { t: "saved" }
  | { t: "settings-error"; code: SettingsError }
  | { t: "full"; ticket: string }
  | { t: "feed"; item: FeedItem }
  | { t: "idle"; closes_at: number | null }
  | { t: "over"; reason: EndReason };

export interface LoginClaims {
  v: 1;
  room: string;
  sub: string;
  name: string;
  av: string | null;
  exp: number;
  owner?: true;
}

export interface RTCIceServerLike {
  urls: string | string[];
  username?: string;
  credential?: string;
}

export const CLOSE = {
  over: 4000,
  badLink: 4003,
  gone: 4004,
  replaced: 4005,
  denied: 4006,
  removed: 4007,
  noJoin: 4008,
  refused: 4009,
  unanswered: 4010,
  inviteOnly: 4011,
  silent: 4012,
} as const;

export function avatarUrl(sub: string, av: string | null): string | null {
  if (!av || !DISCORD_HASH.test(av) || !SNOWFLAKE.test(sub)) return null;

  return `https://cdn.discordapp.com/avatars/${sub}/${av}.png?size=64`;
}

export function randomId(length: number): string {
  const alphabet = "abcdefghijklmnopqrstuvwxyz234567";
  const bytes = crypto.getRandomValues(new Uint8Array(length));
  return [...bytes].map((byte) => alphabet[byte % 32]).join("");
}
