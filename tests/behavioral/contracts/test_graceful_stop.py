"""Stopping the container closes the bot and writes what it queued.

Deploys removed the container with `docker rm -f`, a SIGKILL: the bot never
closed, and the analytics events and log records still in their queues were
lost. A plain `docker stop` would not have helped, because Python leaves
SIGTERM at its default and a container's PID 1 ignores a signal left at its
default, so Docker waited and killed it the same way.

`run` and `stop` (`app/bot.py`) turn SIGTERM into `close()` on the bot's own loop, writes
both queues once the loop is gone, on a loop and a Mongo client of their own, and ends the
process; a flush still writing its batch when the bot closes gets up to
`Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` to finish before the cog's last flush, so the
close never cuts a batch in the middle and never waits past that either. The webhook API runs
on a non-daemon thread that would otherwise keep a stopped bot alive until
Docker's SIGKILL. A bot that closes itself (`/admin shutdown`) still writes
its queues but keeps the process, because an exit would make Docker's restart
policy bring it straight back; a later SIGTERM ends it at once, and one that
arrives during the writes or while a failure is logged waits for them. A bot
that fails to run used to skip the writes and leave the process up with no
bot, so the container looked healthy and the restart policy never fired: it
writes them and exits with 1, or with 0 when a stop was asked meanwhile.

A start Discord refuses (a bad token, a privileged intent the portal does not
grant) never clears by itself, and the restart policy retries it about once a
minute; every retry of a missing intent sends an IDENTIFY, and Discord resets
the token after 1,000 of them in a day. Such a failure waits
`FATAL_START_BACKOFF_SECONDS` before exiting with 1, and a SIGTERM during the
wait ends it at once with 0.

The patched `os._exit` records each exit with the number of events and logs
written by then, so an exit before the writes fails here, and raises like the
real one never returns. The tests send a real SIGTERM to the test process
while a fake bot runs.
"""

import asyncio
import gzip
import importlib
import json
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

import app.data as data_layer
from app import logger
from app.bot import DiscordBot
from app.constants import DBConfigs, Dependencies, LogTypes
from app.core import analytics, analytics_writer, debug_logs, tallies, threads
from app.data import data, wait
from app.integrations import loki
from tests.generators.events import record_event
from tests.mocks.loki import CONFIG as LOKI_CONFIG
from tests.mocks.r2 import R2_CONFIG, FakeS3

bot_module = importlib.import_module("app.bot")

pytestmark = [
    pytest.mark.unit,
    pytest.mark.shared_contract("lifecycle"),
    pytest.mark.slow,
]

REFUSED_STARTS = [
    discord.LoginFailure("Improper token has been passed."),
    discord.PrivilegedIntentsRequired(None),
    discord.ConnectionClosed(
        SimpleNamespace(close_code=4011), shard_id=None, code=4011
    ),
]


class ProcessEnded(BaseException):
    """What the patched `os._exit` raises: like the real one, it never returns."""


def _send_sigterm():
    handler = signal.getsignal(signal.SIGTERM)
    assert handler not in (signal.SIG_DFL, signal.SIG_IGN), (
        "nothing handles SIGTERM, so sending it would end the test run"
    )
    os.kill(os.getpid(), signal.SIGTERM)


def _sigterm_without_interrupting(moment):
    try:
        _send_sigterm()
    except KeyboardInterrupt:
        pytest.fail(f"a SIGTERM {moment} raised KeyboardInterrupt")


def _sigterm_at_first_line(when):
    """A tracer that runs the installed SIGTERM handler at the first line of
    `run` where `when()` holds, as a signal arriving there would."""

    def tracer(frame, event, arg):
        if frame.f_code is not bot_module.run.__code__:
            return None

        def line(frame, event, arg):
            if event == "line" and when():
                sys.settrace(None)
                signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            return line

        return line

    return tracer


class FakeBot:
    """The part of discord.py's bot the lifecycle touches: listeners, `loop`, `run`."""

    loop = discord.utils.MISSING

    def __init__(self):
        self.listeners = {}
        self.returned = False

    def add_listener(self, listener, name):
        self.listeners.setdefault(name, []).append(listener)

    def remove_listener(self, listener, name):
        if listener in self.listeners.get(name, []):
            self.listeners[name].remove(listener)

    async def dispatch(self, name):
        for listener in list(self.listeners.get(name, [])):
            await listener()


