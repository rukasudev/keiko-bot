# Analytics and observability reference

Keiko records four different things, and confusing them is what makes
instrumentation rot. This document maps each one to where it lives, and shows
how to add a metric to a new feature (usually: you do not have to).

| Kind | Question it answers | Where it lives | Retention | Lossy |
|---|---|---|---|---|
| **Operational** | Is the system healthy? | Prometheus → Grafana (`app/core/metrics.py`, `app/core/monitoring.py`) | Grafana's | yes |
| **Product analytics** | How do people use Keiko? | `events.activity`, `events.interactions`, `events.commands` (one per run), the `analytics` database (this document) | 90d raw, runs 400d, a server's counters 13mo, Keiko's own for good | **yes, by design** |
| **Changes** | Who changed what, when? | `events.changes` (`analytics.record`) | 400d | **no** |
| **Debug** | Why did it break? | Grafana Cloud Loki + the hourly files in R2 (`docs/releasing.md`, "Reading the logs") | Loki 14d, files 90d | yes |

This page is for whoever adds an event, a metric or a log call. Where each
collection lives and what it keeps is `docs/data-model.md`. How to watch the
running bot and read what it recorded (the Prometheus metrics, the Grafana alerts,
the heartbeat, the logs, the journey message, the weekly digest and
the `/admin` hub) is `docs/releasing.md`.

Boundary rules:

- Latency, memory and gateway events are **operational**. They never become
  product events.
- Product analytics is **never a source of truth**. If an event is lost,
  nothing breaks.
- A change is **never batched** — it answers "who turned my feature off", so
  `record` writes it at once (in a thread when it is called on the loop) and a
  caller that must see it stored awaits `analytics.written()`.
