"""Reading the logs off Loki, R2 and Discord: the hourly files, the days and pages of a
Loki read, pagination, rate limits, and refusals.

This runs against production credentials on a bucket and a channel holding months of
history, so the two ways it can go wrong both cost something real: stopping early
leaves a silent hole in the index, and ignoring a 429 gets the token rate limited.
"""

import gzip
import io
import json
import os
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import debug_logs  # noqa: E402
from app.integrations import loki as app_loki  # noqa: E402
from app.integrations import r2  # noqa: E402
from scripts.keiko.logs import cli, fetch, store  # noqa: E402
from scripts.keiko.logs import loki as logs_loki  # noqa: E402
from tests.mocks.loki import CONFIG as LOKI_CONFIG  # noqa: E402
from tests.mocks.loki import FakeLoki  # noqa: E402
from tests.mocks.r2 import FakeS3  # noqa: E402

pytestmark = pytest.mark.unit


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("DISCORD_BOT_TOKEN_PROD", "test-token")
    monkeypatch.setenv("ADMIN_LOGS_FILES_CHANNEL_ID", "12345")


def message(index, filename="keiko_log.log"):
    return {
        "id": str(index),
        "attachments": [
            {"filename": filename, "url": f"https://cdn/{index}", "size": 10}
        ],
    }


def fake_urlopen(pages):
    """Serves prepared pages in order and records the URLs requested."""
    calls = []

    def opener(request, timeout=None):
        calls.append(request.full_url)
        return FakeResponse(json.dumps(pages.pop(0)).encode())

    opener.calls = calls
    return opener


def test_it_walks_every_page_until_the_channel_runs_out(monkeypatch):
    first = [message(index) for index in range(fetch.PAGE)]
    second = [message(1000), message(1001)]
    opener = fake_urlopen([first, second])
    monkeypatch.setattr(urllib.request, "urlopen", opener)

    collected = list(fetch.iter_messages())

    assert len(collected) == fetch.PAGE + 2
    assert "before=" not in opener.calls[0]
    assert f"before={first[-1]['id']}" in opener.calls[1]


def test_a_short_page_ends_the_walk_without_another_request(monkeypatch):
    opener = fake_urlopen([[message(1)]])
    monkeypatch.setattr(urllib.request, "urlopen", opener)

    assert len(list(fetch.iter_messages())) == 1
    assert len(opener.calls) == 1


def test_only_log_shaped_attachments_are_offered(monkeypatch):
    page = [
        message(1, "keiko_log_2023_01_01.log"),
        message(2, "keiko_logs_2026-08-20.jsonl.gz"),
        message(3, "screenshot.png"),
    ]
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen([page]))

    names = [item["filename"] for item in fetch.iter_log_attachments()]

    assert names == ["keiko_log_2023_01_01.log", "keiko_logs_2026-08-20.jsonl.gz"]


def test_a_rate_limit_is_waited_out_rather_than_hammered(monkeypatch):
    slept = []
    monkeypatch.setattr(fetch.time, "sleep", slept.append)

    attempts = {"count": 0}

    def opener(request, timeout=None):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {"Retry-After": "3"}, None
            )
        return FakeResponse(json.dumps([]).encode())

    monkeypatch.setattr(urllib.request, "urlopen", opener)

    list(fetch.iter_messages())

    assert attempts["count"] == 2
    assert slept and slept[0] >= 3


