"""StreamElements commands (`stream_elements_commands`): a command asked in chat with
the server's prefix gets one reply, answered from the day's cache; every copy names the
server's prefix; an outage warns once; and the command list asked in chat never pages past
its ends."""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import requests
from discord.ext import commands

from app.bot import server_command_prefix
from app.commands.stream_elements import service as stream_elements
from app.constants import Commands, ViewConstants
from app.core.errors import Errors
from app.core.events import Events
from app.core.utils import ml, parse_locale
from app.data import data, wait
from app.exceptions import StreamElementsUnavailable
from app.integrations.stream_elements import StreamElementsClient
from tests.behavioral.flows.stream_elements import (
    ask,
    choose_streamer,
    english_guild,
    member_without_a_picture,
    submit_streamer,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.behavioral.harness.locators import walk_items
from tests.generators.moderations import recorded_server, seed_cog
from tests.mocks.database import fake_store
from tests.mocks.discord import (
    MockChannel,
    MockInteraction,
    MockMessage,
    create_guild,
    create_member,
    create_message,
)

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]


OWN_AVATAR = "https://cdn.discordapp.com/avatars/111/a1b2c3.png"
STREAM_ELEMENTS_ICON = "attachment://streamelements.png"
REPLY = "The streamer uses a Logitech G Pro!"


@pytest.fixture
def streamer_commands(mock_cache, monkeypatch):
    """A server that set up StreamElements for `gaules`, who has a `!mouse` command."""

    def configured(guild_id, key, *args, **kwargs):
        if key == "stream_elements_commands":
            return {
                "streamer": "gaules",
                "state": {"channel_id": "se-gaules"},
                "enabled": True,
            }
        return {}

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(
            lambda channel_id: [{"command": "mouse", "reply": REPLY, "enabled": True}]
        ),
    )


def reply_of(message):
    return message._reply.await_args.kwargs["embed"]


async def test_a_member_with_the_default_avatar_gets_the_reply(deps, streamer_commands):
    """A member who never set a picture gets the reply, with its footer.

    Broke in PR #40: `create_response_embed` read `bot.config.PREFIX` in a module
    that never imports `bot`, and `user.avatar.url` for a member who never set a
    picture, whose `avatar` is None. Every `ks!` command raised instead of being
    answered. The footer was English only and named the configured prefix, `ke!` in
    production, while the listener only answered a fixed `ks!`; the setup form and
    the review's "My version" field named the same `ke!`. Two sources for one value
    were the bug, so the listener reads the configured prefix too.

    Shared behaviour: `Events.on_message`, `stream_elements.check_message`, the
    `{context:prefix}` token of the form copy, which the adapter fills from the
    server's settings, and the StreamElements lookup, which reads `OpenContext.prefix`.
    Consumer that exposed it: stream_elements_commands (`ruff --select F821` names
    the line).

    Guaranteed: a command with the server's prefix (the configured `ke!` until its
    admin saves another, PR15) is answered whoever asked, a picture of their own or
    not (StreamElements' icon beside the command since step 52 round 5), with a footer
    in the server's language; no other prefix is answered; the reply, the setup form
    and the review's "My version" all name the server's prefix, whatever it is.
    """
    guild = english_guild()

    message = await ask(deps.bot, guild, member_without_a_picture(guild))

    embed = reply_of(message)
    assert embed.author.name == "!mouse"
    assert embed.author.icon_url == STREAM_ELEMENTS_ICON
    assert embed.description == REPLY
    assert embed.footer.text.startswith("• ")
    assert "ks!commands" in embed.footer.text
    assert "gaules" in embed.footer.text


async def test_a_reply_wears_stream_elements_icon_whoever_asked(
    deps, streamer_commands
):
    """The owner's mark (step 52 round 4, v93): Keiko's answer to `ks!mouse` drew the
    picture of the member who asked beside `!mouse`. Guaranteed: the picture beside
    the command is StreamElements' icon, the file sent with the reply, whatever
    picture the member has; in a channel that takes no files the reply comes with no
    picture beside the command, never the member's."""
    guild = english_guild()
    member = create_member(guild, id=111, name="TestUser")
    member.avatar = SimpleNamespace(url=OWN_AVATAR)
    member._avatar_url = OWN_AVATAR

    message = await ask(deps.bot, guild, member)
    sent = message._reply.await_args.kwargs
    guild.text_channels[0].denied.add("attach_files")
    refused = (await ask(deps.bot, guild, member))._reply.await_args.kwargs

    assert sent["embed"].author.icon_url == STREAM_ELEMENTS_ICON
    assert sent["file"].filename == "streamelements.png"
    assert refused["embed"].author.icon_url is None
    assert "file" not in refused


async def test_the_reply_footer_speaks_the_language_of_the_server(
    deps, streamer_commands
):
    guild = create_guild()
    recorded_server(fake_store(), guild.id, language="pt-br")

    message = await ask(deps.bot, guild, member_without_a_picture(guild))

    footer = ml(
        "stream_elements_commands.ui.texts.reply_footer",
        "pt-br",
    )
    expected = footer.replace("$list_command", "ks!commands").replace(
        "$streamer", "gaules"
    )
    assert reply_of(message).footer.text == f"• {expected}"
    assert expected != ml(
        "stream_elements_commands.ui.texts.reply_footer",
        "en-us",
    ).replace("$list_command", "ks!commands").replace("$streamer", "gaules")


async def test_the_listener_answers_the_servers_prefix_and_no_other(
    deps, streamer_commands
):
    deps.bot.config.PREFIX = "ke!"
    guild = english_guild()
    recorded_server(deps.mongo_client, guild.id, prefix="kk!")

    answered = await ask(deps.bot, guild, member_without_a_picture(guild), "kk!mouse")
    ignored = await ask(deps.bot, guild, member_without_a_picture(guild), "ks!mouse")
    default = await ask(deps.bot, guild, member_without_a_picture(guild), "ke!mouse")

    assert answered._reply.await_count == 1, "the listener answers the server's prefix"
    assert "kk!commands" in reply_of(answered).footer.text
    assert ignored._reply.await_count == 0
    assert default._reply.await_count == 0, "the default prefix no longer answers there"


REPLY_IN_THE_ASKERS_WORDS = "$(user) uses a Logitech G Pro!"


