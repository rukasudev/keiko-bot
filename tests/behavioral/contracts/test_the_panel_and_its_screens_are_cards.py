"""Contract: the panel and every screen it opens are Components V2 cards (step 52).

The owner's decisions for the panel (DECISIONS.md, "Panel" and "Screens and
layout", corrected by DECISIONS-R2.md): no Ações button, the feature's own
operations are an Ações category inside the panel, a view of the settings stays on
the panel's row, the question Desativar asks is a
red card on the panel's own message, the Histórico is a card turned a page at a
time, the message that closes a session is a card (the activation, the error), and
an uploaded image reads as its picture. Consumers: every feature panel; the
operations of Cargos Automáticos and Bloqueio de Links, the view of Mensagens de
Boas-Vindas.
"""

import discord
import pytest

from app.core.design import colour
from app.core.manager import change_label
from app.core.utils import ml
from app.forms.discord.views import Dispatcher, Ids, layout_of
from app.forms.form.components import Button, Panel, PanelGroup, PanelPart, Screen
from app.forms.form.form_yaml import shared_vocabulary
from app.ui.embed import standard_footer
from tests.behavioral.flows import block_links, roles, welcome
from tests.behavioral.flows.common import open_manager, seed_document, seed_history
from tests.behavioral.golden.paths import all_paths
from tests.behavioral.golden.paths.common import LIFECYCLE
from tests.behavioral.harness import locators
from tests.behavioral.harness.copy_keys import copy_text
from tests.helpers.components import card_texts

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("manager_form")]

all_paths()

LOCALE = "pt-br"
ACTIONS = ml("texts.panel_actions.title", LOCALE)


def _row(message):
    """The labels of the buttons under a Components V2 message's card, in order."""
    return [
        item.label
        for row in message.view.children
        if isinstance(row, discord.ui.ActionRow)
        for item in row.children
    ]


def _looks(message):
    """The colour and the emoji of each button under a card, in order."""
    return [
        (item.style, str(item.emoji) if item.emoji else None)
        for row in message.view.children
        if isinstance(row, discord.ui.ActionRow)
        for item in row.children
    ]


def _accent(message):
    [card] = [
        item for item in message.view.children if isinstance(item, discord.ui.Container)
    ]
    return card.accent_colour


@pytest.mark.parametrize(
    "form,enabled,operation",
    [
        (roles.FORM, roles.ENABLED, "default_roles.ui.buttons.sync.label"),
        (
            block_links.FORM,
            block_links.ENABLED,
            "block_links.ui.buttons.blocked_list.label",
        ),
    ],
    ids=["roles", "block_links"],
)
async def test_the_features_operations_are_the_actions_category_of_its_panel(
    scenario_factory, deps, form, enabled, operation
):
    """The owner's round 2 marks (step 52): no Ações button under the panel; each
    operation is a row of the panel's Ações, its name in bold, what it does in
    subtext and its button beside, which runs it from the panel itself."""
    seed_document(deps, form, enabled)
    scenario = await scenario_factory(locale=LOCALE).start_command(form)
    panel = scenario.current_message
    operation = ml(operation, LOCALE)
    texts = card_texts(panel.view)

    assert ACTIONS not in _row(panel) and operation not in _row(panel)
    heading = texts.index(f"### {ACTIONS}")
    name, line = texts[heading + 1].split("\n")
    assert name.endswith("**") and line.startswith("-# ")
    [row] = [
        item
        for item in locators.walk_items(panel.view)
        if isinstance(item, discord.ui.Section)
        and item.children[0].content == texts[heading + 1]
    ]
    assert row.accessory.label == operation, "its button beside it"
    assert row.accessory.style == discord.ButtonStyle.secondary
    await scenario.finish()


async def test_a_view_of_the_settings_is_the_first_button_of_the_panel(
    scenario_factory, deps
):
    """Broke as: round 4 of step 52 moved Welcome's Pré-visualizar inside the card, on
    a row under its messages, and the owner asked it back outside, as the first
    button of the panel's row (round 5, v21). Shared behaviour: a feature's views of
    its settings on its panel (`manager.panel_buttons`). Consumer that exposed it:
    welcome_messages (step 52 round 5). Guaranteed: a view of the settings is not
    an operation (no Ações) and sits outside the card, the first button of the
    panel's row, before Pausar, never inside the card."""
    seed_document(deps, welcome.FORM, welcome.ENABLED)
    scenario = await scenario_factory(locale=LOCALE).start_command(welcome.FORM)
    panel = scenario.current_message
    preview = ml("buttons.preview.label", LOCALE)

    assert f"### {ACTIONS}" not in card_texts(panel.view)
    [card] = [
        item for item in panel.view.children if isinstance(item, discord.ui.Container)
    ]
    inside = [
        item.label
        for item in card.walk_children()
        if isinstance(item, discord.ui.Button)
    ]
    assert preview not in inside, inside
    row = _row(panel)
    assert row[:2] == [preview, ml("buttons.pause.label", LOCALE)], row
    await scenario.finish()


