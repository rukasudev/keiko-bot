import type { Quality } from "../protocol";

export interface Mode {
  height: number;
  fps: number;
  bitrate: number;
  hint: "motion" | "detail";
}

export interface Encoding {
  maxBitrate: number;
  maxFramerate: number;
  scaleResolutionDownBy: number;
}

export interface Sending {
  since: number;
  limited: boolean;
}

export interface Line {
  limited: boolean;
  free: boolean;
  available: number | null;
  used: number;
}

export interface Picture {
  height: number;
  fps: number;
}

export type Format = "VP8" | "H264" | "VP9" | "AV1";

export type Falls = "frames" | "resolution";

export type Degradation = "maintain-resolution" | "maintain-framerate";

export interface Sent {
  codec: string;
  width: number;
  height: number;
  fps: number;
  people: number;
  hardware: boolean | null;
  encoder: string | null;
}

interface Codec {
  mimeType: string;
}

export const FALLS: Falls[] = ["frames", "resolution"];
export const FORMAT: Format = "H264";
const FORMATS: Format[] = [FORMAT, "VP8", "VP9", "AV1"];
const ALWAYS: Format[] = [FORMAT, "VP8"];

export const MODES: Record<Quality, Mode> = {
  "720p60": { height: 720, fps: 60, bitrate: 4_500_000, hint: "motion" },
  "1080p30": { height: 1080, fps: 30, bitrate: 6_000_000, hint: "detail" },
  "1080p60": { height: 1080, fps: 60, bitrate: 8_000_000, hint: "motion" },
  "1440p30": { height: 1440, fps: 30, bitrate: 9_000_000, hint: "detail" },
};

export const RELAYED = { height: 720, fps: 30, bitrate: 2_500_000 } as const;
export const CEILING_KBPS = 12_000;
export const DEGRADATION = "maintain-resolution";
const FAST_FPS = 60;
const SLOW_BITRATE = 400_000;
export const SOUND_BITRATE = 128_000;
const LADDER = [360, 480, 540, 720, 900, 1080, 1440, 2160];
const VIDEO_CODECS = /^(VP8|VP9|AV1|H264|H265)$/i;
const BELOW = { height: 0.85, fps: 0.6 };
const RECOVERED = { height: 0.95, fps: 0.75 };
export const SETTLE_MS = 10_000;
export const SQUEEZED_SAMPLES = 3;
export const RISEN_SAMPLES = 5;
const TOLD_SHARE = 0.7;
const STEPS = [720, 1080];
const STEP_SHARE = 0.8;
const ROOM_SHARE = 0.7;
const SHORT_SHARE = 0.55;
const LIGHT_SHARE = 0.5;
const CALM_MS = 10_000;
const STEADY_MS = 60_000;
const MOST_PATIENCE = 16;

export function encodingOf(quality: Quality, relayed: boolean, height: number, limit = Infinity): Encoding {
  const mode = MODES[quality];
  if (!relayed) return { maxBitrate: mode.bitrate, maxFramerate: mode.fps, scaleResolutionDownBy: Math.max(1, height / limit) };

  return {
    maxBitrate: Math.min(mode.bitrate, RELAYED.bitrate),
    maxFramerate: Math.min(mode.fps, RELAYED.fps),
    scaleResolutionDownBy: Math.max(1, height / RELAYED.height),
  };
}

export function slowed(encoding: Encoding): Encoding {
  return { ...encoding, maxBitrate: Math.min(encoding.maxBitrate, SLOW_BITRATE) };
}

export function degradationOf(quality: Quality, falls: Falls, connectedFor: number): Degradation {
  return falls === "resolution" && MODES[quality].fps === FAST_FPS && connectedFor >= SETTLE_MS ? "maintain-framerate" : DEGRADATION;
}

export function formatsOf(codecs: Codec[]): Format[] {
  return FORMATS.filter((format) => ALWAYS.includes(format) || codecs.some((codec) => isFormat(codec, format)));
}

export function inOrder<T extends Codec>(codecs: T[], format: Format): T[] {
  return [...codecs.filter((codec) => isFormat(codec, format)), ...codecs.filter((codec) => !isFormat(codec, format))];
}

export function together(sent: Sent[]): Sent[] {
  const groups = new Map<string, Sent>();
  for (const one of sent) {
    const kind = [one.codec, one.encoder, one.hardware].join();
    const group = groups.get(kind);
    const worst = group && group.height <= one.height ? group : one;
    groups.set(kind, { ...worst, fps: Math.min(one.fps, group?.fps ?? one.fps), people: one.people + (group?.people ?? 0) });
  }
  return [...groups.values()];
}

export function startKbps(quality: Quality): number {
  return Math.min(MODES[quality].bitrate, RELAYED.bitrate) / 1000;
}

export function withRates(sdp: string, quality: Quality): string {
  return formatted(sdp, "video", VIDEO_CODECS, { "x-google-start-bitrate": startKbps(quality), "x-google-max-bitrate": CEILING_KBPS });
}

export function withMusic(sdp: string): string {
  return formatted(sdp, "audio", /^opus$/i, { stereo: 1, "sprop-stereo": 1, maxaveragebitrate: SOUND_BITRATE, usedtx: 0 });
}

export function expectedOf(encoding: Encoding, source: Picture): Picture {
  return {
    height: Math.round(source.height / encoding.scaleResolutionDownBy),
    fps: Math.round(Math.min(source.fps, encoding.maxFramerate) / 10) * 10,
  };
}

export class Expected {
  private told: Picture | null = null;
  private higher: number[] = [];

