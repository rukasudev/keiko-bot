"""Log aggregation contract: one unit of work is one timeline, and the log channels
get one card per run, per error signature and per reported event, never one per line.

Before this suite `app/logger.py` had no coverage at all, and a webhook that
logged seven times produced seven messages in an order that did not match the
order things happened. Everything below pins the behavior that replaced it.

Everything a trace shows must also have travelled through `logging`.
`DiscordLogsHandler.emit` folds a log record into the open trace and suppresses
the separate embed, so `logger.info` inside a trace becomes a timeline line *and*
reaches the file and Mongo. Writing straight to `trace.add()` skips that bus: the
line renders in Discord and exists nowhere else. That is what happened in
production: the invocation line was added with `trace.add()` at two call sites, so
`guild.logs` held eight boot records and nothing about the commands people actually
ran, while the log channel showed the same invocation printed twice.
"""

import asyncio
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import app as app_module
from app import logger as logger_module
from app.constants import Commands, LogChannels
from app.constants import LogTypes as logconstants
from app.core import debug_logs
from app.core import trace as trace_service
from app.core.trace import Outcome, Trace, trace_scope
from app.core.utils import destination
from app.exceptions import DestinationNotFound, ErrorContext
from app.integrations.http import schedule_webhook_job
from app.logger import StoredLogsHandler
from tests.generators.moderations import recorded_server
from tests.helpers.logs import shown
from tests.mocks.discord import create_member, create_message

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("logging")]


