"""Who configures Keiko, everywhere it can be configured: an admin (Administrator or
Manage Server) or a Tutor do Keiko (a role the server named in its settings) gets
in; a moderator and a member get the refusal card, which says who may and how to
become one, then invites them to add Keiko to their own server, the link counting
where it was shown. A feature has no slash command of its own: /configurar opens
each one, and every button that opens a panel keeps opening it. /moderação's actions
answer whoever may manage messages and a Tutor do Keiko."""

from pathlib import Path

import discord
import pytest

from app.commands.setup.service import (
    LegacyGreetingButtons,
    change_setting,
    feature_choices,
    open_setup_dashboard,
)
from app.constants import Commands
from app.core import i18n
from app.core.commands import setup_features
from app.core.utils import command_text, ml
from app.forms.discord.interactions import encode
from app.forms.discord.views import ReopenButton
from app.forms.features import feature_keys
from app.integrations import http
from app.integrations.http import create_api
from app.ui.embed import Response
from tests.behavioral.flows.clear_messages import asks_to_clear
from tests.behavioral.flows.roles import submit_time
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.moderations import recorded_server
from tests.helpers.components import card_texts
from tests.mocks.discord import MockRole, create_guild, create_member

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("admin_access")]

LOCALE = "pt-br"
GERENTE_ROLE = "Moderator"
REFUSAL = "commands.responses.admin_only"


def person(scenario_factory, kind):
    """A scenario whose member is `kind`: an administrator, a member with Manage
    Server, a Tutor do Keiko (a role the server named, no permission of its own),
    a moderator (Manage Messages) or a member."""
    server = create_guild()
    server.me.guild_permissions = discord.Permissions.all()
    roles = [GERENTE_ROLE] if kind == "gerente" else []
    member = create_member(server, id=555, name="Someone", roles=roles)
    member.guild_permissions = {
        "administrator": discord.Permissions(administrator=True),
        "manager": discord.Permissions(manage_guild=True),
        "gerente": discord.Permissions.none(),
        "moderator": discord.Permissions(manage_messages=True),
        "member": discord.Permissions.none(),
    }[kind]
    scenario = scenario_factory(locale=LOCALE, guild=server, user=member)
    gerentes = [str(role.id) for role in server.roles if role.name == GERENTE_ROLE]
    recorded_server(scenario.db, server.id, language=LOCALE, managers=gerentes)
    return scenario


def refusal(scenario):
    """The newest message on screen as a refusal: its texts and the link of its
    invite, or None when it is no refusal."""
    message = scenario.live_messages[-1]
    texts = card_texts(message.view) if message.view is not None else []
    if not texts or texts[0] != f"## {ml(f'{REFUSAL}.title', LOCALE)}":
        return None

    [link] = [
        item
        for item in message.registered_items
        if isinstance(item, discord.ui.Button) and item.url
    ]
    return texts, link


def picture_under_title(view):
    """The picture a card draws under its title and body, before any divider, None
    when it draws none."""
    container = next(
        item for item in view.children if isinstance(item, discord.ui.Container)
    )
    pictures = [
        item.items[0].media.url
        for above, item in zip(container.children, container.children[1:])
        if isinstance(item, discord.ui.MediaGallery)
        and not isinstance(above, discord.ui.Separator)
    ]
    return pictures[0] if pictures else None


def feature_name(key):
    spec = next(spec for spec in setup_features() if spec.key == key)
    return command_text(spec, "command.setup.label", LOCALE)


async def configurar(scenario, feature=""):
    await scenario.run(open_setup_dashboard, "slash", feature, name="/configurar")


@pytest.mark.parametrize(
    ("kind", "configures"),
    [
        ("administrator", True),
        ("manager", True),
        ("gerente", True),
        ("moderator", False),
        ("member", False),
    ],
)
async def test_whoever_configures_keiko_opens_configurar_and_anyone_else_is_refused(
    scenario_factory, deps, kind, configures
):
    """An admin and a Tutor do Keiko open /configurar's first page; a moderator
    and a member get the refusal, privately."""
    scenario = person(scenario_factory, kind)

    await configurar(scenario)

    title = ml("setup.ui.cards.dashboard.title", LOCALE)
    newest = scenario.live_messages[-1]
    assert (card_texts(newest.view)[0] == f"## {title}") is configures
    assert (refusal(scenario) is None) is configures
    assert scenario.outputs[-1]["ephemeral"] is True


