import { describe, expect, it } from "vitest";
import { MUSIC, focusOf, keepsSound, openCapture, recordsPage, requestFor, settleFocus, supportOf, swapSound, tabSoundRequest, warningOf, type Focus, type Platform, type Request, type Support } from "../src/page/capture";

const CHROME = (major: number) => `Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36`;
const FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0";
const EVERY_CONSTRAINT = ["displaySurface", "restrictOwnAudio", "suppressLocalAudioPlayback", "height", "frameRate"];
const WINDOWS_11: Platform = { name: "Windows", version: "15.0.0" };
const WINDOWS_10: Platform = { name: "Windows", version: "10.0.0" };
const FULL: Support = { sound: true, hint: true, ownSound: true, windowSound: true };
const VIDEO = { height: { max: 1080 }, frameRate: { max: 30 } };

function support(platform: Platform | null, major = 141, constraints = EVERY_CONSTRAINT): Support {
  return supportOf({ sound: true, agent: CHROME(major), constraints, platform });
}

class FakeTrack {
  stopped = false;

  constructor(readonly name: string) {}

  stop(): void {
    this.stopped = true;
  }
}

class FakeStream {
  constructor(
    readonly video: FakeTrack,
    public audio: FakeTrack[],
  ) {}

  getAudioTracks(): FakeTrack[] {
    return [...this.audio];
  }

  addTrack(track: FakeTrack): void {
    this.audio.push(track);
  }

  removeTrack(track: FakeTrack): void {
    this.audio = this.audio.filter((candidate) => candidate !== track);
  }
}

class FakeSender {
  constructor(public track: FakeTrack | null) {}

  async replaceTrack(track: FakeTrack | null): Promise<void> {
    this.track = track;
  }
}

describe("what each choice asks Chrome for", () => {
  it("opens a game or an app on the windows and sends only that app's sound", () => {
    expect(requestFor("window", FULL, VIDEO)).toEqual({
      video: { ...VIDEO, displaySurface: "window" },
      audio: { ...MUSIC, restrictOwnAudio: true },
      selfBrowserSurface: "exclude",
      windowAudio: "window",
      audioSelection: "preferred",
    });
  });

  it("opens a browser video on the tabs, with the tab's sound and the switch to another tab", () => {
    expect(requestFor("browser", FULL, VIDEO)).toEqual({
      video: { ...VIDEO, displaySurface: "browser" },
      audio: { ...MUSIC, restrictOwnAudio: true },
      selfBrowserSurface: "exclude",
      surfaceSwitching: "include",
      audioSelection: "preferred",
    });
  });

  it("opens the entire screen with the computer's sound offered but not ticked for the person", () => {
    const request = requestFor("monitor", FULL, VIDEO);
    expect(request).toEqual({ video: { ...VIDEO, displaySurface: "monitor" }, audio: { ...MUSIC, restrictOwnAudio: true }, selfBrowserSurface: "exclude", systemAudio: "include" });
    expect(request).not.toHaveProperty("audioSelection");
  });

  it.each(["window", "browser", "monitor"] as const)("never offers the room's own tab, and keeps its sounds out when Chrome can, for %s", (surface) => {
    expect(requestFor(surface, FULL, VIDEO)).toMatchObject({ selfBrowserSurface: "exclude", audio: { restrictOwnAudio: true } });
    expect(requestFor(surface, { ...FULL, ownSound: false }, VIDEO).audio).toEqual(MUSIC);
  });

  it.each(["window", "browser", "monitor"] as const)("asks for the sound of %s as music, in stereo and with no voice processing", (surface) => {
    expect(requestFor(surface, FULL, VIDEO).audio).toMatchObject({ echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 2 });
    expect(tabSoundRequest({ ...FULL, ownSound: false }).audio).toEqual(MUSIC);
  });

  it("leaves the picker where Chrome opens it when Chrome cannot be pointed at a kind", () => {
    expect(requestFor("window", { ...FULL, hint: false }, VIDEO).video).toEqual(VIDEO);
  });

  it("shares a window without sound where the system cannot send one app's sound, so the call never goes along", () => {
    expect(requestFor("window", { ...FULL, windowSound: false }, VIDEO)).toEqual({
      video: { ...VIDEO, displaySurface: "window" },
      audio: { ...MUSIC, restrictOwnAudio: true },
      selfBrowserSurface: "exclude",
      windowAudio: "exclude",
    });
  });

  it("takes a tab's sound from the tabs alone, never from a screen", () => {
    expect(tabSoundRequest(FULL)).toEqual({
      video: { displaySurface: "browser" },
      audio: { ...MUSIC, restrictOwnAudio: true },
      selfBrowserSurface: "exclude",
      monitorTypeSurfaces: "exclude",
      audioSelection: "preferred",
    });
  });
});

