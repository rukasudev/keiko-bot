"""The stories of what a feature already set up shows: its panel and the pickers it
opens, the Disable and Remove dialogs, the history, the questions an operation
asks, the notices beside a screen, and how a screen expires or refuses."""

from types import SimpleNamespace

from app.commands.birthdays.cog import Birthday
from app.commands.birthdays.service import save_birthday_config
from app.core.errors import Errors
from app.core.servers import set_feature_enabled
from app.core.utils import ml
from app.data import data
from tests.behavioral.flows import birthdays, block_links, kick, reaction_roles, roles
from tests.behavioral.flows.common import (
    GUILD_ID,
    open_manager,
    seed_history,
    two_panels,
)
from tests.behavioral.stories import golden, walk
from tests.generators.birthdays import saved_birthday

HISTORY = (
    "enabled",
    "edited",
    "paused",
    "unpaused",
    "edited",
    "edited",
    "paused",
    "unpaused",
    "edited",
    "edited",
    "edited",
    "edited",
)

golden("panel", "active", block_links.FORM, "manager_add_item", "form.panel")
golden("panel", "paused", block_links.FORM, "manager_pause", "form.panel+pause")
golden("panel", "with_actions", roles.FORM, "manager_add_rung", "form.panel")
golden(
    "panel",
    "paged",
    birthdays.FORM,
    "manager_month_pages",
    first="form.panel+start_command",
    next="form.panel+page:1",
)
golden("panel", "searched", birthdays.FORM, "manager_add_item", "form.panel")
golden(
    "panel",
    "saved",
    block_links.FORM,
    "manager_edit_one_step",
    "form.panel+done@manager_edit_one_step",
)

golden(
    "picker",
    "part_edit",
    roles.FORM,
    "manager_edit_one_step",
    "roles_for_members.editing",
)
golden("picker", "which_one", block_links.FORM, "manager_remove_item", "form+remove")


golden(
    "member_picker",
    "find",
    birthdays.FORM,
    "manager_search",
    pick="search_member",
    found="screen.date+Amiga",
)


@walk("dialog_delete", "active", birthdays.FORM)
async def dialog_delete_active(walk):
    panel = await birthdays.open_manager(walk.factory, walk.deps, walk.locale)
    walk.shoot(panel, "panel")
    await panel.click("disable")
    walk.shoot(panel, "question")
    await panel.click("back")
    walk.shoot(panel, "after_back")
    await panel.click("disable")
    shown = panel.current_message
    await panel.click("pause")
    walk.shoot(panel, "after_pause", message=shown)
    walk.shoot(panel, "pause_notice")


@walk("dialog_delete", "paused", birthdays.FORM)
async def dialog_delete_paused(walk):
    await birthdays.seed_config(walk.deps, enabled=False)
    panel = await walk.scenario(guild=birthdays.birthday_guild()).start_command(
        birthdays.FORM
    )
    await panel.click("disable")
    walk.shoot(panel, "question")
    await panel.click("delete_all")
    walk.shoot(panel, "after_delete")


golden("dialog_remove", "one", block_links.FORM, "manager_remove_item", "remove")
golden(
    "dialog_remove",
    "many",
    block_links.FORM,
    "manager_remove_several",
    "remove+custom_links$0,custom_links$1",
)


@walk("dialog_remove", "last", kick.FORM)
async def dialog_remove_last(walk):
    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, kick.FORM, kick.seed
    )
    await scenario.click("remove_this:notifications$0")
    walk.shoot(scenario)


golden("records", "one_page", block_links.FORM, "manager_history", "changes.history")


@walk("records", "paged", block_links.FORM)
async def records_paged(walk):
    def seed(deps):
        block_links.seed(deps)
        seed_history(deps, block_links.FORM, *HISTORY)

    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, block_links.FORM, seed
    )
    await scenario.click("history")
    walk.shoot(scenario, "first")
    await scenario.click(ml("buttons.next_page.label", walk.locale))
    walk.shoot(scenario, "next")


@walk("records", "empty", block_links.FORM)
async def records_empty(walk):
    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, block_links.FORM, block_links.seed
    )
    await scenario.click("history")
    walk.shoot(scenario)


golden("question", "answered", roles.FORM, "setup_happy", "give_now")


@walk("question", "progress", roles.FORM)
async def question_progress(walk):
    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, roles.FORM, roles.seed
    )
    await scenario.click("aside:sync")
    walk.shoot(scenario, "question")
    await scenario.confirm()
    walk.shoot(scenario, "outcome")