async def test_a_member_is_refused_with_the_invite_wherever_they_try_to_configure(
    scenario_factory, deps
):
    """A member is refused on /configurar, on /configurar with a feature, on an old
    greeting's feature button and on a server setting: each time the refusal names
    who configures Keiko and the Tutores do Keiko under its GIF (Lucas, GIFs round,
    2026-12), its file carried by the message, then invites them to add Keiko,
    naming the feature they tried when there was one, the link counting
    `refusal-<feature>`."""
    tried = []

    scenario = person(scenario_factory, "member")
    await configurar(scenario)
    tried.append(("", refusal(scenario)))

    await configurar(scenario, "block_links")
    tried.append(("block_links", refusal(scenario)))

    scenario.post(LegacyGreetingButtons())
    await scenario.click("greetings:setup:default_roles")
    tried.append(("default_roles", refusal(scenario)))

    await scenario.run(change_setting, Commands.SERVER_PREFIX_KEY, "k!")
    tried.append(("", refusal(scenario)))

    pictured = Path(i18n.block(REFUSAL, Response).media_path(LOCALE)).name
    for feature, refused in tried:
        assert refused is not None, feature
        texts, link = refused
        message = scenario.live_messages[-1]
        assert picture_under_title(message.view) == f"attachment://{pictured}"
        assert [attached.filename for attached in message.attachments] == [pictured]
        assert texts[1] == ml(f"{REFUSAL}.description", LOCALE)
        if feature:
            named = feature_name(feature)
            assert texts[2] == copy_text(f"{REFUSAL}.caption", LOCALE, feature=named)
        else:
            assert texts[2] == copy_text(f"{REFUSAL}.overrides.0.caption", LOCALE)
        assert link.label == ml("buttons.invite.label", LOCALE)
        place = f"refusal-{feature}" if feature else "refusal"
        assert link.url == f"{Commands.INVITE_URL}?source={place}"


async def test_every_feature_opens_from_configurars_option_for_whoever_configures_keiko(
    scenario_factory, deps
):
    """Broke as: picking /moderações aniversários lembretes in /ajuda showed no
    Executar button: the help took a command's feature from the name of the Python
    method behind it (`reminders`), while the birthdays feature is
    `reminders_birthday`.

    Shared behaviour: /configurar's feature option, the one way a feature opens by
    name now that no feature has a slash command of its own (`feature_choices` and
    `open_setup_dashboard`). Consumer that exposed it: /ajuda by a Manage Server
    moderator, on the PR9 round 4 review.

    Guaranteed: /configurar's option offers every feature /setup offers once, by its
    emoji and its name in the server's language, and picking it opens that feature's
    setup for whoever configures Keiko, a Tutor do Keiko included.
    """
    scenario = person(scenario_factory, "gerente")

    offered = await feature_choices(scenario.interaction(), "")

    assert [choice.value for choice in offered] == list(feature_keys())
    for spec, choice in zip(setup_features(), offered):
        assert choice.name == f"{spec.emoji} {feature_name(spec.key)}"
    for key in feature_keys():
        await configurar(scenario, key)
        assert scenario.sessions[-1].key == key
        scenario.expect_mode("setup")


async def test_the_feature_option_filters_by_what_is_typed(scenario_factory, deps):
    """Typing part of a feature's name leaves the features whose name holds it, and a
    name typed whole opens that feature like the choice does."""
    scenario = person(scenario_factory, "administrator")
    typed = feature_name("block_links")[:6].upper()

    offered = await feature_choices(scenario.interaction(), typed)

    assert offered and all(
        typed.casefold() in choice.name.casefold() for choice in offered
    )
    await configurar(scenario, feature_name("block_links"))
    assert scenario.sessions[-1].key == "block_links"


@pytest.mark.parametrize("key", feature_keys())
async def test_every_panel_button_opens_its_feature_without_a_slash_command(
    scenario_factory, deps, key
):
    """The Abrir de novo a message keeps (an expired form, an activation) opens its
    feature for a Tutor do Keiko, after a restart too, with no slash command of the
    feature behind it."""
    scenario = person(scenario_factory, "gerente")
    view = discord.ui.View(timeout=None)
    reopen = ReopenButton(
        encode(f"{key}-0123456789abcdef", 1, "reopen", key),
        ml("buttons.reopen.label", locale=LOCALE),
        discord.ButtonStyle.primary,
    )
    view.add_item(reopen)
    message = scenario.post(view)
    scenario.restart()

    await scenario.click_after_restart(reopen, on_message=message)

    assert [session.key for session in scenario.sessions] == [key]


async def test_a_moderator_is_refused_by_a_panel_button(scenario_factory, deps):
    """Manage Messages moderates, it does not configure: a moderator's click on Abrir
    de novo is refused with the feature's invite and opens nothing."""
    scenario = person(scenario_factory, "moderator")
    view = discord.ui.View(timeout=None)
    reopen = ReopenButton(
        encode("block_links-0123456789abcdef", 1, "reopen", "block_links"),
        ml("buttons.reopen.label", locale=LOCALE),
        discord.ButtonStyle.primary,
    )
    view.add_item(reopen)
    message = scenario.post(view)
    scenario.restart()

    await scenario.click_after_restart(reopen, on_message=message)

    assert scenario.sessions == []
    _texts, link = refusal(scenario)
    assert link.url.endswith("?source=refusal-block_links")


