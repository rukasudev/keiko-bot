# CLAUDE.md

Keiko Bot is a Discord bot written in Python (discord.py) providing server moderation,
stream notifications (Twitch/YouTube), birthday reminders, and integrations. This file
is the one router: it says what to read for each kind of change, the gate, the rules
that are easy to miss and how a screen is built. Read only the files your change needs.

Core architectural principle:

> **Python implements reusable capabilities. YAML combines those capabilities to create
> commands, forms, and interaction flows.**

## Commands

```bash
make setup        # create venv and install dependencies
make run          # start bot with Docker services (Redis, MongoDB), after make migrate
make migrate      # apply the pending database migrations (docs/migrations.md)
make docker-up    # start only Redis and MongoDB containers
make test         # python -m pytest tests/ -x -q: the whole suite
make test-fast    # forms, scenarios, goldens, harness and contracts, no `slow` test
make test-guard   # what the suite still guards, against a baseline: must say SAFE
make lint         # ruff and mypy --strict over the typed layers (the Makefile lists them),
                  # then format, imports, annotations and complexity over app, scripts, tests
make fix          # apply the layout rules that need no judgement (code-style 13, 20, 30, 32-34)
make logs ARGS="errors --since 24h"        # the log reader in scripts/keiko/logs: errors|trace|server|find|sync
make data ARGS="most-changes --since 30d"  # the analysis questions in scripts/keiko/data, dev by default
make repair-birthdays                      # dry run of scripts/keiko/birthdays/repair.py; ARGS="--apply" writes
make soak         # the memory soak, through scripts/keiko/soak.py
make command name=x [form=yes]   # scaffold a command folder (docs/commands.md)
make docs         # regenerate every generated doc (below, "What to read")
make rooms        # the screen-share rooms service of /tela, locally (rooms/, Node)
make rooms-test   # the rooms service's type check, unit tests and end-to-end test
make clean        # clean cache and venv
```

## What to read, by kind of change

| Change | Read |
|---|---|
| Any change | this file and `.claude/rules/code-style.md` |
| A commit, a push, a PR, a review round, a print, a database write | `.claude/rules/workflow.md` |
| A plan | `.claude/rules/implementation-planning.md` |
| A bug | `.claude/rules/bug-fix-protocol.md` |
| A new or changed test | `.claude/rules/testing.md` (where it goes, how it drives Keiko, what it asserts), then `docs/form-scenario-testing.md` for the harness's actions and flows |
| Which tests to run for shared code | `docs/testing-strategy.md`, "Shared-component impact map" |
| A new command, or a change to one command's folder | `docs/commands.md`, and "Building a screen from the design system" below for its setup and panel |
| A form, a card, a panel, the engine | `docs/form-configuration.md`, then the model of the step or section in `docs/yaml-reference/form-yml.md` |
| A setup or panel screen, a dialog, a question, a posted notice | "Building a screen from the design system" below, `docs/design-system.md` and the file of each component it uses, `docs/design-system/components/<id>.md` |
| Text a user sees | `.claude/skills/keiko-writing-style/SKILL.md`, then `docs/commands.md`, "The copy schema and the primitives that read it" (the block of the primitive that draws it) and "The token syntax" |
| Any YAML key | the text reference of its type, `docs/yaml-reference/<type>.md` (`form-yml.md`, `copy-yml.md`, `design-styles-yml.md`...); `docs/yaml-reference.html` is the same reference for a browser |
| A metric, an event or a log line | `docs/analytics.md` |
| A question about how servers use Keiko | `.claude/skills/keiko-data/SKILL.md` |
| Data a command stores, a collection or an index | `docs/data-model.md`, then `docs/migrations.md` |
| A release, the deploy, alerts, the backup, operating the bot | `docs/releasing.md` |
| An error to investigate, a pasted log card or a print of one | `.claude/skills/keiko-investigate/SKILL.md` |
| A user-visible behaviour change | `docs/ux-changes.md`: the header and the last rows only, to copy the row shape and take the next id |
| A web page (the design site, the docs index, the YAML reference page) | `.claude/rules/web-design.md` |
| An architecture or conventions review | `.claude/skills/keiko-architecture-review/SKILL.md` |
| A new doc in `docs/`, or a doc's title or first paragraph | `docs/index.html`, the index of every doc: a new doc goes in a group of `GROUPS` (`scripts/keiko/yamldoc/index.py`), then `make docs` (`tests/test_docs_index.py` fails on a stale index) |

