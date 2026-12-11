"""Step 52, the panel: Actions holds the feature's operations, every Remove of a
list is red, the panel's pickers and questions are cards, a row reads as a quote,
a group's button sits beside another heading, a paged list adds after Search, and
an uploaded image is drawn as its picture."""

import re

import pytest

from app.core.conditions import Scope, evaluate
from app.core.design import colour, component_accent, component_picture, picture
from app.core.facts import with_context
from app.core.utils import ml
from app.forms.form import events
from app.forms.form.actions.action import Context
from app.forms.form.components import Button, Card, PanelGroup
from app.forms.form.form import (
    delete_screen,
    member_picker_screen,
    picker_base,
    picker_screen,
    removal_screen,
)
from app.forms.form.form_state import AddItem, Answer, Manage, Setup, new_session
from app.forms.form.form_yaml import (
    LOCALES,
    CardStep,
    CompileError,
    DiskSource,
    TextStep,
    compile_form,
    owned_keys,
    shared_vocabulary,
)
from app.forms.form.manager import (
    Lifecycle,
    Operation,
    PanelExtras,
    PanelPage,
    panel_screen,
)
from app.forms.form.profiles import Looked, pictured_groups
from app.forms.form.responses.summary import (
    PanelRow,
    group_list,
    list_remover,
    panel_groups,
    panel_rows,
    placed,
    row_line,
    row_value,
    titled_items,
)
from app.forms.form.responses.transforms import transform
from app.ui.embed import standard_footer
from tests.forms.form.test_manager import (
    BIRTHDAY_DOC,
    BIRTHDAY_PAGES,
    BIRTHDAY_ROWS,
    BLOCK_LINKS_DOC,
)
from tests.forms.replay import NOW, ORIGIN, REGISTRY, decided, evt, screen, start

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("manager_form")]

SYNC = Button("Sincronizar", "aside:sync", "secondary", "🔄")
PREVIEW = Button("Pré-visualizar", "aside:preview", "secondary", "👁️")


def _block_links_panel(panel):
    context = Context(document=BLOCK_LINKS_DOC)
    definition, decision = start("block_links", Manage(), context=context, panel=panel)
    return definition, decision, context


def _actions(buttons):
    return [button.action for button in buttons]


def test_the_panel_draws_the_features_operations_as_its_actions_category():
    """The owner's round 2 marks (step 52): no Ações button; a feature's own
    operations are a category inside the panel, one row each with its name, what it
    does in subtext and its button beside them; a view of the settings (welcome's
    Pré-visualizar) stays on the panel's row, its first button (round 5)."""
    syncing = Operation("Sincronizar cargos", "Dou os cargos agora.", SYNC)
    panel = PanelExtras(actions=(syncing,), extra_buttons=(PREVIEW,))
    _definition, opened, _context = _block_links_panel(panel)

    row = _actions(screen(opened).buttons)
    assert "edit:actions" not in row and "aside:sync" not in row
    assert row.index("aside:preview") == 0
    *_settings, actions = screen(opened).components[0].groups
    heading = f"### {ml('texts.panel_actions.title', 'pt-br')}"
    assert (actions.heading, actions.lines) == (heading, (heading,))
    [part] = actions.parts
    assert part.lines == ("**Sincronizar cargos**", "-# Dou os cargos agora.")
    assert part.beside is not None
    assert (part.beside.label, part.button, part.beside.emoji) == (
        "Sincronizar",
        "aside:sync",
        "🔄",
    )


def test_the_operations_emoji_is_drawn_once_on_its_button():
    """The owner's round 2 marks (step 52, t10 and t30): an operation's emoji led
    both its name and its button ("🔄 Sincronizar cargos" beside "🔄 Sincronizar",
    the magnifier twice on Bloqueio de Links), and the Ações heading wore a third
    emoji. The heading reads its plain word and the name its plain words: the emoji
    is drawn once, on the button."""
    syncing = Operation("Sincronizar cargos", "Dou os cargos agora.", SYNC)
    _definition, opened, _context = _block_links_panel(PanelExtras(actions=(syncing,)))

    *_settings, actions = screen(opened).components[0].groups
    texts = "\n".join((*actions.lines, *actions.parts[0].lines))
    assert "🔄" not in texts and "⚙️" not in texts, texts
    assert actions.parts[0].beside is not None
    assert actions.parts[0].beside.emoji == "🔄"


