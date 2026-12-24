import { DurableObject } from "cloudflare:workers";
import { checkLogin } from "./discord";
import { log, testTools, type Env } from "./env";
import { Guests, newKey, type Ask, type Face, type Seat } from "./guests";
import { checkPassword, hashPassword, type StoredPassword } from "./password";
import {
  CHAT_MAX,
  CLOSE,
  DISCORD_HASH,
  NAME_MAX,
  PASSWORD_MAX,
  QUALITIES,
  SNOWFLAKE,
  SUBJECT_MAX,
  above,
  avatarUrl,
  randomId,
  type Access,
  type ClientMessage,
  type EndReason,
  type FeedItem,
  type FeedKind,
  type Knocker,
  type Limits,
  type Locale,
  type Person,
  type Plan,
  type Quality,
  type RefusalReason,
  type Role,
  type RoomFace,
  type RTCIceServerLike,
  type ServerMessage,
  type SettingsError,
} from "./protocol";
import { GIGABYTE, turnBudget } from "./budget";
import { deliver, RETRY_SECONDS } from "./report";
import { RENEW_EVERY, sharingCounter } from "./sharing";
import { checkToken, seal, type Claims } from "./token";
import { kept, mint, revokeAll, turnKey, type Credential } from "./turn";

type Stage = "lobby" | "knocking" | "in" | "gone";

interface Attachment {
  peer: string;
  stage: Stage;
  at: number;
  role?: Role;
  name?: string;
  avatar?: string | null;
  ids?: string[];
  ticket?: string;
  invited?: boolean;
  since?: number;
}

interface Caller {
  person: (Face & { sub: string }) | null;
  owner: boolean;
  invited: boolean;
  signed: number;
  token?: string;
  refused: RefusalReason | null;
}

export interface RoomState {
  room: string;
  owner: { id: string; name: string; av: string | null };
  g: string;
  ch: string;
  lc: Locale;
  plan: Plan;
  limits: Limits;
  server: { name: string; icon: string | null };
  subject: string | null;
  seats: number | null;
  quality: Quality;
  access: Access;
  invitees: { users: string[]; roles: string[] };
  roles_dropped_at: number | null;
  created_at: number;
  expires_at: number | null;
  password: StoredPassword | null;
  sharing: boolean;
  started_at: number | null;
  ended_at: number | null;
  end_reason: EndReason | null;
  quiet_since: number;
  idle_closes_at: number | null;
  empty_since: number | null;
  peak: number;
  relayed: boolean;
}

interface Pending {
  event: string;
  body: string;
  attempt: number;
  next: number;
}

interface Meta {
  seq: number;
  outbox: Pending[];
  updatedDue: number | null;
  updatedLast: number;
  reported: string | null;
  fails: number[];
  slowUntil: number;
  relay: Record<string, { owner: number; guest: number; flushed: number }>;
  relayDue: number | null;
  relayLast: number;
  relayTotal: number;
  credentials: Credential[];
  lease: number | null;
}

export interface AdminAnswer {
  status: number;
  body: string;
}

interface Answer {
  status: number;
  body: unknown;
}

interface Rate {
  start: number;
  count: number;
}

type Settings = {
  password?: string | null;
  access?: Access;
  seats?: number | null;
  quality?: Quality;
  subject?: string | null;
  expires_at?: number | null;
  invitees?: { users: string[]; roles: string[] };
  invite?: string;
};

type Checked = { ok: true; apply: (state: RoomState) => Promise<void> } | { ok: false; status: number; code: SettingsError };

const MESSAGE_MAX = 16 * 1024;
const RATE_WINDOW = 10_000;
const RATE_MAX = 50;
const SIGNALS_MAX = 100;
const JOIN_WINDOW = 10_000;
const SILENT_FOR = 180_000;
const FEED_MAX = 100;
const CLEANUP_AFTER = 3_600_000;
const SLOW_FOR = 60_000;
const WRONG_TRIES = 5;
const RELAY_EVERY = 60_000;
const RELAY_BYTES_PER_SECOND = 400_000;
const RELAY_ROOM_BYTES = 20 * GIGABYTE;
const OWNER_TOKEN_GRACE = 3_600;
const ENDLESS_OWNER_TOKEN = 7 * 86_400;
const HIDDEN = /[\u00AD\u061C\u115F\u1160\u180E\u200B\u200E\u200F\u202A-\u202E\u2060-\u2069\u2800\u3164\uFEFF\uFFA0]/g;
const OPENING_QUALITY: Quality = "1080p60";

