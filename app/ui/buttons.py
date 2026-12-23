"""Keiko's generic buttons, and the copy block a button reads."""

import random
from collections.abc import Callable
from typing import Any

import discord
from pydantic import Field

from app.constants import Commands
from app.core import design, i18n
from app.core.i18n import CopyBlock, CopyText
from app.core.servers import interaction_language
from app.core.utils import invite_url, ml


class ButtonCopy(CopyBlock):
    """One button's copy: its label, and the caption the panel's Help screen lists."""

    label: CopyText = Field(
        description="The text on the button.",
        examples=[{"en-us": "Sync", "pt-br": "Sincronizar"}],
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The caption the panel's Help screen lists beside the button, in "
        "the third person; a button a form panel draws writes it.",
        json_schema_extra={"role": "copy"},
    )


class CommandButton(ButtonCopy):
    """One of a command's own buttons: its copy and its look, which a button of
    app/languages/buttons.yml takes from app/design/tokens.yml instead."""

    style: design.ButtonStyle | None = Field(
        None,
        description="The button's colour: blue `primary`, green `success` or red "
        "`danger`; grey when left out.",
        json_schema_extra={"role": "visual"},
    )
    emoji: str | None = Field(
        None,
        description="The emoji before the button's label, `:name:` for one of "
        "Keiko's application emojis; none when left out.",
        examples=["🔄"],
        json_schema_extra={"role": "visual"},
    )


def button_style(style: design.ButtonStyle) -> discord.ButtonStyle:
    """The discord.py style of a button style the design catalog names."""
    return discord.ButtonStyle[style]


def button_look(block: str) -> design.ButtonLook:
    """How the button of the ButtonCopy block `block` looks: a button of
    app/languages/buttons.yml (`buttons.<name>`) as its token says, a command's own
    button as its block writes."""
    shared = block.removeprefix("buttons.")
    if shared != block:
        return design.button(shared)

    written = i18n.block(block, CommandButton)
    return design.ButtonLook(
        **written.model_dump(include={"style", "emoji"}, exclude_none=True)
    )


class BackButton(discord.ui.Button):
    def __init__(
        self, view: discord.ui.View, embed: discord.Embed, locale: str | discord.Locale
    ) -> None:
        self.old_view = view
        self.old_embed = embed
        super().__init__(
            label=ml("buttons.back.label", locale=locale),
            style=button_style(design.button("back").style),
        )

    async def callback(self, interaction: discord.Interaction) -> Any:
        await interaction.response.edit_message(
            embed=self.old_embed, view=self.old_view
        )


class SupportButton(discord.ui.Button):
    """A link to Keiko's official server, where the team answers."""

    def __init__(self, locale: str | discord.Locale) -> None:
        super().__init__(
            label=ml("buttons.support.label", locale=locale),
            emoji=design.button("support").emoji or None,
            style=discord.ButtonStyle.link,
            url=Commands.SUPPORT_SERVER_URL,
        )


class InviteButton(discord.ui.Button):
    """A link that adds Keiko to another server, counting the place it was shown in
    (`source`)."""

    def __init__(self, locale: str | discord.Locale, source: str) -> None:
        super().__init__(
            label=ml("buttons.invite.label", locale=locale),
            emoji=design.button("invite").emoji or None,
            style=discord.ButtonStyle.link,
            url=invite_url(source),
        )


def notice_invite(locale: str | discord.Locale, place: str) -> tuple[InviteButton, ...]:
    """The invite a streaming notice carries beside its watch button once in
    `Commands.INVITE_NOTICE_CHANCE` notices, drawn by `random.random`, its link
    counting `place`."""
    if random.random() >= Commands.INVITE_NOTICE_CHANCE:
        return ()

    return (InviteButton(locale, place),)


class GenericButton(discord.ui.Button):
    def __init__(
        self, label: str, callback: Callable, style: discord.ButtonStyle, **kwargs
    ):
        self.custom_callback = callback
        super().__init__(label=label, style=style, **kwargs)

    async def callback(self, interaction: discord.Interaction) -> Any:
        await interaction_language(interaction)
        await self.custom_callback(interaction)


def copy_button(
    block: str, callback: Callable, locale: str, **options: Any
) -> GenericButton:
    """The button of the ButtonCopy block `block` in `locale`, running `callback`:
    its label, and its look as `button_look` reads it."""
    shown = button_look(block)
    return GenericButton(
        ml(f"{block}.label", locale=locale),
        callback,
        button_style(shown.style),
        emoji=shown.emoji or None,
        **options,
    )


def copy_link(block: str, url: str, locale: str) -> discord.ui.Button[Any]:
    """The link button of the ButtonCopy block `block` in `locale`, opening `url`: its
    label, and the emoji its look gives (a link button is always grey)."""
    shown = button_look(block)
    return discord.ui.Button(
        style=discord.ButtonStyle.link,
        label=ml(f"{block}.label", locale=locale),
        url=url,
        emoji=shown.emoji or None,
    )
