"""XP and levels (`levels`): the roles by level that follow the XP, the card that
tells the numbers of Keiko's own table, the XP of the day after a restart, the settings a
message reads, what deleting the feature, Keiko leaving and the reset take away, a
write that a role edit or one member's failure must not hold, what a leave or a
call costs, the ranking's wait, the digest's role, the day of a level up, and the
calls followed whatever the events said."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.commands.levels import service
from app.commands.levels.voice import InCall
from app.constants import Commands, DBConfigs, ViewConstants
from app.core.events import Events
from app.core.utils import ml, number_label
from tests.behavioral.flows.common import GUILD_ID, delete_feature
from tests.behavioral.flows.levels import (
    FORM,
    LEVEL_TOTALS,
    NOON,
    CallClock,
    announcing,
    asks_for_the_reset,
    asks_ranking,
    chatty_server,
    checkpoint_passes,
    in_calls,
    joins,
    keiko_leaves,
    keiko_restarts,
    keiko_stops,
    keiko_writes,
    leaves,
    open_card,
    pair,
    reset_phrase,
    resets_the_xp,
    says,
    seed,
    seed_paused,
    seed_rungs,
    the_day_ends,
    the_write_loop_passes,
    today,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.levels import seed_member_xp, stored_xp
from tests.helpers.components import card_texts
from tests.mocks.discord import create_member, member_removed, voice_change

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]


async def test_a_role_by_level_is_given_when_the_xp_reaches_its_range_without_a_level_up(
    deps,
):
    """Broke as: a member whose XP passed the threshold of a role by XP between two
    levels kept the role below it until their next level up, because the roles by
    XP were given only when a write raised the level. Shared behaviour: the write of
    what members gathered (`write_gains`), read against the ladder of
    `app/core/ladder.py`. Guaranteed: the write that takes a member's XP into the
    level range of a role gives that role and takes the lower ones, whether or not
    it raises the level recorded."""
    guild = chatty_server(deps)
    moderator, member_role = guild.get_role(201), guild.get_role(202)
    seed_rungs(deps, (1, "201"), (5, "202"))
    member = create_member(guild, id=771, name="Ana", roles=["Moderator"])
    seed_member_xp(
        deps.mongo_client, GUILD_ID, "771", xp=service.xp_for_level(5) - 10, level=5
    )

    await says(member, guild.get_channel(100))
    await keiko_writes()

    stored = stored_xp(deps.mongo_client, GUILD_ID, "771")
    assert stored["xp"] >= service.xp_for_level(5) and stored["level"] == 5
    assert member_role in member.roles
    assert moderator not in member.roles


async def test_the_card_tells_the_numbers_of_keikos_own_table(
    scenario_factory, monkeypatch
):
    """Broke as: the card wrote the weight's 1.5 times and the 50 XP and 5 XP of a
    call as fixed text, so a change of Keiko's table in `app/constants.py` left the
    card telling the old numbers. Shared behaviour: the options of a card's select,
    filled with the values the feature that opened the form gives. Guaranteed: each
    option of what is worth more and of XP in calls says the number the table holds,
    in the reader's language, and the announcement says the levels it announces."""
    monkeypatch.setattr(Commands, "LEVELS_WEIGHT_MULTIPLIER", 1.8)
    monkeypatch.setattr(Commands, "LEVELS_VOICE_JOIN_XP", 70)
    monkeypatch.setattr(Commands, "LEVELS_VOICE_MINUTE_XP", 7)

    monkeypatch.setattr(Commands, "LEVELS_MILESTONES", (2, 4))
    monkeypatch.setattr(Commands, "LEVELS_MILESTONE_EVERY", 6)

    scenario = await open_card(scenario_factory, "pt-br")
    described = {
        option.value: option.description
        for target in ("weight", "voice_mode")
        for option in scenario.component(target).options
    }
    assert number_label(1.8, "pt-br") in described["chat"]
    assert number_label(1.8, "pt-br") in described["voice"]
    assert number_label(70, "pt-br") in described["daily"]
    assert number_label(7, "pt-br") in described["minute"]
    milestones = "\n".join(card_texts(scenario.current_message.view))
    assert "2 e 4" in milestones and " 6 " in milestones
    await scenario.finish()


