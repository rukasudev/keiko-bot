"""One configuration session, one story, told once on the flow card it ends with.

A trace covers a single interaction. A journey covers everything the person did
in one attempt at configuring a feature, which spans many interactions, so it is
the same `Trace` structure kept open until the session ends.

Lines come from the product events that are already emitted, through
`analytics.register_observer`, so a line in the log can never disagree with a
number in a dashboard. Reference: docs/releasing.md, "The journey"
"""

import logging
from collections.abc import Callable
from typing import Any

from app.constants import Commands as constants
from app.core.trace import Trace, keep_run

_JOURNEYS: dict[str, Trace] = {}
_PUBLISHER: Callable[[Trace], None] | None = None
_RECOVERY_LISTENER: Callable[[str], None] | None = None

TERMINAL_OUTCOMES = {
    "feature.commit_failed": "failure",
    "setup.completed": "saved",
    "setup.discarded": "discarded",
    "setup.abandoned": "abandoned",
    "feature.disabled": "disabled",
}

ACTIONS = {
    "feature.item_added": "added",
    "feature.item_removed": "removed",
    "feature.enabled": "enabled",
    "config.changed": "edited",
    "feature.paused": "paused",
    "feature.unpaused": "resumed",
}
"""Steps, not endings: a panel stays open after each of them."""

OPENINGS = frozenset({"feature.setup_opened", "feature.manager_opened"})
FAILURE_EVENTS = frozenset({"command.failed", "feature.commit_failed"})
RECOVERED = "✅"


def set_publisher(publisher: Callable[[Trace], None] | None) -> None:
    """Who hears of a story once it ends."""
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


def get(session_id: str) -> Trace | None:
    """The story of a session still open."""
    return _JOURNEYS.get(session_id)


def clear() -> None:
    """Forget every open story."""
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
    feature: str | None = None,
    source: str | None = None,
    inherit: Trace | None = None,
    is_admin: bool | None = None,
) -> Trace:
    """Start (or reuse) the story that follows this session to its end, read and
    posted nowhere until it ends.

    A sub-form shares the session id, so opening again returns the story that is
    already running.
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
    return journey


def record(envelope: dict[str, Any]) -> None:
    """Observer entry point: turn a recorded event into a timed line of its story."""
    from app.core.log_cards import story_line

    journey = _JOURNEYS.get(envelope.get("session_id"))
    if not journey or journey.finished_at:
        return

    event = envelope["type"]
    props = envelope.get("props") or {}
    if event in OPENINGS and journey.name.startswith("/"):
        props = {**props, "command": journey.name}
    line = story_line(event, props, envelope.get("cog"))
    if not line:
        return

    if not _already_told(journey, event, line):
        level = logging.ERROR if event in FAILURE_EVENTS else logging.INFO
        journey.add(line, level, envelope.get("ts"), log_type=event, kind="story")

    action = ACTIONS.get(event)
    if action:
        journey.last_action = action
    outcome = TERMINAL_OUTCOMES.get(event)
    if outcome:
        journey.result = outcome


def _already_told(journey: Trace, event: str, line: str) -> bool:
    told = [said for said in journey.lines if said.get("kind") == "story"]
    if not told:
        return False

    if event == "setup.step_viewed":
        return bool(told[-1]["message"] == line)
    return event == "feature.enabled" and told[0]["log_type"] == "feature.setup_opened"


def acted(session_id: str, event_type: str) -> None:
    """The story names the change its session saved as its last action, events on or off."""
    story = _JOURNEYS.get(session_id)
    action = ACTIONS.get(event_type)
    if story is not None and action:
        story.last_action = action


def finalize(session_id: str, outcome: str) -> Trace | None:
    """Close the story and tell whoever listens, once. Safe to call twice — a timeout
    fires even after a save."""
    journey = _JOURNEYS.get(session_id)
    if not journey or journey.finished_at:
        return journey

    journey.finish(outcome)
    _publish(journey)
    keep_run(journey, slow_ms=constants.TRACE_RUNS_SLOW_SESSION_MS)
    _JOURNEYS.pop(session_id, None)
    return journey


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
    """The reaction an error card gets once its person carried on."""
    return RECOVERED if outcome == "recovered" else "•"
