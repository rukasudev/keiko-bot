"""A command and everything pressed afterwards on the messages it produced are one flow:
one card in the day's thread, edited as the flow goes on, and one line of the day card.

A flow is named by the interaction that began it, found from what Discord says of the
message pressed (`interaction_metadata`), never from a command's name. It takes actions
for a day after it began, the time a restart, a full memory, a deleted card and an
archived thread do not end.
"""

import asyncio
import itertools
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest
from discord.message import MessageInteractionMetadata

from app import logger as logger_module
from app.constants import LogChannels
from app.core import analytics, flows, log_cards
from app.core.commands import MessageActionHandler, message_action
from app.core.events import Events
from app.data import data
from app.ui import message_actions
from tests.behavioral.harness import fake_interaction
from tests.helpers.components import card_texts
from tests.helpers.logs import Deliveries, FakeMessage, shown, too_many_edits

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("logging")]

SERVER, SERVER_NAME = 921659827523051530, "Toca do Rukasu"
OTHER_SERVER, OTHER_NAME = 1001, "Clube do Pixel"
RUKASU, BIA = 313482787149840394, 772000000000000001
COMMAND, PRESS = (
    discord.InteractionType.application_command,
    discord.InteractionType.component,
)
SERIALS = itertools.count(1)


def snowflake(moment):
    """An id Discord would give something it created at `moment`."""
    return discord.utils.time_snowflake(moment) + next(SERIALS)


def interaction(moment, *, message=None, user=RUKASU, guild_id=SERVER):
    """An interaction Discord created at `moment`: a slash command, or a press of a
    button of `message`."""
    return SimpleNamespace(
        id=snowflake(moment),
        type=PRESS if message is not None else COMMAND,
        created_at=moment,
        guild_id=guild_id,
        user=SimpleNamespace(id=user),
        message=message,
        extras={},
    )


def answer(answered, **metadata):
    """A message that answers the interaction `answered`, with what Discord writes of it,
    read by discord.py's own class."""
    written = {
        "id": str(answered.id),
        "type": answered.type.value,
        "user": {"id": str(answered.user.id), "username": "someone"},
        **{key: str(value) for key, value in metadata.items()},
    }
    if answered.message is not None:
        written["interacted_message_id"] = str(answered.message.id)
    told = MessageInteractionMetadata(state=MagicMock(), guild=None, data=written)
    return SimpleNamespace(id=snowflake(answered.created_at), interaction_metadata=told)


def alone(moment):
    """A message Keiko posted in a channel on its own, which says of no interaction."""
    return SimpleNamespace(id=snowflake(moment), interaction_metadata=None)


class Yesterday(datetime):
    """The clock of the day before, at six in the evening."""

    @classmethod
    def now(cls, tz=None):
        day = super().now(tz) - timedelta(days=1)
        return day.replace(hour=18, minute=0, second=0, microsecond=0)


@pytest.fixture
def now(monkeypatch):
    """Noon of yesterday, and every run recorded that evening: the actions of a test
    fall on one day that has passed and inside the day their flow takes actions,
    whatever the hour it runs at."""
    monkeypatch.setattr(analytics, "datetime", Yesterday)
    return Yesterday.now(timezone.utc).replace(hour=12)


def after(moment, minutes):
    return moment + timedelta(minutes=minutes)


def test_a_command_and_the_buttons_of_every_message_it_produced_are_one_flow(now):
    """The answer, a followup of it, the message a button of them opened, and the one a
    button of that one opened: each press is of the flow the command began."""
    command = interaction(now)
    first = answer(command)
    followup = answer(command, original_response_message_id=first.id)
    press = interaction(after(now, 1), message=followup, user=BIA)
    opened = answer(press)
    deeper = interaction(after(now, 2), message=opened)

    told = [flows.flow_of(one) for one in (command, press, deeper)]

    assert told == [str(command.id)] * 3


