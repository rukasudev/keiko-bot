"""Operational metrics any layer records: interactions, loop lag, the build, refusals,
and how long each outside dependency takes.

Prometheus, never product analytics (docs/releasing.md, "Operational metrics"). Every
label is a closed vocabulary, and no label is ever a guild or a user id.
"""
import math
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, Literal, Optional

import discord
from prometheus_client import Counter, Gauge, Histogram

from app.constants import Commands as constants
from app.constants import Dependencies

InteractionOutcome = Literal["in_time", "deferred", "failed"]

INTERACTIONS = Counter(
    "keiko_interactions_total",
    "Interactions by how they were answered, with Discord's error code on a failure",
    ["outcome", "code"],
)
LOOP_LAG = Histogram(
    "keiko_event_loop_lag_seconds",
    "How late each heartbeat tick woke up against its schedule",
    buckets=constants.HEARTBEAT_LAG_BUCKETS,
)
BUILD_INFO = Gauge("keiko_build_info", "The release this process runs", ["version"])
WEBHOOK_REFUSALS = Counter(
    "keiko_webhook_refusals_total",
    "Webhook requests answered with a 4xx, by route and status",
    ["route", "status"],
)
DEPENDENCY_LATENCY = Histogram(
    "keiko_dependency_latency_seconds",
    "How long each call to an outside dependency took, answered or not",
    ["dependency"],
    buckets=Dependencies.LATENCY_BUCKETS,
)

FIRST_ANSWER_AGE = Histogram(
    "keiko_interaction_first_answer_age_seconds",
    "How old an interaction was when its first answer came back from Discord",
    ["kind"],
    buckets=Dependencies.FIRST_ANSWER_AGE_BUCKETS,
)
INTERACTION_REQUESTS = Histogram(
    "keiko_interaction_discord_requests",
    "Requests one interaction sent to Discord, by route",
    ["route"],
    buckets=Dependencies.INTERACTION_REQUESTS_BUCKETS,
)
INTERACTION_KINDS = {
    discord.InteractionType.application_command: "command",
    discord.InteractionType.component: "component",
    discord.InteractionType.modal_submit: "modal",
}
DISCORD_ROUTES = tuple(
    (route, method, re.compile(pattern))
    for route, method, pattern in Dependencies.DISCORD_ROUTES
)
_requests: ContextVar[Optional[Dict[str, int]]] = ContextVar(
    "interaction_requests", default=None
)

HELD_ENTRIES = Gauge(
    "keiko_held_entries",
    "Entries each in-process structure that can grow holds, read at every scrape",
    ["structure"],
)
HOOK_MESSAGES = Counter(
    "keiko_hook_messages_total",
    "Messages a command's message hook read, and the ones it counted",
    ["command", "outcome"],
)
TALLIES_FLUSH_KEYS = Histogram(
    "keiko_tallies_flush_keys",
    "How many keys each write of a counter buffer handed its writer",
    ["tally"],
    buckets=constants.TALLIES_FLUSH_KEYS_BUCKETS,
)
TALLIES_FLUSH_SECONDS = Histogram(
    "keiko_tallies_flush_seconds",
    "How long each write of a counter buffer took, every bulk of it",
    ["tally"],
    buckets=Dependencies.LATENCY_BUCKETS,
)
PICTURES_PAINTED_SECONDS = Histogram(
    "keiko_pictures_painted_seconds",
    "How long each picture Keiko painted took, by the name its command gave it",
    ["picture"],
    buckets=Dependencies.LATENCY_BUCKETS,
)
VOICE_MEMBERS = Gauge(
    "keiko_voice_members",
    "Members in a call a command's voice hook follows now, bots left out, read at "
    "every scrape",
    ["command"],
)
VOICE_CREDITS = Counter(
    "keiko_voice_credited_total",
    "What a command's voice hook credited the members of its calls, by unit",
    ["command", "unit"],
)

HookOutcome = Literal["seen", "counted"]
VoiceUnit = Literal["xp", "seconds"]


def record_interaction(
    outcome: InteractionOutcome, error: Optional[BaseException] = None
) -> None:
    """Count one interaction by how it was answered."""
    INTERACTIONS.labels(outcome=outcome, code=discord_error_code(error)).inc()


def discord_error_code(error: Optional[BaseException]) -> str:
    """The JSON error code Discord answered with, such as 10062 or 40060, or empty."""
    if isinstance(error, discord.HTTPException) and error.code:
        return str(error.code)
    return ""