  read(picture: Picture): Picture | null {
    const { told } = this;
    if (told && picture.height === told.height && picture.fps >= told.fps * TOLD_SHARE) {
      this.higher = picture.fps > told.fps ? [...this.higher, picture.fps] : [];
      return this.higher.length < RISEN_SAMPLES ? null : this.tell({ ...picture, fps: Math.min(...this.higher) });
    }
    return this.tell(picture);
  }

  private tell(picture: Picture): Picture {
    this.told = picture;
    this.higher = [];
    return picture;
  }
}

export class Fit {
  limit = Infinity;
  private slow = 0;
  private freeSince: number | null = null;
  private roseAt: number | null = null;
  private patience = 1;

  read(now: number, since: number, height: number, bitrate: number, line: Line): boolean {
    this.slow = line.limited && now - since >= SETTLE_MS ? this.slow + 1 : 0;
    this.freeSince = line.free ? (this.freeSince ?? now) : null;
    if (this.roseAt !== null && now - this.roseAt >= STEADY_MS) {
      this.roseAt = null;
      this.patience = 1;
    }
    return this.slow >= SQUEEZED_SAMPLES ? this.fall(height) : this.rise(now, height, bitrate, line);
  }

  private fall(height: number): boolean {
    const lower = STEPS.findLast((step) => step <= Math.min(this.limit, height) * STEP_SHARE);
    if (!lower) return false;

    if (this.roseAt !== null) this.patience = Math.min(this.patience * 2, MOST_PATIENCE);
    this.roseAt = null;
    return this.move(lower);
  }

  private rise(now: number, height: number, bitrate: number, line: Line): boolean {
    if (this.limit === Infinity || this.freeSince === null || now - this.freeSince < CALM_MS * this.patience) return false;

    const higher = STEPS.find((step) => step > this.limit && step <= height * STEP_SHARE) ?? Infinity;
    if (!fits(line, bitrate * Math.min(1, higher / height))) return false;

    this.roseAt = now;
    return this.move(higher);
  }

  private move(limit: number): boolean {
    this.limit = limit;
    this.slow = 0;
    this.freeSince = null;
    return true;
  }
}

export class Slow {
  private shown = false;
  private streak = 0;

  read(now: number, since: number, expected: Picture | null, received: Picture): boolean {
    const settled = expected !== null && now - since >= SETTLE_MS;
    const wanted = settled && (this.shown ? !reaches(received, expected, RECOVERED) : !reaches(received, expected, BELOW));
    this.streak = wanted === this.shown ? 0 : this.streak + 1;
    if (this.streak < SQUEEZED_SAMPLES) return this.shown;

    this.shown = wanted;
    this.streak = 0;
    return this.shown;
  }
}

export class Squeeze {
  private squeezed = false;
  private streak = 0;
  private told = false;

  read(now: number, sending: Sending[]): boolean {
    const settled = sending.filter((connection) => now - connection.since >= SETTLE_MS);
    const squeezed = settled.length > 0 && settled.every((connection) => connection.limited);
    this.streak = squeezed === this.squeezed ? this.streak + 1 : 1;
    this.squeezed = squeezed;
    if (this.streak < SQUEEZED_SAMPLES) return false;
    if (!squeezed) {
      this.told = false;
      return false;
    }
    if (this.told) return false;

    this.told = true;
    return true;
  }
}

export function isShort(available: number | null, bitrate: number): boolean {
  return available === null || available < bitrate * SHORT_SHARE;
}

export function ladderHeight(height: number): number {
  return LADDER.find((step) => Math.abs(step - height) <= step * 0.02) ?? height;
}

function fits({ available, used }: Line, bitrate: number): boolean {
  return available === null || available >= bitrate * ROOM_SHARE || used < available * LIGHT_SHARE;
}

function isFormat({ mimeType }: Codec, format: Format): boolean {
  return mimeType.toLowerCase() === `video/${format.toLowerCase()}`;
}

function reaches(received: Picture, expected: Picture, share: Picture): boolean {
  return received.height >= expected.height * share.height && received.fps >= expected.fps * share.fps;
}

function formatted(sdp: string, kind: "audio" | "video", codec: RegExp, params: Record<string, number>): string {
  const sections: string[][] = [[]];
  for (const line of sdp.split("\r\n")) {
    if (line.startsWith("m=")) sections.push([]);
    sections.at(-1)!.push(line);
  }
  return sections.map((section) => (section[0]?.startsWith(`m=${kind} `) ? tuned(section, codec, params) : section).join("\r\n")).join("\r\n");
}

function tuned(section: string[], codec: RegExp, params: Record<string, number>): string[] {
  const maps = section.map((line) => /^a=rtpmap:(\d+) ([^/]+)\//.exec(line)).filter((match) => match !== null);
  const types = new Set(maps.filter((match) => codec.test(match[2]!)).map((match) => match[1]!));
  const formats = new Set(section.map((line) => /^a=fmtp:(\d+) /.exec(line)?.[1]));
  return section.flatMap((line) => {
    const format = /^a=fmtp:(\d+) (.*)$/.exec(line);
    if (format && types.has(format[1]!)) return [`a=fmtp:${format[1]} ${merged(format[2]!, params)}`];
    const map = /^a=rtpmap:(\d+) /.exec(line);
    if (map && types.has(map[1]!) && !formats.has(map[1])) return [line, `a=fmtp:${map[1]} ${merged("", params)}`];
    return [line];
  });
}

function merged(current: string, params: Record<string, number>): string {
  const pairs = new Map(current.split(";").filter(Boolean).map((pair) => [pair.split("=")[0]!, pair] as const));
  for (const [key, value] of Object.entries(params)) pairs.set(key, `${key}=${value}`);
  return [...pairs.values()].join(";");
}
