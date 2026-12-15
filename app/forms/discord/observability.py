"""Every decision becomes analytics, journey lines, logs and metrics, from one seam."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from prometheus_client import Counter

from app import logger
from app.constants import LogTypes as logconstants
from app.core import analytics, journey
from app.core.analytics import bucket_duration
from app.core.cogs import LIFECYCLE_ANALYTICS_EVENTS
from app.core.trace import current_trace
from app.exceptions import ErrorContext
from app.forms.features.feature import EVENT_KEY
from app.forms.form import events
from app.forms.form.effects import Finalize
from app.forms.form.form import Decision, steps_for
from app.forms.form.form_state import FormSession
from app.forms.form.manager import Lifecycle, LifecycleConfirmed, OptionToggled

REJECTED = Counter(
    "keiko_form_events_rejected_total", "Events decide refused", ["reason"]
)
EFFECT_FAILURES = Counter(
    "keiko_form_effect_failures_total", "Effects that raised", ["effect"]
)
SESSIONS = Counter(
    "keiko_form_sessions_total",
    "Sessions by feature and final status",
    ["feature", "status"],
)

OPENED = ("feature.setup_opened", "feature.manager_opened")

TERMINAL = (
    "setup.completed",
    "setup.discarded",
    "setup.abandoned",
)
UNFINISHED = ("setup.discarded", "setup.abandoned")
REFUSALS = ("setup.validation_failed", "setup.required_missing")
STOPPED_AT = (
    "step_key",
    "step_index",
    "steps_total",
    "ms_on_step",
    "reason",
    "refusals",
    "last_refusal",
)
STOPS = ("given_up", "failed")
RUN_OUTCOMES = {
    "saved": "saved",
    "enabled": "turned_on",
    "edited": "changed",
    "added": "changed",
    "removed": "changed",
    "disabled": "turned_off",
    "paused": "paused",
    "resumed": "resumed",
    "discarded": "given_up",
    "abandoned": "given_up",
    "failure": "failed",
}


@dataclass
class Friction:
    """What one session went through, counted from its decisions."""

    started_at: float = field(default_factory=time.monotonic)
    steps_viewed: int = 0
    back_count: int = 0
    validation_failures: int = 0
    refused_here: int = 0
    last_refusal: str | None = None
    last_refusal_field: str | None = None
    viewed_at: dict[str, float] = field(default_factory=dict)
    shown_at: float | None = None
    kind: str = "setup"
    ended: dict[str, Any] = field(default_factory=dict)
    recorded: bool = False

    def observe(self, name: str, props: Mapping[str, Any] | None = None) -> None:
        """Count one product event."""
        step_key = str((props or {}).get("step_key") or "")
        if name == "setup.step_viewed":
            self.steps_viewed += 1
            self.viewed_at[step_key] = self.shown_at = time.monotonic()
            self.refused_here = 0
        elif name == "setup.step_back":
            self.back_count += 1
        elif name in REFUSALS:
            self.validation_failures += 1
            self.refused_here += 1
            self.last_refusal = str((props or {}).get("error_key") or "required-fields")
            self.last_refusal_field = step_key or str(
                (props or {}).get("card_key") or ""
            )
        elif name == "feature.manager_opened":
            self.kind = "panel"

    def time_on(self, step_key: str) -> int | None:
        """Milliseconds since `step_key` was shown, when it was."""
        shown = self.viewed_at.pop(step_key, None)
        if shown is None:
            return None
        return int((time.monotonic() - shown) * 1000)

    def props(self) -> dict[str, Any]:
        """The numbers every terminal setup event reports the same way."""
        duration = int((time.monotonic() - self.started_at) * 1000)
        on_step = (
            int((time.monotonic() - self.shown_at) * 1000)
            if self.shown_at is not None
            else None
        )
        return {
            "steps_viewed": self.steps_viewed,
            "validation_failures": self.validation_failures,
            "back_count": self.back_count,
            "duration_ms": duration,
            "duration_bucket": bucket_duration(duration),
            "ms_on_step": on_step,
        }

    def stopped(self) -> dict[str, Any]:
        """How a session that did not finish was left: the refusals on its last step
        and the error of the last one."""
        return {"refusals": self.refused_here, "last_refusal": self.last_refusal}


def open_journey(session: FormSession, name: str, source: str, is_admin: bool) -> None:
    """Start the single log message that follows this session to its end."""
    trace = current_trace()
    if trace is not None:
        trace.session_id = session.id
    journey.open_journey(
        session.id,
        name,
        guild_id=session.origin.guild_id,
        user_id=session.origin.user_id,
        feature=session.key,
        source=source,
        inherit=trace,
        is_admin=is_admin,
    )


def emit(
    decision: Decision,
    session: FormSession,
    source: str,
    friction: Friction,
    is_admin: bool | None = None,
) -> None:
    """Emit the decision's product events with the session's identity."""
    root = session.id if session.parent_id is None else session.parent_id
    for name, props in decision.analytics:
        friction.observe(name, props)
        extra: dict[str, Any] = dict(props)

        if name == "setup.step_completed":
            elapsed = friction.time_on(str(props.get("step_key") or ""))
            if elapsed is not None:
                extra["ms_on_step"] = elapsed
        if name in TERMINAL:
            extra.update(friction.props())
        if name in UNFINISHED:
            extra.update(friction.stopped())
        if name in TERMINAL or name == "feature.commit_failed":
            friction.ended = extra
        if name in OPENED and is_admin is not None:
            extra["is_admin"] = is_admin
        analytics.record(
            name,
            guild_id=session.origin.guild_id,
            cog=session.key,
            actor=analytics.actor("user", session.origin.user_id),
            props={"source": source, **extra},
            session_id=root,
        )


def clicked(event: events.Event, before: FormSession, definition: Any) -> None:
    """Record one `form.clicked` for an engine event a component or a modal sent,
    named by the keys the YAML gives its control, never by what it carried."""
    steps = [step.key for step in steps_for(definition, before.mode)]
    analytics.record(
        "form.clicked",
        guild_id=before.origin.guild_id,
        cog=before.key,
        actor=analytics.actor("user", before.origin.user_id),
        props={
            "event": analytics.snake_case(type(event).__name__),
            "control": control_of(event, before, definition),
            "step_key": before.cursor,
            "step_index": steps.index(before.cursor)
            if before.cursor in steps
            else None,
            "mode": before.mode.kind,
        },
        session_id=story_id(before),
    )


def control_of(event: events.Event, before: FormSession, definition: Any) -> str:
    """The control an engine event came from, by its YAML keys: `section:<key>`,
    `answer:<step>`, `edit:<target>`, `aside:<name>`, the event's name otherwise."""
    if isinstance(event, (events.SectionOpened, events.SectionReset)):
        key = _section_key(definition, before, event.step_key, event.index)
        return f"section:{key}"

    if isinstance(event, events.Answered):
        place, _, index = event.step_key.partition(":")
        if place == "section" and index.isdigit():
            key = _section_key(definition, before, before.cursor or "", int(index))
            return f"section:{key}"
        return f"answer:{event.step_key}"
    return _named_control(event)


