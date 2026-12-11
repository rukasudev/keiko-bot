"""XP and levels, unit by unit.

Guaranteed: each level takes 5L²+50L+100 XP and the level is the highest whose total
the XP holds; what the server favours earns one and a half times the XP, rounded
half up, and a message earns 15 to 25; a write adds XP, messages and seconds in a
call and counts each local day once, a streak growing on the day after its last,
starting again from one after a gap, never moving back for a day before its last (a
time zone moved back), and a write that crosses midnight counting both days; the XP
of a day in a call is added only while the member's last day in a call is before
it, by the write and by a fresh read alike; a write adds its XP to the ISO week and
the month of its local day, a key of a new week or month starting that period again
from the XP of the write, a write with no XP leaving both as they were, and a fresh
read shows the same; a write Mongo refuses for one member writes the others and
names the one it refused; a read shows a streak as 0 once a whole day passed without
it, the best kept, and a read with what Keiko still holds shows what its write will
store, for a member written before or not yet; the ranking orders a server's
members with XP by XP, ties by member, and places each member in it, and the
ranking of the week or the month lists only the members whose XP fell in the one
under way, by that XP; what a member writes about themselves is kept and cleared
without putting them in the ranking; a member is new to a server for fewer than
`LEVELS_NEW_MEMBER_DAYS` days after joining it; a level up is recorded once, and the
level ups of a day come the highest level first and are counted; the week a ranking
counts reads from its Monday to its Sunday, across two months too, over the podium
with its year in full and shorter, and its month and all time read as the copy
writes them; the profile and the ranking are listed for
every member. The days,
the streaks, the weeks and months, the fresh read, the rankings and what a member
writes about themselves hold on the in-memory store and on a real replica set (`-m mongo`, against MONGO_TEST_URL). Who Keiko follows in the
calls never passes its ceiling, a member left out at it joins once someone leaves,
the days of the calls forget the oldest at theirs, and both stay within their
memory budget full.
"""

import os
import tracemalloc
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from pymongo import AsyncMongoClient

from app.commands.levels import members, service
from app.commands.levels.voice import CallDays, Calls, InCall
from app.constants import Commands
from app.core.calendar import month_key
from app.core.utils import fill, ml
from app.data import data
from app.data.guild.levels import (
    Gain,
    Levels,
    ProfileChoices,
    level_id,
    period_on,
    profile_choices,
)
from tests.behavioral.flows.levels import ENABLED
from tests.generators.levels import member_xp, period_xp
from tests.helpers.migrations import throwaway_mongo
from tests.helpers.slash_tree import DISCORD_LOCALES, synced_tree

pytestmark = pytest.mark.unit

GUILD = "123456789"
MEMBER = "771"
DAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(("level", "needed"), [(0, 100), (1, 155), (9, 955)])
def test_each_level_takes_the_steps_of_the_fixed_curve(level, needed):
    assert service.xp_to_next(level=level) == needed


@pytest.mark.parametrize(
    ("xp", "level"),
    [(0, 0), (99, 0), (100, 1), (254, 1), (255, 2), (4_674, 9), (4_675, 10)],
)
def test_the_level_is_the_highest_whose_total_the_xp_holds(xp, level):
    assert service.level_of(xp=xp) == level


def test_the_total_of_a_level_is_every_step_below_it():
    for level in range(300):
        total = service.xp_for_level(level=level)
        step = service.xp_to_next(level=level)
        assert service.xp_for_level(level=level + 1) == total + step
        assert service.level_of(xp=total) == level
        assert service.level_of(xp=total + step - 1) == level


@pytest.mark.parametrize(
    ("weight", "source", "xp", "weighed"),
    [
        ("balanced", "chat", 25, 25),
        ("balanced", "voice", 5, 5),
        ("chat", "chat", 25, 38),
        ("chat", "chat", 15, 23),
        ("chat", "voice", 5, 5),
        ("voice", "voice", 5, 8),
        ("voice", "chat", 20, 20),
    ],
)
def test_what_the_server_favours_earns_one_and_a_half_times_the_xp(
    weight, source, xp, weighed
):
    settings = service.settings_of(config={**ENABLED, "weight": weight})

    assert service.weighted(xp=xp, settings=settings, source=source) == weighed


