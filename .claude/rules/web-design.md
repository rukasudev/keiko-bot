---
paths:
  - "docs/**/*.html"
  - "scripts/keiko/templates/**"
  - "scripts/keiko/designdoc/**"
  - "scripts/keiko/yamldoc/**"
---

# Web pages: clean, useful, no machine-made look

For every web page of this repository: the design site (`docs/design-system.html`,
built from `scripts/keiko/templates/designdoc/`), the docs index and the YAML reference
(`scripts/keiko/templates/yamldoc/`), and any page, prototype or tool page made for the
project. It comes from the design system prototypes the maintainer approved as free of
the machine-made look, uncluttered, following good UI and UX practice and showing
smart information. It draws on three public checklists: unslop (visual), zero-slop (UX
and realism) and stop-slop (text). Keiko's design catalog comes before these rules for
what a Discord screen looks like; what the maintainer asks comes before everything.
Discord screens themselves follow CLAUDE.md, "Building a screen from the design
system".

## How to work

1. Real data. A page shows the system's real data (or a real sample of it), never
   lorem ipsum or invented rows. A made-up example is worse than an empty state.
2. Explore before settling. When no direction exists yet, show 3 to 6 working concepts
   (real navigation and editing), each with its own identity, side by side on one
   comparison page with the idea in one line, how it navigates, how it edits and where
   it is weak.
3. Look before delivering. Take screenshots at 1440 and 390 px, light and dark, in both
   languages when there are two, read each one and fix what is wrong. Run the checklist
   below. Pass a reviewer that hunts small mistakes.
4. The user manages, the user does not read documentation. What is technical (ids,
   keys, payloads, file paths, test names, credits) sits in a separate section ("Para
   agentes"), never in the user's view.

## Hierarchy and layout

- One dominant element per screen (the content); the rest is a quiet frame.
- One accent colour, used once or twice per screen (the selected item, the main
  action).
- Neutrals with 3 text roles (primary, secondary, muted); the muted one stays near
  4.5:1 contrast.
- Separate with space and a thin line (primary text at 8%), not with boxes. Never a
  card inside a card.
- No gradient, glow, pulse, parallax, `transition: all` or coloured shadow. Motion only
  on a change of state: 120-180 ms on hover, 160-220 ms in menus, one easing curve,
  `prefers-reduced-motion` respected.

## Type, space and shape

- At most 4 text sizes in the frame; weights 400 and 500 only; 20 px line height for
  14 px text.
- Sentence case everywhere; no letter-spaced capitals for a label.
- A 4 px grid (4 8 12 16 20 24 32 40 48 64). Navigation rows of 32-36 px. Page padding
  24-32. Sidebar 240-280. Header 56-64. Siblings share one height and one gap.
- Radius by size: tag 4-6, row, field and button 8-10, panel 14-20; nested = outer
  minus the padding. Touch target 36, 44 on a phone.
- Numbers with tabular figures and one format. A code font only for code or ids.
- One icon set (lucide), 16 or 18 px, 1.5 stroke, muted colour. Never an emoji as
  decoration.

## Take out

- Every label that repeats what is already visible or that the user cannot use.
- Footnotes, licences and tool credits on the screen (they go to the technical
  section).
- A badge, pill or chip that only repeats a state.
- A sidebar with two lines per item, ids under the name, or more than two levels.

## Interaction

- Editing is visible where the thing is: a pencil beside each editable text, always in
  view (hover only does not count); double-click and right-click are shortcuts, never
  the only way.
- An open editor has one Save and one Cancel; Save is disabled, with the reason, until
  something changes; confirmation in place ("Saved", 2 s); after an error the input
  stays, with the cause and a retry.
- Pending changes in one place ("Changes (N)"), each in words, with Undo.
- The selected item: one accent marker and one surface step. A visible focus ring on
  every control. A state is never shown by colour alone. One main action per screen. A
  destructive action is secondary, names its object and asks once, saying what is lost.
- The keyboard does everything (Esc closes, Enter saves, discreet shortcuts, listed).

## States

- Empty: one sentence saying what is missing and a button with a verb to fix it.
- A search with no result says what was searched and offers "Clear search".
- Loading and failure exist for loading and for saving. A source that failed shows as
  failing, never as zero.

## Text (Portuguese and English)

- Labels: a noun of 1 to 3 words, no full stop. Buttons: a verb, or a verb and an
  object ("Save", "Edit text"); never "OK", "Submit", "Continue", "Learn more".
- Hints: one sentence of fewer than 12 words, active voice, saying what happens.
- Warnings: what is lost and the way back, in at most two sentences, never blaming the
  user.
- Forbidden in Portuguese: simplesmente, apenas (as filler), realmente, fácil,
  poderoso, "Aqui está", "Note que", "Por favor", "Dica:"; in English: simply, just,
  really, actually, seamless, unlock, powerful, easily.
- No exclamation mark, no emoji in the interface, no em dash, no "it is not X, it is
  Y", no rhetorical question.
- A placeholder is the example, not an instruction ("Search", not "Search anything...").
- The same word for the same thing on every screen and in both languages;
  dictionaries with the same keys.

## Language

- With two languages: a selector at the right of the header with flag and name
  (🇧🇷 Português / 🇺🇸 English) that switches the whole site, read before the first paint
  and remembered (localStorage inside try/catch). Side by side only when asked.

## Checklist before delivering

- [ ] Real data; not one invented row.
- [ ] Screenshots at 1440 and 390, light and dark (and both languages), read; nothing
      cut, no horizontal scroll.
- [ ] Sidebar with one line per item, no ids, at most two levels.
- [ ] Nothing technical outside the technical section (grep the page's text).
- [ ] No letter-spaced capitals, gradient, glow, coloured shadow, `transition: all`.
- [ ] At most 4 text sizes, weights 400 and 500, spaces in multiples of 4.
- [ ] One accent colour; muted text and text on the accent at 4.5:1 or more.
- [ ] A pencil on every editable text; each editor with Save and Cancel; "Saved"; input
      kept on error.
- [ ] One main action per screen; every button starts with a verb.
- [ ] No forbidden word, `!`, em dash or emoji in the strings; dictionaries with the
      same keys.
- [ ] Empty, no search result, loading and failure: each with its own screen.
- [ ] A visible focus ring; Esc closes; the keyboard does every edit.
- [ ] (judgement) Someone opening it for the first time finds how to change a title in
      under 10 seconds.
