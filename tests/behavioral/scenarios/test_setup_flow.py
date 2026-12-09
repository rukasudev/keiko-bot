"""Behavioral scenarios: /configurar, paged by category, from its first page down.

Every click edits the same message: the first page opens a category, a category
turns its pages and goes back, the server settings save each value and draw
themselves again (in the new language at once), every screen speaks the server's
language and only an admin changes anything, and a setup started here ends back on
the category page that holds the feature, marked as just turned on, while the
first screen of that setup offers Voltar back to the page it came from.
"""

from dataclasses import replace
from types import SimpleNamespace
from itertools import cycle, islice

import discord
import pytest

from app.commands.setup.service import (
    PARENT_GROUPS,
    category_page,
    change_setting,
    command_facts,
    open_setup_dashboard,
    settings_screen,
)
from app.constants import Commands
from app.core import cache
from app.core.servers import shows_invite
from app.core.commands import setup_features
from app.core.utils import command_text, fill, ml
from app.data import data
from app.core.emoji import without_leading_emoji
from app.ui.embed import card_copy, standard_footer
from tests.behavioral.flows import roles
from tests.behavioral.flows.common import GUILD_ID, seed_document
from tests.behavioral.harness import locators
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.events import day_count
from tests.generators.moderations import recorded_server, seed_cog
from tests.helpers.activation import activation_cards, card_lines, setup_row_text
from tests.helpers.components import button_beside
from tests.mocks.discord import create_guild, create_member

pytestmark = pytest.mark.behavioral

LOCALE = "pt-br"
BASE = "setup"
DAYS = Commands.FEATURE_STATS_DAYS
SETTINGS = f"{BASE}.ui.cards.settings"
BACK = ml("buttons.back.label", LOCALE)
MANAGE = ml(f"{BASE}.ui.buttons.manage.label", LOCALE)
ACTIVATED = ml("commands.responses.enabled.title", LOCALE)
ACTIVATION_LINE = ml("commands.responses.enabled.description", LOCALE).split("**")[0]


def _admin_scenario(scenario_factory, locale=LOCALE, denied=()):
    guild = create_guild()
    guild.me.guild_permissions = discord.Permissions.all()
    guild.me.guild_permissions.update(**{name: False for name in denied})
    user = create_member(guild, id=555, name="Admin")
    user.guild_permissions = discord.Permissions.all()
    return scenario_factory(locale=locale, guild=guild, user=user)


async def _configurar(scenario):
    return await scenario.run(open_setup_dashboard, "slash", name="/configurar")


def _sections(message):
    return [
        item
        for item in locators.walk_items(message.view)
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Button)
    ]


def _text(section):
    return "\n".join(
        child.content
        for child in section.children
        if isinstance(child, discord.ui.TextDisplay)
    )


def _texts(message):
    return [
        item.content
        for item in locators.walk_items(message.view)
        if isinstance(item, discord.ui.TextDisplay)
    ]


def _labels(message):
    return [
        item.label
        for item in locators.clickable_items(message)
        if isinstance(item, discord.ui.Button)
    ]


def _beside_section(message, wanted):
    return next(section for section in _sections(message) if wanted in _text(section))


def _button(message, label):
    return next(
        item
        for item in locators.clickable_items(message)
        if isinstance(item, discord.ui.Button) and item.label == label
    )


def _category(name, locale=LOCALE):
    return f"**{ml(f'texts.categories.{name}', locale)}**"


def _category_title(name, locale=LOCALE):
    return ml(f"texts.categories.{name}", locale)


def _page_note(page, pages, locale=LOCALE):
    closing = standard_footer(locale).removeprefix("• ")
    note = ml("texts.page_footer", locale)
    return fill(note, page_number=page, page_count=pages, closing=closing)


def _feature_name(key, locale=LOCALE):
    spec = next(spec for spec in setup_features() if spec.key == key)
    return command_text(spec, "command.setup.label", locale)


def _admin_only(locale=LOCALE):
    return ml("commands.responses.admin_only.title", locale)


@pytest.fixture
def six_moderations(monkeypatch):
    """Six features in moderations: one page and a second one with two rows."""
    from app.commands.setup import service as setup

    rows = [
        (replace(spec, category="moderations"), "pending")
        for spec in islice(cycle(setup_features()), 6)
    ]

    async def states(guild_id):
        return rows

    monkeypatch.setattr(setup, "_states", states)
    return rows


