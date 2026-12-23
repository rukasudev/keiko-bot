"""/tela: a member in a call sets up a screen-share room and starts it, Keiko posts its
invite in the channel and hands the owner the room's controls, the owner sets who gets
in and the rest, a member asks to watch a room of picked people, and the rooms service
reports how the room goes, which the invite shows until the room ends."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, TypeVar

import discord
from redis.exceptions import RedisError

from app import bot, logger
from app.constants import Commands, DiscordLimits, ViewConstants
from app.constants import LogTypes as logconstants
from app.core import analytics, design, flows, markdown, metrics, servers
from app.core.cache import (
    claim_redis_key,
    get_data_from_redis,
    release_redis_key,
    set_data_in_redis_with_expiration,
)
from app.core.commands import WebhookEvent, WebhookReply
from app.core.dates import (
    clock_label,
    duration_label,
    next_day_start,
    offset_label,
    utc_now,
)
from app.core.facts import Facts, facts
from app.core.feature_health import missing_permissions
from app.core.servers import interaction_language, server_zone
from app.core.threads import to_thread
from app.core.trace import as_utc, settle, trace_scope
from app.core.utils import (
    discord_time,
    fill,
    find_user,
    format_discord_timestamp,
    holds_a_role,
    is_guild_admin,
    ml,
    plural_text,
    send_dm,
)
from app.data import data
from app.data.collection import Document
from app.data.guild.rooms import OpenedRoom
from app.forms import question_card
from app.integrations.rooms import RoomClaims, room_id
from app.integrations.rooms.client import RoomGone, RoomsUnavailable
from app.ui.buttons import button_look, copy_button, copy_link
from app.ui.control_card import ControlCard, TextModal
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
)
from app.ui.message_actions import routed_button
from app.ui.records import RecordsBrowser

Held = TypeVar("Held")


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("screen_share", **values)


@dataclass(frozen=True)
class Plan:
    """What a room may hold: its plan's name, the most seats an owner may give it
    (None for no limit), the best picture mode it may pick and the most hours it
    lasts (None for no end)."""

    name: str
    viewers: int | None
    quality: str
    hours: int | None


def room_plan(premium: bool) -> Plan:
    """The plan of a room opened in a server with Keiko Premium or without it."""
    if premium:
        return Plan("premium", None, Commands.SCREEN_SHARE_PREMIUM_QUALITY, None)

    return Plan(
        "free",
        max(Commands.SCREEN_SHARE_SEATS),
        Commands.SCREEN_SHARE_FREE_QUALITY,
        Commands.SCREEN_SHARE_HOURS,
    )


@dataclass(frozen=True)
class RoomState:
    """A room as the rooms service holds it, or as its owner sets it up before starting
    it: its id, owner and channel, who gets in (and, for picked people, which members
    and roles), its seats (None for no limit), whether it has a password, its subject,
    when it ends (unix seconds, None for no end), how many people are in it, whether
    its screen is shared and when it started, or was set up before that (unix seconds,
    None when not known)."""

    room: str
    owner_id: str
    channel_id: str
    access: str = "approval"
    seats: int | None = Commands.SCREEN_SHARE_DEFAULT_SEATS
    password: bool = False
    subject: str = ""
    expires_at: int | None = None
    people: int = 0
    sharing: bool = False
    users: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    opened_at: int | None = None


def room_state(room: str, held: Mapping[str, Any], owner_id: str = "") -> RoomState:
    """The room `room` as the service's answer or report `held` describes it."""
    invitees = held.get("invitees") or {}
    expires = held.get("expires_at")
    seats = held.get("seats", Commands.SCREEN_SHARE_DEFAULT_SEATS)
    return RoomState(
        room=room,
        owner_id=str(held.get("owner_id") or owner_id),
        channel_id=str(held.get("ch") or ""),
        access=str(held.get("access") or "approval"),
        seats=int(seats) if seats is not None else None,
        password=bool(held.get("password")),
        subject=str(held.get("subject") or ""),
        expires_at=int(expires) if expires is not None else None,
        people=int(held.get("people") or 0),
        sharing=bool(held.get("sharing")),
        users=tuple(str(user) for user in invitees.get("users") or ()),
        roles=tuple(str(role) for role in invitees.get("roles") or ()),
    )


def room_seconds(
    rooms: Sequence[Mapping[str, Any]], since: datetime, now: datetime
) -> int:
    """How many seconds of `rooms` fell between `since` and `now`: each from its
    opening until it ended, its end came or `now`, whichever was first."""
    used = 0.0
    for room in rooms:
        opened = as_utc(room.get("opened_at"))
        if opened is None:
            continue

        ends = [now]
        ends += [moment for moment in (as_utc(room.get("ended_at")),) if moment]
        ends += [moment for moment in (as_utc(room.get("expires_at")),) if moment]
        used += max(0.0, (min(ends) - max(opened, since)).total_seconds())
    return int(used)


async def open_room(interaction: discord.Interaction, password: str | None) -> None:
    """Hand the member who ran /tela a room to set up and start, or ask first when
    they hold one open already, or tell them why not."""
    locale = await interaction_language(interaction)
    refusal = _refusal(interaction, locale)
    if refusal is not None:
        await _refused(interaction, refusal)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    guild_id, owner_id = str(interaction.guild_id), str(interaction.user.id)
    held = await data().guild_rooms.find_open_rooms(guild_id, owner_id, utc_now())
    zone = await server_zone(guild_id)

    async def shown(view: discord.ui.LayoutView) -> None:
        await interaction.followup.send(view=view, ephemeral=True)

    if held:
        settle("asked")
        await shown(_again(locale, held[0], password, zone))
        return

    await _drafted(interaction, locale, password, zone, shown)


def _refusal(interaction: discord.Interaction, locale: str) -> NamedCard | None:
    if not bot.rooms.configured:
        return _error(locale, "unavailable")

    voice = getattr(interaction.user, "voice", None)
    if voice is None or voice.channel is None:
        return _error(locale, "not_in_call")
    return _cannot_post(interaction, locale)


def _cannot_post(interaction: discord.Interaction, locale: str) -> NamedCard | None:
    threaded = isinstance(interaction.channel, discord.Thread)
    sends = "send_messages_in_threads" if threaded else "send_messages"
    missing = missing_permissions(interaction, locale, ("view_channel", sends))
    return _error(locale, "cannot_post", permissions=missing) if missing else None


def _error(locale: str, name: str, **told: Any) -> NamedCard:
    return response_error_card(
        f"screen_share.ui.errors.{name}",
        locale,
        facts=command_facts(**told) if told else None,
    )


def _again(
    locale: str, current: Document, password: str | None, zone: tzinfo
) -> discord.ui.LayoutView:
    room = str(current["_id"])

    async def kept(click: discord.Interaction) -> None:
        await click.response.defer()
        state = await _live_room(click, locale, room)
        if state is not None:
            view = owner_view(locale, state, click.user, zone, returned=True)
            await click.edit_original_response(view=view)

    async def drafted(click: discord.Interaction) -> None:
        await click.response.defer()

        async def shown(view: discord.ui.LayoutView) -> None:
            await click.edit_original_response(view=view)

        async with _traced(click):
            await _drafted(click, locale, password, zone, shown)

    channel = f"<#{current['channel_id']}>"
    asked: discord.ui.LayoutView = question_card(
        "screen_share.ui.responses.again",
        locale,
        {"channel": channel},
        None,
        kept,
        on_cancel=drafted,
        component="screen_room",
    )
    return asked


def _traced(click: discord.Interaction) -> Any:
    return trace_scope(
        "screen_share",
        guild_id=click.guild_id,
        user_id=click.user.id,
        source="slash",
        is_admin=is_guild_admin(click.user),
    )


