"""The answers as a list of titled values: the review, the panel, the document.

Nothing here is stored. Titles, labels and styles come from the definition at
the moment of rendering, so a session holds machine values only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import app.core.markdown as markdown
from app.constants import Emojis
from app.constants import ViewConstants as view_constants
from app.core.conditions import EMPTY, Scope, When, count_of, evaluate
from app.core.emoji import without_leading_emoji, worn_emojis
from app.core.facts import filled
from app.core.tokens import Token, resolved
from app.forms.form.components import Button, ChoiceOption, PanelGroup, PanelPart
from app.forms.form.copy import text
from app.forms.form.form_state import Answer
from app.forms.form.form_yaml import (
    OPTION_FORMAT,
    SILENT,
    CardStep,
    ContentStep,
    FormDefinition,
    ListStep,
    Option,
    PanelGroupSpec,
    Section,
    SingleChoiceStep,
    Step,
    TextStep,
    held_in_groups,
    one_line_keys,
    options_for,
    overridden_text,
    owned_keys,
    panel_group_of,
    picks_a_member,
    produced_keys,
)
from app.forms.form.looks import Pressed, button_row, one_button
from app.forms.form.responses.styles import (
    empty_value,
    format_value,
    token_text,
    worded,
)

BOOKKEEPING = (
    "_id",
    "guild_id",
    "enabled",
    "created_at",
    "updated_at",
    "schema_version",
    "state",
)


@dataclass(frozen=True)
class ResponseView:
    """One answered value the way a summary lists it."""

    key: str
    title: str
    value: Any
    style: str | None = None
    hidden: bool = False
    raw: Any = None

    @property
    def machine_value(self) -> Any:
        """The value a document stores: the raw one when a label was shown."""
        return self.value if self.raw is None else self.raw

    def as_item_entry(self) -> dict[str, Any]:
        """The shape one field takes inside a stored composition item."""
        entry: dict[str, Any] = {"value": self.value, "title": self.title}
        if self.style:
            entry["style"] = self.style
        if self.hidden:
            entry["hidden"] = True
        if self.raw is not None:
            entry["_raw_value"] = self.raw
        return entry


def unwrap(value: Any) -> Any:
    """The machine value inside a `{style, values}` or `{value}` envelope."""
    if isinstance(value, Mapping):
        if "values" in value:
            return value["values"]

        if "value" in value:
            return value.get("_raw_value", value["value"])
    return value


def listed(value: Any) -> list[Any]:
    """A stored value as a list, empty when nothing was ever chosen."""
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value] if value not in (None, "") else []


def option_label(options: Sequence[Option], value: Any, locale: str) -> str | None:
    """The label of `value` among `options`, None when it is not one."""
    for option in options:
        if str(option.value) == str(value):
            return option.label.get(locale)
    return None


def answer_text(token: Token, value: Any, steps: Sequence[Step], locale: str) -> str:
    """An answer a `${answer...}` token reads: with `:option`, the label of the option
    it holds among those its step declares, else in its format, or its fallback."""
    if token.format == OPTION_FORMAT and value not in (None, ""):
        label = option_label(options_for(steps, token.name) or (), value, locale)
        if label is not None:
            return label
    return token_text(token, value, locale)


def item_entries(
    steps: Sequence[Step], item: Mapping[str, Answer], locale: str
) -> dict[str, dict[str, Any]]:
    """A composition item as its stored dict: `{key: {value, title, ...}}`."""
    return {view.key: view.as_item_entry() for view in responses(steps, item, locale)}


def responses(
    steps: Sequence[Step], answers: Mapping[str, Answer], locale: str
) -> tuple[ResponseView, ...]:
    """Every answer of `answers` the way a summary lists it, in declaration order."""
    views: list[ResponseView] = []
    for key in _declared_order(steps, answers):
        step = _producer(steps, key)
        if step is not None:
            views.extend(_views_for(step, key, answers[key], locale))
    return tuple(views)


def _views_for(step: Step, key: str, answer: Answer, locale: str) -> list[ResponseView]:
    if isinstance(step, CardStep):
        return _card_field_view(step, key, answer, locale)

    if isinstance(step, TextStep):
        return _text_views(step, answer, locale)

    if isinstance(step, SingleChoiceStep):
        return _single_choice_views(step, answer, locale)

    if isinstance(step, ListStep):
        return _composition_views(step, answer, locale)
    return []


def _single_choice_views(
    step: SingleChoiceStep, answer: Answer, locale: str
) -> list[ResponseView]:
    title = step.title.get(locale)
    if step.format:
        style = step.value_style()
        return [ResponseView(step.key, title, answer.raw, style)]

    labels = _labels_for(step.options, answer.raw, locale)
    return [ResponseView(step.key, title, labels, raw=answer.raw)]


def _labels_for(options: Sequence[Option], raw: Any, locale: str) -> Any:
    values = raw if isinstance(raw, (list, tuple)) else [raw]
    labels = [option_label(options, value, locale) or value for value in values]
    return labels if isinstance(raw, (list, tuple)) else labels[0]


def _text_views(step: TextStep, answer: Answer, locale: str) -> list[ResponseView]:
    return [
        ResponseView(
            step.key,
            step.title.get(locale),
            answer.raw,
            step.value_style(),
        )
    ]


def _card_field_view(
    card: CardStep, key: str, answer: Answer, locale: str
) -> list[ResponseView]:
    if key == card.key:
        return []

    payload_keys, mode_keys = _card_hidden_keys(card)
    field = next((field for field in card.fields if field.key == key), None)

    if field is None:
        return []

    value, raw = answer.raw, None
    label = option_label(_card_options(card).get(key, ()), value, locale)

    if label is not None:
        value, raw = label, answer.raw
    hidden = bool(
        field.hidden
        or key in payload_keys
        or (key in mode_keys and answer.raw != "custom")
    )
    label = card.label_of(field).get(locale)
    return [ResponseView(key, label, value, card.style_of(field), hidden, raw)]


def _card_options(card: CardStep) -> dict[str, tuple[Option, ...]]:
    return {
        section.keys.value: section.choices()
        for section in card.sections
        if section.keys.value and section.choices()
    }


def _card_hidden_keys(card: CardStep) -> tuple[set[str], set[str]]:
    payload_keys: set[str] = set()
    mode_keys: set[str] = set()
    for section in card.sections:
        keys = section.keys
        if keys.mode:
            mode_keys.add(keys.mode)
            payload_keys.update(
                key for key in (keys.title, keys.description, keys.image) if key
            )
    return payload_keys, mode_keys


def _composition_views(
    step: ListStep, answer: Answer, locale: str
) -> list[ResponseView]:
    items = [item_entries(step.steps, item, locale) for item in (answer.raw or ())]
    return [ResponseView(step.key, step.title.get(locale), items, "composition")]


def _producer(steps: Sequence[Step], key: str) -> Step | None:
    for step in steps:
        if step.key == key:
            return step

        if isinstance(step, CardStep) and key in {field.key for field in step.fields}:
            return step
    return None


def _declared_order(steps: Sequence[Step], answers: Mapping[str, object]) -> list[str]:
    ordered = [key for step in steps for key in produced_keys(step) if key in answers]
    return ordered + [key for key in answers if key not in ordered]


def configured_steps(
    steps: Sequence[Step], answers: Mapping[str, Answer]
) -> tuple[str, ...]:
    """The steps a save configured, in declaration order, named by key only."""
    configured: list[str] = []
    for step in steps:
        if not isinstance(step, ContentStep):
            continue
        if any(_filled(answers.get(key)) for key in produced_keys(step)):
            configured.append(step.key)
    return tuple(configured)


def _filled(answer: Answer | None) -> bool:
    return answer is not None and answer.raw not in (None, "", [], (), {})


@dataclass(frozen=True)
class PanelRow:
    """One line of the manager panel, already localized."""

    key: str
    title: str
    value: Any
    style: str | None = None
    icon: str | None = None
    group: str | None = None
    group_title: str | None = None
    group_icon: str | None = None
    hidden: bool = False
    target: str | None = None
    per_item: bool = False
    group_declared: bool = False
    edit_label: str | None = None
    group_order: int = 0
    group_screen: bool = False
    group_collapsed: bool = False
    group_footer: str = ""
    group_plain: bool = False
    composition: ListStep | None = None
    mark: str = ""
    quoted: bool = False
    beneath: bool = False


def step_title(step: Step, locale: str, scope: Scope | None = None) -> str:
    """The step title, with its variant's title chosen for the scope."""
    overrides = step.overrides if isinstance(step, ContentStep) else ()
    return overridden_text(step.title, overrides, "title", scope).get(locale)