def test_the_panel_lists_the_settings_in_the_cards_order_whatever_the_saved_order():
    """Step 52 round 3 review: auto roles' card and review read Membros, then Bots,
    and its panel the order the document happened to be saved in. A panel lists
    a card's settings in the order the form declares them, the order the card and
    the review draw them, whatever order the document keeps them in."""
    roles = REGISTRY.get("default_roles")
    saved = {
        "enabled": True,
        "default_roles_bot": {"style": "role", "values": ["201"]},
        "default_roles": {"style": "role", "values": "202"},
    }

    panel = panel_screen(roles, saved, "pt-br", PanelExtras()).components[0]
    lines = "\n".join(
        line
        for group in panel.groups
        for line in (
            *group.lines,
            *(text for part in group.parts for text in part.lines),
        )
    )
    assert lines.index("<@&202>") < lines.index("<@&201>"), lines


def _drawn_at(card):
    """Each key a card saves, at the place of the section that draws it; a value a
    transform derives, at the place of its first part."""
    place = {}
    for index, section in enumerate(card.sections):
        for key in owned_keys(section):
            place.setdefault(key, index)
    rule = transform(card.transform.name) if card.transform else None
    parts = [place[key] for key in (rule.part_keys if rule else ()) if key in place]
    if rule and parts:
        place.setdefault(rule.value_key, min(parts))
    return place


def _summarized_keys(definition, card):
    """The keys the panel lists for `card`, a saved item's for a card of a list,
    from a document that keeps them in the reverse of the declared order."""
    saved = {field.key: "1" for field in reversed(card.fields)}
    composition = definition.composition
    if composition is not None and card in composition.steps:
        entries = {key: {"value": value} for key, value in saved.items()}
        [item] = titled_items(composition, [entries], "pt-br")
        return [key for key, entry in item.items() if not entry.get("hidden")]

    rows = panel_rows(definition, {"enabled": True, **saved}, "pt-br")
    return [row.key for row in rows]


CARDS = [
    pytest.param(definition.key, step, id=f"{definition.key}.{step.key}")
    for definition in REGISTRY.load_all()
    for step in (
        *definition.steps,
        *(definition.composition.steps if definition.composition else ()),
    )
    if isinstance(step, CardStep)
]


@pytest.mark.parametrize("form,card", CARDS)
def test_every_card_reads_on_the_panel_in_the_order_it_draws_its_settings(form, card):
    """Broke as: a reaction roles menu read Canal, Cargos, Modo and Conteúdo da
    mensagem on its card, and Canal, Conteúdo, Modo and Cargos on the review and the
    panel, which listed an item's entries in the order its `fields` happened to be
    written. Shared behaviour: the order summaries list a card's keys
    (`produced_keys` in `form_yaml.py`, read by `titled_items` and `panel_rows`).
    Consumer that exposed it: reaction_roles (step 52 round 3 critic, M2).
    Guaranteed: every card's settings, the top-level cards' and each list item's,
    read on the review and the panel in the order the card draws its sections,
    whatever order they were declared or saved in."""
    definition = REGISTRY.get(form)
    place = _drawn_at(card)

    shown = [key for key in _summarized_keys(definition, card) if key in place]

    assert [place[key] for key in shown] == sorted(place[key] for key in shown), shown


