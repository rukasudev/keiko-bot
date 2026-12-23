import type { ClientMessage, Quality } from "../protocol";
import { MUSIC, keepsSound, openCapture, recordsPage, requestFor, settleFocus, swapSound, tabSoundRequest, warningOf, type FocusControl, type Request, type Support, type Surface, type Warning } from "./capture";
import { Expected, FORMAT, Fit, MODES, SOUND_BITRATE, Slow, Squeeze, degradationOf, encodingOf, expectedOf, inOrder, isShort, slowed, together, withMusic, withStart, type Degradation, type Falls, type Format, type Picture, type Sending, type Sent } from "./quality";

export type Level = "good" | "unstable" | "poor";

export type Captured = "ok" | "cancelled" | "failed";

export interface Measure {
  level: Level;
  height: number;
  fps: number;
  mbps: number;
  ping: number | null;
}

type Send = (message: ClientMessage) => void;

interface Signal {
  sdp?: RTCSessionDescriptionInit;
  candidate?: RTCIceCandidateInit;
  restart?: boolean;
  fresh?: boolean;
  expected?: Picture;
  slow?: boolean;
}

interface Connection {
  pc: RTCPeerConnection;
  video: RTCRtpSender;
  audio: RTCRtpSender;
  pending: RTCIceCandidateInit[];
  bytes: number;
  at: number;
  since: number;
  relayed: boolean;
  height: number;
  degradation: Degradation | null;
  expected: Expected;
  fit: Fit;
  slow: boolean;
}

interface Pair {
  relayed: boolean;
  bytes: number;
}

const RELAY_EVERY = 60_000;
const SWITCH_MS = 4000;
const QUALITY_LOG = "[rooms quality]";

class IceGate {
  servers: RTCIceServer[] = [];
  private open!: () => void;
  ready = new Promise<void>((resolve) => (this.open = resolve));

  set(servers: RTCIceServer[]): void {
    this.servers = servers;
    this.open();
  }
}

export class OwnerMedia {
  stream: MediaStream | null = null;
  readonly ice = new IceGate();
  measure: Measure | null = null;
  sent: Sent[] = [];
  private format: Format = FORMAT;
  private formatAt = Date.now();
  private falls: Falls = "frames";
  private slow = false;
  private connections = new Map<string, Connection>();
  private timers: number[] = [];
  private squeeze = new Squeeze();
  private awaited = new Set<string>();
  private stopped = false;

  constructor(
    private readonly send: Send,
    private quality: Quality,
    private readonly changed: () => void,
    private readonly lowered: () => void,
    private readonly tests: boolean,
  ) {
    this.timers.push(window.setInterval(() => void this.sample(), 2000));
    this.timers.push(window.setInterval(() => void this.reportRelay(), RELAY_EVERY));
  }

  get surface(): string | null {
    return this.stream?.getVideoTracks()[0]?.getSettings().displaySurface ?? null;
  }

  get recordsPage(): boolean {
    const sounds = this.stream?.getAudioTracks() ?? [];
    return recordsPage(this.surface, sounds.map((track) => track.getSettings() as { restrictOwnAudio?: boolean }));
  }

  async setQuality(quality: Quality): Promise<void> {
    if (quality === this.quality) return;

    this.quality = quality;
    const video = this.stream?.getVideoTracks()[0];
    if (video) video.contentHint = MODES[quality].hint;
    await video?.applyConstraints(this.constraints()).catch(() => {});
    await Promise.all([...this.connections.values()].map((connection) => this.encode(connection)));
    this.changed();
  }

  get fell(): Sent | null {
    if (Date.now() - this.formatAt < SWITCH_MS) return null;
    return this.sent.find(({ codec }) => codec !== this.format) ?? null;
  }

  setFormat(format: Format): void {
    this.format = format;
    this.formatAt = Date.now();
    for (const [peer, connection] of this.connections) void this.reformat(peer, connection, format);
  }