async def _drafted(
    interaction: discord.Interaction,
    locale: str,
    password: str | None,
    zone: tzinfo,
    shown: Callable[[discord.ui.LayoutView], Awaitable[None]],
) -> None:
    now = utc_now()
    ends = await _latest_end(interaction, locale, now, shown)
    if ends is None:
        return

    state = RoomState(
        room=room_id(),
        owner_id=str(interaction.user.id),
        channel_id=str(getattr(interaction.channel, "id", "")),
        password=bool(password),
        expires_at=int(ends.timestamp()),
        opened_at=int(now.timestamp()),
    )
    settle("drafted")
    await shown(StartCard(locale, state, password or "", interaction.user, zone))


async def _latest_end(
    interaction: discord.Interaction,
    locale: str,
    now: datetime,
    shown: Callable[[discord.ui.LayoutView], Awaitable[None]],
) -> datetime | None:
    guild_id, owner_id = str(interaction.guild_id), str(interaction.user.id)
    plan = room_plan(servers.has_premium(guild_id))
    longest = now + timedelta(hours=Commands.SCREEN_SHARE_HOURS)
    if plan.hours is None:
        return longest

    used, free_at = await _day_used(guild_id, owner_id, now)
    left = timedelta(hours=Commands.SCREEN_SHARE_DAILY_HOURS, seconds=-used)
    if now + left >= free_at:
        return longest

    if left >= timedelta(minutes=1):
        return min(now + left, longest)

    settle("limited")
    metrics.record_screen_room("screen_share", "limited", plan.name)
    resettable = servers.is_admin_server(guild_id)
    await shown(limit_view(locale, free_at, owner_id, resettable=resettable))
    return None


async def _day_used(
    guild_id: str, owner_id: str, now: datetime
) -> tuple[int, datetime]:
    tomorrow = next_day_start(await server_zone(guild_id), now)
    counted = await _day_counted_from(guild_id, owner_id, tomorrow - timedelta(days=1))
    since = counted - timedelta(hours=Commands.SCREEN_SHARE_HOURS)
    rooms = await data().guild_rooms.find_rooms_since(guild_id, owner_id, since)
    return room_seconds(rooms, counted, now), tomorrow


async def _day_counted_from(guild_id: str, owner_id: str, today: datetime) -> datetime:
    try:
        kept = await to_thread(get_data_from_redis, _day_window(guild_id, owner_id))
    except RedisError:
        return today

    reset = _moment(kept.get("since"))
    return max(today, reset) if reset else today


def _day_window(guild_id: str, owner_id: str) -> str:
    return Commands.REDIS_SCREEN_SHARE_DAY_WINDOW.format(
        guild_id=guild_id, user_id=owner_id
    )


def room_view(
    locale: str,
    state: RoomState,
    avatar: str,
    zone: tzinfo,
    *,
    ended: Mapping[str, Any] | None = None,
) -> CardMessage:
    """The room's invite in its channel: who opened it and how to join, its subject,
    how many are in it and whether it needs a password, then when it expires in the
    server's time zone, with Entrar, which answers whoever taps it with their own way
    in (and Copiar link for a room anyone may ask to enter); once `ended`, how long it
    lasted, when it closed and no button."""
    shown = _room_facts(locale, state, zone, ended)
    key = "screen_share.ui.cards.room"
    copy = card_copy(key, locale, shown)
    picture = avatar or design.component_picture("screen_room")
    card = replace(component_frame("screen_room"), thumbnail=picture)
    card_header(card.container, copy.title, copy.description, picture)
    lines = {
        name: card_row_text(f"{key}.rows.{name}", locale, shown)
        for name in card_rows_shown(key, shown)
    }
    closing = ("expires", "closed")
    details = [line for name, line in lines.items() if name not in closing]
    if details:
        card_row(card.container, "\n".join(details))
    for name in closing:
        if name in lines:
            card_footer(card.container, lines[name])
    return CardMessage(card, *_room_buttons(locale, state, ended is not None))


def _room_facts(
    locale: str, state: RoomState, zone: tzinfo, ended: Mapping[str, Any] | None
) -> Facts:
    phase = "over" if ended is not None else "live" if state.sharing else "waiting"
    lasted = int((ended or {}).get("seconds") or 0)
    opened = _moment(state.opened_at) or utc_now()
    ends = (
        opened + timedelta(seconds=lasted)
        if ended is not None
        else _moment(state.expires_at)
    )
    return command_facts(
        state=phase,
        reason=str((ended or {}).get("reason") or "none"),
        access=state.access,
        subject=state.subject,
        host=f"<@{state.owner_id}>",
        headcount=state.people,
        in_room=plural_text("screen_share.ui.texts.in_room", state.people, locale),
        time=clock_label(ends, zone) if ends else "",
        zone=offset_label(ends or opened, zone),
        endless=state.expires_at is None,
        password=state.password,
        duration=duration_label(lasted, locale),
    )


def _moment(unix: int | None) -> datetime | None:
    return datetime.fromtimestamp(unix, timezone.utc) if unix is not None else None


def _room_buttons(
    locale: str, state: RoomState, over: bool
) -> tuple[discord.ui.ActionRow[Any], ...]:
    if over:
        return ()

    enter = _routed("room_enter", state.room, "enter", locale)
    if state.access == "invite":
        return (discord.ui.ActionRow(enter),)

    copied = _routed("room_copy", state.room, "copy", locale)
    return (discord.ui.ActionRow(enter, copied),)


def _routed(action: str, about: str, button: str, locale: str) -> Any:
    block = f"screen_share.ui.buttons.{button}"
    return routed_button(
        action, about, ml(f"{block}.label", locale), button_look(block)
    )


def owner_view(
    locale: str,
    state: RoomState,
    owner: Any,
    zone: tzinfo,
    *,
    password_shown: str = "",
    saved: bool = False,
    returned: bool = False,
) -> CardMessage:
    """The controls of a started room, only its owner sees: its settings with the one
    Editar that opens them, then the block Sala ao vivo with its id, its link with
    Copiar link beside it (for a room anyone may ask to enter) and how many are in it,
    then one row of Ir para a sala, Minhas salas and Encerrar sala."""
    card = component_frame("screen_room")
    look = design.look("screen_room", "inside", "edit")
    edit = routed_button(
        "room_settings", state.room, ml("buttons.edit.label", locale), look
    )
    shown = OwnerCard(started=True, saved=saved, returned=returned)
    _draw_owner(card.container, locale, state, zone, edit, shown, password_shown)
    return CardMessage(card, *_owner_buttons(locale, state, owner))


@dataclass(frozen=True)
class OwnerCard:
    """Which owner's card is drawn: the room set up before it starts, or started, and
    then right after a save or after coming back to it from a second /tela."""

    started: bool
    saved: bool = False
    returned: bool = False


def _draw_owner(
    frame: discord.ui.Container[Any],
    locale: str,
    state: RoomState,
    zone: tzinfo,
    edit: Any,
    shown: OwnerCard,
    password_shown: str = "",
) -> None:
    key = "screen_share.ui.cards.owner"
    card = {
        "started": shown.started,
        "access": state.access,
        "saved": shown.saved,
        "returned": shown.returned,
        "room": state.room,
        "subject": state.subject,
        "endless": state.expires_at is None,
        "headcount": state.people,
    }
    told = command_facts(**card)
    copy = card_copy(key, locale, told)
    picture = design.component_picture("screen_room")
    card_header(frame, copy.title, copy.description, picture, copy.note)
    values = _owner_values(locale, state, zone, password_shown)
    lines = {
        name: card_row_text(
            f"{key}.rows.{name}", locale, command_facts(**card, value=values[name])
        )
        for name in card_rows_shown(key, told)
    }
    live = ("room", "link", "people")
    heading = markdown.block_heading(ml("screen_share.ui.texts.settings", locale))
    settings = [line for name, line in lines.items() if name not in live]
    card_row(frame, "\n".join((heading, *settings)), edit)
    if "room" in lines:
        _draw_live(frame, locale, state, lines)
    card_footer(frame, copy.footer)