@pytest.fixture
def counted_streamer_commands(mock_cache, monkeypatch):
    """A server that set up StreamElements for `gaules`, who has a `!mouse` command."""
    fetched = []

    def configured(guild_id, key, *args, **kwargs):
        if key == "stream_elements_commands":
            return {
                "streamer": "gaules",
                "state": {"channel_id": "se-gaules"},
                "enabled": True,
            }
        return {}

    def commands(channel_id):
        fetched.append(channel_id)
        return [
            {"command": "mouse", "reply": REPLY_IN_THE_ASKERS_WORDS, "enabled": True},
            {"command": "old", "reply": "gone", "enabled": False},
        ]

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(commands)
    )
    return fetched


async def test_a_second_command_is_answered_from_the_cache_in_its_askers_words(
    deps, counted_streamer_commands
):
    """A StreamElements command is answered from the day's cache, in the asker's own words.

    Broke as: `get_reply_in_cache_or_populate` looked the typed command up (`mouse`)
    in a cache it had filled under another name (`!mouse`), so it never hit: every
    message with the prefix called StreamElements, a command the streamer does not
    have included, in every server, and the one-day cache was written and never
    read. The cached replies had also been filled in for the first asker (their
    mention in `$(user)`), so a cache that hit would have answered everyone with
    the first asker's name. Then (review round 1): a streamer with no command was
    never cached, so each of their prefixed messages still called StreamElements,
    and the error context of a failed reply copied the member's typed command.

    Shared behaviour: the StreamElements command cache (`check_message`, the
    `!commands` list and the manager panel's count). Consumer that exposed it:
    stream_elements_commands (the review of v1, the Redis table of section 12).

    Guaranteed: the streamer's commands are fetched once a day per StreamElements
    channel, and a streamer with none once in a while; a failure is never cached; a
    command, known or not, is answered from that cache; each asker's placeholders
    are filled when the reply is sent; the list keeps showing `!name` with the
    asker's words; an error names how long the typed command was, never its text;
    and v0.9.0 keeps the cache key it reads.
    """
    guild = english_guild()
    first = create_member(guild, id=111, name="First")
    second = create_member(guild, id=222, name="Second")

    answered_first = await ask(deps.bot, guild, first, "ks!mouse")
    answered_second = await ask(deps.bot, guild, second, "ks!mouse")

    assert counted_streamer_commands == ["se-gaules"], (
        f"StreamElements was called {len(counted_streamer_commands)} times for two commands"
    )
    first_reply = answered_first._reply.await_args.kwargs["embed"].description
    second_reply = answered_second._reply.await_args.kwargs["embed"].description
    assert first_reply == "<@111> uses a Logitech G Pro!"
    assert second_reply == "<@222> uses a Logitech G Pro!", (
        "the cached reply kept the first asker's mention"
    )


async def test_a_command_the_streamer_does_not_have_costs_no_call(
    deps, counted_streamer_commands
):
    guild = english_guild()
    member = create_member(guild, id=111, name="First")

    await ask(deps.bot, guild, member, "ks!mouse")
    unknown = await ask(deps.bot, guild, member, "ks!keyboard")
    disabled = await ask(deps.bot, guild, member, "ks!old")

    assert counted_streamer_commands == ["se-gaules"]
    assert unknown._reply.await_count == 0
    assert disabled._reply.await_count == 0


def test_the_command_list_keeps_its_names_and_the_askers_words(
    deps, counted_streamer_commands
):
    guild = english_guild()
    first = create_member(guild, id=111, name="First")
    second = create_member(guild, id=222, name="Second")

    stream_elements.get_reply_in_cache_or_populate("se-gaules", "mouse", first)
    listed = stream_elements.get_commands_in_cache_or_populate("se-gaules", second)

    assert listed == {"!mouse": "<@222> uses a Logitech G Pro!"}
    assert counted_streamer_commands == ["se-gaules"]


def test_v090_keeps_the_cache_key_it_reads(deps, counted_streamer_commands):
    """v0.9.0 reads `streamelements:commands:{channel}` and would answer a raw reply."""
    member = create_member(english_guild(), id=111, name="First")

    stream_elements.get_reply_in_cache_or_populate("se-gaules", "mouse", member)

    assert deps.redis_client.get("streamelements:commands:se-gaules") is None


def test_a_streamer_without_commands_is_asked_once_in_a_while(deps, monkeypatch):
    fetched = []
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(lambda channel_id: fetched.append(channel_id) or []),
    )
    member = create_member(english_guild(), id=111, name="First")

    first = stream_elements.get_reply_in_cache_or_populate("se-quiet", "mouse", member)
    second = stream_elements.get_reply_in_cache_or_populate("se-quiet", "mouse", member)

    assert (first, second) == (None, None)
    assert fetched == ["se-quiet"], (
        "a streamer with no command was asked on every message"
    )
    assert (
        0 < deps.redis_client.ttl("cache:stream_elements:commands:se-quiet") <= 60 * 5
    )


@pytest.mark.parametrize(
    "failure", [ConnectionError("StreamElements is down"), {"statusCode": 404}]
)
def test_a_stream_elements_failure_is_never_cached(deps, monkeypatch, failure):
    answers = [
        failure,
        [{"command": "mouse", "reply": REPLY_IN_THE_ASKERS_WORDS, "enabled": True}],
    ]

    def commands(channel_id):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(commands)
    )
    member = create_member(english_guild(), id=111, name="First")

    with pytest.raises(StreamElementsUnavailable):
        stream_elements.get_reply_in_cache_or_populate("se-gaules", "mouse", member)
    reply = stream_elements.get_reply_in_cache_or_populate("se-gaules", "mouse", member)

    assert reply == "<@111> uses a Logitech G Pro!", (
        "the failure was cached as no command"
    )
    assert answers == []


async def test_an_error_names_the_commands_length_never_its_text(
    deps, mock_cache, monkeypatch
):
    def configured(guild_id, key, *args, **kwargs):
        return {
            "streamer": "gaules",
            "state": {"channel_id": "se-gaules"},
            "enabled": True,
        }

    def unreadable(reply, user):
        raise ValueError("the reply could not be read")

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(
            lambda channel_id: [
                {"command": "my-token-s3cr3t", "reply": "a reply", "enabled": True}
            ]
        ),
    )
    monkeypatch.setattr(stream_elements, "parse_placeholders", unreadable)
    logged = []
    monkeypatch.setattr(
        stream_elements.logger, "error", lambda *args, **kwargs: logged.append(kwargs)
    )
    guild = english_guild()
    message = create_message(
        content="ks!my-token-s3cr3t",
        author=create_member(guild, id=111, name="First"),
        channel=guild.text_channels[0],
    )

    with pytest.raises(ValueError):
        await stream_elements.check_message(str(guild.id), message, "ks!")

    extra = logged[0]["context"].extra
    assert "command" not in extra
    assert extra["command_length"] == len("my-token-s3cr3t")
    copied = {
        key: value
        for key, value in extra.items()
        if key != "message_preview" and "s3cr3t" in str(value)
    }
    assert copied == {}, f"the error context copied what the member typed: {copied}"


