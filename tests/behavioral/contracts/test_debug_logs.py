"""Contract for the debug-log sink: the hot window of "why did it break?", in Loki,
in the hourly files and in R2.

Three properties carry the whole design, and each one has cost somewhere else
in this file if it breaks:

- Recording never blocks, never raises, never grows without bound. A command
  must not fail because a log could not be written.
- Pushing never logs. This sink runs underneath `logging`, so a warning
  about a failed push is itself a push — that is a loop, not a message.
- The full traceback survives. It is the reason this exists: the Discord embed
  truncates to the last 15 frames and 3000 characters
  (`format_traceback_message`).
"""

import asyncio
import base64
import gzip
import io
import json
import logging
import os
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pyrage
import pytest
import requests
from bson import ObjectId, json_util
from prometheus_client import REGISTRY
from pyrage import x25519

from app import logger as app_logger
from app.config import AppConfig
from app.constants import Commands, Observability
from app.constants import Commands as constants
from app.constants import LogTypes as logconstants
from app.core import analytics, debug_logs, logs_archive
from app.core import jobs as analytics_cog
from app.core.jobs import Analytics
from app.core.trace import trace_scope
from app.data import data, wait
from app.integrations import r2
from app.logger import HourlyLogFiles, StoredLogsHandler, record_fields
from app.migrations.runner import declared_structure
from tests.behavioral.harness.locators import walk_items
from tests.generators.moderations import seed_cog
from tests.helpers.assertions import keys_in, values_in
from tests.helpers.components import card_texts
from tests.helpers.config import production_config
from tests.helpers.logs import FakeChannel, shown
from tests.helpers.loop import (
    MIN_TICKS,
    blocking_rows,
    slow,
    ticks_while,
)
from tests.mocks.loki import FakeLoki
from tests.mocks.r2 import R2_CONFIG, FakeS3

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("debug_logs")]


