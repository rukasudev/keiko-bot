"""The manager: the panel's lines as an admin reads them, and what its buttons do."""

from dataclasses import replace

import pytest

from app.core import design, markdown
from app.core.commands import GLOBAL
from app.core.emoji import without_leading_emoji
from app.core.facts import facts
from app.core.utils import fill, ml
from app.forms.form import events
from app.forms.form.actions.action import Context
from app.forms.form.components import Card, Gallery, OptionSelect, Panel, Picker
from app.forms.form.copy import block_texts
from app.forms.form.effects import (
    Commit,
    Finalize,
    Notice,
    ResumeParent,
    ShowError,
)
from app.forms.form.form_state import (
    Answer,
    Edit,
    EditItem,
    Manage,
    Setup,
    Status,
    new_session,
)
from app.forms.form.manager import (
    Lifecycle,
    LifecycleConfirmed,
    PageTurned,
    PanelExtras,
    PanelPage,
    SearchRequested,
)
from app.forms.form.responses.responses import to_document
from app.forms.form.responses.styles import empty_value, format_value
from app.forms.form.responses.summary import (
    PanelRow,
    panel_groups,
    panel_rows,
    row_value,
    unwrap,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.forms.replay import (
    NOW,
    ORIGIN,
    REGISTRY,
    decided,
    evt,
    kinds,
    open_part,
    screen,
    start,
)

pytestmark = pytest.mark.unit


def _list(form):
    """The form's list step, whose copy the panel draws the list with."""
    return REGISTRY.get(form).composition


def _exceptions():
    """The block links Exceptions heading as the form writes it."""
    return REGISTRY.get("block_links").groups["exceptions"]


def _row_titles(form, document):
    return {
        row.key: row.title for row in panel_rows(REGISTRY.get(form), document, "pt-br")
    }


def _removal(removing, locale="pt-br", **values):
    """The remove question's texts for one item, several, or the last one."""
    return block_texts(
        "commands.responses.remove",
        facts(GLOBAL, removing=removing, items="", warning="", **values),
        locale,
    )


def _row(value, style=None):
    return PanelRow(key="k", title="Title", value=value, style=style)


def _grouped(**fields):
    return PanelRow(
        group="exceptions", group_title="Exceptions", group_declared=True, **fields
    )


def test_a_group_heading_carries_no_emoji_of_its_own():
    """Lucas: the panel emojis piled up. Every line already leads with its own
    icon, so the heading above them repeated one more."""
    rows = (
        _grouped(
            key="allowed_links",
            title="Websites",
            value=["youtube.com"],
            style="bullet",
            icon="🔗",
            target="card/allowed_links",
        ),
        _grouped(
            key="custom_links",
            title="Your links",
            value=[{}],
            style="composition",
            icon="📌",
            target="custom_links",
        ),
    )

    heading = panel_groups(rows, "Block Links", "pt-br")[0].heading

    assert heading == "### Exceptions"


def test_a_list_with_no_item_reads_on_one_line():
    """Broke as: "Your links:" and "None" came out on two lines, because an
    empty list was formatted as a block of items."""
    text, is_block = row_value(_row([], "composition"), "pt-br")

    assert (text, is_block) == (empty_value("pt-br"), False)


def _block_links_list():
    from app.forms.form.form_yaml import registry

    return registry.get("block_links").composition


def test_an_empty_list_of_a_declared_group_offers_add_instead_of_edit():
    """Lucas: the Exceptions heading showed one button for the popular sites
    and none for his own links, because an empty list has nothing to edit."""
    rows = (
        _grouped(
            key="allowed_links",
            title="Websites",
            value=[],
            style="bullet",
            icon="🔗",
            target="card/allowed_links",
            edit_label="Free a website",
        ),
        _grouped(
            key="custom_links",
            title="Your links",
            value=[],
            style="composition",
            icon="📌",
            target="custom_links",
            composition=_block_links_list(),
        ),
    )

    parts = panel_groups(rows, "Block Links", "pt-br")[0].parts

    assert [part.button for part in parts] == [
        "edit:card/allowed_links",
        "add:custom_links",
    ], "the button names the list it adds to, so its id never repeats another"
    assert [part.beside.label for part in parts if part.beside] == [
        "Free a website",
        ml("buttons.add.label", locale="pt-br"),
    ]
    assert parts[1].beside is not None
    assert (
        parts[1].beside.emoji == design.button("add").emoji and not parts[1].actions
    ), "the add emoji, and nothing to remove yet"


def test_an_empty_list_setting_reads_none_without_a_code_block():
    """Broke as: block_links with no popular site allowed showed six backticks."""
    for locale in ("pt-br", "en-us"):
        none = ml("texts.empty_value", locale=locale)
        for row in (
            _row({"style": "bullet", "values": []}),
            _row([], "channel"),
            _row([], "role"),
            _row([], "code"),
        ):
            text, is_block = row_value(row, locale)
            assert (text, is_block) == (none, False), row


def test_an_empty_list_formats_to_nothing_instead_of_an_empty_code_block():
    assert format_value([], "bullet", "pt-br") == ""
    assert format_value([], "numbered", "pt-br") == ""


def _links_document(count):
    from tests.behavioral.flows.block_links import ENABLED

    document = dict(ENABLED)
    document["custom_links"] = {
        "style": "composition",
        "values": [
            {"link": {"value": f"site{index}.com", "title": "Link", "style": "code"}}
            for index in range(count)
        ],
    }
    return document


def _reachable(count):
    from app.forms.form.form_yaml import registry
    from app.forms.form.responses.summary import (
        every_setting_has_a_button,
        panel_groups,
        panel_rows,
    )

    definition = registry.get("block_links")
    document = _links_document(count)
    rows = panel_rows(definition, document, "pt-br")
    groups = panel_groups(rows, "Bloquear Links", "pt-br")
    return every_setting_has_a_button(definition, document, groups, "pt-br", rows)


def test_a_list_longer_than_the_screen_keeps_the_panel_edit():
    """Broke as: a heading's own screen draws only the first three items, but
    the panel counted every item of the list as covered and dropped the global
    Edit, which was the only way to reach the fourth."""
    from app.constants import ViewConstants

    shown = ViewConstants.GROUP_ITEMS_SHOWN

    assert _reachable(shown) is True, "the screen buttons all of them"
    assert _reachable(shown + 1) is False, "the panel keeps its Edit for the rest"


def test_a_boolean_stored_as_a_string_reads_as_no():
    """Broke as: a styled option persists "True"/"False" as a STRING, and the
    old formatter read "False" as truthy and showed "Sim". The guarantee moved
    here with the formatter when the old engine's copy was deleted."""
    no, yes = ml("texts.boolean.no", "pt-br"), ml("texts.boolean.yes", "pt-br")
    assert format_value("False", "boolean", "pt-br") == no
    assert format_value("false", "boolean", "pt-br") == no
    assert format_value("True", "boolean", "pt-br") == yes
    assert format_value(False, "boolean", "pt-br") == no
    assert format_value(True, "boolean", "en-us") == ml("texts.boolean.yes", "en-us")


def test_the_code_style_keeps_one_value_inline_and_a_list_in_a_block():
    """The `code` style renders a URL monospaced on the panel and the review:
    one value inline, several as a bullet list (P4, beta.2), never a code block.
    Moved here with the formatter."""
    assert format_value("meusite.com.br", "code", "pt-br") == "`meusite.com.br`"
    listed = format_value(["a.com", "b.com"], "code", "pt-br")
    assert listed == "\n- `a.com`\n- `b.com`"
    assert "```" not in format_value(["a", "b"], "bullet", "pt-br")


def test_message_texts_read_in_a_code_block_and_one_message_quoted():
    """R2 (beta.2 round 2): several message texts read inside a code block of `• `
    lines, while a list of names keeps its Markdown bullets. Step 52 round 6 (v40):
    one message reads quoted, every line of it, as a message to the member does."""
    expected = "\n```• Oi {user}\n• Olá```"
    assert format_value(["Oi {user}", "Olá"], "code-block", "pt-br") == expected
    assert format_value("Oi {user}; Olá", "code-block", "pt-br") == expected
    assert format_value(["Oi"], "code-block", "pt-br") == "\n> Oi"
    assert format_value(["Oi\n{link}"], "code-block", "pt-br") == "\n> Oi\n> {link}"
    assert format_value(["a.com", "b.com"], "bullet", "pt-br") == "\n- a.com\n- b.com"


def _panel_text(panel) -> str:
    lines = [panel.intro]
    for group in panel.groups:
        lines.extend((group.heading, *group.lines))
        for part in group.parts:
            lines.extend((*part.lines, *part.body))
    return "\n".join(lines)


def test_a_saved_list_of_messages_reads_in_the_style_the_form_declares():
    """R2: a document saved before the messages had their own style keeps the
    old `bullet` style; the panel reads the style the form declares, so the
    messages of every item read as messages, one of them quoted (step 52 round 6),
    never as a bullet of names."""
    from tests.behavioral.flows.twitch import ENABLED, MESSAGE

    _definition, panel = start(
        "notifications_twitch", Manage(), context=Context(document=ENABLED)
    )
    drawn = _panel_text(screen(panel).components[0])

    assert markdown.value(MESSAGE) in drawn, drawn
    assert f"- {MESSAGE}" not in drawn, drawn


BLOCK_LINKS_DOC = {
    "guild_id": "123456789",
    "enabled": True,
    "mode": "block_all",
    "allowed_chats": {"style": "channel", "values": "100"},
    "allowed_roles": {"style": "role", "values": "201"},
    "allowed_links": {"style": "bullet", "values": ["youtube.com"]},
    "custom_links": {
        "style": "composition",
        "values": [
            {
                "link": {
                    "value": "meusite.com.br",
                    "title": "Link ou Site",
                    "style": "code",
                }
            },
            {
                "link": {
                    "value": "docs.example.org",
                    "title": "Link ou Site",
                    "style": "code",
                }
            },
        ],
    },
    "answer": "Nada de links aqui! :p",
}


def test_the_manager_renders_the_panel_with_grouped_settings():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    panel = screen(decision).components[0]
    assert isinstance(panel, Panel)
    assert [group.key for group in panel.groups] == ["link_settings", None]
    assert [part.button for part in panel.groups[1].parts] == [
        "edit:group:exceptions",
        "add:custom_links",
    ]
    mode = next(
        section
        for section in definition.step("link_settings").sections
        if section.key == "mode"
    )
    block_all = next(
        option.label for option in mode.options if option.value == "block_all"
    )
    line = f"**{mode.label.get('pt-br')}:** {without_leading_emoji(block_all.pt_br)}"
    assert line in panel.groups[0].lines[1], "its value beside its label (round 3)"
    buttons = screen(decision).buttons
    assert [button.action for button in buttons] == [
        "lifecycle:pause",
        "lifecycle:disable",
        "aside:history",
        "aside:stats",
        "aside:help",
    ], "the list carries its own Add and Remove inside the card"
    assert [button.style for button in buttons] == ["secondary"] * 5
    assert (buttons[1].label, buttons[1].emoji) == (
        ml("buttons.disable.label", "pt-br"),
        "⏹️",
    )


def test_the_block_links_lists_are_named_after_the_mode_in_force():
    """bl-4 (beta.2): blocking all, the custom links are the allowed ones under
    "Exceções"; blocking some, they are the blocked ones, "Links bloqueados", and
    the edit and remove pickers name them the same way. Since step 52 round 3 the
    review and the panel group what the card groups: blocking some, the blocked
    links are a block of their own, and Exceções holds the channels and the roles,
    as the card's Exceções does."""
    from app.forms.form.manager import group_screen
    from app.forms.form.responses.summary import edit_options, remove_options

    blocking_some = {**BLOCK_LINKS_DOC, "mode": "allow_all"}
    definition, decision = start(
        "block_links", Manage(), context=Context(document=blocking_some)
    )
    panel = screen(decision).components[0]
    blocked_links = _list("block_links").overrides[0].title.get("pt-br")
    group = next(
        shown
        for shown in panel.groups
        if any(
            f"**{blocked_links}" in line for part in shown.parts for line in part.lines
        )
    )
    body = "\n".join(line for part in group.parts for line in part.lines)

    opened = group_screen(definition, blocking_some, "pt-br", "exceptions")
    exceptions = _exceptions().title.get("pt-br")
    assert opened.components[0].title == f"{_exceptions().emoji} {exceptions}"
    assert exceptions not in group.heading, group.heading
    assert _row_titles("block_links", BLOCK_LINKS_DOC)["allowed_links"] not in body
    edited = edit_options(definition, blocking_some, "pt-br")
    listed = [option.label for option in edited if "$" in option.value]
    assert listed[0] == f"{blocked_links} #1", listed
    removed = remove_options(definition, blocking_some, "pt-br")
    assert [option.label for option in removed] == [
        "meusite.com.br",
        "docs.example.org",
    ], "Remove lists the links themselves (P4)"


def rungs_max(definition):
    """The most time roles the auto roles' ladder holds."""
    return definition.step("role_ladder").items.max


def _ladder_screens(rungs=()):
    """The time roles' screen of auto roles holding `rungs`, on the setup and on the
    panel, both over the same answers, the stacking choice on Não."""
    definition, started = start("default_roles", answers={"role_ladder": Answer(rungs)})
    card = definition.step("default_roles_config")
    [group] = [
        index
        for index, section in enumerate(card.sections)
        if section.collapsed_on_card()
    ]
    on_card = decided(
        definition, started.session, evt(events.Answered, step_key="form")
    )
    opened = evt(events.SectionOpened, step_key=card.key, index=group)
    setup = screen(decided(definition, on_card.session, opened))

    document = to_document(definition.steps, on_card.session.answers, "pt-br")
    if not rungs:
        document["role_ladder"] = {"style": "composition", "values": []}
    document["role_ladder_accumulate"] = {"style": "boolean", "values": False}
    saved = Context(document=document)
    _, panel = start("default_roles", Manage(), context=saved)
    edit = evt(events.EditRequested, target="group:ladder")
    drawn = screen(decided(definition, panel.session, edit, saved))
    return definition, setup, drawn


def _subtitle(count, definition):
    """The time roles' subtitle on their screen, holding `count` of them."""
    held = copy_text("vocabulary.texts.counter", "pt-br", count=count, max=5)
    assert rungs_max(definition) == 5
    return f"**{copy_text('vocabulary.texts.roles', 'pt-br')} ({held})**"


def test_a_collapsed_group_screen_is_the_panel_screen_on_the_setup_too():
    """The owner's mark (PR10 round 4, s19): the setup drew the time roles' screen
    its own way, one Remove under the items. A collapsed group's screen is drawn one
    way: for the same items the setup shows the panel's blocks and the panel's Back.
    Since the round 5 marks (n01, v29) the stacking choice comes first, its label over
    its own select on Não, then the list's subtitle with its count, "Cargos (3 de 5)",
    beside Add, then each item with its Edit and red Remove; the screen's title
    carries no count. Remove was grey on the setup and red on the panel (round 5);
    step 52 paints it red on both."""
    rungs = tuple(
        {"time": Answer(f"P{days}D"), "role": Answer(str(200 + index))}
        for index, days in enumerate((1, 3, 7))
    )
    definition, setup, drawn = _ladder_screens(rungs)
    stacking = definition.step("default_roles_config").sections[-1]
    assert setup.components[0].groups == drawn.components[0].groups
    assert setup.buttons == drawn.buttons

    setting, head, *items = setup.components[0].groups
    label = stacking.label.get("pt-br")
    assert setting.lines == (f"**{label}**",)
    assert setting.select is not None and setting.select.slot == stacking.keys.value
    words = [ml(f"texts.boolean.{word}", "pt-br") for word in ("yes", "no")]
    assert [option.label for option in setting.select.options] == words
    assert [option.selected for option in setting.select.options] == [False, True]
    assert head.lines == (_subtitle(3, definition),)
    assert head.button is not None and head.button.action == "add:role_ladder"
    for shown in (setup, drawn):
        assert "(" not in shown.components[0].title, "the count reads on the list"
    actions = [button.action for block in items for button in block.actions]
    assert actions == [
        action
        for index in range(3)
        for action in (f"edit:role_ladder${index}", f"remove_this:role_ladder${index}")
    ]
    removes = [
        removing
        for block in items
        for removing in block.actions
        if "remove" in removing.action
    ]
    assert {removing.style for removing in removes} == {"danger"}


def test_an_empty_list_keeps_add_beside_its_subtitle_on_the_screen_titled_like_it():
    """Broke as: the owner's mark (step 52 round 6, n01): with no time role yet, the
    time roles' screen drew Adicionar beside "Em branco", while once one was added it
    stood alone above the items. Shared behaviour: a list on the screen of a group
    titled like it (`item_groups` and `group_list` in `summary.py`), on the setup and
    on the panel. Consumer that exposed it: default_roles' time roles. Guaranteed:
    empty or filled, Add sits beside the list's subtitle with its count, "Cargos (0
    de 5)" while empty (the round 5 marks' layout), a divider above it, and an empty
    list reads the empty value on its own line right under it, as an item would
    read, the same on the setup and the panel."""
    import discord

    from app.forms.discord.views import layout_of

    definition, setup, drawn = _ladder_screens()
    for shown in (setup, drawn):
        groups = shown.components[0].groups
        position = next(
            index
            for index, group in enumerate(groups)
            if group.button is not None and group.button.action == "add:role_ladder"
        )
        head, empty = groups[position], groups[position + 1]
        assert head.lines == (_subtitle(0, definition),)
        assert head.button is not None and head.button.action == "add:role_ladder"
        assert empty.lines == (empty_value("pt-br"),)
        assert (empty.parts, empty.actions) == ((), ())
        view = layout_of(shown, lambda action, arg=None: f"k:s:1:{action}:{arg}", None)
        items = list(view.children[0].children)
        [row] = [
            index
            for index, item in enumerate(items)
            if isinstance(item, discord.ui.Section)
            and getattr(item.accessory, "custom_id", "") == "k:s:1:add:role_ladder"
        ]
        assert isinstance(items[row - 1], discord.ui.Separator), "a divider above"
        under = items[row + 1]
        assert isinstance(under, discord.ui.TextDisplay), "no divider under Add"
        assert under.content == empty_value("pt-br")
    assert setup.components[0].groups == drawn.components[0].groups


def test_a_section_edit_opens_a_child_over_that_step_seeded_from_the_document():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    opened = decided(
        definition,
        decision.session,
        evt(events.EditRequested, target="link_settings"),
        Context(document=BLOCK_LINKS_DOC),
    )
    child = opened.effects[0].session
    assert child.mode == Edit(("link_settings",))
    assert child.raw("answer") == "Nada de links aqui! :p"
    started = decided(
        definition, child, evt(events.Started), Context(document=BLOCK_LINKS_DOC)
    )
    assert started.session.cursor == "link_settings"
    done = decided(
        definition,
        started.session,
        evt(events.Answered, step_key="link_settings"),
        Context(document=BLOCK_LINKS_DOC),
    )
    assert (
        isinstance(done.effects[0], ResumeParent)
        and done.effects[0].child_mode == "edit"
    )
    committed = decided(
        definition,
        opened.session,
        evt(events.ChildFinished, child_mode="edit", answers=done.effects[0].answers),
        Context(document=BLOCK_LINKS_DOC),
    )
    assert (
        isinstance(committed.effects[0], Commit) and committed.effects[0].kind == "edit"
    )


def test_a_pause_that_fails_still_ends_with_the_error():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    asked = decided(definition, decision.session, evt(Lifecycle, action="pause"))
    failed = decided(
        definition,
        asked.session,
        evt(events.CommitFailed, kind="pause", error="RuntimeError"),
        Context(document=BLOCK_LINKS_DOC),
    )

    assert kinds(failed) == ["Finalize"] and failed.effects[0].kind == "error"
    assert failed.session.status is Status.FAILED
    assert [name for name, _props in failed.analytics] == ["feature.commit_failed"]


def test_delete_everything_without_the_question_deletes_nothing():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    stray = decided(
        definition,
        decision.session,
        evt(LifecycleConfirmed, action="disable"),
        Context(document=BLOCK_LINKS_DOC),
    )

    assert not [effect for effect in stray.effects if isinstance(effect, Commit)]


def test_removing_from_the_manager_commits_the_item():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    picker = decided(
        definition,
        decision.session,
        evt(events.RemoveRequested),
        Context(document=BLOCK_LINKS_DOC),
    )
    select = screen(picker).components[0]
    assert select.options[0].value == "custom_links$0"
    assert select.max_values == 2, "an optional list may lose every item"
    chosen = decided(
        definition,
        picker.session,
        evt(events.TargetsChosen, values=("custom_links$0", "custom_links$1")),
        Context(document=BLOCK_LINKS_DOC),
    )
    assert "- `meusite.com.br`\n- `docs.example.org`" in screen(chosen).description
    removed = decided(
        definition,
        chosen.session,
        evt(events.RemovalConfirmed),
        Context(document=BLOCK_LINKS_DOC),
    )
    commit = removed.effects[0]
    assert isinstance(commit, Commit) and commit.kind == "remove_item"
    assert commit.payload["indexes"] == [0, 1]
    assert [item["link"]["value"] for item in commit.payload["items"]] == [
        "meusite.com.br",
        "docs.example.org",
    ]


def test_a_removal_that_no_longer_matches_the_list_redraws_it():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    picker = decided(
        definition,
        decision.session,
        evt(events.RemoveRequested),
        Context(document=BLOCK_LINKS_DOC),
    )
    shorter = {
        **BLOCK_LINKS_DOC,
        "custom_links": {
            "style": "composition",
            "values": BLOCK_LINKS_DOC["custom_links"]["values"][:1],
        },
    }
    chosen = decided(
        definition,
        picker.session,
        evt(events.TargetsChosen, values=("custom_links$1",)),
        Context(document=shorter),
    )
    assert kinds(chosen) == ["Notice", "Render"]
    assert not [effect for effect in chosen.effects if isinstance(effect, Commit)]


def test_back_on_the_edit_dropdown_redraws_the_panel():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    picker = decided(
        definition,
        decision.session,
        evt(events.EditRequested, target="custom_links"),
        Context(document=BLOCK_LINKS_DOC),
    )
    assert [button.action for button in screen(picker).buttons] == ["picker_back"]
    back = decided(
        definition,
        picker.session,
        evt(events.PickerClosed),
        Context(document=BLOCK_LINKS_DOC),
    )
    assert back.session.status is Status.ACTIVE
    assert isinstance(screen(back).components[0], Panel)


def test_asides_never_touch_the_session():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    aside = decided(definition, decision.session, evt(events.Aside, name="history"))
    assert kinds(aside) == ["RunAside"]
    assert aside.session.revision == decision.session.revision


def test_the_panel_intro_prefers_the_panel_description():
    """Broke as: the panel read "Enabling this feature allows me to..." on a
    feature that was already on."""
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form

    raw = copy.deepcopy(DiskSource().load("block_links"))
    raw["steps"][0]["panel"] = {
        "description": {
            "en-us": "I keep an eye on links.",
            "pt-br": "Estou de olho nos links.",
        }
    }
    definition = compile_form("block_links", raw)

    def opened(mode, context):
        session = new_session(
            (definition.key, definition.version), mode, ORIGIN, ttl_seconds=60, now=NOW
        )
        return screen(decided(definition, session, evt(events.Started), context))

    panel = opened(Manage(), Context(document=BLOCK_LINKS_DOC)).components[0]
    assert panel.intro == "Estou de olho nos links."
    intro = opened(Setup(), None)
    assert "Estou de olho nos links." not in (intro.description or "")


BIRTHDAY_DOC = {
    "guild_id": "123456789",
    "enabled": True,
    "reminders_birthday": {
        "style": "composition",
        "values": [{"user": {"value": "777", "title": "Membro", "style": "user"}}],
    },
}


def test_edit_beside_a_list_kept_past_its_gate_opens_that_list():
    """Broke as: a list whose gate said "later" was kept on the panel once it
    held something, but the Edit beside it opened nothing, because the picker
    still dropped the step its gate refused."""
    document = {**BLOCK_LINKS_DOC, "add_custom": "false"}
    definition, decision = start(
        "block_links", Manage(), context=Context(document=document)
    )
    opened = decided(
        definition,
        decision.session,
        evt(events.EditRequested, target="custom_links"),
        Context(document=document),
    )
    picker = screen(opened).components[0]
    assert isinstance(picker, OptionSelect)
    assert [option.value for option in picker.options] == [
        "custom_links$0",
        "custom_links$1",
    ]


def test_edit_beside_a_member_keyed_list_opens_the_member_picker():
    """Broke as: the birthday list's own Edit drew a dropdown with no option,
    which Discord refuses."""
    definition, decision = start(
        "reminders_birthday", Manage(), context=Context(document=BIRTHDAY_DOC)
    )
    opened = decided(
        definition,
        decision.session,
        evt(events.EditRequested, target="reminders_birthday"),
        Context(document=BIRTHDAY_DOC),
    )
    picker = screen(opened).components[0]
    assert isinstance(picker, Picker) and picker.slot == "member"
    assert opened.session.awaiting == "member:edit"


STREAM_ELEMENTS_DOC = {"guild_id": "123456789", "enabled": True, "streamer": "shroud"}


def _panel(form, document, panel_rows=None):
    context = Context(document=document)
    panel = PanelExtras(rows=panel_rows)
    definition, decision = start(form, Manage(), context=context, panel=panel)
    return screen(decision), screen(decision).components[0]


def test_every_visible_step_is_a_panel_group_with_its_own_edit():
    """Broke as: a single step (a channel, a modal) had no Edit of its own, only
    the global Edit and a dropdown to pick the step."""
    from tests.behavioral.flows.welcome import ENABLED

    drawn, panel = _panel("stream_elements_commands", STREAM_ELEMENTS_DOC)
    assert [shown.key for shown in panel.groups] == ["streamer"]
    assert "edit" not in [button.action for button in drawn.buttons]

    drawn, panel = _panel("welcome_messages", ENABLED)
    [group] = panel.groups
    assert group.key == "welcome_config"
    assert [part.target for part in group.parts] == [
        "welcome_config/channel",
        "welcome_config/messages",
        "welcome_config/design",
    ]
    assert "edit" not in [button.action for button in drawn.buttons]


def test_every_panel_line_leads_with_its_icon_or_the_frisbee():
    """A line leads with its icon, under a heading too: block links' general settings
    and its exceptions alike (step 52 round 5, the owner's calibration); only a group
    of plain lines, a summary of counts, draws none."""
    _drawn, panel = _panel("block_links", BLOCK_LINKS_DOC)
    lines = [
        line
        for group in panel.groups
        for text in (
            *group.lines,
            *(line for part in group.parts for line in part.lines),
        )
        for line in text.split("\n")
    ]
    titles = _row_titles("block_links", BLOCK_LINKS_DOC)
    mode = next(line for line in lines if f"**{titles['mode']}:** " in line)
    assert mode.startswith("🚦 ")
    chats = next(line for line in lines if f"**{titles['allowed_chats']}:**" in line)
    assert chats.startswith("#️⃣ ")


def test_a_one_line_group_has_no_heading():
    _drawn, panel = _panel("stream_elements_commands", STREAM_ELEMENTS_DOC)
    [group] = panel.groups
    assert group.heading == ""
    assert len(group.lines) == 1 and "**" in group.lines[0]
    assert not group.lines[0].startswith("**")


def test_feature_rows_group_by_the_step_that_owns_their_key():
    from app.forms.form.responses.summary import PanelRow

    rows = (
        PanelRow(key="channel", title="Canal", value="100", style="channel"),
        PanelRow(key="timezone", title="Fuso", value="America/Sao_Paulo"),
        PanelRow(key="reminders_birthday", title="Total", value="3"),
        PanelRow(key="reminders_birthday", title="Próximos", value="<@1>"),
    )
    listed = {
        "guild_id": "1",
        "reminders_birthday": {
            "style": "composition",
            "values": [{"user": {"value": "1", "style": "user"}}],
        },
    }
    drawn, panel = _panel("reminders_birthday", listed, rows)
    summary, *_lists, footer_group = panel.groups
    assert summary.key is None, "Pesquisar replaces the Edit of the list (bd-6)"
    summary_title = REGISTRY.get("reminders_birthday").groups["summary"].title
    assert summary.heading == f"### {summary_title.get('pt-br')}"
    assert not any("Canal" in line for line in summary.lines), "Configurar holds them"
    footer = [button.action for button in footer_group.actions]
    assert footer == ["search"], "the list opens from Pesquisar"
    assert summary.button is not None
    assert summary.button.action == "edit:group:settings", (
        "the settings open from Configurações, beside the summary's heading"
    )
    assert "edit" not in [shown_button.action for shown_button in drawn.buttons]


def test_an_empty_list_offers_no_search():
    """Round 3 B: Pesquisar has nothing to find while the list is empty, the
    way Editar is hidden over an empty list (bd-4); Configurar stays."""
    from app.forms.form.responses.summary import PanelRow

    rows = (PanelRow(key="channel", title="Canal", value="100", style="channel"),)
    drawn, panel = _panel("reminders_birthday", {"guild_id": "1"}, rows)

    actions = [button.action for group in panel.groups for button in group.actions] + [
        button.action for button in drawn.buttons
    ]
    assert "search" not in actions
    assert "edit:group:settings" in actions


def test_feature_rows_without_keys_keep_the_global_edit():
    from app.forms.form.responses.summary import PanelRow

    rows = (PanelRow(key="", title="Total", value="3"),)
    drawn, _panel_component = _panel("reminders_birthday", {"guild_id": "1"}, rows)
    assert "edit" in [button.action for button in drawn.buttons]


def _part_manager(definition=None, document=None):
    from tests.forms.form.card_fixtures import WELCOME_LIKE_DOC, welcome_like_card

    definition = definition or welcome_like_card(by_field=True)
    session = new_session(
        (definition.key, definition.version), Manage(), ORIGIN, ttl_seconds=60, now=NOW
    )
    context = Context(document=document or WELCOME_LIKE_DOC)
    panel = decided(definition, session, evt(events.Started), context)
    return definition, panel.session, context


EXCEPTIONS_DOC = {
    **BLOCK_LINKS_DOC,
    "allowed_links": {"style": "bullet", "values": ["youtube.com"]},
}


def _exceptions_screen(document):
    context = Context(document=document)
    definition, panel = start("block_links", Manage(), context=context)
    opened = decided(
        definition,
        panel.session,
        evt(events.EditRequested, target="group:exceptions"),
        context,
    )
    return definition, opened, context


def test_a_heading_screen_draws_the_first_items_of_its_list_with_their_edit():
    """The heading's own screen builds its item blocks with the panel's
    (`item_groups`, review K1 item 11): the list's title with Add, one block per
    item with no heading of its own, the first `GROUP_ITEMS_SHOWN` of them, and
    a line counting the rest."""
    from app.constants import ViewConstants

    shown = ViewConstants.GROUP_ITEMS_SHOWN
    _definition, opened, _context = _exceptions_screen(_links_document(shown + 1))
    groups = screen(opened).components[0].groups

    items = [group for group in groups if group.keys]
    assert [group.keys for group in items] == [
        (f"custom_links${index}",) for index in range(shown)
    ]
    assert all(group.heading == "" for group in items)
    assert [button.action for button in items[0].actions] == ["edit:custom_links$0"]
    more = fill(ml("texts.and_more", "pt-br"), count=1)
    assert any(group.lines == (more,) for group in groups)
    assert any(
        part.button == "add:custom_links" for group in groups for part in group.parts
    )


def test_removing_one_link_asks_first_and_stays_on_the_screen():
    """Lucas: the Remove sits under each item here, and answering it should not
    throw the admin back to the panel."""
    definition, opened, context = _exceptions_screen(BLOCK_LINKS_DOC)

    asked = decided(
        definition,
        opened.session,
        evt(events.ItemRemovalRequested, target="custom_links$0"),
        context,
    )
    assert kinds(asked) == ["Render"]
    assert screen(asked).title == _removal("one")["title"]

    removed = decided(definition, asked.session, evt(events.RemovalConfirmed), context)
    written = next(effect for effect in removed.effects if isinstance(effect, Commit))
    assert written.kind == "remove_item" and written.quiet

    saved = decided(
        definition,
        removed.session,
        evt(events.CommitSucceeded, kind="remove_item"),
        context,
    )
    exceptions = _exceptions().title.get("pt-br")
    assert exceptions in screen(saved).components[0].title, "the screen stays"


def _refused_on_the_exceptions_screen(error, document=BLOCK_LINKS_DOC):
    definition, opened, context = _exceptions_screen(BLOCK_LINKS_DOC)
    asked = decided(
        definition,
        opened.session,
        evt(events.ItemRemovalRequested, target="custom_links$0"),
        context,
    )
    removed = decided(definition, asked.session, evt(events.RemovalConfirmed), context)
    return decided(
        definition,
        removed.session,
        evt(events.CommitFailed, kind="remove_item", error=error),
        Context(document=document),
    )


@pytest.mark.parametrize(
    "error, answer",
    [
        ("stale", Notice("stale")),
        ("duplicate", ShowError("item_already_registered")),
        ("RuntimeError", ShowError("generic")),
    ],
)
def test_a_refused_change_on_a_heading_screen_answers_in_copy_and_redraws_it(
    error, answer
):
    """Broke as: the exceptions screen answered a refused change with
    `ShowError(<reason>)`, whose copy keys do not exist, so the admin read
    `errors.stale.title` over the old list."""
    refused = _refused_on_the_exceptions_screen(error)

    assert refused.effects[0] == answer
    assert kinds(refused)[1:] == ["Render"]
    assert _exceptions().title.get("pt-br") in screen(refused).components[0].title
    assert refused.session.status is Status.ACTIVE
    assert refused.analytics == (), "the session goes on, so no failed commit ends it"


def test_a_change_refused_once_the_feature_is_gone_closes_the_form_in_place():
    refused = _refused_on_the_exceptions_screen("stale", document={})

    assert refused.effects == (Finalize("closed"),)
    assert refused.session.status is Status.CANCELLED
    assert refused.analytics == (), "a refusal is not a failed commit"


def test_a_stale_change_from_the_panel_redraws_the_panel_and_keeps_it_open():
    definition, panel = start(
        "block_links", Manage(), context=Context(document=BLOCK_LINKS_DOC)
    )
    picker = decided(
        definition,
        panel.session,
        evt(events.RemoveRequested),
        Context(document=BLOCK_LINKS_DOC),
    )
    removed = decided(
        definition,
        picker.session,
        evt(events.TargetChosen, value="custom_links$0"),
        Context(document=BLOCK_LINKS_DOC),
    )
    refused = decided(
        definition,
        removed.session,
        evt(events.CommitFailed, kind="remove_item", error="stale"),
        Context(document=BLOCK_LINKS_DOC),
    )

    assert kinds(refused) == ["Notice", "Render"]
    assert isinstance(screen(refused).components[0], Panel)
    assert refused.session.status is Status.ACTIVE


def test_the_edit_beside_a_declared_group_opens_that_part():
    """Broke as: the two buttons of the block links "Exceptions" heading did
    nothing at all. The panel gives a card field its own Edit whenever the
    field declares a panel group of its own, but the engine only honoured a
    part target on a card that also declares `edit: field`, so the click
    answered a stale notice and redrew the panel."""
    from tests.behavioral.flows.block_links import ENABLED

    context = Context(document=ENABLED)
    definition, panel = start("block_links", Manage(), context=context)
    opened = decided(
        definition,
        panel.session,
        evt(events.EditRequested, target="link_settings/allowed_links"),
        context,
    )

    assert kinds(opened) == ["OpenChild"], kinds(opened)
    child = opened.effects[0].session
    assert child.mode == Edit(("link_settings",), part="allowed_links")


def test_a_part_edit_opens_only_that_section_picker():
    definition, parent, context = _part_manager()
    opened, started = open_part(definition, parent, context, "welcome_card/channel")

    assert opened.effects[0].session.mode == Edit(("welcome_card",), part="channel")
    picker = screen(started).components[0]
    assert isinstance(picker, Picker) and picker.slot == "channel"
    assert started.session.awaiting == "section:0"


def test_a_part_edit_picker_opens_on_the_saved_value():
    """Broke as: the welcome panel's Editar beside the channel opened a channel
    select on its placeholder, "Selecione um canal...", although #welcome was
    saved, while the card draws its select on the saved channel. Shared behaviour:
    the picker a part edit opens (`_channel_picker` of `configuration_card.py`).
    Consumer that exposed it:
    welcome_messages (step 52 round 3 critic, N11). Guaranteed: a select a part
    edit opens shows the saved value as its current choice."""
    from tests.forms.form.card_fixtures import WELCOME_LIKE_DOC

    definition, parent, context = _part_manager()
    _opened, started = open_part(definition, parent, context, "welcome_card/channel")

    picker = screen(started).components[0]
    saved = unwrap(WELCOME_LIKE_DOC["channel"])
    assert isinstance(picker, Picker) and picker.selected == (str(saved),), picker


def test_a_part_edit_of_a_select_drawn_on_the_card_opens_the_card_on_the_saved_value():
    """Broke as: once the value select lost its picker screen, the Edit beside its
    line saved the feature unchanged and closed at once, drawing nothing. Shared
    behaviour: a part edit of a section with no press of its own (`_open_section`
    of `form.py` read the empty change `open_section` gives it as the admin's
    pick). Consumer that exposed it: default roles' stacking row (PR #73
    architecture review). Guaranteed: the Edit draws the card with that select on
    the saved value, and the pick on it saves."""
    from tests.forms.form.card_fixtures import DEPENDENTS_DOC, dependents_card

    definition, parent, context = _part_manager(
        dependents_card(by_field=True), DEPENDENTS_DOC
    )
    _opened, started = open_part(definition, parent, context, "site_card/mode")

    assert kinds(started) == ["Render"], kinds(started)
    assert started.session.status is Status.ACTIVE
    card = screen(started).components[0]
    assert isinstance(card, Card)
    select = next(
        control
        for section in card.sections
        for control in section.controls
        if isinstance(control, OptionSelect) and control.slot == "mode"
    )
    assert [option.value for option in select.options if option.selected] == [
        DEPENDENTS_DOC["mode"]
    ]

    chosen = decided(
        definition,
        started.session,
        evt(events.Drafted, step_key="site_card", changes={"mode": ["allow"]}),
        context,
    )
    handed = next(
        effect for effect in chosen.effects if isinstance(effect, ResumeParent)
    )
    assert handed.answers["mode"].raw == "allow"


def test_a_part_edit_modal_is_the_first_answer_to_the_click():
    definition, parent, context = _part_manager()
    _opened, started = open_part(definition, parent, context, "welcome_card/messages")

    assert kinds(started) == ["OpenModal"]


def test_choosing_in_a_part_edit_commits_the_edit_from_the_manager():
    definition, parent, context = _part_manager()
    opened, started = open_part(definition, parent, context, "welcome_card/channel")
    chosen = decided(
        definition,
        started.session,
        evt(events.Drafted, step_key="welcome_card", changes={"channel": ["101"]}),
        context,
    )
    handed = next(
        effect for effect in chosen.effects if isinstance(effect, ResumeParent)
    )
    assert handed.answers["channel"].raw == "101"

    committed = decided(
        definition,
        opened.session,
        evt(events.ChildFinished, child_mode="edit", answers=handed.answers),
        context,
    )
    commit = committed.effects[0]
    assert isinstance(commit, Commit) and commit.kind == "edit"
    assert commit.payload["answers"]["channel"].raw == "101"


def test_back_from_a_part_edit_redraws_the_panel_without_committing():
    definition, parent, context = _part_manager()
    opened, started = open_part(definition, parent, context, "welcome_card/channel")
    closed = decided(definition, started.session, evt(events.PickerClosed), context)
    handed = next(
        effect for effect in closed.effects if isinstance(effect, ResumeParent)
    )
    assert handed.cancelled

    back = decided(
        definition,
        opened.session,
        evt(events.ChildFinished, child_mode="edit", answers={}, cancelled=True),
        context,
    )
    assert not [effect for effect in back.effects if isinstance(effect, Commit)]
    assert isinstance(screen(back).components[0], Panel)


def test_a_part_edit_that_leaves_the_card_incomplete_shows_the_whole_card():
    definition, parent, context = _part_manager()
    _opened, started = open_part(definition, parent, context, "welcome_card/design")
    assert isinstance(screen(started).components[0], Gallery)

    chosen = decided(
        definition,
        started.session,
        evt(events.Answered, step_key="section:1", payload="custom_only"),
        context,
    )
    assert kinds(chosen) == ["Render", "ShowError"]
    assert chosen.session.refused.missing == ("image",)
    assert not [effect for effect in chosen.effects if isinstance(effect, ResumeParent)]
    assert isinstance(screen(chosen).components[0], Card)


def test_a_card_edited_from_the_panel_confirms_and_a_setup_card_moves_on():
    """C3 (beta.2 round 2): a card's Done that saves, with nothing after it,
    reads Confirmar; in the setup, where the summary follows, it reads Avançar."""
    from app.forms.form.form_state import Setup
    from tests.forms.form.card_fixtures import welcome_like_card

    definition, parent, context = _part_manager()
    _opened, started = open_part(definition, parent, context, "welcome_card/design")
    whole = decided(
        definition,
        started.session,
        evt(events.Answered, step_key="section:1", payload="custom_only"),
        context,
    )
    done = next(button for button in screen(whole).buttons if button.action == "done")
    assert done.label == ml("buttons.confirm.label", "pt-br")

    setup = welcome_like_card()
    session = new_session(
        (setup.key, setup.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    ).moved_to("welcome_card")
    drawn = decided(setup, session, evt(events.ScreenRequested))
    done = next(button for button in screen(drawn).buttons if button.action == "done")
    assert done.label == ml("buttons.done.label", "pt-br")


def test_a_part_edit_of_a_multi_select_shows_only_that_select():
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form
    from tests.behavioral.flows.roles import ENABLED

    raw = copy.deepcopy(DiskSource().load("default_roles"))
    raw["steps"][1]["edit"] = "field"
    definition = compile_form("default_roles", raw)
    session = new_session(
        (definition.key, definition.version), Manage(), ORIGIN, ttl_seconds=60, now=NOW
    )
    context = Context(document=ENABLED)
    parent = decided(definition, session, evt(events.Started), context).session
    _opened, started = open_part(
        definition, parent, context, "default_roles_config/default_roles"
    )

    drawn = screen(started)
    assert [component.slot for component in drawn.components] == ["default_roles"]
    assert [button.action for button in drawn.buttons] == ["picker_back"]


def test_a_second_edit_after_a_dismissed_modal_opens_a_fresh_child():
    definition, parent, context = _part_manager()
    first = decided(
        definition,
        parent,
        evt(events.EditRequested, target="welcome_card/messages"),
        context,
    )
    second = decided(
        definition,
        first.session,
        evt(events.EditRequested, target="welcome_card/messages"),
        context,
    )
    assert kinds(second) == ["OpenChild"]


def _twitch_by_item():
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form

    raw = copy.deepcopy(DiskSource().load("notifications_twitch"))
    raw["steps"][1]["edit"] = "item"
    return compile_form("notifications_twitch", raw)


def _twitch_panel():
    from tests.behavioral.flows.twitch import ENABLED

    definition = _twitch_by_item()
    session = new_session(
        (definition.key, definition.version), Manage(), ORIGIN, ttl_seconds=60, now=NOW
    )
    context = Context(document=ENABLED)
    return (
        definition,
        decided(definition, session, evt(events.Started), context),
        context,
    )


def test_edit_beside_an_item_opens_that_item():
    definition, panel, context = _twitch_panel()

    opened = decided(
        definition,
        panel.session,
        evt(events.EditRequested, target="notifications$1"),
        context,
    )

    child = opened.effects[0].session
    assert child.mode == EditItem(1)
    assert child.raw("streamer") == "cellbit"


def test_a_composition_edited_by_item_has_one_group_per_item():
    _definition, panel, _context = _twitch_panel()

    head, first, second = screen(panel).components[0].groups
    assert [part.button for part in head.parts] == ["add:notifications"]
    assert first.heading.endswith("#1") and second.heading.endswith("#2")
    assert [button.action for button in first.actions] == [
        "edit:notifications$0",
        "aside:preview:notifications$0",
        "remove_this:notifications$0",
    ], "Edit, Preview and Remove beside each item (N5, no pause since round 3)"
    assert first.actions[-1].style == "danger"
    assert any("gaules" in line for line in first.lines)
    actions = [drawn.action for drawn in screen(panel).buttons]
    assert "edit" not in actions and "add" not in actions and "remove" not in actions


def _twitch_items(*items):
    from tests.behavioral.flows.twitch import ENABLED

    return {**ENABLED, "notifications": {"style": "composition", "values": list(items)}}


def _twitch_panel_of(document):
    definition = REGISTRY.get("notifications_twitch")
    context = Context(document=document)
    _definition, panel = start("notifications_twitch", Manage(), context=context)
    return definition, panel, context


def test_an_item_saved_by_the_old_pause_reads_like_any_other():
    """N1 (round 3): the per-item pause is gone, and an item a dev panel saved
    with `enabled: false` loads as a plain item: no "(Pausado)", no Despausar,
    no line for the field, and editing it seeds no answer from it."""
    from tests.behavioral.flows.twitch import notification

    paused = {**notification("100", "cellbit"), "enabled": False}
    document = _twitch_items(notification("100", "gaules"), paused)
    definition, panel, context = _twitch_panel_of(document)

    _head, _first, second = screen(panel).components[0].groups
    assert (
        second.heading == f"### {_list('notifications_twitch').steps[0].title.pt_br} #2"
    )
    assert [button.action for button in second.actions] == [
        "edit:notifications$1",
        "aside:preview:notifications$1",
        "remove_this:notifications$1",
    ]
    assert not any("enabled" in line.casefold() for line in second.lines)

    opened = decided(
        definition,
        panel.session,
        evt(events.EditRequested, target="notifications$1"),
        context,
    )
    child = opened.effects[0].session
    assert child.raw("streamer") == "cellbit"
    assert "enabled" not in child.answers


def test_remove_beside_an_item_names_it_and_takes_it_on_confirm():
    definition, panel, context = _twitch_panel()

    asked = decided(
        definition,
        panel.session,
        evt(events.ItemRemovalRequested, target="notifications$1"),
        context,
    )
    asking = screen(asked)
    assert asking.title == _removal("one")["title"]
    assert "- cellbit" in asking.description
    assert [button.action for button in asking.buttons] == [
        "remove_items",
        "picker_back",
    ]

    confirmed = decided(
        definition, asked.session, evt(events.RemovalConfirmed), context
    )
    [commit] = [effect for effect in confirmed.effects if isinstance(effect, Commit)]
    assert commit.kind == "remove_item"
    assert commit.payload["indexes"] == [1]
    assert commit.payload["items"][0]["streamer"]["value"] == "cellbit"


ONLY_ITEM_WARNINGS = [
    (form, locale)
    for form in ("notifications_twitch", "notifications_youtube_video")
    for locale in ("pt-br", "en-us")
]


def _feature(form, locale):
    """The feature's name as its intro titles it, the way the warning names it."""
    return without_leading_emoji(REGISTRY.get(form).steps[0].title.get(locale))


@pytest.mark.parametrize(
    "title,name",
    [
        ("▶️ YouTube Vídeos", "YouTube Vídeos"),
        ("📡 Twitch Lives", "Twitch Lives"),
        ("⏸️ Pausar", "Pausar"),
        ("☀️ Bom dia", "Bom dia"),
        ("Notificações", "Notificações"),
        (":no_entry_sign: Bloquear Links", "Bloquear Links"),
        (":)", ":)"),
        ("Notas: hoje às 10:30", "Notas: hoje às 10:30"),
    ],
)
def test_a_title_loses_its_leading_emoji_whatever_block_it_is_from(title, name):
    """The YouTube feature's ▶️ sits outside the ranges the pattern knew, so the
    only-item warning named "**▶️ YouTube Vídeos**" (found in round 3)."""
    assert without_leading_emoji(title) == name


def _started_in(locale, form, mode=Setup(), answers=None, context=None):

    definition = REGISTRY.get(form)
    origin = replace(ORIGIN, locale=locale)
    session = new_session(
        (definition.key, definition.version),
        mode,
        origin,
        ttl_seconds=60,
        now=NOW,
        answers=answers,
    )
    return definition, decided(definition, session, evt(events.Started), context)


@pytest.mark.parametrize("form,locale", ONLY_ITEM_WARNINGS)
def test_removing_the_only_item_warns_with_the_item_and_disables_it(form, locale):
    """N4 (round 3): Remove on the only streamer or channel asks to wait, shows
    the item's block as the panel draws it between Lucas's two sentences, and
    confirming runs the disable, naming the list it saw."""
    from tests.behavioral.flows import module_of

    paths = module_of(form)
    document = {
        **paths.ENABLED,
        "notifications": {
            "style": "composition",
            "values": [paths.notification("100", "only")],
        },
    }
    context = Context(document=document)
    definition, panel = _started_in(locale, form, Manage(), context=context)
    _head, block = screen(panel).components[0].groups

    asked = decided(
        definition,
        panel.session,
        evt(events.ItemRemovalRequested, target="notifications$0"),
        context,
    )
    asking = screen(asked)
    warning = _list(form).last_item_warning.get(locale)
    item = "\n".join(block.lines)
    assert asking.title == _removal("last", locale)["title"]
    assert asking.title != _removal("one", locale)["title"], "it asks to wait first"
    assert asking.description == fill(
        warning, item=item, feature=_feature(form, locale)
    )
    assert item in asking.description
    assert block.lines[0].endswith("#1")
    assert [button.style for button in asking.buttons] == ["danger", "secondary"]

    confirmed = decided(
        definition, asked.session, evt(events.RemovalConfirmed), context
    )
    [commit] = [effect for effect in confirmed.effects if isinstance(effect, Commit)]
    assert commit.kind == "disable"
    assert commit.payload == {"items": document["notifications"]["values"]}


def test_the_only_item_warning_never_reads_the_item_it_put_in():
    """Broke as: the warning filled `$item` with the item's block and then read the
    whole text again for `$feature`, so a streamer saved as `x$feature` showed the
    feature's name in its own block. Shared behaviour: `filled`, the one pass every
    text of the form engine is filled by. Exposed by: the YAML syntax study.
    Guaranteed: the item shows as it was saved."""
    from tests.behavioral.flows import twitch as paths

    saved = "x$feature ${context.prefix}"
    document = {
        **paths.ENABLED,
        "notifications": {
            "style": "composition",
            "values": [paths.notification("100", saved)],
        },
    }
    context = Context(document=document)
    definition, panel = _started_in(
        "en-us", "notifications_twitch", Manage(), context=context
    )

    asked = decided(
        definition,
        panel.session,
        evt(events.ItemRemovalRequested, target="notifications$0"),
        context,
    )

    assert saved in screen(asked).description
    feature = _feature("notifications_twitch", "en-us")
    assert screen(asked).description.count(feature) == 1


def test_the_review_keeps_the_list_remove():
    """The item controls belong to the saved list: the setup review keeps the
    list's own Remove, never one beside each item."""
    from app.forms.form.form_state import Answer

    item = {
        "channel": Answer("100"),
        "streamer": Answer("gaules"),
        "notification_messages": Answer(["oi"]),
    }
    second = {**item, "streamer": Answer("cellbit")}
    definition, review = start(
        "notifications_twitch",
        answers={"notifications": Answer((item, second))},
    )
    session = review.session.moved_to(definition.steps[-1].key)
    shown = decided(definition, session, evt(events.ScreenRequested))

    actions = {
        button.action
        for group in screen(shown).components[0].groups
        for button in group.actions
    }
    assert "remove:notifications" in actions
    assert not any(action.startswith("remove_this") for action in actions)


TITLE_COUNTS = [
    (form, locale)
    for form in ("notifications_twitch", "notifications_youtube_video")
    for locale in ("pt-br", "en-us")
]


def _count_line(form, locale, count):
    """The list's title line: its emoji, its title and, beside it, the counter its
    form writes."""
    listed = _list(form)
    counter = fill(listed.counter.get(locale), count=count, max=listed.items.max)
    return f"{listed.emoji} **{listed.title.get(locale)}:** {counter}"


@pytest.mark.parametrize("form,locale", TITLE_COUNTS)
def test_the_list_title_counts_its_items_of_its_most_on_the_panel(form, locale):
    """A2 (round 4): the title carries the items saved of the most the list holds,
    in the words the form declares, beside it again since round 3 of step 52."""
    from tests.behavioral.flows import module_of

    paths = module_of(form)
    items = [paths.notification("100", "first"), paths.notification("102", "second")]
    document = {
        **paths.ENABLED,
        "notifications": {"style": "composition", "values": items},
    }
    context = Context(document=document)
    _definition, panel = _started_in(locale, form, Manage(), context=context)

    line = _count_line(form, locale, count=2)
    assert screen(panel).components[0].groups[0].parts[0].lines == (line,)


@pytest.mark.parametrize("form,locale", TITLE_COUNTS)
def test_the_setup_summary_counts_the_list_like_the_panel(form, locale):
    """A2 (round 4): the setup's summary draws the same title and count."""
    from app.forms.form.form_state import Answer

    item_key = "streamer" if form == "notifications_twitch" else "youtuber"
    item = {
        "channel": Answer("100"),
        item_key: Answer("first"),
        "notification_messages": Answer(["oi"]),
    }
    second = {**item, item_key: Answer("second")}
    definition, review = _started_in(
        locale, form, answers={"notifications": Answer((item, second))}
    )
    session = review.session.moved_to(definition.steps[-1].key)
    shown = decided(definition, session, evt(events.ScreenRequested))

    lines = [
        line
        for group in screen(shown).components[0].groups
        for part in group.parts
        for line in part.lines
    ]
    assert _count_line(form, locale, count=2) in lines


EMPTY_LINKS_DOC = {
    **BLOCK_LINKS_DOC,
    "custom_links": {"style": "composition", "values": []},
}


def test_a_list_with_no_items_is_never_opened_by_an_edit():
    """Broke as: the Edit of an empty list built a dropdown with no option and
    Discord refused the message (50035 Invalid Form Body). The empty list keeps
    a button of its own when its heading is shared with another setting, but
    that button adds, so nothing ever opens a picker with nothing to pick."""
    context = Context(document=EMPTY_LINKS_DOC)
    definition, panel = start("block_links", Manage(), context=context)
    opened = decided(
        definition,
        panel.session,
        evt(events.EditRequested, target="group:exceptions"),
        context,
    )

    shown = screen(opened)
    view = shown.components[0]
    parts = [part for group in view.groups for part in group.parts]
    listed = [part for part in parts if "custom_links" in part.button]
    assert [part.button for part in listed] == ["add:custom_links"], (
        "there is no item to edit yet, only one to add"
    )
    assert _list("block_links").title.get("pt-br") in listed[0].lines[0]
    assert empty_value("pt-br") in listed[0].lines[0]
    actions = [button.action for group in view.groups for button in group.actions]
    assert "remove:custom_links" not in actions, "nothing to remove"


def test_an_edit_with_nothing_to_pick_redraws_the_panel():
    definition, decision = start(
        "block_links", Manage(), context=Context(document=EMPTY_LINKS_DOC)
    )

    asked = decided(
        definition,
        decision.session,
        evt(events.EditRequested, target="custom_links"),
        Context(document=EMPTY_LINKS_DOC),
    )

    drawn = screen(asked)
    assert isinstance(drawn.components[0], Panel), "no picker without options"
    assert not [
        component
        for component in drawn.components
        if isinstance(component, OptionSelect) and not component.options
    ]


BIRTHDAY_DOC = {
    "guild_id": "123456789",
    "channel": {"style": "channel", "values": "100"},
    "timezone": "America/Sao_Paulo",
    "notification_time": "08:00",
    "reminders_birthday": {
        "style": "composition",
        "values": [
            {
                "user": {"value": "555", "title": "Member", "style": "user"},
                "date": {"value": "05-12", "title": "Birthday", "style": "mm_dd"},
            },
            {
                "user": {"value": "777", "title": "Member", "style": "user"},
                "date": {"value": "06-12", "title": "Birthday", "style": "mm_dd"},
            },
        ],
    },
}
BIRTHDAY_ROWS = (
    PanelRow(key="channel", title="Canal de aniversário", value="100", style="channel"),
    PanelRow(key="reminders_birthday", title="Total de aniversários", value="2"),
)
BIRTHDAY_PAGES = (
    PanelPage("Aniversários de Maio", ("- <@555>: 12 de maio",)),
    PanelPage("Aniversários de Junho", ("- <@777>: 12 de junho",)),
)


def _birthday_panel():
    context = Context(document=BIRTHDAY_DOC)
    panel = PanelExtras(rows=BIRTHDAY_ROWS, pages=BIRTHDAY_PAGES)
    definition, decision = start(
        "reminders_birthday", Manage(), context=context, panel=panel
    )
    return definition, decision, context, panel


def _page(decision):
    """The block of the page on show, its heading first and its arrows: a list the
    panel searches draws its Add after Search, not beside the page's heading."""
    panel = screen(decision).components[0]
    listed = ("reminders_birthday",)
    return [group for group in panel.groups if group.keys == listed][-1]


def test_the_pages_of_the_panel_turn_with_the_arrows_and_stay_on_a_redraw():
    """bd-6: the birthdays read one month at a time; ◀ is off on the first page,
    ▶ on the last, and a screen drawn again keeps the page the admin is on."""
    definition, decision, context, panel = _birthday_panel()

    first = _page(decision)
    assert first.lines[0] == "### Aniversários de Maio"
    assert [(button.action, button.disabled) for button in first.actions] == [
        ("page:0", True),
        ("page:1", False),
    ]
    turned = decided(
        definition, decision.session, evt(PageTurned, index=1), context, panel
    )
    second = _page(turned)
    assert second.lines[0] == "### Aniversários de Junho"
    assert [button.disabled for button in second.actions] == [False, True]
    again = decided(
        definition, turned.session, evt(events.ScreenRequested), context, panel
    )
    assert _page(again).lines[0] == "### Aniversários de Junho"


def test_a_single_page_has_no_arrows():
    context = Context(document=BIRTHDAY_DOC)
    panel = PanelExtras(rows=BIRTHDAY_ROWS, pages=BIRTHDAY_PAGES[:1])
    _definition, decision = start(
        "reminders_birthday", Manage(), context=context, panel=panel
    )
    assert not _page(decision).actions


def test_the_member_a_search_found_is_removed_through_the_panels_confirmation():
    """Broke as: Remover on the member a search found asked "Remover este item?"
    on a message of its own with Manter and Remover, a second removal flow beside
    the one the panel's lists use (review K1, item 8). It now asks in place, with
    Remover and Voltar, and Voltar goes back to the member."""
    definition, decision, context, panel = _birthday_panel()
    asked = decided(definition, decision.session, evt(SearchRequested), context, panel)
    found = decided(
        definition,
        asked.session,
        evt(events.MemberChosen, user_id="777"),
        context,
        panel,
    )

    removing = decided(
        definition,
        found.session,
        evt(events.ItemRemovalRequested, target="reminders_birthday$1"),
        context,
        panel,
    )
    assert kinds(removing) == ["Render"]
    asking = screen(removing)
    assert asking.title == _removal("one")["title"]
    assert "- <@777>" in asking.description
    assert [button.action for button in asking.buttons] == [
        "remove_items",
        "picker_back",
    ]

    back = decided(
        definition, removing.session, evt(events.PickerClosed), context, panel
    )
    title = screen(back).components[0].title
    found = _list("reminders_birthday").search.screen.title.get("pt-br")
    assert title == fill(found, item="<@777>")

    confirmed = decided(
        definition, removing.session, evt(events.RemovalConfirmed), context, panel
    )
    [commit] = [effect for effect in confirmed.effects if isinstance(effect, Commit)]
    assert commit.kind == "remove_item" and commit.payload["indexes"] == [1]


def test_the_edit_picker_of_a_member_list_still_asks_for_confirm():
    definition, decision, context, panel = _birthday_panel()

    asked = screen(
        decided(
            definition,
            decision.session,
            evt(events.EditRequested, target="reminders_birthday"),
            context,
            panel,
        )
    )
    assert asked.components[0].action == "draft"
    assert [button.action for button in asked.buttons][-1] == "picker_back"
    assert len(asked.buttons) == 2


def test_a_found_item_the_feature_adds_nothing_to_draws_its_lines_alone():
    definition, decision, context, panel = _birthday_panel()
    asked = decided(definition, decision.session, evt(SearchRequested), context, panel)
    found = decided(
        definition,
        asked.session,
        evt(events.MemberChosen, user_id="555"),
        context,
        panel,
    )

    [block] = screen(found).components[0].groups
    assert not block.media and "12 de maio" in block.lines[-1]


def test_a_list_saved_empty_draws_its_rows_without_an_edit():
    """bd-4: rows a feature builds about its list keep no Edit while the
    saved list has no item, since there is nothing it could open."""
    from app.forms.form.manager import panel_screen
    from app.forms.form.responses.summary import panel_groups, placed

    definition = REGISTRY.get("notifications_twitch")
    rows = placed(
        (
            PanelRow(key="notifications", title="Total", value="0"),
            PanelRow(key="notifications", title="Últimos", value="-"),
        ),
        definition,
        "pt-br",
    )
    assert panel_groups(rows, "x", "pt-br")[0].key == "notifications"
    empty = panel_groups(rows, "x", "pt-br", frozenset({"notifications"}))
    assert empty[0].key is None

    nothing = {"guild_id": "1", "notifications": {"style": "composition", "values": []}}
    drawn = panel_screen(definition, nothing, "pt-br", PanelExtras(rows=rows))
    assert [group.key for group in drawn.components[0].groups] == [None]


def test_remove_shows_from_one_item_or_from_two_when_the_list_is_needed():
    """Decision 5 (beta.2): an optional list can lose its last item; Twitch and
    YouTube need a streamer, so their Remove waits for a second one."""
    one_link = {
        **BLOCK_LINKS_DOC,
        "custom_links": {
            "style": "composition",
            "values": BLOCK_LINKS_DOC["custom_links"]["values"][:1],
        },
    }
    _definition, links = start(
        "block_links", Manage(), context=Context(document=one_link)
    )
    actions = [
        button.action
        for group in screen(links).components[0].groups
        for part in group.parts
        for button in part.actions
    ]
    assert actions == ["remove:custom_links"]

    from tests.behavioral.flows.twitch import ENABLED, notification

    one_streamer = {
        **ENABLED,
        "notifications": {
            "style": "composition",
            "values": [notification("100", "gaules")],
        },
    }
    _definition, twitch = start(
        "notifications_twitch", Manage(), context=Context(document=one_streamer)
    )
    everything = [
        button.action
        for group in screen(twitch).components[0].groups
        for button in group.actions
    ]
    assert "remove:notifications" not in everything
    assert "remove_this:notifications$0" in everything, (
        "the only streamer keeps its own Remove, which turns the feature off (N5)"
    )


@pytest.mark.parametrize("popular", [None, "", [], "youtube.com", ["youtube.com"]])
def test_an_add_button_on_the_review_never_wears_the_edit_pencil(popular):
    """Broke as: the block links review drew the popular websites' "Adicionar"
    with ✏️ while the custom links beside it drew "➕ Adicionar": the emoji came
    from the value being a list, so nothing chosen yet (or one site) read as an
    edit. An Add label is drawn the same whatever the setting holds: since round 5
    of step 52 with the application emoji the owner uploads as `adicionar` (round 4
    dropped the ➕, which could not be read on the grey button)."""

    from app.forms.form.responses.summary import panel_rows
    from tests.forms.replay import REGISTRY

    definition = REGISTRY.get("block_links")
    document = {
        **BLOCK_LINKS_DOC,
        "allowed_links": {"style": "bullet", "values": popular},
    }
    rows = [
        replace(row, group_screen=False, group_footer="")
        for row in panel_rows(definition, document, "pt-br")
    ]

    parts = [
        part
        for group in panel_groups(rows, "🚦 Bloquear Links", "pt-br")
        for part in group.parts
        if part.beside and part.beside.label == ml("buttons.add.label", "pt-br")
    ]

    assert len(parts) == 2, [part.lines for part in parts]
    assert {part.beside.emoji for part in parts if part.beside} == {
        design.button("add").emoji
    }, [(part.lines, part.beside) for part in parts]
