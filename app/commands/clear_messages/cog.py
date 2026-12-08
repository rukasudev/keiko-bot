"""The /moderations clear slash command; its card and its rule live in the service."""

import discord

from app.bot import DiscordBot
from app.commands.clear_messages import service
from app.decorators import keiko_command
from app.translator import locale_str
from app.types.cogs import Leaves


class ClearMessages(Leaves):
    """/moderations clear, answered for whoever can manage messages."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str("clear", type="name", namespace="clear_messages.command.slash"),
        description=locale_str(
            "desc", type="description", namespace="clear_messages.command.slash"
        ),
    )
    async def clear(self, interaction: discord.Interaction) -> None:
        """Open the card of filters of the channel's messages to clear."""
        await service.ask(interaction)