class RunningBot(FakeBot):
    """A bot that serves until a SIGTERM closes it on its own loop."""

    def __init__(self):
        super().__init__()
        self.served_on = None
        self.closed_on = None
        self.closes = 0
        self._closed = None

    def run(self, token, *, reconnect):
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._serve())
        finally:
            loop.close()

    async def _serve(self):
        self.loop = self.served_on = asyncio.get_running_loop()
        self._closed = asyncio.Event()

        _send_sigterm()
        _send_sigterm()

        await asyncio.wait_for(self._closed.wait(), timeout=2)
        await asyncio.sleep(0.01)

    async def close(self):
        self.closes += 1
        self.closed_on = asyncio.get_running_loop()
        self._closed.set()
        self.loop = discord.utils.MISSING


class FailsWhileStoppingBot(RunningBot):
    """A bot whose run raises after a SIGTERM has asked it to stop."""

    async def _serve(self):
        self.loop = self.served_on = asyncio.get_running_loop()
        self._closed = asyncio.Event()

        _send_sigterm()

        await asyncio.wait_for(self._closed.wait(), timeout=2)
        raise RuntimeError("the gateway closed badly")


class StartingBot(FakeBot):
    """A bot that receives SIGTERM before its loop exists."""

    def run(self, token, *, reconnect):
        _send_sigterm()
        raise AssertionError("the SIGTERM did not stop a bot that was starting")


class SelfClosingBot(FakeBot):
    """A bot that closed itself and returned, as `/admin shutdown` makes it."""

    def run(self, token, *, reconnect):
        self.returned = True


class ReadyBot(FakeBot):
    """A bot that becomes ready twice, as a reconnect makes it, then closes itself."""

    def run(self, token, *, reconnect):
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._become_ready_twice())
        finally:
            loop.close()

    async def _become_ready_twice(self):
        await self.dispatch("on_ready")
        await self.dispatch("on_ready")


class ReenteredBot(FakeBot):
    """A bot whose SIGTERM handler is entered again at line `at` of what its first call
    runs, as a second SIGTERM arriving there would. Both run on a worker thread, so a
    handler that blocks on itself fails the test instead of hanging it."""

    def __init__(self, line):
        super().__init__()
        self.at = line
        self.lines = 0
        self.handled = False
        self.closes = 0

    def run(self, token, *, reconnect):
        self.loop = asyncio.new_event_loop()
        handler = signal.getsignal(signal.SIGTERM)
        worker = threading.Thread(target=self._handle, args=(handler,), daemon=True)
        worker.start()
        worker.join(timeout=5)
        try:
            self.loop.run_until_complete(asyncio.sleep(0))
        finally:
            self.loop.close()

    def _handle(self, handler):
        def line(frame, event, arg):
            if event == "line":
                self.lines += 1
                if self.lines == self.at:
                    handler(signal.SIGTERM, None)
            return line

        sys.settrace(lambda frame, event, arg: line)
        try:
            handler(signal.SIGTERM, None)
        finally:
            sys.settrace(None)
        self.handled = True

    async def close(self):
        self.closes += 1


class FailingBot(FakeBot):
    """A bot whose run raises `failure`, as a bad token or a broken `setup_hook` do."""

    def __init__(self, failure):
        super().__init__()
        self.failure = failure

    def run(self, token, *, reconnect):
        raise self.failure


@pytest.fixture
def sigterm():
    previous = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, previous)


@pytest.fixture
def stored(deps, monkeypatch):
    written = SimpleNamespace(events=[], logs=[], exits=[])

    async def persist(events):
        written.events.extend(events)

    def push(_stack, entries):
        written.logs.extend(json.loads(entry.line) for entry in entries)
        return 204

    monkeypatch.setattr(analytics_writer, "persist", persist)
    monkeypatch.setattr(loki, "push", push)
    debug_logs.configure(
        SimpleNamespace(**LOKI_CONFIG, DEBUG_LOGS_ENABLED=True, is_prod=lambda: False)
    )

    def end_process(code):
        written.exits.append((code, len(written.events), len(written.logs)))
        raise ProcessEnded(code)

    monkeypatch.setattr(os, "_exit", end_process)
    return written


@pytest.fixture
def backoff(monkeypatch):
    """The fatal-start wait, recorded instead of slept, with `during` run inside it,
    so a test acts at the moment the wait has begun rather than racing a timer."""
    wait = SimpleNamespace(seconds=[], during=lambda: None)

    def sleep(seconds):
        wait.seconds.append(seconds)
        wait.during()

    monkeypatch.setattr(bot_module.time, "sleep", sleep)
    return wait


