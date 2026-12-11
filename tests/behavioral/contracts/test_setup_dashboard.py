"""The /setup screen: the first thing most servers see of Keiko.

It was a dense embed: one bold line per feature, the command on the next line,
and a row of buttons far from the lines they belonged to. Its first card
redesign still read as busy: every row said its status three times (a coloured
circle, a word, the button) over three lines with three emoji. Then it listed
every feature on one card, which no longer fit Discord's forty components
once an eighth feature came (PR15): the card is now paged by category,
`ViewConstants.SETUP_PAGE_SIZE` features a page.

Guaranteed: a Components V2 card with Keiko's picture beside a dog-titled
header of two lines (the title and a one-sentence intro); its first page has
the server settings row, then one row per category in the order /configurar
declares, each its name over one subtext line with how many of its features
are on and what it does, beside a grey Abrir (round 4 of step 52, the card
language of the setup); a category page lists only that category's features in
declared order, a divider between two, every row its name plus one subtext line
with its state as a word (no emoji beside the name) and what it does, its page
in the footer; the button reads Manage once set up and Set up otherwise; a
server with everything set
up is congratulated in the intro; every page, even with thirteen paused
features in one category, stays inside Discord's limits in both locales with
room to spare; a row button opens the feature through the setup_dashboard
source and a setup saved from it ends on its category page; and the
greeting's dashboard button sends the same card, beside its language select
and its Help button, while the feature buttons of older greetings keep
answering.
"""

from collections import Counter
from dataclasses import replace
from itertools import cycle, islice
from pathlib import Path

import discord
import pytest

from app.commands.help.service import send_commands, send_help, send_invite
from app.commands.setup import service as setup
from app.commands.setup.service import (
    GreetingsView,
    LegacyGreetingButtons,
    category_page,
    category_view,
    command_facts,
    greeting_views,
    open_setup_dashboard,
    permissions_screen,
    setup_dashboard,
)
from app.constants import Commands, ViewConstants
from app.core import analytics, i18n
from app.core.commands import PARENT_GROUPS, setup_features
from app.core.design import component_picture, picture
from app.core.manager import change_label
from app.core.utils import category_lines, command_text, fill, ml
from app.ui.embed import (
    Card,
    card_copy,
    card_head,
    card_row_text,
    component_frame,
    sent_files,
)
from tests.behavioral.flows import birthdays
from tests.behavioral.flows.block_links import ENABLED as BLOCK_LINKS
from tests.behavioral.flows.common import seed_document, seed_history
from tests.behavioral.flows.roles import ENABLED as DEFAULT_ROLES
from tests.behavioral.flows.twitch import ENABLED as TWITCH
from tests.behavioral.flows.welcome import ENABLED as WELCOME
from tests.behavioral.harness.copy_keys import copy_text
from tests.behavioral.harness.locators import walk_items
from tests.generators.moderations import recorded_server, seed_cog
from tests.helpers.activation import setup_row_text
from tests.helpers.components import EMOJI, button_labels, card_rows, card_texts
from tests.helpers.discord_limits import MAX_COMPONENTS, assert_within_limits
from tests.helpers.permissions import EVERYTHING, guild
from tests.helpers.slash_tree import synced_tree
from tests.mocks.database import fake_store
from tests.mocks.discord import create_guild, create_member

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("setup_dashboard")]

GUILD_ID = "123456789"
LOCALES = ["pt-br", "en-us"]
CROWDED = 13
TEXTS = "texts"
HELP_LINES = "help.ui.records.commands.lines"


def seed(deps, enabled, paused=()):
    """What a setup and a pause leave: each feature's document."""
    for key in enabled:
        seed_cog(
            deps.mongo_client,
            key,
            {"guild_id": GUILD_ID, Commands.ENABLED_KEY: key not in paused},
        )


@pytest.fixture
def configured(deps):
    """Welcome messages enabled, block links paused, the rest never set up."""
    seed(
        deps,
        enabled=("welcome_messages", "block_links"),
        paused=("block_links",),
    )


def listed(monkeypatch, count, state):
    """The first `count` features moved into the moderations category, each in `state`."""
    rows = [
        (replace(spec, category="moderations"), state)
        for spec in islice(cycle(setup_features()), count)
    ]

    async def states(guild_id):
        return rows

    monkeypatch.setattr(setup, "_states", states)
    return rows


@pytest.fixture
def crowded(monkeypatch):
    """Thirteen features in the moderations category, every one paused."""
    return listed(monkeypatch, CROWDED, "paused")


def speaks(locale):
    """The server's saved language, which every /configurar page is drawn in."""
    from app.core import cache

    recorded_server(fake_store(), GUILD_ID, language=locale)
    cache.reset()


async def dashboard(locale="pt-br"):
    speaks(locale)
    return await setup_dashboard(GUILD_ID)


async def page(category, locale="pt-br", number=0):
    speaks(locale)
    return await category_page(GUILD_ID, category, number)


def rows(view):
    return [
        item
        for item in walk_items(view)
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Button)
    ]


def text_of(section):
    return "\n".join(
        child.content
        for child in section.children
        if isinstance(child, discord.ui.TextDisplay)
    )


def feature(command_key):
    return next(spec for spec in setup_features() if spec.key == command_key)


def header_of(view):
    return next(
        item
        for item in walk_items(view)
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Thumbnail)
    )


def header(locale, all_configured=False):
    """The two lines of the first page's header, as its copy writes them."""
    facts = command_facts(all_configured=all_configured)
    copy = card_copy("setup.ui.cards.dashboard", locale, facts)
    return [f"## {copy.title}", copy.description]


def label(spec, locale="pt-br"):
    return command_text(spec, "command.setup.label", locale)


def slash(spec, locale):
    """The path a member types to reach `spec`'s command, in `locale`."""
    group = ml(f"texts.groups.{spec.group}", locale)
    subgroup = command_text(spec, "command.slash.subgroup", locale)
    name = command_text(spec, "command.slash.name", locale)
    return f"/{group} {subgroup} {name}"


def category_row(category, specs, locale, active=0):
    """A category's row on the first page: its name, then how many of its features
    are on and its brief as one subtext line, as the copy writes it."""
    return card_row_text(
        "setup.ui.cards.dashboard.rows.category",
        locale,
        command_facts(
            emoji=PARENT_GROUPS[category],
            name=ml(f"{TEXTS}.categories.{category}", locale),
            brief=ml(f"{TEXTS}.category_briefs.{category}", locale),
            active=active,
            total=len(specs),
        ),
    )


def in_category(category):
    return [spec for spec in setup_features() if spec.category == category]


def posted(scenario, view, **options):
    """`view` posted as Keiko posts a greeting, carrying the files its card draws."""
    return scenario.post(view, **sent_files(view.files), **options)