def make_record(message, level=logging.INFO, **extra):
    record = logging.LogRecord(
        name="keiko",
        level=level,
        pathname="app/integrations/reminders/webhook.py",
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_the_timeline_keeps_the_order_things_happened(discord_logs):
    with trace_scope("reminder", source="webhook") as trace:
        discord_logs.emit(make_record("webhook received"))
        discord_logs.emit(make_record("renewing subscription"))
        discord_logs.emit(make_record("renewal scheduled"))

    assert [line["message"] for line in trace.lines] == [
        "webhook received",
        "renewing subscription",
        "renewal scheduled",
    ]


def test_records_outside_a_trace_still_get_their_own_message(discord_logs):
    discord_logs.emit(make_record("standalone"))

    assert len(discord_logs.sends) == 1
    assert discord_logs.sends[0]["embed"].description == "standalone"


def test_errors_keep_a_message_of_their_own_and_stay_in_the_timeline(discord_logs):
    with trace_scope("reminder", source="webhook") as trace:
        discord_logs.emit(make_record("starting"))
        discord_logs.emit(
            make_record(
                "boom", level=logging.ERROR, log_type=logconstants.COMMAND_ERROR_TYPE
            )
        )

    assert discord_logs.routed == ["errors"], "the error is a card of its own"
    assert "boom" in shown(discord_logs.channels["errors"].cards[0])
    assert [line["message"] for line in trace.lines] == ["starting", "boom"]


def test_a_failed_trace_is_marked_as_such(discord_logs):
    with trace_scope("reminder", source="webhook") as trace:
        discord_logs.emit(
            make_record(
                "boom", level=logging.ERROR, log_type=logconstants.COMMAND_ERROR_TYPE
            )
        )

    assert trace.result == logconstants.TRACE_RESULT_FAILURE
    assert f"trace_id `{trace.id}`" in shown(discord_logs.channels["errors"].cards[0])


def test_a_clean_silent_trace_never_reaches_discord(discord_logs):
    with trace_scope("on_message", source="internal", silent_when_clean=True):
        discord_logs.emit(make_record("checked a message"))

    assert discord_logs.sends == []


def test_a_silent_trace_that_fails_does_reach_discord(discord_logs):
    with trace_scope("on_message", source="internal", silent_when_clean=True):
        discord_logs.emit(
            make_record(
                "boom", level=logging.ERROR, log_type=logconstants.COMMAND_ERROR_TYPE
            )
        )

    assert discord_logs.routed == ["errors"]


def test_a_silent_trace_that_reported_an_event_does_reach_discord(discord_logs):
    """Silence protects `on_message` from flooding, not the guild lifecycle.

    A listener trace publishes nothing unless it failed, and `on_guild_remove`
    never fails: the "Left Guild" line was written to `guild.logs` and dropped
    on its way to the channel that exists for it. The listener now posts its own
    card (the join and leave tests of `test_logging.py`), so the trace that
    reported the event stays noteworthy and posts no second message.
    """
    with trace_scope(
        "on_guild_remove", source="internal", silent_when_clean=True
    ) as trace:
        discord_logs.emit(
            make_record(
                "Left guild by 313",
                guild_id="42",
                log_type=logconstants.EVENT_LEFT_GUILD_TYPE,
            )
        )

    assert trace.is_noteworthy
    assert trace.reported_event == logconstants.EVENT_LEFT_GUILD_TYPE
    assert trace.guild_id == "42", "the event names the guild that left"
    assert discord_logs.sends == [], "the leave card is the listener's message"


def test_an_event_line_keeps_its_trace_even_when_the_timeline_overflows(discord_logs):
    """What publishes the message is that the event happened, not that it fit."""
    with trace_scope(
        "on_guild_join", source="internal", silent_when_clean=True
    ) as trace:
        for index in range(logconstants.TRACE_MAX_LINES + 3):
            discord_logs.emit(make_record(f"noise {index}"))
        discord_logs.emit(
            make_record(
                "Joined new guild",
                log_type=logconstants.EVENT_JOIN_GUILD_TYPE,
            )
        )

    assert trace.truncated
    assert trace.reported_event == logconstants.EVENT_JOIN_GUILD_TYPE
    assert trace.is_noteworthy


def test_the_trace_timeline_is_capped_so_a_loop_cannot_flood_an_embed():
    trace = Trace("runaway")
    for index in range(logconstants.TRACE_MAX_LINES + 25):
        trace.add(f"line {index}")

    assert len(trace.lines) == logconstants.TRACE_MAX_LINES
    assert trace.truncated == 25


def test_long_lines_are_trimmed_instead_of_breaking_the_embed():
    trace = Trace("verbose")
    trace.add("x" * 5000)

    assert len(trace.lines[0]["message"]) <= logconstants.TRACE_LINE_MAX_LENGTH


def test_nested_scopes_share_one_timeline(discord_logs):
    with trace_scope("outer", source="webhook") as outer:
        discord_logs.emit(make_record("outer line"))
        with trace_scope("inner", source="webhook") as inner:
            discord_logs.emit(make_record("inner line"))

    assert inner is outer
    assert [line["message"] for line in outer.lines] == ["outer line", "inner line"]
    assert discord_logs.sends == []


def test_a_muted_record_never_becomes_a_trace_line(discord_logs):
    with trace_scope("gateway", source="internal") as trace:
        discord_logs.emit(make_record("We are being rate limited."))
        assert trace.lines == []


def test_errors_are_routed_to_the_error_channel(discord_logs):
    discord_logs.emit(
        make_record(
            "boom", level=logging.ERROR, log_type=logconstants.COMMAND_ERROR_TYPE
        )
    )

    assert discord_logs.routed == ["errors"]


def test_a_sink_that_explodes_never_breaks_the_traced_work():
    trace_service.clear_sinks()
    trace_service.register_sink(lambda trace: 1 / 0)

    with trace_scope("fragile", source="internal") as trace:
        trace.add("did the work")

    trace_service.clear_sinks()


def test_the_handler_formats_the_record_itself(discord_logs):
    """asctime only exists because the handler creates it, not because some
    other handler happened to run first."""
    record = make_record("hello")
    discord_logs.emit(record)

    assert hasattr(record, "asctime")
    assert discord_logs.sends[0]["embed"].footer.text.endswith(record.asctime)


def test_an_error_without_a_log_type_or_exception_still_reaches_discord(discord_logs):
    """`logger.error("something")` with neither log_type nor exc_info used to
    raise TypeError inside the handler (`record.exc_info[1]` on None), and
    logging swallows handler errors — so the one message that mattered most was
    the one that silently disappeared."""
    discord_logs.emit(make_record("plain failure", level=logging.ERROR))

    assert len(discord_logs.sends) == 1
    assert "plain failure" in shown(discord_logs.channels["errors"].cards[0])


def test_an_interaction_without_a_guild_does_not_crash_the_handler(discord_logs):
    interaction = SimpleNamespace(
        id=1,
        guild=None,
        user=SimpleNamespace(mention="<@9>"),
        channel=None,
        message=None,
        command=None,
    )
    discord_logs.emit(make_record("dm interaction", interaction=interaction))

    assert len(discord_logs.sends) == 1


def test_a_quiet_trace_that_fails_posts_only_the_error_record(discord_logs):
    """A form click that fails is told by the session message and by the error
    channel; the click's raw engine timeline is not a third message."""
    with trace_scope("moderations block links:CommitFailed", quiet=True, user_id="9"):
        discord_logs.emit(
            make_record(
                "form block_links commit setup failed: RuntimeError",
                logging.ERROR,
                log_type=logconstants.COMMAND_ERROR_TYPE,
            )
        )

    assert discord_logs.routed == ["errors"]


def test_the_work_a_trace_hands_over_keeps_its_publishing_rule():
    """A job that carries a request on posts under the request's rule."""
    request = Trace("twitch", source="webhook", silent_when_clean=True, quiet=True)

    successor = request.handover()

    assert request.publishing() == {
        "silent_when_clean": True,
        "quiet": True,
        "job": None,
    }
    assert successor.silent_when_clean and successor.quiet


async def delivered(value):
    return value


async def raising(error):
    raise error


def forbidden():
    return discord.Forbidden(
        SimpleNamespace(status=403, reason="Forbidden"), "Missing Access"
    )


@pytest.mark.shared_contract("fan_out")
async def test_every_server_is_served_on_its_own_and_says_how_it_went(caplog):
    """The execution context every listener, webhook job and notice runs in.

    `fan_out` and `listener` (`app/core/trace.py`) are what the Twitch, YouTube and
    birthday fan-outs and the `on_message` and `on_member_join` listeners share; each consumer has its own suite, and
    this one pins the shared rules once: a server's share runs on its own and says how it
    went, a server Keiko cannot reach is a warning and anything else an error with its
    context, the lookup of a server and its channel says which one is missing, a server is
    spoken to in the language its settings saved or else its own, and a listener's parts run
    each on their own under one trace that is posted only when a part failed. And a line
    logged outside any trace is a message of its own, whatever trace is open.
    """
    with caplog.at_level("INFO"):
        served = await trace_service.fan_out(
            "probe_notice",
            [
                ("1", raising(DestinationNotFound("guild 1 not found"))),
                ("2", raising(RuntimeError("the embed is too long"))),
                ("3", delivered(5)),
            ],
            video_id="v1",
        )

    assert [(share.guild_id, share.outcome) for share in served] == [
        ("1", Outcome.UNREACHABLE),
        ("2", Outcome.FAILED),
        ("3", Outcome.DELIVERED),
    ]
    assert served[2].value == 5
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert (
        errors[0].context.flow == "probe_notice" and errors[0].context.guild_id == "2"
    )
    assert errors[0].context.extra == {"video_id": "v1"}
    assert errors[0].exc_info is not None


@pytest.mark.shared_contract("fan_out")
async def test_a_server_discord_refuses_is_one_keiko_cannot_reach(caplog):
    with caplog.at_level("INFO"):
        served = await trace_service.fan_out(
            "probe_notice", [("1", raising(forbidden()))]
        )

    assert served[0].outcome is Outcome.UNREACHABLE
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


@pytest.mark.shared_contract("fan_out")
async def test_a_bounded_fan_out_serves_every_server_a_few_at_a_time():
    """A fan-out given how many servers it serves at once never runs more of them
    together, and still serves every one, each on its own."""
    running, most = 0, 0

    async def share(fails: bool) -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0)
        running -= 1
        if fails:
            raise RuntimeError("down")

    served = await trace_service.fan_out(
        "probe_pass", [(str(index), share(index == 2)) for index in range(7)], at_once=3
    )

    assert most == 3
    assert [share.outcome for share in served].count(Outcome.DELIVERED) == 6


