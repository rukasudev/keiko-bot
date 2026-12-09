"""The daily resync of the Kick subscriptions."""

from discord.ext import tasks

from app.bot import DiscordBot
from app.commands.kick.service import resync_subscriptions
from app.constants import Commands as constants
from app.core.trace import run_traced
from app.types.cogs import Cog


class KickResyncLoop(Cog):
    """Leaves Kick one live subscription per followed streamer, at start and then
    once a day."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    async def cog_load(self) -> None:
        """Start the resync loop."""
        self.resync_kick.start()

    async def cog_unload(self) -> None:
        """Stop the resync loop."""
        self.resync_kick.cancel()

    @tasks.loop(hours=constants.KICK_RESYNC_HOURS)
    async def resync_kick(self) -> None:
        """Resync every followed streamer's subscription, traced as one job."""
        await run_traced(resync_subscriptions(), "kick resync", source="job")

    @resync_kick.before_loop
    async def before_resync_kick(self) -> None:
        """Wait for the bot to be ready."""
        await self.bot.wait_until_ready()


async def setup(bot: DiscordBot) -> None:
    """Add the resync cog."""
    await bot.add_cog(KickResyncLoop(bot))