- A traceback is debug. The **type** of the exception is a metric.
- A product event may feed an **operational counter**, never the other way:
  `metrics.observe` (`app/core/metrics.py`), an analytics observer, counts runs,
  setups, servers joining and leaving and subscription failures by closed labels
  only, never an id or a value someone typed (`docs/releasing.md`, "Operational
  metrics").

---

## 1. The one function handlers call

```python
from app.core import analytics

analytics.record(
    "link.blocked",
    guild_id=guild_id,
    cog="block_links",
    actor=analytics.actor("user", user_id),
    props={"host": verdict.host, "mode": evaluation.mode, "reason": verdict.reason, "deleted": deleted},
)
```

`cog` is the command's key as a literal, the one its own `COMMAND = Command(key=...)`
writes; shared code receives it as a parameter (code-style rule 3).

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
| `changes` | at once, by `record` (a thread of its own; `await analytics.written()` waits for it on the loop) | 400 days (the nightly pass of `app/core/retention.py`) |
| `activity`, `interactions` | by the writer, in the batch `Analytics` (`app/core/jobs.py`) drains every few seconds | 90 days (TTL on `ts`) |
| `commands` | by the writer, in the same batch | 400 days, the same way; erased by Forget analytics on a server's `/admin` card |
| `none` | no document | the writer's counts only |

Every event, document or not, goes to the queue and is counted by the writer.
One does not: `guild.forgotten` is counted by `analytics_writer.count_at_once`, whose
failed write raises, because the queue may drop an event and nothing is left to count
an erased server by.
The `none` events have no document: `value.delivered`, one per welcome, role or
notice, and `guild.forgotten`, one per server erased 400 days after it removed Keiko,
which names no server (`docs/data-model.md`, "How long Keiko keeps it").

Inside a form nobody calls `record`. `decide` (`app/forms/form/form.py`)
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
| `Engine.open_child`, the panel's `open_group`, `open_found` and page turns | `app/forms/form/form.py`, `app/forms/form/manager.py` | `form.entered`: a sub-flow opened (an editor, an item adder), a panel screen other than its first |
| `observability.clicked`, from `Runtime._apply` for an event a component or a modal sent | `app/forms/discord/observability.py` | `form.clicked`, once per click, named by its control from the YAML's keys (`section:<key>`, `answer:<step>`, `edit:<target>`, `aside:<name>`, the event's name otherwise), never by its payload |
| `Events.on_interaction`, with `analytics.resolve_control` | `app/core/events.py`, `app/core/analytics.py` | `component.clicked` for a routed button (`action:<name>`), a routed select (`select:<name>`) or a persistent item (its class in snake case); a form's id records nothing here, and a context menu is stamped `source: context_menu` |
| `analytics.clicked`, in `PaginationView`, `CardPages`, `FilterPicker`, `ConfirmActionView`, `ConfirmActionCard`, `ReportBrowserView` and `MessagePreviewView` | `app/ui/` | `component.clicked` named after the button in the design catalog (`next_page`, `confirm`, `cancel`...), for the views whose items carry random ids |
| `Events.on_app_command_completion`, `Errors.on_app_command_error`, `message_sent` (a prefix command), `MessageActionButton.callback`, `refuse_member` | `app/core/events.py`, `app/core/errors.py`, `app/core/dispatch.py`, `app/ui/message_actions.py` | `command.finished`, once per interaction (`analytics.finished`); a run that opened a form session is that session's (`analytics.taken_by_session`), and a button that only turns a page (`MessageActionHandler.a_run` off) is a click, and a run only when it fails |
| `close_journey`, from `Runtime._close`, `expire_stale` and `interrupt` (the stop path, `DiscordBot.close`) | `app/forms/discord/observability.py`, `app/forms/discord/callbacks.py` | `command.finished` for a form session, with where and why it stopped |
| `TwitchClient` (subscribe, unsubscribe, `record_revocation`), the YouTube hub (`follow_channel`, `unfollow_channel`, the renewals, `report_a_coming_lapse`, `record_denial` for the hub's denied verification), Kick's `subscribe_live_status` and `delete_subscription` | `app/integrations/twitch/client.py`, `app/integrations/youtube/hub.py`, `app/integrations/kick/client.py` | `subscription.added`, `subscription.removed`, `subscription.renewed`, `subscription.failed`, by the platform's id of the account (`account_id`) and never its name, the cause of a failure from the status it answered (`failure_reason`, `app/integrations/__init__.py`); a YouTube channel once per kind of notice it is followed for. The Daily report names the account at read time, from the id Keiko kept in `keiko.subscriptions` when it subscribed (`find_account`) |
| `run_traced`, for a scheduled job (`source="job"`, `scheduled`) | `app/core/trace.py` | `job.finished`, with the servers its fan-outs served; a webhook's deferred work (`schedule_webhook_job`) is not a job and records none |
| The nightly backup and monthly archive (`Analytics.post_daily_backup`, `archive_months`, through `logs_archive.Kept.record`) | `app/core/jobs.py` | `job.files_kept`, one per kind of file a night kept or did not: where it went (`r2` or `channel`), how it ended and why, and what it held; a backup the channel carries is recorded `built` when it is made and `kept` once its files card is posted. The Daily report reads its backup line from it |
| `invite` (the Flask route `/v1/invite`) | `app/integrations/http.py` | `invite.clicked`, with the place the link was shown in (`?source=`, kept only as a short slug, `unknown` otherwise: `help`, `refusal-<feature>` or `refusal`, `invite` for /convidar, `notice-twitch`, `notice-kick`, `notice-youtube-live` and `notice-youtube` for the notices, `readme-en` and `readme-pt` for the two READMEs, and, on the site, `site-hero`, `site-features`, `site-footer`, `release-hero`, `release-try`, `release-journey`, `release-cta` and `short-link`), before it redirects to the invite |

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
`events.changes`, kept 400 days, but no History shows it. A server setting changed on the /setup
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

1. Find the line where value is actually delivered: the `channel.send`, the
   `member.add_roles`, the `message.delete`.
2. Add one line, with the command's key as a literal:
   `analytics.record_value(guild.id, "reaction_roles")`. For a delivery Discord
   refused, `analytics.record_permission_failure(guild.id, "reaction_roles", error)`.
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
is its reference: every field of an event, its `tally` and its `lifetime` is
described in `docs/yaml-reference/catalog-yml.md` (`EventDeclaration`, `Tally`,
`Lifetime`), generated with `docs/yaml-reference.html#catalog-yml`; the file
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

Retention is the collection's, enforced by its TTL index, so an event declares
none of its own. None of the declared `props` is guaranteed present: the form
engine and the lifecycle commits build their props at runtime, and a `source`
outside `sources` becomes null and is dropped, so a reader of an event's props
handles an absent one. A prop the catalog does not declare is dropped and counted
in `analytics.stats()["undeclared_props"]`, counted in the `/admin` hub's analytics problem.

Every event, document or not, is counted by the writer (`analytics.counts`,
`analytics.keiko`). Beyond that, a `counts_as_value` event advances the server's
value fields (`VALUE_RULE` in `app/core/analytics_writer.py`) and counts as
delivered value in the reports, a `tally` adds it to one of Keiko's own counters
(`blocked:site:{host}`), and a `lifetime` block advances the server's
`analytics.lifetime`. Each event's `lifetime`
block in the catalog declares how it advances it, and a block may carry `when`, the
props an event must have: only a `guild.greeting_sent` with `channel_found: true` stamps
`greeting_sent_at`, while the event itself is stored either way.

```yaml
lifetime:
  # open: props of the event -> the value each must equal
  when: {channel_found: true}
  # open: lifetime paths -> $ts or null
  set: {greeting_sent_at: $ts}
  # open: guild.removed props -> a path this block writes
  removed_props: {greeting_sent: greeting_sent_at}
```

The schema refuses a declaration that contradicts itself: a private, tallied or
`when` prop the event does not declare, a private prop on an event that writes no
document, a `lifetime` on a `counts_as_value` event (the writer owns those fields)
or on a `keiko` event (it names no server).

### The envelope

`_build_envelope` wraps the props the catalog allows in the same fields for
every event, in every collection:

```
{_id, ts, type, guild_id, cog, actor: {kind, id}, trace_id, session_id, props, v}
```

`ts` is UTC, `type` the catalog's name, `guild_id` text or `None`, `cog` the
feature (or `settings`) or `None`, `trace_id` the trace that recorded it (the
same id the log lines carry), `session_id` the form session or the trace, and
`v` the event's catalog `version`. Nothing else: the trace id and the release
tag on the logs answer what an event id or an app version would.

`version` versions an event's **props**: it moves when a prop is added, removed
or changes meaning.

### One run, one document

Every run of a command ends in one `command.finished`, kept 400 days in
`events.commands`: a slash command, a context menu, a prefix command, a routed
message action, or a form session (a setup or a panel). It says:

- `kind`: `slash`, `context_menu`, `prefix`, `action`, `setup` or `panel`;
- `source`: where it started, from the catalog's `sources`. `help_button` is /ajuda's
  buttons and `commands_button` /comandos' Configurar (before this release
  `help_button` covered both), `setup_option` is /configurar opened on a feature
  through its option, `message_action` a routed button or select on a message,
  `prefix` a prefix command, and `context_menu` is stamped in `on_interaction`;
  `action` names the routed action;
