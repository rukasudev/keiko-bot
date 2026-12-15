"""The /setup command: the dashboard of every feature, or one feature at once."""

import discord
from discord import app_commands

from app.bot import DiscordBot
from app.commands.setup.service import feature_choices, open_setup_dashboard
from app.core import analytics
from app.decorators import keiko_command
from app.translator import locale_str
from app.types.cogs import Cog


class Setup(
    Cog, name=locale_str("setup", type="name", namespace="setup.command.slash")
):
    """The cog of /setup."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str("setup", type="name", namespace="setup.command.slash"),
        description=locale_str(
            "setup", type="description", namespace="setup.command.slash"
        ),
        extras={"audience": "admins"},
    )
    @app_commands.rename(
        feature=locale_str(
            "feature", type="params.feature.name", namespace="setup.command.slash"
        )
    )
    @app_commands.describe(
        feature=locale_str(
            "feature-desc",
            type="params.feature.description",
            namespace="setup.command.slash",
        )
    )
    @app_commands.autocomplete(feature=feature_choices)
    async def setup(
        self, interaction: discord.Interaction, feature: str | None = None
    ) -> None:
        """Open the setup dashboard, or the feature picked, its setup or its panel."""
        source = analytics.resolve_source(interaction)
        if feature and source == "slash":
            source = "setup_option"
            analytics.mark_source(interaction, source)
        await open_setup_dashboard(interaction, source, feature or "")


async def setup(bot: DiscordBot) -> None:
    """Add the /setup cog."""
    await bot.add_cog(Setup(bot))
