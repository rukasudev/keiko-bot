import { hmacKey } from "./token";

export const CLOCK_SKEW_SECONDS = 300;
export const RETRY_SECONDS = [30, 120, 600];
const ANSWER_WITHIN = 10_000;

export type Delivery = "done" | "drop" | "retry";

const encoder = new TextEncoder();

function hex(bytes: ArrayBuffer): string {
  return [...new Uint8Array(bytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function fromHex(text: string): Uint8Array<ArrayBuffer> | null {
  if (!/^[0-9a-f]{64}$/.test(text)) return null;
  const bytes = new Uint8Array(32);
  for (let index = 0; index < 32; index++) bytes[index] = parseInt(text.slice(index * 2, index * 2 + 2), 16);
  return bytes;
}

export async function sign(secret: string, timestamp: string, body: string): Promise<string> {
  const signature = await crypto.subtle.sign("HMAC", await hmacKey(secret), encoder.encode(`${timestamp}.${body}`));
  return `sha256=${hex(signature)}`;
}

export async function checkSignature(
  secret: string,
  timestamp: string | null,
  body: string,
  header: string | null,
  nowSeconds: number,
): Promise<boolean> {
  if (!timestamp || !header || !/^\d{1,12}$/.test(timestamp)) return false;
  if (Math.abs(nowSeconds - Number(timestamp)) > CLOCK_SKEW_SECONDS) return false;
  if (!header.startsWith("sha256=")) return false;

  const expected = fromHex(header.slice("sha256=".length));
  if (!expected) return false;

  return crypto.subtle.verify("HMAC", await hmacKey(secret), expected, encoder.encode(`${timestamp}.${body}`));
}

export async function deliver(url: string, secret: string, body: string, nowSeconds: number): Promise<Delivery> {
  const timestamp = String(nowSeconds);
  let response: Response;
  try {
    response = await fetch(`${url.replace(/\/$/, "")}/rooms`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Keiko-Rooms-Timestamp": timestamp,
        "Keiko-Rooms-Signature": await sign(secret, timestamp, body),
      },
      body,
      signal: AbortSignal.timeout(ANSWER_WITHIN),
    });
  } catch {
    return "retry";
  }
  await response.body?.cancel();
  if (response.ok) return "done";
  if (response.status === 429 || response.status >= 500) return "retry";

  return "drop";
}