async def test_a_member_who_joins_a_call_again_after_a_restart_gets_the_xp_of_the_day_once(
    deps, monkeypatch
):
    """Broke as: in the daily mode, a member who got the XP of the day, left the call
    and joined it again after Keiko restarted got the XP of the day a second time
    (50 XP, then 100 on the same day), because only Keiko's memory knew they had it
    and a restart forgot it; a member who joined before Keiko followed the calls
    again got it twice the same way. Shared behaviour: the write of what members
    gathered (`add_gains` of `app/data/guild/levels.py`), which adds the XP of a day
    only while the member's last day in a call with someone is before it.
    Guaranteed: a member gets the XP of the day once a day, however many times
    Keiko restarts and whenever they join."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="daily")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)
    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(10)
    await leaves(ana)
    await leaves(bia)
    await keiko_stops()
    first = in_calls(deps, "771")

    await keiko_restarts()
    clock.minutes_later(60)
    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(10)
    await checkpoint_passes()

    assert first == (50, 600, 1)
    assert in_calls(deps, "771") == (50, 1200, 1)


@pytest.mark.parametrize("saved", [seed, None], ids=["xp on", "never set up"])
async def test_a_message_reads_the_xp_settings_from_keikos_memory_until_a_save(
    scenario_factory, deps, monkeypatch, saved
):
    """Broke as: every message of a server asked Redis for the XP settings, on a
    thread, whether XP was on or off, a round trip and a thread for each message of
    every server. Shared behaviour: the settings of a feature kept in Keiko's memory
    between two saves (`remembered_cog_data` of `app/core/cache.py`), dropped by
    every save. Guaranteed: once read, a server's XP settings answer its messages
    without Redis, and a save on the panel is what the next message reads."""
    guild = chatty_server(deps)
    if saved is not None:
        saved(deps)
    member = create_member(guild, id=771, name="Ana")
    general = guild.get_channel(100)
    await says(member, general)
    key = DBConfigs.CACHE_COG_KEY.format(guild_id=GUILD_ID, cog="levels")
    asked = []
    read = deps.redis_client.get
    monkeypatch.setattr(
        deps.redis_client, "get", lambda name: asked.append(name) or read(name)
    )

    for _ in range(5):
        await says(member, general)

    assert key not in asked
    if saved is None:
        return

    await keiko_writes()
    counted = stored_xp(deps.mongo_client, GUILD_ID, "771")["messages"]
    scenario = await scenario_factory(guild=guild).start_command("levels")
    await scenario.click("pause")
    await says(member, general)
    await keiko_writes()
    assert stored_xp(deps.mongo_client, GUILD_ID, "771")["messages"] == counted


async def test_deleting_xp_on_the_panel_deletes_every_members_xp_and_what_keiko_held(
    scenario_factory, deps, monkeypatch
):
    """Broke as: deleting XP and Levels on the panel dropped its settings and kept
    every member's XP, with nothing to ever expire it, and what Keiko still held of
    the server was written after the deletion. Shared behaviour: what a feature's
    dropped document leaves outside (`after_disable` of the form features).
    Guaranteed: deleting the feature deletes the XP of every member of that server,
    with what Keiko still held of it, and no other server's."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    seed_member_xp(deps.mongo_client, "333", "771", xp=900, level=4)
    await says(ana, guild.get_channel(100))
    await joins(ana, guild.get_channel(300))
    await joins(bia, guild.get_channel(300))
    clock.minutes_later(5)
    scenario = await scenario_factory(guild=guild).start_command("levels")

    await delete_feature(scenario)
    await checkpoint_passes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771") is None
    assert stored_xp(deps.mongo_client, GUILD_ID, "772") is None
    assert stored_xp(deps.mongo_client, "333", "771")["xp"] == 900


