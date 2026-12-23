import asyncio
import logging
import os
import sys
import time
import traceback
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Any

import discord

from app.config import AppConfig
from app.constants import Commands as constants_commands
from app.constants import DiscordLimits as limits
from app.constants import LogChannels as channels
from app.constants import LogTypes as constants
from app.constants import Observability
from app.core import debug_logs, flows
from app.core import journey as journey_service
from app.core import trace as trace_service
from app.core.utils import format_traceback_message

logger = logging.getLogger()
logger.setLevel(logging.INFO)

logging.getLogger("discord.gateway").setLevel(logging.WARNING)
logging.getLogger("discord.client").setLevel(logging.WARNING)
logging.getLogger("httpx").disabled = True
logging.getLogger("werkzeug").setLevel(logging.ERROR)
logging.getLogger("urllib3").setLevel(logging.INFO)


class HourlyLogFiles(logging.Handler):
    """Writes every record as one JSON line to the file of its UTC hour, so each hour
    that ends is one file to keep: `logs_archive.ship_log_files` folds it, uploads it
    to R2 and deletes it once old."""

    def __init__(self, directory: Path) -> None:
        super().__init__(level=logging.INFO)
        self.directory = directory
        self.hour: datetime | None = None
        self.stream: IO[str] | None = None
        directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def file_name(hour: datetime) -> str:
        """The name of the file that holds the lines of `hour`."""
        return f"{hour.strftime(Observability.LOG_FILE_STEM)}.jsonl"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            document = debug_logs.build_document(**record_fields(record))
            hour = document["ts"].replace(minute=0, second=0, microsecond=0)
            stream = self.stream if hour == self.hour else None
            if stream is None:
                stream = self._open(hour)
            stream.write(debug_logs.line_of(document) + "\n")
            stream.flush()
        except Exception:
            self.handleError(record)

    def close_hours_before(self, moment: datetime) -> None:
        """Close the open file when its hour began before `moment`, to be shipped."""
        self.acquire()
        try:
            if self.hour is not None and self.hour < moment:
                self._close_stream()
        finally:
            self.release()

    def close(self) -> None:
        self.acquire()
        try:
            self._close_stream()
        finally:
            self.release()
        super().close()

    def _open(self, hour: datetime) -> IO[str]:
        self._close_stream()
        self.directory.mkdir(parents=True, exist_ok=True)
        stream = open(self.directory / self.file_name(hour), "a", encoding="utf-8")
        self.stream, self.hour = stream, hour
        return stream

    def _close_stream(self) -> None:
        if self.stream is not None:
            self.stream.close()
        self.stream = None
        self.hour = None


def hourly_files() -> HourlyLogFiles | None:
    """The hourly files handler the process installed, or None."""
    return next(
        (handler for handler in logger.handlers if isinstance(handler, HourlyLogFiles)),
        None,
    )


class OptionalGuildIDFormatter(logging.Formatter):
    def format(self, record):
        format_str = "[%(levelname)s] %(asctime)s"

        interaction = getattr(record, "interaction", None)
        guild_id = getattr(record, "guild_id", None)

        if interaction:
            format_str += f" (interaction_id: {interaction.id})"
        elif guild_id:
            format_str += f" (guild_id: {guild_id})"

        format_str += " - %(message)s"

        self._style = logging.PercentStyle(format_str)
        return super().format(record)


def add_handler(handler):
    log_formatter = OptionalGuildIDFormatter(datefmt="%Y-%m-%d %H:%M:%S")
    handler.setFormatter(log_formatter)
    logger.addHandler(handler)


RESERVED_LOG_PARAMS = {"exc_info", "stack_info", "stacklevel"}


def build_extra_params(**kwargs):
    return {
        key: value
        for key, value in kwargs.items()
        if value and key not in RESERVED_LOG_PARAMS
    }


def log(level, message, **kwargs):
    """Log `message` at `level`, the record naming the module, function and line that
    called this, or `stacklevel` frames above it."""
    extra = build_extra_params(**kwargs)
    reserved = {key: kwargs[key] for key in RESERVED_LOG_PARAMS if key in kwargs}
    reserved["stacklevel"] = reserved.get("stacklevel", 1) + 1
    level(message, extra=extra, **reserved)


def info(message, **kwargs):
    """Log `message` as INFO, from the caller's line."""
    log(logger.info, message, stacklevel=kwargs.pop("stacklevel", 1) + 1, **kwargs)


def warn(message, **kwargs):
    """Log `message` as WARNING, from the caller's line."""
    log(logger.warning, message, stacklevel=kwargs.pop("stacklevel", 1) + 1, **kwargs)


def error(message, **kwargs):
    """Log `message` as ERROR, from the caller's line."""
    log(logger.error, message, stacklevel=kwargs.pop("stacklevel", 1) + 1, **kwargs)


CONTEXT_IDENTITY_KEYS = ("guild_id", "user_id", "channel_id")


