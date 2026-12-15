"""Generic records browser: fetch records, format them into pagination
fields, and optionally filter by a member or one of its options through a select
round trip."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import discord
from pydantic import Field

from app.constants import DiscordLimits
from app.constants import ViewConstants as view_constants
from app.core import analytics, design, i18n, markdown
from app.core.commands import Open
from app.core.conditions import Override
from app.core.facts import Facts
from app.core.i18n import CopyBlock, CopyText
from app.core.utils import fill, ml, parse_locale
from app.ui.buttons import GenericButton, button_style
from app.ui.embed import (
    base_embed,
    card_footer,
    card_header,
    card_row,
    component_frame,
    standard_footer,
)
from app.ui.pagination import CardPage, CardPages, PaginationView, paged_footer
from app.ui.select import select_option


class RecordsDetail(CopyBlock):
    """The screen a record's select opens, with a way back to the list."""

    title: CopyText = Field(
        description="The detail's title; `$name` marks a value the code fills.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The detail's body; `$name` marks a value the code fills.",
        json_schema_extra={"role": "copy"},
    )


class RecordsFilter(CopyBlock):
    """The filter of a records list, by member or by one of its options: its button,
    its picker and its empty state."""

    label: CopyText = Field(
        description="The filter button while the whole list shows.",
        examples=[{"en-us": "Filter by member", "pt-br": "Filtrar por membro"}],
        json_schema_extra={"role": "copy"},
    )
    clear_label: CopyText = Field(
        description="The same button once the list shows one member or option, which "
        "brings every record back.",
        json_schema_extra={"role": "copy"},
    )
    title: CopyText = Field(
        description="The picker's title.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The picker's intro.",
        json_schema_extra={"role": "copy"},
    )
    empty: CopyText = Field(
        description="Drawn alone when the member or the option picked has no record.",
        json_schema_extra={"role": "copy"},
    )
    every: CopyText | None = Field(
        None,
        description="The first option of a filter by option, which brings every record "
        "back; a filter by member draws none.",
        examples=[{"en-us": "All roles", "pt-br": "Todos os cargos"}],
        json_schema_extra={"role": "copy"},
    )


class RecordsOverride(Override):
    """What a list draws while a rule holds, in place of its own title or
    description."""

    title: CopyText | None = Field(
        None,
        description="The title drawn while the rule holds; absent keeps the list's.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The description drawn while the rule holds; absent keeps the "
        "list's.",
        json_schema_extra={"role": "copy"},
    )


class Records(CopyBlock):
    """One browsable list, drawn by `RecordsBrowser(copy=...)` or a command's own
    `PaginationView`."""

    title: CopyText = Field(
        description="The list's title, with one leading emoji; `$name` marks a value "
        "the code fills.",
        examples=[{"en-us": "📜 History", "pt-br": "📜 Histórico"}],
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The line above the records; `$name` marks a value the code fills.",
        json_schema_extra={"role": "copy"},
    )
    empty: CopyText | None = Field(
        None,
        description="Drawn alone when nothing is found; absent, an empty page is "
        "drawn.",
        json_schema_extra={"role": "copy"},
    )
    placeholder: CopyText | None = Field(
        None,
        description="The placeholder of the select that follows the page and opens a "
        "record (/help).",
        json_schema_extra={"role": "copy"},
    )
    detail: RecordsDetail | None = Field(
        None,
        description="The screen that select opens (/help).",
        json_schema_extra={"role": "structure"},
    )
    filter: RecordsFilter | None = Field(
        None,
        description="The filter by member, or by option when the code offers options; "
        "absent, the list has no filter button.",
        json_schema_extra={"role": "structure"},
    )
    overrides: tuple[RecordsOverride, ...] = Field(
        (),
        description="The title or description drawn while a rule on the facts holds, "
        "the first item whose rule holds winning (/help for a member, who may not "
        "configure Keiko).",
        json_schema_extra={"role": "conditions"},
    )
    lines: Open[CopyText] = Field(
        default_factory=dict,
        description="Line templates the formatter fills once per record ($user, "
        "$channel, $date), keyed by the part of the record each draws.",
        json_schema_extra={"role": "copy"},
    )


@dataclass(frozen=True)
class _Filter:
    label: str
    clear_label: str
    title: str
    description: str
    empty: str
    every: str


@dataclass(frozen=True)
class _Shown:
    title: str
    description: str
    empty: str | None
    filter: _Filter | None