def finished_jobs(events):
    return [event["props"] for event in events if event["type"] == "job.finished"]


@pytest.mark.shared_contract("fan_out")
async def test_a_job_records_how_it_ended_the_servers_it_served_and_how_long_it_ran(
    analytics_events,
):
    """A scheduled job leaves one finish for the daily report: its name, that it
    succeeded, how many servers its fan-outs served, each once, and how long it ran."""

    async def job():
        await trace_service.fan_out(
            "probe_pass", [("1", delivered(1)), ("2", raising(forbidden()))]
        )
        await trace_service.fan_out("probe_pass", [("2", delivered(2))])

    await trace_service.run_traced(job(), "due probe", source="job")

    [finished] = finished_jobs(analytics_events)
    assert finished["job"] == "due probe"
    assert finished["outcome"] == "succeeded"
    assert finished["servers"] == 2
    assert finished["duration_ms"] >= 0


async def test_a_job_that_raises_records_its_finish_as_failed(analytics_events):
    """A job that raised is a failed run, and one no fan-out served says no server
    count."""
    await trace_service.run_traced(
        raising(RuntimeError("down")), "due probe", source="job"
    )

    [finished] = finished_jobs(analytics_events)
    assert finished["outcome"] == "failed"
    assert "servers" not in finished


async def test_a_job_cancelled_before_it_ended_records_no_finish(analytics_events):
    """A job stopped with the bot never ended, so it is neither a success nor a
    failure of the day."""
    job = asyncio.create_task(
        trace_service.run_traced(asyncio.sleep(60), "due probe", source="job")
    )
    await asyncio.sleep(0)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job

    assert finished_jobs(analytics_events) == []


