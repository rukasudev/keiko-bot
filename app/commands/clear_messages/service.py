"""/clear: the channel's messages an admin picks on a card, counted before Keiko asks
to delete them, deleted while a card tells how far it got, one cleanup per channel
at a time, and every cleanup kept in a history with the month's total."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, ClassVar

import discord

from app import logger
from app.constants import Commands, DiscordLimits, ViewConstants
from app.constants import LogTypes as logconstants
from app.core import analytics, design
from app.core.app_commands import english_path
from app.core.dates import full_date_label, get_month_label, utc_now
from app.core.facts import Facts, facts
from app.core.locks import KeyedLocks
from app.core.servers import interaction_language, server_zone
from app.core.trace import settle, trace_scope
from app.core.utils import (
    discord_time,
    fill,
    get_message_links,
    is_guild_admin,
    join_names,
    ml,
    number_label,
    plural_text,
)
from app.data import data
from app.forms import question_card
from app.ui.buttons import GenericButton, button_style
from app.ui.confirm_action import answer_with, take_away
from app.ui.embed import (
    CardMessage,
    NamedCard,
    card_copy,
    card_footer,
    card_header,
    card_row,
    card_row_text,
    card_rows_shown,
    component_frame,
    error_line,
    response_card,
    response_error_card,
    response_error_embed,
)
from app.ui.message_actions import action_row, error_items
from app.ui.records import RecordsBrowser
from app.ui.select import select_option


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("clear_messages", **values)


@dataclass(frozen=True)
class Filters:
    """What the admin picked on the card: how Keiko picks the messages (`amount` or
    `period`), how many of the latest it reads or which period (`hour`, `day`, `week`,
    `month`, `always`), whose (and whether that member is a bot), which kind and
    which text."""

    by: str = "amount"
    window: int = Commands.CLEAR_MESSAGES_WINDOW
    period: str = "day"
    member_id: int | None = None
    member_bot: bool = False
    kind: str = "any"
    text: str = ""

    @property
    def everything(self) -> bool:
        """Whether Keiko reads every message of the channel."""
        return self.by == "period" and self.period == "always"

    @property
    def unfiltered_always(self) -> bool:
        """Whether the admin picked every message of the channel with no other
        filter, which Keiko refuses: always asks for a person or a filter."""
        return self.everything and not self.filtered

    @property
    def filtered(self) -> bool:
        """Whether the admin picked a filter besides how many messages Keiko reads."""
        return self.member_id is not None or self.kind != "any" or bool(self.text)

    def kinds(self) -> tuple[str, ...]:
        """The kinds the card offers: only bots' is left out while the member picked
        is no bot, since none of their messages would be."""
        if self.member_id is not None and not self.member_bot:
            return ("any", "links", "attachments")

        return ("any", "bots", "links", "attachments")

    def with_member(self, member: Any | None) -> Filters:
        """These filters for `member`, everyone's when None; only bots' goes back to
        every kind when the member is no bot."""
        if member is None:
            return replace(self, member_id=None, member_bot=False)

        chosen = replace(self, member_id=member.id, member_bot=bool(member.bot))
        return chosen if chosen.kind in chosen.kinds() else replace(chosen, kind="any")


@dataclass(frozen=True)
class Found:
    """One message the filters picked: its id, its author and what it holds."""

    id: int
    author_id: int
    bot: bool
    link: bool
    attachment: bool
    created_at: datetime


@dataclass(frozen=True)
class Scan:
    """What Keiko read: the messages the filters picked, newest first, the picked ones
    that stay because they are pinned, and whether it stopped at the most one cleanup
    reads."""

    found: tuple[Found, ...]
    pinned: int = 0
    capped: bool = False


@dataclass(frozen=True)
class Cleared:
    """What a cleanup did: the messages it deleted, whether it stopped for the time
    one cleanup gets, and the error Discord stopped it with, if any."""

    deleted: tuple[Found, ...]
    stopped: bool = False
    failed: discord.HTTPException | None = None


@dataclass(frozen=True)
class Asking:
    """Where the card was asked from: the channel, the reader's language, what a
    report names and the server's time zone, the one its periods are read in."""

    channel: Any
    locale: str
    about: str
    zone: tzinfo


