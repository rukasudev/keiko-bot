"""A synchronous call inside a coroutine stops the whole bot, not one command.

Everything runs on one event loop: the gateway heartbeat, every interaction,
every listener. `requests`, `pymongo` and `time.sleep` are all synchronous, so a
coroutine that reaches them directly freezes the bot for as long as they take.

Production showed both halves of the damage:

- 52 `heartbeat blocked for more than 20 seconds` warnings in one day, each with
  `on_message -> check_message -> get_cog_data_or_populate -> find_one` in the
  traceback, ending in two restarts;
- a `10062 Unknown interaction` on a guild that had just subscribed a youtuber.
  Discord gives an interaction three seconds to be acknowledged, and two
  `requests.post` calls had already spent them. The youtuber was saved; the
  person saw "This interaction failed" and started over.

These tests do not assert that a helper was called. They run the real entry
point against a call that blocks, and count how many times the event loop came
back to life while it ran. A blocked loop cannot count.
"""

import ast
import asyncio
import os
import socket
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import redis
import requests
from pyrage import x25519

from app.commands.block_links import service as block_links
from app.commands.roles import service as default_roles
from app.commands.stream_elements import service as stream_elements
from app.commands.twitch import service as notifications_twitch
from app.commands.welcome import service as welcome_messages
from app.constants import DBConfigs
from app.core import (
    analytics,
    analytics_writer,
    debug_logs,
    logs_archive,
)
from app.core.jobs import Analytics
from app.data import data
from app.decorators import keiko_command
from tests.behavioral.flows.report import reporting, send_report
from tests.generators.events import record_event
from tests.generators.moderations import seed_cog
from tests.helpers.loop import (
    BLOCKING_SECONDS,
    MIN_TICKS,
    blocking,
    blocking_rows,
    slow,
    ticks_while,
)
from tests.mocks import create_member, create_message
from tests.mocks.discord import MockInteraction, the_tree_checks
from tests.mocks.web import png, respond

pytestmark = [
    pytest.mark.behavioral,
    pytest.mark.shared_contract("event_loop"),
    pytest.mark.slow,
]

REAL_DRAW_BANNER = welcome_messages.draw_banner


@pytest.fixture
def slow_settings(deps, monkeypatch):
    """The real settings read over a Redis that blocks and a Mongo that is slow, so a
    miss costs both; the feature it finds is off."""
    monkeypatch.setattr(deps.redis_client, "get", blocking(None))
    monkeypatch.setattr(
        data().guild_cogs, "find_cog_by_guild_id", slow({"enabled": False})
    )


async def test_a_settings_miss_reads_mongo_on_the_callers_loop(deps, monkeypatch):
    """A miss sent a worker thread to wait on the loop for Mongo; it is awaited where
    it is asked now, with no thread in between."""
    from app.core import cache

    asked_from = (asyncio.get_running_loop(), threading.current_thread())
    read_from = []

    async def find(guild_id, cog):
        read_from.append((asyncio.get_running_loop(), threading.current_thread()))
        return None

    monkeypatch.setattr(data().guild_cogs, "find_cog_by_guild_id", find)

    assert await cache.read_cog_data("4242", "block_links") is None
    assert read_from == [asked_from], "the Mongo read ran on another thread's loop"


async def test_checking_a_message_never_freezes_the_bot(
    deps, slow_settings, guild, bot, channel, member, monkeypatch
):
    """`on_message` runs for every message in every guild, and it reads Mongo."""
    message = create_message(content="hello", author=member, channel=channel)

    ticks = await ticks_while(block_links.check_message(str(guild.id), message))

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: the gateway heartbeat was "
        f"blocked for the whole read, which is what restarted the bot on 31/08"
    )


async def test_a_prefixed_message_no_command_matches_never_freezes_the_bot(
    deps, slow_settings, guild, bot, channel, member
):
    """`Events.on_message` reads the server's features before it hints."""
    import discord

    from app.core.events import Events

    guild.preferred_locale = discord.Locale.american_english
    message = create_message(content="ks!mouse", author=member, channel=channel)

    ticks = await ticks_while(Events(bot).on_message(message))

    assert ticks >= MIN_TICKS


async def test_a_stream_elements_command_never_freezes_the_bot(
    deps, slow_settings, guild, bot, channel, member, monkeypatch
):
    message = create_message(content="ks!mouse", author=member, channel=channel)

    ticks = await ticks_while(
        stream_elements.check_message(str(guild.id), message, "ks!")
    )

    assert ticks >= MIN_TICKS


async def test_answering_a_stream_elements_command_never_freezes_the_bot(
    deps, mock_cache, guild, bot, channel, member, monkeypatch
):
    """The cache read is not the only blocking call on this path.

    A `ks!` command that misses the cache goes to the StreamElements API over
    `requests`, from the same coroutine, right after the read that was fixed.
    """
    mock_cache.return_value = {
        "streamer": "gaules",
        "channel_id": "c1",
        "enabled": True,
    }
    monkeypatch.setattr(
        "app.commands.stream_elements.service.get_reply_in_cache_or_populate",
        blocking(None),
    )
    message = create_message(content="ks!mouse", author=member, channel=channel)

    ticks = await ticks_while(
        stream_elements.check_message(str(guild.id), message, "ks!")
    )

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: the API call beside the cache "
        f"read blocks the gateway just the same"
    )


async def test_listing_stream_elements_commands_never_freezes_the_bot(
    deps, mock_cache, guild, bot, channel, member, monkeypatch
):
    mock_cache.return_value = {
        "streamer": "gaules",
        "channel_id": "c1",
        "enabled": True,
    }
    monkeypatch.setattr(
        "app.commands.stream_elements.service.get_commands_in_cache_or_populate",
        blocking([]),
    )
    message = create_message(content="ks!commands", author=member, channel=channel)

    ticks = await ticks_while(
        stream_elements.check_message(str(guild.id), message, "ks!")
    )

    assert ticks >= MIN_TICKS


async def test_the_heartbeat_ping_never_freezes_the_bot(monkeypatch):
    """The ping says the bot is alive; waiting for it on the loop would make it a lie."""
    from app.core.monitoring import Heartbeat

    monkeypatch.setattr(
        requests, "get", blocking(SimpleNamespace(raise_for_status=lambda: None))
    )
    beating = Heartbeat(
        SimpleNamespace(
            config=SimpleNamespace(
                HEARTBEAT_URL="https://hc-ping.example/token", APP_VERSION="dev"
            )
        )
    )

    ticks = await ticks_while(Heartbeat.beat.coro(beating))

    assert ticks >= MIN_TICKS


