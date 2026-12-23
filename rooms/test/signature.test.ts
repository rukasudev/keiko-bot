import { describe, expect, it } from "vitest";
import vectors from "./vectors/signature.json";
import { checkSignature, sign } from "../src/report";

describe("the signature of requests and reports", () => {
  it.each(vectors.signed)("signs $timestamp as the shared vector", async (vector) => {
    expect(await sign(vectors.secret, vector.timestamp, vector.body)).toBe(vector.signature);
  });

  it.each(vectors.signed)("accepts the vector of $timestamp", async (vector) => {
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature, Number(vector.timestamp))).toBe(true);
  });

  const vector = vectors.signed[0]!;
  const at = Number(vector.timestamp);

  it("refuses a body with one byte changed", async () => {
    const body = vector.body.replace("pipoca", "pipocA");
    expect(await checkSignature(vectors.secret, vector.timestamp, body, vector.signature, at)).toBe(false);
  });

  it("refuses another secret", async () => {
    expect(await checkSignature("another-secret", vector.timestamp, vector.body, vector.signature, at)).toBe(false);
  });

  it("accepts a clock 300 s away and refuses one 301 s away, both ways", async () => {
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature, at + 300)).toBe(true);
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature, at - 300)).toBe(true);
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature, at + 301)).toBe(false);
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature, at - 301)).toBe(false);
  });

  it("refuses a missing or malformed header", async () => {
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, null, at)).toBe(false);
    expect(await checkSignature(vectors.secret, null, vector.body, vector.signature, at)).toBe(false);
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, vector.signature.slice(7), at)).toBe(false);
    expect(await checkSignature(vectors.secret, vector.timestamp, vector.body, "sha256=xyz", at)).toBe(false);
  });
});
