# Data model

Where Keiko keeps each kind of data, and where a new command's data goes. Read it
before you add a collection, a field every document carries, an index or a Redis
key. How the change then reaches the database is in `docs/migrations.md`.

## The rules

- **The database is the scope.** `keiko` is Keiko as a whole, with no server as
  its owner. `guild` is what belongs to one server. `events` is what happened.
  `analytics` is numbers. `traces` is for debugging. `migrations` is the runner's.
- **The collection is the access pattern.** Split when the retention changes, when
  the moment of the write changes, or when who reads it changes. Never split by
  command name: `guild.members`, not `guild.birthdays`.
- **The field says who writes it.** `options` is what a person chose. `state` is
  what Keiko keeps on its own. A person never writes `state`, and Keiko never
  rewrites `options`.
- **The event says who caused it.** `events.changes`: someone changed something.
  `events.activity`: a command acted. `events.interactions`: someone asked for
  something.
- **Hot data lives apart from cold data.** What changes on every message (XP,
  giveaway entries) gets its own collection and batched writes, away from the
  documents that are mostly read.
- **`_id` is the natural key.** `"{guild}"`, `"{guild}:{cog}"`, `"{guild}:{user}"`,
  `"twitch:{login}"`. A lookup by `_id` needs no other index, and a repeated write
  cannot create a second document.
- **One fact, one place.** What happens becomes one event, once. Counts and
  summaries come from it through the analytics writer (`app/core/analytics_writer.py`). No feature increments a
  counter.
- **Redis never holds the truth.** Only four key prefixes, each by role, and every
  key has a TTL: `cache:` (a copy of a document), `claim:` (I already did this),
  `throttle:` (do not try again yet), `window:` (a count over a short period).
  Losing Redis loses speed, never data.
- **Every in-memory structure has a ceiling.** A cache in the process is an LRU of
  a declared size. What does not fit goes back to the database.

## The layout

| database | collection | one document per | holds |
|---|---|---|---|
| `keiko` | `settings` | Keiko (one document) | `options`: presence, the prefix of a new server, Keiko's owner, the operator server and channels |
| `keiko` | `integrations` | integration | `options`: on or off, the settings it needs |
| `keiko` | `subscriptions` | external account Keiko follows (`twitch:{login}`, `youtube:{handle}`, `kick:{slug}`) | `state`: the last live, the hub confirmation, Kick's broadcaster id and subscription id |
| `keiko` | `schedules` | thing set for a time | a reminder on the reminders API, or a job due on Keiko's own loop at its `due_at` (a YouTube hub renewal, a live's next check, the roles by time daily pass) |
| `guild` | `settings` | server | `options`: language, time zone, prefix; `state`: owner, Keiko present, joined, left |
| `guild` | `cogs` | server and cog | `enabled`, `options` (what the form saved), `state` (what Keiko learned, `schema_version` included) |
| `guild` | `members` | server and member | `options`: the birthday; `state`: what Keiko keeps about the member |
| `guild` | `messages` | message Keiko posted and will edit | the cog, the subject, the channel, the message id |
| `guild` | `logs` | log record | the debug logs, with the full traceback; 30 days (`docs/releasing.md`, "Reading the logs") |
| `guild` | `logs_files` | one mark (`_id: "retention"`) | how far back the logs files channel holds none of Keiko's files past their age (`docs/releasing.md`, "What the logs files channel keeps") |
| `guild` | `analytics_archives` | month posted as a file (`_id` the month, `2026-09`) | `posted_at`, `events`, `files`; kept, twelve a year (below, "The monthly archive") |
| `events` | `changes` | change | what changed in a config, in the server settings or in Keiko's presence; written at once, kept forever |
| `events` | `activity` | thing a command did | a blocked link, a delivery Discord refused, a greeting; written in the batch, 90 days |
| `events` | `interactions` | thing someone asked for | a command, a button, a setup, a failure; written in the batch, 90 days |
| `analytics` | `counts` | server and month | how many of each event type, day by day; 400 days after its last update |
| `analytics` | `lifetime` | server | setups, value delivered, errors, size; 365 days after Keiko left the server |
| `analytics` | `keiko` | Keiko-wide counter | totals across every server; kept, since they name no server and no member |
| `traces` | `runs` | unit of work that failed, logged an error or took over 2 s, and form session that failed or lasted over 15 min | the trace with its bounded lines, written in the batch; 30 days |
| `migrations` | `changelog`, `lock` | applied file; the one lock | the ledger and the lock of `docs/migrations.md` |