  setFalls(falls: Falls): void {
    this.falls = falls;
    for (const connection of this.connections.values()) void this.encode(connection, connection.height);
  }

  setSlow(slow: boolean): void {
    this.slow = slow;
    for (const connection of this.connections.values()) void this.encode(connection, connection.height);
  }

  warning(support: Support): Warning {
    const video = this.stream?.getVideoTracks()[0];
    if (!this.stream || !video) return null;

    return warningOf(video.getSettings().displaySurface, this.stream.getAudioTracks().length > 0, support);
  }

  async capture(surface: Surface | null, support: Support): Promise<Captured> {
    const shape = this.constraints();
    const plain: Request = { video: shape, audio: MUSIC };
    let stream: MediaStream;
    try {
      stream = await openCapture(display, surface ? requestFor(surface, support, shape) : plain, plain);
    } catch (error) {
      return outcomeOf(error);
    }
    const video = stream.getVideoTracks()[0];
    if (!video) return "failed";

    if (!keepsSound(video.getSettings().displaySurface, support)) await swapSound(stream, [], null);
    if (this.stopped) {
      stream.getTracks().forEach((track) => track.stop());
      return "cancelled";
    }
    video.contentHint = MODES[this.quality].hint;
    video.addEventListener("ended", () => this.ended(stream));
    const previous = this.stream;
    this.stream = stream;
    await Promise.all([...this.connections.values()].map((connection) => this.attach(connection).then(() => this.encode(connection))));
    previous?.getTracks().forEach((track) => track.stop());
    if (!this.stream) return "failed";

    this.send({ t: "sharing", on: true });
    this.changed();
    return "ok";
  }

  async soundFromTab(support: Support): Promise<Captured | "silent"> {
    let tab: MediaStream;
    try {
      tab = await openCapture(display, tabSoundRequest(support), { video: {}, audio: MUSIC });
    } catch (error) {
      return outcomeOf(error);
    }
    tab.getVideoTracks().forEach((track) => track.stop());
    const sound = tab.getAudioTracks()[0];
    if (!sound) return "silent";
    if (!this.stream) {
      sound.stop();
      return "failed";
    }
    await this.setSound(sound);
    sound.addEventListener("ended", () => {
      if (this.stream?.getAudioTracks().includes(sound)) void this.setSound(null);
    });
    return "ok";
  }

  unshare(): void {
    const stream = this.stream;
    if (!stream) return;

    this.ended(stream);
    stream.getTracks().forEach((track) => track.stop());
  }

  async dropSound(): Promise<void> {
    if (this.stream) await this.setSound(null);
  }

  async addPeer(peer: string): Promise<void> {
    this.dropPeer(peer);
    this.awaited.add(peer);
    await this.ice.ready;
    if (!this.awaited.delete(peer)) return;

    const pc = new RTCPeerConnection({ iceServers: this.ice.servers, bundlePolicy: "max-bundle" });
    const video = pc.addTransceiver("video", { direction: "sendonly" }).sender;
    const audio = pc.addTransceiver("audio", { direction: "sendonly" }).sender;
    const connection: Connection = { pc, video, audio, pending: [], bytes: 0, at: 0, since: Date.now(), relayed: false, height: 0, degradation: null, expected: new Expected(), fit: new Fit(), slow: false };
    prefer(connection, this.format);
    this.connections.set(peer, connection);
    pc.addEventListener("icecandidate", (event) => {
      if (event.candidate) this.send({ t: "signal", to: peer, data: { candidate: event.candidate.toJSON() } });
    });
    await this.attach(connection);
    if (this.connections.get(peer) !== connection) return;

    await this.offer(peer, connection, false);
    this.changed();
  }

  dropPeer(peer: string): void {
    this.awaited.delete(peer);
    const connection = this.connections.get(peer);
    if (!connection) return;

    connection.pc.close();
    this.connections.delete(peer);
    this.changed();
  }

