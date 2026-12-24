"""Operational metrics any layer records: interactions, loop lag, the build, refusals,
how long each outside dependency takes, and the launch counters analytics feeds.

Prometheus, never product analytics (docs/releasing.md, "Operational metrics"). Every
label is a closed vocabulary, and no label is ever a guild or a user id.
"""

import itertools
import math
import re
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Literal, get_args

import discord
from prometheus_client import Counter, Gauge, Histogram

from app.constants import Commands as constants
from app.constants import Dependencies
from app.core.analytics import sources_catalog

InteractionOutcome = Literal["in_time", "deferred", "failed"]
RunOutcome = Literal[
    "ran",
    "saved",
    "turned_on",
    "changed",
    "turned_off",
    "paused",
    "resumed",
    "given_up",
    "stopped",
    "failed",
]
SetupOutcome = Literal["finished", "given_up", "failed"]
ServerChange = Literal["joined", "left"]
SubscriptionFailure = Literal[
    "refused",
    "not_found",
    "rate_limited",
    "server_error",
    "unreachable",
    "unconfigured",
    "expiring",
    "denied",
    "authorization_revoked",
    "user_removed",
    "notification_failures_exceeded",
    "version_removed",
    "revoked",
]
LogDelivery = Literal["loki_push", "r2_upload", "log_card"]
RoomStage = Literal["opened", "limited", "started", "ended"]
RoomPlan = Literal["free", "premium"]
RoomEnd = Literal["expired", "owner", "replaced", "idle"]
RoomAsk = Literal["asked", "admitted", "denied"]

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
_requests: ContextVar[dict[str, int] | None] = ContextVar(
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

SCREEN_ROOMS = Counter(
    "keiko_screen_rooms_total",
    "Screen-share rooms a command opened, refused by the daily time, started and "
    "ended, by plan",
    ["command", "stage", "plan"],
)
SCREEN_ROOM_ENDS = Counter(
    "keiko_screen_room_ends_total",
    "Screen-share rooms that ended, by why and by whether a connection needed the relay",
    ["command", "reason", "relayed"],
)
SCREEN_ROOM_ASKS = Counter(
    "keiko_screen_room_asks_total",
    "Members who asked to watch a room only its owner's picks enter, and the answers",
    ["command", "answer"],
)
SCREEN_ROOM_PEAK = Histogram(
    "keiko_screen_room_peak_people",
    "The most people at once in a screen-share room that ended",
    ["command"],
    buckets=constants.ROOMS_PEOPLE_BUCKETS,
)
SCREEN_ROOM_MINUTES = Histogram(
    "keiko_screen_room_minutes",
    "How many minutes a screen-share room's screen was shared before it ended",
    ["command"],
    buckets=constants.ROOMS_MINUTE_BUCKETS,
)
RELAY_MONTH = Gauge(
    "keiko_relay_month_gigabytes",
    "Gigabytes the rooms service relayed this month, as its last report said",
)
RELAY_CAP = Gauge(
    "keiko_relay_cap_gigabytes",
    "Gigabytes a month the rooms service relays before it stops, as it reports",
)

RUNS = Counter(
    "keiko_runs_total",
    "Runs that ended, by how they ended and where they started",
    ["outcome", "source"],
)
SETUPS = Counter(
    "keiko_setups_total",
    "Setups that ended, by how they ended",
    ["outcome"],
)
SERVER_CHANGES = Counter(
    "keiko_server_changes_total",
    "Servers that added Keiko or removed it",
    ["change"],
)
SUBSCRIPTION_FAILURES = Counter(
    "keiko_subscription_failures_total",
    "Subscriptions a platform would not make, renew or keep, by platform and reason",
    ["platform", "reason"],
)
LOG_DELIVERY_FAILURES = Counter(
    "keiko_log_delivery_failures_total",
    "Pushes to Loki, passes of the hourly upload to R2 and log cards that failed",
    ["part"],
)
SERVER_EVENTS: dict[str, ServerChange] = {
    "guild.joined": "joined",
    "guild.removed": "left",
}
SETUP_ENDINGS: dict[str, SetupOutcome] = {
    "saved": "finished",
    "turned_on": "finished",
    "changed": "finished",
    "given_up": "given_up",
    "failed": "failed",
}

HookOutcome = Literal["seen", "counted"]
VoiceUnit = Literal["xp", "seconds"]


def record_interaction(
    outcome: InteractionOutcome, error: BaseException | None = None
) -> None:
    """Count one interaction by how it was answered."""
    INTERACTIONS.labels(outcome=outcome, code=discord_error_code(error)).inc()


def discord_error_code(error: BaseException | None) -> str:
    """The JSON error code Discord answered with, such as 10062 or 40060, or empty."""
    if isinstance(error, discord.HTTPException) and error.code:
        return str(error.code)
    return ""


def record_first_answer(interaction: Any) -> None:
    """Count how old `interaction` was when its first answer came back, by its kind
    (`command`, `component`, `modal` or `other`)."""
    kind = INTERACTION_KINDS.get(getattr(interaction, "type", None), "other")
    created: datetime | None = getattr(interaction, "created_at", None)
    if created is None:
        return

    age = (datetime.now(timezone.utc) - created).total_seconds()
    FIRST_ANSWER_AGE.labels(kind=kind).observe(max(0.0, age))


@contextmanager
def counting_discord_requests() -> Iterator[dict[str, int]]:
    """Count the requests sent to Discord inside the block, one interaction's, by
    route; each route is observed once when it ends, a route it never used as 0."""
    counted: dict[str, int] = {}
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


def record_screen_room(command: str, stage: RoomStage, plan: str) -> None:
    """Count one room of `command` at `stage`, its plan closed."""
    SCREEN_ROOMS.labels(
        command=command, stage=stage, plan=_closed(plan, get_args(RoomPlan))
    ).inc()


def record_screen_room_end(
    command: str, reason: str, relayed: bool, peak: int, minutes: float
) -> None:
    """Count one room of `command` that ended: why, whether it needed the relay, the
    most people at once and how long its screen was shared."""
    SCREEN_ROOM_ENDS.labels(
        command=command,
        reason=_closed(reason, get_args(RoomEnd)),
        relayed="yes" if relayed else "no",
    ).inc()
    SCREEN_ROOM_PEAK.labels(command=command).observe(max(0, peak))
    SCREEN_ROOM_MINUTES.labels(command=command).observe(max(0.0, minutes))


def record_screen_room_ask(command: str, answer: RoomAsk) -> None:
    """Count one ask to watch a room of `command`, or its owner's answer."""
    SCREEN_ROOM_ASKS.labels(command=command, answer=answer).inc()


def record_relay_month(month_gigabytes: float, cap_gigabytes: float) -> None:
    """Expose the relay's use this month and its cap, as the rooms service reported."""
    RELAY_MONTH.set(max(0.0, month_gigabytes))
    RELAY_CAP.set(max(0.0, cap_gigabytes))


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


def observe(envelope: Mapping[str, Any]) -> None:
    """Count one event analytics recorded on the counter it feeds: a run, a setup, a
    server joined or left, a subscription that failed; every label closed."""
    event = envelope.get("type")
    props = envelope.get("props") or {}
    if event == "command.finished":
        _count_run(props)
    elif event in SERVER_EVENTS:
        SERVER_CHANGES.labels(change=SERVER_EVENTS[event]).inc()
    elif event == "subscription.failed":
        SUBSCRIPTION_FAILURES.labels(
            platform=_closed(props.get("platform"), Dependencies.NAMES),
            reason=_closed(props.get("reason"), get_args(SubscriptionFailure)),
        ).inc()


def _count_run(props: Mapping[str, Any]) -> None:
    outcome = _closed(props.get("outcome"), get_args(RunOutcome))
    source = _closed(props.get("source"), sources_catalog())
    RUNS.labels(outcome=outcome, source=source).inc()
    ending = SETUP_ENDINGS.get(outcome)
    if ending and props.get("kind") == "setup":
        SETUPS.labels(outcome=ending).inc()


def _closed(value: Any, vocabulary: Collection[str]) -> str:
    return value if value in vocabulary else "other"


def record_log_delivery_failure(part: str) -> None:
    """Count one push to Loki, one pass of the hourly upload to R2 or one log card
    that failed; a part outside the list counts as `other`."""
    LOG_DELIVERY_FAILURES.labels(part=_closed(part, get_args(LogDelivery))).inc()


def watch_launch() -> None:
    """Create at 0 every series the launch counters can hold, so the first count
    after a restart shows in `increase()` and `rate()`."""
    _zeroed(
        RUNS,
        outcome=_or_other(get_args(RunOutcome)),
        source=_or_other(sources_catalog()),
    )
    _zeroed(SETUPS, outcome=get_args(SetupOutcome))
    _zeroed(SERVER_CHANGES, change=get_args(ServerChange))
    _zeroed(
        SUBSCRIPTION_FAILURES,
        platform=_or_other(Dependencies.NAMES),
        reason=_or_other(get_args(SubscriptionFailure)),
    )
    _zeroed(LOG_DELIVERY_FAILURES, part=_or_other(get_args(LogDelivery)))


def _zeroed(counter: Counter, **labels: tuple[str, ...]) -> None:
    for values in itertools.product(*labels.values()):
        counter.labels(**dict(zip(labels, values, strict=True)))


def _or_other(vocabulary: tuple[str, ...]) -> tuple[str, ...]:
    return (*vocabulary, "other")


def _latency_of(dependency: str):
    if dependency not in Dependencies.NAMES:
        raise ValueError(f"{dependency!r} is not one of the dependencies Keiko names")
    return DEPENDENCY_LATENCY.labels(dependency=dependency)
