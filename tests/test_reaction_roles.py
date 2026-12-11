"""Reaction roles: a member's select or reaction on a posted menu gives or takes its
roles and, where Discord lets Keiko answer, answers the member alone with the menu's
message; a menu of only one keeps one role; each refusal tells the member why; every
save keeps the posted menus as the panel shows them; and a menu of reactions wears the
emoji the admin chose for each role, or its number."""

import asyncio
import functools
from types import SimpleNamespace

import discord
import pytest

from app.constants import DiscordLimits, Emojis, ViewConstants
from app.core.tokens import templated
from tests.behavioral.flows import reaction_roles as flows
from tests.behavioral.flows.common import (
    UPLOADED_URL,
    dump_channel,
    panel_after_the_setup,
    seed_document,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.behavioral.harness.driver import FormScenario
from tests.helpers.components import card_texts
from tests.mocks.discord import MockEmoji, clicked_by, create_guild, create_member

pytestmark = pytest.mark.behavioral

REPLY = "reaction_roles.ui.texts.reply"


@pytest.fixture
def factory(deps):
    """Scenarios on a fresh mock server, with no form session left from another test."""

    def build(locale="pt-br", guild=None, user=None):
        guild = guild or create_guild()
        scenario = FormScenario(
            guild=guild,
            user=user or create_member(guild, id=555, name="Tester"),
            locale=locale,
            mongo=deps.mongo_client,
        )
        scenario.restart()
        return scenario

    return build


def held(member):
    return sorted(role.name for role in member.roles)


def give(scenario, *names):
    """The member already holds `names`, given outside the menu."""
    scenario.user.roles.extend(
        scenario.guild.get_role(flows.ROLES[name]) for name in names
    )


def last_error(scenario):
    """The title of the last error the member read."""
    return next(
        event["embed"]["title"]
        for event in reversed(scenario.outputs)
        if (event.get("embed") or {}).get("color") == 0xFF0000
    )


def answers_since(scenario, seen):
    """What Keiko sent the member since the event `seen`: each message's event."""
    return [
        event
        for event in scenario.outputs[seen:]
        if event.get("kind") in ("send", "followup_send")
    ]


async def _opening(scenario):
    [menu] = flows.posted(scenario)
    return lambda: flows.open_picker(scenario, menu)


async def _closing_on_nenhuma(scenario):
    await panel_after_the_setup(scenario)
    await flows.edit_menu(scenario)
    await flows.pick_reply(scenario, "none")
    await scenario.click("done")
    [menu] = flows.posted(scenario)
    await flows.open_picker(scenario, menu)
    return lambda: flows.pick_my_roles(scenario, "Gamer")


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(_opening, id="choose_my_roles"),
        pytest.param(
            _closing_on_nenhuma,
            id="closing_the_select_of_a_menu_whose_message_is_nenhuma",
        ),
    ],
)
async def test_a_click_is_answered_at_once_with_a_silent_deferred_update(
    factory, deps, arrange
):
    """Step 52 round 5 (v47): a click Keiko answers on another message, or with no
    message at all, must still answer Discord. Guaranteed: the click on Escolher meus
    cargos and the member's select closed on a menu whose message is Nenhuma get a
    silent deferred update before anything else they do, so the member never reads
    "Esta interação falhou", and no error is told (round 10: the member's select is
    what follows, sent or edited)."""
    scenario = await flows.set_up_menu(factory, deps)
    act = await arrange(scenario)
    seen = len(scenario.outputs)

    await act()
    answered = [event for event in scenario.outputs[seen:] if event["actor"] == "bot"]

    assert answered[0]["kind"] == "defer", answered
    assert answered[0]["ephemeral"] is False and answered[0]["thinking"] is False
    assert not [event for event in answered if event.get("embed")], "no error"