async def test_the_first_page_opens_a_category_turns_its_pages_and_comes_back(
    scenario_factory, six_moderations
):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = scenario.current_message

    await scenario.click(button_beside(message, _category("moderations")))

    assert scenario.current_message is message, "the same message"
    assert any(_page_note(1, 2) in text for text in _texts(message))
    assert not any(f"{_page_note(1, 2)}s" in text for text in _texts(message))
    assert len(_sections(message)) == 4
    assert [event["kind"] for event in scenario.outputs[-2:]] == [
        "defer",
        "edit_original",
    ]
    previous = _button(message, ml("buttons.previous_page.label", LOCALE))
    assert previous.disabled and previous.style is discord.ButtonStyle.primary

    following = ml("buttons.next_page.label", LOCALE)
    await scenario.click(_button(message, following))

    assert len(_sections(message)) == 2
    assert _button(message, following).disabled
    assert _labels(message)[-1] == BACK, "Voltar comes last"
    assert _button(message, BACK).style is discord.ButtonStyle.secondary, "grey, always"

    await scenario.click(_button(message, BACK))

    assert _category("moderations") in _text(_sections(message)[1])
    assert scenario.current_message is message
    assert len([event for event in scenario.outputs if event["kind"] == "send"]) == 1


@pytest.mark.parametrize(
    "label,title,description",
    [
        (
            "buttons.commands.label",
            "help.ui.records.commands.title",
            "help.ui.records.commands.description",
        ),
        (
            "buttons.history.label",
            "setup.ui.records.history.title",
            "setup.ui.records.history.empty",
        ),
    ],
    ids=["commands", "history"],
)
async def test_each_card_button_answers_privately_with_its_screen(
    scenario_factory, deps, label, title, description
):
    scenario = await _configurar(_admin_scenario(scenario_factory))

    await scenario.click(_button(scenario.current_message, ml(label, LOCALE)))

    answer = scenario.outputs[-1]
    assert answer["ephemeral"] is True
    assert answer["embed"]["title"] == ml(title, LOCALE)
    first_line = ml(description, LOCALE).split("\n")[0].strip()
    assert answer["embed"]["description"].startswith(first_line)


def _permissions_page(message, locale=LOCALE):
    """What the permissions page shows on `message`: where it lives, its title."""
    copy = card_copy(f"{BASE}.ui.cards.permissions", locale, command_facts(checked=0))
    texts = _texts(message)
    return texts[0] == f"-# {copy.place}" and texts[1].startswith(f"## {copy.title}")


async def test_permissoes_says_where_it_lives_and_voltar_draws_the_first_page(
    scenario_factory, deps
):
    """Lucas (D275): a page a shortcut may open must still teach where it lives.
    /configurar's Permissões draws the page over the first page, a line above its
    title naming its place (`/configurar` › Permissões), and its grey Voltar draws
    the first page again on the same message."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = scenario.current_message

    await scenario.click(_button(message, ml("buttons.permissions.label", LOCALE)))

    assert _permissions_page(message)
    assert _labels(message) == [BACK]
    assert _button(message, BACK).style is discord.ButtonStyle.secondary
    await scenario.click(_button(message, BACK))
    assert _texts(message)[0].startswith(f"## {ml(f'{BASE}.ui.cards.dashboard.title', LOCALE)}")
    assert len([event for event in scenario.outputs if event["kind"] == "send"]) == 1


async def test_a_permission_note_opens_the_page_whose_voltar_leads_to_configurar(
    scenario_factory, deps
):
    """Estatísticas' note on deliveries refused for a missing permission keeps
    naming Permissões on `/configurar` and carries 🩺 Permissões: it opens the
    page on a message of its own, which says where it lives, and its Voltar draws
    /configurar's first page there, never the statistics again."""
    roles.seed(deps)
    day_count(
        deps.mongo_client,
        guild_id=GUILD_ID,
        key=roles.FORM,
        event="value_blocked_by_permission",
    )
    scenario = _admin_scenario(scenario_factory)
    await scenario.start_command(roles.FORM)
    await scenario.click(ml("buttons.stats.label", LOCALE))
    stats = scenario.live_messages[-1]
    note = fill(ml("texts.recent.refused_one.text", LOCALE), count=1, days=DAYS)
    assert stats.embeds[0].description.split("\n\n")[-2] == note

    await scenario.click(ml("buttons.permissions.label", LOCALE), on=stats)

    page = scenario.live_messages[-1]
    assert page is not stats and _permissions_page(page)
    await scenario.click(_button(page, BACK), on=page)
    assert _texts(page)[0].startswith(f"## {ml(f'{BASE}.ui.cards.dashboard.title', LOCALE)}")