def icons(steps: Sequence[Step]) -> dict[str, str]:
    """Row key to the icon its own YAML declares, first hit wins."""
    found: dict[str, str] = {}

    def claim(key: str | None, icon: str | None) -> None:
        if key and icon and key not in found:
            found[key] = icon

    for step in steps:
        for key, icon in _declared_icons(step):
            claim(key, icon)
    return found


def _declared_icons(step: Step) -> list[tuple[str | None, str | None]]:
    if not isinstance(step, CardStep):
        return [(step.key, step.emoji)]

    declared: list[tuple[str | None, str | None]] = [
        (field.key, field.emoji) for field in step.fields
    ]
    for section in step.sections:
        declared += [(select.key, select.emoji) for select in section.picks()]
        declared += [(key, section.emoji) for key in owned_keys(section)]
        declared.append((section.key, section.emoji))
    return declared


def groups(
    definition: FormDefinition, locale: str, scope: Scope | None = None
) -> dict[str, dict[str, Any]]:
    """Row key to the step that owns it, or to the group its YAML declares."""
    found: dict[str, dict[str, Any]] = {}
    headings = _declared_headings(definition, locale, scope)
    held = _held(definition.steps, scope)
    for step in definition.steps:
        if not isinstance(step, ContentStep):
            continue
        title = step_title(step, locale, scope)
        group = {"group": step.key, "group_title": title, "group_icon": step.emoji}

        for key in produced_keys(step):
            declared = _declared_group(definition, step, key, headings, held)
            found.setdefault(key, declared or group)
    return found


def _held(steps: Sequence[Step], scope: Scope | None) -> dict[str, str]:
    found: dict[str, str] = {}
    for key, named, when in held_in_groups(steps):
        if scope is None or evaluate(when, scope):
            found.setdefault(key, named)
    return found


Heading = tuple[str | None, str | None, str]


def _declared_headings(
    definition: FormDefinition, locale: str, scope: Scope | None
) -> dict[str, Heading]:
    """Group key to its heading, emoji and footer label."""
    return {
        key: (
            _group_title(group, locale, scope),
            group.emoji,
            group.button.label.get(locale) if group.button else "",
        )
        for key, group in definition.groups.items()
    }


def _group_title(group: PanelGroupSpec, locale: str, scope: Scope | None) -> str | None:
    title = overridden_text(group.title, group.overrides, "title", scope)
    return title.get(locale) if title else None


def _declared_group(
    definition: FormDefinition,
    step: Step,
    key: str,
    headings: Mapping[str, Heading],
    held: Mapping[str, str],
) -> dict[str, Any] | None:
    named = held.get(key) or panel_group_of(step)
    if isinstance(step, CardStep):
        field = next((one for one in step.fields if one.key == key), None)
        named = (field.group if field else None) or named
    if named is None:
        return None

    group = definition.groups[named]
    title, emoji, footer = headings[named]
    return {
        "group": named,
        "group_title": title,
        "group_icon": emoji,
        "declared": "1",
        "order": group.order,
        "own_screen": group.opens_own_screen(),
        "collapsed": "1" if group.collapsed else "",
        "footer": footer,
        "plain": "1" if group.plain_lines else "",
    }


def image_keys(steps: Sequence[Step]) -> frozenset[str]:
    """The keys that hold a picture a card section uploads."""
    return frozenset(
        section.keys.image
        for step in steps
        if isinstance(step, CardStep)
        for section in step.sections
        if section.keys.image and not section.keys.mode
    )


def section_gates(steps: Sequence[Step]) -> dict[str, When]:
    """Row key to the rule that decides whether its card section is shown."""
    found: dict[str, When] = {}
    for step in steps:
        if not isinstance(step, CardStep):
            continue
        for section in step.sections:
            if section.when is None:
                continue
            for key in owned_keys(section):
                found.setdefault(key, section.when)
    return found


def part_targets(steps: Sequence[Step]) -> dict[str, str]:
    """Row key to the `step/part` an Edit beside it opens, when it has its own."""
    found: dict[str, str] = {}
    held = {key for key, _named, _when in held_in_groups(steps)}
    for step in steps:
        if isinstance(step, CardStep):
            for section in step.sections:
                for key in owned_keys(section):
                    if step.edit == "field" or key in held or _own_group(step, key):
                        found.setdefault(key, f"{step.key}/{section.key}")
    return found


def _own_group(step: Step, key: str) -> bool:
    """True when a card field is listed under a group its card does not own."""
    if not isinstance(step, CardStep):
        return False

    field = next((one for one in step.fields if one.key == key), None)
    return field is not None and field.group is not None


def typed_lines(
    section: Section, values: Mapping[str, Any], locale: str
) -> tuple[str, ...]:
    """The lines of a section whose modal types several texts at once, as its card
    draws them, each quoted by its label in the modal's order (its value even while
    empty, the others once typed), then a line saying a picture is attached."""
    key = section.keys.value or ""
    labels = {field.key: field.label.get(locale) for field in section.inputs()}
    lines = [
        _typed_value(labels[field], values.get(key), section, locale)
        if field == key
        else markdown.labelled_value(labels[field], str(values.get(field)))
        for field in labels
        if field == key or (field and values.get(field) not in EMPTY)
    ]
    if key not in labels:
        lines.append(_typed_value("", values.get(key), section, locale))
    if section.checked_uploads() and values.get(section.keys.image or ""):
        attached = text("texts.file_attached", locale)
        lines.append(
            markdown.labelled_value(text("texts.file_upload", locale), attached)
        )
    return tuple(lines)