def make_record(message="something happened", level=logging.INFO, **extra):
    record = logging.LogRecord(
        name="app.test",
        level=level,
        pathname="/app/services/thing.py",
        lineno=42,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def install_handler():
    handler = StoredLogsHandler()
    logging.getLogger().removeHandler(handler)
    return handler


@pytest.fixture
def loki(monkeypatch):
    """The sink configured with a Loki stack that answers from memory."""
    return FakeLoki.install(monkeypatch)


def failed_deliveries(part):
    """The pushes, uploads or log cards of `part` Prometheus counted as failed."""
    labels = {"part": part}
    return REGISTRY.get_sample_value("keiko_log_delivery_failures_total", labels) or 0.0


def test_a_full_queue_drops_the_record_instead_of_raising():
    for index in range(constants.DEBUG_LOGS_QUEUE_MAXSIZE + 25):
        accepted = debug_logs.record(
            debug_logs.build_document(level="INFO", message=f"line {index}")
        )
        assert accepted in (True, False)

    stats = debug_logs.stats()
    assert stats["dropped"] == 25
    assert stats["queue_depth"] == constants.DEBUG_LOGS_QUEUE_MAXSIZE


def test_a_broken_record_never_reaches_the_caller():
    handler = install_handler()

    class Exploding:
        def __str__(self):
            raise ValueError("cannot render")

    handler.emit(make_record(message="%s", args=(Exploding(),)))

    assert debug_logs.stats()["recorded"] == 0


def test_disabling_the_sink_stops_recording():
    debug_logs.configure(
        type(
            "Config",
            (),
            {
                "DEBUG_LOGS_ENABLED": False,
                "is_prod": lambda self=None: False,
            },
        )()
    )

    assert debug_logs.record({"message": "ignored"}) is False
    assert debug_logs.stats()["recorded"] == 0


def test_a_failing_write_never_produces_another_log(loki):
    """A logger call here would be recorded, fail, and log again — forever.

    Broke as: the analytics writer reports failures with `logger.warn`. Copying
    that into a sink that *drains the logger* turns one dead connection into an
    unbounded write storm. The failure has to leave the logging tree entirely.
    """
    handler = install_handler()
    logging.getLogger().addHandler(handler)
    loki.answers = [requests.ConnectionError("loki is down")]

    debug_logs.record(debug_logs.build_document(level="ERROR", message="boom"))

    reported = []
    wait(debug_logs.flush(on_error=reported.append))

    try:
        assert len(reported) == 1
        assert isinstance(reported[0], requests.ConnectionError)
        # The queue is not refilled by the failure handling itself.
        assert debug_logs.stats()["queue_depth"] == 0
        assert debug_logs.stats()["failed"] == 1
    finally:
        logging.getLogger().removeHandler(handler)


def test_flushing_without_arguments_still_reports_the_failure(loki, capsys):
    """The guard is the default, not something a caller has to remember.

    Broke as: `flush(on_error=None)` swallowed the exception entirely when the
    argument was omitted, so a second caller would lose write failures in
    silence. Every caller getting it right is not an invariant.
    """
    loki.answers = [requests.ConnectionError("loki is down")]
    debug_logs.record(debug_logs.build_document(level="ERROR", message="boom"))
    counted = failed_deliveries("loki_push")

    wait(debug_logs.flush())

    assert "loki is down" in capsys.readouterr().err
    assert debug_logs.stats()["failed"] == 1
    assert failed_deliveries("loki_push") == counted + 1, "Grafana counts it too"


def test_the_failure_reporter_does_not_call_the_logger(capsys):
    handler = install_handler()
    logging.getLogger().addHandler(handler)
    try:
        debug_logs.report_flush_failure(ConnectionError("loki is down"))
    finally:
        logging.getLogger().removeHandler(handler)

    assert "loki is down" in capsys.readouterr().err
    assert debug_logs.stats()["recorded"] == 0


def test_the_whole_traceback_is_stored_not_the_truncated_embed_version(loki):
    handler = install_handler()

    try:
        raise ValueError("the real cause")
    except ValueError:
        import sys

        record = make_record(message="failed", level=logging.ERROR)
        record.exc_info = sys.exc_info()
        handler.emit(record)

    wait(debug_logs.flush())
    document = loki.documents[0]

    assert "ValueError: the real cause" in document["traceback"]
    assert "Traceback (most recent call last)" in document["traceback"]


def test_a_log_written_inside_a_trace_carries_the_session(loki):
    handler = install_handler()

    with trace_scope("block_links", guild_id="99", user_id="7", source="slash"):
        handler.emit(make_record("inside the flow"))

    wait(debug_logs.flush())
    document = loki.documents[0]

    assert document["guild_id"] == "99"
    assert document["user_id"] == "7"
    assert document["session_id"] is not None
    assert document["message"] == "inside the flow"


def test_record_metadata_points_at_the_code_that_logged(loki):
    handler = install_handler()
    handler.emit(make_record("where am i"))
    wait(debug_logs.flush())

    document = loki.documents[0]
    assert document["module"] == "thing.py"
    assert document["line"] == 42
    assert document["level"] == "INFO"
    assert document["v"] == debug_logs.SCHEMA_VERSION


def test_every_stored_line_names_the_release_that_wrote_it(monkeypatch, loki):
    """A line from before a deploy and one from after it read alike without this."""
    monkeypatch.setenv("APP_VERSION", "v1.4.0")
    handler = install_handler()
    handler.emit(make_record("after the deploy"))
    wait(debug_logs.flush())

    assert loki.documents[0]["app_version"] == "v1.4.0"


def test_an_oversized_message_keeps_its_tail():
    document = debug_logs.build_document(
        level="ERROR", message="x" * (constants.DEBUG_LOGS_MESSAGE_MAX_LENGTH + 500)
    )

    assert len(document["message"]) == constants.DEBUG_LOGS_MESSAGE_MAX_LENGTH
    assert document["message"].startswith("…")


@pytest.fixture
def both_handlers(monkeypatch):
    """Both sinks on the same logger, in the order the bot installs them.

    StoredLogsHandler is created in `LoggerHooks.start()` and DiscordLogsHandler
    by the bot's setup, so the stored one always runs first. That ordering matters:
    an embed's footer reads `record.asctime`, which only exists once something has
    formatted the record.
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app import logger as logger_module
    from app.core import analytics
    from app.core import trace as trace_service
    from tests.helpers.logs import run_now

    sends = []
    channel = FakeChannel("all", sends)
    bot = SimpleNamespace(
        loop=MagicMock(),
        config=SimpleNamespace(
            ADMIN_LOGS_CHANNEL_ID=1,
            ADMIN_LOGS_ERROR_CHANNEL_ID=2,
            ADMIN_LOGS_COMMAND_CALL_ID=3,
            ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID=4,
        ),
        get_guild=lambda _guild_id: None,
        get_channel=lambda _channel_id: channel,
    )

    trace_service.clear_sinks()
    monkeypatch.setattr(analytics, "_OBSERVERS", list(analytics._OBSERVERS))
    stored_handler = StoredLogsHandler()
    discord_handler = logger_module.DiscordLogsHandler(bot)
    discord_handler.schedule_send = run_now

    yield SimpleNamespace(sends=sends, discord=discord_handler, stored=stored_handler)

    logging.getLogger().removeHandler(stored_handler)
    discord_handler.close()
    trace_service.clear_sinks()


def test_the_discord_embed_survives_the_stored_handler_being_installed(
    both_handlers, loki
):
    """Adding a sink to the root logger must not degrade the existing one.

    The error card is the surface a person reads while on call; the stored document
    is the one queried afterwards. Both come off the same record, and nothing
    pinned that they stay independent.
    """
    logging.getLogger().error(
        "twitch subscription failed",
        extra={"guild_id": 4242, "log_type": logconstants.COMMAND_ERROR_TYPE},
    )

    card = shown(both_handlers.sends[0]["view"])

    assert card.startswith("### ❌ twitch subscription failed")
    assert "In `4242`" in card

    wait(debug_logs.flush())
    document = loki.documents[0]
    assert document["guild_id"] == "4242"
    assert document["message"] == "twitch subscription failed"


def test_both_sinks_read_the_same_identity_from_one_record(both_handlers, loki):
    """One source of truth for ids: the embed and the document cannot disagree.

    Before `record_identity`, each handler derived guild/user/channel on its own,
    so a new field on ErrorContext could reach one and not the other.
    """
    from app.exceptions import ErrorContext

    context = ErrorContext(
        flow="block_links", guild_id="77", user_id="8", channel_id="9"
    )
    logging.getLogger().error("failed in flow", extra={"context": context})

    card = shown(both_handlers.sends[0]["view"])
    wait(debug_logs.flush())
    document = loki.documents[0]

    assert "By <@8> in `77`" in card
    assert document["guild_id"] == "77"
    assert document["user_id"] == "8"
    assert document["channel_id"] == "9"


def test_an_error_still_routes_to_the_error_channel(both_handlers):
    logging.getLogger().error("boom", extra={"guild_id": 1})

    assert len(both_handlers.sends) == 1


def test_every_field_the_sink_builds_is_a_column_the_index_stores():
    """A field added to the document but not to the store is dropped in silence."""
    from scripts.keiko.logs import store as tools_store

    document = debug_logs.build_document(level="INFO", message="x")
    persisted = set(document) - {"v"}

    assert persisted <= set(tools_store.COLUMNS), (
        f"not indexable: {persisted - set(tools_store.COLUMNS)}"
    )


def test_an_error_whose_card_cannot_be_read_still_reaches_the_sink(monkeypatch):
    """An error's line carries what its card says it is, and when the card cannot be
    read the line is kept without it, never lost."""
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, "boom", None, None)
    assert record_fields(record)["error"] == "boom"

    def unreadable(*_args, **_kwargs):
        raise RuntimeError("the registry is not loaded")

    monkeypatch.setattr(app_logger, "error_facts", unreadable)

    fields = record_fields(record)

    assert fields["message"] == "boom"
    assert "error" not in fields


def reading(reads):
    """A streamed read that records it was asked and yields nothing."""

    async def iter_between(*args):
        reads.append(args)
        return
        yield

    return iter_between


@pytest.fixture
async def writer():
    """The suite never starts it implicitly, so assertions stay deterministic."""
    debug_logs.start_writer()
    yield
    await debug_logs.stop_writer()


async def wait_for(predicate, timeout=2.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True

        await asyncio.sleep(0.005)
    return predicate()


async def test_a_log_reaches_the_log_sink_without_waiting_for_any_tick(writer, loki):
    """The whole point of the writer: no poll interval stands between a line
    being logged and it being queryable.

    Broke as: writes rode the analytics cog's 5-second loop, so a crash inside
    that window lost exactly the records that explained it.
    """
    handler = install_handler()
    handler.emit(make_record("written straight away", level=logging.ERROR))

    assert await wait_for(lambda: len(loki.documents) == 1), "never reached Loki"
    assert loki.messages == ["written straight away"]


async def test_a_line_logged_on_another_thread_wakes_the_writer(writer, loki):
    """`logging` runs on the thread that called it; the writer lives on the loop."""
    handler = install_handler()
    await asyncio.to_thread(
        handler.emit, make_record("from a worker", level=logging.INFO)
    )

    assert await wait_for(lambda: len(loki.documents) == 1), "never reached Loki"


def loki_values(request):
    return [value for stream in request.streams for value in stream["values"]]


async def test_a_burst_is_written_in_batches_not_one_document_at_a_time(writer, loki):
    """A busy on_message must not cost one round trip per line."""
    for index in range(600):
        debug_logs.record(debug_logs.build_document(level="INFO", message=f"L{index}"))

    assert await wait_for(lambda: len(loki.documents) == 600), (
        f"only pushed {len(loki.documents)}"
    )
    pushes = [len(loki_values(request)) for request in loki.accepted]
    assert len(pushes) < 600, "every line went out on its own round trip"
    assert max(pushes) <= constants.DEBUG_LOGS_FLUSH_BATCH


async def test_stopping_the_writer_drains_what_is_still_queued(loki):
    """Shutdown must not drop the last lines before the process goes away."""
    debug_logs.start_writer()
    for index in range(5):
        debug_logs.record(debug_logs.build_document(level="INFO", message=f"L{index}"))

    await debug_logs.stop_writer()

    assert loki.messages == [f"L{index}" for index in range(5)]


@pytest.fixture
def short_backoff(monkeypatch):
    """Loki's backoff in hundredths of a second, so a test waits it out."""
    monkeypatch.setattr(Observability, "LOKI_BACKOFF_SECONDS", (0.05, 0.2))
    return Observability.LOKI_BACKOFF_SECONDS


async def test_a_failing_write_leaves_the_writer_alive(
    capsys, writer, loki, short_backoff
):
    """One bad batch must not silently end logging for the rest of the process."""
    loki.answers = [requests.ConnectionError("loki is down")]
    debug_logs.record(debug_logs.build_document(level="ERROR", message="first"))
    assert await wait_for(lambda: debug_logs.stats()["failed"] == 1)

    debug_logs.record(debug_logs.build_document(level="INFO", message="after recovery"))

    assert await wait_for(lambda: "after recovery" in loki.messages)
    assert loki.messages == ["first", "after recovery"], "the held line went first"
    assert debug_logs.writer_running()
    assert "loki is down" in capsys.readouterr().err


@pytest.mark.parametrize(
    "refusal", [429, 503, requests.ConnectionError("loki is unreachable")]
)
async def test_loki_refusing_for_a_while_keeps_the_lines_and_waits_before_trying_again(
    loki, short_backoff, refusal
):
    """A push Loki refuses for a while (429, a 5xx, the network) keeps its lines and
    waits the backoff, doubling, before trying them again; nothing is counted lost."""
    loki.answers = [refusal, refusal]
    debug_logs.record(debug_logs.build_document(level="INFO", message="kept"))

    await debug_logs.flush()
    await debug_logs.flush()

    assert len(loki.attempts) == 1, "the second flush waited the backoff"
    assert debug_logs.stats()["held"] == 1
    assert 0 < debug_logs.retry_in() <= short_backoff[0]

    await asyncio.sleep(short_backoff[0])
    await debug_logs.flush()

    assert len(loki.attempts) == 2
    assert short_backoff[0] < debug_logs.retry_in() <= short_backoff[1], "it doubled"

    await asyncio.sleep(short_backoff[0] * 2)
    await debug_logs.flush()

    assert loki.messages == ["kept"]
    assert debug_logs.stats()["held"] == 0
    assert debug_logs.stats()["dropped_last_hour"] == 0
    assert debug_logs.stats()["last_success_at"] is not None


async def test_loki_refusing_for_good_drops_the_lines_and_counts_them_by_status(
    loki, capsys
):
    """A push Loki refuses for good (a 400: a line too old or too long) is dropped,
    counted by status and as lost this hour, and the next lines still go."""
    loki.answers = [400]
    for message in ("refused", "also refused"):
        debug_logs.record(debug_logs.build_document(level="INFO", message=message))

    await debug_logs.flush()
    debug_logs.record(debug_logs.build_document(level="INFO", message="accepted"))
    await debug_logs.flush()

    stats = debug_logs.stats()
    assert loki.messages == ["accepted"]
    assert (stats["rejected"], stats["rejected_by_reason"]) == (2, {"400": 2})
    assert stats["dropped_last_hour"] == 2
    assert stats["held"] == 0
    assert "400" in capsys.readouterr().err


async def test_a_line_reaches_loki_in_its_stream_with_the_ids_to_filter_by(
    monkeypatch,
):
    """Labels are the few values a stream is chosen by: the app, the environment, the
    level and the source; the ids an investigation filters by travel as metadata,
    and the line is the whole document."""
    loki = FakeLoki.install(monkeypatch, environment="prod")
    handler = install_handler()

    with trace_scope("block_links", guild_id="99", user_id="7", source="slash") as run:
        handler.emit(make_record("inside the flow", level=logging.WARNING))
    await debug_logs.flush()

    (request,) = loki.accepted
    assert request.url == "https://logs-prod-000.grafana.example/loki/api/v1/push"
    assert request.headers["Content-Encoding"] == "gzip"
    assert request.auth == ("123456", "glc-not-a-token")
    assert loki.streams() == [
        {"app": "keiko", "env": "prod", "level": "WARNING", "source": "slash"}
    ]
    _nanoseconds, line, metadata = loki.values()[0]
    assert json.loads(line)["message"] == "inside the flow"
    assert metadata["trace_id"] == run.id
    assert metadata["session_id"] == run.session_id
    assert (metadata["guild_id"], metadata["user_id"]) == ("99", "7")


async def test_without_loki_nothing_is_pushed_and_the_queue_still_empties(monkeypatch):
    """Without the Loki parameters the lines stay on stdout and in the hourly files:
    nothing is pushed, and the queue never fills up waiting for a push."""
    loki = FakeLoki.install(monkeypatch)
    debug_logs.configure(SimpleNamespace(is_prod=lambda: False))
    debug_logs.record(debug_logs.build_document(level="INFO", message="local only"))

    await debug_logs.flush()

    assert loki.attempts == []
    assert debug_logs.stats()["queue_depth"] == 0


def test_a_line_logged_through_the_wrapper_names_its_caller(loki):
    """`logger.info` and its siblings are wrappers: the line names the module, the
    function and the line that called them, never the wrapper's own."""
    from app import logger as keiko_logger

    handler = install_handler()
    logging.getLogger().addHandler(handler)
    try:
        expected = sys._getframe().f_lineno + 1
        keiko_logger.info("from the caller")
        keiko_logger.warn("a warning from the caller")
        keiko_logger.error("an error from the caller")
    finally:
        logging.getLogger().removeHandler(handler)
    wait(debug_logs.flush())

    assert [
        (document["module"], document["function"], document["line"])
        for document in loki.documents
    ] == [
        (
            "test_debug_logs.py",
            "test_a_line_logged_through_the_wrapper_names_its_caller",
            line,
        )
        for line in (expected, expected + 1, expected + 2)
    ]


def created_at(moment):
    """A record made at `moment`, as `logging` stamps it."""
    record = make_record(f"logged at {moment:%H:%M}")
    record.created = moment.timestamp()
    return record


@pytest.fixture
def hourly(tmp_path):
    """The hourly files handler on a folder of its own, installed as the process does."""
    handler = HourlyLogFiles(tmp_path / "logs")
    logging.getLogger().addHandler(handler)
    yield handler
    logging.getLogger().removeHandler(handler)
    handler.close()


def lines_in(payload):
    return [json.loads(line) for line in gzip.decompress(payload).splitlines()]


R2_SETTINGS = r2.Settings(
    endpoint=R2_CONFIG["R2_ENDPOINT"],
    bucket=R2_CONFIG["R2_BUCKET"],
    access_key_id=R2_CONFIG["R2_ACCESS_KEY_ID"],
    secret_access_key=R2_CONFIG["R2_SECRET_ACCESS_KEY"],
)


HOUR = datetime(2026, 12, 10, 13, tzinfo=timezone.utc)


def test_each_hour_is_one_file_gzipped_and_uploaded_with_its_record_count(
    hourly, monkeypatch
):
    """Every line goes to the file of its UTC hour; once the hour ends, the file is
    gzipped and uploaded to R2 under its day, with its record count as metadata, and
    the hour under way stays open on disk."""
    bucket = FakeS3.install(monkeypatch)
    for minute in (10, 50):
        hourly.emit(created_at(HOUR + timedelta(minutes=minute)))
    hourly.emit(created_at(HOUR + timedelta(hours=1, minutes=5)))

    shipped = logs_archive.ship_hours(
        hourly.directory, R2_SETTINGS, HOUR + timedelta(hours=1), HOUR
    )

    key = "logs/2026/12/10/keiko_logs_2026-12-10T13.jsonl.gz"
    assert bucket.keys() == [key]
    assert bucket.metadata(key) == {"records": "2"}
    assert [line["message"] for line in lines_in(bucket.body(key))] == [
        "logged at 13:10",
        "logged at 13:50",
    ]
    assert (shipped.folded, shipped.uploaded, shipped.failure) == (1, 1, None)
    assert sorted(path.name for path in hourly.directory.glob("*.jsonl")) == [
        "keiko_logs_2026-12-10T14.jsonl"
    ], "the hour under way is still being written"


def test_an_hour_that_fails_to_upload_stays_and_goes_at_the_next_pass(
    hourly, monkeypatch, capsys
):
    """An upload R2 refuses keeps the file, says so on stderr without logging, counts
    once for Grafana, and the next pass uploads it."""
    bucket = FakeS3.install(monkeypatch)
    bucket.failure = ConnectionError("r2 is down")
    hourly.emit(created_at(HOUR))
    hourly.close_hours_before(HOUR + timedelta(hours=1))
    counted = failed_deliveries("r2_upload")

    failed = logs_archive.ship_hours(
        hourly.directory, R2_SETTINGS, HOUR + timedelta(hours=1), HOUR
    )
    bucket.failure = None
    shipped = logs_archive.ship_hours(
        hourly.directory, R2_SETTINGS, HOUR + timedelta(hours=2), HOUR
    )

    assert "r2 is down" in failed.failure and "r2 is down" in capsys.readouterr().err
    assert failed_deliveries("r2_upload") == counted + 1
    assert (shipped.uploaded, shipped.failure) == (1, None)
    assert bucket.keys() == ["logs/2026/12/10/keiko_logs_2026-12-10T13.jsonl.gz"]


def test_an_hour_written_again_after_a_restart_is_uploaded_whole(hourly, monkeypatch):
    """A restart inside an hour ships the partial hour at the stop and the rest at the
    end of the hour: R2 keeps one object per hour, with every line of both."""
    bucket = FakeS3.install(monkeypatch)
    hourly.emit(created_at(HOUR + timedelta(minutes=10)))
    hourly.close_hours_before(HOUR + timedelta(hours=1))
    logs_archive.ship_hours(
        hourly.directory, R2_SETTINGS, HOUR + timedelta(hours=1), HOUR
    )

    hourly.emit(created_at(HOUR + timedelta(minutes=40)))
    hourly.close_hours_before(HOUR + timedelta(hours=1))
    logs_archive.ship_hours(
        hourly.directory, R2_SETTINGS, HOUR + timedelta(hours=1), HOUR
    )

    key = "logs/2026/12/10/keiko_logs_2026-12-10T13.jsonl.gz"
    assert bucket.metadata(key) == {"records": "2"}
    assert [line["message"] for line in lines_in(bucket.body(key))] == [
        "logged at 13:10",
        "logged at 13:40",
    ]


def test_uploaded_files_go_after_48_hours_and_the_others_after_7_days(
    hourly, monkeypatch
):
    """A local file stays 48 hours once R2 holds it; one that never reached R2 (no R2,
    or R2 failing) stays 7 days, so the disk never fills."""
    bucket = FakeS3.install(monkeypatch)
    for hours_ago in (49, 47):
        hourly.emit(created_at(HOUR - timedelta(hours=hours_ago)))
    hourly.close_hours_before(HOUR)
    uploaded = logs_archive.ship_hours(hourly.directory, R2_SETTINGS, HOUR, HOUR)
    for days_ago in (8, 6):
        hourly.emit(created_at(HOUR - timedelta(days=days_ago)))
    hourly.close_hours_before(HOUR)

    shipped = logs_archive.ship_hours(hourly.directory, None, HOUR, HOUR)

    kept = sorted(path.name for path in hourly.directory.rglob("*.jsonl.gz"))
    assert kept == [
        "keiko_logs_2026-12-04T13.jsonl.gz",
        "keiko_logs_2026-12-08T14.jsonl.gz",
    ]
    assert (uploaded.deleted, shipped.deleted) == (1, 1)
    assert len(bucket.keys()) == 2, "R2 keeps what the disk let go"
    assert (
        Observability.LOG_FILES_KEPT_HOURS,
        Observability.LOG_FILES_UNSENT_DAYS,
    ) == (48, 7)


def test_loki_and_the_hourly_file_hold_exactly_the_line_the_sink_received(hourly, loki):
    """Loki and the hourly files are written from the same document the sink queue
    receives, so what the privacy scenario proves of that queue (no accepted value,
    no refused value, no typed text) holds for Loki and for every file in R2."""
    handler = install_handler()
    record = created_at(HOUR + timedelta(minutes=5))
    handler.emit(record)
    hourly.emit(record)
    queued = debug_logs.drain()
    for document in queued:
        debug_logs.record(document)

    wait(debug_logs.flush())

    (written,) = (
        (hourly.directory / HourlyLogFiles.file_name(HOUR)).read_text().splitlines()
    )
    assert (
        json.loads(written)
        == loki.documents[0]
        == json.loads(debug_logs.line_of(queued[0]))
    )
    assert record_fields(record)["ts"] == HOUR + timedelta(minutes=5)


TEN_MB = 10 * 1024 * 1024


IDENTITY = x25519.Identity.generate()


PUBLIC_KEY = str(IDENTITY.to_public())


KEY_PARAMETER = "/keiko/backup/age_public_key"


def test_a_sealed_payload_opens_with_the_private_key_and_no_other():
    """Files only the holder of Keiko's age private key can open.

    The monthly events archive and the daily backup leave the database for a Discord
    channel. Lucas decided neither may be readable there: both are encrypted to one
    age public key (SSM `/keiko/backup/age_public_key`, `BACKUP_AGE_PUBLIC_KEY`
    locally), and only the matching private key, which the bot never holds, opens
    them (`age -d -i key.txt`).

    Guaranteed: a sealed payload round-trips with the private key and with no other;
    a missing, blank or malformed public key reads as no key, so a caller posts
    nothing; the largest payload `plaintext_limit` allows still fits the upload limit
    once sealed, whatever stanza the age header draws; production reads the key from
    SSM and boots without it, and a local run reads it from the environment.
    """
    sealed = logs_archive.seal(
        b"guild documents", logs_archive.age_recipient(PUBLIC_KEY)
    )

    assert b"guild documents" not in sealed
    assert pyrage.decrypt(sealed, [IDENTITY]) == b"guild documents"
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(sealed, [x25519.Identity.generate()])


@pytest.mark.parametrize("public_key", ["", "   ", "not-an-age-key", None])
def test_a_missing_or_malformed_public_key_reads_as_no_key(public_key):
    assert logs_archive.age_recipient(public_key) is None


def test_a_public_key_with_spaces_around_it_is_read():
    assert str(logs_archive.age_recipient(f"  {PUBLIC_KEY}\n")) == PUBLIC_KEY


@pytest.mark.parametrize("limit", [5000, 8 * 1024, 64 * 1024, 64 * 1024 + 1, TEN_MB])
def test_the_largest_payload_still_fits_the_limit_once_sealed(limit):
    """The age header carries a random stanza, so the same size is sealed many times."""
    payload = os.urandom(logs_archive.plaintext_limit(limit))
    recipient = IDENTITY.to_public()
    tries = 3 if limit == TEN_MB else 50

    sealed = max(len(logs_archive.seal(payload, recipient)) for _ in range(tries))

    assert sealed <= limit


def test_production_reads_the_public_key_from_ssm(monkeypatch):
    config, ssm = production_config(monkeypatch)

    assert config.BACKUP_AGE_PUBLIC_KEY == f"value of {KEY_PARAMETER}"
    assert KEY_PARAMETER in ssm.asked


def test_a_public_key_never_created_leaves_nothing_to_seal_with(monkeypatch):
    config, _ = production_config(monkeypatch, missing={KEY_PARAMETER})

    assert config.BACKUP_AGE_PUBLIC_KEY == ""
    assert logs_archive.age_recipient(config.BACKUP_AGE_PUBLIC_KEY) is None


def test_a_local_run_reads_the_public_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("BACKUP_AGE_PUBLIC_KEY", PUBLIC_KEY)
    config = AppConfig.__new__(AppConfig)

    config.get_local_configs()

    assert config.BACKUP_AGE_PUBLIC_KEY == PUBLIC_KEY


JOINED = datetime(2025, 3, 1, 12, 30)


SECRET = "sk-not-for-discord"


RECIPIENT = IDENTITY.to_public()


def sent_as_files(content, file, view, files):
    """A message as the pairs of what it says and each file it carries: a files card
    says its texts with its first file."""
    if view is None:
        return [(content, file)] if file is not None else [(content, None)]

    said = "\n".join(card_texts(view))
    return [(said if index == 0 else None, sent) for index, sent in enumerate(files)]


class Channel:
    def __init__(self, limit=TEN_MB):
        self.guild = SimpleNamespace(filesize_limit=limit)
        self.sends = []

    async def send(self, content=None, file=None, view=None, files=()):
        self.sends.extend(sent_as_files(content, file, view, files))

    def history(self, limit=100, before=None, **kwargs):
        """A channel with nothing older on it: the retention suite covers what is."""

        async def nothing():
            return
            yield

        return nothing()


async def run_backup(channel, public_key=PUBLIC_KEY):
    """Drives the cog's task body without starting its loop."""
    bot = SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7, BACKUP_AGE_PUBLIC_KEY=public_key
        ),
        get_channel=lambda _id: channel,
        user=SimpleNamespace(id=4242),
    )
    return await run_night(bot)


