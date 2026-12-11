"""data/0015 stores the popular websites of each block links configuration in the
code style its card saves.

Guaranteed, so every saved configuration reads as the card saves it, the review and
the panel drawing each website as the website it is (`youtube.com`), in code: a
configuration saved in the bullet style (v0.9's panel saved its whole document so
when a custom link was added, and data/0003 copied it as it was) is written in the
code style, its websites untouched; one in the code style, one with no websites and
every other command stay exactly as they are; a second run changes nothing.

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
    "app.migrations.data.0015_block_links_websites_as_code"
)


def config(guild_id, **options):
    return {
        "_id": f"{guild_id}:block_links",
        "guild_id": guild_id,
        "cog": "block_links",
        "enabled": True,
        "options": {"mode": "block_all", **options},
    }


BULLET = config("3101", allowed_links={"style": "bullet", "values": ["youtube.com"]})
CODE = config("3102", allowed_links={"style": "code", "values": ["twitch.tv"]})
NONE = config("3103")
WELCOME = {
    "_id": "3101:welcome_messages",
    "guild_id": "3101",
    "cog": "welcome_messages",
    "enabled": True,
    "options": {"welcome_messages": {"style": "bullet", "values": ["Oi!"]}},
}
DOCUMENTS = [BULLET, CODE, NONE, WELCOME]


def production_shaped():
    client = MockMongoClient()
    client.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def stored(client, document):
    return client.guild.cogs.find_one({"_id": document["_id"]})


def test_the_bullet_style_becomes_the_code_style_with_the_same_websites(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert stored(client, BULLET)["options"]["allowed_links"] == {
        "style": "code",
        "values": ["youtube.com"],
    }
    [run] = offline
    assert run.counts == {"configs_restyled": 1}


def test_the_code_style_no_websites_and_every_other_command_stay(offline):
    client = production_shaped()

    MIGRATION.up(client)

    for document in (CODE, NONE, WELCOME):
        assert stored(client, document) == document


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"configs_restyled": 0}


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0015")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {"configs_restyled": 0}


@pytest.mark.mongo
def test_production_configurations_take_the_code_style(server):
    migrate(server)
    forget_from(server, "data/0015")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))

    counts = migrate(server)

    assert counts == {"configs_restyled": 1}
    assert stored(server, BULLET)["options"]["allowed_links"]["style"] == "code"
    assert stored(server, CODE) == CODE
