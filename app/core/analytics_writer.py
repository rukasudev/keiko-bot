"""Where an analytics batch lands: the raw events, and every number derived from them.

The analytics writer is the only module that writes the `analytics` database. Each server's count of every
event per day goes to `analytics.counts`; the state its events add up to goes to
`analytics.lifetime`, as each event's `lifetime` block in the catalog declares (`when`
names the props an event must carry to advance it, and `VALUE_RULE` advances every
event the catalog marks `counts_as_value`); Keiko's own totals go to `analytics.keiko`: every event per day,
each command's calls, failures and latency, and the tallies an event declares in
`tally`. The activity, interactions and commands documents land in the `events`
database, and the closed traces the trace sink queued in `traces.runs`.
Reference: docs/analytics.md §4 and docs/data-model.md, "Analytics storage"
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.constants import Commands as constants
from app.core.analytics import EventDeclaration, Lifetime, Tally, bucket_size
from app.data import data
from app.data.analytics import counts, lifetime

TIMESTAMP = "$ts"

VALUE_RULE = Lifetime(
    inc={"features.{feature}.value_count": 1, "totals.value_events": 1},
    min={"features.{feature}.first_value_at": TIMESTAMP},
    max={"features.{feature}.last_value_at": TIMESTAMP, "last_value_at": TIMESTAMP},
)

COMMAND_TALLIES: dict[str, str] = {
    "command.invoked": "invoked",
    "command.failed": "failed",
}

UPDATE_OPERATORS = {
    "inc": "inc",
    "set": "set_fields",
    "min": "min_fields",
    "max": "max_fields",
}


@dataclass(frozen=True)
class Fact:
    """One emitted event, as the analytics writer reads it."""

    type: str
    ts: datetime
    guild_id: str | None
    cog: str | None
    user_id: str | None
    props: Mapping[str, Any]


@dataclass
class Numbers:
    """Everything one batch adds, by destination, before a single write."""

    documents: dict[str, list[dict[str, Any]]]
    counts: dict[str, dict[str, int]]
    keiko: dict[str, dict[str, int]]
    keiko_labels: dict[str, dict[str, Any]]
    lifetimes: dict[str, dict[str, dict[str, Any]]]
    admins: dict[tuple[str, str], None]


async def persist(batch: list[dict[str, Any]]) -> None:
    """A failure in any destination costs the batch, never the caller."""
    from app.core.analytics import events_catalog

    numbers = derive(batch, events_catalog())
    moment = now()
    store = data()

    await _safely(store.events_activity.insert_many, numbers.documents["activity"])
    await _safely(
        store.events_interactions.insert_many, numbers.documents["interactions"]
    )
    await _safely(store.events_commands.insert_many, numbers.documents["commands"])
    await _safely(store.analytics_counts.increment, numbers.counts, moment)
    await _safely(
        store.analytics_keiko.increment, numbers.keiko, moment, numbers.keiko_labels
    )
    await _safely(
        store.analytics_lifetime.update,
        [
            lifetime.lifetime_operation(guild_id, **parts)
            for guild_id, parts in numbers.lifetimes.items()
        ],
    )
    await _safely(
        store.analytics_lifetime.update,
        [
            lifetime.admin_operation(
                guild_id, user_id, constants.ANALYTICS_LIFETIME_ADMINS_MAX
            )
            for guild_id, user_id in numbers.admins
        ],
    )


async def count_at_once(event_type: str) -> None:
    """Add one event of no server to Keiko's own totals at once, outside the queue that
    may drop it; a failed write raises."""
    from app.core.analytics import events_catalog

    moment = now()
    numbers = derive([{"type": event_type, "ts": moment}], events_catalog())
    await data().analytics_keiko.increment(numbers.keiko, moment, numbers.keiko_labels)


async def persist_runs(closed: Iterable[Mapping[str, Any]]) -> None:
    """The traces the trace sink queued: each command's latency, and the runs kept."""
    closed = list(closed)
    latencies: dict[str, dict[str, int]] = {}
    labels: dict[str, dict[str, Any]] = {}

    for entry in closed:
        if not entry.get("command"):
            continue
        ts: datetime = entry["ts"]
        counter_id = _month_counter("commands", ts, labels)
        _add(
            latencies.setdefault(counter_id, {}),
            f"days.{ts.strftime('%d')}.{field_name(entry['command'])}"
            f".ms.{latency_bucket(entry['duration_ms'])}",
        )

    store = data()
    await _safely(store.analytics_keiko.increment, latencies, now(), labels)
    await _safely(
        store.traces_runs.insert_runs,
        [entry["run"] for entry in closed if entry.get("run")],
    )


async def record_guild_sizes(
    member_counts: dict[str, int | None], moment: datetime
) -> int:
    """The current size bucket of every guild that has a lifetime; never creates one."""
    operations = [
        lifetime.lifetime_operation(
            guild_id,
            set_fields={"size_bucket": bucket_size(count), "size_measured_at": moment},
            upsert=False,
        )
        for guild_id, count in member_counts.items()
        if count is not None
    ]
    await data().analytics_lifetime.update(operations)
    return len(operations)


def derive(
    batch: list[dict[str, Any]], declarations: Mapping[str, EventDeclaration]
) -> Numbers:
    """What one batch adds to each destination, folded so each document is one write."""
    numbers = Numbers(
        {"activity": [], "interactions": [], "commands": []}, {}, {}, {}, {}, {}
    )

    for envelope in batch:
        fact = _fact(envelope)
        declaration = declarations.get(fact.type)
        if declaration is not None and declaration.collection in numbers.documents:
            numbers.documents[declaration.collection].append(envelope)

        _count(numbers, fact)
        _count_keiko(numbers, fact, declaration.tally if declaration else None)
        _advance_lifetime(numbers, fact, _lifetime_rules(declaration))

    return numbers


