"""data/0018 lets Keiko's status rotate.

Guaranteed, so the database says what Keiko applies: Keiko's document, saved before
the rotation existed, rotates, its presence otherwise as it was; a choice an operator
already made stays; a second run changes nothing.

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

MIGRATION = importlib.import_module("app.migrations.data.0018_presence_rotates")
PRESENCE = {"status": "online", "activity": 0, "description": "/help"}


def keiko(**presence):
    return {
        "_id": "keiko",
        "options": {"presence": {**PRESENCE, **presence}, "prefix": "ke!"},
    }


def production_shaped(document):
    client = MockMongoClient()
    client.keiko.settings.insert_one(copy.deepcopy(document))
    return client


def presence_of(client):
    return client.keiko.settings.find_one({"_id": "keiko"})["options"]["presence"]


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def test_keikos_status_rotates_and_keeps_the_rest_of_its_presence(offline):
    client = production_shaped(keiko())

    MIGRATION.up(client)

    assert presence_of(client) == {**PRESENCE, "rotates": True}
    [run] = offline
    assert run.counts == {"presence_rotates": 1}


def test_a_pinned_status_stays_pinned_and_a_second_run_changes_nothing(offline):
    client = production_shaped(keiko(rotates=False))

    MIGRATION.up(client)
    MIGRATION.up(client)

    assert presence_of(client) == {**PRESENCE, "rotates": False}
    assert [run.counts for run in offline] == [{"presence_rotates": 0}] * 2


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0018")


@pytest.mark.mongo
def test_from_empty_keikos_new_document_rotates(server):
    counts = migrate(server)

    assert counts == {"presence_rotates": 1}
    assert presence_of(server)["rotates"] is True


@pytest.mark.mongo
def test_a_production_document_gets_its_rotation(server):
    migrate(server)
    forget_from(server, "data/0018")
    server.keiko.settings.replace_one({"_id": "keiko"}, keiko())

    counts = migrate(server)

    assert counts == {"presence_rotates": 1}
    assert presence_of(server) == {**PRESENCE, "rotates": True}
