import { base64url, fromBase64url } from "./token";

export interface StoredPassword {
  salt: string;
  hash: string;
}

const ITERATIONS = 100_000;
const encoder = new TextEncoder();

async function derive(password: string, salt: Uint8Array): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", encoder.encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: ITERATIONS }, key, 256);
  return new Uint8Array(bits);
}

export async function hashPassword(password: string): Promise<StoredPassword> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  return { salt: base64url(salt), hash: base64url(await derive(password, salt)) };
}

export async function checkPassword(password: string, stored: StoredPassword): Promise<boolean> {
  const given = await derive(password, fromBase64url(stored.salt));
  const expected = fromBase64url(stored.hash);
  if (given.length !== expected.length) return false;

  let difference = 0;
  for (let index = 0; index < given.length; index++) difference |= (given[index] ?? 0) ^ (expected[index] ?? 0);
  return difference === 0;
}
