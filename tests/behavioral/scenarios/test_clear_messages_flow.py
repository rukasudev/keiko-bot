"""Behavioral scenarios: /limpar, the channel's messages an admin picks, counted, then
deleted.

Guaranteed: /limpar takes no option and opens a card that shows every filter with
its value (how Keiko picks the messages, by amount, the last 100 by default, or by
period, the last hour, the last 24 hours, this week from Monday, this month or
always, in the server's time zone, then whose, which kind, which text), only the
row the way of picking asks for, offering only bots' messages while the member
picked could have some; Avançar counts what the filters pick and asks on a
red question that tells how many go and how many pinned ones stay, the words typed
when it reads every message, and that it may take a few minutes when many go one by
one; Apagar deletes exactly what was counted, whatever its age, never a pinned one
nor one sent after the count, shows a progress card, then tells what went, by author
and by kind, leaving out what the filters already say, and what stayed; a cleanup
that runs out of its time says how far it got; every message since the channel
began with no other filter is refused under the card, which stays, asking for a
person or a filter; no screen shows a copy key in place of its words; Voltar goes back to the card as it
was, Cancelar deletes nothing; a count that finds nothing keeps the card and says
so; one cleanup runs in a channel at a time; every cleanup joins the server's history
with the month's total; whoever cannot manage the channel's messages, and a Keiko
missing Manage Messages or Read Message History there, are told so before anything
opens.
"""

import asyncio
from datetime import date, datetime, timedelta, timezone

import discord
import pytest

