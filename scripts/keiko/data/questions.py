"""The questions `python -m scripts.keiko data` answers, one named read-only query each.

Each pipeline is built by a pure function, so it reads the same with or without Mongo,
and is sent through one `Reader`, which refuses a stage that writes, shows each query
first when asked, names what it read and leaves out the operator's own server. What
each collection holds is the data dictionary of `.claude/skills/keiko-data/SKILL.md`.
"""

import json
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from app.core.analytics import events_catalog
from app.core.analytics_writer import metric_key
from app.core.commands import PARENT_GROUPS, setup_features
from app.data import Data
from app.data.events import grouped, selection

Pipeline = list[dict[str, Any]]
Row = dict[str, Any]

JOINED = "guild.joined"
REMOVED = "guild.removed"
ENABLED = "feature.enabled"
INVOKED = "command.invoked"
FAILED = "command.failed"
REFUSED = "setup.validation_failed"
FORGOTTEN = "guild.forgotten"
OPENED = ("feature.setup_opened", "feature.manager_opened")
TYPES_READ = (JOINED, REMOVED, FORGOTTEN, ENABLED, INVOKED, FAILED, REFUSED, *OPENED)
"""Every event type a question names, each one the catalog declares."""

WRITING_STAGES = frozenset({"$out", "$merge"})
KEPT = {
    "events.activity": "90 days",
    "events.interactions": "90 days",
    "events.changes": "400 days",
    "events.commands": "400 days",
    "traces.runs": "30 days",
    "guild.cogs": "now",
}
"""What a collection keeps, when it is not every document for good."""

SESSIONS = ("setup", "panel")
NO_JOIN = datetime(1970, 1, 1)


class Refused(ValueError):
    """A question the tool will not run as asked: a wrong option, a stage that writes,
    or production without the maintainer's OK."""


@dataclass(frozen=True)
class Ask:
    """How a question is asked: its window, how many rows, and what one question
    reads besides."""

    since: datetime | None = None
    top: int = 10
    kind: str | None = None
    within_days: int = 7
    command: str | None = None
    feature: str | None = None
    tried: bool = False


@dataclass(frozen=True)
class Block:
    """One part of an answer: its title, its rows and how a row reads as one line."""

    title: str
    rows: list[Row]
    line: Callable[[Row], str]


