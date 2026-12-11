"""The stories of a setup's screens: the frame, the intro, the card and its fields,
groups, lists and messages, the optionals page, the single choice and the text
steps, the review, the questions after it and the activation; and /setup's own card,
its pages, the server settings and the greeting; a member's refusal, /ajuda and
/convidar."""

from datetime import timedelta
from unittest.mock import patch

import discord

from app.commands.help.service import send_help, send_invite
from app.commands.roles import service as roles_service
from app.commands.setup.service import GreetingsView, open_setup_dashboard
from app.core.commands import setup_features
from app.core.utils import command_text, ml
from app.ui.embed import sent_files
from tests.behavioral.flows import birthdays, block_links, kick, reaction_roles, roles
from tests.behavioral.flows.common import seed_document
from tests.behavioral.flows.reaction_roles import admin_screen
from tests.behavioral.golden.paths.default_roles import NOW
from tests.behavioral.stories import golden, walk
from tests.helpers.components import button_beside
from tests.mocks.discord import create_guild, create_member

VETERAN_ID = 771
KICK_MESSAGES = {
    "pt-br": (
        "Corre que a {streamer} abriu live! {stream_link}",
        "A {streamer} está ao vivo na Kick: {stream_link}",
        "Live começando, vem dar um oi! {stream_link}",
    ),
    "en-us": (
        "Hurry, {streamer} just went live! {stream_link}",
        "{streamer} is live on Kick: {stream_link}",
        "The live is starting, come say hi! {stream_link}",
    ),
}
REPLY = {
    "pt-br": reaction_roles.REPLY,
    "en-us": "Congrats, {user}! You got the {role} role! 🐶",
}
LADDER = ((1, "weeks"), (1, "months"), (6, "months"), (1, "years"), (2, "years"))
LADDER_ROLES = {
    "pt-br": ("Novato", "Frequente", "Veterano Jr", "Lenda", "Fundador"),
    "en-us": ("Newcomer", "Regular", "Junior Veteran", "Legend", "Founder"),
}
LADDER_ROLE_ID = 220


@walk("setup_frame", "counted", birthdays.FORM)
async def setup_frame_counted(walk):
    scenario = await birthdays.open_setup(walk.factory, walk.locale)
    walk.shoot(scenario, "intro")
    await scenario.confirm()
    walk.shoot(scenario, "empty")
    await birthdays.complete_settings_card(scenario)
    walk.shoot(scenario, "filled")


golden(
    "setup_frame",
    "editing",
    birthdays.FORM,
    "manager_edit_one_step",
    "settings.editing",
)


@walk("setup_frame", "subtitled", block_links.FORM)
async def setup_frame_subtitled(walk):
    scenario = await block_links.open_card(walk.factory, walk.locale)
    walk.shoot(scenario, "block_all")
    await scenario.select_option("allow_all", target="mode")
    walk.shoot(scenario, "block_some")


golden("intro", "from_its_command", block_links.FORM, "setup_abandoned", "form")


async def _setup_card(walk):
    guild = create_guild()
    guild.me.guild_permissions = discord.Permissions.all()
    admin = create_member(guild, id=555, name="Admin")
    admin.guild_permissions = discord.Permissions.all()
    scenario = walk.scenario(guild=guild, user=admin)
    await scenario.run(open_setup_dashboard, "slash", name="/configurar")
    return scenario


async def _open_category(walk, scenario, category):
    name = ml(f"texts.categories.{category}", walk.locale)
    await scenario.click(button_beside(scenario.current_message, f"**{name}**"))


@walk("setup_dashboard", "first_page", "setup")
async def setup_dashboard_first_page(walk):
    scenario = await _setup_card(walk)
    walk.shoot(scenario)


@walk("setup_dashboard", "category", "setup")
async def setup_dashboard_category(walk):
    scenario = await _setup_card(walk)
    await _open_category(walk, scenario, "moderations")
    walk.shoot(scenario)


@walk("setup_dashboard", "paged", "setup")
async def setup_dashboard_paged(walk):
    scenario = await _setup_card(walk)
    await _open_category(walk, scenario, "notifications")
    walk.shoot(scenario, "first")
    await scenario.click(ml("buttons.next_page.label", walk.locale))
    walk.shoot(scenario, "last")


