import { createServer, type Server } from "node:http";
import type { Browser, BrowserContext, Locator, Page, WebSocketRoute } from "@playwright/test";
import { SOUNDS, type Cue } from "../src/page/sounds";
import { checkSignature, sign } from "../src/report";
import { seal, type Claims } from "../src/token";

export const SECRET = "local-dev-only";
const PORT = Number(process.env.ROOMS_E2E_PORT ?? 8788);

export const BASE = `http://127.0.0.1:${PORT}`;
export const TOOLS = `http://127.0.0.1:${PORT + 3}`;
export const OWNER = { id: "1400000000000000004", name: "Ana" };
export const DISCORD_APP = { id: "1300000000000000001", secret: "e2e-client-secret" };

export function now(): number {
  return Math.floor(Date.now() / 1000);
}

export function roomId(): string {
  const alphabet = "abcdefghijklmnopqrstuvwxyz234567";
  return [...crypto.getRandomValues(new Uint8Array(12))].map((byte) => alphabet[byte % 32]).join("");
}

export async function admin(input: Record<string, unknown>, base = BASE): Promise<Response> {
  const body = JSON.stringify(input);
  const timestamp = String(now());
  return fetch(`${base}/api/admin`, {
    method: "POST",
    headers: { "Keiko-Rooms-Timestamp": timestamp, "Keiko-Rooms-Signature": await sign(SECRET, timestamp, body) },
    body,
  });
}

export async function openRoom(overrides: Record<string, unknown> = {}, base = BASE): Promise<string> {
  const room = roomId();
  const body = {
    op: "create",
    room,
    owner: OWNER,
    server: { name: "Toca do Keiko", icon: null },
    g: "1100000000000000002",
    ch: "1200000000000000003",
    lc: "pt-br",
    plan: "free",
    limits: { viewers: 10, quality: "1080p60", hours: 6 },
    expires_at: now() + 6 * 3600,
    password: null,
    access: "approval",
    subject: "Noite de jogo",
    ...overrides,
  };
  const response = await admin(body, base);
  if (response.status !== 201) throw new Error(`create answered ${response.status}: ${await response.text()}`);
  return room;
}

export async function link(room: string, role: "owner" | "guest", sub = OWNER.id, name = OWNER.name, base = BASE): Promise<string> {
  const token = await seal(SECRET, "room", { v: 1, room, role, sub, name, iat: now(), exp: now() + 7 * 3600 } satisfies Claims);
  return `${base}/${room}#t=${token}`;
}

export function discordLogin(room: string, extra: Record<string, unknown> = {}, secret = SECRET): Promise<string> {
  return seal(secret, "discord", { v: 1, room, sub: OWNER.id, name: "Ana Souza", av: null, exp: now() + 900, ...extra });
}

export interface Report {
  body: Record<string, any>;
  signed: boolean;
}

export class Recorder {
  reports: Report[] = [];
  private server: Server | null = null;

  async start(): Promise<void> {
    this.server = createServer((request, response) => {
      let raw = "";
      request.on("data", (chunk) => (raw += chunk));
      request.on("end", async () => {
        const signed = await checkSignature(
          SECRET,
          String(request.headers["keiko-rooms-timestamp"] ?? ""),
          raw,
          String(request.headers["keiko-rooms-signature"] ?? ""),
          now(),
        );
        this.reports.push({ body: JSON.parse(raw || "{}"), signed });
        response.writeHead(signed ? 200 : 403).end();
      });
    });
    await new Promise<void>((resolve) => this.server!.listen(PORT + 1, "127.0.0.1", resolve));
  }

  async stop(): Promise<void> {
    await new Promise<void>((resolve) => this.server?.close(() => resolve()));
  }

  of(room: string, event: string): Report[] {
    return this.reports.filter((report) => report.body.room === room && report.body.event === event);
  }
}

export class FakeDiscord {
  user: Record<string, unknown> = {};
  asked: Array<Record<string, string>> = [];
  exchanged: Array<Record<string, string>> = [];
  private server: Server | null = null;

