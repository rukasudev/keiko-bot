import { MAX_ASKS, QUALITIES, above, type EndReason, type FeedItem, type Knocker, type Person, type Quality, type Role, type RoomFace } from "../protocol";
import type { Abilities, Login, ShareBlock } from "./browser";
import { SURFACES, type Support, type Surface, type Warning } from "./capture";
import { discordMark, icon, type IconName } from "./icons";
import type { Measure } from "./peer";
import { FALLS, FORMAT, MODES, ladderHeight, type Falls, type Format, type Sent } from "./quality";
import { VOLUME_MAX, VOLUME_STEP, type SoundPrefs } from "./sounds";
import { LANGS, translate, type Key, type Lang } from "./strings";

export type View =
  | "loading"
  | "entering"
  | "join"
  | "waiting"
  | "room"
  | "denied"
  | "unanswered"
  | "limit"
  | "full"
  | "invite"
  | "bad"
  | "gone"
  | "over"
  | "removed"
  | "replaced"
  | "lost"
  | "left";

export type Panel = null | "people" | "settings" | "chat" | "keys" | "end" | "share";

export type SettingsTab = "general" | "quality" | "access";

export const SETTINGS_TABS: SettingsTab[] = ["general", "quality", "access"];

export interface Draft {
  subject: string;
  access: "approval" | "invite";
  seats: number | null;
  quality: Quality;
  password: "keep" | "new" | "remove";
  newPassword: string;
}

export interface State {
  lang: Lang;
  peekBroken: boolean;
  chipTip: boolean;
  slowTip: boolean;
  roomId: string;
  token: string | null;
  room: RoomFace | null;
  over: EndReason | null;
  view: View;
  role: Role | null;
  you: string | null;
  people: Person[];
  waiting: Knocker[];
  search: string;
  feed: FeedItem[];
  sharing: boolean;
  everShared: boolean;
  localSharing: boolean;
  surface: string | null;
  preview: boolean;
  media: "idle" | "connecting" | "live" | "failed";
  measure: Measure | null;
  slow: boolean;
  fakeSlow: boolean;
  panel: Panel;
  tab: SettingsTab;
  qmenu: boolean;
  picked: Quality | null;
  tip: boolean;
  unread: number;
  muted: boolean;
  volume: number;
  soundSeen: boolean;
  sounds: SoundPrefs;
  idle: boolean;
  narrow: boolean;
  fullscreen: boolean;
  reconnecting: boolean;
  joinName: string;
  joinPassword: string;
  joinError: string | null;
  joinBusy: boolean;
  discord: boolean;
  tests: boolean;
  formats: Format[];
  format: Format;
  falls: Falls;
  sent: Sent[];
  fell: Sent | null;
  login: Login | null;
  link: Login | null;
  draft: Draft | null;
  saving: "idle" | "saving" | "saved" | "error";
  saveError: string | null;
  copiedAt: number;
  skew: number;
  idleEnds: number | null;
  abilities: Abilities;
  support: Support;
  warning: Warning;
  sharingCount: number | null;
}

const EMOJI = [
  "😀", "😂", "😍", "😮", "😢", "😡", "👍", "👏",
  "🙌", "🎉", "🔥", "❤️", "🐶", "🦴", "🎮", "🏆",
  "👀", "💯", "✨", "😎", "🤔", "🙏", "👋", "🥳",
];
const EMOJI_RUN = /\p{Extended_Pictographic}(?:\uFE0F|\u200D\p{Extended_Pictographic})*/gu;
const JUMBO_MAX = 27;
const SEARCH_FROM = 20;
const SHARE_BLOCKED: Record<NonNullable<ShareBlock>, Key> = { insecure: "stage.insecure", unsupported: "stage.phone" };
const SURFACE_EMOJI: Record<Surface, string> = { window: "🎮", browser: "📺", monitor: "🖥️" };
const SLOW_SLOT = '<div class="sw" id="slow" role="status" aria-live="polite" data-keep></div>';
const DOT = '<span class="dot" aria-hidden="true"></span>';
const codeOf = (emoji: string): string =>
  [...(emoji.includes("\u200D") ? emoji : emoji.replace(/\uFE0F/g, ""))].map((character) => character.codePointAt(0)!.toString(16)).join("-");
const CLOCKS = new Map<Lang, Intl.DateTimeFormat>();
const DRAWN = new Set(EMOJI.map(codeOf));
const picture = (emoji: string, alt: string): string => `<img class="tw" src="/assets/twemoji/${codeOf(emoji)}.svg" alt="${alt}" draggable="false">`;

const esc = (value: unknown): string =>
  String(value).replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]!);

export function textOf(state: State, key: Key, values: Record<string, string | number> = {}): string {
  return translate(state.lang, key, values);
}

function t(state: State, key: Key, values: Record<string, string | number> = {}): string {
  return esc(translate(state.lang, key, values));
}

export function ownerName(state: State): string {
  return state.room?.owner ?? "Keiko";
}

export function roomTitle(state: State): string {
  return state.room?.subject || textOf(state, "room.of", { owner: ownerName(state) });
}

export function pageTitle(state: State): string {
  if (!state.room) return textOf(state, "page.title");

  const title = roomTitle(state);
  return onAir(state) ? textOf(state, "page.sharing", { title }) : title;
}

export function pageIcon(state: State): string {
  return onAir(state) ? "/assets/keiko-rosto-ao-vivo.png" : "/assets/keiko-rosto.png";
}

function onAir(state: State): boolean {
  return isOwner(state) && isLive(state);
}

export function timeOf(state: State, seconds: number): string {
  let clock = CLOCKS.get(state.lang);
  if (!clock) CLOCKS.set(state.lang, (clock = new Intl.DateTimeFormat(state.lang, { hour: "2-digit", minute: "2-digit" })));
  return clock.format(seconds * 1000);
}

export function viewers(state: State): number {
  return state.people.filter((person) => person.role === "guest").length;
}

export function isOwner(state: State): boolean {
  return state.role === "owner";
}

export function isLive(state: State): boolean {
  return state.view === "room" && (isOwner(state) ? state.localSharing : state.sharing && state.media === "live");
}

export function showsScreen(state: State): boolean {
  return isLive(state) && (!isOwner(state) || state.preview);
}

function slowShown(state: State): boolean {
  return state.fakeSlow || (!isOwner(state) && state.slow && showsScreen(state));
}

function hours(state: State): number {
  return state.room?.limits.hours ?? 6;
}

export function langSelect(state: State, key: string): string {
  const current = LANGS.find((lang) => lang.code === state.lang) ?? LANGS[0]!;
  return `<label class="lang"><span class="sr">${t(state, "lang.label")}</span><span class="lang-now" aria-hidden="true">${current.flag}</span>
    <select data-change="lang" data-key="${key}" aria-label="${t(state, "lang.label")}">${LANGS.map(
      (lang) => `<option value="${lang.code}" ${lang.code === state.lang ? "selected" : ""}>${lang.flag} ${lang.name}</option>`,
    ).join("")}</select></label>`;
}

