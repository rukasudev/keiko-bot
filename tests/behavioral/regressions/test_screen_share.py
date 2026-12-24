"""/tela (`screen_share`): what the owner of a screen-share room and the members who
ask to watch it are told is what Keiko did."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest
from pymongo.errors import AutoReconnect

from app.constants import Commands, DiscordLimits
from app.core.dates import duration_label
from app.core.utils import ml
from tests.behavioral.flows.screen_share import (
    GENERAL,
    as_member,
    claims_of,
    clock_at,
    invites,
    link_of,
    member,
    on_the_controls,
    only_who_bia_picks,
    opens_a_room,
    opens_the_settings,
    reported,
    room_of,
    room_scenario,
    routed_id,
    runs_tela,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.rooms import room_document
from tests.helpers.components import button_labels, card_texts

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]

LOCALE = "pt-br"


async def test_letting_a_member_in_says_the_link_went_by_direct_message(
    scenario_factory, deps
):
    """Broke as (rooms round 3, discord-15): after Bia let Duda in from her direct
    messages, Keiko answered "Mandei para @Duda o link da sua sala em #geral", which
    reads as the link posted in #geral, while it went to Duda by direct message.
    Shared behaviour: none, the owner's answer to an ask to watch
    (`screen_share.ui.responses.ask`). Exposed by: screen_share, a room of picked
    people. Guaranteed: the link reaches the member by direct message, the channel
    never carries it, and the owner's answer never names the channel as where it
    went."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio")
    duda = member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, caio)
    asking = as_member(scenario_factory, scenario, duda)
    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    await asking.click_custom_id(routed_id(invites(scenario)[-1], "room_enter"))
    await asking.click(ml("screen_share.ui.buttons.ask.label", LOCALE))
    asked = scenario.user.inbox[0]

    await scenario.click(
        ml("screen_share.ui.buttons.admit.label", LOCALE), on_message=asked
    )

    [admitted] = duda.inbox
    assert claims_of(link_of(admitted, enter))["sub"] == str(duda.id)
    posted = [
        item.url
        for message in invites(scenario)
        for item in message.view.walk_children()
        if getattr(item, "url", None)
    ]
    assert not [link for link in posted if "#t=" in link]
    told = "\n".join(card_texts(asked.view))
    assert f"<#{GENERAL}>" not in told, told


async def test_letting_in_a_member_with_closed_messages_says_the_link_did_not_go(
    scenario_factory, deps
):
    """Broke as (writing review before the rooms PR): Duda's direct messages were
    closed, so her link never reached her, and Keiko still told Bia "Mandei o link da
    sala para @Duda por mensagem direta!".
    Shared behaviour: none, the owner's answer to an ask to watch
    (`screen_share.ui.responses.ask`). Exposed by: screen_share, a room of picked
    people. Guaranteed: the owner reads that the link went only when it did, and
    otherwise what the member does to come in."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    duda = member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, member(scenario, 602, "Caio"))
    asking = as_member(scenario_factory, scenario, duda)
    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    await asking.click_custom_id(routed_id(invites(scenario)[-1], "room_enter"))
    await asking.click(ml("screen_share.ui.buttons.ask.label", LOCALE))
    duda.dms_open = False
    asked = scenario.user.inbox[0]

    await scenario.click(
        ml("screen_share.ui.buttons.admit.label", LOCALE), on_message=asked
    )

    told = "\n".join(card_texts(asked.view))
    sent = copy_text("screen_share.ui.responses.ask.overrides.1.description", LOCALE)
    assert duda.inbox == []
    assert sent.partition("$user")[0] not in told, told
    assert f"**{enter}**" in told, told


async def test_the_invite_of_picked_people_tells_no_one_to_ask_for_the_password(
    scenario_factory, deps
):
    """Broke as (writing review before the rooms PR): a room with a password turned
    into one of picked people still read "🔑 Tem senha! Peça para @Bia" on its invite,
    while the service asks no picked person for it and lets nobody else try.
    Shared behaviour: none, the invite's `password` row. Exposed by: screen_share.
    Guaranteed: the invite speaks of the password only where someone needs it."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot, "pipoca90")
    asks = copy_text("screen_share.ui.cards.room.rows.password.description", LOCALE)
    line = asks.partition("$host")[0]
    assert line in "\n".join(card_texts(invites(scenario)[-1].view))

    await only_who_bia_picks(scenario, member(scenario, 602, "Caio"))

    assert line not in "\n".join(card_texts(invites(scenario)[-1].view))