def test_rows_a_feature_builds_read_in_the_order_its_card_draws_them():
    """Broke as: the birthdays' Configurações screen listed the rows its feature
    builds as the feature wrote them, Canal, Mencionar, Fuso horário, Horário,
    while the card draws Canal, Fuso horário, Horário, Mencionar. Shared behaviour:
    the rows a feature hands the panel (`placed` in `summary.py`). Consumer that
    exposed it: reminders_birthday (step 52 round 3, beside the critic's M2).
    Guaranteed: the panel lists a feature's rows in the order the card draws their
    keys, whatever order the feature built them in."""
    definition = REGISTRY.get("reminders_birthday")
    card = definition.step("birthday_config")
    place = _drawn_at(card)
    built = tuple(
        PanelRow(key=field.key, title=field.key, value="1")
        for field in reversed(card.fields)
        if not field.hidden
    )

    keys = [row.key for row in placed(built, definition, "pt-br")]

    assert [place[key] for key in keys] == sorted(place[key] for key in keys), keys


TEXT_STEPS = [
    pytest.param(step, id=f"{definition.key}.{step.key}")
    for definition in REGISTRY.load_all()
    for step in (
        *definition.steps,
        *(definition.composition.steps if definition.composition else ()),
    )
    if isinstance(step, TextStep)
]


@pytest.mark.parametrize("step", TEXT_STEPS)
def test_a_typed_setting_has_one_name_on_its_step_its_review_and_its_panel(step):
    """Broke as: the StreamElements streamer read "Username do streamer" on its
    step and its edit, and "Streamer" on the review and the panel. Shared
    behaviour: a text step's item label, its `label` when written and its `title`
    otherwise (`text.py`), beside the summaries' row, which reads its `title`.
    Consumer that exposed it: stream_elements_commands (step 52 round 3 critic,
    M5). Guaranteed: a typed setting is called the same on its step, its review and
    its panel."""
    named = step.label or step.title

    assert all(named.get(locale) == step.title.get(locale) for locale in LOCALES)


def test_a_default_or_custom_choice_reads_on_the_review_as_on_the_card():
    """Broke as: the birthdays' message read "Padrão do Keiko" on its card and
    "Padrão" on the review and the panel. Shared behaviour: the value of a
    default-or-custom mode on the summaries (`format_value` in `styles.py`) and
    the birthdays' settings row. Consumer that exposed it: reminders_birthday (step
    52 round 3 critic, N5). Guaranteed: Keiko's default and the admin's own read
    the same on the card, the review and the panel."""
    definition = REGISTRY.get("reminders_birthday")
    rows = {
        mode: next(
            row
            for row in panel_rows(definition, {"default_message_mode": mode}, "pt-br")
            if row.key == "default_message_mode"
        )
        for mode in ("default", "custom")
    }

    shown = {mode: row_value(row, "pt-br")[0] for mode, row in rows.items()}

    assert shown == {
        mode: ml(f"texts.badges.{mode}", "pt-br") for mode in ("default", "custom")
    }


def _block_texts(panel):
    return {
        group.heading: "\n".join(
            (*group.lines, *(text for part in group.parts for text in part.lines))
        )
        for group in panel.groups
    }


@pytest.mark.parametrize("mode", ["block_all", "allow_all"])
def test_a_panel_lists_the_settings_a_card_group_holds_under_that_group(mode):
    """Broke as: Bloqueio de Links' card holds its allowed channels and roles inside
    Exceções, with the allowed websites and links, while the review and the panel
    listed the channels and the roles under Configurações Gerais. Shared behaviour:
    the panel group of a card's key (`groups` in `summary.py`), now read from the
    card `group` section that draws it. Consumer that exposed it: block_links (step
    52 round 3 critic, M3). Guaranteed: in each mode, the review and the panel list
    under Exceções exactly what the card's Exceções holds, in the card's order."""
    definition = REGISTRY.get("block_links")
    card = definition.step("link_settings")
    labels = {field.key: card.label_of(field).get("pt-br") for field in card.fields}
    document = {**BLOCK_LINKS_DOC, "mode": mode}
    held = ["allowed_chats", "allowed_roles"]
    held += ["allowed_links"] * (mode == "block_all")

    panel = panel_screen(definition, document, "pt-br", PanelExtras()).components[0]
    texts = _block_texts(panel)
    group = next(section for section in card.sections if section.key == "exceptions")
    exceptions = texts[f"### {group.label.get('pt-br')}"]
    general = texts[f"### {card.title.get('pt-br')}"]

    places = [exceptions.find(f"**{labels[key]}:**") for key in held]
    assert -1 not in places and places == sorted(places), exceptions
    assert not any(f"**{labels[key]}:**" in general for key in held), general