async def role_picker(scenario, picker):
    """The role select of `picker` on screen, one whose roles Keiko gives: what the
    harness targets it by, and whether it takes several roles."""
    if picker in ("auto_roles", "reaction_roles"):
        await scenario.start_command(
            "default_roles" if picker == "auto_roles" else "reaction_roles"
        )
        await scenario.confirm()
        return ("default_roles" if picker == "auto_roles" else "roles"), True

    await scenario.start_command(
        "levels" if picker == "xp_rewards" else "default_roles"
    )
    await scenario.confirm()
    if picker == "xp_rewards":
        await scenario.click("done")
        await scenario.click("customize:ladder_screen")
        await scenario.click("add:level_roles")
        await scenario.select_option("5", target="level")
    else:
        await scenario.click("customize:ladder_screen")
        await scenario.click("add:role_ladder")
        await submit_time(scenario, 7)
    return "role", False


def powerful_role(server):
    """A role below Keiko's that lets whoever holds it manage the server."""
    role = MockRole(
        id=203,
        name="Gestor",
        position=2,
        guild=server,
        permissions=discord.Permissions(manage_guild=True),
    )
    server.roles.append(role)
    return role


@pytest.mark.parametrize(
    "picker", ["auto_roles", "reaction_roles", "xp_rewards", "time_roles"]
)
@pytest.mark.parametrize("why", ["keiko_manager", "powerful"])
@pytest.mark.parametrize(
    ("kind", "kept"), [("gerente", False), ("administrator", True)]
)
async def test_only_an_admin_has_keiko_give_a_gerente_do_keikos_role(
    scenario_factory, deps, picker, why, kind, kept
):
    """A Tutor do Keiko who is no admin cannot hand out, through a role Keiko gives
    (auto roles, reaction roles, XP's reward roles, time roles), the Tutores' role
    or a role that lets its holder moderate or manage the server, which would make
    him an admin who changes the Tutores: the card refuses it where it is picked,
    with the line that says why only an admin can pick it, and keeps the rest; an
    admin picks it as any other role."""
    scenario = person(scenario_factory, kind)
    if why == "keiko_manager":
        [withheld] = [
            role for role in scenario.guild.roles if role.name == GERENTE_ROLE
        ]
    else:
        withheld = powerful_role(scenario.guild)
    target, several = await role_picker(scenario, picker)

    picked = [str(withheld.id), "202"] if several else str(withheld.id)
    await scenario.select_option(picked, target=target)

    state = scenario.card_state.get(target)
    if kept:
        assert state in (picked, [picked])
        return

    assert state in (("202", ["202"]) if several else (None, [], "")), "the rest stays"
    refused = f"commands.responses.roles_not_assignable.lines.{why}"
    scenario.expect_warning(copy_text(refused, LOCALE, role=str(withheld.id)))


@pytest.mark.parametrize(
    ("kind", "moderates"),
    [
        ("moderator", True),
        ("gerente", True),
        ("administrator", True),
        ("member", False),
    ],
)
async def test_moderation_answers_a_moderator_and_a_gerente_and_refuses_a_member(
    scenario_factory, deps, kind, moderates
):
    """/moderação limpar opens its card for whoever may manage messages in the
    channel and for a Tutor do Keiko, and tells a member they lack the
    permission."""
    scenario = person(scenario_factory, kind)

    await asks_to_clear(scenario, deps.bot)

    newest = scenario.live_messages[-1]
    texts = card_texts(newest.view) if newest.view is not None else []
    title = ml("clear_messages.ui.cards.filters.title", LOCALE)
    assert any(title in text for text in texts) is moderates
    if not moderates:
        scenario.expect_error(ml("clear_messages.ui.errors.member_lacks.title", LOCALE))


def test_the_invite_link_counts_a_flood_of_clicks_only_up_to_its_cap(
    analytics_events, monkeypatch
):
    """A flood of clicks on the invite link, which needs no login, records only the
    first ones of the minute, so it cannot fill the analytics queue; every visitor
    is still sent on to Discord's invite."""
    monkeypatch.setattr(http._INVITE_CLICKS, "count", 2)
    api = create_api("dev")
    api.config["INVITE_URL"] = "https://discord.com/oauth2/authorize?client_id=1"

    answers = [api.test_client().get("/v1/invite").status_code for _ in range(5)]

    clicked = [event for event in analytics_events if event["type"] == "invite.clicked"]
    assert answers == [302] * 5
    assert len(clicked) == 2


@pytest.mark.parametrize(
    ("source", "place"),
    [
        ("refusal-block_links", "refusal-block_links"),
        ("help", "help"),
        ("<b>not a place</b>", "unknown"),
        ("", "unknown"),
    ],
)
def test_the_invite_link_counts_its_place_and_sends_the_visitor_on(
    analytics_events, source, place
):
    """Keiko's invite endpoint records where the link was shown, a short slug or
    `unknown`, with no server, then redirects to Discord's invite as before."""
    api = create_api("dev")
    api.config["INVITE_URL"] = "https://discord.com/oauth2/authorize?client_id=1"

    answer = api.test_client().get("/v1/invite", query_string={"source": source})

    assert answer.status_code == 302
    assert answer.location == api.config["INVITE_URL"]
    [event] = [event for event in analytics_events if event["type"] == "invite.clicked"]
    assert event["props"] == {"place": place}
    assert event["guild_id"] is None
