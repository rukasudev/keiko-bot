"""Block words: the one card (the words, the response, the allowed channels and
roles), a word refused in its modal, the review, the setup refused without Manage
Server or with a full AutoMod, an edit from the panel, and the lifecycle."""

from tests.behavioral.flows.block_words import (
    FORM,
    fill_the_automod,
    keiko_cannot_manage_the_server,
    open_card,
    seed,
    seed_paused,
    type_words,
)
from tests.behavioral.flows.common import abandon, back_to_intro, open_manager
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.behavioral.golden.paths.common import register_lifecycle

golden_book(FORM, rendered=("form.panel", "review"))


@golden_path(FORM, "setup_happy", locales=("pt-br", "en-us"))
async def setup_happy(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await type_words(
        scenario, "Nitro grátis, compre seguidores\nSPOILER, nitro grátis", locale
    )
    await scenario.select_option("prefix", target="match")
    await scenario.select_option("general", target="allowed_chats")
    await scenario.select_option("Moderator", target="allowed_roles")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_words_refused_and_recover")
async def setup_words_refused_and_recover(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await type_words(scenario, "spoiler, " + "a" * 59, locale)
    await type_words(scenario, "spoiler*", locale)
    await type_words(scenario, "spoiler, nitro grátis", locale)
    await scenario.click("done")
    return scenario


@golden_path(FORM, "setup_needs_words")
async def setup_needs_words(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.click("done")
    return scenario


@golden_path(FORM, "refused_setup_without_manage_server", locales=("pt-br", "en-us"))
async def refused_setup_without_manage_server(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    keiko_cannot_manage_the_server(scenario)
    return await scenario.start_command(FORM)


@golden_path(FORM, "refused_setup_with_a_full_automod", locales=("pt-br", "en-us"))
async def refused_setup_with_a_full_automod(scenario_factory, deps, locale):
    scenario = scenario_factory(locale=locale)
    await fill_the_automod(scenario)
    return await scenario.start_command(FORM)


@golden_path(FORM, "setup_back_to_intro")
async def setup_back_to_intro(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await type_words(scenario, "spoiler", locale)
    await back_to_intro(scenario)
    return scenario


@golden_path(FORM, "setup_abandoned")
async def setup_abandoned(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await type_words(scenario, "spoiler", locale)
    await abandon(scenario)
    return scenario


@golden_path(FORM, "manager_edit_words")
async def manager_edit_words(scenario_factory, deps, locale):
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await scenario.click("section:rule")
    await type_words(
        scenario, "nitro grátis, compre seguidores, spoiler, divulgação", locale
    )
    await scenario.select_option("anywhere", target="match")
    await scenario.click("done")
    return scenario


@golden_path(FORM, "refused_panel_without_manage_server")
async def refused_panel_without_manage_server(scenario_factory, deps, locale):
    seed(deps)
    scenario = scenario_factory(locale=locale)
    keiko_cannot_manage_the_server(scenario)
    return await scenario.start_command(FORM)


register_lifecycle(FORM, seed_enabled=seed, seed_paused=seed_paused)
