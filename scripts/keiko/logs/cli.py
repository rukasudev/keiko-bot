"""`python -m scripts.keiko logs <command>`: what did Keiko do, and why did it break.

`errors`, `trace`, `server` and `find` read the last 14 days from Loki and older hours
from R2 and the channel's files, through the local index (`sources.py`). Their output
is written for an agent as much as for a person: short lines, repeats grouped into one
block with a count rather than the same stack trace hundreds of times, `--json` so
nothing has to be scraped out of a table, and a last line naming what was read.
`sync` indexes the hourly files R2 keeps 90 days, and the daily files the Discord logs
channel kept before them.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from scripts.keiko.logs import fetch, parse, runs, sources, store

WIDTH = 120
RUN_GAP = timedelta(hours=1)


def parse_since(value: str | None, now: datetime | None = None) -> str | None:
    """Accepts `24h`, `7d`, `2w`, or an ISO date."""
    if not value:
        return None

    now = now or datetime.now(timezone.utc)
    units = {"h": "hours", "d": "days", "w": "weeks"}
    unit = units.get(value[-1])

    if unit and value[:-1].isdigit():
        return (now - timedelta(**{unit: int(value[:-1])})).isoformat()
    return value


def since_moment(value: str, now: datetime) -> datetime:
    """Where a window that starts at `value` (`24h`, `7d`, or an ISO date) begins."""
    written = parse_since(value, now) or value
    try:
        start = datetime.fromisoformat(written)
    except ValueError as error:
        raise fetch.FetchError(
            f"--since takes 24h, 7d, 2w or an ISO date, not {value!r}."
        ) from error
    return start if start.tzinfo else start.replace(tzinfo=timezone.utc)


def describe(attachment, records) -> str:
    """An R2 file is named by its hour; every channel attachment is named
    `keiko_log.log`, so the date is what identifies it."""
    if "key" in attachment:
        return attachment["filename"]

    for record in records:
        if record.get("ts"):
            return str(record["ts"])[:10]
    return f"message {attachment['message_id']}"


def command_sync(args) -> int:
    connection = store.connect(args.db)
    totals = {"seen": 0, "added": 0, "files": 0}

    for name, files, read in sync_sources(args.source):
        print(f"{name}:")
        sync_source(connection, files, read, args, totals)
        if args.limit and totals["files"] >= args.limit:
            break

    print(
        f"\n{totals['files']} file(s) indexed, {totals['added']} new entries, "
        f"{totals['seen']} file(s) seen."
    )
    return 0


def sync_sources(wanted: str):
    """The sources `sync` reads, each a name, its files and how to read one: R2 when
    its read-only token is set, then the channel when its bot token is set."""
    if wanted in ("all", "r2") and (wanted == "r2" or fetch.has_r2()):
        bucket = fetch.r2_bucket()
        yield (
            "R2",
            fetch.iter_r2_log_files(bucket),
            lambda item: bucket.get(item["key"]),
        )

    if wanted in ("all", "channel") and (wanted == "channel" or fetch.has_channel()):
        yield (
            "the logs files channel",
            fetch.iter_log_attachments(),
            lambda item: fetch.download(item["url"]),
        )

    if wanted == "all" and not (fetch.has_r2() or fetch.has_channel()):
        raise fetch.FetchError(
            f"Set {', '.join(fetch.R2_READ_ENV)} to read R2, or DISCORD_BOT_TOKEN_PROD "
            "and ADMIN_LOGS_FILES_CHANNEL_ID to read the logs files channel."
        )


def sync_source(connection, files, read, args, totals) -> None:
    """Index every file of one source not indexed yet, newest first."""
    for item in files:
        totals["seen"] += 1
        origin = item["message_id"]

        if not args.force and store.already_synced(connection, origin):
            if args.incremental:
                print(f"  Reached an already indexed file ({origin}). Stopping.")
                return

            continue

        records = list(parse.parse_attachment(item["filename"], read(item)))
        inserted = store.index_file(connection, origin, item["filename"], records)

        totals["files"] += 1
        totals["added"] += inserted
        print(f"  {describe(item, records)}: {len(records)} parsed, {inserted} new")

        if args.limit and totals["files"] >= args.limit:
            print(f"Stopped at --limit {args.limit}; more files remain unindexed.")
            return


def command_errors(args) -> int:
    reading = opened(args)
    start = since_moment(args.since, reading.now)
    lines = reading.lines(
        sources.Selection(levels=tuple(store.at_and_above(args.level))), start
    )
    blocks = store.group_signatures(lines)[: args.limit]

    if args.json:
        return dumped({"errors": blocks, "read": reading.read})

    for block in blocks:
        say(*block_lines(block))
    if not blocks:
        say(f"No {args.level.upper()} or above since {sources.moment(start)} UTC.")
    return closed(reading)


def command_trace(args) -> int:
    reading = opened(args)
    lines = reading.lines(
        sources.Selection(trace_id=args.trace_id),
        since_moment(args.since, reading.now),
    )
    shown = list(reversed(runs_of(lines)))
    records, unread = trace_records(args.trace_id, args.mongo)
    if unread is None:
        reading.read.append(f"traces.runs ({args.mongo})")

    if args.json:
        return dumped(
            {
                "runs": [[compact(line) for line in run] for run in shown],
                "records": [compact(record) for record in records],
                "read": reading.read,
            }
        )

    if len(shown) > 1:
        say(f"{len(shown)} runs have trace_id {args.trace_id}, newest first.")
    for run in shown:
        first = written(run[0].get("ts"))
        servers = " ".join(
            dict.fromkeys(str(line["guild_id"]) for line in run if line.get("guild_id"))
        )
        where = f" in {servers}" if servers else ""
        say(f"Run {args.trace_id}{where}, first line {first} UTC, {len(run)} lines")
        for line in run:
            say(*line_lines(line, day=False, traceback=True))
    if not shown:
        say(f"No line has trace_id {args.trace_id} in that window.")
    for record in records:
        say(*record_lines(record, args.mongo))
    if unread:
        say(f"traces.runs not read: {unread}")
    elif not records:
        say(f"traces.runs ({args.mongo}) keeps no record of {args.trace_id}.")
    return closed(reading)


def command_server(args) -> int:
    reading = opened(args)
    start = since_moment(args.since, reading.now)
    errors = reading.lines(
        sources.Selection(
            levels=tuple(store.at_and_above("ERROR")), guild_id=args.guild_id
        ),
        start,
    )
    newest = reading.lines(
        sources.Selection(guild_id=args.guild_id, newest=args.limit), start
    )
    blocks = store.group_signatures(errors)

    if args.json:
        return dumped(
            {
                "errors": blocks,
                "lines": [compact(line) for line in reversed(newest)],
                "read": reading.read,
            }
        )

    say(f"Errors in {args.guild_id} since {sources.moment(start)} UTC: {len(errors)}")
    for block in blocks:
        say(*block_lines(block))
    say(f"Last {len(newest)} lines in {args.guild_id}, newest first:")
    for line in reversed(newest):
        say(*line_lines(line, day=True, traceback=False))
    return closed(reading)


def command_find(args) -> int:
    reading = opened(args)
    lines = reading.lines(
        sources.Selection(
            levels=(args.level.upper(),) if args.level else (),
            guild_id=args.guild,
            session_id=args.session,
            text=args.text,
            newest=args.limit,
        ),
        since_moment(args.since, reading.now),
    )

    if args.json:
        return dumped(
            {"lines": [compact(line) for line in reversed(lines)], "read": reading.read}
        )

    for line in reversed(lines):
        say(*line_lines(line, day=True, traceback=args.traceback))
    if not lines:
        say("No line matched.")
    return closed(reading)


def command_status(args) -> int:
    data = store.summary(store.connect(args.db))
    print(f"database : {args.db}")
    print(f"entries  : {data['total']}")
    print(f"files    : {data['files']}")
    print(f"range    : {data['oldest']} .. {data['newest']}")
    for level, total in data["levels"].items():
        print(f"  {level:<9}{total}")
    return 0


def opened(args) -> sources.Sources:
    """The sources of one read command, as of now."""
    return sources.opened(args.db, args.env, sources.now())


def trace_records(
    trace_id: str, database: str
) -> tuple[list[dict[str, Any]], str | None]:
    """The `traces.runs` records of a run, and why they could not be read, if so."""
    try:
        return runs.read(trace_id, database), None
    except fetch.FetchError as error:
        return [], str(error)


def runs_of(lines: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The lines of one trace id cut into runs wherever an hour passes without one,
    oldest first: a six-letter id may name two runs in 14 days."""
    found: list[list[dict[str, Any]]] = []
    last = None
    for line in lines:
        moment = as_moment(line.get("ts"))
        if not found or last is None or moment is None or moment - last > RUN_GAP:
            found.append([])
        found[-1].append(line)
        last = moment or last
    return found


