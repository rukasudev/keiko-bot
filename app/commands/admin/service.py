"""The /admin operator screens, in English on the admin server: the hub, a server, a
person, the subscriptions, Keiko's presence and log channels, the previews, today's
log, the sync and the restart; what each reads; and the erasure of a server's
analytics."""

import resource
import signal
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Any, TypedDict

import discord

from app import logger
from app.commands.admin import subscriptions
from app.constants import (
    Commands,
    DBConfigs,
    DiscordLimits,
    LogChannels,
    Observability,
    ViewConstants,
)
from app.core import (
    analytics,
    analytics_reports,
    debug_logs,
    design,
    log_cards,
    logs_archive,
    markdown,
    presence,
    retention,
)
from app.core.cogs import features_on, find_changes, is_feature_on
from app.core.commands import commands, setup_features
from app.core.design import ButtonLook, look
from app.core.threads import to_thread
from app.core.utils import discord_time, format_relative_time, parse_locale
from app.data import data
from app.forms.features import feature_keys
from app.integrations import loki
from app.ui.buttons import button_style
from app.ui.confirm_action import ConfirmActionCard
from app.ui.embed import (
    CardMessage,
    NamedCard,
    card_footer,
    card_header,
    card_row,
    component_frame,
    sent_files,
)
from app.ui.pagination import CardPage, CardPages, Pages
from app.ui.records import RecordsBrowser

Pressed = Callable[[discord.Interaction], Coroutine[Any, Any, None]]


class ErasedRecords(TypedDict):
    """How many records erasing a guild removed, or would remove, of each kind."""

    events: int
    months: int
    profile: int
    traces: int


@dataclass(frozen=True)
class Health:
    """Keiko's health as the hub tells it, each value in its words."""

    online_for: str
    version: str
    latency_ms: int
    memory_mb: int
    failed: str
    last_restart: str
    servers: int
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class Feature:
    """A feature a server keeps, on or paused, and since when."""

    name: str
    since: datetime | None
    paused: bool = False


@dataclass(frozen=True)
class ServerShown:
    """What the server card shows of one server."""

    guild_id: str
    name: str
    icon: str
    owner_id: str | None
    members: int | None
    left_at: datetime | None
    deliveries: int
    days: int
    last_delivery_days: int | None
    added_at: datetime | None
    language: str
    timezone: str
    prefix: str
    features: tuple[Feature, ...]
    features_total: int
    latest: tuple[str, ...]
    read_at: datetime


@dataclass(frozen=True)
class PersonServer:
    """One server on a person's card: whether they added Keiko or own it, when Keiko
    came, its members and how many features are on."""

    guild_id: str
    name: str
    added: bool
    joined_at: datetime | None
    members: int | None
    left_at: datetime | None
    features_on: int


@dataclass(frozen=True)
class PersonShown:
    """What the People card shows of one person."""

    user_id: str
    name: str
    avatar: str
    created_at: datetime | None
    servers: tuple[PersonServer, ...]
    read_at: datetime


@dataclass(frozen=True)
class KeikoShown:
    """Keiko's saved presence, whether it rotates, and its operator channels."""

    status: str
    kind: int
    description: str
    rotates: bool
    channels: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class PreviewShown:
    """One card the previews post: its command's name for it and its words."""

    name: str
    emoji: str
    label: str
    description: str
    phrase: str


def hub_card(
    health: Health,
    following: tuple[str, tuple[str, ...]],
    keiko_line: str,
    previews_line: str,
    actions: Mapping[str, Pressed] | None = None,
) -> CardMessage:
    """The hub: Keiko's health, each pipeline problem quoted, and one row per area."""
    pressed = actions or {}
    card = component_frame("admin")
    frame = card.container
    card_header(
        frame,
        "🛠️ Keiko admin",
        f"Online for {health.online_for}",
        design.picture("nerd"),
        note=health.version,
    )
    if health.problems:
        card_row(frame, "\n".join(map(log_cards.problem, health.problems)))
    card_row(
        frame,
        "\n".join(
            [
                log_cards.item(
                    "💗",
                    f"{health.latency_ms} ms latency",
                    f"{health.memory_mb} MB of memory",
                ),
                log_cards.item(
                    "📈", health.failed, f"Last restart on {health.last_restart}"
                ),
            ]
        ),
    )
    servers = log_cards.plural(health.servers, "server")
    find = look("admin", "hub_rows", "find")
    card_row(
        frame,
        log_cards.item("🏠", "Servers", f"{servers}. Find one by name or ID"),
        _button(find, "Find", pressed.get("find"), "find:servers"),
    )
    card_row(
        frame,
        log_cards.item("👤", "People", "Who added Keiko and to which servers"),
        _button(find, "Find", pressed.get("find"), "find:people"),
    )
    line, problems = following
    card_row(
        frame,
        "\n".join(
            [
                log_cards.item("📡", "Subscriptions", line),
                *map(log_cards.problem, problems),
            ]
        ),
        _button(look("admin", "hub_rows", "review"), "Review", pressed.get("review")),
    )
    card_row(
        frame,
        log_cards.item("🐶", "Keiko", keiko_line),
        _button(look("admin", "hub_rows", "edit"), "Edit", pressed.get("edit")),
    )
    card_row(
        frame,
        log_cards.item("🧪", "Previews", previews_line),
        _button(look("admin", "hub_rows", "post"), "Post", pressed.get("post")),
    )
    card_footer(frame, "• /admin find: opens a server or a person by name or ID")
    below = (
        _button(
            look("admin", "hub_below", "todays_log"),
            "Today's log",
            pressed.get("todays_log"),
        ),
        _button(
            look("admin", "hub_below", "sync_commands"),
            "Sync commands",
            pressed.get("sync_commands"),
        ),
        _button(
            look("admin", "hub_below", "restart"), "Restart", pressed.get("restart")
        ),
    )
    return _screen(card, below)


