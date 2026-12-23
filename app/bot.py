"""The bot Keiko runs as: the gateway events and mentions it asks for, the client and its
setup, and how its process runs and stops: the threads blocking calls run on, SIGTERM
closing the bot, and the queues written however it stops."""

import asyncio
import contextlib
import os
import signal
import threading
import time
from datetime import datetime, timezone
from types import FrameType, SimpleNamespace
from typing import Any

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from discord.ext.commands import Bot

from app import logger
from app.config import AppConfig
from app.constants import DBConfigs, Dependencies, LogTypes
from app.core import analytics, app_emojis, debug_logs, metrics, tallies, threads
from app.core.trace import trace_scope
from app.core.utils import cogs_manager, startup_extensions
from app.data import bind_loop, data
from app.integrations.kick import KickClient
from app.integrations.notion import NotionIntegration
from app.integrations.reminders.client import ReminderWebhook
from app.integrations.rooms.client import RoomsClient
from app.integrations.twitch.client import TwitchClient
from app.integrations.youtube.client import YoutubeClient
from app.translator import Translator

PROCESS_STARTED = datetime.now(timezone.utc)
"""When this process started, which the start card measures its readiness from."""


def gateway_intents() -> discord.Intents:
    """The gateway events Keiko reads: its guilds, their members, messages and their text,
    the reactions on a server's messages (a role menu of reactions) and who is in their
    calls.

    No presences: nothing reads a member's status or activity, only the bot's own.
    Members come with their events; `app.core.members` finds any other one.
    """
    return discord.Intents(
        guilds=True,
        members=True,
        guild_messages=True,
        guild_reactions=True,
        dm_messages=True,
        message_content=True,
        voice_states=True,
    )


async def server_command_prefix(bot: Any, message: discord.Message) -> str:
    """The prefix a message is read with: the default in a DM, its server's in a server."""
    from app.core.servers import default_prefix, server_prefix

    if message.guild is None:
        return default_prefix()
    return await server_prefix(str(message.guild.id))


class KeikoTree(app_commands.CommandTree):
    """The command tree: every app command answers in the language its server saved."""

    async def interaction_check(self, interaction: discord.Interaction, /) -> bool:
        from app.core.servers import interaction_language

        interaction.extras["reader_locale"] = interaction.locale
        try:
            await interaction_language(interaction)
        except Exception as error:
            if interaction.command is None:
                raise app_commands.AppCommandError(
                    f"{type(error).__name__}: {error}"
                ) from error
            raise app_commands.CommandInvokeError(interaction.command, error) from error
        return True


def boot_activity(kind: int, name: str) -> discord.BaseActivity:
    """The status Keiko logs in with, the saved one, as an operator's pin shows it."""
    from app.core.presence import activity_of

    return activity_of(kind, name)


def reader_locale(interaction: discord.Interaction) -> discord.Locale:
    """The person's own Discord language, kept before the tree spoke the server's."""
    return interaction.extras["reader_locale"]


def default_mentions() -> discord.AllowedMentions:
    """What a message of Keiko's may ping unless its send says otherwise.

    No @everyone, @here or role: a send whose text an admin wrote to ping them
    (a notice, the birthday) passes its own. A user mention and the author of a
    message Keiko replies to still ping.
    """
    return discord.AllowedMentions(
        everyone=False, roles=False, users=True, replied_user=True
    )


def discord_latency() -> aiohttp.TraceConfig:
    """Times every request discord.py sends to Discord, as the `discord` dependency,
    and counts it for the interaction it belongs to."""
    trace = aiohttp.TraceConfig()

    async def started(_session: Any, request: SimpleNamespace, params: Any) -> None:
        request.started = time.perf_counter()
        metrics.count_discord_request(params)

    async def ended(_session: Any, request: SimpleNamespace, _params: Any) -> None:
        metrics.record_dependency_latency(
            "discord", time.perf_counter() - request.started
        )

    trace.on_request_start.append(started)
    trace.on_request_end.append(ended)
    trace.on_request_exception.append(ended)
    return trace


