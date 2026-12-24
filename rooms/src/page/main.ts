import { CHAT_MAX, CLOSE, QUALITIES, ROOM_ID, above, type ClientMessage, type EndReason, type Knocker, type Quality, type RoomFace, type ServerMessage } from "../protocol";
import { abilities, dropSession, dropStored, loginOf, ownerLink, readSession, readStored, store, storeSession, type Login, type PageFacts } from "./browser";
import { supportOf, type CaptureFacts, type Platform, type Surface } from "./capture";
import { patch } from "./patch";
import { OwnerMedia, ViewerMedia } from "./peer";
import { FORMAT, formatsOf, type Falls, type Format } from "./quality";
import { FEED_CUES, SOUNDS_KEY, ScreenSound, Sounds, VOLUME_KEY, readPrefs, readVolume, webAudio, type Cue, type SoundPrefs } from "./sounds";
import { type Key, type Lang } from "./strings";
import {
  bar,
  dialogs,
  docks,
  feedList,
  gate,
  idleNotice,
  idleSaid,
  tabs,
  isLive,
  isOwner,
  knockNotice,
  pageIcon,
  pageTitle,
  searching,
  sentNow,
  sharingNow,
  sheet,
  showsScreen,
  slowNotice,
  soundChip,
  stageMessage,
  textOf,
  warning,
  SETTINGS_TABS,
  type Draft,
  type Panel,
  type SettingsTab,
  type State,
  type View,
} from "./view";
import { warmEncoder } from "./warm";

const LANG_KEY = "keiko-rooms-lang";
const IDLE_AFTER = 3500;
const NOTICE_FOR = 3200;
const KNOCK_FOR = 8000;
const FADE_MS = 200;
const CONTROLS = "#bar, #docks, #chip, #notice";
const NARROW = matchMedia("(max-width: 640px)");
const PING_EVERY = 30_000;
const COUNT_EVERY = 60_000;
const BEHIND = ["stage", "bar", "docks", "sheet", "tabs", "chip", "warning"];
const END_SLACK = 24;

const $ = <T extends HTMLElement>(selector: string): T => document.querySelector(selector) as T;

const roomId = location.pathname.replace(/^\/+|\/+$/g, "");
const LOGIN_KEY = `keiko-room-discord:${roomId}`;
const TOKEN_KEY = `keiko-room-token:${roomId}`;
const OWNER_KEY = `keiko-room-owner:${roomId}`;
const VISITOR_KEY = `keiko-room-visitor:${roomId}`;
const fragment = new URLSearchParams(location.hash.slice(1));
const fragmentToken = fragment.get("t");
const fragmentLogin = fragment.get("discord");
const remembered = ownerLink(readStored(OWNER_KEY), roomId, Date.now() / 1000);
if (!remembered) dropStored(OWNER_KEY);
if (fragmentToken) storeSession(TOKEN_KEY, fragmentToken);
if (fragmentLogin && fragmentLogin !== "failed") storeSession(LOGIN_KEY, fragmentLogin);
if (fragmentToken || fragmentLogin) history.replaceState(null, "", location.pathname + location.search);

const storedLang = readStored(LANG_KEY) as Lang | null;
const token = fragmentToken ?? readSession(TOKEN_KEY) ?? remembered;
const S: State = {
  lang: storedLang ?? (navigator.language.toLowerCase().startsWith("pt") ? "pt-br" : "en-us"),
  roomId,
  token,
  room: null,
  over: null,
  view: "loading",
  role: null,
  you: null,
  people: [],
  waiting: [],
  search: "",
  feed: [],
  sharing: false,
  everShared: false,
  localSharing: false,
  surface: null,
  preview: false,
  media: "idle",
  measure: null,
  slow: false,
  fakeSlow: false,
  panel: null,
  tab: "general",
  qmenu: false,
  picked: null,
  tip: false,
  unread: 0,
  muted: true,
  volume: readVolume(readStored(VOLUME_KEY)),
  soundSeen: false,
  sounds: readPrefs(readStored(SOUNDS_KEY)),
  idle: false,
  narrow: NARROW.matches,
  fullscreen: false,
  reconnecting: false,
  joinName: "",
  joinPassword: "",
  joinError: null,
  joinBusy: false,
  peekBroken: false,
  chipTip: false,
  slowTip: false,
  discord: false,
  tests: false,
  formats: [],
  format: FORMAT,
  falls: "frames",
  sent: [],
  fell: null,
  login: loginOf(readSession(LOGIN_KEY), roomId, Date.now() / 1000),
  link: loginOf(token, roomId, Date.now() / 1000),
  draft: null,
  saving: "idle",
  saveError: null,
  copiedAt: 0,
  skew: 0,
  idleEnds: null,
  abilities: abilities(pageFacts()),
  support: supportOf(captureFacts(null)),
  warning: null,
  sharingCount: null,
};

let socket: WebSocket | null = null;
let pinger = 0;
let leaving = false;
let retries = 0;
let owner: OwnerMedia | null = null;
let viewer: ViewerMedia | null = null;
let noticeTimer = 0;
let idleTimer = 0;
let screenAwaited = false;
let knockTicket: string | null = null;
let quick = 0;
let counting = 0;
let painting = 0;
let visitorKey = readStored(VISITOR_KEY);
let wired: HTMLFormElement | null = null;
let atEnd = true;
let endAt = 0;
const warned = new Set<number>();
const cache = new Map<string, string>();

const sounds = new Sounds(webAudio(() => new AudioContext()));

const video = (): HTMLVideoElement => $("#screen");
const screenSound = new ScreenSound(video(), () => new AudioContext({ sampleRate: 48_000 }), (track: MediaStreamTrack) => new MediaStream([track]));
const text = (key: Key, values: Record<string, string | number> = {}) => textOf(S, key, values);
const hear = (cue: Cue, from?: string) => sounds.hear(cue, S, from);

function pageFacts(): PageFacts {
  return {
    agent: navigator.userAgent,
    secure: window.isSecureContext,
    capture: Boolean(navigator.mediaDevices?.getDisplayMedia),
    narrow: matchMedia("(max-width: 640px)").matches,
  };
}

