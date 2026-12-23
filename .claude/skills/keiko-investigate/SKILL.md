---
name: keiko-investigate
description: Use when the maintainer says Keiko Bot had errors or asks what broke, e.g. "aconteceu erros", "aconteceu erros recentemente, analise", "deu erro", "analise os erros", "o que quebrou", "what broke", when he pastes a log card or an error message from the admin log channels, sends a print (screenshot) of one, or gives a trace_id or a server ID. Reads the keys off the card or the print, runs the log reader (`make logs ARGS="errors|trace|server|find ..."`) over Grafana Loki, the R2 hourly files and traces.runs, opens the code at the traceback's frames, separates hypothesis from cause with evidence, and answers what happened, where, since when, how often, the probable cause and the fix, naming every source read. Read-only - logs and the development Mongo freely, production Mongo only after the maintainer's OK, never a write.
---

# Keiko Investigate

You are investigating an error of Keiko Bot from one sentence, a pasted card or a
print. Work from primary sources (the log lines, the frames, the records) and answer
in the format of step 7. You never write: no database write, no fix pushed, no
message to Discord. A fix is proposed, with its failing test first.

## What the log reader reads

`make logs ARGS="<command> ..."` (`python -m scripts.keiko logs`, code in
`scripts/keiko/logs/`) reads, by window:

- **The last 14 days, the current hour included:** Grafana Cloud Loki, within seconds
  of the bot logging a line.
- **Older, up to 90 days:** the hourly files R2 keeps, downloaded once into the local
  index (`~/.keiko/logs.db`) and read from there.
- **Before the deploy of the hourly files:** the daily files of the logs files
  channel, once `make logs ARGS="sync"` indexed them.

An hour two sources hold is read from the first, never twice. The credentials are the
laptop's own, read from the environment or the local `.env` by the tool: `LOKI_URL`,
`LOKI_USER` and `LOKI_READ_TOKEN` (`logs:read` only); `R2_ENDPOINT`, `R2_READ_BUCKET`,
`R2_READ_ACCESS_KEY_ID` and `R2_READ_SECRET_ACCESS_KEY` (Object Read only); `MONGO_URL`
for `--mongo dev`, `MONGO_URL_PROD` for `--mongo prod`. You never open `.env` or a
`*.pem` yourself.

Every command takes `--env prod|dev` (default `prod`) and `--json`, and ends with a
`Read:` line naming each source and window it read. A source it could not read is
named there with what is missing (`Loki not read: set ...`): say so in the answer,
never read an empty result as "no errors".

| Command | Prints |
|---|---|
| `errors [--since 24h] [--level ERROR]` | One block per error signature: `<count>× <ExceptionType>: <message>`, `seen:` first and last time, `in:` the commands or jobs, `servers:`, `trace_ids:` (newest first, three at most) and `frame:`, the innermost frame of Keiko's own code |
| `trace <trace_id> [--since 14d] [--mongo dev\|prod]` | Every line of that run in time order (`HH:MM:SS LEVEL module:line message`, the traceback under an error), then its `traces.runs` record (name, result, duration, error). Two runs that share a six-letter id print as two runs, newest first |
| `server <server id> [--since 7d] [--limit 20]` | That server's errors, grouped as `errors` groups them, then its last lines with their `trace_id` |
| `find "<text>" [--since 7d] [--level] [--guild] [--limit 50]` | The lines whose message or traceback holds the text, whatever its case, newest first, each with its `trace_id` and server ID; `--traceback` prints each traceback. `query` is the same command |

A block's signature and title are the error card's own: a block and a card of the same
error read alike, so the card's title is what to look for in `errors`.

## 1. Read the keys

From a pasted card, its raw payload or a print of it, read these, exactly as written:

- **The error's name and how often:** the title, `❌ <ExceptionType>: <message> ×N`.
- **The time:** the line under the title, `<Month D> at HH:MM and HH:MM`, first and
  last time, always UTC.
- **The command:** the bold line of the section, `📡 **/notifications kick lives**`;
  on a job's card the job's name (`🎂 **Birthday notices**`).
- **The server ID:** the code span after `in` on the line that names who acted,
  `By <@user> in \`<id>\`` (also `Added by` and `Owner` on the join and leave cards).
  A fan-out card lists them, `In \`<id>\`, \`<id>\` and \`<id>\``. In a raw payload,
  the Inspect button's custom id `ka:inspect_server:<id>` holds it too. A card never
  names a server, so never search for a name.
- **The run:** the muted line `trace_id \`<id>\`` under the error (`Job run trace_id`
  on a fan-out card), six hexadecimal letters.
- **Where it broke:** the frames of the `py` block, `file:line in function`, and the
  last line of the block, the exception as Python wrote it.

From a print, read the image for the same lines. A character you cannot read for sure
is said to be unreadable, never guessed: run `find` with the part you can read
instead. A flow card or a day card carries no `trace_id`: use its server ID and its time
with `server` (the day card's select holds the IDs). A pasted error message or traceback with no card: `find` its most
specific line.

## 2. With no key

"Aconteceu erros recentemente, analise" and the like: run
`make logs ARGS="errors --since 24h"`, and `--since 7d` when that finds nothing. Read
every block; the most frequent and the newest come first.

## 3. For each error worth reading

1. `make logs ARGS="trace <the newest trace_id of the block>"`: the run's lines show
   what it did before it failed, and its `traces.runs` record how it ended.
2. `make logs ARGS="server <id>"` when one server repeats in `servers:`: whether that
   server fails at other things too.
3. `make logs ARGS='find "<the message>" --since 30d'` for older occurrences: since
   when it happens, past the window of step 2.

Three commands reach the run's lines, its record and its frame; stop there when they
answer the question.

## 4. Open the code

Open each file of the `frame:` line and of the traceback's frames at its line (`app/...`
paths are the repository's; `discord/...` and the like are the library's). Read the
whole function and its callers, not only the line. Then read what changed before the
first occurrence: `git log --since=<first seen> -- <files>`, and the diff of any
commit that touches the frames.

## 5. Read data where the logs stop

- The development database: freely, through the `mongodb` MCP or
  `make logs ARGS="trace <id> --mongo dev"`.
- Production: only after the maintainer's OK, asked in one line that shows the query
  (`trace <id> --mongo prod`, or the `mongodb-prod` MCP with its collection and
  filter). Wait for the answer before running it.
- Logs, Loki and R2: freely, read-only.
- Never a write to any database, and never `.env` or a `*.pem`.

## 6. Separate hypothesis from cause

A cause is named only from a primary source: the log line, the frame, the record, the
commit. Anything else is written **hypothesis**, with what would confirm it (the
query, the line to log, the test). When a source contradicts a hypothesis, say so and
drop it.

## 7. Answer

In the maintainer's language, short, in this order:

- **What happened:** one or two sentences.
- **Where:** the command, the server ID, the code's `file:line`.
- **Since when and how often:** first seen, count, servers, from the `errors` block.
- **The probable cause:** confirmed or hypothesis, each with its evidence.
- **The fix:** for a bug, the failing test first (`.claude/rules/bug-fix-protocol.md`),
  then the change; nothing is pushed.
- **The sources read:** each command run with its `Read:` line, each file opened,
  each query.

A question about how servers use Keiko, with no error in it, goes to the
`keiko-data` skill. How the logs are kept and read is `docs/releasing.md`,
"Reading the logs".