async def test_keiko_leaving_a_server_deletes_its_xp(deps):
    """Broke as: when Keiko left a server, the XP of its members stayed in the
    database for good. Shared behaviour: the hooks a server that removed Keiko runs
    (`Hooks.guild_left`, dispatched by `Events.on_guild_remove`). Guaranteed: Keiko
    leaving a server deletes the XP of its members, and no other server's."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    seed_member_xp(deps.mongo_client, "333", "771", xp=900, level=4)

    await keiko_leaves(guild)

    assert stored_xp(deps.mongo_client, GUILD_ID, "771") is None
    assert stored_xp(deps.mongo_client, "333", "771")["xp"] == 900


async def test_a_slow_role_edit_never_holds_the_next_write(deps, monkeypatch):
    """Broke as: the write loop gave the roles by XP and announced the level ups
    inside the write, so a role edit Discord took long to answer held every write
    after it, and the XP of the whole bot waited in memory. Shared behaviour: the
    counter buffer (`Tallies` of `app/core/tallies.py`), whose writer hands back
    the work a write leaves for after it, run on its own and finished on stop.
    Guaranteed: the next write runs while a role edit waits, and the role is given
    once Discord answers."""
    guild = chatty_server(deps)
    seed_rungs(deps, (1, "201"))
    ana = create_member(guild, id=771, name="Ana")
    bia = create_member(guild, id=772, name="Bia")
    on_the_edge = LEVEL_TOTALS[1] - 1
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=on_the_edge, level=0)
    answered = asyncio.Event()
    give = ana.add_roles

    async def slow(*roles, **kwargs):
        await answered.wait()
        await give(*roles, **kwargs)

    monkeypatch.setattr(ana, "add_roles", slow)
    await says(ana, guild.get_channel(100))
    await asyncio.wait_for(the_write_loop_passes(), timeout=1)
    await says(bia, guild.get_channel(100))

    await asyncio.wait_for(the_write_loop_passes(), timeout=1)
    written = stored_xp(deps.mongo_client, GUILD_ID, "772")
    answered.set()
    await keiko_writes()

    assert written is not None and written["messages"] == 1
    assert guild.get_role(201) in ana.roles


async def test_a_write_that_fails_for_one_member_loses_only_that_member(
    deps, analytics_events
):
    """Broke as: a write Mongo refused for one member of its bulk was counted as
    every member of the bulk lost, and nobody it did write leveled up, though
    Mongo wrote the others. Shared behaviour: the bulk of `add_gains`, written
    unordered, and the counter buffer that counts what a write lost
    (`Tallies.lost`). Guaranteed: only the member Mongo refused is lost; every
    other member of the bulk is written and their level up is recorded and
    announced."""
    guild = chatty_server(deps)
    seed(deps, **announcing("level"))
    ana = create_member(guild, id=771, name="Ana")
    bia = create_member(guild, id=772, name="Bia")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=LEVEL_TOTALS[1] - 1)
    seed_member_xp(deps.mongo_client, GUILD_ID, "772", xp="broken")
    tally = service.gathered()
    lost, written = tally.lost, tally.written

    await says(ana, guild.get_channel(100))
    await says(bia, guild.get_channel(100))
    await keiko_writes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771")["level"] == 1
    assert stored_xp(deps.mongo_client, GUILD_ID, "772")["xp"] == "broken"
    assert (tally.lost - lost, tally.written - written) == (1, 1)
    assert [
        event["actor"]["id"]
        for event in analytics_events
        if event["type"] == "level.reached"
    ] == ["771"]
    assert len(guild.get_channel(100).get_all_messages()) == 1


class _Counted(str):
    """A server id that counts each time it is compared with another id."""

    compared = 0

    def __eq__(self, other):
        type(self).compared += 1
        return str.__eq__(self, other)

    __hash__ = str.__hash__


async def test_a_member_who_leaves_and_a_call_while_xp_is_off_never_go_through_the_others(
    deps,
):
    """Broke as: a member leaving went through every member Keiko held in memory, in
    four structures, and every change in a call of a server with XP off went through
    every member followed in a call, so with thousands held each event cost
    milliseconds of the loop. Shared behaviour: the counter buffer, the cooldowns,
    the calls and the days of the calls forgetting one exact member
    (`Tallies.forget`, `Cooldowns.forget`, `Calls.take`, `CallDays.forget`).
    Guaranteed: a member leaving, and a change in a call while XP is off, never go
    through what Keiko holds for the other members."""
    guild = chatty_server(deps)
    seed_paused(deps)
    elsewhere = _Counted("999")
    for index in range(1000):
        service.gathered().add((elsewhere, str(index)), {"xp": 1})
        service.calls().put(elsewhere, "300", InCall(str(index), NOON, NOON, NOON))
    members = [
        create_member(guild, id=800 + index, name=f"M{index}") for index in range(5)
    ]
    _Counted.compared = 0

    for member in members:
        await joins(member, guild.get_channel(300))
        await Events(SimpleNamespace()).on_raw_member_remove(member_removed(member))

    assert _Counted.compared == 0
    assert service.calls().held() == 1000


async def test_the_reset_takes_the_roles_by_level_from_every_member_who_has_one(
    scenario_factory, deps
):
    """Broke as: the panel's reset said the roles by XP stayed with the members, but
    a member who earned XP again lost them at their next climb, and a member who
    never chatted again kept a role of an XP they no longer had. Shared behaviour:
    the ladder's climb (`climbed` of `app/core/ladder.py`), run on every member of
    the server after the reset. Guaranteed: the reset takes every role by level from
    whoever has one, and the question says it does."""
    guild = chatty_server(deps)
    moderator, member_role = guild.get_role(201), guild.get_role(202)
    seed_rungs(deps, (1, "201"), (5, "202"))
    holder = create_member(guild, id=771, name="Ana", roles=["Member"])
    other = create_member(guild, id=772, name="Bia", roles=["Moderator"], cached=False)
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    scenario = await scenario_factory(guild=guild).start_command(FORM)

    await asks_for_the_reset(scenario)
    question = "\n".join(card_texts(scenario.current_message.view))
    await resets_the_xp(scenario, reset_phrase("pt-br"), asked=True)
    await scenario.finish()

    assert member_role not in holder.roles
    assert moderator not in other.roles
    assert (
        copy_text(
            "levels.ui.responses.reset_confirm.description",
            "pt-br",
            members_with_xp="1",
        )
        in question
    )


async def test_asking_for_the_ranking_again_too_soon_is_answered_privately(
    scenario_factory, deps
):
    """Broke as: `/ranking` had no wait between two answers, though each counts the
    members ahead of the reader, so a member could flood the channel and the
    database. Shared behaviour: the wait between two public answers of XP of one
    member (the cooldown of `/perfil`). Guaranteed: a member waits a few seconds
    between two answers of `/ranking` or `/perfil`, told only to them."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=400, level=2)
    scenario = scenario_factory(guild=guild)

    await asks_ranking(scenario, deps.bot)
    await asks_ranking(scenario, deps.bot)
    cooling = scenario.expect_message(ephemeral=True)
    with scenario.later(ViewConstants.ACTION_COOLDOWN_SECONDS):
        await asks_ranking(scenario, deps.bot)

    assert cooling["embed"]["title"] == ml("commands.responses.cooldown.title", "pt-br")
    scenario.expect_message(ephemeral=False)


