"""Contract: every setup ends on the activation card, and its button opens the panel.

Every form's Confirmar turns the summary into the closed "🎉 Funcionalidade
ativada com sucesso!" card (an embed until step 52), which stays in the chat as the
record of the activation; the questions the save leaves (Cargos Automáticos' "give
the roles now?") come first, one after the other on the summary's own message (step
52 round 4). Nothing follows the card: no panel is sent (round 4, the owner: an
automatic panel reads like one more step), and the work a yes asked for is told as
a line the same card gains. The card names the feature by its own name in bold,
its slash command only in backticks (round 4, X-1). The card's one control, a grey
"Abrir painel do comando", opens the command's panel, which works: its first Edit or Add opens what
it names. The activation records the setup's product events, story and audit
record.
"""

import discord
import pytest

from app.core.utils import ml
from app.forms.discord.views import ReopenButton
from app.forms.form.form_yaml import DiskSource
from tests.behavioral.golden.paths import all_paths
from tests.behavioral.harness import locators
from tests.helpers.activation import (
    SETUPS,
    activation_cards,
    card_lines,
    in_guild,
    records,
)

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("form_engine")]

ONE_LOCALE = [
    pytest.param(path, id=path.form)
    for path in all_paths()
    if path.name == "setup_happy"
]


def _drawn(scenario):
    return [
        event
        for event in scenario.outputs
        if event.get("actor") == "bot"
        and (event.get("embed") or event.get("components_v2"))
    ]


def _activation(scenario, locale):
    """The last activation card the scenario drew."""
    *_, activation = activation_cards(scenario, locale)
    return activation


def _message(scenario, event):
    return next(
        message
        for message in scenario.live_messages
        if scenario.alias(message) == event["message"]
    )


def _controls(event):
    """The buttons and selects a recorded message carries, at any depth."""
    found = []
    for component in event.get("components") or []:
        stack = [component]
        while stack:
            item = stack.pop()
            if item.get("type") in ("button", "select"):
                found.append(item)
            stack += item.get("children") or []
    return found


def _first_opener(message):
    for item in locators.clickable_items(message):
        target = locators.codec_target(item) or ""
        if target.split(":", 1)[0] in ("edit", "add") and ":" in target:
            return target
    raise AssertionError("the panel has no Edit or Add")


def test_every_form_has_a_setup_to_check():
    forms = {path.values[0].form for path in ONE_LOCALE}

    assert forms == set(DiskSource().list())


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_a_setup_ends_on_the_activation_card_and_nothing_follows(
    path, locale, scenario_factory, deps
):
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    activation = _activation(scenario, locale)
    title = ml("commands.responses.enabled.title", locale=locale)
    assert activation["components_v2"] and not activation.get("embed")
    assert card_lines(activation["components"])[0] == f"### {title}"
    named = f"**{ml(f'{path.form}.command.setup.label', locale)}**"
    assert named in card_lines(activation["components"])[1], "the feature by its name"
    opener = ml("buttons.open_panel.label", locale=locale)
    assert [(item["label"], item["style"]) for item in _controls(activation)] == [
        (opener, "secondary")
    ], "the closed message keeps one grey control, the one that opens its panel"
    after = [
        event
        for event in _drawn(scenario)
        if event["seq"] > activation["seq"]
        and event["message"] != activation["message"]
    ]
    assert after == [], "no panel and no other message follows the activation"
    assert not [
        session for session in scenario.sessions if session.mode.kind == "manage"
    ]


async def _panel_from_the_activation(path, scenario_factory, deps):
    """A setup run to its activation, then, after a restart, the panel its Abrir
    painel do comando opens, clicked by an admin."""
    scenario = await path.run(scenario_factory, deps, "pt-br")
    await scenario.finish()
    activation = _message(scenario, _activation(scenario, "pt-br"))
    scenario.user.guild_permissions = discord.Permissions(administrator=True)
    scenario.restart()
    [opener] = [
        item
        for item in locators.walk_items(activation.view)
        if isinstance(item, ReopenButton)
    ]
    assert opener.item.label == ml("buttons.open_panel.label", "pt-br")
    await scenario.click_after_restart(opener, on_message=activation)
    return scenario, activation


@pytest.mark.parametrize("path", ONE_LOCALE)
async def test_the_activation_opens_its_commands_panel(path, scenario_factory, deps):
    """Step 52 round 4 (6): the activation's "Abrir painel do comando" opens the
    panel of the command it turned on, as a message of its own, however long ago
    the setup ended."""
    scenario, activation = await _panel_from_the_activation(
        path, scenario_factory, deps
    )

    assert scenario.current_message is not activation
    assert scenario.session.key == path.form
    scenario.expect_mode("manage")
    await scenario.finish()


@pytest.mark.parametrize("path", ONE_LOCALE)
async def test_the_panel_the_activation_opens_opens_what_its_first_edit_or_add_names(
    path, scenario_factory, deps
):
    scenario, _activation_message = await _panel_from_the_activation(
        path, scenario_factory, deps
    )
    panel = scenario.current_message
    drawn = len(_drawn(scenario))

    await scenario.click(_first_opener(panel), on_message=panel)

    opened = scenario.pending_modal is not None or len(_drawn(scenario)) > drawn
    assert opened, "the click opens a card or a modal"
    assert not [
        event
        for event in scenario.outputs[-3:]
        if (event.get("embed") or {}).get("color") == 0xFF0000
    ], "the click answers no error"
    await scenario.finish()


@pytest.mark.parametrize("path", ONE_LOCALE)
async def test_the_activation_records_the_setups_events_story_and_audit(
    path, scenario_factory, deps, analytics_events, stories
):
    """The activation, with nothing after it, records the setup's product events,
    its story and its audit record."""
    run = await path.run(in_guild(scenario_factory, 1001), deps, "pt-br")

    assert activation_cards(run, "pt-br"), "the setup closes with the activation card"
    events, told, audit = records("1001", path.form, analytics_events, stories, deps)
    assert events and told and audit
    await run.finish()
