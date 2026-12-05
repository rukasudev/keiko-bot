"""The buttons a message carries that do what its text tells the reader to do by hand:
its copy names them (`actions:`), the design catalog's `message_actions` row orders
them and gives their look, and the routed button answers them after a restart too."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

import discord
from pydantic import BaseModel

from app.constants import DiscordLimits
from app.core import i18n
from app.core.commands import message_action
from app.core.design import ButtonLook, look, row
from app.core.i18n import ActionText, MessageAction
from app.core.servers import interaction_language
from app.core.utils import is_guild_admin, ml, parse_locale
from app.ui.buttons import SupportButton, button_style
from app.ui.embed import Response, error_block, response_embed


@dataclass(frozen=True)
class Said:
    """A line that tells the reader to do something by hand, in one language, and the
    buttons its message carries."""

    text: str
    actions: tuple[MessageAction, ...] = ()


def said(key: str, locale: str) -> Said:
    """The line under `key` in `locale`, and the buttons it names; a plain text names
    none."""
    node = i18n.block(key, BaseModel)
    if isinstance(node, ActionText):
        return Said(node.text.get(parse_locale(locale)), node.actions)

    return Said(ml(key, locale))


def action_items(
    actions: Sequence[MessageAction],
    locale: str,
    *,
    admin: bool,
    about: str = "",
) -> list[discord.ui.Item[Any]]:
    """The buttons of `actions`, in the order of the catalog's row: a button for
    admins left out for a reader who is not one (`admin`), and `about`, what the
    message was about (the command a report names), carried by the routed ones."""
    wanted = set(actions)
    items: list[discord.ui.Item[Any]] = []

    for placed in row("message_actions", "actions"):
        name = placed.name
        if name not in wanted:
            continue

        shown = look("message_actions", "actions", name)
        label = ml(f"buttons.{name}.label", locale)
        if name == "support":
            items.append(SupportButton(locale))
        elif admin or not message_action(name).for_admins:
            items.append(routed_button(name, about, label, shown))
    return items


def error_items(
    error_key: str,
    locale: str,
    *,
    admin: bool,
    about: str = "",
) -> list[discord.ui.Item[Any]]:
    """The buttons the error block `error_key` names, as `action_items` draws them."""
    declared = error_block(error_key).actions
    return action_items(declared, locale, admin=admin, about=about)


def response_items(
    key: str, locale: str, *, admin: bool, about: str = ""
) -> list[discord.ui.Item[Any]]:
    """The buttons the Response block `key` names, as `action_items` draws them."""
    declared = i18n.block(key, Response).actions
    return action_items(declared, locale, admin=admin, about=about)


def carrying(items: Sequence[discord.ui.Item[Any]]) -> dict[str, Any]:
    """The `view` a message sends to carry `items` under its embed or its line, none
    without any, since discord.py refuses a view of None."""
    if not items:
        return {}

    view = discord.ui.View(timeout=None)
    for item in items:
        view.add_item(item)
    return {"view": view}


def action_row(
    items: Sequence[discord.ui.Item[Any]],
) -> tuple[discord.ui.ActionRow[Any], ...]:
    """A card's buttons as the row under it, none without any."""
    return (discord.ui.ActionRow(*items),) if items else ()


def routed_button(
    name: str, about: str, label: str, shown: ButtonLook
) -> MessageActionButton:
    """The routed button of the action `name`, its custom id within Discord's limit:
    `about` is cut short rather than refused, as the message must still be sent."""
    head = f"ka:{name}:"
    custom_id = head + about[: DiscordLimits.CUSTOM_ID - len(head)]
    return MessageActionButton(
        custom_id, label, button_style(shown.style), shown.emoji or None
    )


class MessageActionButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]],
    template=r"ka:(?P<action>[a-z_]+):(?P<about>.*)",
):
    """A button a message carries that opens what its text names, answered by the
    command that owns its action, after a restart too."""

    def __init__(
        self,
        custom_id: str,
        label: str,
        style: discord.ButtonStyle,
        emoji: str | discord.PartialEmoji | None = None,
    ) -> None:
        super().__init__(
            discord.ui.Button(
                label=label, style=style, emoji=emoji, custom_id=custom_id
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        _match: Any,
    ) -> MessageActionButton:
        """The button discord.py found on a message no view holds any more."""
        button = cast(discord.ui.Button[Any], item)
        return cls(
            button.custom_id or "", button.label or "", button.style, button.emoji
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open what the action names, refusing an admin's action to anyone else."""
        name, _, about = (self.custom_id or "").removeprefix("ka:").partition(":")
        handler = message_action(name)

        if handler.for_admins and not is_guild_admin(interaction.user):
            locale = await interaction_language(interaction)
            embed = response_embed("commands.responses.admin_only", locale)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        await handler.opens(interaction, about)
