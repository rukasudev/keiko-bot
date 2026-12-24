export type Surface = "window" | "browser" | "monitor";

export type Warning = "call" | "window" | null;

export const SURFACES: readonly Surface[] = ["window", "browser", "monitor"];

export const WINDOW_SOUND_CHROME = 141;

export const MUSIC = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 2 } as const;

export interface Platform {
  name: string;
  version: string | null;
}

export interface CaptureFacts {
  sound: boolean;
  agent: string;
  constraints: readonly string[];
  platform: Platform | null;
}

export interface Support {
  sound: boolean;
  hint: boolean;
  ownSound: boolean;
  windowSound: boolean;
}

export type Sound = typeof MUSIC & { restrictOwnAudio?: true };

export interface Request {
  video: object;
  audio: Sound;
  selfBrowserSurface?: "exclude";
  systemAudio?: "include";
  windowAudio?: "window" | "exclude";
  surfaceSwitching?: "include";
  monitorTypeSurfaces?: "exclude";
  audioSelection?: "preferred";
}

export type Focus = "focus-captured-surface";

export interface FocusControl {
  setFocusBehavior(focus: Focus): void;
}

export interface Track {
  stop(): void;
}

export interface Tracks<T extends Track> {
  getAudioTracks(): T[];
  addTrack(track: T): void;
  removeTrack(track: T): void;
}

export interface Sender<T extends Track> {
  replaceTrack(track: T | null): Promise<void>;
}

export function supportOf(facts: CaptureFacts): Support {
  const chrome = Number(facts.agent.match(/Chrome\/(\d+)/)?.[1] ?? 0);
  return {
    sound: facts.sound,
    hint: facts.sound && facts.constraints.includes("displaySurface"),
    ownSound: facts.sound && facts.constraints.includes("restrictOwnAudio"),
    windowSound: facts.sound && chrome >= WINDOW_SOUND_CHROME && sendsWindowSound(facts.platform),
  };
}

function sendsWindowSound(platform: Platform | null): boolean {
  if (!platform) return true;

  const [major = 0, minor = 0] = (platform.version ?? "").split(".").map(Number);
  if (platform.name === "Windows") return platform.version === null || major >= 13;
  if (platform.name === "macOS") return platform.version === null || major > 14 || (major === 14 && minor >= 2);

  return false;
}

export function requestFor(surface: Surface, support: Support, video: object): Request {
  const shared = { video: support.hint ? { ...video, displaySurface: surface } : video, audio: soundAsk(support), selfBrowserSurface: "exclude" } as const;
  if (surface === "window") return support.windowSound ? { ...shared, windowAudio: "window", audioSelection: "preferred" } : { ...shared, windowAudio: "exclude" };
  if (surface === "browser") return { ...shared, surfaceSwitching: "include", audioSelection: "preferred" };

  return { ...shared, systemAudio: "include" };
}

export function tabSoundRequest(support: Support): Request {
  return {
    video: support.hint ? { displaySurface: "browser" } : {},
    audio: soundAsk(support),
    selfBrowserSurface: "exclude",
    monitorTypeSurfaces: "exclude",
    audioSelection: "preferred",
  };
}

function soundAsk(support: Support): Sound {
  return support.ownSound ? { ...MUSIC, restrictOwnAudio: true } : MUSIC;
}

export async function openCapture<Stream>(open: (request: Request) => Promise<Stream>, request: Request, plain: Request): Promise<Stream> {
  try {
    return await open(request);
  } catch (error) {
    if (!(error instanceof TypeError)) throw error;

    return open(plain);
  }
}

export function focusOf(surface: string | undefined): Focus | null {
  return surface === "browser" || surface === "window" ? "focus-captured-surface" : null;
}

export function settleFocus(control: FocusControl | null, surface: string | undefined): void {
  const focus = focusOf(surface);
  if (!control || !focus) return;

  try {
    control.setFocusBehavior(focus);
  } catch {}
}

export function keepsSound(surface: string | undefined, support: Support): boolean {
  return !(support.sound && surface === "window" && !support.windowSound);
}

export function warningOf(surface: string | undefined, sound: boolean, support: Support): Warning {
  if (!support.sound) return null;
  if (surface === "monitor" && sound) return "call";
  if (!keepsSound(surface, support)) return "window";

  return null;
}

export function recordsPage(surface: string | null, sounds: ReadonlyArray<{ restrictOwnAudio?: boolean }>): boolean {
  return surface !== "browser" && sounds.some((sound) => !sound.restrictOwnAudio);
}

export async function swapSound<T extends Track>(stream: Tracks<T>, senders: ReadonlyArray<Sender<T>>, track: T | null): Promise<void> {
  const old = stream.getAudioTracks();
  for (const previous of old) stream.removeTrack(previous);
  if (track) stream.addTrack(track);
  await Promise.all(senders.map((sender) => sender.replaceTrack(track).catch(() => {})));
  for (const previous of old) if (previous !== track) previous.stop();
}
