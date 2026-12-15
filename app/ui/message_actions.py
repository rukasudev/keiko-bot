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
from app.core import analytics, i18n
from app.core.app_commands import run_of
from app.core.commands import GLOBAL, message_action
from app.core.design import ButtonLook, look, row
from app.core.facts import facts
from app.core.i18n import ActionText, MessageAction
from app.core.manager import change_label
from app.core.servers import interaction_language, may_configure
from app.core.utils import ml, parse_locale
from app.ui.buttons import InviteButton, SupportButton, button_style
from app.ui.embed import (
    CardMessage,
    Response,
    error_block,
    response_card,
    sent_files,
)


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
    message was about, carried by the routed ones as the command a report names and
    by the invite as the place it counts."""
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
        elif name == "invite":
            items.append(InviteButton(locale, about))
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
        """Open what the action names, refusing an admin's action to anyone else; the
        click is one run, unless what it opens is a form session."""
        name, _, about = (self.custom_id or "").removeprefix("ka:").partition(":")
        handler = message_action(name)
        analytics.mark_source(interaction, "message_action")

        if handler.for_admins and not await may_configure(interaction):
            await refuse_member(interaction)
            return

        try:
            await handler.opens(interaction, about)
        except Exception as error:
            analytics.finished(
                interaction,
                "action",
                "failed",
                action=name,
                reason="failed",
                error_type=type(error).__name__,
            )
            raise

        analytics.finished(interaction, "action", "ran", action=name)


def routed_select(
    name: str,
    about: str,
    placeholder: str,
    options: Sequence[tuple[str, str]],
) -> MessageActionSelect:
    """The routed select of the action `name`, one option per `(value, description)`
    in the order given and at most Discord's 25, its custom id cut as the button's."""
    head = f"ks:{name}:"
    custom_id = head + about[: DiscordLimits.CUSTOM_ID - len(head)]
    shown = [
        discord.SelectOption(
            label=value[: DiscordLimits.SELECT_OPTION_TEXT],
            value=value[: DiscordLimits.SELECT_OPTION_TEXT],
            description=description[: DiscordLimits.SELECT_OPTION_TEXT] or None,
        )
        for value, description in options[: DiscordLimits.SELECT_OPTIONS]
    ]
    return MessageActionSelect(custom_id, placeholder, shown)


class MessageActionSelect(
    discord.ui.DynamicItem[discord.ui.Select[Any]],
    template=r"ks:(?P<action>[a-z_]+):(?P<about>.*)",
):
    """A select a message carries whose pick opens what its action names, answered by
    the command that owns the action with what the message was about and the value
    picked, after a restart too."""

    def __init__(
        self,
        custom_id: str,
        placeholder: str | None,
        options: Sequence[discord.SelectOption],
    ) -> None:
        super().__init__(
            discord.ui.Select(
                custom_id=custom_id, placeholder=placeholder, options=list(options)
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        _match: Any,
    ) -> MessageActionSelect:
        """The select discord.py found on a message no view holds any more."""
        select = cast(discord.ui.Select[Any], item)
        return cls(select.custom_id or "", select.placeholder, select.options)

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open what the action names with the value picked, refusing an admin's action
        to anyone else; the pick is one run, unless what it opens is a form session."""
        name, _, about = (self.custom_id or "").removeprefix("ks:").partition(":")
        values = (getattr(interaction, "data", None) or {}).get("values") or [""]
        picked = str(values[0])
        handler = message_action(name)
        analytics.mark_source(interaction, "message_action")

        if handler.for_admins and not await may_configure(interaction):
            await refuse_member(interaction)
            return

        try:
            await handler.opens(interaction, f"{about}:{picked}" if about else picked)
        except Exception as error:
            analytics.finished(
                interaction,
                "action",
                "failed",
                action=name,
                reason="failed",
                error_type=type(error).__name__,
            )
            raise

        analytics.finished(interaction, "action", "ran", action=name)


async def refuse_member(interaction: discord.Interaction, feature: str = "") -> None:
    """Tell a member who may not configure Keiko so, privately, in the server's
    language, under its picture: who may and how to become one, then the invite to
    add Keiko to their own server, naming `feature` when the member tried one."""
    analytics.finished(
        interaction,
        _refused_kind(interaction),
        "stopped",
        cog=feature or None,
        reason="no_permission",
    )
    locale = await interaction_language(interaction)
    key = "commands.responses.admin_only"
    named = change_label(feature, locale) if feature else ""
    card = response_card(
        key, locale, facts=facts(GLOBAL, feature=named), component="refusal"
    )
    place = f"refusal-{feature}" if feature else "refusal"
    items = response_items(key, locale, admin=False, about=place)
    view = CardMessage(card, *action_row(items))
    if interaction.response.is_done():
        await interaction.followup.send(
            view=view, ephemeral=True, **sent_files(view.files)
        )
        return

    await interaction.response.send_message(
        view=view, ephemeral=True, **sent_files(view.files)
    )


def _refused_kind(interaction: discord.Interaction) -> str:
    if (
        getattr(interaction, "type", None)
        == discord.InteractionType.application_command
    ):
        return run_of(interaction.command)[0]

    custom_id = str((getattr(interaction, "data", None) or {}).get("custom_id") or "")
    return "action" if custom_id.startswith(("ka:", "ks:")) else "setup"
