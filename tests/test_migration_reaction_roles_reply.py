"""data/0012 gives every saved reaction roles menu the message a member who picks a role
gets and its mode, Keiko's default, the admin's own or none, in the shape its card saves.

Guaranteed, so a menu saved before the message existed greets its members as a new one
does and its card opens on the right choice of the select Padrão do Keiko /
Personalizado / Nenhuma: a menu with no message at all, as release/v1 saves every menu,
or whose message is Keiko's default (in either language, in any capitals and spacing),
becomes "Padrão do Keiko", its message written as that default in the server's
language; a menu whose message the admin emptied becomes "Nenhuma", keeping no message;
a menu with any other message becomes "Personalizado" and keeps it as typed, `;` and
all; every menu's message takes the shape the card saves (a list of one message in the
quote style, its title, no `_raw_value`) and its mode the hidden entry the card saves;
nothing else of a menu changes; a menu that already has a mode, and every other
command, stays exactly as it is; a title already saved is kept, the server's language
written where there was none; a second run changes nothing; a message that is neither
absent, a text nor a list of texts, and menus that are not a list, stop the run, in
`check` and in `up`; the texts and the title the file writes are the card's.

The offline run goes through `up` over the project's Mongo fake, with `begin` replaced
by a block that keeps the counts the way the runner's dry run prints them. The mongo
half runs against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import copy
import importlib
from types import SimpleNamespace

import pytest

from app.core.utils import ml
from app.forms.form.form_state import Answer
from app.forms.form.form_yaml import DefinitionRegistry
from app.forms.form.responses.responses import to_document
from tests.helpers.migrations import forget_from, run_offline, throwaway_mongo
from tests.helpers.migrations import migrate as migrated
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module("app.migrations.data.0012_reaction_roles_reply")
PORTUGUESE_TEXT = "Parabéns, {user}! Você recebeu o cargo {role}! 🐶"
ENGLISH_TEXT = "Congrats, {user}! You got the {role} role! 🐶"
WRITTEN_PT = "Parabéns, {usuario}! Você recebeu o cargo {cargo}! 🐶"


def reply(value, title="Mensagem para o usuário"):
    return {"value": value, "title": title, "style": "code-block"}


def menu(menu_id, **fields):
    return {
        "channel": {"value": "103", "title": "Canal", "style": "channel"},
        "title": {"value": "Escolha seus cargos", "title": "Conteúdo do menu"},
        "mode": {"value": "Vários cargos", "title": "Modo", "_raw_value": "several"},
        "roles": {"value": ["210"], "title": "Cargos", "style": "role"},
        "state": {"menu_id": menu_id},
        **fields,
    }


def cog(guild_id, menus):
    return {
        "_id": f"{guild_id}:reaction_roles",
        "guild_id": guild_id,
        "cog": "reaction_roles",
        "enabled": True,
        "options": {"menus": {"style": "composition", "values": menus}},
        "state": {},
    }


OWN = "Bem-vindo ao time, {user}; pegue mais cargos!"
MIGRATED = {
    "reply": {"value": ["Oi!"], "title": "Mensagem para o usuário", "style": "quote"},
    "reply_mode": {
        "value": "custom",
        "title": "Mensagem para o usuário",
        "hidden": True,
    },
}
BRAZIL = cog(
    "2001",
    [
        menu("a1", reply=reply(PORTUGUESE_TEXT)),
        menu("a2", reply=reply(OWN)),
        menu("a3", reply=reply("")),
        menu("a4"),
        menu("a5", **MIGRATED),
    ],
)
ENGLISH = cog(
    "2002",
    [
        menu(
            "b1",
            reply=reply(
                "  congrats, {user}!   you got the {role} ROLE! 🐶",
                "Message to the user",
            ),
        ),
        menu("b2", reply=reply(None, "Message to the user")),
        menu("b3", reply=reply(PORTUGUESE_TEXT)),
        menu("b4"),
    ],
)
WELCOME = {
    "_id": "2001:welcome_messages",
    "guild_id": "2001",
    "cog": "welcome_messages",
    "enabled": True,
    "options": {"welcome_messages_channel": "100"},
}
DOCUMENTS = [BRAZIL, ENGLISH, WELCOME]
SETTINGS = [
    {"_id": "2001", "options": {"language": "pt-br"}},
    {"_id": "2002", "options": {"language": "en-us"}},
]


def production_shaped():
    client = MockMongoClient()
    client.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    client.guild.settings.insert_many(copy.deepcopy(SETTINGS))
    return client


@pytest.fixture
def offline(monkeypatch):
    return run_offline(monkeypatch, MIGRATION)


def menus(client, document):
    saved = client.guild.cogs.find_one({"_id": document["_id"]})
    return saved["options"]["menus"]["values"]


def replies(client, document):
    return [
        (item.get("reply"), item.get("reply_mode")) for item in menus(client, document)
    ]


def moded(value, mode, title="Mensagem para o usuário"):
    return (
        {"value": value, "title": title, "style": "quote"},
        {"value": mode, "title": title, "hidden": True},
    )


def test_each_menu_gets_the_mode_its_message_shows(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert replies(client, BRAZIL) == [
        moded([WRITTEN_PT], "default"),
        moded([OWN], "custom"),
        moded([], "none"),
        moded([WRITTEN_PT], "default", "Mensagem para o membro"),
        (MIGRATED["reply"], MIGRATED["reply_mode"]),
    ]
    assert replies(client, ENGLISH) == [
        moded([ENGLISH_TEXT], "default", "Message to the user"),
        moded([], "none", "Message to the user"),
        moded([ENGLISH_TEXT], "default"),
        moded([ENGLISH_TEXT], "default", "Message to the member"),
    ]


def test_nothing_else_of_a_menu_and_no_other_command_changes(offline):
    client = production_shaped()

    MIGRATION.up(client)

    for document in (BRAZIL, ENGLISH):
        before = document["options"]["menus"]["values"]
        for after, saved in zip(menus(client, document), before, strict=True):
            assert {
                key: value
                for key, value in after.items()
                if not key.startswith("reply")
            } == {
                key: value
                for key, value in saved.items()
                if not key.startswith("reply")
            }
    assert client.guild.cogs.find_one({"_id": WELCOME["_id"]}) == WELCOME


def test_the_dry_run_counts_each_mode_and_the_menus_kept(offline):
    client = production_shaped()

    MIGRATION.up(client)

    [run] = offline
    assert run.counts == {
        "menus_default": 5,
        "menus_custom": 1,
        "menus_none": 2,
        "menus_kept": 1,
    }


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"menus_kept": 9}


def test_the_texts_and_the_title_the_file_writes_are_the_cards():
    definition = DefinitionRegistry().get("reaction_roles")
    item = {"reply": Answer([PORTUGUESE_TEXT]), "reply_mode": Answer("default")}
    for language in MIGRATION.LANGUAGES:
        [saved] = to_document(definition.steps, {"menus": Answer((item,))}, language)[
            "menus"
        ]["values"]

        assert MIGRATION.REPLIES[language] == ml(
            "reaction_roles.ui.announcement.message", language
        )
        assert MIGRATION.TITLES[language] == saved["reply"]["title"]
        assert saved["reply_mode"] == {
            "value": "default",
            "title": MIGRATION.TITLES[language],
            "hidden": True,
        }
        assert saved["reply"]["style"] == MIGRATION.STYLE


NOT_A_LIST = [{"style": "composition", "values": {"a": 1}}, ["menu"], 7]


@pytest.mark.parametrize("value", NOT_A_LIST)
def test_the_check_refuses_menus_that_are_not_a_list(value):
    client = production_shaped()
    client.guild.cogs.insert_one({**cog("2003", []), "options": {"menus": value}})

    assert MIGRATION.check(SimpleNamespace(client=client)) == [
        "guild.cogs 2003:reaction_roles: the reaction roles menus are not a list"
    ]


@pytest.mark.parametrize("value", [{"text": "Oi"}, [1, 2], 7])
def test_a_message_that_is_not_text_stops_the_check_and_the_run(offline, value):
    client = production_shaped()
    client.guild.cogs.insert_one(cog("2003", [menu("c1", reply=reply(value))]))

    problems = MIGRATION.check(SimpleNamespace(client=client))
    with pytest.raises(ValueError, match="2003:reaction_roles: menu 0"):
        MIGRATION.up(client)

    assert problems == [
        "guild.cogs 2003:reaction_roles: menu 0 has a message that is neither "
        "absent, a text nor a list of texts"
    ]
    assert offline == [], "the block never reached its commit"


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0012")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {}


@pytest.mark.mongo
def test_production_menus_get_their_mode(server):
    migrate(server)
    forget_from(server, "data/0012")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    server.guild.settings.insert_many(copy.deepcopy(SETTINGS))

    counts = migrate(server)

    assert counts == {
        "menus_default": 5,
        "menus_custom": 1,
        "menus_none": 2,
        "menus_kept": 1,
    }
    assert replies(server, BRAZIL)[1] == moded([OWN], "custom")