NOT_A_COMMAND = commands.CommandNotFound('Command "mouse" is not found')


@pytest.fixture
def stream_elements_on(mock_cache, monkeypatch):
    """A server where StreamElements commands are on, for `gaules` and his `!mouse`."""

    def configured(guild_id, key, *args, **kwargs):
        if key == "stream_elements_commands":
            return {
                "streamer": "gaules",
                "state": {"channel_id": "se-gaules"},
                "enabled": True,
            }
        return {}

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(
            lambda channel_id: [
                {"command": "mouse", "reply": "A Logitech!", "enabled": True}
            ]
        ),
    )


@pytest.fixture
def nothing_on(mock_cache):
    """A server with no feature on."""
    mock_cache.return_value = {}
    return mock_cache


def server_message(content, locale=discord.Locale.american_english):
    guild = create_guild()
    recorded_server(fake_store(), guild.id, language=parse_locale(locale))
    author = create_member(guild, id=111, name="TestUser")
    return create_message(
        content=content, author=author, channel=guild.text_channels[0]
    )


def direct_message(content):
    channel = MockChannel(id=55, name="dm")
    return MockMessage(
        id=1, content=content, author=create_member(create_guild()), channel=channel
    )


async def look_up_the_command(bot, message):
    """What discord.py does when no text command matches the prefixed message."""
    context = SimpleNamespace(
        guild=message.guild, message=message, send=message.channel.send
    )
    await Errors(bot).on_command_error(context, NOT_A_COMMAND)


async def handle(bot, message):
    """Everything discord.py does with a server message: the listeners, then the lookup."""
    await Events(bot).on_message(message)
    await look_up_the_command(bot, message)


def sent(message):
    return [answer.content for answer in message.channel.get_all_messages()]


def answers(message):
    return ["the StreamElements reply"] * message._reply.await_count + sent(message)


async def test_a_stream_elements_command_gets_only_its_reply(deps, stream_elements_on):
    """A message with the prefix gets the feature's answer, or none.

    Broke as: discord.py hands every message that starts with the configured prefix
    (`ke!` in production) and names no text command to `Errors.on_command_error`,
    which always answered with a bilingual "use slashes" hint written in Python.
    While the StreamElements listener answered a fixed `ks!`, the two never met; with
    one prefix for both, every StreamElements command would have been answered twice,
    by the reply and by the hint. The hint never said how to turn a prefix feature on.

    Shared behaviour: `dispatch.message_sent` (`app/core/dispatch.py`), which
    hands every prefixed message to the prefix hooks, and `Errors.on_command_error`,
    silent on `CommandNotFound`. Consumer that exposed it: stream_elements_commands,
    the first feature that answers the prefix.

    Guaranteed: in a server where a prefix feature is on, a prefixed message gets the
    feature's answer and nothing from Keiko; a prefixed message no feature answers
    gets no answer at all, in a server whatever prefix it saved and in a direct
    message (since PR9 round 2, when the owner dropped the hint).
    """
    deps.bot.config.PREFIX = "ke!"
    message = server_message("ke!mouse")
    recorded_server(deps.mongo_client, message.guild.id, prefix="ke!")

    await handle(deps.bot, message)

    assert answers(message) == ["the StreamElements reply"]


async def test_ping_on_the_default_prefix_gets_only_the_pong(deps, nothing_on):
    """A server still on Keiko's default prefix gets one answer to `ke!ping`.

    Broke as: Keiko's prefix answer (today help's prefix hook) answered `ke!ping` with the Pong, then
    discord.py found no text command `ping` and handed the message to
    `Errors.on_command_error`, which answered every `CommandNotFound` that started
    with the default prefix with the prefix hint. A server whose prefix is the
    default, every new server, got the Pong and the hint.

    Shared behaviour: `dispatch.message_sent` (`app/core/dispatch.py`), which now
    decides every prefixed message through help's hooks, and `Errors.on_command_error`, silent on
    `CommandNotFound`. Consumer that exposed it: the prefix `ping` (ux-493, ux-525).

    Guaranteed: on the default prefix, `ke!ping` gets the Pong and nothing else.
    """
    deps.bot.config.PREFIX = "ke!"
    deps.bot.latency = 0.0421
    message = server_message("ke!ping")
    recorded_server(deps.mongo_client, message.guild.id, prefix="ke!")

    await handle(deps.bot, message)

    assert message._reply.await_count == 1
    assert message._reply.await_args.kwargs["embed"].title == ml(
        "help.ui.responses.ping.title", "en-us"
    )
    assert sent(message) == []


async def as_discord_reads(bot, message):
    """The listeners, then the lookup only for a message with the prefix the bot reads it with."""
    await Events(bot).on_message(message)
    if message.content.startswith(await server_command_prefix(bot, message)):
        await look_up_the_command(bot, message)


@pytest.mark.parametrize(
    "saved, content",
    [
        pytest.param("ke!", "ke!mouse", id="the-default-prefix"),
        pytest.param("!", "ke!mouse", id="the-default-where-the-server-saved-another"),
        pytest.param("!", "!mouse", id="the-servers-own-prefix"),
        pytest.param("ke", "ke!mouse", id="a-prefix-inside-the-default"),
    ],
)
async def test_a_prefixed_message_no_feature_answers_gets_nothing(
    deps, nothing_on, saved, content
):
    """Lucas (PR9 round 2): the "use slashes" hint read badly, so a prefixed message no
    feature answers gets no answer at all, whatever prefix the server saved."""
    deps.bot.config.PREFIX = "ke!"
    message = server_message(content)
    recorded_server(deps.mongo_client, message.guild.id, prefix=saved)

    await as_discord_reads(deps.bot, message)

    assert answers(message) == []


