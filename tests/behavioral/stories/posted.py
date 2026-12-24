"""The stories of what Keiko posts in a server's channels and answers outside the
forms: the live notices, the role menus, the level up, the profile, the ranking, the
filters of /limpar and the rooms of /tela."""

from tests.behavioral.flows import (
    clear_messages,
    kick,
    levels,
    reaction_roles,
    screen_share,
    youtube,
)
from tests.behavioral.flows.common import open_manager
from tests.behavioral.flows.roles import server_where_keiko_gives_every_role
from tests.behavioral.stories import golden, walk


@walk("live_notice", "live", kick.FORM)
async def live_notice_live(walk):
    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, kick.FORM, kick.seed
    )
    await scenario.click("aside:preview:notifications$0")
    walk.shoot(scenario)


@walk("live_notice", "video", youtube.FORM)
async def live_notice_video(walk):
    scenario = await open_manager(
        walk.factory, walk.deps, walk.locale, youtube.FORM, youtube.seed
    )
    await scenario.click("aside:preview:notifications$0")
    walk.shoot(scenario)


@walk("role_menu", "plain", reaction_roles.FORM)
async def role_menu_plain(walk):
    scenario = await reaction_roles.open_card(walk.factory, walk.deps, walk.locale)
    await reaction_roles.pick_channel(scenario)
    await reaction_roles.pick_roles(scenario)
    await reaction_roles.pick_picture(scenario, "none")
    await scenario.click("done")
    await scenario.confirm()
    [menu] = reaction_roles.posted(scenario)
    walk.shoot(scenario, message=menu)


golden(
    "role_menu", "pictured", reaction_roles.FORM, "manager_edit_one_step", "pick_roles"
)
golden(
    "role_menu",
    "select",
    reaction_roles.FORM,
    "member_picks_roles_on_their_select",
    "defaults",
)
golden(
    "role_menu",
    "reactions",
    reaction_roles.FORM,
    "setup_reactions_with_their_emojis",
    "defaults+continue",
)
golden(
    "role_menu",
    "only_one",
    reaction_roles.FORM,
    "setup_only_one_with_its_own_message",
    "only_one.pick_roles",
)
golden(
    "role_menu",
    "reply",
    reaction_roles.FORM,
    "member_picks_roles_on_their_select",
    "announcement.picker",
)
golden(
    "role_menu", "refused", reaction_roles.FORM, "member_refused_while_paused", "paused"
)
golden("profile_card", "own", levels.FORM, "member_profile", "profile.info")
golden(
    "profile_card",
    "shown",
    levels.FORM,
    "member_profile_named",
    "profile.counting_since+command",
)
golden("ranking", "all_time", levels.FORM, "member_ranking", "ranking+command")
golden(
    "ranking",
    "period",
    levels.FORM,
    "member_ranking_week",
    "ranking+command@member_ranking_week#2",
)
golden("question", "dangerous", levels.FORM, "manager_reset", "reset_confirm")
golden("filters", "defaults", clear_messages.FORM, "clear_and_history", "filters")
golden(
    "filters",
    "nothing_found",
    clear_messages.FORM,
    "nothing_found",
    "filters+clear_messages:done",
)
golden("filters", "by_period", clear_messages.FORM, "this_week", "filters+week")
golden(
    "screen_room",
    "live",
    screen_share.FORM,
    "reports_until_the_end",
    "room+screen_share:start@reports_until_the_end#2",
)
golden(
    "screen_room",
    "invite",
    screen_share.FORM,
    "owner_lets_a_member_in",
    "room+screen_share:confirm",
)
golden(
    "screen_room",
    "over",
    screen_share.FORM,
    "reports_until_the_end",
    "room+screen_share:start@reports_until_the_end#3",
)
golden("screen_room", "start", screen_share.FORM, "second_room_asks_first", "owner")
golden(
    "screen_room",
    "owner",
    screen_share.FORM,
    "second_room_asks_first",
    "owner+screen_share:start",
)
golden(
    "screen_room",
    "settings",
    screen_share.FORM,
    "open_configure_and_end",
    "settings+Editar@open_configure_and_end",
)
golden("screen_room", "limit", screen_share.FORM, "day_used_up", "limit")
golden("screen_room", "link", screen_share.FORM, "link_and_own_link", "link")
golden("screen_room", "guest", screen_share.FORM, "link_and_own_link", "guest")


@walk("screen_room", "waiting", screen_share.FORM)
async def screen_room_waiting(walk):
    scenario = await screen_share.room_scenario(walk.factory, walk.deps, walk.locale)
    with screen_share.steady():
        await screen_share.opens_a_room(scenario, walk.deps.bot, "pipoca")
    walk.shoot(scenario, message=screen_share.invite(scenario))


@walk("level_up", "at_once", levels.FORM)
async def level_up_at_once(walk):
    guild = server_where_keiko_gives_every_role()
    scenario = await levels.open_optional(walk.factory, walk.locale, guild=guild)
    await levels.add_rung(scenario, 5, "Member")
    await scenario.click("done")
    await scenario.click("preview")
    walk.shoot(scenario)