@walk("setup_dashboard", "settings", "setup")
async def setup_dashboard_settings(walk):
    scenario = await _setup_card(walk)
    settings = ml("setup.ui.cards.dashboard.rows.settings.title", walk.locale)
    await scenario.click(button_beside(scenario.current_message, settings))
    walk.shoot(scenario)


@walk("setup_dashboard", "permissions", "setup")
async def setup_dashboard_permissions(walk):
    scenario = await _setup_card(walk)
    await scenario.click(ml("buttons.permissions.label", walk.locale))
    walk.shoot(scenario)


@walk("setup_dashboard", "greeting", "setup")
async def setup_dashboard_greeting(walk):
    scenario = walk.scenario()
    greeting = GreetingsView(walk.locale)
    scenario.post(greeting, **sent_files(greeting.files))
    walk.shoot(scenario)


async def _from_setup(walk):
    scenario = await _setup_card(walk)
    await _open_category(walk, scenario, "moderations")
    spec = next(spec for spec in setup_features() if spec.key == walk.story.form)
    name = command_text(spec, "command.setup.label", walk.locale)
    await scenario.click(button_beside(scenario.current_message, name))
    return scenario


@walk("intro", "from_setup", roles.FORM)
async def intro_from_setup(walk):
    scenario = await _from_setup(walk)
    walk.shoot(scenario)


@walk("activation", "from_setup", roles.FORM)
async def activation_from_setup(walk):
    scenario = await _from_setup(walk)
    await scenario.confirm()
    await roles.done_with_member_roles(scenario)
    shown = scenario.current_message
    await scenario.confirm()
    await scenario.cancel()
    walk.shoot(scenario, "card")
    walk.shoot(scenario, "page", message=shown)


@walk("panel", "over_setup", roles.FORM)
async def panel_over_setup(walk):
    seed_document(walk.deps, roles.FORM, roles.ENABLED)
    scenario = await _from_setup(walk)
    walk.shoot(scenario)


golden("intro", "pictured", block_links.FORM, "setup_abandoned", "form")
golden("intro", "own_picture", birthdays.FORM, "setup_abandoned", "form")
golden("intro", "platform", kick.FORM, "setup_abandoned", "form")

golden("card", "single", birthdays.FORM, "setup_abandoned", "channel")
golden("card", "subtitled", block_links.FORM, "setup_abandoned", "link_settings")
golden("card", "with_optionals", block_links.FORM, "setup_back", "optionals")
golden("card", "required", kick.FORM, "setup_abandoned", "channel")
golden("card", "previewed", kick.FORM, "setup_back", "channel+modal_submit")
golden("card", "edited_by_field", roles.FORM, "setup_happy", "review+done@setup_happy")
golden(
    "card", "saves", block_links.FORM, "manager_edit_one_step", "link_settings.editing"
)

golden(
    "field",
    "value_select",
    birthdays.FORM,
    "setup_happy",
    "channel+timezone=America_Sao_Paulo",
)
golden(
    "field",
    "multi_select",
    block_links.FORM,
    "setup_back",
    "exceptions+allowed_links=youtube.com",
)
golden(
    "field",
    "channel_select",
    birthdays.FORM,
    "setup_abandoned",
    "channel+channel=general",
)
golden(
    "field",
    "selects",
    roles.FORM,
    "setup_abandoned",
    "roles_for_members+default_roles=Member",
)
golden(
    "field",
    "user_select",
    birthdays.FORM,
    "manager_add_item",
    "birthday_member_config.editing+user=Amiga",
)
golden(
    "field",
    "modal_input",
    birthdays.FORM,
    "manager_add_item",
    "birthday_member_config.editing+modal_submit",
)
golden(
    "field",
    "title_content",
    birthdays.FORM,
    "manager_edit_one_step",
    "settings.editing",
)
golden(
    "field",
    "file_upload",
    "welcome_messages",
    "setup_custom_image",
    empty="channel+welcome_design=custom_only",
    sent="channel+modal_submit@setup_custom_image",
)
golden(
    "field",
    "default_or_custom",
    kick.FORM,
    "setup_happy",
    default="channel+channel=general",
    custom="channel+back@setup_happy",
)
golden(
    "field",
    "one_typed_value",
    block_links.FORM,
    "manager_edit_one_step",
    "link_settings.editing+modal_submit",
)
golden("field", "member_picture", birthdays.FORM, "manager_search", "screen.date+Amiga")