Only the analytics writer writes to `analytics`. The Stream Elements channel id is
not a subscription: it stays in the feature's `guild.cogs` document, under `state`.
The bot no longer reads the collections of v0.9 the data migrations copied from
(`guild.moderations` and the seven `guild.{cog}`, `configs.*`, `audit.*`,
`reminders.birthdays`, `notifications.*`, the `events.{cog}`,
`guild.analytics_events`, `guild.analytics_guild_month`,
`guild.analytics_guild_profile`, `guild.blocked_links`, `guild.block_links_totals`);
dropping one is a schema file of its own, once no deployed version reads it
(`docs/migrations.md`, "The rules").

## The documents

`guild.settings` and `guild.cogs` share one shape: what a person chose apart from
what Keiko keeps.

```
guild.settings
{
  _id: "921659827523051530",
  options: {language: "pt-br", timezone: "America/Sao_Paulo", prefix: "ke!"},
  state: {owner_id, present: true, joined_at, left_at},
  updated_at
}

guild.cogs
{
  _id: "921659827523051530:stream_elements_commands",
  guild_id, cog: "stream_elements_commands",
  enabled: true,                       the only answer to "is it on?"
  options: {streamer: "shroud"},       what the form saved
  state: {channel_id: "5f...", schema_version: 1},   what Keiko found out on its own
  created_at, updated_at,
  updated_by: "287394712398"           the member who last saved; Keiko's own writes leave it
}

guild.members
{
  _id: "921659827523051530:287394712398",
  guild_id, user_id,
  options: {                           what the member chose, one key per cog
    reminders_birthday: {date: "05-12", month: 5, day: 12, message, image, self_edit_count}
  },
  state: {                             what Keiko learned: the name, then one key per cog
    display_name: "Ana",
    reminders_birthday: {last_celebrated_year: 2026}
  },
  created_at, updated_at
}

keiko.schedules
{
  _id: "birthday:921659827523051530:05-12",   or "youtube_renewal:{handle}", "youtube_live:{video_id}"
  kind: "birthday",                    or "youtube_renewal", "youtube_live"
  reminder_id: "4001",                 always text; null while the reminders API refused it (and for a kind the loop runs)
  due_at,                              when it is due: the reminder fires, or the loop hands it to its kind's command
  expires_at,                          renewals only: the TTL drops one nothing renewed
  attempt,                             a kind the loop runs again: how many times it was read past its time (youtube_live)
  created_at, updated_at
}
```

Each collection has one async repository in `app/data/<database>/<collection>.py`,
reached as `data().<database>_<collection>` (`data().guild_cogs`,
`data().keiko_schedules`); its methods are the collection's generic operations.

`app/data/guild/cogs.py` hands the app the flat feature document it always read,
`{guild_id, enabled, **options, state: {...}}`, and splits it back on a write, so a
feature module never names `options`. What Keiko learns on its own goes through
`data().guild_cogs.set_cog_state(guild_id, cog, fields)`. The birthday config keeps the form's keys
(`channel`, `notification_time`, `mention`, `mention_roles`, `default_message`,
`self_registration`, whether a member adds their own birthday with `/birthday`, `true`
unless the admin closed it, `data/0013`; the old
`mention_everyone` stays one release, unread, since `data/0008`); its time zone is the
server's. Who a notice pings is its own field too: each Twitch and YouTube item keeps
`mention` (`none`, `everyone`, `here` or `roles`) and, for roles, `mention_roles`, and
the send passes Discord only what those name (`app/core/mentions.py`).