async def test_the_owner_who_taps_entrar_on_the_invite_gets_their_own_way_in(
    scenario_factory, deps
):
    """Broke as (rooms round 10): in a room whoever asks may enter, Entrar on the
    invite was a link to the room's public page, so Keiko never learned who tapped it;
    Bia, who opened the room, missed her own card above the invite, tapped Entrar and
    landed on the join screen, knocking on her own room as a viewer.
    Shared behaviour: none, the invite's Entrar (`screen_share.ui.buttons.enter`, the
    `room_enter` action) and its answer (`screen_share.ui.responses.guest`). Exposed
    by: screen_share, a room whoever asks may enter. Guaranteed: Entrar answers the
    room's owner privately with Ir para a sala, on a link that enters as the owner."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)

    await scenario.click_custom_id(routed_id(invites(scenario)[-1], "room_enter"))

    answer = scenario.current_message
    to_the_room = ml("screen_share.ui.buttons.go.label", LOCALE)
    claims = claims_of(link_of(answer, to_the_room))
    assert answer.ephemeral
    assert (claims["role"], claims["sub"]) == ("owner", str(scenario.user.id))


async def test_a_press_on_the_invite_goes_on_with_the_flow_of_its_command(
    scenario_factory, deps, analytics_events
):
    """Broke as: (new with the flows) the invite is posted to the channel, so Discord
    says of no interaction on it, and a press on it was a log card of its own.
    Shared behaviour: `flows.posted`. Exposed by: screen_share. Guaranteed: /tela and
    the presses on its invite are one flow, told on one log card."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    invite = invites(scenario)[-1]

    await scenario.click_custom_id(routed_id(invite, "room_enter"), on_message=invite)

    ended = [
        event["props"]
        for event in analytics_events
        if event["type"] == "command.finished"
    ]
    assert ended[-1]["action"] == "room_enter"
    assert len({props["flow_id"] for props in ended}) == 1, ended


async def test_a_room_nobody_shares_in_closes_as_idle_and_counts_only_until_then(
    scenario_factory, deps
):
    """Broke as (rooms, the maintainer's day limit): a room left open overnight with
    nothing happening ran until it expired and counted 4 h 20 min of the next day, so
    /tela answered "Seu tempo de sala de hoje acabou" that afternoon; the rooms
    service never closed a room nobody used, and the bot had no words for it.
    Shared behaviour: none, the end the rooms service reports (`room.ended`) on the
    invite (`screen_share.ui.cards.room`) and the day's room time. Exposed by:
    screen_share, the free plan's six hours a day. Guaranteed: a room the service
    closes because nobody was sharing says so on its invite, in words of its own, and
    counts only until it closed, so the member opens a room again the same day."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    yesterday = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
    midnight = datetime(2026, 12, 18, 3, 10, tzinfo=timezone.utc)
    with clock_at(yesterday):
        await opens_a_room(scenario, deps.bot)
    expired = room_of(invites(scenario)[-1])
    with clock_at(yesterday + timedelta(hours=6)):
        await reported(expired, "room.ended", reason="expired", minutes=0, peak=1)
    with clock_at(midnight):
        await opens_a_room(scenario, deps.bot)
    idle = room_of(invites(scenario)[-1])
    with clock_at(midnight + timedelta(minutes=20)):
        await reported(idle, "room.ended", reason="idle", minutes=0, peak=1)

    with clock_at(midnight + timedelta(hours=6, minutes=20)):
        await runs_tela(scenario, deps.bot)

    expired_said, idle_said = (
        card_texts(message.view)[1] for message in invites(scenario)
    )
    assert idle_said != expired_said
    assert copy_text("screen_share.ui.cards.room.overrides.1.description", LOCALE) in (
        idle_said
    )
    shown = "\n".join(card_texts(scenario.current_message.view))
    assert copy_text("screen_share.ui.cards.limit.title", LOCALE) not in shown
    assert ml("screen_share.ui.buttons.start.label", LOCALE) in button_labels(
        scenario.current_message
    )
    [kept] = deps.mongo_client.guild.rooms.find({"_id": idle})
    assert (kept["reason"], kept["ended_at"]) == (
        "idle",
        midnight + timedelta(minutes=20),
    )


async def test_a_late_report_never_opens_the_invite_of_a_room_that_ended(
    scenario_factory, deps
):
    """Broke as (rooms round 20): the rooms service tries a report again when the bot
    did not take it, so how a room was could arrive after its end, and the invite of
    the ended room went back to offering Entrar and stayed so.
    Shared behaviour: none, the reports of the rooms service on the invite
    (`room.updated`). Exposed by: screen_share, a bot that restarted while a room
    ended. Guaranteed: once a room ended, its invite keeps saying so whatever arrives
    after."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    room = room_of(invites(scenario)[-1])
    await reported(room, "room.ended", reason="owner", minutes=5, peak=2)
    over = card_texts(invites(scenario)[-1].view)

    await reported(room, "room.updated", people=2, sharing=True, access="approval")

    [message] = invites(scenario)
    assert card_texts(message.view) == over
    assert ml("screen_share.ui.buttons.enter.label", LOCALE) not in button_labels(
        message
    )