def test_a_list_reads_with_the_emoji_of_the_card_section_that_draws_it():
    """Broke as: Bloqueio de Links drew 📌 beside its blocked links in "Bloquear
    alguns" and beside its allowed custom links in "Bloquear todos", one emoji for
    two opposite lists. Shared behaviour: the emoji of a list's row on the review
    and the panel (`panel_rows` in `summary.py`), now the one of the card section
    that draws the list in the mode in force. Consumer that exposed it: block_links
    (step 52 round 3 critic, N8). Guaranteed: each mode's list wears the emoji its
    card section wears, and the two lists wear different ones."""
    definition = REGISTRY.get("block_links")
    card = definition.step("link_settings")
    drawn = {}
    for mode in ("block_all", "allow_all"):
        document = {**BLOCK_LINKS_DOC, "mode": mode}
        [row] = [
            row
            for row in panel_rows(definition, document, "pt-br")
            if row.key == "custom_links"
        ]
        [section] = [
            section
            for section in card.sections
            if section.adds_to() == "custom_links"
            and evaluate(section.when, Scope({"mode": mode}))
        ]
        drawn[mode] = (row.icon, section.emoji)

    assert all(row == section for row, section in drawn.values()), drawn
    assert drawn["block_all"][0] != drawn["allow_all"][0], drawn


def _listed_flows():
    from tests.behavioral.flows import (
        kick,
        reaction_roles,
        twitch,
        youtube,
        youtube_live,
    )

    return [kick, reaction_roles, twitch, youtube, youtube_live]


@pytest.mark.parametrize("flow", _listed_flows(), ids=lambda flow: flow.FORM)
def test_an_item_is_headed_by_one_item_and_counted_with_no_noun(flow):
    """Broke as: each item of a list was headed by the list's own plural title and
    its number ("Menus #1", "Notificações #1"), and the count beside the list read
    "1 de 2 configurados", a masculine noun after a feminine list. Shared
    behaviour: an item's heading (`item_heading` in `summary.py`) and the lists'
    `counter` (`counter` of `app/forms/vocabulary.yml`, once `set_up_counter`).
    Consumer that exposed it: every list command's review and panel (step 52
    round 3 critic, M1). Guaranteed: an item is headed by the name of one item,
    its card's title, never the list's, and the count reads only its numbers."""
    definition = REGISTRY.get(flow.FORM)
    composition = definition.composition
    panel = panel_screen(definition, flow.ENABLED, "pt-br", PanelExtras())
    headings = [
        shown.heading for shown in panel.components[0].groups if "#1" in shown.heading
    ]
    counts = [
        line
        for group in panel.components[0].groups
        for part in group.parts
        for line in part.lines
        if line.startswith(f"{composition.emoji} **")
    ]

    item = composition.steps[0].title.get("pt-br")
    assert headings == [f"### {item} #1"], headings
    assert item != composition.title.get("pt-br")
    assert counts and all(re.search(r":\*\* \d+ de \d+$", line) for line in counts)