async def test_a_category_with_one_page_offers_only_voltar(scenario_factory, deps):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = scenario.current_message

    await scenario.click(button_beside(message, _category("integrations")))

    assert not any(_page_note(1, 1) in text for text in _texts(message)), (
        "one page, no count"
    )
    rows = [
        item for item in message.view.children if isinstance(item, discord.ui.ActionRow)
    ]
    assert [button.label for button in rows[-1].children] == [BACK]
    assert rows[-1].children[0].style is discord.ButtonStyle.secondary, "grey, always"


async def test_every_configurar_screen_speaks_the_server_language(
    scenario_factory, deps
):
    """Lucas (PR15 round 2, f01): inside a server every Keiko string follows the
    language the server saved, not the language of the admin's Discord."""
    scenario = _admin_scenario(scenario_factory, locale="en-us")
    recorded_server(deps.mongo_client, scenario.guild.id, language="pt-br")
    scenario = await _configurar(scenario)
    message = scenario.current_message

    assert ml(f"{BASE}.ui.cards.dashboard.title", LOCALE) in _texts(message)[0]
    await scenario.click(button_beside(message, _category("moderations")))
    assert _category_title("moderations") in _texts(message)[0]
    await scenario.click(_button(message, BACK))
    await _open_settings(scenario)
    assert ml(f"{SETTINGS}.title", LOCALE) in _texts(message)[0]


async def test_a_member_is_told_in_the_server_language_that_configurar_needs_an_admin(
    scenario_factory, deps
):
    guild = create_guild()
    member = create_member(guild, id=556, name="Member")
    member.guild_permissions = discord.Permissions.none()
    scenario = scenario_factory(locale="en-us", guild=guild, user=member)
    recorded_server(deps.mongo_client, guild.id, language="pt-br")

    await _configurar(scenario)

    assert _texts(scenario.live_messages[-1])[0] == f"## {_admin_only('pt-br')}"


async def _open_settings(scenario):
    message = scenario.current_message
    await scenario.click(
        button_beside(message, ml(f"{BASE}.ui.cards.dashboard.rows.settings.title", LOCALE))
    )
    return message


def _saved(deps):
    document = deps.mongo_client.guild.settings.find_one({"_id": GUILD_ID})
    return document["options"]


def _selects(message):
    return [
        item
        for item in locators.walk_items(message.view)
        if isinstance(item, (discord.ui.Select, discord.ui.RoleSelect))
    ]


def _placeholders(locale):
    return [
        ml(f"{SETTINGS}.rows.{row}.placeholder", locale)
        for row in ("language", "timezone", "prefix", "managers", "invite")
    ]


def _select(message, row, locale=LOCALE):
    placeholder = ml(f"{SETTINGS}.rows.{row}.placeholder", locale)
    return next(select for select in _selects(message) if select.placeholder == placeholder)