describe("what this Chrome and this system can do", () => {
  it("sends one app's sound on Windows 11 and on macOS 14.2 or later, with Chrome 141 or later", () => {
    expect(support(WINDOWS_11).windowSound).toBe(true);
    expect(support({ name: "macOS", version: "14.2.0" }).windowSound).toBe(true);
    expect(support({ name: "macOS", version: "26.5.0" }).windowSound).toBe(true);
  });

  it("cannot send one app's sound on Windows 10, an older macOS, Linux or an older Chrome", () => {
    expect(support(WINDOWS_10).windowSound).toBe(false);
    expect(support({ name: "macOS", version: "14.1.2" }).windowSound).toBe(false);
    expect(support({ name: "Linux", version: "" }).windowSound).toBe(false);
    expect(support({ name: "Chrome OS", version: "16093.0.0" }).windowSound).toBe(false);
    expect(support(WINDOWS_11, 140).windowSound).toBe(false);
  });

  it("assumes the sound goes while the system's version is still unknown, so no one is warned by mistake", () => {
    expect(support(null).windowSound).toBe(true);
    expect(support({ name: "Windows", version: null }).windowSound).toBe(true);
  });

  it("reads the kind hint and the room's own sounds from the constraints Chrome lists", () => {
    expect(support(WINDOWS_11)).toMatchObject({ hint: true, ownSound: true });
    expect(support(WINDOWS_11, 141, ["height", "frameRate"])).toMatchObject({ hint: false, ownSound: false });
  });

  it("offers nothing about sound in a browser that shares no sound", () => {
    expect(supportOf({ sound: false, agent: FIREFOX, constraints: EVERY_CONSTRAINT, platform: WINDOWS_11 })).toEqual({ sound: false, hint: false, ownSound: false, windowSound: false });
  });
});

describe("the owner's warning about the sound that went along", () => {
  it("comes when the entire screen went with sound, since the call goes along", () => {
    expect(warningOf("monitor", true, FULL)).toBe("call");
  });

  it("stays away when the entire screen went without sound, or a tab or a window went with theirs", () => {
    expect(warningOf("monitor", false, FULL)).toBeNull();
    expect(warningOf("browser", true, FULL)).toBeNull();
    expect(warningOf("window", true, FULL)).toBeNull();
  });

  it("tells that a window goes without sound only where the system cannot send one app's sound", () => {
    expect(warningOf("window", false, { ...FULL, windowSound: false })).toBe("window");
    expect(warningOf("window", false, FULL)).toBeNull();
  });

  it("takes any sound off a window where the system cannot send one app's sound, since it could only be the whole computer's", () => {
    expect(keepsSound("window", { ...FULL, windowSound: false })).toBe(false);
    expect(keepsSound("window", FULL)).toBe(true);
    expect(keepsSound("monitor", { ...FULL, windowSound: false })).toBe(true);
    expect(keepsSound("browser", { ...FULL, windowSound: false })).toBe(true);
  });

  it("never comes in a browser that shares no sound", () => {
    expect(warningOf("monitor", true, { ...FULL, sound: false })).toBeNull();
    expect(warningOf("window", false, { sound: false, hint: false, ownSound: false, windowSound: false })).toBeNull();
  });
});

describe("the room's own sounds", () => {
  it.each(["monitor", "window"])("could go out with %s only when its sound is shared and the browser does not say it leaves them out", (surface) => {
    expect(recordsPage(surface, [{ restrictOwnAudio: false }])).toBe(true);
    expect(recordsPage(surface, [{}])).toBe(true);
    expect(recordsPage(surface, [{ restrictOwnAudio: true }])).toBe(false);
    expect(recordsPage(surface, [])).toBe(false);
  });

  it("never go out with another tab, whose sound is its own", () => {
    expect(recordsPage("browser", [{}])).toBe(false);
  });
});

