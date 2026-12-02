"""data/0010 gives every saved notice the mode of its messages, Keiko's default or the
admin's own.

Guaranteed, so a notice keeps posting what it posted and its card opens on the right
choice: a Twitch, Kick, YouTube lives or YouTube videos notice whose every message is
Keiko's default for that command (its variables still in braces or already filled for
its account, in either language, in any capitals and spacing) becomes "Padrão do
Keiko", its messages rewritten as that default in the server's language, its
variables kept in braces like a message the admin types (its card shows and saves
them so, and the sender fills them for each live); a notice with any other message, the default beside it included, becomes
"Personalizado" and keeps its messages in order, a `;`-joined text turned into the list
its card saves; a notice with no message becomes the default; every notice's messages
take the shape the card saves (a list in the code-block style, no `_raw_value`) and its
mode the hidden entry the card saves; a notice that already has a mode, and every other
command, stays exactly as it is; a second run changes nothing; messages that are neither
a text nor a list of texts stop the run, in `check` and in `up`; the titles the file
writes are the ones the cards show.

The offline run goes through `up` over the project's Mongo fake, with `begin` replaced
by a block that keeps the counts the way the runner's dry run prints them. The mongo
half runs against a throwaway replica set (MONGO_TEST_URL), like the runner's.
"""

import copy
import importlib
from types import SimpleNamespace

import pytest

from app.forms.form.form_yaml import shared_vocabulary
from tests.helpers.migrations import forget_from, run_offline, throwaway_mongo
from tests.helpers.migrations import migrate as migrated
from tests.mocks.database import MockMongoClient

MIGRATION = importlib.import_module("app.migrations.data.0010_notice_messages_mode")
MODE = "notification_messages_mode"


def messages(value, **extra):
    return {
        "value": value,
        "title": "Mensagens de Notificação",
        "style": "bullet",
        **extra,
    }


def notice(name, value=None, key="streamer", **fields):
    item = {
        "channel": {"value": "100", "title": "Canal de Texto", "style": "channel"},
        key: {"value": name, "title": "Streamer"},
        "mention": {
            "value": "@everyone",
            "title": "Mencionar",
            "_raw_value": "everyone",
        },
        **fields,
    }
    if value is not None:
        item["notification_messages"] = messages(value)
    return item


def cog(guild_id, name, values):
    return {
        "_id": f"{guild_id}:{name}",
        "guild_id": guild_id,
        "cog": name,
        "enabled": True,
        "options": {"notifications": {"style": "composition", "values": values}},
        "state": {},
    }


KEPT = notice(
    "alanzoka",
    ["oi"],
    **{MODE: {"value": "custom", "title": "Mensagens de Notificação", "hidden": True}},
)
KICK = cog(
    "2001",
    "notifications_kick",
    [
        notice("xqcow", ["{streamer} está ao vivo! {stream_link}"]),
        notice("adinross", "adinross is live! https://kick.com/adinross"),
        notice("amouranth", ["AMOURANTH  está ao vivo!   https://Kick.com/Amouranth "]),
    ],
)
TWITCH = cog(
    "2002",
    "notifications_twitch",
    [
        notice("gaules", "{streamer} está ao vivo! {stream_link};corre que abriu!"),
        notice("cellbit", ["Live do {streamer}! {stream_link}"]),
        notice("shroud"),
        KEPT,
    ],
)
YOUTUBE_LIVE = cog(
    "2001",
    "notifications_youtube_live",
    [notice("sondure", ["sondure está ao vivo! {stream_link}"], key="youtuber")],
)
YOUTUBE = cog(
    "2002",
    "notifications_youtube_video",
    [
        notice(
            "pewdiepie", ["{youtuber} acabou de postar um novo vídeo!"], key="youtuber"
        ),
        notice(
            "sondure",
            None,
            key="youtuber",
            notification_messages={
                "value": "Vídeo novo;corre",
                "_raw_value": "Vídeo novo;corre",
                "title": "Mensagens de Notificação",
                "style": "code-block",
            },
        ),
    ],
)
BIRTHDAYS = {
    "_id": "2001:reminders_birthday",
    "guild_id": "2001",
    "cog": "reminders_birthday",
    "enabled": True,
    "options": {"channel": "100", "mention": "everyone"},
}
DOCUMENTS = [KICK, TWITCH, YOUTUBE_LIVE, YOUTUBE, BIRTHDAYS]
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


def items(client, document):
    saved = client.guild.cogs.find_one({"_id": document["_id"]})
    return saved["options"]["notifications"]["values"]


def mode(item):
    return item[MODE]["value"]


def texts(item):
    return item["notification_messages"]["value"]


def test_keikos_default_becomes_its_template_in_the_servers_language(offline):
    client = production_shaped()

    MIGRATION.up(client)

    kick = items(client, KICK)
    assert [mode(item) for item in kick] == ["default", "default", "default"], (
        "in braces, filled in English, or in other capitals and spacing, it is "
        "Keiko's default"
    )
    assert [texts(item) for item in kick] == [
        ["{streamer} está ao vivo! {link_da_live}"]
    ] * 3, "a name written in goes back to its variable"
    [live] = items(client, YOUTUBE_LIVE)
    assert (mode(live), texts(live)) == (
        "default",
        ["{youtuber} está ao vivo! {link_da_live}"],
    )
    video = items(client, YOUTUBE)[0]
    assert (mode(video), texts(video)) == (
        "default",
        ["{youtuber} just posted a new video!"],
    ), "a Portuguese default on an English server reads in English"


