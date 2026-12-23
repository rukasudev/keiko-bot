import { describe, expect, it } from "vitest";
import { DICTIONARIES, LANGS } from "../src/page/strings";

const BANNED: Record<string, RegExp> = {
  "pt-br": /\b(simplesmente|apenas|realmente|fácil|poderoso|aqui está|note que|por favor|dica:)/i,
  "en-us": /\b(simply|just|really|actually|seamless|unlock|powerful|easily)\b/i,
};
const EMOJI = /\p{Extended_Pictographic}/u;
const EXCLAIMED_BY_THE_MAINTAINER = new Set(["join.lead", "over.owner.text", "over.owner.next", "bad.title", "notice.shared", "notice.soundDropped", "notice.tabSound"]);
const PLACEHOLDERS = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
const entries = Object.entries(DICTIONARIES) as Array<[keyof typeof DICTIONARIES, Record<string, string>]>;

describe("the page's strings", () => {
  it("have the same keys and the same placeholders in both languages", () => {
    const [portuguese, english] = [DICTIONARIES["pt-br"], DICTIONARIES["en-us"]];
    expect(Object.keys(english).sort()).toEqual(Object.keys(portuguese).sort());
    for (const key of Object.keys(portuguese)) {
      expect(PLACEHOLDERS(english[key as keyof typeof english]), key).toEqual(PLACEHOLDERS(portuguese[key as keyof typeof portuguese]));
    }
  });

  it.each(entries)("in %s carry no dash, middle dot or emoji besides the Premium mark, and no exclamation the maintainer did not write", (_lang, dictionary) => {
    for (const [key, text] of Object.entries(dictionary)) {
      expect(text, key).not.toMatch(EXCLAIMED_BY_THE_MAINTAINER.has(key) ? /[—–·]/ : /[!—–·]/);
      expect(text.replace(/✨/g, ""), key).not.toMatch(EMOJI);
    }
  });

  it.each(entries)("in %s use none of the banned words or vague buttons", (lang, dictionary) => {
    for (const [key, text] of Object.entries(dictionary)) {
      expect(text, key).not.toMatch(BANNED[lang]!);
      expect(["OK", "Enviar", "Continuar", "Saiba mais", "Send", "Continue", "Learn more"], key).not.toContain(text);
    }
  });

  it("offers each language with its flag and name", () => {
    expect(LANGS.map((lang) => `${lang.flag} ${lang.name}`)).toEqual(["🇧🇷 Português", "🇺🇸 English"]);
  });
});