def test_a_message_earns_an_amount_of_keikos_table():
    settings = service.settings_of(config=ENABLED)
    low, high = Commands.LEVELS_MESSAGE_XP

    earned = {service.message_xp(settings=settings) for _ in range(400)}

    assert low <= min(earned) and max(earned) <= high
    assert len(earned) > 1


@dataclass(frozen=True)
class Store:
    """The repository of guild.levels and the same collection read and seeded
    directly."""

    levels: Levels
    collection: Any


@pytest.fixture(
    params=[pytest.param("memory"), pytest.param("mongo", marks=pytest.mark.mongo)]
)
async def store(request, deps):
    """guild.levels in memory, or on the throwaway replica set of MONGO_TEST_URL."""
    if request.param == "memory":
        yield Store(data().guild_levels, deps.mongo_client.guild.levels)
        return

    client = throwaway_mongo(__name__)
    remote = AsyncMongoClient(
        os.environ["MONGO_TEST_URL"], serverSelectionTimeoutMS=5000
    )
    try:
        yield Store(Levels(remote["guild"]["levels"]), client.guild.levels)
    finally:
        await remote.close()
        client.close()


def _days(days, streak, best, last_day):
    return {"days": days, "streak": streak, "best": best, "last_day": last_day}


STREAKS = [
    pytest.param(None, [DAY], _days(1, 1, 1, "2026-11-23"), id="the first day"),
    pytest.param(
        _days(4, 2, 3, "2026-11-23"),
        [DAY],
        _days(4, 2, 3, "2026-11-23"),
        id="the same day again",
    ),
    pytest.param(
        _days(4, 3, 3, "2026-11-22"),
        [DAY],
        _days(5, 4, 4, "2026-11-23"),
        id="the day after",
    ),
    pytest.param(
        _days(4, 3, 3, "2026-11-20"),
        [DAY],
        _days(5, 1, 3, "2026-11-23"),
        id="after a gap",
    ),
    pytest.param(
        _days(2, 2, 2, "2026-11-21"),
        [date(2026, 11, 22), DAY],
        _days(4, 4, 4, "2026-11-23"),
        id="a write crossing midnight",
    ),
    pytest.param(
        _days(4, 2, 5, "2026-11-23"),
        [date(2026, 11, 22)],
        _days(4, 2, 5, "2026-11-23"),
        id="a time zone that moved the day back",
    ),
]


@pytest.mark.parametrize("activity", ["chat", "voice"])
@pytest.mark.parametrize(("before", "marked", "after"), STREAKS)
async def test_a_write_counts_each_day_once_and_keeps_the_streak(
    store, activity, before, marked, after
):
    seeded = {activity: before} if before is not None else {}
    store.collection.insert_one(
        member_xp(GUILD, MEMBER, xp=40, messages=2, voice_seconds=60, **seeded)
    )
    days = {f"{activity}_days": tuple(marked)}

    await store.levels.add_gains(
        [Gain(GUILD, MEMBER, xp=20, messages=1, voice_seconds=30, **days)], NOW
    )

    stored = store.collection.find_one({"_id": level_id(GUILD, MEMBER)})
    assert stored[activity] == after
    assert (stored["xp"], stored["messages"], stored["voice_seconds"]) == (60, 3, 90)


@pytest.mark.parametrize("activity", ["chat", "voice"])
@pytest.mark.parametrize(("before", "marked", "after"), STREAKS)
async def test_a_read_with_what_keiko_holds_shows_what_its_write_will_store(
    store, activity, before, marked, after
):
    seeded = {activity: before} if before is not None else {}
    store.collection.insert_one(
        member_xp(GUILD, MEMBER, xp=40, messages=2, voice_seconds=60, **seeded)
    )
    days = {f"{activity}_days": tuple(marked)}
    gain = Gain(GUILD, MEMBER, xp=20, messages=1, voice_seconds=30, **days)

    fresh = await store.levels.find_level(GUILD, MEMBER, DAY, gain)
    await store.levels.add_gains([gain], NOW)
    written = await store.levels.find_level(GUILD, MEMBER, DAY)

    shown = ("xp", "level", "messages", "voice_seconds", "chat", "voice")
    assert {key: fresh.get(key) for key in shown} == {
        key: written.get(key) for key in shown
    }
    assert fresh[activity]["best"] == after["best"]


