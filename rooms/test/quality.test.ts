import { describe, expect, it } from "vitest";
import { QUALITIES } from "../src/protocol";
import {
  CEILING_KBPS,
  DEGRADATION,
  MODES,
  RELAYED,
  SETTLE_MS,
  SOUND_BITRATE,
  SQUEEZED_SAMPLES,
  Expected,
  Fit,
  Slow,
  Squeeze,
  degradationOf,
  encodingOf,
  expectedOf,
  formatsOf,
  inOrder,
  isShort,
  ladderHeight,
  slowed,
  startKbps,
  together,
  withMusic,
  withRates,
  type Line,
  type Picture,
  type Sending,
  type Sent,
} from "../src/page/quality";

const SETTLED = 0;
const AT = SETTLE_MS;

function readings(squeeze: Squeeze, sending: Sending[], times: number): boolean[] {
  return Array.from({ length: times }, (_, index) => squeeze.read(AT + index * 2000, sending));
}

const ANSWER = [
  "v=0",
  "o=- 1 2 IN IP4 127.0.0.1",
  "s=-",
  "t=0 0",
  "a=group:BUNDLE 0 1",
  "m=video 9 UDP/TLS/RTP/SAVPF 96 97 98 99",
  "a=mid:0",
  "a=rtpmap:96 VP8/90000",
  "a=rtcp-fb:96 nack",
  "a=rtpmap:97 rtx/90000",
  "a=fmtp:97 apt=96",
  "a=rtpmap:98 VP9/90000",
  "a=fmtp:98 profile-id=0",
  "a=rtpmap:99 rtx/90000",
  "a=fmtp:99 apt=98",
  "m=audio 9 UDP/TLS/RTP/SAVPF 111 63",
  "a=mid:1",
  "a=rtpmap:111 opus/48000/2",
  "a=fmtp:111 minptime=10;useinbandfec=1",
  "a=rtpmap:63 red/48000/2",
  "a=fmtp:63 111/111",
  "",
].join("\r\n");

const lines = (sdp: string) => sdp.split("\r\n");

describe("the quality modes", () => {
  it("each have their own height and frame rate, and all keep the chosen resolution while the frame rate gives way", () => {
    expect(MODES["720p60"]).toMatchObject({ height: 720, fps: 60, hint: "motion" });
    expect(MODES["1080p30"]).toMatchObject({ height: 1080, fps: 30, hint: "detail" });
    expect(MODES["1080p60"]).toMatchObject({ height: 1080, fps: 60, hint: "motion" });
    expect(MODES["1440p30"]).toMatchObject({ height: 1440, fps: 30, hint: "detail" });
    expect(DEGRADATION).toBe("maintain-resolution");
  });

  it.each(QUALITIES)("send %s to a direct viewer at the mode's own rate and size", (quality) => {
    expect(encodingOf(quality, false, 1080)).toEqual({ maxBitrate: MODES[quality].bitrate, maxFramerate: MODES[quality].fps, scaleResolutionDownBy: 1 });
  });

  it.each(QUALITIES)("send %s to a viewer reached through the relay at 720p and 30 fps at most", (quality) => {
    const encoding = encodingOf(quality, true, 1080);
    expect(encoding.maxFramerate).toBe(30);
    expect(encoding.maxBitrate).toBe(RELAYED.bitrate);
    expect(1080 / encoding.scaleResolutionDownBy).toBe(720);
  });

  it("bring a 1440p capture down to 720p for a viewer reached through the relay", () => {
    expect(encodingOf("1440p30", true, 1440).scaleResolutionDownBy).toBe(2);
  });

  it("never scale up a capture that is already 720p or smaller for the relay", () => {
    expect(encodingOf("720p60", true, 720).scaleResolutionDownBy).toBe(1);
    expect(encodingOf("1080p30", true, 360).scaleResolutionDownBy).toBe(1);
  });
});