from app.constants import Commands
from app.core.dates import full_date_label, get_month_label
from app.core.utils import join_names, ml
from tests.behavioral.flows.clear_messages import (
    a_bot,
    asks_to_clear,
    channel,
    chatters,
    clears,
    clock_at,
    counts,
    deletes,
    picks,
    picks_period,
    recorded,
    types_text,
    types_words,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.behavioral.harness.stories import strings
from tests.generators.events import age_events
from tests.generators.moderations import recorded_server
from tests.helpers.components import button_labels, card_texts

pytestmark = pytest.mark.behavioral

LOCALE = "pt-br"
TEXTS = "clear_messages.ui.texts"
RESPONSES = "clear_messages.ui.responses"


def _ids(messages):
    return {message.id for message in messages}


def _texts(scenario):
    return "\n".join(card_texts(scenario.live_messages[-1].view))


def _drawn(scenario):
    return "\n".join(
        text for drawn in scenario.drawn for text in strings(drawn.components)
    )


def _kinds_offered(scenario):
    placeholder = ml("clear_messages.ui.cards.filters.rows.kind.placeholder", LOCALE)
    shown = _texts(scenario)
    select = scenario.component(placeholder)
    return [option.value for option in select.options], shown


async def test_the_card_shows_every_filter_with_its_value_and_a_pick_draws_it_again(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3, content="olha https://spam.example/x")

    await asks_to_clear(scenario, deps.bot)
    opened = _texts(scenario)
    await picks(scenario, "window", "50")
    await picks(scenario, "member", ana.name)
    await picks(scenario, "kind", "links")
    await types_text(scenario, "spam")
    picked = _texts(scenario)

    assert ml(f"{TEXTS}.by.amount", LOCALE) in opened
    assert copy_text(f"{TEXTS}.windows.last", LOCALE, window="100") in opened
    assert ml(f"{TEXTS}.everyone", LOCALE) in opened
    assert ml(f"{TEXTS}.kinds.any", LOCALE) in opened
    assert ml("texts.empty_value", LOCALE) in opened
    assert copy_text(f"{TEXTS}.windows.last", LOCALE, window="50") in picked
    assert ana.mention in picked
    assert ml(f"{TEXTS}.kinds.links", LOCALE) in picked
    assert "> spam" in picked
    assert len(channel(scenario).get_all_messages()) == 3


async def test_no_screen_of_the_card_shows_a_copy_key_in_place_of_its_words(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3, content="https://a.example")

    await asks_to_clear(scenario, deps.bot)
    await picks_period(scenario, "week")
    await picks(scenario, "kind", "links")
    await counts(scenario)
    await deletes(scenario)

    shown = _drawn(scenario)
    assert "clear_messages." not in shown


async def test_by_period_the_card_trades_how_many_for_which_period(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    rows = "clear_messages.ui.cards.filters.rows"

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "by", "period")
    shown = _texts(scenario)

    assert ml(f"{TEXTS}.by.period", LOCALE) in shown
    assert (
        copy_text(
            f"{rows}.period.description",
            LOCALE,
            value=ml(f"{TEXTS}.periods.day", LOCALE),
        )
        in shown
    )
    assert ml(f"{rows}.window.placeholder", LOCALE) not in [
        select.placeholder
        for select in scenario.current_message.view.walk_children()
        if isinstance(select, discord.ui.Select)
    ]


NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
BOUNDS = {
    "hour": (NOW - timedelta(minutes=30), NOW - timedelta(minutes=90)),
    "day": (NOW - timedelta(hours=20), NOW - timedelta(hours=26)),
    "week": (
        datetime(2026, 12, 7, 6, tzinfo=timezone.utc),
        datetime(2026, 12, 6, 12, tzinfo=timezone.utc),
    ),
    "month": (
        datetime(2026, 12, 1, 6, tzinfo=timezone.utc),
        datetime(2026, 11, 30, 12, tzinfo=timezone.utc),
    ),
}


@pytest.mark.parametrize("period", ["hour", "day", "week", "month", "always"])
async def test_each_period_counts_only_the_messages_since_it_started(
    scenario_factory, deps, period
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    inside, before = BOUNDS.get(period, (NOW, NOW - timedelta(days=900)))
    channel(scenario).chat(ana, 1, when=before)
    channel(scenario).chat(ana, 2, when=inside)

    with clock_at(NOW):
        await asks_to_clear(scenario, deps.bot)
        await picks_period(scenario, period)
        await picks(scenario, "member", ana.name)
        await counts(scenario)

    asked = _texts(scenario)
    found = "3" if period == "always" else "2"
    messages = copy_text(f"{TEXTS}.messages.other", LOCALE, count=found)
    assert copy_text(f"{RESPONSES}.confirm.title", LOCALE, messages=messages) in asked
    scope = "everything" if period == "always" else period
    assert ml(f"{TEXTS}.scopes.{scope}", LOCALE) in asked


@pytest.mark.parametrize(
    "moment, monday, month",
    [
        pytest.param(
            datetime(2026, 12, 7, 3, 5, tzinfo=timezone.utc),
            date(2026, 12, 7),
            12,
            id="a Monday just after midnight",
        ),
        pytest.param(
            datetime(2026, 12, 7, 2, 30, tzinfo=timezone.utc),
            date(2026, 11, 30),
            12,
            id="a Sunday night, Monday in UTC",
        ),
        pytest.param(
            datetime(2026, 12, 1, 2, 30, tzinfo=timezone.utc),
            date(2026, 11, 30),
            11,
            id="the last night before the 1st",
        ),
        pytest.param(
            datetime(2026, 12, 1, 3, 5, tzinfo=timezone.utc),
            date(2026, 11, 30),
            12,
            id="the 1st just after midnight",
        ),
    ],
)
async def test_the_period_hints_name_this_weeks_monday_and_this_month_where_the_server_is(
    scenario_factory, deps, moment, monday, month
):
    scenario = scenario_factory(locale=LOCALE)
    recorded_server(deps.mongo_client, scenario.guild.id, timezone="America/Sao_Paulo")

    with clock_at(moment):
        await asks_to_clear(scenario, deps.bot)
        await picks(scenario, "by", "period")

    placeholder = ml("clear_messages.ui.cards.filters.rows.period.placeholder", LOCALE)
    hints = {
        option.value: option.description
        for option in scenario.component(placeholder).options
    }
    named = (get_month_label(month, LOCALE) or "").lower()
    assert hints["week"] == copy_text(
        f"{TEXTS}.period_hints.week", LOCALE, date=full_date_label(monday, LOCALE)
    )
    assert hints["month"] == copy_text(
        f"{TEXTS}.period_hints.month", LOCALE, month_lower=named
    )


async def test_only_bots_is_offered_only_while_the_member_picked_could_have_some(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    mee6 = a_bot(scenario)

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "kind", "bots")
    await picks(scenario, "member", ana.name)
    for_a_member, shown = _kinds_offered(scenario)
    await picks(scenario, "member", mee6.name)
    for_a_bot, _shown = _kinds_offered(scenario)

    assert for_a_member == ["any", "links", "attachments"]
    assert (
        copy_text(
            "clear_messages.ui.cards.filters.rows.kind.description",
            LOCALE,
            value=ml(f"{TEXTS}.kinds.any", LOCALE),
        )
        in shown
    )
    assert for_a_bot == ["any", "bots", "links", "attachments"]


async def test_next_counts_what_the_filters_pick_and_asks_on_a_red_question(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, bia = chatters(scenario)
    channel(scenario).chat(ana, 1, content="https://a.example", pinned=True)
    channel(scenario).chat(ana, 2, content="veja https://a.example", days_ago=40)
    channel(scenario).chat(ana, 3)
    channel(scenario).chat(bia, 2, content="https://b.example")

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "member", ana.name)
    await picks(scenario, "kind", "links")
    await counts(scenario)

    asked = _texts(scenario)
    messages = copy_text(f"{TEXTS}.messages.other", LOCALE, count="2")
    assert copy_text(f"{RESPONSES}.confirm.title", LOCALE, messages=messages) in asked
    assert ana.mention in asked
    assert ml(f"{TEXTS}.filters.links", LOCALE) in asked
    assert copy_text(f"{TEXTS}.stays.pinned", LOCALE, count="1") in asked
    assert ml(f"{RESPONSES}.confirm.info", LOCALE) in asked
    assert button_labels(scenario.live_messages[-1]) == [
        ml(f"{RESPONSES}.confirm.answers.now", LOCALE),
        ml("buttons.back.label", LOCALE),
        ml(f"{RESPONSES}.confirm.answers.later", LOCALE),
    ]
    assert len(channel(scenario).get_all_messages()) == 8


async def test_yes_deletes_what_was_counted_whatever_its_age_and_tells_what_went(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, bia = chatters(scenario)
    mee6 = a_bot(scenario)
    old = channel(scenario).chat(ana, 3, days_ago=20)
    pinned = channel(scenario).chat(bia, 1, pinned=True)
    channel(scenario).chat(ana, 3, content="https://a.example")
    channel(scenario).chat(bia, 2, attachments=["foto.png"])
    channel(scenario).chat(mee6, 2)

    await asks_to_clear(scenario, deps.bot)
    await counts(scenario)
    later = channel(scenario).chat(bia, 1)
    await deletes(scenario)

    left = _ids(channel(scenario).get_all_messages())
    assert left == _ids(pinned) | _ids(later)
    deleted = [ids for ids, _reason in channel(scenario).bulk_deleted]
    assert [len(ids) for ids in deleted] == [7, 1, 1, 1]
    assert {ids[0] for ids in deleted[1:]} == _ids(old)
    told = _texts(scenario)
    assert ml(f"{RESPONSES}.cleared.title", LOCALE) in told
    breakdown = f"{TEXTS}.breakdown"
    for line in (
        copy_text(f"{breakdown}.author", LOCALE, member=ana.mention, count="6"),
        copy_text(f"{breakdown}.bots", LOCALE, count="2"),
        copy_text(f"{breakdown}.links", LOCALE, count="3"),
        copy_text(f"{breakdown}.attachments", LOCALE, count="2"),
        copy_text(f"{breakdown}.pinned", LOCALE, count="1"),
    ):
        assert line in told
    progress = copy_text(f"{RESPONSES}.clearing.title", LOCALE, deleted="0", total="10")
    assert progress in _drawn(scenario)
    assert ml("buttons.history.label", LOCALE) not in button_labels(
        scenario.live_messages[-1]
    )


@pytest.mark.parametrize(
    "pick, shown, left_out",
    [
        pytest.param(
            ("member", "Ana"),
            {"links": 4, "attachments": 4},
            {"authors": None, "author": 6},
            id="one member",
        ),
        pytest.param(
            ("member", "Mee6"),
            {"links": 4, "attachments": 4},
            {"authors": None, "bots": 6},
            id="one bot",
        ),
        pytest.param(
            ("kind", "bots"),
            {"authors": None, "links": 4, "attachments": 4},
            {"bots": 6},
            id="only bots",
        ),
        pytest.param(
            ("kind", "links"),
            {"authors": None, "bots": 4, "attachments": 4},
            {"links": 8},
            id="only links",
        ),
        pytest.param(
            ("kind", "attachments"),
            {"authors": None, "bots": 4, "links": 4},
            {"attachments": 8},
            id="only images or attachments",
        ),
    ],
)
async def test_the_result_never_tells_what_the_filters_already_say(
    scenario_factory, deps, pick, shown, left_out
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    mee6 = a_bot(scenario)
    for author in (ana, mee6):
        channel(scenario).chat(author, 2, content="https://a.example")
        channel(scenario).chat(
            author, 2, content="https://a.example", attachments=["a.png"]
        )
        channel(scenario).chat(author, 2, attachments=["b.png"])

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, *pick)
    await counts(scenario)
    await deletes(scenario)

    told = _texts(scenario)
    member = {"Ana": ana, "Mee6": mee6}.get(pick[1], ana)

    def line(name, count):
        key = f"{TEXTS}.breakdown.{name}"
        if count is None:
            return ml(key, LOCALE)
        return copy_text(key, LOCALE, count=str(count), member=member.mention)

    assert [
        name for name, count in shown.items() if line(name, count) not in told
    ] == []
    assert [name for name, count in left_out.items() if line(name, count) in told] == []


@pytest.mark.parametrize(
    "picked, written, closing",
    [
        pytest.param(None, 4, "description", id="no filter, the channel is spotless"),
        pytest.param(
            "member", 3, "overrides.3.description", id="a member, they are gone"
        ),
        pytest.param(
            "text", 1, "overrides.2.description", id="a text, the one is gone"
        ),
    ],
)
async def test_the_result_says_the_channel_is_clean_only_when_nothing_was_filtered(
    scenario_factory, deps, picked, written, closing
):
    scenario = scenario_factory(locale=LOCALE)
    ana, bia = chatters(scenario)
    channel(scenario).chat(ana, 3)
    channel(scenario).chat(bia, 1, content="promo")

    await asks_to_clear(scenario, deps.bot)
    if picked == "member":
        await picks(scenario, "member", ana.name)
    elif picked == "text":
        await types_text(scenario, "promo")
    await counts(scenario)
    await deletes(scenario)

    told = _texts(scenario)
    deleted = str(written)
    said = copy_text(
        f"{RESPONSES}.cleared.{closing}",
        LOCALE,
        scope=copy_text(f"{TEXTS}.scopes.last", LOCALE, window="100"),
        channel=channel(scenario).mention,
        deleted=deleted,
    )
    assert said in told


async def test_every_message_of_a_filter_goes_once_the_words_are_typed(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    old = channel(scenario).chat(ana, 2, days_ago=400)
    pinned = channel(scenario).chat(ana, 1, pinned=True, days_ago=300)
    channel(scenario).chat(ana, 250)

    await asks_to_clear(scenario, deps.bot)
    await picks_period(scenario, "always")
    await picks(scenario, "member", ana.name)
    await counts(scenario)
    asked = _texts(scenario)
    await scenario.click("card_confirm")
    await types_words(scenario, "apagar quase tudo")
    kept = len(channel(scenario).get_all_messages())
    await scenario.click("card_confirm")
    await types_words(scenario)

    assert ml(f"{TEXTS}.scopes.everything", LOCALE) in asked
    assert kept == 253
    assert _ids(channel(scenario).get_all_messages()) == _ids(pinned)
    sizes = [len(ids) for ids, _reason in channel(scenario).bulk_deleted]
    assert sizes == [100, 100, 50, 1, 1]
    assert old


async def test_always_with_no_filter_is_refused_under_the_card(scenario_factory, deps):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3)

    await asks_to_clear(scenario, deps.bot)
    await picks_period(scenario, "always")
    await counts(scenario)
    card = "\n".join(card_texts(scenario.current_message.view))

    refused = ml("clear_messages.ui.errors.always_needs_a_filter.message", LOCALE)
    assert scenario.outputs[-1]["content"] == refused
    assert ml("clear_messages.ui.cards.filters.title", LOCALE) in card
    assert len(channel(scenario).get_all_messages()) == 3


async def test_many_old_messages_are_told_to_take_a_few_minutes(scenario_factory, deps):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, Commands.CLEAR_MESSAGES_PATIENCE + 1, days_ago=30)

    await asks_to_clear(scenario, deps.bot)
    await counts(scenario)
    asked = _texts(scenario)
    await deletes(scenario)

    assert copy_text(f"{RESPONSES}.confirm.overrides.2.info", LOCALE) in asked
    clearing = copy_text(
        f"{RESPONSES}.clearing.overrides.0.description",
        LOCALE,
        channel=channel(scenario).mention,
    )
    assert clearing in _drawn(scenario)


async def test_a_cleanup_out_of_time_tells_how_far_it_got(
    scenario_factory, deps, monkeypatch
):
    monkeypatch.setattr(Commands, "CLEAR_MESSAGES_SECONDS", 0)
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 150)

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "window", "500")
    await counts(scenario)
    await deletes(scenario)

    told = _texts(scenario)
    assert (
        copy_text(
            f"{RESPONSES}.cleared.overrides.1.description",
            LOCALE,
            deleted="100",
            total="150",
            channel=channel(scenario).mention,
            scope=copy_text(f"{TEXTS}.scopes.last", LOCALE, window="500"),
        )
        in told
    )
    assert len(channel(scenario).get_all_messages()) == 50


