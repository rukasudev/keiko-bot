"""/admin: the one operator command of the admin server, with its find."""

import discord
from discord import app_commands
from discord.app_commands import Choice

import app
from app.bot import DiscordBot
from app.commands.admin.service import Screens, find_choices
from app.constants import DiscordLimits
from app.decorators import keiko_command
from app.types.cogs import Cog


async def found_choices(
    interaction: discord.Interaction[DiscordBot], current: str
) -> list[Choice[str]]:
    """The servers and the people whose name or ID holds what the operator typed."""
    found = await find_choices(interaction.client, current)
    return [
        Choice(name=name[: DiscordLimits.CHOICE_NAME], value=value)
        for name, value in found
    ]


class Admin(Cog):
    """The cog of /admin."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.default_permissions()
    @app_commands.guilds(discord.Object(app.bot.config.ADMIN_GUILD_ID))
    @keiko_command(
        name="admin",
        description=(
            "Keiko opens its operator screens, or the server or person you find"
        ),
    )
    @app_commands.describe(find="A server or a person, by name or ID")
    @app_commands.autocomplete(find=found_choices)
    async def admin(
        self, interaction: discord.Interaction, find: str | None = None
    ) -> None:
        """Open the hub, or the server or the person `find` names."""
        screens = Screens(self.bot)
        if not find:
            await screens.open_hub(interaction, new=True)
            return

        await screens.open_found(interaction, find)


async def setup(bot: DiscordBot) -> None:
    """Add the /admin cog."""
    await bot.add_cog(Admin(bot))