function captureFacts(platform: Platform | null): CaptureFacts {
  return {
    sound: abilities(pageFacts()).shareSound,
    agent: navigator.userAgent,
    constraints: Object.keys(navigator.mediaDevices?.getSupportedConstraints?.() ?? {}),
    platform,
  };
}

async function platformOf(): Promise<Platform | null> {
  const data = (navigator as Navigator & { userAgentData?: { platform: string; getHighEntropyValues(hints: string[]): Promise<{ platformVersion?: string }> } }).userAgentData;
  if (!data) return null;

  const values = await data.getHighEntropyValues(["platformVersion"]).catch(() => ({ platformVersion: undefined }));
  return { name: data.platform, version: values.platformVersion ?? null };
}

function region(id: string, html: string): boolean {
  if (cache.get(id) === html) return false;

  const element = document.getElementById(id);
  if (!element) return false;

  const active = document.activeElement as HTMLElement | null;
  const held = active && element.contains(active) ? active : null;
  const caret = held instanceof HTMLInputElement ? held.selectionStart : null;
  const kept = new Set(element.querySelectorAll("[data-keep]"));
  patch(element, html);
  cache.set(id, html);
  for (const slot of element.querySelectorAll("[data-keep]")) if (!kept.has(slot)) cache.delete(slot.id);
  if (held && document.activeElement !== held) {
    const again = held.dataset.key ? element.querySelector<HTMLElement>(`[data-key="${CSS.escape(held.dataset.key)}"]`) : held.id ? document.getElementById(held.id) : null;
    again?.focus({ preventScroll: true });
  }
  const field = document.activeElement;
  if (caret !== null && field instanceof HTMLInputElement && field.selectionStart !== caret) field.setSelectionRange(caret, caret);
  return true;
}

function paint(): void {
  readFeedPlace();
  document.documentElement.lang = S.lang === "pt-br" ? "pt-BR" : "en";
  document.title = pageTitle(S);
  const favicon = $<HTMLLinkElement>('link[rel="icon"]');
  const icon = pageIcon(S);
  if (favicon.getAttribute("href") !== icon) favicon.setAttribute("href", icon);
  const app = $("#app");
  app.dataset.view = S.view;
  app.dataset.role = S.role ?? "";
  app.dataset.panel = S.panel ?? "";
  app.classList.toggle("idle", S.idle && S.view === "room" && !S.panel);
  app.classList.toggle("phone", S.abilities.phone);
  region("gate", gate(S));
  region("sharing-now", sharingNow(S));
  countWhileGated();
  region("bar", bar(S));
  region("slow", slowNotice(S));
  document.getElementById("slow")?.classList.toggle("on", S.slowTip);
  region("docks", docks(S));
  region("tabs", tabs(S));
  const keepSettings = S.view === "room" && S.panel === "settings" && cache.has("sheet") && Boolean(document.getElementById("cfg"));
  if (!keepSettings) region("sheet", sheet(S));
  region("feed", feedList(S));
  region("sent", sentNow(S));
  region("stage-msg", stageMessage(S));
  region("chip", soundChip(S));
  region("dialogs", dialogs(S));
  for (const id of BEHIND) document.getElementById(id)!.inert = $("#dialogs").childElementCount > 0;
  region("warning", warning(S));
  $("#stage").classList.toggle("live", showsScreen(S));
  $("#stage").setAttribute("aria-label", text("stage.label"));
  showVolume();
  if (S.panel === "settings") wireSettings();
  if (S.panel === "chat" && atEnd) scrollFeed();
}

function paintSoon(): void {
  painting ||= requestAnimationFrame(() => {
    painting = 0;
    paint();
  });
}

function countWhileGated(): void {
  const gated = S.view !== "room" && !document.hidden;
  if (gated && !counting) {
    counting = window.setInterval(() => void countSharing(), COUNT_EVERY);
    void countSharing();
  }
  if (!gated && counting) {
    clearInterval(counting);
    counting = 0;
  }
}

async function countSharing(): Promise<void> {
  let count: number | null = null;
  try {
    const response = await fetch("/api/sharing");
    const answer: unknown = response.ok ? await response.json() : null;
    if (typeof answer === "number" && Number.isInteger(answer) && answer >= 0) count = answer;
  } catch {}
  S.sharingCount = count;
  region("sharing-now", sharingNow(S));
}

function set(patch: Partial<State>): void {
  Object.assign(S, patch);
  paint();
}

function notify(message: string): void {
  const notice = $("#notice");
  knockTicket = null;
  notice.className = "";
  notice.inert = false;
  notice.textContent = message;
  notice.classList.add("on");
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => {
    notice.classList.remove("on");
    noticeTimer = window.setTimeout(warnIdle, FADE_MS);
  }, NOTICE_FOR);
}

async function boot(): Promise<void> {
  set({ view: "loading" });
  if (!ROOM_ID.test(roomId)) return set({ view: "bad" });

  let answer: { room: RoomFace; over: EndReason | null; discord?: boolean; tests?: boolean } | null = null;
  try {
    const early = window as Window & { face?: Promise<Response> };
    const asked = early.face ?? fetch(`/api/rooms/${roomId}`, { cache: "no-store" });
    delete early.face;
    const response = await asked;
    if (response.status === 404) return gone();
    if (!response.ok) return set({ view: "lost" });
    answer = (await response.json()) as { room: RoomFace; over: EndReason | null; discord?: boolean; tests?: boolean };
  } catch {
    return set({ view: "lost" });
  }
  if (!storedLang) S.lang = answer.room.lc;
  S.room = answer.room;
  S.discord = Boolean(answer.discord);
  S.tests = Boolean(answer.tests);
  if (S.tests) S.formats = formatsOf(RTCRtpSender.getCapabilities("video")?.codecs ?? []);
  if (fragmentLogin === "failed") S.joinError = text("join.err.discord");
  if (answer.over) return set({ view: "over", over: answer.over });
  if (S.token) return comeBack();
  if (S.login?.owner) return enterAsOwner(S.login);
  if (visitorKey) return comeBack();
  if (answer.room.access === "invite") return set({ view: "invite" });

  set({ view: "join" });
}