def record_identity(record: logging.LogRecord) -> dict:
    """The ids a log record carries, from whichever source supplied them.

    A record gets them three ways — an `interaction`, an `ErrorContext` (a
    listener's or a fan-out's, `app/core/trace.py`), or a bare `guild_id` — and
    every handler needs the same answer. Keeping the knowledge here means a new
    field on `ErrorContext` reaches the log cards and the line Loki keeps
    together, instead of one of them quietly falling behind.
    """
    identity = {
        key: None for key in ("guild_id", "user_id", "channel_id", "interaction_id")
    }

    guild_id = getattr(record, "guild_id", None)
    if guild_id:
        identity["guild_id"] = str(guild_id)

    context = getattr(record, "context", None)
    if context is not None:
        values = context.to_dict() if hasattr(context, "to_dict") else context
        if isinstance(values, dict):
            for key in CONTEXT_IDENTITY_KEYS:
                if values.get(key):
                    identity[key] = str(values[key])

    interaction = getattr(record, "interaction", None)
    if interaction is not None:
        if getattr(interaction, "id", None) is not None:
            identity["interaction_id"] = str(interaction.id)
        for attribute, key in (
            ("guild", "guild_id"),
            ("user", "user_id"),
            ("channel", "channel_id"),
        ):
            value = getattr(interaction, attribute, None)
            if value is not None and getattr(value, "id", None) is not None:
                identity[key] = str(value.id)

    return identity


NOISE_MARKERS = (
    "We are being rate limited.",
    "WebSocket closed with 1000",
)


def is_noise(record: logging.LogRecord) -> bool:
    """Records that describe the network, not the work.

    Shared by the folding handler and the Discord one: a rate-limit retry has no
    business becoming a line of somebody's command timeline either.
    """
    if record.levelno == logging.ERROR and record.exc_info:
        if NOISE_MARKERS[1] in str(record.exc_info[1]):
            return True
    return any(marker in record.getMessage() for marker in NOISE_MARKERS)


KEIKO_PACKAGE_ROOT = os.path.dirname(os.path.abspath(__file__))
KEIKO_LOGGER_NAMES = ("root", "app")


def is_foreign(record: logging.LogRecord) -> bool:
    """A record a library wrote about itself, not about Keiko's work.

    The handlers hang off the root logger, so every library writes into them.
    That is right for the hourly files and Loki, and wrong for the admin
    channels: a port scanner hitting the webhook port put 984 embeds in one.
    Judged by origin rather than logger name, which is easy to get wrong.
    """
    name = record.name
    if name in KEIKO_LOGGER_NAMES or any(
        name.startswith(f"{prefix}.") for prefix in KEIKO_LOGGER_NAMES
    ):
        return False

    return not os.path.abspath(record.pathname).startswith(KEIKO_PACKAGE_ROOT)


class TraceFoldingHandler(logging.Handler):
    """Turns log records into timeline lines, for whoever renders the trace.

    This used to live inside DiscordLogsHandler, which made the timeline depend
    on the admin cog being loaded: a boot that failed before the cogs had no
    timeline at all, which is exactly the run worth reading. Folding belongs to
    the bus, so it is installed with the other handlers at startup.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setLevel(logging.INFO)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if is_noise(record):
                return

            trace_service.add_line(
                record.getMessage(),
                record.levelno,
                log_type=getattr(record, "log_type", None),
                guild_id=record_identity(record)["guild_id"],
            )
        except Exception:
            self.handleError(record)


class StoredLogsHandler(logging.Handler):
    """Hands every log record to the Loki sink, `debug_logs`, where it is searchable
    for 14 days.

    Installed at process start rather than with the cogs, so the records that
    explain a failed boot — the ones the Discord handler can never see, because
    it is created by a cog that a failed boot never loads — are kept too.

    Nothing here may call `logger.*`: this runs underneath logging, so a warning
    about a failed push would be recorded, fail, and warn again. Failures go to
    `sys.stderr` via `handleError`, which is what that hook exists for.
    """

    def __init__(self, config=None):
        super().__init__()
        self.setLevel(logging.INFO)
        if config is not None:
            debug_logs.configure(config)
        logger.addHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            document = debug_logs.build_document(**record_fields(record))
            debug_logs.record(document)
        except Exception:
            self.handleError(record)


def record_fields(record: logging.LogRecord) -> dict:
    """What a log document holds of `record`: its time, level, message, the code that
    logged it, the whole traceback, unlike the Discord embed which has to truncate,
    and its ids."""
    fields = {
        "ts": datetime.fromtimestamp(record.created, timezone.utc),
        "level": record.levelname,
        "message": record.getMessage(),
        "log_type": getattr(record, "log_type", None),
        "module": record.filename,
        "function": record.funcName,
        "line": record.lineno,
        "traceback_text": (
            "".join(traceback.format_exception(*record.exc_info))
            if record.exc_info
            else None
        ),
    }
    fields.update(record_identity(record))
    fields.update(error_fields(record))
    return fields


def error_fields(record: logging.LogRecord) -> dict:
    """What the card of an error record says it is: its title, its signature and what
    hit it, so the log reader groups and names errors as the error cards do; nothing
    for a record under ERROR, or one whose card cannot be read."""
    if record.levelno < logging.ERROR:
        return {}

    try:
        facts = error_facts(record, "")
    except Exception:
        return {}
    return {key: facts[key] for key in ("error", "signature", "subject")}


def clip_head(text: str, limit: int) -> str:
    """Keep the beginning: the first line is what identifies a failure."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


class LoggerHooks:
    def __init__(
        self, config: AppConfig, file_logs: bool = False, console_logs: bool = True
    ):
        self.config = config
        self.console_logs = console_logs
        self.file_logs = file_logs

    def start(self) -> None:
        logger.addHandler(TraceFoldingHandler())
        StoredLogsHandler(self.config)

        if self.file_logs:
            logger.addHandler(HourlyLogFiles(Path(Observability.LOGS_DIRECTORY)))

        if self.console_logs:
            console_handler = logging.StreamHandler(sys.stdout)
            add_handler(console_handler)

            discord.utils.setup_logging(
                handler=console_handler,
                level=self.get_application_log_level(),
            )

    def get_application_log_level(self):
        if self.config.is_debug():
            return logging.DEBUG

        return logging.INFO