async def test_a_direct_message_with_the_prefix_gets_nothing_and_reads_no_server(
    deps, mock_cache
):
    deps.bot.config.PREFIX = "ke!"
    message = direct_message("ke!mouse")

    await handle(deps.bot, message)

    assert answers(message) == []
    assert mock_cache.call_count == 0, "a direct message has no server to read"


async def test_the_setup_names_the_servers_prefix(deps, scenario_factory):
    deps.bot.config.PREFIX = "ke!"
    guild = create_guild()
    recorded_server(deps.mongo_client, guild.id, prefix="kk!")
    scenario = scenario_factory(locale="en-us", guild=guild)

    await scenario.start("stream_elements_commands")

    intro = scenario.rendered_summary
    assert "`kk!`" in intro and "`kk!mouse`" in intro
    assert "ks!" not in intro and "ke!" not in intro


async def test_my_version_names_the_servers_prefix(deps, scenario_factory, monkeypatch):
    deps.bot.config.PREFIX = "ke!"
    recorded_server(deps.mongo_client, create_guild().id, prefix="kk!")
    deps.twitch.add_user("gaules", user_id="181077473")
    monkeypatch.setattr(
        StreamElementsClient,
        "get_channel_info",
        staticmethod(lambda name: {"_id": "se1"}),
    )
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(lambda channel_id: [{"enabled": True, "command": "mouse"}]),
    )
    scenario = scenario_factory(locale="en-us", guild=create_guild())

    await scenario.start("stream_elements_commands")
    await scenario.confirm()
    await choose_streamer(scenario, "gaules")

    review = scenario.transcript
    assert "`kk!mouse`" in review, "My version names the server's prefix"
    assert "ks!" not in review and "ke!" not in review


COUNTED = ml("stream_elements_commands.command.panel.info.title", "pt-br")


async def _review_after_naming(scenario_factory, deps):
    deps.twitch.add_user("shroud", user_id="37402112")
    scenario = await scenario_factory(locale="pt-br").start("stream_elements_commands")
    await scenario.confirm()
    await choose_streamer(scenario, "shroud")
    return scenario


async def test_an_unreachable_stream_elements_leaves_no_count_on_the_review(
    scenario_factory, deps, monkeypatch
):
    """The review says what it knows, and says when it knows nothing.

    The StreamElements review counts the streamer's active commands with a
    lookup. When StreamElements cannot be reached the count is absent, and the
    review must leave the line out rather than claim a number it does not have.

    Shared behaviour: a review line over an answer a lookup produced
    (`lookup_answers`), which is dropped when the answer is absent. Consumer that
    exposed it: stream_elements_commands. Guaranteed: an unreachable service
    leaves no count on the screen, and a reachable one shows the count it found.
    """

    def unreachable(name):
        raise ConnectionError("StreamElements is down")

    monkeypatch.setattr(
        StreamElementsClient, "get_channel_info", staticmethod(unreachable)
    )

    scenario = await _review_after_naming(scenario_factory, deps)

    review = scenario.rendered_summary
    assert COUNTED not in review
    assert "shroud" in review
    await scenario.finish()


async def test_a_reachable_stream_elements_counts_the_commands_on_the_review(
    scenario_factory, deps
):
    """The review counts the loaded commands in a block of its own, under the
    streamer, as round 3 drew it (step 52 round 5, v97)."""
    scenario = await _review_after_naming(scenario_factory, deps)

    review = scenario.rendered_summary
    assert f"{COUNTED}:** 2" in review
    await scenario.finish()


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"channel": {"_id": "se1"}, "commands": []}, id="no_command"),
        pytest.param(
            {"channel": {"_id": "se1"}, "commands": [{"enabled": False}]},
            id="every_command_off",
        ),
        pytest.param(
            {"channel": {"statusCode": 404, "error": "Not Found"}, "commands": []},
            id="no_stream_elements_channel",
        ),
    ],
)
async def test_a_streamer_without_commands_is_refused_on_the_streamer_step(
    scenario_factory, deps, monkeypatch, answer
):
    """The owner's mark (step 52 round 4, C4): a streamer with no active command on
    StreamElements, or no StreamElements at all, set up a feature that would never
    answer. Guaranteed: Keiko says why on a message of its own, the streamer is not
    kept, and Next stays on the streamer step."""
    deps.twitch.add_user("gaules", user_id="181077473")
    monkeypatch.setattr(
        StreamElementsClient,
        "get_channel_info",
        staticmethod(lambda name: answer["channel"]),
    )
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(lambda channel_id: answer["commands"]),
    )
    scenario = await scenario_factory(locale="pt-br").start("stream_elements_commands")
    await scenario.confirm()

    await submit_streamer(scenario, "gaules")
    await scenario.click("done")

    title = ml("stream_elements_commands.ui.errors.no_commands.title", "pt-br")
    told = [
        event
        for event in scenario.outputs
        if title in ((event.get("embed") or {}).get("title") or "")
    ]
    assert told, "the admin never read why the streamer was refused"
    named = copy_text(
        "stream_elements_commands.ui.errors.no_commands.message",
        "pt-br",
        typed="gaules",
    )
    assert named in told[0]["embed"]["description"], "the error names the streamer"
    assert "gaules" not in scenario.rendered_summary
    scenario.expect_step("streamer")
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_no_commands_warning_reads_its_title_in_sentence_case(
    scenario_factory, deps, monkeypatch, locale
):
    """Broke as: the warning of a streamer with no active command read "Streamer Sem
    Comandos", every word capitalized, while Keiko's other warnings read as a
    sentence ("Cargos que não consigo dar"). Shared behaviour: none, the command's
    copy. Consumer that exposed it: stream_elements_commands (step 52 round 4).
    Guaranteed: in both languages the title starts with a capital and every word
    after it is lowercase."""
    deps.twitch.add_user("gaules", user_id="181077473")
    monkeypatch.setattr(
        StreamElementsClient,
        "get_channel_info",
        staticmethod(lambda name: {"_id": "se1"}),
    )
    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(lambda channel_id: [])
    )
    scenario = await scenario_factory(locale=locale).start("stream_elements_commands")
    await scenario.confirm()

    await submit_streamer(scenario, "gaules")

    message = copy_text(
        "stream_elements_commands.ui.errors.no_commands.message", locale, typed="gaules"
    )
    told = [
        (event.get("embed") or {}).get("title") or ""
        for event in scenario.outputs
        if message in ((event.get("embed") or {}).get("description") or "")
    ]
    assert told, "the admin never read why the streamer was refused"
    first, *rest = told[0].removeprefix("🚨 ").split()
    assert first[0].isupper(), told[0]
    assert all(word == word.lower() for word in rest), told[0]
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_panel_names_the_prefix_and_one_of_the_streamers_commands(
    scenario_factory, deps, stream_elements_on, locale
):
    """The owner's mark (step 52 round 4, C4): the panel did not say how to call a
    command. Guaranteed: the loaded commands read the server's prefix and one of the
    streamer's own commands on it."""
    recorded_server(deps.mongo_client, create_guild().id, prefix="kk!")

    scenario = await scenario_factory(locale=locale).start_manager(
        "stream_elements_commands", PANEL
    )

    told = copy_text(
        "stream_elements_commands.command.panel.info.description",
        locale,
        count=1,
        prefix="kk!",
        example="kk!mouse",
    )
    assert told in scenario.rendered_summary
    await scenario.finish()


