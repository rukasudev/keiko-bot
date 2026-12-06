"""/admin debug: Keiko's events triggered by hand, and the XP announcements and the
ranking's podium posted for a look, writing nothing."""

from typing import Any, Optional

import discord
from discord import app_commands

from app.bot import DiscordBot
from app.core.commands import MemberJoined, command_for
from app.decorators import keiko_command
from app.types.cogs import Group


class Debug(Group, name="debug"):  # noqa: D101 - discord.py sends a Group's docstring as its description
    def __init__(self, bot: DiscordBot):
        self.bot = bot
        super().__init__()

    @keiko_command(
        name="test-welcome",
        description="Trigger a welcome message for testing purposes",
    )
    async def test_welcome_message(
        self, interaction: discord.Interaction, member: Optional[discord.Member] = None
    ) -> None:
        """Send the welcome message of `member`, the caller by default."""
        target = member or interaction.user
        await interaction.response.defer(ephemeral=True)

        greet = command_for("welcome_messages").hooks.member_joined
        try:
            if greet is None:
                raise LookupError("welcome messages greet no member")
            await greet(MemberJoined(str(interaction.guild_id), str(target.id), target))
            await interaction.followup.send(
                ":white_check_mark: Welcome message sent for "
                f"**{target.display_name}**!",
                ephemeral=True,
            )
        except Exception as e:
            await interaction.followup.send(
                f":x: Failed to send welcome message: `{e}`", ephemeral=True
            )

    @keiko_command(
        name="test-level-up",
        description="Post the level up card of a member, giving no role and no XP",
    )
    @app_commands.describe(
        member="Whose level up (you by default)",
        level="The level reached",
        role="A role named on the card, not given",
        channel="Where to post it (this channel by default)",
    )
    async def test_level_up(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
        level: app_commands.Range[int, 1, 200] = 5,
        role: Optional[discord.Role] = None,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        """Post the real level up card of `member`, writing nothing."""
        await _preview(
            interaction,
            "level_up",
            member=member,
            level=level,
            role=role,
            channel=channel,
        )

    @keiko_command(
        name="test-digest",
        description="Post the daily digest card as if these many members leveled up",
    )
    @app_commands.describe(
        people="How many members leveled up",
        channel="Where to post it (this channel by default)",
    )
    async def test_digest(
        self,
        interaction: discord.Interaction,
        people: app_commands.Range[int, 1, 60] = 14,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        """Post the real daily digest card with made-up levels, writing nothing."""
        await _preview(interaction, "digest", people=people, channel=channel)

    @keiko_command(
        name="test-podium",
        description="Post the first page of a ranking with made-up XP",
    )
    @app_commands.describe(period="Which ranking", people="How many members are on it")
    @app_commands.choices(
        period=[
            app_commands.Choice(name=name, value=name)
            for name in ("week", "month", "all")
        ]
    )
    async def test_podium(
        self,
        interaction: discord.Interaction,
        period: Optional[app_commands.Choice[str]] = None,
        people: app_commands.Range[int, 1, 30] = 10,
    ) -> None:
        """Post the real first page of the ranking with made-up XP, writing nothing."""
        chosen = period.value if period else "week"
        await _preview(interaction, "podium", period=chosen, people=people)


async def _preview(interaction: discord.Interaction, name: str, **options: Any) -> None:
    await interaction.response.defer(ephemeral=True)
    try:
        posted = await command_for("levels").previews[name](interaction, **options)
        await interaction.followup.send(f":white_check_mark: {posted}!", ephemeral=True)
    except Exception as error:
        await interaction.followup.send(
            f":x: Failed to post the {name.replace('_', ' ')}: `{error}`",
            ephemeral=True,
        )