  async onSignal(from: string, data: Signal): Promise<void> {
    const connection = this.connections.get(from);
    if (data.fresh) return this.addPeer(from);
    if (!connection) return;

    if (data.restart) return this.offer(from, connection, true);
    if (data.slow !== undefined) {
      connection.slow = this.tests && data.slow;
      return this.encode(connection, connection.height);
    }
    if (data.sdp?.type === "answer") {
      await connection.pc.setRemoteDescription({ type: "answer", sdp: withStart(withMusic(data.sdp.sdp ?? ""), this.quality) });
      for (const candidate of connection.pending.splice(0)) await connection.pc.addIceCandidate(candidate).catch(() => {});
      await this.encode(connection);
    } else if (data.candidate) {
      if (connection.pc.remoteDescription) await connection.pc.addIceCandidate(data.candidate).catch(() => {});
      else connection.pending.push(data.candidate);
    }
  }

  closeAll(): void {
    this.awaited.clear();
    for (const peer of [...this.connections.keys()]) this.dropPeer(peer);
  }

  stop(): void {
    this.stopped = true;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    this.measure = null;
    this.closeAll();
    this.timers.forEach((timer) => clearInterval(timer));
    this.changed();
  }

  private ended(stream: MediaStream): void {
    if (this.stream !== stream) return;

    this.stream = null;
    this.send({ t: "sharing", on: false });
    for (const peer of [...this.connections.keys()]) void this.addPeer(peer);
    this.changed();
  }

  private async setSound(track: MediaStreamTrack | null): Promise<void> {
    await swapSound(this.stream!, [...this.connections.values()].map((connection) => connection.audio), track);
    this.changed();
  }

  private constraints(): MediaTrackConstraints {
    const mode = MODES[this.quality];
    return { height: { max: mode.height }, frameRate: { max: mode.fps } };
  }

  private async attach(connection: Connection): Promise<void> {
    const video = this.stream?.getVideoTracks()[0] ?? null;
    const audio = this.stream?.getAudioTracks()[0] ?? null;
    await connection.video.replaceTrack(video).catch(() => {});
    await connection.audio.replaceTrack(audio).catch(() => {});
    connection.since = Date.now();
  }

  private async offer(peer: string, connection: Connection, iceRestart: boolean): Promise<void> {
    const offer = await connection.pc.createOffer({ iceRestart });
    await connection.pc.setLocalDescription(offer);
    this.send({ t: "signal", to: peer, data: { sdp: connection.pc.localDescription?.toJSON() } });
  }

  private async reformat(peer: string, connection: Connection, format: Format): Promise<void> {
    await settled(connection.pc);
    if (this.format !== format || this.connections.get(peer) !== connection) return;

    prefer(connection, format);
    await this.offer(peer, connection, false);
  }

  private slows(connection: Connection): boolean {
    return this.slow || connection.slow;
  }

  private degradation(connection: Connection): Degradation {
    return degradationOf(this.quality, this.falls, Date.now() - connection.since);
  }

  private async encode(connection: Connection, height = this.stream?.getVideoTracks()[0]?.getSettings().height ?? MODES[this.quality].height): Promise<void> {
    connection.height = height;
    connection.degradation = this.degradation(connection);
    const parameters = connection.video.getParameters();
    if (!parameters.encodings?.length) parameters.encodings = [{}];
    const encoding = encodingOf(this.quality, connection.relayed, height, connection.fit.limit);
    Object.assign(parameters.encodings[0]!, this.slows(connection) ? slowed(encoding) : encoding);
    await connection.video.setParameters(parameters).catch(() => {});
    const preferred = connection.video.getParameters();
    preferred.degradationPreference = connection.degradation;
    await connection.video.setParameters(preferred).catch(() => {});
    const sound = connection.audio.getParameters();
    if (!sound.encodings?.length) return;

    sound.encodings[0]!.maxBitrate = SOUND_BITRATE;
    await connection.audio.setParameters(sound).catch(() => {});
  }

