"""The cold-tail log reader: parsing both file shapes, and indexing once.

The Discord logs channel is the archive, and it is heterogeneous — years of
plain-text renders before the Mongo sink, gzipped JSON Lines after it. If the
parser drops one of them, that stretch of history is simply gone, because
nothing else kept it.

Idempotence carries equal weight: syncing runs repeatedly against a channel
whose old messages never change, so re-reading a file must add nothing.
"""

import gzip
import json
import logging
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.constants import DBConfigs
from app.core import debug_logs
from app.core import trace as traces
from app.integrations import loki as app_loki
from app.integrations import r2
from app.logger import error_facts, record_fields
from scripts.keiko.logs import cli, fetch, parse, runs, sources, store  # noqa: E402
from scripts.keiko.logs import loki as logs_loki
from tests.mocks.database import MockMongoClient
from tests.mocks.loki import CONFIG as LOKI_CONFIG
from tests.mocks.loki import FakeLoki
from tests.mocks.r2 import FakeS3

pytestmark = pytest.mark.unit


TEXT_LOG = b"""[INFO] 2026-08-20 10:00:00 - MongoDB: OK
[INFO] 2026-08-20 10:00:01 (guild_id: 921659827523051530) - Command called
[ERROR] 2026-08-20 10:05:00 (interaction_id: 555) - Unexpected error
Traceback (most recent call last):
  File "/app/services/thing.py", line 42, in run
    raise ValueError("the real cause")
ValueError: the real cause
[INFO] 2026-08-20 10:06:00 - back to normal
"""


@pytest.fixture
def connection(tmp_path):
    return store.connect(str(tmp_path / "logs.db"))


def test_text_log_yields_one_record_per_entry_not_per_line():
    records = list(parse.parse_text_log(TEXT_LOG))

    assert len(records) == 4
    assert [record["level"] for record in records] == ["INFO", "INFO", "ERROR", "INFO"]


def test_a_traceback_stays_attached_to_the_entry_that_raised_it():
    """Continuation lines are the traceback; orphaning them loses the cause."""
    error = list(parse.parse_text_log(TEXT_LOG))[2]

    assert error["message"] == "Unexpected error"
    assert "ValueError: the real cause" in error["traceback"]
    assert "line 42, in run" in error["traceback"]


def test_the_optional_context_field_is_read_into_the_right_column():
    records = list(parse.parse_text_log(TEXT_LOG))

    assert records[1]["guild_id"] == "921659827523051530"
    assert records[1]["interaction_id"] is None
    assert records[2]["interaction_id"] == "555"
    assert records[0]["guild_id"] is None


def test_timestamps_become_comparable_iso_strings():
    first = list(parse.parse_text_log(TEXT_LOG))[0]

    assert first["ts"].startswith("2026-08-20T10:00:00")


def test_the_structured_export_keeps_what_the_text_format_never_had():
    payload = gzip.compress(
        b"\n".join(
            [
                json.dumps(
                    {
                        "ts": "2026-08-20T10:00:00+00:00",
                        "level": "ERROR",
                        "message": "boom",
                        "session_id": "abc123",
                        "feature": "block_links",
                        "traceback": "ValueError: boom",
                        "guild_id": "99",
                    }
                ).encode(),
            ]
        )
    )

    record = list(parse.parse_jsonl_gz(payload))[0]

    assert record["session_id"] == "abc123"
    assert record["feature"] == "block_links"
    assert record["guild_id"] == "99"


def test_a_corrupt_line_does_not_cost_the_rest_of_the_file():
    payload = gzip.compress(
        b'{"level": "INFO", "message": "kept"}\nnot json at all\n'
        b'{"level": "INFO", "message": "also kept"}\n'
    )

    records = list(parse.parse_jsonl_gz(payload))

    assert [record["message"] for record in records] == ["kept", "also kept"]


def test_the_extension_decides_the_parser():
    assert len(list(parse.parse_attachment("keiko_log_2023_01_01.log", TEXT_LOG))) == 4
    assert (
        list(
            parse.parse_attachment(
                "keiko_logs_2026-08-20.jsonl.gz",
                gzip.compress(b'{"message": "structured"}'),
            )
        )[0]["message"]
        == "structured"
    )


