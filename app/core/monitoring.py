"""How monitoring sees Keiko: the Prometheus metrics endpoint, and the heartbeat that tells
the uptime monitor the bot is alive and connected, and Prometheus how late it runs."""

from datetime import datetime, timedelta, timezone

import discord
import requests
from discord.ext import commands, tasks
from discord.ext.prometheus import PrometheusCog

from app import logger
from app.bot import DiscordBot
from app.constants import Commands as constants
from app.constants import LogTypes as logconstants
from app.core import analytics, metrics
from app.core.threads import to_thread
from app.core.trace import trace_scope


class Heartbeat(commands.Cog):
    """Tells the monitor Keiko is alive and connected, and Prometheus how late it runs
    and what analytics records.

    A monitor that stops hearing the ping is how a stopped, frozen or disconnected
    bot gets noticed; the lag histogram is how a slow one does.
    """

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.connected = True

    async def cog_load(self) -> None:
        metrics.record_build_info(self.bot.config.APP_VERSION)
        watch_held_entries(self.bot)
        metrics.watch_launch()
        analytics.register_observer(metrics.observe)
        self.beat.start()

    async def cog_unload(self) -> None:
        analytics.unregister_observer(metrics.observe)
        self.beat.cancel()

    @commands.Cog.listener("on_ready")
    @commands.Cog.listener("on_resumed")
    async def on_connected(self) -> None:
        """The gateway is back, so a ping tells the truth again."""
        self.connected = True

    @commands.Cog.listener()
    async def on_disconnect(self) -> None:
        """The gateway dropped, so the monitor must stop hearing that all is well, and
        the start card learns when Keiko went away."""
        self.connected = False
        if getattr(self.bot, "disconnected_at", None) is None:
            self.bot.disconnected_at = datetime.now(timezone.utc)

    @tasks.loop(seconds=constants.HEARTBEAT_SECONDS)
    async def beat(self) -> None:
        """Record how late this tick woke up against its schedule, then ping the monitor."""
        due = self.beat.next_iteration
        if due is not None:
            scheduled = due - timedelta(seconds=self.beat.seconds)
            metrics.record_loop_lag(
                (discord.utils.utcnow() - scheduled).total_seconds()
            )

        url = self.bot.config.HEARTBEAT_URL
        if not url or not self.connected:
            return

        async with trace_scope("heartbeat", source="internal", silent_when_clean=True):
            try:
                await to_thread(_ping, url)
            except Exception as error:
                logger.warn(
                    f"Heartbeat ping failed: {type(error).__name__}",
                    log_type=logconstants.COMMAND_WARN_TYPE,
                )

    @beat.before_loop
    async def before_beat(self) -> None:
        await self.bot.wait_until_ready()


def watch_held_entries(bot: DiscordBot) -> None:
    """Every in-process structure that can grow, as one `keiko_held_entries` series."""
    from app.core import (
        analytics,
        cache,
        cooldowns,
        debug_logs,
        flows,
        images,
        journey,
        members,
        tallies,
    )
    from app.forms.discord.callbacks import RUNTIME
    from app.logger import delivery

    counts = {
        "form_sessions": lambda: len(RUNTIME.store),
        "looked_up_accounts": lambda: len(RUNTIME.accounts),
        "journeys": journey.open_count,
        "settings_cache": cache.held_entries,
        "images": lambda: images.download_image.cache_info().currsize,
        "analytics_queue": lambda: analytics.stats()["queue_depth"],
        "debug_logs_queue": lambda: debug_logs.stats()["queue_depth"],
        "discord_messages": lambda: len(bot.cached_messages),
        "discord_members": lambda: sum(len(guild.members) for guild in bot.guilds),
        "recent_members": members.held,
        "tallies": tallies.held,
        "cooldowns": cooldowns.held,
        "flow_links": flows.held,
        "flow_cards": lambda: delivery().flows_held(),
    }
    for structure, count in counts.items():
        metrics.watch_held_entries(structure, count)


def _ping(url: str) -> None:
    requests.get(url, timeout=constants.HEARTBEAT_TIMEOUT_SECONDS).raise_for_status()


async def setup(bot: DiscordBot) -> None:
    if bot.get_cog(PrometheusCog.__cog_name__) is None:
        await bot.add_cog(PrometheusCog(bot))
    await bot.add_cog(Heartbeat(bot))
