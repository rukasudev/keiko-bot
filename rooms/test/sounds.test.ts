import { describe, expect, it } from "vitest";
import {
  FEED_CUES,
  GAP_SECONDS,
  SOUNDS,
  ScreenSound,
  Sounds,
  VOLUME_MAX,
  WAIT_SECONDS,
  duration,
  readPrefs,
  readVolume,
  webAudio,
  type Cue,
  type Listener,
  type Output,
  type ScreenContext,
  type Sound,
} from "../src/page/sounds";

const CUES = Object.keys(SOUNDS) as Cue[];
const OWNER_ONLY: Cue[] = ["knock", "ending"];
const GUEST_ONLY: Cue[] = ["admitted"];

class Speaker implements Output {
  clock = 0;
  played: Array<{ cue: Cue; start: number }> = [];

  now(): number {
    return this.clock;
  }

  unlock(): void {}

  play(sound: Sound, start: number): void {
    this.played.push({ cue: CUES.find((cue) => SOUNDS[cue] === sound)!, start });
  }
}

function listener(overrides: Partial<Listener> = {}): Listener {
  return { role: "guest", you: "me", panel: null, sounds: { knock: true, on: true, people: true }, ...overrides };
}

function room(touched = true): { sounds: Sounds; speaker: Speaker } {
  const speaker = new Speaker();
  const sounds = new Sounds(speaker);
  if (touched) sounds.unlock();
  return { sounds, speaker };
}

function heard(cue: Cue, who: Listener, from?: string): Cue[] {
  const { sounds, speaker } = room();
  sounds.hear(cue, who, from);
  return speaker.played.map((play) => play.cue);
}

