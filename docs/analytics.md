# Analytics and observability reference

Keiko records four different things, and confusing them is what makes
instrumentation rot. This document maps each one to where it lives, and shows
how to add a metric to a new feature (usually: you do not have to).

| Kind | Question it answers | Where it lives | Retention | Lossy |
|---|---|---|---|---|
| **Operational** | Is the system healthy? | Prometheus → Grafana (`app/core/monitoring.py`) | Grafana's | yes |
| **Product analytics** | How do people use Keiko? | `events.activity`, `events.interactions`, `guild.analytics_*` (this document) | 90d raw, counters 13mo | **yes, by design** |
| **Changes** | Who changed what, when? | `events.changes` (`analytics.record`) | permanent | **no** |
| **Debug** | Why did it break? | `guild.logs` + the daily file on the logs channel | 30d hot, file 90d | yes |

Boundary rules:

- Latency, memory and gateway events are **operational**. They never become
  product events.
- Product analytics is **never a source of truth**. If an event is lost,
  nothing breaks.
- A change is **never batched** — it answers "who turned my feature off", so
  `record` writes it at once (in a thread when it is called on the loop) and a
  caller that must see it stored awaits `analytics.written()`.
- A traceback is debug. The **type** of the exception is a metric.

---

## 1. The one function handlers call

```python
from app.core import analytics

analytics.record(
    "link.blocked",
    guild_id=guild.id,
    cog=constants.BLOCK_LINKS_KEY,
    actor=analytics.actor("user", message.author.id),
    props={"host": verdict.host, "mode": mode, "reason": verdict.reason, "deleted": True},
)
```

`record(type, *, guild_id=None, cog=None, actor=None, props=None, session_id=None)`
never raises and never retries. It validates the type against
`app/analytics/catalog.yml`, drops any prop the catalog does not declare, strips
free text and builds one envelope (below). What it fills from the current trace:
the server, the cog, the trace id, the session, `props.source` for an event that
declares `source`, and the actor (`{"kind": <the catalog's actor>, "id": <the
trace's user, for a user>}`) when none is given. `analytics.actor(kind, id)`
names one: `user`, `bot` (Keiko itself, as when it pauses a feature on leaving a
server) or `job`.

The catalog's `collection` decides what happens next:

| `collection` | written | kept |
|---|---|---|
| `changes` | at once, by `record` (a thread of its own; `await analytics.written()` waits for it on the loop) | for good |
| `activity`, `interactions` | by the writer, in the batch `Analytics` (`app/core/jobs.py`) drains every few seconds | 90 days (TTL on `ts`) |
| `none` | no document | the writer's counts only |

Every event, document or not, goes to the queue and is counted by the writer.
`value.delivered` is the one `none` event: one per welcome, role or notice, a
count with no document (D2 of database PR 2).

Inside the form engine there is a shorter path that fills the session context
for you:

```python
self.emit_event("setup.step_viewed", interaction, step_key=..., step_action=...)
```

Inside a form nobody writes that call. `decide` (`app/forms/form/form.py`)
returns the events of each decision in `Decision.analytics`, and
`observability.emit` (`app/forms/discord/observability.py`) is the one
place that hands them to `analytics.record` with the server, the member, the
cog, the source and the session of the form. An engine handler names only what
is specific to it.

## 2. Where instrumentation lives

> **Instrumentation lives in the shared seams the engine already has. A command
> handler never calls the analytics service.**

| Seam | File | Events it produces |
|---|---|---|
| `observability.emit`, from `Decision.analytics` | `app/forms/discord/observability.py` | every `setup.*` and `feature.*_opened` event a form produces: `feature.setup_opened`, `feature.manager_opened`, `setup.step_viewed`, `setup.step_completed`, `setup.step_back`, `setup.validation_failed`, `setup.required_missing`, `setup.completed`, `setup.discarded`, `setup.abandoned` |
| `GenericCogFeature.commit` | `app/forms/features/feature.py` | every lifecycle change a form causes (see below) |
| `pause_features`, `change_setting` | `app/core/servers.py`, `app/commands/setup/service.py` | the changes made outside a form: Keiko pausing a server's features as it leaves (`actor.kind` `bot`), a server setting on the /setup settings screen |
| `run_feature_command` | `app/forms/discord/callbacks.py` | `command.invoked` from any entry button |
| `Events.on_interaction` / `on_guild_join` / `on_guild_remove` | `app/core/events.py` | `command.invoked`, `guild.joined`, `guild.removed` |
| `Errors.on_app_command_error` | `app/core/errors.py` | `command.failed`, with the command and the error type; the traceback stays in the error channel and the logs |
| `GreetingsView.send` | `app/commands/setup/service.py` | `guild.greeting_sent` |

The engine decides *which* event a decision produces (`Engine.show`,
`Engine.refuse`, `_on_back`, `_on_commit_succeeded`, `_back_to_opener`,
`on_expired` in `form.py`); the adapter decides *how* it is emitted, once,
after the session is stored. `ms_on_step` and the friction counters are
measured by the adapter (`Friction`), never by the engine, because the engine
has no clock.

A refused value is recorded as `setup.validation_failed`, its `validation` and
`error_key` the bare name of the error, kebab-case, without the copy path:
`youtuber-already-registered`, `streamer-not-found`, `invalid-date`,
`link-not-recognized`, the spelling every released version recorded. The copy
names the same error by its snake_case block
(`notifications_youtube_video.ui.errors.youtuber_already_registered`,
`errors.invalid_date`); `_recorded_error` in `app/forms/form/form.py` is the one
seam that spells the recorded name, so renaming a copy block never splits the
series the friction screen, the drop-off sessions (`failed_keys`) and the journey
read (`test_a_refusal_is_recorded_under_the_name_released_versions_recorded`
in `tests/forms/form/test_form.py` pins a sample).

### A lifecycle change is one event

Every state change of a feature passes through its commit, and
`LIFECYCLE_ANALYTICS_EVENTS` (`app/core/cogs.py`) maps the commit's lifecycle
key to the event it records, once, in `events.changes`:

| Lifecycle key | Event |
|---|---|
| `enabled` | `feature.enabled` |
| `edited` | `config.changed` |
| `paused` / `unpaused` | `feature.paused` / `feature.unpaused` |
| `disabled` | `feature.disabled` |
| `added` / `removed` | `feature.item_added` / `feature.item_removed` |

The same document is the product event and the history line: there is no audit
row beside it. The panel's History button reads one cog's changes
(`cogs.find_changes(guild_id, cog)`, newest first, at most
`EVENTS_HISTORY_READ_LIMIT`; its copy is `commands.records.history`), the log
inspection every feature's (`find_changes(guild_id)`, `commands.records.changes`),
and the /setup History the whole server's, its settings' included, in one query. Either History lists at most
`EVENTS_HISTORY_READ_LIMIT` (200) changes, the newest: an older change stays in
`events.changes`, kept for good, but no History shows it. A server setting changed on the /setup
settings screen is a `config.changed` with `cog: settings` and
`changed_keys: [<the key>]`. The history names each line by its lifecycle key
(`cogs.lifecycle_key(type)` → `commands.records.history.record.<key>`), and a change
whose actor is the bot reads "by the system".

## 3. Adding a metric to a new feature

**In most cases you do nothing.** A new YAML command inherits
`feature.setup_opened`, `setup.step_viewed`, `setup.validation_failed`,
`setup.required_missing`, `setup.step_back`, `setup.completed`,
`setup.discarded`, `config.changed`, the whole lifecycle and `command.invoked`,
because all of that lives in the engine. That is the test that the architecture
is right.

Work only exists when the feature delivers value in a way only it knows about:

1. Find the line where value is actually delivered — the `channel.send`, the
   `member.add_roles`, the `message.delete`.
2. Add one line: `analytics.record_value(guild.id, constants.MY_FEATURE_KEY)`.
   For a delivery Discord refused, `analytics.record_permission_failure(...)`.
3. If you genuinely need a new event, **add it to `app/analytics/catalog.yml`
   first**, with its `collection`: `changes` when someone changed something,
   `activity` when a command acted, `interactions` when someone asked for
   something (`docs/data-model.md`). `record` drops undeclared types, and the
   contract suite fails the build for a `record` that is not in the catalog —
   and for a catalog entry nobody records.
4. Run `make test`.

## 4. The catalog

`app/analytics/catalog.yml` is the single source of truth for event types,
their collection and their properties, and for the closed vocabulary of the
`source` prop (`sources`). Its schema is `Catalog` in `app/core/analytics.py`:
pydantic models with `extra="forbid"` at every level, so a misspelled field, a
field nothing reads or a value outside its vocabulary refuses the file instead
of being ignored. `catalog()` reads the file once through `strict_yaml` and every
reader gets the typed declarations (`events_catalog()`, `sources_catalog()`,
`value_events()`, `lifetime_snapshot()`). Each field's `description` in the schema
is its reference, generated into `docs/yaml-reference.html#catalog-yml`; the file
itself carries one comment line pointing to it.