function enterAsOwner(login: Login): void {
  set({ view: "entering", login, joinError: null });
  connect({ t: "join", discord: login.session });
}

function toJoin(): void {
  if (!S.room) return void boot();

  const login = loginOf(readSession(LOGIN_KEY), roomId, Date.now() / 1000);
  if (login?.owner) return enterAsOwner(login);

  set({ view: S.room.access === "invite" && !S.link ? "invite" : "join", joinError: null, login });
}

function comeBack(): void {
  const login = loginOf(readSession(LOGIN_KEY), roomId, Date.now() / 1000);
  connect({ t: "join", token: S.token ?? undefined, discord: login?.session, quiet: true });
}

function remember(key: string | undefined): void {
  if (!key) return;

  visitorKey = key;
  store(VISITOR_KEY, key);
}

function gone(): void {
  dropStored(VISITOR_KEY);
  set({ view: "gone" });
}

function connect(join: Extract<ClientMessage, { t: "join" }>): void {
  leaving = false;
  socket?.close(1000);
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${scheme}://${location.host}/api/rooms/${roomId}/socket`);
  let heard = false;
  socket = ws;
  ws.addEventListener("open", () => ws.send(JSON.stringify({ ...join, key: visitorKey ?? undefined })));
  ws.addEventListener("message", (event) => {
    if (socket !== ws) return;
    heard = true;
    try {
      receive(JSON.parse(String(event.data)) as ServerMessage | { t: "pong" });
    } catch {}
  });
  ws.addEventListener("close", (event) => {
    if (socket === ws) closed(event.code);
  });
  clearInterval(pinger);
  pinger = window.setInterval(() => {
    if (!heard) {
      closed(1006);
      return ws.close();
    }
    heard = false;
    if (ws.readyState === WebSocket.OPEN) ws.send('{"t":"ping"}');
  }, PING_EVERY);
}