def block_lines(block: dict[str, Any]) -> list[str]:
    """One error signature as a block: count and title, when, what hit it, where, the
    newest runs and the frame of Keiko's code."""
    first, last = block["first_seen"], block["last_seen"]
    lines = [
        f"{block['occurrences']}× {block['error']}",
        f"  seen: {written(first)} to {written(last)} UTC",
    ]
    for label, values in (
        ("in", block["subjects"]),
        ("servers", block["guild_ids"]),
        ("trace_ids", block["trace_ids"]),
    ):
        if values:
            lines.append(listed(f"  {label}: ", values))
    if block["frame"]:
        lines.append(f"  frame: {block['frame']}")
    return lines


def line_lines(line: dict[str, Any], day: bool, traceback: bool) -> list[str]:
    """One log line as `HH:MM:SS LEVEL module:line message`, its ids under it, and its
    traceback when asked."""
    logged = written(line.get("ts"))
    clock = logged if day else logged[11:]
    place = f"{line.get('module') or '?'}:{line.get('line') or '?'}"
    message = str(line.get("message") or "").replace("\n", " ")
    lines = [f"{clock} {line.get('level') or '?'} {place} {message}"]
    ids = [
        f"{label} {line[key]}"
        for key, label in (("trace_id", "trace_id"), ("guild_id", "server"))
        if day and line.get(key)
    ]
    if ids:
        lines.append("  " + ", ".join(ids))
    if traceback and line.get("traceback"):
        shortened = store.FRAME.sub(frame_line, str(line["traceback"]))
        lines += ["  " + text for text in shortened.splitlines()]
    return lines


