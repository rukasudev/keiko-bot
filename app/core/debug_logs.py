"""Debug logs: the hot window of "why did it break?", pushed to Grafana Cloud Loki and
searchable there for 14 days.

This is the fourth kind of signal in docs/analytics.md: operational lives in
Prometheus, product analytics in `events.activity`, `events.interactions` and the
`analytics` database, changes in `events.changes`, and debug lines in Loki, in the
hourly files on disk and in R2 (`HourlyLogFiles`, `app/logger.py`), and on stdout.

Deliberately NOT `analytics.record`: that path validates against the catalog and
`sanitize_props` strips free text, which is exactly what a log message and a
traceback are. Same rails, a bounded queue, and a separate destination, so neither
contract has to bend for the other.

Pushes leave on a writer task of the bot's loop, not on a timer and not in `emit`.
`logging` runs on whatever thread called it, and a push is an HTTP round trip, so
pushing inside `emit` would put one in front of every log call in `app/`. Recording a
line wakes the writer, so a line on a quiet bot is pushed at once, and the writer
takes whatever else is already queued into the same request, up to
`DEBUG_LOGS_FLUSH_BATCH` lines. A push Loki refuses for a while (429, a 5xx, the
network) keeps its lines and waits `Observability.LOKI_BACKOFF_SECONDS`, doubling up
to the longest, while the queue holds the new ones; a push Loki refuses for good
(another 4xx) drops its lines and counts them by status. Without the Loki parameters
nothing is pushed: stdout and the hourly files keep the lines.

Two invariants the tests pin:

- Recording a log never blocks, never raises, and never grows without bound.
- Pushing a log never logs. The sink runs underneath `logging`, so a warning about a
  failed push would be recorded, fail, and warn again. Failures go to stderr via
  `report_flush_failure` and to the counters of `stats()`, and a record that cannot
  even be built goes out through `logging.Handler.handleError`.
"""

import asyncio
import json
import queue
import sys
import time
from datetime import datetime, timezone
from typing import Any

import requests

from app.config import app_version
from app.constants import Commands as constants
from app.constants import Observability
from app.core import metrics
from app.core.threads import to_thread
from app.core.trace import current_trace
from app.integrations import loki

SCHEMA_VERSION = 1

ENTRY_METADATA = (
    "trace_id",
    "session_id",
    "guild_id",
    "user_id",
    "feature",
    "log_type",
    "app_version",
)

_QUEUE: "queue.Queue[dict[str, Any]]" = queue.Queue(
    maxsize=constants.DEBUG_LOGS_QUEUE_MAXSIZE
)
_HELD: list[dict[str, Any]] = []
_ENABLED = True
_ENVIRONMENT = "dev"
_LOKI: loki.Settings | None = None
_STATS: dict[str, int] = {
    "recorded": 0,
    "dropped": 0,
    "pushed": 0,
    "rejected": 0,
    "failed": 0,
    "files_uploaded": 0,
    "files_failed": 0,
}
_REJECTED: dict[str, int] = {}
_MOMENTS: dict[str, datetime | None] = {"pushed": None, "uploaded": None}
_RETRY: dict[str, float] = {"at": 0.0, "waited": 0.0}
_LOST: list[list[int]] = [[0, 0] for _ in range(Observability.DROPS_WINDOW_MINUTES)]
_writer: "_Writer | None" = None


def configure(config: Any) -> None:
    global _ENABLED, _ENVIRONMENT, _LOKI
    _ENABLED = bool(getattr(config, "DEBUG_LOGS_ENABLED", True))
    _ENVIRONMENT = "prod" if getattr(config, "is_prod", bool)() else "dev"
    _LOKI = loki.settings(config)


def is_enabled() -> bool:
    return _ENABLED


def stats() -> dict[str, Any]:
    """What the sink did since the process started: lines recorded, dropped, pushed,
    refused and held, the lines lost in the last hour, and the last push and upload."""
    return {
        **_STATS,
        "queue_depth": _QUEUE.qsize(),
        "held": len(_HELD),
        "rejected_by_reason": dict(_REJECTED),
        "dropped_last_hour": dropped_last_hour(),
        "last_success_at": _MOMENTS["pushed"],
        "last_upload_at": _MOMENTS["uploaded"],
    }