function send(message: ClientMessage): void {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

function receive(message: ServerMessage | { t: "pong" }): void {
  switch (message.t) {
    case "welcome":
      return welcome(message);
    case "ice":
      owner?.ice.set(message.servers as RTCIceServer[]);
      viewer?.ice.set(message.servers as RTCIceServer[]);
      return;
    case "roster":
      return set({ people: message.people });
    case "peer-joined":
      void owner?.addPeer(message.peer);
      return;
    case "peer-left":
      owner?.dropPeer(message.peer);
      return;
    case "signal":
      if (owner) void owner.onSignal(message.from, message.data as never);
      else if (viewer) void viewer.onSignal(message.from, message.data as never);
      return;
    case "sharing":
      if (message.on) S.everShared = true;
      if (!message.on) viewer?.ownerGone();
      screenAwaited = message.on && (screenAwaited || !S.sharing);
      set({ sharing: message.on });
      return screenShown();
    case "knock": {
      const { ticket, name, avatar, since, back } = message;
      S.waiting = [...S.waiting, { ticket, name, avatar, since }].sort((left, right) => left.since - right.since);
      paintSoon();
      if (back) return;

      knocked({ ticket, name, avatar, since });
      return hear("knock");
    }
    case "knock-left":
      S.waiting = S.waiting.filter((knocker) => knocker.ticket !== message.ticket);
      answered();
      if (!S.waiting.length) wake();
      return paintSoon();
    case "waiting":
      remember(message.key);
      retries = 0;
      return set({ view: "waiting", joinBusy: false, joinError: null, reconnecting: false });
    case "refused":
      return refused(message.reason, message.retry_in);
    case "denied":
      return set({ view: message.last ? "limit" : "denied" });
    case "removed":
      letGo();
      return set({ view: "removed" });
    case "unanswered":
      return set({ view: "unanswered" });
    case "replaced":
      leaving = true;
      letGo();
      return set({ view: "replaced", panel: null });
    case "settings":
      return settled(message.room);
    case "saved":
      if (quick) {
        quick -= 1;
        return;
      }
      S.saving = "saved";
      S.draft = draftOf(S.room!);
      cache.delete("sheet");
      paint();
      window.setTimeout(() => {
        if (S.saving === "saved") {
          S.saving = "idle";
          wireSettings();
        }
      }, 2000);
      return;
    case "settings-error":
      if (quick) {
        quick -= 1;
        S.picked = null;
        notify(text(message.code === "premium" ? "settings.err.premium" : "settings.err.value"));
        return paint();
      }
      S.saving = "error";
      S.saveError = text(message.code === "premium" ? "settings.err.premium" : "settings.err.value");
      return wireSettings();
    case "full":
      notify(text(premiumOnly() ? "notice.fullPremium" : "notice.full"));
      return;
    case "feed":
      return feed(message.item);
    case "idle":
      return idled(message.closes_at);
    case "over":
      leaving = true;
      S.idleEnds = null;
      dropIdle();
      letGo();
      return set({ view: "over", over: message.reason, panel: null });
    case "gone":
      letGo();
      return gone();
    default:
      return;
  }
}

function letGo(): void {
  owner?.stop();
  viewer?.stop();
  owner = null;
  viewer = null;
  Object.assign(S, { format: FORMAT, falls: "frames", sent: [], fell: null, fakeSlow: false } satisfies Partial<State>);
}

function settled(room: RoomFace): void {
  const was = draftOf(S.room!);
  const is = draftOf(room);
  S.room = room;
  S.picked = null;
  void owner?.setQuality(room.quality);
  for (const field of ["subject", "access", "seats", "quality"] as const) {
    if (!S.draft || S.draft[field] !== was[field] || was[field] === is[field]) continue;

    S.draft = { ...S.draft, [field]: is[field] };
    cache.delete("sheet");
  }
  paint();
}

function welcome(message: Extract<ServerMessage, { t: "welcome" }>): void {
  const cue: Cue | null = S.view === "waiting" ? "admitted" : retries ? "back" : null;
  retries = 0;
  S.skew = message.now - Date.now();
  remember(message.key);
  S.role = message.role;
  S.you = message.you;
  S.room = message.room;
  S.people = message.roster;
  S.waiting = message.waiting;
  answered();
  S.feed = message.feed;
  S.sharing = message.sharing;
  S.everShared = S.everShared || message.sharing;
  S.reconnecting = false;
  S.joinBusy = false;
  S.idleEnds = null;
  S.picked = null;
  quick = 0;
  if (S.saving === "saving") S.saving = "idle";
  if (message.role === "owner") {
    if (message.token) Object.assign(S, { token: message.token, link: loginOf(message.token, roomId, Date.now() / 1000) } satisfies Partial<State>);
    if (S.token) store(OWNER_KEY, S.token);
    if (!owner && S.abilities.canShare) void warmEncoder(message.room.quality);
    owner ??= new OwnerMedia(send, message.room.quality, mediaChanged, () => notify(text("notice.lowered")), S.tests);
    void owner.setQuality(message.room.quality);
    owner.closeAll();
    if (owner.stream) send({ t: "sharing", on: true });
  } else {
    viewer ??= new ViewerMedia(send, mediaChanged);
    playScreen();
  }
  set({ view: "room" });
  void video().play().catch(() => {});
  if (cue) hear(cue);
}

function mediaChanged(): void {
  if (owner) {
    S.localSharing = Boolean(owner.stream);
    S.surface = owner.surface;
    if (!owner.stream) {
      S.warning = null;
      S.preview = false;
    }
    S.measure = owner.measure;
    S.sent = owner.sent;
    S.fell = owner.fell;
    const element = video();
    const shown = S.preview ? owner.stream : null;
    if (element.srcObject !== shown) {
      element.srcObject = shown;
      element.muted = true;
      if (shown) void element.play().catch(() => {});
    }
  }
  if (viewer) {
    S.media = viewer.state;
    S.measure = viewer.measure;
    S.slow = viewer.slow;
    const element = video();
    if (viewer.stream.getTracks().length && element.srcObject !== viewer.stream) element.srcObject = viewer.stream;
    playScreen();
    void element.play().catch(() => {});
  }
  paint();
  screenShown();
}

function playScreen(): void {
  if (!viewer) return;

  const [track] = viewer.state === "idle" ? [] : viewer.stream.getAudioTracks();
  screenSound.set(track ?? null, S.muted ? 0 : S.volume / 100);
}

function showVolume(): void {
  const group = document.querySelector<HTMLElement>(".vol");
  if (!group) return;

  const shown = S.muted ? 0 : S.volume;
  const range = group.querySelector<HTMLInputElement>("input")!;
  const button = group.querySelector<HTMLButtonElement>("button")!;
  const label = text(S.muted ? "bar.unmute" : "bar.mute");
  group.toggleAttribute("data-muted", S.muted);
  if (range.valueAsNumber !== shown) range.valueAsNumber = shown;
  range.setAttribute("aria-valuetext", `${shown}%`);
  group.querySelector("output")!.textContent = `${shown}%`;
  button.setAttribute("aria-label", label);
  button.title = `${label} (M)`;
}

function setVolume(value: number): void {
  S.soundSeen = true;
  S.muted = value === 0;
  if (value > 0) {
    S.volume = value;
    store(VOLUME_KEY, String(value));
  }
  playScreen();
  void video().play().catch(() => {});
  paint();
}

function screenShown(): void {
  if (!screenAwaited || !isLive(S)) return;

  screenAwaited = false;
  hear("shared");
}

function refused(reason: string, retryIn?: number): void {
  leaving = true;
  letGo();
  S.joinBusy = false;
  S.reconnecting = false;
  if (reason === "wrong_password") return set({ view: "join", joinError: text("join.err.password") });
  if (reason === "bad_name") return set({ view: "join", joinError: text("join.err.name") });
  if (reason === "bad_login") {
    dropSession(LOGIN_KEY);
    return set({ view: "join", login: null, joinError: text("join.err.discord") });
  }
  if (reason === "slow_down") return set({ view: "join", joinError: text("join.err.slow", { seconds: retryIn ?? 60 }) });
  if (reason === "ask") return set({ view: "join" });
  if (reason === "no_asks") return set({ view: "limit" });
  if (reason === "full") return set({ view: "full" });
  if (reason === "invite_only") return set({ view: "invite" });
  if (reason === "bad_link" && S.token === remembered) {
    dropStored(OWNER_KEY);
    return set({ token: null, link: null, view: S.room?.access === "invite" ? "invite" : "join" });
  }

  set({ view: "bad" });
}

function closed(code: number): void {
  clearInterval(pinger);
  socket = null;
  if (leaving || S.view === "over") return;
  if (code === CLOSE.gone) return gone();
  if (code === CLOSE.badLink) return set({ view: "bad" });

  const wasIn = S.view === "room" || S.view === "waiting";
  if (!wasIn && !S.reconnecting) {
    if (S.view === "entering" || S.view === "loading") return set({ view: "lost" });
    if (S.view === "join" && S.joinBusy) set({ joinBusy: false, joinError: text("join.err.network") });
    return;
  }
  if (wasIn) {
    hear("dropped");
    owner?.closeAll();
    viewer?.ownerGone();
  }
  if ((S.token || visitorKey) && retries < 6) {
    retries += 1;
    set({ view: "lost", reconnecting: true });
    window.setTimeout(comeBack, Math.min(8000, 500 * 2 ** retries));
    return;
  }
  set({ view: "lost", reconnecting: false });
}

function feed(item: State["feed"][number]): void {
  S.feed = [...S.feed, item].slice(-100);
  if (item.kind === "chat" && item.peer !== S.you && S.panel !== "chat") S.unread += 1;
  if (item.kind === "chat" && item.peer === S.you) toFeedEnd();
  if (item.kind === "joined" && isOwner(S) && item.peer !== S.you) notify(text("notice.joined", { name: item.name }));
  paint();
  const cue = FEED_CUES[item.kind];
  if (cue) hear(cue, item.peer);
}

function knocked(knocker: Knocker): void {
  wake();
  if (!isOwner(S) || S.panel === "people") return;

  const notice = $("#notice");
  knockTicket = knocker.ticket;
  notice.className = "knock";
  notice.inert = false;
  notice.innerHTML = knockNotice(S, knocker);
  void notice.offsetWidth;
  notice.classList.add("on");
  holdKnock();
}

function holdKnock(): void {
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => {
    const notice = $("#notice");
    if (notice.matches(":hover") || notice.contains(document.activeElement)) return holdKnock();

    dropKnock();
  }, KNOCK_FOR);
}

