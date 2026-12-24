import type { FeedKind, Role } from "../protocol";

export type Cue = "knock" | "admitted" | "shared" | "unshared" | "chat" | "dropped" | "back" | "ending" | "joined" | "left";

export interface Sound {
  notes: ReadonlyArray<readonly [hertz: number, at: number]>;
  level: number;
  heardBy: Role | "everyone";
  people?: true;
  pref?: "knock";
  coveredBy?: Cue;
}

export interface SoundPrefs {
  knock: boolean;
  on: boolean;
  people: boolean;
}

export interface Listener {
  role: Role | null;
  you: string | null;
  panel: string | null;
  sounds: SoundPrefs;
}

export interface Output {
  now(): number;
  unlock(): void;
  play(sound: Sound, start: number): void;
}

export const SOUNDS_KEY = "keiko-rooms-sounds";
export const VOLUME_KEY = "keiko-rooms-volume";
export const VOLUME_MAX = 300;
export const VOLUME_STEP = 10;
export const VOLUME_NORMAL = 100;
export const GAP_SECONDS = 0.08;
export const WAIT_SECONDS = 1.2;

const VOLUME = 0.12;
const NOTE_SECONDS = 0.34;
const ATTACK_SECONDS = 0.012;
const NOTE = { G4: 392, A4: 440, C5: 523.25, D5: 587.33, E5: 659.25, G5: 783.99, B5: 987.77, C6: 1046.5 } as const;

export const SOUNDS: Record<Cue, Sound> = {
  knock: { notes: [[NOTE.G5, 0], [NOTE.E5, 0.2]], level: 1, heardBy: "owner", pref: "knock" },
  admitted: { notes: [[NOTE.C5, 0], [NOTE.E5, 0.1], [NOTE.G5, 0.2]], level: 0.8, heardBy: "guest" },
  shared: { notes: [[NOTE.E5, 0], [NOTE.B5, 0.14]], level: 0.8, heardBy: "everyone" },
  unshared: { notes: [[NOTE.B5, 0], [NOTE.E5, 0.14]], level: 0.8, heardBy: "everyone" },
  chat: { notes: [[NOTE.C6, 0]], level: 0.35, heardBy: "everyone" },
  dropped: { notes: [[NOTE.C5, 0], [NOTE.G4, 0.26]], level: 0.7, heardBy: "everyone" },
  back: { notes: [[NOTE.G4, 0], [NOTE.C5, 0.26]], level: 0.7, heardBy: "everyone" },
  ending: { notes: [[NOTE.D5, 0], [NOTE.D5, 0.24], [NOTE.D5, 0.48]], level: 0.8, heardBy: "owner" },
  joined: { notes: [[NOTE.A4, 0], [NOTE.D5, 0.08]], level: 0.45, heardBy: "everyone", people: true },
  left: { notes: [[NOTE.D5, 0], [NOTE.A4, 0.08]], level: 0.45, heardBy: "everyone", people: true, coveredBy: "unshared" },
};

export const FEED_CUES: Partial<Record<FeedKind, Cue>> = { chat: "chat", paused: "unshared", joined: "joined", left: "left", removed: "left" };

export function readPrefs(stored: string | null): SoundPrefs {
  try {
    const prefs = JSON.parse(stored ?? "{}") as Partial<SoundPrefs> | null;
    return { knock: prefs?.knock !== false, on: prefs?.on !== false, people: prefs?.people === true };
  } catch {
    return { knock: true, on: true, people: false };
  }
}

export function readVolume(stored: string | null): number {
  const volume = Math.round(Number(stored));
  return stored && volume > 0 ? Math.min(VOLUME_MAX, volume) : VOLUME_NORMAL;
}

export class Sounds {
  private unlocked = false;
  private last: Cue | null = null;
  private until = 0;

  constructor(private readonly output: Output) {}

  unlock(): void {
    this.unlocked = true;
    this.output.unlock();
  }

  hear(cue: Cue, listener: Listener, from?: string): void {
    if (!this.unlocked || !wanted(cue, listener, from)) return;

    const now = this.output.now();
    if (now < this.until && (cue === this.last || SOUNDS[cue].coveredBy === this.last || this.until - now > WAIT_SECONDS)) return;

    const start = Math.max(now, this.until);
    this.output.play(SOUNDS[cue], start);
    this.until = start + duration(SOUNDS[cue]) + GAP_SECONDS;
    this.last = cue;
  }
}