  async start(): Promise<void> {
    this.server = createServer((request, response) => {
      const url = new URL(request.url ?? "/", `http://127.0.0.1:${PORT + 2}`);
      let raw = "";
      request.on("data", (chunk) => (raw += chunk));
      request.on("end", () => {
        if (url.pathname === "/oauth2/authorize") {
          const query = Object.fromEntries(url.searchParams);
          this.asked.push(query);
          const back = new URL(query.redirect_uri ?? "");
          back.search = new URLSearchParams({ code: `code-${this.asked.length}`, state: query.state ?? "" }).toString();
          return response.writeHead(302, { Location: back.toString() }).end();
        }
        const basic = `Basic ${Buffer.from(`${DISCORD_APP.id}:${DISCORD_APP.secret}`).toString("base64")}`;
        if (url.pathname === "/api/v10/oauth2/token" && request.headers.authorization === basic) {
          this.exchanged.push(Object.fromEntries(new URLSearchParams(raw)));
          return response.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ access_token: "e2e-token", token_type: "Bearer" }));
        }
        if (url.pathname === "/api/v10/users/@me" && request.headers.authorization === "Bearer e2e-token") {
          return response.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(this.user));
        }
        response.writeHead(401).end();
      });
    });
    await new Promise<void>((resolve) => this.server!.listen(PORT + 2, "127.0.0.1", resolve));
  }

  async stop(): Promise<void> {
    await new Promise<void>((resolve) => this.server?.close(() => resolve()));
  }
}

export class Wire {
  up = true;
  dialled = 0;
  held: string[] = [];
  private lines: Array<{ page: WebSocketRoute; server: WebSocketRoute; dead: boolean; waiting: Array<string | Buffer> }> = [];

  async cut(page: Page): Promise<void> {
    await page.routeWebSocket(/\/socket$/, (socket) => {
      this.dialled += 1;
      if (!this.up) return void socket.close({ code: 1011 });

      const line = { page: socket, server: socket.connectToServer(), dead: false, waiting: [] as Array<string | Buffer> };
      this.lines.push(line);
      line.page.onMessage((message) => {
        if (!line.dead) line.server.send(message);
      });
      line.server.onMessage((message) => {
        if (line.dead) return;
        if (this.held.includes(JSON.parse(String(message)).t)) line.waiting.push(message);
        else line.page.send(message);
      });
    });
  }

  freeze(): void {
    for (const line of this.lines) line.dead = true;
  }

  release(): void {
    this.held = [];
    for (const line of this.lines) for (const message of line.waiting.splice(0)) line.page.send(message);
  }

  async drop(code = 1011): Promise<void> {
    await Promise.all(this.lines.splice(0).flatMap(({ page, server }) => [server.close({ code: 1001 }), page.close({ code })]));
  }
}

export async function pictures(page: Page): Promise<void> {
  await page.route("https://cdn.discordapp.com/**", (route) => route.fulfill({ path: "public/assets/keiko-rosto.png", contentType: "image/png" }));
}

export const CANVAS_CAPTURE = (size: { width: number; height: number; fps?: number; busy?: number } = { width: 640, height: 360 }) => {
  let calls = 0;
  const fps = size.fps ?? 30;
  navigator.mediaDevices.getDisplayMedia = async () => {
    calls += 1;
    const color = calls === 1 ? "#ff0000" : "#0000ff";
    const canvas = document.createElement("canvas");
    canvas.width = size.width;
    canvas.height = size.height;
    const context = canvas.getContext("2d")!;
    const busy = size.busy ?? 0;
    const patches = Array.from({ length: busy ? 8 : 0 }, () => {
      const patch = context.createImageData(busy, busy);
      patch.data.forEach((_, index) => (patch.data[index] = index % 4 === 3 ? 255 : Math.random() * 255));
      return patch;
    });
    let tick = 0;
    window.setInterval(() => {
      context.fillStyle = color;
      context.fillRect(0, 0, size.width, size.height);
      context.fillStyle = "#ffffff";
      context.fillRect((tick++ * 8) % (size.width - 40), 0, 16, 16);
      const patch = patches[tick % 8];
      if (patch) context.putImageData(patch, (tick * 6) % (size.width - busy), 40);
    }, Math.floor(1000 / fps));
    return canvas.captureStream(fps);
  };
};