golden("group", "on_card", roles.FORM, "setup_abandoned", "roles_for_members")
golden(
    "group",
    "collapsed",
    roles.FORM,
    "setup_with_a_rung",
    card="roles_for_members+back@setup_with_a_rung",
    screen="screen+done@setup_with_a_rung",
)
golden(
    "group",
    "opens_a_screen",
    roles.FORM,
    "manager_add_rung",
    panel="form.panel",
    screen="roles_by_time.screen",
)
golden("group", "beside_a_heading", birthdays.FORM, "manager_add_item", "form.panel")
golden("group", "plain_lines", birthdays.FORM, "manager_add_item", "form.panel")

golden(
    "list",
    "bullets",
    block_links.FORM,
    "setup_custom_links",
    "link_settings+done@setup_custom_links",
)
golden("list", "blocks", kick.FORM, "manager_add_item", "form.streamers_panel")
golden("list", "searched", birthdays.FORM, "manager_add_item", "form.panel")


@walk("list", "collapsed", roles.FORM)
async def list_collapsed(walk):
    guild = roles.server_where_keiko_gives_every_role()
    roles.add_roles(guild, LADDER_ROLES[walk.locale], LADDER_ROLE_ID)
    with patch.object(roles_service, "utc_now", lambda: NOW):
        scenario = await walk.open(guild=guild)
        await scenario.confirm()
        await roles.choose_member_roles(scenario)
        await scenario.click(roles.LADDER_SCREENS["setup"])
        walk.shoot(scenario, "empty")
        for index, (amount, unit) in enumerate(LADDER):
            await scenario.click("add:role_ladder")
            await roles.submit_time(scenario, amount, unit)
            await scenario.select_option(
                LADDER_ROLES[walk.locale][index], target="role"
            )
            await scenario.click("done")
            if index in (0, 1):
                walk.shoot(scenario, ("one", "two")[index])
        walk.shoot(scenario, "full")


async def _kick_card(walk):
    kick.known_streamers(walk.deps)
    scenario = await walk.open()
    await scenario.confirm()
    await kick.pick_channel(scenario)
    await kick.submit_streamer(scenario, "xqcow")
    return scenario


async def _write(scenario, entry, text):
    await scenario.click(f"customize:messages${entry}")
    await scenario.submit_modal({scenario.pending_modal_fields()[0]: text})


@walk("messages", "several", kick.FORM)
async def messages_several(walk):
    texts = KICK_MESSAGES[walk.locale]
    scenario = await _kick_card(walk)
    walk.shoot(scenario, "default")
    await scenario.select_option("custom", target="notification_messages_mode")
    await scenario.click("customize:messages")
    walk.shoot(scenario, "screen_empty")
    await scenario.click("customize:messages$0")
    walk.shoot_modal(scenario, "modal")
    await scenario.submit_modal({scenario.pending_modal_fields()[0]: texts[0]})
    walk.shoot(scenario, "screen_one")
    await scenario.click("back")
    walk.shoot(scenario, "card_one")
    await scenario.click("customize:messages")
    await _write(scenario, 1, texts[1])
    walk.shoot(scenario, "screen_two")
    await _write(scenario, 2, texts[2])
    walk.shoot(scenario, "screen_full")
    await scenario.click("back")
    walk.shoot(scenario, "card_three")


@walk("messages", "one", reaction_roles.FORM)
async def messages_one(walk):
    scenario = await reaction_roles.open_card(walk.factory, walk.deps, walk.locale)
    await reaction_roles.pick_channel(scenario)
    await reaction_roles.pick_roles(scenario)
    await reaction_roles.pick_reply(scenario, "custom")
    await scenario.click("customize:reply")
    [label] = scenario.pending_modal_fields()
    await scenario.submit_modal({label: REPLY[walk.locale]})
    walk.shoot(scenario, message=admin_screen(scenario))