function dropKnock(): void {
  if (!knockTicket) return;

  const notice = $("#notice");
  const focused = notice.contains(document.activeElement);
  knockTicket = null;
  clearTimeout(noticeTimer);
  notice.classList.remove("on");
  notice.inert = true;
  window.setTimeout(() => {
    if (!knockTicket && notice.classList.contains("knock")) notice.replaceChildren();
    warnIdle();
  }, FADE_MS);
  if (focused) (document.querySelector<HTMLElement>('[data-act="waiting"]') ?? document.querySelector<HTMLElement>('[data-act="panel"][data-arg="people"]'))?.focus({ preventScroll: true });
}

function idled(closes: number | null): void {
  S.idleEnds = closes;
  if (closes === null) return dropIdle();

  hear("ending");
  warnIdle();
}

function warnIdle(): void {
  if (!S.idleEnds || S.view !== "room" || !isOwner(S) || knockTicket) return;

  const notice = $("#notice");
  clearTimeout(noticeTimer);
  notice.className = "ends";
  notice.inert = false;
  notice.innerHTML = idleNotice(S);
  void notice.offsetWidth;
  notice.classList.add("on");
}

function dropIdle(): void {
  const notice = $("#notice");
  if (!notice.classList.contains("ends")) return;

  notice.classList.remove("on");
  notice.inert = true;
}

function keepOpen(): void {
  send({ t: "keep" });
  S.idleEnds = null;
  notify(text("notice.kept"));
}

function answered(): void {
  if (knockTicket && !S.waiting.some((knocker) => knocker.ticket === knockTicket)) dropKnock();
}

function premiumOnly(): boolean {
  const room = S.room!;
  return room.limits.viewers !== null && room.seats !== null && room.seats >= room.limits.viewers;
}

function draftOf(room: RoomFace): Draft {
  return { subject: room.subject ?? "", access: room.access, seats: room.seats, quality: room.quality, password: "keep", newPassword: "" };
}

function friendlyPassword(): string {
  const words = text("settings.password.words").split(" ");
  const random = crypto.getRandomValues(new Uint8Array(2));
  return `${words[random[0]! % words.length]}${10 + (random[1]! % 90)}`;
}

function changes(): Extract<ClientMessage, { t: "settings" }> | null {
  const draft = S.draft;
  const room = S.room;
  if (!draft || !room) return null;

  const message: Extract<ClientMessage, { t: "settings" }> = { t: "settings" };
  const subject = draft.subject.trim();
  if ((subject || null) !== room.subject) message.subject = subject || null;
  if (draft.access !== room.access) message.access = draft.access;
  if (draft.seats !== room.seats) message.seats = draft.seats;
  if (draft.quality !== room.quality) message.quality = draft.quality;
  if (draft.password === "new") message.password = draft.newPassword;
  if (draft.password === "remove" && room.password) message.password = null;
  return Object.keys(message).length > 1 ? message : null;
}

function changed(message: Extract<ClientMessage, { t: "settings" }>): string {
  const fields: Array<[keyof typeof message, Key]> = [
    ["subject", "settings.subject"],
    ["quality", "settings.quality"],
    ["seats", "settings.seats"],
    ["access", "settings.access"],
    ["password", "settings.password"],
  ];
  const names = fields.filter(([field]) => field in message).map(([, key]) => text(key).toLocaleLowerCase(S.lang));
  return new Intl.ListFormat(S.lang, { type: "conjunction" }).format(names);
}

function selectTab(tab: SettingsTab): void {
  S.tab = tab;
  for (const button of document.querySelectorAll<HTMLElement>(".cfg-tab")) {
    const on = button.dataset.arg === tab;
    button.setAttribute("aria-selected", String(on));
    button.tabIndex = on ? 0 : -1;
  }
  for (const panel of document.querySelectorAll(".tp")) panel.classList.toggle("on", panel.id === `cfgp-${tab}`);
  document.querySelector(".cfg-sc")?.scrollTo({ top: 0 });
  document.getElementById(`cfgtab-${tab}`)?.focus();
}

function wireSettings(): void {
  const form = document.getElementById("cfg") as HTMLFormElement | null;
  if (!form) return;

  const save = $("#cfg-save") as HTMLButtonElement;
  const why = $("#save-why");
  const pending = changes();
  const needsPassword = S.draft?.password === "new" && !S.draft.newPassword.trim();
  save.disabled = !pending || needsPassword || S.saving === "saving";
  save.textContent = text(S.saving === "saving" ? "settings.saving" : "settings.save");
  why.classList.toggle("ok", S.saving === "saved" && !pending);
  why.classList.toggle("bad", S.saving === "error");
  why.textContent =
    S.saving === "error" && S.saveError
      ? S.saveError
      : needsPassword
        ? text("settings.needPassword")
        : S.saving === "saved" && !pending
          ? text("settings.saved")
          : !pending
            ? text("settings.unchanged")
            : S.saving === "saving"
              ? ""
              : text("settings.pending", { list: changed(pending) });
  const testIdle = form.querySelector<HTMLButtonElement>('[data-act="testIdle"]');
  if (testIdle) testIdle.disabled = S.localSharing;
  if (form === wired) return;

  wired = form;
  form.addEventListener("input", (event) => {
    const field = event.target as HTMLInputElement;
    const draft = S.draft!;
    if (field.name === "subject") draft.subject = field.value;
    if (field.name === "access") draft.access = field.value as Draft["access"];
    if (field.name === "seats") draft.seats = field.value === "unlimited" ? null : Number(field.value);
    if (field.name === "quality") draft.quality = field.value as Quality;
    if (field.name === "newPassword") draft.newPassword = field.value;
    if (S.saving !== "saving") S.saving = "idle";
    S.saveError = null;
    wireSettings();
  });
  form.addEventListener("change", (event) => {
    if ((event.target as HTMLInputElement).name === "access") {
      cache.delete("sheet");
      paint();
    }
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const message = changes();
    if (!message || save.disabled) return;
    S.saving = "saving";
    wireSettings();
    send(message);
  });
}