def metric_key(event: str, feature: str | None) -> str:
    """Mongo update paths treat dots as nesting, so the event name loses them."""
    safe = field_name(event)
    return f"{safe}|{feature}" if feature else safe


def command_metric_key(event: str, feature: str | None, command: str) -> str:
    """The count of one command's event: `type|cog|command`, the cog empty when none."""
    return f"{field_name(event)}|{feature or ''}|{field_name(command)}"


def field_name(text: str) -> str:
    """A value that becomes a field name, without what Mongo would read as a path."""
    return str(text).replace(".", "_").lstrip("$")


def latency_bucket(duration_ms: int) -> str:
    """The bucket a duration falls in, by the edges `Commands` declares."""
    lower = 0
    for edge in constants.COMMAND_LATENCY_EDGES_MS:
        if duration_ms < edge:
            return f"{lower}-{edge}"

        lower = edge
    return f"{lower}+"


def _fact(envelope: Mapping[str, Any]) -> Fact:
    return Fact(
        type=envelope["type"],
        ts=envelope["ts"],
        guild_id=envelope.get("guild_id"),
        cog=envelope.get("cog"),
        user_id=(envelope.get("actor") or {}).get("id"),
        props=envelope.get("props") or {},
    )


def _count(numbers: Numbers, fact: Fact) -> None:
    if not fact.guild_id:
        return

    fields = numbers.counts.setdefault(
        counts.count_id(fact.guild_id, fact.ts.strftime("%Y-%m")), {}
    )
    day = fact.ts.strftime("%d")
    _add(fields, f"days.{day}.{metric_key(fact.type, fact.cog)}")

    command = fact.props.get("command")
    if command:
        _add(fields, f"days.{day}.{command_metric_key(fact.type, fact.cog, command)}")


def _count_keiko(numbers: Numbers, fact: Fact, declared: Tally | None) -> None:
    day = fact.ts.strftime("%d")
    daily = _month_counter("day", fact.ts, numbers.keiko_labels)
    _add(
        numbers.keiko.setdefault(daily, {}),
        f"days.{day}.{metric_key(fact.type, fact.cog)}",
    )

    tally = COMMAND_TALLIES.get(fact.type)
    command = fact.props.get("command")
    if tally and command:
        monthly = _month_counter("commands", fact.ts, numbers.keiko_labels)
        fields = numbers.keiko.setdefault(monthly, {})
        prefix = f"days.{day}.{field_name(command)}"
        _add(fields, f"{prefix}.{tally}")
        error_type = fact.props.get("error_type")
        if error_type:
            _add(fields, f"{prefix}.errors.{field_name(error_type)}")

    if declared is not None:
        name, prop = declared.name, declared.by
        _add(numbers.keiko.setdefault(f"{name}:total", {}), name)
        value = fact.props.get(prop)
        if value:
            counter_id = f"{name}:{declared.label}:{value}"
            _add(numbers.keiko.setdefault(counter_id, {}), name)
            numbers.keiko_labels[counter_id] = {prop: value}


def _month_counter(name: str, ts: datetime, labels: dict[str, dict[str, Any]]) -> str:
    month = ts.strftime("%Y-%m")
    counter_id = f"{name}:{month}"
    labels.setdefault(counter_id, {"month": month})
    return counter_id


def _lifetime_rules(declaration: EventDeclaration | None) -> Lifetime | None:
    if declaration is None:
        return None

    if declaration.counts_as_value:
        return VALUE_RULE
    return declaration.lifetime


def _advance_lifetime(numbers: Numbers, fact: Fact, rules: Lifetime | None) -> None:
    if rules is None or not fact.guild_id:
        return

    if any(fact.props.get(name) != value for name, value in rules.when.items()):
        return

    parts = numbers.lifetimes.setdefault(fact.guild_id, {})
    for operator, paths in rules.operations():
        target = parts.setdefault(UPDATE_OPERATORS[operator], {})
        for path, value in paths.items():
            if "{feature}" in path and not fact.cog:
                continue
            resolved_path = path.format(feature=fact.cog)
            resolved = fact.ts if value == TIMESTAMP else value
            held = target.get(resolved_path)
            if operator == "inc":
                target[resolved_path] = (held or 0) + resolved
            elif held is not None and operator == "min":
                target[resolved_path] = min(held, resolved)
            elif held is not None and operator == "max":
                target[resolved_path] = max(held, resolved)
            else:
                target[resolved_path] = resolved

    if rules.counts_admin and fact.user_id:
        parts["inc"].setdefault("admins_count", 0)
        numbers.admins[(fact.guild_id, fact.user_id)] = None

    parts["set_fields"]["updated_at"] = fact.ts


def _add(fields: dict[str, int], path: str) -> None:
    fields[path] = fields.get(path, 0) + 1


async def _safely(operation, payload, *arguments) -> None:
    if not payload:
        return

    try:
        await operation(payload, *arguments)
    except Exception as error:
        from app import logger
        from app.constants import LogTypes as logconstants

        logger.warn(
            f"Analytics writer failed on {operation.__name__}: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


def now() -> datetime:
    return datetime.now(timezone.utc)