def picked(message: Any, filters: Filters) -> bool:
    """Whether the filters pick `message`: its author, its kind and its text."""
    content = message.content or ""
    kinds = {
        "any": True,
        "bots": message.author.bot,
        "links": bool(get_message_links(content)),
        "attachments": bool(message.attachments),
    }
    return (
        (filters.member_id is None or message.author.id == filters.member_id)
        and kinds[filters.kind]
        and filters.text.casefold() in content.casefold()
    )


def period_start(period: str, now: datetime) -> datetime | None:
    """When `period` started at `now`, in the zone `now` is in: an hour or a day
    before it, the Monday or the 1st of its week or month at midnight, or None for
    always."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {
        "hour": now - timedelta(hours=1),
        "day": now - timedelta(days=1),
        "week": midnight - timedelta(days=now.weekday()),
        "month": midnight.replace(day=1),
    }
    return starts.get(period)


def period_dates(now: datetime, locale: str) -> dict[str, str]:
    """The dates the periods' hints name at `now`, in the zone `now` is in and as
    `locale` writes them: the Monday this week started on and this month's name."""
    monday = now.date() - timedelta(days=now.weekday())
    month = get_month_label(now.month, locale) or ""
    return {
        "date": full_date_label(monday, locale),
        "month_name": month,
        "month_lower": month.lower(),
    }


async def read_channel(channel: Any, filters: Filters, now: datetime) -> Scan:
    """Read the channel's latest messages the filters ask for, newest first: the last
    ones up to the amount picked, or the ones of the period picked at `now`, up to
    the most one cleanup reads, and keep the ones they pick: the pinned ones counted,
    the rest to delete."""
    by_amount = filters.by == "amount"
    limit = filters.window if by_amount else Commands.CLEAR_MESSAGES_READ_MAX
    since = None if by_amount else period_start(filters.period, now)
    found: list[Found] = []
    pinned = read = 0
    async for message in channel.history(limit=limit):
        if since is not None and message.created_at < since:
            return Scan(tuple(found), pinned)

        read += 1
        if not picked(message, filters):
            continue
        if message.pinned:
            pinned += 1
            continue

        found.append(
            Found(
                id=message.id,
                author_id=message.author.id,
                bot=bool(message.author.bot),
                link=bool(get_message_links(message.content or "")),
                attachment=bool(message.attachments),
                created_at=message.created_at,
            )
        )

    return Scan(tuple(found), pinned, not by_amount and read >= limit)


def one_by_one(found: Sequence[Found], now: datetime) -> int:
    """How many of `found` are too old for Discord's bulk delete, so Keiko deletes
    them one by one."""
    oldest = now - timedelta(days=DiscordLimits.BULK_DELETE_DAYS)
    return sum(message.created_at <= oldest for message in found)


def delete_batches(
    found: Sequence[Found], now: Callable[[], datetime] = discord.utils.utcnow
) -> Iterator[Sequence[Found]]:
    """`found`, newest first, as the deletes Discord takes: up to 100 messages young
    enough for a bulk delete at once, each older one alone, the age read as each
    batch is handed out."""
    start = 0
    while start < len(found):
        oldest = now() - timedelta(days=DiscordLimits.BULK_DELETE_DAYS)
        batch = []
        for message in found[start : start + DiscordLimits.BULK_DELETE_MESSAGES]:
            if message.created_at <= oldest:
                break
            batch.append(message)
        batch = batch or [found[start]]
        yield batch
        start += len(batch)


