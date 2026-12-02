"""Reaction roles: a list of up to three menus, each set up on one card (channel,
kind, message already filled, mode, roles, the emoji of each role of a menu of
reactions) and posted in its channel, and what a member sees on a posted menu of each
kind (their own select, a reaction): the menu's message to them, or the reason it was
refused.
"""
from tests.behavioral.flows.common import abandon, back_to_intro, seed_document
from tests.behavioral.flows.reaction_roles import (
    COLOURS_MENU,
    FORM,
    GAMES_MENU,
    PAUSED,
    add_menu,
    choose_emojis,
    edit_menu,
    menu_scenario,
    open_card,
    open_menu,
    open_panel,
    open_picker,
    pick_channel,
    pick_kind,
    pick_my_roles,
    pick_only_one,
    pick_roles,
    posted,
    react_role,
    seed,
    seed_paused,
    server_emoji,
    set_up_menu,
    type_message,
    unreact_role,
)
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.behavioral.golden.paths.common import register_lifecycle

golden_book(FORM, rendered=("form.panel", "review"))


@golden_path(FORM, "setup_happy", locales=("pt-br", "en-us"))
async def setup_happy(scenario_factory, deps, locale):
    return await set_up_menu(scenario_factory, deps, locale, channel_name="general")


@golden_path(FORM, "setup_only_one_with_its_own_message")
async def setup_only_one_with_its_own_message(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, deps, locale)
    await pick_channel(scenario, "cores")
    await type_message(scenario, "🎨 Escolha sua cor", "Uma cor por membro!")
    await pick_only_one(scenario)
    await pick_roles(scenario, "Azul", "Verde")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_back_to_intro")
async def setup_back_to_intro(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, deps, locale)
    await pick_channel(scenario)
    await back_to_intro(scenario)
    return scenario


@golden_path(FORM, "setup_abandoned")
async def setup_abandoned(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, deps, locale)
    await pick_channel(scenario)
    await abandon(scenario)
    return scenario


@golden_path(FORM, "setup_reactions_with_their_emojis", locales=("pt-br", "en-us"))
async def setup_reactions_with_their_emojis(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, deps, locale)
    server_emoji(scenario, "valorant")
    await pick_channel(scenario)
    await pick_kind(scenario, "reactions")
    await pick_roles(scenario, "Gamer", "Artista")
    await choose_emojis(scenario, {"Gamer": "🎮", "Artista": ":nada:"})
    await choose_emojis(scenario, {"Gamer": "🎮", "Artista": "valorant"})
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "member_picks_roles_on_their_select", locales=("pt-br", "en-us"))
async def member_picks_roles_on_their_select(scenario_factory, deps, locale):
    scenario = await set_up_menu(scenario_factory, deps, locale)
    [menu] = posted(scenario)
    await open_picker(scenario, menu)
    await pick_my_roles(scenario, "Gamer", "Artista")
    await pick_my_roles(scenario, "Artista")
    return scenario


@golden_path(FORM, "member_reacts_on_a_menu_of_only_one")
async def member_reacts_on_a_menu_of_only_one(scenario_factory, deps, locale):
    scenario = await set_up_menu(
        scenario_factory, deps, locale, kind="reactions", only_one=True
    )
    [menu] = posted(scenario)
    await react_role(scenario, menu, "Gamer")
    await react_role(scenario, menu, "Artista")
    await unreact_role(scenario, menu, "Artista")
    return scenario


@golden_path(FORM, "member_refused_while_paused", locales=("pt-br", "en-us"))
async def member_refused_while_paused(scenario_factory, deps, locale):
    seed_document(deps, FORM, PAUSED)
    scenario = menu_scenario(scenario_factory, locale)
    await open_menu(scenario, COLOURS_MENU)
    return scenario


@golden_path(FORM, "manager_edit_one_step")
async def manager_edit_one_step(scenario_factory, deps, locale):
    scenario = await open_panel(scenario_factory, deps, locale)
    await edit_menu(scenario, 0)
    await type_message(scenario, "🎮 Jogos", "Escolha seus jogos!")
    await scenario.click("done")
    return scenario


@golden_path(FORM, "manager_add_item")
async def manager_add_item(scenario_factory, deps, locale):
    scenario = await open_panel(scenario_factory, deps, locale)
    await add_menu(scenario, "cargos", ("Leitor",))
    return scenario


@golden_path(FORM, "manager_remove_item")
async def manager_remove_item(scenario_factory, deps, locale):
    scenario = await open_panel(scenario_factory, deps, locale)
    await scenario.click("remove_this:menus$1")
    await scenario.click("remove_items")
    return scenario


register_lifecycle(FORM, seed_enabled=seed, seed_paused=seed_paused)