golden("notice", "state_change", block_links.FORM, "manager_pause", "paused")


@walk("notice", "refused_roles", reaction_roles.FORM)
async def notice_refused_roles(walk):
    scenario = await reaction_roles.open_card(walk.factory, walk.deps, walk.locale)
    await reaction_roles.pick_channel(scenario)
    await reaction_roles.pick_roles(scenario, "Gamer", "Admin")
    walk.shoot(scenario)


@walk("expired", "expired", birthdays.FORM)
async def expired_expired(walk):
    scenario = await birthdays.open_setup(walk.factory, walk.locale)
    await scenario.confirm()
    await scenario.expire()
    walk.shoot(scenario)


@walk("expired", "closed", block_links.FORM)
async def expired_closed(walk):
    block_links.seed(walk.deps)
    first, second = await two_panels(walk.factory, block_links.FORM, walk.locale)
    await second.click("disable")
    await second.click("delete_all")
    await first.click("pause")
    walk.shoot(first)


golden(
    "error_card",
    "beside_a_screen",
    kick.FORM,
    "setup_validation_error_and_recover",
    "streamer_not_found",
)


async def _a_setup_that_cannot_save(walk):
    scenario = await birthdays.open_setup(walk.factory, walk.locale)
    await scenario.confirm()
    await birthdays.complete_settings_card(scenario)

    async def refused(*_args, **_kwargs):
        raise RuntimeError("the database is down")

    for write in ("set_cog_state", "update_cog_if_unchanged", "update_cog_by_guild"):
        walk.monkeypatch.setattr(data().guild_cogs, write, refused)
    await scenario.confirm()
    return scenario


@walk("error_card", "ends_a_setup", birthdays.FORM)
async def error_card_ends_a_setup(walk):
    walk.shoot(await _a_setup_that_cannot_save(walk))


@walk("message_actions", "under_a_card", birthdays.FORM)
async def message_actions_under_a_card(walk):
    walk.shoot(await _a_setup_that_cannot_save(walk))


@walk("message_actions", "under_an_embed", roles.FORM)
async def message_actions_under_an_embed(walk):
    scenario = walk.scenario()
    errors = Errors(SimpleNamespace(config=SimpleNamespace(is_prod=lambda: False)))
    await errors.send_default_error_message(scenario.interaction())
    walk.shoot(scenario, message=scenario.live_messages[-1])


@walk("error_card", "warning", "notifications_twitch")
async def error_card_warning(walk):
    scenario = await walk.open()
    await scenario.confirm()
    await scenario.click("preview")
    walk.shoot(scenario)


@walk("refusal", "typed_again", block_links.FORM)
async def refusal_typed_again(walk):
    scenario = await block_links.open_optionals(walk.factory, walk.locale)
    await scenario.click(block_links.EXCEPTIONS)
    await scenario.click(block_links.CUSTOM_LINKS)
    await block_links.type_link(scenario, "isso nao e um link", walk.locale)
    walk.shoot(scenario, "refused")
    await scenario.click("customize:link")
    walk.shoot_modal(scenario, "modal")


@walk("refusal", "field", birthdays.FORM)
async def refusal_field(walk):
    scenario = await birthdays.open_setup(walk.factory, walk.locale)
    await scenario.confirm()
    await scenario.click("done")
    walk.shoot_said(scenario)
    panel = await birthdays.open_manager(walk.factory, walk.deps, walk.locale)
    await panel.click("add")
    await panel.select_option("Tester", target="user")
    walk.shoot_said(panel, "already_registered")


async def _member_birthday(walk, **settings):
    await save_birthday_config(GUILD_ID, "100", notification_time="08:00", **settings)
    await set_feature_enabled(GUILD_ID, birthdays.FORM, True)
    return walk.scenario(guild=birthdays.birthday_guild())


@walk("error_card", "refused_command", birthdays.FORM)
async def error_card_refused_command(walk):
    scenario = await _member_birthday(walk, self_registration=False)
    await scenario.run_command(Birthday.birthday_personal, SimpleNamespace(), 5, 12)
    walk.shoot(scenario)


@walk("question", "embed", birthdays.FORM)
async def question_embed(walk):
    scenario = await _member_birthday(walk)
    saved_birthday(GUILD_ID, "555", "03-12")
    await scenario.run_command(Birthday.birthday_personal, SimpleNamespace(), 5, 12)
    walk.shoot(scenario)