async def delete_found(
    channel: Any,
    found: Sequence[Found],
    reason: str,
    progress: Callable[[int], Awaitable[None]],
    clock: Callable[[], float] = time.monotonic,
) -> Cleared:
    """Delete `found` in the batches Discord takes, telling `progress` how many went
    at most once every `ViewConstants.PROGRESS_EDIT_SECONDS`, and stop after the
    batch that ends `Commands.CLEAR_MESSAGES_SECONDS`, so the card can still tell
    the result; a message already gone is skipped, and any other delete Discord
    refuses stops the cleanup with what it deleted so far."""
    deadline = clock() + Commands.CLEAR_MESSAGES_SECONDS
    deleted: list[Found] = []
    handled = 0
    told = clock()
    for batch in delete_batches(found):
        try:
            gone = [discord.Object(id=message.id) for message in batch]
            await channel.delete_messages(gone, reason=reason)
            deleted.extend(batch)
        except discord.NotFound:
            pass
        except discord.HTTPException as error:
            return Cleared(tuple(deleted), failed=error)

        handled += len(batch)
        more = handled < len(found)
        if more and clock() >= deadline:
            return Cleared(tuple(deleted), stopped=True)
        if more and clock() - told >= ViewConstants.PROGRESS_EDIT_SECONDS:
            await progress(len(deleted))
            told = clock()

    return Cleared(tuple(deleted))


def scope_text(filters: Filters, locale: str, capped: bool = False) -> str:
    """Which messages Keiko reads, as the phrase the copy names it by."""
    scopes = "clear_messages.ui.texts.scopes"
    if filters.by == "amount":
        window = number_label(filters.window, locale)
        return fill(ml(f"{scopes}.last", locale), window=window)

    if capped:
        window = number_label(Commands.CLEAR_MESSAGES_READ_MAX, locale)
        return fill(ml(f"{scopes}.capped", locale), window=window)

    period = "everything" if filters.everything else filters.period
    return ml(f"{scopes}.{period}", locale)


def scope_label(by: str, window: Any, period: Any, locale: str) -> str:
    """How many messages or which period the admin picked, as the card's option
    names it."""
    if by == "period":
        return ml(f"clear_messages.ui.texts.periods.{period}", locale)

    label = ml("clear_messages.ui.texts.windows.last", locale)
    return fill(label, window=number_label(window or 0, locale))


def filters_text(
    member_id: Any, kind: str, text: str, locale: str, with_text: bool = False
) -> str:
    """The filters besides how many messages Keiko reads, joined in one phrase, empty
    without any; `with_text` names a text the phrase does not hold."""
    parts = "clear_messages.ui.texts.filters"
    phrases = []
    if member_id:
        phrases.append(fill(ml(f"{parts}.member", locale), member=f"<@{member_id}>"))
    if kind != "any":
        phrases.append(ml(f"{parts}.{kind}", locale))
    if text:
        phrases.append(fill(ml(f"{parts}.text", locale), words=text))
    elif with_text:
        phrases.append(ml(f"{parts}.some_text", locale))
    return join_names(phrases, locale)


def stays_text(scan: Scan, locale: str) -> str:
    """The picked messages that stay because they are pinned, as a line, empty when
    none does."""
    if not scan.pinned:
        return ""

    pinned = ml("clear_messages.ui.texts.stays.pinned", locale)
    return fill(pinned, count=number_label(scan.pinned, locale))


def breakdown_text(cleared: Cleared, scan: Scan, filters: Filters, locale: str) -> str:
    """What a cleanup deleted and what stayed, each group under its heading, empty
    when there is nothing to tell, every line the filters already answer left out:
    who had the most messages and how many were bots' once a member was picked, and
    the kind the admin picked."""
    lines = "clear_messages.ui.texts.breakdown"

    def line(name: str, count: int, **values: str) -> str:
        shown = number_label(count, locale)
        return fill(ml(f"{lines}.{name}", locale), count=shown, **values)

    authors = Counter(message.author_id for message in cleared.deleted)
    top = authors.most_common(Commands.CLEAR_MESSAGES_TOP_AUTHORS)
    by_author = [line("author", count, member=f"<@{who}>") for who, count in top]
    if filters.member_id is not None:
        by_author = []
    kinds = {
        "bots": sum(message.bot for message in cleared.deleted),
        "links": sum(message.link for message in cleared.deleted),
        "attachments": sum(message.attachment for message in cleared.deleted),
    }
    skipped = {filters.kind, "bots" if filters.member_id is not None else ""}
    by_kind = [
        line(kind, count)
        for kind, count in kinds.items()
        if count and kind not in skipped
    ]
    stayed = [line("pinned", scan.pinned)] if scan.pinned else []
    groups = (("authors", by_author), ("kinds", by_kind), ("stayed", stayed))
    return "\n\n".join(
        "\n".join((ml(f"{lines}.{heading}", locale), *shown))
        for heading, shown in groups
        if shown
    )


