"""The stories of what Keiko posts in a server's channels, outside the forms: the
live notices and the role menus."""
from tests.behavioral.flows import kick, reaction_roles, youtube
from tests.behavioral.flows.common import open_manager
from tests.behavioral.stories import golden, walk


@walk("live_notice", "live", kick.FORM)
async def live_notice_live(walk):
    scenario = await open_manager(walk.factory, walk.deps, walk.locale, kick.FORM,
                                  kick.seed)
    await scenario.click("aside:preview:notifications$0")
    walk.shoot(scenario)


@walk("live_notice", "video", youtube.FORM)
async def live_notice_video(walk):
    scenario = await open_manager(walk.factory, walk.deps, walk.locale, youtube.FORM,
                                  youtube.seed)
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


golden("role_menu", "pictured", reaction_roles.FORM, "manager_edit_one_step",
       "pick_roles")
golden("role_menu", "select", reaction_roles.FORM, "member_picks_roles_on_their_select",
       "defaults")
golden("role_menu", "reactions", reaction_roles.FORM,
       "setup_reactions_with_their_emojis", "defaults+continue")
golden("role_menu", "only_one", reaction_roles.FORM,
       "setup_only_one_with_its_own_message", "only_one.pick_roles")
golden("role_menu", "reply", reaction_roles.FORM, "member_picks_roles_on_their_select",
       "announcement.picker")
golden("role_menu", "refused", reaction_roles.FORM, "member_refused_while_paused",
       "paused")
