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
  something. `events.commands`: one run of a command ended.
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
- **What names a server leaves with it.** Every document of a server is erased 400 days
  after Keiko leaves it (`app/core/retention.py`; below, "How long Keiko keeps it"), if
  no TTL took it before. Only a count that names no server and no member is kept for
  good.
- **Every in-memory structure has a ceiling.** A cache in the process is an LRU of
  a declared size. What does not fit goes back to the database. A cooldown kept in
  the process (`Cooldowns`, `app/core/cooldowns.py`) holds a key only while its window
  runs and forgets the one that acted longest ago at its ceiling, so a member may earn
  early rather than the process grow (`keiko_held_entries{structure="cooldowns"}`).
- **Hot counts wait in a tally, never in Redis.** `Tallies` (`app/core/tallies.py`)
  sums the deltas each key (a server and a member) gathers, of any fields its command
  names, and hands them to the command's writer every
  `Commands.TALLIES_FLUSH_SECONDS` (`TalliesFlush`, the cog the command loads), in
  bulks of at most `Commands.TALLIES_BULK_SIZE` keys, each one unordered `bulk_write`.
  At `Commands.TALLIES_CEILING` keys it writes early; a new key that comes while that
  write is under way is left out, counted and logged, and a bulk the writer fails is
  counted as lost and logged, never dropped in silence; a writer that wrote a bulk in
  part says how many keys the store refused (`Written.lost`), and only those count as
  lost. What a write leaves for after it (`Written.after`: XP's level ups and roles
  by level) runs as a task of its own, so the next write never waits on Discord.
  Stopping writes what is held and lets that work end, each for
  `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` at most (the cog's unload, then
  `flush_queues` in `app/bot.py`); a crash loses at most one interval.
  `keiko_held_entries{structure="tallies"}` counts the keys held.
- **Who is in a call is Keiko's own bounded list.** discord.py's member cache of
  calls is off (it kept every member who ever joined a call until a restart). XP
  follows who is in each call of a server (`Calls`, `app/commands/levels/voice.py`):
  the member, whether a bot, muted or deafened by themselves or the server, when they
  joined and when their time was last credited, about 460 bytes each, at most
  `Commands.LEVELS_VOICE_MEMBERS_CEILING` (a member who joins at the ceiling is left
  out, counted and logged, until someone leaves); and the local day each member was
  last in a call with someone (`CallDays`, about 280 bytes each, at most
  `Commands.LEVELS_VOICE_DAYS_CEILING`, the oldest forgotten at the ceiling and two
  days after). Both together stay under 16 MB full (`tests/test_levels.py`). The list
  is rebuilt at start from the voice states the servers arrive with (a member the
  joined cache does not hold is looked up through `app/core/members.py`, one request
  each, so a bot counts as a bot), and each checkpoint stops following whoever left
  a call unseen and follows whoever is in one unseen. A member leaving, or a change
  in a call while XP is off, touches only that member's entries, never a scan of the
  others. `CallDays` only saves a write: the XP of a day in a call is guarded by the
  document itself (below), so a restart never gives it twice.
  `keiko_held_entries{structure="levels_calls"}` and `{structure="levels_call_days"}`
  count them.

## The layout

