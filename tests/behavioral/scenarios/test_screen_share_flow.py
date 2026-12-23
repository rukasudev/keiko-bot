"""Behavioral scenarios: /tela, a screen-share room a member in a call opens.

Guaranteed: /tela, run by a member in one of the server's calls, hands only them a
room to set up (its id, its settings under the one Editar that opens them, when it
would end), and nothing exists on the rooms service or in the channel until Iniciar
sala; that creates the room with what was set up (the free plan: ten seats at most,
six hours, anyone asks to come in) and posts its invite in the channel for everyone,
with when it expires in the server's time zone, Entrar and Copiar link beside it,
while the member's card turns into the room's controls: Sala ao vivo holds the room's
id, its link with Copiar link beside it (none in a room of picked people) and who is
in it, and one row under the card holds Ir para a sala, with a link that enters as its
owner, Minhas salas and Encerrar sala; the password, when given, is hidden until
tapped; the invite says the room needs a password and never shows it. Entrar answers
whoever taps it privately: a member gets a link that shows the room their Discord name
and picture and knocks with them. A member out of every call is told to join one, and
a bot without the rooms service says rooms are closed, both on error cards; in both
cases nothing opens, and a channel that refuses the invite leaves no room open. A second /tela asks first: opening the new
room and starting it ends the first, whose invite turns over, and seeing the current
one shows the open room's controls.
Past the day's six hours of rooms, /tela says when the time comes back and opens
nothing. Configurar changes who gets in, the members picked, the subject, the
password and the seats, saved only on Confirmar; a choice only Keiko Premium gives
is told under the card and the setting keeps its value. In a room of picked people,
a picked member gets their own link and anyone else asks the owner by direct
message, once; the owner's answer reaches them by direct message, a yes with their
own link. Only the owner configures or ends the room; ending asks first and turns
the invite over with how long it lasted. Minhas salas lists the member's own rooms
newest first, or says there are none. The service's signed reports count the people
on the invite and end it. Against the rooms service itself (`-m rooms`, with
ROOMS_TEST_URL naming one that reports to this machine's WEBHOOK_API_PORT), the
owner's link enters the room, and the people the service sees on its page reach the
invite's count, the owner alone first, until the owner ends the room there."""

import asyncio
import os
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
import discord
import pytest
from werkzeug.serving import make_server