def test_a_panel_with_actions_titles_its_settings_as_their_sibling():
    """The owner's round 2 marks (step 52, t10: "faltou subtítulo configurações"):
    auto roles' settings sat headless above "Ações", so the two read as unrelated.
    A panel that draws Actions heads its first block "Configurações" when it has no
    heading of its own, in the same style as "Ações"; a block that has one keeps it
    (Bloqueio de Links' "Configurações Gerais"), and a panel without Actions adds
    none."""
    syncing = Operation("Sincronizar cargos", "Dou os cargos agora.", SYNC)
    document = {
        "enabled": True,
        "default_roles": {"style": "role", "values": "202"},
        "default_roles_bot": {"style": "role", "values": ["201"]},
    }
    roles = REGISTRY.get("default_roles")
    settings = f"### {ml('texts.panel_actions.settings', 'pt-br')}"
    actions = f"### {ml('texts.panel_actions.title', 'pt-br')}"

    with_actions = panel_screen(
        roles, document, "pt-br", PanelExtras(actions=(syncing,))
    ).components[0]
    without = panel_screen(roles, document, "pt-br", PanelExtras()).components[0]
    _definition, links, _context = _block_links_panel(PanelExtras(actions=(syncing,)))
    headings = [group.heading for group in with_actions.groups]

    assert headings[0] == settings and with_actions.groups[0].lines[0] == settings
    assert headings[-1] == actions and headings.count(settings) == 1
    assert settings not in {group.heading for group in without.groups}
    assert settings not in {
        shown.heading for shown in screen(links).components[0].groups
    }


def test_a_panel_with_no_operation_has_no_actions():
    """A feature with views only (welcome) or nothing of its own draws no Ações."""
    panel = PanelExtras(extra_buttons=(PREVIEW,))
    _definition, opened, _context = _block_links_panel(panel)
    heading = f"### {ml('texts.panel_actions.title', 'pt-br')}"

    assert "aside:preview" in _actions(screen(opened).buttons)
    assert heading not in {
        shown.heading for shown in screen(opened).components[0].groups
    }


def _ladder_row():
    composition = REGISTRY.get("default_roles").composition
    rungs = [
        {"time": {"value": "P7D", "title": "Tempo"}, "role": {"value": "201"}},
        {"time": {"value": "P30D", "title": "Tempo"}, "role": {"value": "202"}},
    ]
    return composition, PanelRow(
        "role_ladder", "Cargos por tempo", rungs, "composition", composition=composition
    )


def test_every_remove_of_a_list_is_red_on_the_setup_and_on_the_panel():
    """XP's `red_remove` became the default (step 52): a list's group screen draws
    each item's Remove red wherever it is drawn, and the Remove under a list too."""
    composition, row = _ladder_row()

    blocks = group_list(row, "pt-br", "Cargos por tempo", collapsed=True)
    removes = [
        button.style
        for block in blocks
        for button in block.actions
        if button.action.startswith("remove")
    ]
    [under] = list_remover(composition, 2, "pt-br")

    assert removes == ["danger", "danger"]
    assert (under.action, under.style) == ("remove:role_ladder", "danger")


def test_the_panels_pickers_and_questions_are_cards():
    """The last embeds of the panel (step 52): its pickers and its red questions
    are Components V2 cards beside Keiko's picture, the questions in red, each
    closed by the report line it is given; the picture and the colour are the ones
    the component each names gives it."""
    definition = REGISTRY.get("reminders_birthday")
    footer = standard_footer("pt-br")
    base = picker_base(definition, "pt-br")
    picker = picker_screen(base, "Escolha", (), 1, "pt-br")
    member = member_picker_screen(definition, "edit_member", "pt-br")
    removal = removal_screen("pt-br", ["Item"], footer=footer)
    delete = delete_screen("pt-br", "Lembretes de Aniversário", "active", footer)

    for card in (picker, member, removal, delete):
        assert card.flavour == "components_v2" and card.is_layout
        assert component_picture(card.component) == picture("default")
    assert component_accent(picker.component) == colour("brand")
    assert component_accent(member.component) == colour("brand")
    assert component_accent(removal.component) == colour("danger")
    assert component_accent(delete.component) == colour("danger")
    assert removal.layout_footer == delete.layout_footer == footer
    assert [button.style for button in delete.buttons] == [
        "danger",
        "primary",
        "secondary",
    ]