async def test_a_member_never_written_reads_as_what_keiko_holds(store):
    gain = Gain(GUILD, MEMBER, xp=18, messages=1, chat_days=(DAY,))

    unknown = await store.levels.find_level(GUILD, MEMBER, DAY)
    fresh = await store.levels.find_level(GUILD, MEMBER, DAY, gain)

    assert unknown is None
    assert (fresh["xp"], fresh["level"], fresh["messages"]) == (18, 0, 1)
    assert fresh["chat"] == _days(1, 1, 1, "2026-11-23")


async def test_a_members_first_write_starts_their_document_at_level_zero(store):
    await store.levels.add_gains(
        [Gain(GUILD, MEMBER, xp=18, messages=1, chat_days=(DAY,))], NOW
    )

    stored = store.collection.find_one({"_id": level_id(GUILD, MEMBER)})
    assert {key: stored[key] for key in ("guild_id", "user_id", "xp", "level")} == {
        "guild_id": GUILD,
        "user_id": MEMBER,
        "xp": 18,
        "level": 0,
    }
    assert stored["chat"] == _days(1, 1, 1, "2026-11-23")
    assert "voice" not in stored


@pytest.mark.parametrize(
    ("last_day", "added"),
    [
        pytest.param(None, 50, id="never in a call"),
        pytest.param("2026-11-22", 50, id="last in a call the day before"),
        pytest.param("2026-11-23", 0, id="already in a call that day"),
    ],
)
async def test_the_xp_of_a_day_in_a_call_is_added_once_a_day(store, last_day, added):
    voice = _days(3, 1, 2, last_day) if last_day else None
    store.collection.insert_one(member_xp(GUILD, MEMBER, xp=40, voice=voice))
    gain = Gain(GUILD, MEMBER, voice_days=(DAY,), day_xp=((DAY, 50),), xp_day=DAY)

    fresh = await store.levels.find_level(GUILD, MEMBER, DAY, gain)
    await store.levels.add_gains([gain], NOW)

    stored = store.collection.find_one({"_id": level_id(GUILD, MEMBER)})
    assert (fresh["xp"], stored["xp"]) == (40 + added, 40 + added)
    assert stored["voice"]["last_day"] == "2026-11-23"
    assert stored["week"] == fresh["week"] == period_xp("2026-W48", added)
    assert stored["month"] == fresh["month"] == period_xp("2026-11", added)


PERIODS = [
    pytest.param(
        None, None, DAY, 20, ("2026-W48", 20), ("2026-11", 20), id="the first XP"
    ),
    pytest.param(
        ("2026-W48", 100),
        ("2026-11", 300),
        date(2026, 11, 29),
        20,
        ("2026-W48", 120),
        ("2026-11", 320),
        id="a Sunday of the same week",
    ),
    pytest.param(
        ("2026-W47", 100),
        ("2026-11", 300),
        DAY,
        20,
        ("2026-W48", 20),
        ("2026-11", 320),
        id="a Monday starts a new week",
    ),
    pytest.param(
        ("2026-W48", 100),
        ("2026-11", 300),
        date(2026, 12, 1),
        20,
        ("2026-W49", 20),
        ("2026-12", 20),
        id="a new week and a new month",
    ),
    pytest.param(
        ("2026-W53", 100),
        ("2026-12", 300),
        date(2027, 1, 1),
        20,
        ("2026-W53", 120),
        ("2027-01", 20),
        id="a new year inside the last ISO week",
    ),
    pytest.param(
        ("2026-W47", 100),
        ("2026-10", 300),
        DAY,
        0,
        ("2026-W47", 100),
        ("2026-10", 300),
        id="a write with no XP",
    ),
]


@pytest.mark.parametrize(
    ("week", "month", "day", "xp", "week_after", "month_after"), PERIODS
)
async def test_a_write_adds_its_xp_to_its_week_and_month_and_a_new_key_starts_again(
    store, week, month, day, xp, week_after, month_after
):
    store.collection.insert_one(
        member_xp(
            GUILD,
            MEMBER,
            xp=400,
            week=period_xp(*week) if week else None,
            month=period_xp(*month) if month else None,
        )
    )
    gain = Gain(GUILD, MEMBER, xp=xp, messages=1, xp_day=day)

    fresh = await store.levels.find_level(GUILD, MEMBER, day, gain)
    await store.levels.add_gains([gain], NOW)

    stored = store.collection.find_one({"_id": level_id(GUILD, MEMBER)})
    assert (stored["week"], stored["month"]) == (
        period_xp(*week_after),
        period_xp(*month_after),
    )
    assert (fresh["week"], fresh["month"]) == (stored["week"], stored["month"])
    assert stored["xp"] == 400 + xp