async def test_one_cleanup_runs_in_a_channel_at_a_time(
    scenario_factory, deps, monkeypatch
):
    first = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(first)
    target = channel(first)
    target.chat(ana, 3)
    released = asyncio.Event()
    deleting = target.delete_messages

    async def slow(messages, *, reason=None):
        await released.wait()
        await deleting(messages, reason=reason)

    monkeypatch.setattr(target, "delete_messages", slow)
    await asks_to_clear(first, deps.bot)
    await counts(first)
    running = asyncio.create_task(deletes(first))
    await asyncio.sleep(0)
    second = scenario_factory(locale=LOCALE, guild=first.guild, user=first.user)

    await asks_to_clear(second, deps.bot)
    released.set()
    await running

    second.expect_error(ml("clear_messages.ui.errors.busy.title", LOCALE))
    assert target.get_all_messages() == []


async def test_back_goes_to_the_card_as_it_was_and_cancel_deletes_nothing(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3, content="https://a.example")

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "kind", "links")
    await counts(scenario)
    await scenario.click("back")
    back = _texts(scenario)
    await counts(scenario)
    await scenario.click("card_cancel")

    assert ml(f"{TEXTS}.kinds.links", LOCALE) in back
    assert len(channel(scenario).get_all_messages()) == 3
    assert channel(scenario).bulk_deleted == []


