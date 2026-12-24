import { describe, expect, it } from "vitest";
import { abilities, loginOf, ownerLink } from "../src/page/browser";
import { seal } from "../src/token";
import vectors from "./vectors/token.json";

const DESKTOP = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const PHONE = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1";

describe("whether the page can share the screen", () => {
  it("shares from a computer's browser on the secure address", () => {
    expect(abilities({ agent: DESKTOP, secure: true, capture: true, narrow: false })).toMatchObject({ canShare: true, blocked: null });
  });

  it("asks for the secure address when a computer opened the room by a plain http one, where the browser hides screen sharing", () => {
    expect(abilities({ agent: DESKTOP, secure: false, capture: false, narrow: false })).toMatchObject({ canShare: false, blocked: "insecure" });
  });

  it("keeps the phone message on a phone, on either address", () => {
    for (const agent of [PHONE, IPHONE]) {
      expect(abilities({ agent, secure: true, capture: true, narrow: true })).toMatchObject({ canShare: false, blocked: "unsupported" });
      expect(abilities({ agent, secure: false, capture: false, narrow: true })).toMatchObject({ canShare: false, blocked: "unsupported" });
    }
  });

  it("says the browser does not share when a computer on the secure address has no screen sharing", () => {
    expect(abilities({ agent: DESKTOP, secure: true, capture: false, narrow: false })).toMatchObject({ canShare: false, blocked: "unsupported" });
  });
});

describe("the owner's link the browser remembers", () => {
  const [owner, guest] = vectors.tokens.map((vector) => vector.token) as [string, string];
  const { room, exp } = vectors.tokens[0]!.claims;

  it("is kept for its own room until it expires", () => {
    expect(ownerLink(owner, room, exp - 1)).toBe(owner);
    expect(ownerLink(owner, room, exp)).toBeNull();
    expect(ownerLink(owner, "zzzzzzzzzzzz", exp - 1)).toBeNull();
  });

  it("is never a guest's link, nor something that is no link", () => {
    expect(ownerLink(guest, room, exp - 1)).toBeNull();
    expect(ownerLink("nonsense", room, exp - 1)).toBeNull();
    expect(ownerLink(null, room, exp - 1)).toBeNull();
  });
});

describe("the Discord sign-in the page holds", () => {
  const [vector] = vectors.logins;
  const { room, exp } = vector!.claims;

  it("enters as the room's owner only when the service marked it so", async () => {
    expect(loginOf(vector!.token, room, exp - 1)).toMatchObject({ name: "Bia", owner: false });
    const marked = await seal(vectors.secret, "discord", { ...vector!.claims, owner: true });
    expect(loginOf(marked, room, exp - 1)).toMatchObject({ name: "Bia", owner: true });
    expect(loginOf(await seal(vectors.secret, "discord", { ...vector!.claims, owner: "yes" }), room, exp - 1)).toMatchObject({ owner: false });
  });
});