async def test_a_birthday_reminder_never_freezes_the_bot(deps, monkeypatch):
    """The webhook job runs on the loop: reading the birthdays and claiming each one block."""
    from app.commands.birthdays import celebration as birthday_handler
    from app.commands.birthdays.service import save_birthday_config
    from app.core.servers import set_feature_enabled

    guild_id = str(deps.guild.id)
    channel = deps.guild.text_channels[0]
    create_member(deps.guild, id=555, name="Tester")
    await save_birthday_config(guild_id, str(channel.id), False)
    await set_feature_enabled(guild_id, "reminders_birthday", True)
    monkeypatch.setattr(birthday_handler, "bot", deps.bot)
    birthday = {"guild_id": guild_id, "user_id": "555", "date": "03-15", "state": {}}
    schedule = {"_id": f"birthday:{guild_id}:03-15", "kind": "birthday"}
    schedules, members = deps.data.keiko_schedules, deps.data.guild_members
    monkeypatch.setattr(schedules, "find_schedules_by_reminder", slow([schedule]))
    monkeypatch.setattr(schedules, "set_schedule_due", slow(1))
    monkeypatch.setattr(members, "find_members_by_option", slow([birthday]))
    monkeypatch.setattr(members, "claim_member_state", slow(True))

    ticks = await ticks_while(
        birthday_handler.process_birthday_webhook("reminder-1", "03-15")
    )

    assert ticks >= MIN_TICKS
    assert len(channel._sent_messages) == 1, "the job reached the claim and the message"


async def test_renewing_the_youtube_subscriptions_at_start_never_freezes_the_bot(
    deps, monkeypatch
):
    """The start renews every followed channel: one Mongo read and two calls to Google each."""
    from app.commands.youtube.cog import YoutubeRenewals

    deps.bot.config.is_dev = lambda: False
    deps.bot.config.YOUTUBE_HUB_SECRET = "hub-secret"
    deps.youtube.add_channel("UC-pewdiepie", "PewDiePie", custom_url="@pewdiepie")
    monkeypatch.setattr(
        "app.integrations.youtube.hub.platform_followed",
        slow(["pewdiepie"]),
    )

    ticks = await ticks_while(YoutubeRenewals(deps.bot).resubscribe_youtube())

    assert ticks >= MIN_TICKS
    assert deps.youtube.subscribe_calls == ["UC-pewdiepie"], (
        "the renewal reached the hub"
    )


async def test_waiting_for_a_stream_never_freezes_the_bot(deps, monkeypatch):
    """The retry loop sleeps 15 seconds at a time, twice, between Twitch calls."""
    monkeypatch.setattr(
        "app.commands.twitch.service.wait_for_stream_info", blocking(None)
    )

    ticks = await ticks_while(
        notifications_twitch.handle_send_streamer_notification("gaules")
    )

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: a `time.sleep` in a coroutine "
        f"stops the gateway, not just this notification"
    )


async def test_subscribing_a_youtuber_never_freezes_the_bot(deps, monkeypatch):
    """The reported bug: two blocking POSTs between the click and the ack.

    The platform commits an added item through its feature module, whose
    subscribe sends its calls to YouTube to a worker thread; a blocking
    lookup and hub POST must still leave the loop free to acknowledge it.
    """
    from datetime import datetime, timezone

    from app.forms.features import feature_for
    from app.forms.features.feature import CommitContext
    from app.forms.form.form_state import Answer

    deps.bot.config.is_dev = lambda: False
    seed_cog(
        deps.mongo_client,
        "notifications_youtube_video",
        {
            "guild_id": "123456789",
            "enabled": True,
            "notifications": {"style": "composition", "values": []},
        },
    )
    feature = feature_for("notifications_youtube_video")
    monkeypatch.setattr(
        deps.youtube, "get_channel_id_from_username", blocking("UC-sondure")
    )
    monkeypatch.setattr(
        deps.youtube,
        "subscribe_to_new_video_event",
        blocking(SimpleNamespace(status_code=202)),
    )
    context = CommitContext(
        "123456789", "555", "pt-br", {}, datetime.now(timezone.utc), "slash", "s1"
    )
    item = {
        "channel": Answer("100"),
        "youtuber": Answer("sondureacts"),
        "notification_messages": Answer("oi"),
    }

    ticks = await ticks_while(feature.commit("add_item", {"answers": item}, context))

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: Discord's three second budget "
        f"is spent inside the subscribe, so the acknowledgement arrives too late"
    )


async def test_a_member_joining_a_welcome_server_never_freezes_the_bot(
    deps, slow_settings, guild, bot, member
):
    """`on_member_join` reads the welcome configuration for every new member."""

    ticks = await ticks_while(welcome_messages.send_welcome_message(member))

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: every member join froze the "
        f"gateway for the whole configuration read"
    )


async def test_a_member_joining_a_call_never_freezes_the_bot(
    deps, guild, bot, member, monkeypatch
):
    """`on_voice_state_update` runs for every member who joins, leaves or mutes in
    every call, and reads the server's XP settings and time zone."""
    from app.core.events import Events
    from tests.behavioral.flows.levels import ENABLED as LEVELS
    from tests.mocks.discord import MockVoiceChannel, voice_change

    monkeypatch.setattr(deps.redis_client, "get", blocking(None))
    monkeypatch.setattr(data().guild_cogs, "find_cog_by_guild_id", slow(LEVELS))
    lounge = guild.add_voice_channel(MockVoiceChannel(id=300, name="Lounge"))
    before, after = voice_change(member, lounge)

    ticks = await ticks_while(Events(bot).on_voice_state_update(member, before, after))

    assert ticks >= MIN_TICKS


async def test_a_member_joining_a_default_roles_server_never_freezes_the_bot(
    deps, slow_settings, guild, bot, member
):

    ticks = await ticks_while(default_roles.set_on_member_join(member))

    assert ticks >= MIN_TICKS


async def test_syncing_default_roles_never_freezes_the_bot(
    deps, slow_settings, guild, bot, interaction
):

    ticks = await ticks_while(default_roles.set_on_default_roles_sync(interaction))

    assert ticks >= MIN_TICKS


async def test_previewing_a_welcome_message_never_freezes_the_bot(
    deps, slow_settings, guild, bot, interaction
):

    ticks = await ticks_while(
        welcome_messages.send_welcome_message_preview(interaction, [])
    )

    assert ticks >= MIN_TICKS


async def test_checking_why_a_link_passed_never_freezes_the_bot(
    deps, slow_settings, guild, bot, channel, member, interaction
):
    message = create_message(
        content="https://example.com", author=member, channel=channel
    )

    ticks = await ticks_while(block_links.send_link_check_message(interaction, message))

    assert ticks >= MIN_TICKS