`app/data/guild/members.py` does the same per member: `find_member_option(guild_id,
user_id, cog)` returns `{guild_id, user_id, **options[cog], state: {display_name,
**state[cog]}}`, and the file never names a cog. What a birthday is (its defaults, the
merge that keeps `self_edit_count`, the year celebrated) lives in
`app/commands/birthdays/service.py`. `app/data/keiko/schedules.py` takes the kind:
`schedule_id(kind, *subject)`, `find_schedules_by_reminder(reminder_id, kind)`,
`find_schedules_missing_reminder(kind, limit)`; each kind's ids live in the service
that owns it (`birthday_schedule_id`; `youtube_renewal_id` in
`app/integrations/youtube/hub.py`, shared by every YouTube command; `live_schedule_id`
in `app/commands/youtube_live/service.py`).

`keiko.settings` is one document, `_id: "keiko"`:
`options {presence: {status, activity, description}, prefix, owner_id, operator: {admin_guild_id, admin_*_channel_id...}}`,
the operator ids stored as numbers. `keiko.integrations` is one document per
integration, `_id` its name, `options` its switch and settings; the backup leaves it
out.

The member's display name sits next to the birthday. `/birthday`, the panel's Add and
the birthday post refresh the copy; it is read only where the member cannot be
fetched, and it is never the truth about the member. Removing a birthday keeps
`state`, so a member removed and added again is not celebrated twice in a year.

For a kind on the reminders API (`birthday`, `youtube_renewal`), Keiko writes
`due_at` when it saves the schedule and when a reminder fires, and no code decides
anything by it: the reminders API fires each reminder. A kind a command declares in
`Command.schedules` is run by Keiko itself: every `Commands.SCHEDULES_CHECK_SECONDS`
the loop reads the entries of those kinds with `due_at <= now`
(`find_due_schedules`, the `kind, due_at` index of `schema/0003`) and hands each
kind's batch to its command, as a task of its own (a kind still running is left out
of the next tick), which deletes or moves each entry. The schedules
`data/0004` copied hold `due_at: null` until Keiko writes them again.

`youtube_live` is the first kind the loop runs: a live YouTube says is scheduled is
saved due at its `scheduledStartTime` with `attempt` 0, and a later notice of the same
live moves it. When it is due, one `videos.list` reads every due live (50 ids a
unit): one on air is announced and its entry deleted; one still to come with a later
time waits for it again (`attempt` 0); one still to come past its time is read again
`Commands.YOUTUBE_LIVE_RETRY_MINUTES` (2, 5, 10, 20, 40, 80) after it, `attempt` counting
the steps, and dropped after the last; one over, gone or no live is dropped. A YouTube
that does not answer leaves every due entry for the next pass.

`guild.messages` is read by `_id` to edit one message, and counted by `cog, subject`
(`count_messages`, the index of `schema/0007`) to know whether a command posted
anything about a subject in any server: a YouTube live's end edits only the notices
of a live Keiko announced, saved under its video id.

A reaction roles menu is a `guild.messages` document too, its subject the menu's id, a
hex string Keiko writes in the saved menu's own `state` (`{menu_id}`, never an answer
of the form) when the menu is added and keeps when it is edited. A save posts the
menu, or edits its message where it still is and posts it again when someone deleted
it; removing the menu or turning the feature off deletes the message and its
document. A menu of reactions keeps the emoji the admin chose for each role in its
item, `emojis` (`{value: {<role id>: <emoji>}}`: a character emoji, or a server's as
`<:name:id>`), a role it does not name wearing the number of its place; Keiko reacts
with each one and finds a member's reaction's role by it, a server's emoji by its id.
A menu saved with no kind, no side image or no emoji per role
(`options.menus.values[].kind`, `picture`, `emojis`) reads as a menu of a select with
no image beside its title, each role wearing its number on a menu of reactions
(`menu_of` in `app/commands/reaction_roles/service.py`), so those fields need no
migration. `posted_message` and `delete_posted` (`app/core/posted.py`) find and delete such a
message for any command, by its key and subject.

