"""Contract: the Add of a list is grey wherever a list is drawn, its emoji the one uploaded.

Round 3 of the beta.2 feedback painted every list's "➕ Adicionar" blue; in
round 4 Lucas asked for it grey (secondary) again: beside the list's title on
the manager panel and on the setup summary, on the birthday pages, and on the
lists a configuration card draws, like every other Edit, Add and Remove. In
round 4 of step 52 the ➕ went too (it could not be read on the grey button); in
round 5 the owner asked for an emoji again, one he uploads to the bot: every
Adicionar, the messages screen's included, wears the application emoji
`adicionar` once it is uploaded, and is its label alone until then.
"""

import discord
import pytest

from app.core import app_emojis
from app.core.utils import ml
from tests.behavioral.flows import birthdays, block_links, twitch, youtube
from tests.behavioral.flows.common import seed_document
from tests.behavioral.golden.paths import all_paths
from tests.behavioral.harness import locators
from tests.mocks.discord import FakeEmoji

ADD = FakeEmoji("adicionar", 1310000000000000009)

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("manager_form")]


def _adds(scenario, locale):
    add = ml("buttons.add.label", locale=locale)
    return [
        item
        for item in locators.walk_items(scenario.current_message.view)
        if isinstance(item, discord.ui.Button) and item.label == add
    ]


def _assert_grey(scenario, locale, where):
    adds = _adds(scenario, locale)
    assert adds, f"{where}: no Add on screen"
    assert {item.style for item in adds} == {discord.ButtonStyle.secondary}, where
    assert [item.emoji for item in adds if item.emoji] == [], where


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
@pytest.mark.parametrize(
    "paths", [twitch, youtube, block_links], ids=lambda module: module.FORM
)
async def test_the_add_beside_a_list_on_the_panel_is_grey(
    scenario_factory, deps, paths, locale
):
    seed_document(deps, paths.FORM, paths.ENABLED)
    scenario = await scenario_factory(locale=locale).start_command(paths.FORM)

    _assert_grey(scenario, locale, f"{paths.FORM} panel")
    await scenario.finish()


async def test_the_add_of_the_birthday_pages_is_grey(scenario_factory, deps):
    scenario = await birthdays.open_manager(scenario_factory, deps, "pt-br")

    _assert_grey(scenario, "pt-br", "birthday panel")
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_add_of_a_list_on_the_setup_summary_is_grey(
    scenario_factory, deps, locale
):
    scenario = await twitch.open_card(scenario_factory, deps, locale)
    await twitch.pick_channel(scenario)
    await twitch.submit_streamer(scenario, "gaules")
    await twitch.submit_messages(scenario)
    await scenario.click("done")

    _assert_grey(scenario, locale, "twitch setup summary")
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_add_of_a_list_a_card_draws_is_grey(scenario_factory, locale):
    scenario = await block_links.open_card(scenario_factory, locale)
    await scenario.select_option("allow_all", target="mode")
    await scenario.click("done")

    _assert_grey(scenario, locale, "block links card")
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_add_of_the_messages_screen_is_grey(scenario_factory, deps, locale):
    scenario = await twitch.open_card(scenario_factory, deps, locale)
    await scenario.select_option("custom", target="notification_messages_mode")
    await scenario.click("customize:messages")

    _assert_grey(scenario, locale, "twitch messages screen")
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_every_add_wears_the_uploaded_add_emoji(scenario_factory, deps, locale):
    app_emojis.keep([ADD])
    scenario = await twitch.open_card(scenario_factory, deps, locale)
    await scenario.select_option("custom", target="notification_messages_mode")
    await scenario.click("customize:messages")
    on_messages = [str(item.emoji) for item in _adds(scenario, locale)]
    await scenario.finish()
    seed_document(deps, block_links.FORM, block_links.ENABLED)
    panel = await scenario_factory(locale=locale).start_command(block_links.FORM)
    on_panel = [str(item.emoji) for item in _adds(panel, locale)]
    await panel.finish()

    assert on_messages and on_panel, "no Add on screen"
    assert set(on_messages + on_panel) == {str(ADD)}


RECORDED_PATHS = [
    pytest.param(path, locale, id=f"{path.form}.{path.name}.{locale}")
    for path in all_paths()
    for locale in path.locales
]


def _drawn_adds(components, add):
    for component in components:
        if (
            component.get("type") == discord.ComponentType.button.value
            and component.get("label") == add
        ):
            yield component
        yield from _drawn_adds(component.get("components") or (), add)
        if component.get("accessory"):
            yield from _drawn_adds([component["accessory"]], add)


@pytest.mark.parametrize("path,locale", RECORDED_PATHS)
async def test_every_add_any_recorded_screen_draws_wears_the_add_emoji(
    path, locale, scenario_factory, deps
):
    """Lucas (step 52 round 7): every Adicionar wears the `adicionar` emoji. Every
    screen of every recorded path, with the emoji uploaded, draws each Add with it
    and with no other."""
    app_emojis.keep([ADD])
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()
    add = ml("buttons.add.label", locale=locale)

    worn = {
        str((button.get("emoji") or {}).get("name"))
        for drawn in scenario.drawn
        for button in _drawn_adds(drawn.components, add)
    }

    assert worn <= {ADD.name}, f"{path.id} {locale}: an Add wears {worn}"