async def test_a_setup_in_dev_saves_the_channel_the_streamer_lookup_found(
    scenario_factory, deps, monkeypatch
):
    """A dev setup saves the StreamElements channel the streamer lookup found.

    Broke as: `_with_channel` (`app/commands/stream_elements/service.py`)
    returned the document untouched when `is_dev()`, so a setup on the dev bot saved
    no `channel_id`. The panel then asked StreamElements for `/bot/commands//public`
    and found no command, and every `ke!` command got no answer. The streamer modal's
    lookup had already found the channel and the commit threw it away.

    Shared behaviour: `lookup_answers` of the streamer modal, which keeps the
    channel the prefetch found as a hidden answer, and the feature's commit hooks.
    Consumer that exposed it: stream_elements_commands on the dev bot.

    Guaranteed: in every environment the saved document carries the channel id
    the streamer lookup found, without asking StreamElements for it again.
    """
    deps.bot.config.is_dev = lambda: True
    asked = []

    def channel_info(name):
        asked.append(name)
        return {"_id": f"se-channel-of-{name}"}

    monkeypatch.setattr(
        StreamElementsClient, "get_channel_info", staticmethod(channel_info)
    )
    scenario = await _review_after_naming(scenario_factory, deps)
    await scenario.confirm()
    await scenario.finish()

    scenario.expect_persisted(
        "guild",
        "stream_elements_commands",
        {"guild_id": str(scenario.guild.id)},
        {"streamer": "shroud", "state": {"channel_id": "se-channel-of-shroud"}},
    )
    assert asked == ["shroud"], "the commit asked StreamElements again for the channel"


@pytest.fixture
def an_old_document(deps, mock_cache, monkeypatch):
    """A server whose document was saved by the dev bot: a streamer and no channel."""
    guild = english_guild()
    document = {"guild_id": str(guild.id), "streamer": "gaules", "enabled": True}
    seed_cog(deps.mongo_client, "stream_elements_commands", dict(document))

    def configured(guild_id, key, *args, **kwargs):
        if key != "stream_elements_commands":
            return {}
        return wait(data().guild_cogs.find_cog_by_guild_id(str(guild_id), key))

    asked = []

    def channel_info(name):
        asked.append(name)
        return {"_id": f"se-{name}"}

    def commands(channel_id):
        if channel_id != "se-gaules":
            return {"statusCode": 404, "error": "Not Found"}
        return [{"command": "mouse", "reply": REPLY, "enabled": True}]

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient, "get_channel_info", staticmethod(channel_info)
    )
    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(commands)
    )
    return SimpleNamespace(guild=guild, asked=asked)


async def test_an_old_document_without_its_channel_still_answers_ke_commands(
    deps, an_old_document
):
    """A document saved without its StreamElements channel finds it once and keeps it.

    Broke as: the dev bot saved StreamElements documents without `channel_id`
    (the `is_dev` skip of `_with_channel`), and the three read paths (a `ke!`
    command in chat, the panel's command list and the panel's count) read
    `channel_id` straight from the document: None, so StreamElements was asked for
    `/bot/commands/None/public`, answered 404, and nobody got an answer.

    Shared behaviour: `channel_of` (`app/commands/stream_elements/service.py`), the one way
    the read paths learn the channel. Consumer that exposed it: stream_elements_commands
    on the dev bot.

    Guaranteed: a document without its channel still answers, the channel is looked
    up once from the streamer and written back to the document, and the next
    command reads it from there.
    """
    guild = an_old_document.guild
    member = member_without_a_picture(guild)

    first = await ask(deps.bot, guild, member, "ks!mouse")
    second = await ask(deps.bot, guild, member, "ks!mouse")

    assert reply_of(first).description == REPLY
    assert reply_of(second).description == REPLY
    stored = await data().guild_cogs.find_cog_by_guild_id(
        str(guild.id), "stream_elements_commands"
    )
    assert stored["state"]["channel_id"] == "se-gaules", (
        "the channel was not written back"
    )
    assert an_old_document.asked == ["gaules"], (
        "the channel was looked up on every message"
    )


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(ConnectionError("StreamElements is down"), id="outage"),
        pytest.param({"statusCode": 404, "error": "Not Found"}, id="unknown-streamer"),
    ],
)
async def test_a_channel_lookup_that_failed_is_not_asked_again_on_every_message(
    deps, an_old_document, monkeypatch, answer
):
    """A failed lookup of the streamer's channel waits before StreamElements is asked again.

    Broke as: `channel_of` (`app/commands/stream_elements/service.py`) looks the channel up
    through `find_channel` for a document saved without it, and a lookup that failed
    (StreamElements down, or a streamer it does not know) was never remembered, so
    every message with the prefix asked StreamElements again for the same channel.

    Shared behaviour: `channel_of`, read by the `ke!` listener, the panel's command
    list and the panel's count; the channel's failure mark in Redis
    (`REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE`, `STREAM_ELEMENTS_CHANNEL_FAILED_SECONDS`).
    Consumer that exposed it: stream_elements_commands, the architecture review of
    the beta.2 feedback.

    Guaranteed: while a lookup failed a few minutes ago, the next messages get no
    reply and StreamElements is asked for the channel once, not once per message.
    """

    def channel_info(name):
        an_old_document.asked.append(name)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        StreamElementsClient, "get_channel_info", staticmethod(channel_info)
    )
    guild = an_old_document.guild
    member = member_without_a_picture(guild)

    messages = [await ask(deps.bot, guild, member, "ks!mouse") for _message in range(3)]

    assert all(message._reply.await_count == 0 for message in messages)
    assert an_old_document.asked == ["gaules"], (
        f"StreamElements was asked {len(an_old_document.asked)} times for one channel"
    )