async def test_a_write_mongo_refuses_for_one_member_writes_the_others(store):
    store.collection.insert_one(member_xp(GUILD, "200", xp=40))
    store.collection.insert_one({**member_xp(GUILD, "300"), "xp": "broken"})
    gains = [Gain(GUILD, user, xp=20, messages=1) for user in ("100", "300", "200")]

    refused = await store.levels.add_gains(gains, NOW)

    written = {
        document["user_id"]: document["xp"]
        for document in store.collection.find({"guild_id": GUILD})
    }
    assert list(refused) == [1] and refused[1]
    assert written == {"100": 20, "200": 60, "300": "broken"}


@pytest.mark.parametrize(
    ("last_day", "shown"),
    [("2026-11-23", 3), ("2026-11-22", 3), ("2026-11-21", 0)],
)
async def test_a_streak_reads_zero_once_a_whole_day_passed_without_it(
    store, last_day, shown
):
    store.collection.insert_one(member_xp(GUILD, MEMBER, chat=_days(5, 3, 4, last_day)))

    found = await store.levels.find_level(GUILD, MEMBER, DAY)

    assert (found["chat"]["streak"], found["chat"]["best"]) == (shown, 4)


async def test_the_ranking_orders_a_server_by_xp_and_places_each_member(store):
    for user, xp in (("300", 500), ("100", 900), ("200", 500)):
        store.collection.insert_one(member_xp(GUILD, user, xp=xp))
    store.collection.insert_one(member_xp("333", "100", xp=10_000))

    ranking = await store.levels.find_ranking(GUILD, 10)
    second_page = await store.levels.find_ranking(GUILD, 1, skip=1)
    places = [await store.levels.rank_of(GUILD, user) for user in ("100", "200", "300")]
    reached = await store.levels.find_reached(GUILD, 500, 2)

    assert [document["user_id"] for document in ranking] == ["100", "200", "300"]
    assert [document["user_id"] for document in second_page] == ["200"]
    assert places == [1, 2, 3]
    assert await store.levels.rank_of(GUILD, "999") is None
    assert await store.levels.count_ranked(GUILD) == 3
    assert [document["user_id"] for document in reached] == ["100", "200"]


@pytest.mark.parametrize("field", ["week", "month"])
async def test_the_ranking_of_a_period_lists_only_whoever_earned_xp_in_it(store, field):
    current = period_on(field, DAY)
    before = period_on(field, DAY - timedelta(days=40))
    for user, key, xp in (
        ("100", current.key, 300),
        ("200", current.key, 500),
        ("300", before.key, 900),
        ("400", current.key, 300),
        ("500", current.key, 0),
    ):
        store.collection.insert_one(
            member_xp(GUILD, user, xp=1_000, **{field: period_xp(key, xp)})
        )
    store.collection.insert_one(
        member_xp("333", "600", xp=50, **{field: period_xp(current.key, 9_000)})
    )

    ranking = await store.levels.find_ranking(GUILD, 10, period=current)
    second_page = await store.levels.find_ranking(GUILD, 1, skip=1, period=current)
    places = [
        await store.levels.rank_of(GUILD, user, current)
        for user in ("200", "100", "400", "300", "500", "999")
    ]

    assert [document["user_id"] for document in ranking] == ["200", "100", "400"]
    assert [document["user_id"] for document in second_page] == ["100"]
    assert places == [1, 2, 3, None, None, None]


async def test_what_a_member_chooses_for_their_profile_is_kept_and_cleared(store):
    """A member with no XP who edits their profile stays out of the ranking, one with
    XP keeps it, what they hide stays hidden, and an empty About me is forgotten."""
    store.collection.insert_one(member_xp(GUILD, "100", xp=400, level=2))
    written = ProfileChoices("Adoro desenhar!", show_info=False, show_rank=True)

    for user in (MEMBER, "100"):
        await store.levels.save_profile(GUILD, user, written, NOW)
    kept = [await store.levels.find_level(GUILD, user, DAY) for user in (MEMBER, "100")]
    ranking = await store.levels.find_ranking(GUILD, 10)
    place = await store.levels.rank_of(GUILD, MEMBER)
    await store.levels.save_profile(GUILD, MEMBER, ProfileChoices(), NOW)
    cleared = await store.levels.find_level(GUILD, MEMBER, DAY)

    assert [(profile_choices(found), found["xp"]) for found in kept] == [
        (written, 0),
        (written, 400),
    ]
    assert [document["user_id"] for document in ranking] == ["100"]
    assert (place, await store.levels.count_ranked(GUILD)) == (None, 1)
    assert "about" not in cleared
    assert profile_choices(cleared) == ProfileChoices()
    assert profile_choices(None) == ProfileChoices()