@pytest.fixture
def console(capfd):
    """Starts the handlers `LoggerHooks.start` installs, so the console writes to the
    captured stdout; started inside the test, where the capture stays open."""
    from app.logger import LoggerHooks

    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    config = SimpleNamespace(
        **LOKI_CONFIG,
        is_debug=lambda: False,
        is_prod=lambda: False,
        DEBUG_LOGS_ENABLED=True,
    )

    def start():
        LoggerHooks(config, file_logs=False).start()
        return capfd

    yield start
    for handler in root.handlers[:]:
        if handler not in handlers:
            root.removeHandler(handler)
    root.setLevel(level)


@pytest.fixture
def slow_batch(stored, monkeypatch):
    """An analytics batch whose write takes `seconds` once it has begun."""
    batch = SimpleNamespace(writing=asyncio.Event(), seconds=0.3)

    async def persist(events):
        batch.writing.set()
        await asyncio.sleep(batch.seconds)
        stored.events.extend(events)

    monkeypatch.setattr(analytics_writer, "persist", persist)
    return batch


def flushing_cog(task):
    """The Analytics cog's loops, its flush loop running `task` as its iteration."""
    from app.core.jobs import Analytics

    loops = SimpleNamespace(
        flush_events=SimpleNamespace(
            get_task=lambda: task, stop=MagicMock(), cancel=MagicMock()
        ),
        send_weekly_digest=MagicMock(),
        upload_log_files=MagicMock(),
        archive_months=MagicMock(),
        measure_guild_sizes=MagicMock(),
        erase_expired_data=MagicMock(),
        post_daily_backup=MagicMock(),
        bot=SimpleNamespace(config=SimpleNamespace(**R2_CONFIG)),
    )
    loops._finish_flush = lambda: Analytics._finish_flush(loops)
    return loops


def _queue_one_of_each():
    record_event("guild.joined", guild_id=1, returning=False)
    debug_logs.record(debug_logs.build_document(level="INFO", message="closing"))


def _failures_logged(caplog, name):
    return [record.levelno for record in caplog.records if name in record.getMessage()]


def test_a_sigterm_closes_the_bot_and_writes_both_queues_before_the_process_ends(
    sigterm, stored
):
    _queue_one_of_each()
    bot = RunningBot()

    with pytest.raises(ProcessEnded):
        bot_module.run(bot, "token")

    assert bot.closed_on is bot.served_on, "the bot closes on its own loop"
    assert bot.closes == 1, "a second SIGTERM does not close it twice"
    assert [event["type"] for event in stored.events] == ["guild.joined"]
    assert [log["message"] for log in stored.logs] == ["closing"]
    assert stored.exits == [(0, 1, 1)], "the process ends with 0, after both writes"


async def test_closing_the_bot_lets_a_batch_being_written_finish_first(
    stored, slow_batch
):
    """The flush loop writes on the bot's loop; closing the bot unloads the cog, which
    lets the batch under way end before the last flush and the Mongo client close."""
    from app.core.jobs import Analytics

    record_event("guild.joined", guild_id=1, returning=False)
    under_way = asyncio.ensure_future(analytics.flush())
    await slow_batch.writing.wait()

    await Analytics.cog_unload(flushing_cog(under_way))

    assert under_way.done() and not under_way.cancelled()
    assert len(stored.events) == 1, "the batch under way is written"


async def test_a_batch_that_outlasts_the_wait_never_holds_the_close_past_it(
    stored, slow_batch, monkeypatch
):
    from app.core.jobs import Analytics

    monkeypatch.setattr(Dependencies, "BLOCKING_IO_STOP_WAIT_SECONDS", 0.05)
    slow_batch.seconds = 5
    record_event("guild.joined", guild_id=1, returning=False)
    under_way = asyncio.ensure_future(analytics.flush())
    await slow_batch.writing.wait()
    started = time.monotonic()

    try:
        await Analytics.cog_unload(flushing_cog(under_way))
        waited = time.monotonic() - started
    finally:
        under_way.cancel()

    assert waited < 2, f"the close waited {waited:.1f}s for a write past its deadline"


def test_a_sigterm_while_the_bot_is_starting_still_writes_both_queues(sigterm, stored):
    _queue_one_of_each()

    with pytest.raises(ProcessEnded):
        bot_module.run(StartingBot(), "token")

    assert stored.exits == [(0, 1, 1)]