async def test_a_menu_of_only_one_swaps_the_role_and_an_empty_select_leaves_none(
    factory, deps
):
    """On a menu of only one, the role a member picks takes the menu's other role and
    no role outside the menu, and closing the select empty leaves them none."""
    scenario = await flows.set_up_menu(factory, deps, only_one=True)
    [menu] = flows.posted(scenario)
    give(scenario, "Artista", "Leitor")
    await flows.open_picker(scenario, menu)

    await flows.pick_my_roles(scenario, "Gamer")
    assert held(scenario.user) == ["Gamer", "Leitor"]

    await flows.pick_my_roles(scenario)
    assert held(scenario.user) == ["Leitor"]


def mention(scenario, name):
    return scenario.guild.get_role(flows.ROLES[name]).mention


def told(scenario, locale, role, *lines):
    """The menu's message to a member who just took `role`, then Keiko's `lines`."""
    written = copy_text("reaction_roles.ui.announcement.message", locale)
    given = {"user": scenario.user.mention, "role": mention(scenario, role)}
    return "\n".join([templated(written, given), *lines])


def _token_expired(scenario, deps, menu):
    menu_id = flows.buttons(menu)[0].custom_id.split(":")[1]
    kept = ViewConstants.REDIS_KEPT_REPLY.format(
        guild_id=scenario.guild.id, subject=menu_id, user_id=scenario.user.id
    )
    assert 0 < deps.redis_client.ttl(kept) <= ViewConstants.KEPT_REPLY_SECONDS
    assert ViewConstants.KEPT_REPLY_SECONDS < DiscordLimits.INTERACTION_TOKEN_SECONDS
    deps.redis_client.delete(kept)


def _edit_refused(scenario, _deps, _menu):
    scenario.discord_refuses("followup.edit_message", times=1)


@pytest.mark.parametrize(
    "lost",
    [
        pytest.param(_token_expired, id="the_first_clicks_token_ran_out"),
        pytest.param(_edit_refused, id="discord_refuses_the_edit"),
    ],
)
async def test_a_select_keiko_cannot_edit_any_more_is_sent_again(factory, deps, lost):
    """Keiko keeps the first select's token for less than the fifteen minutes Discord
    honours it; once it is gone, or when Discord refuses the edit, the next click on
    Escolher meus cargos sends a new select, and that select is the one the click
    after edits."""
    scenario = await flows.set_up_menu(factory, deps)
    [menu] = flows.posted(scenario)
    await flows.open_picker(scenario, menu)
    lost(scenario, deps, menu)

    await flows.open_picker(scenario, menu)
    await flows.open_picker(scenario, menu)

    first, second = flows.answers(scenario)
    opened = copy_text("reaction_roles.ui.texts.picker.open", "pt-br")
    assert first.content == second.content == opened
    assert first is not second


@pytest.mark.parametrize(("only_one", "says_it"), [(True, True), (False, False)])
async def test_a_menu_of_only_one_says_so_on_the_menu(factory, deps, only_one, says_it):
    """Lucas (step 52 round 8): a menu of only one role says so in one line, since a
    button cannot show one member's choice; a menu of several says nothing more."""
    scenario = await flows.set_up_menu(factory, deps, only_one=only_one)
    [menu] = flows.posted(scenario)

    line = copy_text("reaction_roles.ui.texts.only_one", "pt-br")
    assert any(line in text for text in card_texts(menu.view)) is says_it


def thumbnail_of(message):
    """The image beside a posted menu's title, None when it has none."""
    [card, *_rows] = message.view.children
    headers = [item for item in card.children if isinstance(item, discord.ui.Section)]
    return headers[0].accessory.media.url if headers else None


async def test_a_new_menu_shows_the_servers_picture_beside_its_title(factory, deps):
    """Lucas (step 52 round 9, t09): the image on the right of the menu's title is
    the server's picture unless the admin picks another."""
    scenario = await flows.set_up_menu(factory, deps)
    [menu] = flows.posted(scenario)

    assert thumbnail_of(menu) == scenario.guild.icon.url