One schedule per server and date holds the reminder every birthday on that date
shares, so a date cannot get a second reminder. A reminder from before each server
had its own may still sit on several servers' schedules; it is deleted only when the
last of them goes.

Every event has the same envelope. The collection says who caused it, and with
that its retention and the moment it is written.

```
events.changes | events.activity | events.interactions
{
  _id, ts,                             ts in UTC
  type: "link.blocked",                declared in app/analytics/catalog.yml, with its collection
  guild_id, cog: "block_links",        text, or null for an event of no server or no cog
  actor: {kind: "user", id},           user, bot or job; the id of the member, or of Keiko
  trace_id, session_id,                the trace that recorded it, the form session
  props: {host, link, rule, mode, reason, match, deleted, channel_id},
  v: 1                                 the catalog version of the props
}
```

One call writes every event: `analytics.record(type, guild_id=, cog=, actor=,
props=, session_id=)` (`app/core/analytics.py`, `docs/analytics.md` §1).
A change is written at once and kept; activity and interactions are written in
the analytics writer's batch and expire 90 days after `ts`; a type whose
collection is `none` (`value.delivered`) has no document and is only counted.
`app/data/events/{changes,activity,interactions}.py` read and delete them by
server, cog, type, time and actor, every read with its Mongo limit, and never
name a command: a command's prop paths (`props.host` for the sites block links
counts) stay in its service. A history reads at most `EVENTS_HISTORY_READ_LIMIT`,
the /admin guild timeline `ANALYTICS_TIMELINE_READ_LIMIT` from each collection, and
a report the newest `ANALYTICS_REPORT_READ_LIMIT` events of its type. Counts by type,
by site or by member are aggregations (`count_by_field`), never a read of
every document.

`analytics.counts` is one document per server and month, with the day's counts
inside it: `{_id: "{guild}|2026-11", guild_id, month, days: {"10": {"link_blocked|block_links": 4}}}`
(the type loses its dots, which an update path would read as nesting).

## Analytics storage

`analytics.keiko` holds, per month, `day:YYYY-MM` (every server summed, by day) and
`commands:YYYY-MM` (each command's calls, failures, error types and latency buckets,
by the edges `Commands.COMMAND_LATENCY_EDGES_MS`), and the tallies the catalog
declares: `blocked:total` and `blocked:site:{host}` (`{_id, host, blocked}`), one
for each `link.blocked`. A
site is the full host as it was blocked (`www.` dropped, subdomains kept), never a
path or a link. Per site and per member a server keeps only its `link.blocked`
activity of the last 90 days, which disabling block links deletes; its all-time
total is its lifetime's `features.block_links.value_count`.

`analytics.lifetime` is what every dashboard reads, so a screen costs one document
instead of a collection scan. It is also the frozen snapshot `guild.removed`
reports, which is why that event is emitted **before** `remove_all_cache_by_guild`
runs in `on_guild_remove`. The writer advances it as each event's `lifetime` block
in the catalog declares (`docs/analytics.md` §4); the admins a server had are kept
once each, up to `Commands.ANALYTICS_LIFETIME_ADMINS_MAX`, in `admins_count`.

### The current size of a server