async def run_night(bot):
    """The night's backup, then the pass that archives the months and posts the
    night's files card, as the cog runs them."""
    night = SimpleNamespace(bot=bot, backup=None)
    await Analytics.post_daily_backup.coro(night)
    return await Analytics.archive_months.coro(night)


@pytest.fixture
def stored_databases(deps):
    """A small Keiko database: settings, the audit trail, birthdays and configs."""
    client = deps.mongo_client
    client.guild.settings.delete_many({})
    client.guild.settings.insert_one(
        {"_id": "1", "state": {"present": True}, "created_at": JOINED}
    )
    client.guild.settings.insert_one({"_id": "2", "state": {"present": False}})
    seed_cog(client, "block_links", {"guild_id": "1", "enabled": True})
    client.events.block_links.insert_one(
        {"_id": ObjectId(), "guild_id": "1", "event": "enabled"}
    )
    client.reminders.birthdays.insert_one(
        {"_id": ObjectId(), "guild_id": "1", "user_id": "555", "date": "05-12"}
    )
    client.guild.members.insert_one(
        {
            "_id": "1:555",
            "guild_id": "1",
            "user_id": "555",
            "options": {"reminders_birthday": {"date": "05-12"}},
        }
    )
    client.keiko.schedules.insert_one(
        {"_id": "birthday:1:05-12", "kind": "birthday", "reminder_id": "4001"}
    )
    client.keiko.integrations.insert_one(
        {"_id": "notion", "options": {"token": SECRET}}
    )
    client.configs.data.insert_one({"_id": ObjectId(), "status": "online"})
    client.keiko.settings.insert_one(
        {"_id": "keiko", "options": {"presence": {"status": "online"}}}
    )
    client.keiko.integrations.insert_one(
        {"_id": "openai", "options": {"openai_api_key": SECRET}}
    )
    client.configs.integrations.insert_one(
        {"_id": ObjectId(), "name": "openai", "configs": {"openai_api_key": SECRET}}
    )
    client.guild.logs.insert_one({"_id": ObjectId(), "message": "a debug line"})
    return SimpleNamespace(server_id="1")


def as_posted(payload):
    """`payload` as a channel receives a file, to read it the way a posted one is read."""
    return SimpleNamespace(fp=io.BytesIO(payload))


def files_in(sent):
    """The zip a posted file holds, opened with the private key."""
    plain = pyrage.decrypt(sent.fp.getvalue(), [IDENTITY])
    with zipfile.ZipFile(io.BytesIO(plain)) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def noise(size):
    """Text that does not compress, so a test controls how large a zip gets."""
    return base64.b64encode(os.urandom(size)).decode("ascii")


async def test_one_file_holds_every_collection(stored_databases):
    """The daily backup: Keiko's own collections, posted where the daily logs go.

    There was no backup at all: the database runs on a tier without one and the VPS
    has no cron for it, so a wrong click, a bad write or a manual mistake could not
    be undone. Once a day the `Backup` cog zips Keiko's collections as canonical
    Extended JSON Lines and posts the file on the logs files channel, beside the
    daily log export.

    Broke as (first version): the dump copied every database the Mongo user could
    list, so a secret in any other database reached Discord, and so did
    `audit.errors`, which keeps raw exception text that can quote a URL with an API
    key in it. Then (second version) a dump over the upload limit fell back one
    database at a time, so a large analytics collection kept every setting of the
    `guild` database out of the backup, with a warning nobody had to act on.

    Guaranteed: one file with every collection of Keiko's own databases (and of
    `configs`, only the collections named), whose documents come back with their
    `_id` and their types; nothing from any other database, and no third-party
    credentials, error audit or debug logs (already archived daily in the same
    channel); a dump over the channel's upload limit is packed one collection at a
    time into files under it, settings first and expiring analytics last, and a
    collection too large on its own is named in the pass's one summary message and
    in a warning; a failing pass is logged as an error and never stops the loop; a
    missing channel builds nothing and says so; and the logs tool, which ingests
    every `.log` and `.jsonl.gz` of that channel, never takes the backup for a log
    file.

    Then (third version, decided by Lucas): the database must not be readable in
    Discord. Every zip is encrypted to an age public key (SSM
    `/keiko/backup/age_public_key`, `BACKUP_AGE_PUBLIC_KEY` locally) before it is
    posted, so only the matching private key opens it (`age -d -i key.txt`); the bot
    never holds that key. Guaranteed as well: what is posted is never a readable
    zip, it round-trips with the private key and with no other, every encrypted file
    fits the channel's upload limit, and without a valid public key nothing is read
    or posted and a warning says why. Renewal rows, which expire only when nothing
    renews them, are packed with the settings, never with the collections that age
    out on their own.
    """
    channel = Channel()

    await run_backup(channel)

    assert len(channel.sends) == 1, "one message, one file"
    content, sent = channel.sends[0]
    assert sent.filename == f"keiko_backup_{today()}.zip.age"
    files = files_in(sent)
    assert sorted(files) == [
        "configs/data.jsonl",
        "events/block_links.jsonl",
        "guild/cogs.jsonl",
        "guild/members.jsonl",
        "guild/settings.jsonl",
        "keiko/schedules.jsonl",
        "keiko/settings.jsonl",
        "manifest.json",
        "reminders/birthdays.jsonl",
    ]
    assert json.loads(files["manifest.json"])["collections"] == {
        "configs.data": 1,
        "events.block_links": 1,
        "guild.cogs": 1,
        "guild.members": 1,
        "guild.settings": 2,
        "keiko.schedules": 1,
        "keiko.settings": 1,
        "reminders.birthdays": 1,
    }
    assert "-# 8 collections and 9 documents" in content.splitlines()


async def test_documents_come_back_with_their_ids_and_types(stored_databases):
    channel = Channel()

    await run_backup(channel)

    lines = files_in(channel.sends[0][1])["guild/settings.jsonl"].splitlines()
    restored = [json_util.loads(line) for line in lines]
    first = next(
        document
        for document in restored
        if document["_id"] == stored_databases.server_id
    )
    assert first["created_at"] == JOINED
    assert first["state"]["present"] is True


async def test_credentials_and_debug_logs_stay_out(stored_databases):
    channel = Channel()

    await run_backup(channel)

    files = files_in(channel.sends[0][1])
    assert "configs/integrations.jsonl" not in files
    assert "keiko/integrations.jsonl" not in files
    assert "guild/logs.jsonl" not in files
    assert not any(SECRET in text for text in files.values())


async def test_the_accounts_keiko_follows_and_the_lives_it_posted_are_backed_up(
    stored_databases, deps
):
    """The new homes of the Twitch lives, the hub state and the posted lives are copied.

    Guaranteed: `keiko.subscriptions` and `guild.messages` reach the daily backup, the
    first with the rest of `keiko`, the second with the rest of `guild`.
    """
    deps.mongo_client.keiko.subscriptions.insert_one(
        {"_id": "twitch:gaules", "platform": "twitch", "account": "gaules", "state": {}}
    )
    deps.mongo_client.guild.messages.insert_one(
        {"_id": "1:2:notifications_twitch:gaules", "message_id": "3"}
    )
    channel = Channel()

    await run_backup(channel)

    files = files_in(channel.sends[0][1])
    assert "keiko/subscriptions.jsonl" in files
    assert "guild/messages.jsonl" in files