golden(
    "messages",
    "with_parts",
    "welcome_messages",
    "setup_custom_image",
    screen="screen",
    typed="screen+modal_submit",
)


@walk("messages", "none_offered", reaction_roles.FORM)
async def messages_none_offered(walk):
    scenario = await reaction_roles.open_card(walk.factory, walk.deps, walk.locale)
    await reaction_roles.pick_channel(scenario)
    await reaction_roles.pick_roles(scenario)
    walk.shoot(scenario, "default", message=admin_screen(scenario))
    await reaction_roles.pick_reply(scenario, "none")
    walk.shoot(scenario, "none", message=admin_screen(scenario))


golden(
    "design_gallery",
    "on_card",
    "welcome_messages",
    "setup_back",
    "channel+welcome_design=custom_blur",
)
golden(
    "design_gallery",
    "gallery",
    "welcome_messages",
    "manager_edit_design",
    "design.editing",
)

golden(
    "looked_up_picture",
    "pictured",
    "notifications_twitch",
    "setup_back",
    "channel+modal_submit@setup_back",
)
golden(
    "looked_up_picture",
    "unknown",
    kick.FORM,
    "setup_back",
    "channel+modal_submit@setup_back",
)
golden(
    "looked_up_picture",
    "on_review_and_panel",
    "notifications_twitch",
    "manager_add_item",
    "form.streamers_panel",
)


@walk("optionals_page", "held", block_links.FORM)
async def optionals_page_held(walk):
    scenario = await block_links.open_optionals(walk.factory, walk.locale)
    walk.shoot(scenario, "empty")
    await scenario.click(block_links.EXCEPTIONS)
    await scenario.select_option("general", target="allowed_chats")
    await scenario.select_option(["youtube.com"], target="allowed_links")
    await scenario.go_back()
    walk.shoot(scenario, "filled")


golden(
    "optionals_page",
    "edited",
    block_links.FORM,
    "manager_edit_one_step",
    "link_settings.editing",
)

golden(
    "single_choice",
    "chosen",
    block_links.FORM,
    "setup_custom_links",
    "match_type+option:_Todos_os_links_desse_site",
)
golden(
    "single_choice", "blocks", block_links.FORM, "setup_custom_links", "match_type+done"
)

golden(
    "value_texts",
    "one_modal",
    reaction_roles.FORM,
    "setup_reactions_with_their_emojis",
    card="channel+roles=Gamer,Artista",
    typed="channel+modal_submit@setup_reactions_with_their_emojis",
)
golden(
    "value_texts",
    "refused",
    reaction_roles.FORM,
    "setup_reactions_with_their_emojis",
    "emoji_not_found",
)
golden(
    "value_texts",
    "on_review_and_panel",
    reaction_roles.FORM,
    "setup_reactions_with_their_emojis",
    "review+done@setup_reactions_with_their_emojis#2",
)


@walk("value_texts", "several_modals", reaction_roles.FORM)
async def value_texts_several_modals(walk):
    guild = reaction_roles.menu_server()
    reaction_roles.more_roles(guild, "Roxo")
    scenario = await reaction_roles.open_card(
        walk.factory, walk.deps, walk.locale, guild=guild
    )
    await reaction_roles.pick_kind(scenario, "reactions")
    await reaction_roles.pick_roles(
        scenario, "Gamer", "Artista", "Leitor", "Azul", "Verde", "Roxo"
    )
    walk.shoot(scenario, "card")
    await scenario.click("customize:emojis$1")
    walk.shoot_modal(scenario, "second_modal")


@walk("text", "modal", block_links.FORM)
async def text_modal(walk):
    scenario = await block_links.open_optionals(walk.factory, walk.locale)
    await scenario.click(block_links.EXCEPTIONS)
    await scenario.click(block_links.CUSTOM_LINKS)
    walk.shoot(scenario, "card")
    await scenario.click("customize:link")
    walk.shoot_modal(scenario, "modal")


