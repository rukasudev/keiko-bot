"""One configuration session, one log message, edited until it ends.

A trace covers a single interaction. A journey covers everything the person did
in one attempt at configuring a feature — which spans many interactions — so it
is the same `Trace` structure kept open and re-rendered instead of closed.

Lines come from the product events that are already emitted, through
`analytics.register_observer`. Nothing here is instrumented separately, so a
line in the log can never disagree with a number in a dashboard.
Reference: docs/releasing.md, "The journey"
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import discord

from app.constants import Commands as constants
from app.core.trace import Trace, keep_run

_JOURNEYS: dict[str, Trace] = {}
_PUBLISHER: Callable[[Trace], None] | None = None
_RECOVERY_LISTENER: Callable[[str], None] | None = None
_READS: set["asyncio.Task[str | None]"] = set()

OUTCOME_ICONS = {
    # The one vocabulary for "what happened". The log embed titles read from
    # here rather than keeping their own copy, which is how `edited` once ended
    # up as 📝 in one place and 🔧 in another.
    "added": "➕",
    "removed": "➖",
    "enabled": "🎉",
    "saved": "✅",
    "recovered": "✅",
    "edited": "🔧",
    "discarded": "🚫",
    "abandoned": "⌛",
    "disabled": "🛑",
    "paused": "⏸️",
    "resumed": "▶️",
    "failure": "❌",
    "in progress": "⏳",
}

HISTORY_ICONS = {
    "completed": "✅",
    "discarded": "🚫",
    "expired": "⌛",
    "open": "⏳",
}


TERMINAL_OUTCOMES = {
    "feature.commit_failed": "failure",
    "setup.completed": "saved",
    "setup.discarded": "discarded",
    "setup.abandoned": "abandoned",
    "feature.disabled": "disabled",
}

# Steps, not endings: a panel stays open after each of them. They name the last
# action so the log embed can be titled by it, without closing the session.
ACTIONS = {
    "feature.item_added": "added",
    "feature.item_removed": "removed",
    "feature.enabled": "enabled",
    "config.changed": "edited",
    "feature.paused": "paused",
    "feature.unpaused": "resumed",
}


def set_publisher(publisher: Callable[[Trace], None] | None) -> None:
    """The logger registers how a journey reaches Discord."""
    global _PUBLISHER
    _PUBLISHER = publisher


def set_recovery_listener(listener: Callable[[str], None] | None) -> None:
    """The logger registers how the errors of someone who carried on are marked."""
    global _RECOVERY_LISTENER
    _RECOVERY_LISTENER = listener


def recovery_key(guild_id: str | None, user_id: str | None, flow: str | None) -> str:
    """The same person using the same feature in the same server."""
    return f"{guild_id}:{user_id}:{flow}"


def recovered(key: str) -> None:
    """Someone used a feature cleanly, so what failed for them before did not stop them."""
    if _RECOVERY_LISTENER is not None:
        _RECOVERY_LISTENER(key)


LINE_KINDS = {"setup.step_viewed": "step", "setup.step_back": "step"}
CONDENSED_OUTCOMES = frozenset({"saved", "edited"})
FAILURE_EVENTS = frozenset({"command.failed", "feature.commit_failed"})


def get(session_id: str) -> Trace | None:
    return _JOURNEYS.get(session_id)


def clear() -> None:
    _JOURNEYS.clear()


def open_count() -> int:
    """How many journeys are still open."""
    return len(_JOURNEYS)


def open_journey(
    session_id: str,
    name: str,
    *,
    guild_id: Any = None,
    user_id: Any = None,
    feature: str = None,
    source: str = None,
    inherit: Trace | None = None,
    is_admin: bool | None = None,
) -> Trace:
    """Start (or reuse) the message that will follow this session to its end.

    A sub-form shares the session id, so opening again returns the journey that
    is already running rather than starting a second message.
    """
    existing = _JOURNEYS.get(session_id)
    if existing:
        return existing

    journey = Trace(
        name,
        source=source,
        guild_id=guild_id,
        user_id=user_id,
        feature=feature,
        session_id=session_id,
        is_admin=is_admin,
    )
    journey.result = "in progress"
    journey.is_journey = True

    if inherit:
        inherit.supersede(journey)

    _JOURNEYS[session_id] = journey
    _read_recent_attempts(journey)
    _publish(journey)
    return journey


def _read_recent_attempts(journey: Trace) -> None:
    """Read the footnote as a task whenever a loop runs, so opening never waits."""
    from app.data import wait

    arguments = (journey.guild_id, journey.feature, journey.session_id)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        journey.footnote = wait(recent_attempts(*arguments))
        return

    def noted(reading: "asyncio.Task[str | None]") -> None:
        _READS.discard(reading)
        if not reading.cancelled() and reading.exception() is None:
            journey.footnote = reading.result()

    reading = loop.create_task(recent_attempts(*arguments))
    _READS.add(reading)
    reading.add_done_callback(noted)


def record(envelope: dict[str, Any]) -> None:
    """Observer entry point: turn a recorded event into a line, if it has one."""
    journey = _JOURNEYS.get(envelope.get("session_id"))
    if not journey or journey.finished_at:
        return

    line = _line_for(envelope["type"], envelope.get("props") or {}, envelope.get("cog"))
    if not line:
        return

    # The sentences carry their own icon, and a rejected value is ordinary
    # friction — only a real failure should colour the whole message red.
    failed = envelope["type"] in FAILURE_EVENTS
    level = logging.ERROR if failed else logging.INFO
    outcome = TERMINAL_OUTCOMES.get(envelope["type"])
    action = ACTIONS.get(envelope["type"])
    if outcome in CONDENSED_OUTCOMES or action in CONDENSED_OUTCOMES:
        _condense(journey)
    journey.add(
        line, level, timestamp=envelope.get("ts"), kind=LINE_KINDS.get(envelope["type"])
    )

    if action:
        journey.last_action = action

    if outcome:
        finalize(envelope["session_id"], outcome)
        return

    # The message is not rewritten on every step: the edit bucket is per
    # channel, and every session shares one. It is published when the session
    # opens, when it ends, and immediately on a failure — the refresh button
    # covers anyone who wants the middle of the story before it is over.
    if failed:
        _publish(journey)


def _condense(story: Trace) -> None:
    """A saved session is read for what it configured, not step by step."""
    story.lines = [line for line in story.lines if line.get("kind") != "step"]
    story.truncated = 0


def _line_for(event: str, props: dict[str, Any], feature: str = None) -> str | None:
    """Event name and properties to the sentence a human reads.

    Step keys are YAML identifiers — `custom_links` means nothing to a reader —
    so they are resolved to the title the user actually saw on screen.
    """
    from app.core.utils import describe_step

    step = (
        describe_step(feature, props.get("step_key"))
        if feature
        else props.get("step_key")
    )

    lines = {
        "feature.setup_opened": "setup opened",
        "feature.manager_opened": "manager opened",
        "setup.step_viewed": f"step: {step} ({props.get('step_action')})",
        "setup.step_back": f"↩️ went back from `{step}`",
        "setup.validation_failed": (
            f"⚠️ `{step}` rejected — {props.get('error_key')}"
            f" (try {props.get('attempt_n', 1)})"
        ),
        "setup.required_missing": (
            f"⚠️ confirmed with {props.get('missing_count')} required field(s) empty"
        ),
        "setup.discard_recovered": "↩️ chose to keep the setup",
        "setup.completed": _saved(props, feature),
        "setup.discarded": f"🚫 discarded at `{step}`",
        "setup.abandoned": f"⌛ expired at `{step}`",
        "config.changed": f"🔧 edited — {_changed(props)}",
        "feature.enabled": "🟢 feature enabled",
        "feature.paused": "⏸️ feature paused",
        "feature.unpaused": "▶️ feature resumed",
        "feature.disabled": "🛑 feature disabled",
        "feature.item_added": "➕ item added",
        "feature.item_removed": "➖ item removed",
        "feature.tested": f"👁️ tested via {props.get('surface')}",
        "value.blocked_by_permission": "🚷 Discord refused the action",
        "command.failed": f"❌ {props.get('error_type')}",
        "feature.commit_failed": (
            f"❌ {props.get('commit_kind')} failed at `{step}`:"
            f" {props.get('error_type')}"
        ),
    }
    return lines.get(event)


def _changed(props: dict[str, Any]) -> str:
    """Which settings changed — the names only, never the values."""
    keys = props.get("changed_keys")
    if isinstance(keys, (list, tuple)) and keys:
        return ", ".join(f"`{key}`" for key in keys)

    count = props.get("changed_count")
    return f"{count} field(s)" if count else "no field"


def _saved(props: dict[str, Any], feature: str = None) -> str:
    """What a save configured: step titles and counts, never the values."""
    from app.core.utils import describe_step

    parts = []
    steps = props.get("configured_steps")
    if isinstance(steps, (list, tuple)) and steps:
        parts.append(
            ", ".join(
                describe_step(feature, key) if feature else str(key) for key in steps
            )
        )
    items = props.get("item_count")
    if isinstance(items, int) and not isinstance(items, bool) and items:
        parts.append(f"{items} item" if items == 1 else f"{items} items")
    timing = f"{props.get('steps_viewed')} steps, {props.get('duration_bucket')}"
    if not parts:
        return f"✅ saved ({timing})"
    return "✅ saved: " + " · ".join(parts + [timing])


def acted(session_id: str, event_type: str) -> None:
    """The story names the change its session saved as its last action, events on or off."""
    story = _JOURNEYS.get(session_id)
    action = ACTIONS.get(event_type)
    if story is not None and action:
        story.last_action = action


def finalize(session_id: str, outcome: str) -> Trace | None:
    """Close the message. Safe to call twice — a timeout fires even after a save."""
    journey = _JOURNEYS.get(session_id)
    if not journey or journey.finished_at:
        return journey

    journey.finish(outcome)
    _publish(journey)
    keep_run(journey, slow_ms=constants.TRACE_RUNS_SLOW_SESSION_MS)
    _JOURNEYS.pop(session_id, None)
    return journey


async def rebuild(session_id: str) -> Trace | None:
    """Rebuild a session's story from the events, for the refresh button.

    The steps were never only in memory — every line came from an event that is
    already stored. So refreshing costs one read and works on any message,
    including one left stale by a restart.
    """
    from app.core import analytics_reports

    events = await analytics_reports.session_events(session_id)
    if not events:
        return _JOURNEYS.get(session_id)

    first = events[0]
    story = Trace(
        first.get("props", {}).get("command") or first.get("cog") or "session",
        source=first.get("props", {}).get("source"),
        guild_id=first.get("guild_id"),
        user_id=(first.get("actor") or {}).get("id"),
        feature=first.get("cog"),
        session_id=session_id,
    )
    story.is_journey = True
    story.started_at = first.get("ts") or story.started_at
    story.is_admin = next(
        (
            envelope["props"]["is_admin"]
            for envelope in events
            if "is_admin" in (envelope.get("props") or {})
        ),
        None,
    )

    outcome = None
    entries = []
    for envelope in events:
        line = _line_for(
            envelope["type"], envelope.get("props") or {}, envelope.get("cog")
        )
        if line:
            level = (
                logging.ERROR if envelope["type"] in FAILURE_EVENTS else logging.INFO
            )
            entries.append(
                (line, level, envelope.get("ts"), LINE_KINDS.get(envelope["type"]))
            )
        outcome = TERMINAL_OUTCOMES.get(envelope["type"], outcome)
        story.last_action = ACTIONS.get(envelope["type"], story.last_action)

    for line, level, timestamp, kind in entries:
        story.add(line, level, timestamp=timestamp, kind=kind)

    if outcome in CONDENSED_OUTCOMES or story.last_action in CONDENSED_OUTCOMES:
        _condense(story)

    live = _JOURNEYS.get(session_id)
    story.name = live.name if live else story.name
    story.footnote = (
        live.footnote
        if live
        else await recent_attempts(story.guild_id, story.feature, session_id)
    )

    if outcome:
        story.finished_at = events[-1].get("ts") or story.started_at
        story.result = outcome
    else:
        story.result = _open_or_expired(events[-1].get("ts"))
        if story.result == "abandoned" and story.last_action:
            story.result = story.last_action

    return story


def _open_or_expired(last_seen: Any) -> str:
    """A session whose view has expired can never finish, whatever the message
    still says — a restart in the middle is the usual reason it says the wrong
    thing."""
    from app.constants import ViewConstants as view_constants

    if not isinstance(last_seen, datetime):
        return "in progress"

    reference = (
        last_seen if last_seen.tzinfo else last_seen.replace(tzinfo=timezone.utc)
    )
    quiet = (datetime.now(timezone.utc) - reference).total_seconds()
    return "abandoned" if quiet > view_constants.LONG_TIMEOUT_SECONDS else "in progress"


async def recent_attempts(guild_id: Any, feature: str, session_id: str) -> str | None:
    """What this guild already tried on this feature, from its own events of the window."""
    if not guild_id or not feature:
        return None

    try:
        from app.core import analytics_reports

        since = datetime.now(timezone.utc) - timedelta(
            seconds=constants.ANALYTICS_ATTEMPTS_WINDOW_SECONDS
        )
        previous = [
            session
            for session in await analytics_reports.setup_sessions(
                feature, guild_id=str(guild_id), since=since
            )
            if session["session_id"] != session_id
        ]
    except Exception:
        return None

    if not previous:
        return None

    from app.core.utils import describe_step

    lines = [f"**Last 24h · {feature} · this guild**"]
    for session in previous[: constants.ANALYTICS_JOURNEY_HISTORY_LIMIT]:
        icon = HISTORY_ICONS.get(session["outcome"], "•")
        stamp = (
            session["last_seen"].strftime("%H:%M")
            if session.get("last_seen")
            else "--:--"
        )
        detail = (
            f"at `{describe_step(feature, session['last_step'])}`"
            if session.get("last_step")
            else ""
        )
        lines.append(f"`{stamp}` {icon} {session['outcome']} {detail}".rstrip())

    return "\n".join(lines)


def _publish(journey: Trace) -> None:
    if not _PUBLISHER:
        return

    try:
        _PUBLISHER(journey)
    except Exception:
        pass


def install() -> None:
    """Wire the journey to the event stream. Called once at startup."""
    from app.core import analytics

    analytics.register_observer(record)


def outcome_icon(outcome: str | None) -> str:
    return OUTCOME_ICONS.get(outcome, "•")


class JourneyRefreshButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"journey:refresh:(?P<session_id>[A-Za-z0-9_-]+)",
):
    """Redraws a session's log message from its stored events, on demand."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(
            discord.ui.Button(
                label="Refresh",
                emoji="🔄",
                style=discord.ButtonStyle.grey,
                custom_id=f"journey:refresh:{session_id}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["session_id"])

    async def callback(self, interaction: discord.Interaction) -> None:
        from app.logger import build_trace_embed

        story = await rebuild(self.session_id)
        if not story:
            return await interaction.response.defer()

        await interaction.response.edit_message(
            embed=build_trace_embed(story), view=self.view
        )


def journey_message_view(session_id: str) -> discord.ui.View:
    """The refresh control that rides along with a session's log message."""
    view = discord.ui.View(timeout=None)
    view.add_item(JourneyRefreshButton(session_id))
    return view