async def test_the_numbers_and_the_migrations_ledger_are_backed_up(
    stored_databases, deps
):
    """The numbers kept past the events' 90 days and the ledger of applied files are copied.

    Guaranteed: `analytics.counts`, `analytics.lifetime`, `analytics.keiko` and
    `migrations.changelog` reach the daily backup, since a restore without them loses
    every number older than the events and runs the data files again.
    """
    deps.mongo_client.analytics.counts.insert_one({"_id": "1|2026-11", "days": {}})
    deps.mongo_client.analytics.lifetime.insert_one({"_id": "1", "totals": {}})
    deps.mongo_client.analytics.keiko.insert_one({"_id": "blocked:total", "count": 1})
    deps.mongo_client.migrations.changelog.insert_one({"_id": "schema/0001"})
    channel = Channel()

    await run_backup(channel)

    files = files_in(channel.sends[0][1])
    assert {
        "analytics/counts.jsonl",
        "analytics/lifetime.jsonl",
        "analytics/keiko.jsonl",
        "migrations/changelog.jsonl",
    } <= set(files)


async def test_a_secret_outside_keikos_databases_or_in_error_audit_never_leaves(
    stored_databases, deps
):
    deps.mongo_client.scratch.tokens.insert_one({"_id": ObjectId(), "token": SECRET})
    deps.mongo_client.audit.errors.insert_one(
        {
            "_id": ObjectId(),
            "error_message": f"HTTPError for url: https://youtube.example/v3?key={SECRET}",
        }
    )
    deps.mongo_client.audit.reminders.insert_one({"_id": ObjectId(), "value": "x"})
    channel = Channel()

    await run_backup(channel)

    files = files_in(channel.sends[0][1])
    assert "audit/reminders.jsonl" in files, "Keiko's own audit is still copied"
    assert "audit/errors.jsonl" not in files
    assert not [name for name in files if name.startswith("scratch/")]
    assert not any(SECRET in text for text in files.values())


async def test_a_collection_added_to_configs_later_is_not_shipped(
    stored_databases, deps
):
    deps.mongo_client.configs.admin.insert_one(
        {"_id": ObjectId(), "admin_guild_id": "1"}
    )
    deps.mongo_client.configs.webhooks.insert_one({"_id": ObjectId(), "secret": SECRET})
    channel = Channel()

    await run_backup(channel)

    files = files_in(channel.sends[0][1])
    assert {"configs/admin.jsonl", "configs/data.jsonl"} <= set(files)
    assert "configs/webhooks.jsonl" not in files, "a new configs collection was shipped"
    assert not any(SECRET in text for text in files.values())


def test_expiring_collections_are_packed_after_the_settings(stored_databases, deps):
    """A collection whose documents expire a fixed time after they are written goes
    last; renewal rows, which expire only when nothing renews them, stay with the
    settings, since a renewal without its row stops."""
    deps.mongo_client.guild.analytics_events.insert_one(
        {"_id": ObjectId(), "event": "x"}
    )
    deps.mongo_client.guild.blocked_links.insert_one(
        {"_id": ObjectId(), "guild_id": "1"}
    )
    deps.mongo_client.audit.reminders.insert_one({"_id": ObjectId(), "value": "x"})

    order = [
        f"{database}.{name}" for database, name in logs_archive.backed_up_collections()
    ]

    assert set(order[-2:]) == {"guild.analytics_events", "guild.blocked_links"}
    assert order.index("audit.reminders") < order.index("guild.settings"), (
        "renewal rows were packed with the collections that age out"
    )


async def test_the_backup_carries_the_run_log(stored_databases):
    """The runs are kept for good in Mongo alone, so the nightly backup copies them
    with the rest of the events."""
    analytics.record(
        "command.finished", guild_id="1", props={"kind": "slash", "outcome": "ran"}
    )
    await analytics.flush()

    assert ("events", "commands") in logs_archive.backed_up_collections()


async def test_a_backup_over_the_limit_is_packed_into_files_under_it(
    stored_databases, deps
):
    """About 3 KB of settings and 3 KB of audit: together over 5 KB, apart under."""
    seed_cog(
        deps.mongo_client,
        "block_links",
        {"_id": ObjectId(), "guild_id": "3", "answer": noise(2400)},
    )
    deps.mongo_client.events.block_links.insert_one(
        {"_id": ObjectId(), "guild_id": "3", "event": noise(2400)}
    )
    channel = Channel(limit=5000)

    await run_backup(channel)

    parts = [part for _content, part in channel.sends]
    assert len(parts) >= 2
    assert all(len(part.fp.getvalue()) <= 5000 for part in parts)
    assert [part.filename for part in parts] == [
        f"keiko_backup_{today()}_{index}-of-{len(parts)}.zip.age"
        for index in range(1, len(parts) + 1)
    ]
    assert channel.sends[0][0], "the first message says what the pass sent"
    assert [content for content, _part in channel.sends[1:]] == [None] * (
        len(parts) - 1
    )
    members = set()
    for part in parts:
        members |= {name for name in files_in(part) if name != "manifest.json"}
    assert members == {
        "configs/data.jsonl",
        "events/block_links.jsonl",
        "guild/cogs.jsonl",
        "guild/members.jsonl",
        "guild/settings.jsonl",
        "keiko/schedules.jsonl",
        "keiko/settings.jsonl",
        "reminders/birthdays.jsonl",
    }


async def test_the_settings_go_out_when_only_they_fit_under_the_limit(
    stored_databases, deps, caplog
):
    for index in range(40):
        deps.mongo_client.guild.analytics_events.insert_one(
            {"_id": ObjectId(), "guild_id": str(index), "event": noise(1500)}
        )
    channel = Channel(limit=8 * 1024)

    with caplog.at_level(logging.WARNING):
        await run_backup(channel)

    sent = set()
    for _content, part in channel.sends:
        if part is not None:
            sent |= set(files_in(part))
    assert {
        "configs/data.jsonl",
        "events/block_links.jsonl",
        "guild/cogs.jsonl",
        "guild/settings.jsonl",
        "keiko/settings.jsonl",
        "reminders/birthdays.jsonl",
    } <= sent, "the settings were left out with the analytics"
    assert "guild/analytics_events.jsonl" not in sent
    assert "guild.analytics_events" in channel.sends[0][0], "the files card names it"
    assert "guild.analytics_events" in caplog.text


async def test_the_summary_counts_what_went_and_names_what_was_left_out():
    """The backup's item on the files card reads two different values.

    Broke as: both lines read one fact, `$collections`, declared a number: the
    first line got how many collections went, the line of what was left out got
    their names, so a value of the wrong kind was one rename away from either
    line. Shared behaviour: `logs_archive.backup_kept` and the files card of
    `logs_archive.post_files_card`. Consumer that exposed it: the facts audit of
    the copy. Guaranteed: the backup's item counts the collections and documents
    that went, says how many files carry it, and names each collection left out as
    a problem, with the way to copy it still.
    """
    now = datetime(2026, 11, 16, 1, 0, tzinfo=timezone.utc)
    files = [
        logs_archive.BackupFile("a.zip", b"", {"guild.cogs": 3, "guild.settings": 2}),
        logs_archive.BackupFile("b.zip", b"", {"guild.members": 7}),
    ]
    backup = logs_archive.backup_kept(
        now, files, "channel", ["events.messages", "guild.logs"]
    )
    channel = Channel()
    bot = SimpleNamespace(
        config=SimpleNamespace(ADMIN_LOGS_FILES_CHANNEL_ID=7),
        get_channel=lambda _id: channel,
    )

    assert await logs_archive.post_files_card(bot, now, backup, [])

    said = channel.sends[0][0].splitlines()
    assert "-# 3 collections and 12 documents" in said
    assert "-# In 2 files, one per message" in said
    assert (
        "> ⚠️ Left out of the backup, too large for this channel: `events.messages` "
        "and `guild.logs`. A manual `mongodump` still copies them" in said
    )


async def test_a_failing_pass_is_an_error_and_never_takes_down_the_loop(
    monkeypatch, caplog
):
    def explode(*_args):
        raise ConnectionError("mongo is down")

    monkeypatch.setattr(logs_archive, "build_backup", explode)

    with caplog.at_level(logging.WARNING):
        assert await run_backup(Channel()) is None

    failures = [
        record
        for record in caplog.records
        if "Daily backup failed" in record.getMessage()
    ]
    assert failures and failures[0].levelno == logging.ERROR
    assert "mongo is down" in caplog.text


async def test_a_missing_channel_builds_and_sends_nothing_and_says_so(
    monkeypatch, caplog
):
    built = []
    monkeypatch.setattr(logs_archive, "build_backup", lambda *args: built.append(args))

    with caplog.at_level(logging.WARNING):
        await run_backup(None)

    assert built == [], "the database was read for a channel that does not exist"
    assert "Daily backup not posted" in caplog.text, "nobody was told"


def test_the_logs_tool_never_takes_the_backup_for_a_log_file(
    stored_databases, monkeypatch
):
    from scripts.keiko.logs import fetch

    now = datetime(2026, 1, 1)
    whole, _skipped = logs_archive.build_backup(now, TEN_MB, RECIPIENT)
    split, _skipped = logs_archive.build_backup(
        now, len(whole[0].payload) - 1, RECIPIENT
    )
    log_name = "keiko_logs_2026-01-01.jsonl.gz"
    attachments = [
        {"filename": part.filename, "url": f"https://cdn.example.com/{index}"}
        for index, part in enumerate([*whole, *split])
    ]
    attachments.append({"filename": log_name, "url": "https://cdn.example.com/log"})
    message = {"id": "1", "attachments": attachments}
    monkeypatch.setattr(fetch, "iter_messages", lambda channel=None: iter([message]))

    picked = [attachment["filename"] for attachment in fetch.iter_log_attachments("1")]

    assert picked == [log_name]


async def test_what_is_posted_opens_with_the_private_key_and_no_other(stored_databases):
    channel = Channel()

    await run_backup(channel)

    posted = channel.sends[0][1].fp.getvalue()
    assert not zipfile.is_zipfile(io.BytesIO(posted)), "a readable zip reached Discord"
    assert SECRET not in posted.decode("latin-1")
    assert "guild/settings.jsonl" in files_in(channel.sends[0][1])
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(posted, [x25519.Identity.generate()])


@pytest.mark.parametrize("public_key", ["", "   ", "not-an-age-key", None])
async def test_without_a_valid_public_key_nothing_is_read_or_posted(
    stored_databases, monkeypatch, caplog, public_key
):
    built = []
    monkeypatch.setattr(logs_archive, "build_backup", lambda *args: built.append(args))
    channel = Channel()

    with caplog.at_level(logging.WARNING):
        await run_backup(channel, public_key=public_key)

    assert channel.sends == [], "the backup went out without being encrypted"
    assert built == [], "the database was read for a backup that could not be encrypted"
    assert "Daily backup not posted" in caplog.text
    assert "never posted unencrypted" in caplog.text


def bot_with_r2(channel, public_key=PUBLIC_KEY):
    """A bot whose configuration names an R2 bucket, the files channel and the key."""
    return SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7, BACKUP_AGE_PUBLIC_KEY=public_key, **R2_CONFIG
        ),
        get_channel=lambda _id: channel,
        user=SimpleNamespace(id=4242),
        guilds=[],
    )


class CardChannel:
    """The logs files channel as a card reaches it: every message with its view and
    its files."""

    def __init__(self, limit=TEN_MB):
        self.guild = SimpleNamespace(filesize_limit=limit)
        self.posted = []

    async def send(self, **message):
        self.posted.append(message)


NIGHT = datetime(2026, 12, 10, 1, 30, tzinfo=timezone.utc)


async def test_with_r2_the_files_card_links_each_file_and_counts_the_logs(
    monkeypatch,
):
    """With R2 the night's one card links the backup and each archived month for
    download, counts the day before's logs from the records each hourly object
    carries, and the message carries no file."""
    bucket = FakeS3.install(monkeypatch)
    for hour, records in ((3, "1200"), (4, "4")):
        key = r2.log_key(datetime(2026, 12, 9, hour, tzinfo=timezone.utc))
        bucket.objects[key] = SimpleNamespace(
            bucket="keiko-test", body=b"", metadata={"records": records}
        )
    backup = logs_archive.Kept(
        "backup",
        "r2",
        "kept",
        key=r2.backup_key(NIGHT),
        collections=44,
        documents=2847,
    )
    november = datetime(2026, 11, 1, tzinfo=timezone.utc)
    month = logs_archive.Kept(
        "events", "r2", "kept", key=r2.events_key(november), events=380
    )
    channel = CardChannel()

    await logs_archive.post_files_card(
        bot_with_r2(channel), NIGHT, backup, [(november, month)]
    )

    [posted] = channel.posted
    assert card_texts(posted["view"])[1:5] == [
        "Stored in R2 `keiko-test`",
        "-# Download links last 7 days",
        "💾 **Backup of December 10**\n-# 44 collections and 2,847 documents\n"
        "-# Sealed with age and kept 30 days",
        "🗂️ **Logs of December 9**\n-# 1,204 records in 2 hourly files\n"
        "-# Kept 90 days and searchable for 14",
    ]
    assert [
        item.label
        for item in walk_items(posted["view"])
        if isinstance(item, discord.ui.Button) and item.url
    ] == ["Download", "Download"]
    assert "files" not in posted