| database | collection | one document per | holds |
|---|---|---|---|
| `keiko` | `settings` | Keiko (one document) | `options`: presence, the prefix of a new server, Keiko's owner, the operator server and channels |
| `keiko` | `integrations` | integration | `options`: on or off, the settings it needs |
| `keiko` | `subscriptions` | external account Keiko follows (`twitch:{login}`, `youtube:{handle}`, `kick:{slug}`) | `state`: the last live, the hub confirmation, the platform's id of the account (Twitch's `user_id`, YouTube's `channel_id`, Kick's `broadcaster_user_id`), kept when Keiko subscribes, and at each start for an account that has none (Twitch's `TwitchIds` pass, YouTube's start renewal, Kick's resync), so an event that names only the id is told by the followed name (`find_account`), and Kick's subscription id |
| `keiko` | `schedules` | thing set for a time | a reminder on the reminders API, or a job due on Keiko's own loop at its `due_at` (a YouTube hub renewal, a live's next check, the roles by time daily pass) |
| `guild` | `settings` | server | `options`: language, time zone, prefix, the Tutores do Keiko's roles (`managers`); `state`: owner, Keiko present, joined, left; it and everything else a server has goes 400 days after Keiko left it |
| `guild` | `cogs` | server and cog | `enabled`, `options` (what the form saved), `state` (what Keiko learned, `schema_version` included) |
| `guild` | `members` | server and member | `options`: the birthday; `state`: what Keiko keeps about the member |
| `guild` | `messages` | message Keiko posted and will edit | the cog, the subject, the channel, the message id |
| `guild` | `levels` | server and member | XP, the level reached, the last milestone and its day, the role by level last given and its day, the messages and seconds in a call, the chat and call days and streaks, the XP of the week and of the month, what the member wrote about themselves; TTL 365 days on `updated_at` | new | XP and levels (`schema/0009`) |
| `guild` | `rooms` | screen-share room a member opened (`_id` the room id) | the server, the owner, the channel and message of its invite, the plan, when it opened, until when it lasts (none for a room with no end), when its screen started, when and why it ended, how many minutes the screen was shared and the most people at once, `state` `open` or `over`; no name, no password, no guest; TTL 90 days on `opened_at` (`schema/0014`) |
| `guild` | `logs` | log record | the debug logs of before Loki, no longer written; its 30-day TTL empties it, and a later release drops it (`docs/releasing.md`, "Reading the logs") |
| `guild` | `logs_files` | one mark (`_id: "retention"`) | how far back the logs files channel holds none of Keiko's files past their age (`docs/releasing.md`, "What the logs files channel keeps") |
| `guild` | `analytics_archives` | month posted as a file (`_id` the month, `2026-09`) | `posted_at`, `events`, `files`; kept, twelve a year (below, "The monthly archive") |
| `events` | `changes` | change | what changed in a config, in the server settings or in Keiko's presence; written at once, 400 days |
| `events` | `activity` | thing a command did | a blocked link, a delivery Discord refused, a greeting; written in the batch, 90 days |
| `events` | `interactions` | thing someone asked for | a command, a button, a setup, a failure, every click; written in the batch, 90 days |
| `events` | `commands` | one run of a command | `command.finished`: how the run started (`kind`, `source`, `action`), how it ended (`outcome`, `reason`, `error_type`) and, for a form session, where it stopped (`step_key`, `step_index`, `steps_total`, `ms_on_step`, `refusals`, `last_refusal`, `last_refusal_field`), never a value typed, and `flow_id`, the interaction that began the flow it is part of, absent on a form session, a prefix command and a run from before the field; written in the batch, 400 days, erased by Forget analytics on a server's `/admin` card (`schema/0010`) |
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
  options: {language: "pt-br", timezone: "America/Sao_Paulo", prefix: "ke!",
            managers: ["1180..."]},  the roles of the Tutores do Keiko, none by default
  state: {owner_id, added_by, name, present: true, joined_at, left_at},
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

`guild.settings.state.added_by` is who added Keiko to the server, read once at the
join from the server's audit log (the `bot_add` entry whose target is Keiko, which
View Audit Log lets Keiko read); it is absent when the audit log does not say (no
permission, no entry), unset on a return whose inviter is unknown, and never
backfilled, so a screen falls back to `owner_id`. `state.name` is the server's name,
written at the join and on every rename (`on_guild_update`), so a server Keiko left
can still be named on the screens that inspect it; no log channel message ever
writes it.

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

`guild.levels` is one document per server and member, `_id "{guild}:{user}"`, the
hot data of XP and levels, written only by the flush of what `Tallies` gathered:

```
guild.levels
{
  _id: "921659827523051530:287394712398",
  guild_id, user_id,
  xp: 1320, level: 5,                  level: the highest level recorded, raised only by a level up
  messages: 214, voice_seconds: 5400,
  chat:  {days: 31, streak: 4, best: 9, last_day: "2026-11-23"},
  voice: {days: 12, streak: 1, best: 3, last_day: "2026-11-20"},
  milestone: 5, leveled_on: "2026-11-23",   the last milestone level reached (1, 3, 5, 7, 10, then every 5) and the server's local day of the activity that brought it, read by the digest
  given_role: "1180...", given_on: "2026-11-23",   the role by level a write last gave and its local day
  week:  {key: "2026-W48", xp: 340},   the XP of the ISO week of the server's day of the last write that brought XP
  month: {key: "2026-11", xp: 910},    the same for its month
  about: "Adoro desenhar!",            what the member wrote on their profile (150 characters at most), absent when they wrote nothing
  show_info: true, show_rank: false,   whether the profile shows the six tiles and the place in the ranking, set by every profile edit, shown while absent
  updated_at                           every write sets it; the TTL deletes the document 365 days after the last one
}
```

`data().guild_levels.add_gains(gains, moment)` writes one bulk in one round trip, each
member's an update pipeline: `xp`, `messages` and `voice_seconds` added, then one `$set`
stage per local day marked (a chat day is any message, a call day what the voice part
marks), in order, so a write that crosses the server's midnight counts both days. The
XP of a day in a call (`Gain.day_xp`, the daily voice mode) is its own stage before
that day's: it is added only while `voice.last_day` is before the day, so the
document, not Keiko's memory, decides that a member gets it once a day, across
restarts and whenever they join. The bulk is unordered: a member Mongo refuses is
reported by position (`BulkWriteError.writeErrors`), and the others stay written. A day
already counted, or one before `last_day` (the server moved its time zone back), changes
nothing; the day after `last_day` adds one to `streak`, any later day starts it again at
1; `days` grows by one on a new day and `best` keeps the highest `streak` (`$max`). A
write that brings XP also adds it to `week` and `month`, keyed by the server's local day
of the write (`Gain.xp_day`, `period_on`: `2026-W48` by ISO weeks from Monday,
`2026-11`): the first stage keeps the stored XP only while the stored key is the
write's and starts from zero otherwise, so a period resets lazily, by the first write
of the next one, with no job; the XP of a day in a call goes to both in its own stage,
under the same condition as the total. A write with no XP leaves both as they were. A read
(`find_level(guild_id, user_id, today)`) shows a `streak` as 0 once its `last_day` is
older than the day before `today`. After the write the flush reads the documents back
(`find_levels`), and a member whose XP reaches a higher level than `level` is raised by
`raise_level(guild_id, user_id, level, day, milestone)`, `day` the local day of the last
activity the write held (the flush's day when it held none), which only a lower stored
level lets through, so each level up is recorded once; a rise that reaches a milestone
(`Commands.LEVELS_MILESTONES`, then every `LEVELS_MILESTONE_EVERY` levels) also records
`milestone` and `leveled_on`, the only level ups Keiko announces; that and the roles by level
(`record_given_role` for the one given) run after the write, on their own. A member
who leaves the server loses the document (`delete_level`); the panel's reset, deleting
the feature (`after_disable`) and Keiko leaving the server (the `guild_left` hook)
delete the server's (`delete_guild_levels`), with what Keiko still held of it; and a
member with no write for 365 days loses theirs to the TTL on `updated_at`. The ranking reads `find_ranking`, `count_ranked` and `rank_of`
for the members with XP (index `guild_id, -xp, user_id`, ties by member), and with a
`Period` the members whose stored key is the one under way, by its XP (indexes
`guild_id, week.key, -week.xp, user_id` and `guild_id, month.key, -month.xp, user_id`,
walked in order with no sort in memory), the question of a new role by level
`find_reached` (`xp` at least the XP its level takes on the curve), the digest `find_leveled_on`, the
highest level first, and `count_leveled_on`, how many (index `guild_id, leveled_on, -level`), all of `schema/0009`. `/perfil` reads one member with
`find_level(guild_id, user_id, today, gain)`, `gain` being what the `Tallies` still
holds for them (`Tallies.pending`, read back as a `Gain`), added the way the write
will add it (the same day, streak and period rules, in Python beside the pipeline),
so its numbers are fresh, and their place with `rank_of`; a member with no document
reads as zero everywhere. The profile's Edit profile writes `about`, `show_info` and
`show_rank` through `save_profile(guild_id, user_id, ProfileChoices, moment)` alone,
which starts a document with no XP for a member who has none (still out of the
ranking, which counts XP above zero) and unsets `about` for an empty text; whether
the choices should follow the member across servers is not decided, and that method
is the one place to change. The feature's own document (`guild.cogs`, cog `levels`)
keeps `state.counting_since`, the moment the setup saved it or the panel's reset
last emptied the server's XP, which the profile and the ranking close with; deleting
the feature deletes it with the document, and the next setup writes it again. `/ranking` reads
the first `Commands.LEVELS_RANKING_MAX` members of the period picked, all time by
default (`find_ranking`), and the reader's `rank_of` in it, from what is written.

`keiko.settings` is one document, `_id: "keiko"`:
`options {presence: {status, activity, description, rotates}, prefix, owner_id, operator: {admin_guild_id, admin_*_channel_id...}}`,
the operator ids stored as numbers; `rotates` is whether Keiko's status rotates
through the lines of `app/core/presence.yml` (false while an operator pinned one on
the Keiko card of `/admin`). `keiko.integrations` is one document per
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
of a live Keiko announced, saved under its video id. The log channels keep their cards
there too, of the cog `logs`: a day's (`day:<YYYY-MM-DD>`) for 90 days, and a flow's
(`flow:<the interaction that began it>`) until the flow ends, 24 hours after it began;
`expires_at` deletes both (`schema/0012`).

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
events.changes | events.activity | events.interactions | events.commands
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
A change is written at once and kept 400 days; activity and interactions are written
in the analytics writer's batch and expire 90 days after `ts`; a run
(`command.finished`) is written in the same batch to `events.commands` and kept
400 days, one document a run, so a server's last year of runs is read without
the 90-day events; a type whose collection is `none` (`value.delivered`,
`guild.forgotten`) has no document and is only counted.
`app/data/events/{changes,activity,interactions,commands}.py` read and delete them by
server, cog, type, time and actor, every read with its Mongo limit, and never
name a command: a command's prop paths (`props.host` for the sites block links
counts) stay in its service. A history reads at most `EVENTS_HISTORY_READ_LIMIT`,
a server's latest events on its `/admin` card `ANALYTICS_TIMELINE_READ_LIMIT` from each collection, and
a report the newest `ANALYTICS_REPORT_READ_LIMIT` events of its type. Counts by type,
by site or by member are aggregations (`count_by_field`), never a read of
every document.