describe("the start of a connection", () => {
  it.each(QUALITIES)("starts %s at the relay's rate at most, so the first frames are already the chosen size", (quality) => {
    expect(startKbps(quality)).toBe(Math.min(MODES[quality].bitrate, RELAYED.bitrate) / 1000);
    expect(startKbps(quality)).toBe(2500);
  });

  it("writes the start rate and the ceiling on every video codec of the answer, adding the line a codec lacks, and leaves the repair streams and the sound alone", () => {
    const tuned = lines(withRates(ANSWER, "1080p60"));
    expect(tuned.slice(tuned.indexOf("a=rtpmap:96 VP8/90000"), tuned.indexOf("a=rtpmap:96 VP8/90000") + 2)).toEqual(["a=rtpmap:96 VP8/90000", "a=fmtp:96 x-google-start-bitrate=2500;x-google-max-bitrate=12000"]);
    expect(tuned).toContain("a=fmtp:98 profile-id=0;x-google-start-bitrate=2500;x-google-max-bitrate=12000");
    expect(tuned).toContain("a=fmtp:97 apt=96");
    expect(tuned).toContain("a=fmtp:111 minptime=10;useinbandfec=1");
    expect(withRates(withRates(ANSWER, "1080p60"), "1080p60")).toBe(withRates(ANSWER, "1080p60"));
    expect(tuned.length).toBe(lines(ANSWER).length + 1);
  });
});

describe("the ceiling of a connection", () => {
  it.each(QUALITIES)("stays above the rate of %s, so the first check of the line reaches it", (quality) => {
    expect(CEILING_KBPS).toBeGreaterThan(MODES[quality].bitrate / 1000);
  });
});

describe("the shared sound", () => {
  it("asks Opus for stereo music at its own rate, with no silence cut, and leaves the redundancy codec and the video alone", () => {
    const tuned = lines(withMusic(ANSWER));
    expect(tuned).toContain(`a=fmtp:111 minptime=10;useinbandfec=1;stereo=1;sprop-stereo=1;maxaveragebitrate=${SOUND_BITRATE};usedtx=0`);
    expect(tuned).toContain("a=fmtp:63 111/111");
    expect(tuned).toContain("a=fmtp:98 profile-id=0");
    expect(withMusic(withMusic(ANSWER))).toBe(withMusic(ANSWER));
    expect(SOUND_BITRATE).toBe(128_000);
  });
});

describe("what a viewer should receive", () => {
  it("is the captured picture at the mode's frame rate, rounded to tens, for a direct viewer", () => {
    expect(expectedOf(encodingOf("1080p60", false, 1080), { height: 1080, fps: 59 })).toEqual({ height: 1080, fps: 60 });
    expect(expectedOf(encodingOf("1080p30", false, 360), { height: 360, fps: 30 })).toEqual({ height: 360, fps: 30 });
  });

  it("is 720p at 30 fps for a viewer reached through the relay", () => {
    expect(expectedOf(encodingOf("1080p60", true, 1080), { height: 1080, fps: 60 })).toEqual({ height: 720, fps: 30 });
  });

  it("asks for no frame rate while the screen stands still", () => {
    expect(expectedOf(encodingOf("1080p60", false, 1080), { height: 1080, fps: 3 }).fps).toBe(0);
  });
});

describe("telling a viewer what to expect", () => {
  const told = (...rates: number[]) => {
    const expected = new Expected();
    return rates.map((fps) => expected.read({ height: 1080, fps })?.fps ?? null);
  };

  it("says a lower frame rate at once, before the viewer could take it for a slow connection", () => {
    expect(told(60, 30)).toEqual([60, 30]);
    expect(told(60, 0)).toEqual([60, 0]);
  });

  it("stays quiet while a game's frame rate wanders, since every message goes through the room's service", () => {
    expect(told(60, 50, 60, 50, 40, 50, 60, 50, 40).filter((fps) => fps !== null)).toEqual([60, 40]);
  });

  it("says a higher frame rate once it held for five readings, by its lowest one", () => {
    expect(told(30, 60, 60, 50, 60, 60)).toEqual([30, null, null, null, null, 50]);
  });

  it("says a new height at once", () => {
    const expected = new Expected();
    expected.read({ height: 1080, fps: 60 });
    expect(expected.read({ height: 720, fps: 60 })).toEqual({ height: 720, fps: 60 });
  });
});