def test_a_bot_that_closes_itself_writes_its_queues_and_keeps_the_process(
    sigterm, stored
):
    _queue_one_of_each()

    bot_module.run(SelfClosingBot(), "token")

    assert len(stored.events) == 1 and len(stored.logs) == 1
    assert stored.exits == [], "only a SIGTERM or a failure ends the process"


def test_a_sigterm_after_a_self_close_ends_the_process_at_once(sigterm, stored):
    _queue_one_of_each()
    bot_module.run(SelfClosingBot(), "token")

    with pytest.raises(ProcessEnded):
        _sigterm_without_interrupting("after the bot closed itself")

    assert stored.exits == [(0, 1, 1)]


def test_a_sigterm_during_the_final_writes_waits_for_them(sigterm, stored, monkeypatch):
    _queue_one_of_each()

    async def persist(batch):
        stored.events.extend(batch)
        _sigterm_without_interrupting("during the final writes")

    monkeypatch.setattr(analytics_writer, "persist", persist)

    with pytest.raises(ProcessEnded):
        bot_module.run(SelfClosingBot(), "token")

    assert stored.exits == [(0, 1, 1)], "the writes finish, then the process ends"


def test_a_bot_that_fails_to_run_writes_its_queues_and_exits_with_1_at_once(
    sigterm, stored, backoff, caplog
):
    _queue_one_of_each()

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(RuntimeError("setup_hook broke")), "token")

    assert stored.exits == [(1, 1, 1)], "a failed bot ends the process for a restart"
    assert backoff.seconds == [], "only a start Discord refused waits"
    assert _failures_logged(caplog, "RuntimeError") == [logging.ERROR]


def test_a_sigterm_while_a_failure_is_logged_never_interrupts_the_writes(
    sigterm, stored
):
    _queue_one_of_each()
    interrupted = []

    class StopWhileLogging(logging.Handler):
        def emit(self, record):
            try:
                _send_sigterm()
            except KeyboardInterrupt:
                interrupted.append(record.getMessage())

    handler = StopWhileLogging(level=logging.WARNING)
    logging.getLogger().addHandler(handler)
    try:
        with pytest.raises(ProcessEnded):
            bot_module.run(FailingBot(RuntimeError("setup_hook broke")), "token")
    finally:
        logging.getLogger().removeHandler(handler)

    assert interrupted == [], "the SIGTERM raised KeyboardInterrupt out of the log call"
    assert stored.exits == [(0, 1, 1)], "the stop was asked: 0, after the writes"


def test_a_failure_after_a_stop_was_asked_exits_with_0_and_only_warns(
    sigterm, stored, caplog
):
    _queue_one_of_each()

    with pytest.raises(ProcessEnded):
        bot_module.run(FailsWhileStoppingBot(), "token")

    assert stored.exits == [(0, 1, 1)], "a stop that was asked ends with 0"
    assert _failures_logged(caplog, "RuntimeError") == [logging.WARNING]


@pytest.mark.parametrize(
    "refusal", REFUSED_STARTS, ids=lambda error: type(error).__name__
)
def test_a_start_discord_refuses_waits_the_backoff_before_exiting_with_1(
    sigterm, stored, backoff, caplog, refusal
):
    _queue_one_of_each()
    exits_during_the_wait = []
    backoff.during = lambda: exits_during_the_wait.append(list(stored.exits))

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(refusal), "token")

    assert backoff.seconds == [DBConfigs.FATAL_START_BACKOFF_SECONDS]
    assert exits_during_the_wait == [[]], "the process waits before it exits"
    assert stored.exits == [(1, 1, 1)]
    assert _failures_logged(caplog, type(refusal).__name__) == [logging.CRITICAL]


@pytest.mark.parametrize(
    "refusal", REFUSED_STARTS, ids=lambda error: type(error).__name__
)
def test_a_refused_start_is_one_critical_console_line_the_deploy_check_finds(
    sigterm, stored, backoff, console, refusal
):
    """What `docker logs keiko-bot` shows, and what the deploy check looks for."""
    captured = console()

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(refusal), "token")

    out, err = captured.readouterr()
    assert "Logging error" not in err, err
    phrase = DBConfigs.FATAL_START_PHRASE
    lines = [line for line in (out + err).splitlines() if phrase in line]
    assert lines, f"no console line says {phrase!r}"
    assert len(lines) == 1 and "CRITICAL" in lines[0]
    assert lines[0].endswith(f"{phrase}: {type(refusal).__name__}: {refusal}")