  private async sample(): Promise<void> {
    if (!this.stream || !this.connections.size) {
      if (this.stream) this.tell(["no viewer yet"]);
      if (this.measure) {
        this.measure = null;
        this.sent = [];
        this.changed();
      }
      return;
    }
    const measures: Measure[] = [];
    const sending: Sending[] = [];
    const sent: Sent[] = [];
    const lines: string[] = [];
    for (const [peer, connection] of this.connections) {
      const stats = await connection.pc.getStats().catch(() => null);
      if (!stats) continue;
      const relayed = pairOf(stats)?.relayed ?? false;
      let outbound: Record<string, any> | null = null;
      let remote: Record<string, any> | null = null;
      let source: Record<string, any> | null = null;
      stats.forEach((report: Record<string, any>) => {
        if (report.type === "outbound-rtp" && report.kind === "video") outbound = report;
        if (report.type === "remote-inbound-rtp" && report.kind === "video") remote = report;
        if (report.type === "media-source" && report.kind === "video") source = report;
      });
      const frames = source as Record<string, any> | null;
      const height = Number(frames?.height) || connection.height;
      if (relayed !== connection.relayed || (relayed && height !== connection.height) || this.degradation(connection) !== connection.degradation) {
        connection.relayed = relayed;
        void this.encode(connection, height);
      }
      if (!outbound) continue;
      const out = outbound as Record<string, any>;
      if (frames?.height) this.expect(peer, connection, { height: Number(frames.height), fps: Number(frames.framesPerSecond) || 0 });
      if (this.tests) {
        sent.push(sentOf(out, stats));
        lines.push(sentLine(peer, out, frames, stats, connection.relayed));
      }
      const now = Number(out.timestamp) || performance.now();
      const bytes = Number(out.bytesSent) || 0;
      const mbps = connection.at ? ((bytes - connection.bytes) * 8) / ((now - connection.at) * 1000) : 0;
      connection.bytes = bytes;
      connection.at = now;
      const fps = Number(out.framesPerSecond) || 0;
      const lost = Number((remote as Record<string, any> | null)?.fractionLost) || 0;
      measures.push({ ...conditions(lost, stats), height: Number(out.frameHeight) || 0, fps, mbps });
      const available = availableOf(stats);
      const needed = encodingOf(this.quality, connection.relayed, height).maxBitrate * Math.min(1, connection.fit.limit / height);
      const limited = this.slows(connection) || (out.qualityLimitationReason === "bandwidth" && isShort(available, needed));
      const line = { limited, free: !limited && out.qualityLimitationReason !== "cpu", available, used: mbps * 1_000_000 };
      if (!connection.relayed && connection.fit.read(Date.now(), connection.since, height, MODES[this.quality].bitrate, line)) void this.encode(connection, height);
      sending.push({ since: connection.since, limited: limited || connection.fit.limit < height });
    }
    this.measure = worst(measures);
    this.sent = together(sent);
    this.changed();
    this.tell(lines);
    if (this.squeeze.read(Date.now(), sending)) this.lowered();
  }

  private tell(lines: string[]): void {
    if (this.tests && this.stream) console.info([`${QUALITY_LOG} ${captureLine(this.stream, this.surface)}`, ...lines].join(" | "));
  }

  private expect(peer: string, connection: Connection, source: Picture): void {
    const expected = connection.expected.read(expectedOf(encodingOf(this.quality, connection.relayed, source.height), source));
    if (expected) this.send({ t: "signal", to: peer, data: { expected } });
  }

  private async reportRelay(): Promise<void> {
    for (const [peer, connection] of this.connections) {
      const bytes = await relayedBytes(connection.pc);
      if (bytes > 0) this.send({ t: "relay", peer, bytes });
    }
  }
}