async def test_drawing_a_welcome_banner_never_freezes_the_bot(
    deps, mock_cache, guild, bot, channel, monkeypatch
):
    """A member join draws a banner: two image downloads, then the drawing."""

    def slow_download(url, *args, **kwargs):
        if "/avatars/" in url:
            time.sleep(BLOCKING_SECONDS)
        return respond(url, png())

    monkeypatch.setattr(welcome_messages, "draw_banner", REAL_DRAW_BANNER)
    monkeypatch.setattr(requests, "get", slow_download)
    mock_cache.return_value = {
        "welcome_messages_channel": {"values": str(channel.id)},
        "welcome_messages": {"values": "Welcome {user}!"},
        "welcome_messages_title": "Welcome!",
        "welcome_design": "server_blur",
    }
    member = create_member(guild, id=880011, name="Slowpoke")
    member._user = SimpleNamespace(id=880011)

    ticks = await ticks_while(welcome_messages.send_welcome_message(member))

    channel.assert_message_sent()
    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times: the avatar download ran on the "
        f"loop, freezing the bot on every member join"
    )


def test_a_stalled_redis_gives_up_instead_of_holding_a_thread(monkeypatch):
    """Cache reads run in threads; a Redis that never answers must not keep them."""
    from app import connect_redis

    monkeypatch.setattr(DBConfigs, "REDIS_SOCKET_TIMEOUT_SECONDS", 0.2)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    accepted = []

    def serve():
        while True:
            try:
                accepted.append(listener.accept()[0])
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()
    try:
        client = connect_redis(f"redis://127.0.0.1:{listener.getsockname()[1]}/0")
        started = time.monotonic()
        with pytest.raises(redis.exceptions.TimeoutError):
            client.get("cache:cog:1:block_links")
        assert time.monotonic() - started < 3
    finally:
        listener.close()
        for connection in accepted:
            connection.close()


TRANSLATED = {
    "src": "🇧🇷",
    "dest": "🇺🇸",
    "original": "bom dia",
    "translated_message": "good morning",
}


@pytest.fixture
def translate(deps, guild, monkeypatch):
    from app.commands.translate.cog import Translate
    from app.integrations.google_translate import GoogleTranslate

    interaction = MockInteraction(user=create_member(guild), guild=guild)
    answered_before_google = []

    async def run(text, google_answers=None):
        def translate(content, locale):
            answered_before_google.append(
                [dict(answer) for answer in interaction._responses]
            )
            return google_answers

        monkeypatch.setattr(GoogleTranslate, "translate", staticmethod(translate))
        message = create_message(guild.text_channels[0], create_member(guild), text)
        message.jump_url = "https://discord.com/channels/1/2/3"
        await the_tree_checks(interaction)
        await Translate.translate_message(SimpleNamespace(), interaction, message)

    return SimpleNamespace(
        run=run, interaction=interaction, before_google=answered_before_google
    )


@pytest.mark.regression
@pytest.mark.parametrize(
    "google_answers", [TRANSLATED, None], ids=["translated", "google-failed"]
)
async def test_a_translation_is_acknowledged_before_it_waits_on_google(
    translate, google_answers
):
    """A translation Google takes its time on still reaches the person who asked for it.

    Reported in the v1 review of the loop and runtime PR: the message context menu answered
    only once Google had, and Discord drops an interaction nobody acknowledged within three
    seconds. With the time limits every outside call now has, a translation may take up to
    five seconds to detect the language and then the read of the translation itself, so a
    slow Google meant "The application did not respond" instead of the translation.

    Shared behaviour: `Translate.translate_message`, the Translate message context menu.
    Exposed by: the time limits of the shared HTTP client and of the language detection.

    Guaranteed: the two checks that need no outside call answer at once; anything that
    waits on Google is acknowledged first, privately and with Discord's thinking indicator,
    and its answer, the translation or the error, follows up privately.
    """
    await translate.run("bom dia", google_answers)

    [answered] = translate.before_google
    assert [answer["type"] for answer in answered] == ["defer"], (
        "Discord hears from Keiko first"
    )
    translate.interaction.response.defer.assert_awaited_once_with(
        ephemeral=True, thinking=True
    )
    final = translate.interaction.get_last_response()
    assert final["type"] == "followup_send" and final["ephemeral"] is True
    assert final["embed"] is not None


@pytest.mark.regression
@pytest.mark.parametrize(
    "text", ["   ", "https://keiko.gg"], ids=["empty", "only-a-link"]
)
async def test_a_message_with_nothing_to_translate_is_answered_at_once(translate, text):
    await translate.run(text)

    assert translate.before_google == [], "Google is never asked"
    translate.interaction.response.defer.assert_not_awaited()
    answer = translate.interaction.get_last_response()
    assert answer["type"] == "send_message" and answer["ephemeral"] is True


def interaction_in(guild, user=None, command=None):
    interaction = MockInteraction(user=user or create_member(guild), guild=guild)
    interaction.command = command
    interaction.client = SimpleNamespace(app_commands=[])
    return interaction


def slow_reads(repository, method, monkeypatch):
    """A repository whose every `method` takes as long as a blocked call, awaited."""
    read = getattr(repository, method)

    async def slowly(*args, **kwargs):
        await asyncio.sleep(BLOCKING_SECONDS)
        return await read(*args, **kwargs)

    monkeypatch.setattr(repository, method, slowly)


async def test_translating_a_message_never_freezes_the_bot(deps, guild, monkeypatch):
    """What a command, a listener or a loop waits on runs off the event loop.

    Reported in the v1 review, after wave 1 moved the hottest paths to threads: `/translate`
    scraped Google Translate from the loop, `/report` waited on Notion there, `/birthday`
    and `/moderations birthdays add` read Mongo and called reminders-api there, the reconcile
    pass ran its whole batch there every 30 minutes, the analytics cog wrote both queues to
    Mongo there every five seconds, every slash command and every feature button counted
    itself in Redis there, and a guild joining or leaving read and wrote moderations there.
    Any of them stops the gateway heartbeat and every interaction for as long as the call
    takes.

    Shared behaviour: every entry point into a blocking call (`asyncio.to_thread` at the
    boundary) and the pool the loop hands them to. Exposed by: the review of what was left.

    Guaranteed, the way `test_event_loop_is_never_blocked.py` measures it: while each of
    these waits on its call, the loop keeps getting control back.
    """
    from app.commands.translate.cog import Translate
    from app.integrations.google_translate import GoogleTranslate

    monkeypatch.setattr(GoogleTranslate, "translate", staticmethod(blocking(None)))
    interaction = interaction_in(guild)
    message = create_message(guild.text_channels[0], create_member(guild), "bom dia")
    await the_tree_checks(interaction)

    ticks = await ticks_while(
        Translate.translate_message(SimpleNamespace(), interaction, message)
    )

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    interaction.assert_response_sent("followup_send", ephemeral=True)


async def test_reporting_a_bug_never_freezes_the_bot(scenario_factory):
    report = reporting(scenario_factory)
    report.notion.answer = blocking(None)

    ticks = await ticks_while(send_report(report))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert len(report.channel.tickets) == 1