def test_two_runs_of_a_command_are_two_flows(now):
    first, second = interaction(now), interaction(after(now, 1))

    press = interaction(after(now, 2), message=answer(second))

    assert flows.flow_of(first) != flows.flow_of(second)
    assert flows.flow_of(press) == flows.flow_of(second)


def test_a_restart_keeps_the_messages_of_a_command_in_its_flow(now):
    """Discord says on the message which command it answered, so a process that
    remembers nothing still finds the flow."""
    command = interaction(now)
    message = answer(command)
    flows.flow_of(command)

    flows.reset()

    press = interaction(after(now, 5), message=message)
    assert flows.flow_of(press) == str(command.id)


def test_a_form_a_command_opened_names_the_command_behind_it(now):
    """A message that answers a modal says of the modal's interaction, and of the
    command that opened the modal inside it."""
    command = interaction(now)
    modal = {
        "id": str(snowflake(now)),
        "type": discord.InteractionType.modal_submit.value,
        "user": {"id": str(RUKASU), "username": "someone"},
        "triggering_interaction_metadata": {
            "id": str(command.id),
            "type": COMMAND.value,
            "user": {"id": str(RUKASU), "username": "someone"},
        },
    }
    told = MessageInteractionMetadata(state=MagicMock(), guild=None, data=modal)
    message = SimpleNamespace(id=snowflake(now), interaction_metadata=told)

    assert flows.flow_of(interaction(after(now, 1), message=message)) == str(command.id)


def test_a_message_keiko_posts_by_itself_joins_the_flow_that_posted_it(now):
    """Discord says nothing of a message sent to the channel, so what posts one while
    answering an interaction says it once; without it, the presses on the message are a
    flow of their own, one and not one each."""
    command = interaction(now)
    invite, unsaid = alone(now), alone(now)
    flows.posted(command, invite)

    assert flows.flow_of(interaction(after(now, 1), message=invite, user=BIA)) == str(
        command.id
    )
    first = interaction(after(now, 2), message=unsaid)
    second = interaction(after(now, 3), message=unsaid, user=BIA)
    assert flows.flow_of(first) == str(first.id)
    assert flows.flow_of(second) == str(first.id)


def test_a_day_after_it_began_a_flow_takes_no_more(now):
    """A press later than that begins a flow, which the next press on the same message
    continues."""
    command = interaction(now)
    message = answer(command)
    last = interaction(now + timedelta(hours=23, minutes=59), message=message)
    late = interaction(now + timedelta(hours=24), message=message)
    later = interaction(now + timedelta(hours=25), message=message)

    assert flows.flow_of(last) == str(command.id)
    assert flows.flow_of(late) == str(late.id)
    assert flows.flow_of(later) == str(late.id)


def test_what_is_remembered_of_the_flows_has_a_ceiling(now, monkeypatch):
    monkeypatch.setattr(LogChannels, "FLOW_LINKS_HELD", 10)

    for minute in range(30):
        flows.flow_of(interaction(after(now, minute), message=alone(now)))

    assert flows.held() == 10


def test_an_interaction_without_an_id_is_of_no_flow():
    assert flows.flow_of(SimpleNamespace()) is None
    assert flows.flow_of(MagicMock()) is None


@pytest.fixture
def buttons(monkeypatch):
    """Buttons no command owns, as any command could declare them."""

    async def opens(interaction, _about):
        await interaction.response.send_message("done", ephemeral=True)

    async def breaks(_interaction, _about):
        raise RuntimeError("the door is stuck")

    owned = {
        "edit_door": MessageActionHandler(opens, label="Edit the settings"),
        "close_door": MessageActionHandler(opens, label="End room"),
        "stuck_door": MessageActionHandler(breaks, label="Unlock"),
    }

    def found(name):
        return owned.get(name) or message_action(name)

    monkeypatch.setattr(log_cards, "message_action", found)
    monkeypatch.setattr(message_actions, "message_action", found)