function scrollFeed(): void {
  const list = document.getElementById("feed");
  if (!list) return;

  list.scrollTop = list.scrollHeight;
  endAt = list.scrollTop;
}

function toFeedEnd(): void {
  atEnd = true;
  endAt = 0;
}

function readFeedPlace(): void {
  const list = document.getElementById("feed");
  if (!list) return;

  const near = list.scrollHeight - list.scrollTop - list.clientHeight < END_SLACK;
  atEnd = near || (atEnd && list.scrollTop >= endAt);
}

function choose(): void {
  if (!owner || !S.abilities.canShare) return;
  if (!S.support.sound) return void share(null);

  openPanel("share");
  document.querySelector<HTMLElement>(".pk-o")?.focus();
}

async function share(surface: Surface | null): Promise<void> {
  if (!owner || !S.abilities.canShare) return;

  if (S.panel === "share") set({ panel: null });
  const media = owner;
  const switching = Boolean(media.stream);
  const result = await media.capture(surface, S.support);
  if (owner !== media) return;

  if (result === "ok") {
    if (!switching && !media.recordsPage) hear("shared");
    S.everShared = true;
    S.warning = media.warning(S.support);
    if (!S.warning) notify(text("notice.shared"));
  } else if (result === "cancelled") notify(text(switching ? "notice.cancelled" : "notice.notShared"));
  else notify(text("notice.shareFailed"));
  mediaChanged();
}

async function soundFromTab(): Promise<void> {
  if (!owner) return;

  const media = owner;
  const result = await media.soundFromTab(S.support);
  if (owner !== media) return;

  if (result === "ok") {
    S.warning = null;
    notify(text("notice.tabSound"));
  } else notify(text(result === "silent" ? "notice.tabSilent" : result === "cancelled" ? "notice.cancelled" : "notice.shareFailed"));
  paint();
}

async function dropSound(): Promise<void> {
  if (!owner) return;

  await owner.dropSound();
  S.warning = null;
  notify(text("notice.soundDropped"));
  paint();
}

async function copyLink(): Promise<void> {
  const link = `${location.origin}/${roomId}`;
  try {
    await navigator.clipboard.writeText(link);
    S.copiedAt = Date.now();
    notify(text("notice.copied"));
    window.setTimeout(paint, 2050);
  } catch {
    (document.getElementById("cfg-link") as HTMLInputElement | null)?.select();
    notify(text("notice.copyFailed"));
  }
  paint();
}

async function toggleFullscreen(): Promise<void> {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    notify(text("notice.fullscreen"));
  }
}

function openPanel(panel: Panel): void {
  if (S.panel === panel) return closePanel();

  if (panel === "settings") {
    S.draft = draftOf(S.room!);
    S.tab = "general";
    S.saving = "idle";
    S.saveError = null;
    cache.delete("sheet");
  }
  if (panel === "chat") {
    S.unread = 0;
    toFeedEnd();
  }
  if (panel === "people") dropKnock();
  set({ panel, idle: false, search: "" });
  document.querySelector<HTMLElement>("#dialogs button")?.focus();
  if (panel === "chat" && !S.narrow) (document.getElementById("say-text") as HTMLInputElement | null)?.focus();
}

function clearSearch(): void {
  set({ search: "" });
  document.getElementById(searching(S) ? "find" : "ps-wait")?.focus({ preventScroll: true });
}

function closePanel(): void {
  const was = S.panel;
  S.draft = null;
  set({ panel: null, search: "" });
  const opener = was === "share" ? '[data-act="share"]' : `[data-act="panel"][data-arg="${was}"]`;
  if (document.activeElement === document.body) document.querySelector<HTMLElement>(opener)?.focus({ preventScroll: true });
}

function showWaiting(): void {
  dropKnock();
  if (S.panel !== "people") openPanel("people");
  document.getElementById("ps-wait")?.focus({ preventScroll: true });
}

const ACTIONS: Record<string, (arg: string | undefined) => void> = {
  panel: (arg) => openPanel(arg as Panel),
  close: () => closePanel(),
  tab: (tab) => selectTab(tab as SettingsTab),
  tip: () => {
    S.qmenu = false;
    set({ tip: !S.tip });
  },
  qmenu: () => {
    set({ qmenu: !S.qmenu, tip: false });
    document.querySelector<HTMLElement>(S.qmenu ? '.qm-o[aria-checked="true"]' : ".qb")?.focus();
  },
  quality: (arg) => pickQuality(arg as Quality),
  waiting: () => showWaiting(),
  clearSearch: () => clearSearch(),
  mute: () => setVolume(S.muted ? S.volume : 0),
  fullscreen: () => void toggleFullscreen(),
  share: () => choose(),
  capture: (surface) => void share(surface as Surface),
  unshare: () => {
    owner?.unshare();
    document.querySelector<HTMLElement>('[data-key="share-cta"]')?.focus({ preventScroll: true });
  },
  preview: () => {
    S.preview = !S.preview;
    mediaChanged();
    document.querySelector<HTMLElement>('[data-act="preview"]')?.focus({ preventScroll: true });
  },
  tabSound: () => void soundFromTab(),
  dropSound: () => void dropSound(),
  dismiss: () => dismiss(),
  copy: () => void copyLink(),
  approve: (ticket) => admit(ticket!, true),
  deny: (ticket) => admit(ticket!, false),
  remove: (peer) => send({ t: "remove", peer: peer! }),
  end: () => send({ t: "end" }),
  keep: () => keepOpen(),
  testIdle: () => send({ t: "test-idle" }),
  leave: () => {
    leaving = true;
    socket?.close(1000);
    letGo();
    set({ view: "left", panel: null, role: null });
  },
  leaveQueue: () => {
    leaving = true;
    send({ t: "cancel" });
    set({ view: "join" });
  },
  toJoin: () => toJoin(),
  otherName: () => {
    dropSession(LOGIN_KEY);
    set({ login: null, joinError: null });
    document.getElementById("join-name")?.focus();
  },
  rejoin: () => {
    if (!S.room || !(S.token || visitorKey)) return toJoin();

    set({ view: "loading" });
    comeBack();
  },
  retryMedia: () => viewer?.retry(),
  emoji: () => togglePicker(!pickerOpen()),
  pick: (emoji) => {
    const field = document.getElementById("say-text") as HTMLInputElement | null;
    togglePicker(false);
    if (!field || !emoji) return;
    if (field.value.length + emoji.length <= CHAT_MAX) {
      field.setRangeText(emoji, field.selectionStart ?? field.value.length, field.selectionEnd ?? field.value.length, "end");
    }
    field.focus();
  },
  passwordMode: (arg) => {
    const draft = S.draft!;
    draft.password = arg as Draft["password"];
    draft.newPassword = arg === "new" ? friendlyPassword() : "";
    cache.delete("sheet");
    paint();
    if (arg === "new") {
      const field = document.getElementById("cfg-password") as HTMLInputElement | null;
      field?.focus();
      field?.select();
    }
  },
};