function avatar(person: { name: string; avatar?: string | null; peer?: string; ticket?: string }, size: number): string {
  if (person.avatar) return `<img class="av" src="${esc(person.avatar)}" alt="" width="${size}" height="${size}" data-size="${size}">`;

  const seed = person.peer ?? person.ticket ?? person.name;
  let hash = 0;
  for (const character of seed) hash = (hash * 31 + character.charCodeAt(0)) >>> 0;
  const initial = Array.from(person.name.trim())[0]?.toUpperCase() ?? "?";
  return `<span class="av c${hash % 7}" data-size="${size}" aria-hidden="true">${esc(initial)}</span>`;
}

function serverMark(state: State, size: number): string {
  const icon = state.room?.server.icon;
  if (icon) return `<img class="srv" src="${esc(icon)}" alt="" width="${size}" height="${size}">`;

  return `<img class="srv keiko" src="/assets/keiko-rosto.png" alt="" width="${size}" height="${size}">`;
}

export function gate(state: State): string {
  if (state.view === "room") return "";

  const owner = ownerName(state);
  const room = state.room;
  const screen = gateScreen(state, owner);
  const serverName = room?.server.name;
  return `<div class="gate-top"><div class="now" id="sharing-now" data-keep></div>${langSelect(state, "lang-gate")}</div>
  <section class="gate" aria-labelledby="gate-t">
    <div class="peek${state.peekBroken ? " bare" : ""}">
      ${state.peekBroken ? "" : `<img class="peek-img" src="/assets/keiko-sentado.png" alt="${t(state, "keiko.alt")}" width="199" height="360">
      <span class="paw left" aria-hidden="true"></span><span class="paw right" aria-hidden="true"></span>`}
      <div class="card">
        ${room && serverName ? `<p class="card-meta">${serverMark(state, 20)}<span>${esc(serverName)}</span></p>` : ""}
        <h1 id="gate-t">${esc(screen.title)}</h1>
        ${screen.text.map((line) => `<p class="card-x">${esc(line)}</p>`).join("")}
        ${screen.wait ? `<p class="card-wait" role="status">${spinner()}${esc(screen.wait)}</p>` : ""}
        ${screen.form ?? ""}
        ${screen.actions ? `<div class="card-a">${screen.actions}</div>` : ""}
      </div>
    </div>
  </section>`;
}

export function sharingNow(state: State): string {
  const count = state.sharingCount;
  if (state.view === "room" || !count) return "";

  const text = count === 1 ? t(state, "now.sharing.one") : t(state, "now.sharing", { count: count.toLocaleString(state.lang) });
  return `<p class="now-l">${DOT}<span>${text}</span></p>`;
}

interface GateScreen {
  title: string;
  text: string[];
  wait?: string;
  form?: string;
  actions?: string;
}

function gateScreen(state: State, owner: string): GateScreen {
  const text = (key: Key, values: Record<string, string | number> = {}) => textOf(state, key, { owner, ...values });
  const button = (act: string, key: Key, primary = true) =>
    `<button class="btn ${primary ? "pri" : ""} big" data-act="${act}" data-key="g-${act}">${t(state, key)}</button>`;
  switch (state.view) {
    case "loading":
      return { title: text("loading"), text: [] };
    case "entering":
      return { title: text("entering"), text: [] };
    case "join":
      return joinScreen(state, owner);
    case "waiting":
      return {
        title: text("wait.title"),
        text: [text("wait.text")],
        wait: text("wait.status"),
        actions: button("leaveQueue", "wait.leave", false),
      };
    case "denied":
      return { title: text("denied.title"), text: [text("denied.text")], actions: button("toJoin", "again.ask") };
    case "unanswered":
      return { title: text("unanswered.title"), text: [text("unanswered.text")], actions: button("toJoin", "again.ask") };
    case "full":
      return {
        title: text("full.title"),
        text: [text("full.text", { seats: state.room?.seats ?? 0 })],
        actions: button("rejoin", "full.again"),
      };
    case "invite":
      return { title: text("invite.title"), text: [text("invite.text")] };
    case "bad":
      return { title: text("bad.title"), text: [text("bad.text")] };
    case "gone":
      return { title: text("gone.title"), text: [text("gone.text")] };
    case "removed":
      return { title: text("removed.title"), text: [text("removed.text")], actions: button("toJoin", "again.ask") };
    case "limit":
      return { title: text("limit.title", { count: MAX_ASKS }), text: [text("limit.text")] };
    case "replaced":
      return { title: text(isOwner(state) ? "replaced.title" : "replaced.guest"), text: [text("replaced.text")], actions: button("rejoin", "replaced.again") };
    case "lost":
      return state.reconnecting
        ? { title: text("lost.title"), text: [], wait: text("lost.retrying") }
        : { title: text("lost.title"), text: [text("lost.text")], actions: button("rejoin", "lost.again") };
    case "left":
      return { title: text("left.title"), text: [text("left.text")], actions: button("rejoin", "lost.again") };
    case "over":
      return overScreen(state, owner);
    default:
      return { title: "", text: [] };
  }
}

function joinScreen(state: State, owner: string): GateScreen {
  const room = state.room!;
  const me = state.link ?? state.login;
  const form = `<form class="join" id="join" novalidate>
      ${joinName(state)}
      ${
        room.password && !state.link
          ? `<label class="fld"><span class="lbl">${t(state, "join.passwordLabel")}</span>
        <input id="join-password" name="password" type="password" autocomplete="off" maxlength="64" value="${esc(state.joinPassword)}" aria-describedby="join-err"></label>`
          : ""
      }
      <p class="err" id="join-err" role="alert">${state.joinError ? esc(state.joinError) : ""}</p>
      <button class="btn pri big" type="submit" data-key="join-go" ${state.joinBusy || (!me && !state.joinName.trim()) ? "disabled" : ""}>${t(state, state.joinBusy ? "join.going" : me ? "join.go" : "join.guest")}</button>
    </form>`;
  return { title: roomTitle(state), text: [textOf(state, "join.lead", { owner })], form };
}

function joinName(state: State): string {
  const login = state.link ?? state.login;
  if (login) {
    const other = state.link ? "" : `<button type="button" class="btn" data-act="otherName" data-key="join-other">${t(state, "join.discord.other")}</button>`;
    return `<div class="fld"><span class="lbl" id="join-me">${t(state, "join.name")}</span>
        <div class="me" role="group" aria-labelledby="join-me">${avatar(login, 32)}<span class="me-n">${esc(login.name)}</span>${other}</div></div>`;
  }
  const typed = `<div class="fld"><input id="join-name" name="name" autocomplete="nickname" maxlength="32" placeholder="${t(state, "join.name")}" aria-label="${t(state, "join.name")}" value="${esc(state.joinName)}" aria-describedby="join-err"></div>`;
  if (!state.discord) return typed;

  return `<div class="fld"><a class="btn big" href="/auth/discord?room=${esc(state.roomId)}" data-key="join-discord" aria-describedby="join-discord-x">${discordMark()}${t(state, "join.discord")}</a>
        <p class="hint" id="join-discord-x">${t(state, "join.discord.hint")}</p></div>
      <p class="or" role="separator"><span>${t(state, "join.or")}</span></p>
      ${typed}`;
}