def test_a_sigterm_during_the_fatal_start_backoff_exits_with_0_at_once(
    sigterm, stored, backoff
):
    _queue_one_of_each()

    def stop_during_the_wait():
        record_event("guild.joined", guild_id=2, returning=False)
        _send_sigterm()

    backoff.during = stop_during_the_wait

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(discord.PrivilegedIntentsRequired(None)), "token")

    assert stored.exits == [(0, 1, 1)], "0 at once, and nothing written after the wait"


def test_a_sigterm_during_the_write_after_the_backoff_lets_it_finish_and_exits_with_0(
    sigterm, stored, backoff, monkeypatch
):
    _queue_one_of_each()

    def logged_during_the_wait():
        record_event("guild.joined", guild_id=4, returning=False)
        debug_logs.record(debug_logs.build_document(level="INFO", message="waiting"))

    async def persist(batch):
        stored.events.extend(batch)
        if backoff.seconds:
            _sigterm_without_interrupting("during the write after the backoff")

    backoff.during = logged_during_the_wait
    monkeypatch.setattr(analytics_writer, "persist", persist)

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(discord.PrivilegedIntentsRequired(None)), "token")

    assert stored.exits == [(0, 2, 2)], "the write finishes, then the asked stop wins"


def test_a_bot_that_becomes_ready_says_so_once_on_the_console(sigterm, stored, console):
    """The deploy check waits for this line: it proves the bot logged in and
    received READY, which no amount of `running 0` does."""
    captured = console()

    bot_module.run(ReadyBot(), "token")

    out, err = captured.readouterr()
    phrase = DBConfigs.READY_PHRASE
    lines = [line for line in (out + err).splitlines() if phrase in line]
    assert lines, f"no console line says {phrase!r}"
    assert len(lines) == 1, "a reconnect does not announce the bot again"
    assert "INFO" in lines[0] and lines[0].endswith(phrase)


def test_what_is_logged_during_the_fatal_start_backoff_is_written_before_the_exit(
    sigterm, stored, backoff
):
    _queue_one_of_each()
    backoff.during = lambda: record_event("guild.joined", guild_id=3, returning=False)

    with pytest.raises(ProcessEnded):
        bot_module.run(FailingBot(discord.PrivilegedIntentsRequired(None)), "token")

    assert stored.exits == [(1, 2, 1)], "the event logged during the wait is written"


def test_the_ready_line_is_stored_once_and_never_posted_to_discord(
    sigterm, stored, discord_logs
):
    """The events cog already posts the startup message to the admin channel. The
    ready line is for the console, Loki and the deploy check, so it is logged
    inside a quiet trace: dropping `quiet=True` or the trace posts a second message."""
    from app.logger import StoredLogsHandler

    root = logging.getLogger()
    root.addHandler(discord_logs.handler)
    stored_logs = StoredLogsHandler(
        SimpleNamespace(**LOKI_CONFIG, DEBUG_LOGS_ENABLED=True, is_prod=lambda: False)
    )
    try:
        bot_module.run(ReadyBot(), "token")
    finally:
        root.removeHandler(discord_logs.handler)
        root.removeHandler(stored_logs)

    ready = [
        (log["level"], log["log_type"])
        for log in stored.logs
        if log["message"] == DBConfigs.READY_PHRASE
    ]
    assert discord_logs.sends == [], "the events cog posts the only startup message"
    assert ready == [("INFO", LogTypes.APPLICATION_STARTUP_TYPE)]


def _run_with_a_sigterm_at(bot, when):
    previous = sys.gettrace()
    sys.settrace(_sigterm_at_first_line(when))
    try:
        with pytest.raises(ProcessEnded):
            bot_module.run(bot, "token")
    except KeyboardInterrupt:
        pytest.fail("the SIGTERM escaped run as KeyboardInterrupt")
    finally:
        sys.settrace(previous)


def test_a_second_sigterm_inside_the_first_one_never_blocks_its_handler(
    sigterm, stored
):
    """A signal handler runs again when the next signal lands at any line it runs,
    the lines of what it calls included; one that holds a lock there, as
    `threading.Event.set` does, then waits forever on itself."""
    line = 0
    while True:
        line += 1
        for written in (stored.events, stored.logs, stored.exits):
            written.clear()
        _queue_one_of_each()
        bot = ReenteredBot(line)

        try:
            bot_module.run(bot, "token")
        except ProcessEnded:
            pass

        if bot.lines < line:
            break
        assert bot.handled, f"a second SIGTERM at line {line} of the handler blocked it"
        assert bot.closes >= 1
        assert stored.exits == [(0, 1, 1)]

    assert line > 3, "the second SIGTERM reached past the handler's own lines"


