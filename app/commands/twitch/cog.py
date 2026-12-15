"""The Twitch ids of the followed streamers, kept once per start."""

from discord.ext import tasks

from app.bot import DiscordBot
from app.commands.twitch.service import keep_streamer_ids
from app.core.trace import run_traced
from app.types.cogs import Cog


class TwitchIds(Cog):
    """Keeps, once per start, the Twitch id of every followed streamer Keiko kept
    none for."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    async def cog_load(self) -> None:
        """Start the one pass."""
        self.keep_ids.start()

    async def cog_unload(self) -> None:
        """Stop the pass."""
        self.keep_ids.cancel()

    @tasks.loop(count=1)
    async def keep_ids(self) -> None:
        """Keep the missing ids, quietly, traced as one unit of work."""
        await run_traced(keep_streamer_ids(), "twitch ids", quiet=True)

    @keep_ids.before_loop
    async def before_keep_ids(self) -> None:
        """Wait for the bot to be ready."""
        await self.bot.wait_until_ready()


async def setup(bot: DiscordBot) -> None:
    """Add the ids cog."""
    await bot.add_cog(TwitchIds(bot))