function dismiss(): void {
  const focused = $("#warning").contains(document.activeElement);
  set({ warning: null });
  if (focused) document.querySelector<HTMLElement>('[data-act="share"]')?.focus({ preventScroll: true });
}

function pickQuality(quality: Quality): void {
  const room = S.room!;
  if (above(quality, room.limits.quality) || quality === (S.picked ?? room.quality)) return;

  quick += 1;
  send({ t: "settings", quality });
  set({ picked: quality });
}

function closeMenus(focus: boolean): boolean {
  if (!S.qmenu && !S.tip && !S.slowTip) return false;

  const button = S.qmenu ? ".qb" : S.tip ? ".idb" : null;
  set({ qmenu: false, tip: false, slowTip: false });
  if (focus && button) document.querySelector<HTMLElement>(button)?.focus();
  return true;
}

function admit(ticket: string, allow: boolean): void {
  send({ t: "admit", ticket, allow });
  if (ticket === knockTicket) dropKnock();
}

function pickerOpen(): boolean {
  return document.getElementById("emoji")?.hidden === false;
}

function togglePicker(open: boolean): void {
  const picker = document.getElementById("emoji");
  if (!picker) return;

  picker.hidden = !open;
  document.querySelector('[data-act="emoji"]')?.setAttribute("aria-expanded", String(open));
  if (open) (picker.querySelector("button") as HTMLButtonElement | null)?.focus();
}

function joinSubmit(form: HTMLFormElement): void {
  const password = (form.elements.namedItem("password") as HTMLInputElement | null)?.value ?? "";
  S.joinPassword = password;
  if (S.link) {
    set({ joinBusy: true, joinError: null });
    return connect({ t: "join", token: S.link.session });
  }
  if (S.login) {
    set({ joinBusy: true, joinError: null });
    return connect({ t: "join", discord: S.login.session, password: password || undefined });
  }
  const name = (form.elements.namedItem("name") as HTMLInputElement).value.trim();
  S.joinName = name;
  if (!name || name.length > 32) return set({ joinError: text("join.err.name") });

  set({ joinBusy: true, joinError: null });
  connect({ t: "join", name, password: password || undefined });
}

function wake(): void {
  if (S.idle) set({ idle: false });
  clearTimeout(idleTimer);
  idleTimer = window.setTimeout(() => {
    if (S.view === "room" && !S.panel && !held()) set({ idle: true });
  }, IDLE_AFTER);
}

function held(): boolean {
  const focused = document.activeElement;
  if (isOwner(S) && S.waiting.length) return true;
  if (S.qmenu || S.tip) return true;
  if (focused?.closest(CONTROLS) && focused.matches(":focus-visible")) return true;

  return Boolean(document.querySelector(`:is(${CONTROLS}):hover`));
}

function typing(element: Element | null): boolean {
  return Boolean(element && ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName));
}

document.addEventListener("click", (event) => {
  const target = event.target as HTMLElement;
  if (pickerOpen() && !target.closest("#emoji, [data-act=emoji]")) togglePicker(false);
  if ((S.qmenu && !target.closest(".qw")) || (S.tip && !target.closest(".idw")) || (S.slowTip && !target.closest("#slow"))) closeMenus(false);
  const element = target.closest<HTMLElement>("[data-act]");
  if (!element) return;
  const stop = target.closest("[data-stop]");
  if (stop && element.contains(stop)) return;
  event.preventDefault();
  ACTIONS[element.dataset.act!]?.(element.dataset.arg);
});

document.addEventListener("submit", (event) => {
  const form = event.target as HTMLFormElement;
  if (form.id === "join") {
    event.preventDefault();
    joinSubmit(form);
  }
  if (form.id === "say") {
    event.preventDefault();
    const field = form.elements.namedItem("text") as HTMLInputElement;
    const message = field.value.trim();
    if (message) send({ t: "chat", text: message });
    field.value = "";
    field.focus();
  }
});

document.addEventListener("change", (event) => {
  const field = event.target as HTMLSelectElement;
  if (field.dataset.change === "lang") {
    store(LANG_KEY, field.value);
    cache.clear();
    if (S.draft) cache.delete("sheet");
    set({ lang: field.value as Lang });
  }
  if (field.dataset.change === "sounds") {
    S.sounds = { ...S.sounds, [field.value as keyof SoundPrefs]: (event.target as HTMLInputElement).checked };
    store(SOUNDS_KEY, JSON.stringify(S.sounds));
    const people = document.querySelector<HTMLInputElement>('[data-change="sounds"][value="people"]');
    if (people) people.disabled = !S.sounds.on;
  }
  if (field.name === "format") {
    S.format = field.value as Format;
    owner?.setFormat(S.format);
  }
  if (field.name === "falls") {
    S.falls = field.value as Falls;
    owner?.setFalls(S.falls);
  }
  if (field.dataset.change === "slow") {
    const slow = (event.target as HTMLInputElement).checked;
    (owner ?? viewer)?.setSlow(slow);
    set({ fakeSlow: slow });
  }
});

