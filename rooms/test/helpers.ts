import { SELF, env, runInDurableObject } from "cloudflare:test";
import { vi } from "vitest";
import type { LoginClaims } from "../src/protocol";
import type { Room } from "../src/room";
import { sign } from "../src/report";
import { seal, type Claims } from "../src/token";

export const SECRET = "local-dev-only";
export const ORIGIN = "http://rooms.test";
export const OWNER_ID = "1400000000000000004";

type Message = Record<string, any>;

export function roomId(): string {
  const alphabet = "abcdefghijklmnopqrstuvwxyz234567";
  return [...crypto.getRandomValues(new Uint8Array(12))].map((byte) => alphabet[byte % 32]).join("");
}

export function now(): number {
  return Math.floor(Date.now() / 1000);
}

export async function admin(body: Record<string, unknown>, options: { secret?: string; timestamp?: number } = {}): Promise<Response> {
  const raw = JSON.stringify(body);
  const timestamp = String(options.timestamp ?? now());
  return SELF.fetch(`${ORIGIN}/api/admin`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Keiko-Rooms-Timestamp": timestamp,
      "Keiko-Rooms-Signature": await sign(options.secret ?? SECRET, timestamp, raw),
    },
    body: raw,
  });
}

export function createBody(room: string, overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    op: "create",
    room,
    owner: { id: OWNER_ID, name: "Ana" },
    server: { name: "Toca do Keiko", icon: null },
    g: "1100000000000000002",
    ch: "1200000000000000003",
    lc: "pt-br",
    plan: "free",
    limits: { viewers: 10, quality: "1080p60", hours: 6 },
    expires_at: now() + 6 * 3600,
    password: null,
    access: "approval",
    ...overrides,
  };
}

export async function create(overrides: Record<string, unknown> = {}): Promise<string> {
  const room = roomId();
  const response = await admin(createBody(room, overrides));
  if (response.status !== 201) throw new Error(`create answered ${response.status}: ${await response.text()}`);
  return room;
}

export function mintToken(secret: string, claims: Claims): Promise<string> {
  return seal(secret, "room", claims);
}

export function token(room: string, role: "owner" | "guest", sub: string, name: string, extra: Partial<Claims> = {}): Promise<string> {
  return mintToken(SECRET, { v: 1, room, role, sub, name, iat: now(), exp: now() + 7 * 3600, ...extra } as Claims);
}

export function login(room: string, sub: string, name: string, extra: Partial<LoginClaims> = {}): Promise<string> {
  return seal(SECRET, "discord", { v: 1, room, sub, name, av: null, exp: now() + 900, ...extra } satisfies LoginClaims);
}

export function stubOf(room: string) {
  return env.ROOM.get(env.ROOM.idFromName(room));
}

export async function setClock(room: string, at: () => number, silent?: string[]): Promise<void> {
  await runInDurableObject(stubOf(room), (instance: Room) => {
    instance.clock = at;
    instance.pinged = (ws) => (silent?.includes((ws.deserializeAttachment() as { name?: string }).name ?? "") ? 0 : at());
  });
}

export class Client {
  messages: Message[] = [];
  closed: Promise<number>;
  private waiters: Array<() => void> = [];

  private constructor(readonly ws: WebSocket) {
    ws.addEventListener("message", (event) => {
      this.messages.push(JSON.parse(event.data as string));
      for (const wake of this.waiters.splice(0)) wake();
    });
    this.closed = new Promise((resolve) => ws.addEventListener("close", (event) => resolve(event.code)));
  }

  static async open(room: string, headers: Record<string, string> = { Origin: ORIGIN }): Promise<Client> {
    const response = await SELF.fetch(`${ORIGIN}/api/rooms/${room}/socket`, { headers: { Upgrade: "websocket", ...headers } });
    if (!response.webSocket) throw new Error(`no socket: ${response.status}`);
    response.webSocket.accept();
    return new Client(response.webSocket);
  }

  static async join(room: string, join: Message): Promise<Client> {
    const client = await Client.open(room);
    client.send({ t: "join", ...join });
    return client;
  }

  send(message: Message): void {
    this.ws.send(JSON.stringify(message));
  }

  async next(type: string, timeout = 3000): Promise<Message> {
    const deadline = Date.now() + timeout;
    for (;;) {
      const index = this.messages.findIndex((message) => message.t === type);
      if (index >= 0) return this.messages.splice(index, 1)[0]!;
      if (Date.now() > deadline) throw new Error(`no ${type} in ${JSON.stringify(this.messages)}`);
      await new Promise<void>((resolve) => {
        this.waiters.push(resolve);
        setTimeout(resolve, 50);
      });
    }
  }

  has(type: string): boolean {
    return this.messages.some((message) => message.t === type);
  }

  async settle(): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}

export async function ownerOf(room: string): Promise<Client> {
  const owner = await Client.join(room, { token: await token(room, "owner", OWNER_ID, "Ana") });
  await owner.next("welcome");
  return owner;
}

export async function guestOf(room: string, sub: string, name: string): Promise<Client> {
  const guest = await Client.join(room, { token: await token(room, "guest", sub, name) });
  await guest.next("welcome");
  return guest;
}

export interface Recorded {
  url: string;
  timestamp: string;
  signature: string;
  body: Record<string, any>;
  raw: string;
}

export function recordFetches(status: (url: string, room?: string) => number = () => 200): Recorded[] {
  const recorded: Recorded[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input instanceof Request ? input.url : input);
    const headers = new Headers(init?.headers);
    const raw = typeof init?.body === "string" ? init.body : "";
    const body = raw ? JSON.parse(raw) : {};
    recorded.push({
      url,
      timestamp: headers.get("Keiko-Rooms-Timestamp") ?? "",
      signature: headers.get("Keiko-Rooms-Signature") ?? "",
      body,
      raw,
    });
    return new Response(null, { status: status(url, body.room) });
  });
  return recorded;
}

export function reportsOf(recorded: Recorded[], room: string, event?: string): Recorded[] {
  return recorded.filter((entry) => entry.url.endsWith("/v1/webhooks/rooms") && entry.body.room === room && (!event || entry.body.event === event));
}
