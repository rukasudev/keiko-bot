"""A Components V2 card: sections that each edit part of one answer.

The card's draft lives in the session as the parts of the card's own key;
every section change is a `Drafted` event, Done turns the draft into the
answers the card's fields declare. Each section `type` the YAML may declare
is one `SectionKind` in `SECTION_KINDS`, the way each step kind is one `Kind`.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import app.core.markdown as markdown
from app.constants import DiscordLimits
from app.core.conditions import Scope, evaluate
from app.core.emoji import emoji_key, plain_emoji, without_leading_emoji
from app.core.facts import filled
from app.core.tokens import fact_names, templated
from app.forms.form.actions import Refusal
from app.forms.form.actions.action import (
    Context,
    apply_tokens,
    card_buttons,
    context_tokens,
    design_gallery,
    footer_of,
    group_screen_of,
    heading,
    other_items,
)
from app.forms.form.actions.selects import picked_ids, select_picker, stored_ids
from app.forms.form.components import (
    Button,
    Card,
    CardHeader,
    ChoiceOption,
    FileInput,
    Input,
    OptionSelect,
    PanelGroup,
    PanelPart,
    Picker,
    Screen,
    SectionView,
    SelectInput,
    TextInputs,
)
from app.forms.form.copy import text
from app.forms.form.form_state import Answer, FormSession, Refused
from app.forms.form.form_yaml import (
    CardStep,
    ChannelSelectSection,
    DesignSection,
    Extension,
    FileUploadSection,
    ListStep,
    MessagesSection,
    ModalInputSection,
    ModalSpec,
    MultiSelectSection,
    Option,
    PreviewContext,
    Required,
    Section,
    SelectsSection,
    Text,
    TextField,
    TitleContentSection,
    UserSelectSection,
    ValueSelectSection,
    ValueTextsSection,
    marked_optional,
    one_line_keys,
    option_value,
    optional_sections,
    owned_keys,
    registry,
    review_of,
)
from app.forms.form.looks import Pressed, button_row, one_button
from app.forms.form.profiles import Pictured, profile, unpictured_page
from app.forms.form.responses.responses import document_values
from app.forms.form.responses.styles import (
    empty_value,
    format_value,
    stored_style,
)
from app.forms.form.responses.summary import (
    PanelRow,
    chosen_texts,
    group_list,
    icons,
    item_entries,
    item_name,
    list_adder,
    list_bullets,
    list_remover,
    option_label,
    repeats_its_title,
    row_line,
    row_value,
    step_title,
    texted_values,
    texts_style,
    titled_items,
    typed_lines,
    worn_lines,
    worn_texts,
)
from app.forms.form.responses.transforms import Transform, normalizer, transform
from app.forms.form.responses.transforms import told as normalizer_notices
from app.forms.form.responses.validations import (
    ValidationContext,
    uploaded,
    validator,
)

EMPTY: tuple[Any, ...] = (None, "", [], ())

Lines = tuple[tuple[str, ...], str | None]
Changes = Mapping[str, Any]
Preview = Callable[[Any, Mapping[str, Any], CardStep, FormSession, Context], Lines]
Press = Callable[
    [Any, CardStep, int, Mapping[str, Any], Context],
    tuple[Screen | None, Changes | None],
]
Change = Callable[
    [Any, Any, Mapping[str, Any], FormSession, Context], "Changes | Refusal"
]
Reset = Callable[[Any], Changes]
Custom = Callable[[Any, Mapping[str, Any]], bool]
Listed = tuple["ListStep | None", list[dict[str, Any]]]
Control = Picker | OptionSelect
Controls = Callable[[Any, CardStep, Mapping[str, Any], Context], tuple[Control, ...]]
Seed = Callable[[Any, CardStep, Mapping[str, Any], str], Changes]
OwnScreen = Callable[
    [Any, CardStep, int, Mapping[str, Any], FormSession, Context], Screen
]
EntryPress = Callable[
    [Any, CardStep, int, str, Mapping[str, Any], Context], "Screen | None"
]
OwnButtons = Callable[
    [Any, CardStep, int, Mapping[str, Any], Context], tuple[Button, ...]
]


def card_default(feature: str, key: str, locale: str) -> Any:
    """The value the card of `feature` starts `key` at, in `locale`; None when no
    card of its form gives one."""
    for step in registry.get(feature).steps:
        if isinstance(step, CardStep) and key in step.defaults:
            return _localized(step.defaults[key], locale)
    return None


def _localized(value: Any, locale: str) -> Any:
    return value.get(locale) if isinstance(value, Text) else value


def initial_state(
    card: CardStep, session: FormSession, context: Context
) -> dict[str, Any]:
    """The card state before any change: prior answers, the document, defaults, a
    default that follows the state as that state picks it."""
    state = _seed_state(card, session, context)
    seeded = {key for key in card.defaults if state.get(key) is None}
    for key, value in card.defaults.items():
        if key in seeded:
            state[key] = _localized(value, context.locale)
    for section in card.sections:
        for select in section.picks():
            if state.get(select.key) is None:
                state[select.key] = stored_ids(())
        seed = SECTION_KINDS[section.type].seed
        if seed is not None:
            state.update(seed(section, card, state, context.locale))
        mode = section.keys.mode
        if not mode or state.get(mode) in ("default", "custom"):
            continue
        payload = [
            key
            for key in (
                section.keys.title,
                section.keys.description,
                section.keys.image,
            )
            if key
        ]
        state[mode] = "custom" if any(state.get(key) for key in payload) else "default"
    for key in seeded & set(card.following_defaults()):
        state[key] = _localized(card.default_of(key, Scope(state)), context.locale)
    return state


def _seed_state(
    card: CardStep, session: FormSession, context: Context
) -> dict[str, Any]:
    keys = card.state_keys()
    saved = document_values(context.document)
    state: dict[str, Any] = {}

    for key in keys:
        value = session.raw(key)
        if isinstance(value, Mapping):
            value = value.get("value")
        if value is None and key in saved:
            value = saved.get(key)
        state[key] = value
    rule = transform(card.transform.name) if card.transform else None
    if rule:
        stored = session.raw(rule.value_key)
        if stored is None:
            stored = saved.get(rule.value_key)
        for part, part_value in rule.split(stored).items():
            if part in keys and not state.get(part):
                state[part] = part_value
    return state


def state_of(card: CardStep, session: FormSession, context: Context) -> dict[str, Any]:
    """The current draft, or the initial state when nothing was changed yet, with
    the items of every list the card draws, which its sections' rules may read."""
    draft = session.answers.get(card.key)
    if draft is not None and draft.parts:
        return with_lists(card, dict(draft.parts), session)
    return with_lists(card, initial_state(card, session, context), session)


def pictured_members(
    card: CardStep, session: FormSession, context: Context
) -> tuple[str, ...]:
    """The members the card draws a picture of, by id."""
    state = state_of(card, session, context)
    return tuple(
        str(state[section.keys.value])
        for section in card.sections
        if section.picks_members()
        and section.pictured()
        and section.keys.value
        and state.get(section.keys.value) not in EMPTY
    )


def visible(section: Section, state: Mapping[str, Any], context: Context) -> bool:
    """True unless the section's rule hides it, or it appears elsewhere only."""
    if not section.drawn(saved=bool(context.document)):
        return False
    return evaluate(section.when, Scope(state))


def held_keys(card: CardStep, state: Mapping[str, Any], context: Context) -> set[str]:
    """The sections a visible group draws on its own screen, never on the card."""
    return {
        key
        for group in card.sections
        if group.holds() and visible(group, state, context)
        for key in group.holds()
    }


def opens_screen(section: Section) -> bool:
    """True when the section's button opens a screen of its own that stays open
    across its changes: a group's, or the entries of a messages section that holds
    more than one."""
    if section.holds():
        return True

    return SECTION_KINDS[section.type].screen is not None and not section.one_entry()


def opened_group(
    card: CardStep, state: Mapping[str, Any], session: FormSession, context: Context
) -> Section | None:
    """The visible section whose own screen the session shows, None on the card."""
    return next(
        (
            section
            for section in card.sections
            if section.key == session.opened_group
            and opens_screen(section)
            and visible(section, state, context)
        ),
        None,
    )


def hidden_keys(card: CardStep, state: Mapping[str, Any], context: Context) -> set[str]:
    """State keys, and lists the card draws, that only sections hidden for this state
    hold."""
    hidden: set[str] = set()
    shown: set[str] = set()
    for section in card.sections:
        drawn = shown if visible(section, state, context) else hidden
        drawn.update(_drawn_keys(section))
    return hidden - shown


def _drawn_keys(section: Section) -> set[str]:
    return {*owned_keys(section), section.adds_to()} - {""}


def required_now(card: CardStep, state: Mapping[str, Any]) -> Required:
    """The keys the card requires for this state, an override's when its rule holds."""
    return card.required.now(Scope(state))


