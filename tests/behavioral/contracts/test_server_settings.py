"""Every server Keiko is in has its settings: language, time zone and prefix, its
Tutores do Keiko.

Shared behaviour: the `options` of `guild.settings` (`app/data/guild/settings.py`),
written by `join_guild` (`on_guild_join`, and `Events.on_ready` for a server joined
while the bot was offline) with `guess_server_settings`, read by `server_settings` and
its async readers through the settings memo of `app/core/cache.py`, and saved one key
at a time by `save_server_setting` (`app/core/servers.py`); the `{context:server_*}` tokens the adapter fills.
Consumers: the public messages (PR15 package B), the settings screen of
/configurar (package C), `bot.command_prefix`, `Events.on_message`, the prefix hint
and the StreamElements form.

Guaranteed: only a server Keiko records for the first time gets the guess, and a
returning one keeps what its admin saved; nothing on a read guesses, a server
without settings raises `ServerSettingsMissing`; a save refuses a value its key
cannot hold and drops the settings memo; leaving a server never touches its
settings and records that Keiko left, a server that left or came back while the bot
was offline included.
"""

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from app.constants import Commands, DBConfigs
from app.core import cache
from app.core import events as events_module
from app.core import servers as moderations_service
from app.data import data
from app.exceptions import InvalidServerSetting, ServerSettingsMissing
from app.forms.features import feature_keys
from tests.behavioral.harness.driver import FormScenario
from tests.generators.moderations import recorded_server, seed_cog
from tests.mocks.discord import audit_log, create_guild, create_member

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("server_settings")]

SAVED = {
    "language": "en-us",
    "timezone": "Europe/Berlin",
    "prefix": "!!",
    "managers": ["4242"],
}
UNCHOSEN = {"managers": []}


def guild_double(guild_id=777, owner_id=313, locale="pt-BR"):
    return SimpleNamespace(
        id=guild_id,
        name="Toca do Rukasu",
        owner_id=owner_id,
        member_count=120,
        owner=None,
        preferred_locale=locale,
        audit_logs=audit_log(),
    )


@pytest.fixture
def events(deps, monkeypatch):
    monkeypatch.setattr(
        "app.commands.setup.service.GreetingsView",
        lambda *args, **kwargs: SimpleNamespace(send=AsyncMock()),
    )
    deps.bot.config.PREFIX = "ke!"
    deps.bot.synced = True
    deps.bot.guilds = []
    deps.bot.get_guild = lambda guild_id: next(
        (guild for guild in deps.bot.guilds if guild.id == guild_id), None
    )
    return events_module.Events(deps.bot)


def settings_of(deps, guild_id):
    document = deps.mongo_client.guild.settings.find_one({"_id": str(guild_id)})
    return (document or {}).get("options")


def state_of(deps, guild_id):
    document = deps.mongo_client.guild.settings.find_one({"_id": str(guild_id)})
    return (document or {}).get("state")


@pytest.mark.parametrize(
    "locale, language, timezone",
    [
        (discord.Locale.brazil_portuguese, "pt-br", "America/Sao_Paulo"),
        (discord.Locale.british_english, "en-us", "Europe/London"),
        (discord.Locale.american_english, "en-us", "UTC"),
        (discord.Locale.spain_spanish, "en-us", "UTC"),
    ],
)
async def test_a_new_server_gets_the_guess_once(
    deps, events, locale, language, timezone
):
    await events.on_guild_join(guild_double(locale=locale))

    assert settings_of(deps, 777) == {
        "language": language,
        "timezone": timezone,
        "prefix": "ke!",
        **UNCHOSEN,
    }
    documents = list(deps.mongo_client.guild.settings.find({"_id": "777"}))
    assert len(documents) == 1
    assert state_of(deps, 777)["present"] is True
    assert state_of(deps, 777)["owner_id"] == "313"
    assert state_of(deps, 777)["joined_at"] is not None


async def test_a_returning_server_keeps_the_settings_its_admin_saved(deps, events):
    deps.mongo_client.guild.settings.insert_one(
        {"_id": "777", "options": dict(SAVED), "state": {"present": False}}
    )

    await events.on_guild_join(guild_double(locale=discord.Locale.brazil_portuguese))

    assert settings_of(deps, 777) == SAVED
    assert state_of(deps, 777)["present"] is True