async def test_my_rooms_counts_every_room_of_the_day_even_the_ones_it_does_not_list(
    scenario_factory, deps
):
    """Broke as (rooms round 20, the review): with twelve rooms of 20 minutes in one
    day, Minhas salas said "Hoje você já usou 3 h 20 min", the time of the ten rooms it
    lists, while the day's limit counted the 4 hours of all twelve.
    Shared behaviour: none, the day's room time on Minhas salas
    (`screen_share.ui.records.history`) and on the limit of /tela. Exposed by:
    screen_share, a member with more rooms in a day than the list shows. Guaranteed:
    Minhas salas tells the room time of the whole day, however many rooms it lists."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    noon = datetime(2026, 12, 18, 15, tzinfo=timezone.utc)
    count = Commands.SCREEN_SHARE_HISTORY_SHOWN + 2
    lasted = timedelta(minutes=20)
    deps.mongo_client.guild.rooms.insert_many(
        [
            room_document(
                f"earlierroom{number}",
                scenario.guild.id,
                scenario.user.id,
                noon - timedelta(minutes=30 * (count - number)),
                lasted=lasted,
            )
            for number in range(count)
        ]
    )

    with clock_at(noon):
        await runs_tela(scenario, deps.bot)
        await on_the_controls(scenario, "history")

    used = duration_label(int((lasted * count).total_seconds()), LOCALE)
    told = copy_text(
        "screen_share.ui.records.history.description",
        LOCALE,
        used=used,
        hours=Commands.SCREEN_SHARE_DAILY_HOURS,
    )
    shown = "\n".join(card_texts(scenario.current_message.view))
    assert told in shown, shown


async def test_the_settings_open_with_more_people_let_in_than_a_select_shows(
    scenario_factory, deps
):
    """Broke as (rooms round 20, the review): each member the owner lets in joins the
    room's list, and Editar put all of them in the member select, which Discord takes
    25 of, so past the 25th the settings no longer opened.
    Shared behaviour: none, the member select of the settings
    (`screen_share.ui.cards.settings`). Exposed by: screen_share, a room of picked
    people whose owner lets many in. Guaranteed: the settings open showing the first
    people Discord has room for, and saving a change to them keeps everyone the select
    does not show."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    people = [
        member(scenario, 700 + number, f"Pessoa {number}")
        for number in range(DiscordLimits.SELECT_VALUES + 5)
    ]
    ids = [str(someone.id) for someone in people]
    await opens_a_room(scenario, deps.bot)
    room = room_of(invites(scenario)[-1])
    allowed = {"access": "invite", "invitees": {"users": ids, "roles": []}}
    await deps.bot.rooms.update(room, allowed)
    choose = ml("screen_share.ui.texts.choose.members", LOCALE)

    await opens_the_settings(scenario)

    [select] = [
        item
        for item in scenario.current_message.view.walk_children()
        if getattr(item, "placeholder", None) == choose
    ]
    shown = [str(value.id) for value in select.default_values]
    assert shown == ids[: DiscordLimits.SELECT_VALUES]

    kept = [someone.name for someone in people[2 : DiscordLimits.SELECT_VALUES]]
    await scenario.select_option(kept, target=choose)
    await scenario.click("screen_share:confirm")

    saved = deps.bot.rooms.held[room]["invitees"]["users"]
    assert sorted(saved) == sorted(ids[2:])