def _draw_live(
    frame: discord.ui.Container[Any],
    locale: str,
    state: RoomState,
    lines: Mapping[str, str],
) -> None:
    heading = markdown.block_heading(ml("screen_share.ui.texts.live", locale))
    if "link" not in lines:
        card_row(frame, "\n".join((heading, lines["room"], lines["people"])))
        return

    copied = _routed("room_copy", state.room, "copy", locale)
    card_row(frame, "\n".join((heading, lines["room"])))
    card_row(frame, lines["link"], copied, separated=False)
    card_row(frame, lines["people"], separated=False)


def _owner_values(
    locale: str, state: RoomState, zone: tzinfo, password_shown: str
) -> dict[str, str]:
    texts = "screen_share.ui.texts"
    ends = _moment(state.expires_at)
    ending = (
        _ending_label(locale, state, ends, zone)
        if ends
        else ml(f"{texts}.durations.endless", locale)
    )
    password = (
        _password_value(locale, state.password, password_shown)
        if state.password or password_shown
        else ml(f"{texts}.no_password", locale)
    )
    return {
        "access": ml(f"{texts}.access.{state.access}", locale),
        "seats": seats_label(state.seats, locale),
        "password": password,
        "subject": state.subject,
        "ends": ending,
        "room": state.room,
        "link": bot.rooms.public_link(state.room),
        "people": plural_text(f"{texts}.people", state.people, locale),
    }


def _ending_label(locale: str, state: RoomState, ends: datetime, zone: tzinfo) -> str:
    ending = clock_label(ends, zone)
    if not _cut_short(state):
        return ending

    return fill(
        ml("screen_share.ui.texts.ends_early", locale),
        time=ending,
        hours=Commands.SCREEN_SHARE_DAILY_HOURS,
    )


def _cut_short(state: RoomState) -> bool:
    return _room_length(state) < Commands.SCREEN_SHARE_HOURS * 3600


def _room_length(state: RoomState) -> int:
    longest = Commands.SCREEN_SHARE_HOURS * 3600
    if state.expires_at is None or state.opened_at is None:
        return longest

    return state.expires_at - state.opened_at


def _password_value(locale: str, password: bool, shown: str) -> str:
    if shown:
        return f"||{discord.utils.escape_markdown(shown)}||"

    if password:
        return ml("screen_share.ui.texts.password_set", locale)
    return ml("texts.empty_value", locale)


def seats_label(seats: int | None, locale: str) -> str:
    """How many seats a room has, in words ("Até 10 pessoas", "Sem limite")."""
    if seats is None:
        return ml("screen_share.ui.texts.seats.endless", locale)

    return fill(ml("screen_share.ui.texts.seats.limited", locale), count=seats)


def _owner_buttons(
    locale: str, state: RoomState, owner: Any
) -> tuple[discord.ui.ActionRow[Any], ...]:
    link = bot.rooms.personal_link(_claims(state, "owner", owner))
    room_link = copy_link("screen_share.ui.buttons.go", link, locale)
    history = _routed("room_history", state.room, "history", locale)
    end = _routed("room_end", state.room, "end", locale)
    return (discord.ui.ActionRow(room_link, history, end),)


def _claims(state: RoomState, role: str, member: Any) -> RoomClaims:
    now = int(utc_now().timestamp())
    expires = (
        state.expires_at + Commands.SCREEN_SHARE_TOKEN_GRACE_SECONDS
        if state.expires_at is not None
        else now + Commands.SCREEN_SHARE_ENDLESS_TOKEN_SECONDS
    )
    return RoomClaims(
        room=state.room,
        role=role,
        user_id=str(member.id),
        name=_shown_name(member),
        issued_at=now,
        expires_at=expires,
        avatar=_avatar_hash(member),
    )


def _avatar_hash(member: Any) -> str:
    avatar = getattr(member, "avatar", None)
    return str(getattr(avatar, "key", "") or "") if avatar else ""


def _shown_name(member: Any) -> str:
    return str(getattr(member, "display_name", "") or member.name)[
        : Commands.SCREEN_SHARE_NAME_LENGTH
    ]


def limit_view(
    locale: str, free_at: datetime, owner_id: str, *, resettable: bool = False
) -> CardMessage:
    """The card that tells a member their room time of the day is up, when it comes
    back and that Keiko Premium has no limit, with Minhas salas, and Resetar tempo de
    sala when `resettable` (Keiko's admin server)."""
    key = "screen_share.ui.cards.limit"
    shown = command_facts(
        hours=Commands.SCREEN_SHARE_DAILY_HOURS,
        free_at=format_discord_timestamp(free_at),
        premium=ml("texts.premium", locale),
    )
    copy = card_copy(key, locale, shown)
    card = component_frame("screen_room")
    card_header(
        card.container,
        copy.title,
        copy.description,
        design.component_picture("screen_room"),
    )
    for name in card_rows_shown(key, shown):
        card_row(card.container, card_row_text(f"{key}.rows.{name}", locale, shown))
    card_footer(card.container, copy.footer)
    buttons = [_routed("room_history", owner_id, "history", locale)]
    if resettable:
        buttons.append(_routed("room_reset", owner_id, "reset", locale))
    return CardMessage(card, discord.ui.ActionRow(*buttons))


async def reset_room_time(interaction: discord.Interaction, about: str) -> None:
    """Give the member who tapped Resetar tempo de sala, on Keiko's admin server only,
    their whole room time of the day back there, counted again from now until the
    day ends, and say so over the message."""
    del about
    guild_id, owner_id = str(interaction.guild_id), str(interaction.user.id)
    if not servers.is_admin_server(guild_id):
        settle("refused")
        await interaction.response.defer()
        return

    locale = await interaction_language(interaction)
    now = utc_now()
    tomorrow = next_day_start(await server_zone(guild_id), now)
    lasts = max(1, int((tomorrow - now).total_seconds()))
    since = {"since": int(now.timestamp())}
    await to_thread(
        set_data_in_redis_with_expiration, _day_window(guild_id, owner_id), since, lasts
    )
    settle("reset")
    card = response_card(
        "screen_share.ui.responses.reset",
        locale,
        facts=command_facts(hours=Commands.SCREEN_SHARE_DAILY_HOURS),
        component="screen_room",
        image=True,
    )
    await interaction.response.edit_message(view=CardMessage(card))


async def _live_room(
    interaction: discord.Interaction, locale: str, room: str
) -> RoomState | None:
    held = await _reached(interaction, locale, room, bot.rooms.get(room))
    if held is None:
        return None

    state = room_state(room, held)
    if state.owner_id != str(interaction.user.id):
        await _told(interaction, locale, "not_owner")
        return None

    kept = await data().guild_rooms.find_room(room) or {}
    opened = as_utc(kept.get("opened_at"))
    return replace(state, opened_at=int(opened.timestamp()) if opened else None)


async def _reached(
    interaction: discord.Interaction,
    locale: str,
    room: str,
    asked: Awaitable[Held],
    refusal: str = "unavailable",
) -> Held | None:
    try:
        return await asked
    except RoomGone:
        await _told(interaction, locale, "over")
        await _found_gone(room)
    except RoomsUnavailable:
        await _told(interaction, locale, refusal)
    return None