class Reader:
    """The one way a question reaches Mongo: reads only, each shown first when asked,
    every collection named for the `Read:` line, and the operator's server known so
    that every question leaves it out."""

    def __init__(
        self,
        store: Data,
        admin: str | None,
        show: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.admin = admin
        self.show = show
        self.read: list[str] = []

    @classmethod
    async def over(
        cls, store: Data, show: Callable[[str], None] | None = None
    ) -> "Reader":
        """A reader of `store`, the operator's server read from Keiko's settings."""
        settings = await store.keiko_settings.find_keiko_settings()
        admin = (settings.get("operator") or {}).get("admin_guild_id")
        return cls(store, str(admin) if admin else None, show)

    async def aggregate(self, name: str, pipeline: Pipeline) -> list[Row]:
        """The rows `pipeline` returns from the collection `name` (`events.changes`),
        refused before it is sent when a stage would write."""
        writing = sorted(writing_stages(pipeline))
        if writing:
            raise Refused(
                f"{name}: a question only reads, and this one holds {writing}"
            )

        self._shown(name, json.dumps(pipeline, default=str))
        database, collection = name.split(".", 1)
        rows = await self.store.client[database][collection].aggregate(pipeline)
        return await rows.to_list()

    async def enabled_guild_ids(self, key: str) -> list[str]:
        """The servers that have the feature `key` on now, the operator's left out."""
        self._shown("guild.cogs", f"find_enabled_guild_ids({key!r})")
        found = await self.store.guild_cogs.find_enabled_guild_ids(key)
        return [guild_id for guild_id in found if guild_id != self.admin]

    def servers(self) -> dict[str, Any]:
        """The filter of the events of every server but the operator's, never one of
        Keiko's own."""
        return {"$nin": [None, self.admin]} if self.admin else {"$ne": None}

    def _shown(self, name: str, query: str) -> None:
        if self.show is not None:
            self.show(f"{name}: {query}")
        if name not in self.read:
            self.read.append(name)


def writing_stages(node: Any) -> set[str]:
    """The stages that write anywhere in `node`, a `$lookup`'s or a `$facet`'s
    pipeline included."""
    if isinstance(node, Mapping):
        found = {key for key in node if key in WRITING_STAGES}
        for value in node.values():
            found |= writing_stages(value)
        return found

    if isinstance(node, list):
        return set().union(set(), *(writing_stages(item) for item in node))
    return set()


async def totals(reader: Reader, ask: Ask) -> list[Block]:
    """How many servers passed through Keiko, how many joined and left and how many
    features were turned on, by month and by feature: read from the counts, which name
    no server, so they outlive what is erased and the operator's server is in them."""
    counts = await reader.aggregate("analytics.keiko", daily_counts_pipeline())
    recorded = await reader.aggregate("guild.settings", presence_pipeline())

    forgotten = _summed(counts, metric_key(FORGOTTEN, None))
    present = sum(row["servers"] for row in recorded if row["_id"] is True)
    passed = sum(row["servers"] for row in recorded) + forgotten
    servers = {"servers": passed, "in": present, "left": passed - present}

    first = f"{ask.since:%Y-%m}" if ask.since else ""
    since = [row for row in counts if row["month"] >= first]
    months = [
        {
            "month": row["month"],
            "joined": _summed([row], metric_key(JOINED, None)),
            "left": _summed([row], metric_key(REMOVED, None)),
            "turned_on": sum(_turned_on([row]).values()),
        }
        for row in since
    ]
    features = [
        {"feature": feature, "turned_on": times}
        for feature, times in sorted(
            _turned_on(since).items(), key=lambda item: (-item[1], item[0])
        )
    ]
    return [
        Block("Servers that passed through Keiko", [servers], _passed_line),
        Block("Joined, left and turned on, by month", months, _month_line),
        Block("Features turned on", features, _turned_on_line),
    ]


def daily_counts_pipeline() -> Pipeline:
    """Every month of Keiko's own counts by day, oldest first."""
    return [
        {"$match": {"_id": {"$gte": "day:", "$lt": "day;"}}},
        {"$sort": {"_id": 1}},
    ]


def presence_pipeline() -> Pipeline:
    """How many servers Keiko recorded, the ones it is in apart."""
    return [{"$group": {"_id": "$state.present", "servers": {"$sum": 1}}}]


def _summed(months: list[Row], metric: str) -> int:
    return sum(day.get(metric, 0) for month in months for day in _days(month))


def _days(month: Row) -> list[dict[str, int]]:
    return list((month.get("days") or {}).values())


def _turned_on(months: list[Row]) -> Counter[str]:
    found: Counter[str] = Counter()
    prefix = metric_key(ENABLED, None) + "|"
    for month in months:
        for day in _days(month):
            for metric, times in day.items():
                if metric.startswith(prefix):
                    found[metric.removeprefix(prefix)] += times
    return found


def _passed_line(row: Row) -> str:
    return f"{plural(row['servers'], 'server')}: {row['in']} now, {row['left']} left"


def _month_line(row: Row) -> str:
    return (
        f"{row['month']}  {row['joined']} joined, {row['left']} left, "
        f"{plural(row['turned_on'], 'feature')} turned on"
    )


def _turned_on_line(row: Row) -> str:
    return f"{row['feature']}  {plural(row['turned_on'], 'time')}"


async def features_on(reader: Reader, ask: Ask) -> list[Block]:
    """The servers with the most features of a kind on now: a category of /setup, a
    feature's key, or every feature."""
    found: dict[str, list[str]] = {}
    for key in kind_keys(ask.kind):
        for guild_id in await reader.enabled_guild_ids(key):
            found.setdefault(guild_id, []).append(key)

    ranked = sorted(found.items(), key=lambda item: (-len(item[1]), item[0]))
    rows = [
        {"guild_id": guild_id, "on": len(keys), "features": keys}
        for guild_id, keys in ranked[: ask.top]
    ]
    title = f"Servers by features on now ({ask.kind or 'every feature'})"
    return [Block(title, rows, _features_line)]


def kind_keys(kind: str | None) -> list[str]:
    """The features of `kind`: a parent group's, the one feature it names, or every
    feature /setup offers."""
    features = setup_features()
    if kind is None:
        return [feature.key for feature in features]

    if kind in PARENT_GROUPS:
        return [feature.key for feature in features if feature.category == kind]

    if kind in {feature.key for feature in features}:
        return [kind]

    raise Refused(
        f"--kind {kind!r} is no category ({', '.join(PARENT_GROUPS)}) and no feature "
        f"({', '.join(feature.key for feature in features)})"
    )


def _features_line(row: Row) -> str:
    return f"{row['guild_id']}  {row['on']} on: {', '.join(row['features'])}"


async def most_changes(reader: Reader, ask: Ask) -> list[Block]:
    """The servers whose people changed Keiko the most: features turned on, off,
    paused and resumed, settings edited, items added and removed."""
    pipeline = changes_pipeline(ask.since, ask.top, reader.servers())
    rows = await reader.aggregate("events.changes", pipeline)
    ranked = [{"guild_id": row["_id"], "changes": row["count"]} for row in rows]
    return [Block("Servers by changes people made", ranked, _changes_line)]


def changes_pipeline(
    since: datetime | None, top: int, servers: dict[str, Any]
) -> Pipeline:
    """The servers ranked by the changes a person made in them since `since`; the
    bot's own (a pause when Keiko leaves) never count."""
    query = {
        **selection(types=people_changes(), since=since),
        "actor.kind": "user",
        "guild_id": servers,
    }
    return grouped(query, "guild_id", top)


def people_changes() -> list[str]:
    """The changes a person makes in a server, as the catalog declares them."""
    return sorted(
        name
        for name, declared in events_catalog().items()
        if declared.collection == "changes"
        and declared.actor == "user"
        and declared.scope != "keiko"
    )


def _changes_line(row: Row) -> str:
    return f"{row['guild_id']}  {plural(row['changes'], 'change')}"


async def first_feature(reader: Reader, ask: Ask) -> list[Block]:
    """The servers that turned a feature on soonest after Keiko first joined them,
    and apart those that joined and turned none on."""
    pipeline = first_feature_pipeline(ask.since, reader.servers())
    rows = await reader.aggregate("events.changes", pipeline)
    timed = [row for row in rows if row.get("took_ms") is not None]
    waiting = sorted(
        (row for row in rows if row.get("took_ms") is None),
        key=lambda row: (row["joined_at"], row["guild_id"]),
        reverse=True,
    )
    return [
        Block(
            "Servers by time from joining to the first feature on",
            timed[: ask.top],
            _first_line,
        ),
        Block(
            f"Joined and turned no feature on ({len(waiting)})",
            waiting[: ask.top],
            _waiting_line,
        ),
    ]


def first_feature_pipeline(since: datetime | None, servers: dict[str, Any]) -> Pipeline:
    """Each server's first join since `since` and its first feature turned on after
    it, soonest first; a server with none has no `took_ms`."""
    first = {
        "$filter": {
            "input": "$changes",
            "cond": {
                "$and": [
                    {"$eq": ["$$this.type", ENABLED]},
                    {"$gte": ["$$this.ts", "$joined_at"]},
                ]
            },
        }
    }
    joined_at = {"$cond": [{"$eq": ["$type", JOINED]}, "$ts", None]}
    return [
        {"$match": {"type": {"$in": [JOINED, ENABLED]}, "guild_id": servers}},
        {"$sort": {"ts": 1}},
        {
            "$group": {
                "_id": "$guild_id",
                "joined_at": {"$min": joined_at},
                "changes": {"$push": {"type": "$type", "ts": "$ts", "cog": "$cog"}},
            }
        },
        {"$match": {"joined_at": {"$gte": since} if since else {"$ne": None}}},
        {"$set": {"first": {"$first": first}}},
        {
            "$project": {
                "_id": 0,
                "guild_id": "$_id",
                "joined_at": 1,
                "feature": "$first.cog",
                "enabled_at": "$first.ts",
                "took_ms": {"$subtract": ["$first.ts", "$joined_at"]},
            }
        },
        {"$sort": {"took_ms": 1, "guild_id": 1}},
    ]


def _first_line(row: Row) -> str:
    return (
        f"{row['guild_id']}  {took(row['took_ms'])} after joining: {row['feature']}"
        f" (joined {stamp(row['joined_at'])})"
    )


def _waiting_line(row: Row) -> str:
    return f"{row['guild_id']}  joined {stamp(row['joined_at'])}"


async def left_after_failure(reader: Reader, ask: Ask) -> list[Block]:
    """The servers Keiko left within `within_days` of a run that failed there: the
    run log since it exists, `command.failed` for the 90 days before."""
    pipeline = left_after_failure_pipeline(
        ask.since, ask.top, reader.servers(), ask.within_days
    )
    rows = [
        failure_row(row) for row in await reader.aggregate("events.changes", pipeline)
    ]
    title = f"Servers that left within {plural(ask.within_days, 'day')} of a failed run"
    return [Block(title, rows, _failure_line)]


def left_after_failure_pipeline(
    since: datetime | None, top: int, servers: dict[str, Any], within_days: int
) -> Pipeline:
    """Each removal since `since`, newest first, with the failed runs and the
    `command.failed` of that server in the `within_days` before it, kept when it had
    one."""
    removals = {**selection(types=[REMOVED], since=since), "guild_id": servers}
    window = within_days * 86_400_000
    return [
        {"$match": removals},
        _failed_before("commands", {"props.outcome": "failed"}, window, "runs"),
        _failed_before("interactions", {"type": FAILED}, window, "failures"),
        {
            "$match": {
                "$or": [
                    {"runs.0": {"$exists": True}},
                    {"failures.0": {"$exists": True}},
                ]
            }
        },
        {"$sort": {"ts": -1, "guild_id": 1}},
        {"$limit": top},
        {
            "$project": {
                "_id": 0,
                "guild_id": 1,
                "left_at": "$ts",
                "runs": 1,
                "failures": 1,
            }
        },
    ]


def _failed_before(
    collection: str, failed: dict[str, Any], window: int, name: str
) -> dict[str, Any]:
    within = [
        {"$eq": ["$guild_id", "$$guild"]},
        {"$lte": ["$ts", "$$left"]},
        {"$gte": ["$ts", {"$subtract": ["$$left", window]}]},
    ]
    return {
        "$lookup": {
            "from": collection,
            "let": {"guild": "$guild_id", "left": "$ts"},
            "pipeline": [
                {"$match": {**failed, "$expr": {"$and": within}}},
                {"$sort": {"ts": -1}},
                {
                    "$project": {
                        "_id": 0,
                        "ts": 1,
                        "cog": 1,
                        "command": "$props.command",
                        "error_type": "$props.error_type",
                    }
                },
            ],
            "as": name,
        }
    }


def failure_row(row: Row) -> Row:
    """A removal after a failure, as the answer reads it: its newest failure, how many
    there were, and which collection answered."""
    newest = (row["runs"] or row["failures"])[0]
    return {
        "guild_id": row["guild_id"],
        "left_at": row["left_at"],
        "failed_at": newest["ts"],
        "what": newest.get("command") or newest.get("cog"),
        "error_type": newest.get("error_type"),
        "failed_runs": len(row["runs"]),
        "failed_commands": len(row["failures"]),
        "source": "events.commands" if row["runs"] else "command.failed",
    }


def _failure_line(row: Row) -> str:
    gap = took(milliseconds(row["left_at"] - row["failed_at"]))
    return (
        f"{row['guild_id']}  left {stamp(row['left_at'])}, {gap} after {row['what']}"
        f" failed with {row['error_type']} (from {row['source']})"
    )


async def left_without_runs(reader: Reader, ask: Ask) -> list[Block]:
    """The servers Keiko left with nothing run while it was there: the run log for a
    stay it covers, the removal's snapshot and `command.invoked` for one before."""
    first_run = await first_run_at(reader)
    pipeline = left_without_runs_pipeline(
        ask.since, ask.top, reader.servers(), first_run
    )
    rows = await reader.aggregate("events.changes", pipeline)
    for row in rows:
        covered = row.pop("covered")
        row["source"] = "events.commands" if covered else "snapshot and command.invoked"
    return [Block("Servers that left without running anything", rows, _silent_line)]


async def first_run_at(reader: Reader) -> datetime | None:
    """When Keiko recorded its first run, the moment the run log starts to answer."""
    rows = await reader.aggregate("events.commands", first_run_pipeline())
    return rows[0]["ts"] if rows else None


def first_run_pipeline() -> Pipeline:
    """The oldest run of any server."""
    return [{"$sort": {"ts": 1}}, {"$limit": 1}, {"$project": {"_id": 0, "ts": 1}}]


def left_without_runs_pipeline(
    since: datetime | None,
    top: int,
    servers: dict[str, Any],
    first_run: datetime | None,
) -> Pipeline:
    """Each removal since `since`, newest first, kept when nothing ran from the join
    before it to it: no run at all, and for a stay that began before `first_run` no
    setup in its snapshot and no `command.invoked` either."""
    removals = {**selection(types=[REMOVED], since=since), "guild_id": servers}
    covered = (
        {"$and": [{"$ne": ["$joined_at", None]}, {"$gte": ["$joined_at", first_run]}]}
        if first_run
        else {"$literal": False}
    )
    before = {"$in": [0, None]}
    return [
        {"$match": removals},
        _last_join(),
        {"$set": {"joined_at": {"$first": "$joins.ts"}}},
        _during_stay("commands", {}, "runs"),
        _during_stay("interactions", {"type": INVOKED}, "invoked"),
        {"$set": {"covered": covered}},
        {
            "$match": {
                "runs": {"$size": 0},
                "$or": [
                    {"covered": True},
                    {
                        "invoked": {"$size": 0},
                        "props.setups_completed": before,
                        "props.setups_discarded": before,
                    },
                ],
            }
        },
        {"$sort": {"ts": -1, "guild_id": 1}},
        {"$limit": top},
        {
            "$project": {
                "_id": 0,
                "guild_id": 1,
                "joined_at": 1,
                "left_at": "$ts",
                "covered": 1,
            }
        },
    ]


def _last_join() -> dict[str, Any]:
    before = [{"$eq": ["$guild_id", "$$guild"]}, {"$lte": ["$ts", "$$left"]}]
    return {
        "$lookup": {
            "from": "changes",
            "let": {"guild": "$guild_id", "left": "$ts"},
            "pipeline": [
                {"$match": {"type": JOINED, "$expr": {"$and": before}}},
                {"$sort": {"ts": -1}},
                {"$limit": 1},
                {"$project": {"_id": 0, "ts": 1}},
            ],
            "as": "joins",
        }
    }


def _during_stay(collection: str, kept: dict[str, Any], name: str) -> dict[str, Any]:
    stay = [
        {"$eq": ["$guild_id", "$$guild"]},
        {"$lte": ["$ts", "$$left"]},
        {"$gte": ["$ts", "$$joined"]},
    ]
    return {
        "$lookup": {
            "from": collection,
            "let": {
                "guild": "$guild_id",
                "left": "$ts",
                "joined": {"$ifNull": ["$joined_at", NO_JOIN]},
            },
            "pipeline": [
                {"$match": {**kept, "$expr": {"$and": stay}}},
                {"$limit": 1},
                {"$project": {"_id": 0, "ts": 1}},
            ],
            "as": name,
        }
    }


def _silent_line(row: Row) -> str:
    joined = row.get("joined_at")
    stay = (
        f"after {took(milliseconds(row['left_at'] - joined))}"
        if joined
        else "join not recorded"
    )
    left = stamp(row["left_at"])
    return f"{row['guild_id']}  left {left}, {stay} (from {row['source']})"


async def entry_points(reader: Reader, ask: Ask) -> list[Block]:
    """The runs by where they started, a slash command or each button, and the
    opening events of before the run log, where `help_button` covers both help
    buttons."""
    first_run = await first_run_at(reader)
    pipeline = entry_points_pipeline(ask.since, ask.top, reader.servers(), ask.command)
    runs = await reader.aggregate("events.commands", pipeline)
    blocks = [Block("Runs by where they started", runs, _entry_line)]
    if first_run is not None and ask.since is not None and ask.since >= first_run:
        return blocks

    before = opened_pipeline(
        ask.since, first_run, ask.top, reader.servers(), ask.command
    )
    opened = await reader.aggregate("events.interactions", before)
    until = f"before {stamp(first_run)}" if first_run else "no run recorded yet"
    blocks.append(Block(f"Opened before the run log ({until})", opened, _opened_line))
    return blocks


def entry_points_pipeline(
    since: datetime | None,
    top: int,
    servers: dict[str, Any],
    command: str | None,
) -> Pipeline:
    """The runs since `since`, of `command` when given, counted by where they started
    and in how many servers."""
    runs = {**selection(since=since), "guild_id": servers, **named(command)}
    return [
        {"$match": runs},
        {
            "$group": {
                "_id": {"source": "$props.source", "action": "$props.action"},
                "runs": {"$sum": 1},
                "servers": {"$addToSet": "$guild_id"},
            }
        },
        {
            "$project": {
                "_id": 0,
                "source": "$_id.source",
                "action": "$_id.action",
                "runs": 1,
                "servers": {"$size": "$servers"},
            }
        },
        {"$sort": {"runs": -1, "source": 1, "action": 1}},
        {"$limit": top},
    ]


def opened_pipeline(
    since: datetime | None,
    until: datetime | None,
    top: int,
    servers: dict[str, Any],
    command: str | None,
) -> Pipeline:
    """The commands invoked and the setups and panels opened from `since` up to
    `until`, counted by event and where they started."""
    window = {
        **({"$gte": since} if since else {}),
        **({"$lt": until} if until else {}),
    }
    opened = {
        "type": {"$in": [INVOKED, *OPENED]},
        "guild_id": servers,
        **({"ts": window} if window else {}),
        **named(command),
    }
    return [
        {"$match": opened},
        {
            "$group": {
                "_id": {"type": "$type", "source": "$props.source"},
                "events": {"$sum": 1},
                "servers": {"$addToSet": "$guild_id"},
            }
        },
        {
            "$project": {
                "_id": 0,
                "type": "$_id.type",
                "source": "$_id.source",
                "events": 1,
                "servers": {"$size": "$servers"},
            }
        },
        {"$sort": {"events": -1, "type": 1, "source": 1}},
        {"$limit": top},
    ]


def named(command: str | None) -> dict[str, Any]:
    """The filter of the runs of `command`: its English path (`/help`), the feature a
    session or a failure names, or the routed action."""
    if not command:
        return {}

    return {
        "$or": [
            {"props.command": command},
            {"cog": command},
            {"props.action": command},
        ]
    }


def _entry_line(row: Row) -> str:
    action = f" {row['action']}" if row.get("action") else ""
    return (
        f"{row['source']}{action}  {plural(row['runs'], 'run')}"
        f" in {plural(row['servers'], 'server')}"
    )


def _opened_line(row: Row) -> str:
    return (
        f"{row['type']} from {row['source']}  {plural(row['events'], 'event')}"
        f" in {plural(row['servers'], 'server')}"
    )


async def stops(reader: Reader, ask: Ask) -> list[Block]:
    """The runs that did not finish, by why and where they stopped, with the refusal
    seen most and the median time on the step; the values Keiko refused only when
    asked, and only from `events.interactions`."""
    pipeline = stops_pipeline(ask.since, ask.top, reader.servers(), ask.feature)
    rows = [
        stop_row(row) for row in await reader.aggregate("events.commands", pipeline)
    ]
    blocks = [Block("Runs that did not finish, by reason and step", rows, _stop_line)]
    if not ask.tried:
        return blocks

    refused = tried_pipeline(ask.since, ask.top, reader.servers(), ask.feature)
    tried = await reader.aggregate("events.interactions", refused)
    title = "Values Keiko refused (private: never copy them out of this answer)"
    blocks.append(Block(title, [tried_row(row) for row in tried], _tried_line))
    return blocks


def stops_pipeline(
    since: datetime | None,
    top: int,
    servers: dict[str, Any],
    feature: str | None,
) -> Pipeline:
    """The runs since `since` that carry a reason, of `feature` when given, grouped
    by the reason, the run's name and the step it stopped on."""
    runs = {
        **selection(cog=feature, since=since),
        "guild_id": servers,
        "props.reason": {"$ne": None},
    }
    by_name = {
        "$cond": [
            {"$in": ["$props.kind", list(SESSIONS)]},
            "$cog",
            {"$ifNull": ["$props.command", {"$ifNull": ["$props.action", "$cog"]}]},
        ]
    }
    return [
        {"$match": runs},
        {
            "$group": {
                "_id": {
                    "reason": "$props.reason",
                    "name": by_name,
                    "step_key": "$props.step_key",
                    "step_index": "$props.step_index",
                    "steps_total": "$props.steps_total",
                },
                "runs": {"$sum": 1},
                "servers": {"$addToSet": "$guild_id"},
                "refusals": {"$push": "$props.last_refusal"},
                "ms_on_step": {"$push": "$props.ms_on_step"},
            }
        },
        {"$sort": {"runs": -1, "_id.reason": 1, "_id.name": 1, "_id.step_index": 1}},
        {"$limit": top},
    ]


def stop_row(row: Row) -> Row:
    """One group of stops as the answer reads it: the refusal seen most and the
    median time on the step, among the runs that recorded them."""
    refusals = Counter(key for key in row["refusals"] if key)
    timed = [spent for spent in row["ms_on_step"] if spent is not None]
    last, times = refusals.most_common(1)[0] if refusals else (None, 0)
    return {
        **row["_id"],
        "runs": row["runs"],
        "servers": len(row["servers"]),
        "last_refusal": last,
        "last_refusal_runs": times,
        "median_ms_on_step": int(median(timed)) if timed else None,
    }


def _stop_line(row: Row) -> str:
    place = ""
    if row.get("step_key"):
        place = f" at {row['step_key']}"
    if row.get("step_index") is not None and row.get("steps_total"):
        place += f" ({row['step_index'] + 1} of {row['steps_total']})"
    seen = plural(row["last_refusal_runs"], "run")
    refusal = (
        f", last refusal {row['last_refusal']} in {seen}"
        if row.get("last_refusal")
        else ""
    )
    spent = (
        f", median {took(row['median_ms_on_step'])} on the step"
        if row.get("median_ms_on_step") is not None
        else ""
    )
    return (
        f"{row['reason']}  {row['name']}{place}  {plural(row['runs'], 'run')} in"
        f" {plural(row['servers'], 'server')}{refusal}{spent}"
    )


def tried_pipeline(
    since: datetime | None,
    top: int,
    servers: dict[str, Any],
    feature: str | None,
) -> Pipeline:
    """The values Keiko refused since `since`, of `feature` when given, counted by
    the step and the error that refused them."""
    refusals = {
        **selection(cog=feature, types=[REFUSED], since=since),
        "guild_id": servers,
        "props.tried": {"$nin": [None, ""]},
    }
    return [
        {"$match": refusals},
        {
            "$group": {
                "_id": {
                    "feature": "$cog",
                    "step_key": "$props.step_key",
                    "error_key": "$props.error_key",
                    "tried": "$props.tried",
                },
                "times": {"$sum": 1},
            }
        },
        {"$sort": {"times": -1, "_id.feature": 1, "_id.step_key": 1, "_id.tried": 1}},
        {"$limit": top},
    ]


def tried_row(row: Row) -> Row:
    """A value Keiko refused, the step and the error that refused it, how often."""
    return {**row["_id"], "times": row["times"]}


def _tried_line(row: Row) -> str:
    return (
        f"{row['feature']} {row['step_key']}  {row['error_key']}: {row['tried']!r}"
        f" {plural(row['times'], 'time')}"
    )


def took(spent: float) -> str:
    """A span of milliseconds as an answer says it: seconds, then minutes, hours under
    two days, days."""
    seconds = int(spent // 1000)
    if seconds < 60:
        return f"{seconds}s"

    if seconds < 3600:
        return f"{seconds // 60}m"

    if seconds < 2 * 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def milliseconds(span: timedelta) -> float:
    """A span in milliseconds."""
    return span.total_seconds() * 1000


def stamp(moment: datetime) -> str:
    """A moment as an answer writes it, in UTC to the minute."""
    return moment.strftime("%Y-%m-%d %H:%M")


def plural(count: int, noun: str) -> str:
    """`count` and its noun, `1 run`, `2 runs`."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


@dataclass(frozen=True)
class Option:
    """An option one question reads beyond the window and the number of rows."""

    flag: str
    help: str
    switch: bool = False
    default: Any = None


@dataclass(frozen=True)
class Question:
    """One named question: what it answers, its own options and the read that
    answers it."""

    name: str
    asks: str
    answer: Callable[[Reader, Ask], Awaitable[list[Block]]]
    options: tuple[Option, ...] = ()


QUESTIONS = {
    question.name: question
    for question in (
        Question(
            "totals",
            "servers that passed, joined and left, features turned on, all time",
            totals,
        ),
        Question(
            "features-on",
            "servers with the most features of a kind on now",
            features_on,
            (Option("--kind", "a /setup category or a feature key; every feature"),),
        ),
        Question("most-changes", "servers with the most changes", most_changes),
        Question(
            "first-feature",
            "time from joining to the first feature turned on",
            first_feature,
        ),
        Question(
            "left-after-failure",
            "servers that left within N days after a failed run",
            left_after_failure,
            (Option("--within", "days before leaving, 7d by default", default="7d"),),
        ),
        Question(
            "left-without-runs",
            "servers that left without running anything",
            left_without_runs,
        ),
        Question(
            "entry-points",
            "runs by where they started: slash, each button",
            entry_points,
            (
                Option(
                    "--command", "one command's runs: /help, a feature key, an action"
                ),
            ),
        ),
        Question(
            "stops",
            "where and why runs stopped, by reason and step",
            stops,
            (
                Option("--feature", "one feature's runs"),
                Option(
                    "--tried",
                    "also the values Keiko refused (private, 90 days)",
                    switch=True,
                ),
            ),
        ),
    )
}
"""Every question the tool answers, by the name it is asked by."""