async def test_a_room_the_service_did_not_end_stays_open_and_its_owner_is_told(
    scenario_factory, deps
):
    """Broke as (architecture review before the rooms PR): with the rooms service not
    answering, Encerrar sala told Bia "Essa sala fechou" and closed the invite, while
    everyone inside went on watching her screen and tapping Encerrar sala again said
    the room was over.
    Shared behaviour: none, `end_room`. Exposed by: screen_share. Guaranteed: a room
    is over for Keiko only when the service ended it or no longer has it, and the
    owner can try again on the same question."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    room = room_of(invites(scenario)[-1])
    await on_the_controls(scenario, "end")
    question = scenario.current_message
    deps.bot.rooms.down = True

    await scenario.click("card_confirm", on_message=question)

    told = copy_text("screen_share.ui.errors.not_ended.title", LOCALE)
    shown = [card_texts(message.view) for message in scenario.live_messages]
    assert told in "\n".join(text for texts in shown for text in texts)
    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert kept["state"] == "open"
    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    assert enter in button_labels(invites(scenario)[-1])

    deps.bot.rooms.down = False
    await scenario.click("card_confirm", on_message=question)

    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert (kept["state"], room in deps.bot.rooms.held) == ("over", False)


@pytest.mark.parametrize("asks_again", [False, True])
async def test_tela_where_keiko_cannot_post_says_which_permission_is_missing(
    scenario_factory, deps, asks_again
):
    """Broke as (architecture review before the rooms PR): in a channel where Keiko may
    not send messages, Iniciar sala left the card as it was, with dead buttons and no
    word about it.
    Shared behaviour: `feature_health.missing_permissions`, moved out of /clear.
    Exposed by: screen_share. Guaranteed: /tela names the missing permission before
    the room is set up, and again when it was lost before Iniciar sala."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    channel = scenario.guild.text_channels[0]
    if asks_again:
        await runs_tela(scenario, deps.bot)
    channel.denied.add("send_messages")

    if asks_again:
        await scenario.click(ml("screen_share.ui.buttons.start.label", LOCALE))
    else:
        await runs_tela(scenario, deps.bot)

    told = "\n".join(card_texts(scenario.current_message.view))
    assert copy_text("screen_share.ui.errors.cannot_post.title", LOCALE) in told
    assert ml("texts.permission_names.send_messages", LOCALE) in told
    assert deps.bot.rooms.ops("create") == []
    assert invites(scenario) == []


async def test_a_room_keiko_could_not_keep_leaves_no_room_and_no_invite(
    scenario_factory, deps, monkeypatch
):
    """Broke as (architecture review before the rooms PR): with the database failing
    right after the invite was posted, the room and its invite stayed live with no
    record of them, so nothing could ever close or redraw it, and Bia read nothing.
    Shared behaviour: none, `_start_room`. Exposed by: screen_share. Guaranteed: a
    start that fails half way takes back what it did and tells the member."""
    from app.data.guild.rooms import Rooms

    async def fails(self, opened):
        raise AutoReconnect("the database is away")

    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    monkeypatch.setattr(Rooms, "insert_room", fails)

    with pytest.raises(AutoReconnect):
        await opens_a_room(scenario, deps.bot)

    assert deps.bot.rooms.held == {}
    assert [one for one in invites(scenario) if not one.deleted] == []
    told = copy_text("screen_share.ui.errors.unavailable.title", LOCALE)
    assert told in "\n".join(card_texts(scenario.current_message.view))


async def test_the_open_room_goes_on_when_the_new_one_cannot_be_created(
    scenario_factory, deps
):
    """Broke as (architecture review before the rooms PR): Abrir a nova ended the open
    room before the service created the new one, so with the service failing Bia lost
    both.
    Shared behaviour: none, `_start_room`. Exposed by: screen_share. Guaranteed: the
    open room ends only once the new one is up."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    first = room_of(invites(scenario)[-1])
    await runs_tela(scenario, deps.bot)
    await scenario.click("card_cancel")
    deps.bot.rooms.down = True

    await scenario.click(ml("screen_share.ui.buttons.start.label", LOCALE))

    [kept] = deps.mongo_client.guild.rooms.find({"_id": first})
    assert (kept["state"], first in deps.bot.rooms.held) == ("open", True)
    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    assert enter in button_labels(invites(scenario)[0])


async def test_the_invite_of_a_room_opened_in_a_thread_closes_with_it(
    scenario_factory, deps
):
    """Broke as (architecture review before the rooms PR): discord.py's `get_channel`
    finds no thread, so the invite of a room opened in one never changed again and
    offered Entrar for good.
    Shared behaviour: none, `redraw_invite`. Exposed by: screen_share. Guaranteed: the
    invite follows its room in a thread, listed or archived."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    room = room_of(invites(scenario)[-1])
    thread = scenario.guild.text_channels[0]
    scenario.guild.get_channel = lambda _id: None
    scenario.guild.get_channel_or_thread = lambda _id: None
    deps.bot.fetch_channel = AsyncMock(return_value=thread)

    await reported(room, "room.ended", reason="owner", minutes=5, peak=2)

    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    assert enter not in button_labels(invites(scenario)[-1])