def _typed_value(label: str, value: Any, section: Section, locale: str) -> str:
    style = section.value_style()
    if value in EMPTY:
        shown = empty_value(locale)
    else:
        shown = str(format_value(value, style, locale) if style else value).strip()
    if markdown.opens("messages", shown):
        return shown

    return markdown.value(f"{markdown.label(f'{label}:')} {shown}" if label else shown)


def texted_values(section: Section, values: Mapping[str, Any]) -> list[str]:
    """The values a section gives each a text of, as its `of` key holds them."""
    return [str(value) for value in listed(values.get(section.texts_for()))]


def chosen_texts(section: Section, values: Mapping[str, Any]) -> dict[str, str]:
    """The text chosen for each value of a section of texts per value, by value."""
    saved = values.get(section.keys.value or "")
    if not isinstance(saved, Mapping):
        return {}

    return {str(value): str(typed) for value, typed in saved.items() if typed}


def worn_texts(
    section: Section, values: Sequence[str], chosen: Mapping[str, str]
) -> dict[str, str]:
    """The text each value wears: the one chosen for it, else its blank by place, a
    blank never worn twice."""
    blanks = section.blanks()
    if blanks:
        return worn_emojis(values, chosen, blanks)
    return {value: chosen.get(value, "") for value in values}


def texts_style(card: CardStep | None, key: str) -> str | None:
    """The format the values of `key` read in on `card`: the one of its select."""
    for section in card.sections if card else ():
        for select in section.picks():
            if select.key == key:
                return select.value_style()
        if section.keys.value == key:
            return section.value_style()
    return None


def worn_lines(
    section: Section, card: CardStep | None, values: Mapping[str, Any], locale: str
) -> tuple[str, ...]:
    """Each value of a section of texts per value after the text it wears, as the
    card, the review and the panel read it."""
    picked = texted_values(section, values)
    worn = worn_texts(section, picked, chosen_texts(section, values))
    style = texts_style(card, section.texts_for())
    return tuple(
        f"{worn[value]} {format_value(value, style, locale)}".strip()
        for value in picked
    )


def titled_items(
    composition: ListStep, items: Sequence[Any], locale: str
) -> list[dict[str, Any]]:
    """Stored items with each entry titled, iconed and styled as the form declares,
    an entry whose card section the item's own answers hide marked hidden, a line
    typed in a modal of one input marked quoted, the texts one modal types together
    read as the card draws them, with the other settings a card group holds beside
    them read inside their block, as the group draws them, and a message chosen to
    send none read as Nenhuma."""
    titles: dict[str, str] = {}
    item_icons = icons(composition.steps)
    styles = {
        key: style for key, (_, style) in _nested(composition.steps, locale).items()
    }
    gates = section_gates(composition.steps)
    typed, nothing = _typed_together(composition.steps), _sent_none(composition.steps)
    texted = _texted(composition.steps)
    grouped = _grouped_with_typed(composition.steps)
    one_line = one_line_keys(composition.steps)
    for step in composition.steps:
        if isinstance(step, CardStep):
            titles.update(
                {field.key: step.label_of(field).get(locale) for field in step.fields}
            )
        if step.type not in SILENT:
            titles.setdefault(step.key, step.title.get(locale))
            styles.setdefault(step.key, _step_style(step))
    declared = _item_order(composition.steps)
    rows = []
    for item in items:
        row: dict[str, Any] = {}
        raw = {key: unwrap(entry) for key, entry in dict(item).items()}
        answered = Scope(raw)
        sent_none = {key for key, mode in nothing.items() if raw.get(mode) == "none"}
        blank = {key: {"value": None} for key in [*sent_none, *texted]}
        entries = {**blank, **dict(item)}
        for key, entry in _in_order(entries, declared):
            if key in BOOKKEEPING:
                continue
            if isinstance(entry, Mapping):
                row[key] = {
                    **entry,
                    "title": titles.get(key) or entry.get("title") or key,
                    "icon": item_icons.get(key),
                    "style": styles.get(key) or entry.get("style"),
                }
            else:
                row[key] = {
                    "value": entry,
                    "title": titles.get(key) or key,
                    "icon": item_icons.get(key),
                }
            if key in gates and not evaluate(gates[key], answered):
                row[key]["hidden"] = True
            if key in one_line:
                row[key]["quoted"] = True
        drawn = _as_drawn(row, raw, typed, sent_none, locale)
        drawn = _worn_read(drawn, raw, texted, locale)
        rows.append(_held_beside(drawn, raw, grouped, gates, locale))
    return rows


def _sent_none(steps: Sequence[Step]) -> dict[str, str]:
    return {
        section.keys.value or "": section.keys.mode or ""
        for step in steps
        if isinstance(step, CardStep)
        for section in step.sections
        if "none" in section.modes()
    }


def _texted(steps: Sequence[Step]) -> dict[str, tuple[Section, CardStep]]:
    return {
        section.keys.value or "": (section, step)
        for step in steps
        if isinstance(step, CardStep)
        for section in step.sections
        if section.texts_for()
    }


def _typed_together(steps: Sequence[Step]) -> dict[str, Section]:
    found: dict[str, Section] = {}
    for step in steps:
        if not isinstance(step, CardStep):
            continue
        shown = [field.key for field in step.fields if not field.hidden]
        for section in step.sections:
            typed = {field.key for field in section.typed_at_once()}
            lead = next((key for key in shown if key in typed), None)
            if lead is not None:
                found[lead] = section
    return found


def _grouped_with_typed(steps: Sequence[Step]) -> dict[str, tuple[Section, ...]]:
    found: dict[str, tuple[Section, ...]] = {}
    for lead, section in _typed_together(steps).items():
        for step in steps:
            if not isinstance(step, CardStep):
                continue
            sections = {held.key: held for held in step.sections}
            for group in step.sections:
                if section.key in group.holds():
                    found[lead] = tuple(
                        sections[key]
                        for key in group.holds()
                        if key in sections and key != section.key
                    )
    return found


def _step_style(step: Step) -> str | None:
    if isinstance(step, (TextStep, SingleChoiceStep)):
        return step.value_style()
    return None


def _nested(steps: Sequence[Step], locale: str) -> dict[str, tuple[str, str | None]]:
    nested: dict[str, tuple[str, str | None]] = {}
    for step in steps:
        if isinstance(step, CardStep):
            for field in step.fields:
                nested[field.key] = (
                    step.label_of(field).get(locale),
                    step.style_of(field),
                )
    return nested