def test_reindexing_the_same_file_adds_nothing(connection):
    records = list(parse.parse_text_log(TEXT_LOG))

    first = store.insert_entries(connection, records, "keiko_log_2026_08_20.log")
    second = store.insert_entries(connection, records, "keiko_log_2026_08_20.log")

    assert first == 4
    assert second == 0
    assert store.summary(connection)["total"] == 4


def test_two_different_files_with_identical_lines_both_survive(connection):
    records = list(parse.parse_text_log(TEXT_LOG))

    store.insert_entries(connection, records, "day-one.log")
    store.insert_entries(connection, records, "day-two.log")

    assert store.summary(connection)["total"] == 8


def test_a_synced_message_is_remembered_so_the_next_run_can_skip_it(connection):
    assert store.already_synced(connection, "1") is False

    store.mark_synced(connection, "1", filename="keiko_log.log", entries=4)

    assert store.already_synced(connection, "1") is True
    assert store.already_synced(connection, "2") is False


def test_full_text_search_reaches_inside_the_traceback(connection):
    store.insert_entries(connection, list(parse.parse_text_log(TEXT_LOG)), "day.log")

    rows = store.query(connection, text="ValueError")

    assert len(rows) == 1
    assert rows[0]["message"] == "Unexpected error"


def test_filters_narrow_by_level_and_guild(connection):
    store.insert_entries(connection, list(parse.parse_text_log(TEXT_LOG)), "day.log")

    assert len(store.query(connection, level="ERROR")) == 1
    assert len(store.query(connection, guild_id="921659827523051530")) == 1


def test_repeated_failures_collapse_into_one_counted_row(connection):
    """300 copies of one stack trace is not 300 findings, and it costs context."""
    records = [
        {
            "ts": f"2026-08-20T10:00:{index:02d}",
            "level": "ERROR",
            "message": "Connection refused",
            "module": "twitch.py",
        }
        for index in range(30)
    ]
    records.append(
        {
            "ts": "2026-08-20T11:00:00",
            "level": "ERROR",
            "message": "Something else",
            "module": "youtube.py",
        }
    )
    store.insert_entries(connection, records, "day.log")

    rows = store.signatures(connection)

    assert len(rows) == 2
    assert rows[0]["occurrences"] == 30
    assert rows[0]["signature"] == "Connection refused"


def test_a_session_id_returns_the_whole_interaction(connection):
    store.insert_entries(
        connection,
        [
            {
                "ts": "2026-08-20T10:00:00",
                "level": "INFO",
                "message": "step 1",
                "session_id": "abc",
            },
            {
                "ts": "2026-08-20T10:00:05",
                "level": "INFO",
                "message": "step 2",
                "session_id": "abc",
            },
            {
                "ts": "2026-08-20T10:00:06",
                "level": "INFO",
                "message": "elsewhere",
                "session_id": "zzz",
            },
        ],
        "day.log",
    )

    rows = store.query(connection, session_id="abc")

    assert len(rows) == 2
    assert {row["message"] for row in rows} == {"step 1", "step 2"}


def day_log(date, message):
    return f"[INFO] {date} 10:00:00 - {message}\n".encode()


def run_sync(tmp_path, monkeypatch, attachments, payloads, **flags):
    from types import SimpleNamespace

    from scripts.keiko.logs import cli, fetch

    monkeypatch.setattr(fetch, "iter_log_attachments", lambda: iter(attachments))
    monkeypatch.setattr(fetch, "download", lambda url: payloads[url])

    args = SimpleNamespace(
        db=str(tmp_path / "logs.db"),
        force=False,
        incremental=False,
        limit=0,
        source="channel",
    )
    for key, value in flags.items():
        setattr(args, key, value)

    cli.command_sync(args)
    return store.connect(args.db)