async def test_a_failed_channel_lookup_is_marked_for_five_minutes(
    deps, an_old_document, monkeypatch
):
    def channel_info(name):
        raise ConnectionError("StreamElements is down")

    monkeypatch.setattr(
        StreamElementsClient, "get_channel_info", staticmethod(channel_info)
    )
    guild = an_old_document.guild

    await ask(deps.bot, guild, member_without_a_picture(guild), "ks!mouse")

    channel = Commands.REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE.format(streamer="gaules")
    warned = Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE.format(streamer="gaules")
    assert deps.redis_client.ttl(channel) == 60 * 5
    assert deps.redis_client.ttl(warned) == 60 * 30


def _down(channel_id):
    raise ConnectionError("StreamElements is down")


@pytest.fixture
def stream_elements_down(stream_elements_on, monkeypatch):
    """StreamElements does not answer the command list of `gaules`."""
    monkeypatch.setattr(StreamElementsClient, "get_chat_commands", staticmethod(_down))


@pytest.fixture
def no_commands(stream_elements_on, monkeypatch):
    """`gaules` has no active command on StreamElements."""
    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(lambda channel_id: [])
    )


PANEL = {"streamer": "gaules", "state": {"channel_id": "se-gaules"}, "enabled": True}


async def _open_the_command_list(scenario_factory, locale="pt-br"):
    scenario = await scenario_factory(locale=locale).start_manager(
        "stream_elements_commands", PANEL
    )
    await scenario.click(
        ml("stream_elements_commands.ui.buttons.commands.label", locale)
    )
    sent = ("send", "followup_send")
    return [event for event in scenario.outputs if event.get("kind") in sent][-1]


async def test_the_command_list_is_answered_before_stream_elements_is_asked(
    scenario_factory, deps, stream_elements_on, monkeypatch
):
    """Broke as (step 52 round 4, performance review): the panel's Commands button
    asked StreamElements for the list before it answered the click, and gave up the
    first answer to do so, so a StreamElements slower than Discord's three seconds
    lost the click with "Unknown interaction" (10062). Shared behaviour: a records
    list and its pages sent as the followup of a deferred click (`RecordsBrowser.send`,
    `PaginationView.send`). Consumer that exposed it: stream_elements_commands.
    Guaranteed: the click is answered while StreamElements is still being asked,
    and the list arrives once it answers."""
    asked, answer = threading.Event(), threading.Event()

    def slow(channel_id):
        asked.set()
        answer.wait(5)
        return [{"command": "mouse", "reply": REPLY, "enabled": True}]

    scenario = await scenario_factory(locale="pt-br").start_manager(
        "stream_elements_commands", PANEL
    )
    deps.redis_client.delete(
        Commands.CACHE_STREAM_ELEMENTS_COMMANDS.format(channel_id="se-gaules")
    )
    monkeypatch.setattr(StreamElementsClient, "get_chat_commands", staticmethod(slow))
    label = ml("stream_elements_commands.ui.buttons.commands.label", "pt-br")
    seen = len(scenario.outputs)

    click = asyncio.ensure_future(scenario.click(label))
    for _ in range(200):
        if asked.is_set():
            break
        await asyncio.sleep(0.005)
    kinds = [event["kind"] for event in scenario.outputs[seen:]]
    answer.set()
    await click

    assert asked.is_set(), "StreamElements was never asked"
    assert "defer" in kinds, f"nothing answered the click while waiting: {kinds}"
    listed = [
        event for event in scenario.outputs[seen:] if event["kind"] == "followup_send"
    ]
    assert listed and listed[-1]["ephemeral"] is True


async def test_a_typed_streamer_costs_one_twitch_request(scenario_factory, deps):
    """Broke as (step 52 round 4, performance review): the streamer modal asked
    Twitch's `/users?login=` twice, once for the id and once for the picture.
    Guaranteed: one Twitch request per streamer typed."""
    deps.twitch.add_user("shroud", user_id="37402112")
    scenario = await scenario_factory(locale="pt-br").start("stream_elements_commands")
    await scenario.confirm()
    deps.twitch.get_user_info_calls.clear()

    await submit_streamer(scenario, "shroud")

    assert deps.twitch.get_user_info_calls == ["shroud"]
    await scenario.finish()


async def test_twitch_and_stream_elements_are_asked_at_once(
    scenario_factory, deps, monkeypatch
):
    """Broke as (step 52 round 4, performance review): the streamer modal asked
    Twitch, then StreamElements, one after the other (2.3 to 3.4 seconds measured).
    Guaranteed: StreamElements is asked while Twitch has not answered yet."""
    deps.twitch.add_user("shroud", user_id="37402112")
    stream_elements_asked = threading.Event()
    twitch_saw = []
    looking_up = deps.twitch.get_user_info

    def slow_twitch(login):
        twitch_saw.append(stream_elements_asked.wait(2))
        return looking_up(login)

    def channel(name):
        stream_elements_asked.set()
        return {"_id": f"se-{name}"}

    monkeypatch.setattr(deps.twitch, "get_user_info", slow_twitch)
    monkeypatch.setattr(StreamElementsClient, "get_channel_info", staticmethod(channel))
    scenario = await scenario_factory(locale="pt-br").start("stream_elements_commands")
    await scenario.confirm()

    await submit_streamer(scenario, "shroud")

    assert twitch_saw == [True], "Twitch answered before StreamElements was asked"
    await scenario.finish()


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(requests.ConnectionError("Twitch did not answer"), id="no_answer"),
        pytest.param(
            requests.HTTPError("Twitch's users answered 503"), id="error_answer"
        ),
    ],
)
async def test_a_twitch_outage_on_the_streamer_step_is_told_as_an_outage(
    scenario_factory, deps, monkeypatch, failure
):
    """Broke as (PR #72 architecture review): StreamElements kept its own copy of the
    Twitch account lookup, which read any Twitch failure as a streamer with no id, so
    during a Twitch outage the admin was told the streamer does not exist, and the card
    kept that answer, so trying again said the same.

    Shared behaviour: the Twitch account lookup (`app/integrations/twitch/accounts.py`)
    and the lookup answer that marks a failed service unavailable
    (`app/forms/features/subscriptions.py`), read by the `registered_and_found`
    validators. Consumer that exposed it: stream_elements_commands.

    Guaranteed: a Twitch that does not answer, or answers with an error, shows the
    generic error and never "streamer not found", and once Twitch answers again the same
    name is found.
    """
    deps.twitch.add_user("gaules", user_id="181077473")
    answering = deps.twitch.get_user_info

    def twitch_is_down(login):
        raise failure

    monkeypatch.setattr(deps.twitch, "get_user_info", twitch_is_down)
    scenario = await scenario_factory(locale="pt-br").start("stream_elements_commands")
    await scenario.confirm()

    await submit_streamer(scenario, "gaules")

    scenario.expect_error(ml("errors.generic.message", "pt-br"))
    not_found = ml("errors.streamer_not_found.message", "pt-br")
    told = [
        str((event.get("embed") or {}).get("description")) for event in scenario.outputs
    ]
    assert not any(not_found in text for text in told), "the outage read as not found"

    monkeypatch.setattr(deps.twitch, "get_user_info", answering)
    await submit_streamer(scenario, "gaules")

    assert scenario.answers.get("streamer") == "gaules"
    await scenario.finish()