def _held_beside(
    row: dict[str, Any],
    raw: Mapping[str, Any],
    grouped: Mapping[str, tuple[Section, ...]],
    gates: Mapping[str, When],
    locale: str,
) -> dict[str, Any]:
    answered = Scope(raw)
    for lead, sections in grouped.items():
        if lead not in row:
            continue
        lines = [str(row[lead]["value"])]
        for section in sections:
            shown = all(
                evaluate(gates[key], answered)
                for key in section.keys.written()
                if key in gates
            )
            line = _held_line(section, raw, locale) if shown else None
            lines += [line] if line else []
            for key in section.keys.written():
                if key in row:
                    row[key] = {**row[key], "hidden": True}
        row[lead] = {**row[lead], "value": "\n".join(lines)}
    return row


def _held_line(section: Section, raw: Mapping[str, Any], locale: str) -> str | None:
    key = section.keys.value or section.keys.image or ""
    value = raw.get(key)
    if value in EMPTY:
        return None

    if section.choices():
        named = option_label(section.choices(), value, locale) or str(value)
        shown = without_leading_emoji(named)
    elif section.keys.image and not section.keys.value:
        shown = text("texts.file_attached", locale)
    else:
        shown = str(value)
    return markdown.labelled_value(section.label.get(locale), shown)


def _worn_read(
    row: dict[str, Any],
    raw: Mapping[str, Any],
    texted: Mapping[str, tuple[Section, CardStep]],
    locale: str,
) -> dict[str, Any]:
    for key, (section, card) in texted.items():
        lines = list(worn_lines(section, card, raw, locale))
        row[key] = {**row[key], "value": lines, "style": "quote"}
    return row


def _as_drawn(
    row: dict[str, Any],
    raw: Mapping[str, Any],
    typed: Mapping[str, Section],
    sent_none: set[str],
    locale: str,
) -> dict[str, Any]:
    for key, section in typed.items():
        if key in row:
            lines = "\n".join(typed_lines(section, raw, locale))
            row[key] = {**row[key], "value": lines, "style": None}
    for key in sent_none & set(row):
        row[key] = _none_read(row[key], locale)
    return row


def _none_read(entry: Mapping[str, Any], locale: str) -> dict[str, Any]:
    shown = {key: value for key, value in entry.items() if key != "_raw_value"}
    return {**shown, "value": text("texts.badges.none", locale), "style": None}


def _item_order(steps: Sequence[Step]) -> list[str]:
    order: list[str] = []
    for step in steps:
        order += [key for key in produced_keys(step) if key not in order]
    return order


def _in_order(
    item: Mapping[str, Any], declared: Sequence[str]
) -> list[tuple[str, Any]]:
    known = [(key, item[key]) for key in declared if key in item]
    return known + [(key, entry) for key, entry in item.items() if key not in declared]


def item_name(
    composition: ListStep,
    item: Mapping[str, Any],
    index: int,
    locale: str,
    styled: bool = False,
) -> str:
    """What an admin knows a stored item by: its name, or its place in the list."""
    key = composition.items.unique_key()
    entry = item.get(key) if key else None
    value = entry.get("value") if isinstance(entry, Mapping) else entry
    if value in (None, ""):
        return f"{composition.title.get(locale)} #{index + 1}"

    style = entry.get("style") if isinstance(entry, Mapping) else None
    if not styled:
        return worded(value, style, locale)

    if composition.items.name is not None:
        name = composition.items.name.get(locale)
        return _named(name, item, composition.steps, locale)
    return str(format_value(value, style, locale)).strip()


def _named(
    name: str, item: Mapping[str, Any], steps: Sequence[Step], locale: str
) -> str:
    def raw(key: str) -> Any:
        entry = item.get(key)
        if isinstance(entry, Mapping):
            return entry.get("_raw_value", entry.get("value"))
        return entry

    def value(token: Token) -> str | None:
        if token.kind == "answer":
            return answer_text(token, raw(token.name), steps, locale)

        if token.kind == "plural":
            return token.many if count_of(raw(token.name)) > 1 else token.one
        return None

    return resolved(name, value).strip()


def kept_items(composition: ListStep) -> int:
    """How many items a removal must leave: one when the feature needs a list."""
    return composition.items.min


def panel_rows(
    definition: FormDefinition,
    document: Mapping[str, Any],
    locale: str,
) -> tuple[PanelRow, ...]:
    """The saved settings as panel rows, in the order the definition declares them,
    the order the card and the review draw them in, whatever order they were saved
    in."""
    steps = definition.steps
    values = {key: unwrap(value) for key, value in document.items()}
    titles = _step_titles(steps, locale, Scope(values))
    nested = _nested(steps, locale)
    labels = _labels(steps, locale)
    icon_by_key = {**icons(steps), **_drawing_icons(steps, Scope(values))}
    targets, edit_labels = part_targets(steps), _edit_labels(steps, locale)
    gates = section_gates(steps)
    pictures = image_keys(steps)
    hidden = {
        field.key
        for step in steps
        if isinstance(step, CardStep)
        for field in step.fields
        if field.hidden
    }
    group_by_key = groups(definition, locale, Scope(values))
    nothing = _sent_none(steps)
    texted = _texted(steps)
    one_line = one_line_keys(steps)
    rows: list[PanelRow] = []

    for key in _declared_order(steps, document):
        value = document[key]
        sends_none = key in nothing and values.get(nothing[key]) == "none"
        if sends_none:
            value = text("texts.badges.none", locale)
        title = titles.get(key) or (nested[key][0] if key in nested else None)
        if not title:
            continue
        step = next((step for step in steps if step.key == key), None)
        if (
            isinstance(step, ContentStep)
            and not evaluate(step.when, Scope(values))
            and not _has_value(value)
        ):
            continue
        if key in gates and not evaluate(gates[key], Scope(values)):
            continue
        if key in labels and isinstance(value, str):
            value = labels[key].get(value, value)
        style = nested[key][1] if key in nested and not sends_none else None
        if key in texted:
            section, card = texted[key]
            value = list(worn_lines(section, card, values, locale))
            style = "quote"
        if key in pictures:
            style = "image"
        per_item = False
        listing = None
        group = group_by_key.get(key, {})
        if isinstance(value, Mapping) and value.get("style") == "composition":
            listing = definition.composition
            items = value.get("values") or []
            value = titled_items(listing, items, locale) if listing else items
            style = "composition"
            per_item = bool(listing and listing.edit == "item")
        owner = _producer(steps, key)
        declared = owner.key if owner and group.get("declared") else None
        rows.append(
            PanelRow(
                key=key,
                title=title,
                value=value,
                style=style,
                icon=icon_by_key.get(key),
                group=group.get("group"),
                group_title=group.get("group_title"),
                group_icon=group.get("group_icon"),
                hidden=key in hidden,
                target=targets.get(key) or declared,
                per_item=per_item,
                group_declared=bool(group.get("declared")),
                edit_label=edit_labels.get(key),
                group_order=int(group.get("order") or 0),
                group_screen=bool(group.get("own_screen")),
                group_collapsed=bool(group.get("collapsed")),
                group_footer=str(group.get("footer") or ""),
                group_plain=bool(group.get("plain")),
                composition=listing,
                quoted=key in one_line and not sends_none,
            )
        )
    return tuple(rows)