@dataclass
class PendingErrors:
    """The error messages of one person in one feature, waiting for them to carry on."""

    seen: float
    messages: list = field(default_factory=list)
    recovered: bool = False


@dataclass
class ErrorPost:
    """The card of one error signature, kept to edit while the error repeats."""

    seen: Any
    posted_at: float
    message: Any = None
    dirty: bool = False
    sending: bool = False
    waiting: list[PendingErrors] = field(default_factory=list)


@dataclass
class DayPost:
    """The card of one UTC day's commands and its thread, when it was drawn and the
    page it is on."""

    day: date
    message: Any = None
    thread: Any = None
    dirty: bool = False
    edited_at: float = 0.0
    page: int = 1
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass
class FlowPost:
    """The card of one flow in its day's thread: what it tells, whether something new
    is still to draw, when it was last drawn and how long it waits for the next."""

    flow: Any
    day: DayPost
    message: Any = None
    dirty: bool = False
    drawing: bool = False
    drawn_at: float = float("-inf")
    wait: float = channels.FLOW_CARD_EDIT_SECONDS


@dataclass
class StartPost:
    """The start card of this process and what it was drawn from."""

    started: Any
    message: Any = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_DELIVERY: "DiscordLogsHandler | None" = None


def delivery() -> "DiscordLogsHandler | None":
    """The handler posting to the admin log channels, None until the bot creates it."""
    return _DELIVERY