def test_the_panels_disable_question_is_a_red_card_with_the_report_line():
    definition, opened, context = _block_links_panel(PanelExtras())

    asked = decided(
        definition, opened.session, evt(Lifecycle, action="disable"), context
    )

    question = screen(asked)
    assert question.is_layout and component_accent(question.component) == colour(
        "danger"
    )
    assert question.layout_footer == standard_footer("pt-br")


def test_a_quote_row_reads_its_values_as_quotes_under_its_bare_title():
    """P3 (step 52): a row in the `quote` style writes its title in bold on its own
    line, with no colon, and each value as a quote under it; its empty value is one
    word, beside its label (round 3: a value inline unless it spans lines)."""
    row = PanelRow(
        "next",
        "Próximos aniversários",
        ["<@1>: 12 de maio", "<@2>: 12 de junho"],
        style="quote",
        icon="🎉",
    )
    empty = PanelRow("next", "Próximos aniversários", [], style="quote", icon="🎉")

    assert row_line(row, *row_value(row, "pt-br")) == (
        "🎉 **Próximos aniversários**\n> <@1>: 12 de maio\n> <@2>: 12 de junho"
    )
    assert row_line(empty, *row_value(empty, "pt-br")) == (
        f"🎉 **Próximos aniversários:** {ml('texts.empty_value', 'pt-br')}"
    )


def test_a_row_under_a_heading_of_plain_lines_reads_no_emoji():
    """The owner's round 2 marks (step 52), the birthday summary: the heading keeps
    its emoji and the lines under it lose theirs, a value beside its label and a
    list quoted under it."""
    total = PanelRow("total", "Total de aniversários", "1", icon="🎉", group_plain=True)
    next_ones = PanelRow(
        "next", "Próximos", ["<@1>: 12 de maio"], "quote", "🎉", group_plain=True
    )

    assert row_line(total, *row_value(total, "pt-br")) == "**Total de aniversários:** 1"
    assert row_line(next_ones, *row_value(next_ones, "pt-br")) == (
        "**Próximos**\n> <@1>: 12 de maio"
    )


def _beside_summary(definition, target="summary"):
    settings = definition.groups["settings"]
    button = settings.button.model_copy(update={"beside": target})
    groups = {
        **definition.groups,
        "settings": settings.model_copy(update={"button": button}),
    }
    return definition.model_copy(update={"groups": groups})


def _birthday_screen(definition, pages=BIRTHDAY_PAGES, document=BIRTHDAY_DOC):
    panel = PanelExtras(rows=BIRTHDAY_ROWS, pages=pages)
    return panel_screen(definition, document, "pt-br", panel)


def test_a_group_button_declared_beside_a_heading_sits_beside_it():
    """P4 (step 52): `groups.<id>.button.beside` draws the button that opens the
    group beside the heading it names instead of on the panel's last row, and the
    panel still needs no Edit of its own."""
    plain = _birthday_screen(_beside_summary(REGISTRY.get("reminders_birthday"), None))
    beside = _birthday_screen(REGISTRY.get("reminders_birthday"))

    footer = [
        button.action
        for shown in beside.components[0].groups
        for button in shown.actions
    ]
    summary = beside.components[0].groups[0]
    assert "edit:group:settings" not in footer
    assert summary.button is not None
    assert summary.button.action == "edit:group:settings"
    assert "edit:group:settings" in [
        button.action
        for shown in plain.components[0].groups
        for button in shown.actions
    ]
    assert _actions(beside.buttons) == _actions(plain.buttons)
    assert "edit" not in _actions(beside.buttons)