def _has_value(value: Any) -> bool:
    """A setting with something saved in it, envelope or not."""
    return unwrap(value) not in EMPTY


def _edit_labels(steps: Sequence[Step], locale: str) -> dict[str, str]:
    """Row key to the label of the button that edits it, when it declares one."""
    found: dict[str, str] = {}
    for step in steps:
        if isinstance(step, CardStep):
            for field in step.fields:
                if field.button is not None:
                    found.setdefault(field.key, field.button.label.get(locale))
    return found


def _drawing_icons(steps: Sequence[Step], scope: Scope) -> dict[str, str]:
    found: dict[str, str] = {}
    for step in steps:
        if not isinstance(step, CardStep):
            continue
        for section in step.sections:
            drawn = section.adds_to()
            if drawn and section.emoji and evaluate(section.when, scope):
                found.setdefault(drawn, section.emoji)
    return found


def _labels(steps: Sequence[Step], locale: str) -> dict[str, dict[str, str]]:
    labels: dict[str, dict[str, str]] = {}
    for step in steps:
        if isinstance(step, CardStep):
            for section in step.sections:
                if section.keys.value and section.choices():
                    labels[section.keys.value] = {
                        str(option.value): option.label.get(locale)
                        for option in section.choices()
                    }
    return labels


def _step_titles(
    steps: Sequence[Step], locale: str, scope: Scope | None = None
) -> dict[str, str]:
    """Step key to title for every step the edit picker lists."""
    return {
        step.key: step_title(step, locale, scope)
        for step in steps
        if isinstance(step, ContentStep)
    }


def placed(
    rows: Sequence[PanelRow], definition: FormDefinition, locale: str
) -> tuple[PanelRow, ...]:
    """Rows a feature built, in the order the definition declares their keys, given
    the icon and group of the step owning their key."""
    icon_by_key = icons(definition.steps)
    group_by_key = groups(definition, locale)
    declared = _declared_order(definition.steps, {row.key: None for row in rows})
    result = []
    for row in sorted(rows, key=lambda row: declared.index(row.key)):
        group = group_by_key.get(row.key, {}) if row.key else {}
        if row.group is not None or not group:
            result.append(row)
            continue
        result.append(
            replace(
                row,
                icon=row.icon or icon_by_key.get(row.key),
                group=group.get("group"),
                group_title=group.get("group_title"),
                group_icon=group.get("group_icon"),
                group_order=int(group.get("order") or 0),
                group_screen=bool(group.get("own_screen")),
                group_collapsed=bool(group.get("collapsed")),
                group_footer=str(group.get("footer") or ""),
                group_declared=bool(group.get("declared")),
                group_plain=bool(group.get("plain")),
            )
        )
    return tuple(result)


def labelled(title: str, value: str, separator: str = " ", mark: str = "") -> str:
    """`Title: value`, without doubling punctuation after a question mark, and with
    `mark` after the bold title, `Title (optional): value`."""
    punctuation = "" if title.rstrip().endswith(("?", ":")) else ":"
    if mark:
        return f"{markdown.label(title)}{mark}{punctuation}{separator}{value}"

    return f"{markdown.label(f'{title}{punctuation}')}{separator}{value}"


def valued(icon: str, title: str, value: str, mark: str = "") -> str:
    """`<icon> **Title:** value` on one line, or the title over a value that spans
    lines: `**Title:**` over a list, the bare bold title over a quote or a code
    block (a message text); a bare bold title when there is no value, and no icon
    when `icon` is empty; `mark` follows the bold title."""
    head = f"{icon} " if icon else ""
    if not value:
        return f"{head}{markdown.label(title)}{mark}"

    if not markdown.spans_lines(value):
        return f"{head}{labelled(title, value, mark=mark)}"

    if markdown.lists(value):
        return f"{head}{labelled(title, value, chr(10), mark)}"

    marked = markdown.opens("value", value) or markdown.opens("messages", value)
    shown = value if marked else markdown.value(value)
    return f"{head}{markdown.label(title)}{mark}\n{shown}"


def row_picture(row: PanelRow) -> str:
    """The picture a row of an uploaded image shows in place of its link, or nothing
    for any other row and for an image not sent yet."""
    value = unwrap(row.value)
    return value if row.style == "image" and isinstance(value, str) else ""


def row_line(row: PanelRow, value: str, is_block: bool) -> str:
    """A panel row led by its icon, `**Title:** value` or its title over a value that
    spans lines (`valued`), the bare bold title of a row whose picture is drawn under
    it, and, in a group of plain lines, the same with no icon."""
    if row.group_plain:
        if row.quoted or (is_block and row.style == "quote"):
            return f"{markdown.label(row.title)}{row.mark}\n{value}"

        line = labelled(row.title, value, chr(10) if is_block else " ", row.mark)
        return markdown.value_line(line) if row.beneath and not is_block else line

    icon = row.icon or Emojis.FRISBEE_EMOJI
    if row_picture(row):
        return f"{icon} {markdown.label(row.title)}{row.mark}"

    return valued(icon, row.title, value, row.mark)


def item_lines(item: Mapping[str, Any], locale: str) -> list[str]:
    """One line per shown entry of a stored list item, with no icon: an item is one
    of several blocks alike, whose only emoji is its heading's; an option's label
    reads without its emoji, what the admin typed reads as typed, a line typed in a
    modal of one input quoted under its label."""
    lines = []
    for entry in item.values():
        if not isinstance(entry, Mapping) or entry.get("hidden"):
            continue
        value = str(
            format_value(entry.get("value"), entry.get("style"), locale)
            or empty_value(locale)
        ).strip()
        if entry.get("quoted") and not markdown.spans_lines(value):
            value = markdown.value(value)
        labelled = "_raw_value" in entry and not markdown.spans_lines(value)
        shown = without_leading_emoji(value) if labelled else value
        lines.append(valued("", entry.get("title") or "", shown))
    return lines


def list_adding(composition: ListStep, count: int, action: str, locale: str) -> Pressed:
    """A list's Add as pressed, off once the list holds its most items."""
    full = count >= composition.items.max
    described = text("buttons.add.description", locale)
    return Pressed(action, disabled=full, description=described)


def list_adder(composition: ListStep, count: int, action: str, locale: str) -> Button:
    """Add beside a list's title, off once the list holds its most items."""
    pressed = {"add": list_adding(composition, count, action, locale)}
    [adder] = button_row("list", "title", pressed, locale)
    return adder