def record_cleanup(
    guild_id: Any,
    user_id: Any,
    channel_id: Any,
    filters: Filters,
    cleared: Cleared,
    scan: Scan,
) -> None:
    """Record one cleanup as its event: who asked, where, which filters and how many
    went and stayed; the text a filter asked for is never kept, only that there was
    one."""
    analytics.record(
        "messages.cleared",
        guild_id=guild_id,
        cog="clear_messages",
        actor=analytics.actor("user", user_id),
        props={
            "channel_id": str(channel_id),
            "scope": "last" if filters.by == "amount" else "period",
            "window": filters.window if filters.by == "amount" else None,
            "period": filters.period if filters.by == "period" else None,
            "kind": filters.kind,
            "member_id": str(filters.member_id) if filters.member_id else None,
            "with_text": bool(filters.text),
            "deleted": len(cleared.deleted),
            "pinned": scan.pinned,
            "stopped": cleared.stopped,
        },
    )


async def cleanups(guild_id: str) -> list[dict[str, Any]]:
    """The server's cleanups, newest first, as many as a history reads."""
    return await data().events_activity.find_by_guild(
        guild_id,
        cog="clear_messages",
        types=["messages.cleared"],
        limit=Commands.EVENTS_HISTORY_READ_LIMIT,
    )


def month_totals(
    records: Sequence[Mapping[str, Any]], since: datetime
) -> tuple[int, int]:
    """How many messages the cleanups from `since` on deleted, and how many they
    were."""
    month = [record for record in records if _aware(record["ts"]) >= since]
    deleted = sum((record.get("props") or {}).get("deleted") or 0 for record in month)
    return deleted, len(month)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def messages_text(count: int, locale: str) -> str:
    """`count` messages in words, one or many ("1 mensagem", "1.800 mensagens")."""
    return plural_text("clear_messages.ui.texts.messages", count, locale)


def history_fields(records: Sequence[Mapping[str, Any]], locale: str) -> dict[str, str]:
    """Each cleanup as a numbered field: how many went and where, how many messages
    or which period it read and its filters, then who asked and when."""
    lines = "clear_messages.ui.records.history.lines"
    fields = {}
    for number, record in enumerate(records, start=1):
        props = record.get("props") or {}
        deleted = props.get("deleted") or 0
        title = fill(
            ml(f"{lines}.deleted", locale),
            messages=messages_text(deleted, locale),
            channel=f"<#{props.get('channel_id')}>",
        )
        chosen = filters_text(
            props.get("member_id"),
            props.get("kind") or "any",
            "",
            locale,
            with_text=bool(props.get("with_text")),
        )
        scope = scope_label(
            "amount" if props.get("scope") == "last" else "period",
            props.get("window"),
            props.get("period") or "always",
            locale,
        )
        read = fill(
            ml(f"{lines}.{'filters' if chosen else 'scope'}", locale),
            scope=scope,
            filters=chosen,
        )
        actor = record.get("actor") or {}
        by = fill(
            ml(f"{lines}.by", locale),
            user=f"<@{actor.get('id')}>",
            date=discord_time(_aware(record["ts"])),
        )
        fields[f"{number}. {title}"] = "\n".join((read, by))
    return fields