async def test_the_digest_never_names_a_role_a_member_did_not_just_get(deps):
    """Broke as: each line of the daily digest named the highest role by XP the
    member's XP reached, even one Keiko never gave them, so a member who leveled up
    long past a role read it as if they had just got it. Shared behaviour: the
    digest card (`digest_message`). Guaranteed: the digest mentions everyone who
    leveled up on the day and names no role by level, so no member reads a role as
    just given; the role is told on the card of the level up that gave it."""
    guild = chatty_server(deps)
    seed_rungs(deps, (1, "201"), **announcing("daily", channel="102"))
    ana = create_member(guild, id=771, name="Ana")
    create_member(guild, id=772, name="Bia", roles=["Moderator"])
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=LEVEL_TOTALS[1] - 1)
    seed_member_xp(
        deps.mongo_client,
        GUILD_ID,
        "772",
        xp=500,
        level=3,
        milestone=3,
        leveled_on=today(),
    )
    await says(ana, guild.get_channel(100))
    await keiko_writes()

    await the_day_ends()

    (digest,) = guild.get_channel(102).get_all_messages()
    told = "\n".join(card_texts(digest.view))
    assert "<@771>" in told and "<@772>" in told
    assert "<@&201>" not in told


async def test_a_level_up_counts_on_the_day_of_the_message_not_of_the_write(
    deps, monkeypatch
):
    """Broke as: a member who leveled up with a message a few seconds before the
    server's midnight was recorded as leveled up on the next day, the day of the
    write, so the digest of their day left them out. Shared behaviour: the day a
    write records a level up on (`raise_level`). Guaranteed: a level up counts on
    the server's day of the activity that brought it."""
    guild = chatty_server(deps)
    seed(deps)
    ana = create_member(guild, id=771, name="Ana")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=LEVEL_TOTALS[1] - 1)
    clock = CallClock(
        monkeypatch, datetime(2026, 11, 24, 2, 59, 58, tzinfo=timezone.utc)
    )

    await says(ana, guild.get_channel(100))
    clock.minutes_later(1)
    await keiko_writes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771")["leveled_on"] == "2026-11-23"