async def test_the_work_a_webhook_defers_records_no_job_finish(
    analytics_events, monkeypatch
):
    """A webhook delivery is no job: the work a live or a reminder hands over runs
    once per delivery, and the daily report counts only the scheduled jobs."""
    monkeypatch.setattr(
        app_module,
        "bot",
        SimpleNamespace(loop=asyncio.get_running_loop()),
        raising=False,
    )

    with trace_scope("twitch", source="webhook"):
        handed = schedule_webhook_job(delivered(1), "twitch stream.online")
    alone = schedule_webhook_job(delivered(2), "birthday reminder 1")
    await asyncio.wrap_future(handed)
    await asyncio.wrap_future(alone)

    assert finished_jobs(analytics_events) == []


@pytest.mark.shared_contract("fan_out")
def test_the_lookup_says_which_of_the_server_or_the_channel_is_missing(deps):
    guild = SimpleNamespace(
        id=1, get_channel=lambda channel_id: "general" if channel_id == 10 else None
    )
    deps.bot.get_guild = lambda guild_id: guild if guild_id == 1 else None

    assert destination("1", "10") == (guild, "general")
    with pytest.raises(DestinationNotFound, match="guild 2 not found"):
        destination("2", "10")
    with pytest.raises(DestinationNotFound, match="channel 11 of guild 1 not found"):
        destination("1", "11")


@pytest.mark.shared_contract("fan_out")
async def test_a_listeners_parts_run_each_on_its_own_under_one_trace(caplog):
    closed = []
    trace_service.register_sink(closed.append)
    folding = logger_module.TraceFoldingHandler()
    logger_module.logger.addHandler(folding)
    ran = []
    try:
        async with trace_service.listener(
            "on_probe", 7, user_id=8, channel_id=9
        ) as unit:
            await unit.run("first", raising(RuntimeError("down")))
            await unit.run("second", delivered(ran.append("second")))
        async with trace_service.listener("on_probe", 7) as unit:
            await unit.run("only", delivered(None))
    finally:
        logger_module.logger.removeHandler(folding)

    assert ran == ["second"]
    failed, clean = closed
    assert failed.is_noteworthy and failed.has_error, (
        "a failed part posts the listener's trace"
    )
    assert not clean.is_noteworthy, "a clean listener stays out of the channel"
    error = next(record for record in caplog.records if record.levelno >= logging.ERROR)
    assert (
        error.context.guild_id,
        error.context.user_id,
        error.context.channel_id,
    ) == ("7", "8", "9")
    assert error.context.extra == {"part": "first"}


@pytest.mark.shared_contract("fan_out")
async def test_a_line_logged_outside_any_trace_is_a_message_of_its_own(log_channels):
    with trace_service.trace_scope(
        "on_message", source="internal", silent_when_clean=True
    ) as trace:
        with trace_service.outside_any_trace():
            logger_module.warn("Settings cache (Redis) unreachable")
        logger_module.info("checked a message")

    assert [line["message"] for line in trace.lines] == ["checked a message"]
    assert len(log_channels.logs.embeds) == 1, "the warning is a message of its own"


BLOCK_ALL = {
    "mode": "block_all",
    "allowed_roles": {"values": []},
    "allowed_chats": {"values": []},
    "allowed_links": {"values": []},
    "answer": "No links here, {user}!",
}


@pytest.fixture
def events(deps, guild):
    from app.core.events import Events

    guild.owner = create_member(guild, id=313, name="Owner")
    guild.preferred_locale = discord.Locale.american_english
    deps.bot.config.PREFIX = "ke!"
    recorded_server(deps.mongo_client, guild.id, prefix="ke!")
    deps.bot.user = SimpleNamespace(id=99)
    deps.bot.owner_id = 1
    deps.bot.guilds = []
    return Events(deps.bot)


def failures(caplog):
    return [record for record in caplog.records if record.levelno >= logging.ERROR]