@pytest.fixture
def thread_logs(deps, log_channels, buttons, monkeypatch):
    """The admin channels with the two servers Keiko is in."""
    names = {SERVER: SERVER_NAME, OTHER_SERVER: OTHER_NAME}
    log_channels.bot.get_guild = lambda guild_id: (
        SimpleNamespace(id=guild_id, name=names[guild_id])
        if guild_id in names
        else None
    )
    return log_channels


def ran(one, command="/sharescreen"):
    analytics.finished(one, "slash", "ran", command=command)


def pressed(one, action, outcome="ran", **told):
    analytics.finished(one, "action", outcome, action=action, **told)


async def drawn(logs, seconds=LogChannels.FLOW_CARD_EDIT_SECONDS):
    """Once `seconds` passed, every flow card still to draw is drawn."""
    await logs.settled()
    await logs.handler.edit_dirty_flows(time.monotonic() + seconds)


def cards_of(logs):
    [day] = logs.calls.messages
    return day.thread.messages


def lines_of(message):
    """The timed lines a card shows, without their time."""
    listed = shown(message.view).split("\n")
    return [line.split("` ", 1)[1] for line in listed if line.startswith("`")]


async def test_a_flow_is_one_card_with_one_timed_line_per_action(thread_logs, now):
    """Broke as: every button pressed on a command's answer posted a card of its own in
    the day's thread, so one use of a command read as many and nothing told them
    together.
    Shared behaviour: `flow_of` in `app/core/flows.py`, told by `DiscordLogsHandler`.
    Exposed by: /sharescreen, whose room is run from the buttons of its answer.
    Guaranteed: a command and what is pressed on its messages are one card, one
    timed line per action, a press by someone else naming that person.
    """
    command = interaction(now)
    message = answer(command)
    ran(command)
    pressed(interaction(after(now, 1), message=message), "edit_door")
    pressed(interaction(after(now, 13), message=message, user=BIA), "close_door")
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    text = shown(card.view)
    assert text.startswith("### ▶️ /sharescreen\n")
    assert f"By <@{RUKASU}> in `{SERVER}`\n" in text
    assert "`12:00` Ran /sharescreen\n`12:01` Pressed Edit the settings" in text
    assert f"`12:13` Pressed End room by <@{BIA}>" in text


async def test_the_real_buttons_of_a_real_answer_join_the_flow(
    thread_logs, scenario_factory, now, monkeypatch
):
    """The path a member takes: the command answers, its button is pressed, and so is
    one of the message that button opened, with no line about flows in any of them."""
    from app.commands.help.cog import Help

    monkeypatch.setattr(fake_interaction, "FIXED_MESSAGE_TIME", now)
    scenario = scenario_factory("en-us")
    await scenario.run_command(Help.help, Help(thread_logs.bot))
    told = scenario.live_messages[-1]
    await scenario.click_custom_id("ka:edit_door:1", on_message=told)
    opened = scenario.live_messages[-1]
    assert opened is not told
    await scenario.click_custom_id("ka:close_door:1", on_message=opened)
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    assert lines_of(card) == [
        "Opened the help",
        "Pressed Edit the settings",
        "Pressed End room",
    ]