export class ViewerMedia {
  readonly stream = new MediaStream();
  readonly ice = new IceGate();
  state: "idle" | "connecting" | "live" | "failed" = "idle";
  measure: Measure | null = null;
  slow = false;
  private slowAsked = false;
  private expected: Picture | null = null;
  private lag = new Slow();
  private live = 0;
  private pc: RTCPeerConnection | null = null;
  private owner: string | null = null;
  private pending: RTCIceCandidateInit[] = [];
  private restarted = false;
  private bytes = 0;
  private at = 0;
  private lost = 0;
  private received = 0;
  private timers: number[] = [];

  constructor(
    private readonly send: Send,
    private readonly changed: () => void,
  ) {
    this.timers.push(window.setInterval(() => void this.sample(), 2000));
    this.timers.push(window.setInterval(() => void this.reportRelay(), RELAY_EVERY));
  }

  async onSignal(from: string, data: Signal): Promise<void> {
    await this.ice.ready;
    if (data.sdp?.type === "offer") {
      if (!this.pc || from !== this.owner || this.pc.signalingState === "closed") this.open(from);
      const pc = this.pc!;
      await pc.setRemoteDescription(data.sdp);
      for (const candidate of this.pending.splice(0)) await pc.addIceCandidate(candidate).catch(() => {});
      const answer = await pc.createAnswer();
      await pc.setLocalDescription({ type: "answer", sdp: withMusic(answer.sdp ?? "") });
      this.send({ t: "signal", to: from, data: { sdp: pc.localDescription?.toJSON() } });
      if (this.slowAsked) this.send({ t: "signal", to: from, data: { slow: true } });
    } else if (data.expected && from === this.owner) {
      this.expected = data.expected;
    } else if (data.candidate && from === this.owner && this.pc) {
      if (this.pc.remoteDescription) await this.pc.addIceCandidate(data.candidate).catch(() => {});
      else this.pending.push(data.candidate);
    }
  }

  setSlow(slow: boolean): void {
    this.slowAsked = slow;
    if (this.owner) this.send({ t: "signal", to: this.owner, data: { slow } });
  }

  retry(): void {
    this.restarted = false;
    this.setState("connecting");
    if (this.owner) this.send({ t: "signal", to: this.owner, data: { fresh: true } });
  }

  ownerGone(): void {
    this.pc?.close();
    this.pc = null;
    this.owner = null;
    this.setState("idle");
  }

  stop(): void {
    this.ownerGone();
    this.timers.forEach((timer) => clearInterval(timer));
  }

  private open(owner: string): void {
    this.pc?.close();
    this.owner = owner;
    this.pending = [];
    this.restarted = false;
    this.expected = null;
    this.lag = new Slow();
    this.slow = false;
    const pc = new RTCPeerConnection({ iceServers: this.ice.servers, bundlePolicy: "max-bundle" });
    this.pc = pc;
    this.setState("connecting");
    pc.addEventListener("icecandidate", (event) => {
      if (event.candidate) this.send({ t: "signal", to: owner, data: { candidate: event.candidate.toJSON() } });
    });
    pc.addEventListener("track", (event) => {
      for (const old of this.stream.getTracks().filter((track) => track.kind === event.track.kind)) this.stream.removeTrack(old);
      this.stream.addTrack(event.track);
      this.changed();
    });
    pc.addEventListener("connectionstatechange", () => {
      if (this.pc !== pc) return;
      if (pc.connectionState === "connected") {
        this.restarted = false;
        this.setState("live");
      }
      if (pc.connectionState === "failed") {
        if (!this.restarted) {
          this.restarted = true;
          this.send({ t: "signal", to: owner, data: { restart: true } });
        } else this.setState("failed");
      }
    });
  }

  private setState(state: ViewerMedia["state"]): void {
    if (this.state === state) return;

    this.state = state;
    if (state === "live") this.live = Date.now();
    this.changed();
  }