def list_bullets(
    composition: ListStep, items: Sequence[Mapping[str, Any]], locale: str
) -> tuple[str, ...]:
    """The items of a list as bullets of their names."""
    return tuple(
        markdown.list_item(item_name(composition, item, index, locale, styled=True))
        for index, item in enumerate(items)
    )


def list_remover(composition: ListStep, count: int, locale: str) -> tuple[Button, ...]:
    """The red Remove under a list, while it holds more items than it must keep."""
    if count <= kept_items(composition):
        return ()

    described = text("buttons.remove.description", locale)
    pressed = {"remove": Pressed(f"remove:{composition.key}", description=described)}
    return button_row("list", "under", pressed, locale)


def list_count(composition: ListStep, count: int, locale: str) -> str:
    """What a list reads beside its title: its counter, or the empty value."""
    if not count:
        return empty_value(locale)

    if composition.counter is None:
        return ""

    limit = composition.items.max
    return filled(composition.counter.get(locale), {"count": count, "max": limit})


def list_head(
    row: PanelRow, composition: ListStep, locale: str, titled: bool = True
) -> PanelPart:
    """The title of a list with its count beside it, or the count alone, and Add,
    off once full."""
    count = len(row.value or [])
    add = list_adder(composition, count, f"add:{row.key}", locale)
    counted = list_count(composition, count, locale)
    line = _list_title(row, counted) if titled else counted or str(count)
    return PanelPart(row.key, (line,), add)


def _list_title(row: PanelRow, value: str = "") -> str:
    icon = "" if row.group_plain else row.icon or Emojis.FRISBEE_EMOJI
    return valued(icon, row.title, value, row.mark)


def item_heading(composition: ListStep, index: int, locale: str) -> str:
    """The heading of one item's block: the name of one item, its first step's
    title, and the item's number."""
    return markdown.block_heading(
        f"{step_title(composition.steps[0], locale)} #{index + 1}"
    )


def item_actions(
    composition: ListStep, target: str, locale: str, removed: bool = False
) -> tuple[Button, ...]:
    """The buttons beside one item: Edit, Preview when its card previews, and the red
    Remove when `removed`."""
    pressed = {"edit": Pressed(f"edit:{target}")}
    if _previews_items(composition):
        pressed["preview"] = Pressed(f"aside:preview:{target}")
    if removed:
        pressed["remove"] = Pressed(f"remove_this:{target}")
    return button_row("list", "item", pressed, locale)


def _previews_items(composition: ListStep) -> bool:
    return any(
        isinstance(step, CardStep) and step.previewed() for step in composition.steps
    )


def item_groups(
    row: PanelRow,
    locale: str,
    managed: bool,
    limit: int | None = None,
    headed: bool = True,
    titled: bool = True,
    removes_each: bool = False,
    named: bool = False,
) -> list[PanelGroup]:
    """A list's title and count beside Add, then one block per item (the first
    `limit`), each its entries or, `named`, the one line its name reads, then Remove:
    on the panel beside each item of a list that removes by item, or with
    `removes_each` while it holds more than it must keep, and under the items
    otherwise. Under a screen of the same title, the list's subtitle with its count
    sits beside Add, over the items or the empty value."""
    composition = row.composition
    assert composition is not None
    items = list(row.value or [])
    shown = items[:limit]
    adder = list_adder(composition, len(items), f"add:{row.key}", locale)
    if not titled:
        subtitle = list_subtitle(composition, row.title, len(items), locale)
        blocks = [PanelGroup(None, "", (subtitle,), button=adder)]
        if not items:
            blocks.append(PanelGroup(None, "", (empty_value(locale),), joined=True))
    else:
        head = list_head(row, composition, locale, titled)
        blocks = [PanelGroup(None, "", (), (head,))]
    each = managed and (
        composition.remove == "item"
        or (removes_each and len(items) > kept_items(composition))
    )

    for index, item in enumerate(shown):
        target = f"{row.key}${index}"
        heading = item_heading(composition, index, locale) if headed else ""
        lines = (
            [item_name(composition, item, index, locale, styled=True)]
            if named
            else item_lines(item, locale)
        )
        blocks.append(
            PanelGroup(
                None,
                heading,
                (heading, *lines) if headed else tuple(lines),
                actions=item_actions(composition, target, locale, each),
                keys=(target,),
            )
        )
    if len(items) > len(shown):
        hidden = str(len(items) - len(shown))
        more = filled(text("texts.and_more", locale), {"count": hidden})
        blocks.append(PanelGroup(None, "", (more,)))

    remover = () if each else list_remover(composition, len(items), locale)
    if remover:
        blocks.append(PanelGroup(None, "", (), actions=remover))
    return blocks


def list_subtitle(composition: ListStep, title: str, count: int, locale: str) -> str:
    """The subtitle over a list's items on a screen titled like the list: what its
    items are called (`items.label`, else `title`) with its counter in brackets,
    "**Cargos (1 de 5)**", "**Cargos (0 de 5)**" while it is empty."""
    named = composition.items.label
    counter = composition.counter
    values = {"count": count, "max": composition.items.max}
    held = filled(counter.get(locale), values) if counter is not None else str(count)
    return markdown.label(counted(named.get(locale) if named else title, held))


def counted(title: str, count: str) -> str:
    """`title` with `count` beside it in brackets, or `title` alone."""
    return f"{title} ({count})" if count else title


def group_list(
    row: PanelRow, locale: str, title: str, collapsed: bool
) -> list[PanelGroup]:
    """A list on a group's own screen titled `title`, the same on a setup and a panel:
    every item by its name, the words the card, the review and the panel list it in,
    each with its own red Remove, on a `collapsed` group's, the first few otherwise."""
    return item_groups(
        row,
        locale,
        True,
        limit=None if collapsed else view_constants.GROUP_ITEMS_SHOWN,
        headed=False,
        titled=row.title != title,
        removes_each=collapsed,
        named=collapsed,
    )


def row_value(row: PanelRow, locale: str) -> tuple[str, bool]:
    """(text, is_block); a value is a block only when it is a list of items; a line
    typed in a modal of one input reads quoted."""
    values, style = row.value, row.style
    if isinstance(values, Mapping):
        style = style or values.get("style")
        values = values.get("values", "-")
    empty = empty_value(locale)
    if isinstance(values, (list, tuple)) and not values and style != "composition":
        return empty, False

    if style == "composition":
        lines = _composition_lines(values or [], locale)
        if not lines:
            return empty, False
        return "\n".join(lines), True

    if isinstance(values, (list, tuple)) and style in (
        "bullet",
        "numbered",
        "code",
        "quote",
    ):
        listed = style if style in ("code", "quote") else "bullet"
        return format_value(list(values), listed, locale).lstrip("\n"), True

    if isinstance(values, (list, tuple)) and style == "code-block":
        return format_value(list(values), style, locale).lstrip("\n"), True

    formatted = str(format_value(values, style, locale) or empty)
    if formatted.startswith("\n"):
        return formatted.lstrip("\n"), True

    if row.quoted:
        return markdown.value(formatted), False

    return without_leading_emoji(formatted), False