@pytest.mark.parametrize(
    ("joined_days_ago", "new"),
    [
        pytest.param(None, False, id="joined at an unknown moment"),
        pytest.param(0, True, id="joined today"),
        pytest.param(Commands.LEVELS_NEW_MEMBER_DAYS - 1, True, id="the last new day"),
        pytest.param(Commands.LEVELS_NEW_MEMBER_DAYS, False, id="past the new days"),
    ],
)
def test_a_member_is_new_for_the_first_days_after_joining(joined_days_ago, new):
    now = datetime.now(timezone.utc)
    joined = None if joined_days_ago is None else now - timedelta(days=joined_days_ago)

    assert members.is_new_member(member=SimpleNamespace(joined_at=joined)) is new


@pytest.mark.parametrize(("level", "milestone"), [(5, 5), (6, None)])
async def test_a_level_up_is_recorded_once_and_a_milestone_on_its_day(
    store, level, milestone
):
    store.collection.insert_one(member_xp(GUILD, MEMBER, xp=1_200, level=level - 1))

    first = await store.levels.raise_level(GUILD, MEMBER, level, DAY, milestone)
    again = await store.levels.raise_level(GUILD, MEMBER, level, DAY, milestone)
    leveled = await store.levels.find_leveled_on(GUILD, DAY, 10)

    assert (first, again) == (True, False)
    assert [document.get("milestone") for document in leveled] == (
        [milestone] if milestone else []
    )


@pytest.mark.parametrize(
    ("before", "level", "reached"),
    [
        (0, 1, 1),
        (1, 2, None),
        (2, 3, 3),
        (6, 7, 7),
        (9, 10, 10),
        (10, 11, None),
        (14, 15, 15),
        (19, 20, 20),
        (2, 4, 3),
        (15, 19, None),
    ],
)
def test_a_rise_reaches_the_highest_milestone_it_passes(before, level, reached):
    assert service.milestone_reached(before, level) == reached


async def test_the_level_ups_of_a_day_come_the_highest_level_first(store):
    for user, level in (("100", 2), ("200", 9), ("300", 5), ("400", 1)):
        store.collection.insert_one(member_xp(GUILD, user, level=level, leveled_on=DAY))
    store.collection.insert_one(
        member_xp(GUILD, "500", level=12, leveled_on=date(2026, 11, 22))
    )

    leveled = await store.levels.find_leveled_on(GUILD, DAY, 2)
    counted = await store.levels.count_leveled_on(GUILD, DAY)

    assert [document["user_id"] for document in leveled] == ["200", "300"]
    assert counted == 4


def _month(day):
    return ml(f"texts.months.{month_key(day.month)}", "pt-br")


@pytest.mark.parametrize(
    ("today", "first", "last"),
    [
        (date(2026, 11, 24), date(2026, 11, 23), date(2026, 11, 29)),
        (date(2026, 12, 1), date(2026, 11, 30), date(2026, 12, 6)),
    ],
    ids=["in one month", "across two months"],
)
def test_the_week_of_a_ranking_reads_from_its_monday_to_its_sunday(today, first, last):
    """The week reads its Monday and its Sunday, the month written once when both
    fall in it and on each side when the week crosses into the next one."""
    across = first.month != last.month

    shown = members.period_label(name="week", today=today, locale="pt-br")

    assert shown == fill(
        ml(f"levels.ui.texts.periods.{'week_across' if across else 'week'}", "pt-br"),
        day=first.day,
        month_name=_month(first),
        month_lower=_month(first).lower(),
        last_day=last.day,
        last_month_name=_month(last),
        last_month_lower=_month(last).lower(),
    )


