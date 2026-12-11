"""/comandos (`/commands`): the paged list of the commands a member can use in the
server, answered only to whoever asked, the commands everyone can run first and, for
whoever may run them, the moderator's and the setup's; /ajuda (`/help`), what Keiko
does and where to start; and /convidar (`/invite`), how to take Keiko to another
server."""

import discord
import pytest

from app.commands.help.service import send_commands, send_help, send_invite
from app.core.facts import facts
from app.core.utils import category_lines, ml
from app.ui.embed import card_copy
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.moderations import recorded_server
from tests.helpers.components import button_labels, card_texts
from tests.helpers.slash_tree import synced_tree
from tests.mocks.discord import create_guild, create_member

pytestmark = [
    pytest.mark.behavioral,
    pytest.mark.regression,
    pytest.mark.shared_contract("help"),
]

LINES = "help.ui.records.commands.lines"
GERENTE_ROLE = "Moderator"


def reader(scenario_factory, permissions, locale="pt-br", gerente=False):
    """A scenario whose member holds `permissions` in a server Keiko may do anything
    in, and the role the server named among its Tutores do Keiko when `gerente`."""
    server = create_guild()
    server.me.guild_permissions = discord.Permissions.all()
    roles = [GERENTE_ROLE] if gerente else []
    member = create_member(server, id=555, name="Reader", roles=roles)
    member.guild_permissions = permissions
    scenario = scenario_factory(locale=locale, guild=server, user=member)
    gerentes = [str(role.id) for role in server.roles if role.name == GERENTE_ROLE]
    recorded_server(scenario.db, server.id, language=locale, managers=gerentes)
    return scenario


def shown_commands(value, listed):
    """The listed command each line of a field names, or the line itself when it names
    none of them."""
    return [
        next(
            (
                command.name
                for command in listed
                if f"`{command.name}`" in line or f"**{command.name}**" in line
            ),
            line,
        )
        for line in value.splitlines()
    ]


async def every_page(scenario, listed):
    """`/comandos` typed by the scenario's member, every page turned: each field's
    title with the commands it names, the titles of each page, and the first answer."""
    await scenario.run(send_commands, name="/comandos")
    answer = scenario.outputs[-1]
    fields = {}
    pages = []
    while True:
        shown = scenario.outputs[-1]["embed"]["fields"]
        pages.append([field["name"] for field in shown])
        for field in shown:
            fields[field["name"]] = shown_commands(field["value"], listed)
        if scenario.component(">").disabled:
            return fields, pages, answer

        await scenario.click(">")


def names(listed, audience, menu=False, about=None):
    """The names of the listed commands for `audience`, menus or slash commands, in
    name order, only the ones about Keiko or only the others when `about` says."""
    return sorted(
        command.name
        for command in listed
        if command.audience == audience
        and command.menu == menu
        and (about is None or command.about == about)
    )


