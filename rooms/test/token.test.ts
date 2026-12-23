import { describe, expect, it } from "vitest";
import vectors from "./vectors/token.json";
import { base64url, checkToken, type Claims } from "../src/token";
import { mintToken } from "./helpers";

const AT = 1766000100;
const ROOM = "k7fq2m6xwd3p";

describe("the personal token", () => {
  it.each(vectors.tokens)("is minted byte for byte as the shared vector for $claims.role", async (vector) => {
    expect(await mintToken(vectors.secret, vector.claims as Claims)).toBe(vector.token);
  });

  it.each(vectors.tokens)("is accepted with its claims for $claims.role", async (vector) => {
    const checked = await checkToken(vectors.secret, vector.token, ROOM, AT);
    expect(checked).toEqual({ ok: true, claims: vector.claims });
  });

  it("is refused when one byte of the body changes", async () => {
    const token = vectors.tokens[0]!.token;
    const flipped = (token[5] === "A" ? "B" : "A") + "";
    const changed = token.slice(0, 5) + flipped + token.slice(6);
    expect((await checkToken(vectors.secret, changed, ROOM, AT)).ok).toBe(false);
  });

  it("is refused under another secret", async () => {
    expect(await checkToken("another-secret", vectors.tokens[0]!.token, ROOM, AT)).toEqual({ ok: false, reason: "signature" });
  });

  it("is refused once expired", async () => {
    const vector = vectors.tokens[1]!;
    expect(await checkToken(vectors.secret, vector.token, ROOM, vector.claims.exp)).toEqual({ ok: false, reason: "expired" });
  });

  it("is refused for another room", async () => {
    expect(await checkToken(vectors.secret, vectors.tokens[0]!.token, "zzzzzzzzzzzz", AT)).toEqual({ ok: false, reason: "room" });
  });

  it("is refused with an unknown role", async () => {
    const claims = { ...vectors.tokens[0]!.claims, role: "admin" } as unknown as Claims;
    expect(await checkToken(vectors.secret, await mintToken(vectors.secret, claims), ROOM, AT)).toEqual({ ok: false, reason: "role" });
  });

  it("is refused with another version", async () => {
    const claims = { ...vectors.tokens[0]!.claims, v: 2 } as unknown as Claims;
    expect(await checkToken(vectors.secret, await mintToken(vectors.secret, claims), ROOM, AT)).toEqual({ ok: false, reason: "version" });
  });

  it("is refused when it is not two parts", async () => {
    expect((await checkToken(vectors.secret, "nodot", ROOM, AT)).ok).toBe(false);
    expect((await checkToken(vectors.secret, `${base64url(new Uint8Array([1]))}.`, ROOM, AT)).ok).toBe(false);
  });
});