describe("the notice that the connection with the owner is slow", () => {
  const EXPECTED: Picture = { height: 1080, fps: 60 };
  const read = (slow: Slow, received: Picture, times: number, start = SETTLE_MS, expected: Picture | null = EXPECTED) =>
    Array.from({ length: times }, (_, index) => slow.read(start + index * 2000, 0, expected, received));

  it("appears after three readings in a row clearly below the picture the owner sends", () => {
    expect(read(new Slow(), { height: 540, fps: 60 }, SQUEEZED_SAMPLES + 1)).toEqual([false, false, true, true]);
    expect(read(new Slow(), { height: 1080, fps: 20 }, SQUEEZED_SAMPLES)).toEqual([false, false, true]);
  });

  it("stays away while the viewer gets what the owner sends, even below the chosen mode, as a small window or a still screen", () => {
    expect(read(new Slow(), { height: 1080, fps: 55 }, 6)).not.toContain(true);
    expect(read(new Slow(), { height: 360, fps: 30 }, 6, SETTLE_MS, { height: 360, fps: 30 })).not.toContain(true);
    expect(read(new Slow(), { height: 1080, fps: 2 }, 6, SETTLE_MS, { height: 1080, fps: 0 })).not.toContain(true);
  });

  it("stays away in the first seconds, while the browser finds its speed, and before the owner says what it sends", () => {
    expect(read(new Slow(), { height: 360, fps: 10 }, SQUEEZED_SAMPLES, 0)).not.toContain(true);
    expect(read(new Slow(), { height: 360, fps: 10 }, 6, SETTLE_MS, null)).not.toContain(true);
  });

  it("leaves only after three readings back near the full picture, and a reading in between keeps it", () => {
    const slow = new Slow();
    read(slow, { height: 540, fps: 60 }, SQUEEZED_SAMPLES);
    expect(read(slow, { height: 960, fps: 60 }, 4)).toEqual([true, true, true, true]);
    expect(read(slow, { height: 1080, fps: 58 }, SQUEEZED_SAMPLES)).toEqual([true, true, false]);
  });

  it("never flickers when one reading in three dips", () => {
    expect(read(new Slow(), { height: 540, fps: 60 }, 2).concat(read(new Slow(), { height: 1080, fps: 60 }, 1))).not.toContain(true);
    const slow = new Slow();
    const told = [...read(slow, { height: 540, fps: 60 }, 2), ...read(slow, EXPECTED, 1), ...read(slow, { height: 540, fps: 60 }, 2), ...read(slow, EXPECTED, 1)];
    expect(told).not.toContain(true);
  });
});

describe("the warning that the quality was lowered", () => {
  it("comes once, after every viewer was held back by the network for three readings in a row", () => {
    const squeeze = new Squeeze();
    const limited = [{ since: SETTLED, limited: true }, { since: SETTLED, limited: true }];
    expect(readings(squeeze, limited, SQUEEZED_SAMPLES + 3)).toEqual([false, false, true, false, false, false]);
  });

  it("stays quiet while only some viewers are held back, since that is their internet", () => {
    const squeeze = new Squeeze();
    expect(readings(squeeze, [{ since: SETTLED, limited: true }, { since: SETTLED, limited: false }], 6)).not.toContain(true);
  });

  it("ignores a connection's first seconds, while the browser is still finding its speed", () => {
    const squeeze = new Squeeze();
    const fresh = [{ since: AT, limited: true }];
    expect(readings(squeeze, fresh, SQUEEZED_SAMPLES)).not.toContain(true);
  });

  it("comes again only after the connection kept up for three readings", () => {
    const squeeze = new Squeeze();
    const limited = [{ since: SETTLED, limited: true }];
    const fine = [{ since: SETTLED, limited: false }];
    const told = [...readings(squeeze, limited, 3), ...readings(squeeze, fine, 2), ...readings(squeeze, limited, 3), ...readings(squeeze, fine, 3), ...readings(squeeze, limited, 3)];
    expect(told.filter(Boolean)).toHaveLength(2);
    expect(told.lastIndexOf(true)).toBe(told.length - 1);
  });
});

describe("the resolution named on the connection chip", () => {
  it("names the standard step a scaled capture lands beside, so a Mac screen sent at 1078 lines reads 1080p", () => {
    expect(ladderHeight(1078)).toBe(1080);
    expect(ladderHeight(1080)).toBe(1080);
    expect(ladderHeight(716)).toBe(720);
    expect(ladderHeight(1436)).toBe(1440);
  });

  it("keeps a height that sits beside no standard step", () => {
    expect(ladderHeight(982)).toBe(982);
    expect(ladderHeight(0)).toBe(0);
  });
});