class DiscordLogsHandler(logging.Handler):
    """Posts to the admin log channels one card per unit of work: the day's commands
    with a card per flow in the day's thread, one card per error signature edited
    while it repeats, the start, and a server joined or left.

    While a trace is open its records become lines of its timeline; a record outside
    any trace that is not an error keeps its own message. Reference:
    docs/analytics.md
    """

    def __init__(self, bot):
        global _DELIVERY
        from app.core import analytics

        self.bot = bot
        self._session_errors = {}
        self._errors: OrderedDict[str, ErrorPost] = OrderedDict()
        self._checked: OrderedDict[int, bool] = OrderedDict()
        self._days: dict[date, DayPost] = {}
        self._flows: OrderedDict[str, FlowPost] = OrderedDict()
        self._start: StartPost | None = None
        self._first_messages: OrderedDict[str, dict] = OrderedDict()
        self._said: OrderedDict[str, list[tuple[datetime, str]]] = OrderedDict()
        self._editor: asyncio.Future | None = None
        super(DiscordLogsHandler, self).__init__()
        self.setLevel(logging.INFO)
        self.setFormatter(OptionalGuildIDFormatter(datefmt="%Y-%m-%d %H:%M:%S"))
        logger.addHandler(self)
        trace_service.register_sink(self.send_trace)
        journey_service.set_recovery_listener(self.mark_recovered)
        journey_service.install()
        analytics.register_observer(self.observe)
        _DELIVERY = self

    def close(self) -> None:
        """Stop posting: leave the root logger, the closed traces, the recorded events
        and the errors waiting for their check."""
        global _DELIVERY
        from app.core import analytics

        logger.removeHandler(self)
        trace_service.unregister_sink(self.send_trace)
        analytics.unregister_observer(self.observe)
        if _DELIVERY is self:
            _DELIVERY = None
        if self._editor is not None:
            self._editor.cancel()
        super().close()

    BOT_ACTIONS_LOG_TYPES = (
        constants.EVENT_JOIN_GUILD_TYPE,
        constants.EVENT_LEFT_GUILD_TYPE,
        constants.BOT_ACTION_TYPE,
    )

    def emit(self, record):
        try:
            self._route(record)
        except Exception:
            self.handleError(record)

    def _route(self, record: logging.LogRecord) -> None:
        self.format(record)

        if self.is_muted(record):
            return

        if record.levelno >= logging.ERROR:
            self.post_error(record)
            return

        if trace_service.has_open_trace():
            return

        log_channel = self.get_log_channel(record)
        if log_channel:
            self.schedule_send(log_channel.send(embed=self.add_embed(record)))

    def observe(self, envelope: dict) -> None:
        """Turn the end of a run into its card, and keep what a greeting offered and
        the lines a run's events give its card."""
        from app.core import analytics

        line = analytics.run_line(str(envelope.get("type")))
        if envelope.get("type") == "command.finished":
            self.post_run(envelope)
        elif line and envelope.get("trace_id"):
            said = self._said.setdefault(str(envelope["trace_id"]), [])
            said.append((envelope["ts"], line))
            while len(self._said) > constants_commands.ANALYTICS_RECOVERY_MAX_PENDING:
                self._said.popitem(last=False)
        elif envelope.get("type") == "guild.greeting_sent":
            self._first_messages[str(envelope.get("guild_id"))] = (
                envelope.get("props") or {}
            )
            while (
                len(self._first_messages)
                > constants_commands.ANALYTICS_RECOVERY_MAX_PENDING
            ):
                self._first_messages.popitem(last=False)

    def sent_on_join(self, guild_id: Any) -> dict | None:
        """What Keiko's first message in a server that just added it recorded, once."""
        return self._first_messages.pop(str(guild_id), None)

    def post_error(self, record: logging.LogRecord, trace=None) -> None:
        """The error's card in the errors channel: a new one, or the card of the same
        error seen within the hour, edited with ×N."""
        from app.core import log_cards

        channel = self.bot.get_channel(self.bot.config.ADMIN_LOGS_ERROR_CHANNEL_ID)
        if not channel:
            return

        facts = error_facts(record, self.environment(), trace)
        signature = facts.pop("signature")
        now = time.monotonic()
        self._forget_old_errors(now)
        post = self._errors.get(signature)
        if post is None:
            post = ErrorPost(log_cards.ErrorSeen(**facts), now)
            self._errors[signature] = post
            while len(self._errors) > channels.ERROR_CARDS_HELD:
                self._errors.popitem(last=False)
        else:
            post.seen = repeated(post.seen, facts, self.environment())
            post.dirty = True

        self._wait_for_recovery(record, post)
        if post.sending:
            return

        post.sending = True
        post.dirty = False
        first = None
        if post.message is None:
            first = channel.send(view=log_cards.error_card(post.seen))
        else:
            post.dirty = True
        self.schedule_send(self._deliver_error(post, first))

    def _wait_for_recovery(self, record: logging.LogRecord, post: ErrorPost) -> None:
        key = self.recovery_of(record)
        if key is None:
            return

        self._forget_stale_errors()
        pending = self._session_errors.setdefault(key, PendingErrors(time.monotonic()))
        while (
            len(self._session_errors)
            > constants_commands.ANALYTICS_RECOVERY_MAX_PENDING
        ):
            self._session_errors.pop(next(iter(self._session_errors)))
        if post.message is not None:
            pending.messages.append(post.message)
        else:
            post.waiting.append(pending)

    def _forget_old_errors(self, now: float) -> None:
        window = channels.ERROR_REPEAT_WINDOW_SECONDS
        for signature, post in list(self._errors.items()):
            if now - post.posted_at >= window:
                self._errors.pop(signature, None)

    async def _deliver_error(self, post: ErrorPost, first) -> None:
        from app.core import log_cards

        try:
            if first is not None:
                post.message = await first
                await self._await_recovery(post)
            while post.dirty:
                post.dirty = False
                await edited(post.message, log_cards.error_card(post.seen))
        except Exception as error:
            debug_logs.report_flush_failure(error, "log_card")
        finally:
            post.sending = False

    async def _await_recovery(self, post: ErrorPost) -> None:
        waiting, post.waiting = post.waiting, []
        for pending in waiting:
            if pending.recovered:
                await self._react_recovered([post.message])
            else:
                pending.messages.append(post.message)

    def recovery_of(self, record: logging.LogRecord):
        """Who hit a form error in which feature, when the error names a form session."""
        if record.levelno < logging.ERROR:
            return None

        context = getattr(record, "context", None)
        values = context.to_dict() if hasattr(context, "to_dict") else context
        if not isinstance(values, dict) or not values.get("session_id"):
            return None
        return journey_service.recovery_key(
            values.get("guild_id"), values.get("user_id"), values.get("flow")
        )

    def _forget_stale_errors(self) -> None:
        window = constants_commands.ANALYTICS_RECOVERY_WINDOW_SECONDS
        now = time.monotonic()
        for key, pending in list(self._session_errors.items()):
            if now - pending.seen >= window:
                self._session_errors.pop(key, None)

    def mark_recovered(self, key: str) -> None:
        """React with a check, once, to the errors of someone who went on working."""
        self._forget_stale_errors()
        pending = self._session_errors.pop(key, None)
        if pending is None:
            return

        pending.recovered = True
        if pending.messages:
            self.schedule_send(self._react_recovered(pending.messages))

    async def _react_recovered(self, messages) -> None:
        for message in messages:
            if message.id in self._checked:
                continue

            self._checked[message.id] = True
            while len(self._checked) > channels.ERROR_CARDS_HELD:
                self._checked.popitem(last=False)
            try:
                await message.add_reaction(journey_service.outcome_icon("recovered"))
            except discord.HTTPException:
                pass

    def is_muted(self, record: logging.LogRecord) -> bool:
        interaction = getattr(record, "interaction", None)
        if interaction and interaction.command:
            if interaction.command.qualified_name == "Log Inspection":
                return True

        if getattr(record, "log_type", None) == constants.APPLICATION_STARTUP_TYPE:
            return True
        return is_foreign(record) or is_noise(record)

    def get_log_channel(self, record: logging.LogRecord):
        log_type = getattr(record, "log_type", None)

        if record.levelno == logging.ERROR:
            return self.bot.get_channel(self.bot.config.ADMIN_LOGS_ERROR_CHANNEL_ID)

        if log_type == constants.COMMAND_CALL_TYPE:
            return self.bot.get_channel(self.bot.config.ADMIN_LOGS_COMMAND_CALL_ID)

        if log_type in self.BOT_ACTIONS_LOG_TYPES:
            return self.actions_channel()

        return self.bot.get_channel(self.bot.config.ADMIN_LOGS_CHANNEL_ID)

    def actions_channel(self):
        """The bot actions channel, or the system channel while none is set."""
        actions = self.bot.config.ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID
        return self.bot.get_channel(actions or self.bot.config.ADMIN_LOGS_CHANNEL_ID)

    def schedule_send(self, coroutine) -> None:
        """Webhooks run on the Flask thread, where create_task is not safe."""
        loop = getattr(self.bot, "loop", None)
        if not loop:
            coroutine.close()
            return

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None

        try:
            if running is loop:
                loop.create_task(coroutine)
            else:
                asyncio.run_coroutine_threadsafe(coroutine, loop)
        except Exception:
            coroutine.close()

    def send_trace(self, trace) -> None:
        """A trace that failed with no error record of its own gets its error card;
        anything else a trace did reaches the channels as its run's card, its error
        cards or its listener's card."""
        if not trace.is_noteworthy or trace.has_error:
            return

        if trace.result != constants.TRACE_RESULT_FAILURE:
            return

        record = logging.LogRecord(
            "root", logging.ERROR, __file__, 0, f"{trace.name} failed", None, None
        )
        record.guild_id = trace.guild_id
        self.post_error(record, trace)

    def environment(self) -> str:
        """The Loki label of the environment this bot runs in."""
        config = self.bot.config
        return "prod" if getattr(config, "is_prod", lambda: False)() else "dev"

    def post_run(self, envelope: dict) -> None:
        """Tell a run that ended on the card of its flow, in the thread of the day the
        flow began, and mark that day to be drawn again."""
        from app.core import log_cards

        run = log_cards.run_of(envelope)
        said = self._said.pop(str(envelope.get("trace_id")), [])
        run = replace(run, lines=tuple(run_lines(envelope, run, said)))
        day = self._day(log_cards.day_of(run))
        day.dirty = True
        self.schedule_send(
            self._deliver_flow(self._flow_of(run, day), time.monotonic())
        )

    def _day(self, day: date) -> DayPost:
        post = self._days.get(day)
        if post is None:
            post = DayPost(day)
            self._days[day] = post
            for older in sorted(self._days)[:-2]:
                self._days.pop(older, None)
        return post

    def _flow_of(self, run, day: DayPost) -> FlowPost:
        from app.core import log_cards

        post = self._flows.get(run.flow_id) or FlowPost(log_cards.Flow(), day)
        post.flow = log_cards.flow_with(post.flow, run)
        post.dirty = True
        if run.flow_id:
            self._flows[run.flow_id] = post
            self._flows.move_to_end(run.flow_id)
        while len(self._flows) > channels.FLOWS_HELD:
            self._flows.popitem(last=False)
        return post

    def flows_held(self) -> int:
        """How many flows are held for their next action."""
        return len(self._flows)

    async def edit_dirty_flows(self, now: float) -> None:
        """Draw each flow's card that something new waits on, once its wait passed."""
        for post in list(self._flows.values()):
            await self._deliver_flow(post, now)

    async def _deliver_flow(self, post: FlowPost, now: float) -> None:
        self._start_editor()
        waiting = now - post.drawn_at < post.wait
        if post.drawing or waiting or not post.dirty:
            return

        post.drawing, post.drawn_at = True, now
        refused = False
        try:
            refused = not await self._draw_flow(post)
        except Exception as error:
            refused = True
            debug_logs.report_flush_failure(error, "log_card")
        post.drawing = False
        post.dirty |= refused
        post.wait = (
            channels.DAY_CARD_EDIT_SECONDS
            if refused
            else channels.FLOW_CARD_EDIT_SECONDS
        )

    async def _draw_flow(self, post: FlowPost) -> bool:
        """Edit a flow's card, or post it when it has none or the one it had is gone;
        False when Discord or the day's thread did not take it."""
        from app.core import log_cards

        async with post.day.lock:
            await self._ensure_day(post.day)
        if post.day.thread is None:
            return False

        first = post.flow.runs[0]
        if post.message is None and first.flow_id:
            await self._find_flow(post, first)
        post.dirty = False
        view = log_cards.flow_card(post.flow)
        if post.message is not None:
            try:
                return await edited_in_thread(post.day.thread, post.message, view)
            except discord.NotFound:
                post.message = None

        post.message = await post.day.thread.send(view=view)
        if first.flow_id:
            await self._keep_flow(first.flow_id, post.message.id)
        return True

    async def _find_flow(self, post: FlowPost, run) -> None:
        """The card a flow had before a restart, or before it left memory, with what
        the flow did until then."""
        from app.core import analytics, log_cards
        from app.data import data

        saved = await data().guild_messages.find_message(
            self.bot.config.ADMIN_GUILD_ID,
            self.bot.config.ADMIN_LOGS_COMMAND_CALL_ID,
            channels.SUBJECT,
            f"flow:{run.flow_id}",
        )
        if not saved:
            return

        await analytics.flush()
        found = await data().events_commands.find_runs(
            run.guild_id, flows.began(run.flow_id), flows.ends(run.flow_id)
        )
        before = [
            one for one in map(log_cards.run_of, found) if one.flow_id == run.flow_id
        ]
        post.flow = log_cards.flow_with(log_cards.Flow(), *post.flow.runs, *before)
        post.message = await found_message(post.day.thread, saved["message_id"])

    async def _keep_flow(self, flow_id: str, message_id: int) -> None:
        from app.data import data

        await data().guild_messages.save_message(
            self.bot.config.ADMIN_GUILD_ID,
            self.bot.config.ADMIN_LOGS_COMMAND_CALL_ID,
            channels.SUBJECT,
            f"flow:{flow_id}",
            message_id,
            expires_at=flows.ends(flow_id),
        )

    def commands_channel(self):
        """The channel of the day cards and their threads."""
        return self.bot.get_channel(self.bot.config.ADMIN_LOGS_COMMAND_CALL_ID)

    async def _ensure_day(self, post: DayPost) -> None:
        """Find the day's card a restart left, or post it, start its thread and
        archive the threads of the days before."""
        from app.core import log_cards
        from app.data import data

        if post.message is not None:
            return

        channel = self.commands_channel()
        if channel is None:
            return

        guild_id = self.bot.config.ADMIN_GUILD_ID
        kept_in = self.bot.config.ADMIN_LOGS_COMMAND_CALL_ID
        subject = f"day:{post.day.isoformat()}"
        saved = await data().guild_messages.find_message(
            guild_id, kept_in, channels.SUBJECT, subject
        )
        if saved:
            message = await found_message(channel, saved["message_id"])
            if message is not None:
                post.message = message
                post.page = log_cards.page_on_card(message.components)
                post.thread = await found_thread(self.bot, channel, message)
                return

        view = await self.day_view(post.day)
        post.message = await channel.send(view=view)
        post.edited_at = time.monotonic()
        post.dirty = False
        post.thread = await post.message.create_thread(
            name=f"Commands on {log_cards.day_name(post.day)}",
            auto_archive_duration=channels.DAY_THREAD_ARCHIVE_MINUTES,
        )
        await data().guild_messages.save_message(
            guild_id,
            kept_in,
            channels.SUBJECT,
            subject,
            post.message.id,
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=channels.DAY_CARD_KEPT_DAYS),
        )
        await self._archive_days_before(channel, post.day)

    async def _archive_days_before(self, channel, day: date) -> None:
        try:
            for thread in channel.threads:
                if (
                    thread.owner_id == self.bot.user.id
                    and thread.created_at.date() < day
                ):
                    await thread.edit(archived=True)
        except Exception as error:
            debug_logs.report_flush_failure(error, "log_card")

    async def turn_day(self, day: date, page: int, show) -> None:
        """Draw the day card of `day` on its page `page` with `show`, which edits the
        message, never under a redraw; its next edits keep the page once shown."""
        post = self._day(day)
        async with post.lock:
            await show(await self.day_view(day, page))
            post.page = page

    async def day_view(self, day: date, page: int = 1):
        """The day card of `day` on its page `page`, drawn from the runs
        `events.commands` holds."""
        from app.core import analytics, log_cards

        await analytics.flush()
        ran = await day_flows(day)
        start, end = log_cards.day_window(day)
        grafana = log_cards.grafana_explore("", start, end, self.environment())
        return log_cards.day_card(day, ran, grafana=grafana, page=page)

    def _start_editor(self) -> None:
        if self._editor is not None and not self._editor.done():
            return

        try:
            self._editor = asyncio.ensure_future(self._edit_every_minute())
        except RuntimeError:
            self._editor = None

    async def _edit_every_minute(self) -> None:
        while True:
            await asyncio.sleep(channels.DAY_CARD_LOOP_SECONDS)
            await self.edit_dirty_flows(time.monotonic())
            await self.edit_dirty_days(time.monotonic())

    async def edit_dirty_days(self, now: float) -> None:
        """Draw again each day card a run changed, at most once every
        `DAY_CARD_EDIT_SECONDS`; an edit Discord refuses waits for the next window."""
        for post in list(self._days.values()):
            due = now - post.edited_at >= channels.DAY_CARD_EDIT_SECONDS
            if not (post.dirty and due and post.message is not None):
                continue

            post.edited_at = now
            async with post.lock:
                await self._draw_day(post)

    async def _draw_day(self, post: DayPost) -> None:
        post.dirty = False
        refused = True
        try:
            view = await self.day_view(post.day, post.page)
            refused = not await edited(post.message, view)
        except Exception as error:
            debug_logs.report_flush_failure(error, "log_card")
        post.dirty |= refused

    def post_startup(self, started) -> None:
        """Post the start card, once per process; a later call edits it."""
        channel = self.bot.get_channel(self.bot.config.ADMIN_LOGS_CHANNEL_ID)
        if channel is None:
            return

        if self._start is None:
            self._start = StartPost(started)
        else:
            self._start.started = started
        self.schedule_send(self._deliver_start(channel, self._start))

    def started(self):
        """What the start card of this process was drawn from, None before it."""
        return self._start.started if self._start is not None else None

    async def _deliver_start(self, channel, post: StartPost) -> None:
        from app.core import log_cards

        try:
            async with post.lock:
                view = log_cards.startup_card(post.started)
                if post.message is None:
                    post.message = await channel.send(view=view)
                else:
                    await edited(post.message, view)
        except Exception as error:
            debug_logs.report_flush_failure(error, "log_card")

    def post_server_change(self, view) -> None:
        """Post the card of a server that added or removed Keiko."""
        channel = self.actions_channel()
        if channel is not None:
            self.schedule_send(self._deliver_server_change(channel, view))

    async def _deliver_server_change(self, channel, view) -> None:
        try:
            await channel.send(view=view)
        except Exception as error:
            debug_logs.report_flush_failure(error, "log_card")

    def add_embed(self, record: logging.LogRecord):
        title, color = self.get_log_type(record)
        description = record.msg

        if not title and record.levelno == logging.ERROR:
            record.log_type = constants.APPLICATION_ERROR_TYPE
            title, color = self.get_log_type(record)
            description = self.parse_application_error_desc(record)

        embed = discord.Embed(
            title=title,
            # Discord refuses the whole message over the limit.
            description=clip_head(str(description), limits.EMBED_DESCRIPTION),
            color=color,
        )

        self.add_fields(embed, record)

        embed.set_footer(text=f"• {record.filename} | {record.asctime}")

        return embed

    def get_log_type(self, record: logging.LogRecord):
        log_types = constants.LOG_TYPE_MAP
        log_type = getattr(record, "log_type", None)

        if not log_type and record.levelno == logging.ERROR:
            return None, None

        return log_types.get(log_type, (None, None))

    def parse_application_error_desc(self, record: logging.LogRecord):
        raw_traceback = traceback.format_exc()
        tb_formatted = format_traceback_message(raw_traceback)
        exception = record.exc_info[1] if record.exc_info else record.getMessage()
        return f"Unexpected error raised an exception: ```{exception}```\n**Path** ```{record.pathname}```\n**Traceback**```{tb_formatted or record.msg}```"

    def add_fields(self, embed: discord.Embed, record: logging.LogRecord):  # noqa: C901
        interaction: discord.Interaction = getattr(record, "interaction", None)
        guild_id = getattr(record, "guild_id", None)
        context = getattr(record, "context", None)
        identity = record_identity(record)

        if interaction:
            embed.add_field(name="Interaction ID", value=identity["interaction_id"])
            if interaction.guild:
                embed.add_field(name="Guild ID", value=identity["guild_id"])
            embed.add_field(name="User ID", value=interaction.user.mention)

            if embed.title == constants.COMMAND_CALL_TITLE:
                command_name = (
                    interaction.command.qualified_name
                    if interaction.command
                    else getattr(record, "command_name", None)
                )
                if command_name:
                    embed.description = f"Command called: **{command_name}**"

                interaction_source = getattr(record, "interaction_source", None)
                if interaction_source:
                    embed.add_field(
                        name="Interaction Source", value=interaction_source, inline=True
                    )

            if interaction.channel:
                embed.add_field(name="Channel ID", value=identity["channel_id"])

            if interaction.message:
                embed.add_field(name="Message ID", value=interaction.message.id)
        elif context:
            self._add_context_fields(embed, context)
        elif guild_id:
            embed.add_field(name="Guild ID", value=identity["guild_id"])

            owner_id = getattr(record, "owner_id", None)
            if owner_id:
                embed.add_field(name="User ID", value=f"<@{owner_id}>")

    def _add_context_fields(self, embed: discord.Embed, context):
        ctx_dict = context.to_dict() if hasattr(context, "to_dict") else context

        field_order = ["flow", "guild_id", "user_id", "user_name", "channel_id"]
        for key in field_order:
            if key in ctx_dict and ctx_dict[key]:
                label = key.replace("_", " ").title()
                value = str(ctx_dict[key])[:1024]
                if key == "user_id":
                    value = f"<@{ctx_dict[key]}>"
                embed.add_field(name=label, value=value, inline=True)

        for key, value in ctx_dict.items():
            if key not in field_order and value:
                label = key.replace("_", " ").title()
                embed.add_field(name=label, value=str(value)[:1024], inline=True)