def broken(error):
    def fail(*args, **kwargs):
        raise error

    return fail


@pytest.mark.regression
async def test_a_new_member_is_welcomed_when_giving_roles_fails(
    events, guild, channel, mock_cache, mock_banner, monkeypatch, caplog
):
    """One part of a listener failing never stops the next part of that listener.

    Reported in the v1 review: `on_member_join` ran default roles and then the welcome
    message under one `with_error_context`, and `on_message` the StreamElements reply and
    then the block links check. When the first one raised (Keiko lost the permission to give
    roles, StreamElements did not answer), the second never ran: the new member got no
    welcome, and a blocked link stayed up. The next review found the same in the other
    listeners: a server leaving whose snapshot or flush failed was never paused, a server
    joining whose record failed was never greeted, and `with_error_context` was a second
    listener context that raised where `trace.listener` logs.

    Shared behaviour: the unit of work a listener runs for one server (`trace.listener`,
    `app/core/trace.py`), behind all six listeners of `app/core/events.py`. Exposed by:
    the reviews of the listeners.

    Guaranteed: each part of a listener runs on its own; a failure is an error with the
    listener's context (its guild, member and channel, never the message's text), nothing
    is raised to discord.py, and the next part still runs: the welcome reaches its channel,
    the blocked link is deleted, the server Keiko left is paused, the new server is greeted.
    """
    member = create_member(guild, id=999, name="Newcomer")
    member._user = MagicMock(id=999)
    mock_cache.return_value = {
        "welcome_messages_channel": {"values": str(channel.id)},
        "welcome_messages": {"values": "Welcome {user}!"},
        "welcome_messages_title": "Welcome!",
        "welcome_messages_footer": "Enjoy your stay!",
    }
    monkeypatch.setattr(
        "app.commands.roles.service.givable_role_ids", lambda guild: {"202"}
    )
    monkeypatch.setattr(
        "app.commands.roles.service.set_on_member_join",
        AsyncMock(side_effect=RuntimeError("Missing Permissions")),
    )

    with caplog.at_level("INFO"):
        await events.on_member_join(member)

    channel.assert_message_sent()
    assert channel.get_last_embed().title == "Welcome!"
    failed = failures(caplog)
    assert failed and failed[0].context.guild_id == str(guild.id)
    assert failed[0].context.user_id == str(member.id)


@pytest.mark.regression
async def test_a_message_is_checked_for_blocked_links_when_the_reply_fails(
    events, guild, channel, mock_cache, monkeypatch, caplog
):
    author = create_member(guild, id=111, name="Member")
    message = create_message(channel, author, "ke!mouse https://blocked.example")
    mock_cache.return_value = dict(BLOCK_ALL)
    monkeypatch.setattr(
        "app.commands.stream_elements.service.check_message",
        AsyncMock(side_effect=RuntimeError("StreamElements did not answer")),
    )

    with caplog.at_level("INFO"):
        await events.on_message(message)

    message.assert_deleted()
    assert author.mention in str(channel._sent_messages[-1].content)
    failed = failures(caplog)
    assert failed and failed[0].context.channel_id == str(message.channel.id)
    assert "blocked.example" not in caplog.text


@pytest.mark.regression
@pytest.mark.parametrize("failing", ["report", "snapshot"])
async def test_a_server_keiko_left_is_paused_whatever_failed_before(
    events, deps, guild, monkeypatch, caplog, failing
):
    deps.mongo_client.guild.settings.insert_one(
        {"_id": str(guild.id), "state": {"present": True}}
    )
    if failing == "report":
        monkeypatch.setattr(
            "app.core.events.features_on", broken(RuntimeError("Mongo hung up"))
        )
    else:
        monkeypatch.setattr(
            "app.core.analytics_reports.guild_snapshot",
            broken(RuntimeError("Mongo hung up")),
        )

    with caplog.at_level("INFO"):
        await events.on_guild_remove(guild)

    record = deps.mongo_client.guild.settings.find_one({"_id": str(guild.id)})
    assert record["state"]["present"] is False, "the pause ran after the failure"
    failed = failures(caplog)
    assert failed and failed[0].context.guild_id == str(guild.id)
    assert failed[0].context.extra["part"] == failing


@pytest.mark.regression
async def test_a_new_server_is_greeted_when_recording_it_fails(
    events, guild, channel, monkeypatch, caplog
):
    monkeypatch.setattr(
        "app.core.events.join_guild", broken(RuntimeError("Mongo hung up"))
    )

    with caplog.at_level("INFO"):
        await events.on_guild_join(guild)

    channel.assert_message_sent()
    failed = failures(caplog)
    assert failed and failed[0].context.extra["part"] == "record"