class RecordsBrowser:
    """Browse screen for a command's records.

    `fetch(interaction, chosen)` is awaited for the raw records, `chosen` the member
    or the option the filter picked, and `to_fields` turns them into the
    `{name: value}` dict `PaginationView` renders, under blank names when `named` is
    off. `copy` names the Records block every text comes from, its `$name`s filled
    from `facts`, in `locale` when given, else in the language of each interaction.
    Its filter picks a member, or one of `options` (value to label) when given.
    """

    def __init__(
        self,
        fetch: Callable[[discord.Interaction, str | None], Awaitable[list[Any]]],
        to_fields: Callable[[list[Any], discord.Interaction], dict[str, str]],
        sep: int = 4,
        ephemeral: bool = True,
        *,
        copy: str,
        facts: Facts | None = None,
        locale: str = "",
        options: Mapping[str, str] | None = None,
        named: bool = True,
    ) -> None:
        self.fetch = fetch
        self.to_fields = to_fields
        self.sep = sep
        self.ephemeral = ephemeral
        self.copy = copy
        self.facts = dict(facts or {})
        self.locale = locale
        self.options = dict(options or {})
        self.named = named

    async def send(
        self, interaction: discord.Interaction, user_id: str | None = None
    ) -> None:
        """The list, or its empty state, as the answer to `interaction`, or as its
        followup once it was deferred: only the records of the member `user_id` when
        given."""
        await self._listed(interaction, user_id)

    async def _listed(
        self, interaction: discord.Interaction, chosen: str | None
    ) -> None:
        shown = self._shown(interaction.locale)
        records = await self.fetch(interaction, chosen)

        if not records:
            empty = self._empty_copy(shown, filtered=bool(chosen))
            if empty:
                embed = base_embed(shown.title, empty)
                if interaction.response.is_done():
                    await interaction.followup.send(
                        embed=embed, ephemeral=self.ephemeral
                    )
                    return

                await interaction.response.send_message(
                    embed=embed, ephemeral=self.ephemeral
                )
                return

        view = PaginationView(
            interaction,
            title=shown.title,
            description=shown.description,
            data=self.to_fields(records, interaction),
            sep=self.sep,
            named=self.named,
            locale=parse_locale(self.locale) if self.locale else "",
        )
        if shown.filter:
            view.add_item(self._filter_button(shown.filter, filtered=bool(chosen)))
        await view.send(ephemeral=self.ephemeral)

    async def send_card(self, interaction: discord.Interaction) -> None:
        """The list as a card shown a page at a time, `sep` records to a page under
        its title and description beside Keiko's picture, the arrows under it, as the
        answer to `interaction`; its empty state alone on the card when nothing is
        found."""
        shown = self._shown(interaction.locale)
        records = await self.fetch(interaction, None)
        fields = list(self.to_fields(records, interaction).items()) if records else []
        pages = max(1, -(-len(fields) // self.sep))
        locale = parse_locale(self.locale or interaction.locale)

        async def draw(page: int) -> CardPage:
            named = component_frame("records")
            card = named.container
            picture = design.component_picture("records")
            card_header(card, shown.title, shown.description, picture)
            listed = fields[(page - 1) * self.sep : page * self.sep]
            if not listed and shown.empty:
                card_row(card, shown.empty)
            for index, (name, value) in enumerate(listed):
                shown_name = f"{markdown.label(name)}\n" if self.named else ""
                card_row(card, f"{shown_name}{value}", separated=index == 0)
            closing = paged_footer(standard_footer(locale), page, pages, locale)
            card_footer(card, closing)
            return named, ()

        view = CardPages(draw, pages, locale=locale)
        await view.opened()
        await interaction.response.send_message(view=view, ephemeral=self.ephemeral)

    async def reply(
        self,
        message: discord.Message,
        data: Mapping[str, str],
        locale: str,
        thumbnail: str | None = None,
    ) -> None:
        """The list of `data`, already as fields, as the reply to a chat message: what
        a prefix command answers in place of `send`, beside `thumbnail`, Keiko's nerd
        picture when None, or no picture when empty."""
        shown = self._shown(locale)
        view = PaginationView(
            None,
            shown.title,
            shown.description,
            data,
            sep=self.sep,
            thumbnail=thumbnail,
            locale=parse_locale(locale),
        )
        await view.reply(message)

    def empty_text(self, locale: str) -> str:
        """The list's empty state in `locale`, for another screen that says the same."""
        return self._shown(locale).empty or ""

    def _shown(self, locale: Any) -> _Shown:
        language = parse_locale(self.locale or locale)
        records, values = i18n.resolved(self.copy, Records, self.facts)

        def said(text: Any) -> str:
            return fill(text.get(language), **values) if text else ""

        written = records.filter
        found = (
            _Filter(
                label=said(written.label),
                clear_label=said(written.clear_label),
                title=said(written.title),
                description=said(written.description),
                empty=said(written.empty),
                every=said(written.every),
            )
            if written
            else None
        )
        empty = said(records.empty) if records.empty else None
        return _Shown(said(records.title), said(records.description), empty, found)

    def _empty_copy(self, shown: _Shown, filtered: bool) -> str:
        if filtered and shown.filter:
            return shown.filter.empty
        return shown.empty or ""

    def _filter_button(self, found: _Filter, filtered: bool) -> discord.ui.Button[Any]:
        """Row 1 keeps the filter off the pagination-arrows row."""
        shown = design.look("records", "filter", "search")
        return GenericButton(
            label=found.clear_label if filtered else found.label,
            callback=self.send if filtered else self._open_picker,
            style=button_style(shown.style),
            emoji=shown.emoji or None,
            row=1,
        )

    async def _open_picker(self, interaction: discord.Interaction) -> None:
        locale = parse_locale(self.locale or interaction.locale)
        found = self._shown(locale).filter
        assert found is not None
        every = [(None, found.every)] if found.every else []
        choices = [*every, *self.options.items()] if self.options else []

        async def on_selected(select_interaction: discord.Interaction) -> None:
            picked = picker.get_response()
            if isinstance(picked, (list, tuple)):
                picked = picked[0] if picked else None
            chosen = str(picked) if picked else None
            if choices and chosen is not None:
                chosen = choices[int(chosen)][0]

            await self._listed(select_interaction, chosen)

        labels = [label for _, label in choices]
        picker = FilterPicker(on_selected, locale, labels, placeholder=found.label)
        embed = base_embed(found.title, found.description)
        await interaction.response.edit_message(embed=embed, view=picker)


class FilterPicker(discord.ui.View):
    """One member select, or a select of `options` reporting their positions, and a
    confirm button, for the records filter."""

    def __init__(
        self,
        callback: Callable[[discord.Interaction], Any],
        locale: str,
        options: Sequence[str] = (),
        placeholder: str = "",
    ):
        super().__init__(timeout=view_constants.LONG_TIMEOUT_SECONDS)
        self.chosen: Callable[[discord.Interaction], Any] = callback
        self.response: list[str] = []
        self.select: discord.ui.UserSelect[Any] | discord.ui.Select[Any] = (
            _option_select(options, placeholder)
            if options
            else discord.ui.UserSelect(
                placeholder=ml("texts.placeholders.user", locale=locale),
                min_values=0,
                max_values=1,
            )
        )
        self.select.callback = self._on_select  # type: ignore[method-assign]
        self.add_item(self.select)
        confirm = design.look("records", "filter_picker", "confirm")
        cancel = design.look("records", "filter_picker", "cancel")
        self.add_item(
            GenericButton(
                ml("buttons.confirm.label", locale=locale),
                self._on_confirm,
                button_style(confirm.style),
            )
        )
        self.add_item(
            GenericButton(
                ml("buttons.cancel.label", locale=locale),
                self._on_cancel,
                button_style(cancel.style),
            )
        )

    async def _on_select(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "filter")
        self.response = [
            picked if isinstance(picked, str) else str(picked.id)
            for picked in self.select.values
        ]
        await interaction.response.defer()

    async def _on_confirm(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "confirm")
        await self.chosen(interaction)

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        analytics.clicked(interaction, "cancel")
        self.response = []
        await self.chosen(interaction)

    def get_response(self) -> Any:
        """The member or the option's position picked, or every one picked when there
        is more than one."""
        return self.response[0] if len(self.response) == 1 else self.response


def _option_select(options: Sequence[str], placeholder: str) -> discord.ui.Select[Any]:
    return discord.ui.Select(
        options=[
            select_option(label, str(position))
            for position, label in enumerate(options[: DiscordLimits.SELECT_OPTIONS])
        ],
        placeholder=placeholder[: DiscordLimits.SELECT_OPTION_TEXT],
        min_values=0,
        max_values=1,
    )
