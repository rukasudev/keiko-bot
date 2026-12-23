"""The admin log channels as the real handler pair fills them, detached from the
global logger: one fake channel per admin channel recording each message posted, its
edits, its thread and its reactions, a channel that refuses edits as Discord does
past its limit (30046), and what reached the stored-log sink."""

import asyncio
import itertools
import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

from app import logger as logger_module
from app.constants import LogChannels, Style
from app.core import analytics, debug_logs, journey, log_cards
from app.core import trace as trace_service
from tests.helpers.components import card_texts

MESSAGE_IDS = itertools.count(1_400_000_000_000_000_000)
BOT_ID = 99


class _Done:
    """What `channel.send` hands back: an awaitable giving the message at once, or
    closed unawaited."""

    def __init__(self, message):
        self.message = message

    def __await__(self):
        return self._given()

    def _given(self):
        return self.message
        yield

    def close(self):
        return None


def too_many_edits():
    """The refusal Discord answers an edit of a message edited too often (30046)."""
    response = SimpleNamespace(status=400, reason="Bad Request")
    return discord.HTTPException(
        response,
        {"code": LogChannels.TOO_MANY_EDITS_CODE, "message": "Maximum edits"},
    )


def archived_thread():
    """The refusal Discord answers an edit in an archived thread (50083)."""
    response = SimpleNamespace(status=400, reason="Bad Request")
    return discord.HTTPException(
        response,
        {"code": LogChannels.ARCHIVED_THREAD_CODE, "message": "Thread is archived"},
    )


def unknown_message():
    """What Discord answers about a message that is gone (10008)."""
    response = SimpleNamespace(status=404, reason="Not Found")
    return discord.NotFound(response, {"code": 10008, "message": "Unknown Message"})


class FakeMessage:
    """One message a fake channel holds: what it was posted with, edited to, the
    thread started from it and the reactions it got."""

    def __init__(self, channel, posted):
        self.id = next(MESSAGE_IDS)
        self.channel = channel
        self.posted = posted
        self.edits = []
        self.reactions = []
        self.thread = None
        self.gone = False

    @property
    def view(self):
        """The card the message shows now, after its last edit."""
        return (self.edits[-1] if self.edits else self.posted).get("view")

    @property
    def components(self):
        """The components of the card the message shows now."""
        return self.view.to_components() if self.view else []

    @property
    def embed(self):
        """The embed the message was posted with."""
        return self.posted.get("embed")

    async def edit(self, **changes):
        """Edit the message, unless it is gone, its thread is archived or the channel
        refuses edits, as Discord does."""
        if self.gone:
            raise unknown_message()
        if self.channel.archived:
            raise archived_thread()
        if self.channel.refusing_edits:
            raise too_many_edits()
        self.edits.append(changes)

    def delete(self):
        """Someone deleted the message by hand."""
        self.gone = True
        self.channel.messages.remove(self)

    async def create_thread(self, name, **options):
        """Start the thread of this message, which takes its id and hides after
        `auto_archive_duration` minutes without a post."""
        self.thread = FakeChannel(name, self.channel.sends, self.channel.routed)
        self.thread.id = self.id
        self.thread.auto_archive_duration = options.get("auto_archive_duration")
        self.thread.owner_id = BOT_ID
        self.thread.created_at = datetime.now(timezone.utc)
        self.channel.started[self.id] = self.thread
        return self.thread

    async def add_reaction(self, emoji):
        """React to the message."""
        self.reactions.append(emoji)


class FakeChannel:
    """Records every message posted, without a coroutine ever needing a loop."""

    def __init__(self, name, sends=None, routed=None):
        self.name = name
        self.id = next(MESSAGE_IDS)
        self.sends = [] if sends is None else sends
        self.routed = [] if routed is None else routed
        self.messages = []
        self.started = {}
        self.refusing_edits = False
        self.archived = False
        self.auto_archive_duration = None

    def send(self, **posted):
        """Post a message: a card (`view`) or an embed; a post in an archived thread
        reopens it, as Discord does."""
        self.archived = False
        message = FakeMessage(self, posted)
        self.messages.append(message)
        self.sends.append(posted)
        self.routed.append(self.name)
        return _Done(message)

    async def edit(self, **changes):
        """Change a thread: `archived=True` takes it out of the channel list."""
        self.archived = changes.get("archived", self.archived)

    @property
    def threads(self):
        """The channel's open threads, as discord.py's cache lists them."""
        return [thread for thread in self.started.values() if not thread.archived]

    def get_thread(self, thread_id):
        """The open thread started from one of this channel's messages; discord.py's
        cache drops a thread once it is archived."""
        return next((one for one in self.threads if one.id == thread_id), None)

    async def fetch_message(self, message_id):
        """A message of this channel by its id, as Discord answers it."""
        for message in self.messages:
            if message.id == int(message_id):
                return message
        raise unknown_message()

    @property
    def embeds(self):
        """The embeds posted here, in order."""
        return [message.embed for message in self.messages if message.embed]

    @property
    def cards(self):
        """The cards posted here, each as it shows now, in order."""
        return [message.view for message in self.messages if message.view is not None]

    def texts(self):
        """Every text of every card posted here, in order."""
        return [shown(card) for card in self.cards]


def flow_card(*runs):
    """The card the day's thread shows of one flow made of `runs`."""
    return log_cards.flow_card(log_cards.flow_with(log_cards.Flow(), *runs))


def day_card(*runs, day=None, grafana="", page=1):
    """The card of a day, today when not told, whose commands were `runs`."""
    day = day or datetime.now(timezone.utc).date()
    return log_cards.day_card(day, log_cards.flows_of(runs), grafana=grafana, page=page)


def shown(card):
    """Every text a log card shows, top to bottom, as a reader reads it."""
    return "\n".join(card_texts(card)).replace(Style.WORD_JOINER, "")


class Deliveries:
    """Runs what the handler schedules: at once when no loop runs, as a task of the
    running loop otherwise, which `settled` waits for."""

    def __init__(self):
        self.tasks = []

    def __call__(self, scheduled):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            run_now(scheduled)
            return

        self.tasks.append(asyncio.ensure_future(scheduled))

    async def settled(self):
        """Wait until everything scheduled so far, and what it scheduled, is done."""
        while any(not task.done() for task in self.tasks):
            await asyncio.gather(*self.tasks, return_exceptions=True)


def run_now(scheduled):
    """Run a coroutine, or a send, that waits on nothing but the fakes, to its end."""
    steps = scheduled if hasattr(scheduled, "send") else scheduled.__await__()
    try:
        steps.send(None)
    except StopIteration:
        return

    steps.close()
    raise AssertionError("a log delivery waited on something only a loop gives")


def log_bot(channels, loop=None, **config):
    """A bot whose admin channels are `channels`, by their config ids 1 to 5."""
    ids = {1: "logs", 2: "errors", 3: "calls", 4: "actions", 5: "files"}
    return SimpleNamespace(
        loop=loop or MagicMock(),
        user=SimpleNamespace(id=BOT_ID, name="Keiko"),
        guilds=[],
        config=SimpleNamespace(
            ADMIN_GUILD_ID=1000,
            ADMIN_LOGS_CHANNEL_ID=1,
            ADMIN_LOGS_ERROR_CHANNEL_ID=2,
            ADMIN_LOGS_COMMAND_CALL_ID=3,
            ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID=4,
            ADMIN_LOGS_FILES_CHANNEL_ID=5,
            is_prod=lambda: False,
            is_dev=lambda: True,
            **config,
        ),
        get_guild=lambda _guild_id: None,
        get_channel=lambda channel_id: channels.get(ids.get(channel_id)),
        fetch_channel=_fetch_channel(channels),
    )


def _fetch_channel(channels):
    async def fetch(channel_id):
        for channel in channels.values():
            if channel_id in channel.started:
                return channel.started[channel_id]
        response = SimpleNamespace(status=404, reason="Not Found")
        raise discord.NotFound(response, {"code": 10003, "message": "Unknown Channel"})

    return fetch


@pytest.fixture
def discord_logs(monkeypatch):
    """A handler wired to fake channels, detached from the global logger."""
    monkeypatch.setattr(analytics, "_OBSERVERS", list(analytics._OBSERVERS))
    sends = []
    routed = []
    names = ("logs", "errors", "calls", "actions", "files")
    channels = {name: FakeChannel(name, sends, routed) for name in names}
    bot = log_bot(channels)

    trace_service.clear_sinks()
    folding = logger_module.TraceFoldingHandler()
    logger_module.logger.addHandler(folding)
    handler = logger_module.DiscordLogsHandler(bot)
    logger_module.logger.removeHandler(handler)
    deliveries = Deliveries()
    handler.schedule_send = deliveries

    def dispatch(record):
        """What `Logger.callHandlers` does: every handler sees every record.

        Folding and rendering are two handlers now, so a test that drives only
        the Discord one is testing half the bus.
        """
        folding.emit(record)
        handler.emit(record)

    yield SimpleNamespace(
        handler=handler,
        bot=bot,
        channels=channels,
        sends=sends,
        routed=routed,
        emit=dispatch,
        settled=deliveries.settled,
    )

    handler.close()
    logger_module.logger.removeHandler(folding)
    trace_service.clear_sinks()


@pytest.fixture
def closed_traces():
    """Every trace that closes, as the folding handler hands it to its sinks."""
    trace_service.clear_sinks()
    captured: list = []
    trace_service.register_sink(captured.append)
    folding = logger_module.TraceFoldingHandler()
    logger_module.logger.addHandler(folding)
    yield captured
    logger_module.logger.removeHandler(folding)
    trace_service.clear_sinks()


@pytest.fixture
def journeys():
    """Every journey the logger would publish, by session id, as published."""
    journey.clear()
    seen: dict = {}
    journey.set_publisher(lambda story: seen.__setitem__(story.session_id, story))
    journey.install()
    yield seen
    journey.clear()
    journey.set_publisher(None)


@pytest.fixture
def stored_documents():
    """What reached the Loki sink, `debug_logs`, read after the work."""
    handler = logger_module.StoredLogsHandler()
    yield debug_logs.drain
    logging.getLogger().removeHandler(handler)


@pytest.fixture
def stored_lines(stored_documents):
    """The messages of what reached the Loki sink."""
    return lambda: [document["message"] for document in stored_documents()]
