"""The /moderations block words command."""

import discord

from app.bot import DiscordBot
from app.decorators import keiko_admin_only, keiko_command
from app.forms import open_feature
from app.translator import locale_str
from app.types.cogs import Group


class BlockWords(  # noqa: D101 - discord.py sends a Group's docstring as its description
    Group,
    name=locale_str("block", type="subgroup", namespace="block_words.command.slash"),
):
    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str("words", type="name", namespace="block_words.command.slash"),
        description=locale_str(
            "desc", type="description", namespace="block_words.command.slash"
        ),
    )
    @keiko_admin_only
    async def block_words(self, interaction: discord.Interaction) -> None:
        """Open the setup form, or the manager of the blocked words."""
        await open_feature(interaction, "block_words")