async def test_without_r2_the_files_card_carries_each_file_under_the_limit():
    """Without R2 the night's one card shows each file inside it, the message carries
    those same files, and a part that would take the message over the channel's
    upload limit follows in a message of its own."""
    channel = CardChannel(limit=150)
    files = [
        logs_archive.BackupFile(
            f"keiko_backup_2026-12-10_{part}-of-2.zip.age", b"x" * 60, {"guild.cogs": 1}
        )
        for part in (1, 2)
    ]
    backup = logs_archive.backup_kept(NIGHT, files, "channel")
    november = datetime(2026, 11, 1, tzinfo=timezone.utc)
    month = logs_archive.month_kept(
        november,
        [logs_archive.ArchiveFile("keiko_events_2026-11.jsonl.gz.age", b"y" * 60, 9)],
        "channel",
    )
    bot = SimpleNamespace(
        config=SimpleNamespace(ADMIN_LOGS_FILES_CHANNEL_ID=7),
        get_channel=lambda _id: channel,
    )

    await logs_archive.post_files_card(bot, NIGHT, backup, [(november, month)])

    card, *after = channel.posted
    shown = [
        item.media.url
        for item in walk_items(card["view"])
        if isinstance(item, discord.ui.File)
    ]
    carried = [sent.filename for sent in card["files"]]
    assert carried == [
        "keiko_backup_2026-12-10_1-of-2.zip.age",
        "keiko_events_2026-11.jsonl.gz.age",
    ]
    assert shown == [f"attachment://{name}" for name in carried]
    assert [message["file"].filename for message in after] == [
        "keiko_backup_2026-12-10_2-of-2.zip.age"
    ]


async def test_with_r2_the_backup_is_one_sealed_object_with_every_collection(
    stored_databases, deps, monkeypatch
):
    """With R2 the daily backup is one object under its day, sealed like the files
    the channel gets: no parts and no collection left out, however large, its counts
    as metadata, and nothing posted to the channel."""
    for index in range(40):
        deps.mongo_client.guild.analytics_events.insert_one(
            {"_id": ObjectId(), "guild_id": str(index), "event": noise(1500)}
        )
    bucket = FakeS3.install(monkeypatch)
    channel = Channel(limit=8 * 1024)

    await Analytics.post_daily_backup.coro(SimpleNamespace(bot=bot_with_r2(channel)))

    now = datetime.now(timezone.utc)
    key = f"backups/{now:%Y/%m}/keiko_backup_{today()}.zip.age"
    assert bucket.keys() == [key]
    assert channel.sends == [], "the channel got a file R2 already keeps"
    files = files_in(as_posted(bucket.body(key)))
    assert {"guild/analytics_events.jsonl", "guild/settings.jsonl"} <= set(files)
    counts = json.loads(files["manifest.json"])["collections"]
    assert bucket.metadata(key) == {
        "collections": str(len(counts)),
        "documents": str(sum(counts.values())),
    }
    assert SECRET not in bucket.body(key).decode("latin-1")
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(bucket.body(key), [x25519.Identity.generate()])


def backups_kept(events):
    return [
        {name: value for name, value in event["props"].items() if value is not None}
        for event in events
        if event["type"] == "job.files_kept" and event["props"]["kind"] == "backup"
    ]


def refused():
    return discord.Forbidden(
        type("Response", (), {"status": 403, "reason": "Forbidden"})(),
        {"code": 50013, "message": "Missing Permissions"},
    )


class FilesChannel:
    """The logs files channel: what is on it, what the backup sends to it, and what
    each pass read of its history."""

    def __init__(self, *posted, history_fails=False, history_fails_after=None):
        self.guild = SimpleNamespace(filesize_limit=TEN_MB)
        self.posted = list(posted)
        self.history_fails = history_fails
        self.history_fails_after = history_fails_after
        self.sends = []
        self.walks = []

    async def send(self, content=None, file=None, view=None, files=()):
        self.sends.extend(sent_as_files(content, file, view, files))

    def history(self, limit=100, before=None, after=None, oldest_first=None):
        """What Discord answers: what is still there between `after` and `before`,
        oldest first when asked or when `after` is given, newest first otherwise."""
        if self.history_fails:
            raise refused()
        oldest = oldest_first if oldest_first is not None else after is not None
        walked = []
        self.walks.append(walked)

        async def walk():
            ordered = sorted(
                self.posted, key=lambda posted: posted.created_at, reverse=not oldest
            )
            for message in ordered:
                inside = (before is None or message.created_at < before) and (
                    after is None or message.created_at > after
                )
                if inside and not message.deleted:
                    if len(walked) == self.history_fails_after:
                        raise refused()
                    walked.append(message)
                    yield message

        return walk()


def bot_with(channel=None, guilds=(), public_key=PUBLIC_KEY):
    return SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7, BACKUP_AGE_PUBLIC_KEY=public_key
        ),
        get_channel=lambda _id: channel,
        guilds=list(guilds),
    )


@pytest.mark.parametrize("where", ["r2", "channel", "channel refused"])
async def test_the_night_records_where_its_backup_went_for_the_daily_report(
    stored_databases, monkeypatch, analytics_events, where
):
    """Each night records where its backup went and how it ended, which is all the
    daily report reads: kept in R2 at once; without R2, built when it is made and
    kept in the channel only once the files card carrying it was posted, failed with
    the error that refused the card."""
    FakeS3.install(monkeypatch)
    channel = FilesChannel()
    bot = bot_with_r2(channel) if where == "r2" else bot_with(channel)
    bot.user = SimpleNamespace(id=BOT_ID)
    if where == "channel refused":

        async def refuse(**_message):
            raise refused()

        channel.send = refuse

    await run_night(bot)

    *built, night = backups_kept(analytics_events)
    assert [one["outcome"] for one in built] == ([] if where == "r2" else ["built"])
    assert night == {
        "kind": "backup",
        "place": "r2" if where == "r2" else "channel",
        "outcome": "failed" if where == "channel refused" else "kept",
        "files": 1,
        "collections": 8,
        "documents": 9,
        "events": 0,
        **({"reason": type(refused()).__name__} if where == "channel refused" else {}),
    }


@pytest.mark.regression
async def test_a_restart_between_the_backup_and_its_card_still_posts_the_backup(
    stored_databases, analytics_events, monkeypatch
):
    """Broke as: without R2 the backup built at 01:00 waited in memory for the files
    card of 01:30, so a restart between the two jobs lost the night's backup, with
    nothing recorded and nothing to catch it up.
    Shared behaviour: the night jobs of `Analytics` (`app/core/jobs.py`).
    Exposed by: the architecture review of the merged logs and admin branch.
    Guaranteed: the build is recorded as built, the process that boots after it
    builds the lost night again and its files card carries it, and a night already
    kept is never built twice."""
    monkeypatch.setattr(constants, "BACKUP_HOUR", 0)
    monkeypatch.setattr(constants, "BACKUP_MINUTE", 0)
    monkeypatch.setattr(constants, "ANALYTICS_ARCHIVE_HOUR", 23)
    monkeypatch.setattr(constants, "ANALYTICS_ARCHIVE_MINUTE", 59)
    channel = FilesChannel()
    bot = bot_with(channel)
    bot.user = SimpleNamespace(id=BOT_ID)
    boot = datetime.now(timezone.utc).replace(hour=0, minute=0, second=30)

    await Analytics(bot).post_daily_backup()
    await analytics.flush()
    restarted = Analytics(bot)
    await restarted.catch_up_night(boot)
    await restarted.archive_months()
    await analytics.flush()
    await Analytics(bot).catch_up_night(boot)

    outcomes = [night["outcome"] for night in backups_kept(analytics_events)]
    carried = [sent.filename for _said, sent in channel.sends if sent is not None]
    assert outcomes == ["built", "built", "kept"]
    assert carried[0] == f"keiko_backup_{today()}.zip.age"


BOT_ID = 4242


SOMEONE_ELSE = 777


PASS_AT = datetime(2026, 10, 6, 1, tzinfo=timezone.utc)


def gone():
    return discord.NotFound(
        type("Response", (), {"status": 404, "reason": "Not Found"})(),
        {"code": 10008, "message": "Unknown Message"},
    )


class Posted:
    """A message already on the channel: who posted it, its files, how old it is (from
    `now`, the real clock by default), and how its deletes go."""

    def __init__(
        self,
        *filenames,
        days_ago,
        author_id=BOT_ID,
        failures=0,
        gone_already=False,
        now=None,
    ):
        self.author = SimpleNamespace(id=author_id)
        self.attachments = [SimpleNamespace(filename=name) for name in filenames]
        self.created_at = (now or datetime.now(timezone.utc)) - timedelta(days=days_ago)
        self.failures = failures
        self.gone_already = gone_already
        self.attempts = 0
        self.deleted = False

    @property
    def name(self):
        return " + ".join(attachment.filename for attachment in self.attachments)

    async def delete(self):
        self.attempts += 1
        if self.gone_already:
            self.deleted = True
            raise gone()
        if self.failures:
            self.failures -= 1
            raise refused()
        self.deleted = True


def still_there(posted):
    return [message.name for message in posted if not message.deleted]


def warnings_with(caplog, text):
    return [record for record in caplog.records if text in record.getMessage()]


async def test_with_r2_a_failing_upload_is_an_error_and_keeps_the_old_backups(
    stored_databases, monkeypatch, caplog
):
    """An upload R2 refuses is an error that never stops the loop, and the channel's
    old backups stay, since no new copy was kept."""
    bucket = FakeS3.install(monkeypatch)
    bucket.failure = ConnectionError("r2 is down")
    old = Posted("keiko_backup_2026-09-01.zip.age", days_ago=31)
    channel = FilesChannel(old)

    with caplog.at_level(logging.WARNING):
        await Analytics.post_daily_backup.coro(
            SimpleNamespace(bot=bot_with_r2(channel))
        )

    failures = warnings_with(caplog, "Daily backup failed")
    assert failures and failures[0].levelno == logging.ERROR
    assert "r2 is down" in caplog.text
    assert still_there([old]) == [old.name]
    assert bucket.keys() == []


class MonthChannel:
    def __init__(self, limit=TEN_MB):
        self.guild = SimpleNamespace(filesize_limit=limit)
        self.sends = []

    async def send(self, content=None, file=None, view=None, files=()):
        self.sends.extend(sent_as_files(content, file, view, files))


class Frozen(datetime):
    """The clock of the archive cog, stopped at 2026-10-05 12:00 UTC: August and
    September are complete and their events still inside the 90 days, July is not."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 10, 5, 12, tzinfo=timezone.utc)


@pytest.fixture
def frozen_clock(monkeypatch):
    monkeypatch.setattr(analytics_cog, "datetime", Frozen)


async def run_archive(channel, public_key=PUBLIC_KEY):
    """Drives the cog's task body without starting its loop."""
    bot = bot_with(channel, public_key=public_key)
    return await Analytics.archive_months.coro(SimpleNamespace(bot=bot, backup=None))


def last_month():
    return logs_archive.last_month(Frozen.now(timezone.utc))


def label():
    return last_month().strftime("%Y-%m")


def mark_posted(deps, month_label):
    deps.mongo_client.guild.analytics_archives.insert_one({"_id": month_label})


def posted_months(deps):
    return {
        marker["_id"] for marker in deps.mongo_client.guild.analytics_archives.find({})
    }


def store_event(deps, ts, guild_id="1", collection="interactions", **extra):
    document = {
        "_id": ObjectId(),
        "ts": ts,
        "type": "feature.setup_opened",
        "guild_id": guild_id,
        "cog": "block_links",
        "actor": {"kind": "user", "id": "9"},
        "trace_id": os.urandom(8).hex(),
        "session_id": None,
        "props": {},
        "v": 1,
        **extra,
    }
    deps.mongo_client.events[collection].insert_one(document)
    return document


def lines_of(sent):
    """The file opened with the private key and read back the way `mongoimport`
    or a script would, in UTC."""
    options = json_util.RELAXED_JSON_OPTIONS.with_options(tz_aware=True)
    plain = pyrage.decrypt(sent.fp.getvalue(), [IDENTITY])
    with gzip.GzipFile(fileobj=io.BytesIO(plain)) as stream:
        lines = stream.read().decode("utf-8").splitlines()
    return [json_util.loads(line, json_options=options) for line in lines]


