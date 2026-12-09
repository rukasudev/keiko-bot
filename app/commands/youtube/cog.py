"""The YouTube renewals at start."""

from discord.ext import tasks

from app.bot import DiscordBot
from app.core.trace import run_traced
from app.integrations.youtube import hub
from app.types.cogs import Cog


class YoutubeRenewals(Cog):
    """Subscribes every channel a YouTube command follows again with the hub secret,
    once per start."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    async def cog_load(self) -> None:
        """Start the one renewal pass."""
        self.resubscribe_youtube.start()

    async def cog_unload(self) -> None:
        """Stop the renewal pass."""
        self.resubscribe_youtube.cancel()

    @tasks.loop(count=1)
    async def resubscribe_youtube(self) -> None:
        """Subscribe every followed channel again, traced as one job."""
        await run_traced(
            hub.resubscribe_followed_channels(),
            "youtube resubscribe",
            source="job",
        )

    @resubscribe_youtube.before_loop
    async def before_resubscribe_youtube(self) -> None:
        """Wait for the bot to be ready."""
        await self.bot.wait_until_ready()


async def setup(bot: DiscordBot) -> None:
    """Add the renewals cog."""
    await bot.add_cog(YoutubeRenewals(bot))