@pytest.mark.regression
async def test_an_edited_message_check_that_fails_is_an_error_with_its_context(
    events, guild, channel, monkeypatch, caplog
):
    monkeypatch.setattr(
        "app.commands.block_links.service.check_edited_message",
        AsyncMock(side_effect=RuntimeError("Discord is down")),
    )
    payload = SimpleNamespace(guild_id=guild.id, channel_id=channel.id, message_id=7)

    with caplog.at_level("INFO"):
        await events.on_raw_message_edit(payload)

    [failed] = failures(caplog)
    assert failed.context.guild_id == str(guild.id)
    assert failed.context.channel_id == str(channel.id)


@pytest.mark.regression
async def test_a_command_count_that_fails_is_an_error_with_its_context(
    events, guild, channel, monkeypatch, caplog
):
    monkeypatch.setattr(
        "app.core.events.is_guild_admin", broken(RuntimeError("no member"))
    )
    interaction = SimpleNamespace(
        type=discord.InteractionType.application_command,
        command=SimpleNamespace(
            _attr="block_links", qualified_name="moderations block links"
        ),
        guild_id=guild.id,
        channel_id=channel.id,
        user=create_member(guild, id=222, name="Admin"),
        extras={},
    )

    with caplog.at_level("INFO"):
        await events.on_interaction(interaction)

    [failed] = failures(caplog)
    assert failed.context.guild_id == str(guild.id)
    assert failed.context.user_id == "222"
    assert failed.context.channel_id == str(channel.id)


@pytest.fixture
def sink():
    """The bus as `LoggerHooks.start` wires it: folding first, then the sink."""
    trace_service.clear_sinks()
    root = logging.getLogger()
    previous_level = root.level
    root.setLevel(logging.INFO)

    folding = logger_module.TraceFoldingHandler()
    root.addHandler(folding)
    stored = StoredLogsHandler()

    yield stored

    root.removeHandler(folding)
    root.removeHandler(stored)
    root.setLevel(previous_level)
    trace_service.clear_sinks()


def stored_messages():
    return [document["message"] for document in debug_logs.drain()]


def test_a_nested_scope_does_not_repeat_the_opening_line(sink):
    """Broke as: the decorator and the button both added the same line, and a
    command reached through a button ran both, printing the invocation twice."""
    with trace_scope(
        "moderations birthdays", opening="`/moderations birthdays` started"
    ) as outer:
        with trace_scope(
            "moderations birthdays", opening="`/moderations birthdays` started"
        ):
            pass

        openings = [line for line in outer.lines if "started" in line["message"]]

    assert len(openings) == 1, [line["message"] for line in outer.lines]


def test_the_opening_line_belongs_to_the_trace_that_was_created(sink):
    with trace_scope("ping", opening="`/ping` started") as trace:
        assert any("`/ping` started" in line["message"] for line in trace.lines)


def test_no_timeline_line_uses_the_word_the_style_guide_forbids(sink):
    """`invoke` is on the writing-style skill's avoid list."""
    with trace_scope("ping", opening="`/ping` started") as trace:
        pass

    for line in trace.lines:
        assert "invoke" not in line["message"].lower()


def test_the_opening_line_reaches_the_stored_log(sink):
    """Broke as: production `guild.logs` had only boot records, because command
    activity never passed through `logging` at all."""
    with trace_scope("ping", opening="`/ping` started"):
        pass

    assert any("`/ping` started" in message for message in stored_messages())


def test_a_line_logged_inside_the_trace_is_both_folded_and_stored(sink):
    with trace_scope("moderations birthdays", opening="`/x` started") as trace:
        logging.getLogger("app.test").info("setup opened")

    assert any("setup opened" in line["message"] for line in trace.lines)
    assert any("setup opened" in message for message in stored_messages())


def test_a_trace_without_an_opening_logs_nothing_extra(sink):
    with trace_scope("on_message", silent_when_clean=True) as trace:
        pass

    assert trace.lines == []
    assert stored_messages() == []