  private async sample(): Promise<void> {
    if (!this.pc || this.state !== "live") {
      if (this.measure || this.slow) {
        this.measure = null;
        this.slow = false;
        this.changed();
      }
      return;
    }
    const stats = await this.pc.getStats().catch(() => null);
    let inbound: Record<string, any> | null = null;
    stats?.forEach((report: Record<string, any>) => {
      if (report.type === "inbound-rtp" && report.kind === "video") inbound = report;
    });
    if (!inbound) return;
    const report = inbound as Record<string, any>;
    const now = Number(report.timestamp) || performance.now();
    const bytes = Number(report.bytesReceived) || 0;
    const lost = Number(report.packetsLost) || 0;
    const received = Number(report.packetsReceived) || 0;
    const mbps = this.at ? ((bytes - this.bytes) * 8) / ((now - this.at) * 1000) : 0;
    const window = received - this.received + (lost - this.lost);
    const fraction = window > 0 ? (lost - this.lost) / window : 0;
    this.bytes = bytes;
    this.at = now;
    this.lost = lost;
    this.received = received;
    const fps = Number(report.framesPerSecond) || 0;
    this.measure = { ...conditions(fraction, stats!), height: Number(report.frameHeight) || 0, fps, mbps };
    this.slow = this.lag.read(Date.now(), this.live, this.expected, { height: this.measure.height, fps });
    this.changed();
  }

  private async reportRelay(): Promise<void> {
    if (!this.pc || !this.owner) return;

    const bytes = await relayedBytes(this.pc);
    if (bytes > 0) this.send({ t: "relay", peer: this.owner, bytes });
  }
}

function display(request: Request): Promise<MediaStream> {
  const control = focusControl();
  const options = control ? { ...request, controller: control } : request;
  return navigator.mediaDevices.getDisplayMedia(options as DisplayMediaStreamOptions).then((stream) => {
    settleFocus(control, stream.getVideoTracks()[0]?.getSettings().displaySurface);
    stream.getAudioTracks().forEach((track) => (track.contentHint = "music"));
    return stream;
  });
}

function focusControl(): FocusControl | null {
  const Control = (window as Window & { CaptureController?: { new (): FocusControl; prototype: object } }).CaptureController;
  return Control && "setFocusBehavior" in Control.prototype ? new Control() : null;
}

function captureLine(stream: MediaStream, surface: string | null): string {
  const settings = stream.getVideoTracks()[0]?.getSettings() ?? {};
  return `${surface ?? "screen"}, captured ${settings.width ?? "?"}x${settings.height ?? "?"} at ${Math.round(settings.frameRate ?? 0)} fps`;
}

function prefer({ pc, video }: Connection, format: Format): void {
  const codecs = RTCRtpSender.getCapabilities("video")?.codecs ?? [];
  try {
    pc.getTransceivers()
      .find(({ sender }) => sender === video)
      ?.setCodecPreferences(inOrder(codecs, format));
  } catch {}
}

function settled(pc: RTCPeerConnection): Promise<void> {
  if (pc.signalingState === "stable") return Promise.resolve();
  return new Promise((resolve) => pc.addEventListener("signalingstatechange", () => resolve(settled(pc)), { once: true }));
}

