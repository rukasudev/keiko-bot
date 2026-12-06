"""A value Keiko refuses is refused where it is entered (code-style rule 31): for every
list that names a `unique.key`, entering on the card that adds an item a value the
list already holds is refused at once, on that card, never after Confirmar on the
panel.

Guaranteed, over every form whose list has a unique key: the value is refused as it
is entered, told once on a plain line under the card, and the card stays on screen
with what the admin set before; every such list has its way in here, so a new one
cannot skip the rule.
"""

import pytest

from app.forms.features import feature_for, feature_keys
from app.forms.form.form_yaml import registry
from tests.behavioral.flows import (
    birthdays,
    block_links,
    kick,
    levels,
    roles,
    twitch,
    youtube,
    youtube_live,
)
from tests.behavioral.flows.common import open_manager
from tests.helpers.components import card_texts

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("form_engine")]

LOCALE = "pt-br"


def _first(document, key):
    return document["notifications"]["values"][0][key]["value"]


async def _notice(scenario_factory, deps, flow, key, enter):
    scenario = await open_manager(scenario_factory, deps, LOCALE, flow.FORM, flow.seed)
    await scenario.click("add")
    await flow.pick_channel(scenario)
    return scenario, lambda: enter(scenario, _first(flow.ENABLED, key))


async def _twitch(scenario_factory, deps):
    return await _notice(
        scenario_factory, deps, twitch, "streamer", twitch.submit_streamer
    )


async def _kick(scenario_factory, deps):
    return await _notice(scenario_factory, deps, kick, "streamer", kick.submit_streamer)


async def _youtube(scenario_factory, deps):
    return await _notice(
        scenario_factory, deps, youtube, "youtuber", youtube.submit_youtuber
    )


async def _youtube_live(scenario_factory, deps):
    return await _notice(
        scenario_factory, deps, youtube_live, "youtuber", youtube_live.submit_youtuber
    )


async def _birthdays(scenario_factory, deps):
    scenario = await birthdays.open_manager(scenario_factory, deps, LOCALE)
    await scenario.click("add")
    return scenario, lambda: scenario.select_option("Tester", target="user")


async def _block_links(scenario_factory, deps):
    scenario = await open_manager(
        scenario_factory, deps, LOCALE, block_links.FORM, block_links.seed
    )
    await scenario.click("add")
    link = block_links.ENABLED["custom_links"]["values"][0]["link"]["value"]
    return scenario, lambda: block_links.type_link(scenario, link, LOCALE)


async def _roles(scenario_factory, deps):
    scenario = await open_manager(
        scenario_factory, deps, LOCALE, roles.FORM, roles.seed_ladder_only
    )
    await scenario.click(roles.LADDER_SCREENS["panel"])
    await scenario.click("add:role_ladder")
    return scenario, lambda: roles.submit_time(scenario, 7, "days")


async def _levels(scenario_factory, deps):
    scenario = await open_manager(
        scenario_factory,
        deps,
        LOCALE,
        levels.FORM,
        lambda deps: levels.seed_rungs(deps, (5, "201")),
    )
    await scenario.click(levels.LADDER_SCREENS["panel"])
    await scenario.click("add:level_roles")
    return scenario, lambda: scenario.select_option("5", target="level")


WAYS_IN = {
    birthdays.FORM: _birthdays,
    block_links.FORM: _block_links,
    kick.FORM: _kick,
    levels.FORM: _levels,
    roles.FORM: _roles,
    twitch.FORM: _twitch,
    youtube.FORM: _youtube,
    youtube_live.FORM: _youtube_live,
}
"""How an admin reaches the card that adds an item to each list keyed by `unique`,
and enters there the value its seeded document already holds."""


def _unique_lists():
    return sorted(
        key
        for key in feature_keys()
        if registry.get(key).composition is not None
        and registry.get(key).composition.items.unique_key()
        and feature_for(key) is not None
    )


def test_every_list_with_a_unique_key_has_its_way_in_here():
    assert _unique_lists() == sorted(WAYS_IN)


@pytest.mark.parametrize("form", sorted(WAYS_IN))
async def test_a_value_the_list_holds_is_refused_on_the_card_it_is_entered_on(
    form, scenario_factory, deps
):
    scenario, enter = await WAYS_IN[form](scenario_factory, deps)
    card = scenario.current_message
    title = card_texts(card.view)[0]
    start = len(scenario.outputs)

    await enter()

    told = [
        event
        for event in scenario.outputs[start:]
        if event.get("actor") == "bot" and event.get("content")
    ]
    assert len(told) == 1 and "embed" not in told[0], scenario.transcript
    assert not card.deleted, "the card the value was entered on stays"
    assert card_texts(card.view)[0] == title, "the card was not left for another screen"