def test_a_refused_token_says_what_to_check(monkeypatch):
    def opener(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", opener)

    with pytest.raises(fetch.FetchError) as error:
        list(fetch.iter_messages())

    assert "admin guild" in str(error.value)


def test_a_missing_token_fails_before_any_request(monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN_PROD", raising=False)
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)

    with pytest.raises(fetch.FetchError) as error:
        fetch.token()

    assert "DISCORD_BOT_TOKEN_PROD" in str(error.value)


def test_relative_windows_become_absolute_timestamps():
    assert cli.parse_since(None) is None
    assert cli.parse_since("2026-08-01") == "2026-08-01"
    assert cli.parse_since("24h") < cli.parse_since("1h")
    assert cli.parse_since("7d") < cli.parse_since("24h")


def test_the_database_flag_works_on_either_side_of_the_verb():
    """`logs status --db X` is what a person types first, and it used to fail."""
    parser = cli.build_parser()

    assert parser.parse_args(["--db", "/tmp/a.db", "status"]).db == "/tmp/a.db"
    assert parser.parse_args(["status", "--db", "/tmp/a.db"]).db == "/tmp/a.db"
    assert parser.parse_args(["status"]).db == store.DEFAULT_PATH


def test_a_flag_given_before_the_verb_is_not_overwritten_by_the_subcommand():
    parser = cli.build_parser()

    assert (
        parser.parse_args(["--db", "/tmp/before.db", "errors"]).db == "/tmp/before.db"
    )


def test_only_a_daily_log_file_is_read_never_a_backup(monkeypatch):
    """Of the files the logs files channel holds for a day, only the daily log is read.

    Broke as: the lookup answered with the first message whose text held the date, and
    the daily backup's message names its date too, so for today it answered with the
    sealed backup's link. Shared behaviour: the channel reader of `scripts/keiko/logs`
    (`fetch.iter_log_attachments`), once `/admin logs` left with the hourly files.
    Guaranteed: only a file named like a daily log is an answer.
    """
    page = [
        message(1, "keiko_backup_2026-10-01.zip.age"),
        message(2, "keiko_events_2026-09.jsonl.gz.age"),
        message(3, "keiko_logs_2026-10-01.jsonl.gz"),
    ]
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen([page]))

    names = [item["filename"] for item in fetch.iter_log_attachments()]

    assert names == ["keiko_logs_2026-10-01.jsonl.gz"]


def test_a_message_without_a_file_is_skipped(monkeypatch):
    """A message that carries no file is read past, never taken for a log.

    Broke as: a backup summary posted without a file names its date, and the lookup read
    `message.attachments[0]` and raised IndexError instead of reading on.
    """
    page = [
        {"id": "1", "attachments": []},
        {"id": "2"},
        message(3, "keiko_log.log"),
    ]
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen([page]))

    names = [item["filename"] for item in fetch.iter_log_attachments()]

    assert names == ["keiko_log.log"]


READ_TOKEN = {
    "R2_ENDPOINT": "https://account.r2.example",
    "R2_READ_BUCKET": "keiko-prod",
    "R2_READ_ACCESS_KEY_ID": "read-only-key",
    "R2_READ_SECRET_ACCESS_KEY": "read-only-secret",
}


def hour_file(hour, *messages):
    lines = [
        json.dumps(
            {
                "ts": (hour + timedelta(minutes=index)).isoformat(),
                "level": "INFO",
                "message": text,
            }
        )
        for index, text in enumerate(messages)
    ]
    return gzip.compress(("\n".join(lines) + "\n").encode())


@pytest.fixture
def bucket(monkeypatch):
    """The production bucket with two hours of logs and a backup, read-only token set."""
    for name, value in READ_TOKEN.items():
        monkeypatch.setenv(name, value)
    fake = FakeS3.install(monkeypatch, page_size=1)
    first = datetime(2026, 12, 10, 13, tzinfo=timezone.utc)
    for hour, messages in (
        (first, ("joined a server", "a setup saved")),
        (first + timedelta(hours=1), ("a command failed",)),
    ):
        fake.objects[r2.log_key(hour)] = SimpleNamespace(
            bucket="keiko-prod", body=hour_file(hour, *messages), metadata={}
        )
    fake.objects["backups/2026/12/keiko_backup_2026-12-10.zip.age"] = SimpleNamespace(
        bucket="keiko-prod", body=b"sealed", metadata={}
    )
    return fake


def test_sync_indexes_every_hourly_file_r2_keeps_with_the_read_only_token(
    bucket, tmp_path
):
    """`sync` reads every hourly file under `logs/`, page after page, never the
    backup beside them, with the laptop's read-only token, never the bot's."""
    database = str(tmp_path / "logs.db")

    assert cli.main(["logs", "--db", database, "sync", "--source", "r2"]) == 0

    connection = store.connect(database)
    assert {row["message"] for row in store.query(connection)} == {
        "joined a server",
        "a setup saved",
        "a command failed",
    }
    assert store.summary(connection)["files"] == 2
    assert {client.access_key_id for client in bucket.clients} == {"read-only-key"}
    assert {client.bucket for client in bucket.clients} == {"keiko-prod"}


def test_syncing_r2_again_adds_nothing_and_incremental_stops_at_the_first_known_hour(
    bucket, tmp_path, capsys
):
    database = str(tmp_path / "logs.db")
    cli.main(["logs", "--db", database, "sync", "--source", "r2"])

    cli.main(["logs", "--db", database, "sync", "--source", "r2", "--incremental"])

    assert store.summary(store.connect(database))["total"] == 3
    assert (
        "Reached an already indexed file (r2:logs/2026/12/10/"
        in capsys.readouterr().out
    )