def frame_line(frame: re.Match[str]) -> str:
    """A traceback's frame line with its file from the repository's root."""
    indent = frame[0][: len(frame[0]) - len(frame[0].lstrip())]
    path = store.shown_path(frame["path"])
    return f'{indent}File "{path}", line {frame["line"]}, in {frame["function"]}'


def record_lines(record: dict[str, Any], database: str) -> list[str]:
    """A `traces.runs` record: when, its name, how it ended, how long it took, its
    error."""
    started = record.get("ts")
    lines = [
        f"traces.runs ({database}) {written(started)}: {record.get('name')}, "
        f"{record.get('result')} in {record.get('duration_ms')} ms"
    ]
    error = runs.error_of(record)
    if error:
        lines.append(f"  error: {error}")
    return lines


def listed(prefix: str, values: list[str]) -> str:
    """`values` after `prefix`, as many as fit the width, then how many more."""
    shown: list[str] = []
    for index, value in enumerate(values):
        rest = len(values) - index - 1
        tail = f" and {rest} more" if rest else ""
        if len(prefix + ", ".join([*shown, value]) + tail) > WIDTH:
            return prefix + ", ".join(shown) + f" and {len(values) - len(shown)} more"

        shown.append(value)
    return prefix + ", ".join(shown)


def written(value: Any) -> str:
    """A moment as the output writes it, `YYYY-MM-DD HH:MM:SS` in UTC."""
    moment = as_moment(value)
    if moment is None:
        return str(value or "?")[:19].replace("T", " ")
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def as_moment(value: Any) -> datetime | None:
    """A stored time as an aware moment."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def compact(record: dict[str, Any]) -> dict[str, Any]:
    """A line or record for `--json`: what it holds, without the index's own keys."""
    return {
        key: value
        for key, value in record.items()
        if value not in (None, "") and key not in ("id", "origin_ref", "_id")
    }