async def test_the_commands_button_sits_beside_the_loaded_commands(
    scenario_factory, no_commands
):
    """N1 (beta.2 round 2): the command list opens from a button beside the
    "Comandos carregados" block, inside the card, not from the bottom row."""
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "stream_elements_commands", PANEL
    )
    label = ml(
        "stream_elements_commands.ui.buttons.commands.label",
        "pt-br",
    )
    title = ml("stream_elements_commands.command.panel.info.title", "pt-br")
    card, *rows = scenario.current_message.view.children

    beside = [
        item
        for item in walk_items(card)
        if isinstance(item, discord.ui.Section)
        and getattr(item.accessory, "label", None) == label
    ]
    assert beside, "the Commands button is not inside the card"
    assert title in beside[0].children[0].content
    bottom = [button.label for row in rows for button in row.children]
    assert label not in bottom, bottom


async def test_a_stream_elements_failure_answers_the_panel_in_the_error_format(
    scenario_factory, stream_elements_down
):
    """The panel's command list tells a StreamElements failure from a streamer without commands.

    Broke as: `_channel_commands` (`app/commands/stream_elements/service.py`) answered `{}`
    for a payload that was not a list (a 404) and let a connection error through,
    so the panel's Commands button said "no active commands" while StreamElements
    was down, or failed outright; and "no active commands" itself was raw plain
    text, not one of Keiko's embeds.

    Shared behaviour: `StreamElementsUnavailable` and `_channel_commands`, read by
    the panel's list, the panel's count and the `ke!` listener; the error format of
    `response_error_embed`. Consumer that exposed it: stream_elements_commands
    (beta.2 feedback se-3).

    Guaranteed: a failure answers with Keiko's error embed asking to try again
    later, a streamer without commands with an embed, and neither is raw text.
    """
    sent = await _open_the_command_list(scenario_factory)

    embed = sent.get("embed") or {}
    assert sent["ephemeral"] is True
    assert not sent.get("content"), f"the failure was raw text: {sent.get('content')!r}"
    assert embed.get("color") == 0xFF0000
    assert str(embed.get("title")).startswith("🚨 ")
    assert ml("stream_elements_commands.ui.errors.unavailable.message", "pt-br") in str(
        embed.get("description")
    )


async def test_a_streamer_without_commands_gets_an_embed_not_raw_text(
    scenario_factory, no_commands
):
    sent = await _open_the_command_list(scenario_factory)

    embed = sent.get("embed") or {}
    empty = ml("stream_elements_commands.ui.records.commands.empty", "pt-br")
    assert not sent.get("content"), (
        f"the empty list was raw text: {sent.get('content')!r}"
    )
    assert str(embed.get("description")).startswith(
        empty.replace("$streamer", "gaules")
    )
    assert embed.get("color") != 0xFF0000


async def test_ke_commands_tells_a_failure_from_an_empty_list(
    deps, stream_elements_down, monkeypatch
):
    guild = english_guild()
    member = member_without_a_picture(guild)

    failed = await ask(deps.bot, guild, member, "ks!commands")

    embed = reply_of(failed)
    assert embed.title.startswith("🚨 ")
    assert ml("stream_elements_commands.ui.errors.unavailable.message", "en-us") in (
        embed.description
    )

    monkeypatch.setattr(
        StreamElementsClient, "get_chat_commands", staticmethod(lambda channel_id: [])
    )
    empty = await ask(deps.bot, guild, member, "ks!commands")

    assert empty._reply.await_count == 0, "an empty list is not a failure"


async def test_ke_commands_still_lists_the_commands_while_twitch_is_down(
    deps, streamer_commands, monkeypatch
):
    """Broke as (PR #72 architecture review): the chat list asked Twitch for the
    streamer's picture with a Twitch lookup of its own and let its failure end the
    reply, so a Twitch outage left `ks!commands` unanswered. Shared behaviour: the
    Twitch account lookup (`app/integrations/twitch/accounts.py`). Consumer that
    exposed it: stream_elements_commands. Guaranteed: the list comes from
    StreamElements and still answers, only without the streamer's picture."""

    def twitch_is_down(login):
        raise requests.ConnectionError("Twitch did not answer")

    monkeypatch.setattr(deps.twitch, "get_user_info", twitch_is_down)
    guild = english_guild()

    message = await ask(deps.bot, guild, member_without_a_picture(guild), "ks!commands")

    listed = reply_of(message)
    assert "!mouse" in [field.name for field in listed.fields]
    assert listed.thumbnail.url is None


async def test_a_failure_leaves_one_warning_per_streamer(
    deps, stream_elements_down, log_channels, monkeypatch
):
    """The admin hears of a StreamElements outage once, not once per message."""
    guild = english_guild()
    member = member_without_a_picture(guild)

    for _message in range(3):
        await ask(deps.bot, guild, member, "ks!commands")

    warned = [
        embed
        for embed in log_channels.logs.embeds
        if "StreamElements" in str(embed.description) + str(embed.title)
    ]
    assert len(warned) == 1, f"{len(warned)} warnings for one outage"
    assert "gaules" in str(warned[0].description) + str(warned[0].title)
    assert log_channels.errors.embeds == [], "an outage is not an error of Keiko's"