async def test_a_server_joined_while_the_bot_was_offline_is_recorded_on_ready(
    deps, events, monkeypatch, caplog
):
    """Discord fires no `on_guild_join` for a server added while Keiko was down."""
    servers = deps.mongo_client.guild.settings
    servers.insert_one({"_id": "1", "options": dict(SAVED), "state": {"present": True}})
    deps.bot.guilds = [
        guild_double(guild_id=1),
        guild_double(guild_id=2, locale=discord.Locale.british_english),
        guild_double(guild_id=3),
    ]
    queries = []
    find = servers.find
    monkeypatch.setattr(
        servers,
        "find",
        lambda *args, **kwargs: (queries.append(args), find(*args, **kwargs))[1],
    )

    with caplog.at_level(logging.INFO):
        await events.on_ready()

    assert settings_of(deps, 1) == SAVED, "a server with settings keeps them"
    assert settings_of(deps, 2)["timezone"] == "Europe/London"
    assert settings_of(deps, 3) == {
        "language": "pt-br",
        "timezone": "America/Sao_Paulo",
        "prefix": "ke!",
        **UNCHOSEN,
    }
    assert state_of(deps, 3)["owner_id"] == "313"
    asked = [query for query in queries if "state.owner_id" not in query[0]]
    assert len(asked) == 1, "one query finds the servers that already have settings"
    assert "📌 Prefix: ke!" in caplog.text, "the ready line prints the default prefix"


async def test_a_server_that_left_or_came_back_while_the_bot_was_offline_says_so(
    deps, events
):
    """Discord fires no `on_guild_remove` for a server that removed Keiko while it was
    down: its 400 days start when Keiko finds out, its settings and its features as
    they were; one that came back meanwhile is a server Keiko is in again."""
    left_at = datetime.now(timezone.utc) - timedelta(days=399)
    for guild_id, present in (("1", True), ("2", False), ("3", False)):
        recorded_server(deps.mongo_client, guild_id, **SAVED)
        state = {
            "state.present": present,
            "state.left_at": None if present else left_at,
        }
        deps.mongo_client.guild.settings.update_one({"_id": guild_id}, {"$set": state})
    seed_cog(deps.mongo_client, "block_links", {"guild_id": "1", "enabled": True})
    deps.bot.guilds = [guild_double(guild_id=2)]

    await events.on_ready()

    assert state_of(deps, 1)["present"] is False
    assert state_of(deps, 1)["left_at"] > left_at + timedelta(days=398)
    assert state_of(deps, 2)["present"] is True
    assert state_of(deps, 3) == {**state_of(deps, 3), "left_at": left_at}
    assert [settings_of(deps, guild_id) for guild_id in (1, 2, 3)] == [SAVED] * 3
    cog = await data().guild_cogs.find_cog_by_guild_id("1", "block_links")
    assert cog["enabled"] is True, "a wrong guess of the gateway turns nothing off"


async def test_a_server_joined_while_the_start_compares_them_is_not_one_that_left(
    deps, events, monkeypatch
):
    """Broke as: Keiko's servers were listed before the query, so one that added it in
    between was dated as left with Keiko in it."""
    settings = data().guild_settings
    find_present_ids = settings.find_present_ids

    async def joined_meanwhile():
        deps.bot.guilds = [guild_double(guild_id=5)]
        recorded_server(deps.mongo_client, "5", **SAVED)
        return await find_present_ids()

    monkeypatch.setattr(settings, "find_present_ids", joined_meanwhile)

    await events.on_ready()

    assert state_of(deps, 5)["present"] is True


async def test_a_server_back_that_discord_cannot_show_keeps_its_name_and_owner(
    deps, events
):
    """During an outage Discord lists a server by its id alone: Keiko is back in it, and
    who owns it is what was known."""
    recorded_server(deps.mongo_client, "6", **SAVED)
    known = {"state.present": False, "state.owner_id": "66", "state.name": "Toca"}
    deps.mongo_client.guild.settings.update_one({"_id": "6"}, {"$set": known})
    unavailable = guild_double(guild_id=6, owner_id=None)
    unavailable.name = ""
    deps.bot.guilds = [unavailable]

    await events.on_ready()

    state = state_of(deps, 6)
    assert (state["present"], state["owner_id"], state["name"]) == (True, "66", "Toca")


async def test_leaving_a_server_flips_nothing_inside_its_settings(deps):
    recorded_server(deps.mongo_client, "777", **SAVED)
    seed_cog(deps.mongo_client, "block_links", {"guild_id": "777", "enabled": True})

    paused = await moderations_service.leave_guild("777", "99")

    assert settings_of(deps, 777) == SAVED
    assert state_of(deps, 777)["present"] is False
    assert state_of(deps, 777)["left_at"] is not None
    assert paused == ["block_links"]
    assert (await data().guild_cogs.find_cog_by_guild_id("777", "block_links"))[
        "enabled"
    ] is False


