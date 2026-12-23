---
name: keiko-data
description: Use when the maintainer asks how servers use Keiko and the answer is in what Keiko recorded, not in the logs - "quais servidores", "quantos servidores", "me fala os servidores", "servidores com mais X ativados", "com mais alterações", "ativaram mais rápido ao entrar", "saíram depois de dar erro", "saíram sem rodar nada", "rodou pelo slash ou pelos botões", "por onde rodaram", "por que pararam", "onde desistiram", "qual valor foi recusado", "quantos servidores já passaram pelo Keiko", "quantas funcionalidades foram ativadas", or any question about servers, features, runs, entry points, stops or retention. Maps the question to one of the eight named read-only queries of `python -m scripts.keiko data`, or composes a read-only query from the data dictionary below and says it is untested; reads the development database freely and production only after the maintainer's OK; answers with servers by ID, the window, the source, and what the data cannot say. An error, a log card or a trace_id is not a data question - read the logs (`make logs`, the keiko-investigate skill).
---

# Keiko data: answer how servers use Keiko from what it recorded

Keiko records what people do in Mongo: a change to a feature, a run of a command, a
click, a refusal, a join and a leave. This skill turns a question about how servers use
Keiko into a read of those records. The named queries live in
`scripts/keiko/data/questions.py`, each one tested over seeded data in
`tests/scripts/test_data_questions.py`; what each collection holds is the dictionary
at the end.

## How to answer

1. **Map the question** to a named query of the table below. When none fits, compose
   a read-only one from the dictionary (step 4) and say in the answer that it is not
   one of the tested queries.
2. **Run it on dev**, freely: `make data ARGS="<question> [options]"`, the same as
   `.venv/bin/python -m scripts.keiko data <question> [options]` (`--since 30d` or an
   ISO date, `--top 20`, `--json`). Dev is the default and reads `MONGO_URL`.
3. **Production only after the maintainer's OK.** Ask in one line, with the exact
   command you will run (`make data ARGS="stops --feature block_links --db prod
   --maintainer-ok"`), and run it only after he says yes in this conversation, for
   that command. The tool refuses `--db prod` without `--maintainer-ok`, reads only
   `MONGO_URL_PROD` (a read-only user; never the bot's `MONGO_URL`) and prints each
   query to stderr before it runs. Without `MONGO_URL_PROD`, the same query goes
   through the `mongodb-prod` MCP, after the same OK. A yes for one command is not a
   yes for the next.
4. **A question no query answers.** Compose a `find` or an `aggregate` from the
   dictionary and run it on dev through the `mongodb` MCP (production as in step 3).
   Read only: never `$out` or `$merge`, never an insert, update, delete, index or drop.
   Filter by `type` and `ts` first (the event collections are indexed on `type, -ts`
   and `guild_id, -ts`), leave out the operator's server
   (`keiko.settings`, `options.operator.admin_guild_id`) and Keiko's own events
   (`guild_id` null). A question the maintainer will ask again becomes a named query:
   a pure pipeline function and a `Question` in `scripts/keiko/data/questions.py`,
   its seeded story and expected answer in `tests/scripts/test_data_questions.py`.
5. **Answer** with:
   - the servers by ID, in the order the query gave; a name only when the maintainer
     asks to inspect one server (`guild.settings`, `state.name`);
   - the window and the source, from the tool's last line
     (`Read: <collections>, <window>, <database>`) or the query you composed;
   - what the data cannot say for this question (below, "What the data cannot say").

## The questions

| The maintainer asks | Query | Reads | Answers from |
|---|---|---|---|
| quantos servidores já passaram pelo Keiko, quantas funcionalidades foram ativadas | `totals` | `analytics.keiko` by month: `guild_joined`, `guild_removed`, `feature_enabled\|<feature>`; `guild.settings` by `present`, plus `guild_forgotten`; the operator's server is in it, since a count names no server | all time: a server erased is still counted |
| os servidores com mais comandos X ativados | `features-on [--kind <category or feature>]` | `guild.cogs` now; a kind is a /setup category (`moderations`, `notifications`, `community`, `integrations`) or a feature key, through the registry | now: the state, no history |
| os servidores com mais alterações | `most-changes` | `events.changes`: the changes a person made (`feature.*`, `config.changed`), never `guild.*`, `keiko.*` or a pause the bot made when Keiko left | the last 400 days |
| os servidores que ativaram o comando mais rápido ao entrar | `first-feature` | `events.changes`: each server's first `guild.joined` and its first `feature.enabled` after it; the servers with none listed apart | the joins of the last 400 days |
| os servidores que saíram depois de dar erro | `left-after-failure [--within 7d]` | `guild.removed`, and in the days before it a run with `outcome: failed` (`events.commands`) or a `command.failed` (`events.interactions`); each row says which | runs since the run log began; `command.failed` for its 90 days |
| os servidores que saíram sem rodar nada | `left-without-runs` | `guild.removed` with no run between the join before it and it; for a stay that began before the run log, no setup in the removal's snapshot and no `command.invoked`; each row says which | as above |
| rodou pelo slash ou pelos botões | `entry-points [--command </path, feature or action>]` | `events.commands` by `source` and `action`; then, before the run log, `command.invoked`, `feature.setup_opened` and `feature.manager_opened` by `source` | runs since the run log began; the opening events for their 90 days |
| por que parou, onde desistiu | `stops [--feature <key>] [--tried]` | `events.commands` with a `reason`, by reason, name and step (`step_key`, i of n), with the refusal seen most and the median `ms_on_step`; `--tried` adds the values Keiko refused | the run log; refused values for 90 days |

Every query but `totals` leaves out the operator's server, and every one reads only. `--top` cuts every list
(10 by default) and `--since` every window (all recorded by default).

**The values Keiko refused** (`stops --tried`) are private: what a person typed and
Keiko refused, cut at 100 characters, kept only in `events.interactions` for 90 days.
Show them only when the maintainer asks for them, in the answer to him, and never copy
them into a commit, a PR, an issue, a doc, a log line or a test.

## What the data cannot say

- **Runs before the run log.** `events.commands` starts at the deploy of the release
  that added it; its first document's `ts` is the boundary, and the tool reads it.
  Before it, entry points and stops exist only in `events.interactions`, for 90 days,
  and with less: a stop's reason is only `idle` or `went_back` (`setup.abandoned`,
  `setup.discarded`), and an entry point only the `source` of the opening events.