async def test_next_finds_nothing_and_keeps_the_card_with_its_filters(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, bia = chatters(scenario)
    channel(scenario).chat(ana, 2, pinned=True)
    channel(scenario).chat(bia, 2)

    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "member", ana.name)
    await counts(scenario)

    shown = _texts(scenario)
    scope = copy_text(f"{TEXTS}.scopes.last", LOCALE, window="100")
    nothing = copy_text(
        "clear_messages.ui.cards.filters.overrides.0.description",
        LOCALE,
        scope=scope,
        channel=channel(scenario).mention,
    )
    assert nothing in shown
    assert ana.mention in shown
    assert len(channel(scenario).get_all_messages()) == 4


async def test_every_cleanup_joins_the_history_with_the_months_total(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 4)
    await clears(scenario, deps.bot)
    await recorded()
    age_events(deps.mongo_client, datetime.now(timezone.utc) - timedelta(days=40))
    channel(scenario).chat(ana, 3)
    await asks_to_clear(scenario, deps.bot)
    await picks_period(scenario, "day")
    await counts(scenario)
    await deletes(scenario)
    await recorded()

    await asks_to_clear(scenario, deps.bot)
    await scenario.click("history")

    shown = _texts(scenario)
    records = "clear_messages.ui.records.history"
    assert ml(f"{records}.title", LOCALE) in shown
    month = copy_text(
        f"{records}.description",
        LOCALE,
        month_messages=copy_text(f"{TEXTS}.messages.other", LOCALE, count="3"),
        month_cleanups=ml(f"{TEXTS}.cleanups.one", LOCALE),
    )
    assert month in shown
    lines = f"{records}.lines.deleted"
    for count in ("3", "4"):
        messages = copy_text(f"{TEXTS}.messages.other", LOCALE, count=count)
        line = copy_text(
            lines, LOCALE, messages=messages, channel=channel(scenario).mention
        )
        assert line in shown
    assert scenario.user.mention in shown
    read = f"{records}.lines.scope"
    assert copy_text(read, LOCALE, scope=ml(f"{TEXTS}.periods.day", LOCALE)) in shown
    last = copy_text(f"{TEXTS}.windows.last", LOCALE, window="100")
    assert copy_text(read, LOCALE, scope=last) in shown