@pytest.mark.parametrize(
    "reader", ["server_language", "server_timezone", "server_prefix"]
)
@pytest.mark.parametrize(
    "document",
    [
        None,
        {"_id": "777", "state": {"present": True}},
        {
            "_id": "777",
            "options": {"language": "pt-br", "timezone": "UTC", "mention": "everyone"},
        },
    ],
    ids=["none", "bare", "partial"],
)
async def test_a_server_without_settings_raises_instead_of_guessing(
    deps, reader, document
):
    if document:
        deps.mongo_client.guild.settings.insert_one(document)

    with pytest.raises(ServerSettingsMissing, match="guild 777"):
        await getattr(moderations_service, reader)("777")
    with pytest.raises(ServerSettingsMissing, match="guild 777"):
        await moderations_service.server_settings("777")


async def test_the_readers_return_what_the_server_saved(deps):
    recorded_server(deps.mongo_client, "777", **SAVED)

    assert await moderations_service.server_settings("777") == SAVED
    assert await moderations_service.server_language("777") == "en-us"
    assert await moderations_service.server_timezone("777") == "Europe/Berlin"
    assert await moderations_service.server_prefix("777") == "!!"
    assert await moderations_service.server_managers("777") == ["4242"]


async def test_a_server_saved_before_the_gerentes_reads_none_and_no_invite_choice(
    deps,
):
    """A server whose document predates the Tutores do Keiko reads none, the value the
    migration writes, and a server Keiko never recorded reads the same; an invite
    choice a document still holds, a setting Keiko no longer offers, is read by
    nothing."""
    deps.mongo_client.guild.settings.insert_one(
        {
            "_id": "777",
            "options": {
                "language": "pt-br",
                "timezone": "UTC",
                "prefix": "k!",
                "invite": False,
            },
        }
    )

    assert await moderations_service.server_managers("777") == []
    assert "invite" not in await moderations_service.server_settings("777")
    assert await moderations_service.server_managers("778") == []


async def test_the_servers_own_everyone_is_never_read_as_a_gerente(deps):
    """A document that holds the server's own id, its `@everyone`, among the
    Tutores do Keiko reads the other roles only, so no member becomes a Tutor
    by being in the server."""
    recorded_server(deps.mongo_client, "777", **{**SAVED, "managers": ["777", "4242"]})

    assert await moderations_service.server_managers("777") == ["4242"]


def test_the_prefixes_a_server_may_pick_are_one_closed_list_in_order():
    """Lucas (PR15 round 2, e14): the prefix is picked from a list, not typed."""
    assert Commands.SERVER_PREFIXES == (
        "k!",
        "ke!",
        "ke?",
        "ke$",
        "kb!",
        "kb?",
        "kb$",
        "k?",
        "k$",
    )


@pytest.mark.parametrize(
    "key, value",
    [
        ("language", "pt-br"),
        ("language", "en-us"),
        ("timezone", "America/Sao_Paulo"),
        ("timezone", "UTC"),
        *(
            ("prefix", prefix)
            for prefix in ("k!", "ke!", "ke?", "ke$", "kb!", "kb?", "kb$", "k?", "k$")
        ),
        ("managers", []),
        ("managers", ["1", "22"]),
    ],
)
async def test_a_value_its_key_holds_is_saved(deps, key, value):
    recorded_server(deps.mongo_client, "777", **SAVED)

    await moderations_service.save_server_setting("777", key, value)

    assert settings_of(deps, 777) == {**SAVED, key: value}


@pytest.mark.parametrize(
    "key, value",
    [
        ("language", "es-es"),
        ("language", "PT-BR"),
        ("language", ""),
        ("timezone", "Mars/Olympus"),
        ("timezone", "america/sao_paulo"),
        ("timezone", "../etc/passwd"),
        ("timezone", ""),
        ("mention", "everyone"),
        ("mention", "here"),
        ("prefix", ""),
        ("prefix", "!"),
        ("prefix", "ks!"),
        ("prefix", "abcde"),
        ("prefix", "K!"),
        ("prefix", "k!!"),
        ("prefix", " k!"),
        ("prefix", 5),
        ("colour", "blue"),
        ("managers", "1"),
        ("managers", ["@everyone"]),
        ("managers", ["777"]),
        ("managers", ["1", "777"]),
        ("managers", [1]),
        ("managers", [str(role) for role in range(26)]),
        ("invite", True),
        ("invite", False),
    ],
)
async def test_a_value_its_key_cannot_hold_is_refused_and_nothing_is_saved(
    deps, key, value
):
    recorded_server(deps.mongo_client, "777", **SAVED)

    with pytest.raises(InvalidServerSetting) as refused:
        await moderations_service.save_server_setting("777", key, value)

    assert refused.value.key == key
    assert settings_of(deps, 777) == SAVED