ERROR_TITLE_LENGTH = 200


def error_facts(record: logging.LogRecord, environment: str, trace=None) -> dict:
    """What an error record's card says, and the signature its repeats share."""
    from app.core import log_cards

    trace = trace or trace_service.current_trace()
    identity = record_identity(record)
    error = record.exc_info[1] if record.exc_info else None
    flow = _flow_of(record) or (trace.name if trace else None)
    status = None
    code = None
    if isinstance(error, discord.HTTPException):
        reason = getattr(getattr(error, "response", None), "reason", "") or ""
        status = f"{error.status} {reason}".strip()
        code = error.code or None
        message = error.text or str(error)
    elif error is not None:
        message = str(error)
    else:
        message = record.getMessage().split("\n")[0]
    kind = type(error).__name__ if error is not None else ""
    subject, emoji = error_subject(record, trace)
    seen_at = datetime.fromtimestamp(record.created, timezone.utc)
    guild_id = identity["guild_id"] or (trace.guild_id if trace else None)
    user_id = identity["user_id"] or (trace.user_id if trace else None)
    trace_id = trace.id if trace else None
    return {
        "signature": log_cards.error_signature(kind, code, flow, message),
        "error": clip_head(
            f"{kind}: {message}" if kind else message, ERROR_TITLE_LENGTH
        ),
        "first_at": seen_at,
        "last_at": seen_at,
        "subject": subject,
        "emoji": emoji,
        "user_id": user_id,
        "guild_ids": (guild_id,) if guild_id else (),
        "trace_id": trace_id,
        "job": bool(trace and trace.source == "job"),
        "status": status,
        "code": code,
        "frames": traceback_frames(error),
        "grafana": error_link(trace_id, seen_at, seen_at, environment),
    }