@pytest.fixture
def birthdays_on(monkeypatch):
    """A guild whose birthday feature is on, every read and the save blocking."""
    monkeypatch.setattr(
        "app.commands.birthdays.service.birthday_config",
        slow({"channel": "1", "enabled": True}),
    )
    monkeypatch.setattr(data().guild_members, "find_member_option", slow(None))
    monkeypatch.setattr("app.commands.birthdays.service.upsert_birthday", slow(None))


async def test_registering_a_birthday_never_freezes_the_bot(deps, guild, birthdays_on):
    from app.commands.birthdays.cog import Birthday

    interaction = interaction_in(
        guild, command=SimpleNamespace(qualified_name="birthday")
    )

    ticks = await ticks_while(
        Birthday.birthday_personal.callback(
            SimpleNamespace(), interaction, month=5, day=12
        )
    )

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert interaction.get_last_response()["type"] == "followup_send"


async def test_adding_a_members_birthday_never_freezes_the_bot(
    deps, guild, birthdays_on, monkeypatch
):
    """The panel's Add, the one way an admin adds a member's birthday, waits on the
    feature, the member and the save off the loop."""
    from datetime import datetime, timezone

    from app.forms.features import feature_for
    from app.forms.features.feature import CommitContext
    from app.forms.form.form_state import Answer

    monkeypatch.setattr(
        data().guild_cogs,
        "find_cog_by_guild_id",
        slow({"channel": "1", "enabled": True}),
    )
    member = create_member(guild, id=555, name="Tester")
    context = CommitContext(
        str(guild.id),
        "222",
        "pt-br",
        {},
        datetime.now(timezone.utc),
        "manager",
        "s1",
        guild,
    )
    item = {
        "user": Answer(str(member.id)),
        "month": Answer("05"),
        "day": Answer("12"),
        "date": Answer("05-12"),
    }

    ticks = await ticks_while(
        feature_for("reminders_birthday").commit("add_item", {"answers": item}, context)
    )

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"


async def test_finishing_the_pending_birthday_reminders_never_freezes_the_bot(
    monkeypatch,
):
    from app.commands.birthdays.cog import Birthday

    monkeypatch.setattr(
        "app.commands.birthdays.service.reconcile_missing_reminders", slow(0)
    )

    ticks = await ticks_while(Birthday.reconcile_reminders.coro(SimpleNamespace()))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"


@pytest.fixture
def slow_storage(monkeypatch):
    """Both queues hold a record, and writing either to Mongo blocks."""
    written = []

    async def write(batch):
        await asyncio.sleep(BLOCKING_SECONDS)
        written.extend(batch)

    monkeypatch.setattr(analytics_writer, "persist", write)
    monkeypatch.setattr(data().guild_logs, "insert_logs", write)
    record_event("guild.joined", guild_id=1, returning=False)
    debug_logs.record(debug_logs.build_document(level="INFO", message="queued"))
    return written


async def test_flushing_the_queues_never_freezes_the_bot(slow_storage):
    from app.core.jobs import Analytics

    ticks = await ticks_while(Analytics.flush_events.coro(SimpleNamespace()))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert len(slow_storage) == 2, "both queues were written"


async def test_unloading_the_analytics_cog_never_freezes_the_bot(slow_storage):
    from app.core.jobs import Analytics

    loops = SimpleNamespace(
        flush_events=MagicMock(get_task=lambda: None),
        send_weekly_digest=MagicMock(),
        export_daily_logs=MagicMock(),
        archive_months=MagicMock(),
        measure_guild_sizes=MagicMock(),
        post_daily_backup=MagicMock(),
    )
    loops._finish_flush = lambda: Analytics._finish_flush(loops)

    ticks = await ticks_while(Analytics.cog_unload(loops))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert len(slow_storage) == 2, "both queues were written"


class Probe:
    """A slash command that answers at once, as every Keiko command is wrapped."""

    answered = []

    @keiko_command(name="probe", description="Keiko answers a probe")
    async def probe(self, interaction: discord.Interaction) -> None:
        Probe.answered.append(interaction)


async def test_a_slash_command_never_waits_on_its_attempt_counter(
    deps, guild, monkeypatch
):
    monkeypatch.setattr(analytics, "count_attempt", blocking(2))
    monkeypatch.setattr(Probe, "answered", [])
    interaction = interaction_in(
        guild,
        command=SimpleNamespace(
            qualified_name="moderations block links", _attr="block_links"
        ),
    )

    ticks = await ticks_while(Probe.probe.callback(SimpleNamespace(), interaction))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert Probe.answered == [interaction]


async def test_opening_a_feature_from_a_button_never_freezes_the_bot(
    deps, guild, monkeypatch
):
    from app import forms as settings

    monkeypatch.setattr(analytics, "count_attempt", blocking(2))
    opened = AsyncMock()
    monkeypatch.setattr("app.forms.discord.callbacks.open_feature", opened)
    interaction = interaction_in(guild)

    ticks = await ticks_while(
        settings.run_feature_command(interaction, "block_links", "setup_dashboard")
    )

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    opened.assert_awaited_once()


async def test_refreshing_a_session_message_never_freezes_the_bot(
    deps, guild, monkeypatch
):
    from app.core.journey import JourneyRefreshButton

    monkeypatch.setattr("app.core.journey.rebuild", slow(None))
    interaction = interaction_in(guild)

    ticks = await ticks_while(JourneyRefreshButton("abc123").callback(interaction))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    interaction.assert_response_sent("defer")


def guild_double(guild_id=4242, owner_id=313):
    return SimpleNamespace(
        id=guild_id,
        member_count=120,
        owner=None,
        owner_id=owner_id,
        preferred_locale="pt-BR",
    )


@pytest.fixture
def events(monkeypatch):
    from app.core import events as events_module

    monkeypatch.setattr(
        "app.commands.setup.service.GreetingsView",
        lambda *args, **kwargs: SimpleNamespace(send=AsyncMock()),
    )
    return events_module.Events(
        SimpleNamespace(user=SimpleNamespace(id=99), guilds=[object(), object()])
    )


async def test_a_guild_removing_keiko_never_freezes_the_bot(deps, events, monkeypatch):
    deps.mongo_client.guild.settings.insert_one(
        {"_id": "4242", "state": {"present": True}}
    )
    seed_cog(deps.mongo_client, "block_links", {"guild_id": "4242", "enabled": True})
    slow_reads(deps.data.guild_settings, "find_settings", monkeypatch)

    ticks = await ticks_while(events.on_guild_remove(guild_double()))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    server = deps.mongo_client.guild.settings.find_one({"_id": "4242"})
    assert server["state"]["present"] is False, "leaving still marks Keiko gone"