def missing_permissions(interaction: discord.Interaction, locale: str) -> str:
    """The permissions Keiko misses in the channel of `interaction` to clear it, by
    Discord's names in one phrase, empty when it holds them all."""
    granted = interaction.app_permissions
    names = [
        ml(f"texts.permission_names.{permission}", locale)
        for permission in ("manage_messages", "read_message_history")
        if not getattr(granted, permission)
    ]
    return join_names(names, locale)


async def ask(interaction: discord.Interaction) -> None:
    """Open the card of filters, or tell why the channel cannot be cleared now, by
    them or by Keiko."""
    locale = await interaction_language(interaction)
    refusal = _refusal(interaction, locale)
    if refusal is not None:
        settle("refused")
        await interaction.response.send_message(embed=refusal, ephemeral=True)
        return

    zone = await server_zone(str(interaction.guild_id))
    asking = Asking(
        interaction.channel, locale, english_path(interaction.command), zone
    )
    settle("asked")
    await interaction.response.send_message(
        view=FiltersCard(asking, Filters()), ephemeral=True
    )


def _refusal(interaction: discord.Interaction, locale: str) -> discord.Embed | None:
    member = interaction.permissions
    if not (member.manage_messages or member.administrator):
        return response_error_embed("clear_messages.ui.errors.member_lacks", locale)

    missing = missing_permissions(interaction, locale)
    if missing:
        return response_error_embed(
            "clear_messages.ui.errors.keiko_lacks",
            locale,
            facts=command_facts(permissions=missing),
        )

    channel: Any = interaction.channel
    if FiltersCard.cleaning.held(channel.id):
        return response_error_embed("clear_messages.ui.errors.busy", locale)

    return None