def admin(scenario_factory, locale="pt-br", administrator=True):
    """A scenario whose member is an admin of a server Keiko may do everything in."""
    server = create_guild()
    server.me.guild_permissions = discord.Permissions.all()
    member = create_member(server, id=555, name="Admin")
    member.guild_permissions = (
        discord.Permissions.all() if administrator else discord.Permissions.none()
    )
    return scenario_factory(locale=locale, guild=server, user=member)


async def configurar(scenario):
    """`/configurar` typed by the scenario's member."""
    return await scenario.run(open_setup_dashboard, "slash", name="/configurar")


def beside(scenario, command_key):
    """The button beside the row of `command_key` on the screen."""
    return next(
        row.accessory
        for row in rows(scenario.current_message.view)
        if getattr(row.accessory, "command_key", None) == command_key
    )


async def turn_to(scenario, command_key):
    """The category's pages turned until the row of `command_key` shows."""
    following = ml("buttons.next_page.label", scenario.locale_str)
    while not any(
        getattr(row.accessory, "command_key", None) == command_key
        for row in rows(scenario.current_message.view)
    ):
        await scenario.click(
            next(
                item
                for item in walk_items(scenario.current_message.view)
                if isinstance(item, discord.ui.Button) and item.label == following
            )
        )


def beside_text(scenario, text):
    """The button beside the row whose text starts with `text`."""
    return next(
        row.accessory
        for row in rows(scenario.current_message.view)
        if text_of(row).startswith(text)
    )


def category_button(scenario, category):
    """The Configurar beside `category`'s row on the first page."""
    name = f"**{ml(f'{TEXTS}.categories.{category}', scenario.locale_str)}**"
    return next(
        row.accessory
        for row in rows(scenario.current_message.view)
        if name in text_of(row)
    )


def last_answer(scenario):
    return next(
        event
        for event in reversed(scenario.outputs)
        if event["actor"] == "bot" and event["kind"] not in ("defer", "delete")
    )


def gif_of(key, locale):
    """The name of the file the Card block `key` declares as its picture in `locale`."""
    return Path(i18n.block(key, Card).media_path(locale)).name


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_setup_screen_is_a_components_v2_card_with_keiko_on_the_right(
    configured, locale
):
    """Lucas (beta.2 review): the note under the intro repeated what the card
    and its Comandos button already say, so the header keeps two lines. Since the
    GIFs round, the picture beside the first page's title is its GIF, and a
    category's page keeps Keiko's."""
    top = header_of(await dashboard(locale))
    beside_category = header_of(await page("moderations", locale)).accessory

    assert [child.content for child in top.children] == header(locale), (
        "title and intro, no note"
    )
    named = gif_of("setup.ui.cards.dashboard", locale)
    assert top.accessory.media.url == f"attachment://{named}"
    assert beside_category.media.url == picture("default")


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_first_page_lists_the_server_settings_then_each_category(
    configured, locale
):
    """Lucas (PR15 rounds 2 to 4): the server settings come first; since round 4
    of step 52 (option A of the /setup design) each category is one line under
    its name, how many of its features are on and what it does, beside a grey
    Abrir, with no list of commands."""
    view = await dashboard(locale)
    turned_on = {"moderations": 1}

    assert text_of(rows(view)[0]).split("\n")[0] == ml(
        "setup.ui.cards.dashboard.rows.settings.title", locale
    )
    assert [text_of(row) for row in rows(view)[1:]] == [
        category_row(
            category, in_category(category), locale, turned_on.get(category, 0)
        )
        for category in PARENT_GROUPS
        if in_category(category)
    ]
    assert [row.accessory.label for row in rows(view)] == [
        ml("setup.ui.buttons.start.label", locale),
        *[ml("setup.ui.buttons.open.label", locale)] * (len(rows(view)) - 1),
    ]
    assert {row.accessory.style for row in rows(view)} == {
        discord.ButtonStyle.secondary
    }, "every row's button is grey, as an item's on a setup card"


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize(
    "states,active",
    [
        pytest.param(("pending",) * 4, 0, id="none-on"),
        pytest.param(("configured", "pending", "paused", "pending"), 1, id="one-on"),
        pytest.param(("configured", "configured", "paused", "pending"), 2, id="two-on"),
    ],
)
async def test_a_category_row_counts_its_features_that_are_on(
    deps, monkeypatch, locale, states, active
):
    """A paused feature is set up but not on: the row counts only the ones on, in
    the words the copy picks for none, one and more."""
    rows_on = [
        (replace(spec, category="moderations"), state)
        for spec, state in zip(setup_features(), states)
    ]

    async def answered(guild_id):
        return rows_on

    monkeypatch.setattr(setup, "_states", answered)
    moved = [spec for spec, _state in rows_on]

    row = text_of(rows(await dashboard(locale))[1])

    assert row == category_row("moderations", moved, locale, active)


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_settings_row_says_what_the_screen_is_not_its_values(
    configured, locale
):
    """Lucas (PR15 round 3, item 1): the row reads like the category briefs,
    one line on what the screen is; the values live on the screen itself."""
    base = "setup.ui.cards.dashboard.rows.settings"

    assert text_of(rows(await dashboard(locale))[0]) == (
        f"{ml(f'{base}.title', locale)}\n{ml(f'{base}.description', locale)}"
    )