async def test_the_settings_screen_quotes_each_value_under_its_name(
    scenario_factory, deps
):
    """Lucas (PR15 round 2, e12 and e17): values read as quotes, as the
    configuration cards show them, each with one line on what it is for; since
    round 4 of step 52 that line sits right under the name, as on a setup card,
    and since round 5 the value keeps its flag in front of it, as round 3 drew it
    (the owner: "volte com os emojis")."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    assert _texts(message)[2:5] == [
        "🌐 **Idioma**\nA língua que eu falo neste servidor\n> 🇧🇷 Português",
        "🕒 **Fuso horário**\n"
        "O fuso que eu sigo nos novos lembretes, como os de aniversário\n"
        "> 🇧🇷 Brasil (UTC-3)",
        "⌨️ **Prefixo**\nEu respondo no chat a comandos como `ks!ping`\n> `ks!`",
    ]


@pytest.mark.parametrize(
    "locale,line",
    [
        (
            "pt-br",
            "⌨️ **Prefixo**\nEu respondo no chat a comandos como `k?ping`\n> `k?`",
        ),
        (
            "en-us",
            "⌨️ **Prefix**\nI answer commands like `k?ping` in the chat\n> `k?`",
        ),
    ],
)
async def test_the_prefix_line_names_the_servers_own_prefix(
    scenario_factory, deps, locale, line
):
    recorded_server(deps.mongo_client, GUILD_ID, language=locale, prefix="k?")
    cache.reset()

    view = await settings_screen(GUILD_ID)

    texts = [
        item.content
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.TextDisplay)
    ]
    assert texts[4] == line


async def test_the_settings_screen_has_no_mention_row(scenario_factory, deps):
    """Lucas (PR15 round 2, e15): who a message mentions is chosen per
    notification, so the server settings no longer hold a mention; the one role
    select is the Gerentes do Keiko's."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    assert not any("@everyone" in text for text in _texts(message))
    roles = [
        select
        for select in _selects(message)
        if isinstance(select, discord.ui.RoleSelect)
    ]
    assert roles == [_select(message, "managers")]
    assert [select.placeholder for select in _selects(message)] == _placeholders(LOCALE)


async def test_the_prefix_is_picked_from_the_closed_list_in_order(
    scenario_factory, deps
):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    prefix = _select(message, "prefix")
    assert [option.value for option in prefix.options] == list(Commands.SERVER_PREFIXES)
    assert [option.label for option in prefix.options] == list(Commands.SERVER_PREFIXES)
    assert _labels(message) == [BACK], "no modal to type a prefix"


@pytest.mark.parametrize(
    "target,value,key,shown",
    [
        ("language", "en-us", Commands.SERVER_LANGUAGE_KEY, "> 🇺🇸 English"),
        ("timezone", "Asia/Tokyo", Commands.SERVER_TIMEZONE_KEY, "> 🇯🇵 Japão (UTC+9)"),
        ("prefix", "ke?", Commands.SERVER_PREFIX_KEY, "> `ke?`"),
    ],
)
async def test_the_settings_screen_saves_a_value_and_draws_it_again(
    scenario_factory, deps, analytics_events, target, value, key, shown
):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    await scenario.select_option(
        value, target=ml(f"{SETTINGS}.rows.{target}.placeholder", LOCALE)
    )

    assert _saved(deps)[key] == value
    assert scenario.current_message is message
    assert any(shown in text for text in _texts(message)), "the new value is shown"
    changed = [event for event in analytics_events if event["type"] == "config.changed"]
    assert [(event["cog"], event["props"]) for event in changed] == [
        (
            Commands.SERVER_SETTINGS_KEY,
            {"source": "setup_dashboard", "changed_keys": [key], "changed_count": 1},
        )
    ]
    history = deps.mongo_client.events.changes.find(
        {"guild_id": GUILD_ID, "cog": Commands.SERVER_SETTINGS_KEY}, {"_id": False}
    )
    assert [record["type"] for record in history] == ["config.changed"]


async def test_a_new_language_redraws_the_settings_screen_in_it_at_once(
    scenario_factory, deps
):
    """Lucas (PR15 round 2, e12): after picking English the admin reads the
    screen in English, without opening it again."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    await scenario.select_option("en-us", target=_placeholders(LOCALE)[0])

    texts = _texts(message)
    assert ml(f"{SETTINGS}.title", "en-us") in texts[0]
    assert texts[2:5] == [
        "🌐 **Language**\nThe language I speak in this server\n> 🇺🇸 English",
        "🕒 **Time zone**\n"
        "The time zone I use for new reminders, like birthdays\n"
        "> 🇧🇷 Brazil (UTC-3)",
        "⌨️ **Prefix**\nI answer commands like `ks!ping` in the chat\n> `ks!`",
    ]
    assert [select.placeholder for select in _selects(message)] == _placeholders(
        "en-us"
    )
    assert _labels(message) == [ml("buttons.back.label", "en-us")]


async def test_only_an_admin_changes_a_setting(scenario_factory, deps):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)
    scenario.user.guild_permissions = discord.Permissions.none()

    await scenario.select_option("en-us", target=_placeholders(LOCALE)[0])

    assert _saved(deps)[Commands.SERVER_LANGUAGE_KEY] == "pt-br"
    assert _texts(scenario.live_messages[-1])[0] == f"## {_admin_only()}"
    assert scenario.current_message is message


async def test_voltar_on_the_settings_screen_goes_back_to_the_first_page(
    scenario_factory, deps
):
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)

    await scenario.click(_button(message, BACK))

    assert _category("moderations") in _text(_sections(message)[1])


def _configure(deps, key, document=None, enabled=True):
    seed_cog(
        deps.mongo_client,
        key,
        {**(document or {}), "guild_id": GUILD_ID, Commands.ENABLED_KEY: enabled},
    )


async def test_a_category_row_is_its_name_and_what_it_does_without_a_health_line(
    scenario_factory, deps
):
    """Lucas (PR15 round 2, e10): the health line crowded the rows; how a
    feature did in the last days moves to its manager's statistics."""
    _configure(deps, "block_links")
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = scenario.current_message

    await scenario.click(button_beside(message, _category("moderations")))

    row = _text(_beside_section(message, _feature_name("block_links")))
    assert row == setup_row_text("block_links", LOCALE, "configured")