def _named_control(event: events.Event) -> str:
    if isinstance(event, events.Drafted):
        return f"draft:{event.step_key}"

    if isinstance(event, events.EditRequested) and event.target:
        return f"edit:{event.target}"

    if isinstance(event, events.Aside):
        return f"aside:{event.name}"

    if isinstance(event, OptionToggled):
        return f"option:{event.target}"

    if isinstance(event, (Lifecycle, LifecycleConfirmed)):
        return f"{analytics.snake_case(type(event).__name__)}:{event.action}"
    return analytics.snake_case(type(event).__name__)


def _section_key(
    definition: Any, before: FormSession, step_key: str, index: int
) -> str:
    step = next(
        (step for step in steps_for(definition, before.mode) if step.key == step_key),
        None,
    )
    sections = getattr(step, "sections", None) or ()
    return sections[index].key if 0 <= index < len(sections) else step_key


def log_decision(decision: Decision, event: Any, before: FormSession) -> None:
    """One line per decision: session, revision, cursor, event, status, effects."""
    session = decision.session
    effects = ", ".join(_describe(effect) for effect in decision.effects)

    if decision.rejected:
        REJECTED.labels(reason=decision.rejected).inc()
        logger.warn(
            f"form {session.key} {session.id} rev={before.revision} "
            f"{type(event).__name__} rejected: {decision.rejected}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return

    logger.info(
        f"form {session.key} {session.id} rev={session.revision} "
        f"cursor={session.cursor} {type(event).__name__} -> {session.status.value} "
        f"effects=[{effects}]",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )
    for rule in decision.evaluated_rules:
        if rule.skipped:
            logger.info(
                f"form {session.key} skipped {rule.step_key} "
                f"because {rule.explanation}",
                log_type=logconstants.COMMAND_INFO_TYPE,
            )
    if session.is_closed:
        SESSIONS.labels(feature=session.key, status=session.status.value).inc()


def _describe(effect: Any) -> str:
    """An effect's name with the one detail worth a log line."""
    name = type(effect).__name__
    detail = getattr(effect, "key", None) or getattr(effect, "kind", None)
    return f"{name}({detail})" if isinstance(detail, str) else name


def log_effects(session: FormSession, outcomes: list[Any]) -> None:
    """One line per effect: name, outcome, duration."""
    for outcome in outcomes:
        if outcome.succeeded:
            logger.info(
                f"form {session.key} {session.id} effect {outcome.effect} succeeded "
                f"{outcome.duration_ms}ms",
                log_type=logconstants.COMMAND_INFO_TYPE,
            )
        elif not outcome.reported:
            EFFECT_FAILURES.labels(effect=outcome.effect).inc()
            logger.error(
                f"form {session.key} {session.id} effect {outcome.effect} failed: "
                f"{outcome.error}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                context=error_context(session, effect=outcome.effect),
            )
    if outcomes and all(outcome.succeeded for outcome in outcomes):
        context = error_context(session)
        journey.recovered(
            journey.recovery_key(context.guild_id, context.user_id, context.flow)
        )


def story_id(session: FormSession) -> str:
    """The session whose story carries this one: a child is told by its parent."""
    return session.id if session.parent_id is None else session.parent_id


def error_context(session: FormSession, **extra: Any) -> ErrorContext:
    """The error context of a session, with the fields the review asked for."""
    return ErrorContext(
        flow=f"form_{session.key}",
        guild_id=session.origin.guild_id,
        user_id=session.origin.user_id,
        extra={
            "session_id": story_id(session),
            "revision": session.revision,
            "definition_version": session.definition[1],
            "cursor": session.cursor,
            "status": session.status.value,
            **extra,
        },
    )


def completed_as(decision: Decision) -> str:
    """The outcome the final screen of a completed session names, else edited."""
    endings = {"enabled": "saved", "disabled": "disabled"}
    finals = [
        effect.kind for effect in decision.effects if isinstance(effect, Finalize)
    ]
    return next((endings[kind] for kind in finals if kind in endings), "edited")


def ended_as(session: FormSession, unsaved: str) -> str:
    """How a session's story ends: as its last saved change, or as `unsaved`."""
    if not session.changes_saved:
        return unsaved

    story = journey.get(story_id(session))
    return (story.last_action if story is not None else None) or "edited"


def saved_change(session: FormSession, kind: str) -> None:
    """The session's story names the change `kind` it saved as its last action."""
    event = LIFECYCLE_ANALYTICS_EVENTS.get(EVENT_KEY.get(kind, ""), "")
    journey.acted(story_id(session), event)


def close_journey(
    session: FormSession, outcome: str, friction: Friction, source: str
) -> None:
    """Record the session's run once, how it started, how it ended and, when it did
    not finish, where and why it stopped, then close its story with `outcome`."""
    if not friction.recorded:
        friction.recorded = True
        _record_run(session, outcome, friction, source)
    journey.finalize(story_id(session), outcome)


def _record_run(
    session: FormSession, outcome: str, friction: Friction, source: str
) -> None:
    ended = RUN_OUTCOMES.get(outcome, "changed")
    stopped = {name: friction.ended.get(name) for name in STOPPED_AT}
    analytics.record(
        "command.finished",
        guild_id=session.origin.guild_id,
        cog=session.key,
        actor=analytics.actor("user", session.origin.user_id),
        props={
            **stopped,
            "kind": friction.kind,
            "source": source,
            "outcome": ended,
            "reason": _run_reason(outcome, friction) if ended in STOPS else None,
            "error_type": friction.ended.get("error_type"),
            "last_refusal_field": friction.last_refusal_field
            if stopped["last_refusal"]
            else None,
            "duration_ms": int((time.monotonic() - friction.started_at) * 1000),
        },
        session_id=story_id(session),
    )


def _run_reason(outcome: str, friction: Friction) -> str:
    if outcome == "failure":
        return "failed"

    reason = friction.ended.get("reason")
    if reason:
        return str(reason)
    return "closed_no_change" if friction.kind == "panel" else "idle"