`guild.joined` carries the size bucket of the day Keiko joined. Once a day
(`Analytics.measure_guild_sizes`, `app/core/jobs.py`, at
`ANALYTICS_ARCHIVE_HOUR:ANALYTICS_ARCHIVE_MINUTE` UTC) every guild Keiko is in
that has a lifetime gets `size_bucket` (the same `bucket_size` vocabulary:
`<50`, `50-500`, `500-5k`, `5k+`) and `size_measured_at` on it, in one bulk write
off the loop (`analytics_writer.record_guild_sizes`), so a report can compare large
servers with small ones. It is a measurement, not an event: nothing goes to the
event collections or the queue, and the lifetime is written through the same
`lifetime_operation` the writer uses, with `upsert=False`. It never creates a
lifetime: a lifetime is still born from a guild's first event, so the reports keep
counting the guilds they counted, and a guild `/admin forget` erased stays
erased. A guild whose member count Discord does not report is left as it was.

### The monthly archive

Activity and interactions live 90 days, then only the daily counts remain, so each
month also leaves as a file a funnel can be rebuilt from (changes are kept for good
and not archived). The `Analytics` cog (`Analytics.archive_months`,
`app/core/logs_archive.py`) runs a pass every day at the same hour and posts, oldest
first, every complete month no pass has posted whose first day the raw events still
reach (`logs_archive.months_to_archive`), on the logs files channel: one message in
Keiko's voice (`texts.admin_logs.monthly_events`) with the file attached, then the
month's mark in `guild.analytics_archives`. A day the bot was down, a pass that failed, or a
month that failed alone (it never holds the months after it) is caught up by the
next pass while the month's first day is inside the 90 days; a month that
started earlier has already lost its first events and is left. A month without
events posts nothing.

A month goes out at least once, not exactly once: a pass that fails after a file
went out posts the whole month again on the next pass. Both copies hold the same events, but each hashes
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
blocked link's address). The catalog declares no property that names a person or
a server, so the file rebuilds a funnel without telling servers apart.

The session id leaves only as a keyed hash: the daily log exports on the same
channel carry the stored one next to the guild and user ids, so the archive
writes `blake2b(session_id, key, digest_size=8)` instead, under a key drawn for
each monthly pass (`secrets.token_bytes`) and never stored. A session still groups
its events inside a month's file, but no line matches a stored session id or
another pass's hash, and the daily exports a line could be matched to by its `ts`
are deleted after 90 days.

Though it names no one, the file is sealed to the age public key the daily
backup uses too (`logs_archive.seal`, SSM `/keiko/backup/age_public_key`,
`BACKUP_AGE_PUBLIC_KEY` locally), and only the private key, which the bot never
holds, opens it. Without a valid public key nothing is read or posted, the log
channel says why, and every month still inside the 90 days is posted by the
first pass after the key exists.

The file is `keiko_events_<YYYY-MM>.jsonl.gz.age`: gzipped relaxed Extended JSON
Lines, one event per line, oldest first, each read by its catalog version `v`. The logs tool ingests only `.log` and `.jsonl.gz` from that channel, so it
never takes the archive for log records. A month over the channel's upload limit
once sealed (`logs_archive.plaintext_limit`) is split in halves of the month, as
many times as it takes, into `keiko_events_<YYYY-MM>_<n>-of-<total>.jsonl.gz.age`.
Opening one is `docs/releasing.md`, "Backup and restore".

## Redis

Redis holds four roles, each one a key prefix, and every key has a TTL. Nothing
in it is the truth: a lost key costs a read of Mongo, a repeated call or a count
that starts again.