export class Room extends DurableObject<Env> {
  clock: () => number = () => Date.now();
  pinged: (ws: WebSocket) => number = (ws) => this.ctx.getWebSocketAutoResponseTimestamp(ws)?.getTime() ?? 0;
  private state: RoomState | null | undefined;
  private meta!: Meta;
  private feed!: FeedItem[];
  private rates = new Map<WebSocket, Rate>();
  private signals = new Map<WebSocket, Rate>();
  private stored = new Map<string, string>();
  private guests = new Guests(this.ctx.storage);

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair('{"t":"ping"}', '{"t":"pong"}'));
  }

  override async fetch(request: Request): Promise<Response> {
    if (request.headers.get("Upgrade") !== "websocket") return new Response("Expected a WebSocket", { status: 426 });

    await this.load();
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair) as [WebSocket, WebSocket];
    this.ctx.acceptWebSocket(server);
    server.serializeAttachment({ peer: randomId(8), stage: "lobby", at: this.clock() } satisfies Attachment);
    if (!this.state) {
      this.send(server, { t: "gone" });
      server.close(CLOSE.gone, "gone");
    } else {
      setTimeout(() => this.dropUnjoined(server), JOIN_WINDOW);
    }
    return new Response(null, { status: 101, webSocket: client });
  }

  async face(): Promise<{ room: RoomFace; over: EndReason | null } | null> {
    await this.load();
    if (!this.state) return null;

    return { room: this.roomFace(), over: this.state.end_reason };
  }

  async ownedBy(sub: string): Promise<boolean> {
    await this.load();
    return this.state?.owner.id === sub;
  }

  async admin(input: Record<string, unknown>): Promise<AdminAnswer> {
    const answer = await this.answer(input);
    return { status: answer.status, body: JSON.stringify(answer.body) };
  }

  private async answer(input: Record<string, unknown>): Promise<Answer> {
    await this.load();
    const op = input.op;
    if (op === "create") return this.create(input);
    if (!this.state) return { status: 404, body: { error: "gone" } };
    if (op === "end") return this.adminEnd(input);
    if (this.state.ended_at) return { status: 404, body: { error: "over" } };
    if (op === "get") return { status: 200, body: this.info() };
    if (op === "update") return this.adminUpdate(input);

    return { status: 400, body: { error: "op" } };
  }

  override async webSocketMessage(ws: WebSocket, raw: string | ArrayBuffer): Promise<void> {
    if (typeof raw !== "string") return ws.close(1003, "text only");
    if (raw.length > MESSAGE_MAX) return ws.close(1009, "too big");

    const attachment = ws.deserializeAttachment() as Attachment;
    const message = parsed(raw);
    const signalling = attachment.role === "owner" && message?.t === "signal";
    if (!signalling && !within(this.rates, ws, RATE_MAX)) return ws.close(1008, "too many");
    if (!message || typeof message !== "object" || typeof message.t !== "string") return;

    await this.load();
    if (!this.state) return ws.close(CLOSE.gone, "gone");

    if (attachment.stage === "lobby") {
      if (message.t === "join") await this.join(ws, attachment, message);
      else ws.close(CLOSE.noJoin, "join first");
    } else if (attachment.stage === "in") {
      await this.inRoom(ws, attachment, message);
      if (message.t === "signal") return;
    } else if (attachment.stage === "knocking" && message.t === "cancel") await this.cancel(ws, attachment);
    await this.persist();
  }

  override async webSocketClose(ws: WebSocket, code: number): Promise<void> {
    this.forgetRates(ws);
    try {
      ws.close(code === 1005 || code === 1006 ? 1000 : code, "bye");
    } catch {}
    await this.left(ws);
  }

  override async webSocketError(ws: WebSocket): Promise<void> {
    this.forgetRates(ws);
    await this.left(ws);
  }

  override async alarm(): Promise<void> {
    await this.load();
    if (!this.state) return;

    const now = this.clock();
    if (!this.state.ended_at && this.state.expires_at !== null && now >= this.state.expires_at * 1000) {
      await this.end("expired");
    }
    this.dropSilent(now);
    if (!this.state.ended_at) await this.closeIfIdle(now);
    if (this.state.ended_at && now >= this.state.ended_at * 1000 + CLEANUP_AFTER) {
      await this.countSharing();
      for (const { ws } of this.sockets()) ws.close(CLOSE.over, "over");
      await this.ctx.storage.deleteAll();
      this.stored.clear();
      this.guests = new Guests(this.ctx.storage);
      this.state = null;
      return;
    }
    await this.expireKnocks(now);
    this.dueUpdate(now);
    if (this.meta.relayDue !== null && this.meta.relayDue <= now) await this.flushRelay();
    await this.deliverOutbox(now);
    await this.persist();
  }

  private async load(): Promise<void> {
    if (this.state !== undefined) return;

    const stored = await this.ctx.storage.get<unknown>(["state", "meta", "feed"]);
    const state = stored.get("state") as RoomState | undefined;
    const since = { quiet_since: Math.floor(this.clock() / 1000), idle_closes_at: null, empty_since: null, roles_dropped_at: null };
    this.state = state ? { ...since, ...state } : null;
    this.meta = { ...emptyMeta(), ...(stored.get("meta") as Meta | undefined) };
    this.feed = (stored.get("feed") as FeedItem[] | undefined) ?? [];
  }

  private async persist(): Promise<void> {
    if (!this.state) return;

    this.notePresence();
    await this.countSharing();
    await this.store({ state: this.state, meta: this.meta, feed: this.feed });
    await this.guests.save();
    await this.schedule();
  }

  private async store(values: Record<string, unknown>): Promise<void> {
    const changed = Object.entries(values).filter(([key, value]) => {
      const said = JSON.stringify(value);
      if (this.stored.get(key) === said) return false;

      this.stored.set(key, said);
      return true;
    });
    if (changed.length) await this.ctx.storage.put(Object.fromEntries(changed));
  }

  private async schedule(): Promise<void> {
    const state = this.state;
    if (!state) return;

    const times: number[] = [];
    if (state.ended_at) times.push(state.ended_at * 1000 + CLEANUP_AFTER);
    else {
      if (state.expires_at !== null) times.push(state.expires_at * 1000);
      if (state.empty_since !== null) times.push(state.empty_since * 1000 + this.emptyMillis());
      if (!state.sharing) times.push(state.idle_closes_at === null ? state.quiet_since * 1000 + this.quietMillis() : state.idle_closes_at * 1000);
      if (this.meta.updatedDue !== null) times.push(this.meta.updatedDue);
      const knockFor = this.knockMillis();
      for (const { attachment } of this.sockets()) {
        if (attachment.stage === "knocking") times.push((attachment.since ?? 0) + knockFor);
      }
    }
    if (this.meta.relayDue !== null) times.push(this.meta.relayDue);
    if (this.meta.lease !== null) times.push(this.meta.lease);
    for (const pending of this.meta.outbox) times.push(pending.next);
    const current = await this.ctx.storage.getAlarm();
    if (!times.length) {
      if (current !== null) await this.ctx.storage.deleteAlarm();
      return;
    }
    const next = Math.min(...times);
    if (current !== next) await this.ctx.storage.setAlarm(next);
  }

  private async create(input: Record<string, unknown>): Promise<Answer> {
    if (this.state) return { status: 409, body: { error: "exists" } };

    const shaped = shapeCreate(input);
    if (!shaped || input.expires_at === undefined) return { status: 400, body: { error: "shape" } };

    const nowSeconds = Math.floor(this.clock() / 1000);
    const state: RoomState = {
      ...shaped,
      subject: null,
      seats: null,
      quality: openingQuality(shaped.limits),
      access: "approval",
      invitees: { users: [], roles: [] },
      roles_dropped_at: null,
      created_at: nowSeconds,
      expires_at: null,
      password: null,
      sharing: false,
      started_at: null,
      ended_at: null,
      end_reason: null,
      quiet_since: nowSeconds,
      idle_closes_at: null,
      empty_since: nowSeconds,
      peak: 0,
      relayed: false,
    };
    const settings: Settings = {
      access: (input.access as Access | undefined) ?? "approval",
      seats: input.seats === undefined ? defaultSeats(shaped.limits) : (input.seats as number | null),
      expires_at: input.expires_at as number | null,
      password: (input.password as string | null | undefined) ?? null,
      subject: (input.subject as string | null | undefined) ?? null,
    };
    if (input.invitees !== undefined) settings.invitees = input.invitees as Settings["invitees"];
    const checked = this.checkSettings(state, settings, nowSeconds);
    if (!checked.ok) return { status: checked.status, body: { error: checked.code } };

    await checked.apply(state);
    this.state = state;
    this.meta = emptyMeta();
    this.meta.reported = JSON.stringify(this.snapshot());
    this.feed = [];
    await this.persist();
    log("room.created", { plan: state.plan, access: state.access });
    return { status: 201, body: this.info() };
  }

  private async adminUpdate(input: Record<string, unknown>): Promise<Answer> {
    const state = this.state!;
    const settings: Settings = {};
    for (const key of ["password", "access", "seats", "subject", "expires_at", "invitees", "invite"] as const) {
      if (key in input) (settings as Record<string, unknown>)[key] = input[key];
    }
    const checked = this.checkSettings(state, settings, Math.floor(this.clock() / 1000));
    if (!checked.ok) return { status: checked.status, body: { error: checked.code } };

    const before = state.invitees;
    await checked.apply(state);
    await this.repicked(before, settings.invite);
    await this.afterSettings();
    await this.persist();
    return { status: 200, body: this.info() };
  }

  private async repicked(before: RoomState["invitees"], invite?: string): Promise<void> {
    const state = this.state!;
    const were = new Set(before.users);
    const are = new Set(state.invitees.users);
    for (const sub of are) if (!were.has(sub) || sub === invite) await this.guests.pardon(sub);
    await this.guests.remove([...were].filter((sub) => !are.has(sub)));
    const roles = new Set(state.invitees.roles);
    if (before.roles.some((role) => !roles.has(role))) state.roles_dropped_at = Math.floor(this.clock() / 1000);
  }

  private async adminEnd(input: Record<string, unknown>): Promise<Answer> {
    const reason = input.reason ?? "owner";
    if (reason !== "owner" && reason !== "replaced") return { status: 400, body: { error: "reason" } };

    await this.end(reason);
    await this.persist();
    return { status: 200, body: { ok: true } };
  }

  private checkSettings(state: RoomState, settings: Settings, nowSeconds: number): Checked {
    const steps: Array<(target: RoomState) => Promise<void> | void> = [];
    const refuse = (status: number, code: SettingsError): Checked => ({ ok: false, status, code });

    if (settings.password !== undefined) {
      const password = settings.password;
      if (password !== null && (typeof password !== "string" || !password.length || password.length > PASSWORD_MAX)) {
        return refuse(422, "bad_value");
      }
      steps.push(async (target) => {
        target.password = password === null ? null : await hashPassword(password);
      });
    }
    if (settings.access !== undefined) {
      const access = settings.access;
      if (access !== "approval" && access !== "invite") return refuse(422, "bad_value");
      steps.push((target) => {
        target.access = access;
      });
    }
    if (settings.seats !== undefined) {
      const seats = settings.seats;
      const cap = state.limits.viewers;
      if (seats === null) {
        if (cap !== null) return refuse(422, "premium");
      } else if (!Number.isInteger(seats) || seats < 1) return refuse(422, "bad_value");
      else if (cap !== null && seats > cap) return refuse(422, "premium");
      steps.push((target) => {
        target.seats = seats;
      });
    }
    if (settings.quality !== undefined) {
      const quality = settings.quality;
      if (!QUALITIES.includes(quality)) return refuse(422, "bad_value");
      if (above(quality, state.limits.quality)) return refuse(422, "premium");
      steps.push((target) => {
        target.quality = quality;
      });
    }
    if (settings.subject !== undefined) {
      const subject = settings.subject === null ? null : cleanText(settings.subject, SUBJECT_MAX);
      if (subject === undefined) return refuse(422, "bad_value");
      steps.push((target) => {
        target.subject = subject;
      });
    }
    if (settings.expires_at !== undefined) {
      const expires = settings.expires_at;
      if (expires === null) {
        if (state.limits.hours !== null) return refuse(422, "past_plan");
      } else if (!Number.isInteger(expires) || expires <= nowSeconds) return refuse(422, "bad_value");
      else if (state.limits.hours !== null && expires > state.created_at + state.limits.hours * 3600 + 60) {
        return refuse(422, "past_plan");
      }
      steps.push((target) => {
        target.expires_at = expires;
      });
    }
    if (settings.invitees !== undefined) {
      const invitees = settings.invitees;
      if (!invitees || !isIdList(invitees.users) || !isIdList(invitees.roles)) return refuse(400, "bad_value");
      steps.push((target) => {
        target.invitees = { users: [...invitees.users], roles: [...invitees.roles] };
      });
    }
    if (settings.invite !== undefined) {
      const invite = settings.invite;
      if (!isId(invite)) return refuse(400, "bad_value");
      steps.push((target) => {
        target.invitees = { ...target.invitees, users: [...new Set([...target.invitees.users, invite])] };
      });
    }
    return {
      ok: true,
      apply: async (target) => {
        for (const step of steps) await step(target);
      },
    };
  }

  private async afterSettings(): Promise<void> {
    if (this.state!.access === "invite") {
      for (const { ws, attachment } of this.sockets()) {
        if (attachment.stage !== "knocking" || attachment.invited) continue;

        this.refuse(ws, attachment, "invite_only", CLOSE.inviteOnly);
        this.leftLine(attachment);
        await this.guests.giveBack(attachment.ids ?? []);
      }
    }
    const face = this.roomFace();
    for (const { ws, attachment } of this.sockets()) if (attachment.stage === "in") this.send(ws, { t: "settings", room: face });
    this.markDirty();
  }

  private async join(ws: WebSocket, attachment: Attachment, message: Extract<ClientMessage, { t: "join" }>): Promise<void> {
    const state = this.state!;
    if (state.ended_at) {
      this.send(ws, { t: "over", reason: state.end_reason ?? "owner" });
      return this.close(ws, attachment, CLOSE.over);
    }

    const { person, owner, invited, signed, token, refused } = await this.caller(message);
    if (owner && person) return this.enterOwner(ws, attachment, person.avatar, token);

    const key = await this.guests.known(message.key);
    const ids = [...(person ? [person.sub] : []), key ?? newKey()];
    if (person && invited && (await this.guests.mayEnter(person.sub, this.linkHolds(person.sub, signed)))) {
      if (this.takeSeat(ws, attachment, { ...person, ids })) await this.guests.sit(ids, person, signed);
      return;
    }
    const seat = await this.guests.seatOf(key, person?.sub ?? null);
    if (seat && (await this.guests.mayEnter(seat.ids[0]!, seat.signed === undefined || this.linkHolds(seat.ids[0]!, seat.signed)))) {
      this.takeSeat(ws, attachment, { ...seat, ...person });
      return;
    }
    if (refused) return this.refuse(ws, attachment, refused, refused === "bad_link" ? CLOSE.badLink : CLOSE.refused);

    if (!invited && state.access === "invite") return this.refuse(ws, attachment, "invite_only", CLOSE.inviteOnly);
    if (await this.asked(ws, attachment, ids)) return;
    if (message.quiet) return this.refuse(ws, attachment, "ask", CLOSE.refused);

    const typed = typeof message.name === "string" ? cleanText(message.name, NAME_MAX) : undefined;
    const name = person?.name ?? typed;
    if (!name) return this.refuse(ws, attachment, "bad_name", CLOSE.refused);

    if (state.password && !invited) {
      const now = this.clock();
      if (now < this.meta.slowUntil) return this.slowDown(ws, attachment, now);

      const given = typeof message.password === "string" ? message.password : "";
      if (!given || !(await checkPassword(given, state.password))) {
        this.meta.fails = [...this.meta.fails.filter((at) => now - at < SLOW_FOR), now];
        if (this.meta.fails.length > WRONG_TRIES) {
          this.meta.slowUntil = now + SLOW_FOR;
          return this.slowDown(ws, attachment, now);
        }
        return this.refuse(ws, attachment, "wrong_password", CLOSE.refused);
      }
    }
    if (this.isFull(ids)) return this.refuse(ws, attachment, "full", CLOSE.refused);

    const ask: Ask = { ids, ticket: randomId(12), since: this.clock(), name, avatar: person?.avatar ?? null, invited };
    if (await this.guests.ask(ask)) this.wait(ws, attachment, ask);
    else await this.asked(ws, attachment, ids);
  }

  private async caller(message: Extract<ClientMessage, { t: "join" }>): Promise<Caller> {
    const { room, owner } = this.state!;
    const secret = this.env.ROOMS_SECRET;
    const nowSeconds = Math.floor(this.clock() / 1000);
    const nobody: Caller = { person: null, owner: false, invited: false, signed: 0, refused: null };
    if (typeof message.token === "string" && message.token) {
      const checked = secret ? await checkToken(secret, message.token, room, nowSeconds) : null;
      if (!checked?.ok || (checked.claims.role === "owner" && checked.claims.sub !== owner.id)) return { ...nobody, refused: "bad_link" };

      return { ...nobody, person: personOf(checked.claims), owner: checked.claims.role === "owner", invited: true, signed: checked.claims.iat };
    }
    if (typeof message.discord !== "string" || !message.discord) return nobody;

    const login = secret ? await checkLogin(secret, message.discord, room, nowSeconds) : null;
    if (!secret || !login) return { ...nobody, refused: "bad_login" };
    if (login.sub !== owner.id) return { ...nobody, person: personOf(login) };

    return { ...nobody, person: personOf(login), owner: true, token: await this.ownerToken(secret, login.av, nowSeconds) };
  }

  private ownerToken(secret: string, av: string | null, nowSeconds: number): Promise<string> {
    const { room, owner, expires_at: ends } = this.state!;
    const exp = ends === null ? nowSeconds + ENDLESS_OWNER_TOKEN : ends + OWNER_TOKEN_GRACE;
    const claims: Claims = { v: 1, room, role: "owner", sub: owner.id, name: owner.name, ...(av ? { av } : {}), iat: nowSeconds, exp };
    return seal(secret, "room", claims);
  }

  private linkHolds(sub: string, signed: number): boolean {
    const { invitees, roles_dropped_at: dropped } = this.state!;
    return dropped === null || signed > dropped || invitees.users.includes(sub);
  }

  private takeSeat(ws: WebSocket, attachment: Attachment, seat: Seat): boolean {
    const old = this.guestSockets().filter(({ attachment: other }) => samePerson(other.ids, seat.ids));
    if (!old.length && this.isFull(seat.ids)) {
      this.refuse(ws, attachment, "full", CLOSE.refused);
      return false;
    }

    const owner = this.ownerSocket();
    for (const other of old) {
      this.replace(other.ws, other.attachment);
      if (owner) this.send(owner, { t: "peer-left", peer: other.attachment.peer });
    }
    this.enter(ws, attachment, "guest", seat, seat.ids, old.length > 0);
    return true;
  }

  private async asked(ws: WebSocket, attachment: Attachment, ids: string[]): Promise<boolean> {
    const ask = await this.guests.askOf(ids, this.clock() - this.knockMillis());
    if (ask) this.wait(ws, attachment, ask, true);
    else if (await this.guests.spent(ids)) this.refuse(ws, attachment, "no_asks", CLOSE.refused);
    else return false;

    return true;
  }

  private wait(ws: WebSocket, attachment: Attachment, ask: Ask, back = false): void {
    const old = this.sockets().find(({ attachment: other }) => other.stage === "knocking" && other.ticket === ask.ticket);
    if (old) this.replace(old.ws, old.attachment);
    Object.assign(attachment, ask, { stage: "knocking" });
    ws.serializeAttachment(attachment);
    const { ids, ticket, name, avatar, since } = ask;
    this.send(ws, { t: "waiting", ticket, key: ids.at(-1)! });
    const owner = this.ownerSocket();
    if (owner && !old) this.send(owner, { t: "knock", ticket, name, avatar, since, ...(back ? { back } : {}) });
  }

  private async cancel(ws: WebSocket, attachment: Attachment): Promise<void> {
    const ids = attachment.ids ?? [];
    this.leftLine(attachment);
    await this.guests.close(ids);
    if (await this.guests.spent(ids)) this.refuse(ws, attachment, "no_asks", CLOSE.refused);
    else this.close(ws, attachment, 1000);
  }

  private async admit(ticket: string, allow: boolean): Promise<void> {
    const found = this.sockets().find(({ attachment }) => attachment.stage === "knocking" && attachment.ticket === ticket);
    if (!found) return;

    const { ws, attachment } = found;
    const ids = attachment.ids ?? [];
    if (!allow) {
      this.leftLine(attachment);
      await this.guests.close(ids);
      this.send(ws, { t: "denied", last: await this.guests.spent(ids) });
      return this.close(ws, attachment, CLOSE.denied);
    }
    if (this.isFull(ids)) {
      const owner = this.ownerSocket();
      if (owner) this.send(owner, { t: "full", ticket });
      return;
    }
    const face = { name: attachment.name ?? "", avatar: attachment.avatar ?? null };
    this.leftLine(attachment);
    this.takeSeat(ws, attachment, { ...face, ids });
    await this.guests.admit(ids, face);
  }

  private leftLine({ ticket }: Attachment): void {
    const owner = this.ownerSocket();
    if (owner && ticket) this.send(owner, { t: "knock-left", ticket });
  }

  private enterOwner(ws: WebSocket, attachment: Attachment, avatar: string | null, token?: string): void {
    const { id, name, av } = this.state!.owner;
    this.enter(ws, attachment, "owner", { name, avatar: avatar ?? avatarUrl(id, av) }, [], false, token);
  }

  private enter(ws: WebSocket, attachment: Attachment, role: Role, { name, avatar }: Face, ids: string[], back = false, token?: string): void {
    const state = this.state!;
    if (role === "owner") {
      for (const other of this.sockets()) {
        if (other.ws !== ws && other.attachment.stage === "in" && other.attachment.role === "owner") this.replace(other.ws, other.attachment);
      }
      this.sharing(false, name);
    }
    Object.assign(attachment, { stage: "in", role, name, avatar, ids, since: this.clock() });
    delete attachment.ticket;
    ws.serializeAttachment(attachment);

    const people = this.people();
    state.peak = Math.max(state.peak, people.length);
    const joined = back ? null : this.addFeed("joined", name, attachment.peer);
    this.send(ws, {
      t: "welcome",
      you: attachment.peer,
      ...(role === "guest" ? { key: ids.at(-1) } : { token }),
      role,
      room: this.roomFace(),
      sharing: state.sharing,
      roster: people,
      waiting: role === "owner" ? this.waiting() : [],
      feed: this.feed,
      now: this.clock(),
    });
    if (role === "owner" && state.idle_closes_at !== null) this.tellIdle(ws);
    this.ctx.waitUntil(this.sendIce(ws));

    const owner = this.ownerSocket();
    if (role === "guest" && owner) this.send(owner, { t: "peer-joined", peer: attachment.peer });
    if (role === "owner") {
      for (const person of people) if (person.role === "guest") this.send(ws, { t: "peer-joined", peer: person.peer });
    }
    for (const other of this.sockets()) {
      if (joined && other.ws !== ws && other.attachment.stage === "in") this.send(other.ws, { t: "feed", item: joined });
    }
    this.sendRoster(ws);
    this.markDirty();
  }

  private async sendIce(ws: WebSocket): Promise<void> {
    this.send(ws, { t: "ice", servers: await this.iceServers() });
  }

  private async iceServers(): Promise<RTCIceServerLike[]> {
    if (this.env.ICE_SERVERS === "none") return [];

    const stun: RTCIceServerLike[] = this.env.STUN_URL ? [{ urls: this.env.STUN_URL }] : [];
    const key = turnKey(this.env);
    if (!key || this.relaySpent()) return stun;

    const budget = turnBudget(this.env);
    if (!(await budget.allow().catch(() => false))) return stun;

    const expires = this.state?.expires_at;
    const ttl = expires ? expires - Math.floor(this.clock() / 1000) : 86_400;
    const minted = await mint(key, ttl);
    if (!minted) return stun;

    if (minted.username) {
      const { username, seconds } = minted;
      this.meta.credentials = kept(this.meta.credentials, { username, until: this.clock() + seconds * 1000 }, this.clock());
      await this.persist();
      if (!(await budget.minted(username, seconds).catch(() => true))) return stun;
    }
    if (!this.relaySpent()) return minted.servers;

    await this.cutRelay();
    return stun;
  }

  private async inRoom(ws: WebSocket, attachment: Attachment, message: ClientMessage): Promise<void> {
    const isOwner = attachment.role === "owner";
    switch (message.t) {
      case "chat":
        return this.chat(attachment, message.text);
      case "signal":
        return this.signal(attachment, message.to, message.data);
      case "relay":
        return this.relay(attachment, message.peer, message.bytes);
      case "sharing":
        if (isOwner) this.sharing(Boolean(message.on), attachment.name ?? "");
        return;
      case "admit":
        if (isOwner && typeof message.ticket === "string") await this.admit(message.ticket, Boolean(message.allow));
        return;
      case "remove":
        if (isOwner && typeof message.peer === "string") await this.remove(message.peer);
        return;
      case "settings":
        if (isOwner) return this.ownerSettings(ws, message);
        return;
      case "end":
        if (isOwner) await this.end("owner");
        return;
      case "keep":
        if (isOwner) this.stayOpen();
        return;
      case "test-idle":
        if (isOwner && !this.state!.sharing && testTools(this.env)) this.warnIdle(this.clock());
        return;
      default:
        return;
    }
  }

  private async ownerSettings(ws: WebSocket, message: Extract<ClientMessage, { t: "settings" }>): Promise<void> {
    const settings: Settings = {};
    if ("password" in message) settings.password = message.password ?? null;
    if ("access" in message) settings.access = message.access;
    if ("seats" in message) settings.seats = message.seats ?? null;
    if ("quality" in message) settings.quality = message.quality;
    if ("subject" in message) settings.subject = message.subject ?? null;
    const checked = this.checkSettings(this.state!, settings, Math.floor(this.clock() / 1000));
    if (!checked.ok) return this.send(ws, { t: "settings-error", code: checked.code });

    await checked.apply(this.state!);
    await this.afterSettings();
    this.send(ws, { t: "saved" });
  }

  private chat(attachment: Attachment, text: unknown): void {
    const clean = typeof text === "string" ? cleanText(text, CHAT_MAX, true) : undefined;
    if (!clean) return;

    const item = this.addFeed("chat", attachment.name ?? "", attachment.peer, clean, attachment.avatar);
    for (const { ws, attachment: other } of this.sockets()) {
      if (other.stage === "in") this.send(ws, { t: "feed", item });
    }
  }

  private signal(attachment: Attachment, to: unknown, data: unknown): void {
    if (typeof to !== "string") return;

    const target = this.sockets().find(({ attachment: other }) => other.stage === "in" && other.peer === to);
    if (!target) return;

    const fromOwner = attachment.role === "owner";
    const toOwner = target.attachment.role === "owner";
    if (fromOwner === toOwner) return;
    if (fromOwner && !within(this.signals, target.ws, SIGNALS_MAX)) return;

    this.send(target.ws, { t: "signal", from: attachment.peer, data });
  }

  private sharing(on: boolean, name: string): void {
    const state = this.state!;
    if (state.sharing === on) return;

    state.sharing = on;
    this.stayOpen();
    if (on && state.started_at === null) {
      state.started_at = Math.floor(this.clock() / 1000);
      this.enqueue("room.started", {});
      log("room.started", { plan: state.plan });
    }
    const item = this.addFeed(on ? "sharing" : "paused", name);
    for (const { ws, attachment } of this.sockets()) {
      if (attachment.stage !== "in") continue;
      if (attachment.role === "guest") this.send(ws, { t: "sharing", on });
      this.send(ws, { t: "feed", item });
    }
    this.markDirty();
  }

  private async remove(peer: string): Promise<void> {
    const target = this.sockets().find(({ attachment }) => attachment.stage === "in" && attachment.peer === peer);
    if (!target || target.attachment.role === "owner") return;

    this.send(target.ws, { t: "removed" });
    this.close(target.ws, target.attachment, CLOSE.removed);
    this.afterLeaving(target.attachment, "removed");
    await this.guests.remove(target.attachment.ids ?? []);
  }

  private relay(attachment: Attachment, peer: unknown, bytes: unknown): void {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return;

    const connection = attachment.role === "owner" ? peer : attachment.peer;
    const viewer = this.people().find((person) => person.role === "guest" && person.peer === connection);
    if (!viewer || this.relaySpent()) return;

    const carried = Math.min(bytes, ((this.clock() - viewer.since) / 1000) * RELAY_BYTES_PER_SECOND);
    const entry = (this.meta.relay[viewer.peer] ??= { owner: 0, guest: 0, flushed: 0 });
    if (attachment.role === "owner") entry.owner = Math.max(entry.owner, carried);
    else entry.guest = Math.max(entry.guest, carried);
    if (Math.max(entry.owner, entry.guest) > entry.flushed && this.meta.relayDue === null) {
      this.meta.relayDue = Math.max(this.clock(), this.meta.relayLast + RELAY_EVERY);
    }
  }

  private async flushRelay(): Promise<void> {
    let told = 0;
    const here = new Set(this.people().map(({ peer }) => peer));
    for (const [peer, entry] of Object.entries(this.meta.relay)) {
      const counted = Math.max(entry.owner, entry.guest);
      told += counted - entry.flushed;
      entry.flushed = counted;
      if (!here.has(peer)) delete this.meta.relay[peer];
    }
    this.meta.relayDue = null;
    this.meta.relayLast = this.clock();
    const growth = Math.min(told, RELAY_ROOM_BYTES - this.meta.relayTotal);
    if (growth <= 0) return;

    this.meta.relayTotal += growth;
    this.state!.relayed = true;
    await turnBudget(this.env).add(growth).catch(() => log("turn.budget_unreachable", { bytes: growth }));
    if (this.relaySpent()) await this.cutRelay();
  }

  private relaySpent(): boolean {
    return this.meta.relayTotal >= RELAY_ROOM_BYTES;
  }

  private async cutRelay(): Promise<void> {
    const key = turnKey(this.env);
    const live = this.meta.credentials.filter(({ until }) => until > this.clock());
    this.meta.credentials = [];
    const failed = key ? await revokeAll(key, live) : 0;
    log("turn.room_cap", { gb: this.meta.relayTotal / GIGABYTE, credentials: live.length, failed });
  }

  private async end(reason: EndReason): Promise<void> {
    const state = this.state!;
    if (state.ended_at) return;

    const now = this.clock();
    state.ended_at = Math.floor(now / 1000);
    state.end_reason = reason;
    state.sharing = false;
    this.meta.updatedDue = null;
    for (const { ws, attachment } of this.sockets()) {
      this.send(ws, { t: "over", reason });
      this.close(ws, attachment, CLOSE.over);
    }
    await this.flushRelay();
    const usage = await turnBudget(this.env).usage().catch(() => null);
    const minutes = state.started_at === null ? 0 : Math.round((state.ended_at - state.started_at) / 60);
    this.enqueue("room.ended", {
      reason,
      minutes,
      peak: state.peak,
      relayed: state.relayed,
      relay_month_gb: usage?.gb ?? 0,
      relay_cap_gb: usage?.cap_gb ?? 0,
    });
    log("room.ended", { reason, minutes });
  }

  private async countSharing(): Promise<void> {
    const state = this.state!;
    const live = state.sharing && !state.ended_at;
    const now = this.clock();
    if (live ? this.meta.lease !== null && now < this.meta.lease : this.meta.lease === null) return;

    try {
      if (live) await sharingCounter(this.env).live(state.room);
      else await sharingCounter(this.env).stopped(state.room);
    } catch {
      log("sharing.count_failed", { live });
      this.meta.lease = now + RENEW_EVERY;
      return;
    }
    this.meta.lease = live ? now + RENEW_EVERY : null;
  }

  private async closeIfIdle(now: number): Promise<void> {
    const state = this.state!;
    if (state.empty_since !== null && now >= state.empty_since * 1000 + this.emptyMillis()) return this.end("idle");
    if (state.sharing) return;
    if (state.idle_closes_at !== null) {
      if (now >= state.idle_closes_at * 1000) await this.end("idle");
      return;
    }
    if (now < state.quiet_since * 1000 + this.quietMillis()) return;

    this.warnIdle(now);
  }

  private warnIdle(now: number): void {
    this.state!.idle_closes_at = Math.floor((now + this.warningMillis()) / 1000);
    const owner = this.ownerSocket();
    if (owner) this.tellIdle(owner);
  }

  private stayOpen(): void {
    const state = this.state!;
    state.quiet_since = Math.floor(this.clock() / 1000);
    if (state.idle_closes_at === null) return;

    state.idle_closes_at = null;
    const owner = this.ownerSocket();
    if (owner) this.tellIdle(owner);
  }

  private tellIdle(ws: WebSocket): void {
    this.send(ws, { t: "idle", closes_at: this.state!.idle_closes_at });
  }

  private notePresence(): void {
    const state = this.state!;
    const present = this.sockets().some(({ attachment }) => attachment.stage === "in" || attachment.stage === "knocking");
    if (present) state.empty_since = null;
    else state.empty_since ??= Math.floor(this.clock() / 1000);
  }

  private async left(ws: WebSocket): Promise<void> {
    await this.load();
    if (!this.state) return;

    const attachment = ws.deserializeAttachment() as Attachment | null;
    if (!attachment || attachment.stage === "gone" || attachment.stage === "lobby") return;

    const { stage } = attachment;
    attachment.stage = "gone";
    ws.serializeAttachment(attachment);
    this.departed(attachment, stage);
    await this.persist();
  }

  private dropSilent(now: number): void {
    for (const { ws, attachment } of this.sockets()) {
      if (now - Math.max(attachment.at, this.pinged(ws)) < SILENT_FOR) continue;

      const { stage } = attachment;
      this.close(ws, attachment, CLOSE.silent);
      this.departed(attachment, stage);
    }
  }

  private departed(attachment: Attachment, stage: Stage): void {
    if (stage === "knocking") this.leftLine(attachment);
    if (stage === "in") this.afterLeaving(attachment, "left");
  }

  private afterLeaving(attachment: Attachment, kind: FeedKind): void {
    const owner = this.ownerSocket();
    if (attachment.role === "owner" && !owner && this.state!.sharing) this.sharing(false, attachment.name ?? "");
    if (owner && attachment.role === "guest") this.send(owner, { t: "peer-left", peer: attachment.peer });
    const item = this.addFeed(kind, attachment.name ?? "", attachment.peer);
    for (const { ws, attachment: other } of this.sockets()) if (other.stage === "in") this.send(ws, { t: "feed", item });
    this.sendRoster();
    this.markDirty();
  }

  private async expireKnocks(now: number): Promise<void> {
    const oldest = now - this.knockMillis();
    for (const { ws, attachment } of this.sockets()) {
      if (attachment.stage !== "knocking" || (attachment.since ?? 0) > oldest) continue;

      this.send(ws, { t: "unanswered" });
      this.close(ws, attachment, CLOSE.unanswered);
      this.leftLine(attachment);
      await this.guests.giveBack(attachment.ids ?? []);
    }
  }

  private dueUpdate(now: number): void {
    if (this.state!.ended_at || this.meta.updatedDue === null || this.meta.updatedDue > now) return;

    this.meta.updatedDue = null;
    const snapshot = this.snapshot();
    const json = JSON.stringify(snapshot);
    if (json === this.meta.reported) return;

    this.meta.reported = json;
    this.meta.updatedLast = now;
    this.enqueue("room.updated", snapshot);
  }

  private async deliverOutbox(now: number): Promise<void> {
    const url = this.env.BOT_WEBHOOK_URL;
    const secret = this.env.ROOMS_SECRET;
    if (!url || !secret) {
      this.meta.outbox = [];
      return;
    }
    let kept: Pending[] = [];
    for (const pending of this.meta.outbox) {
      if (pending.event === "room.updated" || pending.event === "room.ended") kept = kept.filter(({ event }) => event !== "room.updated");
      if (pending.next > now) {
        kept.push(pending);
        continue;
      }
      const result = await deliver(url, secret, pending.body, Math.floor(now / 1000));
      if (result === "done") log("report.delivered", { report: pending.event });
      else if (result === "drop") log("report.dropped", { report: pending.event, why: "refused" });
      else if (pending.attempt >= RETRY_SECONDS.length) log("report.dropped", { report: pending.event, why: "retries" });
      else kept.push({ ...pending, attempt: pending.attempt + 1, next: now + (RETRY_SECONDS[pending.attempt] ?? 600) * 1000 });
    }
    this.meta.outbox = kept;
  }

  private enqueue(event: string, fields: Record<string, unknown>): void {
    if (!this.env.BOT_WEBHOOK_URL) return;

    const { room, g, ch, lc, plan } = this.state!;
    const body = { event, room, g, ch, lc, plan, at: Math.floor(this.clock() / 1000), ...fields };
    this.meta.outbox.push({ event, body: JSON.stringify(body), attempt: 0, next: this.clock() });
  }

  private markDirty(): void {
    if (!this.state || this.state.ended_at || this.meta.updatedDue !== null || !this.env.BOT_WEBHOOK_URL) return;

    const every = (Number(this.env.UPDATE_SECONDS) || 15) * 1000;
    this.meta.updatedDue = Math.max(this.clock(), this.meta.updatedLast + every);
  }

  private snapshot(): Record<string, unknown> {
    const state = this.state!;
    return {
      people: this.people().length,
      sharing: state.sharing,
      expires_at: state.expires_at,
      password: state.password !== null,
      access: state.access,
      seats: state.seats,
      subject: state.subject,
    };
  }

  private info(): Record<string, unknown> {
    const state = this.state!;
    return {
      owner_id: state.owner.id,
      g: state.g,
      ch: state.ch,
      lc: state.lc,
      plan: state.plan,
      limits: state.limits,
      server: state.server,
      subject: state.subject,
      seats: state.seats,
      expires_at: state.expires_at,
      password: state.password !== null,
      access: state.access,
      invitees: state.invitees,
      people: this.people().length,
      waiting: this.waiting().map(({ ticket, name }) => ({ ticket, name })),
      sharing: state.sharing,
      started_at: state.started_at,
    };
  }

  private roomFace(): RoomFace {
    const state = this.state!;
    return {
      owner: state.owner.name,
      server: {
        name: state.server.name,
        icon: state.server.icon ? `https://cdn.discordapp.com/icons/${state.g}/${state.server.icon}.png?size=64` : null,
      },
      plan: state.plan,
      limits: state.limits,
      lc: state.lc,
      subject: state.subject,
      access: state.access,
      seats: state.seats,
      quality: state.quality,
      password: state.password !== null,
      expires_at: state.expires_at,
    };
  }

  private sockets(): Array<{ ws: WebSocket; attachment: Attachment }> {
    return this.ctx
      .getWebSockets()
      .filter((ws) => ws.readyState === WebSocket.READY_STATE_OPEN)
      .map((ws) => ({ ws, attachment: ws.deserializeAttachment() as Attachment }))
      .filter(({ attachment }) => attachment && attachment.stage !== "gone");
  }

  private people(): Person[] {
    return this.sockets()
      .filter(({ attachment }) => attachment.stage === "in")
      .map(({ attachment }) => ({
        peer: attachment.peer,
        name: attachment.name ?? "",
        role: attachment.role ?? "guest",
        avatar: attachment.avatar ?? null,
        since: attachment.since ?? 0,
      }))
      .sort((left, right) => (left.role === right.role ? left.since - right.since : left.role === "owner" ? -1 : 1));
  }

  private waiting(): Knocker[] {
    return this.sockets()
      .filter(({ attachment }) => attachment.stage === "knocking")
      .map(({ attachment }) => ({ ticket: attachment.ticket ?? "", name: attachment.name ?? "", avatar: attachment.avatar ?? null, since: attachment.since ?? 0 }))
      .sort((left, right) => left.since - right.since);
  }

  private ownerSocket(): WebSocket | null {
    return this.sockets().find(({ attachment }) => attachment.stage === "in" && attachment.role === "owner")?.ws ?? null;
  }

  private isFull(ids: string[]): boolean {
    const seats = this.state!.seats;
    if (seats === null) return false;

    return this.guestSockets().filter(({ attachment }) => !samePerson(attachment.ids, ids)).length >= seats;
  }

  private guestSockets(): Array<{ ws: WebSocket; attachment: Attachment }> {
    return this.sockets().filter(({ attachment }) => attachment.stage === "in" && attachment.role === "guest");
  }

  private sendRoster(skip?: WebSocket): void {
    const people = this.people();
    for (const { ws, attachment } of this.sockets()) if (attachment.stage === "in" && ws !== skip) this.send(ws, { t: "roster", people });
  }

  private addFeed(kind: FeedKind, name: string, peer?: string, text?: string, avatar?: string | null): FeedItem {
    this.meta.seq += 1;
    const item: FeedItem = { id: this.meta.seq, kind, name, at: this.clock() };
    if (peer) item.peer = peer;
    if (text) item.text = text;
    if (avatar) item.avatar = avatar;
    this.feed = [...this.feed, item].slice(-FEED_MAX);
    return item;
  }

  private refuse(ws: WebSocket, attachment: Attachment, reason: RefusalReason, code: number): void {
    this.send(ws, { t: "refused", reason });
    this.close(ws, attachment, code);
  }

  private replace(ws: WebSocket, attachment: Attachment): void {
    this.send(ws, { t: "replaced" });
    this.close(ws, attachment, CLOSE.replaced);
  }

  private slowDown(ws: WebSocket, attachment: Attachment, now: number): void {
    this.send(ws, { t: "refused", reason: "slow_down", retry_in: Math.ceil((this.meta.slowUntil - now) / 1000) });
    this.close(ws, attachment, CLOSE.refused);
  }

  private close(ws: WebSocket, attachment: Attachment, code: number): void {
    attachment.stage = "gone";
    try {
      ws.serializeAttachment(attachment);
      ws.close(code, "closed");
    } catch {}
  }

  private dropUnjoined(ws: WebSocket): void {
    try {
      const attachment = ws.deserializeAttachment() as Attachment | null;
      if (attachment?.stage === "lobby" && ws.readyState === WebSocket.READY_STATE_OPEN) this.close(ws, attachment, CLOSE.noJoin);
    } catch {}
  }

  private forgetRates(ws: WebSocket): void {
    this.rates.delete(ws);
    this.signals.delete(ws);
  }

  private knockMillis(): number {
    return (Number(this.env.KNOCK_SECONDS) || 600) * 1000;
  }

  private quietMillis(): number {
    return (Number(this.env.IDLE_SECONDS) || 900) * 1000;
  }

  private warningMillis(): number {
    return (Number(this.env.IDLE_WARNING_SECONDS) || 300) * 1000;
  }

  private emptyMillis(): number {
    return (Number(this.env.EMPTY_SECONDS) || 600) * 1000;
  }

  private send(ws: WebSocket, message: ServerMessage): void {
    try {
      ws.send(JSON.stringify(message));
    } catch {}
  }
}