def record_first_answer(interaction: Any) -> None:
    """Count how old `interaction` was when its first answer came back, by its kind
    (`command`, `component`, `modal` or `other`)."""
    kind = INTERACTION_KINDS.get(getattr(interaction, "type", None), "other")
    created: Optional[datetime] = getattr(interaction, "created_at", None)
    if created is None:
        return

    age = (datetime.now(timezone.utc) - created).total_seconds()
    FIRST_ANSWER_AGE.labels(kind=kind).observe(max(0.0, age))


@contextmanager
def counting_discord_requests() -> Iterator[Dict[str, int]]:
    """Count the requests sent to Discord inside the block, one interaction's, by
    route; each route is observed once when it ends, a route it never used as 0."""
    counted: Dict[str, int] = {}
    token = _requests.set(counted)
    try:
        yield counted
    finally:
        _requests.reset(token)
        for route in (*(route for route, _method, _path in DISCORD_ROUTES), "other"):
            INTERACTION_REQUESTS.labels(route=route).observe(counted.get(route, 0))


def count_discord_request(request: Any) -> None:
    """Count one request discord.py is sending, when an interaction is counting."""
    counted = _requests.get()
    if counted is None:
        return

    route = discord_route(str(request.method), request.url.path)
    counted[route] = counted.get(route, 0) + 1


def discord_route(method: str, path: str) -> str:
    """The route of a request to Discord's API, from `Dependencies.DISCORD_ROUTES`,
    or `other`."""
    for route, wanted, pattern in DISCORD_ROUTES:
        if method.upper() == wanted and pattern.search(path):
            return route

    return "other"


def record_loop_lag(seconds_late: float) -> None:
    """Count one tick with how late it woke up; an early one counts as on time."""
    LOOP_LAG.observe(max(0.0, seconds_late))


def record_build_info(version: str) -> None:
    """Expose the running release as `keiko_build_info{version}`."""
    BUILD_INFO.labels(version=version).set(1)


def record_webhook_refusal(route: str, status: int) -> None:
    """Count one webhook request refused with `status`; `route` is the rule, never a path."""
    WEBHOOK_REFUSALS.labels(route=route, status=str(status)).inc()


def watch_held_entries(structure: str, count: Callable[[], int]) -> None:
    """Expose `count()` as `keiko_held_entries{structure}`, read at every scrape;
    a count that raises reads NaN, so it never fails the scrape of the others."""

    def read() -> float:
        try:
            return float(count())
        except Exception:
            return math.nan

    HELD_ENTRIES.labels(structure=structure).set_function(read)


def record_hook_message(command: str, outcome: HookOutcome) -> None:
    """Count one message the hook of `command` read, or the one it counted."""
    HOOK_MESSAGES.labels(command=command, outcome=outcome).inc()


def watch_voice_members(command: str, count: Callable[[], int]) -> None:
    """Expose `count()` as `keiko_voice_members{command}`, read at every scrape."""
    VOICE_MEMBERS.labels(command=command).set_function(lambda: float(count()))


def record_voice_credit(command: str, unit: VoiceUnit, amount: int) -> None:
    """Count what the voice hook of `command` credited, in XP or in seconds."""
    if amount > 0:
        VOICE_CREDITS.labels(command=command, unit=unit).inc(amount)


def record_tallies_flush(tally: str, keys: int, seconds: float) -> None:
    """Count one write of the counter buffer `tally`: its keys and how long it took."""
    TALLIES_FLUSH_KEYS.labels(tally=tally).observe(keys)
    TALLIES_FLUSH_SECONDS.labels(tally=tally).observe(max(0.0, seconds))


def record_painted(picture: str, seconds: float) -> None:
    """Count one picture painted under the name its command gave it, with how long
    the drawing took."""
    PICTURES_PAINTED_SECONDS.labels(picture=picture).observe(max(0.0, seconds))


def record_dependency_latency(dependency: str, seconds: float) -> None:
    """Count one call to `dependency` with how long it took."""
    _latency_of(dependency).observe(max(0.0, seconds))


@contextmanager
def timed(dependency: str) -> Iterator[None]:
    """Time the block as one call to `dependency`, whether it answered or raised."""
    latency = _latency_of(dependency)
    started = time.perf_counter()
    try:
        yield
    finally:
        latency.observe(time.perf_counter() - started)


def _latency_of(dependency: str):
    if dependency not in Dependencies.NAMES:
        raise ValueError(f"{dependency!r} is not one of the dependencies Keiko names")
    return DEPENDENCY_LATENCY.labels(dependency=dependency)