async def test_a_late_event_of_a_call_never_moves_a_member_back(deps, monkeypatch):
    """Broke as: Keiko read the call a member was in from the event it handled, and
    the events of one member may be handled out of order while each waits on the
    settings, so an older event put back a member who had already moved and
    their time was counted in a call they had left. Shared behaviour: the voice
    hook (`earn_from_voice`), which reads where the member is once the settings
    are read. Guaranteed: Keiko follows a member in the call Discord says they are
    in now, whatever the order the events of their moves are handled in."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    caio = create_member(guild, id=773, name="Caio")
    lounge, games = guild.get_channel(300), guild.get_channel(301)
    await joins(bia, games)
    await joins(caio, lounge)
    late = voice_change(ana, lounge)

    await joins(ana, games)
    await Events(SimpleNamespace()).on_voice_state_update(ana, *late)
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771") == (50, 600, 1)
    assert in_calls(deps, "773") == (0, 0, 0)


async def test_the_checkpoint_follows_a_member_in_a_call_keiko_missed(
    deps, monkeypatch
):
    """Broke as: a member whose joining Keiko never saw (an event lost, or left out
    at the ceiling until someone left) was never followed until they changed
    something in the call, so their time and their XP were never counted. Shared
    behaviour: the checkpoint of the calls (`checkpoint_calls`), which reads the
    voice states of each server it follows. Guaranteed: at the next checkpoint
    Keiko follows every member Discord says is in a call of the server, and counts
    them from then on."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)
    await joins(ana, lounge)
    voice_change(bia, lounge)

    await checkpoint_passes()
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "772") == (50, 600, 1)


async def test_after_a_restart_a_bot_discords_cache_misses_gives_no_company(
    deps, monkeypatch
):
    """Broke as: after a restart a member in a call that Discord's cache did not hold
    counted as a person, so a bot the cache missed kept a member company and the
    member earned XP alone. Shared behaviour: following the calls again on start
    (`rebuild_calls`), which finds an uncached member through
    `app/core/members.py`. Guaranteed: after a restart, a member the cache misses
    is looked up, and a bot never counts as company."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana = create_member(guild, id=771, name="Ana")
    robot = create_member(guild, id=880, name="Robo", bot=True, cached=False)
    for member in (ana, robot):
        voice_change(member, guild.get_channel(300))

    await keiko_restarts()
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771") == (0, 0, 0)


def _custom_ids(view):
    """Every custom id a message's components carry, in order."""
    from tests.behavioral.harness.locators import walk_items

    return [
        item.custom_id for item in walk_items(view) if getattr(item, "custom_id", None)
    ]


def _edits(view):
    """Every Edit button a message draws, in order."""
    from tests.behavioral.harness.locators import walk_items

    edit = ml("buttons.edit.label", "pt-br")
    return [item for item in walk_items(view) if getattr(item, "label", None) == edit]


async def test_the_review_and_the_panel_draw_though_headings_share_one_edit(
    scenario_factory, deps
):
    """Broke as: the XP setup never reached its review and the panel never drew,
    Discord refusing both with 50035 "Component custom id cannot be duplicated":
    three headings that each open the whole card (`edit: card`) drew three Edit
    buttons of one action, `edit:levels_config`, and the adapter gave all three the
    same custom id. Shared: the custom ids of every form screen (`views.Ids`).
    Consumer that exposed it: levels. Guaranteed: a message never repeats a custom
    id, and every copy of a button still opens what it says."""
    scenario = await open_card(scenario_factory, "pt-br")
    await scenario.click("done")
    await scenario.click("done")
    review = _custom_ids(scenario.current_message.view)
    await scenario.confirm()
    await scenario.finish()
    panel = await scenario_factory().start_command(FORM)
    drawn = _custom_ids(panel.current_message.view)

    assert len(review) == len(set(review)) and len(drawn) == len(set(drawn))
    assert len(_edits(panel.current_message.view)) >= 3
