"""/tela: the room set up before it starts, its subject typed and its people picked,
then started, the owner's controls with the password hidden until tapped, the
settings of the started room, Minhas salas and ending the room; the day's room time
used up, and given back on Keiko's admin server; a second /tela asking first; a member
who was not picked asking to watch, and the owner letting them in by direct message;
the room's link copied, a member's link to knock with and a picked member's own link;
the owner's Entrar on the invite; the invite of a room closed because nobody was
sharing."""

from datetime import timedelta

from app.core.utils import ml
from tests.behavioral.flows.screen_share import (
    FORM,
    NOON,
    as_member,
    clock_at,
    invite,
    live_snapshot,
    member,
    on_the_controls,
    only_who_bia_picks,
    opens_a_room,
    opens_the_settings,
    picks,
    reported,
    room_of,
    room_scenario,
    routed_id,
    runs_tela,
    starts_the_room,
    steady,
    types,
)
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.generators.rooms import room_document

golden_book(FORM, rendered=("owner", "settings"))


def label(scenario, button: str) -> str:
    """The label of one of /tela's buttons in the scenario's language."""
    return ml(f"screen_share.ui.buttons.{button}.label", scenario.locale)


@golden_path(FORM, "open_configure_and_end", locales=("pt-br", "en-us"))
async def open_configure_and_end(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    caio = member(scenario, 602, "Caio")
    with steady():
        await runs_tela(scenario, deps.bot, "gatinhos123")
        await opens_the_settings(scenario)
        await types(scenario, "subject", "Minecraft")
        await picks(scenario, "access", "invite")
        await scenario.select_option(
            [caio.name],
            target=ml("screen_share.ui.texts.choose.members", scenario.locale),
        )
        await scenario.click("screen_share:confirm")
        await starts_the_room(scenario)
        await opens_the_settings(scenario)
        await picks(scenario, "seats", "endless")
        await scenario.click("screen_share:confirm")
        await on_the_controls(scenario, "history")
        await on_the_controls(scenario, "end")
        await scenario.click("card_confirm")
    return scenario


@golden_path(FORM, "day_used_up")
async def day_used_up(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            scenario.user.id,
            NOON - timedelta(hours=7),
            lasted=timedelta(hours=6, minutes=30),
            peak=3,
        )
    )
    with steady():
        await runs_tela(scenario, deps.bot)
        await on_the_controls(scenario, "history")
    return scenario


@golden_path(FORM, "second_room_asks_first")
async def second_room_asks_first(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    with steady():
        await opens_a_room(scenario, deps.bot)
        await runs_tela(scenario, deps.bot)
        await scenario.click("card_confirm")
        await runs_tela(scenario, deps.bot)
        await scenario.click("card_cancel")
        await starts_the_room(scenario)
    return scenario


@golden_path(FORM, "member_asks_to_watch")
async def member_asks_to_watch(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    caio = member(scenario, 602, "Caio")
    duda = member(scenario, 603, "Duda")
    with steady():
        await opens_a_room(scenario, deps.bot)
        await only_who_bia_picks(scenario, caio)
        asking = as_member(scenario_factory, scenario, duda)
        await asking.click_custom_id(routed_id(invite(scenario), "room_enter"))
        await asking.click(label(asking, "ask"))
    return asking


@golden_path(FORM, "owner_lets_a_member_in")
async def owner_lets_a_member_in(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    caio = member(scenario, 602, "Caio")
    duda = member(scenario, 603, "Duda")
    with steady():
        await opens_a_room(scenario, deps.bot)
        await only_who_bia_picks(scenario, caio)
        asking = as_member(scenario_factory, scenario, duda)
        await asking.click_custom_id(routed_id(invite(scenario), "room_enter"))
        await asking.click(label(asking, "ask"))
        await scenario.click(
            label(scenario, "admit"), on_message=scenario.user.inbox[0]
        )
    return scenario


@golden_path(FORM, "link_and_own_link")
async def link_and_own_link(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    caio = member(scenario, 602, "Caio")
    with steady():
        await opens_a_room(scenario, deps.bot)
        watching = as_member(scenario_factory, scenario, caio)
        await watching.click_custom_id(routed_id(invite(scenario), "room_copy"))
        await watching.click_custom_id(routed_id(invite(scenario), "room_enter"))
        await only_who_bia_picks(scenario, caio)
        await watching.click_custom_id(routed_id(invite(scenario), "room_enter"))
    return watching


@golden_path(FORM, "owner_taps_entrar")
async def owner_taps_entrar(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    with steady():
        await opens_a_room(scenario, deps.bot)
        await scenario.click_custom_id(routed_id(invite(scenario), "room_enter"))
    return scenario


@golden_path(FORM, "reports_until_the_end")
async def reports_until_the_end(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    with steady():
        await opens_a_room(scenario, deps.bot, "pipoca")
        room = room_of(invite(scenario))
        await reported(room, "room.updated", **live_snapshot(deps, room, people=3))
        with clock_at(NOON + timedelta(hours=1, minutes=20)):
            await reported(room, "room.ended", reason="expired", minutes=78, peak=5)
    return scenario


@golden_path(FORM, "day_used_up_on_the_admin_server")
async def day_used_up_on_the_admin_server(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    deps.mongo_client.guild.rooms.insert_one(
        room_document(
            "earlierroom0",
            scenario.guild.id,
            scenario.user.id,
            NOON - timedelta(hours=7),
            lasted=timedelta(hours=6, minutes=30),
            peak=3,
        )
    )
    with steady():
        await runs_tela(scenario, deps.bot)
        await scenario.click(label(scenario, "reset"))
        await runs_tela(scenario, deps.bot)
    return scenario


@golden_path(FORM, "room_closes_idle")
async def room_closes_idle(scenario_factory, deps, locale):
    scenario = await room_scenario(scenario_factory, deps, locale)
    with steady():
        await opens_a_room(scenario, deps.bot)
        room = room_of(invite(scenario))
        with clock_at(NOON + timedelta(minutes=20)):
            await reported(room, "room.ended", reason="idle", minutes=0, peak=1)
    return scenario