def test_every_day_is_indexed_even_though_they_all_share_one_filename(
    tmp_path, monkeypatch
):
    """`doRollover` posts `logs/keiko_log.log` every night, so the name repeats.

    Broke as: idempotence keyed on the filename, so a full backfill reported
    success after indexing exactly one of 745 attachments and silently skipping
    the rest. A hole in the archive that announces itself as "done" is worse
    than a crash.
    """
    attachments = [
        {
            "filename": "keiko_log.log",
            "url": f"https://cdn/{day}",
            "size": 10,
            "message_id": str(day),
        }
        for day in (3, 2, 1)
    ]
    payloads = {
        "https://cdn/3": day_log("2026-08-20", "third day"),
        "https://cdn/2": day_log("2026-08-19", "second day"),
        "https://cdn/1": day_log("2026-08-18", "first day"),
    }

    connection = run_sync(tmp_path, monkeypatch, attachments, payloads)

    summary = store.summary(connection)
    assert summary["total"] == 3, "one entry per day must survive"
    assert summary["files"] == 3

    messages = {row["message"] for row in store.query(connection)}
    assert messages == {"first day", "second day", "third day"}


def test_resyncing_the_same_messages_still_adds_nothing(tmp_path, monkeypatch):
    attachments = [
        {
            "filename": "keiko_log.log",
            "url": "https://cdn/1",
            "size": 10,
            "message_id": "1",
        },
    ]
    payloads = {"https://cdn/1": day_log("2026-08-18", "only line")}

    run_sync(tmp_path, monkeypatch, attachments, payloads)
    connection = run_sync(tmp_path, monkeypatch, list(attachments), payloads)

    assert store.summary(connection)["total"] == 1


def test_identical_lines_on_different_days_are_both_kept(tmp_path, monkeypatch):
    """Two days can legitimately contain the exact same line."""
    attachments = [
        {
            "filename": "keiko_log.log",
            "url": f"https://cdn/{day}",
            "size": 10,
            "message_id": str(day),
        }
        for day in (2, 1)
    ]
    payloads = {
        "https://cdn/2": day_log("2026-08-19", "MongoDB: OK"),
        "https://cdn/1": day_log("2026-08-18", "MongoDB: OK"),
    }

    connection = run_sync(tmp_path, monkeypatch, attachments, payloads)

    assert store.summary(connection)["total"] == 2


REFUSED_START = (
    f"{DBConfigs.FATAL_START_PHRASE}: LoginFailure: Improper token has been passed."
)


@pytest.fixture
def every_level_connection(tmp_path):
    every_level_connection = store.connect(str(tmp_path / "logs.db"))
    store.insert_entries(
        every_level_connection,
        [
            {
                "ts": "2026-10-01T10:00:00",
                "level": "CRITICAL",
                "message": REFUSED_START,
            },
            {
                "ts": "2026-10-01T10:01:00",
                "level": "ERROR",
                "message": "Connection refused",
            },
            {"ts": "2026-10-01T10:02:00", "level": "WARNING", "message": "Slow reply"},
            {"ts": "2026-10-01T10:03:00", "level": "INFO", "message": "All good"},
        ],
        "day.log",
    )
    return every_level_connection


def signatures(every_level_connection, **options):
    return sorted(
        row["signature"] for row in store.signatures(every_level_connection, **options)
    )


def test_the_default_report_holds_a_refused_start(every_level_connection):
    """The errors report of the logs tool counts every record at its level and above.

    Reported in the v1 review: `logs errors` grouped only the records whose level was
    exactly ERROR, so the CRITICAL a refused start logs ("Discord refused to start the
    bot", `app/bot.py`'s `_report`) never appeared in the default report, the one record that
    says the bot is not running at all.

    Shared behaviour: `store.signatures` and the `errors` subcommand of `scripts/keiko/logs`.

    Guaranteed: the default report holds ERROR and CRITICAL; `--level WARNING` adds the
    warnings; nothing below the level asked for appears.
    """
    assert signatures(every_level_connection) == sorted(
        [REFUSED_START, "Connection refused"]
    )


def test_a_lower_level_adds_what_is_above_it_too(every_level_connection):
    assert signatures(every_level_connection, level="WARNING") == sorted(
        [REFUSED_START, "Connection refused", "Slow reply"]
    )