golden(
    "text",
    "pictured",
    "stream_elements_commands",
    "setup_abandoned",
    "streamer.card+modal_submit@setup_abandoned",
)
golden(
    "text",
    "checked",
    block_links.FORM,
    "setup_validation_error_and_recover",
    refused="link_not_recognized",
    fixed="link.card+modal_submit@setup_validation_error_and_recover",
)

golden("review", "standard", birthdays.FORM, "setup_happy", "review")
golden(
    "review", "described", "stream_elements_commands", "setup_happy", "review.confirm"
)
golden(
    "review", "looked_up", "stream_elements_commands", "setup_happy", "review.confirm"
)
golden("review", "closing_note", birthdays.FORM, "setup_happy", "review")
golden("review", "previewed", birthdays.FORM, "setup_happy", "review")

golden("follow_up", "counted", roles.FORM, "setup_happy", "give_now")


def _veterans(walk, count):
    guild = roles.server_where_keiko_gives_every_role()
    for index in range(count):
        create_member(
            guild,
            id=VETERAN_ID + index,
            name=f"Veterana {index + 1}",
            joined_at=NOW - timedelta(days=10 + index),
        )
    walk.deps.bot.get_guild = lambda guild_id: guild
    return guild


async def _ladder_question(walk, guild):
    scenario = await walk.open(guild=guild)
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Member")
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.confirm()
    return scenario


@walk("follow_up", "see_all", roles.FORM)
async def follow_up_see_all(walk):
    guild = _veterans(walk, 7)
    with patch.object(roles_service, "utc_now", lambda: NOW):
        scenario = await _ladder_question(walk, guild)
        walk.shoot(scenario)


@walk("question", "with_note", roles.FORM)
async def question_with_note(walk):
    await follow_up_see_all(walk)


@walk("follow_up", "unanswered", roles.FORM)
async def follow_up_unanswered(walk):
    scenario = await roles.open_card(walk.factory, walk.locale)
    await roles.done_with_member_roles(scenario)
    await scenario.confirm()
    walk.shoot(scenario, "asked")
    await scenario.expire()
    walk.shoot(scenario, "unanswered")


golden("activation", "plain", birthdays.FORM, "setup_happy", "enabled")
golden(
    "activation",
    "with_jobs",
    roles.FORM,
    "setup_gives_the_roles_now",
    "enabled+continue",
)
golden("activation", "disabled", birthdays.FORM, "manager_disable", "disabled")


@walk("activation", "job_failed", roles.FORM)
async def activation_job_failed(walk):
    guild = _veterans(walk, 1)
    with patch.object(roles_service, "utc_now", lambda: NOW):
        scenario = await _ladder_question(walk, guild)
        shown = scenario.current_message
        saved = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
        seed_document(walk.deps, roles.FORM, {**saved, "enabled": False})
        await scenario.confirm()
        await scenario.finish()
    walk.shoot(scenario, message=shown)


def _someone(walk, permissions):
    guild = create_guild()
    guild.me.guild_permissions = discord.Permissions.all()
    member = create_member(guild, id=556, name="Someone")
    member.guild_permissions = permissions
    return walk.scenario(guild=guild, user=member)


@walk("refusal", "member", "setup")
async def refusal_member(walk):
    scenario = _someone(walk, discord.Permissions.none())
    await scenario.run(open_setup_dashboard, "slash", "block_links", name="/configurar")
    walk.shoot(scenario)


@walk("help", "admin", "help")
async def help_admin(walk):
    scenario = _someone(walk, discord.Permissions(administrator=True))
    await scenario.run(send_help, name="/ajuda")
    walk.shoot(scenario)


@walk("help", "member", "help")
async def help_member(walk):
    scenario = _someone(walk, discord.Permissions.none())
    await scenario.run(send_help, name="/ajuda")
    walk.shoot(scenario)


@walk("invite", "posted", "help")
async def invite_posted(walk):
    scenario = _someone(walk, discord.Permissions.none())
    await scenario.run(send_invite, name="/convidar")
    walk.shoot(scenario)