async def test_a_guild_adding_keiko_never_freezes_the_bot(deps, events, monkeypatch):
    slow_reads(deps.data.guild_settings, "find_settings", monkeypatch)

    ticks = await ticks_while(events.on_guild_join(guild_double(guild_id=777)))

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"
    assert deps.mongo_client.guild.settings.find_one({"_id": "777"}), (
        "joining still records the guild"
    )


async def test_a_live_notice_never_waits_on_the_database_on_the_loop(
    deps, guild, monkeypatch
):
    from app.commands.twitch import service as notifications_twitch

    deps.twitch.add_user("gaules", user_id="123")
    deps.twitch.set_stream_online("gaules", game="CS2")
    monkeypatch.setattr(
        notifications_twitch,
        "wait_for_stream_info",
        lambda streamer: deps.twitch.get_stream_info(streamer),
    )
    subscriptions = deps.data.keiko_subscriptions
    monkeypatch.setattr(subscriptions, "subscription_state", slow({}))
    monkeypatch.setattr(notifications_twitch, "find_guilds_by_streamer_name", slow([]))
    monkeypatch.setattr(subscriptions, "update_subscription_state", slow(None))

    ticks = await ticks_while(
        notifications_twitch.handle_send_streamer_notification("gaules")
    )

    assert ticks >= MIN_TICKS, f"the loop only came back {ticks} times"


ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)


PRIMITIVES = {
    "time.sleep",
    "requests.get",
    "requests.post",
    "requests.put",
    "requests.delete",
    "requests.patch",
    "requests.head",
    "requests.options",
    "requests.request",
}


PRIMITIVE_ROOTS = ("app.redis_client.", "detectlanguage.")


HANDOFFS = {"app.core.threads.to_thread", "asyncio.to_thread", "threading.Thread"}


ALLOWED: dict[str, str] = {}


SYNC_PYMONGO = {
    "pymongo.MongoClient",
    "pymongo.mongo_client",
    "pymongo.collection",
    "pymongo.database",
    "pymongo.cursor",
    "pymongo.command_cursor",
    "pymongo.synchronous",
}


Names = list[str]


class Function(NamedTuple):
    """A function of `app/`, with the class it belongs to and the defs nested in it."""

    qualname: str
    node: ast.AST
    owner: str | None
    nested: dict[str, str]