def test_the_errors_command_asks_for_error_and_above_by_default(tmp_path, capsys):
    path = str(tmp_path / "logs.db")
    store.insert_entries(
        store.connect(path),
        [
            {
                "ts": "2026-10-01T10:00:00",
                "level": "CRITICAL",
                "message": REFUSED_START,
            },
        ],
        "day.log",
    )

    assert cli.main(["logs", "--db", path, "errors", "--since", "2026-09-30"]) == 0

    assert DBConfigs.FATAL_START_PHRASE in capsys.readouterr().out


def test_a_schema_bump_keeps_the_old_index_aside(tmp_path):
    """Broke as: a new `SCHEMA_VERSION` dropped the whole index, and once the channel keeps
    the daily files 90 days the index is the only copy of the older logs.

    Guaranteed: an index of an older shape is copied to `<path>.v<old version>` before
    the new shape replaces it, with every entry it held.
    """
    path = tmp_path / "logs.db"
    old = sqlite3.connect(str(path))
    old.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, message TEXT)")
    old.execute("INSERT INTO entries (message) VALUES ('a line from 2024')")
    old.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION - 1}")
    old.commit()
    old.close()

    store.connect(str(path))

    kept = sqlite3.connect(str(tmp_path / f"logs.db.v{store.SCHEMA_VERSION - 1}"))
    assert kept.execute("SELECT message FROM entries").fetchall() == [
        ("a line from 2024",)
    ]


NOW = datetime(2026, 11, 26, 12, 30, tzinfo=timezone.utc)
SERVER, OTHER = "921659827523051530", "1001"
PERSON = "313482787149840394"
APPROVED_CARDS = (
    Path(__file__).resolve().parents[1]
    / "behavioral"
    / "contracts"
    / "approved_log_cards.json"
)


@pytest.fixture(autouse=True)
def laptop(monkeypatch):
    """The laptop as the reader sees it: no `.env` read, no token set, the clock at
    NOW."""
    monkeypatch.setattr(sources, "load_environment", lambda: None)
    monkeypatch.setattr(sources, "now", lambda: NOW)
    for name in (*logs_loki.READ_ENV, *fetch.R2_READ_ENV, *runs.DATABASES.values()):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def loki(monkeypatch):
    """Loki holding what the production bot pushed, read with the laptop's token."""
    fake = FakeLoki.install(monkeypatch, environment="prod")
    monkeypatch.setattr(logs_loki, "http_get", fake.query_range)
    monkeypatch.setenv("LOKI_URL", LOKI_CONFIG["LOKI_URL"])
    monkeypatch.setenv("LOKI_USER", LOKI_CONFIG["LOKI_USER"])
    monkeypatch.setenv("LOKI_READ_TOKEN", "glc-read-only")
    yield fake
    debug_logs.configure(SimpleNamespace())
    debug_logs.reset()


@pytest.fixture
def bucket(monkeypatch):
    """The production bucket of hourly files, read with the laptop's read-only token."""
    for name, value in (
        ("R2_ENDPOINT", "https://account.r2.example"),
        ("R2_READ_BUCKET", "keiko-prod"),
        ("R2_READ_ACCESS_KEY_ID", "read-only-key"),
        ("R2_READ_SECRET_ACCESS_KEY", "read-only-secret"),
    ):
        monkeypatch.setenv(name, value)
    return FakeS3.install(monkeypatch)


@pytest.fixture
def mongo(monkeypatch):
    """`traces.runs` of the two databases the reader may name, and the URLs it used."""
    monkeypatch.setenv("MONGO_URL", "mongodb://dev.example/?directConnection=true")
    monkeypatch.setenv("MONGO_URL_PROD", "mongodb+srv://prod.example")
    client = MockMongoClient()
    client.urls = []

    def connect(url):
        client.urls.append(url)
        return client

    monkeypatch.setattr(runs, "connect", connect)
    return client


@pytest.fixture
def database(tmp_path):
    return str(tmp_path / "logs.db")


def pushed(*documents):
    """Push log documents the way the bot's sink does."""
    stack = app_loki.settings(SimpleNamespace(**LOKI_CONFIG))
    app_loki.push(stack, [debug_logs.entry_of(document) for document in documents])


def logged(moment, message, level="INFO", traceback_text=None, **ids):
    """One log document of the production bot at `moment`, with the ids given."""
    document = debug_logs.build_document(
        level=level, message=message, ts=moment, traceback_text=traceback_text
    )
    document.update(ids)
    return document