async def test_a_room_whose_end_was_never_reported_closes_when_someone_finds_it_gone(
    scenario_factory, deps
):
    """Broke as (architecture review before the rooms PR): with the bot down when the
    room ended, its last report was lost; the room stayed open in Keiko's record, the
    invite kept Entrar, /tela said there was a room open and the day's time went on
    until the room's latest end.
    Shared behaviour: none, `_reached`. Exposed by: screen_share. Guaranteed: the first
    person the service answers that the room is gone closes its record and its
    invite."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    room = room_of(invites(scenario)[-1])
    deps.bot.rooms.held.pop(room)

    await scenario.click_custom_id(routed_id(invites(scenario)[-1], "room_enter"))

    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    enter = ml("screen_share.ui.buttons.enter.label", LOCALE)
    assert kept["state"] == "over"
    assert enter not in button_labels(invites(scenario)[-1])
    await runs_tela(scenario, deps.bot)
    start = ml("screen_share.ui.buttons.start.label", LOCALE)
    assert start in button_labels(scenario.current_message)


async def test_discord_failing_on_the_invite_does_not_hide_that_the_room_ended(
    scenario_factory, deps
):
    """Broke as (architecture review before the rooms PR): Discord answering 503 when
    the invite was drawn again stopped Encerrar sala half way: the room had ended and
    Bia still saw the question.
    Shared behaviour: none, `redraw_invite`. Exposed by: screen_share. Guaranteed: an
    invite Discord cannot change now never stops the answer to who asked."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    channel = scenario.guild.text_channels[0]
    away = SimpleNamespace(status=503, reason="Service Unavailable")
    channel.fetch_message = AsyncMock(
        side_effect=discord.DiscordServerError(away, "upstream")
    )
    await on_the_controls(scenario, "end")
    question = scenario.current_message

    await scenario.click("card_confirm", on_message=question)

    told = copy_text("screen_share.ui.responses.ended.title", LOCALE)
    assert told in "\n".join(card_texts(question.view))


async def test_two_people_let_in_at_once_are_both_on_the_list(scenario_factory, deps):
    """Broke as (architecture review before the rooms PR): each approval read the
    room's list and wrote it back whole, so of two at once the second erased the
    first, and Entrar refused someone Bia had let in.
    Shared behaviour: none, `_let_in`. Exposed by: screen_share, a room of picked
    people. Guaranteed: an approval adds one person, whatever the list holds."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    duda, enzo = member(scenario, 603, "Duda"), member(scenario, 604, "Enzo")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, member(scenario, 602, "Caio"))
    room = room_of(invites(scenario)[-1])
    for someone in (duda, enzo):
        asking = as_member(scenario_factory, scenario, someone)
        await asking.click_custom_id(routed_id(invites(scenario)[-1], "room_enter"))
        await asking.click(ml("screen_share.ui.buttons.ask.label", LOCALE))
    admit = ml("screen_share.ui.buttons.admit.label", LOCALE)

    for asked in scenario.user.inbox:
        await scenario.click(admit, on_message=asked)

    added = [body for _room, body in deps.bot.rooms.ops("update") if "invite" in body]
    assert added == [{"invite": "603"}, {"invite": "604"}]
    assert deps.bot.rooms.held[room]["invitees"]["users"] == ["602", "603", "604"]


async def test_saving_the_settings_keeps_who_was_let_in_while_they_were_open(
    scenario_factory, deps
):
    """Broke as (the service's review before the rooms PR): Confirmar sent the list of
    people as it was when the settings opened plus the change made there, so someone Bia
    had let in meanwhile left the list and had to ask again.
    Shared behaviour: none, `open_settings`. Exposed by: screen_share, a room of picked
    people. Guaranteed: Confirmar adds and takes off only who was changed on the card,
    whatever happened to the list since it opened."""
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio, duda = member(scenario, 602, "Caio"), member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, caio)
    room = room_of(invites(scenario)[-1])
    await opens_the_settings(scenario)
    await deps.bot.rooms.update(room, {"invite": "604"})

    choose = ml("screen_share.ui.texts.choose.members", LOCALE)
    await scenario.select_option([duda.name], target=choose)
    await scenario.click("screen_share:confirm")

    assert deps.bot.rooms.held[room]["invitees"]["users"] == ["604", "603"]