from app.core.utils import ml
from app.integrations.http import create_api
from app.integrations.rooms import RoomClaims
from app.integrations.rooms.client import RoomsClient
from tests.behavioral.flows.screen_share import (
    SECRET,
    URL,
    as_member,
    claims_of,
    clock_at,
    deliver,
    invite,
    invites,
    link_of,
    member,
    on_the_controls,
    only_who_bia_picks,
    opens_a_room,
    opens_the_settings,
    owner_card,
    picks,
    report,
    room_of,
    room_scenario,
    routed_id,
    runs_tela,
    seats_line,
    starts_the_room,
    steady,
    types,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.rooms import room_document
from tests.helpers.components import (
    button_beside,
    button_labels,
    card_texts,
    rows_under_the_card,
)
from tests.helpers.youtube import settle

pytestmark = pytest.mark.behavioral

LOCALE = "pt-br"
COPY = "screen_share.ui"
NOON = datetime(2026, 12, 18, 15, tzinfo=timezone.utc)


def _texts(message) -> str:
    return "\n".join(card_texts(message.view))


def _label(name: str) -> str:
    return ml(f"{COPY}.buttons.{name}.label", LOCALE)


def _choose(name: str) -> str:
    return ml(f"{COPY}.texts.choose.{name}", LOCALE)


async def test_tela_posts_the_invite_and_hands_the_owner_the_controls(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)

    await opens_a_room(scenario, deps.bot)

    [(room, created)] = deps.bot.rooms.ops("create")
    posted = invite(scenario)
    controls = owner_card(scenario)
    claims = claims_of(link_of(controls, _label("go")))
    live = _texts(controls).split(copy_text(f"{COPY}.texts.live", LOCALE), 1)[1]
    shared = copy_text(
        f"{COPY}.cards.owner.rows.link.description", LOCALE, value=f"{URL}/{room}"
    )
    assert created["limits"] == {"viewers": 10, "quality": "1080p60", "hours": 6}
    assert (
        copy_text(f"{COPY}.cards.owner.rows.room.description", LOCALE, value=room)
        in live
    )
    assert shared in live
    assert button_beside(controls, shared).label == _label("copy")
    assert routed_id(controls, "room_copy").endswith(room)
    assert rows_under_the_card(controls.view) == [
        [_label("go"), _label("history"), _label("end")]
    ]
    assert (created["access"], created["seats"]) == ("approval", 10)
    assert routed_id(posted, "room_enter").endswith(room)
    assert routed_id(posted, "room_copy").endswith(room)
    assert controls.ephemeral
    assert (claims["role"], claims["sub"], claims["room"]) == ("owner", "555", room)
    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert (kept["channel_id"], kept["message_id"]) == (
        str(posted.channel.id),
        str(posted.id),
    )


async def test_tela_sets_up_the_room_and_only_iniciar_sala_opens_it(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio")

    with steady():
        await runs_tela(scenario, deps.bot)
        await opens_the_settings(scenario)
        await types(scenario, "subject", "Minecraft com a turma")
        await picks(scenario, "access", "invite")
        await scenario.select_option([caio.name], target=_choose("members"))
        await scenario.click("screen_share:confirm")
        drafted = _texts(scenario.current_message)
        untouched = (list(deps.bot.rooms.calls), invites(scenario))
        await starts_the_room(scenario)

    [(room, created)] = deps.bot.rooms.ops("create")
    started = _texts(owner_card(scenario))
    assert untouched == ([], [])
    assert room in drafted
    assert copy_text(f"{COPY}.cards.owner.title", LOCALE) in drafted
    assert (created["subject"], created["access"]) == (
        "Minecraft com a turma",
        "invite",
    )
    assert created["invitees"] == {"users": [str(caio.id)], "roles": []}
    assert copy_text(f"{COPY}.cards.owner.overrides.2.title", LOCALE) in started
    assert (
        copy_text(f"{COPY}.cards.owner.rows.room.description", LOCALE, value=room)
        in started
    )
    assert f"{URL}/{room}" not in started
    assert _label("copy") not in button_labels(owner_card(scenario))
    posted = _texts(invite(scenario))
    assert (
        copy_text(
            f"{COPY}.cards.room.rows.expires.description",
            LOCALE,
            time="18:00",
            zone="UTC-3",
        )
        in posted
    )


async def test_tela_with_a_password_shows_it_only_to_the_owner(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)

    await opens_a_room(scenario, deps.bot, "gatinhos123")

    [(_room, created)] = deps.bot.rooms.ops("create")
    assert created["password"] == "gatinhos123"
    assert "gatinhos123" not in _texts(invite(scenario))
    told = copy_text(
        f"{COPY}.cards.room.rows.password.description", LOCALE, host="<@555>"
    )
    assert told in _texts(invite(scenario))
    assert "||gatinhos123||" in _texts(owner_card(scenario))


async def test_a_member_out_of_every_call_is_told_to_join_one(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    scenario.user.voice = None

    await runs_tela(scenario, deps.bot)

    assert deps.bot.rooms.calls == []
    assert invites(scenario) == []
    told = copy_text(f"{COPY}.errors.not_in_call.title", LOCALE)
    assert told in _texts(scenario.current_message)


async def test_without_the_rooms_service_tela_says_rooms_are_closed(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    deps.bot.rooms.bot.config.ROOMS_SECRET = ""

    await runs_tela(scenario, deps.bot)

    assert deps.bot.rooms.calls == []
    assert invites(scenario) == []
    told = copy_text(f"{COPY}.errors.unavailable.title", LOCALE)
    assert told in _texts(scenario.current_message)


async def test_a_second_tela_asks_first_and_the_new_room_ends_the_first(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    first = room_of(invite(scenario))

    await runs_tela(scenario, deps.bot)
    asked = _texts(scenario.current_message)
    await scenario.click("card_cancel")
    drafted = deps.bot.rooms.ops("end")
    await starts_the_room(scenario)

    assert copy_text(f"{COPY}.responses.again.title", LOCALE) in asked
    assert drafted == [], "the first room stays open until the new one starts"
    assert deps.bot.rooms.ops("end") == [(first, {"reason": "replaced"})]
    old, new = invites(scenario)
    assert copy_text(
        f"{COPY}.cards.room.overrides.0.description", LOCALE, host="<@555>"
    ) in _texts(old)
    assert room_of(new) != first
    assert len(deps.bot.rooms.ops("create")) == 2


async def test_going_back_to_the_open_room_shows_its_controls(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)

    await runs_tela(scenario, deps.bot)
    await scenario.click("card_confirm")

    assert copy_text(f"{COPY}.cards.owner.overrides.1.title", LOCALE) in _texts(
        owner_card(scenario)
    )
    assert deps.bot.rooms.ops("end") == []
    assert len(invites(scenario)) == 1


async def test_past_the_days_room_time_tela_says_when_it_comes_back(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    for hour in range(6):
        deps.mongo_client.guild.rooms.insert_one(
            room_document(
                f"earlierroom{hour}",
                scenario.guild.id,
                555,
                NOON - timedelta(hours=6 - hour),
                lasted=timedelta(hours=1),
            )
        )

    with clock_at(NOON):
        await runs_tela(scenario, deps.bot)

    assert deps.bot.rooms.ops("create") == []
    assert invites(scenario) == []
    shown = _texts(scenario.current_message)
    assert copy_text(f"{COPY}.cards.limit.title", LOCALE) in shown
    assert ml("texts.premium", LOCALE) in shown


def _six_hours_today(deps, scenario) -> list[dict]:
    rooms = [
        room_document(
            f"earlierroom{hour}",
            scenario.guild.id,
            scenario.user.id,
            NOON - timedelta(hours=6 - hour),
            lasted=timedelta(hours=1),
        )
        for hour in range(6)
    ]
    deps.mongo_client.guild.rooms.insert_many([dict(room) for room in rooms])
    return rooms


@pytest.mark.parametrize("admin_server", [False, True], ids=["any_server", "admin"])
async def test_resetar_tempo_de_sala_shows_only_on_keikos_admin_server(
    scenario_factory, deps, admin_server
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    if admin_server:
        deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    _six_hours_today(deps, scenario)

    with clock_at(NOON):
        await runs_tela(scenario, deps.bot)
        limit = scenario.current_message
        shown = button_labels(limit)
        reset = f"ka:room_reset:{scenario.user.id}"
        await scenario.click_custom_id(reset, on_message=limit)
        await runs_tela(scenario, deps.bot)

    assert shown[0] == _label("history")
    assert (_label("reset") in shown) is admin_server
    still_limited = copy_text(f"{COPY}.cards.limit.title", LOCALE) in _texts(
        scenario.current_message
    )
    assert still_limited is not admin_server


async def test_resetar_tempo_de_sala_gives_the_member_the_day_back(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    earlier = _six_hours_today(deps, scenario)

    with clock_at(NOON):
        await runs_tela(scenario, deps.bot)
        limit = scenario.current_message
        await scenario.click(_label("reset"), on_message=limit)
    with clock_at(NOON + timedelta(minutes=1)):
        await opens_a_room(scenario, deps.bot)

    assert copy_text(f"{COPY}.responses.reset.title", LOCALE) in _texts(limit)
    assert button_labels(limit) == []
    assert len(deps.bot.rooms.ops("create")) == 1
    kept = {room["_id"]: room for room in deps.mongo_client.guild.rooms.find({})}
    assert [kept[room["_id"]] for room in earlier] == earlier


async def test_under_the_days_room_time_tela_opens_the_room(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            555,
            NOON - timedelta(hours=6),
            lasted=timedelta(hours=5, minutes=50),
        )
    )

    with clock_at(NOON):
        await opens_a_room(scenario, deps.bot)

    assert len(deps.bot.rooms.ops("create")) == 1


async def test_a_room_opened_late_in_the_day_lasts_only_the_time_left(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            555,
            NOON - timedelta(hours=6),
            lasted=timedelta(hours=4, minutes=30),
        )
    )
    ends = NOON + timedelta(hours=1, minutes=30)

    with clock_at(NOON):
        await runs_tela(scenario, deps.bot)
        drafted = _texts(scenario.current_message)
        await starts_the_room(scenario)
        started = _texts(owner_card(scenario))
        await opens_the_settings(scenario)
        settings = _texts(scenario.current_message)

    left = copy_text(f"{COPY}.texts.ends_early", LOCALE, time="13:30", hours=6)
    [(_room, created)] = deps.bot.rooms.ops("create")
    assert created["expires_at"] == int(ends.timestamp())
    assert left in drafted
    assert left in started
    assert left in settings
    assert "1 h 30 min" in settings


async def test_a_room_that_reaches_midnight_goes_on_with_the_next_days_time(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    late = NOON + timedelta(hours=11)
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            555,
            NOON,
            lasted=timedelta(hours=5),
        )
    )

    with clock_at(late):
        await opens_a_room(scenario, deps.bot)

    [(_room, created)] = deps.bot.rooms.ops("create")
    assert created["expires_at"] == int((late + timedelta(hours=6)).timestamp())


async def test_with_seconds_left_of_the_days_room_time_tela_opens_nothing(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            555,
            NOON - timedelta(hours=7),
            lasted=timedelta(hours=5, minutes=59, seconds=30),
        )
    )

    with clock_at(NOON):
        await runs_tela(scenario, deps.bot)

    shown = _texts(scenario.current_message)
    assert copy_text(f"{COPY}.cards.limit.title", LOCALE) in shown


async def test_configurar_saves_who_gets_in_the_subject_password_and_seats(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio")
    await opens_a_room(scenario, deps.bot)
    room = room_of(invite(scenario))

    await opens_the_settings(scenario)
    await picks(scenario, "access", "invite")
    await scenario.select_option([caio.name], target=_choose("members"))
    await types(scenario, "subject", "Minecraft com a turma")
    await types(scenario, "password", "pipoca")
    await picks(scenario, "seats", "5")
    unsaved = deps.bot.rooms.ops("update")
    await scenario.click("screen_share:confirm")

    assert unsaved == []
    [(_room, changed)] = deps.bot.rooms.ops("update")
    assert changed == {
        "access": "invite",
        "invitees": {"users": [str(caio.id)], "roles": []},
        "subject": "Minecraft com a turma",
        "password": "pipoca",
        "seats": 5,
    }
    assert copy_text(f"{COPY}.cards.owner.overrides.0.description", LOCALE) in _texts(
        owner_card(scenario)
    )
    redrawn = invite(scenario)
    assert routed_id(redrawn, "room_enter").endswith(room)
    assert "Minecraft com a turma" in _texts(redrawn)
    with pytest.raises(LookupError):
        routed_id(redrawn, "room_copy")


async def test_the_started_room_edits_its_subject_and_takes_its_password_out(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot, "pipoca")
    room = room_of(invite(scenario))

    await opens_the_settings(scenario)
    await types(scenario, "subject", "Minecraft")
    await types(scenario, "password", "")
    await scenario.click("screen_share:confirm")

    assert deps.bot.rooms.ops("update") == [
        (room, {"subject": "Minecraft", "password": None}),
    ]
    controls = _texts(owner_card(scenario))
    assert copy_text(f"{COPY}.cards.owner.overrides.0.description", LOCALE) in controls
    assert ml(f"{COPY}.texts.no_password", LOCALE) in controls
    assert "Minecraft" in _texts(invite(scenario))


async def test_voltar_leaves_the_room_as_it_was(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)

    await opens_the_settings(scenario)
    await picks(scenario, "seats", "5")
    await scenario.click("screen_share:back")

    assert deps.bot.rooms.ops("update") == []
    assert seats_line(owner_card(scenario), 10)


@pytest.mark.parametrize(
    "setting, option",
    [("seats", "seats.endless"), ("duration", "durations.endless")],
)
async def test_a_premium_pick_is_told_and_the_setting_stays(
    scenario_factory, deps, setting, option
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    await opens_the_settings(scenario)

    await picks(scenario, setting, "endless")

    told = ml(f"{COPY}.texts.{option}", LOCALE)
    line = copy_text("errors.premium_option.message", LOCALE, option=told)
    assert line in [event.get("content") for event in scenario.outputs]
    await scenario.click("screen_share:confirm")
    assert deps.bot.rooms.ops("update") == []


async def test_entrar_hands_a_member_a_link_that_knocks_with_their_name_and_picture(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio", avatar="c" * 32)
    await opens_a_room(scenario, deps.bot)
    posted = invite(scenario)
    room = room_of(posted)
    watching = as_member(scenario_factory, scenario, caio)

    await watching.click_custom_id(routed_id(posted, "room_enter"))

    answer = watching.current_message
    link = link_of(answer, _label("enter"))
    claims = claims_of(link)
    assert answer.ephemeral
    assert link.startswith(f"{URL}/{room}#discord=")
    assert (claims["room"], claims["sub"], claims["name"], claims["av"]) == (
        room,
        "602",
        "Caio",
        "c" * 32,
    )
    assert routed_id(posted, "room_copy").endswith(room)


async def test_a_picked_member_gets_their_link_and_anyone_else_asks_the_owner(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio")
    duda = member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, caio)
    room = room_of(invite(scenario))

    picked = as_member(scenario_factory, scenario, caio)
    await picked.click_custom_id(routed_id(invite(scenario), "room_enter"))
    caio_link = claims_of(link_of(picked.current_message, _label("enter")))

    asking = as_member(scenario_factory, scenario, duda)
    for _try in range(2):
        await asking.click_custom_id(routed_id(invite(scenario), "room_enter"))
        refused = _texts(asking.current_message)
        await asking.click(_label("ask"))

    assert (caio_link["role"], caio_link["sub"], caio_link["room"]) == (
        "guest",
        "602",
        room,
    )
    assert copy_text(f"{COPY}.errors.not_invited.title", LOCALE) in refused
    assert len(scenario.user.inbox) == 1, "one ask reaches the owner once"
    assert copy_text(
        f"{COPY}.responses.asked.overrides.0.description", LOCALE, host="<@555>"
    ) in _texts(asking.current_message)

    await scenario.click(_label("admit"), on_message=scenario.user.inbox[0])

    [admitted] = duda.inbox
    duda_link = claims_of(link_of(admitted, _label("enter")))
    assert (duda_link["role"], duda_link["sub"]) == ("guest", "603")
    assert "603" in deps.bot.rooms.held[room]["invitees"]["users"]


async def test_the_owner_turning_an_ask_down_tells_the_member(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    caio = member(scenario, 602, "Caio")
    duda = member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    await only_who_bia_picks(scenario, caio)
    room = room_of(invite(scenario))
    asking = as_member(scenario_factory, scenario, duda)
    await asking.click_custom_id(routed_id(invite(scenario), "room_enter"))
    await asking.click(_label("ask"))

    await scenario.click(_label("deny"), on_message=scenario.user.inbox[0])

    [denied] = duda.inbox
    assert copy_text(f"{COPY}.responses.denied.title", LOCALE) in _texts(denied)
    assert "603" not in deps.bot.rooms.held[room]["invitees"]["users"]


async def test_only_the_owner_configures_or_ends_the_room(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    duda = member(scenario, 603, "Duda")
    await opens_a_room(scenario, deps.bot)
    controls = owner_card(scenario)
    other = as_member(scenario_factory, scenario, duda)

    await other.click_custom_id(routed_id(controls, "room_settings"))
    await other.click_custom_id(routed_id(controls, "room_end"))

    told = copy_text(f"{COPY}.errors.not_owner.title", LOCALE)
    assert told in _texts(other.current_message)
    assert deps.bot.rooms.ops("end") == []
    assert [event for event in other.outputs if event.get("kind") == "send"], (
        "each click is answered"
    )


async def test_ending_asks_first_then_turns_the_invite_over(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    room = room_of(invite(scenario))
    controls = owner_card(scenario)

    await on_the_controls(scenario, "end")
    asked = _texts(controls)
    await scenario.click("card_confirm", on_message=controls)

    assert copy_text(f"{COPY}.responses.end.title", LOCALE) in asked
    assert deps.bot.rooms.ops("end") == [(room, {"reason": "owner"})]
    assert copy_text(f"{COPY}.cards.room.overrides.1.title", LOCALE) in _texts(
        invite(scenario)
    )
    assert copy_text(f"{COPY}.responses.ended.title", LOCALE) in _texts(controls)
    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert (kept["state"], kept["reason"]) == ("over", "owner")


async def test_my_rooms_lists_the_members_own_rooms_newest_first(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    for name, owner, hours_ago in (
        ("oldroom00001", 555, 30),
        ("newroom00002", 555, 3),
        ("otherroom003", 602, 2),
    ):
        deps.mongo_client.guild.rooms.insert_one(
            room_document(
                name,
                scenario.guild.id,
                owner,
                NOON - timedelta(hours=hours_ago),
                lasted=timedelta(minutes=80),
                peak=4,
            )
        )
    await opens_a_room(scenario, deps.bot)

    with clock_at(NOON):
        await on_the_controls(scenario, "history")

    shown = _texts(scenario.current_message)
    assert (
        shown.count(ml(f"{COPY}.texts.people.other", LOCALE).replace("$count", "4"))
        == 2
    )
    newest = shown.index(f"<t:{int((NOON - timedelta(hours=3)).timestamp())}:f>")
    oldest = shown.index(f"<t:{int((NOON - timedelta(hours=30)).timestamp())}:f>")
    assert newest < oldest
    assert f"<t:{int((NOON - timedelta(hours=2)).timestamp())}:f>" not in shown


async def test_my_rooms_says_when_there_are_none(scenario_factory, deps):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    deps.mongo_client.guild.rooms.delete_many({})

    await on_the_controls(scenario, "history")

    assert copy_text(f"{COPY}.records.history.empty", LOCALE) in _texts(
        scenario.current_message
    )


async def test_the_invite_follows_the_reports_until_the_room_ends(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot, "pipoca")
    room = room_of(invite(scenario))

    started = deliver(report(room, "room.started", g=str(scenario.guild.id)))
    await settle()
    alone = deliver(
        report(
            room,
            "room.updated",
            at=int(time.time()) - 15,
            people=1,
            sharing=True,
            password=True,
            access="approval",
        )
    )
    await settle()
    only_the_owner = _texts(invite(scenario))
    updated = deliver(
        report(
            room,
            "room.updated",
            people=3,
            sharing=True,
            password=True,
            access="approval",
        )
    )
    await settle()
    live = _texts(invite(scenario))
    ended = deliver(report(room, "room.ended", reason="expired", minutes=118, peak=5))
    await settle()

    assert [
        started.status_code,
        alone.status_code,
        updated.status_code,
        ended.status_code,
    ] == [200] * 4
    assert ml(f"{COPY}.texts.in_room.one", LOCALE) in only_the_owner
    assert (
        copy_text(f"{COPY}.cards.room.overrides.5.description", LOCALE, host="<@555>")
        in live
    )
    assert ml(f"{COPY}.texts.in_room.other", LOCALE).replace("$count", "3") in live
    over = _texts(invite(scenario))
    assert copy_text(f"{COPY}.cards.room.overrides.2.title", LOCALE) in over
    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert (kept["state"], kept["reason"], kept["minutes"], kept["peak"]) == (
        "over",
        "expired",
        118,
        5,
    )
    assert kept["started_at"] is not None


async def test_a_server_with_premium_opens_a_room_with_no_limits(
    scenario_factory, deps, monkeypatch
):
    from app.core import servers

    monkeypatch.setattr(servers, "has_premium", lambda _guild_id: True)
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    await opens_a_room(scenario, deps.bot)
    await opens_the_settings(scenario)

    await picks(scenario, "seats", "endless")
    await picks(scenario, "duration", "endless")
    await scenario.click("screen_share:confirm")

    [(_room, created)] = deps.bot.rooms.ops("create")
    [(_room, changed)] = deps.bot.rooms.ops("update")
    assert created["limits"] == {"viewers": None, "quality": "1440p30", "hours": None}
    assert changed == {"seats": None, "expires_at": None}


async def test_a_channel_that_refuses_the_invite_leaves_no_room_open(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    refused = SimpleNamespace(status=400, reason="Bad Request")
    scenario.guild.text_channels[0].send = AsyncMock(
        side_effect=discord.HTTPException(refused, "refused")
    )

    with pytest.raises(discord.HTTPException):
        await opens_a_room(scenario, deps.bot)

    [(room, _created)] = deps.bot.rooms.ops("create")
    assert deps.bot.rooms.ops("end") == [(room, {"reason": "owner"})]
    assert list(deps.mongo_client.guild.rooms.find({})) == []


ROOMS_TEST_URL = os.getenv("ROOMS_TEST_URL", "").rstrip("/")


@contextmanager
def webhook_api() -> Iterator[None]:
    """The bot's webhook API on WEBHOOK_API_PORT, where the rooms service reports."""
    port = int(os.getenv("WEBHOOK_API_PORT") or 5000)
    server = make_server("127.0.0.1", port, create_api("dev"), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()


@asynccontextmanager
async def on_the_page(
    session: aiohttp.ClientSession, room: str, link: str
) -> AsyncIterator[aiohttp.ClientWebSocketResponse]:
    """Someone on the room's page of the rooms service, entered with `link`."""
    socket = ROOMS_TEST_URL.replace("http", "ws", 1) + f"/api/rooms/{room}/socket"
    async with session.ws_connect(socket, origin=ROOMS_TEST_URL) as page:
        await page.send_json({"t": "join", "token": link.split("#t=", 1)[1]})
        while (await page.receive_json(timeout=10))["t"] != "welcome":
            pass
        yield page


async def reported_on_the_invite(scenario, seen: Callable[[str], bool]) -> str:
    """The invite's texts once `seen` holds for them, or after the service's reports
    had time to arrive."""
    deadline = time.monotonic() + 45
    while True:
        texts = _texts(invite(scenario))
        if seen(texts) or time.monotonic() > deadline:
            return texts

        await asyncio.sleep(0.2)


@pytest.mark.rooms
@pytest.mark.slow
@pytest.mark.skipif(not ROOMS_TEST_URL, reason="ROOMS_TEST_URL names no rooms service")
async def test_the_rooms_service_reports_reach_the_invite_over_http(
    scenario_factory, deps
):
    scenario = await room_scenario(scenario_factory, deps, LOCALE)
    rooms = RoomsClient(
        SimpleNamespace(
            config=SimpleNamespace(ROOMS_URL=ROOMS_TEST_URL, ROOMS_SECRET=SECRET)
        )
    )
    deps.bot.rooms = rooms
    now = int(time.time())

    def guest(user_id: str, name: str) -> str:
        return rooms.personal_link(
            RoomClaims(room, "guest", user_id, name, now, now + 3600)
        )

    def in_room(count: int) -> str:
        return ml(f"{COPY}.texts.in_room.other", LOCALE).replace("$count", str(count))

    over_title = copy_text(f"{COPY}.cards.room.overrides.1.title", LOCALE)
    owner_alone = ml(f"{COPY}.texts.in_room.one", LOCALE)
    with webhook_api():
        await opens_a_room(scenario, deps.bot)
        room = room_of(invite(scenario))
        owner_link = link_of(owner_card(scenario), _label("go"))
        held = await rooms.get(room)
        async with aiohttp.ClientSession() as session:
            async with on_the_page(session, room, owner_link) as owner:
                await owner.send_json({"t": "sharing", "on": True})
                alone = await reported_on_the_invite(
                    scenario, lambda texts: owner_alone in texts
                )
                async with on_the_page(session, room, guest("601", "Caio")):
                    async with on_the_page(session, room, guest("602", "Duda")):
                        three = await reported_on_the_invite(
                            scenario, lambda texts: in_room(3) in texts
                        )
                    two = await reported_on_the_invite(
                        scenario, lambda texts: in_room(2) in texts
                    )
                await owner.send_json({"t": "end"})
                over = await reported_on_the_invite(
                    scenario, lambda texts: over_title in texts
                )

    [kept] = deps.mongo_client.guild.rooms.find({"_id": room})
    assert owner_link.startswith(f"{ROOMS_TEST_URL}/{room}#t=")
    assert held["owner_id"] == str(scenario.user.id)
    assert owner_alone in alone, alone
    assert in_room(3) in three, three
    assert in_room(2) in two, two
    assert over_title in over, over
    assert (kept["state"], kept["reason"], kept["peak"]) == ("over", "owner", 3)
    assert kept["started_at"] is not None