function parsed(raw: string): ClientMessage | null {
  try {
    return JSON.parse(raw) as ClientMessage;
  } catch {
    return null;
  }
}

function within(rates: Map<WebSocket, Rate>, ws: WebSocket, most: number): boolean {
  const now = Date.now();
  const rate = rates.get(ws);
  if (!rate || now - rate.start > RATE_WINDOW) {
    rates.set(ws, { start: now, count: 1 });
    return true;
  }
  rate.count += 1;
  return rate.count <= most;
}

function emptyMeta(): Meta {
  return {
    seq: 0,
    outbox: [],
    updatedDue: null,
    updatedLast: 0,
    reported: null,
    fails: [],
    slowUntil: 0,
    relay: {},
    relayDue: null,
    relayLast: 0,
    relayTotal: 0,
    credentials: [],
    lease: null,
  };
}

function shapeCreate(input: Record<string, unknown>): Pick<
  RoomState,
  "room" | "owner" | "g" | "ch" | "lc" | "plan" | "limits" | "server"
> | null {
  const owner = input.owner as Record<string, unknown> | undefined;
  const limits = input.limits as Record<string, unknown> | undefined;
  const server = (input.server as Record<string, unknown> | undefined) ?? { name: "", icon: null };
  if (!owner || !limits || typeof server !== "object") return null;
  if (typeof owner.id !== "string" || !SNOWFLAKE.test(owner.id)) return null;

  if (typeof owner.name !== "string" || !owner.name) return null;
  if (typeof input.g !== "string" || !SNOWFLAKE.test(input.g) || typeof input.ch !== "string" || !SNOWFLAKE.test(input.ch)) {
    return null;
  }
  if (input.lc !== "pt-br" && input.lc !== "en-us") return null;
  if (input.plan !== "free" && input.plan !== "premium") return null;

  const viewers = limits.viewers;
  const hours = limits.hours;
  if (viewers !== null && !(Number.isInteger(viewers) && (viewers as number) > 0)) return null;
  if (hours !== null && !(typeof hours === "number" && hours > 0)) return null;
  if (!QUALITIES.includes(limits.quality as Quality)) return null;

  const serverName = typeof server.name === "string" ? (cleanText(server.name, 100) ?? "") : "";
  const icon = typeof server.icon === "string" && DISCORD_HASH.test(server.icon) ? server.icon : null;
  const av = typeof owner.av === "string" && DISCORD_HASH.test(owner.av) ? owner.av : null;
  return {
    room: String(input.room),
    owner: { id: owner.id, name: cleanText(owner.name, NAME_MAX) ?? "Discord", av },
    g: input.g,
    ch: input.ch,
    lc: input.lc,
    plan: input.plan,
    limits: { viewers: viewers as number | null, quality: limits.quality as Quality, hours: hours as number | null },
    server: { name: serverName, icon },
  };
}

function defaultSeats(limits: Limits): number | null {
  return limits.viewers === null ? 10 : Math.min(10, limits.viewers);
}

function openingQuality(limits: Limits): Quality {
  return above(limits.quality, OPENING_QUALITY) ? OPENING_QUALITY : limits.quality;
}

function cleanText(value: unknown, max: number, multiline = false): string | undefined {
  if (typeof value !== "string") return undefined;

  const control = multiline ? /[\u0000-\u0009\u000B-\u001F\u007F]/g : /[\u0000-\u001F\u007F]/g;
  const clean = value.replace(control, "").replace(HIDDEN, "").trim();
  if (!clean || clean.length > max) return undefined;

  return clean;
}

function samePerson(ids: string[] | undefined, others: string[]): boolean {
  return ids?.[0] !== undefined && ids[0] === others[0];
}

function isId(value: unknown): value is string {
  return typeof value === "string" && SNOWFLAKE.test(value);
}

function isIdList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(isId);
}

function personOf({ sub, name, av }: { sub: string; name: string; av?: string | null }): Face & { sub: string } {
  return { sub, name: cleanText(name, NAME_MAX) ?? "Discord", avatar: avatarUrl(sub, av ?? null) };
}
