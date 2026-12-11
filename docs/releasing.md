# Releasing and running Keiko

Merging into `main` never deploys. Production changes only when a version is
published. This page is also the operations manual: how to watch the running bot,
and how to read the logs and the analytics it records.

## Publish a version

1. Merge the pull request into `main`. The CI workflow runs the test suite on
   every pull request and on every push to `main`.
2. Publish the version from `main`:

   ```bash
   gh release create v1.0.1 --target main --generate-notes
   ```

   The Release workflow runs the suite on that commit, builds the image as
   `keiko-bot:v1.0.1` (and `keiko-bot:latest`), deploys exactly that version,
   and waits for the bot to say it is connected to Discord and ready (step 5).
3. Once the deploy applied a migration for the first time, freeze it in the next
   pull request: its path or glob joins `FROZEN` in `scripts/keiko/style/rules.py`
   and `extend-exclude` in `pyproject.toml`, and its path with its sha256
   (`shasum -a 256 <file>`) joins `APPLIED_MIGRATIONS` in `tests/test_structure.py`.
   From then on no tool rewrites it, and `test_no_applied_migration_changed` fails
   on any byte that moves (`docs/migrations.md`, "The rules").

A pre-release (`gh release create v1.1.0-beta.1 --prerelease`) never deploys:
the check skips it, the build is skipped with the check, and the deploy only
follows a build that succeeded (or a version run again by hand), so no image is
built either. Promoting it to a release afterwards does not deploy it; publish a
new version instead.

## What a deploy does to the running bot

0. Before anything stops, the new image checks the database migrations
   (`docker run --rm <image> python -m app.migrations`): `status`, then a dry
   run. A failed check stops the deploy there, and the running container keeps
   serving. Then the running container stops (step 1) and only then the new
   image runs `migrate`, so nothing the old version writes lands in a collection
   the migration already copied. A failed migration starts the stopped container
   again (`docker start keiko-bot`, the same name and arguments) and fails the
   deploy (`docs/migrations.md`).
1. `docker stop -t 30` sends SIGTERM. Keiko closes its Discord connection,
   writes the analytics events and log records still queued, and exits
   (`run` in `app/bot.py`). Docker kills it only if it is still running after
   `STOP_GRACE_SECONDS` (30). The first release with this behaviour still
   stops a container of the version before it, which has no SIGTERM handler:
   that stop waits the full 30 seconds, ends in a kill and loses its queues
   one last time. Only the release after it stops in seconds.
2. The new container publishes 5000 (webhooks) and 8000 (Prometheus) on
   `127.0.0.1` only: nginx and Prometheus run on the VPS and reach it through
   localhost, and nothing else can.
3. It runs with `--memory` and `--memory-swap` both set to `MEMORY_LIMIT`
   (1536m), so it cannot spill into swap either. Read `docker stats keiko-bot`
   after a few days and move the value in `.github/workflows/release.yml` if
   the bot sits close to it.
4. It receives the version it runs as `APP_VERSION` (`v1.0.1`).
5. "Check the bot stayed up" proves the bot logged in rather than only that
   nothing failed yet. When discord.py delivers READY, Keiko logs one INFO line,
   `DBConfigs.READY_PHRASE` ("Keiko is connected to Discord and ready"). Every
   5 seconds the check reads `docker logs keiko-bot` once, along with the
   container's restart count. It fails at once on a restart or on a refused
   start (below), and says so when `docker logs` itself fails. It passes once
   that line is there and the container has stayed up `SETTLE_SECONDS` (30)
   without a restart, then still wants it `running 0`, so a bot that dies just
   after READY fails the deploy too. Without the line by
   `READY_DEADLINE_SECONDS` (120) it fails and prints the last 30 lines. A
   start that stalls (a Mongo that does not answer, discord.py reconnecting on
   its own) therefore fails the deploy instead of passing it.

   A bot that cannot start writes its queues and ends its process with 1, so
   the restart policy restarts it, and the check fails on the restart.

   A start Discord refuses (a bad token, a privileged intent the developer
   portal does not grant, a gateway close Discord never lifts: 4004, 4010 to
   4013, of which 4011 "sharding required" is the one a growing bot meets)
   never clears by itself. Restarting at once would identify about once per
   start, and Discord resets the token after 1,000 IDENTIFYs in a day. So the
   process logs one CRITICAL line that begins with
   `DBConfigs.FATAL_START_PHRASE` ("Discord refused to start the bot"), writes
   its queues, and waits `FATAL_START_BACKOFF_SECONDS` (5 minutes); it writes
   them again before it exits with 1. The check fails on that line at once,
   printing it and the way out; the container itself keeps retrying every few
   minutes until someone stops it. The way out is `docker stop keiko-bot`,
   which ends the wait at once, or running the previous version again (below).
   To find such a start afterwards: the same day, query `guild.logs` for
   `level` CRITICAL. Later, once the daily file that holds it is on the logs
   channel, run `python -m scripts.keiko logs sync --incremental` and then
   `python -m scripts.keiko logs errors --level CRITICAL --since 7d`. The errors
   view reads the local index that `logs sync` builds, and shows ERROR by
   default.