class Module:
    """One module of `app/`: its imports, aliases, definitions, classes and functions."""

    def __init__(self, root: str, path: str) -> None:
        self.path = os.path.relpath(path, root)
        dotted = self.path[:-3].replace(os.sep, ".")
        self.is_package = dotted.endswith(".__init__")
        self.name = dotted[: -len(".__init__")] if self.is_package else dotted
        with open(path, encoding="utf-8") as handle:
            self.tree = ast.parse(handle.read())
        self.imports: dict[str, str] = {}
        self.aliases: dict[str, Names] = {}
        self.definitions: dict[str, str] = {}
        self.classes: set[str] = set()
        self.functions: list[Function] = []
        for node in self.tree.body:
            self.bind_import(node, self.imports)
        self.collect(self.tree.body, self.name, None)

    def bind_import(self, node: ast.AST, table: dict[str, str]) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    table[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    table[root] = root
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = self.name.split(".")
                package = parts if self.is_package else parts[:-1]
                package = package[: len(package) - (node.level - 1)]
                base = ".".join(package + ([base] if base else []))
            for alias in node.names:
                table[alias.asname or alias.name] = f"{base}.{alias.name}"

    def collect(self, body: list[ast.stmt], prefix: str, owner: str | None) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = f"{prefix}.{node.name}"
                if owner is None:
                    self.definitions[node.name] = qualname
                inner = [
                    child
                    for child in ast.walk(node)
                    if child is not node
                    and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                nested = {child.name: f"{qualname}.{child.name}" for child in inner}
                self.functions.append(Function(qualname, node, owner, nested))
                for child in inner:
                    self.functions.append(
                        Function(nested[child.name], child, owner, nested)
                    )
            elif isinstance(node, ast.ClassDef):
                qualname = f"{prefix}.{node.name}"
                self.definitions[node.name] = qualname
                self.classes.add(qualname)
                self.collect(node.body, qualname, qualname)
            elif owner is None:
                target = _assigned_name(node)
                expansion = _names(node.value) if target else None
                if target and expansion:
                    self.aliases[target] = expansion


Context = tuple[Module, dict[str, str], dict[str, Names], str | None]


class Scan:
    """The blocking functions of `app/`, and the coroutines that call one directly."""

    def __init__(self, root: str) -> None:
        self.modules = {
            module.name: module
            for module in map(lambda path: Module(root, path), _files(root))
        }
        self.known = {
            function.qualname
            for module in self.modules.values()
            for function in module.functions
        }
        self.classes = {
            qualname for module in self.modules.values() for qualname in module.classes
        }
        self.clients = self._clients()
        self.returns = self._returns()
        self.calls = {
            function.qualname: (
                module,
                function.node,
                list(self._calls(module, function)),
            )
            for module in self.modules.values()
            for function in module.functions
        }
        self.blocking = self._blocking()

    def findings(self) -> set[str]:
        found = set()
        for qualname, (module, node, calls) in self.calls.items():
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            for callee in calls:
                if self.blocks(callee):
                    found.add(f"{module.path}::{_local(qualname, module)} -> {callee}")
        return found

    def blocks(self, callee: str) -> bool:
        return (
            callee in PRIMITIVES
            or callee.startswith(PRIMITIVE_ROOTS)
            or (callee in self.blocking)
        )

    def _blocking(self) -> set[str]:
        blocking: set[str] = set()
        changed = True
        while changed:
            changed = False
            for qualname, (_, node, calls) in self.calls.items():
                if isinstance(node, ast.AsyncFunctionDef) or qualname in blocking:
                    continue
                if any(
                    callee in PRIMITIVES
                    or callee.startswith(PRIMITIVE_ROOTS)
                    or callee in blocking
                    for callee in calls
                ):
                    blocking.add(qualname)
                    changed = True
        return blocking

    def _clients(self) -> dict[str, str]:
        bot = self.modules.get("app.bot")
        clients: dict[str, str] = {}
        if bot is None:
            return clients

        for function in bot.functions:
            if not function.qualname.endswith(".DiscordBot.__init__"):
                continue
            for statement in ast.walk(function.node):
                if not (
                    isinstance(statement, ast.Assign)
                    and isinstance(statement.value, ast.Call)
                    and isinstance(statement.value.func, ast.Name)
                ):
                    continue
                created = bot.imports.get(statement.value.func.id)
                for target in statement.targets:
                    if (
                        created
                        and isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                    ):
                        clients[target.attr] = created
        return clients

    def _returns(self) -> dict[str, tuple[Context, Names]]:
        """The functions whose whole body hands back a client or a collection."""
        returns: dict[str, tuple[Context, Names]] = {}
        for module in self.modules.values():
            for function in module.functions:
                if not isinstance(function.node, ast.FunctionDef):
                    continue
                body = [
                    statement
                    for statement in function.node.body
                    if not _docstring(statement)
                ]
                if len(body) != 1 or not isinstance(body[0], ast.Return):
                    continue
                names = _names(body[0].value) if body[0].value else None
                if names and "()" not in names:
                    context = (
                        module,
                        dict(function.nested),
                        dict(module.aliases),
                        function.owner,
                    )
                    returns[function.qualname] = (context, names)
        return returns

    def _calls(self, module: Module, function: Function) -> Iterator[str]:
        local = dict(function.nested)
        for node in ast.walk(function.node):
            module.bind_import(node, local)
        context = (
            module,
            local,
            self._aliases(module, function, local),
            function.owner,
        )
        coroutine = isinstance(function.node, ast.AsyncFunctionDef)
        for node in _own_nodes(function.node, coroutine):
            if not isinstance(node, ast.Call):
                continue
            callee = self._resolve(node.func, context)
            if callee:
                yield callee
            if coroutine or callee in HANDOFFS:
                continue
            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                handed = self._resolve(argument, context)
                if handed:
                    yield handed

    def _aliases(
        self, module: Module, function: Function, local: dict[str, str]
    ) -> dict[str, Names]:
        """What each local name holds: a receiver, a collection, a partial or a lambda."""
        parameters = {
            node.arg
            for node in ast.walk(function.node.args)
            if isinstance(node, ast.arg)
        }
        aliases = {
            name: names
            for name, names in module.aliases.items()
            if name not in parameters and name not in local
        }
        context = (module, local, aliases, function.owner)
        assignments = sorted(
            (node for node in _own_nodes(function.node, True) if _assigned_name(node)),
            key=lambda node: (node.lineno, node.col_offset),
        )
        for statement in assignments:
            expansion = self._expansion(statement.value, context)
            if expansion:
                aliases[_assigned_name(statement)] = expansion
        return aliases

    def _expansion(self, value: ast.AST | None, context: Context) -> Names | None:
        if isinstance(value, ast.Lambda) and isinstance(value.body, ast.Call):
            return _names(value.body.func)

        if (
            isinstance(value, ast.Call)
            and value.args
            and self._resolve(value.func, context) == "functools.partial"
        ):
            return _names(value.args[0])
        return _names(value) if value is not None else None

    def _resolve(self, expression: ast.AST, context: Context) -> str | None:
        names = _names(expression)
        return self._resolve_names(names, context, 0) if names else None

    def _resolve_names(self, names: Names, context: Context, depth: int) -> str | None:
        module, local, aliases, owner = context
        root = names[0]
        if depth > 10:
            return None

        if root in aliases:
            return self._resolve_names([*aliases[root], *names[1:]], context, depth + 1)

        if "()" in names:
            return self._through_a_call(names, context, depth) or self._client_method(
                names
            )

        resolved = None
        if root == "self" and owner and len(names) == 2:
            resolved = f"{owner}.{names[1]}"
        elif root in local:
            resolved = self._canonical(".".join([local[root], *names[1:]]))
        elif root in module.imports:
            resolved = self._canonical(".".join([module.imports[root], *names[1:]]))
        elif root in module.definitions:
            resolved = self._canonical(".".join([module.definitions[root], *names[1:]]))
        if resolved in self.known:
            return resolved
        return self._client_method(names) or resolved

    def _client_method(self, names: Names) -> str | None:
        if len(names) >= 3 and names[-2] in self.clients:
            return f"{self.clients[names[-2]]}.{names[-1]}"
        return None

    def _through_a_call(self, names: Names, context: Context, depth: int) -> str | None:
        """A method of what a call made: an instance of a class of `app/`, or what a
        function that only returns a client or a collection hands back."""
        cut = names.index("()")
        made, rest = names[:cut], names[cut + 1 :]
        maker = self._resolve_names(made, context, depth + 1) if rest else None
        if maker in self.classes:
            method = ".".join([maker, *rest])
            return method if method in self.known else None

        if maker in self.returns:
            returned_context, returned = self.returns[maker]
            return self._resolve_names([*returned, *rest], returned_context, depth + 1)
        return None

    def _canonical(self, dotted: str, depth: int = 0) -> str:
        parts = dotted.split(".")
        for cut in range(len(parts), 0, -1):
            module = self.modules.get(".".join(parts[:cut]))
            if module is None:
                continue
            rest = parts[cut:]
            if not rest:
                return dotted

            if rest[0] in module.definitions:
                return ".".join([module.definitions[rest[0]], *rest[1:]])

            if rest[0] in module.imports and depth < 10:
                return self._canonical(
                    ".".join([module.imports[rest[0]], *rest[1:]]), depth + 1
                )
            return dotted
        return dotted


def _files(root: str) -> Iterator[str]:
    for folder, _subfolders, filenames in os.walk(os.path.join(root, "app")):
        if "__pycache__" in folder:
            continue
        for filename in sorted(filenames):
            if filename.endswith(".py") and not filename.endswith("_test.py"):
                yield os.path.join(folder, filename)


def _own_nodes(function: ast.AST, coroutine: bool) -> Iterator[ast.AST]:
    skipped: tuple[type, ...] = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    if coroutine:
        skipped += (ast.Lambda,)
    stack = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, skipped):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _assigned_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target: ast.AST = node.targets[0]
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        target = node.target
    else:
        return None
    return target.id if isinstance(target, ast.Name) else None


def _docstring(statement: ast.stmt) -> bool:
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)


def _names(expression: ast.AST) -> list[str] | None:
    names: list[str] = []
    while isinstance(expression, (ast.Attribute, ast.Subscript)):
        names.append(expression.attr if isinstance(expression, ast.Attribute) else "[]")
        expression = expression.value
    if isinstance(expression, ast.Name):
        return [expression.id, *reversed(names)]

    if isinstance(expression, ast.Call):
        inner = _names(expression.func)
        return [*inner, "()", *reversed(names)] if inner else None
    return None


def _local(qualname: str, module: Module) -> str:
    return qualname[len(module.name) + 1 :]


