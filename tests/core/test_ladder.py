"""A ladder of roles in core: rungs of a time or of a number, each member keeping only
the role of the highest rung reached, and the question about who a yes gives a role.

Guaranteed: a number ladder reads its rungs as a time ladder does, lowest first; the
climb gives the highest rung's role and takes every other ladder role, gives nothing a
rung's start does not count, and nothing Keiko cannot give; a role Discord refuses for
one member leaves that member as they were, and a server that forbids roles is
recorded and raised; the question is asked only when someone is past a rung.
"""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from app.core import analytics
from app.core.ladder import (
    Ladder,
    LadderCopy,
    LadderPlan,
    Measure,
    Rung,
    climb_of,
    climbed,
    climbers_question,
    list_answer,
    reached_on,
    reached_with,
)
from tests.mocks.discord import MockRole

pytestmark = pytest.mark.unit

XP_LADDER = Ladder(key="level_roles", threshold="xp", measure=Measure.NUMBER)
TIME = Ladder(key="role_ladder", threshold="time", measure=Measure.TIME)
QUESTION = LadderCopy(
    question="default_roles.ui.responses.ladder_confirm",
    group="default_roles.ui.texts.ladder_group",
    records="default_roles.ui.records.climbers",
)


def _rung(threshold, role, since=None):
    item = {threshold[0]: {"value": threshold[1]}, "role": {"value": role}}
    return {**item, "state": {"since": since}}


def _plan(*rungs, givable=("1", "2", "3")):
    roles = {role: MockRole(id=int(role), name=f"Role {role}") for role in givable}
    return LadderPlan(tuple(rungs), roles, ())


def test_a_number_ladder_reads_its_rungs_lowest_first_as_typed_or_stored():
    config = XP_LADDER.holding(
        {},
        [
            _rung(("xp", "1500"), "3"),
            _rung(("xp", 100), "1"),
            _rung(("xp", "a lot"), "9"),
            _rung(("xp", " 700 "), "2"),
        ],
    )

    rungs = XP_LADDER.rungs(config)

    assert [(rung.threshold, rung.role) for rung in rungs] == [
        ("100", "1"),
        ("700", "2"),
        ("1500", "3"),
    ]
    assert XP_LADDER.same("0700", "700") and not XP_LADDER.same("700", "701")
    assert config == {"level_roles": list_answer(config["level_roles"]["values"])}


def test_a_time_ladder_reads_two_spellings_of_one_span_as_one_rung():
    assert TIME.same("P4W", "P28D") and not TIME.same("P1M", "P30D")
    assert reached_on(Rung("P1M", "1"), date(2026, 1, 31)) == date(2026, 2, 28)


def test_the_climb_gives_the_highest_rung_reached_and_takes_the_others():
    first, second, third = Rung("100", "1"), Rung("700", "2"), Rung("1500", "3")
    plan = _plan(first, second, third)
    reached = [rung for rung in plan.rungs if reached_with(rung, 900)]

    climb = climb_of({"1"}, reached, plan, lambda rung: True)

    assert climb is not None
    assert [role.id for role in climb.give] == [2]
    assert [role.id for role in climb.take] == [1]
    assert climb_of({"2"}, reached, plan, lambda rung: True) is None, "already there"


def test_a_rung_its_start_does_not_count_gives_nothing_but_a_held_one_stays():
    first, second = Rung("100", "1"), Rung("700", "2")
    plan = _plan(first, second)

    assert climb_of(set(), [first, second], plan, lambda rung: False) is None
    kept = climb_of({"1", "2"}, [first, second], plan, lambda rung: False)
    assert kept is not None and [role.id for role in kept.take] == [1]


def test_a_top_rung_keiko_cannot_give_changes_nothing():
    first, second = Rung("100", "1"), Rung("700", "2")
    plan = _plan(first, second, givable=("1",))

    assert climb_of(set(), [first, second], plan, lambda rung: True) is None


def _member(refusal=None):
    member = SimpleNamespace(id=7, guild=SimpleNamespace(id=10))
    member.add_roles = AsyncMock(side_effect=refusal)
    member.remove_roles = AsyncMock()
    return member


async def test_a_role_discord_refuses_leaves_that_member_as_they_were(monkeypatch):
    delivered = []
    monkeypatch.setattr(analytics, "record_value", lambda *args: delivered.append(args))
    plan = _plan(Rung("100", "1"))
    climb = climb_of(set(), list(plan.rungs), plan, lambda rung: True)
    refused = discord.HTTPException(
        SimpleNamespace(status=500, reason="Server Error"), "down"
    )
    member = _member(refused)

    assert climb is not None
    assert await climbed(member, climb, "level_roles") is False
    member.remove_roles.assert_not_awaited()
    assert delivered == []
    assert await climbed(_member(), climb, "level_roles") is True
    assert delivered == [(10, "level_roles")]


async def test_a_server_that_forbids_roles_is_recorded_and_raised(monkeypatch):
    failures = []
    monkeypatch.setattr(
        analytics, "record_permission_failure", lambda *args: failures.append(args)
    )
    plan = _plan(Rung("100", "1"))
    climb = climb_of(set(), list(plan.rungs), plan, lambda rung: True)
    forbidden = discord.Forbidden(
        SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions"
    )

    assert climb is not None
    with pytest.raises(discord.Forbidden):
        await climbed(_member(forbidden), climb, "level_roles")
    assert [(guild_id, key) for guild_id, key, _error in failures] == [
        (10, "level_roles")
    ]


def test_the_question_is_asked_only_when_someone_is_past_a_rung():
    guild = SimpleNamespace(get_role=lambda role_id: None)

    def line(member):
        return f"- <@{member}>"

    nobody = climbers_question({}, line, guild, QUESTION, "en-us", aside="rungs")
    uncounted = climbers_question(
        None, line, guild, QUESTION, "en-us", aside="rungs", uncounted="many"
    )
    asked = climbers_question(
        {"1": ["7", "8"]}, line, guild, QUESTION, "en-us", aside="rungs"
    )

    assert nobody is None
    assert uncounted is not None and uncounted.values["groups"] == "many"
    assert asked is not None and asked.aside == "rungs" and asked.see_all is None
    assert "<@7>" in str(asked.values["groups"]) and "<@8>" in str(
        asked.values["groups"]
    )


def test_a_rung_s_start_is_cleared_for_one_threshold_or_every_one():
    since = datetime(2026, 5, 1, tzinfo=timezone.utc)
    config = XP_LADDER.holding(
        {}, [_rung(("xp", "100"), "1", since), _rung(("xp", "700"), "2", since)]
    )

    one = XP_LADDER.started_over(config, "100")
    every = XP_LADDER.started_over(config, None)

    assert [item["state"]["since"] for item in one] == [None, since]
    assert [item["state"]["since"] for item in every] == [None, None]