describe("the video format picked in the test tools", () => {
  const codec = (name: string, sdpFmtpLine?: string) => ({ mimeType: `video/${name}`, clockRate: 90_000, ...(sdpFmtpLine ? { sdpFmtpLine } : {}) });
  const chrome = [codec("VP8"), codec("rtx"), codec("H264", "profile-level-id=42001f"), codec("H264", "profile-level-id=640034"), codec("AV1"), codec("VP9", "profile-id=0"), codec("red"), codec("ulpfec")];

  it("moves every entry of that format to the front and keeps all the others behind it in their order, so a viewer without it still connects", () => {
    expect(inOrder(chrome, "H264")).toEqual([chrome[2], chrome[3], chrome[0], chrome[1], chrome[4], chrome[5], chrome[6], chrome[7]]);
    expect(inOrder(chrome, "VP8")).toEqual(chrome);
    expect(inOrder([codec("VP8"), codec("rtx")], "H264")).toEqual([codec("VP8"), codec("rtx")]);
  });

  it("offers H264, the one in use, and VP8 always, and VP9 and AV1 only where the browser sends them", () => {
    expect(formatsOf(chrome)).toEqual(["H264", "VP8", "VP9", "AV1"]);
    expect(formatsOf([codec("VP8"), codec("VP9")])).toEqual(["H264", "VP8", "VP9"]);
    expect(formatsOf([])).toEqual(["H264", "VP8"]);
  });
});

describe("what gives way when the computer runs short", () => {
  it("is the frame rate, always, unless the test tools say the resolution", () => {
    for (const quality of QUALITIES) expect(degradationOf(quality, "frames", SETTLE_MS * 10)).toBe(DEGRADATION);
  });

  it("is the resolution only at 60 fps and only after the first seconds, so the picture never starts small", () => {
    for (const quality of ["720p60", "1080p60"] as const) {
      expect(degradationOf(quality, "resolution", SETTLE_MS - 1)).toBe(DEGRADATION);
      expect(degradationOf(quality, "resolution", SETTLE_MS)).toBe("maintain-framerate");
    }
    for (const quality of ["1080p30", "1440p30"] as const) expect(degradationOf(quality, "resolution", SETTLE_MS)).toBe(DEGRADATION);
  });
});