@pytest.mark.parametrize("category", ["moderations", "notifications"])
async def test_a_category_page_lists_only_its_features_in_declared_order(
    configured, category
):
    """Lucas (PR15 round 4, item 2): birthdays belong to the notifications,
    while their command stays under /moderações; read page after page."""
    declared = in_category(category)
    pages = -(-len(declared) // ViewConstants.SETUP_PAGE_SIZE)
    shown = [
        row.accessory.command_key
        for number in range(pages)
        for row in rows(await page(category, number=number))
    ]

    assert shown == [spec.key for spec in declared]
    assert "reminders_birthday" in [spec.key for spec in in_category("notifications")]


async def test_every_row_is_its_name_and_one_subtext_line(configured):
    for category in PARENT_GROUPS:
        for section in rows(await page(category)):
            spec = feature(section.accessory.command_key)
            name_line, subtext, *rest = text_of(section).split("\n")
            assert name_line == f"{spec.emoji} **{label(spec)}**", "one emoji, no mark"
            assert subtext.startswith("-# "), "what it does reads as quiet subtext"
            assert command_text(spec, "command.setup.description", "pt-br") in subtext
            assert rest == [], "no health line on the row"


def drawn_emojis(view):
    """The emojis a page draws: in its texts and on its buttons."""
    drawn = [emoji for text in card_texts(view) for emoji in EMOJI.findall(text)]
    for item in walk_items(view):
        if isinstance(item, discord.ui.Button):
            drawn += EMOJI.findall(item.label or "")
            drawn += [str(item.emoji)] if item.emoji else []
    return drawn


@pytest.mark.parametrize("locale", LOCALES)
async def test_no_page_draws_an_emoji_twice(configured, locale):
    """Broke as: the Notificações page drew ▶️ on its YouTube Vídeos row and on its
    Próxima button, the page turns wearing the arrows a feature also wears. Shared
    behaviour: the page turns of `category_view`. Consumer that exposed it:
    notifications_youtube_video (step 52 round 4 critic, SB-1). Guaranteed: no page
    of /configurar draws the same emoji twice, its texts and its buttons alike."""
    pages = [await dashboard(locale)]
    for category in PARENT_GROUPS:
        count = -(-len(in_category(category)) // ViewConstants.SETUP_PAGE_SIZE)
        pages += [await page(category, locale, number) for number in range(count)]

    twice = [
        f"{emoji} x{count}"
        for view in pages
        for emoji, count in Counter(drawn_emojis(view)).items()
        if count > 1
    ]
    assert not twice, twice


async def test_no_row_repeats_its_status_as_a_coloured_circle(configured):
    rendered = "\n".join(card_texts(await page("moderations")))

    assert not [circle for circle in ("🔴", "🟢", "⚪", "🟡") if circle in rendered]


@pytest.mark.parametrize("locale", LOCALES)
async def test_each_feature_says_its_status_in_its_title(configured, locale):
    """Lucas (PR15 round 3) put the status in the title as an emoji; round 4 of
    step 52 writes it as a word before what the feature does (two emojis on one
    line read as noise): Ativa, Pausada, none while not set up."""
    by_key = {
        row.accessory.command_key: row
        for row in rows(await page("moderations", locale))
    }
    expected = {
        "welcome_messages": setup_row_text("welcome_messages", locale, "configured"),
        "default_roles": setup_row_text("default_roles", locale),
        "block_links": setup_row_text("block_links", locale, "paused"),
    }

    assert {key: text_of(by_key[key]) for key in expected} == expected


async def test_the_button_reads_manage_when_set_up_and_set_up_otherwise(configured):
    by_key = {
        row.accessory.command_key: row.accessory
        for row in rows(await page("moderations"))
    }
    start = ml("setup.ui.buttons.start.label", "pt-br")
    manage = ml("setup.ui.buttons.manage.label", "pt-br")

    assert by_key["default_roles"].label == start
    assert by_key["default_roles"].style is discord.ButtonStyle.primary
    assert by_key["welcome_messages"].label == manage
    assert by_key["welcome_messages"].style is discord.ButtonStyle.secondary
    assert by_key["block_links"].label == manage, "a paused feature is still set up"


@pytest.mark.parametrize("locale", LOCALES)
async def test_a_server_with_everything_set_up_is_congratulated(deps, locale):
    """Lucas (PR15 round 3): once every feature is set up, paused ones included,
    the intro congratulates the admin instead of inviting a first setup."""
    seed(deps, enabled=[spec.key for spec in setup_features()], paused=("block_links",))

    intro = [child.content for child in header_of(await dashboard(locale)).children][1]

    assert intro == header(locale, all_configured=True)[1]
    assert intro != header(locale, all_configured=False)[1]


async def test_a_server_with_one_feature_left_keeps_the_first_setup_intro(deps):
    every_key = [spec.key for spec in setup_features()]
    seed(deps, enabled=[key for key in every_key if key != "default_roles"])

    view = await dashboard()

    assert [child.content for child in header_of(view).children] == header("pt-br")


@pytest.mark.parametrize("locale", LOCALES)
async def test_every_page_of_a_crowded_category_fits_discord(crowded, deps, locale):
    pages = -(-CROWDED // ViewConstants.SETUP_PAGE_SIZE)
    counts = []
    for number in range(pages):
        view = await page("moderations", locale, number)
        assert_within_limits(view, f"moderations page {number + 1} {locale}")
        counts.append(len(list(walk_items(view))))

    assert max(counts) <= MAX_COMPONENTS - 5, f"room to spare: {counts}"


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_first_page_of_a_crowded_server_fits_discord(crowded, deps, locale):
    assert_within_limits(await dashboard(locale), f"first page {locale}")


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_category_page_a_setup_ends_on_fits_discord(crowded, deps, locale):
    speaks(locale)
    view = await category_page(GUILD_ID, "moderations", changed="reminders_birthday")

    assert_within_limits(view, f"category page after a setup {locale}")
    assert len(list(walk_items(view))) <= MAX_COMPONENTS - 5


@pytest.mark.parametrize("locale", LOCALES)
async def test_the_settings_screen_fits_discord(deps, locale):
    from app.commands.setup.service import settings_screen

    speaks(locale)
    assert_within_limits(await settings_screen(GUILD_ID), f"settings {locale}")


@pytest.mark.parametrize("locale", LOCALES)
def test_every_category_has_its_page_and_brief_before_a_feature_lands_there(locale):
    """A category no feature uses yet (Comunidade, before its first command) is left
    off the first page and the greeting; its page and its brief are ready for the
    first feature /setup places there, titled by its emoji and its name."""
    for category, emoji in PARENT_GROUPS.items():
        shown = card_texts(category_view(category, [], 0, 1, locale))
        name = ml(f"{TEXTS}.categories.{category}", locale)

        assert shown[0] == f"## {emoji} {name}", category
        assert ml(f"{TEXTS}.category_briefs.{category}", locale) != (
            f"{TEXTS}.category_briefs.{category}"
        )


def test_every_category_a_feature_declares_is_listed_with_its_emoji():
    declared = {command.category for command in setup_features()}

    assert declared <= set(PARENT_GROUPS)
    assert all(PARENT_GROUPS.values())


async def test_a_row_button_opens_the_feature_through_the_setup_dashboard_source(
    scenario_factory, deps, analytics_events
):
    scenario = await configurar(admin(scenario_factory))
    await scenario.click(category_button(scenario, "moderations"))

    await scenario.click(beside(scenario, "default_roles"))

    scenario.expect_mode("setup")
    scenario.expect_message(title_contains=label(feature("default_roles")))
    opened = {
        event["type"]: event["props"].get("source")
        for event in analytics_events
        if event["type"] in ("command.invoked", "feature.setup_opened")
    }
    assert opened == {
        "command.invoked": "setup_dashboard",
        "feature.setup_opened": "setup_dashboard",
    }
    await scenario.finish()


@pytest.mark.parametrize(
    "permissions",
    [
        pytest.param(discord.Permissions(administrator=True), id="administrator"),
        pytest.param(discord.Permissions(manage_guild=True), id="manage-server"),
        pytest.param(None, id="gerente-do-keiko"),
    ],
)
async def test_whoever_may_configure_keiko_sets_a_feature_up_from_configurar(
    configured, scenario_factory, permissions
):
    """Broke as: a moderator with Manage Server and no Administrator got "⚠️ Apenas
    Admins" on /configurar and on every button of it (PR9, D9-04).

    Shared behaviour: `is_guild_admin` (`app/core/utils.py`), the one rule of who
    configures Keiko, read through `may_configure` (`app/core/servers.py`) by
    /configurar and by every button of its card. Consumer that exposed it:
    /configurar opened by a moderator with Manage Server, on the PR9 front-door
    review.

    Guaranteed: whoever holds Administrator or Manage Server, or a role the server
    named among its Tutores do Keiko, opens /configurar, a category of it and a
    feature's setup from that category.
    """
    scenario = admin(scenario_factory)
    if permissions is None:
        [role] = [role for role in scenario.guild.roles if role.name == "Moderator"]
        scenario.user.roles.append(role)
        recorded_server(scenario.db, scenario.guild.id, managers=[str(role.id)])
        permissions = discord.Permissions.none()
    scenario.user.guild_permissions = permissions
    await configurar(scenario)
    await scenario.click(category_button(scenario, "moderations"))

    await scenario.click(beside(scenario, "default_roles"))

    scenario.expect_mode("setup")


async def test_a_birthdays_setup_from_configurar_ends_on_the_notifications(
    scenario_factory, deps
):
    scenario = await configurar(admin(scenario_factory))
    await scenario.click(category_button(scenario, "notifications"))
    await turn_to(scenario, birthdays.FORM)
    await scenario.click(beside(scenario, birthdays.FORM))

    await scenario.confirm()
    await birthdays.complete_settings_card(scenario)
    await scenario.confirm()
    await scenario.finish()

    name = ml(f"{TEXTS}.categories.notifications", "pt-br")
    heading = f"## {PARENT_GROUPS['notifications']} {name}"
    [page] = [
        message
        for message in scenario.live_messages
        if card_texts(message.view)[0] == heading
    ]
    row = text_of(
        next(
            row
            for row in rows(page.view)
            if row.accessory.command_key == birthdays.FORM
        )
    )
    assert row == setup_row_text(birthdays.FORM, "pt-br", "activated")
    assert len(scenario.live_messages) == 2, "the page and the activation card"


@pytest.mark.parametrize(
    "permissions",
    [
        pytest.param(discord.Permissions(administrator=True), id="administrator"),
        pytest.param(discord.Permissions(manage_guild=True), id="manage-server"),
    ],
)
async def test_the_greeting_dashboard_button_sends_the_same_screen(
    configured, scenario_factory, permissions
):
    """A moderator with Manage Server and no Administrator opens it too (PR9, D9-04)."""
    scenario = admin(scenario_factory)
    scenario.user.guild_permissions = permissions
    posted(scenario, GreetingsView("pt-br"))

    await scenario.click("greetings:setup:dashboard")

    answer = last_answer(scenario)
    assert card_texts(scenario.current_message.view)[:2] == header("pt-br")
    assert answer["ephemeral"] is True
    assert answer["components_v2"] and "embed" not in answer, (
        "a Components V2 message carries no embed"
    )


def action_row_buttons(view):
    action_rows = [
        item for item in walk_items(view) if isinstance(item, discord.ui.ActionRow)
    ]
    assert len(action_rows) == 1, "one row of buttons closes the card"
    return list(action_rows[0].children)


async def test_the_button_row_sits_below_the_card_not_inside_it(configured):
    view = await dashboard()

    top_level = list(view.children)
    assert [type(item) for item in top_level] == [
        discord.ui.Container,
        discord.ui.ActionRow,
    ], "the card first, then its buttons outside the coloured frame"
    inside = list(walk_items(top_level[0]))
    assert not any(isinstance(item, discord.ui.ActionRow) for item in inside)
    assert inside[-1].content.startswith("-# • "), "the footer still closes the card"


async def test_the_card_ends_with_help_history_permissions_and_support(configured):
    """Lucas (PR15 round 2, e09): the first button opens the same command list,
    now /comandos, named Comandos."""
    buttons = action_row_buttons(await dashboard())

    assert [(button.label, button.emoji.name) for button in buttons] == [
        (ml("buttons.commands.label", "pt-br"), "📚"),
        (ml("buttons.history.label", "pt-br"), "📜"),
        (ml("buttons.permissions.label", "pt-br"), "🩺"),
        (ml("buttons.support.label", "pt-br"), "💬"),
    ]
    support = buttons[-1]
    assert support.style is discord.ButtonStyle.link
    assert support.url == Commands.SUPPORT_SERVER_URL


async def test_stream_elements_commands_is_listed_on_setup(deps):
    """Broke as: the StreamElements integration was a command nobody found."""
    view = await page("integrations")
    by_key = {row.accessory.command_key: row for row in rows(view)}

    row = by_key["stream_elements_commands"]
    assert text_of(row) == setup_row_text("stream_elements_commands", "pt-br")


async def help_opened(scenario):
    """`/comandos` typed by the scenario's member: the command list on screen."""
    await scenario.run(send_commands, name="/comandos")
    return scenario


async def help_for(scenario_factory, permissions):
    """`/comandos` typed by a member holding `permissions`: the command list on
    screen."""
    scenario = admin(scenario_factory)
    scenario.user.guild_permissions = permissions
    return await help_opened(scenario)


async def listed_command(**wanted):
    """The first command a reader is listed in pt-br with every attribute of `wanted`."""
    return next(
        command
        for command in (await synced_tree()).listed["pt-br"]
        if all(getattr(command, name) == value for name, value in wanted.items())
    )


async def page_listing(scenario, command):
    """The pages of the command list turned until one lists `command`."""
    kind = "message_command" if command.menu else "slash_command"
    line = fill(ml(f"{HELP_LINES}.{kind}", "pt-br"), name=command.name)
    while not any(
        line in field["value"] for field in last_answer(scenario)["embed"]["fields"]
    ):
        await scenario.click(">")


async def test_help_mentions_setup_and_its_button_opens_the_dashboard_for_admins(
    configured, scenario_factory
):
    """Broke as: /help never told an admin that /setup holds every feature."""
    scenario = await help_opened(admin(scenario_factory))
    listing = last_answer(scenario)["embed"]
    dashboard_label = ml("setup.ui.buttons.dashboard.label", "pt-br")
    offered = [
        item
        for item in scenario.current_message.registered_items
        if isinstance(item, discord.ui.Button) and item.label == dashboard_label
    ]

    assert "`/configurar`" in listing["description"]
    assert len(offered) == 1
    await scenario.click(offered[0])
    sent = last_answer(scenario)
    assert card_texts(scenario.current_message.view)[0] == header("pt-br")[0]
    assert sent["ephemeral"] is True


@pytest.mark.parametrize(
    "permissions,offered",
    [
        (discord.Permissions(administrator=True), True),
        (discord.Permissions(manage_guild=True), True),
        (discord.Permissions.none(), False),
    ],
    ids=["administrator", "manage-server", "member"],
)
async def test_the_help_offers_configurar_only_to_whoever_configures_keiko(
    configured, scenario_factory, permissions, offered
):
    """A member's /comandos shows no Configurar, a button that could only tell them
    they may not configure Keiko (PR9, D9-06 A), and its intro does not point them at
    /configurar."""
    scenario = await help_for(scenario_factory, permissions)

    intro = "description" if offered else "overrides.0.description"
    description = last_answer(scenario)["embed"]["description"]
    assert description == copy_text(f"help.ui.records.commands.{intro}", "pt-br")
    setup_command = f"`/{ml('setup.command.slash.name', 'pt-br')}`"
    assert (setup_command in description) is offered
    labels = button_labels(scenario.current_message)
    assert (ml("setup.ui.buttons.dashboard.label", "pt-br") in labels) is offered


async def test_a_picked_command_shows_its_description_and_a_way_back(
    scenario_factory,
):
    personal = "reminders_birthday.command.slash.commands.personal.name"
    birthday = await listed_command(english=f"/{ml(personal, 'en-us')}")
    scenario = await help_for(scenario_factory, discord.Permissions.none())

    await scenario.select_option(birthday.name)

    [field] = last_answer(scenario)["embed"]["fields"]
    assert field["name"] == fill(
        ml(f"{HELP_LINES}.picked", "pt-br"), name=birthday.name
    )
    assert field["value"] == birthday.description
    assert button_labels(scenario.current_message) == [
        ml("buttons.back.label", "pt-br")
    ]


async def test_a_picked_message_menu_says_where_to_find_it(scenario_factory):
    menu = await listed_command(menu=True, audience="everyone")
    scenario = await help_for(scenario_factory, discord.Permissions.none())
    await page_listing(scenario, menu)

    await scenario.select_option(menu.name)

    [field] = last_answer(scenario)["embed"]["fields"]
    assert field["name"] == fill(ml(f"{HELP_LINES}.picked", "pt-br"), name=menu.name)
    assert field["value"].splitlines() == [
        ml(f"{HELP_LINES}.menus_path", "pt-br"),
        fill(ml(f"{HELP_LINES}.message_command", "pt-br"), name=menu.name),
    ]


async def history_of(scenario):
    """The /configurar History button pressed: the fields of the changes it lists."""
    await configurar(scenario)
    await scenario.click("history")
    return last_answer(scenario)["embed"]["fields"]


async def test_the_history_lists_every_feature_newest_first_and_names_each(
    deps, scenario_factory
):
    """The /setup History button: the server's recent changes across features.

    Each feature kept its own history behind its own panel, so an admin who wanted
    to know what changed in the server had to open six panels. Guaranteed: the
    history merges every feature's audit records, newest first, and every change
    is a numbered field named by the feature it happened in.
    """
    seed_history(deps, "welcome_messages", "enabled")
    seed_history(deps, "block_links", "enabled", "paused")

    fields = await history_of(admin(scenario_factory))

    names = [field["name"] for field in fields]
    paused = ml("commands.records.history.lines.paused", "pt-br")
    enabled = ml("commands.records.history.lines.enabled", "pt-br")
    assert names[0] == f"1. {change_label('block_links', 'pt-br')} · {paused}"
    assert [name.split(". ", 1)[0] for name in names] == ["1", "2", "3"]
    welcome = change_label("welcome_messages", "pt-br")
    assert any(name.endswith(f". {welcome} · {enabled}") for name in names)


async def test_the_history_lists_the_server_settings_changed_on_the_settings_screen(
    deps, scenario_factory
):
    """Broke as: a server setting changed on the /setup settings screen was written
    to `events.settings`, a collection nothing read, so the history of /setup never
    showed it. Guaranteed: the history reads the server's changes in one query, the
    settings' among them, each line named by what it changed."""
    seed_history(deps, "block_links", "enabled")
    analytics.record(
        "config.changed",
        guild_id=GUILD_ID,
        cog=Commands.SERVER_SETTINGS_KEY,
        actor=analytics.actor("user", "555"),
        props={"source": "setup_dashboard", "changed_keys": ["language"]},
    )
    await analytics.written()

    fields = await history_of(admin(scenario_factory))

    assert len(fields) == 2, "the setting and the feature, in one list"
    settings = ml("texts.server_settings", "pt-br")
    assert fields[0]["name"].startswith(f"1. {settings} · "), (
        "the settings row is named in plain text, like every feature's row"
    )
    assert fields[1]["name"].startswith(f"2. {change_label('block_links', 'pt-br')} · ")
    assert fields[0]["value"].startswith("<@555> · <t:")


PERMISSIONS_BASE = "setup.ui.cards.permissions"
PROBLEMS = "texts.permissions"


def configure(deps, *documents):
    deps.mongo_client.guild.moderations.insert_one(
        {"guild_id": GUILD_ID, **{form: True for form, _ in documents}}
    )
    for form, document in documents:
        seed_document(deps, form, document)


async def report(server, locale="pt-br"):
    return await permissions_screen(
        guild=server, guild_id=GUILD_ID, user_id="555", locale=locale
    )


def field_name(command_key, locale="pt-br"):
    spec = feature(command_key)
    return f"{spec.emoji} **{label(spec, locale)}**"


def checked_rows(view):
    """Each feature the permissions page checks: its name line and what it says."""
    return [tuple(row.split("\n", 1)) for row in card_rows(view)]


def field_of(view, command_key, locale="pt-br"):
    name = field_name(command_key, locale)
    return next(said for shown, said in checked_rows(view) if shown == name)


def names(permission, locale="pt-br"):
    return ml(f"texts.permission_names.{permission}", locale)


def fine(locale="pt-br"):
    return ml(f"{PERMISSIONS_BASE}.rows.ok.description", locale)


@pytest.fixture
def everything_configured(deps):
    configure(
        deps,
        ("welcome_messages", WELCOME),
        ("default_roles", DEFAULT_ROLES),
        ("block_links", BLOCK_LINKS),
        ("notifications_twitch", TWITCH),
    )


FULL_CHANNELS = {100: EVERYTHING, 101: EVERYTHING, 102: EVERYTHING}


LOW_ROLES = {201: 1, 202: 2}


async def test_a_server_where_keiko_has_everything_reads_as_fine(everything_configured):
    """The /setup Permissions button: what Keiko is missing, feature by feature.

    A missing permission used to show up only when a feature failed: a welcome that
    never arrived, a role that was never given. The report reads each configured
    feature's saved answers through the platform (the channels and roles it names),
    checks what that feature needs there, and says it in the admin's language.

    Guaranteed: a server where Keiko has everything reads as fine for every
    configured feature, in declared order; a missing channel permission names the
    channel and the permission; a deleted channel is reported; a role above Keiko's
    own is reported for auto roles, and a missing server permission is reported;
    the exempt channels and roles of block links need nothing; and a server with
    nothing set up is told there is nothing to check yet.
    """
    view = await report(guild(FULL_CHANNELS, LOW_ROLES))

    checked = [
        "welcome_messages",
        "default_roles",
        "block_links",
        "notifications_twitch",
    ]
    assert checked_rows(view) == [(field_name(key), fine()) for key in checked], (
        "only configured features are checked, in declared order"
    )
    declared = [spec.key for spec in setup_features()]
    assert checked == sorted(checked, key=declared.index)


async def test_a_missing_channel_permission_names_the_channel_and_the_permission(
    everything_configured,
):
    channels = {**FULL_CHANNELS, 101: EVERYTHING - {"embed_links"}}

    value = field_of(await report(guild(channels, LOW_ROLES)), "welcome_messages")

    assert value == fill(
        ml(f"{PROBLEMS}.channel", "pt-br"),
        permission=names("embed_links"),
        channel="<#101>",
    )


async def test_a_deleted_channel_is_reported(everything_configured):
    channels = {100: EVERYTHING, 101: EVERYTHING}

    value = field_of(await report(guild(channels, LOW_ROLES)), "notifications_twitch")

    assert value == ml(f"{PROBLEMS}.channel_gone", "pt-br")


async def test_a_role_above_keiko_and_a_missing_server_permission_are_reported(
    everything_configured,
):
    server = guild(
        FULL_CHANNELS, {201: 1, 202: 20}, server=EVERYTHING - {"manage_roles"}
    )

    value = field_of(await report(server), "default_roles")

    assert value.split("\n") == [
        fill(ml(f"{PROBLEMS}.server", "pt-br"), permission=names("manage_roles")),
        fill(ml(f"{PROBLEMS}.role_above", "pt-br"), role="202"),
    ], "a role above mine is one I cannot give; 201 sits below it"


async def test_the_exempt_channels_and_roles_of_block_links_need_nothing(deps):
    configure(deps, ("block_links", BLOCK_LINKS))

    view = await report(guild({100: set()}, {201: 99}))

    assert field_of(view, "block_links") == fine()


async def test_block_links_without_manage_messages_is_reported(deps):
    configure(deps, ("block_links", BLOCK_LINKS))

    view = await report(guild({100: set()}, server=EVERYTHING - {"manage_messages"}))

    assert names("manage_messages") in field_of(view, "block_links")


async def test_a_server_with_nothing_set_up_has_nothing_to_check(deps):
    view = await report(guild({}))

    assert checked_rows(view) == []
    empty = card_copy(PERMISSIONS_BASE, "pt-br", command_facts(checked=0)).description
    assert empty in card_texts(view)[2], "the intro says there is nothing to check"


def greeting_texts(locale):
    """Every text of the greeting card a server gets in `locale`, top to bottom."""
    return card_texts(GreetingsView(locale))


def greeting_copy(locale):
    """The greeting's card copy in `locale`."""
    told = command_facts(categories=category_lines(locale))
    return card_copy("setup.ui.cards.greeting", locale, told)


def greeting_row(row, locale):
    """The text of the greeting's row `row` in `locale`."""
    told = command_facts(categories=category_lines(locale))
    return card_row_text(f"setup.ui.cards.greeting.rows.{row}", locale, told)


@pytest.mark.parametrize("locale", LOCALES)
def test_the_greeting_is_a_card_with_keiko_beside_its_title(locale):
    """Lucas (GIFs round, 2026-12): the greeting is a welcome to the server, not a
    manual. Keiko's picture sits beside its title and his hello; under a separator
    "O que eu sei fazer" heads a short line per category, then the GIF, then one
    small closing line; no closing report line and no paragraph on how to configure
    Keiko."""
    view = GreetingsView(locale)
    copy = greeting_copy(locale)

    top = header_of(view)
    assert [child.content for child in top.children] == [
        f"## {copy.title}",
        copy.description,
    ]
    assert top.accessory.media.url == picture("default")
    card = view.children[0]
    assert [type(item) for item in card.children] == [
        discord.ui.Section,
        discord.ui.Separator,
        discord.ui.TextDisplay,
        discord.ui.MediaGallery,
        discord.ui.TextDisplay,
    ], "the welcome, what Keiko can do, the GIF and one closing line"
    tricks, closing = greeting_texts(locale)[2:]
    assert tricks == greeting_row("tricks", locale)
    assert tricks.startswith("### ")
    assert closing == greeting_row("closing", locale)
    assert closing.startswith("-# ")


@pytest.mark.parametrize("locale", LOCALES)
def test_the_greeting_offers_setup_help_and_support(locale):
    """Lucas (beta.2 review, PR15 round 4): seven feature buttons crowded the
    greeting, which /setup already lists. Under its card the greeting offers
    Configurar and Comandos, the command list button /configurar carries, and
    Suporte; no language select (GIFs round, 2026-12): the language comes from the
    server's own and changes in /configurar's server settings."""
    card, buttons = GreetingsView(locale).children

    assert isinstance(card, discord.ui.Container)
    assert not any(isinstance(item, discord.ui.Select) for item in walk_items(buttons))
    assert [(button.label, button.emoji.name) for button in buttons.children[:2]] == [
        (ml("setup.ui.buttons.dashboard.label", locale), "🔧"),
        (ml("buttons.commands.label", locale), "📚"),
    ]
    support = buttons.children[2]
    assert support.label == ml("buttons.support.label", locale)
    assert support.url == Commands.SUPPORT_SERVER_URL


@pytest.mark.parametrize("locale", LOCALES)
def test_the_greeting_points_at_help(locale):
    """The closing line invites whoever reads the greeting to call Keiko with
    /ajuda."""
    closing = greeting_texts(locale)[-1]

    assert f"`/{ml('help.command.slash.name', locale)}`" in closing


@pytest.mark.parametrize("locale", LOCALES)
def test_the_greeting_lists_each_category_as_help_does(locale):
    """Lucas (PR15 rounds 3 and 4, GIFs round): each category line is drawn from the
    categories /configurar offers features in, so the two cannot drift, and the
    greeting reads them in the short form /ajuda uses, a few features in plain
    words, then the utility line."""
    lines = "\n".join(greeting_texts(locale)).split("\n")

    for category, emoji in PARENT_GROUPS.items():
        name = ml(f"{TEXTS}.categories.{category}", locale)
        found = [line for line in lines if line.startswith(f"{emoji} **{name}** · ")]
        assert len(found) == (1 if in_category(category) else 0), category
    assert category_lines(locale) in "\n".join(greeting_texts(locale))
    assert not any(line.startswith(("🎮", "🧰")) for line in lines), (
        "no emoji /configurar does not show, no line of no feature"
    )


def drawn_gif(view):
    """The picture a card draws full width, None when it draws none."""
    container = next(
        item for item in view.children if isinstance(item, discord.ui.Container)
    )
    found = [
        item for item in container.children if isinstance(item, discord.ui.MediaGallery)
    ]
    return found[0].items[0].media.url if found else None


def drawn_under(view):
    """What sits right above the picture a card draws: its title, or a text."""
    container = next(
        item for item in view.children if isinstance(item, discord.ui.Container)
    )
    children = list(container.children)
    for above, item in zip(children, children[1:]):
        if isinstance(item, discord.ui.MediaGallery):
            return "title" if isinstance(above, discord.ui.Section) else "text"
    return None


def shown_gif(view):
    """Where a card shows its GIF and from where: full width under its title or
    under its text, small beside its title (`thumbnail`), or nowhere."""
    url = drawn_gif(view)
    if url is not None:
        return drawn_under(view), url

    beside = header_of(view).accessory.media.url
    if beside in (picture("default"), picture("nerd")):
        return None, None

    return "thumbnail", beside


async def greeted(locale, **denied):
    """The greeting Keiko posts on joining a server that speaks `locale`, in a
    channel that denies Keiko what `denied` names: its view and the names of the
    files it carries."""
    speaks(locale)
    server = create_guild()
    server.text_channels[0].denied.update(
        name for name, refused in denied.items() if refused
    )
    await GreetingsView().send(server)
    [message] = server.text_channels[0].get_all_messages()
    return message.view, [attached.filename for attached in message.attachments]


async def opened(screen, scenario_factory, locale):
    """The message `screen` is drawn on for an admin in `locale`, its view and the
    names of the files it carries."""
    if screen == "greeting":
        return await greeted(locale)

    scenario = admin(scenario_factory, locale)
    speaks(locale)
    if screen == "first_page":
        await configurar(scenario)
    elif screen == "invite":
        await scenario.run(send_invite, name="/convidar")
    else:
        scenario.user.guild_permissions = discord.Permissions(
            administrator=screen == "help_admin"
        )
        await scenario.run(send_help, name="/ajuda")
    message = scenario.current_message
    return message.view, [attached.filename for attached in message.attachments]


GIF_SCREENS = {
    "greeting": "setup.ui.cards.greeting",
    "first_page": "setup.ui.cards.dashboard",
    "help_admin": "help.ui.cards.help",
    "help_member": "help.ui.cards.help",
    "invite": "help.ui.cards.invite",
}
GIF_PLACES = {
    "greeting": "text",
    "first_page": "thumbnail",
    "help_admin": "title",
    "help_member": "title",
    "invite": "title",
}


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("screen", GIF_SCREENS)
async def test_the_greeting_the_first_page_and_help_show_their_gif(
    scenario_factory, deps, screen, locale
):
    """Lucas (GIFs round, 2026-12): the greeting Keiko posts on joining a server,
    the first page of /configurar, /ajuda, both for whoever configures Keiko and
    for a member, and /convidar show the GIF their copy declares, in the reader's
    language, and the message carries its file, where the copy places it: on /ajuda
    and /convidar right under the title, on the greeting under what Keiko can do,
    and on the first page small beside the title, in place of Keiko's picture."""
    view, carried = await opened(screen, scenario_factory, locale)
    named = gif_of(GIF_SCREENS[screen], locale)

    assert shown_gif(view) == (GIF_PLACES[screen], f"attachment://{named}")
    assert carried == [named]


async def test_only_the_first_page_draws_its_gif_and_voltar_draws_it_again(
    configured, scenario_factory
):
    """Lucas (GIFs round, 2026-12): the GIF belongs to the first page of
    /configurar, small beside its title; a category's page and the server settings
    keep Keiko's picture, and their Voltar draws the first page with its GIF and
    the file again."""
    scenario = admin(scenario_factory)
    speaks("pt-br")
    await configurar(scenario)
    named = f"attachment://{gif_of('setup.ui.cards.dashboard', 'pt-br')}"
    seen = []

    for opens in (
        lambda: category_button(scenario, "moderations"),
        lambda: beside_text(
            scenario, ml("setup.ui.cards.dashboard.rows.settings.title", "pt-br")
        ),
    ):
        await scenario.click(opens())
        seen.append(shown_gif(scenario.current_message.view))
        await scenario.click(ml("buttons.back.label", "pt-br"))
        carried = [
            attached.filename for attached in scenario.current_message.attachments
        ]
        seen.append((*shown_gif(scenario.current_message.view), carried))

    first = ("thumbnail", named, [named.removeprefix("attachment://")])
    assert seen == [(None, None), first, (None, None), first]


async def test_a_greeting_where_keiko_may_not_attach_files_comes_without_its_gif(deps):
    """A server whose channel lets Keiko write but not attach files still gets the
    greeting, the same card without its GIF."""
    view, carried = await greeted("pt-br", attach_files=True)

    assert drawn_gif(view) is None
    assert carried == []
    assert card_texts(view) == greeting_texts("pt-br")


def test_a_card_whose_message_may_carry_no_file_keeps_its_own_picture():
    """A card whose copy places its GIF beside the title, drawn for a message that
    may carry no file, keeps the component's own picture there and carries none."""
    told = command_facts(all_configured=True)
    copy = card_copy("setup.ui.cards.dashboard", "pt-br", told)
    own = component_picture("setup_dashboard")

    card = card_head(component_frame("setup_dashboard"), copy, own, pictured=False)

    view = discord.ui.LayoutView()
    view.add_item(card.container)
    assert (header_of(view).accessory.media.url, card.files) == (own, ())


@pytest.mark.parametrize("screen", ["greeting", "first_page", "help_admin"])
async def test_a_gif_with_words_comes_in_the_servers_language(
    scenario_factory, deps, screen
):
    """The GIFs of the greeting, /ajuda and the first page of /configurar have words
    in them, so, like a feature's intro, a server that speaks English gets the
    English file and one that speaks Portuguese the Portuguese one."""
    shared = Path(i18n.block(GIF_SCREENS[screen], Card).media)
    carried = {}
    for locale in LOCALES:
        _view, carried[locale] = await opened(screen, scenario_factory, locale)

    assert carried == {
        locale: [f"{shared.stem}.{locale}{shared.suffix}"] for locale in LOCALES
    }


@pytest.mark.parametrize("locale", LOCALES)
async def test_once_kept_the_gifs_of_help_and_the_first_page_go_by_link(
    configured, scenario_factory, monkeypatch, locale
):
    """Once the pictures are kept uploaded (at startup), one link for each language's
    file, /ajuda and the first page of /configurar draw their GIF from the link of
    the reader's language and upload no file; the greeting, which stays in its
    channel longer than a link lives, still carries its own."""
    from app.core import images
    from app.forms.discord.callbacks import keep_setup_pictures

    async def uploaded(assets):
        return [f"https://cdn.example.com/kept/{asset.filename}" for asset in assets]

    monkeypatch.setattr(images, "upload_files", uploaded)
    await keep_setup_pictures()

    for screen in ("first_page", "help_admin", "greeting"):
        view, carried = await opened(screen, scenario_factory, locale)
        named = gif_of(GIF_SCREENS[screen], locale)
        if screen == "greeting":
            assert (shown_gif(view), carried) == (
                ("text", f"attachment://{named}"),
                [named],
            )
        else:
            assert (shown_gif(view), carried) == (
                (GIF_PLACES[screen], f"https://cdn.example.com/kept/{named}"),
                [],
            )


@pytest.mark.parametrize(
    "system, closed, lands",
    [
        pytest.param(2, False, 2, id="its-system-channel"),
        pytest.param(2, True, 0, id="system-channel-closed-to-keiko"),
        pytest.param(None, False, 0, id="no-system-channel"),
    ],
)
async def test_the_greeting_lands_in_the_system_channel_when_keiko_may_write_there(
    deps, system, closed, lands
):
    """D9-02 A (PR9): the greeting goes where Discord posts its own welcome
    messages, the server's system channel, when Keiko may write there; otherwise in
    the first channel he may write in, as before."""
    speaks("pt-br")
    server = create_guild()
    server.system_channel = None if system is None else server.text_channels[system]
    if closed:
        server.system_channel.denied.add("send_messages")

    await GreetingsView().send(server)

    posted = [len(channel.get_all_messages()) for channel in server.text_channels]
    assert posted == [int(index == lands) for index in range(len(posted))]


async def test_a_language_pick_turns_an_old_embed_greeting_into_the_card(
    scenario_factory, deps
):
    """A greeting posted before PR9 is an embed above the language select, which the
    view of old greetings still answers: the first pick turns that message into the
    card in the language picked, its GIF and its file included, with no embed left
    on it."""
    scenario = admin(scenario_factory)
    old = scenario.post(
        LegacyGreetingButtons(), embed=discord.Embed(title="Hello, I'm Keiko")
    )

    await scenario.select_option("pt-BR")

    copy = greeting_copy("pt-br")
    named = gif_of("setup.ui.cards.greeting", "pt-br")
    assert old.embeds == []
    assert card_texts(old.view)[:2] == [f"## {copy.title}", copy.description]
    assert shown_gif(old.view) == ("text", f"attachment://{named}")
    assert [attached.filename for attached in old.attachments] == [named]
    assert last_answer(scenario)["components_v2"]


async def test_a_language_pick_where_keiko_may_not_attach_files_draws_no_gif(
    scenario_factory, deps
):
    """An old greeting in a channel where Keiko may not attach files turns into the
    same card without its GIF, and the message carries no file."""
    scenario = admin(scenario_factory)
    scenario.guild.text_channels[0].denied.add("attach_files")
    old = scenario.post(
        LegacyGreetingButtons(), embed=discord.Embed(title="Hello, I'm Keiko")
    )

    await scenario.select_option("pt-BR")

    assert card_texts(old.view) == greeting_texts("pt-br")
    assert drawn_gif(old.view) is None
    assert old.attachments == []


async def test_an_old_greeting_discord_will_not_turn_into_the_card_answers_privately(
    scenario_factory, deps
):
    """Discord may refuse to turn an embed message into a Components V2 one: the
    clicker then gets the card in the language picked, only for them and without its
    GIF or its file, and the old greeting stays as it was."""
    scenario = admin(scenario_factory)
    old = scenario.post(
        LegacyGreetingButtons(), embed=discord.Embed(title="Hello, I'm Keiko")
    )
    scenario.discord_refuses("response.edit_message", times=1)

    await scenario.select_option("pt-BR")

    copy = greeting_copy("pt-br")
    answer = last_answer(scenario)
    assert (answer["kind"], answer["ephemeral"], answer["components_v2"]) == (
        "send",
        True,
        True,
    )
    private = scenario.current_message
    assert card_texts(private.view)[:2] == [f"## {copy.title}", copy.description]
    assert (drawn_gif(private.view), private.attachments) == (None, [])
    assert old.embeds != []


@pytest.mark.parametrize("locale", LOCALES)
def test_a_refused_setting_has_a_message_for_each_server_setting_only(locale):
    """The mention left the server settings, and its refusal stayed behind."""
    prefix = "setup.ui.errors.refused_"
    refused = {
        key[len(prefix) :].split(".")[0]
        for key in i18n.keys(locale)
        if key.startswith(prefix)
    }

    assert sorted(refused) == ["language", "managers", "prefix", "timezone"]


@pytest.mark.shared_contract("setup_features")
def test_every_button_an_old_greeting_carries_still_answers():
    """Greetings already posted keep one button per feature: Discord sends back
    only the custom_id, so a button no registered view owns would fail with
    "This interaction failed". Guaranteed: the views registered at start-up own
    every id a greeting ever carried, and each feature id opens that feature."""
    owned = {
        item.custom_id: item
        for view in greeting_views()
        for item in walk_items(view)
        if isinstance(item, (discord.ui.Button, discord.ui.Select))
    }
    for spec in setup_features():
        button = owned[f"greetings:setup:{spec.key}"]
        assert button.command_key == spec.key
    for custom_id in (
        "greetings:setup:dashboard",
        "greetings:commands",
        "greetings:language_select",
    ):
        assert custom_id in owned, custom_id
    assert all(view.is_persistent() for view in greeting_views()), (
        "discord.py registers only a view with no timeout and an id on every control"
    )


async def test_the_greeting_help_button_opens_the_command_list(scenario_factory, deps):
    scenario = admin(scenario_factory)
    posted(scenario, GreetingsView("pt-br"))

    await scenario.click("greetings:commands")

    answer = last_answer(scenario)
    assert answer["ephemeral"] is True
    assert answer["embed"]["title"] == ml("help.ui.records.commands.title", "pt-br")


async def test_an_old_greeting_feature_button_opens_its_feature(scenario_factory, deps):
    scenario = admin(scenario_factory)
    scenario.post(LegacyGreetingButtons())

    await scenario.click("greetings:setup:default_roles")

    answer = last_answer(scenario)
    scenario.expect_mode("setup")
    assert answer["ephemeral"] is True
    scenario.expect_message(title_contains=label(feature("default_roles")))
    assert button_labels(scenario.current_message) == [
        ml("buttons.configure.label", "pt-br"),
    ]


@pytest.mark.shared_contract("setup_features")
@pytest.mark.parametrize("locale", LOCALES)
def test_the_greeting_fits_discord_rows(locale):
    """Broke as: every button was pinned to row 0, which fits five. The card holds
    its select and its buttons in rows of their own, and stays inside Discord's
    forty components and 4000 characters with every feature /configurar offers."""
    assert_within_limits(GreetingsView(locale), f"greeting card ({locale})")


async def test_the_first_page_reads_each_feature_document_once(configured, monkeypatch):
    """The congratulation needs every feature's state, so the first page reads
    each feature document once, all of them together."""
    from app.data import data

    read = []
    cogs = data().guild_cogs
    original = cogs.find_cog_by_guild_id

    async def counted(guild_id, command_key):
        read.append(command_key)
        return await original(guild_id, command_key)

    monkeypatch.setattr(cogs, "find_cog_by_guild_id", counted)
    await setup_dashboard(GUILD_ID)

    assert sorted(read) == sorted(spec.key for spec in setup_features())