def _composition_lines(values: Sequence[Mapping[str, Any]], locale: str) -> list[str]:
    limit = view_constants.COMPOSITION_PREVIEW_LIMIT
    lines = []

    for index, item in enumerate(values[:limit], start=1):
        lines.append(markdown.label(f"#{index}"))
        lines += item_lines(item, locale)
    if len(values) > limit:
        more = filled(text("texts.and_more", locale), {"count": len(values) - limit})
        lines.append(more)
    return lines


Bucket = tuple[str | None, str | None, list[PanelRow]]


Drawn = list[tuple[PanelRow, str, bool]]


def repeats_its_title(row: PanelRow, title: str | None) -> bool:
    """True for a list whose own title is the group's `title`."""
    return row.composition is not None and _same_text(title or "", row.title)


def _same_text(first: str, second: str) -> bool:
    def normalize(value: str) -> str:
        return without_leading_emoji(value or "").strip().casefold()

    return bool(normalize(first)) and normalize(first) == normalize(second)


def led_by_its_list(rows: Sequence[PanelRow], title: str | None) -> list[PanelRow]:
    """`rows` with the list that repeats the group's `title` first, which then reads
    as the group's heading, the rows under it with no emoji of their own, quoted as
    the card quotes a group's settings."""
    own = [row for row in rows if repeats_its_title(row, title)]
    rest = [row for row in rows if row not in own]
    if own:
        rest = [replace(row, group_plain=True, beneath=True) for row in rest]
    return [*own, *rest]


Laid = tuple[list[str], dict[str, PanelPart], str]


def panel_groups(
    rows: Sequence[PanelRow],
    panel_title: str,
    locale: str,
    empty_lists: frozenset[str] = frozenset(),
    managed: bool = False,
) -> tuple[PanelGroup, ...]:
    """Rows bucketed by the step that owns them, an empty list's rows with no Edit."""
    result: list[PanelGroup] = []
    for key, title, members in _buckets(rows):
        if len(members) == 1 and members[0].per_item:
            result.extend(item_groups(members[0], locale, managed))
            continue
        result.append(_bucket(key, title, members, panel_title, locale, empty_lists))
    return tuple(result)


def _bucket(
    key: str | None,
    title: str | None,
    members: list[PanelRow],
    panel_title: str,
    locale: str,
    empty_lists: frozenset[str],
) -> PanelGroup:
    members = led_by_its_list(members, title)
    keys = tuple(row.key for row in members)
    drawn = [(row, *row_value(row, locale)) for row in members]
    if _empty_list(members) or members[0].group_declared or set(keys) <= empty_lists:
        key = None
    heading = _heading(title, drawn, panel_title)
    lines, parts, media = _laid_out(drawn, title, heading, locale)
    lists = any(part.target in keys and not part.edits for part in parts.values())

    if not lists and _one_edit(members, lines, heading, parts):
        part = next(iter(parts.values()))
        lines += part.lines
        media = media or part.media
        return PanelGroup(part.target, heading, tuple(lines), keys=keys, media=media)

    if members[0].group_screen:
        screen = f"group:{members[0].group}"
        if not lists:
            return PanelGroup(screen, heading, tuple(lines), keys=keys, media=media)

        if not lines:
            first, *rest = parts.values()
            own = _opening_its_group(first, screen)
            return PanelGroup(None, heading, (), (own, *rest), keys=keys)

        own = PanelPart(screen, tuple(lines), media=media)
        return PanelGroup(None, heading, (), (own, *parts.values()), keys=keys)

    if lists and key and any(line != heading for line in lines):
        parts = {key: PanelPart(key, tuple(lines), media=media), **parts}
        lines, media = [], ""
    if lists:
        key = None
    shown = tuple(parts.values())
    return PanelGroup(key, heading, tuple(lines), shown, keys=keys, media=media)


def _empty_list(members: Sequence[PanelRow]) -> bool:
    """A list block with no item has nothing its Edit could open."""
    return len(members) == 1 and _empty_composition(members[0])


def _empty_composition(row: PanelRow) -> bool:
    """A list with no item has nothing its Edit could open."""
    return row.style == "composition" and not row.value


def _heading(title: str | None, drawn: Drawn, panel_title: str) -> str:
    first = drawn[0][0]
    led = first.composition is not None and _same_text(title or "", first.title)
    several = len(drawn) > 1 or any(is_block for _, _, is_block in drawn)
    if several and not led and title and not _same_text(title, panel_title):
        return markdown.block_heading(title)
    return ""


def _laid_out(drawn: Drawn, title: str | None, heading: str, locale: str) -> Laid:
    lines = [heading] if heading else []
    parts: dict[str, PanelPart] = {}
    media = ""
    apart = bool(drawn[0][0].group_screen)
    targets = [row.target for row, _, _ in drawn]
    for row, value, is_block in drawn:
        picture = row_picture(row)
        if row.composition is not None and apart and row.group_collapsed:
            lines.append(_list_line(row, row.composition, locale))
            continue
        if row.composition is not None:
            parts[f"list:{row.key}"] = _list_part(row, row.composition, locale)
            continue
        if heading and len(drawn) == 1 and row.title == title:
            media = media or picture
            lines += [] if picture else [value]
            continue
        line = row_line(row, value, is_block)
        if apart or _placed_alone(row):
            lines.append(line)
            media = media or picture
        elif is_block and _listed(row) and targets.count(row.target) == 1:
            parts[row.target or row.key] = _field_list(row, value, locale)
        else:
            _add_part(parts, row, line, locale, picture)
    return lines, parts, media


def _listed(row: PanelRow) -> bool:
    return _holds_values(row) and bool(unwrap(row.value))


def _holds_values(row: PanelRow) -> bool:
    value = unwrap(row.value)
    return isinstance(value, (list, tuple)) and row.style in (
        "bullet",
        "numbered",
        "code",
    )


def _add_part(
    parts: dict[str, PanelPart],
    row: PanelRow,
    line: str,
    locale: str,
    picture: str = "",
) -> None:
    target = row.target or ""
    found = parts.get(target)
    if found is not None:
        media = found.media or picture
        parts[target] = replace(found, lines=(*found.lines, line), media=media)
        return

    beside = _labelled_edit(target, row.edit_label, locale)
    parts[target] = PanelPart(target, (line,), beside, media=picture)


def _labelled_edit(target: str, label: str | None, locale: str) -> Button | None:
    if label is None:
        return None

    adds = label == text("buttons.add.label", locale)
    pressed = Pressed(f"edit:{target}", label)
    return one_button("panel", "block", "add" if adds else "edit", pressed)