export const NETWORK = (seen: { relay: boolean; squeezed: boolean; available?: number }) => {
  const peers: RTCPeerConnection[] = [];
  (window as unknown as { peers: RTCPeerConnection[] }).peers = peers;
  (window as unknown as { network: typeof seen }).network = seen;
  const Native = window.RTCPeerConnection;
  const native = Native.prototype.getStats;
  window.RTCPeerConnection = class extends Native {
    constructor(configuration?: RTCConfiguration) {
      super(configuration);
      peers.push(this);
    }
  };
  Native.prototype.getStats = async function (this: RTCPeerConnection) {
    const stats = await native.call(this);
    const copy = new Map<string, Record<string, unknown>>();
    stats.forEach((report: Record<string, unknown>, id: string) => {
      const changed = { ...report };
      if (seen.relay && report.type === "local-candidate") changed.candidateType = "relay";
      if (seen.squeezed && report.type === "outbound-rtp" && report.kind === "video") changed.qualityLimitationReason = "bandwidth";
      if (seen.available && report.type === "candidate-pair" && report.availableOutgoingBitrate) changed.availableOutgoingBitrate = seen.available;
      if (seen.squeezed && report.type === "candidate-pair" && report.availableOutgoingBitrate) changed.availableOutgoingBitrate = 1_000_000;
      if (seen.squeezed && report.type === "inbound-rtp" && report.kind === "video") {
        changed.frameHeight = Math.round(Number(report.frameHeight) / 3);
        changed.framesPerSecond = Math.round(Number(report.framesPerSecond) / 3);
      }
      copy.set(id, changed);
    });
    return copy as unknown as RTCStatsReport;
  };
};

export async function squeeze(page: Page, squeezed: boolean): Promise<void> {
  await page.evaluate((on) => ((window as unknown as { network: { squeezed: boolean } }).network.squeezed = on), squeezed);
}

export const OWN_SOUND = (keptOut: boolean) => {
  const native = MediaStreamTrack.prototype.getSettings;
  MediaStreamTrack.prototype.getSettings = function () {
    return { ...native.call(this), restrictOwnAudio: keptOut };
  };
};

export async function receiving(page: Page): Promise<{ height: number; fps: number }> {
  return page.evaluate(async () => {
    const picture = { height: 0, fps: 0 };
    const stats = await (window as unknown as { peers: RTCPeerConnection[] }).peers.at(-1)?.getStats();
    stats?.forEach((report: Record<string, any>) => {
      if (report.type === "inbound-rtp" && report.kind === "video") Object.assign(picture, { height: report.frameHeight ?? 0, fps: report.framesPerSecond ?? 0 });
    });
    return picture;
  });
}

export async function heights(page: Page, seconds: number): Promise<number[]> {
  return page.evaluate(async (span) => {
    const seen: number[] = [];
    let first = 0;
    while (!first || performance.now() - first < span * 1000) {
      const peer = (window as unknown as { peers: RTCPeerConnection[] }).peers.at(-1);
      const stats = await peer?.getStats();
      stats?.forEach((report: Record<string, any>) => {
        if (report.type !== "inbound-rtp" || report.kind !== "video" || !report.frameHeight) return;
        first ||= performance.now();
        seen.push(report.frameHeight);
      });
      await new Promise((done) => setTimeout(done, 250));
    }
    return seen;
  }, seconds);
}

