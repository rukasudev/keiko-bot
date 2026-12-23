"""`python -m scripts.keiko data` answers the maintainer's analysis questions from what
Keiko recorded.

Over a throwaway replica set where nine servers' stories were recorded through the
analytics writer, each question returns exactly the servers its story says, in order
and with its counts, never the operator's own server, but in the totals, which name
none. Without Mongo:
every query a question sends only reads, production is refused without the
maintainer's OK and read only from its own URL, and the data dictionary of the
`keiko-data` skill names every collection and every value an answer is read by.
"""

import asyncio
import json
import os
import re
import sys
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import pytest
from pymongo import AsyncMongoClient

from app.core import analytics
from app.core.analytics import events_catalog, sources_catalog
from app.core.log_cards import RUN_TITLES
from app.data import Data, build, install
from tests.generators.events import record_event
from tests.helpers.migrations import migrate, throwaway_mongo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.keiko.data import cli  # noqa: E402
from scripts.keiko.data.questions import (  # noqa: E402
    QUESTIONS,
    TYPES_READ,
    Ask,
    Reader,
    Refused,
    writing_stages,
)

DEV = "mongodb://dev.example:27017"
PROD = "mongodb+srv://reader@cluster.example.mongodb.net"
SKILL = ROOT / ".claude" / "skills" / "keiko-data" / "SKILL.md"
ANALYTICS_DOC = ROOT / "docs" / "analytics.md"


class Recorded:
    """A Mongo that holds nothing and keeps every pipeline a question sends it."""

    def __init__(self) -> None:
        self.pipelines: list[tuple[str, list]] = []

    def __getitem__(self, database: str) -> "RecordedDatabase":
        return RecordedDatabase(self, database)

    async def close(self) -> None:
        return None


class RecordedDatabase:
    """One database of `Recorded`."""

    def __init__(self, client: Recorded, name: str) -> None:
        self.client = client
        self.name = name

    def __getitem__(self, collection: str) -> "RecordedCollection":
        return RecordedCollection(self.client, f"{self.name}.{collection}")


class RecordedCollection:
    """A collection of `Recorded`: an aggregation is kept, every read finds nothing."""

    def __init__(self, client: Recorded, name: str) -> None:
        self.client = client
        self.name = name

    async def aggregate(self, pipeline: list) -> "Nothing":
        self.client.pipelines.append((self.name, pipeline))
        return Nothing()

    def find(self, query: dict, projection: dict | None = None) -> "Nothing":
        return Nothing()

    async def find_one(self, query: dict, projection: dict | None = None) -> None:
        return None


class Nothing:
    """No document, however a repository reads it."""

    def sort(self, *order: object) -> "Nothing":
        return self

    def limit(self, count: int) -> "Nothing":
        return self

    async def to_list(self, length: int | None = None) -> list:
        return []

    def __aiter__(self) -> "Nothing":
        return self

    async def __anext__(self) -> dict:
        raise StopAsyncIteration


@pytest.mark.unit
@pytest.mark.parametrize("name", list(QUESTIONS))
async def test_a_question_only_reads(name):
    client = Recorded()
    reader = await Reader.over(build(client))
    ask = Ask(
        since=datetime(2026, 1, 1, tzinfo=timezone.utc),
        command="/help",
        feature="block_links",
        tried=True,
    )

    await QUESTIONS[name].answer(reader, ask)

    assert reader.read, "a question names what it read"
    assert [
        collection
        for collection, pipeline in client.pipelines
        if writing_stages(pipeline)
    ] == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "pipeline",
    [
        [{"$match": {}}, {"$out": "copy"}],
        [{"$lookup": {"from": "runs", "pipeline": [{"$merge": "x"}], "as": "y"}}],
    ],
    ids=["out", "merge inside a lookup"],
)
async def test_a_stage_that_writes_is_refused_before_it_is_sent(pipeline):
    client = Recorded()
    reader = await Reader.over(build(client))

    with pytest.raises(Refused):
        await reader.aggregate("events.commands", pipeline)

    assert client.pipelines == []


@pytest.mark.unit
async def test_a_shown_query_is_printed_before_it_is_sent():
    client = Recorded()
    sent_before: list[int] = []
    reader = await Reader.over(
        build(client), lambda _query: sent_before.append(len(client.pipelines))
    )

    await QUESTIONS["entry-points"].answer(reader, Ask())

    assert sent_before == [0, 1, 2]


