"""The cards of the admin log channels, each built from plain data: the day's
commands, one flow, one error, the start, the daily report, the night's files, a
server joined or left. A card names a server by its ID alone and carries the button
that inspects it; only the views that inspect a server name it."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from typing import Any
from urllib.parse import quote

import discord

from app.constants import Commands as commands_constants
from app.constants import DiscordLimits, LogChannels, Observability, ViewConstants
from app.core import design, markdown
from app.core.commands import message_action
from app.core.flows import began
from app.core.utils import ml
from app.ui.embed import (
    CardMessage,
    NamedCard,
    card_footer,
    card_header,
    card_row,
    component_frame,
)
from app.ui.message_actions import (
    MessageActionButton,
    routed_button,
    routed_select,
)

COMPONENT = "records"
INSPECT = "inspect_server"
SERVER_DAY = "server_day"
OPEN_HUB = "open_hub"
PAGE_BEFORE, PAGE_AFTER = "previous_day_page", "next_day_page"
CARD_ACTIONS = (INSPECT, SERVER_DAY, OPEN_HUB, PAGE_BEFORE, PAGE_AFTER)
"""The actions a log card's buttons and selects name, outside any copy."""

GROUPS = (
    ("❌", "Commands with errors", ("failed",)),
    ("✅", "New commands saved", ("saved", "turned_on")),
    ("🛑", "Commands turned off", ("turned_off",)),
    ("⌛", "Commands given up", ("given_up",)),
    ("▶️", "Other commands", ("ran", "changed", "paused", "resumed", "stopped")),
)
"""The day card's groups, in order: each its emoji, its title and the outcomes of
`command.finished` it holds."""

RUN_TITLES: dict[str, tuple[str, str, design.ColourName | None]] = {
    "saved": ("✅", "{name} saved", "success"),
    "turned_on": ("✅", "{name} turned on", "success"),
    "given_up": ("⌛", "Gave up on {name}", "warning"),
    "stopped": ("⌛", "{name} denied to a member", "warning"),
    "turned_off": ("🛑", "{name} turned off", "muted"),
    "failed": ("❌", "{name} failed", "danger"),
    "changed": ("🔧", "{name} changed", None),
    "paused": ("⏸️", "{name} paused", None),
    "resumed": ("▶️", "{name} resumed", None),
    "ran": ("▶️", "{name}", None),
}
"""A flow card's emoji, title and accent by the run's outcome; the house colour when
none."""

DONE_VERBS = {
    "changed": "changed",
    "paused": "paused",
    "resumed": "resumed",
    "turned_on": "turned on",
}
"""What a run of a feature's panel did, as the day card's line says it."""

OUTCOME_WORDS = (
    ("saved", "saved"),
    ("turned_on", "turned on"),
    ("changed", "changed"),
    ("paused", "paused"),
    ("resumed", "resumed"),
    ("turned_off", "turned off"),
    ("given_up", "given up"),
    ("stopped", "refused"),
    ("failed", "failed"),
)
"""How the daily report counts the day's runs by outcome, in order; a plain run is
implied by the total."""

OPENED_FROM = {
    "slash": "Opened with {path}",
    "setup_dashboard": "Opened from {setup}",
    "setup_option": "Opened with {setup}",
    "help_button": "Opened from the help",
    "commands_button": "Opened from the command list",
    "expired_button": "Opened again from an expired screen",
    "activation_button": "Opened from the activation",
    "manager": "Opened from the panel",
    "message_action": "Opened from a button on a message",
    "context_menu": "Opened from a menu",
}
"""The first line of a session's flow card by where it started."""

NUMBER_LIKE = re.compile(r"[\w-]*\d[\w-]*")