@pytest.mark.parametrize("form", sorted(LIFECYCLE))
async def test_every_panels_disable_question_offers_the_pause_while_it_is_on(
    form, scenario_factory, deps
):
    """Step 52 round 4 (B1), on every panel: Desativar asks on a red card on the
    panel's own message, naming the feature by its own name in bold, 🗑️ Desativar e
    apagar (red), then ⏸️ Pausar beside it (blue, the owner's request), then Voltar
    (grey), its text closing on the pause it could take instead; Pausar pauses the
    command and draws its panel again. A paused command's question offers no Pausar
    and leaves out the line about pausing."""
    seed_enabled, seed_paused = LIFECYCLE[form]
    scenario = await open_manager(scenario_factory, deps, LOCALE, form, seed_enabled)
    panel = scenario.current_message

    await scenario.click("disable")

    question = scenario.current_message
    assert question is panel and question.flags.components_v2 and not question.embeds
    assert _accent(question) == discord.Colour(int(colour("danger"), 16))
    title = ml("commands.responses.delete.title", LOCALE)
    shown, state, *_footer = card_texts(question.view)
    assert shown == f"## {title}"
    delete_all, back = (
        ml(f"buttons.{key}.label", LOCALE) for key in ("delete_all", "back")
    )
    assert _row(question) == [delete_all, ml("buttons.pause.label", LOCALE), back]
    assert _looks(question) == [
        (discord.ButtonStyle.danger, "🗑️"),
        (discord.ButtonStyle.primary, "⏸️"),
        (discord.ButtonStyle.secondary, None),
    ]
    assert f"**{change_label(form, LOCALE)}**" in state, "the feature by its name"

    await scenario.click("pause")
    assert ml("buttons.unpause.label", LOCALE) in _row(panel)

    paused = await open_manager(scenario_factory, deps, LOCALE, form, seed_paused)
    await paused.click("disable")
    _shown, off, *_footer = card_texts(paused.current_message.view)
    assert _row(paused.current_message) == [delete_all, back]
    assert state.startswith(off) and state != off, "only the line about pausing leaves"
    await scenario.finish()


def _turns(message):
    """The page turns under a paged card, in order."""
    return [
        item
        for row in message.view.children
        if isinstance(row, discord.ui.ActionRow)
        for item in row.children
    ]


def _arrows(message):
    """The page turns under a paged card, as (label, style)."""
    return [(item.label, item.style) for item in _turns(message)]


async def test_the_history_is_a_card_turned_a_page_at_a_time(scenario_factory, deps):
    """Step 52 round 4 (T-3): the page counts in the footer as /setup counts its
    pages, "• Página 1 de 2 | Use o comando...". Round 9 (Lucas on round 8's
    drawing, t30): the four arrows became two buttons, **Anterior** and
    **Próxima**, the one that leads nowhere turned off; blue, as every page turn
    reads (Lucas's D273)."""
    seed_document(deps, welcome.FORM, welcome.ENABLED)
    seed_history(
        deps, welcome.FORM, "enabled", "edited", "paused", "unpaused", "edited"
    )
    scenario = await scenario_factory(locale=LOCALE).start_command(welcome.FORM)

    await scenario.click("history")

    history = scenario.current_message
    assert history.flags.components_v2 and not history.embeds
    texts = card_texts(history.view)
    title = shared_vocabulary().texts["changes_history"].get(LOCALE)
    enabled = ml("commands.records.history.lines.enabled", LOCALE)
    assert texts[0].startswith(f"## {title}")
    closing = standard_footer(LOCALE).removeprefix("• ")
    assert texts[-1] == "-# " + copy_text(
        "texts.page_footer", LOCALE, page_number=1, page_count=2, closing=closing
    )
    assert ml("commands.records.history.lines.edited", LOCALE) in "\n".join(texts)
    assert enabled not in "\n".join(texts), "the oldest change is on the last page"
    blue = discord.ButtonStyle.primary
    previous = ml("buttons.previous_page.label", LOCALE)
    following = ml("buttons.next_page.label", LOCALE)
    assert _arrows(history) == [(previous, blue), (following, blue)]
    assert [item.disabled for item in _turns(history)] == [True, False]

    await scenario.click(following, on_message=history)
    turned = card_texts(scenario.current_message.view)
    assert turned[-1] == "-# " + copy_text(
        "texts.page_footer", LOCALE, page_number=2, page_count=2, closing=closing
    )
    assert enabled in "\n".join(turned)
    await scenario.finish()