| Role | Means | Key | TTL |
|---|---|---|---|
| `cache:` | a copy of a document or an answer | `cache:cog:{guild_id}:{cog}` (`DBConfigs.CACHE_COG_KEY`) | 5 min, 1 min when the server has none |
| | | `cache:stream_elements:commands:{channel_id}` (`Commands.CACHE_STREAM_ELEMENTS_COMMANDS`) | 24 h, 5 min with no command |
| | | `cache:picture:{digest}` (`DBConfigs.CACHE_PICTURE_KEY`), the link one of Keiko's own pictures (a step strip, an intro GIF) was uploaded to, by the digest of its content, so a restart draws the same link | while the link stays good to draw: its `ex=` less an hour, about 23 h |
| | | `cache:reply:{guild_id}:{subject}:{user_id}` (`ViewConstants.REDIS_KEPT_REPLY`), the token of a member's click on a public message (a role menu, by its id) and the private reply it sent, so the member's next click edits that reply (`app/core/replies.py`) | 14 min (`ViewConstants.KEPT_REPLY_SECONDS`), under the 15 Discord keeps a click's token |
| `claim:` | this was done once already | `claim:twitch:live:{streamer}:{started_at}` (`Commands.REDIS_TWITCH_LIVE_CLAIM`) | 24 h |
| | | `claim:youtube:video:{video_id}` (`Commands.REDIS_YOUTUBE_VIDEO_CLAIM`) | 7 d |
| | | `claim:youtube:live:{video_id}` (`Commands.REDIS_YOUTUBE_LIVE_CLAIM`), whichever of the hub's notice and the due pass sees the live first | 7 d |
| | | `claim:kick:live:{streamer}:{started_at}` (`Commands.REDIS_KICK_LIVE_CLAIM`) | 24 h |
| | | `claim:kick:event:{message_id}` (`Commands.REDIS_KICK_EVENT_CLAIM`), one message Kick may deliver again, given back when the command could not take it | 24 h |
| `throttle:` | do not try again yet | `throttle:stream_elements:channel:{streamer}` (`Commands.REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE`) | 5 min |
| | | `throttle:stream_elements:warned:{streamer}` (`Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE`) | 30 min |
| `window:` | a count over a fixed period | `window:attempts:{guild_id}:{feature}` (`Commands.REDIS_ATTEMPTS_WINDOW`) | 24 h from the first count |
| | | `window:report:{user_id}` (`Commands.REDIS_REPORT_WINDOW`), the reports a member sent that reached the team: counted before the post, given back (`INCRBY -1`) when the send is refused or nothing is posted | 24 h from the first count |
| | | `window:youtube:unseen:{video_id}` (`Commands.REDIS_YOUTUBE_UNSEEN_WINDOW`), the hub's deliveries of a video YouTube does not show yet: each one answered 503 so the hub delivers it again, until `Commands.YOUTUBE_UNSEEN_RETRIES`, then 204 | 24 h from the first count |

- A key template lives in `app/constants.py`, named `REDIS_*` or `CACHE_*`, and
  starts with its role. Every write goes through `app/core/cache.py`.
- A write sets its TTL in the same command or the same pipeline: `setex`, a claim
  with `SET NX EX`, a window with `SET NX EX` then `INCRBY`. A window's TTL is set
  by its first count only, so it closes on time however busy the server is.
- A new key family is one of the four roles. A count that must last belongs in
  `analytics`, through an event, never in Redis.
- `python -m app.migrations redis-check` fails on any key without a TTL and warns on
  one outside the four roles that has a TTL; the release runs it after
  `redis-cleanup` (`docs/releasing.md`).

## A new command: seven questions

Ask them in order. Each "yes" says where that part of the data lives. Most
commands answer yes to two or three of them.

| # | question | if yes |
|---|---|---|
| 1 | Is it something an admin configures? | `guild.cogs`, in `options`, through the command's form YAML |
| 2 | Does Keiko remember something about a member that changes rarely? | `guild.members`, one field per feature |
| 3 | Does it change on every message? | a collection of its own for the hot data, written in batches |
| 4 | Is it a message Keiko posted and will edit? | `guild.messages` |
| 5 | Does it happen at a set time? | `keiko.schedules` |
| 6 | Is it an external account Keiko follows? | `keiko.subscriptions` |
| 7 | Did something happen? | `events.changes`, `events.activity` or `events.interactions`, with its type in the catalog; the number comes from it, in `analytics` |