def repeated(seen, facts: dict, environment: str):
    """The card of an error seen again: one more time, the last time, the newest run
    and every server it reached."""
    guilds = tuple(dict.fromkeys((*seen.guild_ids, *facts["guild_ids"])))
    trace_id = facts["trace_id"] or seen.trace_id
    return replace(
        seen,
        count=seen.count + 1,
        last_at=facts["last_at"],
        trace_id=trace_id,
        guild_ids=guilds,
        user_id=seen.user_id if len(guilds) < 2 else None,
        grafana=error_link(trace_id, seen.first_at, facts["last_at"], environment),
    )


def error_link(trace_id, first: datetime, last: datetime, environment: str) -> str:
    """The Grafana link of the run that hit an error, over the error's time window."""
    from app.core import log_cards

    if not trace_id:
        return ""

    margin = timedelta(minutes=5)
    query = f' | trace_id="{trace_id}"'
    return log_cards.grafana_explore(query, first - margin, last + margin, environment)


def _flow_of(record: logging.LogRecord):
    return _context_of(record).get("flow")


def _context_of(record: logging.LogRecord) -> dict:
    context = getattr(record, "context", None)
    values = context.to_dict() if hasattr(context, "to_dict") else context
    return values if isinstance(values, dict) else {}


def error_subject(record: logging.LogRecord, trace) -> tuple[str, str]:
    """What hit an error, as its card names it, and its emoji: the command a person
    ran, the feature of a form, or the job, webhook or listener."""
    from app.core.app_commands import english_path
    from app.core.commands import job_named, setup_feature
    from app.core.manager import change_label

    interaction = getattr(record, "interaction", None)
    command = getattr(interaction, "command", None)
    feature = getattr(command, "_attr", None) or (trace.feature if trace else None)
    flow = _flow_of(record) or ""
    if not feature and flow.startswith("form_"):
        feature = flow.removeprefix("form_")
    owner = setup_feature(feature) if feature else None
    emoji = owner.emoji if owner is not None and owner.emoji else "⚙️"

    named = _context_of(record).get("command_name")
    if command is not None:
        return english_path(command) or str(command.qualified_name), emoji

    job = job_named(trace.job) if trace is not None and trace.job else None
    if job is not None:
        name, job_emoji = job
        return name, job_emoji or TRACE_SOURCE_EMOJIS["job"]

    named = named or (trace.command if trace is not None else None)
    if named:
        return f"/{named}", emoji

    if feature and owner is not None:
        return change_label(feature, "en-us"), emoji

    if trace is None:
        return flow, emoji
    return trace.name, TRACE_SOURCE_EMOJIS.get(trace.source, emoji)