async def test_a_paused_feature_offers_no_despausar_on_its_category_page(
    scenario_factory, deps
):
    """Lucas (PR15 round 2, e10): pausing and unpausing live on the feature's
    panel only; the category page keeps Gerenciar beside a paused feature."""
    _configure(deps, "block_links", enabled=False)
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = scenario.current_message

    await scenario.click(button_beside(message, _category("moderations")))

    assert ml("buttons.unpause.label", LOCALE) not in _labels(message)
    assert button_beside(message, _feature_name("block_links")).label == MANAGE


async def _set_up_default_roles(scenario):
    """Auto roles set up from its intro, the roles left for later on the question
    the save asks on the setup's own message: that message, which the save gives
    back once answered."""
    await scenario.confirm()
    await roles.done_with_member_roles(scenario)
    drawn_on = scenario.current_message
    await scenario.confirm()
    await scenario.cancel()
    return drawn_on


def _state_line(message, key):
    return _text(_beside_section(message, _feature_name(key))).split("\n")[1]


def _state_of(state, key="default_roles"):
    return setup_row_text(key, LOCALE, state).split("\n")[1]


async def test_a_setup_from_configurar_ends_on_its_category_marked_just_turned_on(
    scenario_factory, deps
):
    """Lucas (PR15 round 3, item 4): no "Ativei" line and no suggestion on the
    first page; the admin lands back on the category page that holds the
    feature, whose row says it was just turned on, for that render only."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    await scenario.click(button_beside(scenario.current_message, _category("moderations")))
    await scenario.click(
        button_beside(scenario.current_message, _feature_name("default_roles"))
    )

    message = await _set_up_default_roles(scenario)

    assert message in scenario.live_messages, "the admin keeps the setup's message"
    texts = _texts(message)
    assert _category_title("moderations") in texts[0], "the category page"
    assert _state_line(message, "default_roles") == _state_of("activated")
    assert button_beside(message, _feature_name("default_roles")).label == MANAGE
    assert not any(ACTIVATION_LINE in text or text.startswith("💡") for text in texts)
    assert not [
        event
        for event in scenario.outputs
        if (event.get("embed") or {}).get("title") == ACTIVATED
    ]
    assert await data().guild_cogs.find_cog_by_guild_id(GUILD_ID, "default_roles")

    await scenario.click(_button(message, BACK), on=message)
    await scenario.click(button_beside(message, _category("moderations")), on=message)

    assert _state_line(message, "default_roles") == _state_of("configured"), "not stored"


def _category_description(change, key="default_roles", category="moderations"):
    facts = command_facts(
        emoji=PARENT_GROUPS[category],
        name=_category_title(category),
        change=change,
        feature=_feature_name(key) if change != "none" else "",
    )
    return card_copy(f"{BASE}.ui.cards.category", LOCALE, facts).description


def _feedback_cards(scenario, key):
    title = ml(f"commands.responses.{key}.title", LOCALE)
    return [
        message
        for message in scenario.live_messages
        if any(title in text for text in _texts(message))
    ]


async def test_configurar_tells_a_feature_turned_on_changed_and_off_where_it_happened(
    scenario_factory, deps
):
    """Lucas (step 52 round 7): turned on from /configurar, the category page says so
    once under its description and the activation card goes to the chat on a message
    of its own; an edit saved on the panel says so once under the panel's
    description, with no message; turned off from that panel, its message becomes the
    category page saying so once, and the deactivation card goes to the chat."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    await scenario.click(button_beside(scenario.current_message, _category("moderations")))
    await scenario.click(
        button_beside(scenario.current_message, _feature_name("default_roles"))
    )

    page = await _set_up_default_roles(scenario)

    assert _category_description("enabled") in _texts(page)
    [activation] = activation_cards(scenario, LOCALE)
    [told] = _feedback_cards(scenario, "enabled")
    assert told is not page and told.ephemeral
    assert activation["message"] == scenario.alias(told)

    await scenario.click(_button(page, BACK), on=page)
    await scenario.click(button_beside(page, _category("moderations")), on=page)

    assert _category_description("none") in _texts(page), "said once"
    assert _category_description("enabled") not in _texts(page)

    await scenario.click(button_beside(page, _feature_name("default_roles")), on=page)
    await scenario.click("section:default_roles_config/default_roles")
    before = len(scenario.live_messages)
    await scenario.select_option("Moderator", target="default_roles")

    named = copy_text(
        "default_roles.form.steps.default_roles_config.sections.default_roles.label",
        LOCALE,
    )
    saved = fill(ml("texts.panel_saved", LOCALE), setting=without_leading_emoji(named))
    panel = scenario.current_message
    assert any(saved in text for text in _texts(panel))
    assert len(scenario.live_messages) == before, "an edit sends no message"

    await scenario.click("section:default_roles_config/default_roles")
    await scenario.go_back()

    assert not any(saved in text for text in _texts(scenario.current_message))

    panel = scenario.current_message
    await scenario.click("disable")
    await scenario.click("delete_all")

    assert _category_description("disabled") in _texts(panel)
    [told] = _feedback_cards(scenario, "disabled")
    assert told is not panel and told.ephemeral
    assert not await data().guild_cogs.find_cog_by_guild_id(GUILD_ID, "default_roles")
    await scenario.finish()