describe("the room's sounds", () => {
  it.each(OWNER_ONLY)("play %s for the owner and never for a viewer", (cue) => {
    expect(heard(cue, listener({ role: "owner" }))).toEqual([cue]);
    expect(heard(cue, listener({ role: "guest" }))).toEqual([]);
  });

  it.each(GUEST_ONLY)("play %s for a viewer and never for the owner", (cue) => {
    expect(heard(cue, listener({ role: "guest" }))).toEqual([cue]);
    expect(heard(cue, listener({ role: "owner" }))).toEqual([]);
  });

  it.each(["shared", "unshared"] as const)("play %s for the owner and for a viewer", (cue) => {
    expect(heard(cue, listener({ role: "owner" }))).toEqual([cue]);
    expect(heard(cue, listener({ role: "guest" }))).toEqual([cue]);
  });

  it("end a share with the notes that started it, the other way round, when the room says it paused", () => {
    const hertz = (cue: Cue) => SOUNDS[cue].notes.map(([note]) => note);
    expect(hertz("unshared")).toEqual(hertz("shared").reverse());
    expect(SOUNDS.unshared.level).toBe(SOUNDS.shared.level);
    expect(FEED_CUES.paused).toBe("unshared");
    expect(FEED_CUES.sharing).toBeUndefined();
  });

  it("tell a sharer who leaves with one sound, the end of the share, and another departure with its own", () => {
    const { sounds, speaker } = room();
    sounds.hear("unshared", listener());
    sounds.hear("left", listener(), "owner");
    expect(speaker.played.map((play) => play.cue)).toEqual(["unshared"]);

    speaker.clock = 10;
    sounds.hear("left", listener(), "someone");
    expect(speaker.played.map((play) => play.cue)).toEqual(["unshared", "left"]);
  });

  it.each(CUES.filter((cue) => cue !== "knock"))("stay silent for %s when Avisos com som is off", (cue) => {
    const sounds = { knock: true, on: false, people: true };
    expect(heard(cue, listener({ role: SOUNDS[cue].heardBy === "owner" ? "owner" : "guest", sounds }), "someone")).toEqual([]);
  });

  it("play a knock by its own switch, whatever Avisos com som says", () => {
    const owner = (knock: boolean, on: boolean) => listener({ role: "owner", sounds: { knock, on, people: false } });
    expect(heard("knock", owner(true, false))).toEqual(["knock"]);
    expect(heard("knock", owner(false, true))).toEqual([]);
  });

  it("play arrivals and departures only with their own switch on, which starts off", () => {
    expect(readPrefs(null)).toEqual({ knock: true, on: true, people: false });
    for (const cue of ["joined", "left"] as const) {
      expect(heard(cue, listener({ sounds: readPrefs(null) }), "someone")).toEqual([]);
      expect(heard(cue, listener({ sounds: { knock: true, on: true, people: true } }), "someone")).toEqual([cue]);
    }
    expect(heard("chat", listener({ sounds: readPrefs(null) }), "someone")).toEqual(["chat"]);
  });

  it("never play for one's own message or one's own arrival", () => {
    expect(heard("chat", listener(), "me")).toEqual([]);
    expect(heard("joined", listener(), "me")).toEqual([]);
    expect(heard("chat", listener(), "someone")).toEqual(["chat"]);
  });

  it("play a new message only while the chat is closed", () => {
    expect(heard("chat", listener({ panel: "chat" }), "someone")).toEqual([]);
    expect(heard("chat", listener({ panel: "settings" }), "someone")).toEqual(["chat"]);
    expect(heard("chat", listener({ panel: null }), "someone")).toEqual(["chat"]);
  });

  it("stay silent until the person touches the page", () => {
    const { sounds, speaker } = room(false);
    sounds.hear("knock", listener({ role: "owner" }));
    sounds.hear("dropped", listener());
    expect(speaker.played).toEqual([]);

    sounds.unlock();
    sounds.hear("knock", listener({ role: "owner" }));
    expect(speaker.played.map((play) => play.cue)).toEqual(["knock"]);
  });

  it("never play two at once: the next waits for the end, a repeat is dropped", () => {
    const { sounds, speaker } = room();
    const owner = listener({ role: "owner" });
    sounds.hear("knock", owner);
    sounds.hear("knock", owner);
    sounds.hear("chat", owner, "someone");
    expect(speaker.played).toEqual([
      { cue: "knock", start: 0 },
      { cue: "chat", start: duration(SOUNDS.knock) + GAP_SECONDS },
    ]);

    speaker.clock = 10;
    sounds.hear("knock", owner);
    expect(speaker.played.at(-1)).toEqual({ cue: "knock", start: 10 });
  });

  it("drop a sound that would wait too long behind the others", () => {
    const { sounds, speaker } = room();
    const owner = listener({ role: "owner" });
    for (const cue of ["ending", "knock", "dropped", "back", "chat"] as const) sounds.hear(cue, owner, "someone");
    expect(speaker.played.map((play) => play.cue)).toEqual(["ending", "knock"]);
    expect(speaker.played[1]!.start).toBeLessThanOrEqual(WAIT_SECONDS);
  });

  it("keep every tone short, soft and told apart from the others by its notes", () => {
    const melodies = CUES.map((cue) => JSON.stringify(SOUNDS[cue].notes));
    expect(new Set(melodies).size).toBe(CUES.length);
    for (const cue of CUES) {
      expect(duration(SOUNDS[cue]), cue).toBeLessThanOrEqual(1);
      expect(SOUNDS[cue].level, cue).toBeLessThanOrEqual(1);
    }
  });

  it("read the stored switches and fall back to the defaults on anything else", () => {
    expect(readPrefs('{"on":false,"people":true}')).toEqual({ knock: true, on: false, people: true });
    expect(readPrefs('{"knock":false}')).toEqual({ knock: false, on: true, people: false });
    expect(readPrefs("not json")).toEqual({ knock: true, on: true, people: false });
    expect(readPrefs("null")).toEqual({ knock: true, on: true, people: false });
  });
});

describe("the browser's audio for the cues", () => {
  it("runs only while a cue plays, since a running one costs battery in a silent room", async () => {
    const ended: Array<() => void> = [];
    const param = { setValueAtTime: () => undefined, linearRampToValueAtTime: () => undefined, exponentialRampToValueAtTime: () => undefined };
    const part = { connect: () => undefined };
    let running = false;
    const output = webAudio(() => ({
      currentTime: 0,
      destination: part,
      resume: async () => void (running = true),
      suspend: async () => void (running = false),
      createGain: () => ({ ...part, gain: param }),
      createOscillator: () => {
        const oscillator = { ...part, frequency: param, onended: null as ((event: Event) => unknown) | null, start: () => undefined, stop: () => undefined };
        ended.push(() => oscillator.onended?.(new Event("ended")));
        return oscillator;
      },
    }));

    output.unlock();
    await Promise.resolve();
    expect(running).toBe(false);

    output.play(SOUNDS.knock, 0);
    expect(running).toBe(true);
    ended[0]!();
    expect(running).toBe(true);
    ended[1]!();
    expect(running).toBe(false);
  });
});