@pytest.mark.usefixtures("frozen_clock")
async def test_each_months_events_go_out_in_one_file_with_one_message(deps):
    """The monthly events archive and the current size of every guild.

    Raw analytics events expire after 90 days and only daily counters remain, so a
    funnel (the launch of v1, say) could not be rebuilt once its events were gone,
    and a guild's size was recorded only in the event of the day Keiko joined it, so
    no profile could tell a large server from a small one. The `Archive` cog posts
    each complete month's events once, as gzipped Extended JSON Lines encrypted to an
    age public key, on the logs files channel where the daily log export goes, and
    writes every guild's current size bucket on its profile once a day.

    Broke as (first version, review round 1): the archive went out in plaintext,
    with every event's guild and user ids readable in Discord, and the size job
    created a profile for every guild Keiko is in, so a guild `/admin forget` had
    erased came back the next day and every count of profiles changed meaning.
    Lucas's retention rule followed: what names no server and no member is kept for
    good, anything that does keeps a TTL, so a file kept forever carries no id.
    Broke as (review round 2): the archive kept the stored session id, which the
    daily log exports on the same channel carry next to guild and user ids, so one
    session joined a line back to its server and member; and only last month was
    ever tried, so a month whose every pass failed (the key created after the month
    ended, say) was lost while its events were still there.

    Guaranteed: each complete month's events, and only them, go out in one file (in
    halves of the month while a file is over the channel's upload limit once
    encrypted) with one message, readable only with the private key, and come back
    with their types; no server, member or other Discord id leaves with them, only
    the random event id, the event, its feature, source, result, time and
    properties, and a session hashed under a key drawn for each pass and never kept,
    so sessions still group inside a file but never match a stored id or another
    pass; every complete month the raw events still reach and no pass posted goes
    out, oldest first, and one that fails never holds the months after it; without a
    valid public key nothing is read or posted and a warning says why; a month is
    posted once; a month without events posts nothing; a missing channel posts
    nothing and says so; a failing pass is an error that never stops the loop; the
    logs tool never takes the archive for a log file; a guild that has a profile
    gets its size bucket on it, without losing what the profile holds, and no
    profile is ever created; and neither job holds the event loop.
    """
    month = last_month()
    before = store_event(deps, month - timedelta(minutes=1))
    inside = [
        store_event(deps, month + timedelta(days=1)),
        store_event(deps, month + timedelta(days=20), guild_id="2"),
    ]
    inside.append(
        store_event(
            deps,
            month + timedelta(days=10),
            collection="activity",
            type="link.blocked",
            props={"host": "spam.com", "link": "https://spam.com/promo"},
        )
    )
    inside.sort(key=lambda event: event["ts"])
    store_event(deps, (month + timedelta(days=32)).replace(day=1))
    store_event(deps, month + timedelta(days=3), collection="changes")
    channel = MonthChannel()

    await run_archive(channel)

    assert [sent.filename for _content, sent in channel.sends] == [
        "keiko_events_2026-08.jsonl.gz.age",
        f"keiko_events_{label()}.jsonl.gz.age",
    ], "October is still running and is not posted"
    (august, first), (content, sent) = channel.sends
    assert [line["_id"] for line in lines_of(first)] == [before["_id"]]
    said = august.splitlines()
    assert said[3:7] == [
        "**🗃️ Events of August**",
        "-# 1 event sealed with age",
        f"**🗃️ Events of {last_month():%B}**",
        "-# 3 events sealed with age",
    ], "both months on the night's one card"
    assert content is None
    assert [line["_id"] for line in lines_of(sent)] == [
        event["_id"] for event in inside
    ]
    assert "link" not in lines_of(sent)[1]["props"], (
        "a private prop left in the archive"
    )


@pytest.mark.usefixtures("frozen_clock")
async def test_with_r2_each_month_is_one_sealed_object_kept_for_good(deps, monkeypatch):
    """With R2 each complete month is one object under `events/`, kept for good, with
    its event count as metadata, marked as kept, and nothing posted to the channel."""
    month = last_month()
    inside = [
        store_event(deps, month + timedelta(days=1)),
        store_event(deps, month + timedelta(days=20), guild_id="2"),
    ]
    bucket = FakeS3.install(monkeypatch)
    channel = MonthChannel(limit=5000)

    await Analytics.archive_months.coro(
        SimpleNamespace(bot=bot_with_r2(channel), backup=None)
    )

    key = f"events/keiko_events_{label()}.jsonl.gz.age"
    assert bucket.keys() == [key], "August had no events and keeps no object"
    assert channel.sends == []
    assert bucket.metadata(key) == {"events": "2"}
    assert [line["_id"] for line in lines_of(as_posted(bucket.body(key)))] == [
        event["_id"] for event in inside
    ]
    assert {"2026-08", label()} <= posted_months(deps)


@pytest.mark.usefixtures("frozen_clock")
async def test_the_archive_names_no_server_member_or_discord_id(deps):
    """Read field by field: the id the archive keeps on purpose (the event's `_id`, set
    here to collide with the raw ids) would fail a check of its text."""
    stored = store_event(
        deps,
        last_month() + timedelta(days=4),
        guild_id="111222333444",
        actor={"kind": "user", "id": "555666777888"},
        owner_id="999000111222",
        session_id="a1b2c3d4",
        trace_id="111222333444beef",
        _id=ObjectId("a1b2c3d4" + "0" * 16),
        props={
            "source": "slash",
            "result": "success",
            "step_key": "mode",
            "duration_bucket": "<1m",
            "size_bucket": "50-500",
            "channel_id": "123123123123",
            "message_id": "456456456456",
        },
    )
    channel = MonthChannel()

    await run_archive(channel)

    lines = lines_of(channel.sends[0][1])
    line = lines[0]
    assert {"guild_id", "owner_id", "trace_id"} & set(line) == set()
    assert line["actor"] == {"kind": "user"}
    assert line["props"] == {
        "source": "slash",
        "result": "success",
        "step_key": "mode",
        "duration_bucket": "<1m",
        "size_bucket": "50-500",
    }
    assert (line["_id"], line["type"], line["cog"]) == (
        stored["_id"],
        "feature.setup_opened",
        "block_links",
    )
    id_fields = {key for key in keys_in(lines) if key.endswith("_id")}
    assert id_fields <= {"_id", "session_id"}, f"{id_fields} left in the archive"
    identities = {
        "111222333444",
        "555666777888",
        "999000111222",
        "123123123123",
        "456456456456",
        "a1b2c3d4",
        "111222333444beef",
    }
    identities |= {int(identity) for identity in identities if identity.isdigit()}
    left = [value for value in values_in(lines) if value in identities]
    assert left == [], f"{left} left in the archive"


@pytest.mark.usefixtures("frozen_clock")
async def test_no_session_id_ever_stored_reaches_the_archive(deps):
    """The daily log exports carry the same session id next to guild and user ids."""
    month = last_month()
    for day, session in ((1, "sess-raw-one"), (2, "sess-raw-one"), (3, "sess-raw-two")):
        store_event(deps, month + timedelta(days=day), session_id=session)
    channel = MonthChannel()

    await run_archive(channel)

    text = gzip.decompress(
        pyrage.decrypt(channel.sends[0][1].fp.getvalue(), [IDENTITY])
    )
    assert b"sess-raw" not in text, "a stored session id reached the archive"
    first, second, third = [
        line["session_id"] for line in lines_of(channel.sends[0][1])
    ]
    assert first == second != third, "sessions no longer group inside the file"


@pytest.mark.usefixtures("frozen_clock")
def test_each_pass_hashes_the_sessions_with_a_key_of_its_own(deps):
    month = last_month()
    store_event(deps, month + timedelta(days=1), session_id="sess-raw-one")
    recipient = IDENTITY.to_public()

    passes = [
        logs_archive.build_month_files(month, TEN_MB, recipient) for _ in range(2)
    ]

    hashed = [
        lines_of(SimpleNamespace(fp=io.BytesIO(files[0].payload)))[0]["session_id"]
        for files in passes
    ]
    assert hashed[0] != hashed[1], (
        "two passes hashed a session the same way: the key was kept"
    )


@pytest.mark.usefixtures("frozen_clock")
async def test_every_unposted_month_still_inside_the_events_life_goes_out_oldest_first(
    deps,
):
    """A month whose every pass failed (the key created after the month boundary, say)."""
    for month in (7, 8, 9):
        store_event(deps, datetime(2026, month, 10, tzinfo=timezone.utc))
    channel = MonthChannel()

    await run_archive(channel)

    posted = [sent.filename for _content, sent in channel.sends]
    assert posted == [
        "keiko_events_2026-08.jsonl.gz.age",
        "keiko_events_2026-09.jsonl.gz.age",
    ], "July started before the events' 90 days and must be left; August was missed"
    assert posted_months(deps) == {"2026-08", "2026-09"}


@pytest.mark.usefixtures("frozen_clock")
async def test_a_month_already_posted_is_not_posted_again(deps):
    mark_posted(deps, "2026-08")
    for month in (8, 9):
        store_event(deps, datetime(2026, month, 10, tzinfo=timezone.utc))
    channel = MonthChannel()

    await run_archive(channel)

    assert [sent.filename for _content, sent in channel.sends] == [
        "keiko_events_2026-09.jsonl.gz.age"
    ]


@pytest.mark.usefixtures("frozen_clock")
async def test_a_month_that_fails_never_holds_the_months_after_it(
    deps, monkeypatch, caplog
):
    for month in (8, 9):
        store_event(deps, datetime(2026, month, 10, tzinfo=timezone.utc))
    build = logs_archive.build_month_files

    def august_fails(month, *args):
        if month.month == 8:
            raise ConnectionError("mongo is down")
        return build(month, *args)

    monkeypatch.setattr(logs_archive, "build_month_files", august_fails)
    channel = MonthChannel()

    with caplog.at_level(logging.WARNING):
        await run_archive(channel)

    assert [sent.filename for _content, sent in channel.sends] == [
        "keiko_events_2026-09.jsonl.gz.age"
    ]
    assert "Monthly events archive failed for 2026-08: ConnectionError" in caplog.text
    assert posted_months(deps) == {"2026-09"}, "August is tried again on the next pass"


@pytest.mark.usefixtures("frozen_clock")
async def test_the_events_come_back_with_their_types(deps):
    stored = store_event(deps, last_month() + timedelta(days=3, hours=4))
    channel = MonthChannel()

    await run_archive(channel)

    restored = lines_of(channel.sends[0][1])[0]
    assert restored["_id"] == stored["_id"]
    assert restored["ts"] == stored["ts"]
    assert restored["v"] == 1


@pytest.mark.usefixtures("frozen_clock")
async def test_a_month_is_posted_once_even_when_its_first_day_was_missed(deps):
    store_event(deps, last_month() + timedelta(days=2))
    channel = MonthChannel()

    await run_archive(channel)
    await run_archive(channel)

    assert len(channel.sends) == 1, "the next daily pass posted the month again"
    marker = deps.mongo_client.guild.analytics_archives.find_one({"_id": label()})
    assert marker["events"] == 1 and marker["files"] == 1


@pytest.mark.usefixtures("frozen_clock")
async def test_a_month_without_events_posts_nothing_and_is_not_read_again(
    deps, monkeypatch
):
    channel = MonthChannel()

    await run_archive(channel)
    reads = []
    for collection in (data().events_activity, data().events_interactions):
        monkeypatch.setattr(collection, "iter_between", reading(reads))
    await run_archive(channel)

    assert channel.sends == []
    assert reads == []


@pytest.mark.usefixtures("frozen_clock")
async def test_a_month_over_the_upload_limit_goes_in_files_under_it(deps):
    month = last_month()
    stored = [
        store_event(deps, month + timedelta(days=day), props={"padding": noise(1500)})
        for day in range(0, 28, 3)
    ]
    channel = MonthChannel(limit=5000)

    await run_archive(channel)

    parts = [part for _content, part in channel.sends]
    assert len(parts) >= 2
    assert all(len(part.fp.getvalue()) <= 5000 for part in parts)
    assert [part.filename for part in parts] == [
        f"keiko_events_{label()}_{index}-of-{len(parts)}.jsonl.gz.age"
        for index in range(1, len(parts) + 1)
    ]
    assert f"-# In {len(parts)} files, one per message" in channel.sends[0][0]
    assert [content for content, _part in channel.sends[1:]] == [None] * (
        len(parts) - 1
    )
    sent = [line["_id"] for part in parts for line in lines_of(part)]
    assert sent == [event["_id"] for event in stored], "every event, once, in order"


@pytest.mark.usefixtures("frozen_clock")
async def test_an_archived_month_opens_with_the_private_key_and_no_other(deps):
    stored = store_event(deps, last_month() + timedelta(days=2))
    channel = MonthChannel()

    await run_archive(channel)

    posted = channel.sends[0][1].fp.getvalue()
    assert not posted.startswith(b"\x1f\x8b"), "a readable gzip reached Discord"
    assert stored["type"].encode() not in posted
    assert lines_of(channel.sends[0][1])[0]["_id"] == stored["_id"]
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(posted, [x25519.Identity.generate()])