async def test_a_burst_of_presses_is_one_edit(thread_logs, now):
    """The card is posted at once, and edited at most once every few seconds however
    many presses arrive: Discord limits the edits of a message."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    await thread_logs.settled()
    for minute in range(1, 8):
        pressed(interaction(after(now, minute), message=message), "edit_door")
        await thread_logs.settled()

    [card] = cards_of(thread_logs)
    assert card.edits == [], "the window of the first card is still open"
    await drawn(thread_logs)
    assert len(card.edits) == 1 and len(lines_of(card)) == 8
    await drawn(thread_logs, 2 * LogChannels.FLOW_CARD_EDIT_SECONDS)
    assert len(card.edits) == 1, "nothing new, nothing sent"


async def test_a_long_flow_keeps_its_first_and_its_latest_lines(thread_logs, now):
    command = interaction(now)
    message = answer(command)
    ran(command)
    for minute in range(1, 50):
        pressed(interaction(after(now, minute), message=message), "edit_door")
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    text, half = shown(card.view), LogChannels.RUN_CARD_LINES // 2
    assert len(lines_of(card)) == 2 * half
    assert "`12:00` Ran /sharescreen" in text and "`12:49`" in text
    first, latest = text.split(f"\n-# And {50 - 2 * half} more\n")
    assert first.endswith("`12:09` Pressed Edit the settings")
    assert latest.startswith("`12:40` Pressed Edit the settings")


async def day_card(logs, windows=1):
    """The day card once `windows` of its windows passed."""
    await logs.settled()
    later = time.monotonic() + windows * LogChannels.DAY_CARD_EDIT_SECONDS
    await logs.handler.edit_dirty_days(later)
    [day] = logs.calls.messages
    return shown(day.view)


async def test_a_press_that_fails_turns_its_flow_into_one_with_errors(thread_logs, now):
    command = interaction(now)
    message = answer(command)
    ran(command)
    pressed(
        interaction(after(now, 2), message=message, user=BIA),
        "stuck_door",
        "failed",
        error_type="RuntimeError",
    )
    pressed(
        interaction(after(now, 3), message=message, user=BIA), "close_door", "stopped"
    )
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    text = shown(card.view)
    assert text.startswith("### ❌ /sharescreen failed\n")
    assert "-# Failed with RuntimeError at Unlock button" in text
    assert lines_of(card) == [
        "Ran /sharescreen",
        f"Pressed Unlock by <@{BIA}>, failed with RuntimeError",
        f"Pressed End room by <@{BIA}>, denied",
    ]
    day = await day_card(thread_logs)
    assert "❌ **Commands with errors (1)**" in day


async def test_the_day_card_counts_flows_and_lists_one_line_each(thread_logs, now):
    """One line per flow with its server, who began it, when, and how many actions when
    more than one."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    for minute in (1, 2, 13):
        pressed(interaction(after(now, minute), message=message, user=BIA), "edit_door")
    ran(interaction(after(now, 20), user=BIA, guild_id=OTHER_SERVER), "/ranking")

    text = await day_card(thread_logs)

    assert "2 commands ran in 2 servers" in text
    assert text.count("<@") == 2
    assert "▶️ **Other commands (2)**" in text
    assert f"/sharescreen by <@{RUKASU}> at 12:00, 4 actions" in text
    assert f"/ranking by <@{BIA}> at 12:20" in text


async def test_the_events_older_than_flows_draw_one_line_each(thread_logs, now):
    """`events.commands` keeps the runs of the versions before for good: a run with no
    flow is a flow of its own."""
    for minute in (0, 1):
        analytics.record(
            "command.finished",
            guild_id=SERVER,
            actor=analytics.actor("user", RUKASU),
            props={"action": "edit_door", "kind": "action", "outcome": "ran"},
        )

    assert "2 commands ran" in await day_card(thread_logs)
    assert len(cards_of(thread_logs)) == 2


async def test_a_press_after_midnight_is_of_the_day_its_flow_began(
    thread_logs, monkeypatch
):
    """Midnight UTC is nine at night in Brazil: a flow that crosses it stays one card of
    one day, in the thread that has it."""
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0)
    command = interaction(today - timedelta(minutes=5))
    message = answer(command)
    ran(command)
    pressed(interaction(today + timedelta(seconds=1), message=message), "close_door")
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    assert lines_of(card) == ["Ran /sharescreen", "Pressed End room"]
    yesterday = log_cards.day_name(today - timedelta(days=1))
    assert f"Commands on {yesterday}" in await day_card(thread_logs)