export function duration(sound: Sound): number {
  return Math.max(...sound.notes.map(([, at]) => at)) + NOTE_SECONDS;
}

function wanted(cue: Cue, listener: Listener, from?: string): boolean {
  const sound = SOUNDS[cue];
  if (!listener.sounds[sound.pref ?? "on"]) return false;
  if (sound.people && !listener.sounds.people) return false;
  if (sound.heardBy !== "everyone" && listener.role !== sound.heardBy) return false;
  if (from !== undefined && from === listener.you) return false;

  return !(cue === "chat" && listener.panel === "chat");
}

interface Param {
  setValueAtTime(value: number, at: number): unknown;
  linearRampToValueAtTime(value: number, at: number): unknown;
  exponentialRampToValueAtTime(value: number, at: number): unknown;
}

interface Part {
  connect(destination: Part): unknown;
}

interface Context {
  readonly currentTime: number;
  readonly destination: Part;
  resume(): Promise<void>;
  suspend(): Promise<void>;
  createGain(): Part & { gain: Param };
  createOscillator(): Part & { frequency: Param; onended: ((event: Event) => unknown) | null; start(at: number): void; stop(at: number): void };
}

export function webAudio(create: () => Context): Output {
  let context: Context | null = null;
  let allowed = false;
  let playing = 0;
  const rest = () => {
    if (!playing) void context?.suspend().catch(() => {});
  };
  return {
    now: () => context?.currentTime ?? 0,
    unlock() {
      if (allowed) return;

      try {
        context ??= create();
      } catch {
        return;
      }
      const allow = () => {
        allowed = true;
        rest();
      };
      void context.resume().then(allow, () => {});
    },
    play(sound, start) {
      if (!context) return;

      void context.resume().catch(() => {});
      for (const [hertz, at] of sound.notes) {
        const begin = start + at;
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        oscillator.frequency.setValueAtTime(hertz, begin);
        gain.gain.setValueAtTime(0, begin);
        gain.gain.linearRampToValueAtTime(VOLUME * sound.level, begin + ATTACK_SECONDS);
        gain.gain.exponentialRampToValueAtTime(0.0001, begin + NOTE_SECONDS);
        oscillator.connect(gain);
        gain.connect(context.destination);
        playing += 1;
        oscillator.onended = () => {
          playing -= 1;
          rest();
        };
        oscillator.start(begin);
        oscillator.stop(begin + NOTE_SECONDS);
      }
    },
  };
}

export interface Screen {
  muted: boolean;
  volume: number;
}

export interface ScreenContext<Stream> {
  readonly currentTime: number;
  readonly destination: Part;
  resume(): Promise<void>;
  suspend(): Promise<void>;
  createGain(): Part & { gain: Param };
  createMediaStreamSource(stream: Stream): Part & { disconnect(): unknown };
}

export class ScreenSound<Track, Stream> {
  private context: ScreenContext<Stream> | null = null;
  private level: (Part & { gain: Param }) | null = null;
  private source: { track: Track; node: Part & { disconnect(): unknown } } | null = null;
  private broken = false;

  constructor(
    private readonly screen: Screen,
    private readonly create: () => ScreenContext<Stream>,
    private readonly streamOf: (track: Track) => Stream,
  ) {}

  set(track: Track | null, gain: number): void {
    if (track && gain > 0) this.open();
    else void this.context?.suspend().catch(() => {});
    if (this.context && this.level && this.feed(this.context, this.level, track)) {
      this.screen.muted = true;
      this.level.gain.setValueAtTime(gain, this.context.currentTime);
      return;
    }
    this.screen.muted = gain === 0;
    this.screen.volume = Math.min(1, gain);
  }

  private open(): void {
    if (this.broken) return;

    try {
      if (!this.context) {
        const context = this.create();
        const level = context.createGain();
        level.connect(context.destination);
        this.context = context;
        this.level = level;
      }
      void this.context.resume().catch(() => {});
    } catch {
      this.broken = true;
      this.context = null;
    }
  }

  private feed(context: ScreenContext<Stream>, level: Part, track: Track | null): boolean {
    if (this.source?.track === track) return true;

    this.source?.node.disconnect();
    this.source = null;
    if (!track) return true;

    try {
      const node = context.createMediaStreamSource(this.streamOf(track));
      node.connect(level);
      this.source = { track, node };
      return true;
    } catch {
      this.broken = true;
      this.context = null;
      this.level = null;
      return false;
    }
  }
}