@pytest.mark.unit
def test_the_development_database_is_read_unless_production_is_named():
    args = cli.build_parser().parse_args(["stops"])

    assert args.db == "dev"
    assert cli.mongo_url("dev", {"MONGO_URL": DEV, "MONGO_URL_PROD": PROD}) == DEV


@pytest.mark.unit
def test_production_is_refused_without_the_maintainers_ok(capsys):
    environ = {"MONGO_URL": DEV, "MONGO_URL_PROD": PROD}

    assert cli.main(["stops", "--db", "prod"], environ=environ) == 2
    assert "--maintainer-ok" in capsys.readouterr().err


@pytest.mark.unit
@pytest.mark.parametrize(
    "environ",
    [{"MONGO_URL": DEV}, {"MONGO_URL_PROD": "mongodb://localhost:27017"}],
    ids=["only the development url", "a local url"],
)
def test_production_is_read_only_from_its_own_url(environ):
    with pytest.raises(Refused):
        cli.mongo_url("prod", environ)

    assert cli.mongo_url("prod", {"MONGO_URL": DEV, "MONGO_URL_PROD": PROD}) == PROD


@pytest.mark.unit
def test_every_event_a_question_reads_is_declared():
    assert set(TYPES_READ) - set(events_catalog()) == set()


def dictionary() -> str:
    """The data dictionary of the keiko-data skill, from its heading on."""
    text = SKILL.read_text(encoding="utf-8")
    return text[text.index("## The data dictionary") :]


@pytest.mark.unit
def test_the_dictionary_describes_every_collection_an_analysis_reads():
    stored = {
        field.name.replace("_", ".", 1)
        for field in fields(Data)
        if field.name.split("_")[0] in ("events", "analytics", "traces")
    }
    described = set(re.findall(r"^### `([\w.]+)`", dictionary(), re.MULTILINE))

    read = stored | {"guild.settings", "guild.cogs", "keiko.subscriptions"}

    assert read - described == set()


def documented_reasons() -> set[str]:
    """The reasons `docs/analytics.md` gives for a run that did not finish."""
    text = ANALYTICS_DOC.read_text(encoding="utf-8")
    start = text.index("- `reason`, for a run that did not finish:")
    listed = text[start : text.index("\n- ", start)]
    return set(re.findall(r"`(\w+)` \(", listed))


@pytest.mark.unit
def test_the_dictionary_names_every_value_an_answer_is_read_by():
    named = set(re.findall(r"`([\w.]+)`", dictionary()))
    private = {
        prop
        for declared in events_catalog().values()
        for prop in declared.private_props
    }
    reasons = documented_reasons()

    assert reasons, "docs/analytics.md lists the reasons of a run"
    assert {*sources_catalog(), *RUN_TITLES, *reasons, *private} - named == set()


NOW = datetime.now(timezone.utc).replace(microsecond=0)
MEMBER = "700"
KEIKO = "800"
OPERATOR = "900"
FAST = "101"
NOTIFIED = "102"
BUSY = "103"
FAILED = "104"
SILENT = "105"
LATE_FAILED = "106"
EARLY_FAILED = "107"
EARLY_SILENT = "108"
FAILING = "/notifications twitch"


def ago(**span: int) -> datetime:
    """The moment `span` before the stories' now."""
    return NOW - timedelta(**span)


def joined(guild_id: str) -> partial:
    return partial(record_event, "guild.joined", guild_id=guild_id, returning=False)


def removed(guild_id: str) -> partial:
    return partial(
        record_event,
        "guild.removed",
        guild_id=guild_id,
        setups_completed=0,
        setups_discarded=0,
    )


def turned_on(guild_id: str, feature: str) -> partial:
    return partial(
        record_event,
        "feature.enabled",
        guild_id=guild_id,
        user_id=MEMBER,
        feature=feature,
        source="slash",
    )


def changed(guild_id: str, feature: str, event: str = "config.changed") -> partial:
    return partial(
        record_event,
        event,
        guild_id=guild_id,
        user_id=MEMBER,
        feature=feature,
        source="manager",
    )


def ran(guild_id: str, feature: str | None = None, **props: object) -> partial:
    return partial(
        record_event,
        "command.finished",
        guild_id=guild_id,
        user_id=MEMBER,
        feature=feature,
        **props,
    )