function overScreen(state: State, owner: string): GateScreen {
  const reason = state.over ?? "owner";
  if (isOwner(state)) {
    const mine: Partial<Record<EndReason, Key>> = { expired: "over.mineExpired.text", replaced: "over.mineReplaced.text", idle: "over.mineIdle.text" };
    return { title: textOf(state, "over.mine.title"), text: [textOf(state, mine[reason] ?? "over.mine.text")] };
  }
  if (reason === "idle") return { title: textOf(state, "over.idle.title"), text: [textOf(state, "over.idle.text")] };
  if (reason === "expired") {
    return { title: textOf(state, "over.expired.title"), text: [textOf(state, "over.expired.text", { hours: hours(state) })] };
  }
  if (reason === "replaced") {
    return { title: textOf(state, "over.replaced.title", { owner }), text: [textOf(state, "over.replaced.text")] };
  }
  return {
    title: textOf(state, "over.owner.title", { owner }),
    text: [textOf(state, "over.owner.text"), textOf(state, "over.owner.next")],
  };
}

export function bar(state: State): string {
  if (state.view !== "room") return "";

  const owner = isOwner(state);
  const id = identity(state);
  if (state.narrow) {
    const leave = owner ? control(state, "panel", "bar.end", "power", { arg: "end", extra: "end" }) : control(state, "leave", "bar.leave", "leave");
    return `<header class="bar">${id}${quality(state)}${SLOW_SLOT}${leave}</header>`;
  }
  const tools = owner
    ? `${state.abilities.canShare ? control(state, "share", state.localSharing ? "bar.switch" : "bar.share", "share", { label: true, shortcut: "T" }) : ""}
       ${control(state, "panel", "bar.settings", "settings", { label: true, arg: "settings", shortcut: "S", pressed: state.panel === "settings" })}
       <span class="sep"></span>${control(state, "panel", "bar.end", "power", { label: true, arg: "end", extra: "end" })}`
    : `${control(state, "panel", "bar.settings", "settings", { arg: "settings", shortcut: "S", pressed: state.panel === "settings" })}
       <span class="sep"></span>${control(state, "leave", "bar.leave", "leave", { label: true })}`;
  return `<header class="bar">${id}
    <div class="meta">${quality(state)}${SLOW_SLOT}</div>
    <nav class="ctl" aria-label="${t(state, "bar.label")}">${peopleButton(state)}${waitChip(state)}<span class="sep"></span>${tools}</nav>
  </header>`;
}

function identity(state: State): string {
  const room = state.room!;
  const names = `${room.server.name ? `<span class="id-s">${esc(room.server.name)}</span>` : ""}<span class="id-t">${esc(roomTitle(state))}</span>`;
  if (!room.expires_at) return `<div class="id">${serverMark(state, 32)}<p>${names}</p></div>`;

  const until = t(state, "settings.duration.until", { time: timeOf(state, room.expires_at) });
  return `<div class="id idw"><button type="button" class="idb" data-act="tip" data-key="b-tip" aria-expanded="${state.tip}" aria-describedby="tip-end">${serverMark(state, 32)}<span class="idb-t">${names}</span>${icon("down", "sm", "tap")}</button>
    <div class="tip ${state.tip ? "on" : ""}" id="tip-end" role="tooltip">${icon("clock", "sm")}<span>${until}</span></div></div>`;
}

interface ControlOptions {
  label?: boolean;
  extra?: string;
  arg?: string;
  badge?: number;
  shortcut?: string;
  pressed?: boolean;
}

function control(state: State, act: string, key: Key, iconName: IconName, options: ControlOptions = {}): string {
  const label = t(state, key);
  const badge = options.badge ? `<span class="badge">${options.badge}</span>` : "";
  const title = options.shortcut ? `${label} (${options.shortcut})` : label;
  const pressed = options.pressed === undefined ? "" : `aria-expanded="${options.pressed}"`;
  const shape = options.label ? "" : "ico";
  return `<button class="cb ${shape} ${options.extra ?? ""} ${options.pressed ? "on" : ""}" data-act="${act}" ${options.arg ? `data-arg="${options.arg}"` : ""} data-key="b-${act}-${options.arg ?? ""}" title="${title}" aria-label="${options.badge ? `${label}, ${options.badge}` : label}" ${pressed}>${icon(iconName)}${options.label ? `<span class="cl">${label}</span>` : ""}${badge}</button>`;
}

function peopleButton(state: State): string {
  const count = state.people.length;
  const open = state.panel === "people";
  const label = t(state, "people.show", { count });
  const faces = state.people
    .slice(0, 4)
    .map((person) => avatar(person, 28))
    .join("");
  return `<button class="cb people ${open ? "on" : ""}" data-act="panel" data-arg="people" data-key="b-people" aria-expanded="${open}" aria-label="${label}" title="${label} (P)">
    <span class="faces">${faces}</span><span class="cl">${countText(state)}</span></button>`;
}

function countText(state: State): string {
  const count = state.people.length;
  return count === 1 ? t(state, "people.count.one") : t(state, "people.count", { count });
}

function waitChip(state: State): string {
  if (!isOwner(state) || !state.waiting.length) return "";

  return `<button class="wchip" data-act="waiting" data-key="b-waiting" title="${t(state, "keys.waiting")} (E)">${icon("waiting", "sm")}<span>${t(state, "bar.waitingCount", { count: state.waiting.length })}</span></button>`;
}

function quality(state: State): string {
  const measure = state.measure;
  const owner = isOwner(state);
  if (!owner && !measure) return "";

  const mode = MODES[state.picked ?? state.room!.quality];
  const shown = `<span class="res">${mode.height}p</span>`;
  const level = measure ? t(state, `quality.${measure.level}` as Key) : "";
  const shownLevel = slowShown(state) ? "" : level;
  const detail = measure
    ? textOf(state, owner ? "quality.sending" : "quality.detail", {
        height: ladderHeight(measure.height) || "?",
        fps: Math.round(measure.fps),
        mbps: measure.mbps.toLocaleString(state.lang, { maximumFractionDigits: 1 }),
      })
    : "";
  const ping = measure?.ping != null ? textOf(state, "quality.ping", { ms: measure.ping }) : "";
  const mark = measure ? icon("signal", "sm") : icon("screen", "sm");
  if (owner) {
    const said = [textOf(state, "quality.change"), textOf(state, "quality.mode", { height: mode.height, fps: mode.fps }), level, detail].filter(Boolean).join(", ");
    return `<div class="qw"><button type="button" class="chip q qb ${measure?.level ?? ""}" data-act="qmenu" data-key="b-qmenu" aria-haspopup="menu" aria-expanded="${state.qmenu}" aria-label="${esc(said)}">${mark}${shown}${shownLevel ? `<span class="q-l">${shownLevel}</span>` : ""}${icon("down", "sm", "dn")}</button>${state.qmenu ? qualityMenu(state) : chipTip(state, [ping])}</div>`;
  }
  return `<div class="qw"><span class="chip q ${measure!.level}" role="status" aria-label="${esc([level, ping, detail].filter(Boolean).join(", "))}">${mark}${shown}${shownLevel ? `<span class="q-l">${shownLevel}</span>` : ""}</span>${chipTip(state, [ping])}</div>`;
}