```yaml
link.blocked:
  version: 1
  collection: activity
  description: A link the server's rules refuse was found in a message, deleted or not.
  recorded_in: app/commands/block_links/service.py — record_blocked_links
  actor: user
  props: [host, mode, reason, deleted, link, rule, match, channel_id]
  private_props: [link]
  counts_as_value: true
  tally: {name: blocked, by: host, label: site}
```

The layout follows the schema: the closed fields first, in the schema's order, then
each open block (`events`, and inside a `lifetime` the `when`, `inc`, `set`, `min`,
`max` and `removed_props` maps), each preceded by one `# open: <keys> -> <child>` line.

- `collection` — `changes`, `activity`, `interactions` or `none` (section 1).
  Retention is the collection's, enforced by its TTL index
  (`EVENTS_ACTIVITY_TTL_SECONDS`, `EVENTS_INTERACTIONS_TTL_SECONDS`; a change
  has none), so an event declares no retention of its own. Every event, document
  or not, is counted by the writer (`analytics.counts`, `analytics.keiko`) and
  advances the server's lifetime when a rule names it.
- `actor` — the kind `record` gives the actor when the call names none:
  `user`, `bot` or `job`.
- `props` — the props the event may carry. Anything else is dropped and counted
  in `analytics.stats()["undeclared_props"]`, visible in `/admin pipeline`. None is
  guaranteed present: the form engine and the lifecycle commits build their props
  at runtime, and a `source` outside `sources` becomes null and is dropped, so a
  reader of an event's props handles an absent one.
- `private_props` — props kept in the database and left out of the monthly archive
  (a blocked link's address); each must be one of `props`, on an event that writes a
  document.
- `counts_as_value` — the event is a feature doing its job: the writer advances the
  lifetime's value fields with it (`VALUE_RULE` in `app/core/analytics_writer.py`:
  `value_count`, `first_value_at`, `last_value_at`, `totals.value_events`), and the
  reports count it as delivered value (`value.delivered`, `link.blocked`). Those
  fields are the lifetime document's own shape (an index and the quiet-server query
  read `last_value_at`), so the rule stays in the writer and a value event writes no
  `lifetime` block: the schema refuses both on one event.
- `tally` — `{name, by, label}`: the writer adds the event to Keiko's own
  `{name}:total` and `{name}:{label}:{value of by}` counters (`blocked:site:{host}`);
  `by` is one of the event's `props`.
- `lifetime` — how the writer advances the server's lifetime with the event:
  `inc`, `set`, `min` and `max` name the fields (`{feature}` is the event's cog,
  `$ts` its time), `when` the props it must carry, `counts_admin` keeps its admin in
  `admins_count`, and `removed_props` names the `guild.removed` prop that reports a field
  the block writes (a count for an `inc`, whether it is set otherwise):

  ```yaml
  lifetime:
    # open: props of the event -> the value each must equal
    when: {channel_found: true}
    # open: lifetime paths -> $ts or null
    set: {greeting_sent_at: $ts}
    # open: guild.removed props -> a path this block writes
    removed_props: {greeting_sent: greeting_sent_at}
  ```
- `scope` — `server` (the default) or `keiko`: a `keiko` event is about Keiko itself
  and names no server, whatever the trace's (`keiko.settings_changed`, written when an
  operator changes Keiko's presence or its operator ids); with no server it writes no
  `lifetime`.

### The envelope

`_build_envelope` wraps the props the catalog allows in the same fields for
every event, in every collection:

```
{_id, ts, type, guild_id, cog, actor: {kind, id}, trace_id, session_id, props, v}
```

`ts` is UTC, `type` the catalog's name, `guild_id` text or `None`, `cog` the
feature (or `settings`) or `None`, `trace_id` the trace that recorded it (the
same id the log lines carry), `session_id` the form session or the trace, and
`v` the event's catalog `version`. Nothing else: the random `event_id`, `env`
and `app_version` of the first envelope are gone, since the trace id and the
deploy tag answer what they answered.

`version` versions an event's **props**: it moves when a prop is added, removed
or changes meaning.

## 5. Storage

The events live in the `events` database (`app/data/events/`, one module per
collection, every function taking the server, the cog and the types as
parameters); every number derived from them lives in the `analytics` database,
and only the writer (`app/core/analytics_writer.py`) writes it. Every index is
declared by the migrations in `app/migrations/schema/` (`docs/migrations.md`):

| Collection | Shape | Retention |
|---|---|---|
| `events.changes` | one document per change; indexes `{guild_id, -ts}`, `{guild_id, cog, -ts}`, `{guild_id, cog, type, -ts}` | kept |
| `events.activity` | one document per thing a command did (`link.blocked`, `value.blocked_by_permission`, `guild.greeting_sent`); indexes `{guild_id, -ts}`, `{guild_id, cog, -ts}`, `{guild_id, cog, actor.id, -ts}`, `{type, -ts}` | TTL 90 days on `ts`; each month also goes out as a file (below) |
| `events.interactions` | one document per thing someone asked for (commands, failures, setups and their steps, help, dashboard, reports); indexes `{guild_id, -ts}`, `{type, -ts}`, `{type, cog, -ts}`, `{session_id, ts}` | TTL 90 days on `ts`; each month also goes out as a file |
| `analytics.counts` | `{_id: "{guild}\|YYYY-MM", guild_id, month, days: {dd: {metric: n}}}`, every event of a server counted by day | TTL 400 days on `updated_at` |
| `analytics.lifetime` | `{_id: guild_id, ...}`, the state a server's events add up to, plus its current size | TTL 365 days **after** `removed_at` |
| `analytics.keiko` | Keiko's own counters, every server summed: `day:YYYY-MM`, `commands:YYYY-MM`, `blocked:total`, `blocked:site:{host}` | kept; they name no server and no member |
| `traces.runs` | one document per trace that failed, logged an error or was slow: an ObjectId `_id` (a trace id is six hex characters and can repeat inside 30 days), the `trace_id` as a field; index `{guild_id, -ts}` | TTL 30 days on `ts` |
| `guild.analytics_archives` | one document per month already posted as a file: `_id` the month (`2026-09`), `posted_at`, `events`, `files` | kept, twelve a year |

The reason `value.delivered` has no document is the free tier. A delivery event
per welcome message at a thousand guilds is hundreds of thousands of documents a
month; as a counter it is twelve documents per guild per year. Nobody needs the
document of the forty-thousandth welcome message — they need the count.

Every read of an event collection sends its limit to Mongo: a history reads at
most `EVENTS_HISTORY_READ_LIMIT`, the /admin guild timeline
`ANALYTICS_TIMELINE_READ_LIMIT` from each collection, and a report the newest
`ANALYTICS_REPORT_READ_LIMIT` events of its type. Counts by type, by site or by
member are aggregations (`count_by_field`), never a read of
every document.

`metric_key` replaces dots in an event name (`value.delivered|welcome_messages`
becomes `value_delivered|welcome_messages`) because Mongo reads a dot in an update
path as nesting. An event that carries `command` is also counted as
`type|cog|command` (`command_invoked||help` when it has no cog).

`analytics.keiko` holds, per month, `day:YYYY-MM` (`days.dd.metric`, every server
summed) and `commands:YYYY-MM` (`days.dd.{command}.{invoked, failed,
errors.{error_type}, ms.{bucket}}`); the latency bucket comes from the trace that
closes a command, by the edges `Commands.COMMAND_LATENCY_EDGES_MS`.

The lifetime is what every dashboard reads, so a screen costs one document
instead of a collection scan. It is also the frozen snapshot `guild.removed`
reports — which is why that event is emitted **before**
`remove_all_cache_by_guild` runs in `on_guild_remove`. Each event's `lifetime`
block in the catalog declares how it advances it, and a block may carry `when`, the
props an event must have: only a `guild.greeting_sent` with `channel_found: true` stamps
`greeting_sent_at`, while the event itself is stored either way.
`feature.enabled` clears `disabled_at` and `paused_at`, so a feature turned off
and on again is active again. The admins a server had are kept once each, up to
`Commands.ANALYTICS_LIFETIME_ADMINS_MAX`, and counted in `admins_count`.

### The current size of a guild

`guild.joined` carries the size bucket of the day Keiko joined, and the lifetime
kept none, so no report could compare large servers with small ones. Once a day
(`Analytics.measure_guild_sizes`, `app/core/jobs.py`, at
`ANALYTICS_ARCHIVE_HOUR:ANALYTICS_ARCHIVE_MINUTE` UTC) every guild Keiko is in
that has a lifetime gets `size_bucket` (the same `bucket_size` vocabulary as
`guild.joined`: `<50`, `50-500`, `500-5k`, `5k+`) and `size_measured_at` on it,
in one bulk write off the loop (`analytics_writer.record_guild_sizes`). It is a measurement, not an event: nothing goes
to the event collections or the queue, and the lifetime is written through the same
`lifetime_operation` the writer uses, with `upsert=False`. It never creates a
lifetime: a lifetime is still born from a guild's first event, so the reports keep
counting the guilds they counted, and a guild `/admin forget` erased stays
erased. A guild whose member count Discord does not report is left as it was.

### The monthly archive