@pytest.mark.parametrize(
    "permissions",
    [
        pytest.param(discord.Permissions(administrator=True), id="an admin"),
        pytest.param(
            discord.Permissions(send_messages=True, manage_messages=True),
            id="a moderator who cannot manage the server",
        ),
    ],
)
async def test_an_admin_and_a_moderator_get_the_card(
    scenario_factory, deps, permissions
):
    scenario = scenario_factory(locale=LOCALE)
    scenario.user.guild_permissions = permissions

    await asks_to_clear(scenario, deps.bot)

    card = "\n".join(card_texts(scenario.current_message.view))
    assert ml("clear_messages.ui.cards.filters.title", LOCALE) in card


async def test_a_member_who_cannot_manage_messages_is_refused(scenario_factory, deps):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3)
    scenario.user.guild_permissions = discord.Permissions(send_messages=True)

    await asks_to_clear(scenario, deps.bot)

    scenario.expect_error(ml("clear_messages.ui.errors.member_lacks.title", LOCALE))
    assert len(channel(scenario).get_all_messages()) == 3


async def test_keiko_tells_which_permission_it_misses_in_the_channel(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    channel(scenario).denied = {"read_message_history", "manage_messages"}

    await asks_to_clear(scenario, deps.bot)

    missing = join_names(
        [
            ml("texts.permission_names.manage_messages", LOCALE),
            ml("texts.permission_names.read_message_history", LOCALE),
        ],
        LOCALE,
    )
    scenario.expect_error(missing)


async def test_a_delete_discord_refuses_is_told_with_the_report_button(
    scenario_factory, deps
):
    scenario = scenario_factory(locale=LOCALE)
    ana, _bia = chatters(scenario)
    channel(scenario).chat(ana, 3)
    await asks_to_clear(scenario, deps.bot)
    await counts(scenario)
    channel(scenario).denied = {"manage_messages"}

    with pytest.raises(discord.Forbidden):
        await deletes(scenario)

    told = _texts(scenario)
    assert ml("errors.generic.title", LOCALE) in told
    assert ml("buttons.report_problem.label", LOCALE) in button_labels(
        scenario.live_messages[-1]
    )
    assert len(channel(scenario).get_all_messages()) == 3