`make docs` writes `docs/index.html`, `docs/yaml-reference.html` and its text twins
`docs/yaml-reference/<type>.md`, `docs/design-system.html` with its data, and
`docs/design-system.md` with `docs/design-system/components/<id>.md`; never edit
them by hand. A doc that no rule, skill or row above names does not belong in the
repository (`tests/test_docs_index.py` fails on one).

## Repo map

- `app/commands/<command>/` — one command, one folder: `__init__.py` declares it
  (`COMMAND = Command(...)`), `cog.py` its slash commands (thin; a feature has none,
  /configurar opens it), `service.py` its rule and, at its end, `FEATURE`,
  its `FeatureModule`, `copy.yml` its copy and `form.yml` its form, both found beside
  the package; `app/commands/__init__.py` lists them in `COMMANDS`, in load and
  dispatch order (`docs/commands.md`). /configurar and the greeting are
  `app/commands/setup/`.
- `app/core/` — shared, never names a command: the registry (`commands.py`, the only
  way a shared layer reaches a command), groups, dispatch, events, jobs, the `when`
  grammar (`conditions.py`), facts, tokens, the copy loader (`i18n.py`), the design
  catalog reader (`design.py`), cache, analytics, trace, utils, the statistics
  (`feature_health.py`).
- `app/forms/` — the form engine: `form/` (schema, session, `decide`, manager,
  actions, responses), `features/` (the `FeatureModule` contract), `discord/` (the only
  place in `app/forms/` that imports `discord`), `vocabulary.yml` (the engine's
  defaults and shared texts) (`docs/form-configuration.md`).
