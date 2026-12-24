"""The buttons a message carries that do what its text tells the reader to do by hand
(Lucas, D275, step 60): a message's copy names them (`actions:`), the catalog's
`message_actions` row orders them, and every one answers after a restart too.

Guaranteed: every button a message may name has its answer, the command that owns it
or the form that draws it; a failed command offers anyone a report about that command
and the support server, under the error that still names `/reportar` and `/suporte`;
Reportar o problema opens the report with that command already chosen, live and after a
restart; a button for admins (Permissões) is drawn for an admin alone and refused on
click to anyone else; and every routed button's custom id fits Discord's 100
characters, cut short rather than refused.
"""

from types import SimpleNamespace
from typing import get_args

import discord
import pytest

from app.constants import Commands, DiscordLimits
from app.core import log_cards
from app.core.commands import commands, message_action
from app.core.design import ButtonLook
from app.core.errors import Errors
from app.core.i18n import MessageAction
from app.core.utils import ml
from app.ui.message_actions import MessageActionButton, action_items, routed_button
from tests.behavioral.flows.report import Tree, reporting, slash
from tests.helpers.components import button_labels, card_texts

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("message_actions")]

DRAWN_BY_THEIR_MESSAGE = {"support": "a link", "invite": "a link"}


def test_every_button_a_message_may_name_has_its_answer():
    owned = {
        name
        for command in commands()
        for name, handler in command.actions.items()
        if not (handler.label or handler.control)
    }

    assert owned <= set(get_args(MessageAction)) | set(log_cards.CARD_ACTIONS), (
        "an owner answers a name no copy, no log card and no screen of its own names"
    )
    for name in set(get_args(MessageAction)) - set(DRAWN_BY_THEIR_MESSAGE):
        assert callable(message_action(name).opens), name
    for name in log_cards.CARD_ACTIONS:
        assert callable(message_action(name).opens), name


async def failed_command(report, command):
    """The error a member gets when `command` fails, as the tree's handler answers."""
    interaction = report.scenario.interaction()
    interaction.command = command
    errors = Errors(SimpleNamespace(config=SimpleNamespace(is_prod=lambda: False)))
    await errors.send_default_error_message(interaction)
    return report.scenario.live_messages[-1]


@pytest.fixture
def member_report(scenario_factory):
    report = reporting(scenario_factory, "pt-br")
    report.bot.tree = Tree(slash("ping"))
    return report


async def test_a_failed_command_offers_anyone_its_report_and_the_support_server(
    member_report,
):
    told = await failed_command(member_report, slash("ping"))

    assert told.embeds[0].description.startswith(
        ml("errors.generic.message", "pt-br").split("\n")[0]
    ), "the error still names /reportar and /suporte"
    assert button_labels(told) == [
        ml("buttons.report_problem.label", "pt-br"),
        ml("buttons.support.label", "pt-br"),
    ]
    link = next(
        item
        for item in told.registered_items
        if isinstance(item, discord.ui.Button) and item.url
    )
    assert link.url == Commands.SUPPORT_SERVER_URL


def chosen_command(report):
    _text, command, _file = report.scenario.pending_modal_inputs()
    return [option.value for option in command.options if option.default]


async def test_reportar_o_problema_opens_the_report_with_the_command_chosen(
    member_report,
):
    told = await failed_command(member_report, slash("ping"))

    await member_report.scenario.click(
        ml("buttons.report_problem.label", "pt-br"), on_message=told
    )

    assert chosen_command(member_report) == ["/ping"]


async def test_reportar_o_problema_answers_after_a_restart(member_report):
    told = await failed_command(member_report, slash("ping"))
    member_report.scenario.restart()

    await member_report.scenario.click_after_restart(
        ml("buttons.report_problem.label", "pt-br"), on_message=told
    )

    assert chosen_command(member_report) == ["/ping"]


def test_a_button_for_admins_is_drawn_for_an_admin_alone():
    assert action_items(("permissions",), "pt-br", admin=False) == []
    [drawn] = action_items(("permissions",), "pt-br", admin=True)
    assert drawn.item.label == ml("buttons.permissions.label", "pt-br")


async def test_a_button_for_admins_is_refused_on_click_to_anyone_else(
    scenario_factory,
):
    scenario = scenario_factory(locale="pt-br")

    await scenario.click_custom_id("ka:permissions:")

    told = scenario.outputs[-1]
    title = ml("commands.responses.admin_only.title", "pt-br")
    assert card_texts(scenario.live_messages[-1].view)[0] == f"## {title}"
    assert told["ephemeral"] is True


def test_a_routed_custom_id_is_cut_short_rather_than_refused():
    button = routed_button("report_problem", "/x" * 80, "Reportar", ButtonLook())

    assert len(button.custom_id) == DiscordLimits.CUSTOM_ID
    assert isinstance(button, MessageActionButton)


async def test_a_setup_that_cannot_save_ends_on_the_error_with_its_report(
    scenario_factory, deps, monkeypatch
):
    """The red card a setup ends on still says to use /reportar or /suporte, and
    carries both: the report about the setup's own command, as the report's select
    names it, and the support server."""
    from app.core.app_commands import listed_commands
    from app.data import data
    from tests.behavioral.flows import birthdays

    scenario = await birthdays.open_setup(scenario_factory, "pt-br")
    await scenario.confirm()
    await birthdays.complete_settings_card(scenario)

    async def refused(*_args, **_kwargs):
        raise RuntimeError("the database is down")

    for write in ("set_cog_state", "update_cog_if_unchanged", "update_cog_by_guild"):
        monkeypatch.setattr(data().guild_cogs, write, refused)
    card = scenario.current_message
    await scenario.confirm()

    assert button_labels(card) == [
        ml("buttons.report_problem.label", "pt-br"),
        ml("buttons.support.label", "pt-br"),
    ]
    routed = next(
        item for item in card.registered_items if isinstance(item, MessageActionButton)
    )
    about = routed.custom_id.removeprefix("ka:report_problem:")
    listed = await listed_commands(scenario.interaction().client.tree, "pt-br")
    offered = [command.english for command in listed]
    assert about in offered, "the report's select can choose the setup's command"


async def test_a_routed_select_answers_after_a_restart_with_the_value_picked(
    scenario_factory, deps
):
    """A log card's select drawn before a restart still opens what its action names,
    with what the card was about and the value picked: the server picked under a day
    card opens that server's day, privately, for an operator."""
    scenario = scenario_factory(locale="en-us")
    scenario.user.guild_permissions = discord.Permissions(administrator=True)
    deps.bot.config.ADMIN_GUILD_ID = scenario.guild.id
    scenario.restart()

    await scenario.pick_custom_id("ks:server_day:2026-12-02", str(scenario.guild.id))

    told = scenario.outputs[-1]
    assert told["ephemeral"] is True
    assert "Commands on December 2" in card_texts(scenario.live_messages[-1].view)