async def test_the_ending_opens_the_page_of_its_category_that_holds_the_feature(
    scenario_factory, six_moderations
):
    activated = six_moderations[-1][0].key
    view = await category_page(GUILD_ID, "moderations", changed=activated)

    texts = "\n".join(
        item.content
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.TextDisplay)
    )
    assert _page_note(2, 2) in texts.split("\n")[-1], "the page reads in the footer"
    assert setup_row_text(activated, LOCALE, "activated") in texts


async def test_the_last_setup_left_ends_on_its_category_then_the_first_page_congratulates(
    scenario_factory, deps
):
    """Lucas (PR15 round 3): the last feature set up ends on its category page
    like the others, and Voltar shows the first page congratulating the admin."""
    for spec in setup_features():
        if spec.key != "default_roles":
            _configure(deps, spec.key)
    scenario = await _configurar(_admin_scenario(scenario_factory))
    await scenario.click(button_beside(scenario.current_message, _category("moderations")))
    await scenario.click(
        button_beside(scenario.current_message, _feature_name("default_roles"))
    )

    message = await _set_up_default_roles(scenario)

    texts = _texts(message)
    assert _category_title("moderations") in texts[0]
    assert not any(ACTIVATION_LINE in text or "tudo" in text.lower() for text in texts)
    assert _state_line(message, "default_roles") == _state_of("activated")

    await scenario.click(_button(message, BACK), on=message)

    assert _texts(message)[:2] == [
        "## 🐶 Configuração do Servidor",
        "Parabéns, tudo configurado por aqui! Use os botões para ajustar o que quiser ✨",
    ]


async def test_a_setup_from_its_own_command_still_ends_on_its_activation(
    scenario_factory, deps
):
    """A setup started from its own slash command ends on the activation card, its
    button the way to the panel (step 52 round 4); /configurar's page is not drawn."""
    scenario = await _admin_scenario(scenario_factory).start_command("default_roles")

    await _set_up_default_roles(scenario)

    assert [
        event
        for event in scenario.outputs
        if f"### {ACTIVATED}" in card_lines(event.get("components") or [])
    ]
    assert not [s for s in scenario.sessions if s.mode.kind == "manage"]
    assert not any(
        ml(f"{BASE}.ui.cards.dashboard.title", LOCALE) in text
        for message in scenario.live_messages
        for text in _texts(message)
    )


