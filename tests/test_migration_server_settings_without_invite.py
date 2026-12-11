"""data/0017 takes the invite choice off every server.

Guaranteed, so the database says what Keiko applies: no server keeps the invite choice
Keiko no longer offers, whatever it chose; the rest of its settings stay as they were;
a second run changes nothing.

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
    "app.migrations.data.0017_server_settings_without_invite"
)


def server_settings(guild_id, **options):
    return {
        "_id": guild_id,
        "options": {
            "language": "pt-br",
            "timezone": "America/Sao_Paulo",
            "prefix": "ke!",
            "managers": ["55"],
            **options,
        },
        "state": {"owner_id": "1", "present": True},
    }


SHOWN = server_settings("3001", invite=True)
HIDDEN = server_settings("3002", invite=False)
NEVER = server_settings("3003")
DOCUMENTS = [SHOWN, HIDDEN, NEVER]


def production_shaped():
    client = MockMongoClient()
    client.guild.settings.insert_many(copy.deepcopy(DOCUMENTS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def options(client, document):
    return client.guild.settings.find_one({"_id": document["_id"]})["options"]


def test_every_server_loses_its_invite_choice_and_keeps_the_rest(offline):
    client = production_shaped()

    MIGRATION.up(client)

    for document in DOCUMENTS:
        assert options(client, document) == NEVER["options"]
    [run] = offline
    assert run.counts == {"servers_without_invite": 2}


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.settings.find({})._data)

    MIGRATION.up(client)

    assert client.guild.settings.find({})._data == migrated_once
    assert offline[1].counts == {"servers_without_invite": 0}


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0017")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {"servers_without_invite": 0}


@pytest.mark.mongo
def test_production_servers_lose_the_invite_choice(server):
    migrate(server)
    forget_from(server, "data/0017")
    server.guild.settings.insert_many(copy.deepcopy(DOCUMENTS))

    counts = migrate(server)

    assert counts == {"servers_without_invite": 2}
    assert all("invite" not in options(server, document) for document in DOCUMENTS)
