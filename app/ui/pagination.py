"""A paginated embed of fields, with arrows and a select that may follow the page, and
a Components V2 card drawn one page at a time with its arrows and controls under it."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import discord

from app import logger
from app.constants import LogTypes as logconstants
from app.constants import Style as constants
from app.constants import ViewConstants as view_constants
from app.core import analytics, design
from app.core.utils import fill, ml
from app.ui.buttons import button_style
from app.ui.embed import CardScreen, NamedCard
from app.ui.select import Select


class PageSelect(Select["PaginationView"]):
    """A select on a pagination view whose options follow the page on screen."""

    def follow(self, keys: Sequence[str]) -> None:
        """Offer the options of the page whose field names are `keys`."""
        raise NotImplementedError


class PaginationView(discord.ui.View):
    """Fields shown `sep` per page, under one title, with arrows between pages: the
    answer to an interaction (`send`), or the reply to a chat message (`reply`); with
    `named` off each field draws its value under a blank name, its key only telling
    the fields apart; beside `thumbnail`, Keiko's nerd picture when None and no
    picture when empty."""

    def __init__(
        self,
        interaction: discord.Interaction | None,
        title: str,
        description: str,
        data: Mapping[str, str],
        sep: int = 2,
        current_page: int = 1,
        *,
        thumbnail: str | None = None,
        locale: str = "",
        named: bool = True,
    ) -> None:
        self.title = title
        self.named = named
        self.description = description
        self.interaction = interaction
        self.current_page = current_page
        self.sep = sep
        self.select: PageSelect | None = None
        self.thumbnail = design.picture("nerd") if thumbnail is None else thumbnail
        self.locale = locale
        self.message: discord.Message | None = None

        self.data = data
        self.separated_data = [
            list(data)[start : start + sep] for start in range(0, len(list(data)), sep)
        ]

        super().__init__(timeout=view_constants.LONG_TIMEOUT_SECONDS)

    async def send(self, ephemeral: bool = False) -> None:
        """Answer the interaction with the first page, or follow it up with the page
        once it was deferred."""
        self._follow_page()
        answered = self._answered()

        if answered.response.is_done():
            self.update_buttons()
            embed = self.create_embed(self.get_current_page_data())
            self.message = await answered.followup.send(
                embed=embed, view=self, ephemeral=ephemeral, wait=True
            )
            return

        await answered.response.send_message(view=self, ephemeral=ephemeral)
        await self.update_message(self.get_current_page_data())

    async def reply(self, message: discord.Message) -> None:
        """Reply to a chat message with the first page; each arrow edits that reply."""
        self._follow_page()
        self.update_buttons()
        self.message = await message.reply(
            embed=self.create_embed(self.get_current_page_data()), view=self
        )

    def create_embed(self, data: Sequence[str]) -> discord.Embed:
        """The embed of the page whose field names are `data`."""
        self.embed = discord.Embed(
            title=self.title,
            description=self.description,
            color=int(design.colour("brand"), base=16),
        )

        for item in data:
            name = item if self.named else constants.BLANK_FIELD_NAME
            self.embed.add_field(name=name, value=self.data[item], inline=False)

        locale = self.locale or self._answered().locale
        closing = page_counter(self.current_page, len(self.separated_data), locale)
        self.embed.set_thumbnail(url=self.thumbnail or None)
        self.embed.set_footer(text=f"• {closing}")
        return self.embed

    def describe(self, title: str, description: str) -> discord.Embed:
        """The page's embed emptied of its fields and footer, under a new title."""
        self.embed.clear_fields()
        self.embed.remove_footer()
        self.embed.title = title
        self.embed.description = description
        return self.embed

    def add_select(self, select: PageSelect, first: bool = False) -> None:
        """Add the select that follows the page, above the arrows when `first`."""
        self.select = select

        if not first:
            self.add_item(self.select)
            return

        self.add_item_first(self.select)

    def add_item_first(self, item: discord.ui.Item[Any]) -> None:
        """Add `item` before every item already on the view."""
        buttons = self.children
        self.clear_items()
        self.add_item(item)

        for button in buttons:
            self.add_item(button)

    async def update_message(self, data: Sequence[str]) -> None:
        """Show the page whose field names are `data`."""
        self._follow_page()

        self.update_buttons()
        embed = self.create_embed(data)
        if self.message is not None:
            await self.message.edit(embed=embed, view=self)
            return

        await self._answered().edit_original_response(embed=embed, view=self)

    def update_buttons(self) -> None:
        """Disable the arrows that lead past the first or the last page."""
        total_pages = len(self.separated_data)
        self.first_page_button.disabled = self.current_page == 1
        self.prev_button.disabled = self.current_page == 1
        self.next_button.disabled = self.current_page == total_pages
        self.last_page_button.disabled = self.current_page == total_pages

    def get_current_page_data(self) -> list[str]:
        """The field names of the page on screen."""
        if self.current_page - 1 < len(self.separated_data):
            return self.separated_data[self.current_page - 1]
        return []

    def _follow_page(self) -> None:
        if self.select is not None:
            self.select.follow(self.get_current_page_data())

    def _answered(self) -> discord.Interaction:
        if self.interaction is None:
            raise RuntimeError("a page with no interaction replies to a chat message")
        return self.interaction

    @discord.ui.button(label="|<", style=discord.ButtonStyle.green)
    async def first_page_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[Any]
    ) -> None:
        """Go to the first page."""
        analytics.clicked(interaction, "first_page")
        await interaction.response.defer()
        self.current_page = 1
        await self.update_message(self.get_current_page_data())

    @discord.ui.button(label="<", style=discord.ButtonStyle.primary)
    async def prev_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[Any]
    ) -> None:
        """Go to the page before."""
        analytics.clicked(interaction, "previous_page")
        await interaction.response.defer()
        self.current_page -= 1
        await self.update_message(self.get_current_page_data())

    @discord.ui.button(label=">", style=discord.ButtonStyle.primary)
    async def next_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[Any]
    ) -> None:
        """Go to the page after."""
        analytics.clicked(interaction, "next_page")
        await interaction.response.defer()
        self.current_page += 1
        await self.update_message(self.get_current_page_data())

    @discord.ui.button(label=">|", style=discord.ButtonStyle.green)
    async def last_page_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[Any]
    ) -> None:
        """Go to the last page."""
        analytics.clicked(interaction, "last_page")
        await interaction.response.defer()
        self.current_page = len(self.separated_data)
        await self.update_message(self.get_current_page_data())

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        _item: discord.ui.Item[Any],
    ) -> None:
        """Log what a page turn raised."""
        logger.error(
            f"PaginationView error: {type(error).__name__}: {error}",
            interaction=interaction,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )


def page_counter(page: int, pages: int, locale: Any) -> str:
    """Which page of how many an embed's page is, in `locale` (`Página 1 / 2`)."""
    return f"{ml('texts.page', locale=locale)} {page} / {pages}"


def paged_footer(footer: str, page: int, pages: int, locale: Any) -> str:
    """The closing line of a paged card, as /setup counts its pages: which page of
    how many before `footer` (`• Página 1 de 2 | ...`), `footer` alone on one page."""
    if pages <= 1:
        return footer

    return fill(
        ml("texts.page_footer", locale=locale),
        page_number=page,
        page_count=pages,
        closing=footer.removeprefix("• "),
    )


CardPage = tuple[NamedCard, Sequence[discord.File]]
"""One page of a paged card: the card, and the files its message sends."""
Pages = tuple[Callable[[int], Awaitable[CardPage]], int]
"""What draws each page of a paged card, and how many pages there are."""


class CardPages(discord.ui.LayoutView):
    """A Components V2 card shown one page at a time: the page `draw` builds for each
    number, from 1 to `pages`, the `controls` rows under it and, with more than one
    page, the grey **Anterior** and **Próxima** last, in `locale`, or the label and
    look `arrows` gives each, every click answered by drawing the page it asks for in
    place; it keeps the screen its page's card names."""

    def __init__(
        self,
        draw: Callable[[int], Awaitable[CardPage]],
        pages: int,
        controls: Sequence[discord.ui.ActionRow[Any]] = (),
        locale: str = "",
        arrows: Sequence[tuple[str, design.ButtonLook]] = (),
    ) -> None:
        super().__init__(timeout=view_constants.LONG_TIMEOUT_SECONDS)
        self.draw = draw
        self.pages = max(pages, 1)
        self.page = 1
        self.controls = tuple(controls)
        self.screen: CardScreen | None = None
        self.arrows: discord.ui.ActionRow[Any] = discord.ui.ActionRow()
        turns = (
            ("previous_page", lambda: self.page - 1),
            ("next_page", lambda: self.page + 1),
        )
        for index, (name, turn) in enumerate(turns):
            label, shown = (
                arrows[index]
                if arrows
                else (
                    ml(f"buttons.{name}.label", locale=locale),
                    design.look("records", "pages", name),
                )
            )
            self.arrows.add_item(self._arrow(name, label, shown, turn))

    async def opened(self) -> Sequence[discord.File]:
        """Draw the first page on the view; the files its message sends."""
        return await self._drawn()

    async def turn_to(self, interaction: discord.Interaction, page: int) -> None:
        """Show page `page`, kept between the first and the last, answering the click
        `interaction` itself by editing its message, however long the card has been
        open."""
        self.page = min(max(page, 1), self.pages)
        files = await self._drawn()
        await interaction.response.edit_message(view=self, attachments=list(files))

    async def start_over(
        self,
        interaction: discord.Interaction,
        pages_of: Callable[[], Awaitable[Pages]],
    ) -> None:
        """Show the first page of what `pages_of` builds now (what draws each page,
        and how many there are), answering the click `interaction` once it is built:
        the controls asked for other records, which may take longer than a turn."""
        await interaction.response.defer()
        self.draw, pages = await pages_of()
        self.pages = max(pages, 1)
        self.page = 1
        files = await self._drawn()
        await interaction.edit_original_response(view=self, attachments=list(files))

    async def _drawn(self) -> Sequence[discord.File]:
        card, files = await self.draw(self.page)
        back, forth = self.arrows.children
        back.disabled = self.page <= 1  # type: ignore[attr-defined]
        forth.disabled = self.page >= self.pages  # type: ignore[attr-defined]
        self.clear_items()
        self.screen = card.screen()
        self.add_item(card.container)
        for control in self.controls:
            self.add_item(control)
        if self.pages > 1:
            self.add_item(self.arrows)
        return files

    def _arrow(
        self,
        name: str,
        label: str,
        shown: design.ButtonLook,
        turn: Callable[[], int],
    ) -> discord.ui.Button[Any]:
        arrow: discord.ui.Button[Any] = discord.ui.Button(
            label=label, style=button_style(shown.style), emoji=shown.emoji or None
        )

        async def clicked(interaction: discord.Interaction) -> None:
            analytics.clicked(interaction, name)
            await self.turn_to(interaction, turn())

        arrow.callback = clicked  # type: ignore[method-assign]
        return arrow

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        _item: discord.ui.Item[Any],
    ) -> None:
        """Log what a page turn raised."""
        logger.error(
            f"CardPages error: {type(error).__name__}: {error}",
            interaction=interaction,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )
