"""data/0011 gives every saved welcome the mode of its texts, Keiko's default or the
admin's own.

Guaranteed, so a welcome keeps greeting with what it greeted and its card opens on the
right choice: a welcome whose messages, title and footer are each empty or Keiko's own
(in either language, in any capitals and spacing, the v1 seed of two messages included)
becomes "Padrão do Keiko", its three messages, its title and its footer rewritten as
Keiko's in the server's language; a changed title, a changed footer or any other
message makes it "Personalizado" and keeps every text as it is, its messages as the
list its card saves (a `;`-joined text split, in order); the mode is a bare text, as a
top-level card saves its fields; a welcome that already has a mode, and every other
command, stays exactly as it is; a second run changes nothing; messages that are
neither a text nor a list of texts stop the run, in `check` and in `up`.

The offline run goes through `up` over the project's Mongo fake, with `begin` replaced
by a block that keeps the counts the way the runner's dry run prints them. The mongo
half runs against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import copy
import importlib
from types import SimpleNamespace

import pytest

from tests.helpers.migrations import forget_from, run_offline, throwaway_mongo
from tests.helpers.migrations import migrate as migrated
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module("app.migrations.data.0011_welcome_messages_mode")
MODE = "welcome_messages_mode"
KEIKO_PT = [
    "{user} bem-vindo ao {server}!",
    "Olha quem chegou! {user}",
    "{user} acabou de chegar!",
]
WRITTEN_PT = [
    "{usuario} bem-vindo ao {servidor}!",
    "Olha quem chegou! {usuario}",
    "{usuario} acabou de chegar!",
]
"""Keiko's Portuguese texts as the card writes them since step 52 round 8, by the
Portuguese names of their variables; a saved text by the English names is Keiko's too."""
KEIKO_EN = [
    "Welcome {user} to {server}!",
    "Look who just arrived! {user}",
    "{user} just arrived!",
]


def welcome(guild_id, **options):
    return {
        "_id": f"{guild_id}:welcome_messages",
        "guild_id": guild_id,
        "cog": "welcome_messages",
        "enabled": True,
        "options": {
            "welcome_messages_channel": {"style": "channel", "values": "101"},
            "welcome_design": "server_blur",
            **options,
        },
    }


SEEDED = welcome(
    "3001",
    welcome_messages_title="Um novo membro chegou! 🎉",
    welcome_messages={"style": "bullet", "values": KEIKO_PT[:2]},
    welcome_messages_footer="Divirta-se!",
)
ENGLISH_ON_PORTUGUESE = welcome(
    "3002",
    welcome_messages_title={"value": "a NEW member  has joined! 🎉", "title": "Título"},
    welcome_messages={"style": "code-block", "values": ";".join(KEIKO_EN)},
)
RETITLED = welcome(
    "3003",
    welcome_messages_title="Chegou gente nova!",
    welcome_messages={"style": "bullet", "values": KEIKO_PT[:2]},
    welcome_messages_footer="Divirta-se!",
)
REFOOTED = welcome(
    "3004",
    welcome_messages_title="Um novo membro chegou! 🎉",
    welcome_messages={"style": "bullet", "values": KEIKO_PT},
    welcome_messages_footer="Leia as regras :)",
)
OWN_MESSAGE = welcome(
    "3005",
    welcome_messages_title="Um novo membro chegou! 🎉",
    welcome_messages={"style": "code-block", "values": f"{KEIKO_PT[0]};Oi, {{user}}!"},
    welcome_messages_footer="Divirta-se!",
)
KEPT = welcome(
    "3006",
    welcome_messages_mode="custom",
    welcome_messages={"style": "code-block", "values": ["oi"]},
)
EMPTY = welcome("3007")
BIRTHDAYS = {
    "_id": "3001:reminders_birthday",
    "guild_id": "3001",
    "cog": "reminders_birthday",
    "enabled": True,
    "options": {"channel": "100", "mention": "everyone"},
}
DOCUMENTS = [
    SEEDED,
    ENGLISH_ON_PORTUGUESE,
    RETITLED,
    REFOOTED,
    OWN_MESSAGE,
    KEPT,
    EMPTY,
    BIRTHDAYS,
]
SETTINGS = [
    {"_id": "3001", "options": {"language": "pt-br"}},
    {"_id": "3002", "options": {"language": "pt-br"}},
    {"_id": "3003", "options": {"language": "en-us"}},
    {"_id": "3007", "options": {"language": "en-us"}},
]


def production_shaped():
    client = MockMongoClient()
    client.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    client.guild.settings.insert_many(copy.deepcopy(SETTINGS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def options(client, document):
    return client.guild.cogs.find_one({"_id": document["_id"]})["options"]


def test_keikos_texts_become_the_default_in_the_servers_language(offline):
    client = production_shaped()

    MIGRATION.up(client)

    for document in (SEEDED, ENGLISH_ON_PORTUGUESE):
        saved = options(client, document)
        assert saved[MODE] == "default"
        assert saved["welcome_messages"] == {
            "style": "code-block",
            "values": WRITTEN_PT,
        }
        assert saved["welcome_messages_title"] == "Um novo membro chegou! 🎉"
        assert saved["welcome_messages_footer"] == "Divirta-se!"
    empty = options(client, EMPTY)
    assert empty[MODE] == "default", "a welcome with no text greets with Keiko's"
    assert empty["welcome_messages"] == {"style": "code-block", "values": KEIKO_EN}
    assert empty["welcome_messages_title"] == "A new member has joined! 🎉"
    assert empty["welcome_messages_footer"] == "Have fun!"


@pytest.mark.parametrize(
    "document",
    [RETITLED, REFOOTED, OWN_MESSAGE],
    ids=["a-new-title", "a-new-footer", "an-own-message"],
)
def test_any_text_of_the_admins_keeps_every_text_as_it_is(offline, document):
    client = production_shaped()

    MIGRATION.up(client)

    saved = options(client, document)
    before = document["options"]
    assert saved[MODE] == "custom"
    assert saved["welcome_messages_title"] == before["welcome_messages_title"]
    assert saved.get("welcome_messages_footer") == before.get("welcome_messages_footer")
    assert saved["welcome_messages"]["style"] == "code-block"


def test_the_admins_messages_become_a_list_in_order(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert options(client, RETITLED)["welcome_messages"]["values"] == KEIKO_PT[:2]
    assert options(client, OWN_MESSAGE)["welcome_messages"]["values"] == [
        "{user} bem-vindo ao {server}!",
        "Oi, {user}!",
    ], "a `;`-joined text is split into the list the card saves"


def test_a_welcome_with_a_mode_and_every_other_command_stay_as_they_are(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert client.guild.cogs.find_one({"_id": KEPT["_id"]}) == KEPT
    assert client.guild.cogs.find_one({"_id": BIRTHDAYS["_id"]}) == BIRTHDAYS
    kept_settings = options(client, SEEDED)
    assert kept_settings["welcome_design"] == "server_blur"
    assert kept_settings["welcome_messages_channel"] == {
        "style": "channel",
        "values": "101",
    }


def test_the_dry_run_counts_each_welcome_by_its_mode(offline):
    client = production_shaped()

    MIGRATION.up(client)

    [run] = offline
    assert run.counts == {
        "welcomes_default": 3,
        "welcomes_custom": 3,
        "welcomes_kept": 1,
    }


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"welcomes_kept": 7}


UNSPLITTABLE = [{"style": "bullet", "values": [1]}, ["ok", 3], 7]


def unsplittable(value):
    return welcome("3008", welcome_messages=value)


@pytest.mark.parametrize("value", UNSPLITTABLE)
def test_the_check_refuses_messages_it_cannot_split(value):
    client = production_shaped()
    client.guild.cogs.insert_one(unsplittable(value))

    assert MIGRATION.check(SimpleNamespace(client=client)) == [
        "guild.cogs 3008:welcome_messages: the welcome has messages that are "
        "neither absent, a text nor a list of texts"
    ]


@pytest.mark.parametrize("value", UNSPLITTABLE)
def test_up_stops_on_messages_it_cannot_split_instead_of_writing_them(offline, value):
    client = production_shaped()
    client.guild.cogs.insert_one(unsplittable(value))

    with pytest.raises(
        ValueError,
        match="guild.cogs 3008:welcome_messages: the welcome has messages that are "
        "neither absent, a text nor a list of texts",
    ):
        MIGRATION.up(client)

    assert offline == [], "the block never reached its commit"
    saved = client.guild.cogs.find_one({"_id": "3008:welcome_messages"})
    assert MODE not in saved["options"]


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0011")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {}


@pytest.mark.mongo
def test_production_welcomes_get_their_mode(server):
    migrate(server)
    forget_from(server, "data/0011")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    server.guild.settings.insert_many(copy.deepcopy(SETTINGS))

    counts = migrate(server)

    assert counts == {"welcomes_default": 3, "welcomes_custom": 3, "welcomes_kept": 1}
    seeded = server.guild.cogs.find_one({"_id": SEEDED["_id"]})["options"]
    assert seeded[MODE] == "default"
    assert seeded["welcome_messages"] == {"style": "code-block", "values": WRITTEN_PT}
    own = server.guild.cogs.find_one({"_id": OWN_MESSAGE["_id"]})["options"]
    assert own[MODE] == "custom"