document.addEventListener(
  "error",
  (event) => {
    if ((event.target as Element | null)?.classList?.contains("peek-img")) set({ peekBroken: true });
  },
  true,
);

document.addEventListener("mouseover", (event) => {
  const target = event.target as Element | null;
  const chip = Boolean(target?.closest?.(".qw"));
  const slow = Boolean(target?.closest?.("#slow"));
  if (chip !== S.chipTip || slow !== S.slowTip) set({ chipTip: chip, slowTip: slow });
});

document.addEventListener("input", (event) => {
  const field = event.target as HTMLInputElement;
  if (field.dataset.change === "volume") setVolume(field.valueAsNumber);
  if (field.id === "join-name") {
    S.joinName = field.value;
    const go = document.querySelector<HTMLButtonElement>('[data-key="join-go"]');
    if (go) go.disabled = S.joinBusy || !field.value.trim();
  }
  if (field.id === "join-password") S.joinPassword = field.value;
  if (field.id === "find") set({ search: field.value });
});

document.addEventListener("keydown", (event) => {
  wake();
  if (event.key === "Escape") {
    if (knockTicket && $("#notice").contains(document.activeElement)) {
      event.preventDefault();
      return dropKnock();
    }
    if (closeMenus(true)) return event.preventDefault();
    if (S.search && (event.target as HTMLElement).id === "find") {
      event.preventDefault();
      return clearSearch();
    }
    if (S.warning && $("#warning").contains(document.activeElement)) {
      event.preventDefault();
      return dismiss();
    }
    const hovered = document.querySelector<HTMLElement>(".idw:hover");
    if (hovered && !hovered.classList.contains("hush")) {
      hovered.classList.add("hush");
      hovered.addEventListener("pointerleave", () => hovered.classList.remove("hush"), { once: true });
      return event.preventDefault();
    }
    if (pickerOpen()) {
      event.preventDefault();
      togglePicker(false);
      document.getElementById("say-text")?.focus();
      return;
    }
    if (S.panel) {
      event.preventDefault();
      return closePanel();
    }
    if (knockTicket) {
      event.preventDefault();
      dropKnock();
    }
    return;
  }
  const item = (event.target as HTMLElement).closest?.<HTMLElement>(".qm-o, .pk-o");
  const move = { ArrowDown: 1, ArrowUp: -1 }[event.key as string];
  if (item && (move || event.key === "Home" || event.key === "End")) {
    event.preventDefault();
    const items = [...item.parentElement!.querySelectorAll<HTMLElement>(":scope > .qm-o, :scope > .pk-o")];
    const at = items.indexOf(item);
    const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (at + move! + items.length) % items.length;
    return items[next]?.focus();
  }
  const tab = (event.target as HTMLElement).closest?.<HTMLElement>(".cfg-tab");
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key as string];
  if (tab && (step || event.key === "Home" || event.key === "End")) {
    event.preventDefault();
    const at = SETTINGS_TABS.indexOf(tab.dataset.arg as SettingsTab);
    const next = event.key === "Home" ? 0 : event.key === "End" ? SETTINGS_TABS.length - 1 : (at + step! + SETTINGS_TABS.length) % SETTINGS_TABS.length;
    return selectTab(SETTINGS_TABS[next]!);
  }
  if (typing(event.target as Element) || event.altKey || event.metaKey || event.ctrlKey || S.view !== "room") return;

  const keys: Record<string, () => void> = {
    f: () => void toggleFullscreen(),
    m: () => ACTIONS.mute!(undefined),
    p: () => openPanel("people"),
    c: () => openPanel("chat"),
    s: () => openPanel("settings"),
    "?": () => openPanel("keys"),
  };
  if (isOwner(S)) Object.assign(keys, { e: () => showWaiting(), t: () => choose() });
  const action = keys[event.key.toLowerCase()];
  if (action) {
    event.preventDefault();
    action();
  }
});

$("#notice").addEventListener("pointerleave", () => knockTicket && holdKnock());
document.addEventListener("focusin", (event) => {
  if (S.qmenu && !(event.target as HTMLElement).closest(".qw")) set({ qmenu: false });
});
$("#notice").addEventListener("focusout", (event) => {
  if (knockTicket && !$("#notice").contains(event.relatedTarget as Node | null)) holdKnock();
});
document.addEventListener("pointermove", wake, { passive: true });
document.addEventListener("pointerdown", wake, { passive: true });
for (const gesture of ["pointerdown", "pointerup", "keydown"]) document.addEventListener(gesture, () => sounds.unlock(), { capture: true });
document.addEventListener("visibilitychange", countWhileGated);
document.addEventListener("fullscreenchange", () => set({ fullscreen: Boolean(document.fullscreenElement) }));
NARROW.addEventListener("change", () => {
  cache.delete("sheet");
  set({ abilities: abilities(pageFacts()), narrow: NARROW.matches });
});
void platformOf().then((platform) => set({ support: supportOf(captureFacts(platform)) }));
new ResizeObserver(() => $("#app").style.setProperty("--warn-h", `${$("#warning").offsetHeight}px`)).observe($("#warning"));
video().addEventListener("resize", () => {
  const { videoWidth, videoHeight } = video();
  if (videoWidth && videoHeight) $("#app").style.setProperty("--ratio", String(videoHeight / videoWidth));
});

window.setInterval(() => {
  const expires = S.room?.expires_at;
  if (S.view !== "room" || !expires) return;

  const left = expires * 1000 - (Date.now() + S.skew);
  for (const [minutes, key] of [
    [10, "notice.ends10"],
    [1, "notice.ends1"],
  ] as const) {
    if (left <= minutes * 60_000 && left > 0 && !warned.has(minutes)) {
      warned.add(minutes);
      if (minutes === 10 && left < 60_000) continue;
      notify(text(key));
      if (minutes === 10) hear("ending");
    }
  }
  const idle = document.querySelector("#notice.ends .kn-t");
  if (idle && S.idleEnds) idle.textContent = idleSaid(S);
  if (S.panel === "people") paint();
}, 5000);

void boot();
wake();
