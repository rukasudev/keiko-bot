"""data/0019 counts the past in `analytics.keiko` before any of it is erased.

Guaranteed, so the totals of all time stay once the events and the documents are gone:
every join, leave and feature turned on that an event or a document's date proves is in
its day's count, a day the counter already had is never counted twice, by this run or a
second one, and the other counts stay as they were; a server Keiko left with no date is
dated at the migration, so it keeps its 400 days from there.

The offline runs go through `up` over the project's Mongo fake; the mongo half runs
against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import importlib
from datetime import datetime, timedelta, timezone

import pytest

from tests.generators.events import event
from tests.helpers.migrations import forget_from, migrate, run_offline, throwaway_mongo
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module("app.migrations.data.0019_history_counts")
JOINED = datetime(2025, 3, 4, 10, tzinfo=timezone.utc)
RETURNED = datetime(2026, 1, 9, 22, tzinfo=timezone.utc)
LEFT = datetime(2025, 6, 30, 8, tzinfo=timezone.utc)


def seed(client):
    """Three servers: one whose story the events tell, one whose documents alone keep
    it, and one Keiko left with no date; and a day the counter already had."""
    for name, guild_id, cog, moment in (
        ("guild.joined", "1", None, JOINED),
        ("feature.enabled", "1", "levels", JOINED + timedelta(minutes=5)),
        ("feature.paused", "1", "levels", LEFT),
        ("guild.removed", "1", None, LEFT),
        ("guild.joined", "1", None, RETURNED),
        ("feature.enabled", "1", "levels", RETURNED),
    ):
        client.events.changes.insert_one(
            event(name, guild_id=guild_id, cog=cog, ts=moment)
        )
    client.guild.settings.insert_many(
        [
            {
                "_id": "1",
                "created_at": JOINED + timedelta(seconds=2),
                "state": {"present": True, "joined_at": RETURNED, "left_at": LEFT},
            },
            {
                "_id": "2",
                "created_at": JOINED,
                "state": {"present": False, "joined_at": JOINED, "left_at": LEFT},
            },
            {
                "_id": "3",
                "created_at": JOINED,
                "state": {"present": False, "joined_at": JOINED, "left_at": None},
            },
        ]
    )
    client.guild.cogs.insert_many(
        [
            {
                "_id": "1:levels",
                "guild_id": "1",
                "cog": "levels",
                "created_at": JOINED + timedelta(minutes=5),
            },
            {
                "_id": "2:block_links",
                "guild_id": "2",
                "cog": "block_links",
                "created_at": JOINED,
            },
        ]
    )
    client.analytics.keiko.insert_one(
        {
            "_id": "day:2026-01",
            "month": "2026-01",
            "days": {
                "09": {"guild_joined": 1, "feature_enabled|levels": 2, "help_opened": 7}
            },
        }
    )


def counted(client):
    """Each month's counts by day."""
    return {
        month["month"]: month["days"]
        for month in client.analytics.keiko.find({"_id": {"$gte": "day:"}})
    }


TOTALS = {
    "2025-03": {
        "04": {
            "guild_joined": 3,
            "feature_enabled|levels": 1,
            "feature_enabled|block_links": 1,
        }
    },
    "2025-06": {"30": {"guild_removed": 2}},
    "2026-01": {
        "09": {"guild_joined": 1, "feature_enabled|levels": 2, "help_opened": 7}
    },
}


def test_the_past_is_counted_once_and_a_second_run_adds_nothing_to_it(monkeypatch):
    """The leave the first run dates is of the day it ran: a second run counts it there,
    which the ledger prevents, and leaves every day of the past as it was."""
    runs = run_offline(monkeypatch, MIGRATION)
    client = MockMongoClient()
    seed(client)

    MIGRATION.up(client)

    assert counted(client) == TOTALS
    assert runs[0].counts == {
        "guild_joined": 4,
        "guild_removed": 2,
        "feature_enabled": 3,
        "leaves_dated": 1,
    }

    dated = client.guild.settings.find_one({"_id": "3"})["state"]["left_at"]
    assert datetime.now(timezone.utc) - dated < timedelta(minutes=1)

    MIGRATION.up(client)

    again = counted(client)
    assert {month: again[month] for month in TOTALS} == TOTALS
    assert runs[1].counts["leaves_dated"] == 0


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


@pytest.mark.mongo
def test_a_production_shaped_database_keeps_its_totals(server):
    migrate(server, "data/0019")
    forget_from(server, "data/0019")
    for collection in (server.guild.settings, server.guild.cogs, server.events.changes):
        collection.delete_many({})
    seed(server)

    counts = migrate(server, "data/0019")

    assert counted(server) == TOTALS
    assert counts["leaves_dated"] == 1
    assert server.guild.settings.find_one({"_id": "3"})["state"]["left_at"] is not None