async def test_a_history_of_one_page_has_no_arrows(scenario_factory, deps):
    """Broke as: a history of one page drew its four arrows, all turned off, two of
    them green, and closed on "· Página 1 / 1" (step 52 round 4, T-3).

    Shared behaviour: the paged card of `RecordsBrowser.send_card`. Exposed by: the
    critic's read of the Twitch history.

    Guaranteed: a history that fits one page has no arrow under it and closes on the
    plain report line, as a /setup category of one page does.
    """
    seed_document(deps, welcome.FORM, welcome.ENABLED)
    seed_history(deps, welcome.FORM, "enabled")
    scenario = await scenario_factory(locale=LOCALE).start_command(welcome.FORM)

    await scenario.click("history")

    history = scenario.live_messages[-1]
    assert card_texts(history.view)[-1] == f"-# {standard_footer(LOCALE)}"
    assert _arrows(history) == []
    assert scenario.current_message is not history, "nothing on it to click"
    await scenario.finish()


CUSTOM = "https://cdn.discordapp.com/attachments/999/1/custom-banner.png"


async def test_an_uploaded_image_is_drawn_as_its_picture_on_the_panel(
    scenario_factory, deps
):
    document = {**welcome.ENABLED, "welcome_design": "custom_only"}
    seed_document(deps, welcome.FORM, {**document, "welcome_custom_image": CUSTOM})
    scenario = await scenario_factory(locale=LOCALE).start_command(welcome.FORM)

    view = scenario.current_message.view
    pictures = [
        item.items[0].media.url
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.MediaGallery)
    ]
    assert CUSTOM in pictures
    assert CUSTOM not in "\n".join(card_texts(view))
    await scenario.finish()


def test_a_group_button_is_drawn_beside_its_heading():
    """P4: the `button` of a block is the accessory of its heading, in place of the
    Edit its key would draw."""
    opens = Button("Configurações", "edit:group:settings", emoji="⚙️")
    group = PanelGroup(
        "summary", "### 📋 Resumo", ("### 📋 Resumo", "🎉 **Total:** 2"), button=opens
    )
    part = PanelPart("welcome_config/image", ("🖼️ **Imagem**",), media=CUSTOM)
    pictured = PanelGroup(None, "", (), (part,))
    screen = Screen(
        components=(Panel("Painel", "", (group, pictured), edit_label="Editar"),),
        flavour="components_v2",
    )

    view = layout_of(screen, Ids("s", 1), Dispatcher(lambda *_: None))

    sections = [
        item
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.Section)
    ]
    accessories = [section.accessory.label for section in sections]
    assert accessories == ["Configurações", "Editar"], "the heading's, the part's"
    galleries = [
        item
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.MediaGallery)
    ]
    assert [gallery.items[0].media.url for gallery in galleries] == [CUSTOM]


def _said(scenario, since):
    """Every text the bot drew after the event `since`: the embeds' titles and
    descriptions and the texts of its cards."""
    found = []
    for drawn in scenario.drawn:
        if drawn.event["seq"] <= since:
            continue
        embed = drawn.event.get("embed") or {}
        found += [embed.get("title") or "", embed.get("description") or ""]
        stack = list(drawn.components)
        while stack:
            part = stack.pop()
            found += [part["content"]] if part.get("content") else []
            stack += part.get("components") or []
            stack += [part["accessory"]] if part.get("accessory") else []
    return "\n".join(found)


def _last_seq(scenario):
    return scenario.drawn[-1].event["seq"] if scenario.drawn else 0


@pytest.mark.parametrize("form", sorted(LIFECYCLE))
async def test_every_change_names_the_feature_by_its_name(form, scenario_factory, deps):
    """Broke as: the activation, the pause, the unpause, the disable and the history
    named the feature by its slash path in bold ("Ativei o comando **moderações
    bloquear links**"), while the review had just said **Bloqueio de Links**. Shared
    behaviour: `commands.responses.{enabled,paused,unpaused,disabled,delete}` and
    `commands.records.history`, filled by the Discord adapter. Consumer that exposed
    it: every panel (step 52 round 4 critic, X-1). Guaranteed: the note a pause and
    an unpause leave, the history, the question Desativar asks and the card the
    disable ends on each name the feature in bold by its own name, the one /setup
    gives it."""
    seed_enabled, seed_paused = LIFECYCLE[form]
    named = f"**{change_label(form, LOCALE)}**"
    scenario = await open_manager(scenario_factory, deps, LOCALE, form, seed_enabled)

    for click in ("pause", "unpause", "history"):
        since = _last_seq(scenario)
        await scenario.click(click)
        assert named in _said(scenario, since), click
    reopened = await open_manager(scenario_factory, deps, LOCALE, form, seed_enabled)
    for click in ("disable", "delete_all"):
        since = _last_seq(reopened)
        await reopened.click(click)
        assert named in _said(reopened, since), click
