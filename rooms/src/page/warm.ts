import type { Quality } from "../protocol";
import { MODES } from "./quality";

const LEVELS = { upTo1080: "avc1.64002A", above: "avc1.640033" };

export async function warmEncoder(quality: Quality): Promise<void> {
  if (!("VideoEncoder" in window)) return;

  const { height, fps, bitrate } = MODES[quality];
  const width = Math.round((height * 16) / 9 / 2) * 2;
  const config: VideoEncoderConfig = {
    codec: height > 1080 ? LEVELS.above : LEVELS.upTo1080,
    width,
    height,
    framerate: fps,
    bitrate,
    latencyMode: "realtime",
    hardwareAcceleration: "prefer-hardware",
  };
  try {
    if (!(await VideoEncoder.isConfigSupported(config)).supported) return;

    const encoder = new VideoEncoder({ output: () => {}, error: () => {} });
    encoder.configure(config);
    const canvas = new OffscreenCanvas(width, height);
    canvas.getContext("2d")!.fillRect(0, 0, width, height);
    const frame = new VideoFrame(canvas, { timestamp: 0 });
    encoder.encode(frame, { keyFrame: true });
    frame.close();
    await encoder.flush();
    encoder.close();
  } catch {}
}
