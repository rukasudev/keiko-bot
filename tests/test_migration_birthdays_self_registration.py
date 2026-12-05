"""data/0013 gives every saved birthdays configuration its self sign-up.

Guaranteed, so no member loses `/birthday` with the release that lets the admin close
it: every birthdays configuration saved before the choice existed has self sign-up
open, as the card saves it (a boolean); a configuration that has a choice, open or
closed, and every other command stay exactly as they are; a second run changes
nothing.

The offline run goes through `up` over the project's Mongo fake, with `begin` replaced
by a block that keeps the counts the way the runner's dry run prints them. The mongo
half runs against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import copy
import importlib

import pytest

from tests.helpers.migrations import forget_from, run_offline, throwaway_mongo
from tests.helpers.migrations import migrate as migrated
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module(
    "app.migrations.data.0013_birthdays_self_registration"
)


def config(guild_id, **options):
    return {
        "_id": f"{guild_id}:reminders_birthday",
        "guild_id": guild_id,
        "cog": "reminders_birthday",
        "enabled": True,
        "options": {"channel": "100", "mention": "everyone", **options},
    }


BEFORE = config("2001")
CLOSED = config("2002", self_registration=False)
OPEN = config("2003", self_registration=True)
WELCOME = {
    "_id": "2001:welcome_messages",
    "guild_id": "2001",
    "cog": "welcome_messages",
    "enabled": True,
    "options": {"welcome_messages_channel": "100"},
}
DOCUMENTS = [BEFORE, CLOSED, OPEN, WELCOME]


def production_shaped():
    client = MockMongoClient()
    client.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def options(client, document):
    return client.guild.cogs.find_one({"_id": document["_id"]})["options"]


def test_a_configuration_with_no_choice_opens_self_sign_up(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, BEFORE) == {**BEFORE["options"], "self_registration": True}
    [run] = offline
    assert run.counts == {"configs_opened": 1}


def test_a_choice_and_every_other_command_stay_as_they_are(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, CLOSED)["self_registration"] is False
    assert options(client, OPEN)["self_registration"] is True
    assert client.guild.cogs.find_one({"_id": WELCOME["_id"]}) == WELCOME


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"configs_opened": 0}


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0013")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {"configs_opened": 0}


@pytest.mark.mongo
def test_production_configurations_open_self_sign_up(server):
    migrate(server)
    forget_from(server, "data/0013")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))

    counts = migrate(server)

    assert counts == {"configs_opened": 1}
    assert options(server, BEFORE)["self_registration"] is True
    assert options(server, CLOSED)["self_registration"] is False