def stored_hour(bucket, hour, documents):
    """The hourly file of `hour` in R2, as the bot uploads it."""
    lines = "".join(debug_logs.line_of(document) + "\n" for document in documents)
    bucket.objects[r2.log_key(hour)] = SimpleNamespace(
        bucket="keiko-prod",
        body=gzip.compress(lines.encode()),
        metadata={"records": str(len(documents))},
    )


def unknown_interaction():
    raise discord.NotFound(
        SimpleNamespace(status=404, reason="Not Found"),
        {"code": 10062, "message": "Unknown interaction"},
    )


def failed_run(monkeypatch, trace_id, guild_id, moment):
    """One run of /notifications kick lives that hit Unknown interaction at `moment`: its
    lines as the bot logs them, its error card's facts and its `traces.runs` record."""
    monkeypatch.setattr(traces, "new_trace_id", lambda: trace_id)
    with traces.trace_scope(
        "notifications kick lives",
        guild_id=guild_id,
        user_id=PERSON,
        source="slash",
        command="notifications kick lives",
    ) as run:
        started = debug_logs.build_document(
            level="INFO",
            message="`/notifications kick lives` started",
            ts=moment - timedelta(seconds=2),
        )
        try:
            unknown_interaction()
        except discord.NotFound:
            record = logging.LogRecord(
                "app",
                logging.ERROR,
                __file__,
                1,
                "Could not answer",
                None,
                sys.exc_info(),
            )
        record.created = moment.timestamp()
        facts = error_facts(record, "prod")
        failed = debug_logs.build_document(**record_fields(record))
    return [started, failed], facts, traces.run_document(run)


def read(capsys, *argv):
    """What a logs command prints, run against the index of the test."""
    assert cli.main(["logs", *argv]) == 0
    return capsys.readouterr().out


def answered(capsys, *argv):
    """What a logs command answers with `--json`."""
    return json.loads(read(capsys, *argv, "--json"))


def card_texts_of(payload):
    """Every text a recorded card payload shows, top to bottom."""
    texts = []
    for component in payload.get("components", []):
        if component.get("content"):
            texts.append(component["content"])
        texts += card_texts_of(component)
    return texts


def card_keys(payload):
    """The keys the investigate skill reads off an error card: the trace_id of its
    muted line, the server ID in code after `in` on its By line, the command of its
    bold line and the error's name in its title."""
    text = "\n".join(card_texts_of(payload))
    return {
        "trace_id": re.search(r"trace_id `(\w+)`", text)[1],
        "server": re.search(r" in `(\d+)`", text)[1],
        "command": re.search(r"\*\*(/[^*]+)\*\*", text)[1],
        "error": re.search(r"^### ❌ (\w+):", text, re.M)[1],
    }


def test_two_lines_of_one_error_are_one_block_with_their_runs_and_server(
    loki, monkeypatch, database, capsys
):
    """The same error in two runs reads as one block: how often, what ran, where, and
    both runs to open."""
    first, _facts, _record = failed_run(
        monkeypatch, "1a2b3c", SERVER, NOW - timedelta(minutes=30)
    )
    second, _facts, _record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(minutes=29)
    )
    pushed(*first, *second)

    out = read(capsys, "--db", database, "errors")

    assert "2× NotFound: Unknown interaction" in out
    assert "in: /notifications kick lives" in out
    assert f"servers: {SERVER}" in out
    assert "trace_ids: 526cff, 1a2b3c" in out


def test_a_block_carries_the_signature_of_the_error_card_of_the_same_record(
    loki, monkeypatch, database, capsys
):
    lines, facts, _record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(minutes=5)
    )
    pushed(*lines)

    [block] = answered(capsys, "--db", database, "errors")["errors"]

    assert block["signature"] == facts["signature"]
    assert block["error"] == facts["error"]


def test_a_day_is_read_from_loki_alone(loki, bucket, database, capsys):
    pushed(logged(NOW - timedelta(hours=2), "boom", level="ERROR"))

    out = read(capsys, "--db", database, "errors", "--since", "24h")

    assert "1× boom" in out
    assert out.splitlines()[-1] == "Read: Loki 2026-11-25 12:30..now (prod)"
    assert store.summary(store.connect(database))["files"] == 0