`analytics.counts` is one document per server and month, with the day's counts
inside it: `{_id: "{guild}|2026-11", guild_id, month, days: {"10": {"link_blocked|block_links": 4}}}`
(the type loses its dots, which an update path would read as nesting).

`guild.rooms` is one document per screen-share room, `_id` the room id the bot chose
(12 characters of `[a-z2-7]`), written by `/tela` (`app/commands/screen_share/`):

```
guild.rooms
{
  _id: "k7fq2m6xwd3p",
  guild_id, owner_id, channel_id, message_id,   where the room's invite was posted
  plan: "free",                                 free or premium
  opened_at, expires_at,                        expires_at null for a room with no end (Premium)
  started_at,                                   when its screen was first shared, set once by the service's room.started
  ended_at, reason, minutes, peak,              set when it ends: the first end it was given, expired, owner, replaced or idle,
                                                the minutes its screen was shared and the most people at once (from room.ended)
  state: "open"                                 open, or over once it ended
}
```

`insert_room` keeps it when it opens; `start_room` and `end_room` follow the service's
reports, and `end_room` also runs when the bot ends the room itself (the owner's
Encerrar sala, or a new room replacing it), so a room the service never reports on
still ends here. A room whose `expires_at` passed counts as over even while its
`state` says open (`find_open_rooms`). `find_rooms_since` reads a member's rooms of
the day for the day's room time (six hours a day on the free plan, every room counted
from its opening to its end within the server's day, or from the moment Resetar tempo
de sala gave the day back on Keiko's admin server, `window:rooms:day:` below; the
rooms stay as they were). A room opened with part of that time used ends when the rest
does, unless that is past midnight, when the next day's time begins; with less than a
minute left `/tela` opens nothing. `find_rooms_by_owner` reads the
latest ten for Minhas salas, all on the index `guild_id, owner_id, -opened_at`; the TTL
deletes a room 90 days after it opened (`schema/0014`). The rooms service keeps the
room's live state (who is in it, its password, its waiting room, who was let in or removed
and how many times each asked) and forgets it an hour after it ends; neither side keeps a
guest's name after that.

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
counting the guilds they counted, and a guild Forget analytics erased stays
erased. A guild whose member count Discord does not report is left as it was.

