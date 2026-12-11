"""Which external services a submitted modal needs, and the value to look up."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.forms.form import events
from app.forms.form.form import steps_for
from app.forms.form.form_state import Answer, FormSession
from app.forms.form.form_yaml import CardStep, Extension, FormDefinition, TextStep
from app.forms.form.responses.responses import items_of
from app.forms.form.responses.summary import unwrap
from app.forms.form.responses.transforms import normalizer
from app.forms.form.responses.validations import validator


@dataclass(frozen=True)
class Lookup:
    """The external services a validator needs and the typed value to look up."""

    services: tuple[str, ...]
    value: str


def lookup_for(
    definition: FormDefinition, session: FormSession, event: events.Event
) -> Lookup | None:
    """The lookup an answered modal needs before `decide`, None when it needs none."""
    if not isinstance(event, events.Answered) or not isinstance(event.payload, Mapping):
        return None

    inputs = event.payload.get("inputs")
    if not inputs:
        return None

    steps = steps_for(definition, session.mode)
    step = next(
        (candidate for candidate in steps if candidate.key == session.cursor), None
    )
    if isinstance(step, CardStep) and event.step_key.startswith("section:"):
        return _card_lookup(step, event.step_key, inputs)

    if isinstance(step, TextStep) and step.key == event.step_key:
        value = str(inputs[0])
        named = tuple(path.split(".", 1)[0] for path in step.lookup_answers.values())
        return _lookup(step.validation, _normalized(step.normalize, value), named)
    return None


def _card_lookup(
    card: CardStep, step_key: str, inputs: Sequence[object]
) -> Lookup | None:
    index, _entry = events.section_of(step_key)
    if not 0 <= index < len(card.sections):
        return None

    section = card.sections[index]
    if section.opened_modal() is None:
        return None

    key = section.keys.value
    fields = section.inputs()
    position = next(
        (index for index, field in enumerate(fields) if field.key == key), 0
    )
    value = str(inputs[position]) if position < len(inputs) else ""
    field = fields[position] if position < len(fields) else None
    named = tuple(path.split(".", 1)[0] for path in section.looked_up().values())
    return _lookup(
        section.checked_by(),
        _normalized(field.normalize if field else None, value),
        named,
    )


def _normalized(declared: Extension | None, value: str) -> str:
    normalize = normalizer(declared.name if declared else None)
    return normalize.apply(value) if normalize else value


def _lookup(
    declared: Extension | None, value: str, named: tuple[str, ...] = ()
) -> Lookup | None:
    check = validator(declared.name) if declared else None
    needs = check.needed(declared.params) if declared and check else ()
    services = [need.split(":", 1)[1] for need in needs if need.startswith("external:")]
    services += [service for service in named if service not in services]
    return Lookup(tuple(services), value) if services else None


def pictured_lookups(
    definition: FormDefinition,
    answers: Sequence[Mapping[str, Any]],
    document: Mapping[str, Any],
) -> tuple[Lookup, ...]:
    """The lookup of every value a screen of the form pictures (a pictured step's or
    section's), read from `answers` (a session's, a list's items among them) and the
    saved `document`, once each, asking only the services its picture names."""
    wanted: dict[str, tuple[str, ...]] = {}
    composition = definition.composition
    lists = composition.key if composition is not None else ""
    for key, services in _pictured_keys(definition):
        for value in _values(key, lists, answers, document):
            wanted.setdefault(value, services)
    return tuple(Lookup(services, value) for value, services in wanted.items())


def _pictured_keys(definition: FormDefinition) -> list[tuple[str, tuple[str, ...]]]:
    found = []
    composition = definition.composition
    steps = [*definition.steps, *(composition.steps if composition else ())]
    for step in steps:
        if isinstance(step, TextStep) and step.image:
            found.append((step.key, _services(step.image, step.lookup_answers)))
        for section in step.sections if isinstance(step, CardStep) else ():
            if section.image and section.keys.value:
                paths = section.looked_up()
                found.append((section.keys.value, _services(section.image, paths)))
    return [(key, services) for key, services in found if services]


def _services(image: str, paths: Mapping[str, str]) -> tuple[str, ...]:
    service = paths.get(image, "").partition(".")[0]
    return (service,) if service else ()


def _values(
    key: str,
    lists: str,
    answers: Sequence[Mapping[str, Any]],
    document: Mapping[str, Any],
) -> list[str]:
    held = [*answers, document]
    items = [
        item
        for source in (held if lists else ())
        for item in items_of(source, lists) or _answered_items(source, lists)
    ]
    found = [_plain(source.get(key)) for source in (*held, *items)]
    return [value for value in found if isinstance(value, str) and value]


def _plain(value: Any) -> Any:
    return value.raw if isinstance(value, Answer) else unwrap(value)


def _answered_items(answers: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    items = answers.get(key)
    if not isinstance(items, (list, tuple)):
        return []

    return [item for item in items if isinstance(item, Mapping)]