async def test_an_outage_warns_again_only_once_its_mark_in_redis_is_gone(
    deps, stream_elements_down, log_channels
):
    """The warning of an outage follows a mark claimed in Redis, not a process.

    Broke as: `warn_unavailable` (`app/commands/stream_elements/service.py`) remembered
    when it last warned in a module-level dict, so every process (and every
    restart) warned again on its own clock, and the channel lookup's failure mark
    borrowed its TTL from "no commands".

    Shared behaviour: `warn_unavailable` with `Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE`
    and `Commands.STREAM_ELEMENTS_FAILURE_SECONDS`, and the channel lookup's own
    `REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE` with `STREAM_ELEMENTS_CHANNEL_FAILED_SECONDS`,
    met by the `ke!` listener, the panel's command list and the panel's count.
    Consumer that exposed it: stream_elements_commands (review fixes K2, item 7).

    Guaranteed: one warning while its mark lives (30 minutes), whatever process
    meets the failure, a new one once the mark expired; a failed command fetch
    never marks the channel lookup failed, whose own mark lasts 5 minutes.
    """
    guild = english_guild()
    member = member_without_a_picture(guild)
    mark = Commands.REDIS_STREAM_ELEMENTS_WARNED_THROTTLE.format(streamer="gaules")
    channel = Commands.REDIS_STREAM_ELEMENTS_CHANNEL_THROTTLE.format(streamer="gaules")

    def warnings():
        return [
            embed
            for embed in log_channels.logs.embeds
            if "StreamElements" in str(embed.description) + str(embed.title)
        ]

    await ask(deps.bot, guild, member, "ks!commands")
    assert deps.redis_client.get(mark), "the warning left no mark in Redis"
    assert deps.redis_client.ttl(mark) == 60 * 30
    assert not deps.redis_client.get(channel), "a failed fetch blocked channel lookups"
    await ask(deps.bot, guild, member, "ks!commands")
    assert len(warnings()) == 1

    deps.redis_client.delete(mark)
    await ask(deps.bot, guild, member, "ks!commands")

    assert len(warnings()) == 2, "the outage was not told again once its mark expired"


@pytest.fixture
def two_pages_of_commands(mock_cache, monkeypatch):
    """`gaules` answers one command more than a page holds."""

    def configured(guild_id, key, *args, **kwargs):
        if key == "stream_elements_commands":
            return {
                "streamer": "gaules",
                "state": {"channel_id": "se-gaules"},
                "enabled": True,
            }
        return {}

    mock_cache.side_effect = configured
    commands = [
        {"command": f"command{index}", "reply": f"reply {index}", "enabled": True}
        for index in range(ViewConstants.COMMANDS_PAGE_SIZE + 1)
    ]
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(lambda channel_id: commands),
    )


def _arrows(view):
    return [
        view.first_page_button.disabled,
        view.prev_button.disabled,
        view.next_button.disabled,
        view.last_page_button.disabled,
    ]


@pytest.mark.shared_contract("manager_form")
async def test_the_chat_list_opens_on_page_one_and_stops_at_the_last(
    deps, two_pages_of_commands
):
    """The command list asked in chat opens on page 1 and stops at the last.

    Broke as: `ks!commands` replied through `PaginationWithoutInteractionView`, a copy of
    `PaginationView` that drew its first page without disabling any arrow, so `<` and
    `|<` were live on page 1: a press went to "Page 0 / 2" and on to the pages counted
    from the end.

    Shared behaviour: `PaginationView` (`app/ui/pagination.py`), which now also replies to
    a chat message (`reply`), and `RecordsBrowser.reply` (`app/ui/records.py`), which
    draws a records list as that reply. Consumer that exposed it:
    stream_elements_commands (the duplicate view's removal).

    Guaranteed: the chat list opens with its back arrows disabled, its forward arrows
    lead to the last page and stop there, and each press edits the reply itself.
    """
    guild = english_guild()
    member = member_without_a_picture(guild)
    sent = MagicMock(edit=AsyncMock())

    async def replied(*_args, **_kwargs):
        return sent

    message = create_message(
        content="ks!commands", author=member, channel=guild.text_channels[0]
    )
    message._reply.side_effect = replied

    await Events(deps.bot).on_message(message)

    reply = message._reply.await_args.kwargs
    view = reply["view"]
    assert reply["embed"].footer.text == "• Page 1 / 2"
    assert _arrows(view) == [True, True, False, False]

    await view.next_button.callback(MockInteraction(member, guild))

    shown = sent.edit.await_args.kwargs
    assert shown["embed"].footer.text == "• Page 2 / 2"
    assert _arrows(shown["view"]) == [False, False, True, True]


@pytest.mark.shared_contract("manager_form")
async def test_a_list_of_one_page_offers_no_arrow(deps, mock_cache, monkeypatch):
    def configured(guild_id, key, *args, **kwargs):
        if key == "stream_elements_commands":
            return {"streamer": "gaules", "state": {"channel_id": "se-gaules"}}
        return {}

    mock_cache.side_effect = configured
    monkeypatch.setattr(
        StreamElementsClient,
        "get_chat_commands",
        staticmethod(
            lambda channel_id: [{"command": "mouse", "reply": "G Pro", "enabled": True}]
        ),
    )
    guild = english_guild()

    message = await ask(deps.bot, guild, member_without_a_picture(guild), "ks!commands")

    assert _arrows(message._reply.await_args.kwargs["view"]) == [True, True, True, True]


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
def test_the_review_and_the_panel_name_the_loaded_commands_alike(locale):
    """Broke as: the review counted the streamer's commands as "Comandos ativos"
    and the panel headed the same count "Comandos carregados". Shared behaviour:
    the review's `lines` of the form and the panel's info title of the copy.
    Consumer that exposed it: stream_elements_commands (step 52 round 3 critic,
    N5). Guaranteed: the review and the panel give the streamer's commands one
    name."""
    from app.forms.form.form_yaml import registry

    review = registry.get("stream_elements_commands").steps[-1]
    [counted] = [
        line for line in review.lines if line.answer == "stream_elements_commands_count"
    ]
    title = ml("stream_elements_commands.command.panel.info.title", locale)

    assert counted.label.get(locale) == title