def test_a_paged_list_with_search_adds_after_search_on_its_row():
    """P4 (step 52): the birthday list reads its page under its heading with no Add
    beside it; Adicionar follows Pesquisar on the row under the pages, alone while
    the list is empty, and the panel's own row draws no second Add."""
    definition = _beside_summary(REGISTRY.get("reminders_birthday"))
    listed = _birthday_screen(definition)
    empty_document = {**BIRTHDAY_DOC, "reminders_birthday": {"style": "composition"}}
    empty_page = (PanelPage("Aniversários", ("Nenhum ainda",)),)
    empty = _birthday_screen(definition, empty_page, empty_document)

    def rows(shown):
        return [
            [button.action for button in row_group.actions]
            for row_group in shown.components[0].groups
            if row_group.actions and not row_group.lines
        ]

    page = [
        row_group
        for row_group in listed.components[0].groups
        if row_group.lines[:1] == ("### Aniversários de Maio",)
    ]
    assert page and not page[0].parts, "no Add beside the page's heading"
    assert rows(listed) == [["search", "add:reminders_birthday"]]
    assert rows(empty) == [["add:reminders_birthday"]]
    assert "add" not in _actions(listed.buttons)


def test_a_group_button_beside_an_unknown_heading_is_refused():
    raw = DiskSource().load("reminders_birthday")
    raw["groups"]["settings"]["button"]["beside"] = "nowhere"

    with pytest.raises(CompileError, match="'nowhere' is no other entry of groups"):
        compile_form("reminders_birthday", raw)


CUSTOM = "https://cdn.discordapp.com/attachments/999/1/custom-banner.png"


def test_an_uploaded_image_is_drawn_as_its_picture_not_its_link():
    """P8 (step 52): the panel and the review draw an uploaded image as the picture
    under its bold label, never its link."""
    definition = REGISTRY.get("welcome_messages")
    document = {
        "welcome_messages_channel": {"style": "channel", "values": "101"},
        "welcome_design": "custom_only",
        "welcome_custom_image": CUSTOM,
    }
    rows = panel_rows(definition, document, "pt-br")
    groups = panel_groups(rows, "Boas-vindas", "pt-br", managed=True)

    texts = [
        line
        for group in groups
        for line in (
            *group.lines,
            *(text for part in group.parts for text in part.lines),
        )
    ]
    pictures = [group.media for group in groups] + [
        part.media for group in groups for part in group.parts
    ]
    label = shared_vocabulary().texts["custom_image"].get("pt-br")
    assert CUSTOM not in "\n".join(texts)
    assert any(line.endswith(f"**{label}**") for line in texts), texts
    assert CUSTOM in pictures


def test_a_context_names_a_folders_other_slash_command():
    """P6 (step 52): `${context.commands.<key>.<name>}` reads a slash command of a
    folder's `slash.commands` (birthdays' /aniversário); a context menu has no
    slash name to read."""
    written = {"en-us": "Use `${context.commands.reminders_birthday.personal}`"}
    written["pt-br"] = written["en-us"]

    loaded = with_context(written, "reminders_birthday")

    assert loaded == {"en-us": "Use `/birthday`", "pt-br": "Use `/aniversário`"}
    with pytest.raises(ValueError, match="commands has no block_links.check"):
        with_context({"en-us": "${context.commands.block_links.check}"}, "x")


def _card(form, mode, step_key, answers=None):
    definition = REGISTRY.get(form)
    session = new_session(
        (definition.key, 1),
        mode,
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        parent_id="p" if isinstance(mode, AddItem) else None,
        answers=answers,
    )
    started = decided(definition, session, evt(events.Started))
    if step_key != started.session.cursor:
        started = decided(
            definition, started.session, evt(events.Answered, step_key="form")
        )
    [card] = [
        component
        for component in screen(started).components
        if isinstance(component, Card)
    ]
    return {view.key: view for view in card.sections}


def test_the_card_quotes_every_line_of_a_multi_line_value():
    """P7 (step 52): the reaction roles' content quotes its text under its title,
    both lines, not only the first; a code block of messages stays as it is. Since
    round 9 the content is a group on the card, its text and side image quoted."""
    sections = _card("reaction_roles", AddItem(), "menu")

    content = sections["content"].preview
    assert len(content) > 2 and all(line.startswith("> ") for line in content), content