describe("the size sent on a slow connection", () => {
  const RATE = MODES["1080p60"].bitrate;
  const slow: Line = { limited: true, free: false, available: 1_500_000, used: 1_400_000 };
  const tight: Line = { limited: false, free: true, available: 3_000_000, used: 2_400_000 };
  const good: Line = { limited: false, free: true, available: 6_000_000, used: 5_000_000 };
  const still: Line = { limited: false, free: true, available: 1_600_000, used: 200_000 };

  function clock(height = 1080, bitrate: number = RATE) {
    const fit = new Fit();
    let now = SETTLE_MS;
    return (line: Line, seconds: number) => {
      const limits: number[] = [];
      for (const end = now + seconds * 1000; now < end; now += 2000) {
        fit.read(now, 0, height, bitrate, line);
        limits.push(fit.limit);
      }
      return limits;
    };
  }

  it("falls from 1080p to 720p after three slow readings in a row, and no further, since from there the frame rate gives way", () => {
    const run = clock();
    expect(run(slow, 6)).toEqual([Infinity, Infinity, 720]);
    expect(new Set(run(slow, 120))).toEqual(new Set([720]));
  });

  it("falls one step at a time from 1440p, by 1080p", () => {
    const run = clock(1440, MODES["1440p30"].bitrate);
    expect(run(slow, 12)).toEqual([Infinity, Infinity, 1080, 1080, 1080, 720]);
  });

  it("never falls at 720p, nor on a window hardly bigger than it", () => {
    expect(new Set(clock(720)(slow, 60))).toEqual(new Set([Infinity]));
    expect(new Set(clock(800)(slow, 60))).toEqual(new Set([Infinity]));
  });

  it("does not fall in the first seconds of a connection, nor when the slow readings come apart", () => {
    const fit = new Fit();
    for (let now = 0; now < SETTLE_MS; now += 2000) fit.read(now, 0, 1080, RATE, slow);
    expect(fit.limit).toBe(Infinity);
    const run = clock();
    for (let turn = 0; turn < 5; turn += 1) expect([...run(slow, 4), ...run(good, 2)]).not.toContain(720);
  });

  it("comes back to the full size once the connection had room for it for ten seconds", () => {
    const run = clock();
    run(slow, 6);
    expect(run(good, 12)).toEqual([720, 720, 720, 720, 720, Infinity]);
  });

  it("stays at 720p while the picture is smooth but the connection has no room for 1080p", () => {
    const run = clock();
    run(slow, 6);
    expect(new Set(run(tight, 600))).toEqual(new Set([720]));
  });

  it("comes back on a still screen, which costs little and is where the text has to be sharp", () => {
    const run = clock();
    run(slow, 6);
    expect(run(still, 12).at(-1)).toBe(Infinity);
  });

  it("does not come back while the computer is the one falling behind", () => {
    const run = clock();
    run(slow, 6);
    expect(new Set(run({ ...good, free: false }, 60))).toEqual(new Set([720]));
  });

  it("waits longer each time a return does not hold, so the picture does not keep changing size, and forgets it after a steady minute", () => {
    const run = clock();
    const back = () => run(good, 400).indexOf(Infinity) * 2;
    const fall = () => run(slow, 6);
    fall();
    const waits = [run(good, 12).indexOf(Infinity) * 2];
    for (let turn = 0; turn < 5; turn += 1) {
      fall();
      let waited = 0;
      while (run(good, 2)[0] !== Infinity) waited += 2;
      waits.push(waited);
    }
    expect(waits).toEqual([10, 20, 40, 80, 160, 160]);
    run(good, 60);
    fall();
    expect(back()).toBe(10);
  });

  it("is what the connection is told to send, and leaves the relay's own 720p alone", () => {
    expect(encodingOf("1080p60", false, 1080, 720)).toEqual({ maxBitrate: RATE, maxFramerate: 60, scaleResolutionDownBy: 1.5 });
    expect(encodingOf("720p60", false, 720, 720).scaleResolutionDownBy).toBe(1);
    expect(encodingOf("1440p30", false, 1440, 1080).scaleResolutionDownBy).toBeCloseTo(4 / 3);
    expect(encodingOf("1440p30", true, 1440, 1080).scaleResolutionDownBy).toBe(2);
  });
});

describe("a connection short of what the picture needs", () => {
  it("is one with less than 55 percent of the bits, so a mode that is itself the limit is not taken for a slow connection", () => {
    expect(isShort(4_200_000, 8_000_000)).toBe(true);
    expect(isShort(5_000_000, 8_000_000)).toBe(false);
    expect(isShort(13_000_000, 8_000_000)).toBe(false);
  });

  it("is whatever the browser says when it gives no estimate", () => {
    expect(isShort(null, 8_000_000)).toBe(true);
  });
});

describe("the slow connection of the test tools", () => {
  it.each(QUALITIES)("leaves %s far less than it needs, and its size and frame rate to the rule and to the browser", (quality) => {
    const encoding = encodingOf(quality, false, 1080);
    const { maxBitrate, ...rest } = slowed(encoding);
    expect(maxBitrate).toBeLessThan(encoding.maxBitrate / 8);
    expect(rest).toEqual({ maxFramerate: encoding.maxFramerate, scaleResolutionDownBy: encoding.scaleResolutionDownBy });
  });
});

describe("what is really going out", () => {
  const sent = (values: Partial<Sent> = {}): Sent => ({ codec: "H264", width: 1920, height: 1080, fps: 60, people: 1, hardware: true, encoder: "MediaFoundation", ...values });

  it("counts together the viewers who get the same format from the same encoder, by the worst picture among them", () => {
    expect(together([sent(), sent({ fps: 54 }), sent({ codec: "VP8", hardware: false, encoder: "libvpx", fps: 12 }), sent({ width: 1280, height: 720 })])).toEqual([
      sent({ width: 1280, height: 720, fps: 54, people: 3 }),
      sent({ codec: "VP8", hardware: false, encoder: "libvpx", fps: 12 }),
    ]);
    expect(together([])).toEqual([]);
  });
});