@pytest.mark.usefixtures("frozen_clock")
@pytest.mark.parametrize("public_key", ["", "not-an-age-key", None])
async def test_without_a_valid_public_key_no_month_is_read_or_posted(
    deps, monkeypatch, caplog, public_key
):
    store_event(deps, last_month() + timedelta(days=2))
    reads = []
    for collection in (data().events_activity, data().events_interactions):
        monkeypatch.setattr(collection, "iter_between", reading(reads))
    channel = MonthChannel()

    with caplog.at_level(logging.WARNING):
        await run_archive(channel, public_key=public_key)

    assert channel.sends == [], "the events went out without being encrypted"
    assert reads == [], "the events were read for a file that could not be encrypted"
    assert "Monthly events archive not posted" in caplog.text
    assert "never posted unencrypted" in caplog.text
    assert deps.mongo_client.guild.analytics_archives.find_one({"_id": label()}) is None


@pytest.mark.usefixtures("frozen_clock")
async def test_a_missing_channel_posts_nothing_and_says_so(deps, caplog):
    store_event(deps, last_month() + timedelta(days=2))

    with caplog.at_level(logging.WARNING):
        await run_archive(None)

    assert "Monthly events archive not posted" in caplog.text
    assert deps.mongo_client.guild.analytics_archives.find_one({"_id": label()}) is None


@pytest.mark.usefixtures("frozen_clock")
async def test_a_failing_archive_pass_is_an_error_and_never_takes_down_the_loop(
    deps, monkeypatch, caplog
):
    def explode(*_args):
        raise ConnectionError("mongo is down")

    monkeypatch.setattr(logs_archive, "build_month_files", explode)

    with caplog.at_level(logging.WARNING):
        assert await run_archive(MonthChannel()) is None

    failures = [
        record
        for record in caplog.records
        if "Monthly events archive failed" in record.getMessage()
    ]
    assert failures and failures[0].levelno == logging.ERROR


@pytest.mark.usefixtures("frozen_clock")
def test_the_logs_tool_never_takes_the_archive_for_a_log_file(deps, monkeypatch):
    from scripts.keiko.logs import fetch

    month = last_month()
    for day in range(0, 28, 3):
        store_event(deps, month + timedelta(days=day), props={"padding": noise(1500)})
    recipient = IDENTITY.to_public()
    whole = logs_archive.build_month_files(month, TEN_MB, recipient)
    split = logs_archive.build_month_files(month, 5000, recipient)
    log_name = "keiko_logs_2026-01-01.jsonl.gz"
    attachments = [
        {"filename": part.filename, "url": f"https://cdn.example.com/{index}"}
        for index, part in enumerate([*whole, *split])
    ]
    attachments.append({"filename": log_name, "url": "https://cdn.example.com/log"})
    message = {"id": "1", "attachments": attachments}
    monkeypatch.setattr(fetch, "iter_messages", lambda channel=None: iter([message]))

    picked = [attachment["filename"] for attachment in fetch.iter_log_attachments("1")]

    assert len(split) >= 2
    assert picked == [log_name]


@pytest.mark.usefixtures("frozen_clock")
async def test_a_guild_with_a_profile_gets_its_current_size_on_it(deps):
    joined = datetime(2026, 1, 2, tzinfo=timezone.utc)
    profiles = deps.mongo_client.analytics.lifetime
    profiles.insert_one({"_id": "1", "joined_at": joined, "size_bucket": "5k+"})
    profiles.insert_one({"_id": "2", "joined_at": joined})
    profiles.insert_one({"_id": "3", "joined_at": joined})
    guilds = [
        SimpleNamespace(id=1, member_count=12),
        SimpleNamespace(id=2, member_count=800),
        SimpleNamespace(id=3, member_count=None),
    ]

    await Analytics.measure_guild_sizes.coro(
        SimpleNamespace(bot=bot_with(guilds=guilds))
    )

    first = profiles.find_one({"_id": "1"})
    assert first["size_bucket"] == "<50", "the current size replaces the one before"
    assert first["joined_at"] == joined, "what the profile held is kept"
    assert isinstance(first["size_measured_at"], datetime)
    assert profiles.find_one({"_id": "2"})["size_bucket"] == "500-5k"
    assert "size_bucket" not in profiles.find_one({"_id": "3"}), (
        "an unknown size is not written"
    )


@pytest.mark.usefixtures("frozen_clock")
async def test_measuring_never_creates_a_profile_and_never_undoes_a_forget(deps):
    """A profile is born from a guild's first event; `/admin forget` must stay done."""
    profiles = deps.mongo_client.analytics.lifetime
    profiles.insert_one(
        {"_id": "1", "joined_at": datetime(2026, 1, 2, tzinfo=timezone.utc)}
    )
    profiles.insert_one(
        {"_id": "2", "joined_at": datetime(2026, 1, 2, tzinfo=timezone.utc)}
    )
    await data().databases.delete_guild_rows("analytics", "lifetime", "2", "_id")
    guilds = [
        SimpleNamespace(id=1, member_count=12),
        SimpleNamespace(id=2, member_count=800),
        SimpleNamespace(id=4, member_count=40),
    ]

    await Analytics.measure_guild_sizes.coro(
        SimpleNamespace(bot=bot_with(guilds=guilds))
    )

    assert [profile["_id"] for profile in profiles.find({})] == ["1"]


@pytest.mark.usefixtures("frozen_clock")
async def test_a_failing_measure_is_a_warning_that_never_takes_down_the_loop(
    deps, monkeypatch, caplog
):
    async def explode(*_args):
        raise ConnectionError("mongo is down")

    monkeypatch.setattr(data().analytics_lifetime, "update", explode)
    guilds = [SimpleNamespace(id=1, member_count=12)]

    with caplog.at_level(logging.WARNING):
        await Analytics.measure_guild_sizes.coro(
            SimpleNamespace(bot=bot_with(guilds=guilds))
        )

    assert "Guild sizes not recorded: ConnectionError" in caplog.text


@pytest.mark.usefixtures("frozen_clock")
async def test_archiving_a_month_never_freezes_the_bot(deps, monkeypatch):
    mark_posted(deps, "2026-08")
    event = {"type": "feature.setup_opened", "ts": last_month(), "props": {}}
    monkeypatch.setattr(
        data().events_interactions, "iter_between", blocking_rows([event])
    )
    channel = MonthChannel()

    ticks = await ticks_while(run_archive(channel))

    assert ticks >= MIN_TICKS
    assert len(channel.sends) == 1


@pytest.mark.usefixtures("frozen_clock")
async def test_measuring_the_guilds_never_freezes_the_bot(deps, monkeypatch):
    monkeypatch.setattr(data().analytics_lifetime, "update", slow())
    guilds = [SimpleNamespace(id=1, member_count=12)]

    ticks = await ticks_while(
        Analytics.measure_guild_sizes.coro(SimpleNamespace(bot=bot_with(guilds=guilds)))
    )

    assert ticks >= MIN_TICKS


async def run_backup_pass(channel, public_key=PUBLIC_KEY):
    """Drives the cog's task body without starting its loop."""
    bot = SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7, BACKUP_AGE_PUBLIC_KEY=public_key
        ),
        get_channel=lambda _id: channel,
        user=SimpleNamespace(id=BOT_ID),
    )
    return await run_night(bot)


def deleted(posted):
    return [message.name for message in posted if message.deleted]


@pytest.fixture
def stored_settings(deps):
    deps.mongo_client.guild.moderations.insert_one({"_id": ObjectId(), "guild_id": "1"})
    deps.mongo_client.events.block_links.insert_one(
        {"_id": ObjectId(), "event": "enabled"}
    )


@pytest.fixture
def text_log_name():
    """The name Discord gave the text log the rotating handler posted every night, before
    the hourly files: `logs/keiko_log.log`, as posted."""
    return "keiko_log.log"


async def test_each_kind_goes_past_its_age_and_stays_inside_it(stored_settings):
    """Keiko's own files on the logs files channel stay only as long as their kind allows.

    Broke as: every file Keiko posts on that channel stayed forever. The daily
    backup, a sealed copy of the whole database, piled up one copy a day (review
    round 2); the daily log exports, and the text log files before them, carry
    guild, user and session ids and piled up for years; and the walk that deleted
    the old backups paged the whole channel every day (review S6). Lucas set the
    rule by kind: backups 30 days, daily logs (the `.jsonl.gz` export and the
    `keiko_log.log` text file) 90 days, the monthly events archive for good, and
    nothing else is ever deleted.

    Shared behaviour: `logs_archive.delete_old_files`, run by `Analytics.post_daily_backup`
    on the channel the daily log export, the text log file and the monthly archive
    post to. Consumers that exposed it: the daily backup (roadmap #28) and the daily
    log export (Lucas, review round 2 of v1 wave 2).

    Broke as (closing review of round 4): nothing pinned the clear mark, so setting it
    to now, or to the shortest age, or moving it on a day without a backup, would
    have stopped the 90-day deletion with every test green; and the operator report
    counted a file someone else had deleted as a failure, repeated one error once per
    file, left the failed files out of what was left, and said "not deleted" for a
    pass that had deleted files before it stopped.

    Guaranteed: each kind is deleted past its age and kept inside it, recognized by
    the bot as its author and by the exact names its producer gives (the text log's
    from the rotating handler itself); the archive, the files of any other author,
    any other name and a message mixing kinds are kept at any age; the old backups go
    only on a day a backup went out, the old daily logs every day; a pass attempts at
    most `LOGS_FILES_DELETES_PER_PASS` deletes, oldest first, failed ones included,
    and says how many are left; once a pass leaves nothing behind, the next ones walk
    only the history inside the longest retention, never the whole channel again,
    yet a log that was young when the mark was set still goes once old, and a day
    without a backup never moves the mark past an old backup; a file already gone
    counts as deleted; a delete that fails is one warning per pass, each error once
    with its count, its file counted as left and tried again on the next pass; and a
    history read or a mark write that fails says the pass stopped, after how many,
    and never fails the backup.
    """
    past = [
        Posted("keiko_backup_2026-09-01.zip.age", days_ago=31),
        Posted("keiko_backup_2026-08-20_1-of-2.zip.age", days_ago=45),
        Posted("keiko_backup_2026-08-20_2-of-2.zip.age", days_ago=45),
        Posted("keiko_logs_2026-07-01.jsonl.gz", days_ago=91),
        Posted("keiko_log.log", days_ago=91),
        Posted("keiko_log.log", days_ago=500),
    ]
    inside = [
        Posted("keiko_backup_2026-09-10.zip.age", days_ago=29),
        Posted("keiko_logs_2026-07-10.jsonl.gz", days_ago=89),
        Posted("keiko_log.log", days_ago=89),
        Posted("keiko_events_2025-08.jsonl.gz.age", days_ago=400),
        Posted("keiko_events_2025-09_1-of-2.jsonl.gz.age", days_ago=380),
    ]
    channel = FilesChannel(*past, *inside)

    await run_backup_pass(channel)

    assert channel.sends, "today's backup was posted"
    assert still_there(past) == [], "a file past its kind's age stayed"
    assert deleted(inside) == [], (
        "a file inside its kind's age, or the archive, was deleted"
    )
    assert (Commands.BACKUP_RETENTION_DAYS, Commands.DAILY_LOGS_RETENTION_DAYS) == (
        30,
        90,
    )


@pytest.mark.shared_contract("logs_files")
async def test_every_name_keiko_gives_its_files_is_known_by_its_kind(
    stored_settings, deps, text_log_name
):
    for collection in (
        deps.mongo_client.guild.moderations,
        deps.mongo_client.events.block_links,
    ):
        collection.insert_one({"_id": ObjectId(), "noise": noise(3000)})
    month = datetime(2025, 9, 1, tzinfo=timezone.utc)
    for day in range(0, 28, 3):
        deps.mongo_client.events.interactions.insert_one(
            {
                "_id": ObjectId(),
                "type": "feature.setup_opened",
                "ts": month + timedelta(days=day),
                "props": {"padding": noise(1500)},
            }
        )
    recipient = x25519.Identity.generate().to_public()
    whole, _skipped = logs_archive.build_backup(month, TEN_MB, recipient)
    split, _skipped = logs_archive.build_backup(
        month, len(whole[0].payload) - 1, recipient
    )
    archived = [
        *logs_archive.build_month_files(month, TEN_MB, recipient),
        *logs_archive.build_month_files(month, 5000, recipient),
    ]
    backups = [Posted(part.filename, days_ago=400) for part in [*whole, *split]]
    logs = [
        Posted("keiko_logs_2025-09-01.jsonl.gz", days_ago=400),
        Posted(text_log_name, days_ago=400),
    ]
    events = [Posted(part.filename, days_ago=400) for part in archived]
    channel = FilesChannel(*backups, *logs, *events)

    await run_backup_pass(channel)

    assert len(split) == 2 and len(archived) >= 3
    assert still_there(backups) == [], "a name the backup gives was not known"
    assert still_there(logs) == [], "a name the daily logs have was not known"
    assert deleted(events) == [], "the monthly events archive was deleted"


