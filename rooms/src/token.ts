import type { Role } from "./protocol";

export interface Claims {
  v: 1;
  room: string;
  role: Role;
  sub: string;
  name: string;
  av?: string;
  iat: number;
  exp: number;
}

export type TokenCheck = { ok: true; claims: Claims } | { ok: false; reason: string };

export type Sealed<T> = { ok: true; payload: T } | { ok: false; reason: "shape" | "signature" };

const encoder = new TextEncoder();
const decoder = new TextDecoder();

export function base64url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function fromBase64url(text: string): Uint8Array<ArrayBuffer> {
  const padded = text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

export async function hmacKey(secret: string): Promise<CryptoKey> {
  return crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, [
    "sign",
    "verify",
  ]);
}

export async function seal(secret: string, purpose: string, payload: object): Promise<string> {
  const body = base64url(encoder.encode(JSON.stringify(payload)));
  const signature = await crypto.subtle.sign("HMAC", await hmacKey(secret), encoder.encode(`${purpose}.v1.${body}`));
  return `${body}.${base64url(new Uint8Array(signature))}`;
}

export async function unseal<T>(secret: string, purpose: string, token: string): Promise<Sealed<T>> {
  const parts = token.split(".");
  if (parts.length !== 2 || !parts[0] || !parts[1]) return { ok: false, reason: "shape" };

  const [body, signature] = parts as [string, string];
  let signatureBytes: Uint8Array<ArrayBuffer>;
  try {
    signatureBytes = fromBase64url(signature);
  } catch {
    return { ok: false, reason: "shape" };
  }
  const valid = await crypto.subtle.verify("HMAC", await hmacKey(secret), signatureBytes, encoder.encode(`${purpose}.v1.${body}`));
  if (!valid) return { ok: false, reason: "signature" };

  try {
    return { ok: true, payload: JSON.parse(decoder.decode(fromBase64url(body))) as T };
  } catch {
    return { ok: false, reason: "shape" };
  }
}

export async function checkToken(secret: string, token: string, room: string, nowSeconds: number): Promise<TokenCheck> {
  const opened = await unseal<Claims>(secret, "room", token);
  if (!opened.ok) return opened;

  const claims = opened.payload;
  if (!claims || typeof claims !== "object") return { ok: false, reason: "shape" };
  if (claims.v !== 1) return { ok: false, reason: "version" };
  if (claims.role !== "owner" && claims.role !== "guest") return { ok: false, reason: "role" };
  if (typeof claims.exp !== "number" || nowSeconds >= claims.exp) return { ok: false, reason: "expired" };
  if (claims.room !== room) return { ok: false, reason: "room" };
  if (typeof claims.sub !== "string" || typeof claims.name !== "string") return { ok: false, reason: "shape" };

  return { ok: true, claims };
}
