from typing import Any, Awaitable, Callable, Optional, Sequence, Tuple

import discord

from app.constants import ViewConstants as view_constants
from app.core.trace import trace_scope
from app.core.utils import is_guild_admin, ml, speak


class ConfirmActionView(discord.ui.View):
    def __init__(
        self,
        on_confirm: Callable[[discord.Interaction], Awaitable[None]],
        locale: str,
        on_cancel: Optional[Callable[[discord.Interaction], Awaitable[None]]] = None,
        confirm_label_key: str = "buttons.confirm.label",
        cancel_label_key: str = "buttons.cancel.label",
        trace_name: Optional[str] = None,
        more: Sequence[discord.ui.Item[Any]] = (),
    ) -> None:
        super().__init__(timeout=view_constants.SHORT_TIMEOUT_SECONDS)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel
        self._trace_name = trace_name
        self.locale = locale
        self.confirm.label = ml(confirm_label_key, locale=locale)
        self.cancel.label = ml(cancel_label_key, locale=locale)
        if more:
            self.remove_item(self.cancel)
            for item in more:
                self.add_item(item)
            self.add_item(self.cancel)

    async def close(
        self, interaction: discord.Interaction, notice: Optional[discord.Embed] = None
    ) -> None:
        """Take the buttons off the question, its embed replaced by `notice` if given."""
        if notice is not None:
            await interaction.response.edit_message(embed=notice, view=None)
            return
        await interaction.response.edit_message(view=None)

    @discord.ui.button(style=discord.ButtonStyle.green)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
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

    @discord.ui.button(style=discord.ButtonStyle.red)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        speak(interaction, self.locale)
        if self._on_cancel:
            await self._on_cancel(interaction)
        else:
            await self.close(interaction)
        self.stop()


Answered = Callable[[discord.Interaction], Awaitable[None]]
Redraw = Callable[[discord.ui.Container[Any]], Awaitable[None]]


class ConfirmActionCard(discord.ui.LayoutView):
    """A question drawn as a Components V2 card, with Confirm, the `more` items and
    Cancel in one row below it, answered once; `answers` (now and later) turn them
    into a blue now and a grey later. Cancel takes the question away unless
    `on_cancel` answers it, and `on_timeout` runs when nobody answers in time. Its
    buttons' ids end in the view's own id, so two cards never share a click."""

    def __init__(
        self,
        card: discord.ui.Container[Any],
        on_confirm: Answered,
        locale: str,
        more: Sequence[discord.ui.Item[Any]] = (),
        answers: Optional[Tuple[str, str]] = None,
        on_cancel: Optional[Answered] = None,
        on_timeout: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        super().__init__(timeout=view_constants.SHORT_TIMEOUT_SECONDS)
        self._on_confirm = on_confirm
        self._on_cancel = on_cancel or take_away
        self._on_late = on_timeout
        self._answered = False
        self.locale = locale
        now, later = answers or (
            ml("buttons.confirm.label", locale=locale),
            ml("buttons.cancel.label", locale=locale),
        )
        confirm: discord.ui.Button[Any] = discord.ui.Button(
            label=now,
            style=discord.ButtonStyle.primary if answers else discord.ButtonStyle.green,
            custom_id=f"card_confirm:{self.id}",
        )
        cancel: discord.ui.Button[Any] = discord.ui.Button(
            label=later,
            style=discord.ButtonStyle.secondary if answers else discord.ButtonStyle.red,
            custom_id=f"card_cancel:{self.id}",
        )
        confirm.callback = self._confirmed
        cancel.callback = self._cancelled
        self.buttons: discord.ui.ActionRow[Any] = discord.ui.ActionRow(
            confirm, *more, cancel
        )
        self.add_item(card)
        self.add_item(self.buttons)

    async def close(
        self, interaction: discord.Interaction, notice: Optional[discord.Embed] = None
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
        await self._answer(interaction, self._on_confirm)

    async def _cancelled(self, interaction: discord.Interaction) -> None:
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


async def answer_with(
    interaction: discord.Interaction, card: discord.ui.Container[Any]
) -> Redraw:
    """Draw `card` as the answer to the click: over the message clicked while nothing
    answered the click yet (the question a yes answers), else on a message of its
    own; what it returns draws the next card in the same place."""
    if not interaction.response.is_done():
        await interaction.response.edit_message(view=_shown(card))

        async def over_the_question(again: discord.ui.Container[Any]) -> None:
            await interaction.edit_original_response(view=_shown(again))

        return over_the_question

    message = await interaction.followup.send(
        view=_shown(card), ephemeral=True, wait=True
    )

    async def on_its_message(again: discord.ui.Container[Any]) -> None:
        await message.edit(view=_shown(again))

    return on_its_message


def _shown(card: discord.ui.Container[Any]) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView()
    view.add_item(card)
    return view