@dataclass(frozen=True)
class Run:
    """One run as the cards read it: who ran what where, how it ended and, when it
    stopped short, where and why; `started_with` is the first line of its card when
    a control on a message started it, `flow_id` the flow it is part of and `lines`
    what it told on its way, each with its time."""

    name: str
    outcome: str
    started_at: datetime
    guild_id: str | None = None
    user_id: str | None = None
    feature: bool = False
    reason: str | None = None
    step: str | None = None
    step_index: int | None = None
    steps_total: int | None = None
    error_type: str | None = None
    started_with: str = ""
    flow_id: str | None = None
    lines: tuple[tuple[datetime, str], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class Flow:
    """A command and what was pressed afterwards on the messages it produced: its runs,
    oldest first, how many its card has no room for, left out of the middle, and the
    first that failed."""

    runs: tuple[Run, ...] = ()
    hidden: int = 0
    failed: Run | None = None


@dataclass(frozen=True)
class ErrorSeen:
    """One error signature as its card shows it: what failed, how often and when, for
    whom and where, the run that hit it last and the last frames of its traceback."""

    error: str
    first_at: datetime
    last_at: datetime
    count: int = 1
    subject: str = ""
    emoji: str = "⚙️"
    user_id: str | None = None
    guild_ids: tuple[str, ...] = ()
    trace_id: str | None = None
    job: bool = False
    status: str | None = None
    code: int | None = None
    frames: tuple[str, ...] = ()
    grafana: str = ""


@dataclass(frozen=True)
class Startup:
    """What the start card says: when Keiko was ready, as whom, where, how it shows
    itself, and the reconnection of the same process when there was one."""

    ready_at: datetime
    bot_name: str
    version: str
    author: str
    servers: int
    users: int
    synced: bool
    presence: str
    prefix: str
    seconds_to_ready: int
    reconnected_at: datetime | None = None
    offline_seconds: int | None = None
    grafana: str = ""


@dataclass(frozen=True)
class Block:
    """One item of a report card: its bold title with its emoji, its muted lines, its
    problems quoted and the link button beside it, the emoji inside the bold when
    `whole_bold`."""

    emoji: str
    title: str
    muted: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    link: tuple[str, str] | None = None
    whole_bold: bool = False


@dataclass(frozen=True)
class Section:
    """A part of a report card under its heading, none for the part at its top."""

    heading: str | None
    blocks: tuple[Block, ...]


@dataclass(frozen=True)
class DailyReport:
    """The day before told once a night: the version line, its sections and the day
    in Grafana, in yellow when something needs a look."""

    day: date
    version: str
    sections: tuple[Section, ...]
    grafana: str = ""
    warning: bool = False


@dataclass(frozen=True)
class StoredFile:
    """One file of the night: its title, its muted lines and its problems quoted, and
    where it is read: a link when stored outside Discord, the file the card carries
    otherwise."""

    emoji: str
    title: str
    muted: tuple[str, ...] = ()
    link: tuple[str, str] | None = None
    attachment: str | None = None
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class NightFiles:
    """The files one night stored, and the bucket that holds them, None when they are
    attached to the card instead."""

    day: date
    files: tuple[StoredFile, ...]
    bucket: str | None = None


@dataclass(frozen=True)
class ServerChange:
    """A server joined or left: by whom, its owner, its size, when, and what the card
    says under it."""

    guild_id: str
    owner_id: str | None
    happened_at: datetime
    servers: int
    members: int | None = None
    inviter_id: str | None = None
    greeted: bool | None = None
    offered: int = 0
    days: int | None = None
    features_on: int = 0
    deliveries: int = 0


@dataclass(frozen=True)
class Timeline:
    """One page of a server's story since Keiko joined: its name, the day it joined
    and the page's lines, oldest first."""

    name: str
    joined_on: date | None
    lines: tuple[tuple[datetime, str], ...]


def run_of(envelope: dict[str, Any]) -> Run:
    """A run as the cards read it, from its `command.finished` event: a setup or a
    panel named by its feature and its step, any other run by its command."""
    props = envelope.get("props") or {}
    feature = props.get("kind") in ("setup", "panel")
    cog = envelope.get("cog")
    action = props.get("action")
    name = (
        feature_name(cog)
        if feature and cog
        else props.get("command")
        or (control_name(str(action)) if action else feature_name(cog))
    )
    ended = as_stored(envelope.get("ts") or datetime.now(timezone.utc))
    step_key = props.get("step_key")
    return Run(
        name=name or "A command",
        outcome=props.get("outcome") or "ran",
        started_at=ended - timedelta(milliseconds=props.get("duration_ms") or 0),
        guild_id=envelope.get("guild_id"),
        user_id=(envelope.get("actor") or {}).get("id"),
        feature=feature,
        reason=props.get("reason"),
        step=step_name(cog, step_key) if cog and step_key else None,
        step_index=props.get("step_index"),
        steps_total=props.get("steps_total"),
        error_type=props.get("error_type"),
        started_with=control_line(str(action)) if action else "",
        flow_id=props.get("flow_id"),
    )


def as_stored(moment: datetime) -> datetime:
    """A moment in UTC to the millisecond, as Mongo gives it back, so a run reads the
    same from its event and from its document."""
    return as_aware(moment.replace(microsecond=moment.microsecond // 1000 * 1000))


def flow_with(flow: Flow, *runs: Run) -> Flow:
    """`flow` with `runs` in it, each once, within the lines its card has: the first
    ones and the latest."""
    ordered = sorted(dict.fromkeys((*flow.runs, *runs)), key=lambda run: run.started_at)
    extra = max(0, len(ordered) - LogChannels.RUN_CARD_LINES)
    half = LogChannels.RUN_CARD_LINES // 2
    failed = [run for run in ordered if run.outcome == "failed"]
    return Flow(
        runs=(*ordered[:half], *ordered[half + extra :]),
        hidden=flow.hidden + extra,
        failed=flow.failed or next(iter(failed), None),
    )


def flows_of(runs: Iterable[Run]) -> list[Flow]:
    """The flows `runs` are part of, a run of none a flow of its own, in the order
    given."""
    grouped: dict[str | int, list[Run]] = {}
    for place, run in enumerate(runs):
        grouped.setdefault(run.flow_id or place, []).append(run)
    return [flow_with(Flow(), *found) for found in grouped.values()]


def day_of(run: Run) -> date:
    """The UTC day whose card lists a run: the day its flow began, or its own."""
    return (began(run.flow_id) if run.flow_id else run.started_at).date()


def told_as(flow: Flow) -> Run:
    """The run a flow reads as: its first, failed when one of its runs did, where that
    one did, and plain once any of them did what it was asked."""
    first = flow.runs[0]
    if flow.failed is not None and flow.failed != first:
        return replace(
            first,
            outcome="failed",
            reason=None,
            error_type=flow.failed.error_type,
            step=flow.failed.name,
        )

    did = any(run.outcome == "ran" for run in flow.runs)
    if first.outcome == "stopped" and did:
        return replace(first, outcome="ran", reason=None)
    return first


def control_name(action: str) -> str:
    """The control a message action's run started from, as the cards name it: its
    button by its English label, `Inspect button`, or the control its command names;
    the action itself once no command owns it."""
    try:
        handler = message_action(action)
    except KeyError:
        return action

    if handler.control:
        return handler.control

    label = handler.label or ml(f"buttons.{action}.label", "en-us")
    return f"{label} button"


def control_line(action: str) -> str:
    """How a flow card tells a message action's run began: `Pressed Inspect`, or the
    line its command gives a control that is no button."""
    try:
        handler = message_action(action)
    except KeyError:
        return f"Ran {action}"

    if handler.run_line:
        return handler.run_line

    return f"Pressed {handler.label or ml(f'buttons.{action}.label', 'en-us')}"


def first_line(run: Run) -> str:
    """The line a flow card opens with when nothing else told the run: `Denied` for a
    member Keiko refused, how a control on a message started it, else `Ran <name>`."""
    if run.outcome == "stopped":
        return "Denied"

    return run.started_with or f"Ran {run.name}"


def action_line(run: Run, opener: str | None) -> str:
    """One later action of a flow: what was pressed or ran, by whom when it was not who
    began the flow, and how it ended when not as asked."""
    who = f" by <@{run.user_id}>" if run.user_id and run.user_id != opener else ""
    ended = {
        "stopped": ", denied",
        "failed": f", failed with {run.error_type}" if run.error_type else ", failed",
    }.get(run.outcome, "")
    return f"{run.started_with or f'Ran {run.name}'}{who}{ended}"


def feature_name(cog: str | None) -> str:
    """A feature as /setup names it in English, empty for none."""
    from app.core.manager import change_label

    return change_label(cog, "en-us") if cog else ""


def list_item_name(cog: str | None) -> str:
    """One item of a feature's list as the log channels call it, `Item` for none."""
    from app.forms.form.form_yaml import registry

    try:
        composition = registry.get(str(cog)).composition
    except Exception:
        return "Item"
    return (composition.items.item if composition else None) or "Item"


def step_name(command_key: str, step_key: str) -> str:
    """A step as a flow card names it: Intro, Review, Settings for a step titled as its
    feature, `List › Item` for a list's own step, else its English title."""
    from app.core.utils import describe_step, step_titles, walked_steps
    from app.forms.form.form_yaml import IntroStep, ReviewStep

    try:
        walked = walked_steps(command_key)
    except Exception:
        return step_key

    titles = step_titles(command_key)

    def named(step: Any) -> str:
        if isinstance(step, IntroStep):
            return "Intro"

        if isinstance(step, ReviewStep):
            return "Review"

        title = str(titles.get(step.key))
        label = feature_name(command_key)
        return "Settings" if label and title.endswith(label) else title

    for step, owner in walked:
        if step.key == step_key:
            return named(step) if owner is None else f"{named(owner)} › {named(step)}"
    return describe_step(command_key, step_key)


def story_line(event: str, props: dict[str, Any], feature: str | None) -> str | None:
    """The line a session's event adds to its flow card, None for an event it skips:
    where it was opened from, each step by its name and how it ended."""
    from app.core.app_commands import configure_path

    step = (
        step_name(feature, str(props.get("step_key")))
        if feature and props.get("step_key")
        else props.get("step_key")
    )
    path = props.get("command") or ""
    if event in ("feature.setup_opened", "feature.manager_opened"):
        panel = event == "feature.manager_opened"
        return opened_line(props.get("source"), path, configure_path(), panel)

    lines = {
        "setup.step_viewed": step,
        "setup.validation_failed": f"Refused a value at {step} "
        f"({str(props.get('error_key')).replace('-', ' ')})",
        "setup.required_missing": "Confirmed with a required field empty",
        "setup.completed": "Saved",
        "setup.discarded": "Went back",
        "setup.abandoned": ENDINGS.get(props.get("reason") or "idle", ENDINGS["idle"]),
        "config.changed": "Changed the settings",
        "feature.enabled": "Turned on",
        "feature.paused": "Paused",
        "feature.unpaused": "Resumed",
        "feature.disabled": "Turned off",
        "feature.item_added": f"{list_item_name(feature)} added",
        "feature.item_removed": f"{list_item_name(feature)} removed",
        "feature.tested": "Tried the preview",
        "feature.commit_failed": f"Failed to save: {props.get('error_type')}",
        "command.failed": f"Failed with {props.get('error_type')}",
    }
    return lines.get(event)


ENDINGS = {
    "idle": f"Closed after {ViewConstants.LONG_TIMEOUT_SECONDS // 60} minutes "
    "without an answer",
    "restart": "Stopped when Keiko restarted",
    "refused": "Closed after a refused answer",
    "superseded": "Closed when another session of it opened",
}
"""How a session that stopped on its own ends its flow card, by why it stopped."""


def day_card(
    day: date, flows: Sequence[Flow], *, grafana: str = "", page: int = 1
) -> CardMessage:
    """The card of the commands one UTC day ran, each with what was pressed after it,
    grouped by how they ended and then by server, on its page `page`, the servers to
    pick and the way to the other pages under it."""
    pages = day_pages(flows)
    page = min(max(page, 1), len(pages))
    card = component_frame(COMPONENT)
    servers = Counter(flow.runs[0].guild_id for flow in flows if flow.runs[0].guild_id)
    count = plural(len(flows), "command") + " ran"
    if len(servers) > 1:
        count += f" in {len(servers)} servers"
    card_header(
        card.container,
        f"📋 Commands on {day_name(day)}",
        count,
        design.picture("nerd"),
        note=f"Page {page} of {len(pages)}, times in UTC"
        if len(pages) > 1
        else "Times in UTC",
    )
    for text in pages[page - 1]:
        card_row(card.container, text)

    rows: list[discord.ui.Item[Any]] = []
    if servers:
        options = [
            (guild_id, plural(count, "command") + " today")
            for guild_id, count in servers.most_common(DiscordLimits.SELECT_OPTIONS)
        ]
        select = routed_select(
            SERVER_DAY, day.isoformat(), "See a server's commands", options
        )
        rows.append(discord.ui.ActionRow(select))
    buttons = page_buttons(day, page, len(pages))
    if grafana:
        buttons.append(link("Open the day in Grafana", grafana))
    if buttons:
        rows.append(discord.ui.ActionRow(*buttons))
    return CardMessage(card, *rows)


def page_buttons(day: date, page: int, pages: int) -> list[discord.ui.Item[Any]]:
    """Previous and Next under a day card of several pages, each naming the page it
    turns to, off where there is none."""
    if pages == 1:
        return []

    buttons: list[discord.ui.Item[Any]] = []
    for name, turned in ((PAGE_BEFORE, page - 1), (PAGE_AFTER, page + 1)):
        button = action_button(name, f"{day.isoformat()}:{turned}")
        button.item.disabled = not 1 <= turned <= pages
        buttons.append(button)
    return buttons


def day_pages(flows: Sequence[Flow]) -> list[list[str]]:
    """The groups of the day card cut into pages of `DAY_PAGE_FLOWS` flows, fewer when
    they would not fit one message, a group that goes on over a page titled again."""
    ordered = sorted(flows, key=lambda flow: flow.runs[0].started_at)
    groups = [
        (
            f"{emoji} {markdown.label(f'{title} ({len(chosen)})')}",
            [flow for _guild_id, ran in by_server(chosen) for flow in ran],
        )
        for emoji, title, outcomes in GROUPS
        if (chosen := [flow for flow in ordered if told_as(flow).outcome in outcomes])
    ]
    listed = [(heading, flow) for heading, chosen in groups for flow in chosen]
    pages: list[list[str]] = [[]]
    for size in range(LogChannels.DAY_PAGE_FLOWS, 0, -1):
        cuts = [listed[first : first + size] for first in range(0, len(listed), size)]
        pages = [
            [
                group_text(heading, [flow for _heading, flow in shown])
                for heading, shown in groupby(cut, key=lambda one: one[0])
            ]
            for cut in cuts or [[]]
        ]
        if max(sum(map(len, page)) for page in pages) <= LogChannels.DAY_CARD_TEXT:
            break
    return pages


def by_server(flows: Sequence[Flow]) -> list[tuple[str, list[Flow]]]:
    """Flows by the ID of the server they ran in, the servers in the order they began,
    what ran in none first."""
    servers: dict[str, list[Flow]] = {"": []}
    for flow in flows:
        servers.setdefault(flow.runs[0].guild_id or "", []).append(flow)
    return [(guild_id, ran) for guild_id, ran in servers.items() if ran]


def group_text(heading: str, flows: Sequence[Flow]) -> str:
    """One group of a page of the day card: its title, then its flows under the ID of
    the server they ran in, a blank line between two servers."""
    servers = [
        "\n".join([*([f"`{guild_id}`"] if guild_id else []), *map(flow_line, ran)])
        for guild_id, ran in by_server(flows)
    ]
    return f"{heading}\n" + "\n\n".join(servers)


def flow_line(flow: Flow) -> str:
    """A flow as the day card lists it under its server: what ran, by whom, when it
    started and how many actions it took when more than one, the reason it stopped
    short muted under it, a denial saying it in its line."""
    run = told_as(flow)
    verb = DONE_VERBS.get(run.outcome) if run.feature else None
    what = f"{run.name} {verb}" if verb else run.name
    who = f" by <@{run.user_id}>" if run.user_id else ""
    if run.outcome == "stopped":
        who = f" denied to <@{run.user_id}>" if run.user_id else " denied"
    count = len(flow.runs) + flow.hidden
    actions = f", {plural(count, 'action')}" if count > 1 else ""
    muted = stop_line(run) if run.outcome != "stopped" else ""
    reason = f"\n{markdown.secondary(muted)}" if muted else ""
    return f"{what}{who} at {clock(run.started_at)}{actions}{reason}"


def stop_line(run: Run) -> str:
    """Why a run stopped short, where it stopped, or what failed; empty for a run that
    ended as asked."""
    if run.outcome == "failed":
        failed = f"Failed with {run.error_type}" if run.error_type else "Failed"
        where = step_place(run)
        return f"{failed} at {where}" if where else failed

    if run.outcome == "stopped" or run.reason == "no_permission":
        return "The member may not configure Keiko"

    if run.outcome != "given_up":
        return ""

    if run.reason == "closed_no_change":
        return "Closed the panel with no change"

    where = step_place(run)
    if run.reason == "went_back":
        return f"Went back at {where}" if where else "Went back"

    stopped = f"Stopped at {where}" if where else "Stopped"
    return f"{stopped}, when Keiko restarted" if run.reason == "restart" else stopped


def step_place(run: Run) -> str:
    """The step a run stopped at and its place in the form, `Review, step 3 of 3`."""
    if not run.step:
        return ""

    if run.step_index is not None and run.steps_total:
        return f"{run.step}, step {run.step_index + 1} of {run.steps_total}"
    return run.step


def flow_card(flow: Flow) -> CardMessage:
    """The card of one flow in its day's thread: how it ended, by whom in which server,
    and one timed line per action, or per step of the form it was."""
    run = told_as(flow)
    emoji, title, tone = RUN_TITLES.get(run.outcome, RUN_TITLES["ran"])
    card = component_frame(COMPONENT, tone)
    muted = "Turned on" if run.outcome == "saved" else stop_line(run)
    card_header(
        card.container,
        f"{emoji} {title.format(name=run.name)}",
        by_line(run.user_id, run.guild_id),
        note=muted,
        small=True,
    )
    card_row(card.container, "\n".join(flow_lines(flow)))
    return CardMessage(card, *inspect_row(run.guild_id))


def flow_lines(flow: Flow) -> list[str]:
    """The timed lines of a flow's card, the first and the latest ones when it has more
    than `RUN_CARD_LINES`, with how many are left out between them."""
    first, *later = flow.runs
    timed = [
        *(first.lines or ((first.started_at, first_line(first)),)),
        *((run.started_at, action_line(run, first.user_id)) for run in later),
    ]
    shown = [f"`{clock(moment)}` {text}" for moment, text in timed]
    hidden = flow.hidden + max(0, len(shown) - LogChannels.RUN_CARD_LINES)
    if not hidden:
        return shown

    half = LogChannels.RUN_CARD_LINES // 2
    return [*shown[:half], markdown.secondary(f"And {hidden} more"), *shown[-half:]]


def by_line(user_id: str | None, guild_id: str | None) -> str:
    """Who acted and in which server, the server by its ID in code style."""
    where = f" in `{guild_id}`" if guild_id else ""
    if user_id:
        return f"By <@{user_id}>{where}"
    return f"In `{guild_id}`" if guild_id else ""


def opened_line(source: str | None, path: str, setup: str, panel: bool) -> str:
    """The first line of a session's flow card: where it was opened from."""
    written = OPENED_FROM.get(
        source or "slash", f"Opened from the {(source or '').replace('_', ' ')}"
    )
    if not path and "{path}" in written:
        written = "Opened"
    line = written.format(path=path, setup=setup)
    if not panel:
        return line
    return line.replace("Opened", "Opened the panel", 1)


def error_card(seen: ErrorSeen) -> CardMessage:
    """The card of one error signature: what failed and how many times, when, for whom
    in which servers, the run that hit it last and the last frames of its traceback."""
    card = component_frame(COMPONENT, "danger")
    repeated = f" ×{seen.count}" if seen.count > 1 else ""
    card_header(
        card.container,
        f"❌ {seen.error}{repeated}",
        times_line(seen.first_at, seen.last_at, seen.count),
        small=True,
    )
    where = places_line(seen.user_id, seen.guild_ids)
    if seen.subject:
        card_row(
            card.container,
            item(seen.emoji, seen.subject, *([where] if where else [])),
        )
    elif where:
        card_row(card.container, markdown.secondary(where))

    details = error_details(seen)
    if details:
        card_row(card.container, details)

    rows: list[discord.ui.Item[Any]] = []
    several = len(seen.guild_ids) > 1
    if several:
        options = [(guild_id, "") for guild_id in seen.guild_ids]
        select = routed_select(INSPECT, "", "Inspect a server", options)
        rows.append(discord.ui.ActionRow(select))
    buttons: list[discord.ui.Item[Any]] = []
    if seen.grafana:
        buttons.append(link("Open in Grafana", seen.grafana))
    if seen.guild_ids and not several:
        buttons.append(inspect_button(seen.guild_ids[0]))
    if buttons:
        rows.append(discord.ui.ActionRow(*buttons))
    return CardMessage(card, *rows)


def times_line(first: datetime, last: datetime, count: int) -> str:
    """When an error was first and last seen, `November 26 at 12:00 and 12:01 UTC`."""
    opened = f"{day_name(first)} at {clock(first)}"
    if count < 2 or clock(first) == clock(last) and first.date() == last.date():
        return f"{opened} UTC"

    if first.date() == last.date():
        return f"{opened} and {clock(last)} UTC"
    return f"{opened} and {day_name(last)} at {clock(last)} UTC"


def places_line(user_id: str | None, guild_ids: Sequence[str]) -> str:
    """Who hit an error and where: one person in one server, or the servers by ID, as
    many as its select offers and how many more."""
    if user_id and len(guild_ids) < 2:
        return by_line(user_id, guild_ids[0] if guild_ids else None)

    if not guild_ids:
        return ""

    shown = guild_ids[: DiscordLimits.SELECT_OPTIONS]
    named = [f"`{guild_id}`" for guild_id in shown]
    hidden = len(guild_ids) - len(shown)
    return f"In {and_list([*named, f'{hidden:,} more'] if hidden else named)}"


def error_details(seen: ErrorSeen) -> str:
    """The HTTP status as a heading, Discord's code, the run's trace id and the last
    frames of the traceback, within what one text may hold."""
    lines = [markdown.block_heading(seen.status)] if seen.status else []
    if seen.code:
        lines.append(markdown.secondary(f"Discord error code {seen.code}"))
    if seen.trace_id:
        run = "Job run trace_id" if seen.job else "trace_id"
        lines.append(markdown.secondary(f"{run} `{seen.trace_id}`"))
    if seen.frames:
        room = DiscordLimits.LAYOUT_TEXT // 2
        frames = "\n".join(seen.frames)[-room:]
        lines.append(f"```py\n{frames}\n```")
    return "\n".join(lines)


def error_signature(
    exception_type: str, code: int | None, flow: str | None, message: str
) -> str:
    """What makes two errors the same: their type, Discord's code, the flow or effect
    that hit them and their message with every word holding a digit (a number, an
    id) read as `#`."""
    shape = NUMBER_LIKE.sub("#", message or "").strip()
    return "|".join((exception_type or "", str(code or ""), flow or "", shape))


def startup_card(started: Startup) -> CardMessage:
    """The card of one process's start, edited when the same process reconnects."""
    card = component_frame(COMPONENT)
    card_header(
        card.container,
        "🚀 Keiko started",
        f"Ready on {day_name(started.ready_at)} at {clock(started.ready_at)} UTC",
        design.picture("default"),
    )
    card_row(
        card.container,
        item("🤖", started.bot_name, f"Version {started.version} by {started.author}"),
    )
    card_row(
        card.container,
        item("🏠", plural(started.servers, "server"), plural(started.users, "user")),
    )
    synced = "Commands synced" if started.synced else "Commands not synced"
    card_row(
        card.container,
        item("🔄", synced, started.presence, f"Prefix {started.prefix}"),
    )
    if started.reconnected_at is not None:
        offline = duration(started.offline_seconds or 0)
        card_row(
            card.container,
            item(
                "🔌",
                f"Reconnected at {clock(started.reconnected_at)}",
                f"Offline for {offline}",
            ),
        )
    ready = plural(started.seconds_to_ready, "second")
    card_footer(card.container, f"• Ready {ready} after the process started")

    buttons: list[discord.ui.Item[Any]] = []
    if started.grafana:
        buttons.append(link("Open the logs in Grafana", started.grafana))
    buttons.append(action_button(OPEN_HUB, ""))
    return CardMessage(card, discord.ui.ActionRow(*buttons))


def daily_report_card(report: DailyReport) -> CardMessage:
    """The card of the day before: its sections, each item a bold title with its
    muted lines and its problems quoted, and the day in Grafana."""
    card = component_frame(COMPONENT, "warning" if report.warning else None)
    card_header(
        card.container,
        f"📋 Daily report for {day_name(report.day)}",
        report.version,
        design.picture("nerd"),
        note="Times in UTC",
    )
    for section in report.sections:
        if section.heading:
            card_row(card.container, markdown.subtitle(section.heading))
        for index, block in enumerate(section.blocks):
            accessory = link(*block.link) if block.link else None
            headed = index == 0 and bool(section.heading)
            card_row(card.container, block_text(block), accessory, separated=not headed)

    rows = []
    if report.grafana:
        rows.append(
            discord.ui.ActionRow(link("Open the day in Grafana", report.grafana))
        )
    return CardMessage(card, *rows)


def block_text(block: Block) -> str:
    """A report item: the bold title with its emoji, its muted lines, its problems."""
    title = (
        markdown.label(f"{block.emoji} {block.title}")
        if block.whole_bold
        else f"{block.emoji} {markdown.label(block.title)}"
    )
    muted = [markdown.secondary(line) for line in block.muted]
    shown = [problem(text) for text in block.problems[: LogChannels.REPORT_PROBLEMS]]
    hidden = len(block.problems) - LogChannels.REPORT_PROBLEMS
    if hidden > 0:
        shown.append(markdown.secondary(f"And {hidden} more"))
    return "\n".join([title, *muted, *shown])


def files_card(night: NightFiles) -> CardMessage:
    """The card of the files one night stored: a download link each, or each file
    carried inside the card when nothing outside Discord keeps them."""
    card = component_frame(COMPONENT)
    stored = night.bucket is not None
    card_header(
        card.container,
        f"🗄️ Files for {day_name(night.day)}",
        f"Stored in R2 `{night.bucket}`" if stored else "R2 not configured",
        design.picture("nerd"),
        note="Download links last 7 days" if stored else "The files are attached below",
    )
    for stored_file in night.files:
        block = Block(
            stored_file.emoji,
            stored_file.title,
            stored_file.muted,
            stored_file.problems,
            whole_bold=not stored,
        )
        accessory = link(*stored_file.link) if stored_file.link else None
        card_row(card.container, block_text(block), accessory)
        if stored_file.attachment:
            card.container.add_item(
                discord.ui.File(f"attachment://{stored_file.attachment}")
            )
    if not stored:
        card_footer(
            card.container, "• Without R2, backups stay here 30 days and logs 90"
        )
    return CardMessage(card)


def joined_card(change: ServerChange) -> CardMessage:
    """The card of a server that added Keiko: who added it, its size, the greeting
    and how many servers Keiko is in now."""
    card = component_frame(COMPONENT, "success")
    card_header(
        card.container,
        "➡️ Keiko joined a server",
        server_line(change),
        note=when(change.happened_at),
    )
    told = (
        item("👋", "Greeting sent", plural(change.offered, "feature") + " offered")
        if change.greeted
        else "\n".join(
            [item("👋", "No greeting sent"), problem("No channel Keiko could write in")]
        )
    )
    lines = [told] if change.greeted is not None else []
    lines.append(item("🏘️", f"Keiko is in {plural(change.servers, 'server')} now"))
    card_row(card.container, "\n".join(lines))
    return CardMessage(card, *inspect_row(change.guild_id))


def left_card(change: ServerChange) -> CardMessage:
    """The card of a server that removed Keiko: its owner, its size, how long Keiko
    stayed, what was on and how many servers Keiko is in now."""
    card = component_frame(COMPONENT, "muted")
    stayed = f", after {plural(change.days, 'day')}" if change.days is not None else ""
    card_header(
        card.container,
        "🚪 Keiko left a server",
        server_line(change),
        note=f"{when(change.happened_at)}{stayed}",
    )
    features = (
        f"{plural(change.features_on, 'feature')} "
        f"{'was' if change.features_on == 1 else 'were'} on"
        if change.features_on
        else "No feature was on"
    )
    days = f" in {plural(change.days, 'day')}" if change.days is not None else ""
    lines = [
        item(
            "🧩", features, plural(change.deliveries, "delivery", "deliveries") + days
        ),
        item("🏘️", f"Keiko is in {plural(change.servers, 'server')} now"),
    ]
    card_row(card.container, "\n".join(lines))
    return CardMessage(card, *inspect_row(change.guild_id))


def server_line(change: ServerChange) -> str:
    """Who added Keiko, or the owner when nobody is known, the server and its
    members."""
    who = (
        f"Added by <@{change.inviter_id}>"
        if change.inviter_id
        else f"Owner <@{change.owner_id}>"
        if change.owner_id
        else "Owner unknown"
    )
    members = f". {change.members:,} members" if change.members is not None else ""
    return f"{who} in `{change.guild_id}`{members}"


def server_day(name: str, day: date, runs: Sequence[Run]) -> NamedCard:
    """A server's commands of one day, named, one timed line per run, oldest first."""
    card = component_frame(COMPONENT)
    card_header(
        card.container,
        f"🏠 {name}",
        f"Commands on {day_name(day)}",
        design.picture("nerd"),
        note="Times in UTC",
    )
    ordered = sorted(runs, key=lambda run: run.started_at)
    lines = [f"`{clock(run.started_at)}` {today_line(run)}" for run in ordered]
    card_row(card.container, "\n".join(lines) or markdown.secondary("No command ran"))
    return card


def today_line(run: Run) -> str:
    """A run as a server's day tells it: its emoji, what ran and how it ended."""
    emoji, _title, _tone = RUN_TITLES.get(run.outcome, RUN_TITLES["ran"])
    who = f" by <@{run.user_id}>" if run.user_id else ""
    if run.outcome == "stopped":
        denied = f" denied to <@{run.user_id}>" if run.user_id else " denied"
        return f"{emoji} {run.name}{denied}"

    if run.outcome == "given_up":
        return f"{emoji} {run.name} {today_stop(run)}"

    if run.outcome == "failed":
        failed = f" with {run.error_type}" if run.error_type else ""
        return f"{emoji} {run.name} failed{failed}"

    if run.outcome == "ran":
        return f"{emoji} {run.name}{who}"

    verb = DONE_VERBS.get(run.outcome) or run.outcome.replace("_", " ")
    return f"{emoji} {run.name} {verb}{who}"


def today_stop(run: Run) -> str:
    """How a server's day says a run given up stopped short."""
    if run.reason == "no_permission":
        return "refused, the member may not configure Keiko"

    if run.reason == "restart":
        return "stopped when Keiko restarted"

    if run.reason == "closed_no_change":
        return "closed with no change"

    where = step_place(run)
    went = "went back" if run.reason == "went_back" else "given up"
    return f"{went} at {where}" if where else went


def server_since_start(timeline: Timeline) -> NamedCard:
    """One page of a server's story since Keiko joined, named, a bold line per day."""
    card = component_frame(COMPONENT)
    joined = (
        f"Since Keiko joined on {day_name(timeline.joined_on)}"
        if timeline.joined_on
        else "Since Keiko joined"
    )
    card_header(
        card.container,
        f"🏠 {timeline.name}",
        joined,
        design.picture("nerd"),
        note="Oldest first. Times in UTC",
    )
    lines: list[str] = []
    current: date | None = None
    for moment, text in timeline.lines:
        if moment.date() != current:
            current = moment.date()
            lines.append(markdown.label(day_name(moment)))
        lines.append(f"`{clock(moment)}` {text}")
    card_row(
        card.container, "\n".join(lines) or markdown.secondary("Nothing recorded yet")
    )
    kept = (
        f"• Changes and commands are kept for {commands_constants.RETENTION_DAYS} days."
    )
    card_footer(card.container, kept)
    return card


def servers_on_card(components: Sequence[Any]) -> tuple[str, ...]:
    """The servers a posted log card is about, read from its components: its Inspect
    button's ID, else the IDs its routed select lists, else none."""
    found: list[str] = []
    for custom_id, values in routed_ids(components):
        if custom_id.startswith(f"ka:{INSPECT}:"):
            return (custom_id.removeprefix(f"ka:{INSPECT}:"),)

        if custom_id.startswith(("ks:", "ka:")):
            found.extend(values)
    return tuple(dict.fromkeys(found))


def page_on_card(components: Sequence[Any]) -> int:
    """The page a posted day card is on, the first for a card of one page."""
    before = f"ka:{PAGE_BEFORE}:"
    for custom_id, _values in routed_ids(components):
        if custom_id.startswith(before):
            return int(custom_id.rpartition(":")[2]) + 1
    return 1


def select_placeholder(components: Sequence[Any]) -> str:
    """The placeholder of the routed select a posted card carries, empty without one."""
    for child in walked(components):
        custom_id = str(field_of(child, "custom_id") or "")
        if custom_id.startswith("ks:"):
            return str(field_of(child, "placeholder") or "")
    return ""


def routed_ids(components: Sequence[Any]) -> list[tuple[str, list[str]]]:
    """Each component of a posted card that carries a custom id, with the values of
    its options."""
    routed = []
    for child in walked(components):
        custom_id = str(field_of(child, "custom_id") or "")
        options = field_of(child, "options") or []
        values = [str(field_of(option, "value")) for option in options]
        if custom_id:
            routed.append((custom_id, values))
    return routed


def walked(components: Sequence[Any]) -> list[Any]:
    """Every component of a posted card, its rows', sections' and accessories'
    included, as discord.py or a payload holds them."""
    found: list[Any] = []
    for child in components:
        found.append(child)
        inner = field_of(child, "children") or field_of(child, "components") or []
        found.extend(walked(inner))
        accessory = field_of(child, "accessory")
        if accessory is not None:
            found.append(accessory)
    return found


def field_of(component: Any, name: str) -> Any:
    """A field of a component, whether discord.py or a payload holds it."""
    if isinstance(component, dict):
        return component.get(name)
    return getattr(component, name, None)


def inspect_button(guild_id: str) -> discord.ui.Item[Any]:
    """The Inspect button of a card about one server, answered by the command that
    owns the action, after a restart too."""
    return action_button(INSPECT, guild_id)


def inspect_row(guild_id: str | None) -> tuple[discord.ui.ActionRow[Any], ...]:
    """The row under a card about one server: its Inspect button, none without one."""
    return (discord.ui.ActionRow(inspect_button(guild_id)),) if guild_id else ()


def action_button(name: str, about: str) -> MessageActionButton:
    """The routed button of a log card's action `name`, labelled and looking as the
    command that owns it declares."""
    handler = message_action(name)
    shown = handler.look() if handler.look else design.ButtonLook()
    return routed_button(name, about, handler.label, shown)


def link(label: str, url: str) -> discord.ui.Button[Any]:
    """A button that opens `url`."""
    return discord.ui.Button(label=label, url=url)


def item(emoji: str, title: str, *muted: str) -> str:
    """A bold title with its emoji and its muted lines under it."""
    return "\n".join(
        [
            f"{emoji} {markdown.label(title)}",
            *(markdown.secondary(line) for line in muted),
        ]
    )


def problem(text: str) -> str:
    """A problem, quoted with its warning sign."""
    return markdown.value_line(f"⚠️ {text}")


def plural(count: int | None, one: str, many: str = "") -> str:
    """`count` and the noun, `1 server` or `2 servers`."""
    number = count or 0
    noun = one if number == 1 else (many or f"{one}s")
    return f"{number:,} {noun}"


def and_list(names: Sequence[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def day_name(moment: date) -> str:
    """A day as the cards write it, `December 2`."""
    return f"{moment:%B} {moment.day}"


def when(moment: datetime) -> str:
    """A moment as the join and leave cards write it, `December 1 at 18:40 UTC`."""
    return f"{day_name(moment)} at {clock(moment)} UTC"


def clock(moment: datetime) -> str:
    """The UTC time of a moment, `HH:MM`."""
    shown = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return shown.astimezone(timezone.utc).strftime("%H:%M")


def duration(seconds: int) -> str:
    """A span in the largest unit that reads whole, `2 minutes`, `3 hours`."""
    if seconds < 60:
        return plural(seconds, "second")

    if seconds < 3600:
        return plural(seconds // 60, "minute")

    if seconds < 86400:
        return plural(seconds // 3600, "hour")
    return plural(seconds // 86400, "day")


def span(seconds: float) -> str:
    """A span in its largest unit and the next one, `3 days and 4 hours`, the next
    left out when it is none, `2 hours`."""
    units = (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1))
    left = max(int(seconds), 0)
    for place, (name, size) in enumerate(units):
        if left < size and size > 1:
            continue

        larger = plural(left // size, name)
        if place + 1 == len(units):
            return larger

        smaller_name, smaller_size = units[place + 1]
        smaller = (left % size) // smaller_size
        return f"{larger} and {plural(smaller, smaller_name)}" if smaller else larger
    return plural(0, "second")


def grafana_explore(
    query: str, start: datetime, end: datetime, environment: str
) -> str:
    """The Grafana Explore link of the logs `query` reads between `start` and `end`,
    empty while Grafana is not configured."""
    if not Observability.GRAFANA_URL or not Observability.GRAFANA_LOGS_DATASOURCE:
        return ""

    selector = f'{{app="{Observability.LOKI_APP_LABEL}", env="{environment}"}}'
    pane = {
        "datasource": Observability.GRAFANA_LOGS_DATASOURCE,
        "queries": [
            {
                "refId": "A",
                "expr": f"{selector}{query}",
                "datasource": {
                    "type": "loki",
                    "uid": Observability.GRAFANA_LOGS_DATASOURCE,
                },
            }
        ],
        "range": {
            "from": str(int(start.timestamp() * 1000)),
            "to": str(int(end.timestamp() * 1000)),
        },
    }
    panes = quote(json.dumps({"logs": pane}, separators=(",", ":")))
    return (
        f"{Observability.GRAFANA_URL.rstrip('/')}/explore?schemaVersion=1&panes={panes}"
    )


def day_window(day: date) -> tuple[datetime, datetime]:
    """The UTC start and end of `day`."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


CHANGE_LINES = {
    "guild.joined": "➡️ Keiko joined",
    "guild.removed": "🚪 Keiko left",
    "feature.enabled": "✅ {feature} turned on",
    "feature.disabled": "🛑 {feature} turned off",
    "feature.paused": "⏸️ {feature} paused",
    "feature.unpaused": "▶️ {feature} resumed",
    "config.changed": "🔧 {feature} changed",
    "feature.item_added": "➕ {item} added to {feature}",
    "feature.item_removed": "➖ {item} removed from {feature}",
}
"""How a server's story tells each change, the rest read as a change of its
feature."""


def change_line(
    change: Mapping[str, Any], times: int = 1, *, with_actor: bool = True
) -> str:
    """A change of `events.changes` as a server's story tells it, `times` in a row,
    by whom when `with_actor`."""
    feature = feature_name(change.get("cog")) or "Keiko"
    written = CHANGE_LINES.get(change.get("type") or "", "🔧 {feature} changed")
    count = int((change.get("props") or {}).get("item_count") or 1)
    noun = list_item_name(change.get("cog"))
    item = noun if count == 1 else plural(count, noun)
    line = written.format(feature=feature, item=item)
    if times > 1:
        line += f" {times} times"
    actor = change.get("actor") or {}
    by_someone = actor.get("kind") == "user" and actor.get("id")
    if with_actor and by_someone and not str(change.get("type")).startswith("guild."):
        line += f" by <@{actor['id']}>"
    return line


def story_of(
    changes: Sequence[dict[str, Any]], runs: Sequence[Run]
) -> list[tuple[datetime, str]]:
    """A server's story oldest first: its changes, the same change in the same minute
    told once with how many times, and the runs that changed nothing."""
    told: list[tuple[datetime, str, tuple[Any, ...]]] = []
    for change in sorted(changes, key=lambda found: as_aware(found["ts"])):
        moment = as_aware(change["ts"])
        actor = (change.get("actor") or {}).get("id")
        key = (
            change.get("type"),
            change.get("cog"),
            actor,
            clock(moment),
            moment.date(),
        )
        if told and told[-1][2][:5] == key:
            times = told[-1][2][5] + 1
            told[-1] = (told[-1][0], change_line(change, times), (*key, times))
            continue
        told.append((moment, change_line(change), (*key, 1)))
    lines = [(moment, text) for moment, text, _key in told]
    lines += [
        (run.started_at, today_line(run)) for run in runs if run.outcome not in CHANGED
    ]
    return sorted(lines, key=lambda line: line[0])


CHANGED = ("saved", "turned_on", "turned_off", "changed", "paused", "resumed")
"""The outcomes of a run whose change a server's story already tells."""


def as_aware(moment: datetime) -> datetime:
    """A stored moment in UTC: Mongo hands it back without a timezone."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