def menus_field(fields, locale):
    """The message apps field: its first line, then the menus it names."""
    first, *menus = fields[ml(f"{LINES}.menus", locale)]
    return first, sorted(menus)


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_help_lists_what_a_member_can_run(scenario_factory, locale):
    """Broke as: /help walked the bot's own list of slash commands and kept only those
    under /moderations, /notifications or /help, so a member never saw /birthday,
    /ping, /report, /support or the Translate Message menu (a menu was never in that
    list), got the groups' commands that only configure Keiko, and the list was posted
    for the whole channel.

    Shared behaviour: `listed_commands` (`app/core/app_commands.py`), the commands of
    the tree Keiko syncs, read by `send_commands`. Consumer that exposed it: /ajuda
    typed by a member, on the PR9 front-door review.

    Guaranteed: a member's /comandos, answered only to them, lists every slash command
    anyone can run under the general commands on the first page, the ones about Keiko
    itself (/help, /commands, /invite, /ping, /report, /support) under Keiko's Tricks on the
    next, then every message app anyone can run under how to reach them on a page of
    their own, and nothing that moderates or configures Keiko.
    """
    listed = (await synced_tree()).listed[locale]

    fields, pages, answer = await every_page(
        reader(scenario_factory, discord.Permissions.none(), locale), listed
    )

    general, about = ml(f"{LINES}.general", locale), ml(f"{LINES}.about", locale)
    assert pages == [[general], [about], [ml(f"{LINES}.menus", locale)]]
    assert sorted(fields[general]) == names(listed, "everyone", about=False)
    assert sorted(fields[about]) == names(listed, "everyone", about=True)
    assert {command.english for command in listed if command.about} == {
        "/help",
        "/commands",
        "/invite",
        "/ping",
        "/report",
        "/support",
    }
    assert menus_field(fields, locale) == (
        ml(f"{LINES}.menus_path", locale),
        names(listed, "everyone", menu=True),
    )
    assert answer["ephemeral"] is True


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
@pytest.mark.parametrize(
    "permissions,gerente,moderates,configures",
    [
        pytest.param(
            discord.Permissions(manage_messages=True),
            False,
            True,
            False,
            id="moderator",
        ),
        pytest.param(
            discord.Permissions(manage_guild=True), False, False, True, id="manager"
        ),
        pytest.param(
            discord.Permissions(administrator=True),
            False,
            True,
            True,
            id="administrator",
        ),
        pytest.param(discord.Permissions.none(), True, True, True, id="gerente"),
    ],
)
async def test_the_help_adds_what_configures_keiko_for_whoever_manages_the_server(
    scenario_factory, locale, permissions, gerente, moderates, configures
):
    """Broke as: /help listed no /setup, no /integrations command and no message menu
    to anyone, and gave a moderator the same list as a member.

    Shared behaviour: `listed_commands` (`app/core/app_commands.py`) and the rules of
    who moderates and who configures Keiko, `may_moderate` and `may_configure`
    (`app/core/servers.py`), read by `send_commands`. Consumer that exposed it: /ajuda
    typed by a moderator with Manage Server, on the PR9 front-door review.

    Guaranteed: whoever configures Keiko (Administrator, Manage Server or a Tutor do
    Keiko) gets the slash commands that do (/configurar) under Setup first and the
    message apps that configure Keiko, the link check among them, two fields a page,
    privately; whoever may manage messages or is a Tutor do Keiko gets the
    moderator's commands (/moderação limpar) under Moderation, after the general
    commands and Keiko's tricks and before the message apps, which come last (Lucas,
    admin access round on the local bot); a moderator who does not configure Keiko
    never sees /configurar.
    """
    listed = (await synced_tree()).listed[locale]
    scenario = reader(scenario_factory, permissions, locale, gerente=gerente)

    fields, pages, answer = await every_page(scenario, listed)

    titles = [
        *([ml(f"{LINES}.setup", locale)] if configures else []),
        ml(f"{LINES}.general", locale),
        ml(f"{LINES}.about", locale),
        *([ml(f"{LINES}.moderation", locale)] if moderates else []),
        ml(f"{LINES}.menus", locale),
    ]
    size = 2 if configures else 1
    assert pages == [
        titles[index : index + size] for index in range(0, len(titles), size)
    ]
    menus = names(listed, "everyone", menu=True)
    if configures:
        menus = sorted([*menus, *names(listed, "admins", menu=True)])
        assert sorted(fields[ml(f"{LINES}.setup", locale)]) == names(listed, "admins")
    assert menus_field(fields, locale) == (ml(f"{LINES}.menus_path", locale), menus)
    if moderates:
        moderation = sorted(fields[ml(f"{LINES}.moderation", locale)])
        assert moderation == names(listed, "moderators")
        assert all(
            command.english.startswith("/moderation ")
            for command in listed
            if command.audience == "moderators"
        )
    admins = {command.english for command in listed if command.audience == "admins"}
    assert "/setup" in admins
    assert answer["ephemeral"] is True


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
@pytest.mark.parametrize(
    "permissions,gerente,configures",
    [
        pytest.param(discord.Permissions(administrator=True), False, True, id="admin"),
        pytest.param(discord.Permissions.none(), True, True, id="gerente"),
        pytest.param(
            discord.Permissions(manage_messages=True), False, False, id="moderator"
        ),
        pytest.param(discord.Permissions.none(), False, False, id="member"),
    ],
)
async def test_help_shows_what_keiko_does_and_where_to_start_for_its_reader(
    scenario_factory, locale, permissions, gerente, configures
):
    """/ajuda, privately, shows what Keiko does, a short line per category for every
    reader, then how to start: whoever configures Keiko is told to tap Configurar,
    which comes first under the card and opens /configurar; anyone else is told where
    the commands and the support are, and gets no Configurar. Comandos opens the
    command list, and the invite counts /ajuda as its place."""
    scenario = reader(scenario_factory, permissions, locale, gerente=gerente)

    await scenario.run(send_help, name="/ajuda")

    texts = card_texts(scenario.current_message.view)
    assert texts[0] == f"## {card_copy('help.ui.cards.help', locale).title}"
    tricks = copy_text(
        "help.ui.cards.help.rows.tricks.description",
        locale,
        categories=category_lines(locale),
    )
    start = "start" if configures else "more"
    other = "more" if configures else "start"
    rows = "help.ui.cards.help.rows"
    assert tricks in texts
    assert copy_text(f"{rows}.{start}.description", locale) in texts
    assert copy_text(f"{rows}.{other}.description", locale) not in texts
    setup = [ml("setup.ui.buttons.dashboard.label", locale)] if configures else []
    assert button_labels(scenario.current_message) == [
        *setup,
        ml("buttons.commands.label", locale),
        ml("buttons.support.label", locale),
        ml("buttons.invite.label", locale),
    ]
    [invite] = [
        item
        for item in scenario.current_message.registered_items
        if isinstance(item, discord.ui.Button) and item.url and "source" in item.url
    ]
    assert invite.url.endswith("?source=help")
    assert scenario.outputs[-1]["ephemeral"] is True
    help_message = scenario.current_message

    await scenario.click(ml("buttons.commands.label", locale))

    title = ml("help.ui.records.commands.title", locale)
    assert scenario.outputs[-1]["embed"]["title"] == title

    if configures:
        await scenario.click(
            ml("setup.ui.buttons.dashboard.label", locale), on_message=help_message
        )

        told = facts("setup", all_configured=False)
        hub = card_copy("setup.ui.cards.dashboard", locale, told).title
        assert card_texts(scenario.live_messages[-1].view)[0] == f"## {hub}"


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_invite_shows_what_keiko_does_with_its_gif_and_the_link(
    scenario_factory, locale
):
    """/convidar, for anyone, posts for the whole channel a card asking whether they
    want to take Keiko to their server, with a few things he does, and one button
    under it, Adicionar o Keiko, whose link counts `invite` as its place."""
    scenario = reader(scenario_factory, discord.Permissions.none(), locale)

    await scenario.run(send_invite, name="/convidar")

    copy = card_copy("help.ui.cards.invite", locale)
    assert card_texts(scenario.current_message.view)[:2] == [
        f"## {copy.title}",
        copy.description,
    ]
    assert button_labels(scenario.current_message) == [
        ml("buttons.invite.label", locale)
    ]
    [invite] = [
        item
        for item in scenario.current_message.registered_items
        if isinstance(item, discord.ui.Button) and item.url
    ]
    assert invite.url.endswith("?source=invite")
    assert not scenario.outputs[-1]["ephemeral"]