async def test_a_menu_can_wear_an_uploaded_side_image_or_none(factory, deps):
    """Lucas (step 52 round 9, t09): "Personalizado" shows the image the admin
    uploaded, the welcome's upload and checks, and "Nenhuma" leaves the title alone."""
    dump_channel(deps)
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)

    await flows.edit_menu(scenario)
    await flows.pick_picture(scenario, "custom", upload="lado.png")
    await scenario.click("done")
    [menu] = flows.posted(scenario)
    assert thumbnail_of(menu) == UPLOADED_URL

    await flows.edit_menu(scenario)
    await flows.pick_picture(scenario, "none")
    await scenario.click("done")
    [menu] = flows.posted(scenario)
    assert thumbnail_of(menu) is None


def test_a_menu_saved_without_a_kind_a_side_image_or_emojis_reads_as_a_select():
    """A menu saved with no kind, no side image and no emoji per role (one of an
    earlier build, or of a kind that left, buttons) reads as a menu of a select with
    no image beside its title, each role wearing its number if it turns to
    reactions."""
    from app.commands.reaction_roles.service import menu_emojis, menu_of

    before = flows.menu(
        flows.GAMES_MENU,
        flows.CHANNELS["cargos"],
        [flows.ROLES["Gamer"], flows.ROLES["Artista"]],
        picture=None,
        kind=None,
    )
    buttons = {
        **before,
        "kind": {"value": "🔘 Botões com painel", "_raw_value": "buttons"},
    }

    assert [
        (menu_of(item=saved).kind, menu_of(item=saved).picture)
        for saved in (before, buttons)
    ] == [("select", "none")] * 2
    worn = menu_emojis(menu=menu_of(item=before), guild=flows.menu_server())
    assert list(worn.values()) == list(Emojis.KEYCAPS[:2])


def clicking_member(factory):
    """A factory whose scenario's user is a member behind Discord's API, on the menus'
    server: what an event carries is a copy of them, their role changes a round
    trip."""
    guild = flows.menu_server()
    member = create_member(guild, id=555, name="Tester", round_trip=True)
    return guild, member, functools.partial(factory, user=member)


async def _two_roles(scenario, menu, member):
    await asyncio.gather(
        *(
            flows.react_role(scenario, menu, role, member=clicked_by(member))
            for role in ("Gamer", "Artista")
        )
    )


async def _taken_back_at_once(scenario, menu, member):
    await asyncio.gather(
        flows.react_role(scenario, menu, "Gamer", member=clicked_by(member)),
        flows.unreact_role(scenario, menu, "Gamer", member=clicked_by(member)),
    )


@pytest.mark.parametrize(
    ("only_one", "changed", "left"),
    [
        pytest.param(True, _two_roles, 1, id="two_roles_of_only_one"),
        pytest.param(False, _taken_back_at_once, 0, id="a_role_taken_back_at_once"),
    ],
)
async def test_quick_changes_on_a_menu_each_see_what_the_one_before_did(
    factory, deps, only_one, changed, left
):
    """Two changes of one member that Discord delivers together each act on the
    roles the other left: a menu of only one keeps one role, and a reaction taken
    back at once gives the role and takes it back.

    Broke as: a click read the member's roles from the copy its own payload carried,
    so a second click sent before the first one's change landed read the roles as they
    were before it: two quick clicks on an "only one" menu gave both roles, and a
    double click on a role gave it twice and never took it back. Shared behaviour:
    one member's changes run one at a time (`KeyedLocks`, `app/core/locks.py`).
    Consumer that exposed it: reaction roles (its buttons then; its reactions and its
    select since round 10). Guaranteed: each change reads the member's roles again
    once the change before it ended, so the roles the menu leaves are those of the
    changes in order.
    """
    guild, member, build = clicking_member(factory)
    scenario = await flows.set_up_menu(
        build, deps, only_one=only_one, guild=guild, kind="reactions"
    )
    [menu] = flows.posted(scenario)

    await changed(scenario, menu, member)

    assert len(held(member)) == left