6. Once the check passes, the new image cleans Redis (`python -m app.migrations
   redis-cleanup`, after its `--dry-run`) and then checks it (`redis-check`). The
   cleanup unlinks, with SCAN and UNLINK in batches, every key of a retired family
   (`Migrations.REDIS_RETIRED_PATTERNS`); run again it finds nothing. The check
   fails the deploy on any key without a TTL and names up to 20 of them; a key
   outside `cache:`, `claim:`, `throttle:` and `window:` that has a TTL (v0.9.0's
   translations, cached for a day under their raw text) is listed as a warning and
   left to expire. It runs after the old
   container has stopped because the old version writes the retired keys until
   then: a cleanup run while it still serves would leave counters without a TTL
   behind. A failure here leaves the new bot running; read the keys it names,
   fix the writer, and release again.

## Choose the number

Versions follow `vMAJOR.MINOR.PATCH`:

- a fix that changes nothing else bumps PATCH (`v1.0.0` → `v1.0.1`);
- a new feature, or a visible change to an existing one, bumps MINOR
  (`v1.0.1` → `v1.1.0`);
- a change that breaks what admins or stored documents rely on bumps MAJOR.

## Run a previous version again

Actions → Release → Run workflow, with the version to run (`v1.0.0`). Nothing
is rebuilt: the deploy pulls the image that version published.

## Credentials

The image carries no credential. The deploy hands the AWS keys to the
container when it starts, and the bot reads every other secret from SSM with
them (`AppConfig.get_ssm_configs`).

- Rotating `/keiko/youtube/hub_secret` changes every YouTube callback token: restart the
  bot right after, so its start subscribes every followed channel on its new callback; the
  old callbacks answer 403 until their leases end, five days at most.
- A leaked callback token is revoked only by rotating that secret.
- The nginx access log on the VPS keeps query strings, so it holds those tokens; keep the log
  private. On the way in they travel encrypted, because the callback is built from
  `WEBHOOK_URL`, which is https: Twitch EventSub already refuses any other callback.

## The platforms' emojis and logos

The live notices of Kick, Twitch and YouTube, and the YouTube video notices, name the
account beside the platform's logo and end with a link button, "Assistir na Kick"
("Watch on Kick"). The logos ship with the image (`app/assets/platforms/`). The button,
and the title of the notification and StreamElements commands on their setup screens
and their panel, wear the platform's application emoji once it is uploaded to the
bot's own Discord application; until then the button has none and the titles keep
their own emoji. Upload them once per Discord application:

1. In the Developer Portal (discord.com/developers/applications), open the
   application, then Emojis, and upload four images named exactly `kick`, `twitch`,
   `youtube` and `streamelements`. The logos of `app/assets/platforms/` fit as they
   are (PNG, 128×128, under Discord's 256 KiB), StreamElements' included.
2. Restart the bot: at startup it asks Discord for its application's emojis
   (`Client.fetch_application_emojis`, `app/core/app_emojis.py`) and keeps them by
   name. No setting holds an id, so nothing else changes.
3. An application emoji belongs to its application: Keiko and Keiko Canary each read
   their own, so upload the four images to each. A name left out leaves only that
   button or title with its fallback; a Discord that refuses the list at startup
   leaves every one with its fallback until the next restart.

Where each logo comes from, and the brand rule it follows (the logos are drawn
unchanged, scaled with their proportions and centred on a transparent 128×128 square,
with the margin Discord's round crop of an author icon needs):

| File | Source | Rule followed |
| --- | --- | --- |
| `kick.png` | Kick's "K" symbol, `kick-logo-k.svg` from static.kick.com, in its green `#53FC18` on Kick's black, as Kick's app icon | Kick's developer terms: the marks only attribute Kick's offerings as the source (3.1), never modified or covered (D.1) |
| `twitch.png` | the Glitch, `twitch-glitch-purple.svg` from Wikimedia Commons, Twitch's purple `#9146FF` with its white inside | Twitch's brand guidelines and developer agreement: the asset unaltered in colour and shape, used only to attribute Twitch as the source |
| `youtube.png` | the YouTube icon, `youtube-icon-2024.svg` from Wikimedia Commons, red `#FF0033` with the white triangle | YouTube API branding guidelines: the icon attributes YouTube content in an app that gathers several sources; colours unchanged, never stretched, and "YouTube" never in the app's name. Not met: the icon should be at least 20 px tall on screen, and Discord draws an author icon in a 24 px circle, where the wider-than-tall icon is about 14 px tall |

## Backup and restore

Every day at 01:00 UTC the bot posts a backup of its own databases on the logs
files channel, and once a month, at 01:30 UTC, the analytics events of the month
just ended (a month a pass missed goes out on the next pass that can, while its
events last). Both are sealed to one age public key, so nobody who can read the
channel can read them; only the private key opens them, and the bot never holds
it.

The backup leaves out four collections on purpose
(`DBConfigs.BACKUP_SKIPPED_COLLECTIONS`): `configs.integrations` and
`keiko.integrations` (each integration's settings, which can hold third-party
credentials; `keiko.integrations` is the one the bot reads), `audit.errors` (raw
exception text, which can quote a URL with a key in it) and `guild.logs` (the debug
logs, see below). A full restore needs them from elsewhere: re-create the Notion
document in `keiko.integrations` by hand (`_id: "notion"`,
`options: {enabled, database_id}`; its token stays in SSM), since the bot reads it at
start and, without it, starts with Notion off; `audit.errors` and `guild.logs` start
empty, and the last 90 days of logs stay readable in the daily log files.

1. Make the key pair once, on your own machine, and keep `key.txt` offline (it is
   the only way to open any backup or archive, so keep a second copy):

   ```bash
   age-keygen -o key.txt        # prints "Public key: age1..."
   ```

2. Store the public key where the bot reads it, then restart the bot (the
   configuration is read at start). Locally, set `BACKUP_AGE_PUBLIC_KEY` instead.

   ```bash
   aws ssm put-parameter --name /keiko/backup/age_public_key --type String --value age1...
   ```

   Without it nothing is posted, and the log channel says so every day.

3. Restore a backup: download `keiko_backup_<date>.zip.age` (or each
   `_<n>-of-<total>` part, each a zip of its own), open it, and import each
   collection, one canonical Extended JSON Lines file per collection, with its
   `_id` and types:

   ```bash
   age -d -i key.txt keiko_backup_2026-10-05.zip.age > backup.zip
   unzip backup.zip -d backup                        # manifest.json counts each collection
   mongoimport --uri "$MONGO_URL" --db guild --collection cogs \
     --file backup/guild/cogs.jsonl --mode upsert
   ```

   Import into a scratch database first (`--db restore_guild`) when you only need
   to look something up.

4. Read a month of events the same way:

   ```bash
   age -d -i key.txt keiko_events_2026-09.jsonl.gz.age | gunzip \
     | mongoimport --uri "$MONGO_URL" --db keiko_archive --collection events
   ```

A new key pair only seals what is posted after the restart: keep every old
private key for as long as you keep the files it opens.

### What the logs files channel keeps

Right after the backup, the same daily pass deletes the bot's own files on that
channel once they are past their kind's age (`logs_archive.delete_old_files`, `app/core/logs_archive.py`):

| Kind | File names | Kept |
| --- | --- | --- |
| Backup | `keiko_backup_<YYYY-MM-DD>.zip.age`, or `_<n>-of-<total>` parts | 30 days (`Commands.BACKUP_RETENTION_DAYS`), and deleted only on a day a new backup went out, so failing backups never take the last copies |
| Daily log | `keiko_logs_<YYYY-MM-DD>.jsonl.gz` (the export, since 2026-08) and `keiko_log.log` (the text file, since 2024-03, still posted daily and at each start) | 90 days (`Commands.DAILY_LOGS_RETENTION_DAYS`): they carry guild, user and session ids |
| Monthly events archive | `keiko_events_<YYYY-MM>.jsonl.gz.age`, or its parts | for good: it names no server and no member |

A file counts only when the bot posted it and every file of its message fully
matches one kind's names; anything else (another author's file, any other name,
a message mixing kinds) is never deleted. A pass makes at most 100 delete
attempts (`Commands.LOGS_FILES_DELETES_PER_PASS`), failed ones included, oldest
first, so the first passes after this release, which meet years of daily logs,
clear them over days without holding Discord's rate limits, and the log channel
says how many are left. Once a pass that included the backups leaves nothing
behind, it records in `guild.logs_files` how far back the channel is clear (the
longest age before that pass), and the next passes read the channel's history
only from there, never the whole channel.

The log channel gets one line per pass, and only when there is something to
say: how many files the pass deleted and how many it left (the ones it failed to
delete included), each delete error once with how many files it hit, or, when
reading the history or writing the mark fails, that the pass stopped and after
how many deletes. A file already gone (deleted by hand, or by the other instance
during a deploy's overlap) counts as deleted. What a pass left is tried again
the next day. Download a backup or a daily log you want to keep longer.

When a kind or a file name changes (a new kind, a renamed file, a longer age),
delete the mark in the same deploy, so the next pass reads the whole channel
again; a pass never reads what is older than the mark:

```js
db.getSiblingDB("guild").logs_files.deleteOne({_id: "retention"})
```

**On the deploy that brings this retention**, before the first 01:00 UTC pass
after it: from that pass on, the daily logs older than 90 days go, 100 a day,
and nothing else holds them. Keep a copy first, with a full sync of the logs
tool (no `--incremental`, so every daily file still on the channel is indexed),
then copy the index somewhere safe; or download the attachments themselves:

```bash
python -m scripts.keiko logs sync
cp ~/.keiko/logs.db /somewhere/safe/keiko-logs-$(date +%F).db
```

## Watching the bot

### Operational metrics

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
| `keiko_held_entries` (a gauge read at every scrape) | `structure` (`form_sessions`, `looked_up_accounts`, `journeys`, `settings_cache`, `images`, `analytics_queue`, `debug_logs_queue`, `discord_messages`, `discord_members`, `recent_members`, `tallies`: the keys every counter buffer of `app/core/tallies.py` holds, `cooldowns`: the keys every cooldown of `app/core/cooldowns.py` holds; `levels_calls`: the members XP follows in a call, `levels_call_days`: the members it counted in a call lately, both registered by `app/commands/levels/service.py` when it is imported) | `watch_held_entries` in `app/core/monitoring.py`, when the heartbeat cog loads; a count that cannot be read is NaN |
| `keiko_hook_messages_total` | `command` (a command's key), `outcome` (`seen`: a message its hook read in a server where it is on, `counted`: one it counted, for XP a message that earned XP) | `metrics.record_hook_message`, from the command's message hook (`earn_from_message` of `levels`) |
| `keiko_voice_members` (a gauge read at every scrape) | `command` (a command's key) | the members in a call the command's voice hook follows, bots left out: `app/commands/levels/service.py`, when it is imported |
| `keiko_voice_credited_total` | `command` (a command's key), `unit` (`xp`, `seconds`) | `metrics.record_voice_credit`, each time the voice hook of `levels` credits a member: the XP of the day, the XP by the minute and the seconds in a call with someone |
| `keiko_tallies_flush_keys` and `keiko_tallies_flush_seconds` (histograms, buckets `Commands.TALLIES_FLUSH_KEYS_BUCKETS` and `Dependencies.LATENCY_BUCKETS`) | `tally` (the name a command gave its `Tallies`: `levels`) | every write of a counter buffer, a flush or an early one, with its keys and how long its bulks took (`Tallies._written`) |
| `keiko_pictures_painted_seconds` (a histogram, buckets `Dependencies.LATENCY_BUCKETS`) | `picture` (the name a command gave the picture: `profile`, the `/perfil` picture of `levels`) | every picture painted through `painting.painted` (`app/ui/painting.py`), on its thread: its count is the pictures painted, its sum the time the drawing took, never whom it was for |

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
election waits for it. A secret never travels in a URL: Twitch's
client secret goes in the body of the token request and the YouTube key in the
`X-Goog-Api-Key` header (`tests/test_outside_calls.py`).

Each interaction is counted once: a form command when it opens (a command that
raises is counted by the error handler instead), a feature a `/setup` or greeting
button opens when it raises (`run_feature_command`, which has no error handler
behind it), a click when it ends (`failed` when an effect raised, or anything
else, with the code Discord answered). The 1.5 second clock that defers a late
answer decides `deferred`, or `failed` when Discord refused the deferral itself.

### Alerts to create in Grafana

Nothing in the repository creates them; these are the expressions, with a first
threshold to tune against real traffic:

| Alert | Expression | For | What it means |
|---|---|---|---|
| Interactions failing | `sum(rate(keiko_interactions_total{outcome="failed"}[15m])) / sum(rate(discord_event_on_interaction_total{interaction!="autocomplete"}[15m])) > 0.05` | 15m | more than one interaction in twenty failed; the code label says why (`10062`: answered too late, `40060`: answered twice) |
| Event loop late | `sum(increase(keiko_event_loop_lag_seconds_count[10m])) - sum(increase(keiko_event_loop_lag_seconds_bucket{le="5.0"}[10m])) > 0` | 0m | a heartbeat tick woke up more than five seconds after its time in the last ten minutes: something blocked the loop |
| Gateway down | `max(discord_connected) == 0` | 5m | the process is up but not connected to Discord |
| Webhook sender refused | `sum by (route) (increase(keiko_webhook_refusals_total{status=~"40[13]"}[1h])) > 0` | 0m | a request was refused for its signature or its credentials in the last hour: one forged request, or a secret that no longer matches, which stops every real notice of that route without a word |
| Webhook refusal flood | `sum by (route, status) (increase(keiko_webhook_refusals_total[15m])) > 20` | 0m | a route refusing in bulk: someone is flooding it |
| Memory near the limit | `max(process_resident_memory_bytes) > 1.29e9` | 15m | the process uses 80% of the container's `MEMORY_LIMIT` (1536 MiB); the deploy's limit kills it at 100% |
| Memory growing | `deriv(process_resident_memory_bytes[6h]) * 86400 > 10e6` | 6h | the process gained more than 10 MB a day for six hours; `keiko_held_entries` says which structure grows, or none does and the growth is outside Python's objects |
| Dependency slow | `histogram_quantile(0.95, sum by (le, dependency) (rate(keiko_dependency_latency_seconds_bucket[10m]))) > 5 and sum by (dependency) (rate(keiko_dependency_latency_seconds_count[10m])) > 0.02` | 10m | one call in twenty to one dependency took more than five seconds for ten minutes: it is on its way to its timeout, and every feature behind it with it; the `dependency` label names which, and the second half keeps a dependency called a few times an hour from paging on one slow call |

`discord_event_on_interaction_total` without autocomplete is the denominator:
it counts every interaction Discord delivered, whatever handled it, and an
autocomplete is never answered by anything that counts a failure, so leaving it
in would only dilute the ratio. The two counters reset together when the process
restarts, so `rate()` keeps the ratio honest across deploys. When the process
itself is gone there is nothing left to scrape: that is the heartbeat monitor's
job, not Grafana's.

The two refusal alerts answer different questions. Twitch, YouTube and the
reminders API send a handful of requests an hour, so a secret that stopped
matching never reaches twenty refusals in fifteen minutes: the first alert fires
on a single 401 or 403, because nothing else would say the notices stopped. The
flood alert is for the other case, a stranger sending garbage.

The lag is a histogram because a gauge keeps only the last tick: after a freeze,
discord.py runs the missed ticks back to back until it is on schedule again, so
a second later the gauge reads an on-time tick and the freeze is gone. The
histogram keeps every tick, and the alert asks whether any tick in the window
was more than five seconds late (`le="5.0"` is how the client names that bucket).

### The heartbeat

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

### The version it runs

`app_version()` (`app/config.py`) reads `APP_VERSION`, which the deploy sets to
the release tag, and is the one place that does; it reads `dev` anywhere else.
The version is on every analytics envelope, every `guild.logs` document, the
`Version` field of every trace and journey message, the startup message, and
`keiko_build_info`.

## When analytics fails

| Situation | What happens |
|---|---|
| Mongo down | the batch is dropped, a warning is logged, commands keep working |
| Redis down | events and counts are unaffected, since the writer writes no Redis key; the attempts window reads 0, so the trace loses its repeated-run footnote |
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

## The event loop and its threads

Everything runs on one loop: the gateway heartbeat, every interaction, every
listener, every job. `requests`, the sync pymongo client and `time.sleep` are
synchronous, so a coroutine that reaches them directly stops the bot, and Discord
gives an interaction three seconds, so a blocking call between the click and the
acknowledgement is a failed interaction the person sees.

Mongo is reached only through the async repositories of `app/data/`, awaited on the
loop; the sync pymongo client stays in `app/migrations/` (which runs before the loop)
and the scripts. A thread job that cannot be a coroutine (the daily backup and the
archives, the YouTube hub calls, the settings cache's fallback read, a Flask webhook)
waits on a repository through the client's loop with `app.data.wait` or
`app.data.iterate`. `app.core.threads.to_thread` stays the way through for `requests`, Redis and
the other synchronous calls, and `app/forms/` never reaches them at all
(`tests/forms/test_boundary.py` refuses `requests`, `pymongo` and `time.sleep` there).
`tests/behavioral/regressions/test_event_loop_is_never_blocked.py` reads every
coroutine of `app/` and fails on a direct or indirect call to a blocking function;
its docstring keeps what it cannot see, and its `ALLOWED` list is empty and only
shrinks.

The calls a thread takes run on Keiko's own pool, not asyncio's: `DiscordBot.setup_hook`
calls `app.core.threads.install` before any cog loads, and `app.core.threads.to_thread`
hands every call to `Dependencies.BLOCKING_IO_THREADS` threads named `keiko-io`. The
loop's own work, the host name lookup and the TLS handshake of every new Mongo
connection and every Discord request, runs on `Dependencies.LOOP_IO_THREADS` threads
named `keiko-loop`, the loop's default executor, so a burst of thread jobs waiting on
Mongo through `app.data.wait` never leaves the lookups their reads wait for without a
thread (`tests/behavioral/regressions/test_cache_and_data.py`, which also refuses
`asyncio.to_thread` and `run_in_executor` anywhere else in `app/`). `app.data.wait`
gives up after `DBConfigs.MONGO_THREAD_WAIT_SECONDS` with a `TimeoutError`, cancelling
the read, so no thread waits forever on a loop that is gone. What a thread is handed never walks
Discord's cache, which the loop changes as servers and channels come and go: `/admin
overview` counts servers, members and channels on the loop and hands over only its Mongo,
Redis and Twitch reads.

A stop has thirty seconds before Docker kills the process (step 1 of "What a deploy
does to the running bot"). Closing the loop drops the calls still queued and waits for
none under way; closing the bot unloads the Analytics cog, which gives a flush writing
its batch up to `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` to end before its last
flush; the pool calls under way and the changes being written (`analytics.written`)
get as long again each, and only then the log writer and the Mongo client close. What
is logged after the loop is gone is written by `run` on a loop and a client of its
own, bound with `app.data.bind_loop` (`tests/behavioral/contracts/test_graceful_stop.py`).

## Reading the logs

The Discord channels render logs for a person to read, and rendering costs
information: `format_traceback_message` keeps the last 15 frames and 3000
characters. The container has no volume, so its log file goes with each deploy.
Three pieces keep everything:

| Piece | Where | Holds |
|---|---|---|
| `StoredLogsHandler` | `app/logger.py` | every record, into a queue |
| `guild.logs` | Mongo, 30-day TTL | the hot window, with the full traceback |
| daily `.jsonl.gz` | the logs files channel, 90 days | the archive, one file per day |

The daily files carry guild, user and session ids, so the channel keeps them 90
days (`Commands.DAILY_LOGS_RETENTION_DAYS`), and the `keiko_log.log` text files the
rotating handler posts beside them as well ("What the logs files channel keeps",
above). Every document names the release that wrote it (`app_version`), so a line from
before a deploy and one from after it never read alike.

Inside 30 days, query `guild.logs` directly; `session_id` returns every line of
one interaction. Older than that, up to 90 days, the daily files are the source,
and `python -m scripts.keiko logs sync` indexes them into a local SQLite with
full-text search (the channel holds nothing older; what a local index already read
stays on that machine):

```bash
python -m scripts.keiko logs sync --incremental   # index new daily files
python -m scripts.keiko logs errors --since 7d    # repeated failures, grouped
python -m scripts.keiko logs query "ConnectionError" --traceback
python -m scripts.keiko logs query --session a1b2c3
```

`scripts/` never ships in the deploy image and `app/` never imports it
(`tests/scripts/test_scripts_boundary.py`).

How a log call becomes one message per unit of work (the trace, its boundaries,
silent and quiet traces) is `docs/analytics.md`, "The trace".

### The journey

A configuration attempt spans many interactions, whose traces are quiet, so a
form session posts one message, its journey (`app/core/journey.py`), edited until
the session ends. A saved session reads as a summary:

```
✅ Setup Saved
`/setup`
User @rukasu · Guild `1` · Source `slash` · Admin `yes` · 1m26s · saved
`00:18:10` `/setup` started
`00:18:10` setup opened
`00:19:08` ⚠️ `Link or Website` rejected — link-not-recognized (try 1)
`00:19:36` 🟢 feature enabled
`00:19:36` ✅ saved: Link Settings, Permissions, Your Links · 1 item · 9 steps, 1-5m
• session 3cf778 | 2026-09-14 00:18:10
```

A session that went wrong keeps every step:

```
❌ Command Error
`/setup`
User @rukasu · Guild `1` · Source `slash` · Admin `yes` · 52s · failure
`00:18:10` `/setup` started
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
or an expiry keeps every step, because that is when the path matters, and
`rebuild` applies the same rule. A failed commit emits `feature.commit_failed`
with the commit kind, the step and the exception type, and the journey closes as
`❌ failure` with that line.

Outcomes: `✅ saved` · `🔧 edited` · `🚫 discarded` · `⏸️ paused` · `▶️ resumed` ·
`🛑 disabled` · `⌛ abandoned` · `❌ failure` · `⏳ in progress`.

A panel stays open after an edit, a pause and a resume, so those are steps of its
story (`ACTIONS`, beside an item added or removed), never its end: the story closes
when the panel does, named by its last change (`observability.ended_as`), and the
adapter names that change from the commit too (`journey.acted`, through
`observability.saved_change`), so the name holds with the events off. A delete
(`feature.disabled`) still ends the story at once. `rebuild` reads an expired panel
as its last change, not as abandoned. A setup ends on its activation card; the panel
its button opens is a manager of its own, with its own `feature.manager_opened` and
its own story.

An edit lists **which fields changed and nothing else** — never a value, before
or after. The values already live in the feature's document; the log has no reason to
hold a second copy.

The 24h history of the same feature in the same server is read **once, when the
journey opens** (`analytics_reports.setup_sessions(feature, guild_id=, since=)`), one
query bounded by that window. The read is a task on the running loop (`journey._read_recent_attempts`), so
the form never waits on it: the footnote is set when it lands, which is before the debounced
first render unless the read is slower than that, and then the next render
carries it.

Discord's message-edit bucket is **per channel**, and every session writes to the
same log channel, so a session is not rewritten on every step. It is published
when it opens, when it ends, and when a failure happens: two calls for a normal
session. `publish_journey` is scheduled, never awaited by the caller: a form step must
not spend part of Discord's three-second window on a round trip of ours.
Renders are debounced (`ANALYTICS_JOURNEY_DEBOUNCE_SECONDS`) and coalesced.
Losing a frame costs a frame, never the command.

Every line of a journey came from an event that is already stored, so
`journey.rebuild(session_id)` reconstructs the story from the session's interactions
(`{session_id, ts}`) and the server's changes since its first one.
`JourneyRefreshButton` (`app/core/journey.py`), a `DynamicItem` whose custom id
carries the session, keeps working across restarts and repairs a stale message: a
session interrupted by a restart, stuck on `⏳ in progress`, is recomputed from
storage, `⌛ abandoned` included once the view's lifetime has passed.

The shared listeners run `Runtime.sweep` every `ViewConstants.FORM_SWEEP_SECONDS`
(`Events.sweep_forms`, `app/core/events.py`). A pass hands every due session to
`decide` as `Expired` through `Runtime.expire_stale`, under a quiet trace; the
decision emits `setup.abandoned`, and the adapter closes the journey and takes the
controls off the message; the same pass forgets closed sessions past their deadline,
with their adapter state. A session's deadline counts from its last accepted event
(`FormSession.touched`; `ViewConstants.LONG_TIMEOUT_SECONDS`), and a parent waiting
on a child still in use is not due. Taking the controls off needs the latest
interaction's token, which Discord honours for fifteen minutes
(`DiscordLimits.INTERACTION_TOKEN_SECONDS`), so a pass past that window closes the
journey without calling Discord, and the next click on the message closes it
through its own interaction. A manager panel that saved a change
(`FormSession.changes_saved`) ends `completed` when it expires or another panel's
Disable closes it, never abandoned, its story closed as its last change (`➕ added`,
`➖ removed` or `🔧 edited`); a panel that saved nothing still ends abandoned.

Every completed root session closes its own story in `Runtime._close`: a pause,
resume or disable from the panel ends as `⏸️ paused`, `▶️ resumed` or
`🛑 disabled` and an activation as `✅ saved` (`observability.completed_as`, read
from the decision's `Finalize`), through `observability.ended_as`. The
`feature.*` events usually close it first; the adapter's close is what keeps a
story from staying `⏳ in progress` in memory when they never reach the journey
(`ANALYTICS_ENABLED=false`). Otherwise, with the events off, the journey has
nothing to render, and the log falls back to the per-interaction trace.

An error that names a form session gets a ✅ reaction once the same person uses
the same feature in the same server without a failure, in that session or a new
one (`journey.recovered` with `journey.recovery_key`, called from
`observability.log_effects`): the person carried on. An error nobody got past keeps
none, and the handler forgets a pending error after
`Commands.ANALYTICS_RECOVERY_WINDOW_SECONDS`.

## Reading the analytics

Analytics that waits to be asked for does not get read, so the surfaces are
ordered by how little effort they need.

### The weekly digest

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
skips or duplicates a week. A quiet week still gets a message: a digest that
sometimes fails to arrive makes you doubt it every week. The guild count comes
from the bot (`len(bot.guilds)`), never from the analytics lifetimes, which exist
only for the guilds that did something. "Delivered value" is the window, read from
each server's daily counts, never a lifetime's `last_value_at`; the joined, left and
delivered totals come from Keiko's own `day:YYYY-MM` counters. The drop-off and
step-time sections are rebuilt from the raw events, so they cover the 90 days those
are kept, and say so. Tunables live in `Commands.ANALYTICS_DIGEST_*`.

### /admin insights

One command, eight reports, built on `ReportBrowser` (`app/ui/report_browser.py`), a
generic primitive: a select swaps which section is on screen and **edits** the
message rather than sending another one. Sections are built lazily, so an expensive
report only runs when you ask for it.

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

A repeated attempt adds a footnote to the log message of the run itself
(`analytics.count_attempt` + `Trace.footnote`), so "why did they run it again"
is answered in place. The count runs in a thread while the command runs
(`analytics.counting_attempt`), and the footnote is written however the command
ends, so the run that raised keeps it.

Two reading rules the surfaces enforce for you:

- **N is always shown.** With fewer than a hundred guilds a percentage without
  its population is noise, and the churn section says so explicitly below 30.
- **Correlation is not cause.** Discord does not report why a bot was removed,
  and a slow step is not proof of confusion. Both screens carry that caveat in
  their own footer.

### Settings nobody uses

`analytics_reports.config_usage(feature)` answers "which configuration options
does nobody touch" by reading what is already stored, so it covers every guild
configured before analytics existed:

1. `configurable_fields(feature)` enumerates every configurable key from the
   compiled form, and the `defaults:` its step declares for them;
2. `feature_config_states(feature)` (`app/core/cogs.py`) reads every guild's stored
   configuration **in the shape the form names it**;
3. each field gets a fill rate, and a field whose **YAML declares its options**
   also gets the distribution of chosen values.

A YAML-driven cog stores exactly the keys its form names, so its document *is*
that shape and `GenericCogFeature.config_states` just reads the collection. A
feature that owns its persistence stores other keys (birthdays keep the channel as
`channel_id`, fold three settings into a nested `default_message` and keep the
birthdays in `guild.members`), and reading its raw document would report settings
every guild uses as used by nobody.
Such a command overrides `config_states` on the `FeatureModule` its own
`service.py` declares (`BirthdayFeature.config_states` in
`app/commands/birthdays/service.py`), with the translation the **manager already
renders** (`birthday_manager_cog_data`), and `feature_config_states` reaches it
through `feature_for(feature)` (`app/forms/features/`), which reads the registry
(`app/core/commands.py`), never by importing the command, so the report depends on
no command and no command imports the report. One mapping, two consumers: a report
cannot disagree with the screen. A new command with its own storage overrides that
one method the same way, or, better, keeps the form's keys and needs nothing.

A setting the YAML gives a `default:` is in effect in every guild whether or not
a document stores it (nobody stores `block_links / mode`, and all of them run
`block_all`). `configurable_fields` carries that default, and both surfaces print
`— all on the default \`block_all\`` next to a zero, because the section is read
as a list of settings to delete.

The privacy line is the same one the engine uses, and it is structural:
`analytics.records_raw_choice(node)` returns true only when the YAML itself
declares where the value comes from (`options:`, a boolean toggle).
A typed answer, a channel id and a role id never qualify, whatever the step
type is called. `test_no_free_text_or_id_field_of_any_form_is_ever_tabulated`
sweeps every real form to keep that true as forms change.
