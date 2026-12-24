"""A private card of controls, each row of its Card block with its select or its Editar
and the answers in one row under it, and the modal of one typed text."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import discord

from app.constants import ViewConstants
from app.core.design import ButtonLook
from app.core.utils import ml
from app.ui.buttons import GenericButton, button_style
from app.ui.embed import CardMessage, component_frame
from app.ui.select import select_option

Answered = Callable[[discord.Interaction], Awaitable[None]]
Picked = Callable[[discord.Interaction, str], Awaitable[None]]


class ControlCard(CardMessage):
    """A card drawn as the catalog's `component` from the Card block `block`, with the
    controls its rows take; the card's `frame` is filled by the command that draws it,
    and the ids of its controls end in the view's own id, so two cards never share a
    click."""

    def __init__(self, component: str, block: str, locale: str, timeout: float) -> None:
        card = component_frame(component)
        super().__init__(card, timeout=timeout)
        self.block = block
        self.locale = locale
        self.frame = card.container

    def control_id(self, name: str) -> str:
        """The custom id of the card's control `name`."""
        return f"{self.block.partition('.')[0]}:{name}:{self.id}"

    def placeholder(self, name: str) -> str:
        """The placeholder the row `name` writes for its select."""
        return ml(f"{self.block}.rows.{name}.placeholder", self.locale)

    def choice(
        self,
        name: str,
        options: Sequence[tuple[str, str, str | None]],
        current: str,
        picked: Picked,
    ) -> discord.ui.Select[Any]:
        """The select of the row `name`: one of `options` (each a value, its label and
        its hint), the `current` one marked, handed to `picked`."""
        select: discord.ui.Select[Any] = discord.ui.Select(
            custom_id=self.control_id(name),
            placeholder=self.placeholder(name),
            options=[
                select_option(label, value, hint, default=value == current)
                for value, label, hint in options
            ],
        )

        async def chosen(interaction: discord.Interaction) -> None:
            await picked(interaction, select.values[0])

        select.callback = chosen  # type: ignore[method-assign]
        return select

    def edit_button(
        self, name: str, look: ButtonLook, opened: Answered
    ) -> discord.ui.Button[Any]:
        """The Editar beside the row `name`, looking as `look`, running `opened`."""
        return self._button("edit", name, look, opened)

    def answers(
        self, *answers: tuple[str, ButtonLook, Answered]
    ) -> discord.ui.ActionRow[Any]:
        """The row under the card: each button by its name, its look and its action."""
        return discord.ui.ActionRow(
            *(self._button(name, name, look, run) for name, look, run in answers)
        )

    def _button(
        self, label: str, name: str, look: ButtonLook, run: Answered
    ) -> discord.ui.Button[Any]:
        return GenericButton(
            ml(f"buttons.{label}.label", self.locale),
            run,
            button_style(look.style),
            emoji=look.emoji or None,
            custom_id=self.control_id(name),
        )


class TextModal(discord.ui.Modal):
    """A modal of one text, its title, label, description and placeholder read under
    `words`: what is typed goes to `typed` with its spaces tidied, empty when the reader
    took it out."""

    def __init__(
        self,
        words: str,
        locale: str,
        default: str,
        typed: Picked,
        *,
        max_length: int,
        min_length: int | None = None,
    ) -> None:
        super().__init__(
            title=ml(f"{words}.title", locale),
            timeout=ViewConstants.SHORT_TIMEOUT_SECONDS,
        )
        self.typed = typed
        self.text: discord.ui.TextInput[Any] = discord.ui.TextInput(
            placeholder=ml(f"{words}.placeholder", locale),
            default=default,
            required=False,
            min_length=min_length,
            max_length=max_length,
        )
        self.add_item(
            discord.ui.Label(
                text=ml(f"{words}.label", locale),
                description=ml(f"{words}.description", locale),
                component=self.text,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Hand what was typed to the screen that opened the modal."""
        await self.typed(interaction, " ".join(self.text.value.split()))