def test_a_sigterm_just_after_the_stop_handler_is_installed_still_writes(
    sigterm, stored
):
    """No window between installing the handler that closes the bot and the
    block that turns its KeyboardInterrupt into a clean stop."""
    _queue_one_of_each()
    before = signal.getsignal(signal.SIGTERM)

    _run_with_a_sigterm_at(
        SelfClosingBot(), lambda: signal.getsignal(signal.SIGTERM) is not before
    )

    assert stored.exits == [(0, 1, 1)]


def test_a_sigterm_just_after_the_bot_returns_still_writes(sigterm, stored):
    """No window between the bot returning and the handler that only records."""
    _queue_one_of_each()
    bot = SelfClosingBot()
    before = signal.getsignal(signal.SIGTERM)
    first_installed = []

    def just_returned():
        installed = signal.getsignal(signal.SIGTERM)
        if installed is not before and not first_installed:
            first_installed.append(installed)
        return bot.returned and installed is first_installed[0]

    _run_with_a_sigterm_at(bot, just_returned)

    assert stored.exits == [(0, 1, 1)]


async def test_unloading_the_analytics_cog_writes_both_queues(stored):
    from app.core.jobs import Analytics

    _queue_one_of_each()

    await Analytics.cog_unload(flushing_cog(None))

    assert len(stored.events) == 1 and len(stored.logs) == 1
    assert stored.exits == []


async def test_unloading_the_analytics_cog_uploads_the_hour_under_way(
    stored, tmp_path, monkeypatch
):
    """A stop ships the hour it cuts short: its lines reach R2 under that hour's key
    right away, instead of waiting for the next process to finish the hour."""
    from app.core.jobs import Analytics
    from app.integrations import r2
    from app.logger import HourlyLogFiles

    bucket = FakeS3.install(monkeypatch)
    files = HourlyLogFiles(tmp_path / "logs")
    root = logging.getLogger()
    root.addHandler(files)
    try:
        logging.getLogger("app.test").info("the last line before the stop")
        await Analytics.cog_unload(flushing_cog(None))
    finally:
        root.removeHandler(files)
        files.close()

    (key,) = bucket.keys()
    (line,) = [
        json.loads(text) for text in gzip.decompress(bucket.body(key)).splitlines()
    ]
    logged = datetime.fromisoformat(line["ts"])
    assert line["message"] == "the last line before the stop"
    assert key == r2.log_key(logged.replace(minute=0, second=0, microsecond=0))
    assert bucket.metadata(key) == {"records": "1"}


class Tally:
    """A tally whose writer keeps each bulk, its first write taking `seconds`."""

    def __init__(self, seconds=0.0):
        self.bulks = []
        self.seconds = seconds
        self.writing = asyncio.Event()
        self.counts = tallies.Tallies("stop", self.write)

    async def write(self, bulk):
        self.writing.set()
        if self.seconds and not self.bulks:
            await asyncio.sleep(self.seconds)
        self.bulks.append(list(bulk))

    def written(self):
        return sorted(key for bulk in self.bulks for key, _counts in bulk)


async def test_unloading_a_tallies_loop_lets_its_write_end_then_writes_what_is_held():
    """The loop a command's tallies flush on writes on the bot's loop; closing the bot
    unloads its cog, which lets the write under way end, for a bounded time, before the
    last flush."""
    tally = Tally(seconds=0.3)
    tally.counts.add(("1", "1"), {"messages": 1})
    under_way = asyncio.ensure_future(tally.counts.flush())
    await tally.writing.wait()
    tally.counts.add(("1", "2"), {"messages": 1})
    loop = tallies.TalliesFlush(SimpleNamespace(), tally.counts)
    loop.flush_tallies.get_task = lambda: under_way

    await loop.cog_unload()

    assert under_way.done() and not under_way.cancelled()
    assert tally.written() == [("1", "1"), ("1", "2")]