describe("opening Chrome's picker", () => {
  it("asks again with the plain request when this Chrome refuses one of the options", async () => {
    const asked: Request[] = [];
    const plain: Request = { video: VIDEO, audio: MUSIC };
    const stream = await openCapture(
      async (request) => {
        asked.push(request);
        if (asked.length === 1) throw new TypeError("The provided value 'window' is not a valid enum value");
        return "stream";
      },
      requestFor("window", FULL, VIDEO),
      plain,
    );
    expect(stream).toBe("stream");
    expect(asked.at(-1)).toBe(plain);
  });

  it("never asks again when the person closed the picker", async () => {
    let calls = 0;
    const closed = new Error("Permission denied");
    closed.name = "NotAllowedError";
    const opening = openCapture(
      async () => {
        calls += 1;
        throw closed;
      },
      requestFor("monitor", FULL, VIDEO),
      { video: VIDEO, audio: MUSIC },
    );
    await expect(opening).rejects.toBe(closed);
    expect(calls).toBe(1);
  });
});

class FakeControl {
  asked: Focus[] = [];

  constructor(private readonly refuses = false) {}

  setFocusBehavior(focus: Focus): void {
    if (this.refuses) throw new DOMException("The window of opportunity for focus-decision is closed.", "InvalidStateError");
    this.asked.push(focus);
  }
}

describe("where the browser goes once the owner picked what to share", () => {
  it("moves to the tab or the window that was picked, as Meet does", () => {
    expect(focusOf("browser")).toBe("focus-captured-surface");
    expect(focusOf("window")).toBe("focus-captured-surface");
  });

  it("stays put for the entire screen, which has nothing to move to, and when the browser does not say what was picked", () => {
    expect(focusOf("monitor")).toBeNull();
    expect(focusOf(undefined)).toBeNull();
  });

  it("tells the browser only for a tab or a window, since Chrome refuses a focus asked for a screen", () => {
    for (const [surface, asked] of [["browser", ["focus-captured-surface"]], ["window", ["focus-captured-surface"]], ["monitor", []], [undefined, []]] as const) {
      const control = new FakeControl();
      settleFocus(control, surface);
      expect(control.asked, String(surface)).toEqual(asked);
    }
  });

  it("keeps the share going when the browser has no focus control or refuses the call", () => {
    expect(() => settleFocus(null, "browser")).not.toThrow();
    expect(() => settleFocus(new FakeControl(true), "window")).not.toThrow();
  });
});

describe("changing the sound of a share", () => {
  it("puts a tab's sound in place of the screen's and keeps the picture for every viewer", async () => {
    const screen = new FakeTrack("screen");
    const system = new FakeTrack("system sound");
    const tab = new FakeTrack("tab sound");
    const stream = new FakeStream(screen, [system]);
    const sounds = [new FakeSender(system), new FakeSender(system)];

    await swapSound(stream, sounds, tab);
    expect(stream.getAudioTracks()).toEqual([tab]);
    expect(sounds.map((sender) => sender.track)).toEqual([tab, tab]);
    expect(system.stopped).toBe(true);
    expect(stream.video).toBe(screen);
    expect(screen.stopped).toBe(false);
  });

  it("takes the sound out and leaves the picture going", async () => {
    const screen = new FakeTrack("screen");
    const system = new FakeTrack("system sound");
    const stream = new FakeStream(screen, [system]);
    const sound = new FakeSender(system);

    await swapSound(stream, [sound], null);
    expect(stream.getAudioTracks()).toEqual([]);
    expect(sound.track).toBeNull();
    expect(system.stopped).toBe(true);
    expect(screen.stopped).toBe(false);
  });

  it("still changes the sound for the others when one viewer's connection refuses it", async () => {
    const stream = new FakeStream(new FakeTrack("screen"), [new FakeTrack("system sound")]);
    const tab = new FakeTrack("tab sound");
    const broken = { replaceTrack: async () => Promise.reject(new Error("closed")) };
    const working = new FakeSender(null);

    await swapSound(stream, [broken, working], tab);
    expect(working.track).toBe(tab);
    expect(stream.getAudioTracks()).toEqual([tab]);
  });
});