def test_an_empty_uploaded_image_reads_em_branco_on_the_card():
    """P8 (step 52): while no picture is sent, the upload item quotes the empty
    value like every other item, and the picture replaces it once sent."""
    shown = {"welcome_design": Answer("custom_only")}
    sent = {**shown, "welcome_custom_image": Answer(CUSTOM)}
    empty = _card("welcome_messages", Setup(), "welcome_config", shown)
    pictured = _card("welcome_messages", Setup(), "welcome_config", sent)

    assert empty["image"].preview == (f"> {ml('texts.empty_value', 'pt-br')}",)
    assert (pictured["image"].preview, pictured["image"].media) == ((), CUSTOM)


@pytest.mark.parametrize("form", ["welcome_messages", "default_roles"])
def test_a_paused_panel_draws_the_same_blocks_as_a_running_one(form):
    """Broke as: a card that leaves its title to the intro (welcome's and auto roles'
    since step 52 round 2) was headed "### <command title>" on the paused panel only,
    since the panel compared the card's title to its own with " (Pausado)" after it.
    Shared behaviour: the panel's headings (`panel_groups` over `panel_screen`'s
    title). Consumer that exposed it: welcome_messages and default_roles. Guaranteed:
    pausing changes the panel's title and its button, never its blocks."""
    from tests.behavioral.flows import roles, welcome

    definition = REGISTRY.get(form)
    document = {"welcome_messages": welcome.ENABLED, "default_roles": roles.ENABLED}
    running = panel_screen(definition, document[form], "pt-br", PanelExtras())
    paused = panel_screen(
        definition, document[form], "pt-br", PanelExtras(enabled=False)
    )

    def headings(screen):
        return [group.heading for group in screen.components[0].groups]

    assert paused.components[0].title != running.components[0].title
    assert headings(paused) == headings(running)


PICTURE = "https://static-cdn.jtvnw.net/gaules.png"


def _pictured_step(**changes):
    definition = REGISTRY.get("stream_elements_commands")
    [step] = [
        step for step in definition.steps if isinstance(step, TextStep) and step.image
    ]
    changed = step.model_copy(update=changes)
    steps = tuple(changed if each is step else each for each in definition.steps)
    return definition.model_copy(update={"steps": steps}), changed


def _drawn_part(definition, step, known):
    group = PanelGroup(step.key, "Streamer", ("> gaules",))
    [drawn] = pictured_groups(
        (group,), definition, {step.key: "gaules"}, Looked(known, {}, "pt-br")
    )
    [part] = drawn.parts
    return part


def test_a_pictured_value_without_about_lines_shows_its_picture_alone():
    """Broke as: a text step declaring `image` and no `about` compiled, then the
    review and the panel raised while drawing its picture, unpacking the lines
    beside it by position from an empty tuple. Shared behaviour: the profile of a
    looked-up value (`app/forms/form/profiles.py`), read by every review and panel
    that pictures a step's value. Guaranteed: the picture shows with no line beside
    it."""
    definition, step = _pictured_step(about=None)

    part = _drawn_part(definition, step, {step.image: PICTURE})

    assert part.thumbnail == PICTURE
    assert part.about == ()


def test_a_pictured_value_whose_page_was_not_found_keeps_the_check_in_subtext():
    """Broke as: when the lookup found no page for the account, the line asking to
    check the picture was read as the page's link and lost its subtext marker on the
    review and the panel. Shared behaviour: the profile of a looked-up value
    (`app/forms/form/profiles.py`). Guaranteed: the check line reads in subtext, and
    a found page reads as its link above it."""
    definition, step = _pictured_step()
    check = f"-# {ml('texts.check_picture', 'pt-br')}"

    alone = _drawn_part(definition, step, {step.image: PICTURE})
    found = _drawn_part(
        definition,
        step,
        {step.image: PICTURE, step.about.link: "https://twitch.tv/gaules"},
    )

    assert alone.about == (check,)
    assert found.about == ("[twitch.tv/gaules](https://twitch.tv/gaules)", check)