Activity and interactions live 90 days; after that only the daily counters
remain, so a funnel could not be rebuilt once its month was gone. Changes are
kept for good, so they are not archived. The `Analytics` cog
(`Analytics.archive_months`, `app/core/logs_archive.py`) runs a pass every day at the
same hour and posts, oldest first, every complete month no pass has posted whose
first day the raw events still reach (`logs_archive.months_to_archive`: a month that
started less than `EVENTS_INTERACTIONS_TTL_SECONDS` ago), on the logs files
channel, where the daily log export goes: one message in Keiko's voice
(`texts.admin_logs.monthly_events`) with the file attached, then marks the
month in `analytics_archives`. A day the bot was down, a pass that failed, or a
month that failed alone (it never holds the months after it) is caught up by the
next pass while the month's first day is inside the 90 days; a month that
started earlier has already lost its first events and is left. A month without
events posts nothing.

A month goes out at least once, not exactly once: when a pass fails after a file
went out (a later part refused, or the month's mark not written), the next pass
posts the whole month again. Both copies hold the same events, but each hashes
the sessions under its own key (below), so read one copy, never the two together.

Keiko keeps for good only what names no server and no member; anything that
does keeps a TTL. So the archive leaves without identity
(`archive.without_identity`): of each activity and interaction, merged oldest
first, it keeps `_id`, `ts`, `type`, `cog`, the actor's `kind` (never its id),
`session_id` (hashed, see below), `props` and `v`
(`Commands.ANALYTICS_ARCHIVE_FIELDS`), and drops `guild_id`, `trace_id` and any
other field, so a Discord id added to the envelope later (a channel, a message,
an interaction, an owner) never reaches the file; it also drops every property
whose name ends in `_id` and every property the catalog lists in `private_props` (a
blocked link's address). The catalog declares no property that names a person
or a server: they are closed vocabularies (step keys, error keys, sources,
commands, a chosen option), buckets (size, duration), counts, booleans and YAML
keys. The step, the buckets and the counts stay, so a funnel is rebuilt from the
file as it was from the collection, only without telling servers apart.

The session id leaves only as a keyed hash: the daily log exports on the same
channel carry the stored one next to the guild and user ids, so the archive
writes `blake2b(session_id, key, digest_size=8)` instead, under a key drawn for
each monthly pass (`secrets.token_bytes`) and never stored. A session still
groups its events inside a month's file, but no line matches a stored session id
or another pass's hash. The time stays exact, so a line can still be matched by
`ts` to the log export of its day while that export is kept; the logs files
channel keeps an export 90 days (see the debug logs below), so that join closes
too, and every month the archive keeps past that window has nothing left to be
joined to.

Though it names no one, the file is sealed to the age public key the daily
backup uses too (`logs_archive.seal`, SSM `/keiko/backup/age_public_key`,
`BACKUP_AGE_PUBLIC_KEY` locally), and only the private key, which the bot never
holds, opens it. Without a valid public key nothing is read or posted, the log
channel says why, and every month still inside the 90 days is posted by the
first pass after the key exists.

The file is `keiko_events_<YYYY-MM>.jsonl.gz.age`: gzipped relaxed Extended
JSON Lines, one event per line, oldest first, with its `_id`, its `ts` as a date
and its catalog version `v`, so each line is read by the version it was emitted
with. The logs tool ingests only `.log` and `.jsonl.gz` from that channel, so it
never takes the archive for log records. A month over the channel's upload limit
once sealed (`logs_archive.plaintext_limit`) is split in halves of the month, as many
times as it takes, into `keiko_events_<YYYY-MM>_<n>-of-<total>.jsonl.gz.age`.

To work on a month again, open it and restore it next to the live data, then
point the reports at the copy:

```bash
age -d -i key.txt keiko_events_2026-09.jsonl.gz.age | gunzip | mongoimport --db keiko_archive --collection interactions
```

### Redis

The writer writes no Redis key. No feature counts in Redis either: command calls and
errors are `command.invoked` and `command.failed`, counted in `analytics.keiko`.

### Keiko's own block links record

Every blocked link is one `link.blocked` activity (at most
`BLOCK_LINKS_EVENTS_MAX_PER_MESSAGE` per message), carrying `host`, `link`,
`rule`, `mode`, `reason`, `match`, `deleted` and `channel_id`, and the member who
sent it as the actor. The panel's records list reads them newest first (one
member's through `{guild_id, cog, actor.id, -ts}`); the Stats count the last 90
days' sites and members with an aggregation, and a site or a member older than
that is no longer named (D5 of database PR 2). Disabling the feature deletes the
server's block links activity.

Each `link.blocked` also adds one to `analytics.keiko` `blocked:total` and to
`blocked:site:{host}` (`{_id, host, blocked}`), written by the writer from the
event's `tally`. It names no server and no member, so it is kept for good. A
site is the full host as it was blocked (`www.` dropped, subdomains kept), never a
path or a link. "Which links Keiko blocks most" is
`find({"host": {"$exists": true}}).sort("blocked", -1)`. A server's own all-time
total is its lifetime's `features.block_links.value_count`; per site and per
member only the records of the last 90 days remain.

### The runs worth reading again

`trace.keep_run`, a trace sink, queues a closed trace that failed, logged an error
or took longer than `Commands.TRACE_RUNS_SLOW_MS`, unless another trace superseded
it, and the latency of the trace that closes a command. `journey.finalize` does the
same for a form session that failed or outlasted
`Commands.TRACE_RUNS_SLOW_SESSION_MS`. The 5 s flush writes them with the events
(`analytics_writer.persist_runs`): the run to `traces.runs` with its bounded lines, the
latency to `analytics.keiko`.

## 6. Privacy

Never collected, as a hard rule: message content, full URLs, any value typed
into a modal, file names, birthday dates, tokens, tracebacks, channel or user
names.

The rule is **structural, not a checklist**: the engine reports a step by its
`step_key` and `step_action`, both closed vocabularies that come from the YAML,
and never the answer. `step_action` is the step's `type`, except that a `list`
step is recorded as `composition`, the name every released version recorded
(`_recorded_action` in `app/forms/form/form.py`), so its series stays one. `analytics.records_raw_choice(step_action)` is the only
gate through which a chosen value may be recorded, and it only opens for steps
whose options are written in the YAML.

`tests/behavioral/scenarios/test_analytics_funnel_flow.py` types a secret into
a real flow and asserts it appears in no event. That makes the privacy rule
executable instead of documented.

`/admin forget <guild_id>` erases every analytics record of a guild
(`admin.forget_guild`): its events (`events.*`, and the raw events, audit rows and
block records of before), its counts and lifetime (and the buckets and profile of
before) and its runs. It writes what the queue still holds first (the events, the
closed traces, the changes being written) and erases it with the rest, so the next
flush brings nothing of the guild back. The monthly
events archive holds nothing to erase, since it names no guild; the daily log
export does, and a file already posted is out of its reach until the logs files
channel deletes it, 90 days after it was posted.

## 7. Failure and kill switch

| Situation | What happens |
|---|---|
| Mongo down | the batch is dropped, a warning is logged, commands keep working |
| Redis down | counters are skipped, dashboards fall back to Mongo |
| Queue full | the newest event is dropped and counted |
| Event not in the catalog | dropped and counted |
| Exception inside `record` | swallowed at the boundary, never propagates |
| Mongo down when a change is written | the change is lost, counted in `change_failures` and logged as a warning; the command goes on |
| Bot stops: a deploy's SIGTERM, `/admin shutdown`, a run that fails | both queues are written before the process ends (`run` in `app/bot.py`); a start Discord refused writes them again after its five-minute wait, unless a SIGTERM ends the wait first |
| SIGKILL, an OOM kill or a hard crash of the interpreter | up to a few seconds of queued events are lost, by design |

`ANALYTICS_ENABLED=false` turns `record` into a no-op without a deploy, except for a
change: `events.changes` is the only history a server has, so a `collection: changes`
event is still written, and only the queue and the journey go quiet
(`tests/behavioral/regressions/test_analytics.py`).
`/admin pipeline` shows emitted, flushed, dropped, unknown and queue depth.

---

# Operational metrics: is it up, is it late, which release

`PrometheusCog` (`app/core/monitoring.py`) serves the default Prometheus
registry on port 8000 once the bot is ready, so a metric defined anywhere in the
process is scraped. Keiko's own:

| Metric | Labels | Recorded by |
|---|---|---|
| `keiko_event_loop_lag_seconds` (a histogram, buckets `Commands.HEARTBEAT_LAG_BUCKETS`) | `le` | every heartbeat tick, `metrics.record_loop_lag` |
| `keiko_build_info` | `version` | the heartbeat cog when it loads, `metrics.record_build_info` |
| `keiko_interactions_total` | `outcome` (`in_time`, `deferred`, `failed`), `code` (Discord's error code, such as `10062` or `40060`, or empty) | the form adapter (`open_feature`, `handle`, a click on a lost session), `run_feature_command` (a feature a button opens) and `Errors.on_app_command_error` |
| `keiko_webhook_refusals_total` | `route` (the URL rule, never the path a request typed), `status` (the 4xx it was answered with) | the refusal hook of `app/integrations/http.py` |
| `keiko_dependency_latency_seconds` (a histogram, buckets `Dependencies.LATENCY_BUCKETS`) | `dependency` (one of `Dependencies.NAMES`: `mongo`, `redis`, `discord`, `twitch`, `youtube`, `reminders`, `notion`, `translate`, `stream_elements`, `kick`) | every call, answered or not: the shared HTTP client (`app/integrations/__init__.py`) for the HTTP services, `MongoLatency` (a pymongo command listener on the async Mongo client) and `TimedRedis` with its `TimedPipeline`, one call per round trip (`app/__init__.py`), `discord_latency` (the aiohttp trace discord.py sends its requests through, `app/bot.py`), and `metrics.timed("translate")` around the language detection, which brings its own HTTP client |
| `keiko_form_*` | see `observability.py` | the form adapter |
| `keiko_interaction_first_answer_age_seconds` (a histogram, buckets `Dependencies.FIRST_ANSWER_AGE_BUCKETS`) | `kind` (`command`, `component`, `modal`, `other`) | the form adapter's first answer (`Answering.first`), once it came back from Discord: how much of Discord's three seconds the interaction had used, measured from its snowflake time (`interaction.created_at`) |
| `keiko_interaction_discord_requests` (a histogram, buckets `Dependencies.INTERACTION_REQUESTS_BUCKETS`) | `route` (`Dependencies.DISCORD_ROUTES`: `callback`, `original_get`, `followup_send`, `followup_edit`, `followup_delete`, `channel_send`, `attachments_refresh`, else `other`; read from the method and the path's shape, never an id) | `metrics.counting_discord_requests` around each form interaction (`open_feature`, a click), fed by `discord_latency`; every route is observed once per interaction, 0 when unused, so `_sum / _count` reads requests per interaction |
| `keiko_held_entries` (a gauge read at every scrape) | `structure` (`form_sessions`, `journeys`, `settings_cache`, `images`, `analytics_queue`, `debug_logs_queue`, `discord_messages`, `discord_members`, `recent_members`) | `watch_held_entries` in `app/core/monitoring.py`, when the heartbeat cog loads; a count that cannot be read is NaN |

The two interaction probes read, per route, the requests one interaction sends,
`sum by (route) (rate(keiko_interaction_discord_requests_sum[1h])) / sum by (route) (rate(keiko_interaction_discord_requests_count[1h]))`,
and the share of first answers that came back after two seconds,
`1 - sum(rate(keiko_interaction_first_answer_age_seconds_bucket{le="2.0"}[1h])) / sum(rate(keiko_interaction_first_answer_age_seconds_count[1h]))`.

`PrometheusCog` adds the library's own, among them `discord_connected{shard}` (1
while the gateway is up) and `discord_event_on_interaction_total{shard,
interaction, command}`, every interaction the gateway delivered: slash commands,
context menus, buttons, selects, modals and autocomplete.

**No label is ever a guild or a user id.** A label takes one series per value, so
an id is both a privacy leak and an unbounded number of series; every label above
is a closed list (`tests/test_metrics.py`, `tests/test_outside_calls.py`).
`app/core/metrics.py` is the
generic home for what every layer records, so a cog never imports the form
adapter to record a number. A dependency outside `Dependencies.NAMES` is refused
before the call is sent, so a typo cannot open a new series.

Every call an integration makes waits at most `Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS`
to connect and `Dependencies.HTTP_READ_TIMEOUT_SECONDS` between two reads, unless the
call names its own (YouTube's and StreamElements' shorter ones); the language detection
brings its own client and keeps its 5 s (`Dependencies.LANGUAGE_DETECTION_TIMEOUT_SECONDS`).
Two `requests` calls stay outside the shared client on purpose, with their own bounds:
the heartbeat's ping and the welcome's picture downloads (`OWN_REQUESTS` in
`tests/test_outside_calls.py` names them and why). The Mongo clients give up after
`DBConfigs.MONGO_SERVER_SELECTION_TIMEOUT_SECONDS` without a server, and a read after
`DBConfigs.MONGO_SOCKET_TIMEOUT_SECONDS`; only the boot's first ping asks again, for up
to `DBConfigs.MONGO_BOOT_WAIT_SECONDS`, so a deploy that starts during a primary
election waits for it as it did before. A secret never travels in a URL: Twitch's
client secret goes in the body of the token request and the YouTube key in the
`X-Goog-Api-Key` header (`tests/test_outside_calls.py`).

Each interaction is counted once: a form command when it opens (a command that
raises is counted by the error handler instead), a feature a `/setup` or greeting
button opens when it raises (`run_feature_command`, which has no error handler
behind it), a click when it ends (`failed` when an effect raised, or anything
else, with the code Discord answered). The 1.5 second clock that defers a late
answer decides `deferred`, or `failed` when Discord refused the deferral itself.

## Alerts to create in Grafana

Nothing in the repository creates them; these are the expressions, with a first
threshold to tune against real traffic:

| Alert | Expression | For | What it means |
|---|---|---|---|
| Interactions failing | `sum(rate(keiko_interactions_total{outcome="failed"}[15m])) / sum(rate(discord_event_on_interaction_total{interaction!="autocomplete"}[15m])) > 0.05` | 15m | more than one interaction in twenty failed; the code label says why (`10062`: answered too late, `40060`: answered twice) |
| Event loop late | `sum(increase(keiko_event_loop_lag_seconds_count[10m])) - sum(increase(keiko_event_loop_lag_seconds_bucket{le="5.0"}[10m])) > 0` | 0m | a heartbeat tick woke up more than five seconds after its time in the last ten minutes: something blocked the loop |
| Gateway down | `max(discord_connected) == 0` | 5m | the process is up but not connected to Discord |
| Webhook sender refused | `sum by (route) (increase(keiko_webhook_refusals_total{status=~"40[13]"}[1h])) > 0` | 0m | a request was refused for its signature or its credentials in the last hour: one forged request, or a secret that no longer matches, which stops every real notice of that route without a word |
| Webhook refusal flood | `sum by (route, status) (increase(keiko_webhook_refusals_total[15m])) > 20` | 0m | a route refusing in bulk: someone is flooding it |
| Memory near the limit | `max(process_resident_memory_bytes) > 1.29e9` | 15m | the process uses 80% of the container's 1536 MiB; the deploy's limit kills it at 100% |
| Memory growing | `deriv(process_resident_memory_bytes[6h]) * 86400 > 10e6` | 6h | the process gained more than 10 MB a day for six hours; `keiko_held_entries` says which structure grows, or none does and the growth is outside Python's objects |
| Dependency slow | `histogram_quantile(0.95, sum by (le, dependency) (rate(keiko_dependency_latency_seconds_bucket[10m]))) > 5 and sum by (dependency) (rate(keiko_dependency_latency_seconds_count[10m])) > 0.02` | 10m | one call in twenty to one dependency took more than five seconds for ten minutes: it is on its way to its timeout, and every feature behind it with it; the `dependency` label names which, and the second half keeps a dependency called a few times an hour from paging on one slow call |

`discord_event_on_interaction_total` without autocomplete is the denominator:
it counts every interaction Discord delivered, whatever handled it, and an
autocomplete is never answered by anything that counts a failure, so leaving it
in would only dilute the ratio. `keiko_interactions_total` counts what the form
adapter, the buttons that open a feature and the command error handler saw, so
the ratio reads as "of everything people clicked or typed, how much failed". The
two counters reset together when the process restarts, so `rate()` keeps the
ratio honest across deploys. When the process itself is gone there is nothing
left to scrape: that is the heartbeat monitor's job, not Grafana's.

The two refusal alerts answer different questions. Twitch, YouTube and the
reminders API send a handful of requests an hour, so a secret that stopped
matching never reaches twenty refusals in fifteen minutes: the first alert fires
on a single 401 or 403, because before this release each of those posted an
error to the channel, and now nothing else would say the notices stopped. The
flood alert is for the other case, a stranger sending garbage.

The lag is a histogram because a gauge keeps only the last tick: after a freeze,
discord.py runs the missed ticks back to back until it is on schedule again, so
a second later the gauge reads an on-time tick and the freeze is gone. The
histogram keeps every tick, and the alert asks whether any tick in the window
was more than five seconds late (`le="5.0"` is how the client names that bucket).

## The heartbeat

The `Heartbeat` cog (`app/core/monitoring.py`) ticks every `Commands.HEARTBEAT_SECONDS`. Each tick is
counted with how late it woke up against the time it was scheduled for, the loop
lag a blocked event loop shows first, then pings `HEARTBEAT_URL` through
`app.core.threads.to_thread`. A monitor that stops hearing the ping is how a stopped,
frozen or disconnected bot gets noticed: a frozen loop never runs the tick, and
while the gateway is down (`on_disconnect`, until `on_ready` or `on_resumed`) the
tick records the lag and skips the ping.

The lag is read against the schedule, not against the previous tick. discord.py
anchors a relative loop to its schedule: during a tick, `next_iteration` is this
tick's time plus the interval, and a late tick does not move the next one. So
`now - (next_iteration - interval)` is how late this tick is, while the gap
between two ticks minus the interval is only how much later it is than the last
one, which reads zero for a loop that is always three seconds behind.

`HEARTBEAT_URL` is optional: empty turns the ping off (the local default), and in
production it is the SSM parameter `/keiko/heartbeat/url`, read without failing
the boot when it was never created or the bot may not read it. A failed ping is a
warning under a silent trace: stored in `guild.logs`, never posted, and it names
the error type only, because the URL carries the monitor's token. For the same
reason `urllib3` logs at INFO at most (`app/logger.py`): at DEBUG it writes every
request line, path included, and `DEBUG=true` sends DEBUG records to the log file
uploaded to Discord every day.

## The release

`app_version()` (`app/config.py`) reads `APP_VERSION`, which the deploy sets to
the release tag, and is the one place that does; it reads `dev` anywhere else.
The version is on every analytics envelope, every `guild.logs` document, the
`Version` field of every trace and journey message, the startup message, and
`keiko_build_info`.

---

# Debug logs: queryable, and older than the container

The Discord channels render logs for a person to read, and rendering costs
information: `format_traceback_message` keeps the last 15 frames and 3000
characters, so the frame that actually explains a failure is often the one that
was cut. The log file kept everything and then deleted it — the container has no
volume, so a deploy takes the current day with it.

Three pieces close that:

| Piece | Where | Holds |
|---|---|---|
| `StoredLogsHandler` | `app/logger.py` | every record, into a queue |
| `guild.logs` | Mongo, 30-day TTL | the hot window, with the full traceback |
| daily `.jsonl.gz` | the logs files channel, 90 days | the archive, one file per day |

The daily files carry guild, user and session ids, so the channel keeps them 90
days (`Commands.DAILY_LOGS_RETENTION_DAYS`), and the `keiko_log.log` text
files the rotating handler posts beside them as well: once a day, right after the
backup, `Analytics.post_daily_backup` deletes the bot's own files there past their kind's age
(`logs_archive.delete_old_files`; the kinds, the names and the cap per pass are in
"What the logs files channel keeps", `docs/releasing.md`).

Every document names the release that wrote it (`app_version`), so a line from
before a deploy and one from after it never read alike. `scripts/keiko/logs`
indexes the same column; its schema version moved to 3, so a local index built
before is rebuilt from the channel on the next `sync`.

## Everything on the timeline travels through `logging`

`TraceFoldingHandler` (`app/logger.py`) turns log records into timeline lines,
and `DiscordLogsHandler` suppresses the separate embed while a trace is open. So
a `logger.info` inside a trace becomes a line *and* reaches the daily file and
`guild.logs` from one call.

Writing straight to `trace.add()` skips that bus. It did, for command
invocation, and the result was `guild.logs` holding boot records and nothing
about the commands people ran. `trace_scope(..., opening=...)` is the supported
way to open a trace with a first line: it logs once, when the trace is created,
so a nested scope cannot repeat it.

## What is localized on the admin surfaces, and what is not

Declared exception, with a boundary, because the two halves were decided a turn
apart and the inconsistency was the real problem:

- **A sentence in Keiko's voice is localized.** The daily export message
  ("Here is my structured log for…") lives in `app/languages/texts.yml` and is
  resolved through `ml()`. It reads like Keiko talking, so it follows every rule
  that applies to Keiko talking, in both locales.
- **A structural label is English, in Python.** `TraceTitles.OUTCOME_LABELS`,
  and the embed field names beside them — `User`, `Guild`, `Duration`,
  `Interaction ID` — are a taxonomy for whoever is on call, not copy. They have
  always been hardcoded here; adding a locale file for them would localize half
  of one embed and leave the other half in English.

`docs/form-configuration.md` §7 lists user-facing strings in Python as a
documented exception. This is one, named and bounded rather than inherited by
analogy — and it is no longer only described here: the carve-out now lives in
`.claude/skills/keiko-writing-style/SKILL.md` ("Where these rules do NOT apply"),
which names the two surfaces it covers, the `/admin` commands and the log
channels, and says everything else stays under the full rules. That is where the
boundary moves if it ever moves again; this section explains why it exists.

## What the log channel calls an event

`TraceTitles` (`app/constants.py`) maps an event to one emoji and one label.
What happened wins; where it came from is the fallback. The same kind of event
always renders the same way, which is the point.

Deliberately separate from `commands.responses.*`: that copy is shipped in
two locales and read by server admins, this one is read by whoever is on call,
and the two are free to move independently.

## What reaches the channel, and what only reaches the file

The handlers hang off the **root** logger, so every library in the process
writes into them. That is deliberate for storage — a gateway stall or a driver
timeout has to stay queryable — and wrong for Discord, where the channel is read
by a person asking what Keiko did.

`is_foreign` (`app/logger.py`) draws that line by origin: a record whose code
lives under `app/` is Keiko's, anything else is a library talking about itself.
It stays in `guild.logs` and the daily archive; it does not become an embed.

The cost of not having it was concrete. The webhook API is a development server
bound to `0.0.0.0` and `werkzeug` logs at ERROR, so a port scanner sending TLS
bytes to a plain HTTP port produced 984 error embeds — 467 in one day — and the
bot rate-limited itself posting them, 1790 times on that channel in three days.
A stranger on the internet could degrade Keiko by sending it garbage.

> The scanner is still reaching the port. Closing it is an infrastructure
> change, not a code one: bind the API to localhost behind a proxy, or close
> 5000 in the VPS panel. Filtering only stops it from costing the bot anything.

## Never block the event loop

Everything runs on one loop: the gateway heartbeat, every interaction, every
listener, every job. `requests`, the sync pymongo client and `time.sleep` are
synchronous, so a coroutine that reaches them directly stops the bot — and Discord gives an
interaction three seconds, so a blocking call between the click and the
acknowledgement is a failed interaction the person sees.

Mongo is reached only through the async repositories of `app/data/`, awaited on the
loop; the sync pymongo client stays in `app/migrations/` (which runs before the loop)
and the scripts, and the loop test refuses it anywhere else in `app/`, and a repository
call left unawaited. A thread job that cannot be a coroutine (the daily backup and the
archives, the YouTube hub calls, the settings cache's fallback read, a Flask webhook)
waits on a repository through the client's loop with `app.data.wait` or
`app.data.iterate`. `app.core.threads.to_thread` stays the way through for `requests`, Redis and
the other synchronous calls, and `app/forms/` never reaches them at all
(`tests/forms/test_boundary.py` refuses `requests`, `pymongo` and `time.sleep` there). Production had
52 `heartbeat blocked for more than 20 seconds` warnings in a day, every
traceback ending in a `find_one` reached from `on_message`, and a `10062 Unknown
interaction` on a guild whose youtuber had just been saved by two blocking
`requests.post` calls.

The rest of `app/` is held to the same line call by call:
`tests/behavioral/regressions/test_event_loop_is_never_blocked.py` reads every coroutine and fails on a direct
call to a blocking function — `requests`, the Redis client,
`time.sleep`, the language detection, and every synchronous function of `app/`
that reaches one of them, through its imports, `self`, a nested def, a client the
bot holds, or a name that holds one (a local, a module alias, a `functools.partial`,
a function that only returns a collection). It cannot see `open`, `subprocess`, an
inherited method or a blocking function handed to a synchronous helper; its docstring
keeps that list. A call that has to stay would be listed in its `ALLOWED` with its
reason; the list is empty since the async data layer, and an entry that no longer
matches anything fails too, so it only shrinks.

The calls a thread takes run on Keiko's own pool, not asyncio's: `DiscordBot.setup_hook`
calls `app.core.threads.install` before any cog loads, and `app.core.threads.to_thread`
hands every call to `Dependencies.BLOCKING_IO_THREADS` threads named `keiko-io`
(asyncio's own has five on the 1 vCPU the bot runs on, and the Twitch waits sleep in
them). The loop's own work, the host name lookup and the TLS handshake of every new
Mongo connection and every Discord request, runs on `Dependencies.LOOP_IO_THREADS`
threads of its own named `keiko-loop`, the loop's default executor: a thread job
waiting on Mongo through `app.data.wait` holds a `keiko-io` thread until the loop
answers, and with both on one pool a burst of such jobs left no thread for the lookups
their reads waited for, so every read hung for good
(`tests/behavioral/regressions/test_cache_and_data.py`,
which also refuses `asyncio.to_thread` and `run_in_executor` anywhere else in `app/`).
`app.data.wait` gives up after `DBConfigs.MONGO_THREAD_WAIT_SECONDS` with a
`TimeoutError`, cancelling the read, so no thread waits forever on a loop that is
gone. Closing the loop drops
the calls still queued and waits for none under way: `asyncio.run` would otherwise join
the pool for up to five minutes, and a stop has thirty seconds before Docker kills the
process and the queues `run` writes after the loop are lost
(`tests/behavioral/contracts/test_graceful_stop.py`). The flushes run on the loop:
closing the bot unloads the Analytics cog, which gives a flush writing its batch up to
`Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` to end before its last flush; then the pool
calls under way get as long again to end, waited on off the loop, the changes the loop
is writing (`analytics.written`) as long again, and only then the log writer and the
Mongo client close; what is logged after the loop is gone is written by `run` on a loop
and a client of its own, bound with `app.data.bind_loop` so a thread job reads through it (`tests/behavioral/contracts/test_graceful_stop.py`). What a thread is handed never walks
Discord's cache, which the loop changes as servers and channels come and go: `/admin
overview` counts servers, members and channels on the loop and hands over only its Mongo,
Redis and Twitch reads.

## Why not `analytics.record`

Because the catalog drops undeclared events and `sanitize_props` strips free
text — and a log message and a traceback *are* free text. The two share the
rails (a bounded queue drained by `AnalyticsCog`) and nothing else.

## The rule that is easy to break

Nothing in `app/core/debug_logs.py` or its callers may call `logger.*`. The
sink runs underneath `logging`: a warning about a failed write is itself a
write, which fails, and warns again. `flush(on_error=...)` hands the exception
back instead, and `report_flush_failure` prints to stderr — outside the logging
tree, where it cannot feed itself. `test_debug_logs.py` pins this.

## Reading them

Inside 30 days, query `guild.logs` directly; `session_id` returns every line of
one interaction. Older than that, up to 90 days, the daily files are the source,
and `python -m scripts.keiko logs sync` indexes them into a local SQLite with
full-text search (the channel holds nothing older, so `sync` finds nothing older;
what a local index already read stays on that machine):

```bash
python -m scripts.keiko logs sync --incremental   # index new daily files
python -m scripts.keiko logs errors --since 7d    # repeated failures, grouped
python -m scripts.keiko logs query "ConnectionError" --traceback
python -m scripts.keiko logs query --session a1b2c3
```

`scripts/` never ships in the deploy image and `app/` never imports it
(`tests/scripts/test_scripts_boundary.py`).


---

# Logs: one unit of work, one message

The Discord log channels are a **human interface, not a log sink**. They get
one message per unit of work.

## The trace

`app/core/trace.py` holds a `Trace` in a `contextvars.ContextVar`. Every
`logger.*` call underneath an open trace becomes a line of its timeline instead
of a separate Discord message; when the trace closes, `DiscordLogsHandler`
posts the assembled result. This is why none of the ~113 existing log calls had
to change: the context variable reaches them where they already are.

Traces are opened at the boundaries:

| Boundary | Where | Behavior |
|---|---|---|
| Slash commands | `keiko_command` (`app/decorators.py`) | one message per invocation, handed to the journey when it opens a form |
| Command errors | `Errors.on_app_command_error` (`app/core/errors.py`) | quiet: the error keeps its own message in the error channel, and the warnings of a refused answer or a slow record stay in `guild.logs`; the handler adds that one message to the trace the failed command posts itself |
| Form events | `Runtime._apply`, `Runtime.expire_stale` (`app/forms/discord/callbacks.py`) | quiet: never a message of their own, even on failure; the journey tells the story |
| Webhooks | `webhook_trace`, opened and closed around each request in `app/integrations/http.py` | silent unless the request failed, continued by its first job; `/healthcheck` opens none; a request refused with a 4xx never posts its trace, nor does a 503 without an error (the sender is asked to deliver again later) |
| Deferred work | `schedule_webhook_job` → `Trace.handover` + `trace.run_traced` | the first job continues the request's message, which takes every line the request logs after the hand-over and is posted once both are done; a second job in the same request gets its own, under the same rule |
| Confirmations | `ConfirmActionView(trace_name=)` (`app/ui/confirm_action.py`) | one message for what the confirmation did |
| Listeners | `trace.listener` (`app/core/trace.py`) for every listener of `app/core/events.py` | silent unless it fails or reports an event; each part runs on its own (a feature of `on_message` or `on_member_join`; the report, the snapshot and the pause of a server leaving; the record and the greeting of a server joining), so one that fails is an error with the listener's context, nothing is raised to discord.py, and the next one still runs |
| Fan-outs | `trace.fan_out` (`app/core/trace.py`), behind the Twitch, YouTube and Kick notices, the birthday job and the roles by time pass (`at_once` servers at a time) | inside the trace of the job that runs it; each server is served on its own: one Keiko cannot reach (`DestinationNotFound`, a 403) is a warning, any other failure an error with the server's context, and neither stops the next; `destination` (`app/core/utils.py`) finds the server and its channel, `server_language` (`app/core/servers.py`) its saved language |
| Heartbeat | `Heartbeat.beat` (`app/core/monitoring.py`) | silent unless it fails; a failed ping is a warning, so it stays in `guild.logs` and the monitor is what alerts |

`silent_when_clean` is what keeps `on_message` from flooding the channel: a
routine check that succeeds stays in the log file, and only surfaces in Discord
if it errors. A webhook request is silent the same way: a request that did its
job, or only warned (an unknown reminder title), stays in `guild.logs`, and one
that failed posts its trace. Before, every request posted, the `/healthcheck` an
uptime monitor calls every few seconds included.

A refusal is not a failure. A webhook request answered with a 4xx (a forged
signature, bad credentials, an unknown id, a body that is too large or not JSON)
is logged at warning by its route, and the refusal hook reads the status from the
response, whoever wrote it, marks the trace `quiet`, logs one stored line
(`<route> refused with <status>`) and counts
`keiko_webhook_refusals_total{route,status}`. Only routes the blueprint matched
are counted: a hook of the blueprint never runs for a path it does not know, which
Flask answers with its own 404 and logs nowhere. Without this, anyone could flood
the admin channels with forged requests, bury the real errors and push the bot
towards Discord's limit of invalid requests. A refusal is still in `guild.logs`,
and a route refusing everything shows up as that counter, which is where to
alert. A route that raises answers 500, and its error and its trace both post; a
route that answers a 5xx without raising is logged by the same hook as an error
(`<route> answered <status>`), so it posts the same way. A 503 is the exception:
it is how a route asks the sender to deliver again later (the YouTube route
answers it while the Data API does not show a new video yet, so the hub tries
again), so the hook leaves it alone, and a 503 posts only when its route logged
an error itself. A route that is really down must raise, log an error or answer
another 5xx.

`quiet` is stronger: a quiet trace never posts, clean or not. Form events use it
because the journey is the surface a person reads; before, every click posted a
`▶️ Command Run` of raw engine lines (`form block_links … rev=17 cursor=confirm
EditRequested -> awaiting effects=[Render]`). The lines still reach `guild.logs`
with the session id, and an error record still gets its own message in the
error channel.

Every trace opened for a person carries `is_admin` (`is_guild_admin`,
`app/core/utils.py`: Administrator or Manage Server, whoever may configure Keiko),
rendered as the `Admin` field. A unit of work names
how it ended with `trace.settle(result)`; `Trace.finish` keeps that result
unless the work failed, so `/birthday` reads `registered`, `asked`, `replaced`
or `refused` instead of `success`, with one line per outcome and never the date.

### Silent is not the same as clean

That rule swallowed the two lines the log channel exists for. `on_guild_remove`
never fails, so its trace was clean, so the "Left Guild" message was dropped on
the way to Discord — while the record sat in `guild.logs` and the `guild.removed`
analytics event was written normally. Every symptom pointed at a listener that
had stopped running, and the listener was fine.

A line carries the type it was logged with, and the types in
`LogTypes.REPORTED_EVENT_TYPES` are the ones that exist to be read. A silent
trace that recorded one is published, titled and coloured by that type
(`➡️ Joined Guild`, `🚪 Left Guild`) instead of by `👂 Listener Event`, and it
adopts the `guild_id` the record carried — a listener receives a
`discord.Guild`, which has no `.guild` for the decorator to read, so the message
could not otherwise say which guild left.

The flood protection is untouched: `on_message`, `on_member_join` and
`on_raw_message_edit` log nothing at all on a successful run, which is why only
the two guild events ever went missing. A warning inside a listener is still
swallowed with its clean trace, except one: a Redis or Mongo outage met by the
settings cache (`app/core/cache.py`) is news about the process, not about
the message that ran into it, so the cache logs it outside any trace
(`with trace.outside_any_trace():`). It is a message of its own on the log
channel, once per store per
`DBConfigs.COG_CACHE_WARN_SECONDS`, and its `guild.logs` record carries no trace
id. A StreamElements outage follows the same rule for the same reason: it is news
about a streamer, not about the member who typed `ke!commands`, so
`warn_unavailable` (`app/commands/stream_elements/service.py`) logs it outside any trace,
only when it is the call that claims the streamer's warning mark in Redis
(`Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE`, set if absent for
`Commands.STREAM_ELEMENTS_FAILURE_SECONDS`), whichever path met it (a command in
chat, the panel's command list or its count) and whichever process. That mark only
throttles the warning: a failed channel lookup keeps its own mark
(`REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE`, `STREAM_ELEMENTS_CHANNEL_FAILED_SECONDS`),
and a failed command fetch sets neither the channel mark nor any retry block. The member and the
admin get Keiko's error embed; no event is added, and
`keiko_dependency_latency_seconds{dependency="stream_elements"}` is still what
alerts.

### Work that outlives the request needs a trace of its own

A task inherits the context it was created in, so a coroutine scheduled from a
webhook keeps pointing at that webhook's trace — which the teardown closed, and
posted, before the coroutine ran. Its lines were appended to a message nobody
would look at again.

That is the whole story of "the log does not say which streamer went live": the
`stream.offline` branch logged one line synchronously inside the request and the
`stream.online` branch logged nothing at all, so one message named the streamer
and the other arrived with an empty timeline. Both branches now name their
subject inside the request — the message that is guaranteed to arrive has to be
readable on its own — and hand the fan-out to `schedule_webhook_job`.

That fix posted **two** messages per Twitch live: the request closed its trace
naming the streamer, and the job closed another with the fan-out. So
`schedule_webhook_job` calls `Trace.handover()` on the request's trace, on the
Flask thread and before Flask returns: the successor keeps the request's name,
source, ids and start time, receives its lines, and the request is marked
`superseded`. `run_traced(..., trace=successor)` finishes it on the bot loop, so
one event is one `🔔 Webhook Event` message that names the streamer, lists the
fan-out and spans the whole event. A second job in the same request (several
birthdays in one `/reminder` call) gets a `job` trace of its own, published under
the request's rule (`Trace.publishing`), and a job that cannot be scheduled leaves
the request's message intact.

The request keeps running after the hand-over, on the Flask thread: the next
reminder of the same callback, the line its status hook writes. Those lines used
to land on the superseded request, which is never posted. Now a trace that handed
over forwards every later line to its successor, and the successor has two owners,
the request and the job: whichever ends last finishes and publishes it
(`trace.close`), so a job that ends before Flask returns still carries the
request's last lines, and the duration spans both.

`trace_scope` is not what deferred work wants: it joins the surrounding trace so
a fan-out does not fragment its timeline, which is right inside one unit of work
and wrong across two. `run_traced` always owns its trace, and swallows the
failure it records — there is no caller left to raise to.

Errors always keep a message of their own in the error channel, so they never
wait on a trace that may never close — and the trace timeline is posted too, as
the context for that error.

An error that names a form session gets a ✅ reaction once the same person uses
the same feature in the same server without a failure, in that session or a new
one (`journey.recovered` with `journey.recovery_key`, called from
`observability.log_effects`): the person carried on, even by opening the command
again. An error nobody got past keeps none, and the handler forgets a pending
error after `Commands.ANALYTICS_RECOVERY_WINDOW_SECONDS`.

## The journey: one session, one message, edited until it ends

A trace covers one interaction. A configuration attempt spans many, and the
interesting part — the steps, the rejected value, the abandonment — happens in
button clicks, whose traces are quiet. So a session gets a **journey**: the same
`Trace` structure kept open and re-rendered instead of closed
(`app/core/journey.py`).

A saved session reads as a summary:

```
✅ Setup Saved
`/moderations block links`
User @rukasu · Guild `1` · Source `slash` · Admin `yes` · 1m26s · saved
`00:18:10` `/moderations block links` started
`00:18:10` setup opened
`00:19:08` ⚠️ `Link or Website` rejected — link-not-recognized (try 1)
`00:19:36` 🟢 feature enabled
`00:19:36` ✅ saved: Link Settings, Permissions, Your Links · 1 item · 9 steps, 1-5m
• session 3cf778 | 2026-09-14 00:18:10
```

A session that went wrong keeps every step:

```
❌ Command Error
`/moderations block links`
User @rukasu · Guild `1` · Source `slash` · Admin `yes` · 52s · failure
`00:18:10` `/moderations block links` started
`00:18:10` setup opened
`00:18:10` step: 🚫 Link Blocking (intro)
`00:18:16` step: Link Settings (card)
`00:18:53` step: Permissions (multi_pick)
`00:18:57` step: ✅ Alright? (review)
`00:19:02` ❌ setup failed at `✅ Alright?`: ServerSelectionTimeoutError
• session 9a1c04 | 2026-09-14 00:18:10
```

**A save is read for what it configured.** Journey lines carry a `kind`, and the
step lines (`setup.step_viewed`, `setup.step_back`) are `step`. When a session
ends `saved`, or takes an edit (`edited`), `journey.record` drops them before adding the final
line, so the outcome is never the line the 20-line cap cuts. The summary comes
from `setup.completed` props the engine computes: `configured_steps` (step keys,
rendered as their titles) and `item_count`, never a value. A failure, a discard
or an expiry keeps every step, because that is when the path matters. `rebuild`
applies the same rule, so Refresh shows the same message.

A failed commit emits `feature.commit_failed` with the commit kind, the step and
the exception type (its message is free text and stays in the error record), and
the journey closes as `❌ failure` with that line.

**Lines come from the events that are already emitted.** `journey.record` is
registered through `analytics.register_observer`, the same pattern as
`trace.register_sink`: one `record`, several consumers. Nothing is instrumented
twice, so a line in the log can never disagree with a number in a dashboard.

Outcomes: `✅ saved` · `🔧 edited` · `🚫 discarded` · `⏸️ paused` · `▶️ resumed` ·
`🛑 disabled` · `⌛ abandoned` · `❌ failure` · `⏳ in progress`.

A panel stays open after an edit, a pause and a resume, so those are steps of its
story (`ACTIONS`, beside an item added or removed), never its end: the story closes
when the panel does, named by its last change (`observability.ended_as`), and the
adapter names that change from the commit too (`journey.acted`, through
`observability.saved_change`), so the name holds with the events off. A delete
(`feature.disabled`) still ends the story at once. `rebuild` reads an expired panel
as its last change, not as abandoned.

An edit lists **which fields changed and nothing else** — never a value, before
or after. The values already live in `guild.<cog_key>`; the log has no reason to
hold a second copy.

The 24h history is read **once, when the journey opens**
(`analytics_reports.setup_sessions(feature, guild_id=, since=)`), not on every
render. It is one query for that guild's setup events of the feature, bounded
by the 24-hour window it reports; it used to be seven queries that brought every
guild's setup events of the feature for the whole 90 days and filtered them in
Python. The read is a task on the running loop (`journey._read_recent_attempts`), so
the form never waits on it: the footnote is set when it lands, which is before the debounced
first render unless the read is slower than that, and then the next render
carries it.

### The message is not rewritten on every step

Discord's message-edit bucket is **per channel**, and every session in the bot
writes to the same log channel. Rewriting on each step would saturate that
channel long before any single session looked busy — a per-session debounce
does not help, because the contention is not per session. This project has hit
that wall before: `logger.py` still filters `"We are being rate limited."`.

So a session is published:

| When | Why |
|---|---|
| it opens | you know something started |
| it ends | the outcome is what you actually read |
| a failure happens | the one thing not worth waiting for |

That is **2 calls for a normal session** instead of one per step (measured: 8
before, 2 after). The middle of the story is one click away.

### The refresh button

Every line of a journey came from an event that is already stored, so
`journey.rebuild(session_id)` reconstructs the whole story from the session's
interactions (`{session_id, ts}`) and the server's changes since its first one —
no new storage was needed for this.

`JourneyRefreshButton` (`app/core/journey.py`) is a `DynamicItem` whose
custom id carries the session, registered once in `DiscordBot.setup_hook`. It
therefore keeps working across restarts, and it **repairs a stale message**: a
session interrupted by a restart is stuck showing `⏳ in progress`, and
refreshing recomputes the outcome from storage — including `⌛ abandoned` once
the view's lifetime has passed.

`publish_journey` is scheduled, never awaited by the caller: a form step must
not spend part of Discord's three-second window on a round trip of ours.
Renders are debounced (`ANALYTICS_JOURNEY_DEBOUNCE_SECONDS`) and coalesced.
Losing a frame costs a frame, never the command.

The interaction that opens a session hands its lines to the journey and marks
itself `superseded`, so an invocation posts **one** message rather than two.
`journey.open_journey(inherit=trace)` does that hand-over once; copying the lines
a second time is why every session message used to begin with `started` twice.

### Closing an abandoned session

The shared listeners run `Runtime.sweep` every `ViewConstants.FORM_SWEEP_SECONDS`
(`Events.sweep_forms`, `app/core/events.py`). A pass hands every due session to `decide` as `Expired`
through `Runtime.expire_stale`, under a quiet trace; the decision emits
`setup.abandoned`, and the adapter closes the journey and, while Discord still
honours the interaction token, takes the controls off the message with the
expired copy. It is guarded on the journey still being open, so a child session
expiring after its parent finished cannot report a second abandonment, and an
expiry after a save changes nothing.

A manager panel stays open after a change it saved (an item added, edited or
removed, a setting edited: the panel is drawn again), so it is not abandoned
when it later expires or is closed by another panel's Disable: the manager
counts each saved change on the session (`FormSession.changes_saved`), and such a
session ends `completed` (`on_expired`, `_on_commit_failed`), emits no
`setup.abandoned`, counts `completed` in `keiko_form_sessions_total`, and its
story closes as its last change (`observability.ended_as`: `➕ added`,
`➖ removed`, or `🔧 edited`, already closed by `config.changed`). A panel that
saved nothing still ends abandoned.

Every completed root session closes its own story in `Runtime._close`: a pause,
resume or disable from the panel ends as `⏸️ paused`, `▶️ resumed` or
`🛑 disabled` and an activation as `✅ saved` (`observability.completed_as`, read
from the decision's `Finalize`), through `observability.ended_as`. The
`feature.*` events usually close it first; the adapter's close is what keeps a
story from staying `⏳ in progress` in memory when they never reach the journey
(`ANALYTICS_ENABLED=false`).

A setup ends on its activation card and sends no panel (step 52 round 4): the
panel its Abrir painel do comando opens is a manager opened as the slash command
opens one, counted under the source `activation_button`, with its own
`feature.manager_opened` and its own story; the setup's records end with the
activation.

The same pass forgets closed sessions past their deadline, with their adapter
state, so the store no longer grows for the life of the process. Before the
sweep, nothing called `expire_stale` in production: abandoned sessions stayed
`⏳ in progress` until someone clicked them.

A session's deadline counts from its last accepted event (`FormSession.touched`,
applied by `decide`), like the discord.py view timeout the old engine had; it was
first fixed at creation, which killed a session thirty minutes after it opened
however recently the admin had clicked. A parent waiting on a child still in use
is not due. Taking the controls off needs the latest interaction's token, which
Discord honours for fifteen minutes (`DiscordLimits.INTERACTION_TOKEN_SECONDS`);
a session idle long enough to expire is usually past that window, so the pass
closes the journey without calling Discord (every such edit used to fail with
`401 Invalid Webhook Token`), and the next click on the message closes it
through its own, fresh interaction.

No view owns a timeout any more: the session store owns the deadline
(`ViewConstants.LONG_TIMEOUT_SECONDS`), and `tests/forms/discord` pins that an
expired form finalizes its message once and that a click after expiry
finalizes it again without opening anything.

> With `ANALYTICS_ENABLED=false` the journey goes quiet too — it renders product
> events, so without them there is nothing to render. The log falls back to the
> per-interaction trace.

## The session id is the trace id

The `session_id` that groups a configuration attempt in analytics is the same
identity the log uses to group a journey. One concept, two consumers:
`FormSession` (`app/forms/form/form_state.py`) lives in the session store for
the whole attempt; a child session reports under its parent's id.

## Contracts

`tests/behavioral/contracts/test_logger_trace.py` pins the behavior that
replaced the old handler: seven records in one trace produce one message, the
timeline preserves order, errors still get their own message, a clean silent
trace never reaches Discord, the timeline is capped, and a sink that explodes
never breaks the work being traced.

It also pins three fixes that came with it: the handler formats its own record
(it used to depend on another handler having run first), it guards against an
interaction without a guild (a DM used to crash it), and it schedules sends
with `run_coroutine_threadsafe` when called off the bot's loop — webhooks run
on the Flask thread, where `create_task` is not safe and was the reason log
messages arrived out of order.

## Reading the results

Analytics that waits to be asked for does not get read. The surfaces are
ordered by how little effort they need from you:

### 1. The weekly digest — arrives on its own

`app/commands/admin/digest.py`, posted to the admin channel every Monday by a
second `@tasks.loop(time=...)` in the `Analytics` cog. It leads with what needs
a decision and keeps the rest short:

```
📊 Keiko — week of 08/08 – 14/08
82 guilds (+3 joined, -1 left) · 14 delivered value this week

⚠️ Needs attention
• block_links: 4 setups died at `custom_link` (repeated validation failure)
• reminders_birthday: 1 setup died before the first step (left without a recorded problem)
• 2 guilds where Discord refused an action

📉 Settings nobody uses
• welcome_messages / `welcome_custom_image` — 0 of 31 guilds
• block_links / `mode` — 0 of 9 guilds — all on the default `block_all`

⏱️ Slowest steps
• block_links / `custom_link` — median 48s

✅ Delivered value
• 210 links blocked · 47 welcomes sent · 8 birthdays celebrated
```

The window is a rolling 7 days with no stored watermark, so a restart never
skips or duplicates a week. A quiet week still gets a message — a digest that
sometimes fails to arrive makes you doubt it every week.

Two numbers in the headline are easy to get wrong, and were:

- **the guild count comes from the bot** (`len(bot.guilds)`, passed in by the
  cog). Counting analytics profiles counts the guilds that *did something since
  analytics was deployed* — on the first week that read 12 out of 73, because a
  profile is created by the first event a guild produces;
- **"delivered value" is the window, not the lifetime.** A profile keeps
  `last_value_at` for as long as it exists, so counting profiles quietly turns
  "this week" into "at some point". It is read from each server's daily counts
  instead; the joined, left and delivered totals come from Keiko's own
  `day:YYYY-MM` counters.

The drop-off and step-time sections are rebuilt from the raw events, so they cover
the 90 days those are kept, and say so.

On the first run after a deploy the window also over-claims itself: the title
says seven days, and the counters only exist from the day the collector started.

Tunables live in `Commands.ANALYTICS_DIGEST_*`.

### 2. `/admin insights` — one command, eight reports

Built on `ReportBrowser` (`app/ui/report_browser.py`), a generic primitive:
a select swaps which section is on screen and **edits** the message rather than
sending another one. Sections are built lazily, so an expensive report only
runs when you ask for it.

| Section | Answers |
|---|---|
| 🛑 Where setups die | the step people give up on, and what failed there |
| 🧱 Friction | validations that reject people the most |
| 🧊 Abandoned features | configured and never delivered anything |
| 🧮 Settings nobody uses | fill rate per field, from stored configuration |
| ⏱️ Slowest steps | median time per step, and what people picked |
| 📉 Funnel | every feature side by side |
| 🚪 Churn | removed vs retained, always with N |
| 🩺 Pipeline health | the analytics pipeline itself |

Two commands stay separate because they take an argument and one of them
deletes data: `/admin guild <id>` and `/admin forget <id>`.

### 3. The trace message — context where you already look

A repeated attempt adds a footnote to the log message of the run itself
(`analytics.count_attempt` + `Trace.footnote`), so "why did they run it again"
is answered in place instead of by correlating two messages by hand. The count
runs in a thread while the command runs (`analytics.counting_attempt`), and the
footnote is written however the command ends, so the run that raised, the one
whose message is read for it, keeps it.

### Two reading rules the surfaces enforce for you

- **N is always shown.** With fewer than a hundred guilds a percentage without
  its population is noise, and the churn section says so explicitly below 30.
- **Correlation is not cause.** Discord does not report why a bot was removed,
  and a slow step is not proof of confusion. Both screens carry that caveat in
  their own footer.

## Settings nobody uses — the report that needs no event

`analytics_reports.config_usage(feature)` answers "which configuration options
does nobody touch" by reading what is already stored:

1. `configurable_fields(feature)` enumerates every configurable key from the
   compiled form, and the `defaults:` its step declares for them;
2. `feature_config_states(feature)` (`app/core/cogs.py`) reads every guild's stored
   configuration **in the shape the form names it**;
3. each field gets a fill rate, and a field whose **YAML declares its options**
   also gets the distribution of chosen values.

Because it reads stored state rather than events, it covers every guild
configured long before analytics existed — it works retroactively, today.

### Step 2 is a registry, not a collection read

A YAML-driven cog stores exactly the keys its form names, so its document *is*
that shape and `GenericCogFeature.config_states` just reads the collection. A feature that owns its
persistence is the exception, and it is not hypothetical: birthdays store the
channel as `channel_id`, fold three settings into a nested `default_message`,
and keep the birthdays themselves in the `reminders` database. Walking the raw
document found none of those keys, so the first weekly digest reported five
settings as used by nobody while every guild was using them — including the list
of birthdays, at 100%.

Such a command overrides `config_states` on the `FeatureModule` its own
`service.py` declares (`BirthdayFeature.config_states` in
`app/commands/birthdays/service.py`), with the translation the **manager already
renders** (`birthday_manager_cog_data`), and `feature_config_states` reaches it
through `feature_for(feature)` (`app/forms/features/`), which reads the registry
(`app/core/commands.py`), never by importing the command, so the report depends on
no command and no command imports the report. One mapping, two consumers: a report
cannot disagree with the screen. A new command with its own storage overrides that
one method the same way — or, better, keeps the form's keys and needs nothing.

### A default is not silence

A setting the YAML gives a `default:` is in effect in every guild whether or not
a document stores it — nobody stores `block_links / mode`, and all of them run
`block_all`. `configurable_fields` carries that default, and both surfaces print
`— all on the default \`block_all\`` next to a zero, because the section is read
as a list of settings to delete.

The privacy line is the same one the engine uses, and it is structural:
`analytics.records_raw_choice(node)` returns true only when the YAML itself
declares where the value comes from (`options:`, a boolean toggle).
A typed answer, a channel id and a role id never qualify, whatever the step
type is called. `test_no_free_text_or_id_field_of_any_form_is_ever_tabulated`
sweeps every real form to keep that true as forms change.