async def test_other_authors_and_other_names_stay_at_any_age(stored_settings):
    kept = [
        Posted("keiko_backup_2026-08-01.zip.age", days_ago=400, author_id=SOMEONE_ELSE),
        Posted("keiko_logs_2025-08-01.jsonl.gz", days_ago=400, author_id=SOMEONE_ELSE),
        Posted("keiko_log.log", days_ago=400, author_id=SOMEONE_ELSE),
        Posted("keiko_logs_2025-08-01.jsonl.gz", "notes.txt", days_ago=400),
        Posted(
            "keiko_backup_2025-08-02.zip.age",
            "keiko_logs_2025-08-02.jsonl.gz",
            days_ago=400,
        ),
        Posted("keiko_logs_2025-08-03.jsonl.gzip", days_ago=400),
        Posted("keiko_logs_2025-08-04.jsonl.gz.bak", days_ago=400),
        Posted("old_keiko_log.log", days_ago=400),
        Posted("keiko_log.log.1", days_ago=400),
        Posted("keiko_2025-08-05.log", days_ago=400),
        Posted("keiko_backup_latest.zip.age", days_ago=400),
        Posted("keiko_backup_2025-08-06.zip", days_ago=400),
        Posted(days_ago=400),
    ]
    channel = FilesChannel(*kept)

    await run_backup_pass(channel)

    assert deleted(kept) == []


@pytest.mark.parametrize("failure", ["no key", "nothing fit", "post refused"])
async def test_old_backups_go_only_on_a_day_a_backup_went_out_old_logs_every_day(
    stored_settings, monkeypatch, failure
):
    old_backup = Posted("keiko_backup_2026-08-01.zip.age", days_ago=40)
    old_logs = [
        Posted("keiko_logs_2026-06-01.jsonl.gz", days_ago=120),
        Posted("keiko_log.log", days_ago=120),
    ]
    channel = FilesChannel(old_backup, *old_logs)
    public_key = None if failure == "no key" else PUBLIC_KEY
    if failure == "nothing fit":
        monkeypatch.setattr(
            logs_archive, "build_backup", lambda *args: ([], ["guild.moderations"])
        )
    if failure == "post refused":

        async def refuse(content=None, file=None, **_message):
            raise refused()

        channel.send = refuse

    await run_backup_pass(channel, public_key=public_key)

    assert not old_backup.deleted, (
        "the last copies were deleted on a day nothing was backed up"
    )
    assert still_there(old_logs) == [], "the old daily logs waited for a backup"


async def test_a_pass_deletes_at_most_its_cap_oldest_first_and_says_how_many_are_left(
    stored_settings, monkeypatch, caplog
):
    monkeypatch.setattr(Commands, "LOGS_FILES_DELETES_PER_PASS", 3, raising=False)
    old = [
        Posted(f"keiko_backup_2026-06-0{day}.zip.age", days_ago=110 - day)
        for day in range(1, 8)
    ]
    channel = FilesChannel(*old)

    with caplog.at_level(logging.INFO):
        await run_backup_pass(channel)

    assert [message.deleted for message in old] == [True] * 3 + [False] * 4, (
        "a pass deleted more than its cap, or not the oldest first"
    )
    assert "4 left" in caplog.text

    await run_backup_pass(channel)
    await run_backup_pass(channel)

    assert still_there(old) == [], "what a capped pass left was never deleted"


async def test_once_a_pass_leaves_nothing_the_next_walks_only_inside_the_longest_retention(
    stored_settings,
):
    kept_forever = [
        Posted(f"keiko_events_2025-{month:02d}.jsonl.gz.age", days_ago=400 - 30 * month)
        for month in range(1, 13)
    ]
    someone_else = [Posted("notes.txt", days_ago=600, author_id=SOMEONE_ELSE)]
    old_backup = Posted("keiko_backup_2026-08-01.zip.age", days_ago=40)
    channel = FilesChannel(*kept_forever, *someone_else, old_backup)

    await run_backup_pass(channel)
    await run_backup_pass(channel)

    assert old_backup.deleted
    edge = datetime.now(timezone.utc) - timedelta(days=91)
    walked_again = [
        message.name for message in channel.walks[-1] if message.created_at < edge
    ]
    assert walked_again == [], "the next pass paged the whole channel again"


async def test_a_log_young_when_the_clear_mark_was_set_still_goes_once_old(deps):
    young = Posted("keiko_log.log", days_ago=40, now=PASS_AT)
    channel = FilesChannel(young)

    await logs_archive.delete_old_files(channel, BOT_ID, PASS_AT, with_backups=True)
    await logs_archive.delete_old_files(
        channel, BOT_ID, PASS_AT + timedelta(days=60), with_backups=True
    )

    assert young.deleted, (
        "the clear mark hid a log that was not old yet when it was set"
    )


async def test_a_day_without_a_backup_never_moves_the_mark_past_old_backups(deps):
    old_backup = Posted("keiko_backup_2026-06-01.zip.age", days_ago=100, now=PASS_AT)
    channel = FilesChannel(old_backup)

    await logs_archive.delete_old_files(channel, BOT_ID, PASS_AT, with_backups=False)
    await logs_archive.delete_old_files(
        channel, BOT_ID, PASS_AT + timedelta(days=1), with_backups=True
    )

    assert old_backup.deleted, (
        "a pass without backups moved the mark past an old backup"
    )


async def test_when_every_delete_fails_the_attempts_stay_within_the_cap(
    stored_settings, monkeypatch
):
    monkeypatch.setattr(Commands, "LOGS_FILES_DELETES_PER_PASS", 3)
    refusing = [
        Posted(f"keiko_logs_2026-05-0{day}.jsonl.gz", days_ago=130 - day, failures=99)
        for day in range(1, 8)
    ]
    channel = FilesChannel(*refusing)

    await run_backup_pass(channel)

    assert sum(message.attempts for message in refusing) == 3, (
        "failed deletes did not count against the cap"
    )


async def test_failures_are_grouped_by_error_and_counted_as_left(
    stored_settings, monkeypatch, caplog
):
    monkeypatch.setattr(Commands, "LOGS_FILES_DELETES_PER_PASS", 3)
    refusing = [
        Posted(f"keiko_logs_2026-05-0{day}.jsonl.gz", days_ago=130 - day, failures=99)
        for day in range(1, 8)
    ]
    channel = FilesChannel(*refusing)

    with caplog.at_level(logging.WARNING):
        await run_backup_pass(channel)

    [warning] = warnings_with(caplog, "could not be deleted")
    report = warning.getMessage()
    assert report.count("Missing Permissions") == 1, (
        "one error was repeated for each file"
    )
    assert "Missing Permissions (3)" in report
    assert "7 left" in report, "the files whose delete failed were not counted as left"


async def test_a_file_already_gone_counts_as_deleted(stored_settings, caplog):
    gone_already = Posted(
        "keiko_logs_2026-06-01.jsonl.gz", days_ago=120, gone_already=True
    )
    kept_forever = Posted("keiko_events_2025-01.jsonl.gz.age", days_ago=400)
    channel = FilesChannel(gone_already, kept_forever)

    with caplog.at_level(logging.INFO):
        await run_backup_pass(channel)
        await run_backup_pass(channel)

    assert "could not be deleted" not in caplog.text, (
        "a file already gone was a failure"
    )
    assert "left for the next passes" not in caplog.text
    assert kept_forever not in channel.walks[-1], (
        "a file already gone kept the mark back"
    )


async def test_a_history_that_breaks_after_some_deletes_says_the_pass_stopped(
    stored_settings, caplog
):
    old = [
        Posted(f"keiko_logs_2026-05-0{day}.jsonl.gz", days_ago=130 - day)
        for day in range(1, 5)
    ]
    channel = FilesChannel(*old, history_fails_after=2)

    with caplog.at_level(logging.WARNING):
        await run_backup_pass(channel)

    assert channel.sends, "the backup went out"
    [warning] = warnings_with(caplog, "logs files channel")
    assert warning.levelno == logging.WARNING
    assert "stopped after 2 deleted" in warning.getMessage()
    assert "Daily backup failed" not in caplog.text


async def test_a_mark_that_cannot_be_written_says_the_pass_stopped(
    stored_settings, monkeypatch, caplog
):
    async def refuse(*_args):
        raise ConnectionError("mongo is down")

    monkeypatch.setattr(data().guild_logs_files, "update_retention", refuse)
    old = Posted("keiko_logs_2026-06-01.jsonl.gz", days_ago=120)
    channel = FilesChannel(old)

    with caplog.at_level(logging.WARNING):
        await run_backup_pass(channel)

    assert old.deleted
    [warning] = warnings_with(caplog, "logs files channel")
    assert "stopped after 1 deleted" in warning.getMessage()
    assert "ConnectionError: mongo is down" in warning.getMessage()


async def test_a_delete_that_fails_only_warns_and_is_tried_again(
    stored_settings, caplog
):
    stuck = Posted("keiko_logs_2026-06-01.jsonl.gz", days_ago=121, failures=1)
    old = Posted("keiko_backup_2026-08-02.zip.age", days_ago=40)
    channel = FilesChannel(stuck, old)

    with caplog.at_level(logging.WARNING):
        await run_backup_pass(channel)

    assert channel.sends, "the backup went out"
    assert old.deleted and not stuck.deleted, "one failed delete stopped the others"
    warnings = [
        record
        for record in caplog.records
        if "could not be deleted" in record.getMessage()
    ]
    assert warnings, "a failed delete was not reported"
    assert all(record.levelno == logging.WARNING for record in warnings)
    assert "Daily backup failed" not in caplog.text

    await run_backup_pass(channel)

    assert stuck.deleted, "the next pass skipped what a failed delete left"


async def test_a_history_that_cannot_be_read_only_warns(stored_settings, caplog):
    channel = FilesChannel(history_fails=True)

    with caplog.at_level(logging.WARNING):
        await run_backup_pass(channel)

    assert channel.sends, "the backup went out"
    [warning] = warnings_with(caplog, "logs files channel")
    assert warning.levelno == logging.WARNING
    assert "stopped after 0 deleted" in warning.getMessage()
    assert "Daily backup failed" not in caplog.text


def test_the_ttl_index_is_created_in_the_audit_database():
    """The baseline schema file declares each index in the database its collection
    lives in.

    Broke as: `audit.reminders` only grew, so its renewal rows got a TTL index, the first
    index outside the `guild` database. Guaranteed: the baseline declares that TTL index
    under the `audit` database, never under `guild`, next to the `guild` ones.
    """
    structure = declared_structure()

    assert structure["audit"]["reminders"]["expires_at_1"] == {
        "expireAfterSeconds": 0,
        "key": [["expires_at", 1]],
    }
    assert "reminders" not in structure["guild"]
    assert structure["guild"]["blocked_links"]["guild_id_1_created_at_-1"] == {
        "key": [["guild_id", 1], ["created_at", -1]]
    }


async def test_a_night_with_loki_and_r2_keeps_each_file_in_its_place_and_none_in_mongo(
    stored_databases, deps, monkeypatch, hourly, loki, frozen_clock
):
    """A night of jobs with Loki and R2 configured: the hours that ended go to R2
    under `logs/`, the backup under `backups/`, each complete month under `events/`,
    the lines logged meanwhile reach Loki, the channel only loses its old files, and
    no log line is written to Mongo."""
    stored_logs = deps.mongo_client.guild.logs.count_documents({})
    bucket = FakeS3.install(monkeypatch)
    noon = Frozen.now(timezone.utc)
    hourly.emit(created_at(noon - timedelta(minutes=50)))
    store_event(deps, last_month() + timedelta(days=2))
    old = Posted("keiko_logs_2026-07-01.jsonl.gz", days_ago=91, now=noon)
    channel = FilesChannel(old)
    cog = SimpleNamespace(bot=bot_with_r2(channel))

    sink = install_handler()
    logging.getLogger().addHandler(sink)
    try:
        await Analytics.upload_log_files.coro(cog)
        await Analytics.post_daily_backup.coro(cog)
        await Analytics.archive_months.coro(cog)
        logging.getLogger("app.test").info("the night is over")
    finally:
        logging.getLogger().removeHandler(sink)
    await debug_logs.flush()

    assert bucket.keys() == [
        "backups/2026/10/keiko_backup_2026-10-05.zip.age",
        f"events/keiko_events_{label()}.jsonl.gz.age",
        "logs/2026/10/05/keiko_logs_2026-10-05T11.jsonl.gz",
    ]
    assert "the night is over" in loki.messages
    assert channel.sends == [] and still_there([old]) == []
    assert deps.mongo_client.guild.logs.count_documents({}) == stored_logs, (
        "a log line was written to guild.logs"
    )