def test_a_quiet_trace_stores_its_lines_under_the_session_and_posts_nothing(sink):
    """A form click is told by the session message; the engine lines it wrote
    still belong in the stored log, grouped by the session."""
    with trace_scope(
        "moderations block links:Answered", quiet=True, session_id="sess01"
    ) as trace:
        logging.getLogger("app.test").info(
            "form block_links sess01 rev=2 cursor=mode Answered -> active"
        )

    assert trace.is_noteworthy is False

    stored = [
        document for document in debug_logs.drain() if "rev=2" in document["message"]
    ]
    assert stored and stored[0].get("session_id") == "sess01"


def test_a_unit_of_work_keeps_the_result_it_named(sink):
    with trace_scope("birthday") as trace:
        trace.result = "registered"

    assert trace.result == "registered", "the Result field says how the command ended"

    with trace_scope("birthday") as failed:
        failed.result = "registered"
        logging.getLogger("app.test").error("reminders-api refused the payload")

    assert failed.result == "failure", "an error still wins"


async def test_a_confirmation_view_can_run_its_callback_under_a_trace_of_its_own(sink):
    """A confirmation answered after its command returned used to run with no
    trace, so what it did never reached the log channel."""
    from types import SimpleNamespace

    from app.ui.confirm_action import ConfirmActionView

    seen = []
    closed = []
    trace_service.register_sink(closed.append)

    async def on_confirm(interaction):
        seen.append(trace_service.current_trace())
        logging.getLogger("app.test").info("🎂 birthday replaced")

    view = ConfirmActionView(
        on_confirm=on_confirm, locale="pt-br", trace_name="birthday"
    )
    interaction = SimpleNamespace(
        guild_id=1,
        user=SimpleNamespace(
            id=9,
            guild_permissions=SimpleNamespace(administrator=False, manage_guild=False),
        ),
    )
    await view.confirm.callback(interaction)

    assert seen[0] is not None and seen[0].name == "birthday"
    assert [trace.name for trace in closed] == ["birthday"]
    assert any("birthday replaced" in line["message"] for line in closed[0].lines)
    assert closed[0].is_admin is False


async def test_a_clean_job_posts_nothing_and_a_failing_job_posts_one_error_card(
    log_channels,
):
    """A job reaches the log channels only when it fails, as one error card."""

    async def clean():
        logger_module.info("rotated the status")

    async def failing():
        logger_module.info("about to fail")
        raise RuntimeError("the schedule could not be read")

    await trace_service.run_traced(clean(), "status rotation", source="job")
    await log_channels.settled()
    assert log_channels.logs.messages == [] and log_channels.errors.messages == []

    await trace_service.run_traced(failing(), "due birthday", source="job")
    await log_channels.settled()
    [card] = log_channels.errors.cards
    assert "RuntimeError: the schedule could not be read" in shown(card)
    assert "Job run trace_id" in shown(card)
    assert log_channels.logs.messages == [], "the failed job posts no second message"


def test_a_form_error_is_named_by_the_command_the_member_ran(discord_logs):
    """A form's error, logged with the form's own context, names the slash command
    whose run it broke, with its feature's emoji, before the feature's name."""
    with trace_scope(
        "notifications kick lives",
        source="slash",
        guild_id="921659827523051530",
        feature="notifications_kick",
        command="notifications kick lives",
    ):
        record = make_record("Form error", level=logging.ERROR)
        record.context = ErrorContext(flow="form_notifications_kick")
        discord_logs.emit(record)

    [card] = discord_logs.channels["errors"].cards
    assert "🟩 **/notifications kick lives**" in shown(card)


async def test_a_job_that_fails_is_named_as_the_command_that_runs_it_declares(
    log_channels,
):
    """A job's error card names the job as its command declares it, with the
    command's emoji, never by the key or the reminder it runs under."""

    async def failing():
        raise RuntimeError("the channel refused the notice")

    await trace_service.run_traced(
        failing(),
        "birthday reminder 42",
        source="job",
        scheduled=False,
        job=Commands.REMINDER_API_TITLE_BIRTHDAY,
    )
    await log_channels.settled()

    [card] = log_channels.errors.cards
    assert "🎂 **Birthday notices**" in shown(card)
    assert "birthday reminder" not in shown(card)


def test_the_same_error_twice_within_the_hour_is_one_card_edited_to_x2(discord_logs):
    """A repeat edits the card of its error instead of posting a second one: the
    count, the last time and the newest run, and the card names the server by ID."""
    with trace_scope("on_message", source="internal", guild_id="1001"):
        discord_logs.emit(make_record("lookup 4521 failed", level=logging.ERROR))
    with trace_scope("on_message", source="internal", guild_id="1003") as second:
        discord_logs.emit(make_record("lookup 9876 failed", level=logging.ERROR))

    errors = discord_logs.channels["errors"]
    [card] = errors.cards
    text = shown(card)
    assert len(errors.messages) == 1, "the repeat edited the first card"
    assert "×2" in text
    assert "In `1001` and `1003`" in text
    assert f"trace_id `{second.id}`" in text, "the newest run is the one to read"


