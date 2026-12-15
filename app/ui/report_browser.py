"""One command, many read-only screens: a select swaps which one is showing.

Built for `/admin insights`, but nothing here knows about analytics: any
command that would otherwise become a handful of sibling commands can compose
it instead. Reference: docs/releasing.md, "Reading the analytics"
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import discord

from app.constants import ViewConstants as view_constants
from app.core import analytics
from app.ui.select import Select


class ReportSection:
    """One screen: a label for the menu and a coroutine function that builds its embed."""

    def __init__(
        self,
        key: str,
        label: str,
        build: Callable[[], Awaitable[discord.Embed]],
        emoji: str | None = None,
        description: str | None = None,
    ) -> None:
        self.key = key
        self.label = label
        self.build = build
        self.emoji = emoji
        self.description = description

    @property
    def menu_label(self) -> str:
        return f"{self.emoji} {self.label}" if self.emoji else self.label


class ReportBrowserView(discord.ui.View):
    """Holds the menu and edits its own message when the choice changes."""

    def __init__(self, sections: list[ReportSection], placeholder: str) -> None:
        super().__init__(timeout=view_constants.LONG_TIMEOUT_SECONDS)
        self.sections = {section.key: section for section in sections}
        self.add_item(
            Select(
                placeholder=placeholder,
                options={
                    section.key: {
                        "label": section.menu_label,
                        "description": section.description,
                    }
                    for section in sections
                },
                custom_callback=self.show_selected,
                unique=1,
            )
        )

    async def show_selected(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "report_section")
        selected = self.selected_options[0] if self.selected_options else None
        section = self.sections.get(selected)
        if not section:
            return await interaction.response.defer()

        embed = await section.build()
        await interaction.response.edit_message(embed=embed, view=self)


class ReportBrowser:
    """Sends the first section and lets the menu move between the others."""

    def __init__(
        self,
        sections: Sequence[Mapping[str, Any]],
        placeholder: str,
        ephemeral: bool = True,
    ) -> None:
        self.sections = [ReportSection(**section) for section in sections]
        self.placeholder = placeholder
        self.ephemeral = ephemeral

    async def send(self, interaction: discord.Interaction) -> None:
        if not self.sections:
            return

        view = ReportBrowserView(self.sections, self.placeholder)
        embed = await self.sections[0].build()

        if interaction.response.is_done():
            await interaction.followup.send(
                embed=embed, view=view, ephemeral=self.ephemeral
            )
            return

        await interaction.response.send_message(
            embed=embed, view=view, ephemeral=self.ephemeral
        )