def test_a_month_reads_loki_for_14_days_and_r2_before_them_each_hour_once(
    loki, bucket, database, capsys
):
    """The newest 14 days come from Loki, the current hour included though R2 has no
    file for it yet, the older hours from R2, and an hour both hold is read once."""
    hours = [
        NOW.replace(minute=0) - timedelta(hours=back) for back in range(31 * 24, -1, -1)
    ]
    lines = {
        hour: logged(hour + timedelta(minutes=5), "boom", level="ERROR")
        for hour in hours
    }
    pushed(*(line for hour, line in lines.items() if hour >= NOW - timedelta(days=16)))
    for hour in hours[:-1]:
        stored_hour(bucket, hour, [lines[hour]])
    since = NOW - timedelta(days=30)

    answer = answered(capsys, "--db", database, "errors", "--since", "30d")

    [block] = answer["errors"]
    expected = [line for line in lines.values() if line["ts"] >= since]
    assert block["occurrences"] == len(expected)
    assert block["last_seen"] == lines[hours[-1]]["ts"].isoformat()
    assert block["first_seen"] == expected[0]["ts"].isoformat()
    boundary = sources.loki_boundary(NOW)
    assert all(
        int(asked.start) >= app_loki.nanoseconds(boundary) for asked in loki.reads
    )
    assert answer["read"] == [
        "Loki 2026-11-12 13:00..now (prod)",
        "R2 2026-10-27 12:30..2026-11-12 13:00",
    ]


def test_trace_prints_the_runs_lines_in_order_and_its_record(
    loki, mongo, monkeypatch, database, capsys
):
    lines, _facts, record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(minutes=10)
    )
    noise, _facts, _record = failed_run(
        monkeypatch, "9f00aa", OTHER, NOW - timedelta(minutes=9)
    )
    pushed(*lines, *noise)
    mongo["traces"]["runs"].insert_one(record)

    out = read(capsys, "--db", database, "trace", "526cff")

    started = out.index("`/notifications kick lives` started")
    assert started < out.index("ERROR test_logs_tool.py:")
    assert "NotFound: 404 Not Found (error code: 10062): Unknown interaction" in out
    assert "traces.runs (dev)" in out and "notifications kick lives," in out
    assert "9f00aa" not in out and OTHER not in out


def test_a_trace_id_two_runs_share_prints_both_newest_first(
    loki, mongo, monkeypatch, database, capsys
):
    older, _facts, _record = failed_run(
        monkeypatch, "526cff", OTHER, NOW - timedelta(days=3)
    )
    newer, _facts, _record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(minutes=10)
    )
    pushed(*older, *newer)

    out = read(capsys, "--db", database, "trace", "526cff")

    assert "2 runs have trace_id 526cff, newest first." in out
    assert out.index("first line 2026-11-26") < out.index("first line 2026-11-23")


def test_trace_reads_the_development_database_unless_told_otherwise(
    loki, mongo, database, capsys
):
    out = read(capsys, "--db", database, "trace", "526cff")

    assert mongo.urls == ["mongodb://dev.example/?directConnection=true"]
    assert "traces.runs (dev)" in out[out.index("Read: ") :]


def test_server_keeps_only_that_servers_lines(loki, monkeypatch, database, capsys):
    lines, _facts, _record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(hours=3)
    )
    pushed(
        *lines,
        logged(NOW - timedelta(hours=2), "greeted a member", guild_id=SERVER),
        logged(NOW - timedelta(hours=1), "another server's line", guild_id=OTHER),
        logged(
            NOW - timedelta(hours=1), "another server failed", "ERROR", guild_id=OTHER
        ),
    )

    out = read(capsys, "--db", database, "server", SERVER)

    assert "1× NotFound: Unknown interaction" in out
    assert "greeted a member" in out
    assert "another server" not in out