async def test_an_edit_discord_refuses_waits_and_lands_later(thread_logs, now):
    """Discord refuses the edits of an old message after a few (30046): the flow keeps
    its lines and tries again at the pace of the day card."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    await thread_logs.settled()
    [card] = cards_of(thread_logs)
    card.channel.refusing_edits = True
    pressed(interaction(after(now, 1), message=message), "edit_door")
    await drawn(thread_logs)
    card.channel.refusing_edits = False

    await drawn(thread_logs, 3 * LogChannels.FLOW_CARD_EDIT_SECONDS)
    assert card.edits == [], "the refusal slows the next try down"
    await drawn(thread_logs, 2 * LogChannels.DAY_CARD_EDIT_SECONDS)
    assert lines_of(card) == ["Ran /sharescreen", "Pressed Edit the settings"]


async def test_a_deleted_card_is_posted_again_with_the_whole_flow(thread_logs, now):
    command = interaction(now)
    message = answer(command)
    ran(command)
    await thread_logs.settled()
    [card] = cards_of(thread_logs)
    card.delete()
    pressed(interaction(after(now, 1), message=message), "edit_door")
    await drawn(thread_logs)

    [again] = cards_of(thread_logs)
    assert again is not card
    assert lines_of(again) == ["Ran /sharescreen", "Pressed Edit the settings"]


async def test_a_card_in_an_archived_thread_is_edited_and_the_thread_stays_archived(
    thread_logs, now
):
    """A new day archives the threads of the days before, and Discord refuses to edit in
    an archived one (50083)."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    await thread_logs.settled()
    [card] = cards_of(thread_logs)
    card.channel.archived = True
    pressed(interaction(after(now, 1), message=message), "edit_door")
    await drawn(thread_logs)

    assert lines_of(card) == ["Ran /sharescreen", "Pressed Edit the settings"]
    assert card.channel.archived is True


def restarted(logs):
    """The process stops and starts: nothing it remembered of the flows is left."""
    analytics.unregister_observer(logs.handler.observe)
    flows.reset()
    handler = logger_module.DiscordLogsHandler(logs.bot)
    logger_module.logger.removeHandler(handler)
    deliveries = Deliveries()
    handler.schedule_send = deliveries
    return SimpleNamespace(
        handler=handler, settled=deliveries.settled, calls=logs.calls
    )


async def test_a_restart_goes_on_with_the_same_card_and_its_lines(thread_logs, now):
    """The card's message is kept in `guild.messages` and its lines are read back from
    `events.commands`."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    pressed(interaction(after(now, 1), message=message, user=BIA), "edit_door")
    await drawn(thread_logs)
    await analytics.flush()

    after_restart = restarted(thread_logs)
    pressed(interaction(after(now, 9), message=message), "close_door")
    await drawn(after_restart)
    after_restart.handler.close()

    [card] = cards_of(thread_logs)
    assert lines_of(card) == [
        "Ran /sharescreen",
        f"Pressed Edit the settings by <@{BIA}>",
        "Pressed End room",
    ]


async def test_more_flows_than_the_process_holds_still_edit_their_cards(
    thread_logs, now, monkeypatch
):
    """The flows held have a ceiling; one that left memory comes back as after a
    restart."""
    monkeypatch.setattr(LogChannels, "FLOWS_HELD", 2)
    commands = [interaction(after(now, minute)) for minute in range(4)]
    for command in commands:
        ran(command)
    await drawn(thread_logs)
    await analytics.flush()
    assert thread_logs.handler.flows_held() == 2

    press = interaction(after(now, 9), message=answer(commands[0]))
    pressed(press, "close_door")
    await drawn(thread_logs)

    first, *others = cards_of(thread_logs)
    assert len(others) == 3
    assert lines_of(first) == ["Ran /sharescreen", "Pressed End room"]


async def test_a_card_discord_would_not_take_is_tried_again(thread_logs, now, capsys):
    """Discord down when the flow began: nothing reaches the member, the failure is on
    stderr, and the card arrives with every action once Discord is back."""
    command = interaction(now)
    message = answer(command)
    down = {"calls": 0}
    send = thread_logs.calls.send

    async def refused(**_posted):
        down["calls"] += 1
        response = SimpleNamespace(status=500, reason="Server Error")
        raise discord.HTTPException(response, "Discord is down")

    thread_logs.calls.send = refused
    ran(command)
    await thread_logs.settled()
    assert "[keiko] log card failed: HTTPException" in capsys.readouterr().err
    thread_logs.calls.send = send
    pressed(interaction(after(now, 1), message=message), "edit_door")
    await drawn(thread_logs, 2 * LogChannels.DAY_CARD_EDIT_SECONDS)

    [card] = cards_of(thread_logs)
    assert down["calls"] == 1
    assert lines_of(card) == ["Ran /sharescreen", "Pressed Edit the settings"]


async def test_a_form_a_button_opens_keeps_its_own_card(thread_logs, now):
    """A form session has steps, refusals and an ending of its own to tell: its card
    says so, and the flow's card stays what was pressed."""
    command = interaction(now)
    message = answer(command)
    ran(command, "/setup")
    opening = interaction(after(now, 1), message=message)
    analytics.taken_by_session(opening)
    pressed(opening, "edit_door")
    analytics.record(
        "command.finished",
        guild_id=SERVER,
        cog="default_roles",
        session_id="a-session",
        actor=analytics.actor("user", RUKASU),
        props={"kind": "setup", "outcome": "saved", "duration_ms": 5},
    )
    await drawn(thread_logs)

    flow, form = [
        card for day in thread_logs.calls.messages for card in day.thread.messages
    ]
    assert lines_of(flow) == ["Ran /setup"]
    assert "### ✅ Auto Roles saved" in shown(form.view)


