**English** | [Português](README.pt-BR.md)

<p align="center">
  <img src="docs/readme/keiko.png" alt="Keiko, an orange corgi in glasses with a blue collar" width="110">
</p>

<h1 align="center">Keiko Bot</h1>

<p align="center">
  A Discord bot with moderation, stream alerts, YouTube videos, birthday reminders, screen sharing, XP and much more! All inside Discord itself, in multiple languages.<br>
  Python 3.12 and discord.py, with every setup screen declared in YAML and run by a single form engine.
</p>

<p align="center">
  <a href="https://github.com/rukasudev/keiko-bot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/rukasudev/keiko-bot/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="Dockerfile"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-5C5F68"></a>
  <a href="requirements.txt"><img alt="discord.py 2.7.1" src="https://img.shields.io/badge/discord.py-2.7.1-5C5F68"></a>
  <a href="docker-compose.yml"><img alt="MongoDB 7 replica set" src="https://img.shields.io/badge/MongoDB-7_replica_set-5C5F68"></a>
  <a href="LICENSE"><img alt="AGPL-3.0 license" src="https://img.shields.io/badge/license-AGPL--3.0-5C5F68"></a>
</p>

<p align="center">
  <a href="https://api.keikobot.com/v1/invite?source=readme-en">🎂 Add Keiko to your server!</a> |
  <a href="https://keikobot.com">🐶 keikobot.com</a> |
  <a href="https://discord.gg/Hdg239Cvbd">💬 Support server</a>
</p>

## Contents