### The monthly archive

Activity and interactions live 90 days, then only the daily counts remain, so each
month also leaves as a file a funnel can be rebuilt from (changes are kept 400 days
and not archived). The `Analytics` cog (`Analytics.archive_months`,
`app/core/logs_archive.py`) runs a pass every day at the same hour and keeps, oldest
first, every complete month no pass has posted whose first day the raw events still
reach (`logs_archive.months_to_archive`), in R2 as one object,
`events/keiko_events_<YYYY-MM>.jsonl.gz.age`, kept for good; without R2, on the
logs files channel: one message in Keiko's voice (`texts.admin_logs.monthly_events`)
with the file attached. Then the month's mark in `guild.analytics_archives`. A day the bot was down, a pass that failed, or a
month that failed alone (it never holds the months after it) is caught up by the
next pass while the month's first day is inside the 90 days; a month that
started earlier has already lost its first events and is left. A month without
events posts nothing.

A month goes out at least once, not exactly once: a pass that fails after a file
went out posts the whole month again on the next pass. Both copies hold the same events, but each hashes
the sessions under its own key (below), so read one copy, never the two together.

Keiko keeps for good only what names no server and no member; anything that
does is erased in time (below). So the archive leaves without identity
(`archive.without_identity`): of each activity and interaction, merged oldest
first, it keeps `_id`, `ts`, `type`, `cog`, the actor's `kind` (never its id),
`session_id` (hashed, see below), `props` and `v`
(`Commands.ANALYTICS_ARCHIVE_FIELDS`), and drops `guild_id`, `trace_id` and any
other field, so a Discord id added to the envelope later (a channel, a message,
an interaction, an owner) never reaches the file; it also drops every property
whose name ends in `_id` and every property the catalog lists in `private_props` (a
blocked link's address). The catalog declares no property that names a person or
a server, so the file rebuilds a funnel without telling servers apart.

The session id leaves only as a keyed hash: the log lines (Loki, the hourly
files, the daily exports of before) carry the stored one next to the guild and user
ids, so the archive
writes `blake2b(session_id, key, digest_size=8)` instead, under a key drawn for
each monthly pass (`secrets.token_bytes`) and never stored. A session still groups
its events inside a month's file, but no line matches a stored session id or
another pass's hash, and the log lines a line could be matched to by its `ts`
are gone after 90 days.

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

## How long Keiko keeps it

| What | Kept |
|---|---|
| A server's settings, features, members' birthdays and messages, and the copies v0.9 left of them | while Keiko is in the server, then 400 days (`Commands.RETENTION_DAYS`) |
| A change (`events.changes`) and a run (`events.commands`) | 400 days after it happened, and the audits and errors of v0.9 (`events.{cog}`, `audit.errors`) with them |
| A server's XP | while Keiko is in the server and the member wrote in the last 365 days (above) |
| Activity, interactions, traces, a server's counts and lifetime | the TTL of each ("The layout") |
| `analytics.keiko`, the monthly archive, the ledger | for good: a count, an event without identity and an applied file |

The `Analytics` cog erases it once a night (`Analytics.erase_expired_data`,
`app/core/retention.py`), at the archive's hour, half an hour after the backup:

- **A server Keiko left.** `state.left_at` starts the 400 days, and a server Keiko is in
  again is never erased: `present` is true, or the bot sees itself in it, asked again
  when its turn comes. For each one,
  the longest gone first and at most `RETENTION_SERVERS_PER_NIGHT` a night: the
  commands let go of what they keep outside Mongo (the `guild_forgotten` hook: a
  birthday's reminder no other server uses), its schedules go, then its documents in
  every place (below), and `guild.settings` last. A pass that stops halfway finds
  the server again the next night and repeats what is left; one server that fails is
  logged, never holds the others and is tried again. A reminder its API refuses to
  delete is logged and stays there: it holds a date and names no server.
- **A change or a run too old**, `RETENTION_DELETE_BATCH` at a time until none is left.

A backup restored brings back what was erased since it was made, and the next night
erases it again; a sealed backup itself lasts 31 days (`docs/releasing.md`).

It is a pass and not a TTL because a server's documents carry no date that says when it
left, and the two event collections would need an index each and would lose the past
before `data/0019` counted it.

Discord sends no event for a server that removed Keiko while it was off, nor for one
that added it back: `on_ready` compares the servers recorded as present with the ones
Keiko is in (`presence_changes`, one query), and a leave found so is dated then.

`places` (`app/core/retention.py`) is the one answer to where a server's documents live:
every collection of `guild` and `events`, and of the two databases v0.9 left, by
`guild_id`, with `analytics.counts`, `analytics.lifetime` and `traces.runs`. Forget
analytics (`docs/analytics.md`) erases the part of it that is analytics. A new collection
of `guild` is in it with nothing to add; one that names a server another way, or in
another database, fails `tests/core/test_retention.py` until `places` finds it.

**What stays is the count.** `analytics.keiko` has, by day and for good, how many servers
joined (`guild_joined`) and left (`guild_removed`) and how many times each feature was
turned on (`feature_enabled|<cog>`); `data/0019` counted there what happened before the
counters existed, from the events and the dates of the documents. How many different
servers passed through Keiko is the documents of `guild.settings` plus `guild_forgotten`,
one for each server erased, written just before its `guild.settings` goes and not
through the analytics queue, so a count that fails keeps the server for the next night.
`make data ARGS="totals"` reads both. A server that comes
back after it was erased is a new one: it starts with no settings and counts again.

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
| | | `claim:rooms:{room}:{event}:{at}` (`Commands.REDIS_ROOMS_REPORT_CLAIM`), one report of the rooms service, each change at its own moment, given back when the command could not take it | 24 h |
| | | `claim:rooms:ask:{room}:{user_id}` (`Commands.REDIS_SCREEN_SHARE_ASK_CLAIM`), a member's ask to watch a room of picked people, so the owner gets one direct message per ask; given back when the owner's messages are closed | 10 min |
| | | `window:rooms:day:{guild_id}:{user_id}` (`Commands.REDIS_SCREEN_SHARE_DAY_WINDOW`), the moment a member's room time of the day is counted from after Resetar tempo de sala, which only Keiko's admin server shows on the day's limit | until the server's day ends |
| `throttle:` | do not try again yet | `throttle:stream_elements:channel:{streamer}` (`Commands.REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE`) | 5 min |
| | | `throttle:stream_elements:warned:{streamer}` (`Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE`) | 30 min |
| `window:` | a count over a fixed period | `window:report:{user_id}` (`Commands.REDIS_REPORT_WINDOW`), the reports a member sent that reached the team: counted before the post, given back (`INCRBY -1`) when the send is refused or nothing is posted | 24 h from the first count |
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
its indexes (`docs/migrations.md`), the query-plan test proves every query of
`app/data/` uses an index, and `tests/core/test_retention.py` that a server's documents
in it go with the server ("How long Keiko keeps it").

### Examples

| command | config | data | event | schedule and memory |
|---|---|---|---|---|
| XP and levels (`levels`, `app/commands/levels/`) | `guild.cogs`: what earns more XP (`weight`), how calls earn it (`voice_mode`), when and where a milestone is announced (`announce_every`: `at_once` or `daily`, `announce_where`, `levelup_channel`) and its message (`levelup_message`), the channels and roles without XP, and the roles by level in `options.level_roles` (up to 6, one level range of `Commands.LEVELS_BRACKETS`, stored as its lowest level, and one role each, the lowest first, each with its `state.since` as the roles by time keep it); the XP a message earns and the curve are Keiko's own (`Commands.LEVELS_*`), never a setting | `guild.levels` (hot, below) | `activity`: `level.reached` (`props.level`), once per level up | the XP gathered in a `Tallies` and written every `Commands.TALLIES_FLUSH_SECONDS` in bulk; the once-a-minute cooldown of a member in a server in a `Cooldowns` of `Commands.LEVELS_COOLDOWNS_CEILING` keys (`app/core/cooldowns.py`), never Redis, and the cooldown of `/perfil` and `/ranking`, one public answer of a member every `ViewConstants.ACTION_COOLDOWN_SECONDS`, in another; the settings the message and voice hooks read kept in the process between two saves (`cache.remembered_cog_data`, `DBConfigs.COG_CACHE_TTL_SECONDS`, dropped by every save), so a message costs no Redis round trip; who is in each call and the day each member was last in one with someone in `Calls` and `CallDays` (above), the time of a call credited when the member leaves it, every `Commands.LEVELS_VOICE_CHECKPOINT_SECONDS` while they stay and once more on stop, before the last write; `keiko.schedules`: `levels_digest:{guild_id}`, due at the server's next midnight while it announces once a day |
| Word Blocking (`block_words`, `app/commands/block_words/`) | `guild.cogs`: the blocked words in `options.words` (one per line, in lower case, never a `*`), how a word matches in `options.match` (`exact`, `prefix` or `anywhere`, the wildcards Keiko adds when it writes the rule), the response in `options.answer`, the allowed channels and roles; `state.rule_id`, the id of the one AutoMod keyword rule Keiko keeps for the server, written on the setup and again when Discord lost the rule | none: Discord's AutoMod holds the rule and blocks the messages | none: AutoMod blocks them, and Keiko listens to no AutoMod event | none |
| Message cleanup (`clear_messages`, `/limpar`, `app/commands/clear_messages/`) | none: the filters live on the card while it is open | none | `activity`: `messages.cleared`, one per cleanup (the admin as actor, the channel, how many went, the pinned that stayed, whether it stopped for time, the filters: how many it read or which period, the kind, the member; that a text was asked, never the text), read back newest first by its history, which sums this month's in the server's time zone; 90 days, like every activity | none |
| Screen-share rooms (`screen_share`, `/tela`, `app/commands/screen_share/`) | none: a room's settings live in the rooms service while it is open, changed on the owner's cards | `guild.rooms` (below): one document per room, written when it opens, when its screen starts and when it ends (three writes), read for the member's open room, the day's room time and Minhas salas, all on `guild_id, owner_id, -opened_at` | the run of each `/tela` and of each button, through the shared seams; `value.delivered` once per room whose screen started | the password typed through Discord only on the card that shows it, never stored; a member's ask to watch claimed in Redis for 10 minutes |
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
