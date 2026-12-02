"""StreamElements commands: one step, the streamer, a card whose Edit opens its
validated modal. The streamer has its own Edit on the panel."""

from tests.behavioral.flows.common import abandon, back_to_intro, open_manager
from tests.behavioral.flows.stream_elements import (
    FORM,
    choose_streamer,
    known_streamers,
    seed,
    seed_paused,
    submit_streamer,
)
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.behavioral.golden.paths.common import register_lifecycle

golden_book(FORM, rendered=("commands.panel", "review.confirm"))


@golden_path(FORM, "setup_happy", locales=("pt-br", "en-us"))
async def setup_happy(scenario_factory, deps, locale):
    known_streamers(deps)
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    await choose_streamer(scenario, "shroud")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_validation_error_and_recover")
async def setup_validation_error_and_recover(scenario_factory, deps, locale):
    known_streamers(deps)
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    await submit_streamer(scenario, "naoexiste")
    await scenario.click("customize:streamer")
    await choose_streamer(scenario, "shroud")
    return scenario


@golden_path(FORM, "setup_back_to_intro")
async def setup_back_to_intro(scenario_factory, deps, locale):
    known_streamers(deps)
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    await submit_streamer(scenario, "shroud")
    await back_to_intro(scenario)
    return scenario


@golden_path(FORM, "setup_abandoned")
async def setup_abandoned(scenario_factory, deps, locale):
    known_streamers(deps)
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    await submit_streamer(scenario, "shroud")
    await abandon(scenario)
    return scenario


@golden_path(FORM, "manager_edit_one_step")
async def manager_edit_one_step(scenario_factory, deps, locale):
    known_streamers(deps)
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await scenario.click("section:streamer")
    await choose_streamer(scenario, "gaules")
    return scenario


register_lifecycle(FORM, seed_enabled=seed, seed_paused=seed_paused)