class DiscordBot(Bot):
    """
    Wraps some interactions with the discord bot API, handles running the
    CommandProcessor when commands are received from discord messages
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.guild_available = threading.Event()
        self.synced = False
        self.notion = NotionIntegration(config)
        self.twitch = TwitchClient(self)
        self.youtube = YoutubeClient(self)
        self.kick = KickClient(self)
        self.rooms = RoomsClient(self)
        self.reminder = ReminderWebhook(self)
        self.app_commands: list[
            app_commands.Command[Any, ..., Any] | app_commands.Group
        ] = []
        self.ready_time: datetime | None = None
        self.disconnected_at: datetime | None = None
        intents = gateway_intents()
        member_cache = discord.MemberCacheFlags.from_intents(intents)
        member_cache.voice = False
        super().__init__(
            command_prefix=server_command_prefix,
            tree_cls=KeikoTree,
            application_id=self.config.APPLICATION_ID,
            case_insensitive=True,
            help_command=None,
            owner_id=self.config.OWNER_ID,
            intents=intents,
            chunk_guilds_at_startup=False,
            member_cache_flags=member_cache,
            max_messages=None,
            status=self.config.STATUS,
            activity=boot_activity(self.config.ACTIVITY, self.config.DESCRIPTION),
            allowed_mentions=default_mentions(),
            http_trace=discord_latency(),
        )

    async def setup_hook(self) -> None:
        threads.install()
        bind_loop(asyncio.get_running_loop())
        debug_logs.start_writer()
        logger.DiscordLogsHandler(self)

        self.add_dynamic_items(*registered_items())

        await cogs_manager(self, "load", startup_extensions())
        await self.tree.set_translator(Translator(self))
        await app_emojis.load(self)

    async def close(self) -> None:
        """Record the forms the stop interrupts, close the gateway and the cogs, let the
        pool calls and the changes under way end, then close the log writer and the
        Mongo client this loop holds."""
        from app.forms.discord.callbacks import RUNTIME

        try:
            with contextlib.suppress(Exception):
                await RUNTIME.interrupt()
            await super().close()
        finally:
            seconds = Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS
            await threads.under_way_ended(seconds)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(analytics.written(), seconds)
            await debug_logs.stop_writer()
            await data().close()


def registered_items() -> tuple[type[discord.ui.DynamicItem[Any]], ...]:
    """Every item the bot routes by its custom id alone, registered once at startup:
    the forms' late controls, the buttons and selects messages carry and each
    command's own."""
    from app.core import dispatch
    from app.forms.discord.views import routed_items
    from app.ui.message_actions import MessageActionButton, MessageActionSelect

    return (
        *routed_items(),
        MessageActionButton,
        MessageActionSelect,
        *dispatch.dynamic_items(),
    )


def run(bot: commands.Bot, token: str) -> None:
    """Run `bot`, write its queues however it stops, and end the process when asked."""
    stop_asked = False

    def close_the_bot(_signal: int, _frame: FrameType | None) -> None:
        nonlocal stop_asked
        if not stop_asked:
            stop_asked = True
            stop(bot)

    def note_the_stop(_signal: int, _frame: FrameType | None) -> None:
        nonlocal stop_asked
        stop_asked = True

    _announce_ready(bot)
    failure: Exception | None = None
    try:
        with contextlib.suppress(KeyboardInterrupt):
            try:
                signal.signal(signal.SIGTERM, close_the_bot)
                bot.run(token, reconnect=True)
            finally:
                signal.signal(signal.SIGTERM, note_the_stop)
    except Exception as error:
        failure = error

    if failure is not None:
        _report(failure, stop_asked)
    _let_writes_under_way_end()
    write_queues()

    signal.signal(signal.SIGTERM, lambda _signal, _frame: os._exit(0))
    if stop_asked:
        os._exit(0)
    if failure is None:
        return

    if _refused_by_discord(failure):
        time.sleep(DBConfigs.FATAL_START_BACKOFF_SECONDS)
        signal.signal(signal.SIGTERM, note_the_stop)
        write_queues()
    os._exit(0 if stop_asked else 1)


def stop(bot: commands.Bot) -> None:
    """Close `bot` on its own loop between two callbacks, or stop like Ctrl+C."""
    loop = bot.loop
    if not isinstance(loop, asyncio.AbstractEventLoop) or loop.is_closed():
        raise KeyboardInterrupt

    asyncio.run_coroutine_threadsafe(bot.close(), loop)


def write_queues() -> None:
    """Write what the analytics and debug log queues and the tallies still hold once
    the bot's loop is gone, on a loop and a Mongo client of their own."""
    asyncio.run(_write_queues())


async def flush_queues() -> None:
    """Write what the analytics and debug log queues and the tallies hold, on the
    running loop."""
    await analytics.flush()
    await debug_logs.flush()
    await tallies.flush_every()


async def _write_queues() -> None:
    import app

    app.reconnect_data()
    bind_loop(asyncio.get_running_loop())
    try:
        await flush_queues()
    finally:
        await data().close()


def _let_writes_under_way_end() -> None:
    """A call still under way on the pool when the loop closed is given
    `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` to finish, so the exit never cuts it."""
    threads.wait_under_way(Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS)


def _announce_ready(bot: commands.Bot) -> None:
    async def ready() -> None:
        bot.remove_listener(ready, "on_ready")
        with trace_scope("ready", quiet=True):
            logger.info(
                DBConfigs.READY_PHRASE, log_type=LogTypes.APPLICATION_STARTUP_TYPE
            )

    bot.add_listener(ready, "on_ready")


def _refused_by_discord(failure: Exception | None) -> bool:
    if isinstance(failure, discord.ConnectionClosed):
        return failure.code in DBConfigs.FATAL_START_CLOSE_CODES
    return isinstance(
        failure, (discord.LoginFailure, discord.PrivilegedIntentsRequired)
    )


def _report(failure: Exception, stop_asked: bool) -> None:
    reason = f"{type(failure).__name__}: {failure}"
    message = f"The bot stopped on {reason}"
    if stop_asked:
        level = logger.logger.warning
    elif _refused_by_discord(failure):
        level = logger.logger.critical
        message = f"{DBConfigs.FATAL_START_PHRASE}: {reason}"
    else:
        level = logger.logger.error

    logger.log(
        level, message, log_type=LogTypes.APPLICATION_ERROR_TYPE, exc_info=failure
    )