def _panel_buttons(message):
    opener = ml("buttons.open_panel.label", LOCALE)
    return [
        item
        for item in locators.walk_items(message.view)
        if isinstance(item, discord.ui.DynamicItem) and item.item.label == opener
    ]


async def test_the_activation_offers_its_panel_only_to_a_setup_from_its_own_command(
    scenario_factory, deps
):
    """Lucas (step 52 round 8): the activation card a setup from /configurar sends to
    the chat has no "Abrir painel do comando", since the category page it handed back
    already opens the panel; a setup from its own slash command keeps the button."""
    configured = await _configurar(_admin_scenario(scenario_factory))
    await configured.click(
        button_beside(configured.current_message, _category("moderations"))
    )
    await configured.click(
        button_beside(configured.current_message, _feature_name("default_roles"))
    )
    await _set_up_default_roles(configured)
    [told] = _feedback_cards(configured, "enabled")

    elsewhere = _admin_scenario(scenario_factory)
    elsewhere.guild.id = int(GUILD_ID) + 1
    recorded_server(deps.mongo_client, elsewhere.guild.id)
    own = await elsewhere.start_command("default_roles")
    activation = await _set_up_default_roles(own)

    assert _panel_buttons(told) == []
    assert len(_panel_buttons(activation)) == 1
    await configured.finish()
    await own.finish()


async def test_voltar_on_a_setups_first_screen_returns_to_the_page_it_came_from(
    scenario_factory, six_moderations
):
    """Lucas (PR15 round 5, k03): a setup opened from /configurar offers Voltar,
    not Cancelar, on its first screen, and Voltar draws the category page the
    admin came from again, on its page, in the same message."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    await scenario.click(button_beside(scenario.current_message, _category("moderations")))
    await scenario.click(
        _button(scenario.current_message, ml("buttons.next_page.label", LOCALE))
    )

    await scenario.click(_sections(scenario.current_message)[0].accessory)

    labels = _labels(scenario.current_message)
    assert labels[-1] == BACK and ml("buttons.cancel.label", LOCALE) not in labels

    await scenario.click("back")

    message = scenario.current_message
    texts = _texts(message)
    assert _category_title("moderations") in texts[0], "the category page"
    assert any(_page_note(2, 2) in text for text in texts), "on the page it came from"
    assert scenario.live_messages == [message], "the admin keeps one message"
    await scenario.finish()


async def _managed_from_configurar(scenario_factory, deps):
    """Cargos Automáticos saved, then Gerenciar beside it on the Moderação page of
    /configurar: the scenario and the /configurar message."""
    seed_document(deps, "default_roles", roles.ENABLED)
    scenario = await _configurar(_admin_scenario(scenario_factory))
    page = scenario.current_message
    await scenario.click(button_beside(page, _category("moderations")), on=page)
    await scenario.click(button_beside(page, _feature_name("default_roles")), on=page)
    return scenario, page


async def test_gerenciar_draws_the_panel_over_the_page_and_voltar_draws_the_page_again(
    scenario_factory, deps
):
    """Lucas (step 52 round 8, A): Gerenciar draws the feature's panel over the
    category page, as Configurar draws a setup there, with a grey Voltar last in its
    row, which closes the panel quietly and draws the page it came from again; the
    admin keeps one message throughout."""
    scenario, page = await _managed_from_configurar(scenario_factory, deps)
    session_id = scenario.session.id

    scenario.expect_mode("manage")
    assert scenario.current_message is page, "the panel is drawn over the page"
    assert _labels(page)[-1] == BACK
    assert _button(page, BACK).style is discord.ButtonStyle.secondary

    await scenario.click(_button(page, BACK), on=page)

    assert _category_title("moderations") in _texts(page)[0], "the category page"
    assert button_beside(page, _feature_name("default_roles")).label == MANAGE
    assert scenario.live_messages == [page], "the admin keeps one message"
    scenario.expect_status("cancelled", session_id)
    await scenario.finish()


async def test_desativar_on_the_panel_gerenciar_drew_turns_it_back_into_the_page(
    scenario_factory, deps
):
    """Lucas (step 52 round 8, A): Desativar e apagar on the panel Gerenciar drew over
    the category page turns that same message back into the page, saying once that
    the feature was turned off, and the deactivation card goes to the chat on a
    message of its own; no other message is left."""
    scenario, page = await _managed_from_configurar(scenario_factory, deps)

    await scenario.click("disable")
    await scenario.click("delete_all")

    assert _category_description("disabled") in _texts(page)
    [told] = _feedback_cards(scenario, "disabled")
    assert told is not page and told.ephemeral
    assert [message for message in scenario.live_messages if message is not told] == [
        page
    ], "the panel was drawn over the page, never on a message of its own"
    await scenario.finish()


async def test_an_admin_names_the_gerentes_do_keiko_on_their_role_select(
    scenario_factory, deps
):
    """The server settings hold 🛡️ Gerentes do Keiko, "Em branco" until an admin picks
    roles on its select; the roles picked are saved and quoted as mentions."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)
    empty = ml("texts.empty_value", LOCALE)
    assert any(text.endswith(f"> {empty}") for text in _texts(message))

    await scenario.select_option(
        ["Moderator", "Member"], target=_placeholders(LOCALE)[3]
    )

    assert _saved(deps)[Commands.SERVER_MANAGERS_KEY] == ["201", "202"]
    assert any(text.endswith("> <@&201> e <@&202>") for text in _texts(message))