def test_find_matches_the_message_and_the_traceback_and_query_is_the_same(
    loki, monkeypatch, database, capsys
):
    lines, _facts, _record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(hours=3)
    )
    pushed(
        *lines,
        logged(NOW - timedelta(hours=2), "Unknown Interaction ignored", guild_id=OTHER),
        logged(NOW - timedelta(hours=1), "nothing to see"),
    )

    found = read(capsys, "--db", database, "find", "unknown interaction")
    queried = read(capsys, "--db", database, "query", "unknown interaction")

    assert found == queried
    assert "Could not answer" in found
    assert "Unknown Interaction ignored" in found
    assert "nothing to see" not in found
    assert found.index("Unknown Interaction ignored") < found.index("Could not answer")


def test_every_answer_is_short_lines_or_json_and_names_what_it_read(
    loki, bucket, mongo, monkeypatch, database, capsys
):
    lines, _facts, record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(days=20)
    )
    stored_hour(bucket, NOW.replace(minute=0) - timedelta(days=20), lines)
    mongo["traces"]["runs"].insert_one(record)
    many = [str(10**17 + index) for index in range(30)]
    pushed(
        *[
            logged(NOW - timedelta(minutes=index), "x" * 300, "ERROR", guild_id=guild)
            for index, guild in enumerate(many)
        ]
    )
    commands = (
        ("errors", "--since", "30d"),
        ("trace", "526cff", "--since", "30d"),
        ("server", SERVER, "--since", "30d"),
        ("find", "x", "--since", "30d", "--traceback"),
    )

    for command in commands:
        out = read(capsys, "--db", database, *command)
        answer = answered(capsys, "--db", database, *command)

        assert all(len(line) <= cli.WIDTH for line in out.splitlines()), command
        assert "Loki 2026-11-12 13:00..now (prod)" in answer["read"], command
        assert "R2 2026-10-27 12:30..2026-11-12 13:00" in answer["read"], command
        assert out.splitlines()[-1].startswith("Read: "), command


def test_an_error_card_leads_to_its_run_its_record_and_its_frame(
    loki, mongo, monkeypatch, database, capsys
):
    """From the text of an approved error card, the keys the skill reads lead `trace`
    to the run's lines and record, and `server` to the error's block and frame."""
    card = json.loads(APPROVED_CARDS.read_text(encoding="utf-8"))["error"]
    keys = card_keys(card)
    first, _facts, _record = failed_run(
        monkeypatch, "1a2b3c", keys["server"], NOW - timedelta(minutes=30)
    )
    lines, _facts, record = failed_run(
        monkeypatch, keys["trace_id"], keys["server"], NOW - timedelta(minutes=29)
    )
    noise, _facts, _record = failed_run(
        monkeypatch, "9f00aa", OTHER, NOW - timedelta(minutes=20)
    )
    pushed(*first, *lines, *noise)
    mongo["traces"]["runs"].insert_one(record)

    traced = read(capsys, "--db", database, "trace", keys["trace_id"])
    server = read(capsys, "--db", database, "server", keys["server"])

    assert keys == {
        "trace_id": "526cff",
        "server": SERVER,
        "command": "/notifications kick lives",
        "error": "NotFound",
    }
    assert (
        f"Run {keys['trace_id']} in {SERVER}, first line 2026-11-26 12:00:58 UTC, 2 lines"
        in (traced)
    )
    assert re.search(r"traces\.runs \(dev\) [\d-]+ [\d:]+: notifications kick", traced)
    assert f"2× {keys['error']}: Unknown interaction" in server
    assert f"in: {keys['command']}" in server
    assert "frame: test_logs_tool.py:" in server and "in unknown_interaction" in server
    assert OTHER not in server


def test_errors_in_the_last_day_lead_to_the_newest_run_in_two_commands(
    loki, mongo, monkeypatch, database, capsys
):
    lines, _facts, record = failed_run(
        monkeypatch, "526cff", SERVER, NOW - timedelta(hours=5)
    )
    pushed(*lines)
    mongo["traces"]["runs"].insert_one(record)

    [block] = answered(capsys, "--db", database, "errors", "--since", "24h")["errors"]
    traced = read(capsys, "--db", database, "trace", block["trace_ids"][0])

    assert block["frame"].startswith("test_logs_tool.py:")
    assert "Could not answer" in traced
    assert "traces.runs (dev)" in traced