function codecOf(out: Record<string, any>, stats: RTCStatsReport): string {
  return String((stats.get(out.codecId) as { mimeType?: string } | undefined)?.mimeType ?? "?").replace(/^video\//, "");
}

function sentOf(out: Record<string, any>, stats: RTCStatsReport): Sent {
  return {
    codec: codecOf(out, stats),
    width: Number(out.frameWidth) || 0,
    height: Number(out.frameHeight) || 0,
    fps: Math.round(Number(out.framesPerSecond) || 0),
    people: 1,
    hardware: typeof out.powerEfficientEncoder === "boolean" ? out.powerEfficientEncoder : null,
    encoder: out.encoderImplementation ?? null,
  };
}

function sentLine(peer: string, out: Record<string, any>, frames: Record<string, any> | null, stats: RTCStatsReport, relayed: boolean): string {
  const time = out.qualityLimitationDurations ?? {};
  const mbps = (bits: unknown) => (Number(bits) ? `${(Number(bits) / 1_000_000).toFixed(1)} Mb/s` : "?");
  return [
    `${peer}: frames in ${frames?.width ?? "?"}x${frames?.height ?? "?"} at ${Math.round(Number(frames?.framesPerSecond) || 0)} fps`,
    `sent ${out.frameWidth ?? "?"}x${out.frameHeight ?? "?"} at ${Math.round(Number(out.framesPerSecond) || 0)} fps`,
    `limited by ${out.qualityLimitationReason ?? "?"} (cpu ${Math.round(time.cpu ?? 0)} s, bandwidth ${Math.round(time.bandwidth ?? 0)} s)`,
    `${out.qualityLimitationResolutionChanges ?? 0} resolution changes`,
    `target ${mbps(out.targetBitrate)}, available ${mbps(availableOf(stats))}`,
    `${codecOf(out, stats)} by ${out.encoderImplementation ?? "?"}${out.powerEfficientEncoder ? " on the graphics card" : ""}${relayed ? ", relayed" : ""}`,
  ].join(", ");
}

function availableOf(stats: RTCStatsReport): number | null {
  let available: number | null = null;
  stats.forEach((report: Record<string, any>) => {
    if (report.type === "candidate-pair" && report.nominated && report.availableOutgoingBitrate) available = Number(report.availableOutgoingBitrate);
  });
  return available;
}

function outcomeOf(error: unknown): Captured {
  return error instanceof DOMException && error.name === "NotAllowedError" ? "cancelled" : "failed";
}

function conditions(lost: number, stats: RTCStatsReport): Pick<Measure, "level" | "ping"> {
  const seconds = roundTrip(stats);
  return { level: levelOf(lost, seconds ?? 0), ping: seconds === null ? null : Math.round(seconds * 1000) };
}

function levelOf(lost: number, roundTripSeconds: number): Level {
  if (lost > 0.08 || roundTripSeconds > 0.6) return "poor";
  if (lost > 0.02 || roundTripSeconds > 0.25) return "unstable";

  return "good";
}

function roundTrip(stats: RTCStatsReport): number | null {
  let seconds: number | null = null;
  stats.forEach((report: Record<string, any>) => {
    if (report.type === "candidate-pair" && (report.nominated || report.selected) && typeof report.currentRoundTripTime === "number") {
      seconds = Math.max(seconds ?? 0, report.currentRoundTripTime);
    }
  });
  return seconds;
}

function worst(measures: Measure[]): Measure | null {
  const rank: Record<Level, number> = { good: 0, unstable: 1, poor: 2 };
  return measures.reduce<Measure | null>((current, next) => (!current || rank[next.level] > rank[current.level] ? next : current), null);
}

async function relayedBytes(pc: RTCPeerConnection): Promise<number> {
  const stats = await pc.getStats().catch(() => null);
  const pair = stats ? pairOf(stats) : null;
  return pair?.relayed ? pair.bytes : 0;
}

function pairOf(stats: RTCStatsReport): Pair | null {
  const byId = new Map<string, Record<string, any>>();
  stats.forEach((report: Record<string, any>) => byId.set(report.id, report));
  let selected: Record<string, any> | undefined;
  for (const report of byId.values()) {
    if (report.type === "transport" && report.selectedCandidatePairId) selected = byId.get(report.selectedCandidatePairId);
  }
  if (!selected) {
    for (const report of byId.values()) if (report.type === "candidate-pair" && report.selected) selected = report;
  }
  if (!selected) return null;

  const local = byId.get(selected.localCandidateId);
  const remote = byId.get(selected.remoteCandidateId);
  return {
    relayed: local?.candidateType === "relay" || remote?.candidateType === "relay",
    bytes: (Number(selected.bytesSent) || 0) + (Number(selected.bytesReceived) || 0),
  };
}