async def test_everyone_is_refused_as_a_gerente_where_it_is_picked(
    scenario_factory, deps
):
    """Picking @everyone among the Gerentes do Keiko would let every member configure
    Keiko: nothing is saved, the settings are drawn again with what was saved, and
    one line under them says why."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)
    everyone = SimpleNamespace(id=scenario.guild.id, name="@everyone")

    await scenario.select_option(
        ["Moderator", everyone], target=_placeholders(LOCALE)[3]
    )

    assert _saved(deps)[Commands.SERVER_MANAGERS_KEY] == []
    assert scenario.current_message is message
    told = scenario.outputs[-1]
    assert told["ephemeral"] is True
    assert told["content"] == copy_text("setup.ui.errors.everyone_manager.message", LOCALE)


async def test_a_gerente_reads_the_gerentes_but_only_an_admin_changes_them(
    scenario_factory, deps
):
    """A Gerente do Keiko opens the settings and changes the rest, but reads the
    Gerentes with no select and the line that only Manage Server changes them; a
    pick that reaches Keiko anyway is refused."""
    guild = create_guild()
    gerente = create_member(guild, id=557, name="Gerente", roles=["Moderator"])
    gerente.guild_permissions = discord.Permissions.none()
    scenario = scenario_factory(locale=LOCALE, guild=guild, user=gerente)
    recorded_server(deps.mongo_client, guild.id, language=LOCALE, managers=["201"])
    await _configurar(scenario)
    message = await _open_settings(scenario)

    told = copy_text(
        f"{SETTINGS}.rows.managers.overrides.0.description", LOCALE, value="<@&201>"
    )
    assert told in _texts(message)
    assert not any(isinstance(item, discord.ui.RoleSelect) for item in _selects(message))

    await scenario.select_option("no", target=_placeholders(LOCALE)[4])

    assert _saved(deps)[Commands.SERVER_INVITE_KEY] is False
    await scenario.run(change_setting, Commands.SERVER_MANAGERS_KEY, [])
    assert _saved(deps)[Commands.SERVER_MANAGERS_KEY] == ["201"]


async def test_the_invite_choice_is_saved_and_read_by_its_one_helper(
    scenario_factory, deps
):
    """💌 Convite do Keiko reads Sim until an admin picks Não; `shows_invite` reads what
    was saved."""
    scenario = await _configurar(_admin_scenario(scenario_factory))
    message = await _open_settings(scenario)
    yes = ml("texts.boolean.yes", LOCALE)
    assert any(text.endswith(f"> {yes}") for text in _texts(message))
    assert await shows_invite(GUILD_ID) is True

    await scenario.select_option("no", target=_placeholders(LOCALE)[4])

    assert _saved(deps)[Commands.SERVER_INVITE_KEY] is False
    assert await shows_invite(GUILD_ID) is False
    no = ml("texts.boolean.no", LOCALE)
    assert any(text.endswith(f"> {no}") for text in _texts(message))