class FiltersCard(CardMessage):
    """The card of /clear's filters, drawn as the catalog's `filters`: how many
    messages Keiko reads, whose, which kind and which text, each with its control,
    then Avançar, Histórico and Cancelar; after an Avançar that found nothing, its
    intro says so. `cleaning` holds the channels a cleanup runs in, one at a time."""

    cleaning: ClassVar[KeyedLocks] = KeyedLocks()

    def __init__(
        self, asking: Asking, filters: Filters, scan: Scan | None = None
    ) -> None:
        super().__init__(
            component_frame("filters"), timeout=ViewConstants.SHORT_TIMEOUT_SECONDS
        )
        self.asking = asking
        self.filters = filters
        self._draw(scan)

    def _draw(self, scan: Scan | None) -> None:
        locale = self.asking.locale
        frame = next(
            child for child in self.children if isinstance(child, discord.ui.Container)
        )
        card = "clear_messages.ui.cards.filters"
        shown = command_facts(
            channel=self.asking.channel.mention,
            scope=scope_text(self.filters, locale, scan is not None and scan.capped),
            nothing=scan is not None,
            by=self.filters.by,
        )
        copy = card_copy(card, locale, shown)
        card_header(
            frame, copy.title, copy.description, design.component_picture("filters")
        )
        controls = {
            "by": self._by_select,
            "window": self._window_select,
            "period": self._period_select,
            "member": self._member_select,
            "kind": self._kind_select,
        }
        for name in card_rows_shown(card, shown):
            row = card_row_text(
                f"{card}.rows.{name}", locale, {**shown, **self._value(name)}
            )
            if name in controls:
                card_row(frame, row)
                frame.add_item(discord.ui.ActionRow(controls[name]()))
            else:
                card_row(frame, row, accessory=self._edit_button())
        card_footer(frame, copy.footer)
        self.add_item(discord.ui.ActionRow(*self._buttons()))

    def _value(self, name: str) -> Facts:
        locale = self.asking.locale
        texts = "clear_messages.ui.texts"
        filters = self.filters
        values = {
            "by": ml(f"{texts}.by.{filters.by}", locale),
            "window": scope_label("amount", filters.window, None, locale),
            "period": scope_label("period", None, filters.period, locale),
            "member": f"<@{filters.member_id}>"
            if filters.member_id
            else ml(f"{texts}.everyone", locale),
            "kind": ml(f"{texts}.kinds.{filters.kind}", locale),
            "text": filters.text or ml("texts.empty_value", locale),
        }
        return command_facts(value=values[name])

    def _id(self, name: str) -> str:
        return f"clear_messages:{name}:{self.id}"

    def _placeholder(self, name: str) -> str:
        rows = "clear_messages.ui.cards.filters.rows"
        return ml(f"{rows}.{name}.placeholder", self.asking.locale)

    def _choice(
        self,
        name: str,
        options: Sequence[tuple[str, str, str | None]],
        current: str,
        picked: Callable[[str], Filters],
    ) -> discord.ui.Select[Any]:
        select: discord.ui.Select[Any] = discord.ui.Select(
            custom_id=self._id(name),
            placeholder=self._placeholder(name),
            options=[
                select_option(label, value, hint, default=value == current)
                for value, label, hint in options
            ],
        )

        async def chosen(interaction: discord.Interaction) -> None:
            await self.redraw(interaction, picked(select.values[0]))

        select.callback = chosen  # type: ignore[method-assign]
        return select

    def _by_select(self) -> discord.ui.Select[Any]:
        locale = self.asking.locale
        texts = "clear_messages.ui.texts"
        options = [
            (by, ml(f"{texts}.by.{by}", locale), ml(f"{texts}.by_hints.{by}", locale))
            for by in ("amount", "period")
        ]
        return self._choice(
            "by", options, self.filters.by, lambda by: replace(self.filters, by=by)
        )

    def _window_select(self) -> discord.ui.Select[Any]:
        locale = self.asking.locale
        options = [
            (str(window), scope_label("amount", window, None, locale), None)
            for window in Commands.CLEAR_MESSAGES_WINDOWS
        ]
        return self._choice(
            "window",
            options,
            str(self.filters.window),
            lambda window: replace(self.filters, window=int(window)),
        )

    def _period_select(self) -> discord.ui.Select[Any]:
        locale = self.asking.locale
        hints = "clear_messages.ui.texts.period_hints"
        dates = period_dates(utc_now().astimezone(self.asking.zone), locale)
        options = [
            (
                period,
                scope_label("period", None, period, locale),
                fill(ml(f"{hints}.{period}", locale), **dates),
            )
            for period in ("hour", "day", "week", "month", "always")
        ]
        return self._choice(
            "period",
            options,
            self.filters.period,
            lambda period: replace(self.filters, period=period),
        )

    def _kind_select(self) -> discord.ui.Select[Any]:
        locale = self.asking.locale
        texts = "clear_messages.ui.texts"
        options = [
            (
                kind,
                ml(f"{texts}.kinds.{kind}", locale),
                ml(f"{texts}.kind_hints.{kind}", locale),
            )
            for kind in self.filters.kinds()
        ]
        return self._choice(
            "kind",
            options,
            self.filters.kind,
            lambda kind: replace(self.filters, kind=kind),
        )

    def _member_select(self) -> discord.ui.UserSelect[Any]:
        member = self.filters.member_id
        select: discord.ui.UserSelect[Any] = discord.ui.UserSelect(
            custom_id=self._id("member"),
            placeholder=self._placeholder("member"),
            min_values=0,
            default_values=(
                [discord.SelectDefaultValue.from_user(discord.Object(id=member))]
                if member
                else []
            ),
        )

        async def chosen(interaction: discord.Interaction) -> None:
            member = select.values[0] if select.values else None
            await self.redraw(interaction, self.filters.with_member(member))

        select.callback = chosen  # type: ignore[method-assign]
        return select

    def _edit_button(self) -> discord.ui.Button[Any]:
        shown = design.look("filters", "inside", "edit")

        async def opened(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(TextModal(self))

        return GenericButton(
            ml("buttons.edit.label", self.asking.locale),
            opened,
            button_style(shown.style),
            emoji=shown.emoji or None,
            custom_id=self._id("text"),
        )

    def _buttons(self) -> list[discord.ui.Button[Any]]:
        locale = self.asking.locale
        answers = (
            ("done", self._counted),
            ("history", self._history),
            ("cancel", self._cancelled),
        )
        buttons: list[discord.ui.Button[Any]] = []
        for name, answered in answers:
            shown = design.look("filters", "below", name)
            buttons.append(
                GenericButton(
                    ml(f"buttons.{name}.label", locale),
                    answered,
                    button_style(shown.style),
                    emoji=shown.emoji or None,
                    custom_id=self._id(name),
                )
            )
        return buttons

    async def redraw(self, interaction: discord.Interaction, filters: Filters) -> None:
        """Draw the card again over itself with `filters`."""
        self.stop()
        await interaction.response.edit_message(view=FiltersCard(self.asking, filters))

    async def _history(self, interaction: discord.Interaction) -> None:
        await show_history(interaction, self.asking.locale)

    async def _cancelled(self, interaction: discord.Interaction) -> None:
        self.stop()
        await take_away(interaction)

    async def _counted(self, click: discord.Interaction) -> None:
        asking, filters = self.asking, self.filters
        if filters.unfiltered_always:
            settle("refused")
            line = error_line(
                "clear_messages.ui.errors.always_needs_a_filter", asking.locale
            )
            await click.response.send_message(
                line, ephemeral=True, delete_after=ViewConstants.ACTION_NOTICE_SECONDS
            )
            return

        self.stop()
        async with trace_scope(
            "clear_messages",
            guild_id=click.guild_id,
            user_id=click.user.id,
            source="slash",
            is_admin=is_guild_admin(click.user),
        ):
            counting = response_card(
                "clear_messages.ui.responses.counting",
                asking.locale,
                image=True,
                facts=command_facts(
                    channel=asking.channel.mention,
                    scope=scope_text(filters, asking.locale),
                ),
            )
            redraw = await answer_with(click, counting)
            try:
                now = utc_now().astimezone(asking.zone)
                scan = await read_channel(asking.channel, filters, now)
            except discord.HTTPException:
                failed, rows = _failure(asking)
                await redraw(failed, *rows)
                raise

            if not scan.found:
                settle("nothing")
                await click.edit_original_response(
                    view=FiltersCard(asking, filters, scan)
                )
                return

            settle("counted")
            question = _question(asking, filters, scan)
            await click.edit_original_response(view=question)


class TextModal(discord.ui.Modal):
    """The modal where the admin types the text the messages must hold; an empty one
    takes the filter out."""

    def __init__(self, card: FiltersCard) -> None:
        locale = card.asking.locale
        words = "clear_messages.ui.texts.text_modal"
        super().__init__(
            title=ml(f"{words}.title", locale),
            timeout=ViewConstants.SHORT_TIMEOUT_SECONDS,
        )
        self.card = card
        self.text: discord.ui.TextInput[Any] = discord.ui.TextInput(
            placeholder=ml(f"{words}.placeholder", locale),
            default=card.filters.text,
            required=False,
            max_length=Commands.CLEAR_MESSAGES_TEXT_LENGTH,
        )
        self.add_item(
            discord.ui.Label(
                text=ml(f"{words}.label", locale),
                description=ml(f"{words}.description", locale),
                component=self.text,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Draw the card again with the text typed, or without one when empty."""
        typed = " ".join(self.text.value.split())
        await self.card.redraw(interaction, replace(self.card.filters, text=typed))


def _question(asking: Asking, filters: Filters, scan: Scan) -> Any:
    locale = asking.locale

    async def back(interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(view=FiltersCard(asking, filters))

    async def yes(click: discord.Interaction) -> None:
        await _clear(click, asking, filters, scan)

    return question_card(
        "clear_messages.ui.responses.confirm",
        locale,
        {
            "channel": asking.channel.mention,
            "count": number_label(len(scan.found), locale),
            "messages": messages_text(len(scan.found), locale),
            "everything": filters.everything,
            "filtered": filters.filtered,
            "filters": filters_text(
                filters.member_id, filters.kind, filters.text, locale
            ),
            "scope": scope_text(filters, locale, scan.capped),
            "stays": stays_text(scan, locale),
            "slow": _slow(scan.found),
        },
        None,
        yes,
        back=back,
    )


def _slow(found: Sequence[Found]) -> bool:
    return one_by_one(found, discord.utils.utcnow()) > Commands.CLEAR_MESSAGES_PATIENCE


def _failure(asking: Asking) -> tuple[NamedCard, tuple[discord.ui.Item[Any], ...]]:
    failed = response_error_card("generic", asking.locale)
    items = error_items("generic", asking.locale, admin=False, about=asking.about)
    return failed, action_row(items)


async def _clear(
    click: discord.Interaction, asking: Asking, filters: Filters, scan: Scan
) -> None:
    locale = asking.locale
    total = len(scan.found)
    slow = _slow(scan.found)

    def clearing(deleted: int) -> NamedCard:
        return response_card(
            "clear_messages.ui.responses.clearing",
            locale,
            image=True,
            facts=command_facts(
                channel=asking.channel.mention,
                deleted=number_label(deleted, locale),
                total=number_label(total, locale),
                slow=slow,
            ),
        )

    if FiltersCard.cleaning.held(asking.channel.id):
        busy = response_error_card("clear_messages.ui.errors.busy", locale)
        await answer_with(click, busy)
        return

    async with (
        FiltersCard.cleaning.hold(asking.channel.id),
        trace_scope(
            "clear_messages",
            guild_id=click.guild_id,
            user_id=click.user.id,
            source="slash",
            is_admin=is_guild_admin(click.user),
        ),
    ):
        redraw = await answer_with(click, clearing(0))

        async def progress(deleted: int) -> None:
            await redraw(clearing(deleted))

        reason = fill(
            ml("clear_messages.ui.texts.reason", locale), user=click.user.display_name
        )
        cleared = await delete_found(asking.channel, scan.found, reason, progress)

        if cleared.deleted:
            record_cleanup(
                click.guild_id, click.user.id, asking.channel.id, filters, cleared, scan
            )
        logger.info(
            f"🧹 cleared {len(cleared.deleted)} of {total} message(s)"
            f"{', stopped for time' if cleared.stopped else ''}",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        if cleared.failed is not None:
            failed, rows = _failure(asking)
            await redraw(failed, *rows)
            raise cleared.failed

        settle("cleared")
        told = breakdown_text(cleared, scan, filters, locale)
        done = response_card(
            "clear_messages.ui.responses.cleared",
            locale,
            image=True,
            facts=command_facts(
                channel=asking.channel.mention,
                deleted=number_label(len(cleared.deleted), locale),
                total=number_label(total, locale),
                nothing=not cleared.deleted,
                stopped=cleared.stopped,
                filtered=filters.filtered,
                scope=scope_text(filters, locale, scan.capped),
            ),
            notes=[told] if told else [],
        )
        await redraw(done)


async def show_history(interaction: discord.Interaction, locale: str) -> None:
    """The server's cleanups as a card a page at a time, with how many messages this
    month's cleanups deleted, as the answer to `interaction`."""
    guild_id = str(interaction.guild_id)
    records = await cleanups(guild_id)
    zone = await server_zone(guild_id)
    today = utc_now().astimezone(zone)
    since = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_deleted, month_runs = month_totals(records, since)

    async def fetch(
        _interaction: discord.Interaction, _chosen: str | None
    ) -> list[Any]:
        return list(records)

    browser = RecordsBrowser(
        fetch,
        lambda found, _interaction: history_fields(found, locale),
        copy="clear_messages.ui.records.history",
        facts=command_facts(
            month_messages=messages_text(month_deleted, locale),
            month_cleanups=plural_text(
                "clear_messages.ui.texts.cleanups", month_runs, locale
            ),
            month_runs=month_runs,
        ),
        locale=locale,
    )
    settle("history")
    await browser.send_card(interaction)