def _placed_alone(row: PanelRow) -> bool:
    """True when the row is a plain line, with no button of its own beside it."""
    return not row.target


def _field_list(row: PanelRow, value: str, locale: str) -> PanelPart:
    body = tuple(line for line in value.split("\n") if line)
    target = row.target or row.key
    beside = _labelled_edit(target, row.edit_label, locale)
    return PanelPart(target, (_list_title(row),), beside, body)


def _list_part(row: PanelRow, composition: ListStep, locale: str) -> PanelPart:
    items = list(row.value or [])
    head = list_head(row, composition, locale)
    return replace(
        head,
        body=list_bullets(composition, items, locale),
        actions=list_remover(composition, len(items), locale),
    )


def _list_line(row: PanelRow, composition: ListStep, locale: str) -> str:
    items = list(row.value or [])
    if not items:
        return _list_title(row, empty_value(locale))

    return _list_title(row, "\n".join(list_bullets(composition, items, locale)))


def _one_edit(
    members: list[PanelRow],
    lines: list[str],
    heading: str,
    parts: dict[str, PanelPart],
) -> bool:
    if not members[0].group_declared or members[0].group_screen or len(parts) != 1:
        return False

    part = next(iter(parts.values()))
    plain = part.beside is None and "/" not in part.target
    return plain and all(line == heading for line in lines)


def _opening_its_group(part: PanelPart, screen: str) -> PanelPart:
    own = () if part.beside is None or part.edits else (part.beside,)
    actions = (*own, *part.actions)
    return PanelPart(
        screen, part.lines, body=part.body, actions=actions, media=part.media
    )


def _buckets(rows: Sequence[PanelRow]) -> list[Bucket]:
    """The visible rows grouped by the step that owns them, in the order shown."""
    buckets: list[Bucket] = []
    for row in rows:
        if row.hidden:
            continue
        bucket = next(
            (candidate for candidate in buckets if candidate[0] == row.group), None
        )
        if bucket is None:
            bucket = (row.group, row.group_title, [])
            buckets.append(bucket)
        bucket[2].append(row)
    buckets.sort(key=lambda bucket: bucket[2][0].group_order)
    return buckets


def covers_its_rows(group: PanelGroup, buttons: frozenset[str] = frozenset()) -> bool:
    """True when every line of the group has a button that reaches it."""
    if group.key:
        return True

    body = [line for line in group.lines if line != group.heading]
    if not body:
        return bool(group.parts or group.actions or group.choices)
    return bool(group.keys) and all(_reaches(key, set(buttons)) for key in group.keys)


def _reaches(target: str, buttons: set[str]) -> bool:
    if target in buttons or target.split("$", 1)[0] in buttons:
        return True
    return any(one.startswith(f"{target}/") for one in buttons)


def every_setting_has_a_button(
    definition: FormDefinition,
    document: Mapping[str, Any],
    groups: Sequence[PanelGroup],
    locale: str,
    rows: Sequence[PanelRow] = (),
    reached: Sequence[str] = (),
) -> bool:
    """True when nothing the edit picker lists is left without a button to reach it."""
    buttons = _buttons(groups) | set(reached)
    apart = {
        target.split(":", 1)[1] for target in buttons if target.startswith("group:")
    }
    for row in rows:
        shown = row.group_collapsed or _all_shown(row.key, document)
        if row.group in apart and shown:
            buttons |= _opened_by(definition, row)
    covered = frozenset(buttons)
    return (
        bool(groups)
        and all(covers_its_rows(group, covered) for group in groups)
        and all(
            _reaches(option.value, buttons)
            for option in edit_options(definition, document, locale)
        )
    )


def _buttons(groups: Sequence[PanelGroup]) -> set[str]:
    found = {group.key for group in groups if group.key}
    found |= {part.target for group in groups for part in group.parts if part.edits}
    found |= {
        button.action.split(":", 1)[1]
        for group in groups
        for button in group.actions
        if button.action.startswith("edit:")
    }
    return found


def _opened_by(definition: FormDefinition, row: PanelRow) -> set[str]:
    owner = _producer(definition.steps, row.key)
    opened = {row.key, row.target or ""}
    if row.target is None and owner is not None:
        opened.add(owner.key)
    return opened - {""}


def _all_shown(key: str, document: Mapping[str, Any]) -> bool:
    """True when a heading's own screen buttons every item saved under `key`.

    The screen draws only the first `GROUP_ITEMS_SHOWN` items, so a longer
    list still needs the panel's Edit to reach the rest; a collapsed group's screen
    draws them all.
    """
    stored = document.get(key)
    if not isinstance(stored, Mapping) or stored.get("style") != "composition":
        return True
    return len(stored.get("values") or []) <= view_constants.GROUP_ITEMS_SHOWN


def uses_member_picker(composition: ListStep | None) -> bool:
    """True when the composition is keyed by a member chosen on a select."""
    unique = composition.items.unique_key() if composition is not None else None
    if composition is None or not unique:
        return False
    return picks_a_member(composition.steps, unique)


def edit_options(
    definition: FormDefinition, document: Mapping[str, Any], locale: str
) -> tuple[ChoiceOption, ...]:
    """The choices of the edit picker: steps, or the composition's items."""
    values = {key: unwrap(value) for key, value in document.items()}
    options: list[ChoiceOption] = []
    composition = definition.composition

    for key, title in _step_titles(definition.steps, locale, Scope(values)).items():
        step = definition.step(key)
        if not isinstance(step, ContentStep):
            continue
        if not evaluate(step.when, Scope(values)) and not _has_value(document.get(key)):
            continue
        if step.appears_in == "panel" and key not in document:
            continue
        if composition is not None and key == composition.key:
            if uses_member_picker(composition):
                options.append(ChoiceOption(title, key))
                continue
            stored = document.get(key)
            items = stored.get("values") or [] if isinstance(stored, Mapping) else []

            for index, item in enumerate(items):
                name = item_name(composition, item, index, locale)
                options.append(
                    ChoiceOption(
                        f"{title} #{index + 1}", f"{key}${index}", description=name
                    )
                )
            continue
        options.append(ChoiceOption(title, key))
    return tuple(options)


def remove_options(
    definition: FormDefinition, document: Mapping[str, Any], locale: str
) -> tuple[ChoiceOption, ...]:
    """The choices of the remove picker: one per item, or the member picker."""
    composition = definition.composition
    if composition is None:
        return ()

    values = {key: unwrap(value) for key, value in document.items()}
    titles = _step_titles(definition.steps, locale, Scope(values))
    title = titles.get(composition.key, composition.key)
    if uses_member_picker(composition):
        return (ChoiceOption(title, composition.key),)

    stored = document.get(composition.key)
    items = stored.get("values") or [] if isinstance(stored, Mapping) else []
    return tuple(
        ChoiceOption(
            item_name(composition, item, index, locale), f"{composition.key}${index}"
        )
        for index, item in enumerate(items)
    )