@pytest.mark.parametrize(
    ("today", "first", "last"),
    [
        (date(2026, 11, 24), date(2026, 11, 23), date(2026, 11, 29)),
        (date(2026, 12, 1), date(2026, 11, 30), date(2026, 12, 6)),
    ],
    ids=["in one month", "across two months"],
)
def test_the_podiums_week_reads_its_days_and_its_year_whole_and_short(
    today, first, last
):
    """Over the podium the week reads its Monday, its Sunday and its year, and its
    shorter way keeps them with the months in three letters."""
    key = "week_across" if first.month != last.month else "week"
    values = {
        "day": first.day,
        "month_name": _month(first),
        "month_lower": _month(first).lower(),
        "month_short": _month(first)[:3].lower(),
        "last_day": last.day,
        "last_month_name": _month(last),
        "last_month_lower": _month(last).lower(),
        "last_month_short": _month(last)[:3].lower(),
        "year": last.year,
    }

    shown = members.podium_period(name="week", today=today, locale="pt-br")

    texts = "levels.ui.texts.podium_periods"
    assert shown == (
        fill(ml(f"{texts}.{key}", "pt-br"), **values),
        fill(ml(f"{texts}.{key}_short", "pt-br"), **values),
    )
    assert all(str(last.year) in words for words in shown)


@pytest.mark.parametrize("name", ["month", "all"])
def test_the_month_and_all_time_of_a_ranking_read_as_the_copy_writes_them(name):
    today = date(2026, 11, 24)

    shown = members.period_label(name=name, today=today, locale="pt-br")

    assert shown == fill(
        ml(f"levels.ui.texts.periods.{name}", "pt-br"),
        month_name=_month(today),
        year=today.year,
    )


@pytest.mark.parametrize("locale", list(DISCORD_LOCALES))
async def test_the_profile_and_the_ranking_are_listed_for_every_member(locale):
    listed = {command.name: command for command in (await synced_tree()).listed[locale]}

    for command in ("profile", "ranking"):
        name = ml(f"levels.command.slash.commands.{command}.name", locale)
        assert listed[f"/{name}"].audience == "everyone"


def _in_call(user_id: str, moment: datetime = NOW) -> InCall:
    return InCall(user_id, joined_at=moment, checkpoint=moment, since=moment)


def test_at_the_ceiling_a_new_member_in_a_call_waits_until_someone_leaves():
    calls = Calls(ceiling=2)

    joined = [calls.put(GUILD, "300", _in_call(user)) for user in ("1", "2", "3")]
    moved = calls.put(GUILD, "301", _in_call("2"))
    calls.take(GUILD, "1")
    after = calls.put(GUILD, "300", _in_call("3"))

    assert joined == [True, True, False]
    assert moved and after
    assert (calls.held(), calls.left_out) == (2, 1)
    assert calls.where(GUILD, "2") == "301"


def test_the_days_of_the_calls_forget_the_oldest_at_their_ceiling_and_after_two_days():
    days = CallDays(ceiling=2)

    firsts = [days.first((GUILD, user), DAY) for user in ("1", "2", "1", "3")]
    early = days.first((GUILD, "1"), DAY)
    days.first((GUILD, "4"), date(2026, 11, 26))

    assert firsts == [True, True, False, True]
    assert early is True
    assert days.held() == 1


def test_who_is_in_a_call_stays_within_its_memory_budget_when_full():
    """At the ceiling of members in a call and of days counted, with snowflake ids
    and an hour of moments, Keiko holds under 16 MB for both together (about 460
    bytes a member in a call and 280 a day counted)."""
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        calls = Calls(ceiling=Commands.LEVELS_VOICE_MEMBERS_CEILING)
        days = CallDays(ceiling=Commands.LEVELS_VOICE_DAYS_CEILING)
        for index in range(Commands.LEVELS_VOICE_MEMBERS_CEILING + 100):
            guild = str(921659827523051530 + index // 50)
            moment = NOW + timedelta(seconds=index % 3600)
            calls.put(
                guild, str(301 + index // 10), _in_call(str(10**17 + index), moment)
            )
        for index in range(Commands.LEVELS_VOICE_DAYS_CEILING + 100):
            days.first(
                (str(921659827523051530 + index // 50), str(10**17 + index)), DAY
            )
        held = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()

    assert calls.held() == Commands.LEVELS_VOICE_MEMBERS_CEILING
    assert days.held() == Commands.LEVELS_VOICE_DAYS_CEILING
    assert held < 16 * 1024 * 1024, f"{held / 1024 / 1024:.1f} MB"