export async function sound(page: Page): Promise<{ target: number | null; fmtp: string | null; local: string | null; settings: MediaTrackSettings | null; hint: string | null }> {
  return page.evaluate(async () => {
    const peer = (window as unknown as { peers: RTCPeerConnection[] }).peers.at(-1);
    const stats = await peer?.getStats();
    const codecs = new Map<string, string>();
    let target: number | null = null;
    let codec: string | null = null;
    stats?.forEach((report: Record<string, any>) => {
      if (report.type === "codec") codecs.set(report.id, report.sdpFmtpLine ?? "");
      if (report.kind === "audio" && (report.type === "outbound-rtp" || report.type === "inbound-rtp")) {
        target = report.targetBitrate ?? null;
        codec = report.codecId ?? null;
      }
    });
    const opus = (peer?.localDescription?.sdp ?? "").split("\r\n").find((line) => /^a=rtpmap:\d+ opus\//i.test(line))?.split(/[: ]/)[1];
    const track = peer?.getSenders().find((sender) => sender.track?.kind === "audio")?.track ?? null;
    return {
      target,
      fmtp: codec ? (codecs.get(codec) ?? null) : null,
      local: (peer?.localDescription?.sdp ?? "").split("\r\n").find((line) => line.startsWith(`a=fmtp:${opus} `)) ?? null,
      settings: track?.getSettings() ?? null,
      hint: track?.contentHint ?? null,
    };
  });
}

export async function encoding(
  page: Page,
): Promise<{ maxBitrate?: number; maxFramerate?: number; scaleResolutionDownBy?: number; degradation?: string } | null> {
  return page.evaluate(() => {
    const peers = (window as unknown as { peers: RTCPeerConnection[] }).peers;
    const sender = peers.at(-1)?.getTransceivers().find((transceiver) => transceiver.receiver.track.kind === "video")?.sender;
    const parameters = sender?.getParameters();
    const { maxBitrate, maxFramerate, scaleResolutionDownBy } = parameters?.encodings[0] ?? {};
    return parameters ? { maxBitrate, maxFramerate, scaleResolutionDownBy, degradation: parameters.degradationPreference } : null;
  });
}

export const SPEAKER = () => {
  const heard: number[] = [];
  const param = () => ({
    value: 0,
    setValueAtTime(value: number) {
      this.value = value;
    },
    linearRampToValueAtTime() {},
    exponentialRampToValueAtTime() {},
  });
  const part = { connect: () => undefined };
  const contexts: unknown[] = [];
  const speakers: Array<{ state: string }> = [];
  (window as unknown as { heard: number[] }).heard = heard;
  (window as unknown as { speakers: Array<{ state: string }> }).speakers = speakers;
  (window as unknown as { contexts: unknown[] }).contexts = contexts;
  (window as unknown as { AudioContext: unknown }).AudioContext = class {
    state = "suspended";
    constructor(options?: unknown) {
      contexts.push(options ?? null);
      speakers.push(this);
    }
    destination = part;
    get currentTime() {
      return performance.now() / 1000;
    }
    async resume() {
      this.state = "running";
    }
    async suspend() {
      this.state = "suspended";
    }
    createGain() {
      return { ...part, gain: param() };
    }
    createOscillator() {
      const frequency = param();
      const oscillator = { ...part, frequency, onended: null as (() => void) | null, start: () => heard.push(frequency.value), stop: (at: number) => setTimeout(() => oscillator.onended?.(), at * 1000 - performance.now()) };
      return oscillator;
    }
    createMediaStreamSource() {
      return { connect: (level: unknown) => ((window as unknown as { screenLevel: unknown }).screenLevel = level), disconnect: () => undefined };
    }
  };
};

export const SCREENS = () => {
  const seen: Array<[string, string]> = [];
  (window as unknown as { screens: Array<[string, string]> }).screens = seen;
  new MutationObserver(() => {
    const view = document.getElementById("app")?.dataset.view;
    const title = document.getElementById("gate-t")?.textContent ?? "";
    if (!view) return;
    if (seen.at(-1)?.[0] === view) seen[seen.length - 1] = [view, title];
    else seen.push([view, title]);
  }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["data-view"] });
};

export async function screens(page: Page): Promise<Array<[string, string]>> {
  return page.evaluate(() => (window as unknown as { screens: Array<[string, string]> }).screens);
}

export async function level(page: Page): Promise<number | null> {
  return page.evaluate(() => (window as unknown as { screenLevel?: { gain: { value: number } } }).screenLevel?.gain.value ?? null);
}

export const WINDOWS_11 = { name: "Windows", version: "15.0.0" };
export const WINDOWS_10 = { name: "Windows", version: "10.0.0" };

export const PLATFORM = (platform: { name: string; version: string }) => {
  const data = { platform: platform.name, mobile: false, brands: [], getHighEntropyValues: async () => ({ platform: platform.name, platformVersion: platform.version }) };
  Object.defineProperty(navigator, "userAgentData", { get: () => data });
};

export const ASKED = () => {
  const asked: unknown[] = [];
  const native = navigator.mediaDevices.getDisplayMedia.bind(navigator.mediaDevices);
  (window as unknown as { asked: unknown[] }).asked = asked;
  navigator.mediaDevices.getDisplayMedia = (options?: DisplayMediaStreamOptions) => {
    asked.push(JSON.parse(JSON.stringify(options ?? {})));
    return native(options).then((stream) => ((window as unknown as { captured: MediaStream }).captured = stream));
  };
};

export const PICKER = () => {
  const native = navigator.mediaDevices.getDisplayMedia.bind(navigator.mediaDevices);
  const picker = { open: false, choose: () => {}, stream: null as MediaStream | null };
  (window as unknown as { picker: typeof picker }).picker = picker;
  navigator.mediaDevices.getDisplayMedia = async (options?: DisplayMediaStreamOptions) => {
    picker.open = true;
    await new Promise<void>((chosen) => (picker.choose = chosen));
    picker.stream = await native(options);
    return picker.stream;
  };
};

export const FOCUS = () => {
  const focused: string[] = [];
  const control = (window as unknown as { CaptureController: { prototype: { setFocusBehavior(focus: string): void } } }).CaptureController.prototype;
  const native = control.setFocusBehavior;
  (window as unknown as { focused: string[] }).focused = focused;
  control.setFocusBehavior = function (focus: string) {
    try {
      native.call(this, focus);
      focused.push(focus);
    } catch (error) {
      focused.push(`refused: ${(error as Error).message}`);
      throw error;
    }
  };
};

