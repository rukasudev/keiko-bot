from collections.abc import Sequence
from typing import Any

import discord

from app.constants import ViewConstants as view_constants
from app.core import analytics, design
from app.core.utils import ml
from app.ui.buttons import button_style
from app.ui.embed import PlatformLink

Page = str | discord.Embed


class MessagePreviewView(discord.ui.View):
    """Several written messages previewed one at a time, with a Next button.

    A page is a written message or an embed already drawn. An `embed` given
    here rides along with every page, so a preview shows the whole
    announcement and not only the text above it; a `link` adds the
    announcement's link button and its platform's logo, as the post has them.
    """

    def __init__(
        self,
        pages: Sequence[Page],
        locale,
        embed: discord.Embed | None = None,
        link: PlatformLink | None = None,
    ):
        super().__init__(timeout=view_constants.LONG_TIMEOUT_SECONDS)
        self.pages: list[Page] = [page for page in pages if page] or [
            ml("texts.preview_empty", locale=locale)
        ]
        self.index = 0
        self.embed = embed
        self.link = link
        self.next_message.label = ml("buttons.next_message.label", locale=locale)
        shown = design.button("next_message")
        self.next_message.emoji = shown.emoji or None
        self.next_message.style = button_style(shown.style)

        self.remove_item(self.next_message)
        if link is not None:
            self.add_item(link.button())
        if len(self.pages) > 1:
            self.add_item(self.next_message)

    @property
    def page(self) -> Page:
        return self.pages[self.index]

    @property
    def content(self) -> str:
        page = self.page
        return page if isinstance(page, str) else ""

    def _payload(self, sending: bool = False) -> dict[str, Any]:
        page = self.page
        if isinstance(page, discord.Embed):
            return {"embed": page}

        if not sending:
            return {"content": page}

        payload: dict[str, Any] = {"content": page}
        if self.embed is not None:
            payload["embed"] = self.embed
            if self.link is not None and self.embed.author.name:
                payload["file"] = self.link.logo(self.embed)
        return payload

    async def send(self, interaction: discord.Interaction):
        await interaction.followup.send(
            **self._payload(sending=True),
            view=self if self.children else discord.utils.MISSING,
            ephemeral=True,
        )

    @discord.ui.button()
    async def next_message(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ):
        analytics.clicked(interaction, "next_message")
        self.index = (self.index + 1) % len(self.pages)
        await interaction.response.edit_message(**self._payload(), view=self)