- `app/design/` — the design catalog every look comes from (below, "Building a screen
  from the design system").
- `app/ui/` — generic Discord UI outside the forms: records browser, pagination, report
  browser, buttons, embeds, the card frame, message actions.
- `app/integrations/` — one client per outside service, and the Flask app
  (`http.py`); webhooks reach a command only through the registry.
- `app/data/<database>/<collection>.py` — one async repository per MongoDB collection,
  awaited through `data()` (`docs/data-model.md`).
- `app/migrations/` — the versioned database: `schema/` and `data/` files, the runner
  and its CLI (`docs/migrations.md`).
- `app/languages/*.yml` — the shared copy only; a command's own copy is its `copy.yml`.
- `app/analytics/catalog.yml` — every analytics event name (`docs/analytics.md`).
- `rooms/` — the screen-share rooms service of `/tela`, a Cloudflare Worker in
  TypeScript with its own tests and deploy; the bot reaches it only through
  `app/integrations/rooms/`, both sides pinned by `rooms/test/vectors/`
  (`docs/releasing.md`, "Screen-share rooms").
- `scripts/keiko/` — developer tooling (`python -m scripts.keiko ...`, `make logs`,
  `make command`, `make docs`); a new internal tool is born here, never in `app/`;
  never imported by `app/`, left out of the image.
- `tests/` — the suite; `conftest.py` loads real i18n and mocks Mongo, Redis and
  Discord; `tests/forms/` is the engine's contract suite; `tests/test_structure.py`,
  `tests/test_commands.py` and `tests/core/test_i18n.py` guard the tree.

## Rules that are easy to miss

- Investigate first. Trace the real execution path of the command you are touching and
  search for existing capabilities (actions, components, validators, transforms,
  formatters, services, localization keys) before proposing anything new. Never claim
  something doesn't exist without searching for it.
- Decision order, mandatory: YAML-only change, then reuse an existing Python
  capability, then a new generic, reusable primitive, then an architecture exception,
  which must be explicitly declared and justified, never introduced silently
  (`.claude/rules/implementation-planning.md`, "Decision order").
- Every implementation plan must follow `.claude/rules/implementation-planning.md`,
  including its "Implementation decision" opening block and all its required sections,
  "Regression and blast-radius analysis" included for changes to shared code.
- Do not reinvent or duplicate existing behavior: no `if command_name == ...` branches,
  no copied-and-renamed handlers, no parallel state management, no near-duplicate
  components.
- No shared layer names a command (`app/core`, `app/forms`, `app/ui`,
  `app/integrations`, `app/data`): it takes the command's key as a parameter, and the
  command's rule lives in its folder. A command never imports another command, and a
  shared layer never imports `app.commands`: it asks the registry (code-style rules 22
  to 24, `tests/test_structure.py`). `app/forms/` never names a command or a screen
  (`tests/forms/test_boundary.py`).
- A reported bug gets a failing automated test BEFORE the fix, the test asserts what a
  user sees, and it stays in the suite permanently with its entry in
  `scripts/keiko/testguard/ledger.yml` (`.claude/rules/bug-fix-protocol.md`). A test
  that moves, merges or is renamed keeps its "Broke as" docstring and takes its ledger
  entry along; an entry is never deleted.
- A change to shared code (`app/core`, `app/forms`, `app/ui`, the loaders, the i18n
  helpers) is not done until the consumer contracts pass: `pytest -m "shared_contract"`
  plus the impact map of `docs/testing-strategy.md`.
- Every string exists in `en-us` and `pt-br`, in Keiko's voice; Keiko is "ele" in
  Portuguese. Never hardcode user-facing text in Python; reuse the generic button
  labels and the `commands.responses.*` state messages before creating new keys
  (`.claude/skills/keiko-writing-style/SKILL.md`).
- A value a text does not hold is a token of one syntax, in every YAML file (`$count`,
  `${prefix}ping`, `${answer.<key>}`, `${plural.<key>|<one>|<many>}`,
  `${context.<name>}`, `${ref.<name>}`, `$$`; `{name}` only for an admin's template),
  read by `app/core/tokens.py` alone (`docs/commands.md`, "The token syntax";
  code-style rule 29).
- A text that changes with the state is written in the YAML as `overrides` on declared
  facts, never picked in code; the code passes facts, never a variant name, and a slash
  command or group a text names is a context entry, never typed in (`docs/commands.md`,
  "Overrides and facts"; code-style rule 28).
- Every YAML type is its own schema in `YAML_TYPES` (`app/core/commands.py`): read its
  text reference before writing a key, and run `make docs` after changing a schema or a
  YAML file (`docs/commands.md`, "The YAML reference"; code-style rule 27).
- Event names live in `app/analytics/catalog.yml` and nowhere else, instrumentation
  belongs in the shared seams (never in a command handler), and the Discord log channels
  get one message per unit of work, not one per log line (`docs/analytics.md`).
- No narrative comments; one-sentence docstrings on public names (code-style rules 1
  and 14).
- Run `make fix` before `make lint`: it writes the format, the imports, the annotation
  style, the blank line after a block that returns and the order of definitions
  (code-style rules 13, 20, 30, 32 to 34); `tests/test_structure.py` refuses the rest
  of the layout (comment blocks, short names). The migrations already applied are
  never touched, by hand or by a tool (`docs/migrations.md`, "The rules").
- Commits: small, English, imperative; no co-author or AI attribution lines.
- Never read `.env` or `*.pem`, never write to a real database, never push or open a PR
  on your own (`.claude/rules/workflow.md`).

## The gate

During a round, `make test-fast`. Before a PR, all of these, from the worktree, with
the sandbox off (`requests` reads a certifi `.pem` at import):

```
./.venv/bin/python -m pytest tests/ -q -p no:cacheprovider
./.venv/bin/python -m pytest -m shared_contract -q -p no:cacheprovider
PATH=$PWD/.venv/bin:$PATH make lint
./.venv/bin/python -m scripts.keiko docs --check
PATH=$PWD/.venv/bin:$PATH make test-guard
```

`make test-guard` must say SAFE (`.claude/rules/testing.md`, rules 21 to 23). A change
to a screen adds `python -m scripts.keiko design diff <base>` (below). The tests that
need a real Mongo (`-m mongo`: the migrations and the query plans) run against a
throwaway replica set on colima, never against `mongo-server`:

```
docker --context colima run -d --rm --name keiko-mig --ulimit nofile=64000 -p 27030:27017 mongo:7.0 --replSet rs0 --bind_ip_all
docker --context colima exec keiko-mig mongosh --quiet --eval 'rs.initiate({_id:"rs0",members:[{_id:0,host:"localhost:27017"}]})'
MONGO_URL="mongodb://localhost:27030/?directConnection=true" MONGO_TEST_URL="mongodb://localhost:27030/?directConnection=true" ./.venv/bin/python -m pytest -m mongo -q -p no:cacheprovider
docker --context colima stop keiko-mig
```

Goldens: `pytest tests/behavioral/golden --update-golden`, only once the code is final,
in their own commit, after reading every diff.

## Building a screen from the design system

A screen, and the setup and the panel of a new command, are built by picking from the
design catalog, `app/design/`, never by inventing a look. The catalog is the source of
truth: `app/core/design.py` reads it once at boot, and the bot draws every colour,
picture, button look, row and text role from it.

- What to pick from:
  - `app/design/components/<id>.yml`: each component in three blocks: `docs` (what it
    is, when to use it, what to do and avoid), `keiko` (its colour, its picture and its
    rows of buttons, the only block the bot reads) and `interface` (what picks it, the
    step or section `type` or the key under `props`; its parts, its variants and the
    keys that select them, its rules with their tests, the code that draws it).
  - `app/design/styles.yml`: the field and screen catalog, which says which field
    style fits which data (a set of messages, a yes or no choice, a mention, a list, an
    account looked up...), the review patterns, the screens that differ on purpose and
    the known drifts. A new command's `form.yml` picks each field's style here.
  - `app/design/flows.yml`: the screens an admin walks through; a new screen starts
    from the `new_screen` flow.
  - `app/design/tokens.yml`: under `keiko`, what the bot draws with (colours, platform
    colours, pictures, text styles, signs, button looks); under `interface`, the copy
    limits and the rules every screen keeps.
- Field styles differ on purpose: two commands that draw a field differently because
  their data differs are both right, and the reason is written in `styles.yml`; only
  true drift (the same data with a different look) is unified.
- Setup screens are card-first: a command's configuration lives on one configuration
  card with visible defaults, so the happy path takes the fewest clicks, and a
  sequential step only holds what a card does not model. An edit button sits beside
  what it opens: one per block when the block is its own setup screen, one per line on a
  small command or a single card, one per item on a short list. A question whose answer
  the data already gives is skipped with a `when` on the earlier answer.
- How to browse it: `docs/design-system.md` (the foundations, one line per component
  with what picks it, the field and screen catalog, the flows) and the file of each
  component you use, `docs/design-system/components/<id>.md`; the design site,
  `docs/design-system.html`, shows every golden screen in both languages, each
  command's board of flows ("Quadro"), "Jogar" through the recorded paths, the
  components and the style. `python -m scripts.keiko design serve` serves it with
  editing: an edit made on a screen waits in a list, and "Salvar mudanças" writes it
  through the edit API into the catalog, the copy or the form of the working tree,
  never a commit.
- A look changes in the catalog, by hand or through `design serve`, never as a literal
  in code: `tests/forms/test_boundary.py` refuses one (code-style rule 2). The words
  come from `.claude/skills/keiko-writing-style/SKILL.md`: the skill keeps the words,
  the design system keeps the pieces.
- How to prove it: `python -m scripts.keiko design diff <base>` shows every story of
  every screen against the base, and every one not meant to move must come out alike;
  a change that moves a screen gets its `docs/ux-changes.md` row (testing.md rule 20)
  and its goldens re-recorded once (testing.md rule 19).
- Production changes only with a reviewed commit and a published version.

## Adding a command

`make command name=<x>` scaffolds the folder, its `copy.yml` and its test (`form=yes`
adds its `form.yml`); then add it to `COMMANDS`. `docs/commands.md` is the guide: the
folder, the `Command` fields, the hooks, where its data goes, and the two commands to
copy from. Its setup and panel are built from the design catalog (above).

## Rules and skills of this repository

- `.claude/rules/code-style.md`: the code patterns the maintainer enforces, each with
  the test that holds it.
- `.claude/rules/implementation-planning.md`: the decision order and the contract of
  every plan.
- `.claude/rules/testing.md`: where a test goes, how it drives Keiko, what it asserts,
  the golden books and the ledger.
- `.claude/rules/bug-fix-protocol.md`: the six steps of a reported bug and its report.
- `.claude/rules/workflow.md`: worktrees, review rounds, prints, commits, PRs, CI and
  the databases.
- `.claude/rules/web-design.md`: how a web page of the project is designed.
- `.claude/skills/keiko-writing-style/SKILL.md`: Keiko's voice, localization and the
  words of every screen.
- `.claude/skills/keiko-architecture-review/SKILL.md`: the read-only review of code
  against these conventions; it reports findings and never edits code.
- `.claude/skills/keiko-investigate/SKILL.md`: an error, a pasted log card or a print of
  one, read into `make logs` commands, the code and the run's record, a cause named only
  from a primary source; production only after the maintainer's OK.
- `.claude/skills/keiko-data/SKILL.md`: a question about how servers use Keiko,
  answered by a named read-only query of `make data` and the data dictionary;
  production only after the maintainer's OK.