def server_card(
    shown: ServerShown, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """A server: its owner and members, its deliveries, its settings, the features
    that are on, its latest events, and History, Full timeline and Forget."""
    pressed = actions or {}
    card = component_frame("admin")
    frame = card.container
    picture = shown.icon or design.picture("nerd")
    card_header(frame, f"🏠 {shown.name}", owner_line(shown), picture)
    card_row(frame, deliveries_item(shown))
    card_row(frame, markdown.subtitle("Settings"))
    card_row(frame, "\n".join(settings_lines(shown)), separated=False)
    turned_on = sum(1 for feature in shown.features if not feature.paused)
    on_count = f"{turned_on} of {shown.features_total} on"
    card_row(frame, markdown.subtitle(f"Features ({on_count})"))
    features = [
        log_cards.item(
            "⏸️" if feature.paused else "✅",
            feature.name,
            held_for(feature, shown.read_at),
        )
        for feature in shown.features
    ]
    card_row(
        frame,
        "\n".join(features) or markdown.secondary("No feature is on"),
        separated=False,
    )
    card_row(frame, markdown.subtitle("Latest events"))
    latest = [markdown.secondary("Times in UTC"), *shown.latest] if shown.latest else []
    card_row(
        frame,
        "\n".join(latest) or markdown.secondary("No event in 90 days"),
        separated=False,
    )
    card_footer(
        frame, "• The last 90 days. Settings stay when the analytics are forgotten"
    )
    row = (
        _button(look("admin", "server", "history"), "History", pressed.get("history")),
        _button(
            look("admin", "server", "full_timeline"),
            "Full timeline",
            pressed.get("full_timeline"),
        ),
        _button(
            look("admin", "server", "forget"), "Forget analytics", pressed.get("forget")
        ),
        _back(pressed),
    )
    return _screen(replace(card, thumbnail=picture), row)


def owner_line(shown: ServerShown) -> str:
    """Who owns the server, and its members while Keiko is in it."""
    owner = f"Owner <@{shown.owner_id}>" if shown.owner_id else "Owner unknown"
    if shown.left_at is not None:
        return f"{owner}. Keiko left on {log_cards.day_name(shown.left_at)}"

    return f"{owner}. {log_cards.plural(shown.members, 'member')}"


def deliveries_item(shown: ServerShown) -> str:
    """How much the server got from Keiko since it joined, and the last time."""
    days = log_cards.plural(shown.days, "day")
    if not shown.deliveries:
        return log_cards.item("📦", f"No delivery in {days}")

    delivered = log_cards.plural(shown.deliveries, "delivery", "deliveries")
    last = shown.last_delivery_days
    if last is None:
        return log_cards.item("📦", f"{delivered} in {days}")

    when = {0: "today", 1: "yesterday"}.get(last, f"{last} days ago")
    return log_cards.item("📦", f"{delivered} in {days}", f"The last one was {when}")


def settings_lines(shown: ServerShown) -> list[str]:
    """The server's settings, one a line, each its bold name and its value."""
    lines = []
    if shown.added_at is not None:
        added = f"on {log_cards.day_name(shown.added_at)}"
        lines.append(f"{markdown.label('Added')} {added}")
    for name, value in (
        ("Language", shown.language),
        ("Timezone", shown.timezone),
        ("Prefix", shown.prefix),
    ):
        lines.append(f"{markdown.label(name)} {value or 'not set'}")
    return lines


def held_for(feature: Feature, now: datetime) -> str:
    """How long a feature has been on, or paused, at `now`: `On for 2 days`, `Paused
    for 3 weeks`, the word alone when no date is known."""
    word = "Paused" if feature.paused else "On"
    if feature.since is None:
        return word

    return f"{word} for {format_relative_time(feature.since, now).removesuffix(' ago')}"


def forget_question(name: str, counts: ErasedRecords) -> NamedCard:
    """The red question Forget analytics asks, with what it would erase."""
    card = component_frame("admin", "danger")
    erased = (
        f"{log_cards.plural(counts['events'], 'event')}, "
        f"{log_cards.plural(counts['months'], 'monthly bucket')}, "
        f"{log_cards.plural(counts['profile'], 'profile')} and "
        f"{log_cards.plural(counts['traces'], 'trace')}"
    )
    card_header(
        card.container,
        f"🗑️ Forget the analytics of {name}?",
        f"Keiko erases {erased} of this server",
        design.picture("nerd"),
        note="Its settings and features stay as they are",
    )
    return card


def forgotten_card(
    name: str, counts: ErasedRecords, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """What Forget analytics erased."""
    card = component_frame("admin")
    nouns = (
        (counts["events"], "event"),
        (counts["months"], "monthly bucket"),
        (counts["profile"], "profile"),
        (counts["traces"], "trace"),
    )
    erased = [log_cards.plural(count, noun) for count, noun in nouns if count]
    card_header(
        card.container,
        f"🗑️ Forgot the analytics of {name}",
        f"Erased {log_cards.and_list(erased)}"
        if erased
        else "Nothing was left to erase",
        note="Its settings and features stay as they are",
        small=True,
    )
    return _screen(card, (_back(actions or {}),))


def people_card(
    shown: PersonShown, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """A person: the servers they added Keiko to, then the ones they own whose
    inviter is unknown, each with Open."""
    pressed = actions or {}
    card = component_frame("admin")
    frame = card.container
    created = (
        f"Account created on {log_cards.day_name(shown.created_at)}, "
        f"{shown.created_at.year}"
        if shown.created_at
        else ""
    )
    card_header(
        frame, f"👤 {shown.name}", person_line(shown), shown.avatar, note=created
    )
    for server in shown.servers:
        card_row(
            frame,
            log_cards.item(
                "🏠", server.name, person_server_line(server, shown.read_at)
            ),
            _button(
                look("admin", "people", "open"),
                "Open",
                pressed.get(f"open:{server.guild_id}"),
                f"open:{server.guild_id}",
            ),
        )
    card_footer(frame, "• /admin find: opens this card by name or ID")
    return _screen(replace(card, thumbnail=shown.avatar), (_back(pressed),))


def person_line(shown: PersonShown) -> str:
    """How many servers the person added Keiko to, and owns besides."""
    added = sum(1 for server in shown.servers if server.added)
    owned = len(shown.servers) - added
    if not owned:
        return f"Added Keiko to {log_cards.plural(added, 'server')}"

    if not added:
        return f"Owns {log_cards.plural(owned, 'server')} with Keiko"

    return f"Added Keiko to {log_cards.plural(added, 'server')} and owns {owned} more"


def person_server_line(server: PersonServer, now: datetime) -> str:
    """When Keiko came to a server on a person's card, its members and its features."""
    when = joined_when(server.joined_at, now)
    came = f"Added {when}" if server.added else f"Owner. Keiko joined {when}"
    if server.left_at is not None:
        return f"{came}. Keiko left on {log_cards.day_name(server.left_at)}"

    features = server.features_on
    turned_on = (
        f"{log_cards.plural(features, 'feature')} on" if features else "no feature on"
    )
    members = log_cards.plural(server.members, "member")
    return f"{came}. {members} and {turned_on}"


def joined_when(moment: datetime | None, now: datetime) -> str:
    """When Keiko came, seen at `now`: its day while recent, its age afterwards."""
    if moment is None:
        return "at an unknown time"

    aware = log_cards.as_aware(moment)
    recent = now - aware < timedelta(days=Commands.ADMIN_EXACT_DATE_DAYS)
    return (
        f"on {log_cards.day_name(aware)}"
        if recent
        else format_relative_time(aware, now)
    )


def subscriptions_card(
    following: subscriptions.Following, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """What Keiko follows: each streamer and youtuber with how many servers follow
    them, the ones nobody needs quoted, and Sync."""
    pressed = actions or {}
    card = component_frame("admin")
    frame = card.container
    card_header(
        frame,
        "📡 Subscriptions",
        "What Keiko follows outside Discord",
        design.picture("nerd"),
        note="Each number is how many servers follow it",
    )
    streamers = following.streamers
    card_row(frame, markdown.subtitle(f"Twitch ({len(streamers)})"))
    card_row(
        frame,
        "\n".join(
            followed_lines("🟣", streamers)
            or [markdown.secondary("Keiko follows no streamer")]
        ),
        separated=False,
    )
    renewals = following.renewals
    youtubers = renewals.guilds_by_streamer
    card_row(frame, markdown.subtitle(f"YouTube renewals ({len(youtubers)})"))
    duplicated = [
        log_cards.problem(duplicate_line(youtuber, renewals, extras))
        for youtuber, extras in following.duplicates().items()
    ]
    card_row(
        frame,
        "\n".join(
            [*followed_lines("▶️", youtubers), *duplicated]
            or [markdown.secondary("Keiko renews no youtuber")]
        ),
        separated=False,
    )
    row = (
        _button(look("admin", "subscriptions", "sync"), "Sync", pressed.get("sync")),
        _back(pressed),
    )
    return _screen(card, row)


def duplicate_line(
    youtuber: str, renewals: subscriptions.ReminderOverview, extras: Sequence[str]
) -> str:
    """How many renewals a youtuber has, and how many of them are duplicates."""
    reminders = renewals.reminders_count_by_streamers[youtuber]
    duplicates = "is a duplicate" if len(extras) == 1 else "are duplicates"
    return (
        f"{youtuber} has {log_cards.plural(reminders, 'reminder')} and "
        f"{len(extras)} {duplicates}"
    )


def followed_lines(emoji: str, followers: Mapping[str, int]) -> list[str]:
    """Each account with how many servers follow it, then the ones nobody follows."""
    followed = [
        log_cards.item(emoji, name, log_cards.plural(count, "server"))
        for name, count in followers.items()
        if count
    ]
    nobody = [
        log_cards.problem(f"{name} is followed by no server")
        for name, count in followers.items()
        if not count
    ]
    return [*followed, *nobody]


def following_line(found: subscriptions.Following) -> tuple[str, tuple[str, ...]]:
    """The hub's line of what Keiko follows, and its problems."""
    streamers = found.streamers
    youtubers = found.renewals.guilds_by_streamer
    line = (
        f"{log_cards.plural(len(streamers), 'streamer')} on Twitch and "
        f"{log_cards.plural(len(youtubers), 'youtuber')} on YouTube"
    )
    lonely_streamers = sum(1 for count in streamers.values() if not count)
    lonely_youtubers = sum(1 for count in youtubers.values() if not count)
    duplicates = sum(len(extras) for extras in found.duplicates().values())
    problems = [
        f"{log_cards.plural(count, noun)} {verb}"
        for count, noun, verb in (
            (
                lonely_streamers,
                "streamer",
                _is(lonely_streamers, "followed by no server"),
            ),
            (
                lonely_youtubers,
                "youtuber",
                _is(lonely_youtubers, "followed by no server"),
            ),
            (duplicates, "YouTube renewal", _is(duplicates, "duplicated")),
        )
        if count
    ]
    return line, tuple(problems)


def sync_question(found: subscriptions.Following) -> NamedCard:
    """The red question the Sync asks, naming each subscription it would remove."""
    unneeded = found.unneeded()
    renewals = found.renewals
    lines = [f"{name} on Twitch, followed by no server" for name in unneeded.streamers]
    lines += [
        f"The YouTube renewal of {renewals.streamers_by_reminder[reminder]}, "
        "followed by no server"
        for reminder in unneeded.renewals
    ]
    for youtuber, extras in found.duplicates().items():
        many = len(extras) > 1
        lines.append(
            f"The {len(extras)} duplicate renewals of {youtuber}"
            if many
            else f"The duplicate renewal of {youtuber}"
        )
    card = component_frame("admin", "danger")
    count = log_cards.plural(unneeded.count(), "subscription")
    streamers_left, youtubers_left, _reminders = left_after(found)
    card_header(
        card.container,
        f"🔄 Remove {count} nobody needs?",
        "\n".join(lines),
        design.picture("nerd"),
        note=f"{log_cards.plural(streamers_left, 'streamer')} and "
        f"{log_cards.plural(youtubers_left, 'youtuber')} stay as they are",
    )
    return card


def synced_card(
    found: subscriptions.Following, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """What the Sync removed, and what Keiko follows now."""
    unneeded = found.unneeded()
    said = []
    if unneeded.streamers:
        said.append(
            f"Stopped following {log_cards.and_list(unneeded.streamers)} on Twitch"
        )
    deleted = len(unneeded.renewals) + len(unneeded.duplicates)
    if deleted:
        verb = "deleted" if said else "Deleted"
        said.append(f"{verb} {log_cards.plural(deleted, 'YouTube renewal')}")
    streamers, youtubers, reminders = left_after(found)
    card = component_frame("admin")
    card_header(
        card.container,
        "✅ Subscriptions synced" if said else "✅ Nothing to sync",
        " and ".join(said) or "Every subscription is followed by a server",
        note=f"{log_cards.plural(streamers, 'streamer')} on Twitch and "
        f"{log_cards.plural(youtubers, 'youtuber')} with "
        f"{log_cards.plural(reminders, 'reminder')} now",
        small=True,
    )
    return _screen(card, (_back(actions or {}),))


def left_after(found: subscriptions.Following) -> tuple[int, int, int]:
    """The streamers, youtubers and renewals left once the Sync removes the rest."""
    unneeded = found.unneeded()
    renewals = found.renewals
    streamers = len(found.streamers) - len(unneeded.streamers)
    youtubers = sum(1 for count in renewals.guilds_by_streamer.values() if count)
    removed = len(unneeded.renewals) + len(unneeded.duplicates)
    reminders = len(renewals.streamers_by_reminder) - removed
    return streamers, youtubers, reminders


def keiko_card(
    shown: KeikoShown, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """Keiko's presence, its rotation and where it writes its logs, each with Edit."""
    pressed = actions or {}
    card = component_frame("admin")
    frame = card.container
    picture = design.picture("default")
    card_header(
        frame,
        "🐶 Keiko",
        "What everyone sees beside Keiko's name, and where it writes its logs",
        picture,
    )
    emoji, word = status_words(shown.status)
    edit = look("admin", "keiko", "edit")
    card_row(
        frame,
        log_cards.item(emoji, "Status", word),
        _button(edit, "Edit", pressed.get("status"), "edit:status"),
    )
    card_row(
        frame,
        log_cards.item("🎮", "Activity", activity_line(shown)),
        _button(edit, "Edit", pressed.get("activity"), "edit:activity"),
    )
    if shown.rotates:
        rotation = log_cards.item(
            "🔁", "Rotation", "On. A new line from presence.yml every few minutes"
        )
        toggle = _button(
            look("admin", "keiko", "pin"), "Pin this one", pressed.get("pin")
        )
    else:
        rotation = log_cards.item(
            "🔁", "Rotation", "Off. This status stays until you rotate again"
        )
        toggle = _button(
            look("admin", "keiko", "rotate"), "Rotate again", pressed.get("rotate")
        )
    card_row(frame, rotation, toggle)
    channels = [
        markdown.secondary(f"{name} in <#{channel}>" if channel else f"{name} not set")
        for name, channel in operator_channels(shown, "card")
    ]
    card_row(
        frame,
        "\n".join([markdown.label("📺 Operator channels"), *channels]),
        _button(edit, "Edit", pressed.get("channels"), "edit:channels"),
    )
    card_footer(frame, "• Saved in keiko.settings. A restart reads the same values")
    return _screen(replace(card, thumbnail=picture), (_back(pressed),))


def status_words(status: str) -> tuple[str, str]:
    """A status's emoji and its word, as the card and the modal show it."""
    words = {
        "online": ("🟢", "Online"),
        "idle": ("🌙", "Idle"),
        "dnd": ("⛔", "Do not disturb"),
        "invisible": ("⚫", "Invisible"),
    }
    return words.get(status, ("⚫", status.capitalize()))


def activity_words(kind: int) -> str:
    """How the card leads an activity of `kind`: `Playing`, `Listening to`."""
    words = {
        0: "Playing",
        1: "Streaming",
        2: "Listening to",
        3: "Watching",
        5: "Competing in",
    }
    return words.get(kind, "")


def activity_line(shown: KeikoShown) -> str:
    """The saved activity as the card writes it, `Playing Wagging my tail`."""
    return f"{activity_words(shown.kind)} {shown.description}".strip()


def keiko_line(shown: KeikoShown) -> str:
    """The hub's line of Keiko: its status, the activity it shows quoted and whether
    it rotates, `Online, showing "Wagging my tail". The status rotates`."""
    _emoji, word = status_words(shown.status)
    activity = activity_line(shown)
    showing = f', showing "{activity}"' if activity else ""
    rotates = "The status rotates" if shown.rotates else "The status stays as it is"
    return f"{word}{showing}. {rotates}"


def operator_channels(shown: KeikoShown, where: str) -> list[tuple[str, int]]:
    """Each operator channel by the name the card, or the channels screen, gives it,
    and its id, 0 when it is not set."""
    names = {
        DBConfigs.ADMIN_LOGS_CHANNEL_ID: "System logs",
        DBConfigs.ADMIN_LOGS_COMMAND_CALL_ID: "Command calls",
        DBConfigs.ADMIN_LOGS_ERROR_CHANNEL_ID: "Errors",
        DBConfigs.ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID: "Bot actions",
        DBConfigs.ADMIN_LOGS_FILES_CHANNEL_ID: "Log files",
        DBConfigs.ADMIN_REPORTS_CHANNEL_ID: "Reports",
        DBConfigs.ADMIN_DUMP_CHANNEL_ID: "Pictures",
    }
    if where == "screen":
        names[DBConfigs.ADMIN_REPORTS_CHANNEL_ID] = "Reports from /report"
    return [(names[key], channel) for key, channel in shown.channels]


def channels_card(
    shown: KeikoShown,
    picked: Callable[[str], Callable[..., Coroutine[Any, Any, None]]] | None = None,
    actions: Mapping[str, Pressed] | None = None,
) -> CardMessage:
    """The operator channels, one channel select each, each pick saved on its own."""
    card = component_frame("admin")
    frame = card.container
    card_header(
        frame,
        "✏️ Operator channels",
        "Where Keiko writes each kind of log",
        note="Each pick saves on its own",
    )
    for (key, _channel), (name, channel) in zip(
        shown.channels, operator_channels(shown, "screen"), strict=True
    ):
        frame.add_item(discord.ui.TextDisplay(markdown.label(name)))
        chosen = [discord.Object(channel, type=discord.TextChannel)] if channel else []
        select: discord.ui.ChannelSelect[Any] = discord.ui.ChannelSelect(
            custom_id=f"channel:{key}",
            channel_types=[discord.ChannelType.text],
            default_values=chosen,
        )
        if picked is not None:
            select.callback = _picked(select, picked(key))  # type: ignore[method-assign,assignment]
        frame.add_item(discord.ui.ActionRow(select))
    return _screen(card, (_back(actions or {}),))


def told_card(
    title: str, intro: str, note: str = "", rows: Sequence[discord.ui.Item[Any]] = ()
) -> CardMessage:
    """A small card that tells what happened, its buttons under it."""
    card = component_frame("admin")
    card_header(card.container, title, intro, note=note, small=True)
    return _screen(card, tuple(rows))


def previews_card(
    shown: Sequence[PreviewShown],
    picked: tuple[str, int, int],
    place: str,
    actions: Mapping[str, Callable[..., Coroutine[Any, Any, None]]] | None = None,
) -> CardMessage:
    """The previews: the card, the member and the channel picked, and Post."""
    pressed = actions or {}
    chosen, member, channel = picked
    card = component_frame("admin")
    frame = card.container
    picture = design.picture("default")
    card_header(
        frame,
        "🧪 Previews",
        f"Posts a real card in a channel of {place}",
        picture,
        note="Gives no XP and no role, and saves nothing",
    )
    frame.add_item(discord.ui.TextDisplay(markdown.label("Card")))
    cards: discord.ui.Select[Any] = discord.ui.Select(
        custom_id="preview:card",
        options=[
            discord.SelectOption(
                label=preview.label,
                value=preview.name,
                emoji=preview.emoji or None,
                description=preview.description or None,
                default=preview.name == chosen,
            )
            for preview in shown
        ],
    )
    frame.add_item(discord.ui.ActionRow(cards))
    frame.add_item(discord.ui.TextDisplay(markdown.label("Member")))
    members: discord.ui.UserSelect[Any] = discord.ui.UserSelect(
        custom_id="preview:member",
        default_values=[discord.Object(member, type=discord.User)],
    )
    frame.add_item(discord.ui.ActionRow(members))
    frame.add_item(discord.ui.TextDisplay(markdown.label("Channel")))
    channels: discord.ui.ChannelSelect[Any] = discord.ui.ChannelSelect(
        custom_id="preview:channel",
        channel_types=[discord.ChannelType.text],
        default_values=[discord.Object(channel, type=discord.TextChannel)],
    )
    frame.add_item(discord.ui.ActionRow(channels))
    picks: tuple[tuple[discord.ui.Item[Any], str], ...] = (
        (cards, "card"),
        (members, "member"),
        (channels, "channel"),
    )
    for select, name in picks:
        answer = pressed.get(name)
        if answer is not None:
            select.callback = _picked(select, answer)  # type: ignore[method-assign,assignment]
    post = _button(look("admin", "previews", "post"), "Post", pressed.get("post"))
    return _screen(replace(card, thumbnail=picture), (post, _back(pressed)))


def restart_question(health: Health) -> NamedCard:
    """The red question Restart asks."""
    card = component_frame("admin", "danger")
    card_header(
        card.container,
        "♻️ Restart Keiko?",
        "Keiko closes and Docker starts it again",
        design.picture("nerd"),
        note=f"Online for {health.online_for}. Last restart on {health.last_restart}",
    )
    return card


def todays_log_card(
    day: date, size: int, grafana: str, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """Today's log: its file attached, or, over what Keiko can attach, its size and
    Grafana."""
    card = component_frame("admin")
    frame = card.container
    card_header(
        frame,
        "📄 Today's log",
        f"{log_cards.day_name(day)}, from 00:00 UTC until now",
        small=True,
    )
    rows: list[discord.ui.Item[Any]] = []
    if size > DiscordLimits.UPLOAD_BYTES:
        megabytes = round(size / 1024 / 1024)
        limit = DiscordLimits.UPLOAD_BYTES // 1024 // 1024
        card_row(
            frame,
            log_cards.problem(
                f"Today's log is {megabytes} MB, over the {limit} MB Keiko can attach"
            ),
        )
        if grafana:
            rows.append(log_cards.link("Open today in Grafana", grafana))
    else:
        frame.add_item(discord.ui.File(f"attachment://{log_file_name(day)}"))
    return _screen(card, (*rows, _back(actions or {})))


def log_file_name(day: date) -> str:
    """The name today's log is attached under."""
    return f"keiko_logs_{day.isoformat()}.jsonl"


def nothing_found_card(
    text: str, actions: Mapping[str, Pressed] | None = None
) -> CardMessage:
    """The answer to a find that matched no server and no person."""
    return told_card(
        f"🔎 Nothing found for {text}",
        "No server or person has that name or ID",
        "Try a part of the server's name, or an ID",
        (_back(actions or {}),),
    )


def _screen(card: NamedCard, row: Sequence[discord.ui.Item[Any]]) -> CardMessage:
    rows = (discord.ui.ActionRow(*row),) if row else ()
    return CardMessage(card, *rows, timeout=ViewConstants.LONG_TIMEOUT_SECONDS)


def _button(
    shown: ButtonLook, label: str, pressed: Pressed | None, named: str | None = None
) -> discord.ui.Button[Any]:
    made: discord.ui.Button[Any] = discord.ui.Button(
        label=label,
        style=button_style(shown.style),
        emoji=shown.emoji or None,
        custom_id=named,
    )
    if pressed is not None:
        made.callback = pressed  # type: ignore[method-assign,assignment]
    return made


def _back(pressed: Mapping[str, Pressed]) -> discord.ui.Button[Any]:
    return _button(look("admin", "back", "back"), "Back", pressed.get("back"))


def _picked(
    select: discord.ui.Item[Any], answer: Callable[..., Coroutine[Any, Any, None]]
) -> Pressed:
    async def callback(interaction: discord.Interaction) -> None:
        await answer(interaction, list(getattr(select, "values", [])))

    return callback


def _is(count: int, said: str) -> str:
    return f"{'is' if count == 1 else 'are'} {said}"


async def health_of(bot: Any) -> Health:
    """Keiko's health now: Discord's cache read on the loop, the failures counted in
    Mongo, and each pipeline that is not keeping what it should."""
    ready = bot.ready_time or datetime.now()
    since = datetime.now(timezone.utc) - timedelta(
        days=Commands.ANALYTICS_OVERVIEW_DAYS
    )
    calls, failures = await analytics_reports.command_usage(since)
    environment = "production" if bot.config.is_prod() else "development"
    restarted = ready.replace(tzinfo=timezone.utc)
    return Health(
        online_for=log_cards.span((datetime.now() - ready).total_seconds()),
        version=f"{bot.config.APP_VERSION} in {environment}",
        latency_ms=round(bot.latency * 1000),
        memory_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / _per_mb()),
        failed=failed_line(sum(calls.values()), sum(failures.values())),
        last_restart=log_cards.when(restarted),
        servers=len(bot.guilds),
        problems=await pipeline_problems(bot),
    )


def _per_mb() -> int:
    return 1024 * 1024 if sys.platform == "darwin" else 1024


def failed_line(calls: int, failures: int) -> str:
    """How many commands failed in the window the hub reads."""
    days = Commands.ANALYTICS_OVERVIEW_DAYS
    if not calls:
        return f"No command ran in {days} days"

    rate = round(failures / calls * 100, 1)
    return f"{rate:g}% of commands failed in {days} days"


async def pipeline_problems(bot: Any) -> tuple[str, ...]:
    """Each pipeline that is not keeping what it should: analytics dropped, logs not
    reaching Grafana, last night's backup not stored."""
    problems = []
    dropped = analytics.stats().get("dropped", 0)
    if dropped:
        problems.append(analytics_problem(dropped))
    problems += _logs_problems(bot)
    if await _backup_missed():
        problems.append("Last night's backup was not stored")
    return tuple(problems)


def analytics_problem(dropped: int) -> str:
    """The hub's problem when analytics events were dropped."""
    events = log_cards.plural(dropped, "event")
    return f"Analytics are not being saved: {events} dropped since the last restart"


def _logs_problems(bot: Any) -> list[str]:
    if loki.settings(bot.config) is None:
        return []

    sink = debug_logs.stats()
    lost = sink.get("dropped_last_hour", 0)
    if lost:
        lines = log_cards.plural(lost, "line")
        return [f"Logs are not reaching Grafana: {lines} dropped in the last hour"]

    pushed = sink.get("last_success_at")
    silence = timedelta(minutes=Observability.LOKI_SILENT_MINUTES)
    stale = pushed is None or datetime.now(timezone.utc) - pushed > silence
    if sink.get("recorded") and stale:
        minutes = Observability.LOKI_SILENT_MINUTES
        return [f"Logs are not reaching Grafana: no push in {minutes} minutes"]
    return []


async def _backup_missed() -> bool:
    hours = Commands.ADMIN_BACKUP_LOOKBACK_HOURS
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    nights = await data().events_activity.find_by_guild(
        None, types=("job.files_kept",), since=since
    )
    backups = [
        night["props"] for night in nights if night["props"].get("kind") == "backup"
    ]
    return bool(backups) and backups[0].get("outcome") not in ("kept", "built")


def previews_shown() -> list[PreviewShown]:
    """Every card a command lets the operator post, as the previews list it."""
    words = {
        "welcome": (
            "👋",
            "Welcome",
            "The server's greeting, as if the member joined",
            "a welcome",
        ),
        "level_up": (
            "⬆️",
            "Level up",
            "The real card, for a level you pick",
            "a level up",
        ),
        "digest": (
            "🗓️",
            "Daily level digest",
            "The day's level ups, with made-up levels",
            "the digest",
        ),
        "podium": (
            "🏆",
            "Podium",
            "The ranking's first page, with made-up XP",
            "the podium",
        ),
    }
    shown = []
    for command in commands():
        for name in command.previews:
            plain = name.replace("_", " ")
            emoji, label, description, phrase = words.get(
                name, ("🧪", plain.capitalize(), "", f"the {plain}")
            )
            shown.append(PreviewShown(name, emoji, label, description, phrase))
    return shown


def previews_line(shown: Sequence[PreviewShown]) -> str:
    """The hub's line of the previews: `Post a welcome, a level up or the podium`."""
    phrases = [preview.phrase for preview in shown]
    if len(phrases) < 2:
        return f"Post {''.join(phrases)}" if phrases else "No command has a preview"

    return f"Post {', '.join(phrases[:-1])} or {phrases[-1]}"


async def keiko_shown(bot: Any) -> KeikoShown:
    """Keiko's saved presence, whether it rotates and its operator channels as the
    running Keiko uses them."""
    settings = await data().keiko_settings.find_keiko_settings()
    saved = settings.get(DBConfigs.KEIKO_PRESENCE) or {}
    return KeikoShown(
        status=str(saved.get(DBConfigs.KEIKO_STATUS) or "online"),
        kind=int(saved.get(DBConfigs.KEIKO_ACTIVITY) or 0),
        description=str(saved.get(DBConfigs.KEIKO_DESCRIPTION) or ""),
        rotates=bool(saved.get(DBConfigs.KEIKO_ROTATES, True)),
        channels=tuple(
            (key, int(getattr(bot.config, key.upper(), 0) or 0))
            for key in DBConfigs.ADMIN_CHANNELS
        ),
    )


async def server_shown(bot: Any, guild_id: str) -> ServerShown | None:
    """What the server card shows of `guild_id`, None for a server Keiko never knew."""
    guild = bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
    stored = await data().guild_settings.find_settings(guild_id)
    if guild is None and stored is None:
        return None

    saved = stored or {}
    profile = await analytics_reports.guild_snapshot(guild_id)
    language = str(saved.get(Commands.SERVER_LANGUAGE_KEY) or "")
    return ServerShown(
        guild_id=guild_id,
        name=guild.name if guild else str(saved.get("name") or guild_id),
        icon=str(guild.icon.url) if guild and guild.icon else "",
        owner_id=str(guild.owner_id) if guild else saved.get("owner_id"),
        members=guild.member_count if guild else None,
        left_at=None if guild or saved.get("present") else saved.get("left_at"),
        deliveries=int(profile.get("value_events") or 0),
        days=int(profile.get("days_in_guild") or 0),
        last_delivery_days=profile.get("days_since_last_value"),
        added_at=saved.get("created_at"),
        language={"pt-br": "Portuguese", "en-us": "English"}.get(
            parse_locale(language) if language else "", language
        ),
        timezone=str(saved.get(Commands.SERVER_TIMEZONE_KEY) or ""),
        prefix=str(saved.get(Commands.SERVER_PREFIX_KEY) or ""),
        features=await server_features(guild_id),
        features_total=len(feature_keys()),
        latest=tuple(await latest_events(guild_id)),
        read_at=datetime.now(timezone.utc),
    )


async def server_features(guild_id: str) -> tuple[Feature, ...]:
    """The features a server keeps, the ones on first, each dated from when it was
    last turned on, or paused, else from the oldest date Keiko knows of it."""
    saved = await data().guild_cogs.find_cogs_by_guild(guild_id)
    lifetime = await data().analytics_lifetime.find_lifetime(guild_id) or {}
    counted = lifetime.get("features") or {}
    kept = [command.key for command in setup_features() if command.key in saved]
    found = []
    for key in kept:
        paused = not is_feature_on(saved[key])
        changes = await data().events_changes.find_by_guild(guild_id, cog=key)
        since = held_since(saved[key], changes, counted.get(key) or {}, paused)
        found.append(Feature(log_cards.feature_name(key), since, paused))
    return tuple(sorted(found, key=lambda feature: feature.paused))


def held_since(
    document: Mapping[str, Any],
    changes: Sequence[Mapping[str, Any]],
    counted: Mapping[str, Any],
    paused: bool,
) -> datetime | None:
    """When a feature was last turned on, or paused, by the newest such change,
    else the oldest date Keiko knows of it: its document, its first setup and
    delivery, its oldest change; None when none is known."""
    turns = ("feature.paused",) if paused else ("feature.enabled", "feature.unpaused")
    latest = next(
        (change["ts"] for change in changes if change.get("type") in turns),
        counted.get("paused_at") if paused else None,
    )
    if isinstance(latest, datetime):
        return log_cards.as_aware(latest)

    known = [
        document.get("created_at"),
        counted.get("completed_at"),
        counted.get("first_value_at"),
        *(change.get("ts") for change in changes),
    ]
    dated = [
        log_cards.as_aware(moment) for moment in known if isinstance(moment, datetime)
    ]
    return min(dated, default=None)


async def latest_events(guild_id: str) -> list[str]:
    """A server's latest events the server card tells, newest first."""
    store, count = data(), Commands.ADMIN_LATEST_EVENTS
    told = tuple(_event_texts({}, "", None))
    found = [
        event
        for collection in (
            store.events_changes,
            store.events_activity,
            store.events_interactions,
        )
        for event in await collection.find_by_guild(guild_id, types=told, limit=count)
    ]
    newest = sorted(found, key=lambda event: log_cards.as_aware(event["ts"]))[::-1]
    lines = [event_line(event) for event in newest[:count]]
    return [line for line in lines if line]


def event_line(event: Mapping[str, Any]) -> str | None:
    """How the server card tells one event, its time first, None for one it leaves
    out."""
    told = _event_text(event)
    if told is None:
        return None

    stamp = log_cards.as_aware(event["ts"]).strftime("%b %-d %H:%M")
    return f"`{stamp}` {told}"


def _event_text(event: Mapping[str, Any]) -> str | None:
    props = event.get("props") or {}
    feature = log_cards.feature_name(event.get("cog")) or "Keiko"
    lines = _event_texts(props, feature, event.get("cog"))
    return lines.get(str(event.get("type")))


def _event_texts(
    props: Mapping[str, Any], feature: str, cog: str | None
) -> dict[str, str]:
    step = props.get("step_key")
    where = log_cards.step_name(str(cog), str(step)) if step and cog else ""
    seconds = int((props.get("duration_ms") or 0) / 1000)
    command = f"/{props['command']}" if props.get("command") else feature
    return {
        "guild.joined": "➡️ Keiko joined",
        "guild.removed": "🚪 Keiko left",
        "guild.greeting_sent": "👋 Greeting sent with "
        f"{log_cards.plural(props.get('features_offered'), 'feature')} offered",
        "setup.completed": f"✅ {feature} setup completed in {log_cards.span(seconds)}",
        "setup.validation_failed": f"⚠️ {feature} refused {_with_article(step)}",
        "setup.abandoned": _abandoned(feature, where, props.get("reason")),
        "feature.enabled": f"✅ {feature} turned on",
        "feature.disabled": f"🛑 {feature} turned off",
        "feature.paused": f"⏸️ {feature} paused",
        "feature.unpaused": f"▶️ {feature} resumed",
        "config.changed": f"🔧 {feature} changed",
        "feature.item_added": f"➕ {log_cards.list_item_name(cog)} added to {feature}",
        "feature.item_removed": f"➖ {log_cards.list_item_name(cog)} removed from "
        f"{feature}",
        "command.failed": f"❌ {command} failed",
    }


def _abandoned(feature: str, where: str, reason: Any) -> str:
    if reason == "restart":
        return f"⌛ {feature} setup stopped when Keiko restarted"

    return (
        f"⌛ {feature} setup given up at {where}"
        if where
        else f"⌛ {feature} setup given up"
    )


def _with_article(key: Any) -> str:
    words = str(key or "value").replace("_", " ")
    return f"{'an' if words[:1] in 'aeiou' else 'a'} {words}"


async def person_shown(bot: Any, user: Any) -> PersonShown:
    """What the People card shows of `user`: the servers they added Keiko to, then
    the ones they own whose inviter is unknown."""
    user_id = str(user.id)
    settings = data().guild_settings
    added = await settings.find_servers_by_added_by(user_id)
    owned = [
        server
        for server in await settings.find_servers_by_owner(user_id)
        if not server.get("added_by")
    ]
    servers = [await _person_server(bot, server, added=True) for server in added] + [
        await _person_server(bot, server, added=False) for server in owned
    ]
    avatar = getattr(user, "display_avatar", None)
    return PersonShown(
        user_id=user_id,
        name=str(getattr(user, "name", user_id)),
        avatar=str(avatar.url) if avatar else design.picture("nerd"),
        created_at=getattr(user, "created_at", None),
        servers=tuple(servers),
        read_at=datetime.now(timezone.utc),
    )


async def _person_server(
    bot: Any, server: Mapping[str, Any], *, added: bool
) -> PersonServer:
    guild_id = str(server["guild_id"])
    guild = bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
    return PersonServer(
        guild_id=guild_id,
        name=guild.name if guild else str(server.get("name") or guild_id),
        added=added,
        joined_at=server.get("joined_at") or server.get("created_at"),
        members=guild.member_count if guild else None,
        left_at=None if guild or server.get("present") else server.get("left_at"),
        features_on=len(await features_on(guild_id)),
    )


async def forget_guild(guild_id: str, *, erase: bool = True) -> ErasedRecords:
    """Erase every record Keiko keeps of a guild's activity, the queued ones first;
    only count them when not `erase`, so the question tells what the erasure takes."""
    await analytics.flush()
    await analytics.written()
    store = data().databases
    operation = store.delete_guild_rows if erase else store.count_guild_rows
    found = {"events": 0, "months": 0, "profile": 0, "traces": 0}
    for place in await retention.places():
        kind = _analytics_kind(place)
        if kind:
            found[kind] += await operation(
                place.database, place.collection, guild_id, place.field
            )
    return {
        "events": found["events"],
        "months": found["months"],
        "profile": found["profile"],
        "traces": found["traces"],
    }


def _analytics_kind(place: retention.Place) -> str:
    if place.database == "events":
        return "events"

    return {
        "guild.analytics_events": "events",
        "guild.blocked_links": "events",
        "guild.analytics_guild_month": "months",
        "analytics.counts": "months",
        "guild.analytics_guild_profile": "profile",
        "analytics.lifetime": "profile",
        "traces.runs": "traces",
    }.get(f"{place.database}.{place.collection}", "")


async def update_admin_configs(bot: Any, configs: dict[str, int]) -> None:
    """Save operator ids and use them at once."""
    await data().keiko_settings.update_operator(configs)
    for key, value in configs.items():
        setattr(bot.config, key.upper(), value)

    analytics.record(
        "keiko.settings_changed",
        props={"group": "operator", "changed_keys": sorted(configs)},
    )


async def update_status(bot: Any, status: str) -> None:
    """Show `status` beside the activity that runs now, and save it."""
    bot.status = discord.Status(status)
    running = bot.activity
    shown = (
        presence.activity_of(running.type, running.name)
        if running is not None
        else presence.activity_of(discord.ActivityType.playing, None)
    )
    await presence.show(bot, shown)
    await _save_presence({DBConfigs.KEIKO_STATUS: status})


async def pin_activity(bot: Any, kind: int, text: str) -> None:
    """Pin the saved presence with the activity `kind` and its `text`, show it and
    save it."""
    await _pin(bot, {DBConfigs.KEIKO_ACTIVITY: kind, DBConfigs.KEIKO_DESCRIPTION: text})


async def update_rotation(bot: Any, rotate: bool) -> None:
    """Let Keiko's status rotate again from its next turn, or pause it on the saved
    status, shown at once, as a restart shows it; and save the choice."""
    if not rotate:
        await _pin(bot, {})
        return

    await _save_presence({DBConfigs.KEIKO_ROTATES: True})


async def _pin(bot: Any, changed: Mapping[str, Any]) -> None:
    settings = await data().keiko_settings.find_keiko_settings()
    pinned = {**settings[DBConfigs.KEIKO_PRESENCE], **changed}
    kind = pinned[DBConfigs.KEIKO_ACTIVITY]
    await presence.show(
        bot, presence.activity_of(kind, pinned[DBConfigs.KEIKO_DESCRIPTION])
    )
    await _save_presence({**changed, DBConfigs.KEIKO_ROTATES: False})


async def _save_presence(fields: Mapping[str, Any]) -> None:
    await data().keiko_settings.update_presence(fields)
    presence.forget_rotates()
    analytics.record(
        "keiko.settings_changed",
        props={"group": "presence", "changed_keys": sorted(fields)},
    )


async def find_choices(bot: Any, typed: str) -> list[tuple[str, str]]:
    """What `/admin find` offers for `typed`: the servers whose name or ID holds it,
    Keiko's and the ones it left, then the people who added Keiko or own a server
    with it, each `(name, server:<id> or user:<id>)`."""
    text = typed.strip().casefold()
    servers = {
        str(guild.id): guild.name
        for guild in bot.guilds
        if text in guild.name.casefold() or text in str(guild.id)
    }
    recorded = await data().guild_settings.find_every_server()
    for stored in recorded:
        name = str(stored.get("name") or "")
        guild_id = str(stored["guild_id"])
        if guild_id not in servers and (text in name.casefold() or text in guild_id):
            servers[guild_id] = name or guild_id
    known = {
        str(person)
        for stored in recorded
        for person in (stored.get("added_by"), stored.get("owner_id"))
        if person
    }
    people = {}
    for person in sorted(known):
        user = bot.get_user(int(person)) if person.isdigit() else None
        name = str(user.name) if user else ""
        if text in name.casefold() or text in person:
            people[person] = name or person
    choices = [
        (f"🏠 {name}", f"server:{guild_id}")
        for guild_id, name in list(servers.items())[: Commands.ADMIN_FIND_SERVERS]
    ]
    choices += [
        (f"👤 {name}", f"user:{user_id}")
        for user_id, name in list(people.items())[: Commands.ADMIN_FIND_PEOPLE]
    ]
    return choices


async def found_by(bot: Any, text: str) -> tuple[str, str] | None:
    """What `/admin find` or Find opens for `text`: a chosen `server:<id>` or
    `user:<id>`; a number that is a server Keiko knows; any other number, the person;
    a name only one server holds; else nothing."""
    typed = text.strip()
    kind, _, value = typed.partition(":")
    if kind in ("server", "user") and value.isdigit():
        return kind, value

    if typed.isdigit():
        known = bot.get_guild(int(typed)) or await data().guild_settings.find_settings(
            typed
        )
        return ("server", typed) if known else ("user", typed)

    matches = [
        value
        for name, value in await find_choices(bot, typed)
        if value.startswith("server:")
    ]
    if len(matches) == 1:
        return "server", matches[0].removeprefix("server:")
    return None


async def todays_log(bot: Any) -> tuple[date, bytes, str]:
    """Today's day, the lines its hourly files hold, and the Grafana link of today."""
    now = datetime.now(timezone.utc)
    files = logger.hourly_files()
    lines = (
        await to_thread(logs_archive.day_lines, files.directory, now.date())
        if files is not None
        else b""
    )
    start, _end = log_cards.day_window(now.date())
    environment = "prod" if bot.config.is_prod() else "dev"
    grafana = log_cards.grafana_explore("", start, now, environment)
    return now.date(), lines, grafana


async def synced(bot: Any) -> tuple[int, list[str], str]:
    """Sync the global commands and the admin server's: how many global ones, the
    admin server's by name, and that server's name."""
    admin = bot.config.ADMIN_GUILD_ID
    synced_globally = await bot.tree.sync()
    here = await bot.tree.sync(guild=discord.Object(admin))
    names = [
        f"/{command.name}"
        if command.type is discord.AppCommandType.chat_input
        else command.name
        for command in here
    ]
    server = bot.get_guild(admin)
    return len(synced_globally), names, server.name if server else "the admin server"


def restart_keiko() -> None:
    """Stop Keiko the way a deploy does, so Docker starts it again."""
    signal.raise_signal(signal.SIGTERM)


class Screens:
    """One operator's walk through /admin: each screen drawn in place of the last,
    what Keiko follows read once."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        self.following: subscriptions.Following | None = None
        self.following_failed = ""

    async def open_hub(self, interaction: discord.Interaction, *, new: bool) -> None:
        """Draw the hub."""
        await self._waiting(interaction, new)
        await self._show(interaction, await self._hub(), new=new)

    async def open_found(self, interaction: discord.Interaction, text: str) -> None:
        """Open what `text` finds, a server or a person, or say nothing was found."""
        await self._waiting(interaction, True)
        found = await found_by(self.bot, text)
        await self._found(interaction, found, text, new=True)

    async def open_server(
        self,
        interaction: discord.Interaction,
        guild_id: str,
        *,
        new: bool,
        back: Pressed | None = None,
    ) -> None:
        """Draw the card of the server `guild_id`."""
        await self._waiting(interaction, new)
        await self._show(interaction, await self._server(guild_id, back), new=new)

    async def open_person(
        self, interaction: discord.Interaction, user: Any, *, new: bool
    ) -> None:
        """Draw the People card of `user`."""
        await self._waiting(interaction, new)
        await self._show(interaction, await self._person(user), new=new)

    async def _found(
        self,
        interaction: discord.Interaction,
        found: tuple[str, str] | None,
        text: str,
        *,
        new: bool,
    ) -> None:
        if found is not None and found[0] == "server":
            view = await self._server(found[1], None)
        elif found is not None:
            user = await self._user(found[1])
            view = (
                await self._person(user)
                if user is not None
                else nothing_found_card(text, {"back": self._to_hub})
            )
        else:
            view = nothing_found_card(text, {"back": self._to_hub})
        await self._show(interaction, view, new=new)

    async def _user(self, user_id: str) -> Any:
        try:
            return await self.bot.fetch_user(int(user_id))
        except (discord.NotFound, discord.HTTPException, ValueError):
            return None

    async def _hub(self) -> CardMessage:
        health = await health_of(self.bot)
        keiko = await keiko_shown(self.bot)
        return hub_card(
            health,
            await self._following_line(),
            keiko_line(keiko),
            previews_line(previews_shown()),
            {
                "find": self._find,
                "review": self._to_subscriptions,
                "edit": self._to_keiko,
                "post": self._to_previews,
                "todays_log": self._to_todays_log,
                "sync_commands": self._sync_commands,
                "restart": self._ask_restart,
            },
        )

    async def _following_line(self) -> tuple[str, tuple[str, ...]]:
        found = await self._read_following()
        if found is None:
            return "Not read", (
                f"Reading the subscriptions failed with {self.following_failed}",
            )

        return following_line(found)

    async def _read_following(self) -> subscriptions.Following | None:
        if self.following is None and not self.following_failed:
            try:
                self.following = await subscriptions.following(self.bot)
            except Exception as error:  # noqa: BLE001 - told on the hub, never raised
                self.following_failed = type(error).__name__
        return self.following

    async def _to_hub(self, interaction: discord.Interaction) -> None:
        await self.open_hub(interaction, new=False)

    async def _find(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(FindModal(self))

    async def found_typed(self, interaction: discord.Interaction, text: str) -> None:
        """Open what the Find modal's `text` finds, in place of the hub."""
        await interaction.response.defer()
        found = await found_by(self.bot, text)
        await self._found(interaction, found, text, new=False)

    async def _server(self, guild_id: str, back: Pressed | None) -> CardMessage:
        shown = await server_shown(self.bot, guild_id)
        if shown is None:
            return nothing_found_card(guild_id, {"back": self._to_hub})

        async def again(interaction: discord.Interaction) -> None:
            await self.open_server(interaction, guild_id, new=False, back=back)

        async def history(interaction: discord.Interaction) -> None:
            await _history(interaction, guild_id)

        async def timeline(interaction: discord.Interaction) -> None:
            today = datetime.now(timezone.utc).date()
            views = await server_views(guild_id, shown.name, today, "since")
            await views.opened()
            await interaction.response.send_message(view=views, ephemeral=True)

        async def forget(interaction: discord.Interaction) -> None:
            await self._ask_forget(interaction, shown, again)

        return server_card(
            shown,
            {
                "history": history,
                "full_timeline": timeline,
                "forget": forget,
                "back": back or self._to_hub,
            },
        )

    async def _ask_forget(
        self, interaction: discord.Interaction, shown: ServerShown, back: Pressed
    ) -> None:
        await interaction.response.defer()
        counts = await forget_guild(shown.guild_id, erase=False)

        async def erase(answered: discord.Interaction) -> None:
            await answered.response.defer()
            erased = await forget_guild(shown.guild_id)
            await answered.edit_original_response(
                view=forgotten_card(shown.name, erased, {"back": back})
            )

        question = ConfirmActionCard(
            forget_question(shown.name, counts),
            erase,
            str(interaction.locale),
            answers=("Forget", "Cancel"),
            on_cancel=back,
            danger=True,
        )
        await interaction.edit_original_response(view=question)

    async def _person(self, user: Any) -> CardMessage:
        shown = await person_shown(self.bot, user)

        async def again(interaction: discord.Interaction) -> None:
            await self.open_person(interaction, user, new=False)

        pressed: dict[str, Pressed] = {"back": self._to_hub}
        for server in shown.servers:
            pressed[f"open:{server.guild_id}"] = self._opener(server.guild_id, again)
        return people_card(shown, pressed)

    def _opener(self, guild_id: str, back: Pressed) -> Pressed:
        async def opened(interaction: discord.Interaction) -> None:
            await self.open_server(interaction, guild_id, new=False, back=back)

        return opened

    async def _to_subscriptions(self, interaction: discord.Interaction) -> None:
        await self._waiting(interaction, False)
        found = await self._read_following()
        if found is None:
            view = told_card(
                "📡 Subscriptions",
                f"Reading the subscriptions failed with {self.following_failed}",
                rows=(_back({"back": self._to_hub}),),
            )
        else:
            view = subscriptions_card(
                found, {"sync": self._ask_sync, "back": self._to_hub}
            )
        await self._show(interaction, view, new=False)

    async def _ask_sync(self, interaction: discord.Interaction) -> None:
        found = self.following
        if found is None:
            await self._to_subscriptions(interaction)
            return

        if not found.unneeded().count():
            await interaction.response.edit_message(
                view=synced_card(found, {"back": self._to_hub})
            )
            return

        async def remove(answered: discord.Interaction) -> None:
            await answered.response.defer()
            await subscriptions.remove_unneeded(self.bot, answered, found.unneeded())
            self.following = None
            await answered.edit_original_response(
                view=synced_card(found, {"back": self._to_hub})
            )

        count = found.unneeded().count()
        question = ConfirmActionCard(
            sync_question(found),
            remove,
            str(interaction.locale),
            answers=(f"Remove {count}", "Cancel"),
            on_cancel=self._to_subscriptions,
            danger=True,
        )
        await interaction.response.edit_message(view=question)

    async def _to_keiko(self, interaction: discord.Interaction) -> None:
        await self._waiting(interaction, False)
        await self._show(interaction, await self._keiko(), new=False)

    async def _keiko(self) -> CardMessage:
        shown = await keiko_shown(self.bot)

        async def status(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(StatusModal(self, shown.status))

        async def activity(interaction: discord.Interaction) -> None:
            modal = ActivityModal(self, shown.kind, shown.description)
            await interaction.response.send_modal(modal)

        async def pin(interaction: discord.Interaction) -> None:
            await update_rotation(self.bot, False)
            await self._to_keiko(interaction)

        async def rotate(interaction: discord.Interaction) -> None:
            await update_rotation(self.bot, True)
            await self._to_keiko(interaction)

        async def channels(interaction: discord.Interaction) -> None:
            await interaction.response.edit_message(
                view=channels_card(shown, self._channel_saver, {"back": self._to_keiko})
            )

        return keiko_card(
            shown,
            {
                "status": status,
                "activity": activity,
                "pin": pin,
                "rotate": rotate,
                "channels": channels,
                "back": self._to_hub,
            },
        )

    def _channel_saver(self, key: str) -> Callable[..., Coroutine[Any, Any, None]]:
        async def save(interaction: discord.Interaction, values: list[Any]) -> None:
            if values:
                await update_admin_configs(self.bot, {key: int(values[0].id)})
            await interaction.response.defer()

        return save

    async def saved_status(self, interaction: discord.Interaction, status: str) -> None:
        """Save the status the modal picked and tell it."""
        await interaction.response.defer()
        await update_status(self.bot, status)
        _emoji, word = status_words(status)
        await self._show(
            interaction,
            told_card(
                "✅ Saved",
                f"Keiko is {word.lower()} now",
                "Everyone sees it beside Keiko's name",
                (_back({"back": self._to_keiko}),),
            ),
            new=False,
        )

    async def saved_activity(
        self, interaction: discord.Interaction, kind: int, text: str
    ) -> None:
        """Pin the activity the modal wrote and tell it."""
        await interaction.response.defer()
        await pin_activity(self.bot, kind, text)
        line = activity_line(
            KeikoShown("online", kind, text, rotates=False, channels=())
        )
        await self._show(
            interaction,
            told_card(
                "✅ Saved",
                f"Keiko is {line[:1].lower()}{line[1:]} now",
                "This status stays until you rotate again",
                (_back({"back": self._to_keiko}),),
            ),
            new=False,
        )

    async def _to_previews(self, interaction: discord.Interaction) -> None:
        shown = previews_shown()
        if not shown:
            await interaction.response.defer()
            return

        channel = getattr(interaction, "channel", None)
        picked = {
            "card": shown[0].name,
            "member": interaction.user.id,
            "channel": channel.id if channel is not None else 0,
        }

        def picker(name: str) -> Callable[..., Coroutine[Any, Any, None]]:
            async def pick(answered: discord.Interaction, values: list[Any]) -> None:
                if values:
                    chosen = values[0]
                    picked[name] = chosen if name == "card" else chosen.id
                await answered.response.defer()

            return pick

        async def post(answered: discord.Interaction) -> None:
            await self._post_preview(answered, picked)

        place = self._admin_name()
        view = previews_card(
            shown,
            (str(picked["card"]), int(picked["member"]), int(picked["channel"])),
            place,
            {
                "card": picker("card"),
                "member": picker("member"),
                "channel": picker("channel"),
                "post": post,
                "back": self._to_hub,
            },
        )
        await interaction.response.edit_message(view=view)

    async def _post_preview(
        self, interaction: discord.Interaction, picked: Mapping[str, Any]
    ) -> None:
        await interaction.response.defer()
        name = str(picked["card"])
        guild = interaction.guild
        member = guild.get_member(int(picked["member"])) if guild else None
        channel = guild.get_channel(int(picked["channel"])) if guild else None
        owner = next(command for command in commands() if name in command.previews)
        posted = await owner.previews[name](
            interaction, member=member or interaction.user, channel=channel
        )
        label = next(
            preview.label for preview in previews_shown() if preview.name == name
        )
        target = channel or interaction.channel
        rows: list[discord.ui.Item[Any]] = []
        if posted is not None and guild is not None and target is not None:
            jump = f"https://discord.com/channels/{guild.id}/{target.id}/{posted.id}"
            rows.append(log_cards.link("Jump to message", jump))
        rows.append(_back({"back": self._to_hub}))
        await self._show(
            interaction,
            told_card(
                f"🧪 Posted the {label.lower()}",
                f"For <@{picked['member']}> in <#{getattr(target, 'id', 0)}>",
                "Nothing was saved",
                rows,
            ),
            new=False,
        )

    async def _to_todays_log(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        day, lines, grafana = await todays_log(self.bot)
        view = todays_log_card(day, len(lines), grafana, {"back": self._to_hub})
        if len(lines) > DiscordLimits.UPLOAD_BYTES:
            await interaction.edit_original_response(view=view)
            return

        attached = discord.File(BytesIO(lines), filename=log_file_name(day))
        await interaction.edit_original_response(view=view, attachments=[attached])

    async def _sync_commands(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        global_count, names, server = await synced(self.bot)
        view = told_card(
            "🔄 Commands synced",
            f"{log_cards.plural(global_count, 'global command')} and "
            f"{len(names)} in {server}",
            log_cards.and_list(names),
            (_back({"back": self._to_hub}),),
        )
        await interaction.edit_original_response(view=view)

    async def _ask_restart(self, interaction: discord.Interaction) -> None:
        health = await health_of(self.bot)

        async def stop(answered: discord.Interaction) -> None:
            await question.close(answered)
            restart_keiko()

        question = ConfirmActionCard(
            restart_question(health),
            stop,
            str(interaction.locale),
            answers=("Restart", "Cancel"),
            on_cancel=self._to_hub,
            danger=True,
        )
        await interaction.response.edit_message(view=question)

    def _admin_name(self) -> str:
        server = self.bot.get_guild(self.bot.config.ADMIN_GUILD_ID)
        return server.name if server else "the admin server"

    @staticmethod
    async def _waiting(interaction: discord.Interaction, new: bool) -> None:
        if interaction.response.is_done():
            return

        if new:
            await interaction.response.defer(ephemeral=True, thinking=True)
            return

        await interaction.response.defer()

    @staticmethod
    async def _show(
        interaction: discord.Interaction, view: CardMessage, *, new: bool
    ) -> None:
        if new:
            await interaction.followup.send(
                view=view, ephemeral=True, **sent_files(view.files)
            )
            return

        await interaction.edit_original_response(view=view)


async def server_views(guild_id: str, name: str, day: date, shown: str) -> CardPages:
    """A server's Today and Since the start, named because they inspect it, opened
    privately for an operator on the view `shown`: its runs of `day`, or its story
    since Keiko joined, oldest first, each page read on its own; the view on show
    blue and turned off."""
    switches = {
        "today": _button(look("admin", "server_views", "today"), "Today", None),
        "since": _button(
            look("admin", "server_views", "since"), "Since the start", None
        ),
    }
    opened = {
        "today": lambda: _today_pages(guild_id, name, day),
        "since": lambda: _story_pages(guild_id, name),
    }
    _switched(switches, shown)
    draw, pages = await opened[shown]()
    arrows = (
        ("Older", look("admin", "server_views", "older")),
        ("Newer", look("admin", "server_views", "newer")),
    )
    views = CardPages(
        draw, pages, controls=(discord.ui.ActionRow(*switches.values()),), arrows=arrows
    )
    for key, button in switches.items():
        button.callback = _switching(views, switches, key, opened[key])  # type: ignore[method-assign,assignment]
    return views


def _switched(switches: Mapping[str, discord.ui.Button[Any]], shown: str) -> None:
    for key, button in switches.items():
        on_show = key == shown
        found = look("admin", "server_view_shown" if on_show else "server_views", key)
        button.style = button_style(found.style)
        button.disabled = on_show


def _switching(
    views: CardPages,
    switches: Mapping[str, discord.ui.Button[Any]],
    key: str,
    pages_of: Callable[[], Coroutine[Any, Any, Pages]],
) -> Pressed:
    async def pressed(interaction: discord.Interaction) -> None:
        _switched(switches, key)
        await views.start_over(interaction, pages_of)

    return pressed


async def _today_pages(guild_id: str, name: str, day: date) -> Pages:
    start, end = log_cards.day_window(day)
    found = await data().events_commands.find_runs(
        guild_id, start, end + timedelta(days=1)
    )
    runs = [
        run for run in map(log_cards.run_of, found) if start <= run.started_at < end
    ]
    card = log_cards.server_day(name, day, runs)

    async def draw(_page: int) -> CardPage:
        return card, ()

    return draw, 1


async def _story_pages(guild_id: str, name: str) -> Pages:
    store = data().events_changes
    joined = await store.find_by_guild(guild_id, types=["guild.joined"])
    server = await data().guild_settings.find_settings(guild_id) or {}
    known = [server.get("created_at"), *(change["ts"] for change in joined)]
    first = min(
        (log_cards.as_aware(each) for each in known if isinstance(each, datetime)),
        default=None,
    )
    since = first or datetime(2000, 1, 1, tzinfo=timezone.utc)
    size = LogChannels.SINCE_START_PAGE
    lines = await store.count_story(guild_id, since, log_cards.CHANGED)

    async def draw(page: int) -> CardPage:
        found = await store.find_story(
            guild_id, since, log_cards.CHANGED, (page - 1) * size, size
        )
        ran = [line for line in found if line.get("type") == "command.finished"]
        changes = [line for line in found if line.get("type") != "command.finished"]
        told = log_cards.story_of(changes, [log_cards.run_of(run) for run in ran])
        joined_on = first.date() if first else None
        timeline = log_cards.Timeline(name, joined_on, tuple(told))
        return log_cards.server_since_start(timeline), ()

    return draw, -(-lines // size)


async def _history(interaction: discord.Interaction, guild_id: str) -> None:
    async def fetch(
        _interaction: discord.Interaction, _user: str | None
    ) -> list[dict[str, Any]]:
        return await find_changes(guild_id)

    browser = RecordsBrowser(
        fetch=fetch,
        to_fields=lambda records, _asked: history_fields(records),
        copy="commands.records.changes",
        locale="en-us",
    )
    await browser.send(interaction)


def history_fields(records: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """A server's changes as its History lists them for the operator, in English:
    what changed, then who changed it and when, Keiko's own as what it does on
    leaving."""
    fields = {}
    for number, change in enumerate(records, start=1):
        actor = change.get("actor") or {}
        said = (
            f"By <@{actor['id']}> on {discord_time(change['ts'])}"
            if actor.get("kind") == "user" and actor.get("id")
            else "By Keiko when it left the server"
        )
        fields[f"{number}. {log_cards.change_line(change, with_actor=False)}"] = said
    return fields


class FindModal(discord.ui.Modal):
    """Find: a server or a person by name or ID."""

    def __init__(self, screens: Screens) -> None:
        super().__init__(title="Find", timeout=ViewConstants.LONG_TIMEOUT_SECONDS)
        self.screens = screens
        self.typed: discord.ui.TextInput[Any] = discord.ui.TextInput(
            placeholder="Toca dos Corgis", max_length=Commands.ADMIN_FIND_LENGTH
        )
        self.add_item(
            discord.ui.Label(
                text="Name or ID",
                description="A server or a person",
                component=self.typed,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Open what was typed."""
        await self.screens.found_typed(interaction, self.typed.value)


class StatusModal(discord.ui.Modal):
    """Keiko's status, picked from the four Discord shows."""

    def __init__(self, screens: Screens, current: str) -> None:
        super().__init__(
            title="Keiko's status", timeout=ViewConstants.LONG_TIMEOUT_SECONDS
        )
        self.screens = screens
        options = []
        for status in ("online", "idle", "dnd", "invisible"):
            emoji, word = status_words(status)
            options.append(
                discord.SelectOption(
                    label=word, value=status, emoji=emoji, default=status == current
                )
            )
        self.picked: discord.ui.Select[Any] = discord.ui.Select(options=options)
        self.add_item(
            discord.ui.Label(
                text="Status",
                description="What everyone sees beside Keiko's name",
                component=self.picked,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Save the status picked."""
        await self.screens.saved_status(interaction, self.picked.values[0])


class ActivityModal(discord.ui.Modal):
    """Keiko's activity: its type and its text, pinned on save."""

    def __init__(self, screens: Screens, kind: int, text: str) -> None:
        super().__init__(
            title="Keiko's activity", timeout=ViewConstants.LONG_TIMEOUT_SECONDS
        )
        self.screens = screens
        self.kind: discord.ui.Select[Any] = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=activity_words(value), value=str(value), default=value == kind
                )
                for value in (0, 2, 3, 5)
            ]
        )
        self.text: discord.ui.TextInput[Any] = discord.ui.TextInput(
            default=text, max_length=design.tokens().interface.limits.status
        )
        self.add_item(discord.ui.Label(text="Type", component=self.kind))
        self.add_item(
            discord.ui.Label(
                text="Text",
                description="Saving it pins this line and stops the rotation",
                component=self.text,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Pin the activity written."""
        await self.screens.saved_activity(
            interaction, int(self.kind.values[0]), self.text.value
        )