TRACE_SOURCE_EMOJIS = {"job": "⏰", "webhook": "🔔", "internal": "👂"}


def traceback_frames(error) -> tuple[str, ...]:
    """The last frames of an error's traceback, each `file:line in function` with the
    line of the repository's own code under it, then the error itself."""
    if error is None or error.__traceback__ is None:
        return ()

    root = os.path.dirname(KEIKO_PACKAGE_ROOT) + os.sep
    lines = []
    for frame in traceback.extract_tb(error.__traceback__)[-channels.ERROR_FRAMES :]:
        lines.append(f"{shown_path(frame.filename)}:{frame.lineno} in {frame.name}")
        if os.path.abspath(frame.filename).startswith(root) and frame.line:
            lines.append(f"  {frame.line.strip()}")
    lines.append(f"{type(error).__name__}: {error}")
    return tuple(clip_head(line, channels.ERROR_FRAME_LINE) for line in lines)


def shown_path(filename: str) -> str:
    """A traceback's file as the card shows it: from Keiko's root, or from the
    library's package."""
    root = os.path.dirname(KEIKO_PACKAGE_ROOT)
    absolute = os.path.abspath(filename)
    if absolute.startswith(root + os.sep):
        return os.path.relpath(absolute, root).replace(os.sep, "/")

    if "site-packages" + os.sep in absolute:
        return absolute.split("site-packages" + os.sep, 1)[1].replace(os.sep, "/")
    return os.path.basename(absolute)