- **The help buttons before the run log.** `help_button` covered the buttons of /ajuda
  and of /comandos until `commands_button` split them; /configurar's option read
  `slash`, and a routed button on a message or a prefix command read `slash` too.
- **Clicks and refused values past 90 days.** `form.clicked`, `form.entered`,
  `component.clicked` and `tried` live 90 days; past them only the counts by
  `type|cog` remain (`analytics.counts` 400 days, `analytics.keiko` for good).
- **Who added Keiko** (`state.added_by`, the actor of `guild.joined`) and **the
  server's name** (`state.name`) exist only for joins and renames since the release
  that records them, and `added_by` is absent where the audit log did not say.
- **What happened over 400 days ago**, and a server Keiko left over 400 days ago: its
  events, settings and features were erased (`docs/data-model.md`, "How long Keiko keeps
  it"). Only the counts of `totals` reach past it, and they name no server.
- **A server forgotten** (Forget, `forget_guild` in `app/commands/admin/service.py`)
  has no events, counts, lifetime or runs left; its `guild.settings` and `guild.cogs`
  stay.
- **The monthly archive names no server** (below), so no per-server answer reaches
  past 90 days through it.

## The data dictionary

Every event collection holds the same envelope (`docs/data-model.md`, "The
documents"; `docs/analytics.md`, "The envelope"):
`{_id, ts, type, guild_id, cog, actor: {kind, id}, trace_id, session_id, props, v}`.
`ts` is UTC, `type` a name of `app/analytics/catalog.yml`, `guild_id` text (null for
an event of Keiko's own), `cog` the feature key, `actor.kind` `user`, `bot` or `job`,
`v` the event's catalog version. A prop the catalog does not declare is never stored.
Which collection an event lands in is its `collection` in the catalog.

**Forget** (`forget_guild`) erases a server's documents in `events.changes`,
`events.activity`, `events.interactions`, `events.commands`, `analytics.counts`,
`analytics.lifetime` and `traces.runs`; it keeps `guild.settings` and `guild.cogs`,
and `analytics.keiko` and `keiko.subscriptions` name no server.

**Private props** stay in Mongo and out of the monthly archive, each cut at 100
characters: `tried` (a value Keiko refused, `setup.validation_failed`) and `link` (a
blocked link's address, `link.blocked`). Never quote one outside the answer to the
maintainer.

**The monthly archive in R2** (`events/keiko_events_<YYYY-MM>.jsonl.gz.age`, sealed
with age, kept for good; `docs/data-model.md`, "The monthly archive") holds the
month's `events.activity` and `events.interactions` without identity: it keeps
`_id`, `ts`, `type`, `cog`, the actor's kind, a hashed `session_id`, `props` and `v`,
and drops `guild_id`, `trace_id`, the actor's id, every prop whose name ends in `_id`
and every private prop. It names no server, so it answers aggregate questions only,
and this tool does not read it. The daily backup in R2 is a copy for a restore, kept
31 days, never an analysis source.

### `events.changes`

- **One document:** a change someone made, written at once.
- **Types:** `feature.enabled`, `feature.paused`, `feature.unpaused`,
  `feature.disabled`, `feature.item_added`, `feature.item_removed` and
  `config.changed` (props `source`, `changed_keys`, `changed_count`; feature
  `settings` for a server setting); `guild.joined` (props `returning`, `size_bucket`,
  `owner_guilds`; its actor is who added Keiko when the audit log names them, the bot
  otherwise) and `guild.removed` (the server's frozen profile: `days_in_guild`,
  `features_configured`, `features_active`, `days_since_last_value`,
  `setups_completed`, `setups_discarded`, `value_events`, `permission_failures`,
  `distinct_admins`, `greeting_sent`, `first_feature`); `keiko.settings_changed`
  (Keiko's own, `guild_id` null). When Keiko leaves, the bot pauses every feature
  that was on: those `feature.paused` carry `actor.kind: bot` and `source: internal`.
- **Kept:** 400 days (`app/core/retention.py`). **Forget:** erased.
- **Since:** the first audits Keiko kept, copied in by the events migration, while they
  last.

### `events.commands`

- **One document:** one run of a command, `command.finished` (`docs/analytics.md`,
  "One run, one document"): a slash command, a context menu, a prefix command, a
  routed action on a message, or a form session (a setup or a panel). A session's
  run names its feature in `cog`; any other names its command in `props.command`
  (the English path, `/help`) or its action in `props.action`.
- **Props:**
  - `kind`: `slash`, `context_menu`, `prefix`, `action`, `setup` or `panel`.
  - `source`: where it started (the vocabulary below).
  - `action`: the routed action's name, when `source` is `message_action`.
  - `flow_id`: the interaction that began the flow the run is part of, a command and
    what was pressed on its messages. Runs are counted by document; a question about
    how many times something was used from start to end counts distinct `flow_id`s, a
    run without one as its own.
  - `outcome`: `ran` (a plain command answered), `saved`, `turned_on`, `changed`,
    `turned_off`, `paused`, `resumed`, `given_up` (a session left), `stopped` (the
    member was refused) or `failed` (an error, with `error_type`).
  - `reason`, only on a run that did not finish: `idle` (30 minutes without an
    answer), `went_back` (Voltar on a setup's intro), `closed_no_change` (a panel
    closed with nothing saved), `restart` (Keiko stopped while it was open),
    `superseded` (a newer session of the same feature opened), `refused` (left after
    a refusal on its last step), `failed` (an error) or `no_permission` (the member
    may not configure).
  - Where a session stopped: `step_key`, `step_index` (from 0), `steps_total`,
    `ms_on_step`, `refusals` (on that step), `last_refusal` (the error key) and
    `last_refusal_field`; never the value typed.
  - `duration_ms`.
- **Kept:** 400 days (`app/core/retention.py`). **Forget:** erased.
- **Since:** the deploy of the release that added it; nothing is backfilled.

### `events.interactions`

- **One document:** something someone asked for, in the writer's batch.
- **Types:** `command.invoked` (every application command: `command`, `source`,
  `is_admin`), `command.failed`, `feature.setup_opened` and `feature.manager_opened`
  (`source`), `setup.step_viewed`, `setup.step_completed` (`ms_on_step`, `choice`
  only for options the YAML lists), `setup.step_back`, `setup.validation_failed`
  (`step_key`, `validation`, `error_key`, `attempt_n`, and `tried`, private),
  `setup.required_missing`, `setup.completed`, `setup.discarded` and
  `setup.abandoned` (where and why, as on a run), `feature.commit_failed`,
  `form.clicked` (a form's control by its YAML key, never a value), `form.entered`,
  `component.clicked` (a control outside a form), `feature.tested`, `help.opened`,
  `help.list_opened`, `dashboard.opened` and `report.submitted`.
- **Kept:** 90 days (TTL on `ts`), then its counts only. **Forget:** erased.
- **Since:** the clicks, `tried` and the new `source` values since the release that
  added them; the rest since the events migration.

### `events.activity`

- **One document:** something a feature did, in the writer's batch: `link.blocked`
  (`host`, `mode`, `reason`, `link` private), `level.reached`, `messages.cleared`,
  `value.blocked_by_permission`, `guild.greeting_sent`; and Keiko's own, with
  `guild_id` null: `subscription.added`, `subscription.removed`,
  `subscription.renewed`, `subscription.failed` (`platform`, `kind`, `account_id`,
  `reason`; the name is `keiko.subscriptions`' account whose state holds that id),
  `job.finished`, `job.files_kept`, `invite.clicked`.
- **Kept:** 90 days (TTL on `ts`). **Forget:** erased.

### `analytics.counts`

- **One document:** a server's month, `_id` `<guild_id>|<YYYY-MM>`, with every
  event counted by day: `days.<dd>.<type with _ for .>|<cog>`, and per command
  `days.<dd>.<type>|<cog>|<command>`. It counts `value.delivered` too, which has no
  document.
- **Kept:** 400 days after its last update. **Forget:** erased.

### `analytics.keiko`

- **One document:** a counter summed over every server: `day:<YYYY-MM>` (every event
  by day), `commands:<YYYY-MM>` (each command's calls, failures, error types and
  latency buckets by day), and the tallies the catalog declares (`blocked:total`,
  `blocked:site:<host>`). The joins, the leaves and the features turned on of before
  the counters were counted in by `data/0019`.
- **Kept:** for good; it names no server, so Forget has nothing to erase.

### `analytics.lifetime`

- **One document:** a server's state its events add up to, `_id` the guild id:
  `joined_at`, `removed_at`, `last_value_at`, `greeting_sent_at`, `size_bucket`,
  `admins_count`, `totals.*` (`setups_completed`, `setups_discarded`, `errors`,
  `value_events`, `permission_failures`, `reports`) and per feature
  `features.<feature>.*` (`opened_at`, `completed_at`, `setup_attempts`,
  `setups_discarded`, `validation_failures`, `config_changes`, `paused_at`,
  `disabled_at`, `value_count`, `first_value_at`, `last_value_at`). The snapshot of
  `guild.removed` is read from it.
- **Kept:** 365 days after Keiko left the server. **Forget:** erased.

### `guild.settings`

- **One document:** a server, `_id` the guild id: `options` (`language`, `timezone`,
  `prefix`, `managers`) and `state`: `present` (Keiko is in it), `joined_at` (the
  last join, rewritten on a return), `left_at`, `owner_id`, `added_by` (who added
  Keiko, absent when unknown) and `name`; `created_at` is the first join.
- **Kept:** while Keiko is in the server, then 400 days after `left_at`. **Forget:** kept.
- **Since:** `added_by` and `name` since the release that records them, never
  backfilled.

### `guild.cogs`

- **One document:** a server's feature, `_id` `<guild_id>:<cog>`: `enabled` (the only
  answer to "is it on"; a pause sets it false, and Keiko leaving pauses every
  feature), `options` (what the form saved), `state`, `created_at`, `updated_at`,
  `updated_by`.
- **Kept:** the state of now, no history (the history is `events.changes`), erased with
  its server 400 days after Keiko left it. **Forget:** kept.

### `keiko.subscriptions`

- **One document:** an outside account Keiko follows, `_id` `twitch:<login>`,
  `youtube:<handle>` or `kick:<slug>`, with what Keiko learned in `state` (the
  platform's id of the account, the last live, the hub's confirmation). The servers
  that follow it are in `guild.cogs`; the events of a subscription are in
  `events.activity`.
- **Kept:** while Keiko follows the account. Names no server.

### `traces.runs`

- **One document:** a unit of work that failed, logged an error or took over 2
  seconds, or a form session that failed or lasted over 15 minutes: `trace_id`,
  `ts`, `name`, `source`, `guild_id`, `cog`, `user_id`, `session_id`, `result`,
  `duration_ms`, `lines`, `truncated`. A diagnosis of one run, never a count: the run
  log is `events.commands`.
- **Kept:** 30 days (TTL on `ts`). **Forget:** erased.

### The vocabularies an answer is read by

- **`source`**, where a run or an opening started (the catalog's `sources`): `slash`
  (a slash command, or anything unstamped), `greeting_button` (the greeting's buttons),
  `setup_dashboard` (/setup's dashboard), `help_button` (/ajuda's buttons; both help
  commands' before the run log), `commands_button` (/comandos' Configurar),
  `setup_option` (/configurar opened on a feature through its option),
  `expired_button` (opened again from an expired screen), `activation_button` (a
  feature's panel opened from its activation), `manager` (the feature's panel),
  `context_menu`, `message_action` (a routed button or select on a message), `prefix`
  (a prefix command), and the ones no person starts: `webhook`, `job`, `internal`.
- **`outcome`** and **`reason`**: on `events.commands`, above.