def test_a_sigterm_writes_what_every_tally_holds_before_the_process_ends(
    sigterm, stored
):
    tally = Tally()
    tally.counts.add(("1", "1"), {"messages": 2})

    with pytest.raises(ProcessEnded):
        bot_module.run(RunningBot(), "token")

    assert tally.bulks == [[(("1", "1"), {"messages": 2})]]
    assert stored.exits == [(0, 0, 0)]


def test_a_sigterm_before_the_loop_exists_stops_the_way_ctrl_c_does():
    starting = discord.Client(intents=discord.Intents.none())

    with pytest.raises(KeyboardInterrupt):
        bot_module.stop(starting)


@pytest.fixture
def forget_the_pool(monkeypatch):
    """Each test installs its own pool; none is left for the stop of a later test."""
    monkeypatch.setattr(threads, "_POOL", None)


def thread_name():
    return threading.current_thread().name


def run(coroutine):
    """`asyncio.run`, on a loop of its own that leaves the suite's loop alone."""
    with asyncio.Runner(loop_factory=asyncio.new_event_loop) as runner:
        return runner.run(coroutine)


@pytest.mark.usefixtures("forget_the_pool")
def test_a_blocking_call_runs_on_keikos_own_pool():
    """Blocking calls run on Keiko's own pool of threads, and a stop never waits for one.

    `asyncio.to_thread` hands its call to the loop's default executor. asyncio creates that
    pool lazily with `min(32, cpus + 4)` threads, five on the 1 vCPU the bot runs on, and the
    Twitch waits sleep in them for up to 30 seconds: two lives at once left three threads for
    every Mongo read, Redis call and DNS lookup of the whole bot. And when the loop closes,
    `asyncio.run` joins that pool for up to five minutes, so one call stuck in a thread held a
    SIGTERM past Docker's 30 second grace, and the queues `run` writes after the
    loop never reached Mongo.

    Guaranteed: from the moment the bot sets itself up, before any cog loads, every blocking
    call handed over through `app.core.threads.to_thread` runs on a pool of
    `Dependencies.BLOCKING_IO_THREADS` threads named `keiko-io`, and the loop's own work
    (host name lookups, TLS handshakes) on a pool of its own named `keiko-loop`; and
    closing the loop drops the calls still queued and waits for none under way. Every test
    runs its own loop and closes it the way `asyncio.run` does inside discord.py's `Bot.run`.
    """

    async def main():
        threads.install()
        return await threads.to_thread(thread_name)

    assert run(main()).startswith("keiko-io")


@pytest.mark.usefixtures("forget_the_pool")
def test_the_loops_own_work_runs_apart_from_keikos_pool():
    async def main():
        threads.install()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, thread_name)

    assert run(main()).startswith("keiko-loop")


@pytest.mark.usefixtures("forget_the_pool")
def test_a_loop_keiko_never_set_up_hands_its_calls_to_its_default_executor():
    async def installed():
        threads.install()

    async def main():
        return await threads.to_thread(thread_name)

    run(installed())

    assert not run(main()).startswith("keiko")


@pytest.mark.usefixtures("forget_the_pool")
def test_the_pool_runs_as_many_calls_at_once_as_it_has_threads():
    started = []
    release = threading.Event()

    def call():
        started.append(thread_name())
        release.wait(5)

    async def main():
        threads.install()
        calls = [
            asyncio.ensure_future(threads.to_thread(call))
            for _ in range(Dependencies.BLOCKING_IO_THREADS + 3)
        ]
        await asyncio.sleep(0.3)
        running = len(started)
        release.set()
        await asyncio.gather(*calls)
        return running

    assert run(main()) == Dependencies.BLOCKING_IO_THREADS


@pytest.mark.usefixtures("forget_the_pool")
def test_closing_the_loop_never_waits_for_a_call_under_way():
    released = threading.Event()

    async def main():
        threads.install()
        asyncio.ensure_future(threads.to_thread(released.wait, 30))
        await asyncio.sleep(0.05)

    started = time.monotonic()
    try:
        run(main())
        elapsed = time.monotonic() - started
    finally:
        released.set()

    assert elapsed < 2, f"closing the loop waited {elapsed:.1f}s for a stuck call"


@pytest.mark.usefixtures("forget_the_pool")
def test_closing_the_loop_drops_the_calls_still_queued():
    released = threading.Event()
    ran = []

    async def main():
        threads.install()
        for _ in range(Dependencies.BLOCKING_IO_THREADS):
            asyncio.ensure_future(threads.to_thread(released.wait, 30))
        asyncio.ensure_future(threads.to_thread(ran.append, "queued"))
        await asyncio.sleep(0.05)

    try:
        run(main())
    finally:
        released.set()
    time.sleep(0.2)

    assert ran == [], "a call that never started is not started after the stop"