def failed_run(guild_id: str) -> partial:
    return ran(
        guild_id,
        kind="slash",
        command=FAILING,
        source="slash",
        outcome="failed",
        reason="failed",
        error_type="NotFound",
    )


def stopped(guild_id: str, source: str, reason: str, step: str, index: int, **props):
    return ran(
        guild_id,
        "block_links",
        kind="setup",
        source=source,
        outcome="given_up",
        reason=reason,
        step_key=step,
        step_index=index,
        steps_total=4,
        **props,
    )


def refused(guild_id: str, attempt: int, tried: str) -> partial:
    return partial(
        record_event,
        "setup.validation_failed",
        guild_id=guild_id,
        user_id=MEMBER,
        feature="block_links",
        step_key="custom_link",
        validation="link",
        error_key="link-not-recognized",
        attempt_n=attempt,
        tried=tried,
    )


def paused_by_keiko(guild_id: str, feature: str) -> partial:
    return partial(
        analytics.record,
        "feature.paused",
        guild_id=guild_id,
        cog=feature,
        actor=analytics.actor("bot", KEIKO),
        props={"source": "internal"},
    )


STORIES = [
    (ago(days=70), joined(EARLY_SILENT)),
    (ago(days=65), removed(EARLY_SILENT)),
    (ago(days=60), joined(LATE_FAILED)),
    (ago(days=59), joined(EARLY_FAILED)),
    (
        ago(days=58),
        partial(
            record_event,
            "command.invoked",
            guild_id=EARLY_FAILED,
            user_id=MEMBER,
            command=FAILING,
            source="slash",
        ),
    ),
    (
        ago(days=58),
        partial(
            record_event,
            "command.failed",
            guild_id=EARLY_FAILED,
            user_id=MEMBER,
            command=FAILING,
            error_type="NotFound",
        ),
    ),
    (ago(days=57), removed(EARLY_FAILED)),
    (ago(days=50), failed_run(LATE_FAILED)),
    (ago(days=40), removed(LATE_FAILED)),
    (ago(days=45), joined(OPERATOR)),
    (ago(days=45, seconds=-1), turned_on(OPERATOR, "welcome_messages")),
    *[(ago(days=44), changed(OPERATOR, "welcome_messages")) for _ in range(10)],
    *[
        (ago(days=44), ran(OPERATOR, kind="slash", command="/help", outcome="ran"))
        for _ in range(3)
    ],
    (ago(days=44), stopped(OPERATOR, "slash", "idle", "review", 3)),
    (ago(days=40), joined(FAST)),
    (ago(days=40, minutes=-2), turned_on(FAST, "welcome_messages")),
    (
        ago(days=39),
        ran(FAST, kind="slash", command="/help", source="slash", outcome="ran"),
    ),
    (
        ago(days=39),
        ran(
            FAST,
            "reminders_birthday",
            kind="setup",
            source="greeting_button",
            outcome="turned_on",
        ),
    ),
    (ago(days=38), changed(FAST, "welcome_messages")),
    (ago(days=30), joined(NOTIFIED)),
    (ago(days=27), turned_on(NOTIFIED, "notifications_twitch")),
    (ago(days=27, minutes=-1), turned_on(NOTIFIED, "notifications_kick")),
    (ago(days=27, minutes=-2), turned_on(NOTIFIED, "notifications_youtube_video")),
    (
        ago(days=26),
        ran(
            NOTIFIED,
            kind="action",
            source="message_action",
            action="report_problem",
            outcome="ran",
        ),
    ),
    (ago(days=20), joined(BUSY)),
    (ago(days=20, hours=-1), turned_on(BUSY, "block_links")),
    *[(ago(days=19), changed(BUSY, "block_links")) for _ in range(5)],
    (ago(days=18), changed(BUSY, "block_links", "feature.item_added")),
    (
        ago(days=17),
        stopped(BUSY, "setup_dashboard", "idle", "review", 3, ms_on_step=1_800_000),
    ),
    (ago(days=16), stopped(BUSY, "slash", "restart", "match_type", 1, ms_on_step=5000)),
    (ago(days=15, minutes=1), refused(BUSY, 1, "twitch tv")),
    (ago(days=15, minutes=1), refused(BUSY, 2, "www twitch")),
    (
        ago(days=15),
        stopped(
            BUSY,
            "slash",
            "refused",
            "custom_link",
            2,
            ms_on_step=40_000,
            refusals=2,
            last_refusal="link-not-recognized",
            last_refusal_field="custom_link",
        ),
    ),
    (ago(days=15), joined(FAILED)),
    (ago(days=15, minutes=-10), turned_on(FAILED, "notifications_twitch")),
    (ago(days=10), failed_run(FAILED)),
    (ago(days=8), paused_by_keiko(FAILED, "notifications_twitch")),
    (ago(days=8), removed(FAILED)),
    (ago(days=12), joined(SILENT)),
    (ago(days=11), removed(SILENT)),
]
"""Nine servers' stories, each moment with what was recorded then."""