def with_lists(
    card: CardStep, state: Mapping[str, Any], session: FormSession
) -> dict[str, Any]:
    """The card's state and the items of every list a section of it draws, by the
    list's key, the values its `required` reads."""
    lists = {section.adds_to() for section in card.sections} - {""}
    return {**state, **{key: session.raw(key) for key in lists}}


def optionals_of(card: CardStep, context: Context) -> frozenset[str]:
    """The sections a setup draws on the card's optionals page, none once the
    feature is saved, since an edit shows the whole card."""
    if context.document:
        return frozenset()

    return optional_sections(card, review_of(context.definition, card))


def has_optionals(card: CardStep, session: FormSession, context: Context) -> bool:
    """True when the card's optionals page draws a section now, so Next on its
    essentials opens it."""
    state = state_of(card, session, context)
    return bool(_paged(card, state, context, optionals_of(card, context)))


def _paged(
    card: CardStep, state: Mapping[str, Any], context: Context, keys: Collection[str]
) -> list[str]:
    held = held_keys(card, state, context)
    return [
        section.key
        for section in card.sections
        if section.key in keys
        and section.key not in held
        and visible(section, state, context)
    ]


def is_custom(section: Section, state: Mapping[str, Any]) -> bool:
    """True when a default-or-custom section holds a custom value."""
    custom = SECTION_KINDS[section.type].custom
    return custom(section, state) if custom is not None else True