def keiko():
    return DiscordBot(
        SimpleNamespace(
            PREFIX="ke!",
            APPLICATION_ID=1,
            OWNER_ID=2,
            STATUS=discord.Status.online,
            ACTIVITY=discord.ActivityType.playing,
            DESCRIPTION="Keiko",
            WEBHOOK_URL="https://keiko.test/v1/webhooks",
            NOTION_TOKEN="token",
            NOTION_DATABASE_ID="database",
            NOTION_ENABLED=False,
            YOUTUBE_API_KEY="key",
            REMINDER_APPLICATION_ID="1",
            REMINDER_API_KEY="api-key",
        )
    )


@pytest.mark.usefixtures("forget_the_pool")
def test_the_bot_installs_the_pool_before_any_cog_loads(monkeypatch):
    seen = []

    async def load(bot, mode, cogs, sync=False):
        seen.append(await threads.to_thread(thread_name))

    async def no_translator(translator):
        return None

    monkeypatch.setattr(importlib.import_module("app.bot"), "cogs_manager", load)
    bot = keiko()
    monkeypatch.setattr(bot.tree, "set_translator", no_translator)

    run(bot.setup_hook())
    logger.delivery().close()

    assert len(seen) == 1 and seen[0].startswith("keiko-io")


def changes_while_open(deps, monkeypatch, seconds):
    """Every change is written `seconds` after it began, and refused once the client
    closed, as a closed pymongo client refuses it."""
    insert = deps.data.events_changes.insert

    async def slow_insert(document):
        await asyncio.sleep(seconds)
        if deps.data.client.closed:
            raise RuntimeError("the client is closed")
        await insert(document)

    monkeypatch.setattr(deps.data.events_changes, "insert", slow_insert)


def stored_changes(deps):
    return sorted(
        change["type"] for change in deps.mongo_client.events.changes.find({})
    )


@pytest.mark.usefixtures("forget_the_pool")
def test_closing_the_bot_writes_the_pool_call_and_the_change_under_way(
    deps, monkeypatch
):
    """Broke as: `DiscordBot.close` closed the Mongo client while a pool call and a
    change written on the loop were still under way, and both were lost.

    Guaranteed: closing the bot lets the pool calls under way end, for up to
    `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS`, and the changes the loop is writing
    reach Mongo before the client closes."""
    changes_while_open(deps, monkeypatch, 0.2)
    started = threading.Event()

    def pause_from_a_thread():
        started.set()
        time.sleep(0.1)
        analytics.record("feature.paused", guild_id="1", cog="block_links")

    async def main():
        threads.install()
        data_layer.bind_loop(asyncio.get_running_loop())
        bot = keiko()
        on_the_pool = asyncio.ensure_future(threads.to_thread(pause_from_a_thread))
        await asyncio.get_running_loop().run_in_executor(None, started.wait, 2)
        analytics.record("feature.unpaused", guild_id="1", cog="block_links")
        await bot.close()
        await on_the_pool

    run(main())

    assert stored_changes(deps) == ["feature.paused", "feature.unpaused"]
    assert deps.data.client.closed


def test_the_final_writes_read_on_their_own_loop(deps, monkeypatch, stored):
    """Broke as: the writes `run` makes once the bot's loop is gone installed a new
    client, but a thread job still read through the dead loop the old one lived on.

    Guaranteed: the final writes bind their own loop, so a thread job's read reaches
    the client installed for it."""
    import app

    dead = asyncio.new_event_loop()
    data_layer.bind_loop(dead)
    dead.close()
    read_on, final = [], []

    async def find_settings(guild_id):
        read_on.append(asyncio.get_running_loop())
        return {"guild_id": guild_id}

    async def flush_reading_from_a_thread():
        final.append(asyncio.get_running_loop())
        await asyncio.to_thread(lambda: wait(data().guild_settings.find_settings("1")))

    monkeypatch.setattr(app, "reconnect_data", lambda: None)
    monkeypatch.setattr(deps.data.guild_settings, "find_settings", find_settings)
    monkeypatch.setattr(analytics, "flush", flush_reading_from_a_thread)

    bot_module.write_queues()

    assert read_on == final, "the thread job read through the dead loop"