def test_seven_records_in_one_trace_become_one_timeline_and_no_message(discord_logs):
    """A clean webhook that logged seven times is one timeline, stored and searched,
    and no message: the channels get a card per run, per error and per event."""
    with trace_scope("reminder", source="webhook") as trace:
        for index in range(7):
            discord_logs.emit(make_record(f"step {index}"))

    assert [line["message"] for line in trace.lines] == [
        f"step {index}" for index in range(7)
    ]
    assert discord_logs.sends == []


async def test_a_plain_command_run_card_tells_what_its_events_say_it_did(
    deps, log_channels, scenario_factory
):
    """A slash command outside a form tells on its run card what the events it
    recorded say it did, never only that it ran: `/help` reads "Opened the help"."""
    from app.commands.help.cog import Help

    scenario = scenario_factory("en-us")
    await scenario.run_command(Help.help, Help(deps.bot))
    await log_channels.settled()

    [day] = log_channels.calls.messages
    [card] = day.thread.cards
    assert "▶️ /help" in shown(card)
    assert "Opened the help" in shown(card)
    assert "Ran /help" not in shown(card)


async def test_the_daily_report_opens_the_thread_its_day_card_started(log_channels):
    """Broke as: the day card was kept under the commands channel's own id and the
    Daily report looked it up under the configured id, so the report built from the
    real path had no Open the thread where the approved card has one.
    Shared behaviour: the day card's record in guild.messages, written by the log
    delivery and read by the Daily report.
    Exposed by: the real-path render of the Daily report.
    Guaranteed: the report of a day whose card started a thread opens that thread."""
    from datetime import datetime, timezone

    from app.commands.admin import digest
    from app.core import analytics

    analytics.record(
        "command.finished",
        guild_id="921659827523051530",
        actor=analytics.actor("user", "313"),
        props={"command": "/help", "kind": "slash", "outcome": "ran"},
    )
    await log_channels.settled()
    [day] = log_channels.calls.messages
    config = log_channels.bot.config
    reporter = SimpleNamespace(
        user=SimpleNamespace(name="Keiko"),
        config=SimpleNamespace(
            **vars(config),
            APP_VERSION="v1.0.0",
            KICK_CLIENT_ID="",
            KICK_CLIENT_SECRET="",
            BACKUP_AGE_PUBLIC_KEY="",
        ),
    )

    report = await digest.build_daily_report(
        reporter, datetime.now(timezone.utc).date()
    )

    [ran] = [
        block
        for section in report.sections
        for block in section.blocks
        if block.title.endswith("command ran")
    ]
    thread = f"https://discord.com/channels/{config.ADMIN_GUILD_ID}/{day.thread.id}"
    assert ran.link == ("Open the thread", thread)


async def test_a_command_run_posts_its_card_in_the_days_thread_and_marks_the_day(
    deps, log_channels
):
    """The first run of a day posts the day card and starts its thread; each run is
    one card in that thread; the day card is drawn again at most every ten minutes."""
    from app.core import analytics

    help_run = {"command": "/help", "kind": "slash", "outcome": "ran"}
    analytics.record(
        "command.finished",
        guild_id="921659827523051530",
        actor=analytics.actor("user", "313"),
        props={**help_run, "duration_ms": 120},
    )
    await log_channels.settled()

    [day] = log_channels.calls.messages
    [first] = day.thread.cards
    assert "▶️ /help" in shown(first)
    assert "By <@313> in `921659827523051530`" in shown(first)
    assert "1 command ran" in shown(day.view)

    analytics.record(
        "command.finished",
        guild_id="921659827523051530",
        actor=analytics.actor("user", "313"),
        props={**help_run, "command": "/clear", "duration_ms": 80},
    )
    await log_channels.settled()
    assert len(day.thread.cards) == 2 and len(log_channels.calls.messages) == 1
    assert "1 command ran" in shown(day.view), "edited only once its window passed"

    later = time.monotonic() + LogChannels.DAY_CARD_EDIT_SECONDS
    await log_channels.handler.edit_dirty_days(later)
    assert "2 commands ran" in shown(day.view)