async def test_a_menu_posted_before_a_restart_still_gives_its_role(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    [menu] = flows.posted(scenario)

    scenario.restart()
    await flows.open_picker(scenario, menu)
    await flows.pick_my_roles(scenario, "Artista")

    assert held(scenario.user) == ["Artista"]


def _paused(scenario, deps):
    seed_document(deps, flows.FORM, flows.PAUSED)
    return flows.GAMES_MENU, None


def _menu_gone(scenario, deps):
    flows.seed(deps)
    return "0" * 32, None


def _no_manage_roles(scenario, deps):
    flows.seed(deps)
    scenario.guild.me.guild_permissions = discord.Permissions.none()
    return flows.GAMES_MENU, None


def _role_deleted(scenario, deps):
    flows.seed(deps)
    scenario.guild.roles.remove(scenario.guild.get_role(flows.ROLES["Gamer"]))
    return flows.GAMES_MENU, "Gamer"


def _role_moved_above_keiko(scenario, deps):
    flows.seed(deps)
    scenario.guild.get_role(flows.ROLES["Gamer"]).position = 9
    return flows.GAMES_MENU, "Gamer"


def _discord_refuses(scenario, deps):
    flows.seed(deps)
    scenario.user._add_roles.side_effect = discord.Forbidden(
        SimpleNamespace(status=403, reason="Forbidden"),
        {"code": 50013, "message": "Missing Permissions"},
    )
    return flows.GAMES_MENU, "Gamer"


@pytest.mark.parametrize(
    "arrange,error",
    [
        pytest.param(_paused, "paused", id="paused"),
        pytest.param(_menu_gone, "menu_gone", id="menu-gone"),
        pytest.param(_no_manage_roles, "no_permission", id="no-manage-roles"),
        pytest.param(_role_deleted, "role_gone", id="role-deleted"),
        pytest.param(_role_moved_above_keiko, "role_above", id="role-above-keiko"),
        pytest.param(_discord_refuses, "role_above", id="discord-refuses"),
    ],
)
async def test_a_change_keiko_cannot_make_tells_the_member_why(
    factory, deps, arrange, error
):
    """Each refusal, on Escolher meus cargos or on the member's select closed with a
    role Keiko cannot give or take, is a private apology with a way out, and no role
    changes."""
    scenario = flows.menu_scenario(factory, guild=flows.menu_server())
    menu_id, role = arrange(scenario, deps)

    await flows.open_menu(scenario, menu_id)
    if role:
        await flows.pick_my_roles(scenario, role)

    assert last_error(scenario) == flows.error_title(error)
    assert scenario.outputs[-1]["ephemeral"] is True
    assert held(scenario.user) == []


async def test_an_edit_draws_the_posted_menu_again_in_its_message(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    [before] = flows.posted(scenario)

    await flows.edit_menu(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!")
    await scenario.click("done")

    [after] = flows.posted(scenario)
    assert after is before, "the same message is edited"
    assert card_texts(after.view) == ["## 🎮 Jogos", "Escolha seus jogos!"]


async def test_the_message_content_takes_an_image_the_posted_menu_shows(factory, deps):
    """The title, the text and an optional image are typed in one modal, and the
    posted menu holds the three in its card, with the role buttons under the card."""
    dump_channel(deps)
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)

    await flows.edit_menu(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!", "jogos.png")
    await scenario.click("done")

    [menu] = flows.posted(scenario)
    [card, *rows] = menu.view.children
    assert isinstance(card, discord.ui.Container)
    gallery = [
        item for item in card.children if isinstance(item, discord.ui.MediaGallery)
    ]
    assert [entry.media.url for entry in gallery[0].items] == [UPLOADED_URL]
    assert rows and all(isinstance(row, discord.ui.ActionRow) for row in rows)
    assert not any(isinstance(item, discord.ui.ActionRow) for item in card.children)


async def test_the_message_content_takes_a_footer_the_posted_menu_closes_with(
    factory, deps
):
    """The owner's mark (PR10 round 2): the message content modal takes an optional
    footer, which the posted menu draws as the last line of its card, as typed; a menu
    without one draws no footer."""
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    [menu] = flows.posted(scenario)
    assert not any(text.startswith("-# ") for text in card_texts(menu.view))

    await flows.edit_menu(scenario)
    await flows.type_message(
        scenario, "🎮 Jogos", "Escolha seus jogos!", footer="Troque quando quiser!"
    )
    await scenario.click("done")

    [menu] = flows.posted(scenario)
    assert card_texts(menu.view) == [
        "## 🎮 Jogos",
        "Escolha seus jogos!",
        "-# Troque quando quiser!",
    ]


async def test_an_edit_with_no_new_image_keeps_the_saved_one(factory, deps):
    dump_channel(deps)
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    await flows.edit_menu(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!", "jogos.png")
    await scenario.click("done")

    await flows.edit_menu(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Outro texto!")
    await scenario.click("done")

    [menu] = flows.posted(scenario)
    [card, *_rows] = menu.view.children
    assert any(isinstance(item, discord.ui.MediaGallery) for item in card.children)
    assert card_texts(menu.view) == ["## 🎮 Jogos", "Outro texto!"]


EXPIRED = "https://cdn.discordapp.com/attachments/999/1/menu.png?ex=665d566a&is=665c04ea&hm=abc&"
REFRESHED = "https://cdn.discordapp.com/attachments/999/1/menu.png?ex=7fffffff&is=7ffe0000&hm=def&"


def image_of(message):
    """The address of the picture a menu's card shows."""
    [card] = [
        item for item in message.view.children if isinstance(item, discord.ui.Container)
    ]
    return [
        entry.media.url
        for item in card.children
        if isinstance(item, discord.ui.MediaGallery)
        for entry in item.items
    ]


async def test_a_menu_whose_image_link_expired_shows_it_from_a_fresh_link(
    factory, deps
):
    """Broke as: the menu kept the signed link of its picture in the dump channel and
    drew it as saved on every repost and every member's private copy, so once
    Discord's signature ran out (its `ex=` time, a day later) the menu showed a broken
    picture. Shared behaviour: a signed attachment link Keiko shows is signed again
    once it expires (`refresh_attachment_url`, `app/core/images.py`). Consumer that
    exposed it: reaction roles. Guaranteed: a menu posted again shows the picture from
    a link that has not expired (a click sends no copy of the menu since step 52
    round 5)."""
    from unittest.mock import AsyncMock

    deps.bot.http.request = AsyncMock(
        return_value={"refreshed_urls": [{"original": EXPIRED, "refreshed": REFRESHED}]}
    )
    games = flows.menu(
        flows.GAMES_MENU,
        flows.CHANNELS["cargos"],
        [flows.ROLES["Gamer"], flows.ROLES["Artista"]],
        image=EXPIRED,
    )
    scenario = await flows.open_panel(
        factory,
        deps,
        "pt-br",
        seed_with={
            **flows.ENABLED,
            "menus": {"style": "composition", "values": [games]},
        },
    )

    await flows.edit_menu(scenario)
    await scenario.click("done")
    [menu] = flows.posted(scenario)
    assert image_of(menu) == [REFRESHED]


async def test_an_edit_that_moves_the_menu_posts_it_in_its_new_channel(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)

    await flows.edit_menu(scenario)
    await flows.pick_channel(scenario, "cores")
    await scenario.click("done")

    assert flows.posted(scenario, "cargos") == []
    [moved] = flows.posted(scenario, "cores")
    await flows.open_picker(scenario, moved)
    await flows.pick_my_roles(scenario, "Gamer")
    assert held(scenario.user) == ["Gamer"]


async def test_a_save_posts_again_a_menu_someone_deleted(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    [deleted] = flows.posted(scenario)
    await deleted.delete()

    await flows.edit_menu(scenario)
    await scenario.click("done")

    [again] = flows.posted(scenario)
    assert again is not deleted
    await flows.open_picker(scenario, again)
    await flows.pick_my_roles(scenario, "Gamer")
    assert held(scenario.user) == ["Gamer"]


async def test_removing_a_menu_deletes_its_message_and_keeps_the_others(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    await flows.add_menu(scenario)
    assert len(flows.posted(scenario, "cores")) == 1

    await scenario.click("remove_this:menus$1", on_message=flows.admin_screen(scenario))
    await scenario.click("remove_items", on_message=flows.admin_screen(scenario))

    assert flows.posted(scenario, "cores") == []
    assert len(flows.posted(scenario, "cargos")) == 1


async def test_turning_the_feature_off_deletes_every_posted_menu(factory, deps):
    scenario = await flows.set_up_menu(factory, deps)
    await panel_after_the_setup(scenario)
    await flows.add_menu(scenario)

    await scenario.click("disable", on_message=flows.admin_screen(scenario))
    await scenario.click("delete_all", on_message=flows.admin_screen(scenario))

    assert flows.posted(scenario, "cargos") == flows.posted(scenario, "cores") == []
    assert (
        scenario.get_persisted("guild", "messages", {"cog": "reaction_roles"}) is None
    )


@pytest.mark.parametrize(("only_one", "most"), [(False, 2), (True, 1)])
async def test_a_menu_of_a_select_opens_the_members_own_select_on_their_roles(
    factory, deps, only_one, most
):
    """Lucas (step 52 round 9, kind B; the default since round 10): the posted menu
    has one grey button, Escolher meus cargos, the same for everyone, that opens a
    select only the member sees, with the menu's roles and the ones they hold
    already picked, one at most on a menu of only one; a second click draws that
    same select again instead of sending another."""
    scenario = await flows.set_up_menu(factory, deps, only_one=only_one)
    [menu] = flows.posted(scenario)
    give(scenario, "Artista")

    await flows.open_picker(scenario, menu)
    await flows.open_picker(scenario, menu)

    [button] = flows.buttons(menu)
    assert button.label == copy_text(
        "reaction_roles.ui.buttons.pick_roles.label", "pt-br"
    )
    assert button.style == discord.ButtonStyle.secondary
    [picker] = flows.answers(scenario)
    assert picker.ephemeral
    assert picker.content == copy_text("reaction_roles.ui.texts.picker.open", "pt-br")
    assert flows.picked_on(picker) == ["Artista"]
    [select] = [item.item for item in picker.registered_items]
    assert [option.label for option in select.options] == ["Gamer", "Artista"]
    assert (select.min_values, select.max_values) == (0, most)


async def test_closing_the_select_gives_and_takes_the_difference_and_says_so(
    factory, deps, analytics_events
):
    """Lucas (step 52 round 9, kind B): closing the member's select gives the roles
    they picked and takes the ones they left, and the same private message says what
    they hold now, under the menu's message when it gave a role, its `{role}` naming
    every role given; the select shows them picked, and each role given is the one
    delivery the statistics count."""
    scenario = await flows.set_up_menu(factory, deps)
    [menu] = flows.posted(scenario)
    give(scenario, "Artista")
    await flows.open_picker(scenario, menu)

    await flows.pick_my_roles(scenario, "Gamer")
    [picker] = flows.answers(scenario)
    assert held(scenario.user) == ["Gamer"]
    assert flows.picked_on(picker) == ["Gamer"]
    gamer = mention(scenario, "Gamer")
    assert picker.content == told(
        scenario, "pt-br", "Gamer", copy_text(f"{REPLY}.text", "pt-br", roles=gamer)
    )

    await flows.pick_my_roles(scenario)
    assert held(scenario.user) == []
    assert picker.content == copy_text(f"{REPLY}.overrides.0.text", "pt-br")
    assert flows.picked_on(picker) == []
    given = [event for event in analytics_events if event["type"] == "value.delivered"]
    assert [event["cog"] for event in given] == ["reaction_roles"]


def keiko_reacted(message):
    return [emoji for emoji, who in flows.reacted(message).items() if "keiko" in who]


async def test_a_menu_of_reactions_lists_each_roles_emoji_and_wears_them(factory, deps):
    """Lucas (step 52 round 9, kind C): the posted menu lists which emoji is which
    role, says how to take and drop one, has no button, and Keiko reacts with each
    role's emoji so a member only has to click it."""
    scenario = await flows.set_up_menu(factory, deps, kind="reactions")
    [menu] = flows.posted(scenario)

    texts = "\n".join(card_texts(menu.view))
    for role in ("Gamer", "Artista"):
        assert f"{flows.keycap(role)} {mention(scenario, role)}" in texts
    assert copy_text("reaction_roles.ui.texts.reactions", "pt-br") in texts
    assert flows.buttons(menu) == []
    assert keiko_reacted(menu) == [flows.keycap("Gamer"), flows.keycap("Artista")]


async def test_a_reaction_gives_its_role_and_taking_it_back_takes_the_role(
    factory, deps
):
    """Lucas (step 52 round 9, kind C): a member's reaction gives the role of its
    emoji and taking the reaction back takes the role; a reaction on another emoji,
    and Keiko's own, change nothing."""
    scenario = await flows.set_up_menu(factory, deps, kind="reactions")
    [menu] = flows.posted(scenario)

    await flows.react_role(scenario, menu, "Gamer")
    await flows.react_role(scenario, menu, "Artista")
    await scenario.react(menu, "🎉")
    assert held(scenario.user) == ["Artista", "Gamer"]

    await flows.unreact_role(scenario, menu, "Gamer")
    assert held(scenario.user) == ["Artista"]
    assert flows.answers(scenario) == [], "a reaction has no private answer"


@pytest.mark.parametrize("may_manage", [True, False], ids=["manage", "no_manage"])
async def test_on_a_menu_of_only_one_a_reaction_swaps_the_role(
    factory, deps, analytics_events, may_manage
):
    """Lucas (step 52 round 9, kind C): on a menu of only one, a reaction on another
    role swaps the member's role and Keiko takes their old reaction back, which needs
    Manage Messages in the channel; without it the role still swaps, the old
    reaction stays, and the statistics count the refused permission."""
    scenario = await flows.set_up_menu(factory, deps, kind="reactions", only_one=True)
    [menu] = flows.posted(scenario)
    if not may_manage:
        flows.channel(scenario).denied.add("manage_messages")

    await flows.react_role(scenario, menu, "Gamer")
    await flows.react_role(scenario, menu, "Artista")

    assert held(scenario.user) == ["Artista"]
    member = scenario.user.id
    gamer_reactions = flows.reacted(menu).get(flows.keycap("Gamer"), [])
    assert (member in gamer_reactions) is not may_manage
    refused = [
        event
        for event in analytics_events
        if event["type"] == "value.blocked_by_permission"
    ]
    assert bool(refused) is not may_manage


def _with_server_emoji(factory, name="valorant"):
    """A factory whose server holds the emoji `name`, which Keiko can use."""
    guild = flows.menu_server()
    guild.emojis.append(MockEmoji(id=900000000000000001, name=name))
    return guild, functools.partial(factory, guild=guild)


async def test_chosen_emojis_lead_the_legend_and_keiko_reacts_with_them(factory, deps):
    """Lucas (step 52 round 11): the emoji the admin picks for a role is the one the
    posted menu lists beside it and the one Keiko reacts with, a server emoji as
    that emoji, a role left on its number keeping it. Lucas (round 12, mock 3): the
    legend is one line per role, "🎮 @Gamer", with no bullet and no "=", right
    before the line saying how to take and drop one."""
    guild, on_server = _with_server_emoji(factory)
    valorant = str(guild.emojis[0])
    scenario = await flows.set_up_menu(
        on_server,
        deps,
        kind="reactions",
        roles=("Gamer", "Artista", "Leitor"),
        guild=guild,
        emojis={"Gamer": "🎮", "Artista": ":valorant:"},
    )
    [menu] = flows.posted(scenario)

    worn = ["🎮", valorant, Emojis.KEYCAPS[2]]
    roles = ("Gamer", "Artista", "Leitor")
    legend = [f"{emoji} {mention(scenario, role)}" for emoji, role in zip(worn, roles)]
    how = copy_text("reaction_roles.ui.texts.reactions", "pt-br")
    assert "\n".join([*legend, f"-# {how}"]) in card_texts(menu.view)
    assert keiko_reacted(menu) == worn


async def test_a_reaction_on_a_chosen_server_emoji_gives_its_role_by_its_id(
    factory, deps
):
    """A server emoji keeps its id when renamed, and Discord reports a reaction by
    the emoji's name now: the role follows the emoji's id."""
    guild, on_server = _with_server_emoji(factory)
    scenario = await flows.set_up_menu(
        on_server,
        deps,
        kind="reactions",
        guild=guild,
        emojis={"Artista": ":valorant:"},
    )
    [menu] = flows.posted(scenario)
    renamed = f"<:valorant_novo:{guild.emojis[0].id}>"

    await scenario.react(menu, renamed)

    assert held(scenario.user) == ["Artista"]


@pytest.mark.parametrize("may_manage", [True, False], ids=["manage", "no_manage"])
async def test_a_new_emoji_on_a_posted_menu_swaps_keikos_reaction(
    factory, deps, may_manage
):
    """Lucas (step 52 round 11): changing a role's emoji updates the posted menu's
    legend and Keiko's reaction. The replaced emoji's reactions leave the menu where
    Keiko has Manage Messages (Keiko's own leaves either way), so no reaction is left
    meaning nothing; a member keeps the role they hold, and takes it back with the
    new emoji."""
    scenario = await flows.set_up_menu(factory, deps, kind="reactions")
    [menu] = flows.posted(scenario)
    await flows.react_role(scenario, menu, "Gamer")
    if not may_manage:
        flows.channel(scenario).denied.add("manage_messages")
    await panel_after_the_setup(scenario)

    await flows.edit_menu(scenario)
    await flows.choose_emojis(scenario, {"Gamer": "🎮"})
    await scenario.click("done")

    texts = "\n".join(card_texts(menu.view))
    assert f"🎮 {mention(scenario, 'Gamer')}" in texts
    assert keiko_reacted(menu) == [Emojis.KEYCAPS[1], "🎮"]
    left = flows.reacted(menu).get(Emojis.KEYCAPS[0], [])
    assert left == ([] if may_manage else [scenario.user.id])
    assert held(scenario.user) == ["Gamer"]
    await scenario.react(menu, "🎮")
    await scenario.unreact(menu, "🎮")
    assert held(scenario.user) == []


async def test_a_server_emoji_the_server_no_longer_has_wears_its_roles_number(
    factory, deps
):
    """A server emoji deleted after it was chosen cannot be reacted with: its role
    wears its number on the posted menu until the admin picks another."""
    guild, on_server = _with_server_emoji(factory)
    scenario = await flows.open_card(on_server, deps, "pt-br", guild)
    await flows.pick_channel(scenario)
    await flows.pick_kind(scenario, "reactions")
    await flows.pick_roles(scenario, "Gamer", "Artista")
    await flows.choose_emojis(scenario, {"Gamer": ":valorant:"})
    guild.emojis.clear()

    await scenario.click("done")
    await scenario.confirm()

    [menu] = flows.posted(scenario)
    assert keiko_reacted(menu) == list(Emojis.KEYCAPS[:2])


async def test_editing_a_menu_into_another_kind_posts_it_again(factory, deps):
    """A menu that changes kind is posted anew, the old message deleted, so a menu of
    a select carries no reaction and a menu of reactions no button."""
    scenario = await flows.set_up_menu(factory, deps, kind="reactions")
    [before] = flows.posted(scenario)
    await panel_after_the_setup(scenario)

    await flows.edit_menu(scenario)
    await flows.pick_kind(scenario, "select")
    await scenario.click("done")

    [after] = flows.posted(scenario)
    assert after is not before and before.deleted
    assert [button.custom_id for button in flows.buttons(after)] == [
        f"reactionpick:{flows.menu_id(scenario)}"
    ]
    assert keiko_reacted(after) == []
