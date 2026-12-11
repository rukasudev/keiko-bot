"""/limpar: the card of filters, the count, the red question, the progress, the
result and the history; the filters picked, only bots' left out for a member who is
no bot, and the way back; this week's messages at a fixed moment; every message of
the bots with its words typed; every message with no filter, refused under the card;
a count that finds nothing; and the two refusals."""

from datetime import datetime, timezone

import discord

from tests.behavioral.flows.clear_messages import (
    FORM,
    a_bot,
    asks_to_clear,
    channel,
    chatters,
    clock_at,
    counts,
    deletes,
    picks,
    picks_period,
    recorded,
    types_text,
    types_words,
)
from tests.behavioral.flows.common import FIXED_EVENT_TIME
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.generators.events import age_events

golden_book(FORM, rendered=("filters", "cleared"))

NOW = datetime(2026, 12, 9, 15, tzinfo=timezone.utc)


def chat(scenario):
    """A channel where Ana and Bia chat, a bot posts links, one message is pinned and
    two are weeks old."""
    ana, bia = chatters(scenario)
    target = channel(scenario)
    target.chat(bia, 2, days_ago=20)
    target.chat(ana, 1, pinned=True)
    target.chat(ana, 4)
    target.chat(bia, 2, attachments=["meme.png"])
    target.chat(a_bot(scenario), 3, content="https://mee6.xyz/leaderboard")
    return ana, bia


@golden_path(FORM, "clear_and_history", locales=("pt-br", "en-us"))
async def clear_and_history(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    chat(scenario)
    await asks_to_clear(scenario, deps.bot)
    await counts(scenario)
    await deletes(scenario)
    await recorded()
    age_events(deps.mongo_client, FIXED_EVENT_TIME)
    with clock_at(FIXED_EVENT_TIME):
        await asks_to_clear(scenario, deps.bot)
        await scenario.click("history")
    return scenario


@golden_path(FORM, "filters_back_and_cancel")
async def filters_back_and_cancel(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    ana, _bia = chat(scenario)
    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "window", "50")
    await picks(scenario, "kind", "bots")
    await picks(scenario, "member", ana.name)
    await picks(scenario, "kind", "attachments")
    await types_text(scenario, "promo")
    await types_text(scenario, "")
    await picks(scenario, "kind", "any")
    await counts(scenario)
    await scenario.click("back")
    await counts(scenario)
    await scenario.click("card_cancel")
    return scenario


@golden_path(FORM, "this_week", locales=("pt-br", "en-us"))
async def this_week(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    ana, bia = chatters(scenario)
    channel(scenario).chat(ana, 2, when=datetime(2026, 12, 4, 12, tzinfo=timezone.utc))
    channel(scenario).chat(bia, 3, when=datetime(2026, 12, 8, 12, tzinfo=timezone.utc))
    with clock_at(NOW):
        await asks_to_clear(scenario, deps.bot)
        await picks_period(scenario, "week")
        await counts(scenario)
        await deletes(scenario)
    return scenario


@golden_path(FORM, "everything_typed", locales=("pt-br", "en-us"))
async def everything_typed(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    chat(scenario)
    with clock_at(NOW):
        await asks_to_clear(scenario, deps.bot)
        await picks_period(scenario, "always")
        await picks(scenario, "kind", "bots")
        await counts(scenario)
        await scenario.click("card_confirm")
        await types_words(scenario, "quase")
        await deletes(scenario)
    return scenario


@golden_path(FORM, "always_refused")
async def always_refused(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    chat(scenario)
    with clock_at(NOW):
        await asks_to_clear(scenario, deps.bot)
        await picks_period(scenario, "always")
        await counts(scenario)
    return scenario


@golden_path(FORM, "nothing_found")
async def nothing_found(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    _ana, bia = chat(scenario)
    await asks_to_clear(scenario, deps.bot)
    await picks(scenario, "member", bia.name)
    await types_text(scenario, "promo")
    await counts(scenario)
    await scenario.click("history")
    return scenario


@golden_path(FORM, "refused_member")
async def refused_member(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    scenario.user.guild_permissions = discord.Permissions(send_messages=True)
    await asks_to_clear(scenario, deps.bot)
    return scenario


@golden_path(FORM, "refused_keiko")
async def refused_keiko(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    channel(scenario).denied = {"read_message_history"}
    await asks_to_clear(scenario, deps.bot)
    return scenario