async def test_a_save_drops_the_settings_memo(deps):
    recorded_server(deps.mongo_client, "777", **SAVED)
    assert await moderations_service.server_prefix("777") == "!!"
    assert (await moderations_service.server_settings("777"))["language"] == "en-us"

    await moderations_service.save_server_setting("777", "prefix", "k?")
    await moderations_service.save_server_setting("777", "language", "pt-br")

    assert await moderations_service.server_prefix("777") == "k?"
    assert (await moderations_service.server_settings("777"))["language"] == "pt-br"
    assert await moderations_service.server_language("777") == "pt-br"


async def test_the_prefix_is_read_once_and_again_only_after_its_memo_expires(
    deps, monkeypatch
):
    recorded_server(deps.mongo_client, "777", **SAVED)
    reads = []
    settings = deps.data.guild_settings
    read = settings.find_settings

    async def counted(guild_id):
        reads.append(guild_id)
        return await read(guild_id)

    monkeypatch.setattr(settings, "find_settings", counted)
    now = [1000.0]
    monkeypatch.setattr(cache, "monotonic", lambda: now[0])

    assert await moderations_service.server_prefix("777") == "!!"
    deps.mongo_client.guild.settings.update_one(
        {"_id": "777"}, {"$set": {"options.prefix": "kk!"}}
    )
    assert await moderations_service.server_prefix("777") == "!!"
    assert (await moderations_service.server_settings("777"))["prefix"] == "!!"
    assert reads == ["777"], "a second message reads nothing"

    now[0] += DBConfigs.COG_CACHE_TTL_SECONDS + 1

    assert await moderations_service.server_prefix("777") == "kk!"
    assert reads == ["777", "777"]


async def test_the_bot_reads_a_message_with_its_servers_prefix_and_a_dm_with_the_default(
    deps, monkeypatch
):
    from app.bot import server_command_prefix

    recorded_server(deps.mongo_client, "777", prefix="!!")
    bot = SimpleNamespace(config=SimpleNamespace(PREFIX="ke!"))
    monkeypatch.setattr(moderations_service.app_module, "bot", bot)
    in_a_server = SimpleNamespace(guild=SimpleNamespace(id=777))

    assert await server_command_prefix(bot, in_a_server) == "!!"

    monkeypatch.setattr(
        moderations_service,
        "server_settings",
        lambda guild_id: pytest.fail("a direct message has no server to read"),
    )
    assert await server_command_prefix(bot, SimpleNamespace(guild=None)) == "ke!"


async def test_a_form_reads_the_servers_settings_as_context_tokens(deps):
    guild = create_guild(id=777)
    scenario = FormScenario(
        guild=guild,
        user=create_member(guild, id=555, name="Tester"),
        locale="pt-br",
        mongo=deps.mongo_client,
    )
    recorded_server(deps.mongo_client, guild.id, **SAVED)

    await scenario.start("default_roles")

    filled = await scenario.fill_tokens(
        "${context.prefix} ${context.server_language} ${context.server_timezone}"
    )
    assert filled == "!! en-us Europe/Berlin"


async def test_a_form_on_a_server_missing_one_setting_raises_settings_missing(deps):
    guild = create_guild(id=777)
    scenario = FormScenario(
        guild=guild,
        user=create_member(guild, id=555, name="Tester"),
        locale="pt-br",
        mongo=deps.mongo_client,
    )
    deps.mongo_client.guild.settings.update_one(
        {"_id": "777"},
        {"$set": {"options": {"language": "pt-br", "timezone": "UTC"}}},
    )

    with pytest.raises(ServerSettingsMissing, match="guild 777"):
        await scenario.start("default_roles")


def test_the_operator_lists_are_every_declared_feature():
    assert list(feature_keys()) == [
        "welcome_messages",
        "default_roles",
        "reaction_roles",
        "block_links",
        "block_words",
        "reminders_birthday",
        "notifications_twitch",
        "notifications_kick",
        "notifications_youtube_video",
        "notifications_youtube_live",
        "stream_elements_commands",
        "levels",
    ]
    assert "stream_elements_commands" in list(feature_keys())


def test_the_server_card_prints_each_setting_on_its_own_line():
    """The /admin server card prints a server's settings one a line, each its bold
    name and its value, no middle dot."""
    from app.commands.admin.service import ServerShown, settings_lines

    shown = ServerShown(
        guild_id="777",
        name="Server",
        icon="",
        owner_id=None,
        members=1,
        left_at=None,
        deliveries=0,
        days=0,
        last_delivery_days=None,
        added_at=None,
        language="English",
        timezone=SAVED["timezone"],
        prefix=SAVED["prefix"],
        features=(),
        features_total=12,
        latest=(),
        read_at=datetime.now(timezone.utc),
    )

    assert settings_lines(shown=shown) == [
        "**Language** English",
        "**Timezone** Europe/Berlin",
        "**Prefix** !!",
    ]
