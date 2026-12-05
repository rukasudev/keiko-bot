"""Auto roles: one card (roles for bots, roles for members and the roles by time in
the server with a card per rung), then, after Confirmar, on the setup's own message,
whether to give the join roles to who is already in the server and the question the
first rung asks, before that message turns into the activation.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.commands.roles import service
from tests.behavioral.flows.common import abandon, back_to_intro, open_manager
from tests.behavioral.flows.roles import (
    FORM,
    add_rung,
    choose_member_roles,
    finish_card,
    open_card,
    seed,
    seed_bot_roles_only,
    seed_paused,
)
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.behavioral.golden.paths.common import register_lifecycle
from tests.mocks.discord import create_guild, create_member

NOW = datetime(2026, 5, 12, 12, 0, tzinfo=timezone.utc)


golden_book(FORM, rendered=("form.panel", "review"))


@golden_path(FORM, "setup_happy", locales=("pt-br", "en-us"))
async def setup_happy(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await choose_member_roles(scenario)
    await scenario.select_option("Moderator", target="default_roles_bot")
    await finish_card(scenario)
    await scenario.confirm()
    await scenario.cancel()
    return scenario


@golden_path(FORM, "setup_gives_the_roles_now")
async def setup_gives_the_roles_now(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await choose_member_roles(scenario)
    await scenario.click("done")
    await scenario.confirm()
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_back_to_intro")
async def setup_back_to_intro(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("Member", target="default_roles")
    await back_to_intro(scenario)
    return scenario


@golden_path(FORM, "setup_abandoned")
async def setup_abandoned(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("Member", target="default_roles")
    await abandon(scenario)
    return scenario


@golden_path(FORM, "manager_edit_one_step")
async def manager_edit_one_step(scenario_factory, deps, locale):
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await scenario.click("section:default_roles_config/default_roles")
    await scenario.select_option("Moderator", target="default_roles")
    return scenario


@golden_path(FORM, "setup_with_a_rung", locales=("pt-br", "en-us"))
async def setup_with_a_rung(scenario_factory, deps, locale):
    guild = create_guild()
    create_member(guild, id=771, name="Veterana", joined_at=NOW - timedelta(days=10))
    with patch.object(service, "utc_now", lambda: NOW):
        scenario = await scenario_factory(locale=locale, guild=guild).start_command(
            FORM
        )
        await scenario.confirm()
        await choose_member_roles(scenario)
        await add_rung(scenario, 7, "Member")
        await finish_card(scenario)
        await scenario.confirm()
        await scenario.confirm()
        await scenario.confirm()
    return scenario


@golden_path(FORM, "manager_add_rung")
async def manager_add_rung(scenario_factory, deps, locale):
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await add_rung(scenario, 30, "Moderator", where="panel")
    return scenario


@golden_path(FORM, "manager_asks_for_member_roles")
async def manager_asks_for_member_roles(scenario_factory, deps, locale):
    scenario = await open_manager(
        scenario_factory, deps, locale, FORM, seed_bot_roles_only
    )
    await scenario.click("section:default_roles_config/default_roles_bot")
    await scenario.select_option("Moderator", target="default_roles_bot")
    await scenario.select_option("Member", target="default_roles")
    return scenario


register_lifecycle(FORM, seed_enabled=seed, seed_paused=seed_paused)