function qualityMenu(state: State): string {
  const room = state.room!;
  const current = state.picked ?? room.quality;
  const premium = t(state, "settings.seats.premium");
  const items = QUALITIES.map((quality) => {
    const mode = MODES[quality];
    const on = quality === current;
    const locked = above(quality, room.limits.quality);
    const name = `${t(state, "quality.mode", { height: mode.height, fps: mode.fps })}${locked ? `, ${premium}` : ""}`;
    return `<button type="button" class="qm-o ${locked ? "locked" : ""}" role="menuitemradio" aria-checked="${on}" ${locked ? 'aria-disabled="true"' : ""} tabindex="-1" data-act="quality" data-arg="${quality}" data-key="qm-${quality}" aria-label="${name}">
      <span class="ck">${on ? icon("check", "sm") : ""}</span><span class="qm-n">${mode.height}p</span>${locked ? `<span class="qm-p">${icon("lock", "sm")}${premium}</span>` : ""}<span class="qm-d">${t(state, "quality.fps", { fps: mode.fps })}</span></button>`;
  });
  return `<div class="qm" role="menu" aria-label="${t(state, "settings.quality")}" aria-describedby="qm-x"><p class="qm-h" aria-hidden="true">${t(state, "settings.quality")}</p>${items.join("")}<p class="qm-x" id="qm-x">${t(state, `quality.picked.${current}` as Key)}</p></div>`;
}

export function docks(state: State): string {
  if (state.view !== "room") return "";

  const look = state.narrow ? "plate" : "fab";
  const mute = isOwner(state) ? "" : volume(state, look);
  const full = control(state, "fullscreen", state.fullscreen ? "bar.exitFull" : "bar.full", state.fullscreen ? "min" : "max", { shortcut: "F", extra: look });
  const hide = isOwner(state) && showsScreen(state) ? control(state, "preview", "present.hide", "hidden", { label: !state.narrow, extra: look }) : "";
  if (state.narrow) {
    if (!showsScreen(state) || state.panel) return "";

    const swap = isOwner(state) && state.abilities.canShare ? control(state, "share", "bar.switch", "share", { shortcut: "T", extra: look }) : "";
    return `<div class="stagebtns">${mute}${hide}${swap}${full}</div>`;
  }
  const chat = control(state, "panel", "bar.chat", "chat", { label: true, arg: "chat", badge: state.unread, shortcut: "C", pressed: state.panel === "chat", extra: look });
  return `<div class="dock-l">${chat}</div><div class="dock-r">${mute}${hide}${full}</div>`;
}

function volume(state: State, look: string): string {
  return `<div class="vol ${look}" role="group" aria-label="${t(state, "volume.label")}">
    <button class="cb ico" data-act="mute" data-key="vol-mute">${icon("sound", "", "on")}${icon("muted", "", "off")}</button>
    <input type="range" min="0" max="${VOLUME_MAX}" step="${VOLUME_STEP}" data-change="volume" data-key="vol-range" aria-label="${t(state, "volume.label")}"><output class="vol-n" aria-hidden="true"></output></div>`;
}

export function tabs(state: State): string {
  if (state.view !== "room" || !state.narrow) return "";

  const waiting = isOwner(state) ? state.waiting.length : 0;
  const tab = (panel: Panel, key: Key, iconName: IconName, badge: number, badgeText: string) => {
    const on = state.panel === panel;
    const act = panel === "people" && waiting && !on ? "waiting" : "panel";
    const label = badge ? `${t(state, key)}, ${badgeText}` : t(state, key);
    return `<button class="tab" data-act="${act}" data-arg="${panel}" data-key="tab-${panel}" aria-label="${label}" ${on ? 'aria-current="true"' : ""}>${icon(iconName)}<span class="tab-l">${t(state, key)}</span>${badge ? `<span class="badge" aria-hidden="true">${badge}</span>` : ""}</button>`;
  };
  return `<nav class="tabs" aria-label="${t(state, "bar.label")}">
    ${tab("chat", "bar.chat", "chat", state.unread, String(state.unread))}
    ${tab("people", "people.title", "users", waiting, t(state, "bar.waitingCount", { count: waiting }))}
    ${tab("settings", "bar.settings", "settings", 0, "")}</nav>`;
}

export function sheet(state: State): string {
  if (state.view !== "room" || !state.panel || state.panel === "keys" || state.panel === "end" || state.panel === "share") return "";

  const owner = isOwner(state);
  const titleKey: Key = state.panel === "people" ? "people.title" : state.panel === "chat" ? "chat.title" : owner ? "settings.title" : "bar.settings";
  const sub = state.panel === "settings" ? ends(state) : "";
  const head = `<header class="sh-h"><div class="sh-ht"><h2 id="sh-t">${t(state, titleKey)}</h2>${sub}</div><button class="ib" data-act="close" data-key="sh-x" aria-label="${t(state, "close")}" title="${t(state, "close")} (Esc)">${icon("close")}</button></header>`;
  const open = (name: string, body: string) => `<section class="sheet ${state.narrow ? "full" : "pop"} sh-${name}" role="dialog" aria-labelledby="sh-t" data-key="sh-${name}">${head}${body}</section>`;
  if (state.panel === "people") return open("people", peopleList(state));
  if (state.panel === "settings") return open("settings", owner ? settingsForm(state) : mySettings(state));

  const emoji = EMOJI.map((character) => `<button type="button" data-act="pick" data-arg="${character}" aria-label="${character}">${picture(character, "")}</button>`).join("");
  return open(
    "chat",
    `<div class="feed" id="feed" aria-live="polite" data-keep></div>
    <form class="say" id="say" novalidate><label class="sr" for="say-text">${t(state, "chat.field")}</label>
      <div class="say-box"><input id="say-text" name="text" maxlength="500" autocomplete="off" placeholder="${t(state, "chat.example")}">
        <button type="button" class="ib say-emoji" data-act="emoji" data-key="say-emoji" aria-label="${t(state, "chat.emoji")}" title="${t(state, "chat.emoji")}" aria-expanded="false" aria-controls="emoji">${icon("smile")}</button>
        <div class="emoji" id="emoji" role="group" aria-label="${t(state, "chat.emojis")}" hidden>${emoji}</div></div>
      <button class="btn pri ico" type="submit" data-key="say-go" aria-label="${t(state, "chat.send")}" title="${t(state, "chat.send")}">${icon("send")}</button></form>`,
  );
}

