"""data/0016 writes the Tutores do Keiko and the invite choice on every server.

Guaranteed, so the database says what Keiko applies: every server saved before the two
settings existed has no Tutores do Keiko and shows the invite, as the bot read them
until then; a server that already chose keeps its choice; a second run changes
nothing.

data/0017 takes the invite choice off every server again, so the mongo half, which
runs every file in order, reads the managers only.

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
    "app.migrations.data.0016_server_settings_managers_and_invite"
)


def server_settings(guild_id, **options):
    return {
        "_id": guild_id,
        "options": {
            "language": "pt-br",
            "timezone": "America/Sao_Paulo",
            "prefix": "ke!",
            **options,
        },
        "state": {"owner_id": "1", "present": True},
    }


BEFORE = server_settings("3001")
CHOSEN = server_settings("3002", managers=["55"], invite=False)
DOCUMENTS = [BEFORE, CHOSEN]


def production_shaped():
    client = MockMongoClient()
    client.guild.settings.insert_many(copy.deepcopy(DOCUMENTS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def options(client, document):
    return client.guild.settings.find_one({"_id": document["_id"]})["options"]


def test_a_server_with_no_choice_gets_no_managers_and_the_invite_shown(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, BEFORE) == {
        **BEFORE["options"],
        "managers": [],
        "invite": True,
    }
    [run] = offline
    assert run.counts == {"servers_with_managers": 1, "servers_with_invite": 1}


def test_a_server_that_chose_keeps_its_choice(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, CHOSEN) == CHOSEN["options"]


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.settings.find({})._data)

    MIGRATION.up(client)

    assert client.guild.settings.find({})._data == migrated_once
    assert offline[1].counts == {"servers_with_managers": 0, "servers_with_invite": 0}


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0016")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {"servers_with_managers": 0, "servers_with_invite": 0}


@pytest.mark.mongo
def test_production_servers_get_both_settings(server):
    migrate(server)
    forget_from(server, "data/0016")
    server.guild.settings.insert_many(copy.deepcopy(DOCUMENTS))

    counts = migrate(server)

    assert counts == {"servers_with_managers": 1, "servers_with_invite": 1}
    assert options(server, BEFORE)["managers"] == []
    assert options(server, CHOSEN)["managers"] == ["55"]