@pytest.mark.unit
def test_no_coroutine_calls_a_blocking_function():
    """No coroutine anywhere in `app/` calls a blocking function directly.

    Everything runs on one event loop: the gateway heartbeat, every interaction, every
    listener and job. `requests`, the Redis client, `time.sleep`, the language
    detection and every synchronous function that reaches one of them block it, so a
    coroutine hands them to a thread (`asyncio.to_thread`) instead of calling them. Rule 18
    of `.claude/rules/code-style.md` says it for `app/forms/`, where
    `tests/forms/test_boundary.py` refuses the imports; here the whole app is read call by
    call, because a coroutine may import a module that blocks and still only hand its
    functions to a thread.

    How it reads: a synchronous function blocks when it calls (or, synchronously, hands
    along) a blocking primitive or another blocking function of `app/`. Names are resolved
    through each module's imports, a method through `self`, a def nested in a function by
    its name, and a client the bot holds (`bot.twitch`, `bot.youtube`, `bot.reminder`,
    `bot.notion`) through `DiscordBot.__init__`. A name assigned in the function or at the
    top of its module stands for what it holds: a receiver, a collection, an instance of a
    class of `app/`, a `functools.partial` or a lambda; and a function whose whole body
    returns a client or a collection stands for what it returns. A coroutine that calls a
    blocking function directly is a finding. A finding that has to stay for now is listed in
    `ALLOWED` with its reason, and an entry that no longer matches anything fails too, so the
    list only shrinks.

    What it cannot see: `open` and the other builtins that touch files, `subprocess`, a
    method a class inherits (it is found only on the class that defines it), and a
    synchronous helper of higher order that a coroutine hands a blocking function to
    (`helper(things.find_thing)`), which blocks only when its own body names what it calls.
    """
    found = Scan(ROOT).findings()

    assert sorted(found - set(ALLOWED)) == [], (
        "hand the call to a thread (`await asyncio.to_thread(...)`), or list it in "
        "ALLOWED with the reason it has to stay"
    )


@pytest.mark.unit
def test_every_allowed_call_still_exists():
    """An entry whose call moved off the loop goes, so the list only shrinks."""
    assert sorted(set(ALLOWED) - Scan(ROOT).findings()) == []


@pytest.mark.unit
def test_every_allowed_call_says_why():
    assert [entry for entry, reason in ALLOWED.items() if not reason.strip()] == []


def _sync_pymongo_imports(root: str) -> list[str]:
    found = []
    for path in _files(root):
        relative = os.path.relpath(path, root)
        if relative.startswith(os.path.join("app", "migrations")):
            continue
        with open(path, encoding="utf-8") as source:
            tree = ast.parse(source.read())
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [
                    f"{node.module}.{alias.name}" for alias in node.names
                ]
            found += [
                f"{relative}:{node.lineno} {name}"
                for name in names
                if any(
                    name == banned or name.startswith(f"{banned}.")
                    for banned in SYNC_PYMONGO
                )
            ]
    return found


@pytest.mark.unit
def test_no_module_outside_the_migrations_imports_the_sync_mongo_client():
    """The runtime reaches Mongo only through the async repositories of `app/data/`.

    The sync pymongo client blocks the loop on every round trip, and once it was in the
    runtime every call needed a thread to hand it to. It stays in `app/migrations/`, which
    runs before the loop exists, and in the scripts; everywhere else `pymongo` lends only
    what has no connection (`AsyncMongoClient`, `UpdateOne`, the errors, the results, the
    command listener).
    """
    assert _sync_pymongo_imports(ROOT) == []