function peopleList(state: State): string {
  const owner = isOwner(state);
  const rows = state.people
    .map((person) => {
      const you = person.peer === state.you;
      const sharing = person.role === "owner" && state.sharing;
      const sub = sharing ? `${icon("screen", "sm")}${t(state, "people.sharing")}` : person.role === "owner" ? t(state, "people.owner") : "";
      const remove =
        owner && person.role === "guest"
          ? `<button class="ib" data-act="remove" data-arg="${esc(person.peer)}" data-key="rm-${esc(person.peer)}" aria-label="${t(state, "people.remove", { name: person.name })}" title="${t(state, "people.remove", { name: person.name })}">${icon("remove", "sm")}</button>`
          : "";
      return `<li class="mb ${sharing ? "is-sharing" : ""}" data-key="mb-${esc(person.peer)}">${avatar(person, 32)}
        <span class="mb-t"><span class="mb-n">${esc(person.name)}${you ? ` <span class="mb-you">${t(state, "people.you")}</span>` : ""}</span>${sub ? `<span class="mb-s">${sub}</span>` : ""}</span>${remove}</li>`;
    })
    .join("");
  const count = state.waiting.length;
  const waiting = owner
    ? `<div class="ps ps-w"><h3 class="ps-h" id="ps-wait" tabindex="-1"><span>${t(state, "waiting.title")}</span>${count ? `<span class="ps-n">${count}</span>` : ""}</h3>${waitingRows(state)}</div>`
    : "";
  return `<div class="pn-b">${waiting}<div class="ps"><h3 class="ps-h"><span>${countText(state)}</span></h3><ul class="ml">${rows}</ul></div></div>`;
}

export function knockNotice(state: State, knocker: Knocker): string {
  return `${avatar(knocker, 32)}<p class="kn-t"><span class="kn-n">${esc(knocker.name)}</span> <span class="kn-s">${t(state, "notice.wants")}</span></p>
    <span class="kn-a"><button class="btn" data-act="waiting" data-key="kn-all">${t(state, "waiting.seeAll")}</button>
    <button class="btn pri" data-act="approve" data-arg="${esc(knocker.ticket)}" data-key="kn-approve" aria-label="${t(state, "waiting.approve")} ${esc(knocker.name)}">${t(state, "waiting.approve")}</button></span>`;
}

export function idleNotice(state: State): string {
  return `${icon("clock", "", "kn-i")}<p class="kn-t">${esc(idleSaid(state))}</p>
    <span class="kn-a"><button class="btn" data-act="keep" data-key="idle-keep">${t(state, "notice.keep")}</button></span>`;
}

export function idleSaid(state: State): string {
  const minutes = Math.max(1, Math.ceil(((state.idleEnds ?? 0) * 1000 - (Date.now() + state.skew)) / 60_000));
  return minutes === 1 ? textOf(state, "notice.idle1") : textOf(state, "notice.idle", { minutes });
}

export function feedList(state: State): string {
  if (state.view !== "room" || state.panel !== "chat") return "";

  const owner = ownerName(state);
  const quiet = state.feed.some((item) => item.kind === "chat") ? "" : `<p class="empty">${t(state, "chat.empty")}</p>`;
  return `<ol class="fl">${state.feed
    .map((item) => {
      const time = timeOf(state, Math.floor(item.at / 1000));
      if (item.kind === "chat") {
        const mine = item.peer === state.you;
        const text = item.text ?? "";
        return `<li class="cm ${mine ? "mine" : ""}" data-key="fi-${item.id}"><p class="cm-h"><span class="cm-n">${avatar(item, 24)}<span class="cm-who">${esc(item.name)}${mine ? ` <span class="mb-you">${t(state, "people.you")}</span>` : ""}</span></span><time>${time}</time></p><p class="cm-t ${onlyEmoji(text) ? "jumbo" : ""}">${withEmoji(esc(text))}</p></li>`;
      }
      return `<li class="ev" data-key="fi-${item.id}"><span>${t(state, `log.${item.kind}` as Key, { name: item.name, owner })}</span><time>${time}</time></li>`;
    })
    .join("")}</ol>${quiet}`;
}

function withEmoji(html: string): string {
  return html.replace(EMOJI_RUN, (emoji) => (DRAWN.has(codeOf(emoji)) ? picture(emoji, emoji) : emoji));
}

function onlyEmoji(text: string): boolean {
  const found = text.match(EMOJI_RUN) ?? [];
  return found.length > 0 && found.length <= JUMBO_MAX && !text.replace(EMOJI_RUN, "").trim() && found.every((emoji) => DRAWN.has(codeOf(emoji)));
}

function waitingRows(state: State): string {
  const room = state.room!;
  if (room.access === "invite" && !state.waiting.length) return `<p class="empty">${t(state, "waiting.invite")}</p>`;
  if (!state.waiting.length) {
    return `<div class="empty"><p>${t(state, "waiting.empty")}</p>
      <button class="btn" data-act="copy" data-key="copy-empty">${icon("copy")}${t(state, "settings.copy")}</button></div>`;
  }
  const count = viewers(state);
  const full = room.seats !== null && count >= room.seats;
  const premiumOnly = room.limits.viewers !== null && room.seats !== null && room.seats >= room.limits.viewers;
  const now = Date.now() + state.skew;
  const asked = folded(state.search.trim());
  const found = asked ? state.waiting.filter((person) => folded(person.name).includes(asked)) : state.waiting;
  const rows = found
    .map((person) => {
      const minutes = Math.floor((now - person.since) / 60_000);
      const since = minutes < 1 ? t(state, "waiting.sinceNow") : t(state, "waiting.since", { minutes });
      return `<li class="wr" data-key="wr-${esc(person.ticket)}">${avatar(person, 32)}
        <span class="wr-t"><span class="mb-n">${esc(person.name)}</span><span class="mb-s">${since}</span></span>
        <span class="wr-a"><button class="btn" data-act="deny" data-arg="${esc(person.ticket)}" data-key="deny-${esc(person.ticket)}" aria-label="${t(state, "waiting.deny")} ${esc(person.name)}">${t(state, "waiting.deny")}</button>
        <button class="btn pri" data-act="approve" data-arg="${esc(person.ticket)}" data-key="approve-${esc(person.ticket)}" aria-label="${t(state, "waiting.approve")} ${esc(person.name)}" ${full ? 'disabled aria-describedby="full-why"' : ""}>${t(state, "waiting.approve")}</button></span></li>`;
    })
    .join("");
  const why = full
    ? `<p class="why" id="full-why">${icon("lock", "sm")}${t(state, premiumOnly ? "waiting.fullPremium" : "waiting.full", { count, seats: room.seats ?? 0 })}</p>`
    : "";
  const list = rows
    ? `<ul class="wl">${rows}</ul>`
    : `<div class="empty" role="status"><p>${t(state, "waiting.search.none", { name: state.search.trim() })}</p>
      <button type="button" class="btn" data-act="clearSearch" data-key="search-none">${t(state, "waiting.search.clear")}</button></div>`;
  return `${searchField(state)}${list}${why}`;
}

function searchField(state: State): string {
  if (!searching(state)) return "";

  const label = t(state, "waiting.search");
  const clear = state.search
    ? `<button type="button" class="ib" data-act="clearSearch" data-key="search-x" aria-label="${t(state, "waiting.search.clear")}" title="${t(state, "waiting.search.clear")}">${icon("close", "sm")}</button>`
    : "";
  return `<div class="find" data-key="find">${icon("search", "sm")}<input id="find" type="text" role="searchbox" maxlength="32" autocomplete="off" placeholder="${label}" aria-label="${label}" value="${esc(state.search)}">${clear}</div>`;
}