FEATURES = [
    (NOTIFIED, "notifications_twitch", True),
    (NOTIFIED, "notifications_kick", True),
    (NOTIFIED, "notifications_youtube_video", True),
    (FAST, "welcome_messages", True),
    (FAST, "reminders_birthday", True),
    (BUSY, "block_links", True),
    (FAILED, "notifications_twitch", False),
    (OPERATOR, "notifications_twitch", True),
    (OPERATOR, "block_links", True),
]
"""The features each server has now, on or paused."""


async def record_stories(url: str, server) -> None:
    """Record every story through the analytics writer, each moved to its moment, and
    save the features and the operator's server through their repositories."""
    store = build(AsyncMongoClient(url, tz_aware=True))
    install(store)
    analytics.reset()
    try:
        await store.keiko_settings.update_operator({"admin_guild_id": int(OPERATOR)})
        for guild_id, feature, enabled in FEATURES:
            await store.guild_cogs.insert_cog_by_guild_id(
                feature, {"guild_id": guild_id, "enabled": enabled}
            )
        for moment, recorded in STORIES:
            await recorded_at(server, moment, recorded)
    finally:
        analytics.reset()
        await store.close()


async def recorded_at(server, moment: datetime, recorded: partial) -> None:
    """Record one event through the analytics writer, then move it to `moment`."""
    mark = datetime.now(timezone.utc)
    recorded()
    await analytics.flush()
    await analytics.written()
    for name in ("changes", "activity", "interactions", "commands"):
        server.events[name].update_many(
            {"ts": {"$gte": mark}}, {"$set": {"ts": moment}}
        )


@pytest.fixture(scope="module")
def stories():
    """The throwaway replica set, migrated, holding the nine stories; its URL."""
    server = throwaway_mongo(__name__)
    try:
        migrate(server, "data/0003")
        url = os.environ["MONGO_TEST_URL"]
        asyncio.run(record_stories(url, server))
        yield url
    finally:
        server.close()


def asked(capsys, url: str, *argv: str) -> dict:
    """The answer `python -m scripts.keiko data <argv> --json` prints over `url`."""
    assert cli.main([*argv, "--json"], environ={"MONGO_URL": url}) == 0
    return json.loads(capsys.readouterr().out)


def block(answer: dict, index: int = 0) -> list[dict]:
    """The rows of one block of an answer."""
    return answer["blocks"][index]["rows"]


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (None, [(NOTIFIED, 3), (FAST, 2), (BUSY, 1)]),
        ("notifications", [(NOTIFIED, 3), (FAST, 1)]),
        ("block_links", [(BUSY, 1)]),
    ],
    ids=["every feature", "a category", "a feature"],
)
def test_the_servers_with_the_most_features_of_a_kind_on(
    stories, capsys, kind, expected
):
    options = ["--kind", kind] if kind else []

    answer = asked(capsys, stories, "features-on", *options)

    assert [(row["guild_id"], row["on"]) for row in block(answer)] == expected


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("since", "expected"),
    [
        ([], [(BUSY, 7), (NOTIFIED, 3), (FAST, 2), (FAILED, 1)]),
        (["--since", "25d"], [(BUSY, 7), (FAILED, 1)]),
    ],
    ids=["all recorded", "the last 25 days"],
)
def test_the_servers_people_changed_the_most(stories, capsys, since, expected):
    answer = asked(capsys, stories, "most-changes", *since)

    assert [(row["guild_id"], row["changes"]) for row in block(answer)] == expected
    assert "events.changes" in answer["read"]