def _unawaited_repository_calls(root: str) -> list[str]:
    found = []
    allowed_wrappers = {"wait", "iterate", "gather"}
    for path in _files(root):
        with open(path, encoding="utf-8") as source:
            tree = ast.parse(source.read())
        parents = {
            child: node
            for node in ast.walk(tree)
            for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            repository = node.func.value
            if not (
                isinstance(repository, ast.Attribute)
                and isinstance(repository.value, ast.Call)
                and isinstance(repository.value.func, ast.Name)
                and repository.value.func.id == "data"
            ):
                continue
            parent = parents.get(node)
            wrapper = parent.func if isinstance(parent, ast.Call) else None
            wrapped = (
                isinstance(wrapper, (ast.Name, ast.Attribute))
                and (getattr(wrapper, "id", None) or getattr(wrapper, "attr", None))
                in allowed_wrappers
            )
            if not isinstance(parent, ast.Await) and not wrapped:
                found.append(f"{os.path.relpath(path, root)}:{node.lineno}")
    return found


@pytest.mark.unit
def test_every_repository_call_is_awaited():
    """A repository method is a coroutine: called without `await` it does nothing, and the
    caller reads a coroutine where it expected the documents. A thread job waits on it
    through the client's loop with `app.data.wait` or `app.data.iterate`."""
    assert _unawaited_repository_calls(ROOT) == []


def _write(root, path, source):
    full = root / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(source, encoding="utf-8")


@pytest.mark.unit
def test_the_mongo_checks_see_a_sync_client_and_a_call_left_unawaited(tmp_path):
    """Both checks are tests too: a checker that went blind would pass everything."""
    _write(tmp_path, "app/__init__.py", "")
    _write(tmp_path, "app/migrations/runner.py", "from pymongo import MongoClient\n")
    _write(
        tmp_path,
        "app/core/reads.py",
        (
            "from pymongo import MongoClient, UpdateOne\n"
            "import pymongo.collection\n"
            "from app.data import data, wait\n"
            "async def kept(guild_id):\n"
            "    return await data().guild_cogs.find_cogs_by_guild(guild_id)\n"
            "def in_a_thread(guild_id):\n"
            "    return wait(data().guild_cogs.find_cogs_by_guild(guild_id))\n"
            "async def forgotten(guild_id):\n"
            "    return data().guild_cogs.find_cogs_by_guild(guild_id)\n"
        ),
    )

    assert _sync_pymongo_imports(str(tmp_path)) == [
        "app/core/reads.py:1 pymongo.MongoClient",
        "app/core/reads.py:2 pymongo.collection",
    ]
    assert _unawaited_repository_calls(str(tmp_path)) == ["app/core/reads.py:9"]


@pytest.mark.unit
def test_the_scan_sees_every_way_a_coroutine_reaches_a_blocking_call(tmp_path):
    """The scan is a test too: a checker that went blind would pass everything."""
    _write(tmp_path, "app/__init__.py", "")
    _write(tmp_path, "app/data/__init__.py", "")
    _write(
        tmp_path,
        "app/data/things.py",
        (
            "from app import redis_client\n"
            "guild_database = redis_client.guild\n"
            "def find_thing(guild_id):\n"
            "    return redis_client.guild['things'].find_one({'guild_id': guild_id})\n"
            "def database():\n"
            '    """The guild database."""\n'
            "    return redis_client.guild\n"
            "def count_things():\n"
            "    return database().things.count_documents({})\n"
            "def find_other(guild_id):\n"
            "    return guild_database.others.find_one({'guild_id': guild_id})\n"
            "def find_kept(guild_id):\n"
            "    kept = redis_client.guild.kept\n"
            "    return kept.find_one({'guild_id': guild_id})\n"
        ),
    )
    _write(tmp_path, "app/integrations/__init__.py", "")
    _write(
        tmp_path,
        "app/integrations/web.py",
        (
            "import requests\n"
            "class Client:\n"
            "    def fetch(self, url):\n"
            "        return requests.get(url, timeout=5)\n"
        ),
    )
    _write(
        tmp_path,
        "app/bot.py",
        (
            "from app.integrations.web import Client\n"
            "class DiscordBot:\n"
            "    def __init__(self):\n"
            "        self.web = Client()\n"
        ),
    )
    _write(tmp_path, "app/services/__init__.py", "")
    _write(
        tmp_path,
        "app/services/feature.py",
        (
            "import asyncio\n"
            "import functools\n"
            "import time\n"
            "from functools import partial\n"
            "from app import bot, redis_client\n"
            "from app.data import things\n"
            "from app.integrations.web import Client\n"
            "def summary(guild_id):\n"
            "    return run(things.find_thing, guild_id)\n"
            "def run(operation, guild_id):\n"
            "    return operation(guild_id)\n"
            "async def direct(guild_id):\n"
            "    return things.find_thing(guild_id)\n"
            "async def through_a_helper(guild_id):\n"
            "    return summary(guild_id)\n"
            "async def through_the_bot(url):\n"
            "    return bot.web.fetch(url)\n"
            "async def sleeping():\n"
            "    time.sleep(1)\n"
            "async def through_a_nested_def(guild_id):\n"
            "    def load():\n"
            "        return things.find_thing(guild_id)\n"
            "    return load()\n"
            "async def through_a_receiver_in_a_local(url):\n"
            "    web = bot.web\n"
            "    return web.fetch(url)\n"
            "async def through_an_instance(url):\n"
            "    client = Client()\n"
            "    return client.fetch(url)\n"
            "async def through_a_collection_in_a_local(guild_id):\n"
            "    collection = redis_client.guild.things\n"
            "    return collection.find_one({'guild_id': guild_id})\n"
            "async def through_a_partial(guild_id):\n"
            "    load = functools.partial(things.find_thing, guild_id)\n"
            "    later = partial(summary, guild_id)\n"
            "    return load(), later()\n"
            "async def through_data_functions(guild_id):\n"
            "    return things.count_things(), things.find_other(guild_id), things.find_kept(1)\n"
            "async def handed_to_a_thread(guild_id):\n"
            "    def load():\n"
            "        return things.find_thing(guild_id)\n"
            "    held = functools.partial(things.find_thing, guild_id)\n"
            "    await asyncio.to_thread(things.find_thing, guild_id)\n"
            "    await asyncio.to_thread(lambda: things.find_thing(guild_id))\n"
            "    await asyncio.to_thread(load)\n"
            "    await asyncio.to_thread(held)\n"
            "    return await asyncio.to_thread(summary, guild_id)\n"
        ),
    )

    found = Scan(str(tmp_path)).findings()

    feature = "app/services/feature.py::"
    assert found == {
        f"{feature}direct -> app.data.things.find_thing",
        f"{feature}through_a_helper -> app.services.feature.summary",
        f"{feature}through_the_bot -> app.integrations.web.Client.fetch",
        f"{feature}sleeping -> time.sleep",
        f"{feature}through_a_nested_def -> app.services.feature.through_a_nested_def.load",
        f"{feature}through_a_receiver_in_a_local -> app.integrations.web.Client.fetch",
        f"{feature}through_an_instance -> app.integrations.web.Client.fetch",
        f"{feature}through_a_collection_in_a_local -> "
        "app.redis_client.guild.things.find_one",
        f"{feature}through_a_partial -> app.data.things.find_thing",
        f"{feature}through_a_partial -> app.services.feature.summary",
        f"{feature}through_data_functions -> app.data.things.count_things",
        f"{feature}through_data_functions -> app.data.things.find_other",
        f"{feature}through_data_functions -> app.data.things.find_kept",
    }


@pytest.mark.regression
async def test_the_daily_backup_never_freezes_the_bot(deps, monkeypatch):
    """The daily backup reads, zips and encrypts the database without holding the loop.

    The backup reads every collection Keiko keeps, once a day, from a loop task, and
    zips and encrypts it: all of it synchronous work that would stop the gateway,
    every interaction and every listener for as long as it took.

    Broke as: the first version of this test sat in `test_event_loop_is_never_blocked.py`
    and used `AsyncMock`, which that module no longer imports since the runtime PR,
    so it would fail with a NameError rather than on the loop. It lives here, with
    its own imports.

    Shared behaviour: the `asyncio.to_thread` seam of `Analytics.post_daily_backup`.
    Consumer that exposed it: the daily backup (roadmap #28). Guaranteed: the loop
    keeps ticking while the backup is built, and the one message still goes out;
    and it keeps ticking while the pass reads and moves how far back the logs files
    channel is known clear of old files (`logs_archive.delete_old_files`).
    """
    deps.mongo_client.guild.settings.insert_one({"_id": "1"})
    monkeypatch.setattr(
        deps.data.databases, "iter_documents", blocking_rows([{"guild_id": "1"}])
    )

    async def nothing_older():
        return
        yield

    channel = SimpleNamespace(
        guild=SimpleNamespace(filesize_limit=10 * 1024 * 1024),
        send=AsyncMock(),
        history=lambda **kwargs: nothing_older(),
    )
    bot = SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7,
            BACKUP_AGE_PUBLIC_KEY=str(x25519.Identity.generate().to_public()),
        ),
        get_channel=lambda _id: channel,
        user=SimpleNamespace(id=4242),
    )

    ticks = await ticks_while(
        Analytics.post_daily_backup.coro(SimpleNamespace(bot=bot))
    )

    assert ticks >= MIN_TICKS
    channel.send.assert_awaited_once()


@pytest.mark.regression
@pytest.mark.parametrize("call", ["find_retention", "update_retention"])
async def test_clearing_the_old_files_never_freezes_the_bot(deps, monkeypatch, call):
    monkeypatch.setattr(deps.data.guild_logs_files, call, slow(None))
    posted = logs_archive.BackupFile(
        "keiko_backup_2026-10-05.zip.age", b"sealed", {"guild.x": 1}
    )
    monkeypatch.setattr(logs_archive, "build_backup", lambda *args: ([posted], []))
    walks = []

    def history(**kwargs):
        async def nothing_older():
            walks.append(kwargs)
            return
            yield

        return nothing_older()

    channel = SimpleNamespace(
        guild=SimpleNamespace(filesize_limit=10 * 1024 * 1024),
        send=AsyncMock(),
        history=history,
    )
    bot = SimpleNamespace(
        config=SimpleNamespace(
            ADMIN_LOGS_FILES_CHANNEL_ID=7,
            BACKUP_AGE_PUBLIC_KEY=str(x25519.Identity.generate().to_public()),
        ),
        get_channel=lambda _id: channel,
        user=SimpleNamespace(id=4242),
    )

    ticks = await ticks_while(
        Analytics.post_daily_backup.coro(SimpleNamespace(bot=bot))
    )

    assert ticks >= MIN_TICKS
    assert len(walks) == 1, "the old files were not looked for"