export function searching(state: State): boolean {
  return state.waiting.length >= SEARCH_FROM || state.search !== "";
}

function folded(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function settingsForm(state: State): string {
  const panels: Record<SettingsTab, string> = { general: generalTab(state), quality: qualityTab(state), access: accessTab(state) };
  const tab = (name: SettingsTab) => {
    const on = state.tab === name;
    return `<button type="button" class="cfg-tab" role="tab" id="cfgtab-${name}" aria-selected="${on}" aria-controls="cfgp-${name}" tabindex="${on ? 0 : -1}" data-act="tab" data-arg="${name}" data-key="cfgtab-${name}">${t(state, `settings.tab.${name}` as Key)}</button>`;
  };
  const panel = (name: SettingsTab) =>
    `<div class="tp ${state.tab === name ? "on" : ""}" role="tabpanel" id="cfgp-${name}" aria-labelledby="cfgtab-${name}">${panels[name]}</div>`;
  return `<form class="cfg cfg-t" id="cfg" novalidate>
    <div class="cfg-tabs" role="tablist" aria-label="${t(state, "settings.tabs")}">${SETTINGS_TABS.map(tab).join("")}</div>
    <div class="cfg-sc"><div class="tps">${SETTINGS_TABS.map(panel).join("")}</div></div>
    <div class="cfg-foot"><span class="why" id="save-why" role="status"></span>
      <button type="button" class="btn" data-act="close" data-key="cfg-cancel">${t(state, "settings.cancel")}</button>
      <button type="submit" class="btn pri" id="cfg-save" data-key="cfg-save">${t(state, "settings.save")}</button></div>
  </form>`;
}

function generalTab(state: State): string {
  const draft = state.draft!;
  const link = `${location.origin}/${state.roomId}`;
  const copied = Date.now() - state.copiedAt < 2000;
  return `<label class="fld"><span class="lbl">${t(state, "settings.subject")}</span>
      <span class="edit"><input id="cfg-subject" name="subject" maxlength="80" value="${esc(draft.subject)}" placeholder="${t(state, "settings.subject.example")}">${icon("pencil", "sm")}</span></label>
    <div class="fld"><span class="lbl" id="l-link">${t(state, "settings.link")}</span>
      <div class="row-link"><input id="cfg-link" readonly value="${esc(link)}" aria-labelledby="l-link">
      <button type="button" class="btn" data-act="copy" data-key="copy-cfg">${icon("copy")}<span>${t(state, copied ? "settings.copied" : "settings.copy")}</span></button></div>
      ${draft.access === "invite" ? `<p class="hint">${t(state, "settings.inviteLink")}</p>` : ""}</div>
    ${yourFields(state)}${testFields(state)}`;
}

function qualityTab(state: State): string {
  const room = state.room!;
  const premium = t(state, "settings.seats.premium");
  const qualities = choices(
    "quality",
    QUALITIES.map((quality) => {
      const { height, fps } = MODES[quality];
      const locked = above(quality, room.limits.quality);
      return {
        value: quality,
        label: `${height}p`,
        detail: t(state, "quality.fps", { fps }),
        locked,
        checked: state.draft!.quality === quality,
        mark: locked ? premium : undefined,
        name: `${t(state, "quality.mode", { height, fps })}${locked ? `, ${premium}` : ""}`,
      };
    }),
    "pairs",
  );
  return `<fieldset class="fld"><legend class="lbl">${t(state, "settings.quality")}</legend>${qualities}
      <div class="rec"><p class="lbl" id="rec-h">${t(state, "settings.quality.recommended")}</p>
      <ul class="rec-l" aria-labelledby="rec-h"><li>${t(state, "settings.quality.motion")}</li><li>${t(state, "settings.quality.sharp")}</li></ul></div></fieldset>`;
}

function accessTab(state: State): string {
  const room = state.room!;
  const draft = state.draft!;
  const radio = (value: Draft["access"], key: Key, textKey: Key) =>
    `<label class="opt"><input type="radio" name="access" value="${value}" data-key="access-${value}" ${draft.access === value ? "checked" : ""}>
      <span class="opt-t"><span>${t(state, key)}</span><span class="opt-d">${t(state, textKey)}</span></span></label>`;
  const cap = room.limits.viewers;
  const premium = t(state, "settings.seats.premium");
  const seats = choices("seats", [
    { value: "5", label: t(state, "settings.seats.upTo", { count: 5 }), locked: cap !== null && cap < 5, checked: draft.seats === 5 },
    { value: "10", label: t(state, "settings.seats.upTo", { count: 10 }), locked: cap !== null && cap < 10, checked: draft.seats === 10 },
    { value: "unlimited", label: t(state, "settings.seats.unlimited"), locked: cap !== null, checked: draft.seats === null, mark: premium },
  ]);
  const password =
    draft.password === "new"
      ? `<div class="pw"><label class="fld"><span class="lbl">${t(state, "settings.password.field")}</span>
          <input id="cfg-password" name="newPassword" maxlength="64" autocomplete="off" value="${esc(draft.newPassword)}"></label>
          <button type="button" class="btn" data-act="passwordMode" data-arg="keep" data-key="pw-cancel">${t(state, "settings.cancel")}</button></div>`
      : draft.password === "remove"
        ? `<p class="hint">${t(state, "settings.password.removing")}</p>
           <div class="row"><button type="button" class="btn" data-act="passwordMode" data-arg="keep" data-key="pw-keep">${t(state, "settings.cancel")}</button></div>`
        : room.password
          ? `<p class="hint">${icon("lock", "sm")}${t(state, "settings.password.has")}</p>
             <div class="row"><button type="button" class="btn" data-act="passwordMode" data-arg="new" data-key="pw-change">${icon("pencil", "sm")}${t(state, "settings.password.change")}</button>
             <button type="button" class="btn" data-act="passwordMode" data-arg="remove" data-key="pw-remove">${t(state, "settings.password.remove")}</button></div>`
          : `<p class="hint">${t(state, draft.access === "invite" ? "settings.password.unused" : "settings.password.none")}</p>
             <div class="row"><button type="button" class="btn" data-act="passwordMode" data-arg="new" data-key="pw-add">${icon("lock", "sm")}${t(state, "settings.password.add")}</button></div>`;
  return `<fieldset class="fld"><legend class="lbl">${t(state, "settings.seats")}</legend>${seats}
      <p class="hint">${t(state, "settings.seats.hint")}</p></fieldset>
    <fieldset class="fld"><legend class="lbl">${t(state, "settings.access")}</legend>
      ${radio("approval", "settings.access.approval", "settings.access.approval.text")}${radio("invite", "settings.access.invite", "settings.access.invite.text")}</fieldset>
    <div class="fld"><span class="lbl">${t(state, "settings.password")}</span>${password}</div>`;
}

function mySettings(state: State): string {
  return `<div class="cfg">${yourFields(state)}${testFields(state)}</div>`;
}

function ends(state: State): string {
  const room = state.room!;
  if (!room.expires_at && !isOwner(state)) return "";

  const text = room.expires_at ? t(state, "settings.duration.until", { time: timeOf(state, room.expires_at) }) : t(state, "settings.duration.none");
  return `<p class="sh-sub">${icon("clock", "sm")}<span>${text}</span></p>`;
}

function yourFields(state: State): string {
  const langs = LANGS.map((lang) => `<option value="${lang.code}" ${lang.code === state.lang ? "selected" : ""}>${lang.flag} ${lang.name}</option>`).join("");
  const knock = isOwner(state) ? soundSwitch(state, "knock", state.sounds.knock, false) : "";
  return `<label class="fld"><span class="lbl">${t(state, "lang.label")}</span><select data-change="lang" data-key="lang-cfg">${langs}</select>
      <span class="hint">${t(state, "settings.lang.hint")}</span></label>
    <fieldset class="fld"><legend class="lbl">${t(state, "settings.sounds")}</legend><p class="hint">${t(state, "settings.sounds.hint")}</p>
      ${knock}${soundSwitch(state, "on", state.sounds.on, false)}${soundSwitch(state, "people", state.sounds.people, !state.sounds.on)}</fieldset>`;
}

function testFields(state: State): string {
  if (!state.tests) return "";

  const idle = isOwner(state)
    ? `<div class="row"><button type="button" class="btn" data-act="testIdle" data-key="test-idle" aria-describedby="test-idle-x" ${state.localSharing ? "disabled" : ""}>${t(state, "tests.idle")}</button></div>
      <p class="hint" id="test-idle-x">${t(state, "tests.idle.text")}</p>`
    : "";
  return `<fieldset class="fld"><legend class="lbl">${t(state, "tests.title")}</legend><p class="hint">${t(state, "tests.hint")}</p>
      ${idle}<label class="opt"><input type="checkbox" role="switch" data-change="slow" data-key="test-slow" ${state.fakeSlow ? "checked" : ""}>
      <span class="opt-t"><span>${t(state, "tests.slow")}</span><span class="opt-d">${t(state, isOwner(state) ? "tests.slow.everyone" : "tests.slow.you")}</span></span></label>${isOwner(state) ? formatFields(state) : ""}</fieldset>`;
}

function formatFields(state: State): string {
  const formats = state.formats.map((format) => ({
    value: format,
    label: format,
    detail: format === FORMAT ? t(state, "tests.today") : undefined,
    locked: false,
    checked: state.format === format,
  }));
  const falls = FALLS.map((what) => ({
    value: what,
    label: t(state, `tests.falls.${what}` as Key),
    detail: t(state, what === "frames" ? "tests.today" : "tests.falls.fast"),
    locked: false,
    checked: state.falls === what,
  }));
  const group = (id: string, key: Key, options: string, hint: Key) =>
    `<div class="fld" role="radiogroup" aria-labelledby="${id}"><span class="lbl" id="${id}">${t(state, key)}</span>${options}<p class="hint">${t(state, hint)}</p></div>`;
  return `${group("test-format", "tests.format", choices("format", formats, "pairs"), "tests.format.text")}
      ${group("test-falls", "tests.falls", choices("falls", falls, "pairs"), "tests.falls.text")}
      <div class="fld"><span class="lbl">${t(state, "tests.sent")}</span><div class="sent" id="sent" data-keep></div></div>`;
}

function fellText(state: State, { codec, people }: Sent): string {
  const everyone = state.sent.every((sent) => sent.codec !== state.format);
  const key = everyone ? "tests.format.fell" : people === 1 ? "tests.format.fell.one" : "tests.format.fell.many";
  return t(state, key, { format: state.format, codec, count: people });
}

export function sentNow(state: State): string {
  if (!state.sent.length) return `<p class="hint">${t(state, "tests.sent.none")}</p>`;

  const fell = state.fell ? `<p class="why bad">${icon("alert", "sm")}${fellText(state, state.fell)}</p>` : "";
  const lines = state.sent.map(({ codec, width, height, fps, people, hardware, encoder }) => {
    const picture = t(state, people === 1 ? "tests.sent.one" : "tests.sent.many", { codec, width, height, fps, count: people });
    const by = t(state, hardware === null ? "tests.encoder.unknown" : hardware ? "tests.encoder.hardware" : "tests.encoder.software");
    return `<li><span>${picture}</span><span class="opt-d">${by}${encoder ? ` (${esc(encoder)})` : ""}</span></li>`;
  });
  return `${fell}<ul>${lines.join("")}</ul>`;
}

function soundSwitch(state: State, pref: keyof SoundPrefs, checked: boolean, disabled: boolean): string {
  return `<label class="opt"><input type="checkbox" role="switch" data-change="sounds" value="${pref}" data-key="sounds-${pref}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>
      <span class="opt-t"><span>${t(state, `settings.sounds.${pref}` as Key)}</span><span class="opt-d">${t(state, `settings.sounds.${pref}.text` as Key)}</span></span></label>`;
}

interface Choice {
  value: string;
  label: string;
  detail?: string;
  locked: boolean;
  checked: boolean;
  mark?: string;
  name?: string;
}

function choices(group: string, options: Choice[], shape = ""): string {
  return `<div class="choices ${shape}">${options
    .map(({ value, label, detail, locked, checked, mark, name }) => {
      const lock = locked ? icon("lock", "sm") : "";
      const tag = mark || lock ? `<span class="choice-p">${lock}${mark ?? ""}</span>` : "";
      const line = detail || tag ? `<span class="choice-d">${detail ? `<span>${detail}</span>` : ""}${tag}</span>` : "";
      return `<label class="choice ${locked ? "locked" : ""}"><input type="radio" name="${group}" value="${value}" ${checked ? "checked" : ""} ${locked ? "disabled" : ""} ${name ? `aria-label="${name}"` : ""}>
        <span class="choice-n">${label}</span>${line}</label>`;
    })
    .join("")}</div>`;
}

export function stageMessage(state: State): string {
  if (state.view !== "room") return "";

  const owner = ownerName(state);
  if (isOwner(state)) {
    if (state.localSharing) return state.preview ? "" : presenting(state);
    const can = state.abilities.canShare;
    return `<div class="msg"><img src="/assets/keiko-sentado.png" alt="" class="msg-img" width="199" height="360">
      <h2>${t(state, state.everShared ? "stage.stopped" : "stage.ready")}</h2>
      <p id="share-why">${t(state, state.abilities.blocked ? SHARE_BLOCKED[state.abilities.blocked] : "stage.ready.text")}</p>
      <button class="btn pri big" data-act="share" data-key="share-cta" ${can ? "" : 'disabled aria-describedby="share-why"'}>${icon("share")}${t(state, "bar.share")}</button></div>`;
  }
  if (!state.sharing) {
    const key: Key = state.everShared ? "stage.paused" : "stage.notYet";
    return `<div class="msg"><img src="/assets/keiko-sentado.png" alt="" class="msg-img" width="199" height="360">
      <h2>${t(state, key, { owner })}</h2><p>${t(state, `${key}.text` as Key, { owner })}</p></div>`;
  }
  if (state.media === "failed") {
    return `<div class="msg"><h2>${t(state, "stage.failed")}</h2><p>${t(state, "stage.failed.text", { owner })}</p>
      <button class="btn pri big" data-act="retryMedia" data-key="retry-media">${t(state, "stage.retry")}</button></div>`;
  }
  if (state.media !== "live") return `<div class="msg"><p class="card-wait">${spinner()}${t(state, "stage.connecting", { owner })}</p></div>`;

  return "";
}

function presenting(state: State): string {
  const what = SURFACES.find((surface) => surface === state.surface) ?? "screen";
  const watching = viewers(state);
  const amount = watching === 0 ? "none" : watching === 1 ? "one" : "many";
  return `<div class="msg"><div class="band">${DOT}${t(state, `live.${amount}` as Key, { count: watching })}</div>
    <img src="/assets/keiko-acenando.png" alt="" class="msg-img waving" width="318" height="360">
    <h2>${t(state, `present.${what}` as Key)}</h2>
    <div class="msg-a"><button class="btn pri big" data-act="share" data-key="present-switch">${icon("share")}${t(state, "bar.switch")}</button>
    <button class="btn big" data-act="unshare" data-key="present-stop">${t(state, "present.stop")}</button></div>
    <button type="button" class="msg-q" data-act="preview" data-key="present-preview">${icon("eye", "sm")}${t(state, "present.show")}</button></div>`;
}

export function slowNotice(state: State): string {
  if (state.view !== "room" || !slowShown(state)) return "";

  const label = t(state, "quality.slow");
  return `<button type="button" class="slow" data-key="b-slow" aria-describedby="slow-x">${icon("alert", "sm")}<span class="slow-l">${label}</span></button>
    <span class="tip slow-tip" aria-hidden="true"><span class="slow-h">${label}</span><span class="slow-x" id="slow-x">${t(state, "quality.slow.text", { owner: ownerName(state) })}</span></span>`;
}

export function soundChip(state: State): string {
  if (state.view !== "room" || isOwner(state) || !state.muted || state.soundSeen || !state.sharing || state.media !== "live") return "";

  return `<div class="somchip"><span>${t(state, "sound.off")}</span><button class="btn pri" data-act="mute" data-key="sound-chip">${icon("sound")}${t(state, "sound.on")}</button></div>`;
}

export function dialogs(state: State): string {
  if (state.view !== "room") return "";

  if (state.panel === "keys") {
    const rows: Array<[string, Key]> = [
      ["F", "keys.full"],
      ["M", "keys.sound"],
      ["P", "keys.people"],
      ["C", "keys.chat"],
      ["S", "keys.settings"],
    ];
    if (isOwner(state)) rows.push(["E", "keys.waiting"], ["T", "keys.switch"]);
    rows.push(["?", "keys.help"], ["Esc", "keys.esc"]);
    return `<div class="dlg-wrap" data-act="close"><div class="dlg" role="dialog" aria-modal="true" aria-labelledby="dlg-t" data-stop>
      <header class="dlg-h"><h2 id="dlg-t">${t(state, "keys.title")}</h2><button class="ib" data-act="close" data-key="dlg-x" aria-label="${t(state, "keys.close")}">${icon("close")}</button></header>
      <dl class="keys">${rows.map(([key, text]) => `<div><dt><kbd>${key}</kbd></dt><dd>${t(state, text)}</dd></div>`).join("")}</dl></div></div>`;
  }
  if (state.panel === "share") return chooser(state);
  if (state.panel === "end") {
    return `<div class="dlg-wrap" data-act="close"><div class="dlg" role="alertdialog" aria-modal="true" aria-labelledby="dlg-t" aria-describedby="dlg-x" data-stop>
      <h2 id="dlg-t">${t(state, "end.title")}</h2><p id="dlg-x">${t(state, "end.text")}</p>
      <div class="dlg-a"><button class="btn" data-act="close" data-key="end-cancel">${t(state, "end.cancel")}</button>
      <button class="btn danger" data-act="end" data-key="end-go">${t(state, "end.go")}</button></div></div></div>`;
  }
  return "";
}

function chipTip(state: State, lines: string[]): string {
  const shown = lines.filter(Boolean);
  if (!shown.length) return "";

  return `<span class="tip q-tip${state.chipTip ? " on" : ""}" aria-hidden="true">${shown.map((line) => `<span>${esc(line)}</span>`).join("")}</span>`;
}

function spinner(): string {
  return '<svg class="spin" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5"/><path d="M8 1.5a6.5 6.5 0 0 1 6.5 6.5"/></svg>';
}

function chooser(state: State): string {
  const options = SURFACES.map((surface) => {
    const text = (surface === "window" && !state.support.windowSound ? "share.window.none" : `share.${surface}.text`) as Key;
    const warn = surface === "monitor" ? `<span class="pk-w">${icon("alert", "sm")}${t(state, "share.monitor.warn")}</span>` : "";
    return `<button type="button" class="pk-o" data-act="capture" data-arg="${surface}" data-key="pk-${surface}" aria-labelledby="pk-${surface}-n" aria-describedby="pk-${surface}-x">
      ${picture(SURFACE_EMOJI[surface], "")}<span class="pk-t"><span class="pk-n" id="pk-${surface}-n">${t(state, `share.${surface}` as Key)}</span><span class="pk-d" id="pk-${surface}-x">${t(state, text)}${warn}</span></span></button>`;
  });
  return `<div class="dlg-wrap" data-act="close"><div class="dlg pick" role="dialog" aria-modal="true" aria-labelledby="dlg-t" data-stop>
    <header class="dlg-h"><h2 id="dlg-t">${t(state, "share.title")}</h2><button class="ib" data-act="close" data-key="pk-x" aria-label="${t(state, "close")}" title="${t(state, "close")} (Esc)">${icon("close")}</button></header>
    <div class="pk-l">${options.join("")}</div></div></div>`;
}

export function warning(state: State): string {
  if (state.view !== "room" || !isOwner(state) || !state.warning) return "";

  const close = `<button class="ib" data-act="dismiss" data-key="warn-x" aria-label="${t(state, "close")}" title="${t(state, "close")} (Esc)">${icon("close")}</button>`;
  if (state.warning === "window") {
    return `<div class="warn" role="alert">${icon("muted", "", "warn-i")}<p class="warn-t">${t(state, "share.window.none")}</p>${close}</div>`;
  }
  return `<div class="warn" role="alert">${icon("alert", "", "warn-i call")}<p class="warn-t">${t(state, "warn.call")}</p>
    <span class="warn-a"><button class="btn" data-act="capture" data-arg="window" data-key="warn-window">${t(state, "warn.toWindow")}</button>
    <button class="btn" data-act="tabSound" data-key="warn-tab">${t(state, "warn.tabSound")}</button>
    <button class="btn" data-act="dropSound" data-key="warn-drop">${t(state, "warn.dropSound")}</button></span>${close}</div>`;
}
