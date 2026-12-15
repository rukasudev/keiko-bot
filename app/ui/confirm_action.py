from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import discord

from app.constants import ViewConstants as view_constants
from app.core import analytics
from app.core.design import look
from app.core.trace import trace_scope
from app.core.utils import is_guild_admin, ml, speak
from app.ui.buttons import button_style
from app.ui.embed import CardMessage, NamedCard


class ConfirmActionView(discord.ui.View):
    def __init__(
        self,
        on_confirm: Callable[[discord.Interaction], Awaitable[None]],
        locale: str,
        on_cancel: Callable[[discord.Interaction], Awaitable[None]] | None = None,
        confirm_label_key: str = "buttons.confirm.label",
        cancel_label_key: str = "buttons.cancel.label",
        trace_name: str | None = None,
        more: Sequence[discord.ui.Item[Any]] = (),
    ) -> None:
        super().__init__(timeout=view_constants.SHORT_TIMEOUT_SECONDS)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._trace_name = trace_name
        self.locale = locale
        self.confirm.label = ml(confirm_label_key, locale=locale)
        self.cancel.label = ml(cancel_label_key, locale=locale)
        confirm = look("question", "confirmed", "confirm")
        cancel = look("question", "confirmed", "cancel")
        self.confirm.style = button_style(confirm.style)
        self.cancel.style = button_style(cancel.style)
        if more:
            self.remove_item(self.cancel)
            for item in more:
                self.add_item(item)
            self.add_item(self.cancel)

    async def close(
        self, interaction: discord.Interaction, notice: discord.Embed | None = None
    ) -> None:
        """Take the buttons off the question, its embed replaced by `notice` if given."""
        if notice is not None:
            await interaction.response.edit_message(embed=notice, view=None)
            return

        await interaction.response.edit_message(view=None)

    @discord.ui.button()
    async def confirm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        analytics.clicked(interaction, "confirm")
        speak(interaction, self.locale)
        if self._trace_name:
            async with trace_scope(
                self._trace_name,
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                source="slash",
                is_admin=is_guild_admin(interaction.user),
            ):
                await self._on_confirm(interaction)
        else:
            await self._on_confirm(interaction)
        self.stop()

    @discord.ui.button()
    async def cancel(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        analytics.clicked(interaction, "cancel")
        speak(interaction, self.locale)
        if self._on_cancel:
            await self._on_cancel(interaction)
        else:
            await self.close(interaction)
        self.stop()


Answered = Callable[[discord.Interaction], Awaitable[None]]


@dataclass(frozen=True)
class Typed:
    """The words a question asks typed before its yes goes ahead: the modal's title,
    its input's label and the words, in the reader's language."""

    title: str
    label: str
    phrase: str


def typed_matches(typed: str, phrase: str) -> bool:
    """Whether what the admin typed is `phrase`, ignoring case and the spaces around
    and between its words."""
    return " ".join(typed.split()).casefold() == " ".join(phrase.split()).casefold()


class TypedConfirmModal(discord.ui.Modal):
    """The modal where the admin types the words a question asks for before it goes
    ahead; other words leave the question as it was."""

    def __init__(self, typed: Typed, on_confirm: Answered, locale: str) -> None:
        super().__init__(
            title=typed.title, timeout=view_constants.SHORT_TIMEOUT_SECONDS
        )
        self.typed = typed
        self.locale = locale
        self._on_confirm = on_confirm
        self.answer: discord.ui.TextInput[Any] = discord.ui.TextInput(
            placeholder=typed.phrase,
            max_length=view_constants.TYPED_CONFIRM_MAX_LENGTH,
        )
        self.add_item(discord.ui.Label(text=typed.label, component=self.answer))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Go ahead when the words match; leave the question as it was otherwise."""
        speak(interaction, self.locale)
        if typed_matches(self.answer.value, self.typed.phrase):
            await self._on_confirm(interaction)
            return

        await interaction.response.defer()


class Redraw(Protocol):
    """What draws the next card of a question where the question was, with the rows
    of buttons under it."""

    def __call__(self, card: NamedCard, *rows: discord.ui.Item[Any]) -> Awaitable[None]:
        """Draw `card` and `rows` where the question was."""
        ...


class ConfirmActionCard(CardMessage):
    """A question drawn as a Components V2 card, with Confirm, the `more` items and
    Cancel in one row below it, answered once; `answers` (now and later) turn them
    into a blue now and a grey later. Cancel takes the question away unless
    `on_cancel` answers it, and `on_timeout` runs when nobody answers in time; the
    message names the component its card is drawn as. A `danger` question draws its
    yes red and its later grey, and a `typed` one asks the words in a modal before
    its yes goes ahead. Its buttons' ids end in the view's own id, so two cards never
    share a click."""

    def __init__(
        self,
        card: NamedCard,
        on_confirm: Answered,
        locale: str,
        more: Sequence[discord.ui.Item[Any]] = (),
        answers: tuple[str, str] | None = None,
        on_cancel: Answered | None = None,
        on_timeout: Callable[[], Awaitable[None]] | None = None,
        danger: bool = False,
        typed: Typed | None = None,
    ) -> None:
        super().__init__(card, timeout=view_constants.SHORT_TIMEOUT_SECONDS)
        self._typed = typed
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel or take_away
        self._on_late = on_timeout
        self._answered = False
        self.locale = locale
        now, later = answers or (
            ml("buttons.confirm.label", locale=locale),
            ml("buttons.cancel.label", locale=locale),
        )
        if danger:
            yes = look("question", "dangerous", "confirm")
            no = look("question", "dangerous", "cancel")
        elif answers:
            yes = look("question", "answered", "confirm")
            no = look("question", "answered", "cancel")
        else:
            yes = look("question", "confirmed", "confirm")
            no = look("question", "confirmed", "cancel")
        confirm: discord.ui.Button[Any] = discord.ui.Button(
            label=now,
            style=button_style(yes.style),
            custom_id=f"card_confirm:{self.id}",
        )
        cancel: discord.ui.Button[Any] = discord.ui.Button(
            label=later,
            style=button_style(no.style),
            custom_id=f"card_cancel:{self.id}",
        )
        confirm.callback = self._confirmed
        cancel.callback = self._cancelled
        self.buttons: discord.ui.ActionRow[Any] = discord.ui.ActionRow(
            confirm, *more, cancel
        )
        self.add_item(self.buttons)

    async def close(
        self, interaction: discord.Interaction, notice: discord.Embed | None = None
    ) -> None:
        """Draw the card again without its buttons, and `notice` beside it if given."""
        self.remove_item(self.buttons)
        await interaction.response.edit_message(view=self)
        if notice is not None:
            await interaction.followup.send(embed=notice, ephemeral=True)

    async def on_timeout(self) -> None:
        """Hand the question nobody answered to `on_timeout`, once."""
        if self._on_late is not None and not self._answered:
            self._answered = True
            await self._on_late()

    async def _confirmed(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "confirm")
        if self._typed is not None and not self._answered:
            modal = TypedConfirmModal(self._typed, self._typed_yes, self.locale)
            await interaction.response.send_modal(modal)
            return

        await self._answer(interaction, self._on_confirm)

    async def _typed_yes(self, interaction: discord.Interaction) -> None:
        await self._answer(interaction, self._on_confirm)

    async def _cancelled(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "cancel")
        await self._answer(interaction, self._on_cancel)

    async def _answer(
        self, interaction: discord.Interaction, answered: Answered
    ) -> None:
        speak(interaction, self.locale)
        if self._answered:
            await interaction.response.defer()
            return

        self._answered = True
        await answered(interaction)
        self.stop()


async def take_away(interaction: discord.Interaction) -> None:
    """Take away the message the click came from."""
    await interaction.response.defer()
    await interaction.delete_original_response()


async def answer_with(interaction: discord.Interaction, card: NamedCard) -> Redraw:
    """Draw `card` as the answer to the click: over the message clicked while nothing
    answered the click yet (the question a yes answers), else on a message of its
    own; what it returns draws the next card, and the rows under it, in the same
    place."""
    if not interaction.response.is_done():
        await interaction.response.edit_message(view=_shown(card))

        async def over_the_question(
            again: NamedCard, *rows: discord.ui.Item[Any]
        ) -> None:
            await interaction.edit_original_response(view=_shown(again, *rows))

        return over_the_question

    message = await interaction.followup.send(
        view=_shown(card), ephemeral=True, wait=True
    )

    async def on_its_message(again: NamedCard, *rows: discord.ui.Item[Any]) -> None:
        await message.edit(view=_shown(again, *rows))

    return on_its_message


def _shown(card: NamedCard, *rows: discord.ui.Item[Any]) -> CardMessage:
    return CardMessage(card, *rows)
