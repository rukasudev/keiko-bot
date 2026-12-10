"""/help, what Keiko does, /commands, the commands a member can use, and /invite, how
to take Keiko to another server."""

import discord

from app.bot import DiscordBot
from app.commands.help.service import send_commands, send_help, send_invite
from app.decorators import keiko_command
from app.translator import locale_str
from app.types.cogs import Cog


class Help(Cog, name=locale_str("help", type="name", namespace="help.command.slash")):
    """The /help, /commands and /invite slash commands."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str("help", type="name", namespace="help.command.slash"),
        description=locale_str(
            "help", type="description", namespace="help.command.slash"
        ),
    )
    async def help(self, interaction: discord.Interaction[DiscordBot]) -> None:
        """Show what Keiko does, with the support server and the invite."""
        await send_help(interaction)

    @keiko_command(
        name=locale_str(
            "commands", type="name", namespace="help.command.slash.commands.list"
        ),
        description=locale_str(
            "commands",
            type="description",
            namespace="help.command.slash.commands.list",
        ),
    )
    async def command_list(self, interaction: discord.Interaction[DiscordBot]) -> None:
        """List the commands this member can use here."""
        await send_commands(interaction)

    @keiko_command(
        name=locale_str(
            "invite", type="name", namespace="help.command.slash.commands.invite"
        ),
        description=locale_str(
            "invite",
            type="description",
            namespace="help.command.slash.commands.invite",
        ),
    )
    async def invite(self, interaction: discord.Interaction[DiscordBot]) -> None:
        """Show, in the channel, how to take Keiko to another server."""
        await send_invite(interaction)


async def setup(bot: DiscordBot) -> None:
    """Load the /help cog."""
    await bot.add_cog(Help(bot))