class FakeMixer implements ScreenContext<string> {
  currentTime = 4;
  running = true;
  destination = { connect: () => undefined };
  level = 1;
  fed: string[] = [];
  playing: string | null = null;

  constructor(private readonly refuses = false) {}

  async resume(): Promise<void> {
    this.running = true;
  }

  async suspend(): Promise<void> {
    this.running = false;
  }

  createGain() {
    const mixer = this;
    return {
      connect: () => undefined,
      gain: {
        setValueAtTime(value: number) {
          mixer.level = value;
        },
        linearRampToValueAtTime: () => undefined,
        exponentialRampToValueAtTime: () => undefined,
      },
    };
  }

  createMediaStreamSource(stream: string) {
    if (this.refuses) throw new Error("no MediaStream source here");
    this.fed.push(stream);
    return {
      connect: () => {
        this.playing = stream;
      },
      disconnect: () => {
        if (this.playing === stream) this.playing = null;
      },
    };
  }
}

function screen(refuses = false): { sound: ScreenSound<string, string>; element: { muted: boolean; volume: number }; mixers: FakeMixer[] } {
  const element = { muted: true, volume: 1 };
  const mixers: FakeMixer[] = [];
  const sound = new ScreenSound(
    element,
    () => {
      mixers.push(new FakeMixer(refuses));
      return mixers.at(-1)!;
    },
    (track: string) => `stream of ${track}`,
  );
  return { sound, element, mixers };
}

describe("the screen's volume", () => {
  it("is read back from the browser, at 100 percent when nothing or nonsense was kept, and never above 300", () => {
    expect(readVolume(null)).toBe(100);
    expect(readVolume("250")).toBe(250);
    expect(readVolume("999")).toBe(VOLUME_MAX);
    expect(readVolume("0")).toBe(100);
    expect(readVolume("loud")).toBe(100);
  });

  it("opens no audio of its own while the sound is still off, before the viewer touched it", () => {
    const { sound, element, mixers } = screen();
    sound.set("screen sound", 0);
    expect(mixers).toEqual([]);
    expect(element.muted).toBe(true);
  });

  it("plays above 100 percent through its own gain and keeps the video silent, so nothing plays twice", () => {
    const { sound, element, mixers } = screen();
    sound.set("screen sound", 2.5);
    expect(mixers).toHaveLength(1);
    expect(mixers[0]!.level).toBe(2.5);
    expect(mixers[0]!.playing).toBe("stream of screen sound");
    expect(element.muted).toBe(true);

    sound.set("screen sound", 0);
    expect(mixers[0]!.level).toBe(0);
    expect(mixers[0]!.fed).toHaveLength(1);
  });

  it("rests while the screen is muted or gone, and wakes for the next sound", () => {
    const { sound, mixers } = screen();
    sound.set("screen sound", 1);
    expect(mixers[0]!.running).toBe(true);
    sound.set("screen sound", 0);
    expect(mixers[0]!.running).toBe(false);
    sound.set("screen sound", 1);
    expect(mixers[0]!.running).toBe(true);
    sound.set(null, 1);
    expect(mixers[0]!.running).toBe(false);
    expect(mixers[0]!.playing).toBe(null);
  });

  it("follows the sound when the owner's connection brings a new track", () => {
    const { sound, mixers } = screen();
    sound.set("first sound", 1);
    sound.set("second sound", 1);
    expect(mixers[0]!.fed).toEqual(["stream of first sound", "stream of second sound"]);
    expect(mixers[0]!.playing).toBe("stream of second sound");
  });

  it("falls back to the video's own volume, up to 100 percent, when the browser has no way to mix it", () => {
    const { sound, element } = screen(true);
    sound.set("screen sound", 2.5);
    expect(element).toEqual({ muted: false, volume: 1 });
    sound.set("screen sound", 0.4);
    expect(element).toEqual({ muted: false, volume: 0.4 });
    sound.set("screen sound", 0);
    expect(element.muted).toBe(true);
  });
});