def preview(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    """The lines under a section heading, and a media url when it shows one."""
    return SECTION_KINDS[section.type].preview(section, state, card, session, context)


def _list_preview(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    composition, items = _listed(section, session, context)
    if composition is None or not items:
        return ((markdown.value_line(empty_value(locale)),), None)
    return (list_bullets(composition, items, locale), None)


def _listed(section: Section, session: FormSession, context: Context) -> Listed:
    composition = next(
        (
            step
            for step in context.definition.steps
            if isinstance(step, ListStep) and step.key == section.adds_to()
        ),
        None,
    )
    if composition is None:
        return None, []

    answer = session.answers.get(composition.key)
    items = [
        item_entries(composition.steps, item, context.locale)
        for item in (answer.raw or () if answer else ())
    ]
    return composition, items


def _opened_by_the_form(
    section: Section,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    return None, {}


def _unchanged(
    section: Section,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    return {}


def _group_preview(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    lines = [
        line
        for held in card.sections
        if held.key in section.holds() and visible(held, state, context)
        for line in _held_lines(held, state, card, session, context)
    ]
    return (tuple(lines), None)


def _held_lines(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> tuple[str, ...]:
    locale = context.locale
    if section.picks():
        return tuple(
            markdown.labelled_value(
                select.label.get(locale),
                _formatted(state.get(select.key), select.value_style(), locale),
            )
            for select in section.picks()
        )

    if section.adds_to():
        composition, items = _listed(section, session, context)
        assert composition is not None
        title = step_title(composition, locale, Scope(state))
        names = ", ".join(
            item_name(composition, item, index, locale, styled=True)
            for index, item in enumerate(items)
        )
        return (markdown.labelled_value(title, names or empty_value(locale)),)

    if section.typed_at_once():
        return typed_lines(section, state, locale)

    lines, picture = preview(section, state, card, session, context)
    value = " ".join(markdown.unwritten("value", line) for line in lines)
    if not value:
        value = text("texts.file_attached", locale) if picture else empty_value(locale)
    return (markdown.labelled_value(section.label.get(locale), value),)


def _formatted(value: Any, style: str | None, locale: str) -> str:
    if value in EMPTY:
        return empty_value(locale)
    return format_value(value, style, locale) if style else str(value)


def render(step: Any, session: FormSession, context: Context) -> Screen:
    """The card's essentials or its optionals page, with Next and Back below, or the
    group it opened; a card that saves reads Confirm, after its Preview."""
    card: CardStep = step
    locale = context.locale
    state = state_of(card, session, context)
    group = opened_group(card, state, session, context)

    if group is not None and not group.holds():
        index = card.sections.index(group)
        own = SECTION_KINDS[group.type].screen
        assert own is not None
        return own(group, card, index, state, session, context)

    if group is not None:
        return _group_screen(card, group, state, session, context)

    optional = optionals_of(card, context)
    paged = _paged(card, state, context, optional)
    optionals = session.on_optionals and bool(paged)
    if optionals:
        header = CardHeader(
            text("texts.setup_frame.optionals_title", locale),
            text("texts.setup_frame.optionals_description", locale),
        )
        sections = tuple(
            _optional_view(index, section, state, card, session, context)
            for index, section in enumerate(card.sections)
            if section.key in paged
        )
    else:
        header = _header(card, session, context)
        held = held_keys(card, state, context)
        keys = [
            section.key
            for section in card.sections
            if section.key not in held and section.key not in optional
        ]
        sections = _drawn(card, keys, state, session, context)
    return Screen(
        components=(Card(card.key, header, sections),),
        buttons=card_buttons(context, card.previewed(), back=optionals),
        flavour="components_v2",
        layout_footer=footer_of(card, locale),
        component="optionals_page" if optionals else "card",
    )


def _drawn(
    card: CardStep,
    keys: Sequence[str],
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> tuple[SectionView, ...]:
    return tuple(
        _with_controls(
            _section_view(index, section, state, card, session, context),
            section,
            card,
            state,
            context,
        )
        for index, section in enumerate(card.sections)
        if section.key in keys and visible(section, state, context)
    )


def _with_controls(
    view: SectionView,
    section: Section,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> SectionView:
    if _names_the_item(section, context):
        value = _formatted(
            state.get(section.keys.value or ""), section.value_style(), context.locale
        )
        shown = view.preview or (markdown.value_line(value),)
        return replace(view, preview=shown, buttons=(), controls=())

    controls = SECTION_KINDS[section.type].controls
    if controls is None:
        return view

    customized = bool(section.keys.mode) and is_custom(section, state)
    kept = view.buttons if customized else ()
    drawn = controls(section, card, state, context)
    return replace(view, buttons=kept, controls=drawn)


def _names_the_item(section: Section, context: Context) -> bool:
    composition = context.definition.composition
    unique = composition.items.unique if composition is not None else None
    if unique is None or not unique.immutable:
        return False
    return context.item_index is not None and unique.key in owned_keys(section)


def _section_view(
    index: int,
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> SectionView:
    locale = context.locale
    label = section.label.get(locale)
    pressed = section.pressed_label()
    customize = pressed.get(locale) if pressed else ""
    lines, media = preview(section, state, card, session, context)
    custom = SECTION_KINDS[section.type].custom
    described = section.description.get(locale) if section.description else ""
    description = apply_tokens(described, session, context, state).rstrip()
    portrait = SECTION_KINDS[section.type].portrait
    media = None if portrait else media

    if custom is not None and section.keys.mode and not _picks_its_mode(section):
        customized = custom(section, state)
        shown = "custom" if customized else "default"
        badge = text(f"texts.badges.{shown}", locale)
        titled = f"{section.emoji} {markdown.label(label)}\n{markdown.secondary(badge)}"
        buttons: tuple[Button, ...]

        if customized:
            resetting = {
                "edit": Pressed(f"section:{index}"),
                "reset": Pressed(f"reset:{index}"),
            }
            buttons = button_row("field", "custom", resetting, locale)
        else:
            customizing = {"edit": Pressed(f"section:{index}", customize)}
            buttons = button_row("field", "card", customizing, locale)
        return SectionView(
            index,
            section.key,
            titled,
            lines,
            buttons,
            media,
            description,
            kind=section.type,
        )

    mark = _required_mark(section, card, state, session, context) or _optional_mark(
        section, card, context
    )
    own = SECTION_KINDS[section.type].buttons
    if own is not None:
        heading = f"{section.emoji} {markdown.label(label)}{mark}"
        drawn = own(section, card, index, state, context)
        return SectionView(
            index,
            section.key,
            heading,
            lines,
            drawn,
            media,
            description,
            kind=section.type,
        )

    if section.adds_to():
        return _list_view(
            index, section, state, session, context, lines, description, mark
        )

    edit_label = customize or text("buttons.edit.label", locale)
    if section.collapsed_on_card():
        collapsed = _collapsed_lines(section, state, card, session, context)
        opening = {"edit": Pressed(f"section:{index}", edit_label)}
        buttons = button_row("group", "card", opening, locale)
        joined = "\n".join(collapsed)
        return SectionView(index, section.key, joined, (), buttons, kind=section.type)

    pictured = Pictured(section.image, section.about, section.looked_up())
    value = state.get(section.keys.value or "")
    found = profile(pictured, value, state, context.accounts, locale)
    page = () if found else unpictured_page(pictured, value, state, context.accounts)
    edit = {"edit": Pressed(f"section:{index}", edit_label)}
    buttons = (
        button_row("looked_up_picture", "step", edit, locale)
        if found
        else button_row("field", "card", edit, locale)
    )
    return SectionView(
        index,
        section.key,
        f"{section.emoji} {markdown.label(label)}{mark}",
        (*lines, *page),
        buttons,
        media,
        description,
        beside=found is None and _one_typed_value(section),
        thumbnail=found.picture if found else "",
        about=found.lines if found else (),
        kind=section.type,
    )


def _required_mark(
    section: Section,
    card: CardStep,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> str:
    hidden = hidden_keys(card, state, context)
    values = with_lists(card, state, session)
    missing, alternatives = unfilled(required_now(card, state), values, hidden)
    if _drawn_keys(section).isdisjoint({*missing, *alternatives}):
        return ""

    return text("texts.setup_frame.required_mark", context.locale)


def _optional_mark(section: Section, card: CardStep, context: Context) -> str:
    if section.key not in marked_optional(card, review_of(context.definition, card)):
        return ""

    return text("texts.setup_frame.optional_mark", context.locale)


def _collapsed_lines(
    group: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> tuple[str, ...]:
    shown = [
        held
        for held in card.sections
        if held.key in group.holds() and visible(held, state, context)
    ]
    if not shown:
        return ()

    first, *rest = shown
    mark = _optional_mark(first, card, context)
    lines = _labelled_lines(first, state, card, session, context, mark)
    return (
        *lines,
        *(
            line
            for held in rest
            for line in _held_lines(held, state, card, session, context)
        ),
    )


def _labelled_lines(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
    mark: str = "",
) -> tuple[str, ...]:
    locale = context.locale
    if section.picks():
        return tuple(
            line
            for select in section.picks()
            for line in (
                f"{select.emoji or section.emoji} "
                f"{markdown.label(select.label.get(locale))}{mark}",
                markdown.value(
                    _formatted(state.get(select.key), select.value_style(), locale)
                ),
            )
        )

    if section.adds_to():
        composition, items = _listed(section, session, context)
        assert composition is not None
        title = step_title(composition, locale, Scope(state))
        empty = (markdown.value(empty_value(locale)),)
        shown = list_bullets(composition, items, locale) if items else empty
        return (f"{section.emoji} {markdown.label(title)}{mark}", *shown)

    lines, _ = preview(section, state, card, session, context)
    return (
        f"{section.emoji} {markdown.label(section.label.get(locale))}{mark}",
        *lines,
    )


def _list_view(
    index: int,
    section: Section,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
    lines: tuple[str, ...],
    description: str,
    mark: str,
) -> SectionView:
    locale = context.locale
    composition, items = _listed(section, session, context)
    assert composition is not None
    title = step_title(composition, locale, Scope(state))
    add = list_adder(composition, len(items), f"section:{index}", locale)
    buttons = (add, *list_remover(composition, len(items), locale))
    titled = f"{section.emoji} {markdown.label(title)}{mark}"
    return SectionView(
        index, section.key, titled, lines, buttons, None, description, kind=section.type
    )


def _picks_its_mode(section: Section) -> bool:
    return SECTION_KINDS[section.type].controls is not None


def _one_typed_value(section: Section) -> bool:
    return len(section.inputs()) == 1


def _group_screen(
    card: CardStep,
    group: Section,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Screen:
    locale = context.locale
    described = group.own_screen_description() or group.description
    description = described.get(locale) if described else ""
    title = _screen_title(group, locale)
    shown = _screen_heading(group, locale)
    intro = apply_tokens(description, session, context, state).rstrip()

    if group.collapsed_on_card():
        blocks = _collapsed_blocks(card, group, title, state, session, context)
        return group_screen_of(shown, intro, blocks, locale, footer_of(card, locale))

    sections = tuple(
        replace(view, heading="")
        if markdown.unmarked("label", view.heading) == title
        else view
        for view in _drawn(card, group.holds(), state, session, context)
    )
    return Screen(
        components=(Card(card.key, CardHeader(shown, intro), sections),),
        buttons=button_row("group", "screen", {"back": Pressed("picker_back")}, locale),
        flavour="components_v2",
        layout_footer=footer_of(card, locale),
        component="group",
    )


def _collapsed_blocks(
    card: CardStep,
    group: Section,
    title: str,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> list[PanelGroup]:
    locale = context.locale
    named = without_leading_emoji(title)
    held = [
        (index, section)
        for index, section in enumerate(card.sections)
        if section.key in group.holds() and visible(section, state, context)
    ]
    rows = [
        _list_row(section, state, session, context)
        for _index, section in held
        if section.adds_to()
    ]
    led = any(repeats_its_title(row, named) for row in rows)
    settings: list[PanelGroup] = []

    for index, section in held:
        if section.adds_to():
            continue
        key = section.keys.value or ""
        if section.picks_one_option():
            line = setting_heading(_field_title(section, card, locale))
            select = setting_select(card, section, state.get(key), locale)
            settings.append(PanelGroup(None, "", (line,), select=select, joined=True))
            continue
        lines = _row_line(section, state, card, locale, led) or _labelled_lines(
            section, state, card, session, context
        )
        editing = {"edit": Pressed(f"section:{index}")}
        [edit] = button_row("panel", "block", editing, locale)
        part = PanelPart(section.key, lines, edit)
        settings.append(PanelGroup(None, "", (), (part,)))
    listed = [block for row in rows for block in group_list(row, locale, named, True)]
    return [*settings, *listed]


def _list_row(
    section: Section, state: Mapping[str, Any], session: FormSession, context: Context
) -> PanelRow:
    locale = context.locale
    composition, items = _listed(section, session, context)
    assert composition is not None
    return PanelRow(
        key=composition.key,
        title=step_title(composition, locale, Scope(state)),
        value=titled_items(composition, items, locale),
        style="composition",
        icon=icons(context.definition.steps).get(composition.key),
        composition=composition,
    )


def _row_line(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    locale: str,
    plain: bool,
) -> tuple[str, ...]:
    key = section.keys.value
    field = next((field for field in card.fields if field.key == key), None)
    if key is None or field is None:
        return ()

    row = PanelRow(
        key=key,
        title=card.label_of(field).get(locale),
        value=state.get(key),
        style=card.style_of(field),
        icon=field.emoji or section.emoji,
        group_plain=plain,
        quoted=key in one_line_keys((card,)),
    )
    return (row_line(row, *row_value(row, locale)),)


def _field_title(section: Section, card: CardStep, locale: str) -> str:
    key = section.keys.value
    field = next((field for field in card.fields if field.key == key), None)
    return (card.label_of(field) if field else section.label).get(locale)


def _header(card: CardStep, session: FormSession, context: Context) -> CardHeader:
    if not card.subtitle:
        return CardHeader("", "")

    locale = context.locale
    described = card.description.get(locale) if card.description else ""
    return CardHeader(
        title=heading(card.title.get(locale), card.emoji),
        description=apply_tokens(described, session, context).rstrip(),
    )


def _optional_view(
    index: int,
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> SectionView:
    view = _section_view(index, section, state, card, session, context)
    if section.adds_to():
        return view

    configuring = {"configure": Pressed(f"section:{index}")}
    configure = button_row("optionals_page", "item", configuring, context.locale)
    if not section.holds():
        return replace(view, buttons=configure)

    held = [
        shown
        for shown in card.sections
        if shown.key in section.holds() and visible(shown, state, context)
    ]
    lines = (
        preview(held[0], state, card, session, context)[0]
        if len(held) == 1
        else _group_preview(section, state, card, session, context)[0]
    )
    titled = f"{section.emoji} {markdown.label(section.label.get(context.locale))}"
    return SectionView(
        index,
        section.key,
        titled,
        lines,
        configure,
        None,
        view.description,
        kind=section.type,
    )


def open_section(
    card: CardStep, index: int, session: FormSession, context: Context
) -> tuple[Screen | None, Changes | None]:
    """What pressing a section does: a screen to show, or a change to apply."""
    section = card.sections[index]
    state = state_of(card, session, context)
    press = SECTION_KINDS[section.type].press
    if press is None:
        return None, {}

    screen, changes = press(section, card, index, state, context)
    refused = session.refused_on(f"section:{index}")

    if screen is not None and refused is not None and refused.inputs:
        screen = _typed_again(screen, refused)
    return screen, changes


def open_entry(
    card: CardStep, index: int, entry: str, session: FormSession, context: Context
) -> Screen | None:
    """The modal one entry of a section opens, a new one past the last; None when
    the section has no such entry or no room for another."""
    section = card.sections[index]
    press = SECTION_KINDS[section.type].entry
    if press is None:
        return None

    state = state_of(card, session, context)
    screen = press(section, card, index, entry, state, context)
    refused = session.refused_on(f"section:{index}${entry}")

    if screen is not None and refused is not None and refused.inputs:
        screen = _typed_again(screen, refused)
    return screen


def _typed_again(screen: Screen, refused: Refused) -> Screen:
    count = sum(
        len(component.inputs)
        for component in screen.components
        if isinstance(component, TextInputs)
    )
    chosen = refused.typed_into(count + 1)[count]
    components = tuple(
        replace(
            component,
            inputs=tuple(
                field if typed is None else replace(field, default=typed)
                for field, typed in zip(
                    component.inputs, refused.typed_into(len(component.inputs))
                )
            ),
        )
        if isinstance(component, TextInputs)
        else _chosen_again(component, chosen)
        if isinstance(component, SelectInput)
        else component
        for component in screen.components
    )
    return replace(screen, components=components)


def _chosen_again(component: SelectInput, chosen: str | None) -> SelectInput:
    if chosen is None:
        return component

    options = tuple(
        replace(option, selected=option.value == chosen) for option in component.options
    )
    return replace(component, options=options)


def apply_change(
    card: CardStep,
    index: int,
    payload: Any,
    session: FormSession,
    context: Context,
) -> Changes | Refusal:
    """The state changes a section's payload produces, or a refusal."""
    section = card.sections[index]
    state = state_of(card, session, context)

    if _names_the_item(section, context):
        return {}

    change = SECTION_KINDS[section.type].change(
        section, payload, state, session, context
    )

    if isinstance(change, Refusal):
        entry = payload.get("entry") if isinstance(payload, Mapping) else None
        target = f"section:{index}${entry}" if entry else f"section:{index}"
        return change if change.target else replace(change, target=target)

    seed = SECTION_KINDS[section.type].seed
    changed = {**state, **change}
    seeded = seed(section, card, changed, context.locale) if seed else {}
    return {**change, **seeded, **_derived(card, section, {**changed, **seeded})}


def _derived(card: CardStep, section: Section, state: Mapping[str, Any]) -> Changes:
    rule = transform(card.transform.name) if card.transform else None
    if rule is None or section.keys.value != rule.value_key:
        return {}
    return {rule.value_key: rule.read(state)}


def told(card: CardStep, index: int, payload: Any) -> tuple[str, ...]:
    """The responses a section's normalizers tell about what its modal typed."""
    typed = payload.get("inputs") if isinstance(payload, Mapping) else None
    declared = card.sections[index].normalizers()
    names = [rule.name if rule else None for rule in declared]
    return normalizer_notices(names, typed or ())


def apply_drafts(
    card: CardStep,
    changes: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes | Refusal:
    """What a section's select reported, through the section's own rules."""
    applied: dict[str, Any] = {}
    for slot, payload in changes.items():
        index = next(
            (
                index
                for index, section in enumerate(card.sections)
                if slot in owned_keys(section)
            ),
            None,
        )
        if index is None:
            applied[slot] = payload
            continue
        own = card.sections[index].keys.value == slot
        drafted = payload if own else {slot: payload}
        change = apply_change(card, index, drafted, session, context)
        if isinstance(change, Refusal):
            return change

        applied.update(change)
    return applied


def reset_section(
    card: CardStep,
    index: int,
    session: FormSession,
    context: Context,
    entry: str | None = None,
) -> Changes | Refusal:
    """The state a section goes back to on Reset, or without the `entry` it lost."""
    section = card.sections[index]
    if entry is not None:
        return apply_change(card, index, {"removed": entry}, session, context)

    reset = SECTION_KINDS[section.type].reset
    return reset(section) if reset is not None else {}


def draft(
    card: CardStep,
    changes: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Answer:
    """The card draft with `changes` applied, and a default that follows the state
    moved where the key still holds the default it had."""
    state = state_of(card, session, context)
    moved = _defaults_moved(card, state, changes, context.locale)
    state.update(changes)
    state.update(moved)
    return Answer(None, state)


def _defaults_moved(
    card: CardStep, before: Mapping[str, Any], changes: Mapping[str, Any], locale: str
) -> Changes:
    after = {**before, **changes}
    moved: dict[str, Any] = {}
    for key in card.following_defaults():
        was = _localized(card.default_of(key, Scope(before)), locale)
        now = _localized(card.default_of(key, Scope(after)), locale)
        if key not in changes and was != now and before.get(key) == was:
            moved[key] = now
    return moved


def required_labels(card: CardStep, locale: str) -> dict[str, str]:
    """State key to the label named when it is missing."""
    labels: dict[str, str] = {}
    for field in card.fields:
        labels[field.key] = card.label_of(field).get(locale)
    for section in card.sections:
        for key in owned_keys(section):
            labels[key] = section.label.get(locale)
    return labels


def joined_labels(labels: Sequence[str], locale: str) -> str:
    """The labels in bold, joined in one line with the locale's last "and"."""
    emphasized = [markdown.label(label) for label in labels]
    if len(emphasized) <= 1:
        return emphasized[0] if emphasized else ""

    conjunction = text("texts.list_and", locale)
    if len(emphasized) == 2:
        return conjunction.join(emphasized)
    return f"{', '.join(emphasized[:-1])}{conjunction}{emphasized[-1]}"


def parse(
    step: Any, payload: Any, session: FormSession, context: Context
) -> Mapping[str, Answer] | Refusal:
    """Done: the draft becomes the answers the card's fields declare."""
    card: CardStep = step
    state = dict(state_of(card, session, context))
    hidden = hidden_keys(card, state, context)
    values = with_lists(card, state, session)
    missing, alternatives = unfilled(required_now(card, state), values, hidden)

    if alternatives:
        return Refusal("fill_one_field", target=card.key, missing=alternatives)

    if missing:
        labels = required_labels(card, context.locale)
        labels.update(
            {
                section.adds_to(): section.label.get(context.locale)
                for section in card.sections
                if section.adds_to() and visible(section, state, context)
            }
        )
        joined = joined_labels(
            [labels.get(key, key) for key in missing], context.locale
        )
        return Refusal(
            "required_fields",
            {"fields": joined},
            target=card.key,
            missing=tuple(missing),
        )

    rule = transform(card.transform.name) if card.transform else None
    if rule:
        state[rule.value_key] = rule.read(state)
    answers: dict[str, Answer] = {card.key: Answer(None, state)}
    for field in card.fields:
        if field.key in state:
            answers[field.key] = Answer(state[field.key])
    return answers


def preview_refusal(
    card: CardStep, session: FormSession, context: Context
) -> Refusal | None:
    """The declared error while a key the card's preview requires is empty."""
    preview = card.preview_spec()
    if preview is None or not preview.required.named():
        return None

    state = state_of(card, session, context)
    hidden = hidden_keys(card, state, context)
    if not any(unfilled(preview.required, state, hidden)):
        return None

    return Refusal(preview.error)


def unfilled(
    required: Required, state: Mapping[str, Any], hidden: Collection[str]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The empty shown `all` keys, and the shown `any` keys when all are empty."""
    missing = tuple(
        key for key in required.all if key not in hidden and state.get(key) in EMPTY
    )
    alternatives = tuple(key for key in required.any if key not in hidden)
    if alternatives and all(state.get(key) in EMPTY for key in alternatives):
        return missing, alternatives
    return missing, ()


def _value_preview(
    section: Section,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    shown = _formatted(
        state.get(section.keys.value or ""), section.value_style(), context.locale
    )
    if shown.startswith("\n") and markdown.opens("messages", shown[1:]):
        return ((shown.lstrip("\n"),), None)

    return ((markdown.value(shown.lstrip("\n")),), None)


@dataclass(frozen=True)
class SectionKind:
    """What a section type contributes: what a press opens (none for a section drawn
    only as its card controls), change, lines, Reset (none for a section without a
    whole-section Reset), card controls, whether the picture its lines show is a
    person's, drawn small beside them, the state it starts from, the screen of its
    own entries, the modal of one, and the buttons it draws under its lines in place
    of its one Edit."""

    press: Press | None
    change: Change
    preview: Preview = _value_preview
    reset: Reset | None = None
    custom: Custom | None = None
    controls: Controls | None = None
    portrait: bool = False
    seed: Seed | None = None
    screen: OwnScreen | None = None
    entry: EntryPress | None = None
    buttons: OwnButtons | None = None


def _screen_title(section: Section, locale: str) -> str:
    own = section.own_screen_title()
    title = own.get(locale) if own else section.label.get(locale)
    if not section.emoji or title.lstrip().startswith(section.emoji):
        return title
    return f"{section.emoji} {title}".strip()


def _screen_heading(section: Section, locale: str) -> str:
    own = section.own_screen_title()
    title = own.get(locale) if own else section.label.get(locale)
    if section.emoji:
        title = title.strip().removeprefix(section.emoji).strip()
    return heading(title, section.emoji)


def locked(option: Option, context: Context) -> bool:
    """Whether `option` waits for Keiko Premium the server does not have."""
    return option.needs_premium() and not context.premium


def locked_picks(
    step: CardStep, changes: Mapping[str, Any], context: Context
) -> dict[str, str]:
    """The keys of `changes` that pick a choice the server cannot have yet, each with
    that choice's label."""
    found: dict[str, str] = {}
    for section in step.sections:
        key = section.keys.value
        if key is None or key not in changes:
            continue
        value = changes[key]
        values = value if isinstance(value, (list, tuple)) else [value]
        picked = {str(one) for one in values}
        for option in section.choices():
            if str(option.value) in picked and locked(option, context):
                found[key] = option.label.get(context.locale)
    return found


def _title_content_preview(
    section: TitleContentSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    if is_custom(section, state):
        title = state.get(section.keys.title or "") or ""
        content = state.get(section.keys.description or "") or ""
    else:
        title, content = _section_default(section, locale)
    variables = _template_vars(card, session, context, state)
    lines = []

    if title:
        lines.append(markdown.value_line(markdown.label(templated(title, variables))))
    if content:
        lines.append(markdown.value(templated(content, variables)))
    return (tuple(lines), None)


def _template_vars(
    card: CardStep,
    session: FormSession,
    context: Context,
    state: Mapping[str, Any],
) -> dict[str, str]:
    rule = transform(card.transform.name) if card.transform else None
    resolved: dict[str, str] = {}

    for name, var in card.preview_tokens().items():
        if isinstance(var, PreviewContext):
            resolved[name] = context.server_name
            continue
        value = _value_done_saves(var.answer, rule, state, session)
        if value is None:
            resolved[name] = ""
        elif var.format:
            style = stored_style(var.format)
            resolved[name] = str(format_value(value, style, context.locale))
        else:
            resolved[name] = str(value)
    return resolved


def _value_done_saves(
    key: str, rule: Transform | None, state: Mapping[str, Any], session: FormSession
) -> Any:
    derived = rule.read(state) if rule is not None and key == rule.value_key else None
    if derived is not None:
        return derived
    return state.get(key) if key in state else session.raw(key)


def _section_default(section: TitleContentSection, locale: str) -> tuple[str, str]:
    return (
        text(f"{section.default}.title", locale),
        text(f"{section.default}.description", locale),
    )


def _title_content_modal(
    section: TitleContentSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    locale = context.locale
    modal = section.modal
    title_key, content_key = section.keys.title or "", section.keys.description or ""
    title, content = _section_default(section, locale)
    pair = (
        Input(
            _localized(modal.labels.title, locale) or "",
            "title",
            default=state.get(title_key) or title,
            max_length=50,
        ),
        Input(
            _localized(modal.labels.description, locale) or "",
            "content",
            default=state.get(content_key) or content,
            max_length=200,
            multiline=True,
        ),
    )

    return Screen(
        modal_title=_modal_title(section, locale),
        components=(TextInputs(card.key, pair, slot=section.key),),
        flavour="modal",
        component="field",
    ), None


def _modal_title(section: Section, locale: str, modal: ModalSpec | None = None) -> str:
    modal = modal or section.opened_modal()
    title = modal.title.get(locale) if modal else section.label.get(locale)
    if not section.emoji or title.lstrip().startswith(section.emoji):
        return title
    return f"{section.emoji} {title}".strip()


def _title_content_change(
    section: TitleContentSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    values = payload.get("inputs") if isinstance(payload, Mapping) else payload
    title, content = (list(values or []) + ["", ""])[:2]
    declared = section.modal.normalize
    normalize = normalizer(declared.name if declared else None)

    if normalize is not None:
        title, content = normalize.apply(str(title)), normalize.apply(str(content))
    return {
        section.keys.mode or "": "custom",
        section.keys.title or "": title,
        section.keys.description or "": content,
    }


def _title_content_reset(section: TitleContentSection) -> Changes:
    return {
        section.keys.mode or "": "default",
        section.keys.title or "": None,
        section.keys.description or "": None,
    }


def _title_content_custom(
    section: TitleContentSection, state: Mapping[str, Any]
) -> bool:
    return state.get(section.keys.mode or "") == "custom"


def _image_preview(
    section: FileUploadSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    url = state.get(section.keys.image or "") if is_custom(section, state) else None
    if url:
        return ((), str(url))

    if section.keys.mode:
        return ((), None)

    return ((markdown.value_line(empty_value(context.locale)),), None)


def _image_modal(
    section: FileUploadSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    locale = context.locale
    component = FileInput(
        card.key,
        text("texts.file_upload", locale) or "Image",
        slot=section.key,
        check=section.checked_by(),
    )
    return Screen(
        modal_title=_modal_title(section, locale),
        components=(component,),
        flavour="modal",
        component="field",
    ), None


def _image_change(
    section: FileUploadSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes | Refusal:
    sent = payload if isinstance(payload, Mapping) else {"url": payload}
    url = _checked_upload(section.checked_by(), sent)

    if isinstance(url, Refusal):
        return url

    if not url:
        return {}

    kept: dict[str, Any] = {section.keys.image or "": url}

    if section.keys.mode:
        kept[section.keys.mode] = "custom"
    return kept


def _checked_upload(
    declared: Extension | None, sent: Mapping[str, Any]
) -> str | None | Refusal:
    url = sent.get("url")
    check = validator(declared.name) if declared else None

    if declared and check:
        checked = ValidationContext(
            params=declared.params, upload=uploaded(sent.get("upload"))
        )
        error = check.check(url, checked)
        if error:
            return Refusal(error, check.facts)
    return str(url) if url else None


def _image_reset(section: FileUploadSection) -> Changes:
    cleared: dict[str, Any] = {section.keys.image or "": None}
    if section.keys.mode:
        cleared[section.keys.mode] = "default"
    return cleared


def _image_custom(section: FileUploadSection, state: Mapping[str, Any]) -> bool:
    mode, url = section.keys.mode, section.keys.image or ""
    if not mode:
        return bool(state.get(url))
    return state.get(mode) == "custom" and bool(state.get(url))


def _channel_picker(
    section: ChannelSelectSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    selected = picked_ids(state.get(section.keys.value or ""))
    picker = _channel_select(section, card, context.locale, selected)
    return _picker_screen(card, section, context.locale, (picker,)), None


def _picker_screen(
    card: CardStep,
    section: Section,
    locale: str,
    components: Sequence[Any],
) -> Screen:
    back = {"back": Pressed("picker_back")}
    return Screen(
        title=_screen_heading(section, locale),
        description=_localized(section.own_screen_description(), locale) or "",
        components=tuple(components),
        buttons=button_row("picker", "below", back, locale),
        flavour="components_v2",
        layout_footer=footer_of(card, locale),
        component="picker",
    )


def _channel_controls(
    section: ChannelSelectSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    selected = picked_ids(state.get(section.keys.value or ""))
    return (_channel_select(section, card, context.locale, selected),)


def _channel_select(
    section: ChannelSelectSection,
    card: CardStep,
    locale: str,
    selected: tuple[str, ...] = (),
) -> Picker:
    return Picker(
        card.key,
        "channel",
        text("texts.placeholders.channel", locale),
        selected=selected,
        slot=section.keys.value or "",
        required=True,
    )


def _member_controls(
    section: UserSelectSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    selected = picked_ids(state.get(section.keys.value or ""))
    return (_member_select(section, card, context.locale, selected),)


def _member_select(
    section: UserSelectSection,
    card: CardStep,
    locale: str,
    selected: tuple[str, ...] = (),
) -> Picker:
    return Picker(
        card.key,
        "user",
        text("texts.placeholders.user", locale),
        selected=selected,
        slot=section.keys.value or "",
        required=True,
    )


def _member_preview(
    section: UserSelectSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    lines, _ = _value_preview(section, state, card, session, context)
    member = state.get(section.keys.value or "")
    if not section.avatar or member in EMPTY:
        return (lines, None)

    return (lines, context.member_pictures.get(str(member)) or None)


def _options_select(
    section: ValueSelectSection | DesignSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    key = section.keys.value or ""
    return (setting_select(card, section, state.get(key), context.locale, context),)


def setting_select(
    card: CardStep,
    section: Section,
    value: Any,
    locale: str,
    context: Context | None = None,
) -> OptionSelect:
    """The select a setting picked among the section's declared options is drawn on,
    on `value`: on its card and, under its label, on a collapsed group's screen, each
    choice marked when it waits for Keiko Premium and its description filled from
    `context`."""
    current = [str(value)] if value not in EMPTY else []
    return OptionSelect(
        card.key,
        _placeholder(section, locale),
        _options(section.choices(), current, locale, context),
        slot=section.keys.value or "",
    )


def _placeholder(section: Section, locale: str) -> str:
    placeholder = section.select_placeholder()
    if placeholder:
        return placeholder.get(locale)
    return _screen_title(section, locale)


def _options(
    options: Sequence[Option],
    selected: Sequence[str],
    locale: str,
    context: Context | None = None,
) -> tuple[ChoiceOption, ...]:
    return tuple(
        ChoiceOption(
            _choice_label(option, locale, context),
            str(option.value),
            option.style or "secondary",
            str(option.value) in selected,
            _option_description(option, locale, context),
        )
        for option in options
    )


def _option_description(option: Option, locale: str, context: Context | None) -> str:
    if not option.description:
        return ""

    described = option.description.get(locale)
    return context_tokens(described, context) if context else described


def _choice_label(option: Option, locale: str, context: Context | None) -> str:
    label = option.label.get(locale)
    if context is None or not locked(option, context):
        return label
    return f"{label} {text('texts.premium', locale)}"


def setting_heading(title: str) -> str:
    """The label a setting reads over its select on a collapsed group's screen."""
    return markdown.label(title)


def _picked(
    section: Section,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    value = payload[0] if isinstance(payload, (list, tuple)) else payload
    return {section.keys.value or "": str(value)}


def _option_preview(
    section: ValueSelectSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    value = state.get(section.keys.value or "")
    label = without_leading_emoji(option_label(section.options, value, locale) or "")
    shown = label or _formatted(value, section.value_style(), locale)
    return ((markdown.value_line(shown),), None)


def _value_change(
    section: ValueSelectSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    key = section.keys.value or ""
    picked = payload[0] if isinstance(payload, (list, tuple)) else payload
    value = option_value(section.options, picked)
    changes: dict[str, Any] = {key: value}

    if str(state.get(key)) != str(value):
        _reset_dependents(section, state, value, changes)
    return changes


def _reset_dependents(
    section: ValueSelectSection,
    state: Mapping[str, Any],
    value: Any,
    changes: dict[str, Any],
) -> None:
    candidate = {**state, section.keys.value or "": value}
    for rule in section.dependents:
        check = validator(rule.validation.name)
        if check is None or not candidate.get(rule.key):
            continue
        context = ValidationContext(answers=candidate, params=rule.validation.params)
        if check.check(candidate.get(rule.key), context):
            changes[rule.key] = None


def _values_preview(
    section: MultiSelectSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    shown = ", ".join(_chosen_labels(section, state, context.locale))
    return ((markdown.value_line(shown or empty_value(context.locale)),), None)


def _chosen_labels(
    section: Section, state: Mapping[str, Any], locale: str
) -> list[str]:
    value = state.get(section.keys.value or "")
    chosen = [
        str(value)
        for value in (
            value if isinstance(value, (list, tuple)) else [value] if value else []
        )
    ]
    return [
        option.label.get(locale)
        for option in section.choices()
        if str(option.value) in chosen
    ]


def _values_picker(
    section: MultiSelectSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    locale = context.locale
    key = section.keys.value or ""
    chosen = [str(value) for value in (state.get(key) or [])]
    multiple = OptionSelect(
        card.key,
        _screen_title(section, locale),
        _options(section.options, chosen, locale),
        0,
        max(len(section.options), 1),
        slot=key,
    )
    return _picker_screen(card, section, locale, (multiple,)), None


def _values_select(
    section: MultiSelectSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    locale = context.locale
    key = section.keys.value or ""
    chosen = [str(value) for value in (state.get(key) or [])]
    multiple = OptionSelect(
        card.key,
        _placeholder(section, locale),
        _options(section.options, chosen, locale),
        0,
        max(len(section.options), 1),
        slot=key,
    )
    return (multiple,)


def _values_change(
    section: MultiSelectSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    chosen = payload if isinstance(payload, (list, tuple)) else [payload]
    return {section.keys.value or "": [str(value) for value in chosen]}


def _fields_preview(
    section: ModalInputSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    if len(section.modal.inputs) <= 1:
        return _value_preview(section, state, card, session, context)

    return (typed_lines(section, state, context.locale), None)


def _fields_modal(
    section: ModalInputSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    locale = context.locale
    key = section.keys.value or ""
    unkeyed = _parts(state.get(key))
    position = 0
    inputs: list[Input] = []

    for field in section.modal.inputs:
        if field.key:
            saved = state.get(field.key)
        else:
            saved = unkeyed[position] if position < len(unkeyed) else None
            position += 1
        default = str(saved) if saved not in EMPTY else None
        placeholder = field.placeholder.get(locale) if field.placeholder else None
        described = field.description.get(locale) if field.description else ""
        inputs.append(
            Input(
                field.label.get(locale),
                field.key,
                placeholder or default,
                default,
                field.required,
                field.max_length,
                field.multiline,
                described,
            )
        )
    components: tuple[TextInputs | SelectInput | FileInput, ...] = ()
    chosen = section.modal.select

    if chosen is not None:
        saved = state.get(chosen.key)
        options = tuple(
            ChoiceOption(
                option.label.get(locale),
                str(option.value),
                selected=saved not in EMPTY and str(option.value) == str(saved),
                description=option.description.get(locale)
                if option.description
                else "",
            )
            for option in chosen.options
        )
        hint = chosen.placeholder.get(locale) if chosen.placeholder else None
        components += (
            SelectInput(
                card.key,
                chosen.label.get(locale),
                chosen.key,
                options,
                hint,
                slot=section.key,
            ),
        )
    components += (TextInputs(card.key, tuple(inputs), slot=section.key),)
    upload = section.modal.upload

    if upload is not None:
        image = FileInput(
            card.key,
            text("texts.file_upload_optional", locale),
            slot=section.key,
            check=upload.validation,
            required=False,
        )
        components += (image,)
    return Screen(
        modal_title=_modal_title(section, locale),
        components=components,
        flavour="modal",
        component="field",
    ), None


def _parts(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(part) for part in value]

    if isinstance(value, str) and value:
        return [part.strip() for part in value.split(";")]
    return []


def _fields_change(
    section: ModalInputSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes | Refusal:
    key = section.keys.value or ""
    values = payload.get("inputs") if isinstance(payload, Mapping) else [payload]
    typed = list(values or [""])
    fields = section.modal.inputs
    changes: dict[str, Any] = {} if fields else {key: str(typed[0])}
    joined: list[str] = []

    for position, field in enumerate(fields):
        raw = str(typed[position]) if position < len(typed) else ""
        normalize = normalizer(field.normalize.name if field.normalize else None)
        value = normalize.apply(raw) if normalize else raw

        if field.key:
            changes[field.key] = value
        elif value:
            joined.append(value)
    if any(field.key is None for field in fields):
        changes[key] = ";".join(joined) or None
    picked = _modal_choice(section, payload)
    changes.update(picked)
    retyped = tuple(str(value) for value in (*typed, *picked.values()))
    declared = section.modal.validation
    check = validator(declared.name) if declared else None

    if declared and check:
        error = check.check(
            changes.get(key) or "",
            ValidationContext(
                answers={**state, **changes},
                items=other_items(session, context.items),
                external=context.external,
                params=declared.params,
            ),
        )
        if error:
            typed_value = str(changes.get(key) or "")
            return Refusal(error, {**check.facts, "typed": typed_value}, inputs=retyped)

    image = _modal_image(section, payload)

    if isinstance(image, Refusal):
        return replace(image, inputs=retyped)

    changes.update(image)
    for answer, path in section.lookup_answers.items():
        service, _, name = path.partition(".")
        found = context.external.get(service, {})
        if name in found:
            changes[answer] = found[name]
    return changes


def _modal_choice(section: ModalInputSection, payload: Any) -> Changes:
    chosen = section.modal.select
    sent = payload.get("chosen") if isinstance(payload, Mapping) else None

    if chosen is None or not isinstance(sent, Mapping):
        return {}

    value = sent.get(chosen.key)
    option = next(
        (option for option in chosen.options if str(option.value) == str(value)),
        None,
    )
    return {chosen.key: option.value} if option is not None else {}


def _modal_image(section: ModalInputSection, payload: Any) -> Changes | Refusal:
    upload = section.modal.upload
    sent = payload if isinstance(payload, Mapping) else {}

    if upload is None or not (sent.get("url") or sent.get("upload")):
        return {}

    url = _checked_upload(upload.validation, sent)
    if isinstance(url, Refusal) or not url:
        return url or {}
    return {section.keys.image or "": url}


def _selects_preview(
    section: SelectsSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    shown = {
        select.key: _formatted(state.get(select.key), select.value_style(), locale)
        for select in section.selects
    }

    if len(section.selects) == 1:
        return ((markdown.value_line(shown[section.selects[0].key]),), None)

    lines = tuple(
        markdown.labelled_value(select.label.get(locale), shown[select.key])
        for select in section.selects
    )
    return (lines, None)


def _selects_picker(
    section: SelectsSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    locale = context.locale
    pickers = _selects_controls(section, card, state, context)
    return _picker_screen(card, section, locale, pickers), None


def _selects_controls(
    section: SelectsSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    return tuple(
        select_picker(
            card.key,
            select,
            state.get(select.key),
            context.locale,
            required=select.key in required_now(card, state).all,
        )
        for select in section.selects
    )


def _selects_change(
    section: SelectsSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    picked = payload if isinstance(payload, Mapping) else {}
    keys = {select.key for select in section.selects}
    return {
        slot: stored_ids(picked_ids(values))
        for slot, values in picked.items()
        if slot in keys
    }


def _design_preview(
    section: DesignSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    value = state.get(section.keys.value or "")
    chosen = next(
        (
            design.label.get(locale)
            for design in section.options
            if design.value == value
        ),
        None,
    )
    drawn = context.previews.get(str(value)) if value else None
    return ((markdown.value_line(chosen or _formatted(value, None, locale)),), drawn)


def _gallery(
    section: DesignSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    gallery = design_gallery(card.key, section.options, context)
    locale = context.locale
    screen = _picker_screen(card, section, locale, (gallery,))
    back = button_row(
        "design_gallery", "screen", {"back": Pressed("picker_back")}, locale
    )
    shown = replace(
        screen,
        description=screen.description or gallery.header,
        buttons=back,
        component="design_gallery",
    )
    return shown, None


def _design_change(
    section: DesignSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    design = str(payload[0] if isinstance(payload, (list, tuple)) else payload)
    known = {candidate.value for candidate in section.options}
    return {section.keys.value or "": design} if design in known else {}


def _messages_seed(
    section: MessagesSection, card: CardStep, state: Mapping[str, Any], locale: str
) -> Changes:
    value, mode = section.keys.value or "", section.keys.mode or ""
    written = _written(state.get(value))
    seeded: dict[str, Any] = {}
    if state.get(mode) not in section.modes():
        seeded[mode] = "custom" if written else "default"
    if state.get(mode) == "none":
        return seeded

    if not written:
        seeded[value] = _default_messages(section, locale)
    for _name, part in section.parts():
        if state.get(part.key) in EMPTY:
            seeded[part.key] = text(part.default, locale)
    return seeded


def _written(value: Any) -> list[str]:
    return [part for part in _parts(value) if part.strip()]


def _default_messages(section: MessagesSection, locale: str) -> list[str]:
    return _written(text(section.default, locale))


def _messages_custom(section: MessagesSection, state: Mapping[str, Any]) -> bool:
    return state.get(section.keys.mode or "") == "custom"


def _messages_preview(
    section: MessagesSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    locale = context.locale
    mode = _messages_mode(section, state)
    if mode == "none":
        return ((), None)

    shown = _shown_messages(section, state, locale)
    messages = _written(shown.get(section.keys.value or ""))
    if section.one_entry():
        return (
            (markdown.value(messages[0] if messages else empty_value(locale)),),
            None,
        )

    block = _formatted(messages, section.value_style(), locale).strip()
    marked = markdown.opens("messages", block) or markdown.opens("value", block)
    lines = [block if marked else markdown.value(block)]
    for name, part in section.parts():
        written = shown.get(part.key)
        if written in EMPTY:
            continue
        line = markdown.labelled_value(part.label.get(locale), str(written))
        lines.insert(0 if name == "title" else len(lines), line)
    return (tuple(lines), None)


def _messages_mode(section: MessagesSection, state: Mapping[str, Any]) -> str:
    mode = state.get(section.keys.mode or "")
    return str(mode) if mode in section.modes() else "default"


def _shown_messages(
    section: MessagesSection, state: Mapping[str, Any], locale: str
) -> dict[str, Any]:
    if _messages_mode(section, state) != "default":
        return dict(state)

    shown = dict(state)
    shown[section.keys.value or ""] = _default_messages(section, locale)
    for _name, part in section.parts():
        shown[part.key] = text(part.default, locale)
    return shown


def _mode_select(
    section: MessagesSection,
    card: CardStep,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Control, ...]:
    locale = context.locale
    current = _messages_mode(section, state)
    options = tuple(
        ChoiceOption(
            text(f"texts.badges.{mode}", locale), mode, selected=mode == current
        )
        for mode in section.modes()
    )
    placeholder = section.label.get(locale)
    return (OptionSelect(card.key, placeholder, options, slot=section.keys.mode),)


def _messages_change(
    section: MessagesSection,
    payload: Any,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Changes:
    value, mode = section.keys.value or "", section.keys.mode or ""
    sent = payload if isinstance(payload, Mapping) else {}
    written = _written(state.get(value))

    if mode in sent:
        picked = sent[mode]
        chosen = str(picked[0] if isinstance(picked, (list, tuple)) else picked)
        if chosen not in section.modes() or chosen == state.get(mode):
            return {}

        cleared = {part.key: None for _name, part in section.parts()}
        return {mode: chosen, value: None, **cleared}

    removed = str(sent.get("removed") or "")
    if removed:
        position = int(removed) if removed.isdigit() else len(written)
        if len(written) <= 1 or position >= len(written):
            return {}

        return {value: written[:position] + written[position + 1 :]}

    return _message_typed(section, sent, written)


def _message_typed(
    section: MessagesSection, sent: Mapping[str, Any], written: list[str]
) -> Changes:
    typed = list(sent.get("inputs") or [""])
    entry = str(sent.get("entry") or ("0" if section.one_entry() else ""))
    parts = dict(section.parts())
    field = parts.get(entry) or section.modal.input
    declared = field.normalize
    normalize = normalizer(declared.name if declared else None)
    message = str(typed[0])
    message = (normalize.apply(message) if normalize else message).strip()
    custom = {section.keys.mode or "": "custom"}

    if entry in parts:
        return {parts[entry].key: message or None, **custom}

    if not message or not entry.isdigit() or int(entry) > len(written):
        return {}

    position = int(entry)
    if position == len(written) and len(written) >= section.max:
        return {}

    messages = [*written[:position], message, *written[position + 1 :]]
    return {section.keys.value or "": messages, **custom}


def _messages_press(
    section: MessagesSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    if not section.one_entry():
        return None, {}

    return _message_modal(section, card, index, "0", state, context), None


def _messages_screen(
    section: MessagesSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    session: FormSession,
    context: Context,
) -> Screen:
    locale = context.locale
    written = _written(state.get(section.keys.value or ""))
    described = section.own_screen_description()
    intro = described.get(locale) if described else ""
    lines = [markdown.title(_screen_heading(section, locale))]
    lines += (
        [markdown.body(apply_tokens(intro, session, context, state).rstrip())]
        if intro
        else []
    )
    adding = Pressed(
        f"section:{index}${len(written)}", disabled=len(written) >= section.max
    )
    [add] = button_row("messages", "heading", {"add": adding}, locale)
    parts = dict(section.parts())

    def adder(shown: tuple[str, ...]) -> PanelGroup:
        part = PanelPart(section.key, shown, add)
        return PanelGroup(None, "", (), (part,))

    if not parts:
        blocks = [adder(tuple(lines))]
    else:
        heading = (markdown.label(_messages_name(section, card).get(locale)),)
        blocks = [PanelGroup(None, "", tuple(lines))]
        blocks += [_part_block(section, index, "title", state, locale)] * (
            "title" in parts
        )
        blocks.append(adder(heading))
    blocks += _message_blocks(section, index, written, locale, not parts)
    if "footer" in parts:
        blocks.append(_part_block(section, index, "footer", state, locale))
    screen = group_screen_of("", "", blocks, locale, footer_of(card, locale))
    back = button_row("messages", "screen", {"back": Pressed("picker_back")}, locale)
    return replace(screen, buttons=back, component="messages")


def _message_blocks(
    section: MessagesSection, index: int, written: list[str], locale: str, apart: bool
) -> list[PanelGroup]:
    blocks = []
    for number, message in enumerate(written):
        pressed = {"edit": Pressed(f"section:{index}${number}")}
        if len(written) > 1:
            pressed["remove"] = Pressed(f"reset:{index}${number}")
        actions = button_row("messages", "entry", pressed, locale)
        line = f"{markdown.label(f'{number + 1}.')} {message}"
        first = apart and number == 0
        blocks.append(
            PanelGroup(None, "", (line,), actions=tuple(actions), apart=first)
        )
    return blocks


def _part_block(
    section: MessagesSection,
    index: int,
    name: str,
    state: Mapping[str, Any],
    locale: str,
) -> PanelGroup:
    part = dict(section.parts())[name]
    written = state.get(part.key)
    shown = markdown.value(
        str(written) if written not in EMPTY else empty_value(locale)
    )
    editing = {"edit": Pressed(f"section:{index}${name}")}
    [action] = button_row("messages", "part", editing, locale)
    named = part.label.get(locale)
    return PanelGroup(None, named, (markdown.label(named), shown), actions=(action,))


def _messages_name(section: MessagesSection, card: CardStep) -> Text:
    field = next(
        (field for field in card.fields if field.key == section.keys.value), None
    )
    return card.label_of(field) if field is not None else section.label


def _message_modal(
    section: MessagesSection,
    card: CardStep,
    index: int,
    entry: str,
    state: Mapping[str, Any],
    context: Context,
) -> Screen | None:
    locale = context.locale
    written = _written(state.get(section.keys.value or ""))
    parts = dict(section.parts())
    modal: ModalSpec = section.modal
    if entry in parts:
        field: TextField = parts[entry]
        modal = parts[entry].modal
        saved = state.get(parts[entry].key)
        saved = str(saved) if saved not in EMPTY else None
    elif entry.isdigit() and int(entry) <= len(written) and int(entry) < section.max:
        field = section.modal.input
        saved = written[int(entry)] if int(entry) < len(written) else None
    else:
        return None

    hint = field.placeholder.get(locale) if field.placeholder else None
    typed = Input(
        field.label.get(locale),
        None,
        hint or saved,
        saved,
        field.required,
        field.max_length,
        field.multiline,
        field.description.get(locale) if field.description else "",
    )
    return Screen(
        modal_title=_modal_title(section, locale, modal),
        components=(TextInputs(card.key, (typed,), slot=section.key),),
        flavour="modal",
        component="messages",
    )


def _texts_preview(
    section: ValueTextsSection,
    state: Mapping[str, Any],
    card: CardStep,
    session: FormSession,
    context: Context,
) -> Lines:
    lines = worn_lines(section, card, state, context.locale)
    if not lines:
        return ((markdown.value(empty_value(context.locale)),), None)

    return (tuple(markdown.value(line) for line in lines), None)


def _texts_buttons(
    section: ValueTextsSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Button, ...]:
    locale = context.locale
    pressed = section.pressed_label()
    label = pressed.get(locale) if pressed else text("buttons.edit.label", locale)
    values = texted_values(section, state)
    pages = _modal_pages(values)
    if len(pages) <= 1:
        opening = {"edit": Pressed(f"section:{index}", label, disabled=not values)}
        return button_row("value_texts", "card", opening, locale)

    size = DiscordLimits.MODAL_INPUTS
    places = text("texts.setup_frame.value_places", locale)
    buttons = []
    for page, chunk in enumerate(pages):
        first, last = page * size + 1, page * size + len(chunk)
        named = filled(places, {"first": first, "last": last})
        action = f"section:{index}${page}" if page else f"section:{index}"
        paged = Pressed(action, f"{label} {named}")
        buttons.append(one_button("value_texts", "card", "edit", paged))
    return tuple(buttons)


def _modal_pages(values: Sequence[str]) -> list[list[str]]:
    size = DiscordLimits.MODAL_INPUTS
    return [list(values[start : start + size]) for start in range(0, len(values), size)]


def _texts_press(
    section: ValueTextsSection,
    card: CardStep,
    index: int,
    state: Mapping[str, Any],
    context: Context,
) -> tuple[Screen | None, Changes | None]:
    screen = _texts_modal(section, card, index, "0", state, context)
    return (screen, None) if screen is not None else (None, {})


def _texts_modal(
    section: ValueTextsSection,
    card: CardStep,
    _index: int,
    entry: str,
    state: Mapping[str, Any],
    context: Context,
) -> Screen | None:
    values = texted_values(section, state)
    pages = _modal_pages(values)
    page = int(entry) if entry.isdigit() else len(pages)
    if page >= len(pages):
        return None

    locale = context.locale
    field = section.modal.input
    worn = worn_texts(section, values, chosen_texts(section, state))
    style = texts_style(card, section.texts_for())
    note = _texts_note(section, context)
    room = len(pages[page]) < DiscordLimits.MODAL_INPUTS
    described = field.description.get(locale) if field.description else ""
    hint = field.placeholder.get(locale) if field.placeholder else None
    inputs = []
    for position, value in enumerate(pages[page]):
        shown = plain_emoji(worn[value], context.server_emojis)
        named = filled(
            field.label.get(locale), {"picked": _plain(value, style, context)}
        )
        inputs.append(
            Input(
                _fitted(f"{shown} {named}".strip(), DiscordLimits.MODAL_INPUT_LABEL),
                None,
                hint,
                shown or None,
                field.required,
                field.max_length,
                field.multiline,
                note if note and not room and position == 0 else described,
            )
        )
    return Screen(
        modal_title=_modal_title(section, locale),
        description=note if room else "",
        components=(TextInputs(card.key, tuple(inputs), slot=section.key),),
        flavour="modal",
        component="value_texts",
    )


def _texts_note(section: ValueTextsSection, context: Context) -> str:
    note = section.modal.note
    usable = [emoji for emoji in context.server_emojis if emoji.usable]
    known = (
        {"server_emoji": f":{min(usable, key=lambda emoji: len(emoji.name)).name}:"}
        if usable
        else {}
    )
    written = note.get(context.locale) if note else ""
    if not written or any(name not in known for name in fact_names(written)):
        return ""

    return filled(written, known)


def _plain(value: str, style: str | None, context: Context) -> str:
    name = context.names.get(value, value)
    if style == "role":
        return f"@{name}"

    if style == "channel":
        return f"#{name}"
    return name


def _fitted(label: str, limit: int) -> str:
    if len(label.encode("utf-16-le")) // 2 <= limit:
        return label

    cut = label
    while len(f"{cut}…".encode("utf-16-le")) // 2 > limit:
        cut = cut[:-1]
    return f"{cut.rstrip()}…"


def _texts_change(
    section: ValueTextsSection,
    payload: Any,
    state: Mapping[str, Any],
    _session: FormSession,
    context: Context,
) -> Changes | Refusal:
    values = texted_values(section, state)
    sent = payload if isinstance(payload, Mapping) else {}
    entry = str(sent.get("entry") or "0")
    pages = _modal_pages(values)
    page = int(entry) if entry.isdigit() and int(entry) < len(pages) else 0
    typed = tuple(str(value or "") for value in sent.get("inputs") or ())
    chosen = {
        value: worn
        for value, worn in chosen_texts(section, state).items()
        if value in values
    }
    style = texts_style(_card_of(section, context), section.texts_for())
    names = {value: format_value(value, style, context.locale) for value in values}
    field = section.modal.input
    normalize = normalizer(field.normalize.name if field.normalize else None)
    declared = section.modal.validation
    check = validator(declared.name) if declared else None
    checked = ValidationContext(
        answers=state,
        params=declared.params if declared else {},
        server_emojis=context.server_emojis,
    )

    for position, value in enumerate(pages[page] if pages else []):
        raw = typed[position].strip() if position < len(typed) else ""
        written = normalize.apply(raw) if normalize and raw else raw
        error = check.check(written, checked) if check and written else None
        if error:
            facts = {"typed": written, "picked": names[value]}
            return Refusal(error, facts, inputs=typed, warning=True)

        kept = str(check.kept(written, checked)) if check and written else written
        blank = _own_blank(section, values.index(value))
        if not kept or (blank and emoji_key(kept) == emoji_key(blank)):
            chosen.pop(value, None)
        else:
            chosen[value] = kept

    twice = _worn_twice(section, values, chosen)
    if twice is not None and section.unique is not None:
        shown = plain_emoji(chosen[twice], context.server_emojis)
        facts = {"typed": shown, "picked": names[twice]}
        return Refusal(section.unique.error, facts, inputs=typed, warning=True)

    return {section.keys.value or "": chosen or None}


def _own_blank(section: ValueTextsSection, place: int) -> str:
    blanks = section.blanks()
    return blanks[place] if place < len(blanks) else ""


def _card_of(section: ValueTextsSection, context: Context) -> CardStep | None:
    cards = [step for step in context.steps if isinstance(step, CardStep)]
    return next((card for card in cards if section in card.sections), None)


def _worn_twice(
    section: ValueTextsSection, values: Sequence[str], chosen: Mapping[str, str]
) -> str | None:
    rule = section.unique.normalize if section.unique else None
    compare = normalizer(rule.name if rule else None)
    seen: dict[str, str] = {}
    for place, value in enumerate(values):
        worn = chosen.get(value) or _own_blank(section, place)
        if not worn:
            continue
        key = compare.apply(worn) if compare else worn
        if key in seen:
            return value if value in chosen else seen[key]

        seen[key] = value
    return None


SECTION_KINDS: dict[str, SectionKind] = {
    "title_content": SectionKind(
        _title_content_modal,
        _title_content_change,
        _title_content_preview,
        _title_content_reset,
        _title_content_custom,
    ),
    "file_upload": SectionKind(
        _image_modal, _image_change, _image_preview, _image_reset, _image_custom
    ),
    "channel_select": SectionKind(_channel_picker, _picked, controls=_channel_controls),
    "user_select": SectionKind(
        press=None,
        change=_picked,
        preview=_member_preview,
        controls=_member_controls,
        portrait=True,
    ),
    "value_select": SectionKind(
        press=None,
        change=_value_change,
        preview=_option_preview,
        controls=_options_select,
    ),
    "modal_input": SectionKind(_fields_modal, _fields_change, _fields_preview),
    "multi_select": SectionKind(
        _values_picker, _values_change, _values_preview, controls=_values_select
    ),
    "selects": SectionKind(
        _selects_picker,
        _selects_change,
        _selects_preview,
        controls=_selects_controls,
    ),
    "list": SectionKind(_opened_by_the_form, _unchanged, _list_preview),
    "group": SectionKind(_opened_by_the_form, _unchanged, _group_preview),
    "design_select": SectionKind(
        _gallery, _design_change, _design_preview, controls=_options_select
    ),
    "messages": SectionKind(
        _messages_press,
        _messages_change,
        _messages_preview,
        custom=_messages_custom,
        controls=_mode_select,
        seed=_messages_seed,
        screen=_messages_screen,
        entry=_message_modal,
    ),
    "value_texts": SectionKind(
        _texts_press,
        _texts_change,
        _texts_preview,
        entry=_texts_modal,
        buttons=_texts_buttons,
    ),
}