def test_any_other_message_keeps_the_admins_messages_in_order(offline):
    client = production_shaped()

    MIGRATION.up(client)

    gaules, cellbit = items(client, TWITCH)[:2]
    assert (mode(gaules), texts(gaules)) == (
        "custom",
        ["{streamer} está ao vivo! {stream_link}", "corre que abriu!"],
    ), "the default beside another message is the admin's choice of both"
    assert (mode(cellbit), texts(cellbit)) == (
        "custom",
        ["Live do {streamer}! {stream_link}"],
    )
    sondure = items(client, YOUTUBE)[1]
    assert (mode(sondure), texts(sondure)) == ("custom", ["Vídeo novo", "corre"])


def test_a_notice_with_no_message_gets_keikos_default(offline):
    client = production_shaped()

    MIGRATION.up(client)

    shroud = items(client, TWITCH)[2]
    assert mode(shroud) == "default"
    assert shroud["notification_messages"] == {
        "value": ["{streamer} is live! {stream_link}"],
        "title": "Notification messages",
        "style": "code-block",
    }


def test_every_notice_takes_the_shape_its_card_saves(offline):
    client = production_shaped()

    MIGRATION.up(client)

    xqcow = items(client, KICK)[0]
    assert xqcow["notification_messages"] == {
        "value": ["{streamer} está ao vivo! {link_da_live}"],
        "title": "Mensagens de Notificação",
        "style": "code-block",
    }
    assert xqcow[MODE] == {
        "value": "default",
        "title": "Mensagens de notificação",
        "hidden": True,
    }
    sondure = items(client, YOUTUBE)[1]
    assert "_raw_value" not in sondure["notification_messages"]
    assert sondure[MODE]["title"] == "Notification messages"
    assert xqcow["mention"] == KICK["options"]["notifications"]["values"][0]["mention"]


def test_a_notice_with_a_mode_and_every_other_command_stay_as_they_are(offline):
    client = production_shaped()

    MIGRATION.up(client)

    assert items(client, TWITCH)[3] == KEPT
    assert client.guild.cogs.find_one({"_id": BIRTHDAYS["_id"]}) == BIRTHDAYS


def test_the_dry_run_counts_each_notice_by_its_mode(offline):
    client = production_shaped()

    MIGRATION.up(client)

    [run] = offline
    assert run.counts == {
        "notices_default": 6,
        "notices_custom": 3,
        "notices_kept": 1,
    }


def test_a_second_run_changes_nothing(offline):
    client = production_shaped()
    MIGRATION.up(client)
    migrated_once = copy.deepcopy(client.guild.cogs.find({})._data)

    MIGRATION.up(client)

    assert client.guild.cogs.find({})._data == migrated_once
    assert offline[1].counts == {"notices_kept": 10}


def test_the_titles_the_file_writes_are_the_ones_the_cards_show():
    label = shared_vocabulary().texts["notification_messages"]
    for language in MIGRATION.LANGUAGES:
        assert MIGRATION.TITLES[language] == label.get(language)


UNSPLITTABLE = [{"a": 1}, ["ok", 3], 7]


def unsplittable(value):
    return cog("2003", "notifications_kick", [notice("x", value)])


@pytest.mark.parametrize("value", UNSPLITTABLE)
def test_the_check_refuses_messages_it_cannot_split(value):
    client = production_shaped()
    client.guild.cogs.insert_one(unsplittable(value))

    assert MIGRATION.check(SimpleNamespace(client=client)) == [
        "guild.cogs 2003:notifications_kick: notice 0 has messages that are "
        "neither absent, a text nor a list of texts"
    ]


@pytest.mark.parametrize("value", UNSPLITTABLE)
def test_up_stops_on_messages_it_cannot_split_instead_of_writing_them(offline, value):
    client = production_shaped()
    client.guild.cogs.insert_one(unsplittable(value))

    with pytest.raises(
        ValueError,
        match="guild.cogs 2003:notifications_kick: notice 0 has messages that are "
        "neither absent, a text nor a list of texts",
    ):
        MIGRATION.up(client)

    assert offline == [], "the block never reached its commit"
    saved = client.guild.cogs.find_one({"_id": "2003:notifications_kick"})
    assert MODE not in saved["options"]["notifications"]["values"][0]


@pytest.fixture
def server():
    client = throwaway_mongo(__name__)
    yield client
    client.close()


def migrate(client):
    return migrated(client, "data/0010")


@pytest.mark.mongo
def test_from_empty_the_file_writes_nothing(server):
    counts = migrate(server)

    assert counts == {}


@pytest.mark.mongo
def test_production_notices_get_their_mode(server):
    migrate(server)
    forget_from(server, "data/0010")
    server.guild.cogs.insert_many(copy.deepcopy(DOCUMENTS))
    server.guild.settings.insert_many(copy.deepcopy(SETTINGS))

    counts = migrate(server)

    assert counts == {"notices_default": 6, "notices_custom": 3, "notices_kept": 1}
    saved = server.guild.cogs.find_one({"_id": KICK["_id"]})
    xqcow = saved["options"]["notifications"]["values"][0]
    assert mode(xqcow) == "default"
    assert texts(xqcow) == ["{streamer} está ao vivo! {link_da_live}"]
    saved = server.guild.cogs.find_one({"_id": TWITCH["_id"]})
    assert mode(saved["options"]["notifications"]["values"][0]) == "custom"