async def test_a_message_that_cannot_be_read_costs_the_flow_and_nothing_else(
    thread_logs, now
):
    """Logging is best effort: a press whose message Keiko cannot read raises nothing
    into the interaction and still gets its card."""
    unreadable = SimpleNamespace(id=snowflake(now), interaction_metadata=object())
    one = interaction(now, message=unreadable)
    one.message.interaction_metadata = SimpleNamespace(type=COMMAND)

    pressed(one, "edit_door")
    await drawn(thread_logs)

    assert flows.flow_of(one) is None
    [card] = cards_of(thread_logs)
    assert lines_of(card) == ["Pressed Edit the settings"]


async def test_two_presses_at_once_post_one_card(thread_logs, now):
    """The first card of a flow is still on its way when the next press ends."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    pressed(interaction(after(now, 1), message=message), "edit_door")
    await asyncio.sleep(0)
    pressed(interaction(after(now, 2), message=message), "close_door")
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    assert isinstance(card, FakeMessage)
    assert len(lines_of(card)) == 3


async def test_no_card_of_the_thread_says_the_name_of_a_server(thread_logs, now):
    """Broke as: a flow's card and the day's card wrote the server's name, which is
    private to its owner, in a channel others may read.
    Shared behaviour: the cards of `app/core/log_cards.py`, posted by
    `DiscordLogsHandler`.
    Exposed by: the maintainer reading the prints of the command threads.
    Guaranteed: with the names known to Discord and to the database, the thread, its
    title and the day's card say a server by its ID alone.
    """
    await data().guild_settings.record_join(
        SERVER, RUKASU, {"language": "en-us"}, SERVER_NAME, BIA
    )
    ran(interaction(now))
    ran(interaction(after(now, 1), guild_id=OTHER_SERVER))
    await drawn(thread_logs)

    [day] = thread_logs.calls.messages
    view = await thread_logs.handler.day_view(now.date())
    sent = [day.thread.name, str(view.to_components()), str(day.view.to_components())]
    sent += [str(card.view.to_components()) for card in cards_of(thread_logs)]
    assert [text for text in sent if SERVER_NAME in text or OTHER_NAME in text] == []
    assert str(SERVER) in sent[1] and str(OTHER_SERVER) in sent[1]


def busy_day(now):
    """The commands of a day of two pages, one a minute."""
    for minute in range(LogChannels.DAY_PAGE_FLOWS + 1):
        ran(interaction(after(now, minute)), f"/command{minute}")


def reads_that_wait(monkeypatch):
    """The reads of the day card stop once they have what the database held, until the
    event returned second is set; the first is set when one is waiting."""
    waiting, released = asyncio.Event(), asyncio.Event()
    read = logger_module.day_flows

    async def slow(day):
        found = await read(day)
        waiting.set()
        await released.wait()
        return found

    monkeypatch.setattr(logger_module, "day_flows", slow)
    return waiting, released


async def test_a_page_turned_while_the_card_is_redrawn_stays_turned(
    thread_logs, monkeypatch, now
):
    """A redraw reads the page, then the database: a page turned meanwhile is drawn
    after it, never under it."""
    busy_day(now)
    await day_card(thread_logs)
    [day] = thread_logs.calls.messages
    ran(interaction(after(now, 30)), "/later")
    await thread_logs.settled()
    waiting, released = reads_that_wait(monkeypatch)
    window = time.monotonic() + 2 * LogChannels.DAY_CARD_EDIT_SECONDS

    redraw = asyncio.ensure_future(thread_logs.handler.edit_dirty_days(window))
    await waiting.wait()
    turn = asyncio.ensure_future(
        thread_logs.handler.turn_day(now.date(), 2, lambda view: day.edit(view=view))
    )
    await asyncio.sleep(0)
    released.set()
    await asyncio.gather(redraw, turn)

    assert "Page 2 of 2, times in UTC" in shown(day.view)


async def test_a_command_that_ends_while_the_card_is_redrawn_is_drawn_next(
    thread_logs, monkeypatch, now
):
    ran(interaction(now), "/first")
    await day_card(thread_logs)
    ran(interaction(after(now, 1)), "/second")
    await thread_logs.settled()
    waiting, released = reads_that_wait(monkeypatch)
    window = time.monotonic() + 2 * LogChannels.DAY_CARD_EDIT_SECONDS

    redraw = asyncio.ensure_future(thread_logs.handler.edit_dirty_days(window))
    await waiting.wait()
    ran(interaction(after(now, 2)), "/third")
    released.set()
    await redraw

    assert "/third by" in await day_card(thread_logs, windows=4)


async def test_a_restart_keeps_the_page_of_the_day_card(thread_logs, now):
    """The page is read from the buttons of the card a restart left."""
    busy_day(now)
    await day_card(thread_logs)
    [day] = thread_logs.calls.messages
    await thread_logs.handler.turn_day(now.date(), 2, lambda view: day.edit(view=view))
    await analytics.flush()

    after_restart = restarted(thread_logs)
    ran(interaction(after(now, 30)), "/later")
    redrawn = await day_card(after_restart, windows=2)
    after_restart.handler.close()

    assert "Page 2 of 2, times in UTC" in redrawn and "/later by" in redrawn


async def test_a_flow_posted_again_late_counts_its_hidden_lines_once(thread_logs, now):
    """Its card was deleted and Discord refused the new one at first: the flow is read
    back from the database, and what it already held is not counted again."""
    command = interaction(now)
    message = answer(command)
    ran(command)
    presses = LogChannels.RUN_CARD_LINES + 5
    for minute in range(1, presses):
        pressed(interaction(after(now, minute), message=message), "edit_door")
    await drawn(thread_logs)
    [card] = cards_of(thread_logs)
    card.delete()
    send = card.channel.send

    def refused(**_posted):
        raise too_many_edits()

    card.channel.send = refused
    pressed(interaction(after(now, presses), message=message), "edit_door")
    await drawn(thread_logs)
    card.channel.send = send
    await drawn(thread_logs, 3 * LogChannels.DAY_CARD_EDIT_SECONDS)

    [again] = cards_of(thread_logs)
    assert "And 6 more" in shown(again.view)


async def test_a_flow_card_is_forgotten_when_its_flow_takes_no_more_actions(
    thread_logs, deps, now
):
    """`guild.messages` drops a document at its `expires_at`; one without it stays for
    good."""
    command = interaction(now)
    ran(command)
    await thread_logs.settled()

    kept = deps.mongo_client.guild.messages.find_one({"subject": f"flow:{command.id}"})

    assert kept["expires_at"] == flows.ends(str(command.id))


async def test_a_message_opened_by_a_press_that_is_no_run_stays_in_the_flow(
    thread_logs, now
):
    """A press that only opens a form or turns a page records no run, and the message
    it opened still belongs to the command."""
    command = interaction(now)
    ran(command)
    quiet = interaction(after(now, 1), message=answer(command))
    quiet.data = {"custom_id": "ka:edit_door:"}
    await Events(SimpleNamespace()).on_interaction(quiet)
    pressed(interaction(after(now, 2), message=answer(quiet)), "close_door")
    await drawn(thread_logs)

    [card] = cards_of(thread_logs)
    assert lines_of(card) == ["Ran /sharescreen", "Pressed End room"]


async def test_the_day_card_stays_on_the_page_an_operator_turned_to(
    thread_logs, scenario_factory, deps, monkeypatch, now
):
    """The day card is one message everyone reads and a new command draws again: Next
    turns it in place for an operator, a new command keeps its page, and anyone else
    is refused and turns nothing."""
    busy_day(now)
    first = await day_card(thread_logs)
    monkeypatch.setattr(logger_module, "delivery", lambda: thread_logs.handler)
    scenario = scenario_factory(locale="en-us")
    deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    drawn_now = await thread_logs.handler.day_view(now.date())
    await scenario.interaction().response.send_message(view=drawn_now)
    card = scenario.live_messages[-1]
    following = f"ka:next_day_page:{now.date().isoformat()}:2"

    scenario.user.guild_permissions = discord.Permissions.none()
    await scenario.click_custom_id(following, on_message=card)
    refused = card_texts(scenario.live_messages[-1].view)[0]
    untouched = shown(card.view)
    ran(interaction(after(now, 30)), "/later")
    kept = await day_card(thread_logs, windows=2)

    scenario.user.guild_permissions = discord.Permissions(administrator=True)
    await scenario.click_custom_id(following, on_message=card)
    ran(interaction(after(now, 31)), "/latest")
    redrawn = await day_card(thread_logs, windows=3)

    assert following in str(drawn_now.to_components())
    assert "/command0 by" in first and "/command15 by" not in first
    assert refused == "### 🔒 Only an Administrator opens /admin"
    for page in (untouched, kept):
        assert "Page 1 of 2, times in UTC" in page and "/command0 by" in page
    for page in (shown(card.view), redrawn):
        assert "Page 2 of 2, times in UTC" in page
        assert "/command15 by" in page and "/command0 by" not in page
    assert "/latest by" in redrawn


async def test_a_page_turn_discord_refuses_is_a_failure_and_turns_nothing(
    thread_logs, scenario_factory, deps, analytics_events, monkeypatch, now
):
    """The turn ends as a failed run, so its card says so, and the day card stays on
    the page everyone was reading."""
    busy_day(now)
    await day_card(thread_logs)
    [day] = thread_logs.calls.messages
    scenario = scenario_factory(locale="en-us")
    deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    scenario.user.guild_permissions = discord.Permissions(administrator=True)
    turn = thread_logs.handler.turn_day

    async def refused(day, page, _show):
        def fails(view):
            raise too_many_edits()

        await turn(day, page, fails)

    delivery = SimpleNamespace(turn_day=refused)
    monkeypatch.setattr(logger_module, "delivery", lambda: delivery)
    with pytest.raises(discord.HTTPException):
        await scenario.click_custom_id(
            f"ka:next_day_page:{now.date().isoformat()}:2",
        )
    ran(interaction(after(now, 30)), "/later")
    await thread_logs.settled()
    window = time.monotonic() + 2 * LogChannels.DAY_CARD_EDIT_SECONDS
    await thread_logs.handler.edit_dirty_days(window)

    [failed] = [
        event["props"]
        for event in analytics_events
        if event["type"] == "command.finished" and event["props"].get("action")
    ]
    assert (failed["action"], failed["outcome"]) == ("next_day_page", "failed")
    assert "17 commands ran" in shown(day.view) and "Page 1 of 2" in shown(day.view)
