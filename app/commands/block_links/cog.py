"""The link check context menu of block links."""

import discord
from discord import app_commands

from app.bot import DiscordBot
from app.commands.block_links import service as block_links_service
from app.decorators import keiko_admin_only
from app.translator import locale_str
from app.types.cogs import Cog


class LinkCheck(Cog):
    """The message context menu that tells whoever configures Keiko what block links
    does with a message."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_admin_only
    async def validate_block_link(
        self, interaction: discord.Interaction, message: discord.Message
    ) -> None:
        """Tell the admin what block links does with `message`."""
        await block_links_service.send_link_check_message(interaction, message)


async def setup(bot: DiscordBot) -> None:
    """Add the link check context menu and its cog."""
    check = LinkCheck(bot)
    bot.tree.add_command(
        app_commands.ContextMenu(
            name=locale_str(
                "block-links-check",
                type="context-menu",
                namespace="block_links.command.slash.commands.check",
            ),
            callback=check.validate_block_link,
            type=discord.AppCommandType.message,
            extras={"audience": "admins"},
        )
    )
    await bot.add_cog(check)