export async function focused(page: Page): Promise<string[]> {
  return page.evaluate(() => (window as unknown as { focused: string[] }).focused);
}

export async function asked(page: Page): Promise<Array<Record<string, any>>> {
  return page.evaluate(() => (window as unknown as { asked: Array<Record<string, any>> }).asked);
}

export async function sending(page: Page): Promise<{ video: string | null; audio: string | null }> {
  return page.evaluate(() => {
    const peer = (window as unknown as { peers: RTCPeerConnection[] }).peers.at(-1);
    const of = (kind: string) => peer?.getTransceivers().find((transceiver) => transceiver.receiver.track.kind === kind)?.sender.track?.id ?? null;
    return { video: of("video"), audio: of("audio") };
  });
}

export async function heard(page: Page): Promise<number[]> {
  return page.evaluate(() => (window as unknown as { heard: number[] }).heard);
}

export function notes(...cues: Cue[]): number[] {
  return cues.flatMap((cue) => SOUNDS[cue].notes.map(([hertz]) => hertz));
}

export async function ownerPage(
  browser: Browser,
  room: string,
  fakeCanvas = true,
  prepare: (page: Page) => Promise<unknown> = async () => {},
  base = BASE,
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await page.addInitScript(SPEAKER);
  if (fakeCanvas) await page.addInitScript(CANVAS_CAPTURE);
  await prepare(page);
  await page.goto(await link(room, "owner", OWNER.id, OWNER.name, base));
  await page.locator("#app[data-view=room]").waitFor();
  return { context, page };
}

export async function guestPage(
  browser: Browser,
  url: string,
  prepare: (page: Page) => Promise<unknown> = async () => {},
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await page.addInitScript(SPEAKER);
  await prepare(page);
  await page.goto(url);
  return { context, page };
}

export async function knock(browser: Browser, room: string, name: string): Promise<{ context: BrowserContext; page: Page }> {
  const visitor = await guestPage(browser, `/${room}`);
  await visitor.page.getByLabel("Seu nome").fill(name);
  await visitor.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await visitor.page.locator("#app[data-view=waiting]").waitFor();
  return visitor;
}

export async function visitors(room: string, names: string[], base = BASE): Promise<{ close(): void }> {
  const sockets: WebSocket[] = [];
  for (const name of names) {
    const socket = new WebSocket(`${base.replace("http", "ws")}/api/rooms/${room}/socket`, { headers: { Origin: base } } as never);
    sockets.push(socket);
    await new Promise((open) => socket.addEventListener("open", open, { once: true }));
    socket.send(JSON.stringify({ t: "join", name }));
    await new Promise((waiting) => socket.addEventListener("message", waiting, { once: true }));
  }
  return { close: () => sockets.forEach((socket) => socket.close(1000)) };
}

export function presenting(page: Page): Locator {
  return page.locator("#stage-msg").getByRole("button", { name: "Parar de compartilhar" });
}

export async function share(page: Page, choice = "Tela inteira"): Promise<void> {
  await page.locator('[data-key="share-cta"]').click();
  await page.getByRole("dialog", { name: "O que você vai compartilhar?" }).getByRole("button", { name: choice }).click();
  await presenting(page).waitFor();
}

export async function ownCapture(page: Page): Promise<boolean> {
  return page.evaluate(() => Boolean((document.querySelector("#screen") as HTMLVideoElement).srcObject));
}

export async function frames(page: Page): Promise<{ width: number; frames: number; id: string | null; pixel: number[] }> {
  return page.evaluate(() => {
    const video = document.querySelector("#screen") as HTMLVideoElement;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth || 1;
    canvas.height = video.videoHeight || 1;
    const context = canvas.getContext("2d")!;
    context.drawImage(video, 0, 0);
    const pixel = [...context.getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data];
    return {
      width: video.videoWidth,
      frames: video.getVideoPlaybackQuality().totalVideoFrames,
      id: (video.srcObject as MediaStream | null)?.id ?? null,
      pixel,
    };
  });
}

export function isRed(pixel: number[]): boolean {
  return (pixel[0] ?? 0) > 180 && (pixel[1] ?? 255) < 80 && (pixel[2] ?? 255) < 80;
}

export function isBlue(pixel: number[]): boolean {
  return (pixel[2] ?? 0) > 180 && (pixel[0] ?? 255) < 80 && (pixel[1] ?? 255) < 80;
}
