"""The /tela slash command; its rule lives in the service."""

import discord
from discord import app_commands

from app.bot import DiscordBot
from app.commands.screen_share import service
from app.constants import Commands
from app.decorators import keiko_command
from app.translator import locale_str
from app.types.cogs import Cog

Password = app_commands.Range[
    str,
    Commands.SCREEN_SHARE_PASSWORD_LENGTH[0],
    Commands.SCREEN_SHARE_PASSWORD_LENGTH[1],
]


@app_commands.guild_only()
class ScreenShare(
    Cog,
    name=locale_str(
        "screen_share", type="name", namespace="screen_share.command.slash"
    ),
):
    """/tela, which any member in one of the server's calls may run."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str(
            "sharescreen", type="name", namespace="screen_share.command.slash"
        ),
        description=locale_str(
            "sharescreen", type="description", namespace="screen_share.command.slash"
        ),
    )
    @app_commands.rename(
        password=locale_str(
            "password",
            type="params.password.name",
            namespace="screen_share.command.slash",
        )
    )
    @app_commands.describe(
        password=locale_str(
            "password-desc",
            type="params.password.description",
            namespace="screen_share.command.slash",
        )
    )
    async def screen_share(
        self, interaction: discord.Interaction, password: Password | None = None
    ) -> None:
        """Open a room for the member to share their screen in."""
        await service.open_room(interaction, password)


async def setup(bot: DiscordBot) -> None:
    """Load the /tela cog."""
    await bot.add_cog(ScreenShare(bot))