- `outcome`: `ran`, `saved`, `turned_on`, `changed`, `turned_off`, `paused`,
  `resumed`, `given_up`, `stopped` or `failed`;
- `reason`, for a run that did not finish: `idle` (nobody answered),
  `went_back` (Voltar on a setup's intro), `closed_no_change` (a panel closed with
  nothing saved), `restart` (Keiko stopped, recorded by `Runtime.interrupt` on the
  stop path), `superseded` (a newer session of the same feature in the same server
  was opened), `refused` (left after a refusal on its last step), `failed` (with
  `error_type`) and `no_permission` (the member may not configure);
- for a form session, where it stopped: `step_key`, `step_index` (counted from 0
  among the steps the session walks), `steps_total`, `ms_on_step`, `refusals` (on
  that step), `last_refusal` (the recorded error key) and `last_refusal_field`;
- `flow_id`, for a run an interaction started: the flow it is part of, the command and
  everything pressed on the messages it produced (`docs/releasing.md`, "The log
  channels"). A run stays one document, and the flow only groups them: a command
  followed by three presses is four runs of one `flow_id`. A form session, a prefix
  command and a run from before version 2 have none, and each reads as a flow of one.

`setup.abandoned` and `setup.discarded` carry the same place and reason, and
`setup.completed` the place it was saved from. `guild.joined`'s actor is who added
Keiko when the server's audit log names them, the bot otherwise.

## 5. Storage

The events live in the `events` database (`app/data/events/`, one module per
collection, every function taking the server, the cog and the types as
parameters); every number derived from them lives in the `analytics` database,
and only the writer (`app/core/analytics_writer.py`) writes it. The collections,
their retention, the lifetime, a server's size and the monthly archive are
`docs/data-model.md`, "The layout" and "Analytics storage"; every index is
declared by the migrations in `app/migrations/schema/` (`docs/migrations.md`).

## 6. Privacy

Never collected, as a hard rule: message content, full URLs, any value typed
into a modal that Keiko accepted, file names, birthday dates, tokens, tracebacks,
channel or user names.

One exception, decided by Lucas: when Keiko refuses a value, `setup.validation_failed` keeps what was tried as the private prop `tried`, cut at 100 characters. It lives only in `events.interactions` for 90 days and is erased by Forget analytics on a server's `/admin` card. The monthly archive drops it, no log line holds it, and so neither Loki nor the hourly files do. A sealed copy exists in the daily backup for its 31 days. A value Keiko accepted is never recorded. A run's summary (`command.finished`) names the refused field and the error, never the value. The one place that prints them is `make data ARGS="stops --tried"`, opt-in, which the keiko-data skill shows to the maintainer alone.

The rule is **structural, not a checklist**: the engine reports a step by its
`step_key` and `step_action`, both closed vocabularies that come from the YAML,
and never the answer. `step_action` is the step's `type`, except that a `list`
step is recorded as `composition`, the name every released version recorded
(`_recorded_action` in `app/forms/form/form.py`), so its series stays one. `analytics.records_raw_choice(step_action)` is the only
gate through which a chosen value may be recorded, and it only opens for steps
whose options are written in the YAML.

`tests/behavioral/scenarios/test_analytics_funnel_flow.py` types a secret into
a real flow and asserts both halves: an accepted secret appears in no event, the
run's summary included, and in no stored log line; a refused one appears, cut at
100 characters, in its `setup.validation_failed` alone, never in another event or
a log line. That makes the privacy rule executable instead of documented. A
private prop keeps `ANALYTICS_PRIVATE_VALUE_LENGTH` (100) characters and every
other string `ANALYTICS_MAX_VALUE_LENGTH` (64), and a document keeps at most
`ANALYTICS_MAX_PROPS` (16) props (`sanitize_props`).

Forget analytics, on a server's `/admin` card, erases every analytics record of a guild
(`admin.forget_guild`, over the analytics part of what `retention.places` finds): its events (`events.*`, its runs in `events.commands`
included, and the raw events, audit rows and
block records of before), its counts and lifetime (and the buckets and profile of
before) and its runs. It writes what the queue still holds first (the events, the
closed traces, the changes being written) and erases it with the rest, so the next
flush brings nothing of the guild back. The monthly
events archive holds nothing to erase, since it names no guild; the log lines do,
and they are out of its reach until they expire: 14 days in Loki, 90 days in the
hourly files in R2 (and in the daily files the logs files channel kept before them,
90 days after each was posted).

---

# Logs: one unit of work, one message

The Discord log channels are a **human interface, not a log sink**. They get
one message per unit of work.

## The trace

`app/core/trace.py` holds a `Trace` in a `contextvars.ContextVar`. Every
`logger.*` call underneath an open trace becomes a line of its timeline instead
of a separate Discord message, stored with the trace's id. The log channels get
one card per unit of work (`docs/releasing.md`, "The log channels"): a flow's card
from the `command.finished` of its runs, an error's card from its record, a join or a leave
from its listener; a trace itself posts only when it failed without an error
record of its own. A log call needs no trace parameter: the context variable
reaches it where it already is.

Traces are opened at the boundaries:

| Boundary | Where | Behavior |
|---|---|---|
| Slash commands | `keiko_command` (`app/decorators.py`) | one card per flow, a line of it per `command.finished`, or the journey's card when it opens a form |
| Command errors | `Errors.on_app_command_error` (`app/core/errors.py`) | quiet: the error keeps its own message in the error channel, and the warnings of a refused answer or a slow record stay in `guild.logs`; the handler adds that one error card beside the flow card of the failed command |
| Form events | `Runtime._apply`, `Runtime.expire_stale` (`app/forms/discord/callbacks.py`) | quiet: never a message of their own, even on failure; the journey tells the story |
| Webhooks | `webhook_trace`, opened and closed around each request in `app/integrations/http.py` | silent unless the request failed, continued by its first job; `/healthcheck` opens none; a request refused with a 4xx never posts its trace, nor does a 503 without an error (the sender is asked to deliver again later) |
| Deferred work | `schedule_webhook_job` → `Trace.handover` + `trace.run_traced` | the first job continues the request's message, which takes every line the request logs after the hand-over and is posted once both are done; a second job in the same request gets its own, under the same rule |
| Confirmations | `ConfirmActionView(trace_name=)` (`app/ui/confirm_action.py`) | one trace for what the confirmation did |
| Listeners | `trace.listener` (`app/core/trace.py`) for every listener of `app/core/events.py` | silent unless it fails or reports an event; each part runs on its own (a feature of `on_message`, `on_member_join`, `on_raw_member_remove` or `on_voice_state_update`; the report, the snapshot and the pause of a server leaving; the record and the greeting of a server joining), so one that fails is an error with the listener's context, nothing is raised to discord.py, and the next one still runs |
| Fan-outs | `trace.fan_out` (`app/core/trace.py`), behind the Twitch, YouTube and Kick notices, the birthday job and the roles by time pass (`at_once` servers at a time) | inside the trace of the job that runs it; each server is served on its own: one Keiko cannot reach (`DestinationNotFound`, a 403) is a warning, any other failure an error with the server's context, and neither stops the next; `destination` (`app/core/utils.py`) finds the server and its channel, `server_language` (`app/core/servers.py`) its saved language |
| Heartbeat | `Heartbeat.beat` (`app/core/monitoring.py`) | silent unless it fails; a failed ping is a warning, so it stays in `guild.logs` and the monitor is what alerts |

`silent_when_clean` is what keeps `on_message` from flooding the channel: a
routine check that succeeds stays in the log file, and only surfaces in Discord
if it errors. A webhook request is silent the same way: a request that did its
job, or only warned (an unknown reminder title), stays in `guild.logs`, and one
that failed posts its error card. A job (`run_traced(source="job")`) is silent the
same way.

A refusal is not a failure. A webhook request answered with a 4xx (a forged
signature, bad credentials, an unknown id, a body that is too large or not JSON)
is logged at warning by its route, and the refusal hook reads the status from the
response, whoever wrote it, marks the trace `quiet`, logs one stored line
(`<route> refused with <status>`) and counts
`keiko_webhook_refusals_total{route,status}`. Only routes the blueprint matched
are counted: a hook of the blueprint never runs for a path it does not know, which
Flask answers with its own 404 and logs nowhere. So forged requests cannot flood
the admin channels and bury the real errors; a route refusing everything shows up
as that counter. A route that raises answers 500, and its error card posts; a route that answers a 5xx without raising is logged by the same hook as an
error (`<route> answered <status>`), so it posts the same way. A 503 is the
exception: it is how a route asks the sender to deliver again later (the YouTube
route answers it while the Data API does not show a new video yet, so the hub tries
again), so the hook leaves it alone, and a 503 posts only when its route logged
an error itself. A route that is really down must raise, log an error or answer
another 5xx.

`quiet` is stronger: a quiet trace never posts, clean or not. Form events use it
because the journey is the surface a person reads. The lines still reach
`guild.logs` with the session id, and an error record still gets its card in the
error channel.

Every trace opened for a person carries `is_admin` (`is_guild_admin`,
`app/core/utils.py`: Administrator or Manage Server, whoever may configure Keiko),
kept with its run. A unit of work names
how it ended with `trace.settle(result)`; `Trace.finish` keeps that result
unless the work failed, so `/birthday` reads `registered`, `asked`, `replaced`
or `refused` instead of `success`, with one line per outcome and never the date.

`tests/behavioral/contracts/test_logger_trace.py` pins the trace: seven records
in one trace are one timeline and no message, the timeline preserves order, errors
still get their own card, edited with ×N when they repeat, a clean silent trace and
a clean job never reach Discord, a run is told in the day's thread, the
timeline is capped, and a sink that explodes never breaks the work being traced.

### Silent is not the same as clean

A line carries the type it was logged with, and a silent trace that recorded one of
`LogTypes.REPORTED_EVENT_TYPES` stays noteworthy, with the `guild_id` the record
carried; the card of a join or a leave is posted by its listener
(`Events.on_guild_join`, `on_guild_remove`) to the bot actions channel. A
warning about the process rather than the work that met it (a Redis or Mongo outage
in the settings cache, a StreamElements outage in `warn_unavailable`) is logged
`with trace.outside_any_trace():`, once per its throttle, as a message of its own.

### Work that outlives the request

A task inherits the context it was created in, so deferred work goes through
`schedule_webhook_job`: `Trace.handover()` gives the request's name, ids and later
lines to a successor, and whichever of the request and the job ends last publishes
it (`trace.close`), so one event is one message. `trace_scope` is not what deferred
work wants: it joins the surrounding trace so
a fan-out does not fragment its timeline, which is right inside one unit of work
and wrong across two. `run_traced` always owns its trace, and swallows the
failure it records — there is no caller left to raise to.

Errors always keep a card of their own in the error channel, so they never wait on
a trace that may never close: one card per error signature (its type, Discord's
code, its flow and its message with every number read as `#`), edited with ×N while
it repeats within the hour, naming the last run's `trace_id`, whose lines the logs
keep.

### The journey

A form session gets a **journey** (`app/core/journey.py`): the same `Trace` kept
open until the session ends, grouped by the same `session_id` the session's events
carry, and told once, on the session's own card. **Lines come from the events that are already
emitted:** `journey.record` is registered through `analytics.register_observer`.
Nothing is instrumented twice, so a line in the log can never disagree with a number in a dashboard.
What the card shows is `docs/releasing.md`, "The log channels".

## Everything on the timeline travels through `logging`

`TraceFoldingHandler` (`app/logger.py`) turns log records into timeline lines,
and `DiscordLogsHandler` posts no message of their own while a trace is open. So
a `logger.info` inside a trace becomes a line *and* reaches the daily file and
`guild.logs` from one call.

Writing straight to `trace.add()` skips that bus: the line never reaches
`guild.logs` or the daily file. `trace_scope(..., opening=...)`
is the supported way to open a trace with a first line: it logs once, when the
trace is created, so a nested scope cannot repeat it.

The handlers hang off the root logger, so a library's record stays queryable, and
`is_foreign` (`app/logger.py`) keeps it out of Discord: a record whose code lives
under `app/` is Keiko's, anything else stays in `guild.logs` and the daily archive.

### What the log channel shows, and in which language

`app/core/log_cards.py` maps an outcome to one emoji, one title and one accent
(`RUN_TITLES`, `GROUPS`): the same kind of event always renders the same way, which
is the point. A sentence in Keiko's voice is localized (the daily export message
lives in `app/languages/texts.yml`, read through `ml()`). The cards' words are
English, in Python: a taxonomy for whoever is on call, not copy. The boundary lives in
`.claude/skills/keiko-writing-style/SKILL.md`, "Where these rules do NOT apply:
operator surfaces" (the `/admin` commands and the log channels; everything else
stays under the full rules). The looks of the team's own screens stay in code only
where `KEPT_OPERATOR_LOOKS` in `tests/forms/test_boundary.py` lists them, a list that
only shrinks; the log channels' colours and buttons (`LogTypes`,
`app/core/log_cards.py`) sit outside that scan.

## The rule that is easy to break

Nothing in `app/core/debug_logs.py` or its callers may call `logger.*`, and the
same holds for the Loki push (`app/integrations/loki.py`) and the upload of the
hourly files to R2 (`logs_archive.ship_log_files`). The sink runs underneath
`logging`: a warning about a failed push is itself a line to push, which fails, and
warns again. `flush(on_error=...)` hands the exception back instead, and
`report_flush_failure` prints to stderr — outside the logging tree, where it cannot
feed itself — and counts the failure in `debug_logs.stats()`. `test_debug_logs.py`
pins this.