def test_sync_without_any_token_says_what_to_set(monkeypatch, tmp_path, capsys):
    for name in (*READ_TOKEN, "DISCORD_BOT_TOKEN_PROD", "DISCORD_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    assert cli.main(["logs", "--db", str(tmp_path / "logs.db"), "sync"]) == 1

    error = capsys.readouterr().err
    assert "R2_READ_ACCESS_KEY_ID" in error and "DISCORD_BOT_TOKEN_PROD" in error


READ_STACK = app_loki.Settings(
    LOKI_CONFIG["LOKI_URL"], LOKI_CONFIG["LOKI_USER"], "glc-read-only"
)
SELECTOR = '{app="keiko", env="prod"}'
MIDNIGHT = datetime(2026, 11, 26, tzinfo=timezone.utc)


@pytest.fixture
def pushed_loki(monkeypatch):
    """Loki holding five production lines on one day and one the day before, read
    through the reader's HTTP call."""
    fake = FakeLoki.install(monkeypatch, environment="prod")
    monkeypatch.setattr(logs_loki, "http_get", fake.query_range)
    stack = app_loki.settings(SimpleNamespace(**LOKI_CONFIG))
    moments = [MIDNIGHT - timedelta(hours=3)] + [
        MIDNIGHT + timedelta(hours=hour) for hour in range(1, 6)
    ]
    app_loki.push(
        stack,
        [
            debug_logs.entry_of(
                debug_logs.build_document(
                    level="INFO", message=f"line {index}", ts=moment
                )
            )
            for index, moment in enumerate(moments)
        ],
    )
    yield fake
    debug_logs.configure(SimpleNamespace())
    debug_logs.reset()


def test_a_long_window_is_read_a_day_at_a_time_and_a_busy_day_page_by_page(
    pushed_loki, monkeypatch
):
    """Every line of a window comes back once, in order, though each read covers one
    UTC day and returns at most the query's line limit, with the read-only token."""
    monkeypatch.setattr(logs_loki, "LINE_LIMIT", 2)

    lines = logs_loki.Reader(READ_STACK).lines(
        SELECTOR, MIDNIGHT - timedelta(days=1), MIDNIGHT + timedelta(hours=12)
    )

    assert [line["message"] for line in lines] == [
        f"line {index}" for index in range(6)
    ]
    for asked in pushed_loki.reads:
        start, end = int(asked.start) // 10**9, int(asked.end) // 10**9
        assert (end - 1) // 86400 == start // 86400
        assert int(asked.limit) <= 2
        assert asked.auth == (LOKI_CONFIG["LOKI_USER"], "glc-read-only")


def test_the_newest_lines_are_read_from_the_newest_day_back(pushed_loki):
    lines = logs_loki.Reader(READ_STACK).lines(
        SELECTOR, MIDNIGHT - timedelta(days=1), MIDNIGHT + timedelta(hours=12), newest=2
    )

    assert [line["message"] for line in lines] == ["line 4", "line 5"]
    assert {asked.direction for asked in pushed_loki.reads} == {"backward"}
    assert all(
        int(asked.start) >= app_loki.nanoseconds(MIDNIGHT)
        for asked in pushed_loki.reads
    )


def test_a_rate_limited_read_is_waited_out_rather_than_hammered(pushed_loki):
    slept = []
    pushed_loki.read_answers = [429]

    lines = logs_loki.Reader(READ_STACK, sleep=slept.append).lines(
        SELECTOR, MIDNIGHT, MIDNIGHT + timedelta(hours=12)
    )

    assert len(lines) == 5
    assert slept == [1.0]


def test_a_refused_read_token_says_what_to_check(pushed_loki):
    pushed_loki.read_answers = [401]

    with pytest.raises(fetch.FetchError) as error:
        logs_loki.Reader(READ_STACK).lines(
            SELECTOR, MIDNIGHT, MIDNIGHT + timedelta(hours=1)
        )

    assert "LOKI_READ_TOKEN" in str(error.value)


def test_the_reader_reads_only_the_hourly_files_of_its_window(bucket):
    """R2 is listed one UTC day at a time, and only the hours of the window come back."""
    reader = fetch.r2_bucket()
    first = datetime(2026, 12, 10, 13, tzinfo=timezone.utc)

    keys = [
        item["key"]
        for item in fetch.iter_r2_hours(
            reader, first + timedelta(hours=1), first + timedelta(hours=2)
        )
    ]

    assert keys == [r2.log_key(first + timedelta(hours=1))]