- [What Keiko does](#what-keiko-does)
- [Tech stack](#tech-stack)
- [Architecture](#architecture)
- [The form engine](#the-form-engine)
- [Design system](#design-system)
- [Data model and migrations](#data-model-and-migrations)
- [Observability](#observability)
- [Releases](#releases)
- [Testing](#testing)
- [Code standards for agents, enforced by tests](#code-standards-for-agents-enforced-by-tests)
- [Agent tooling](#agent-tooling)
- [Engineering decisions](#engineering-decisions)
- [Run, test and contribute](#run-test-and-contribute)

## What Keiko does

Each feature is set up from `/setup` with guided steps and a review, then managed from its
panel.

Here are some of the tricks Keiko knows right now:

**Moderation**

- **Welcome Messages**: greets each new member in a channel, with a custom banner made from
  the member's picture over the server's image, an image of your own, or just the banner.
- **Auto Roles**: gives roles when members or bots join your server, and you can set it up
  so members also get more roles as their time in the server grows!
- **Reaction Roles**: a message pinned in a channel so members can pick the roles they want
  from a list you set up!
- **Link Blocking**: blocks messages with links, and you set exceptions by website, role
  and channel.
- **Word Blocking**: you can also create a list of banned words for your server!

**Notifications**

- **Birthday Reminders**: wishes each member a happy birthday on their day, at the hour and
  time zone you choose. If you allow it, members add their own date.
- **Twitch Streams**: lets your server know when a streamer you follow goes live, and
  updates the post when the stream ends, with how long it ran.
- **Kick Streams**: lets you know when a Kick streamer you follow goes live, and updates
  the post when the stream ends.
- **YouTube Streams**: lets you know when a YouTube channel you follow starts a stream, and
  updates the post when it ends.
- **YouTube Videos**: posts every new video from a channel you follow to your server!

**Community**

- **XP and Levels**: XP for chatting and for time in calls, level-up celebration pictures
  or a daily digest. You can also set it up so members get roles as they reach each level.

**Integrations**

- **StreamElements Commands**: answers a streamer's StreamElements chat commands in
  Discord, with the server's prefix (`ke!` by default).

**Here are some real examples of these features:**

<p align="center">
  <img src="app/assets/intros/welcome.en-us.gif" alt="A new member arrives and Keiko posts a welcome message with a banner showing the server name and the member's picture" height="280">
  <img src="app/assets/intros/twitch.en-us.gif" alt="Keiko posting that caioplays is live on Twitch, with the stream's title, category and a Watch on Twitch button" height="280">
</p>

Every feature is set up from `/setup`, which lists each one by category, and its `feature`
option opens one directly. The commands Keiko registers, as Discord shows them in each
language:

| Command (English, Portuguese) | What it does | Who can use it |
|---|---|---|
| `/setup`, `/configurar` | Every feature to set up, plus Keiko's general settings for the server, such as who can manage Keiko, the language, the time zone, the prefix and a permissions check | Admins and Keiko's Keepers |
| `/moderation clear`, `/moderação limpar` | Deletes the messages your filters pick, after showing how many | Manage Messages, admins and Keiko's Keepers |
| `/birthday`, `/aniversário` | Saves your birthday | Everyone, when the admins allow it |
| `/profile`, `/perfil` | Your level, XP and activity, or another member's | Everyone, while XP and Levels is on |
| `/leaderboard`, `/ranking` | Who's on top this week, this month or of all time | Everyone, while XP and Levels is on |
| `/help`, `/ajuda` | What Keiko does and where to start | Everyone |
| `/commands`, `/comandos` | The commands you can use here | Everyone |
| `/invite`, `/convidar` | A card to take Keiko to another server | Everyone |
| `/ping` | Keiko's response time | Everyone |
| `/report`, `/reportar` | Sends a bug to the team, with its status by DM | Everyone |
| `/support`, `/suporte` | The link to the support server | Everyone |
| Translate Message, Traduzir Mensagem | Message menu: the message in your language, only for you | Everyone |
| Check Link Blocking, Validar Bloqueio de Link | Message menu: which rule allowed or blocked each link | Admins and Keiko's Keepers |

## Tech stack

| Part | What Keiko uses |
|---|---|
| Language | Python 3.12 |
| Discord | discord.py 2.7.1 |
| Database | MongoDB 7 |
| Cache | Redis |
| YAML validation | pydantic 2 |
| Webhooks | Flask 3.1, for Twitch, YouTube, Kick and reminders |
| Images | Pillow, for the banners and the XP pictures |
| Cryptography | cryptography and pyrage, for signatures and backups |
| Secrets | AWS SSM in production, `.env` locally |
| Logs and backups | Grafana Cloud Loki and Cloudflare R2 |
| Metrics | Prometheus and Grafana |
| Containers | Docker and Docker Compose |
| CI and releases | GitHub Actions |
| Tests | pytest, pytest-asyncio and hypothesis |

## Architecture

The rule the whole codebase follows:

> **Python implements reusable components. YAML combines those components to build
> commands, forms and interaction flows.**

A command is a folder, `app/commands/<command>/`, and nothing of it lives anywhere else:
the command's declaration, the cog, its own rules, every text in both languages, and the
setup and the panel all live there. Every folder is listed once, in a registry, in load and
run order. The shared layers never name a command: they take the key as a parameter and
reach a command only through the registry.

```mermaid
flowchart TB
  folder["app/commands/block_words/<br/>the command's folder"]
  registry["app/core/commands.py<br/>the registry"]
  forms["app/forms<br/>the form engine"]
  core["app/core, app/ui,<br/>app/integrations"]
  data["app/data<br/>one repository per collection"]
  mongo[("MongoDB")]
  redis[("Redis")]
  folder --> registry
  registry -- "command_for(key)" --> forms
  registry -- "hooks, handlers" --> core
  forms --> data
  core --> data
  core --> redis
  data --> mongo
```

These rules aren't just convention: tests make sure the engine and the structure stay
generic, with nothing of a command outside its folder.

## The form engine

A setup or a panel is an admin's session over a compiled `form.yml`. The engine lives in
`app/forms/`, in layers with a fixed dependency direction:

```
app/forms/
├── vocabulary.yml        definitions
├── form/                 engine
│   ├── form_yaml.py      definitions
│   ├── actions/          step types
│   └── responses/        extensions
├── features/             features
└── discord/              Discord adapter
```

- **Definitions**: the schema the YAML is written in, which refuses any unknown key,
  requires both languages in every text and is frozen once built, and the compiler, which
  points to the form, the step, the field and the reason for every error.
- **Engine**: the frozen session, the event and effect types and `decide`, which serve both
  the setup form and the panel.
- **Step types**: each step type knows how to draw itself and read the answer: intro, text,
  single choice, card, list and review, and a card is built from several section types.
- **Extensions**: validators, transforms, normalizers and formatters, each registered by
  name; a validator declares what must be fetched before `decide` runs.
- **Features**: the contract every command fulfils: open, fetch data up front, turn the
  answers into a document and back, save, and run side actions.
- **Discord adapter**: the only layer of the engine that talks to Discord, with the
  `custom_id` codec, the session lock, the effect runner, late clicks and observability.

### The flow of an interaction

One click, end to end:

```mermaid
sequenceDiagram
  participant D as Discord
  participant A as Adapter
  participant E as decide
  participant F as Feature
  D->>A: click k:session:revision:action
  Note over A: decodes, locks the session
  A->>E: session, event, context
  E-->>A: next session, effects
  Note over A: stores, revision + 1
  A->>D: Render, OpenModal...
  A->>F: Commit(kind, payload)
  Note over F: writes to MongoDB
  F-->>A: CommitResult
  A->>E: CommitSucceeded
```

For example, when two admins open Word Blocking's `/setup` at the same time:

- **One session per command run.** Each gets their own session, with an id of its own, the
  version of the definition it opened and a revision that only goes up. Neither sees the
  other's answers.
- **The context travels in the button.** Every button on the screen carries the session id,
  the revision and the action in its `custom_id`, so Keiko knows which session and which
  screen each click came from.
- **Every step is a new revision.** When Ana types the words and moves on, her session
  locks, `decide` returns the next session with the answers stored, and the revision goes
  up by one.
- **Old clicks don't mess anything up.** If Ana clicks a button from an earlier screen,
  Keiko draws the current screen again instead of applying the click.
- **At the end, the session closes.** After saving, the closed session refuses any change,
  and the next `/setup` opens a new session.

### How a form is written

Whoever writes a form writes its schema. An excerpt from
`app/commands/block_words/form.yml`, cut at the keys commented below:

```yaml
steps:
  - type: intro
    key: form
    title:
      en-us: 🔇 Word Blocking
      pt-br: 🔇 Bloqueio de Palavras
    media: intros/block_words.gif

  - type: card
    key: rule
    required:
      all: [words]
    sections:
      - type: modal_input
        key: words
        format: words
        modal:
          validation:
            name: word_list
            # open: the validator's params -> an answer key or a value
            params:
              error: block_words.ui.errors.words
          inputs:
            - multiline: true
              normalize:
                name: word_list
```

The `word_list` validator and normalizer are shared with other commands. The only Python
that belongs to Word Blocking alone keeps the AutoMod rule in step with what was saved: it
creates the rule on setup, edits it, disables it while the feature is paused, creates it
again if Discord loses it, and deletes it along with the feature.

What keeps the engine reliable:

- **Invariants I1 to I9** (`tests/forms/test_invariants.py`): what the example above shows
  becomes a test, and more: only `decide` changes a session; the same event id counts once;
  rendering is pure; a feature never receives the session; an invalid definition never
  compiles.
- **Late clicks.** No view outlives its session or a restart, so a late click is routed by
  its `custom_id` alone and offers to open the feature again.
- **One first response per interaction.** Every first response goes through a lock that the
  late-response clock also uses, so Keiko never answers the same interaction twice
  (Discord's 40060).
- **Discord's limits at compile time.** The compiler refuses a card over Discord's 40
  components, counted for every combination of values the card's rules can show.
- **One `when` grammar** (`app/core/conditions.py`) shared by forms and text files: `is`,
  `in`, `not_in`, `matches`, `present`, `count`, combined with `all`, `any` and `not`, each
  key checked against the answers produced before it.

## Design system

Every setup and panel screen is a Components V2 card. The look of all those cards comes
from a single catalog, in `app/design/`, read once when the bot starts:

- **Components.** Each component is a YAML file that says what it is, when to use it, how
  Keiko draws it and what variants and rules it has.
- **Tokens, styles and flows.** Colours, images, texts and buttons live in `tokens.yml`,
  which field style fits each kind of data lives in `styles.yml`, and the flows live in
  `flows.yml`.
- **No look in code.** One test refuses a colour, style or button emoji written in code,
  and another checks that every screen is built only from catalog components.
- **A design site.** `make docs` generates a page with every component and every screen in
  both languages, and `design diff` lists the screens that changed against a git ref.

<p align="center">
  <img src="docs/readme/panel.en-us.png" alt="The Link Blocking panel: a card with the feature's title and Keiko's picture, General Settings and Exceptions with an Edit button each, the Actions block, and the Pause, Disable, History, Statistics and Help buttons" width="260">
  <img src="docs/readme/catalog.en-us.png" alt="The design system site open on Link Blocking: the commands on the side, the first setup screen as it shows in Discord and, beside it, that screen's components, colours, texts and buttons, each with a pencil to edit it" width="576">
</p>
<p align="center"><sub>The Link Blocking panel in Discord and the same feature on the design system site, where every screen shows in both languages and can be edited.</sub></p>

## Data model and migrations

MongoDB 7 as a replica set, accessed through pymongo's async client. Each collection has a
small repository class in `app/data/`. The database sets the scope, and the collection, the
access pattern:

| Database | Holds |
|---|---|
| `keiko` | Keiko as a whole: settings, integrations, the accounts it follows, schedules |
| `guild` | What belongs to a server: settings, each feature's document, members, XP, posted messages |
| `events` | What happened: changes and one document per command run, for 400 days, activity and interactions for 90 |
| `analytics` | Numbers derived from the events, written only by the analytics writer |
| `traces` | Runs kept for debugging, 30 days |
| `migrations` | The ledger and the runner's lock |

A few rules shape every document. The `_id` is the natural key, so a repeated write never
creates a second document. `options` holds what a person chose and `state` what Keiko
learned, and neither side writes to the other. Redis never holds the truth: every key has a
TTL, so losing Redis costs speed, never data. Every in-memory structure has a cap, and a
test runs explain on every query against a real Mongo and fails on a collection scan that
has no listed reason.

### How migrations run

Every change to the database is a numbered file in `app/migrations/`. `make migrate` runs
everything in this order:

```mermaid
flowchart TB
  pre["Checks: nothing written yet"] --> schema["schema/ files, in order"]
  schema --> data["data/ files, one transaction each"]
  data --> ledger[("migrations.changelog")]
```

- **A ledger.** `migrations.changelog` keeps one entry per applied file, with the file's
  hash, the counts and the release that applied it.
- **Schema before data.** Pending schema files run before data files, so a data file always
  finds its release's collections and indexes in place.
- **Atomic data files.** Each data file and its ledger entry run in a single transaction,
  within 30 seconds.
- **Applied files don't change.** If an already applied file changes, the run stops, and a
  test checks this in the suite.
- **One run at a time.** A lock keeps two runs from going together and frees itself if a
  run dies.
- **The bot won't start** on a database that hasn't received every migration in the code
  yet.
- **Expand, then contract.** A release only adds. Deleting what the previous version reads
  waits for the next release, so the old container keeps working during the deploy.
- **CI migrates twice from scratch** on a real replica set, fails if the second run changes
  anything, and compares the structure against a snapshot.

## Observability

Keiko records four different things, each in its own place:

| Kind | Question | Where | For how long |
|---|---|---|---|
| Operational | Is it healthy? | Prometheus, read by Grafana | Grafana's retention |
| Product analytics | How do servers use Keiko? | `events.*` and `analytics.*` in MongoDB | Raw 90 days, runs 400 days |
| Changes | Who changed what, and when? | `events.changes`, written right away, never in batches | 400 days |
| Debugging | Why did it break? | Grafana Cloud Loki and hourly files in Cloudflare R2 | 14 days and 90 days |

```mermaid
flowchart LR
  work["A unit of work"] --> trace["Trace<br/>the log lines"]
  work --> record["analytics<br/>.record"]
  trace --> loki["Loki<br/>14 days"]
  trace --> r2["Hourly files<br/>in R2, 90 days"]
  trace --> cards["Log cards<br/>in Discord"]
  record --> cards
  record --> mongo[("events<br/>traces")]
  record --> prom["Prometheus"]
```

- **The run record.** Every run ends in a document in `events.commands`, with how it
  started, how it ended and, in a form, the step where it stopped, never a typed value. A
  run that failed or ran slow keeps the full trace.
- **Log cards, not log lines.** The Discord log channels get one card per unit of work: a
  card for the day with each run in its thread, a card per error with the repeat count, and
  daily and weekly reports.
- **Loki and R2.** Each log line is the same JSON in both places, with the trace, session,
  server and user ids and the release. A failed send goes to stderr and to a counter.
- **Prometheus.** 22 `keiko_*` metrics cover interactions, time to first response,
  dependency latency, the event loop, memory and servers. Every label comes from a closed
  list.
- **Dashboard and alerts in the repository.** The Grafana launch dashboard and its alerts
  are versioned, and a test refuses any that reads a metric that doesn't exist.
- **A heartbeat** every 60 seconds to an uptime monitor, so a bot that is down, stuck or
  disconnected gets noticed.

### What never goes into analytics

Message content, full URLs, a value an admin typed and Keiko accepted, file names, birth
dates, tokens, tracebacks, channel names or user names **never go into analytics**. The
only exception is a value Keiko refused, cut to 100 characters and kept for 90 days.
`tests/behavioral/scenarios/test_analytics_funnel_flow.py` types a secret into a real flow
and checks that an accepted value shows up in no event and in no stored log line.

## Releases

A merge to `main` doesn't deploy. A deploy only happens when a release is published on
GitHub, along this path:

```mermaid
flowchart TB
  tag["gh release create v1.0.1"] --> check["check: the whole suite"]
  check --> build["build: keiko-bot:v1.0.1"]
  build --> dry["New image: status and dry run<br/>the old version still serves"]
  dry -- fails --> stays["The old version keeps serving"]
  dry --> stop["Stops the old container<br/>SIGTERM, 30 s"]
  stop --> migrate["New image: migrate"]
  migrate -- fails --> restart["Starts the old one again"]
  migrate --> swap["Sets the old one aside<br/>starts the new one"]
  swap --> ready(["Readiness check"])
  ready -- fails --> fallback["Starts the old one again"]
  ready -- passes --> clean["Removes the old one<br/>cleans Redis, deletes images"]
```

- **Deploys by tag.** The release workflow runs the suite on the tag, builds that version's
  image and deploys it, one at a time. A pre-release never deploys, and running an old
  version again only pulls its image.
- **The readiness check** proves the bot logged in to Discord and stays up, not just that
  nothing has failed yet. A restart or a refused login fails right away.
- **Automatic fallback.** The previous container is kept until the new one passes. If the
  new version doesn't start, fails the check or is cancelled, the previous one comes back
  as it was.
- **Redis after the swap.** With the new version live, retired keys are deleted, and a key
  with no TTL fails the deploy.
- **Data rollback.** Nothing undoes a migration. The documented rollback restores the
  database backup taken before the release.
- **The rehearsal.** A script runs the release the way the workflow does, on a local VM
  shaped like the production server, against a copy of the database and with a test bot.

The container runs with memory and swap capped at 1536 MB, publishes the webhook and
metrics ports only on `127.0.0.1`, carries no credentials in the image and reads its
secrets from AWS SSM at startup.

## Testing

The suite has **10k+ tests** in 190 files. Almost all of them run offline, with no network
and no Discord token, and always give the same result. Only 126 need a real MongoDB.

| Layer | Where |
|---|---|
| Unit and module tests | `tests/test_*.py`, `tests/core/`, `tests/scripts/` |
| Form platform contracts | `tests/forms/` |
| Behaviour scenarios: whole admin flows through the real platform | `tests/behavioral/scenarios/` |
| Shared component contracts | `tests/behavioral/contracts/` |
| Regressions, grouped by command or component | `tests/behavioral/regressions/` |
| Golden books: one book per command | `tests/behavioral/golden/` |
| Catalog stories: every variant of every component | `tests/behavioral/stories/` |
| The harness's own tests | `tests/behavioral/test_harness.py` |

- **A Discord harness of its own.** It mimics Discord with strict rules and runs the real
  code, including old clicks, restarts and Discord's limits.
- **Golden transcripts.** One book per command keeps every screen and every text. A screen
  that changes for the admin has to be recorded before the book is written again.
- **Shared contracts.** A change to the shared layers is only done when their contracts
  pass.
- **A bug becomes a permanent test.** Every reported bug gets a test that fails before the
  fix and is never deleted.
- **The test guard.** Measures coverage and mutants against a baseline and has to say SAFE.
- **Against a real MongoDB.** Migrations and query plans run on a replica set in CI.
- **Memory.** A long-running test fails if the process starts leaking memory.

## Code standards for agents, enforced by tests

`.claude/rules/code-style.md` has 34 rules, each written after real code review, and each
says what enforces it: 28 are enforced by a test or by `make lint`, 6 by review. Some of
them:

- No shared layer names a command, and a command never imports another.
- No look written in code and no blocking call in the engine.
- Lint checks formatting, imports, docstrings, complexity and types.
- Every kind of YAML has a schema, and the reference generated from it must be up to date.
- Every text exists in both languages, or the bot won't start.
- A value is refused on the screen where it's typed, never after Confirm.
- Short comments, clear names, and helpers below their callers.

## Agent tooling

From v1 on, the repository is made to be worked on by people and by coding agents. The
[CLAUDE.md](CLAUDE.md) is the starting point. It says what to read before each kind of
change, which checks a change must pass and how to build a screen from the catalog. Six
rule files in `.claude/rules/` (code style, planning, testing, bug fixing, workflow, web
design) and four skills in `.claude/skills/`:

| Skill | What it does |
|---|---|
| `keiko-architecture-review` | A read-only review of a branch, a file or the whole project against these conventions |
| `keiko-writing-style` | Keiko's voice and the words on each screen, in both languages |
| `keiko-investigate` | Turns an error, a pasted log card or a screenshot of one into `make logs` commands, the code at the traceback and the run record, and only names a cause from a primary source |
| `keiko-data` | Answers how servers use Keiko with a named, read-only `make data` query |

- One command reads recent and older logs, read-only.
- Another answers ready-made questions about how servers use Keiko, and only reads in
  production.
- One command creates the folder for a new command that already compiles, and another
  regenerates the docs.

The `scripts/` folder holds the project's own scripts, used by `make` or straight from the
command line.

## Engineering decisions

| Concept | How Keiko applies it |
|---|---|
| New Discord features | Slash commands, message menus, Components V2 cards, modals with file upload and a command translator for both languages |
| Database transactions | MongoDB 7 as a replica set, so migrations run in transactions, with pymongo's async client |
| A cache that can vanish | Every Redis key has a TTL, so losing Redis costs speed, never data |
| Strict schemas | pydantic 2 validates every YAML file: forms, texts, the design catalog and the analytics catalog |
| Verified webhooks | Twitch, YouTube and Kick must sign every event, with Kick's RSA signatures checked by cryptography, and the reminders API must authenticate |
| Encrypted backups | pyrage (age) seals the daily backup and the monthly events archive |
| An image with no secrets | Secrets come from AWS SSM Parameter Store at startup, and the Docker image carries none |
| Two-tier logs | Grafana Cloud Loki gets every line from INFO up, and Cloudflare R2 keeps the hourly log files |
| Versioned monitoring | prometheus_client and discord-ext-prometheus, with the Grafana dashboard and alert rules in `docs/grafana/` |
| CI with a real database | `make lint` and the suite on every pull request, migrations against a real replica set, and a release workflow by tag |
| Tests beyond coverage | A Discord harness of its own and the project's own mutation runner, alongside pytest, pytest-asyncio and hypothesis |

## Run, test and contribute

You need:

- Python 3.12, Docker with Compose, and `make`
- A Discord application with a bot token

Create a `.env` at the root with these keys. [app/config.py](app/config.py) lists the ones
for the other services.

```bash
DISCORD_BOT_TOKEN=...
APPLICATION_ID=...
MONGO_URL=mongodb://localhost:27017
REDIS_URL=redis://localhost:6379
```

Then run:

```bash
make setup       # the virtualenv and the dependencies
make docker-up   # Redis, and MongoDB as a one-node replica set
make migrate     # creates the database, or applies whatever is pending
make run         # starts Keiko
```

To test:

```bash
.venv/bin/pip install -r requirements-test.txt   # the test dependencies
make test-fast    # while you work
make test         # before a pull request
make lint         # before a pull request
make test-guard   # before a pull request
```

### Where to start

Start with [CLAUDE.md](CLAUDE.md), then the doc for your kind of change:

| Change | Read |
|---|---|
| A new command | [docs/commands.md](docs/commands.md) |
| A form, a card, a panel, the engine | [docs/form-configuration.md](docs/form-configuration.md) |
| A screen | [docs/design-system.md](docs/design-system.md) |
| A test | [docs/testing-strategy.md](docs/testing-strategy.md), [docs/form-scenario-testing.md](docs/form-scenario-testing.md) |
| A collection, an index, a migration | [docs/data-model.md](docs/data-model.md), [docs/migrations.md](docs/migrations.md) |
| A metric, an event, a log line | [docs/analytics.md](docs/analytics.md) |
| A release, the deploy, running the bot | [docs/releasing.md](docs/releasing.md) |

Every text a user sees follows [Keiko's writing style](.claude/skills/keiko-writing-style/SKILL.md).

## License

[GNU AGPL v3](LICENSE), with one additional term: anyone who runs Keiko for other people, modified or not, must keep the credit "Based on Keiko by rukasudev" visible and offer the source of their changes to the people who use the bot. The full term is in [NOTICE](NOTICE). Copyright (c) 2022 rukasudev.