def dropped_last_hour() -> int:
    """The lines that will never reach Loki, lost in the last
    `Observability.DROPS_WINDOW_MINUTES` minutes."""
    minute = int(time.time() // 60)
    window = Observability.DROPS_WINDOW_MINUTES
    return sum(count for stamp, count in _LOST if minute - stamp < window)


def record(document: dict[str, Any]) -> bool:
    """Queue one already-built log document. Returns False when it was dropped."""
    if not _ENABLED:
        return False

    try:
        _QUEUE.put_nowait(document)
    except queue.Full:
        _STATS["dropped"] += 1
        _count_lost(1)
        return False

    _STATS["recorded"] += 1
    _wake_the_writer()
    return True


def _count_lost(lines: int) -> None:
    minute = int(time.time() // 60)
    slot = _LOST[minute % len(_LOST)]
    if slot[0] != minute:
        slot[0], slot[1] = minute, 0
    slot[1] += lines


def build_document(
    *,
    level: str,
    message: str,
    log_type: str | None = None,
    module: str | None = None,
    function: str | None = None,
    line: int | None = None,
    traceback_text: str | None = None,
    guild_id: Any | None = None,
    user_id: Any | None = None,
    interaction_id: Any | None = None,
    channel_id: Any | None = None,
    ts: datetime | None = None,
    error: str | None = None,
    signature: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    """One log line as a document, correlated to the trace that produced it; an error
    also carries its card's title, signature and subject.

    `session_id` is what makes this worth querying: filtering by it returns the
    whole timeline of a single interaction instead of one line out of context.
    """
    trace = current_trace()

    return {
        "v": SCHEMA_VERSION,
        "ts": ts or datetime.now(timezone.utc),
        "level": level,
        "message": clip_tail(message, constants.DEBUG_LOGS_MESSAGE_MAX_LENGTH),
        "log_type": log_type,
        "guild_id": _as_id(guild_id) or (trace.guild_id if trace else None),
        "user_id": _as_id(user_id) or (trace.user_id if trace else None),
        "interaction_id": _as_id(interaction_id),
        "channel_id": _as_id(channel_id),
        "feature": trace.feature if trace else None,
        "source": trace.source if trace else None,
        "session_id": trace.session_id if trace else None,
        "trace_id": trace.id if trace else None,
        "module": module,
        "function": function,
        "line": line,
        "traceback": clip_tail(
            traceback_text, constants.DEBUG_LOGS_TRACEBACK_MAX_LENGTH
        ),
        "env": _ENVIRONMENT,
        "app_version": app_version(),
        "error": error,
        "signature": signature,
        "subject": subject,
    }


def _as_id(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


ELLIPSIS = "…\n"


def clip_tail(value: str | None, limit: int) -> str | None:
    """Keep the end: the last frames of a traceback are what explain it.

    The counterpart is `logger.clip_head`, which keeps the beginning because an
    embed is identified by its first line. The marker counts against the limit,
    so the result never exceeds it.
    """
    if not value:
        return None

    if len(value) <= limit:
        return value
    return ELLIPSIS + value[-(limit - len(ELLIPSIS)) :]


def line_of(document: dict[str, Any]) -> str:
    """A document as the one JSON line Loki and the hourly files hold: no `_id`, the
    time in ISO-8601."""
    fields = {key: value for key, value in document.items() if key != "_id"}
    if isinstance(fields.get("ts"), datetime):
        fields["ts"] = fields["ts"].isoformat()
    return json.dumps(fields, ensure_ascii=False, default=str)


def entry_of(document: dict[str, Any]) -> loki.Entry:
    """A document as a Loki entry: its stream's labels, and the ids an investigation
    filters by as metadata."""
    labels = {
        "app": Observability.LOKI_APP_LABEL,
        "env": document.get("env") or _ENVIRONMENT,
    }
    for name in ("level", "source"):
        if document.get(name):
            labels[name] = str(document[name])

    return loki.Entry(
        labels=labels,
        ts=document.get("ts") or datetime.now(timezone.utc),
        line=line_of(document),
        metadata={
            name: str(document[name])
            for name in ENTRY_METADATA
            if document.get(name) not in (None, "")
        },
    )


def drain(limit: int = constants.DEBUG_LOGS_FLUSH_BATCH) -> list[dict[str, Any]]:
    batch: list[dict[str, Any]] = []
    while len(batch) < limit:
        try:
            batch.append(_QUEUE.get_nowait())
        except queue.Empty:
            break
    return batch


DELIVERY_WORDS: dict[str, str] = {
    "loki_push": "Loki push",
    "r2_upload": "R2 upload",
    "log_card": "log card",
}


def report_flush_failure(error: Exception, part: str = "loki_push") -> None:
    """Where a failed push, upload or log card is reported, and why it is not the
    logger.

    This module drains the logger. A `logger.warn` here would be recorded by
    StoredLogsHandler, queued, fail on the same broken connection, and warn
    again. stderr is outside the logging tree, so it cannot feed itself; the count
    goes to `keiko_log_delivery_failures_total`, by the part that failed.

    It is the default of `flush` rather than something a caller passes, because
    an invariant that depends on every caller remembering it is not an
    invariant.
    """
    metrics.record_log_delivery_failure(part)
    print(
        f"[keiko] {DELIVERY_WORDS.get(part, 'log delivery')} failed: "
        f"{type(error).__name__}: {error}",
        file=sys.stderr,
    )


def retry_in() -> float | None:
    """Seconds until the lines Loki held back are pushed again, None when none wait."""
    if not _HELD:
        return None
    return max(0.0, _RETRY["at"] - time.monotonic())


async def flush(on_error=report_flush_failure) -> int:
    """Push what is held and queued to Loki, a bounded number of batches at a time,
    unless Loki asked to wait; answers how many lines left the queue for good."""
    settled = 0
    for _ in range(constants.DEBUG_LOGS_FLUSH_MAX_BATCHES):
        if _HELD and time.monotonic() < _RETRY["at"]:
            break

        batch = _take()
        if not batch:
            break

        written = await _write(batch, on_error=on_error)
        if not written:
            break
        settled += written

    return settled


def _take() -> list[dict[str, Any]]:
    limit = constants.DEBUG_LOGS_FLUSH_BATCH
    batch = _HELD[:limit]
    del _HELD[:limit]
    return batch + drain(limit - len(batch))


async def _write(batch: list[dict[str, Any]], on_error=None) -> int:
    report = on_error or report_flush_failure
    stack = _LOKI
    if not batch or stack is None:
        return len(batch)

    try:
        status = await to_thread(loki.push, stack, [entry_of(item) for item in batch])
    except (requests.RequestException, OSError) as error:
        return _hold_back(batch, error, report)
    except Exception as error:  # noqa: BLE001 - reported out of band, never logged
        _STATS["failed"] += len(batch)
        _count_lost(len(batch))
        report(error)
        return len(batch)

    if status < 300:
        _STATS["pushed"] += len(batch)
        _MOMENTS["pushed"] = datetime.now(timezone.utc)
        _RETRY.update(at=0.0, waited=0.0)
        return len(batch)

    if status == 429 or status >= 500:
        return _hold_back(batch, ConnectionError(f"Loki answered {status}"), report)

    _STATS["rejected"] += len(batch)
    _REJECTED[str(status)] = _REJECTED.get(str(status), 0) + len(batch)
    _count_lost(len(batch))
    report(ValueError(f"Loki refused {len(batch)} line(s) with {status}"))
    return len(batch)


def _hold_back(batch: list[dict[str, Any]], error: Exception, report) -> int:
    first, longest = Observability.LOKI_BACKOFF_SECONDS
    waited = min(longest, _RETRY["waited"] * 2) if _RETRY["waited"] else first
    _RETRY.update(at=time.monotonic() + waited, waited=waited)
    _HELD[:0] = batch
    _STATS["failed"] += len(batch)
    report(error)
    return 0


def count_uploads(uploaded: int, failed: bool) -> None:
    """Count a pass of the hourly files' upload: the files it stored, and whether one
    failed."""
    _STATS["files_uploaded"] += uploaded
    if failed:
        _STATS["files_failed"] += 1
    if uploaded:
        _MOMENTS["uploaded"] = datetime.now(timezone.utc)


class _Writer:
    """Pushes the queue to Loki as records arrive, on the bot's loop.

    Woken by every record, from any thread, it pushes the first line at once and
    whatever is queued with it as one batch: no latency when the bot is quiet,
    and batching exactly when there is enough traffic to need it. Lines Loki held
    back wake it again once the wait is over.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.woken = asyncio.Event()
        self.stopping = False
        self.timer: asyncio.TimerHandle | None = None

    def start(self) -> "_Writer":
        self.task = self.loop.create_task(self._run())
        return self

    def wake(self) -> None:
        try:
            self.loop.call_soon_threadsafe(self.woken.set)
        except RuntimeError:
            pass

    def stop_waiting(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    async def _run(self) -> None:
        while True:
            await self.woken.wait()
            self.woken.clear()
            while await flush():
                pass

            if self.stopping:
                return

            self.stop_waiting()
            waiting = retry_in()
            if waiting is not None:
                self.timer = self.loop.call_later(waiting, self.woken.set)


def _wake_the_writer() -> None:
    writer = _writer
    if writer is not None:
        writer.wake()


def start_writer() -> None:
    """Start the writer on the running loop, once the data layer is installed. Never
    started by the test suite, which drives `flush` directly so assertions stay
    deterministic."""
    global _writer
    if _writer is None or _writer.task.done():
        _writer = _Writer(asyncio.get_running_loop()).start()
        _writer.wake()


async def stop_writer(timeout: float = 2.0) -> None:
    """Let the writer push what is queued, for up to `timeout` seconds, and stop it."""
    global _writer
    writer, _writer = _writer, None
    if writer is None:
        return

    writer.stopping = True
    writer.stop_waiting()
    writer.woken.set()
    done, _pending = await asyncio.wait({writer.task}, timeout=timeout)
    if not done:
        writer.task.cancel()


def writer_running() -> bool:
    return _writer is not None and not _writer.task.done()


def reset() -> None:
    """Test hook: forget queued and held lines, the writer, Loki and the counters."""
    global _ENABLED, _LOKI, _writer
    _writer = None
    drain(limit=constants.DEBUG_LOGS_QUEUE_MAXSIZE)
    _HELD.clear()
    _ENABLED = True
    _LOKI = None
    for key in _STATS:
        _STATS[key] = 0
    _REJECTED.clear()
    _MOMENTS.update(pushed=None, uploaded=None)
    _RETRY.update(at=0.0, waited=0.0)
    for slot in _LOST:
        slot[0], slot[1] = 0, 0