async def edited(message, view) -> bool:
    """Edit a posted card; False when Discord refuses to edit an old message, which
    waits for the next window."""
    try:
        await message.edit(view=view)
    except discord.HTTPException as error:
        if error.code == channels.TOO_MANY_EDITS_CODE:
            return False

        raise
    return True


async def edited_in_thread(thread, message, view) -> bool:
    """Edit a card of a day's thread; one in a thread that was archived opens the
    thread for the edit alone, since Discord refuses to edit there."""
    try:
        return await edited(message, view)
    except discord.HTTPException as error:
        if error.code != channels.ARCHIVED_THREAD_CODE:
            raise

    await thread.edit(archived=False)
    try:
        return await edited(message, view)
    finally:
        await thread.edit(archived=True)


async def day_flows(day: date) -> list:
    """The flows that began on `day`, UTC, read from the runs `events.commands`
    holds."""
    from app.core import log_cards
    from app.data import data

    start, end = log_cards.day_window(day)
    found = await data().events_commands.find_day(start, end + timedelta(days=1))
    runs = map(log_cards.run_of, found)
    return log_cards.flows_of([run for run in runs if log_cards.day_of(run) == day])


async def found_message(channel, message_id):
    """The message a card was posted as, None once it is gone."""
    try:
        return await channel.fetch_message(int(message_id))
    except (discord.HTTPException, ValueError):
        return None


async def found_thread(bot, channel, message):
    """The thread started from a day card, whose ID is the card's."""
    thread = getattr(channel, "get_thread", lambda _id: None)(message.id)
    if thread is not None:
        return thread

    try:
        return await bot.fetch_channel(message.id)
    except discord.HTTPException:
        return None


def run_lines(
    envelope: dict, run, said: Sequence[tuple[datetime, str]] = ()
) -> list[tuple[datetime, str]]:
    """The timed lines of a run's card: a session's steps as its story kept them,
    else what the run's events said, or when it started, and how it ended."""
    story = journey_service.get(envelope.get("session_id") or "")
    if story is not None:
        told = [line for line in story.lines if line.get("kind") == "story"]
        if told:
            return [(line["ts"], line["message"]) for line in told]

    from app.core import log_cards

    ended = trace_service.as_utc(envelope.get("ts")) or run.started_at
    if run.outcome == "stopped":
        return [*said, (ended, log_cards.first_line(run))]

    lines = list(said) or [(run.started_at, log_cards.first_line(run))]
    if run.outcome == "failed":
        failed = f"Failed with {run.error_type}" if run.error_type else "Failed"
        lines.append((ended, failed))
    return lines