Then, for every new collection or query: a schema file declares the collection and
its indexes (`docs/migrations.md`), and the query-plan test proves every query of
`app/data/` uses an index.

### Examples

| command | config | data | event | schedule and memory |
|---|---|---|---|---|
| XP and levels | `guild.cogs`: XP per message, ignored channels, roles per level | `guild.levels` (hot): xp, level; index `{guild_id, xp: -1}` for the ranking | `activity`: `level.reached` | the cooldown and the XP summed in memory, one batched `$inc` about every 10 s |
| Server blacklist | `guild.cogs`: words, members, the action | none | `activity`: `message.blocked` | the rules compiled in memory, as Block Links does |
| Keiko blacklist | none | `keiko.blocklist`: `user:{id}` or `guild:{id}`, the reason, until when | `changes`: who blocked | the whole list in memory, reloaded every minute |
| Role by time (inside Auto Roles, `default_roles`) | `guild.cogs`: the rungs in `options.role_ladder` (up to 5, a time and one role each, the time an amount of days, weeks, months or years stored as the span `time` (`P7D`, `P3W`, `P5M`, `P1Y`), kept shortest first and one per calendar span), each with its own start in the item's `state.since`, the moment from which a member who reaches it counts: written as the rung is saved (a setup, an Add, or an edit that changes its time, kept by any other edit), cleared when the admin says yes to giving it at once, kept when they say no; a rung with no start counts every member, and `data/0009` gives a document from before the ladder its empty `role_ladder`; whether a member stacks every time role reached in `options.role_ladder_accumulate` (`{style: "boolean", values: bool}`, off by default: only the highest stays, the others are taken), which `data/0014` gives a document from before the choice, off | none: the time counts calendar days, weeks, months and years from Discord's `joined_at` in the server's zone (a month too short for the day ending on its last day), so a member who leaves and comes back starts again | `activity`: `value.delivered` per member moved to a rung | `keiko.schedules`: `role_ladder:{guild_id}`, due at the server's next midnight in its time zone, moved there by each pass and on every save (a save keeps a pass already due, so one just after midnight never puts off the day's pass), dropped when paused, deleted or left without rungs; the passes due together run `Commands.DEFAULT_ROLES_LADDER_SERVERS_AT_ONCE` servers at a time |
| Warnings | `guild.cogs` | `guild.members`: the warning count | `activity`: a warning, with the reason | `keiko.schedules` when a warning expires |
| Giveaways | `guild.cogs` | `guild.messages`: the post; `guild.entries` (hot): who entered | `activity`: the winner drawn | `keiko.schedules`: the end |
| Tickets | `guild.cogs` | `guild.messages`: the panel; `guild.tickets`: the open tickets | `activity`: opened, closed | none |
| Reaction roles | `guild.cogs`: up to three menus (channel, title, text, footer, image, mode, roles, and `reply`, the message a member who picks a role gets, with `reply_mode`: Keiko's (`default`), the admin's own (`custom`) or none, `data/0012`), each with its id in its `state` | `guild.messages`: each posted menu, by menu id | `value.delivered`: a role given | none |

Notifications for a new streaming platform follow Twitch. Take Kick
(`notifications_kick`, `app/commands/kick/`):

- the admin's choices (which Kick channels, which Discord channel, the message)
  are one `guild.cogs` document per server, in `options`;
- each Kick channel Keiko follows is one `keiko.subscriptions` entry,
  `kick:{slug}`, with `state` holding the broadcaster id and the subscription id
  Kick gave (written when the first server follows it, cleared when the last one
  leaves, and kept again by the daily resync) and the last live it saw. Many servers
  can follow the same channel and it is still one entry;
- the announcement Keiko edits when the live ends is a `guild.messages` document;
- "announced once" is a `claim:` key in Redis with a TTL;
- the announcement itself is an `events.activity` event, and its count comes from
  it.

No step needs a collection named after the command, and none needs Python outside
the feature module and the `app/data` repositories it awaits.