async def _found_gone(room: str) -> None:
    kept = await data().guild_rooms.find_room(room)
    if kept is None or kept.get("state") != "open":
        return

    now = utc_now()
    ended_at = min(as_utc(kept.get("expires_at")) or now, now)
    await data().guild_rooms.end_room(room, ended_at, "expired")
    await _turned_over(kept, ended_at, "expired")


async def _told(interaction: discord.Interaction, locale: str, error: str) -> None:
    await _refused(interaction, _error(locale, error))


async def _refused(interaction: discord.Interaction, card: NamedCard) -> None:
    settle("refused")
    if interaction.response.is_done():
        await interaction.followup.send(view=CardMessage(card), ephemeral=True)
        return

    await interaction.response.send_message(view=CardMessage(card), ephemeral=True)


async def open_settings(interaction: discord.Interaction, about: str) -> None:
    """Draw the settings of a started room over its owner's card, and save them on
    Confirmar."""
    locale = await interaction_language(interaction)
    await interaction.response.defer()
    state = await _live_room(interaction, locale, about.partition(":")[0])
    if state is None:
        return

    zone = await server_zone(str(interaction.guild_id))

    async def saved(click: discord.Interaction, draft: Draft | None) -> None:
        if draft is None:
            view = owner_view(locale, state, click.user, zone)
            await click.response.edit_message(view=view)
            return

        await click.response.defer()
        changed = draft.changes(state, utc_now())
        if "invitees" in changed:
            current = await _live_room(click, locale, state.room)
            if current is None:
                return

            changed["invitees"] = draft.invitees(state, current)
        fresh = await _changed(click, locale, state, changed) if changed else state
        if fresh is None:
            return

        settle("saved" if changed else "kept")
        view = owner_view(
            locale,
            fresh,
            click.user,
            zone,
            password_shown=draft.password or "",
            saved=bool(changed),
        )
        await click.edit_original_response(view=view)

    settle("settings")
    view = SettingsCard(locale, state, Draft.from_state(state), zone, saved)
    await interaction.edit_original_response(view=view)


@dataclass(frozen=True)
class Draft:
    """What the owner picked on the settings card and has not saved: who gets in, the
    members and roles picked, the subject, the password typed (None keeps the room's,
    empty takes it out), the seats and whether the room has no end."""

    access: str
    users: tuple[str, ...]
    roles: tuple[str, ...]
    subject: str
    password: str | None
    seats: int | None
    endless: bool

    @classmethod
    def from_state(cls, state: RoomState, password: str | None = None) -> Draft:
        """The draft of a room as it is, with the password its owner typed when they
        typed one here."""
        return cls(
            access=state.access,
            users=state.users,
            roles=state.roles,
            subject=state.subject,
            password=password,
            seats=state.seats,
            endless=state.expires_at is None,
        )

    def changes(self, state: RoomState, now: datetime) -> dict[str, Any]:
        """What the service's `update` takes to bring `state` to this draft."""
        changed: dict[str, Any] = {}
        if self.access != state.access:
            changed["access"] = self.access
        if (self.users, self.roles) != (state.users, state.roles):
            changed["invitees"] = self.invitees(state, state)
        if self.subject != state.subject:
            changed["subject"] = self.subject or None
        if self.password is not None:
            changed["password"] = self.password or None
        if self.seats != state.seats:
            changed["seats"] = self.seats
        if self.endless != (state.expires_at is None):
            later = now + timedelta(hours=Commands.SCREEN_SHARE_HOURS)
            changed["expires_at"] = None if self.endless else int(later.timestamp())
        return changed

    def invitees(self, opened: RoomState, current: RoomState) -> dict[str, list[str]]:
        """The people and roles of `current` with what this draft added to and took
        off the ones it `opened` with."""
        return {
            "users": _brought(current.users, opened.users, self.users),
            "roles": _brought(current.roles, opened.roles, self.roles),
        }

    def applied(self, state: RoomState, now: datetime) -> RoomState:
        """`state`, a room not started yet, as this draft sets it up."""
        later = int((now + timedelta(hours=Commands.SCREEN_SHARE_HOURS)).timestamp())
        password = state.password if self.password is None else bool(self.password)
        return replace(
            state,
            access=self.access,
            users=self.users,
            roles=self.roles,
            subject=self.subject,
            password=password,
            seats=self.seats,
            expires_at=None if self.endless else state.expires_at or later,
        )


def _brought(
    current: Sequence[str], opened: Sequence[str], picked: Sequence[str]
) -> list[str]:
    dropped = set(opened) - set(picked)
    kept = [one for one in current if one not in dropped]
    return list(dict.fromkeys([*kept, *(one for one in picked if one not in opened)]))


Saved = Callable[[discord.Interaction, Draft | None], Awaitable[None]]


