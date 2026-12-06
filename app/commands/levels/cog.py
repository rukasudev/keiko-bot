"""The /community xp levels command, and the loops that write the XP it gathers and
credit the time members spend in a call."""

from typing import Any

import discord
from discord.ext import tasks

from app.bot import DiscordBot
from app.commands.levels.service import checkpoint_calls, gathered, rebuild_calls
from app.constants import Commands as constants
from app.core.tallies import TalliesFlush
from app.decorators import keiko_admin_only, keiko_command
from app.forms import open_feature
from app.translator import locale_str
from app.types.cogs import Group


class Levels(  # noqa: D101 - discord.py sends a Group's docstring as its description
    Group,
    name=locale_str("xp", type="subgroup", namespace="levels.command.slash"),
):
    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str("levels", type="name", namespace="levels.command.slash"),
        description=locale_str(
            "desc", type="description", namespace="levels.command.slash"
        ),
    )
    @keiko_admin_only
    async def levels(self, interaction: discord.Interaction) -> None:
        """Open the setup form, or the manager of XP and levels."""
        await open_feature(interaction, "levels")


class LevelsFlush(TalliesFlush):
    """The loops that write, every few seconds and once more on stop, the XP the
    members gathered, and that credit, every few minutes and once more on stop before
    that last write, the time of the members in a call."""

    def __init__(self, bot: DiscordBot) -> None:
        super().__init__(bot, gathered())
        self.credit_calls: tasks.Loop[Any] = tasks.loop(
            seconds=constants.LEVELS_VOICE_CHECKPOINT_SECONDS
        )(checkpoint_calls)
        self.credit_calls.before_loop(self.follow_calls)

    async def cog_load(self) -> None:
        """Start both loops."""
        await super().cog_load()
        self.credit_calls.start()

    async def cog_unload(self) -> None:
        """Stop crediting the calls, credit them once more, then write what is still
        held."""
        self.credit_calls.cancel()
        await checkpoint_calls()
        await super().cog_unload()

    async def follow_calls(self) -> None:
        """Once Keiko is ready, follow the members already in a call."""
        await self.bot.wait_until_ready()
        await rebuild_calls(self.bot.guilds)


async def setup(bot: DiscordBot) -> None:
    """Load the loops that write the XP and credit the calls."""
    await bot.add_cog(LevelsFlush(bot))
