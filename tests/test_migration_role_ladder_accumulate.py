"""data/0014 gives every auto roles document the choice of stacking the roles by time.

Guaranteed, so no member gains a time role with the release that lets the admin stack
them: every auto roles document saved before the choice existed holds it off, in the
shape the card saves it, each member keeping only the highest time role as before; a
document that has a choice, on or off, and every other command stay exactly as they
are; a second run changes nothing.

The offline run goes through `up` over the project's Mongo fake, with `begin` replaced
by a block that keeps the counts the way the runner's dry run prints them. The mongo
half runs against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import copy
import importlib

import pytest

from tests.generators.moderations import ladder_rung
from tests.helpers.migrations import forget_from, run_offline, throwaway_mongo
from tests.helpers.migrations import migrate as migrated
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module("app.migrations.data.0014_role_ladder_accumulate")
OFF = {"style": "boolean", "values": False}
TURNED_ON = {"style": "boolean", "values": True}


def config(guild_id, **options):
    return {
        "_id": f"{guild_id}:default_roles",
        "guild_id": guild_id,
        "cog": "default_roles",
        "enabled": True,
        "options": {
            "default_roles": {"style": "role", "values": ["202"]},
            "role_ladder": {"style": "composition", "values": [ladder_rung(7, "201")]},
            **options,
        },
    }


BEFORE = config("3001")
STACKING = config("3002", role_ladder_accumulate=TURNED_ON)
KEPT_OFF = config("3003", role_ladder_accumulate=OFF)
BIRTHDAYS = {
    "_id": "3001:reminders_birthday",
    "guild_id": "3001",
    "cog": "reminders_birthday",
    "enabled": True,
    "options": {"channel": "100"},
}
DOCUMENTS = [BEFORE, STACKING, KEPT_OFF, BIRTHDAYS]


def production_shaped():
    client = MockMongoClient()
    client.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def options(client, document):
    return client.guild.cogs.find_one({"_id": document["_id"]})["options"]


def test_a_document_with_no_choice_keeps_only_the_highest_role(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, BEFORE) == {
        **BEFORE["options"],
        "role_ladder_accumulate": OFF,
    }
    [run] = offline
    assert run.counts == {"choices_added": 1}


def test_a_choice_and_every_other_command_stay_as_they_are(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, STACKING)["role_ladder_accumulate"] == TURNED_ON
    assert options(client, KEPT_OFF)["role_ladder_accumulate"] == OFF
    assert client.guild.cogs.find_one({"_id": BIRTHDAYS["_id"]}) == BIRTHDAYS


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"choices_added": 0}


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0014")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {"choices_added": 0}


@pytest.mark.mongo
def test_production_documents_keep_only_the_highest_role(server):
    migrate(server)
    forget_from(server, "data/0014")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))

    counts = migrate(server)

    assert counts == {"choices_added": 1}
    assert options(server, BEFORE)["role_ladder_accumulate"] == OFF
    assert options(server, STACKING)["role_ladder_accumulate"] == TURNED_ON