@pytest.mark.mongo
def test_the_servers_that_turned_a_feature_on_soonest_after_joining(stories, capsys):
    answer = asked(capsys, stories, "first-feature")

    assert [
        (row["guild_id"], row["feature"], row["took_ms"]) for row in block(answer)
    ] == [
        (FAST, "welcome_messages", 120_000),
        (FAILED, "notifications_twitch", 600_000),
        (BUSY, "block_links", 3_600_000),
        (NOTIFIED, "notifications_twitch", 259_200_000),
    ]
    assert [row["guild_id"] for row in block(answer, 1)] == [
        SILENT,
        EARLY_FAILED,
        LATE_FAILED,
        EARLY_SILENT,
    ]


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("within", "expected"),
    [
        (
            "7d",
            [(FAILED, "events.commands"), (EARLY_FAILED, "command.failed")],
        ),
        (
            "14d",
            [
                (FAILED, "events.commands"),
                (LATE_FAILED, "events.commands"),
                (EARLY_FAILED, "command.failed"),
            ],
        ),
    ],
)
def test_the_servers_that_left_soon_after_a_failed_run(
    stories, capsys, within, expected
):
    answer = asked(capsys, stories, "left-after-failure", "--within", within)

    assert [(row["guild_id"], row["source"]) for row in block(answer)] == expected
    assert {row["what"] for row in block(answer)} == {FAILING}


@pytest.mark.mongo
def test_the_servers_that_left_without_running_anything(stories, capsys):
    answer = asked(capsys, stories, "left-without-runs")

    assert [(row["guild_id"], row["source"]) for row in block(answer)] == [
        (SILENT, "events.commands"),
        (EARLY_SILENT, "snapshot and command.invoked"),
    ]


@pytest.mark.mongo
@pytest.mark.parametrize(
    ("command", "runs", "opened"),
    [
        (
            [],
            [
                ("slash", None, 5, 4),
                ("greeting_button", None, 1, 1),
                ("message_action", "report_problem", 1, 1),
                ("setup_dashboard", None, 1, 1),
            ],
            [("command.invoked", "slash", 1)],
        ),
        (
            ["--command", "block_links"],
            [("slash", None, 2, 1), ("setup_dashboard", None, 1, 1)],
            [],
        ),
    ],
    ids=["every run", "one feature's runs"],
)
def test_the_runs_by_where_they_started(stories, capsys, command, runs, opened):
    answer = asked(capsys, stories, "entry-points", *command)

    assert [
        (row["source"], row.get("action"), row["runs"], row["servers"])
        for row in block(answer)
    ] == runs
    assert [
        (row["type"], row["source"], row["events"]) for row in block(answer, 1)
    ] == opened


@pytest.mark.mongo
def test_where_and_why_runs_stopped(stories, capsys):
    answer = asked(capsys, stories, "stops")

    rows = block(answer)
    assert [(row["reason"], row["name"], row["runs"]) for row in rows] == [
        ("failed", FAILING, 2),
        ("idle", "block_links", 1),
        ("refused", "block_links", 1),
        ("restart", "block_links", 1),
    ]
    refusal = rows[2]
    assert (refusal["step_key"], refusal["step_index"], refusal["steps_total"]) == (
        "custom_link",
        2,
        4,
    )
    assert refusal["last_refusal"] == "link-not-recognized"
    assert refusal["median_ms_on_step"] == 40_000
    assert len(answer["blocks"]) == 1
    assert "twitch tv" not in json.dumps(answer)


@pytest.mark.mongo
def test_the_values_keiko_refused_only_when_asked(stories, capsys):
    answer = asked(capsys, stories, "stops", "--feature", "block_links", "--tried")

    assert [row["reason"] for row in block(answer)] == ["idle", "refused", "restart"]
    assert [
        (row["step_key"], row["error_key"], row["tried"], row["times"])
        for row in block(answer, 1)
    ] == [
        ("custom_link", "link-not-recognized", "twitch tv", 1),
        ("custom_link", "link-not-recognized", "www twitch", 1),
    ]
    assert "events.interactions (90 days)" in answer["read"]


@pytest.mark.mongo
def test_how_many_joined_left_and_turned_a_feature_on(stories, capsys):
    answer = asked(capsys, stories, "totals")

    months = block(answer, 1)
    assert [
        sum(month[name] for month in months) for name in ("joined", "left", "turned_on")
    ] == [9, 5, 7]
    assert [(row["feature"], row["turned_on"]) for row in block(answer, 2)][:2] == [
        ("notifications_twitch", 2),
        ("welcome_messages", 2),
    ]
    assert "analytics.keiko, " in answer["read"], "kept for good"