def say(*lines: str) -> None:
    """Print each line, cut to the width an agent reads."""
    for line in lines:
        print(line if len(line) <= WIDTH else line[: WIDTH - 1] + "…")


def dumped(answer: dict[str, Any]) -> int:
    print(json.dumps(answer, ensure_ascii=False, indent=2, default=str))
    return 0


def closed(reading: sources.Sources) -> int:
    """End an answer with what it read, wrapped at the width an agent reads."""
    lines = ["Read:"]
    for part in reading.read:
        joined = f"{lines[-1]}{',' if lines[-1] != 'Read:' else ''} {part}"
        if len(joined) > WIDTH and lines[-1] != "Read:":
            lines[-1] += ","
            lines.append(f"      {part}")
        else:
            lines[-1] = joined
    say(*lines)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m scripts.keiko logs")
    parser.add_argument("--db", default=store.DEFAULT_PATH)

    # SUPPRESS keeps a subcommand from overwriting a --db given before the verb.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS)

    reading = argparse.ArgumentParser(add_help=False, parents=[common])
    reading.add_argument(
        "--env",
        choices=("prod", "dev"),
        default="prod",
        help="whose lines: the Loki label and the index's env (default prod)",
    )
    reading.add_argument("--json", action="store_true")

    subparsers = parser.add_subparsers(dest="command", required=True)

    sync = subparsers.add_parser(
        "sync",
        help="index the hourly log files from R2 and the daily ones from Discord",
        parents=[common],
    )
    sync.add_argument(
        "--source",
        choices=("all", "r2", "channel"),
        default="all",
        help="where to read: every source whose credentials are set (default)",
    )
    sync.add_argument("--limit", type=int, default=0, help="stop after N files")
    sync.add_argument("--force", action="store_true", help="re-index indexed files")
    sync.add_argument(
        "--incremental",
        action="store_true",
        help="stop at the first already-indexed file (daily use)",
    )
    sync.set_defaults(handler=command_sync)

    errors = subparsers.add_parser(
        "errors", help="failures grouped by error signature", parents=[reading]
    )
    errors.add_argument(
        "--level", default="ERROR", help="this level and above (default ERROR)"
    )
    errors.add_argument("--since", default="24h", help="24h, 7d, or an ISO date")
    errors.add_argument("--limit", type=int, default=20, help="at most N signatures")
    errors.set_defaults(handler=command_errors)

    trace = subparsers.add_parser(
        "trace",
        help="every line of one run, and its traces.runs record",
        parents=[reading],
    )
    trace.add_argument("trace_id", help="the trace_id of an error card or a log line")
    trace.add_argument("--since", default="14d", help="24h, 7d, or an ISO date")
    trace.add_argument(
        "--mongo",
        choices=tuple(runs.DATABASES),
        default="dev",
        help="where traces.runs is read: dev (MONGO_URL, default) or prod",
    )
    trace.set_defaults(handler=command_trace)

    server = subparsers.add_parser(
        "server", help="one server's errors and its last lines", parents=[reading]
    )
    server.add_argument("guild_id", help="the server's ID, as a card writes it")
    server.add_argument("--since", default="7d", help="24h, 7d, or an ISO date")
    server.add_argument("--limit", type=int, default=20, help="the last N lines")
    server.set_defaults(handler=command_server)

    find = subparsers.add_parser(
        "find",
        aliases=["query"],
        help="the lines whose message or traceback holds a text",
        parents=[reading],
    )
    find.add_argument("text", nargs="?", help="matched in the message or traceback")
    find.add_argument("--since", default="7d", help="24h, 7d, or an ISO date")
    find.add_argument("--level", help="only this level")
    find.add_argument("--guild", help="only this server")
    find.add_argument("--session", help="every line of one interaction")
    find.add_argument("--limit", type=int, default=50, help="the newest N lines")
    find.add_argument("--traceback", action="store_true", help="print each traceback")
    find.set_defaults(handler=command_find)

    status = subparsers.add_parser(
        "status", help="what the local index holds", parents=[common]
    )
    status.set_defaults(handler=command_status)

    return parser


def main(argv: list[str]) -> int:
    if argv and argv[0] == "logs":
        argv = argv[1:]

    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except fetch.FetchError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