class StartCard(ControlCard):
    """A room its owner sets up before starting it, drawn as the owner's card: its
    settings with the one Editar that opens them, then Iniciar sala, which creates the
    room, posts its invite and turns the card into the started room's controls, and
    Minhas salas. Nothing exists outside this card until Iniciar sala: a room nobody
    starts is forgotten when the card's buttons expire."""

    def __init__(
        self, locale: str, state: RoomState, password: str, owner: Any, zone: tzinfo
    ) -> None:
        super().__init__(
            "screen_room",
            "screen_share.ui.cards.owner",
            locale,
            ViewConstants.LONG_TIMEOUT_SECONDS,
        )
        self.state = state
        self.password = password
        self.owner = owner
        self.zone = zone
        shown = OwnerCard(started=False)
        look = design.look("screen_room", "inside", "edit")
        edit = self.edit_button("settings", look, self._set)
        _draw_owner(self.frame, locale, state, zone, edit, shown, password)
        start = copy_button(
            "screen_share.ui.buttons.start",
            self._started,
            locale,
            custom_id=self.control_id("start"),
        )
        history = _routed("room_history", str(owner.id), "history", locale)
        self.add_item(discord.ui.ActionRow(start, history))

    async def _set(self, interaction: discord.Interaction) -> None:
        draft = Draft.from_state(self.state, self.password or None)
        card = SettingsCard(
            self.locale, self.state, draft, self.zone, self._saved, started=False
        )
        await interaction.response.edit_message(view=card)

    async def _saved(
        self, interaction: discord.Interaction, draft: Draft | None
    ) -> None:
        self.stop()
        state = self.state if draft is None else draft.applied(self.state, utc_now())
        password = self.password
        if draft is not None and draft.password is not None:
            password = draft.password
        card = StartCard(self.locale, state, password, self.owner, self.zone)
        await interaction.response.edit_message(view=card)

    async def _started(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.defer()

        async def shown(view: discord.ui.LayoutView) -> None:
            await interaction.edit_original_response(view=view)

        async with _traced(interaction):
            await _start_room(
                interaction, self.locale, self.state, self.password, self.zone, shown
            )


async def _start_room(
    interaction: discord.Interaction,
    locale: str,
    drafted: RoomState,
    password: str,
    zone: tzinfo,
    shown: Callable[[discord.ui.LayoutView], Awaitable[None]],
) -> None:
    guild_id, owner = str(interaction.guild_id), interaction.user
    plan = room_plan(servers.has_premium(guild_id))
    now = utc_now()
    ends = await _latest_end(interaction, locale, now, shown)
    if ends is None:
        return

    refusal = _cannot_post(interaction, locale)
    if refusal is not None:
        settle("refused")
        await shown(CardMessage(refusal))
        return

    open_rooms = await data().guild_rooms.find_open_rooms(guild_id, str(owner.id), now)
    state = replace(
        drafted,
        expires_at=None if drafted.expires_at is None else int(ends.timestamp()),
        opened_at=int(now.timestamp()),
    )
    try:
        await bot.rooms.create(
            state.room, _created(interaction, locale, plan, state, password)
        )
    except (RoomsUnavailable, RoomGone):
        settle("unavailable")
        await shown(CardMessage(_error(locale, "unavailable")))
        return

    try:
        await _posted(interaction, locale, plan, state, now, zone)
    except Exception:
        with suppress(RoomsUnavailable, RoomGone):
            await bot.rooms.end(state.room, "owner")
        await shown(CardMessage(_error(locale, "unavailable")))
        raise

    for held in open_rooms:
        await _replaced(held)
    metrics.record_screen_room("screen_share", "opened", plan.name)
    settle("opened")
    await shown(owner_view(locale, state, owner, zone, password_shown=password))


async def _replaced(kept: Mapping[str, Any]) -> None:
    try:
        await end_room(kept, "replaced")
    except RoomsUnavailable as error:
        logger.warn(
            f"screen room {kept['_id']} stays open beside a new one: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


async def _posted(
    interaction: discord.Interaction,
    locale: str,
    plan: Plan,
    state: RoomState,
    now: datetime,
    zone: tzinfo,
) -> None:
    channel: Any = interaction.channel
    view = room_view(locale, state, _avatar_url(interaction.user), zone)
    message = await channel.send(
        view=view, allowed_mentions=discord.AllowedMentions.none()
    )
    flows.posted(interaction, message)
    try:
        await data().guild_rooms.insert_room(
            OpenedRoom(
                room=state.room,
                guild_id=str(interaction.guild_id),
                owner_id=state.owner_id,
                channel_id=state.channel_id,
                message_id=str(message.id),
                plan=plan.name,
                opened_at=now,
                expires_at=_moment(state.expires_at),
            )
        )
    except Exception:
        with suppress(discord.HTTPException):
            await message.delete()
        raise


def _avatar_url(member: Any) -> str:
    shown = getattr(member, "display_avatar", None)
    return str(getattr(shown, "url", "") or "") if shown else ""


def _created(
    interaction: discord.Interaction,
    locale: str,
    plan: Plan,
    state: RoomState,
    password: str,
) -> dict[str, Any]:
    owner: Any = interaction.user
    guild: Any = interaction.guild
    named: dict[str, Any] = {"id": state.owner_id, "name": _shown_name(owner)}
    avatar = _avatar_hash(owner)
    if avatar:
        named["av"] = avatar
    icon = getattr(getattr(guild, "icon", None), "key", None)
    return {
        "owner": named,
        "g": str(interaction.guild_id),
        "ch": state.channel_id,
        "lc": locale,
        "plan": plan.name,
        "limits": {
            "viewers": plan.viewers,
            "quality": plan.quality,
            "hours": plan.hours,
        },
        "expires_at": state.expires_at,
        "password": password or None,
        "access": state.access,
        "invitees": {"users": list(state.users), "roles": list(state.roles)},
        "seats": state.seats,
        "subject": state.subject or None,
        "server": {
            "name": str(getattr(guild, "name", "")),
            "icon": icon if isinstance(icon, str) else None,
        },
    }


class SettingsCard(ControlCard):
    """The room's settings, drawn as the catalog's `screen_room`: who gets in (and,
    for picked people, the members and the roles), the subject, the password, the
    seats and how long it lasts, each with its control, then Confirmar and Voltar,
    both handed to `saved` (Voltar with no draft); a pick only Keiko Premium gives is
    told under the card and left as it was."""

    def __init__(
        self,
        locale: str,
        state: RoomState,
        draft: Draft,
        zone: tzinfo,
        saved: Saved,
        *,
        started: bool = True,
    ) -> None:
        super().__init__(
            "screen_room",
            "screen_share.ui.cards.settings",
            locale,
            ViewConstants.LONG_TIMEOUT_SECONDS,
        )
        self.state = state
        self.draft = draft
        self.zone = zone
        self.saved = saved
        self.started = started
        self._draw()

    def _draw(self) -> None:
        frame = self.frame
        copy = card_copy(self.block, self.locale, command_facts(started=self.started))
        card_header(
            frame, copy.title, copy.description, design.component_picture("screen_room")
        )
        for name, value in self._values():
            line = card_row_text(
                f"{self.block}.rows.{name}", self.locale, command_facts(value=value)
            )
            if name in ("subject", "password"):
                card_row(frame, line, self._typed_button(name))
                continue

            card_row(frame, line)
            for control in self._controls(name):
                frame.add_item(discord.ui.ActionRow(control))
        card_footer(frame, copy.footer)
        answers = self.answers(
            (
                "confirm",
                design.look("screen_room", "below", "confirm"),
                self._confirmed,
            ),
            ("back", design.look("screen_room", "below", "back"), self._back),
        )
        self.add_item(answers)

    def _values(self) -> list[tuple[str, str]]:
        locale, draft = self.locale, self.draft
        texts = "screen_share.ui.texts"
        password = (
            _password_value(locale, self.state.password, "")
            if draft.password is None
            else _password_value(locale, False, draft.password)
        )
        return [
            ("access", ml(f"{texts}.access.{draft.access}", locale)),
            ("subject", draft.subject or ml("texts.empty_value", locale)),
            ("password", password),
            ("seats", seats_label(draft.seats, locale)),
            ("duration", self._duration_label(draft.endless)),
        ]

    def _duration_label(self, endless: bool) -> str:
        texts = "screen_share.ui.texts"
        if endless:
            return ml(f"{texts}.durations.endless", self.locale)

        ends = _moment(self.state.expires_at) or utc_now() + timedelta(
            hours=Commands.SCREEN_SHARE_HOURS
        )
        return fill(
            ml(f"{texts}.ends_in", self.locale),
            duration=_length_label(self.locale, self.state),
            time=_ending_label(self.locale, self.state, ends, self.zone),
        )

    def _controls(self, name: str) -> list[discord.ui.Item[Any]]:
        if name == "access":
            chosen: list[discord.ui.Item[Any]] = [self._access_select()]
            if self.draft.access == "invite":
                chosen += [self._member_select(), self._role_select()]
            return chosen

        if name == "seats":
            return [self._seats_select()]
        return [self._duration_select()]

    def _access_select(self) -> discord.ui.Select[Any]:
        texts = "screen_share.ui.texts"
        options = [
            (
                access,
                ml(f"{texts}.access.{access}", self.locale),
                ml(f"{texts}.access_hints.{access}", self.locale),
            )
            for access in ("approval", "invite")
        ]

        async def picked(interaction: discord.Interaction, access: str) -> None:
            await self.redraw(interaction, replace(self.draft, access=access))

        return self.choice("access", options, self.draft.access, picked)

    def _member_select(self) -> discord.ui.UserSelect[Any]:
        select: discord.ui.UserSelect[Any] = discord.ui.UserSelect(
            custom_id=self.control_id("members"),
            placeholder=ml("screen_share.ui.texts.choose.members", self.locale),
            min_values=0,
            max_values=DiscordLimits.SELECT_VALUES,
            default_values=[
                discord.SelectDefaultValue.from_user(discord.Object(id=int(user)))
                for user in self.draft.users[: DiscordLimits.SELECT_VALUES]
            ],
        )
        hidden = self.draft.users[DiscordLimits.SELECT_VALUES :]

        async def chosen(interaction: discord.Interaction) -> None:
            picked = [str(member.id) for member in select.values]
            users = tuple(dict.fromkeys((*picked, *hidden)))
            await self.redraw(interaction, replace(self.draft, users=users))

        select.callback = chosen  # type: ignore[method-assign]
        return select

    def _role_select(self) -> discord.ui.RoleSelect[Any]:
        select: discord.ui.RoleSelect[Any] = discord.ui.RoleSelect(
            custom_id=self.control_id("roles"),
            placeholder=ml("screen_share.ui.texts.choose.roles", self.locale),
            min_values=0,
            max_values=DiscordLimits.SELECT_VALUES,
            default_values=[
                discord.SelectDefaultValue.from_role(discord.Object(id=int(role)))
                for role in self.draft.roles
            ],
        )

        async def chosen(interaction: discord.Interaction) -> None:
            roles = tuple(str(role.id) for role in select.values)
            await self.redraw(interaction, replace(self.draft, roles=roles))

        select.callback = chosen  # type: ignore[method-assign]
        return select

    def _seats_select(self) -> discord.ui.Select[Any]:
        premium = ml("texts.premium", self.locale)
        options: list[tuple[str, str, str | None]] = [
            (str(seats), seats_label(seats, self.locale), None)
            for seats in Commands.SCREEN_SHARE_SEATS
        ]
        options.append(("endless", f"{seats_label(None, self.locale)} {premium}", None))
        current = str(self.draft.seats) if self.draft.seats is not None else "endless"

        async def picked(interaction: discord.Interaction, value: str) -> None:
            if value == "endless" and not self._premium(interaction):
                await self._refused(interaction, seats_label(None, self.locale))
                return

            seats = None if value == "endless" else int(value)
            await self.redraw(interaction, replace(self.draft, seats=seats))

        return self.choice("seats", options, current, picked)

    def _duration_select(self) -> discord.ui.Select[Any]:
        texts = "screen_share.ui.texts.durations"
        premium = ml("texts.premium", self.locale)
        hours = _length_label(self.locale, self.state)
        endless = ml(f"{texts}.endless", self.locale)
        options: list[tuple[str, str, str | None]] = [
            ("hours", hours, None),
            ("endless", f"{endless} {premium}", None),
        ]

        async def picked(interaction: discord.Interaction, value: str) -> None:
            if value == "endless" and not self._premium(interaction):
                await self._refused(interaction, endless)
                return

            endless_picked = value == "endless"
            await self.redraw(interaction, replace(self.draft, endless=endless_picked))

        current = "endless" if self.draft.endless else "hours"
        return self.choice("duration", options, current, picked)

    def _premium(self, interaction: discord.Interaction) -> bool:
        return servers.has_premium(str(interaction.guild_id))

    async def _refused(self, interaction: discord.Interaction, option: str) -> None:
        settle("refused")
        await self.redraw(interaction, self.draft)
        line = error_line(
            "premium_option", self.locale, facts=command_facts(option=option)
        )
        await interaction.followup.send(line, ephemeral=True)

    def _typed_button(self, name: str) -> discord.ui.Button[Any]:
        async def typed(interaction: discord.Interaction, text: str) -> None:
            draft = self.draft
            changed = (
                replace(draft, subject=text)
                if name == "subject"
                else replace(draft, password=text)
            )
            await self.redraw(interaction, changed)

        async def opened(interaction: discord.Interaction) -> None:
            draft = self.draft
            modal = _room_modal(
                self.locale, name, draft.subject, draft.password or "", typed
            )
            await interaction.response.send_modal(modal)

        look = design.look("screen_room", "inside", "edit")
        return self.edit_button(name, look, opened)

    async def redraw(self, interaction: discord.Interaction, draft: Draft) -> None:
        """Draw the card again over itself with `draft`."""
        self.stop()
        view = SettingsCard(
            self.locale,
            self.state,
            draft,
            self.zone,
            self.saved,
            started=self.started,
        )
        await interaction.response.edit_message(view=view)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.stop()
        await self.saved(interaction, None)

    async def _confirmed(self, interaction: discord.Interaction) -> None:
        self.stop()
        await self.saved(interaction, self.draft)


def _length_label(locale: str, state: RoomState) -> str:
    if _cut_short(state):
        return duration_label(_room_length(state), locale)

    return fill(
        ml("screen_share.ui.texts.durations.hours", locale),
        hours=Commands.SCREEN_SHARE_HOURS,
    )


def _room_modal(
    locale: str,
    name: str,
    subject: str,
    password: str,
    typed: Callable[[discord.Interaction, str], Awaitable[None]],
) -> TextModal:
    texts = "screen_share.ui.texts"
    if name == "subject":
        return TextModal(
            f"{texts}.subject_modal",
            locale,
            subject,
            typed,
            min_length=1,
            max_length=Commands.SCREEN_SHARE_SUBJECT_LENGTH,
        )

    shortest, longest = Commands.SCREEN_SHARE_PASSWORD_LENGTH
    return TextModal(
        f"{texts}.password_modal",
        locale,
        password,
        typed,
        min_length=shortest,
        max_length=longest,
    )


async def _changed(
    interaction: discord.Interaction,
    locale: str,
    state: RoomState,
    changed: Mapping[str, Any],
) -> RoomState | None:
    async def brought() -> Mapping[str, Any]:
        await bot.rooms.update(state.room, changed)
        return await bot.rooms.get(state.room)

    held = await _reached(interaction, locale, state.room, brought())
    if held is None:
        return None

    fresh = replace(
        room_state(state.room, held, state.owner_id), opened_at=state.opened_at
    )
    if "expires_at" in changed:
        await data().guild_rooms.change_room(state.room, _moment(fresh.expires_at))
    await redraw_invite(state.room, fresh)
    return fresh


async def copy_room_link(interaction: discord.Interaction, about: str) -> None:
    """Answer whoever tapped Copiar link with the room's link, privately."""
    locale = await interaction_language(interaction)
    kept = await data().guild_rooms.find_room(about)
    if kept is None or not _still_open(kept):
        await _told(interaction, locale, "over")
        return

    settle("copied")
    told = command_facts(
        host=f"<@{kept['owner_id']}>", link=bot.rooms.public_link(about)
    )
    card = response_card(
        "screen_share.ui.responses.link",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    await interaction.response.send_message(view=CardMessage(card), ephemeral=True)


def _still_open(kept: Mapping[str, Any] | None) -> bool:
    if not kept or kept.get("state") != "open":
        return False

    ends = as_utc(kept.get("expires_at"))
    return ends is None or ends > utc_now()


async def enter_room(interaction: discord.Interaction, about: str) -> None:
    """Answer whoever tapped Entrar, privately, with their own way in: the room's
    owner with the link that enters as its owner, a member of a room whoever asks may
    enter with a link that knocks with their Discord name and picture, a picked member
    of a room of picked people with their own link, and anyone else there with the
    offer to ask the owner to watch."""
    locale = await interaction_language(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    held = await _reached(interaction, locale, about, bot.rooms.get(about))
    if held is None:
        return

    state = room_state(about, held)
    member: Any = interaction.user
    owner = command_facts(host=f"<@{state.owner_id}>")
    if state.access == "invite" and not _invited(state, member):
        settle("not_invited")
        card = response_error_card(
            "screen_share.ui.errors.not_invited", locale, facts=owner
        )
        ask = _routed("room_ask", about, "ask", locale)
        view = CardMessage(card, discord.ui.ActionRow(ask))
        await interaction.followup.send(view=view, ephemeral=True)
        return

    settle("entered")
    view = _guest_view(locale, state, member, "guest", _entry_link(state, member))
    await interaction.followup.send(view=view, ephemeral=True)


def _invited(state: RoomState, member: Any) -> bool:
    return str(member.id) in (state.owner_id, *state.users) or holds_a_role(
        member, state.roles
    )


def _entry_link(state: RoomState, member: Any) -> str:
    if str(member.id) == state.owner_id:
        return bot.rooms.personal_link(_claims(state, "owner", member))

    claims = _claims(state, "guest", member)
    if state.access == "invite":
        return bot.rooms.personal_link(claims)
    return bot.rooms.login_link(claims)


def _guest_view(
    locale: str, state: RoomState, member: Any, response: str, link: str
) -> CardMessage:
    yours = str(member.id) == state.owner_id
    told = command_facts(
        host=f"<@{state.owner_id}>",
        channel=f"<#{state.channel_id}>",
        access=state.access,
        yours=yours,
    )
    card = response_card(
        f"screen_share.ui.responses.{response}",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    button = "go" if yours else "enter"
    enter = copy_link(f"screen_share.ui.buttons.{button}", link, locale)
    return CardMessage(card, discord.ui.ActionRow(enter))


async def ask_to_watch(interaction: discord.Interaction, about: str) -> None:
    """Ask a room's owner, by direct message, to let in the member who tapped Pedir
    para assistir, and tell the member so over their message."""
    locale = await interaction_language(interaction)
    await interaction.response.defer()
    kept = await data().guild_rooms.find_room(about)
    if not _still_open(kept) or kept is None:
        await _told(interaction, locale, "over")
        return

    host = f"<@{kept['owner_id']}>"
    claim = Commands.REDIS_SCREEN_SHARE_ASK_CLAIM.format(
        room=about, user_id=interaction.user.id
    )
    if not await _first_ask(claim):
        settle("asked_again")
        await _answered_ask(interaction, locale, host, again=True)
        return

    asked = await _ask_owner(kept, interaction.user, locale)
    if not asked:
        await _given_back(claim)
        await _told_owner_closed(interaction, locale, host)
        return

    metrics.record_screen_room_ask("screen_share", "asked")
    settle("asked")
    await _answered_ask(interaction, locale, host, again=False)


async def _first_ask(claim: str) -> bool:
    try:
        return await to_thread(
            claim_redis_key, claim, Commands.SCREEN_SHARE_ASK_SECONDS
        )
    except RedisError:
        return True


async def _given_back(claim: str) -> None:
    try:
        await to_thread(release_redis_key, claim)
    except RedisError:
        return


async def _answered_ask(
    interaction: discord.Interaction, locale: str, host: str, *, again: bool
) -> None:
    told = command_facts(host=host, again=again)
    card = response_card(
        "screen_share.ui.responses.asked",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    await interaction.edit_original_response(view=CardMessage(card))


async def _told_owner_closed(
    interaction: discord.Interaction, locale: str, host: str
) -> None:
    settle("refused")
    card = response_error_card(
        "screen_share.ui.errors.dms_closed", locale, facts=command_facts(host=host)
    )
    await interaction.edit_original_response(view=CardMessage(card))


async def _ask_owner(kept: Mapping[str, Any], member: Any, locale: str) -> bool:
    room = str(kept["_id"])
    owner = await find_user(bot, int(kept["owner_id"]))
    told = command_facts(
        user=member.mention,
        channel=f"<#{kept['channel_id']}>",
        answer="asked",
        delivered=False,
    )
    card = response_card(
        "screen_share.ui.responses.ask",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    answers = [
        _routed("room_answer", f"{room}:{member.id}:{word}", button, locale)
        for word, button in (("yes", "admit"), ("no", "deny"))
    ]
    return await send_dm(owner, view=CardMessage(card, discord.ui.ActionRow(*answers)))


async def answer_ask(interaction: discord.Interaction, about: str) -> None:
    """Let in or turn away a member who asked to watch, as the room's owner answered
    in their direct messages, and tell the member by direct message."""
    room, _, rest = about.partition(":")
    user_id, _, word = rest.partition(":")
    kept = await data().guild_rooms.find_room(room)
    locale = await _room_language(kept, interaction)
    await interaction.response.defer()
    if kept is None or str(kept["owner_id"]) != str(interaction.user.id):
        await _told(interaction, locale, "not_owner" if kept else "over")
        return

    member = await _member(kept, int(user_id))
    answer: metrics.RoomAsk = "admitted" if word == "yes" else "denied"
    delivered = False
    if answer == "admitted":
        let_in = await _let_in(interaction, locale, kept, member)
        if let_in is None:
            return

        delivered = let_in

    if answer == "denied" and member is not None:
        await send_dm(member, view=_denied_view(locale, kept))
    metrics.record_screen_room_ask("screen_share", answer)
    settle(answer)
    told = command_facts(
        user=f"<@{user_id}>",
        channel=f"<#{kept['channel_id']}>",
        answer=answer,
        delivered=delivered,
    )
    card = response_card(
        "screen_share.ui.responses.ask",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    await interaction.edit_original_response(view=CardMessage(card))


async def _room_language(
    kept: Mapping[str, Any] | None, interaction: discord.Interaction
) -> str:
    if kept is None:
        return await interaction_language(interaction)

    return await servers.server_language(str(kept["guild_id"]))


async def _member(kept: Mapping[str, Any], user_id: int) -> Any:
    guild = bot.get_guild(int(kept["guild_id"]))
    found = guild.get_member(user_id) if guild is not None else None
    return found or await find_user(bot, user_id)


async def _let_in(
    interaction: discord.Interaction,
    locale: str,
    kept: Mapping[str, Any],
    member: Any,
) -> bool | None:
    room = str(kept["_id"])

    invited = {} if member is None else {"invite": str(member.id)}
    asked = bot.rooms.update(room, invited) if invited else bot.rooms.get(room)
    held = await _reached(interaction, locale, room, asked)
    if held is None:
        return None

    if member is None:
        return False

    state = room_state(room, held)
    link = bot.rooms.personal_link(_claims(state, "guest", member))
    view = _guest_view(locale, state, member, "admitted", link)
    return await send_dm(member, view=view)


def _denied_view(locale: str, kept: Mapping[str, Any]) -> CardMessage:
    told = command_facts(
        host=f"<@{kept['owner_id']}>", channel=f"<#{kept['channel_id']}>"
    )
    card = response_card(
        "screen_share.ui.responses.denied",
        locale,
        facts=told,
        component="screen_room",
        image=True,
    )
    return CardMessage(card)


async def show_history(interaction: discord.Interaction, about: str) -> None:
    """The rooms the member who tapped Minhas salas opened in this server, newest
    first, with how much of the day's room time they used."""
    del about
    locale = await interaction_language(interaction)
    guild_id, owner_id = str(interaction.guild_id), str(interaction.user.id)
    rooms = await data().guild_rooms.find_rooms_by_owner(
        guild_id, owner_id, Commands.SCREEN_SHARE_HISTORY_SHOWN
    )
    now = utc_now()
    used, _free_at = await _day_used(guild_id, owner_id, now)
    daily = not servers.has_premium(guild_id)

    async def fetch(
        _interaction: discord.Interaction, _chosen: str | None
    ) -> list[Any]:
        return list(rooms)

    browser = RecordsBrowser(
        fetch,
        lambda found, _interaction: history_fields(found, locale, now),
        copy="screen_share.ui.records.history",
        facts=command_facts(
            used=duration_label(used, locale),
            hours=Commands.SCREEN_SHARE_DAILY_HOURS,
            daily=daily,
        ),
        locale=locale,
        named=False,
    )
    settle("history")
    await browser.send_card(interaction)


def room_opened(room: Mapping[str, Any]) -> datetime:
    """When a kept room opened, aware of its UTC."""
    return as_utc(room.get("opened_at")) or datetime.min.replace(tzinfo=timezone.utc)


def history_fields(
    rooms: Sequence[Mapping[str, Any]], locale: str, now: datetime
) -> dict[str, str]:
    """Each room as one line: when it opened, then that it is open now, or how long it
    lasted and the most people it had at once."""
    lines = "screen_share.ui.records.history.lines"
    fields = {}
    for number, room in enumerate(rooms, start=1):
        opened = room_opened(room)
        date = discord_time(opened)
        if _still_open(room) and room.get("ended_at") is None:
            fields[str(number)] = fill(ml(f"{lines}.open", locale), date=date)
            continue

        ended = as_utc(room.get("ended_at")) or as_utc(room.get("expires_at")) or now
        lasted = duration_label(int((ended - opened).total_seconds()), locale)
        peak = int(room.get("peak") or 0)
        line = "over" if peak else "alone"
        people = plural_text("screen_share.ui.texts.people", peak, locale)
        fields[str(number)] = fill(
            ml(f"{lines}.{line}", locale), date=date, duration=lasted, peak=people
        )
    return fields


async def ask_to_end(interaction: discord.Interaction, about: str) -> None:
    """Ask the room's owner, on their card, whether to end the room now."""
    locale = await interaction_language(interaction)
    kept = await data().guild_rooms.find_room(about)
    if not _still_open(kept) or kept is None:
        await _told(interaction, locale, "over")
        return

    if str(kept["owner_id"]) != str(interaction.user.id):
        await _told(interaction, locale, "not_owner")
        return

    async def ended(click: discord.Interaction) -> None:
        await click.response.defer()
        ending = end_room(kept, "owner")
        seconds = await _reached(click, locale, about, ending, "not_ended")
        if seconds is None:
            await click.edit_original_response(view=question())
            return

        settle("ended")
        told = command_facts(duration=duration_label(seconds, locale))
        card = response_card(
            "screen_share.ui.responses.ended",
            locale,
            facts=told,
            component="screen_room",
            image=True,
        )
        await click.edit_original_response(view=CardMessage(card))

    async def kept_open(click: discord.Interaction) -> None:
        await click.response.defer()
        state = await _live_room(click, locale, about)
        if state is not None:
            zone = await server_zone(str(click.guild_id))
            view = owner_view(locale, state, click.user, zone)
            await click.edit_original_response(view=view)

    def question() -> discord.ui.LayoutView:
        asked: discord.ui.LayoutView = question_card(
            "screen_share.ui.responses.end",
            locale,
            {},
            None,
            ended,
            on_cancel=kept_open,
            component="screen_room",
        )
        return asked

    settle("asked")
    await interaction.response.edit_message(view=question())


async def end_room(kept: Mapping[str, Any], reason: str) -> int:
    """End a kept room in the service, then here, for `reason`, and turn its invite
    over; how many seconds it stayed open. A room the service did not answer about
    stays open here too, `RoomsUnavailable` raised."""
    room = str(kept["_id"])
    with suppress(RoomGone):
        await bot.rooms.end(room, reason)
    now = utc_now()
    await data().guild_rooms.end_room(room, now, reason)
    return await _turned_over(kept, now, reason)


async def _turned_over(kept: Mapping[str, Any], ended_at: datetime, reason: str) -> int:
    seconds = int((ended_at - room_opened(kept)).total_seconds())
    state = RoomState(
        room=str(kept["_id"]),
        owner_id=str(kept["owner_id"]),
        channel_id=str(kept["channel_id"]),
    )
    await redraw_invite(state.room, state, ended={"reason": reason, "seconds": seconds})
    return seconds


async def redraw_invite(
    room: str, state: RoomState, *, ended: Mapping[str, Any] | None = None
) -> None:
    """Draw a room's invite again where it was posted, as `state` says, or over once
    `ended`; an invite Keiko can no longer reach is left as it is."""
    kept = await data().guild_rooms.find_room(room)
    if kept is None:
        return

    guild = bot.get_guild(int(kept["guild_id"]))
    channel = await _channel(guild, int(kept["channel_id"])) if guild else None
    if channel is None:
        return

    opened = as_utc(kept.get("opened_at"))
    owner = replace(
        state,
        owner_id=str(kept["owner_id"]),
        channel_id=str(kept["channel_id"]),
        opened_at=int(opened.timestamp()) if opened else None,
    )
    member = guild.get_member(int(owner.owner_id)) if guild else None
    locale = await servers.server_language(str(kept["guild_id"]))
    zone = await server_zone(str(kept["guild_id"]))
    view = room_view(locale, owner, _avatar_url(member), zone, ended=ended)
    try:
        message = await channel.fetch_message(int(kept["message_id"]))
        if message is not None:
            await message.edit(
                view=view, allowed_mentions=discord.AllowedMentions.none()
            )
    except (discord.NotFound, discord.Forbidden) as error:
        logger.info(
            f"screen room {room} invite left as it was: {type(error).__name__}",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
    except discord.HTTPException as error:
        logger.warn(
            f"screen room {room} invite not drawn again: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


async def _channel(guild: discord.Guild, channel_id: int) -> Any:
    found = guild.get_channel_or_thread(channel_id)
    if found is not None:
        return found

    with suppress(discord.HTTPException, discord.InvalidData):
        return await bot.fetch_channel(channel_id)
    return None


def room_reported(event: WebhookEvent) -> WebhookReply:
    """Hand what the rooms service reported about a room to the bot's loop, which
    keeps it and draws the room's invite again."""
    from app.integrations.http import schedule_webhook_job

    stage = event.name.removeprefix("rooms.room.")
    logger.info(
        f"screen room {stage} {event.subject}", log_type=logconstants.COMMAND_INFO_TYPE
    )
    schedule_webhook_job(
        reported(stage, event.subject, event.payload),
        f"screen room {stage} {event.subject}",
    )
    return WebhookReply(200, "Webhook processed")


async def reported(stage: str, room: str, payload: Mapping[str, Any]) -> None:
    """Keep and show one report of the rooms service about `room`."""
    await bot.wait_until_ready()
    reported_at = _moment(int(payload.get("at") or utc_now().timestamp())) or utc_now()
    plan = str(payload.get("plan") or "free")
    if stage == "started":
        analytics.record_value(payload.get("g"), "screen_share")
        metrics.record_screen_room("screen_share", "started", plan)
        await data().guild_rooms.start_room(room, reported_at)
        return

    if stage == "ended":
        await _reported_end(room, payload, reported_at, plan)
        return

    kept = await data().guild_rooms.find_room(room)
    if kept and kept.get("state") == "open":
        await redraw_invite(room, room_state(room, payload))


async def _reported_end(
    room: str, payload: Mapping[str, Any], reported_at: datetime, plan: str
) -> None:
    reason = str(payload.get("reason") or "expired")
    minutes = int(payload.get("minutes") or 0)
    peak = int(payload.get("peak") or 0)
    metrics.record_screen_room("screen_share", "ended", plan)
    metrics.record_screen_room_end(
        "screen_share", reason, bool(payload.get("relayed")), peak, minutes
    )
    metrics.record_relay_month(
        float(payload.get("relay_month_gb") or 0),
        float(payload.get("relay_cap_gb") or 0),
    )
    await data().guild_rooms.end_room(room, reported_at, reason, minutes, peak)
    kept = await data().guild_rooms.find_room(room)
    if kept is not None:
        ended_at = as_utc(kept.get("ended_at")) or reported_at
        await _turned_over(kept, ended_at, reason)
