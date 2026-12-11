"""A text step: one value on a card, typed in a modal its button opens."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import app.core.markdown as markdown
from app.forms.form.actions import Refusal
from app.forms.form.actions.action import (
    Context,
    card_buttons,
    description_of,
    footer_of,
    heading_of,
    other_items,
)
from app.forms.form.actions.configuration_card import joined_labels
from app.forms.form.components import (
    Card,
    CardHeader,
    Input,
    Screen,
    SectionView,
    TextInputs,
)
from app.forms.form.copy import text
from app.forms.form.form_state import Answer, FormSession
from app.forms.form.form_yaml import TextStep
from app.forms.form.looks import Pressed, button_row
from app.forms.form.profiles import Pictured, profile
from app.forms.form.responses.styles import empty_value, format_value
from app.forms.form.responses.summary import step_title
from app.forms.form.responses.transforms import normalizer, transform
from app.forms.form.responses.transforms import told as normalizer_notices
from app.forms.form.responses.validations import ValidationContext, validator


def render(step: Any, session: FormSession, context: Context) -> Screen:
    """The step as a card of one item: its value as a quote, marked while it is
    empty, with the button that opens its input (holding what a refusal kept), the
    picture its lookup found beside it, then Next and Back below; the step's line
    reads under its subtitle when it declares one, else under the item's label."""
    locale = context.locale
    value = _answered(step, session)
    mark = "" if value is not None else text("texts.setup_frame.required_mark", locale)
    shown = _shown(step, session, locale)
    pressed = step.button.label.get(locale) if step.button else None
    described = description_of(step, session, context)
    pictured = Pictured(step.image, step.about, step.lookup_answers)
    found = profile(pictured, value, session.values(), context.accounts, locale)
    edit = {"edit": Pressed("section:0", pressed or None)}
    buttons = (
        button_row("looked_up_picture", "step", edit, locale)
        if found
        else button_row("text", "card", edit, locale)
    )
    item = SectionView(
        0,
        step.key,
        f"{step.emoji or ''} {markdown.label(_name(step, context))}{mark}".strip(),
        (markdown.value_line(shown),),
        buttons,
        description="" if step.subtitle else described,
        beside=found is None and bool(step.image),
        thumbnail=found.picture if found else "",
        about=found.lines if found else (),
        kind="text",
    )
    header = (
        CardHeader(heading_of(step, locale, context.scope), described)
        if step.subtitle
        else CardHeader("", "")
    )
    return Screen(
        components=(Card(step.key, header, (item,)),),
        buttons=card_buttons(context),
        flavour="components_v2",
        layout_footer=footer_of(step, locale),
        component="text",
    )


def _answered(step: TextStep, session: FormSession) -> Any:
    value = session.raw(step.key)
    return None if value in (None, "") else value


def _shown(step: TextStep, session: FormSession, locale: str) -> str:
    value = _answered(step, session)
    if value is None:
        return empty_value(locale)

    return format_value(value, step.value_style(), locale)


def _name(step: TextStep, context: Context) -> str:
    if step.label:
        return step.label.get(context.locale)

    return step_title(step, context.locale, context.scope)


def modal_screen(step: Any, session: FormSession, context: Context) -> Screen:
    """The modal the step's button opens, titled by its item's emoji and name as a
    card section's modal is: one text input, holding what was typed or answered
    before."""
    locale = context.locale
    titled = step_title(step, locale, context.scope)
    typed = Input(
        label=step.label.get(locale) if step.label else titled,
        placeholder=step.placeholder.get(locale) if step.placeholder else None,
        default=_typed(step, session),
        max_length=step.max_length,
    )
    return Screen(
        modal_title=f"{step.emoji or ''} {titled}".strip(),
        components=(TextInputs(step.key, (typed,)),),
        flavour="modal",
        component="text",
    )


def _typed(step: TextStep, session: FormSession) -> str | None:
    refused = session.refused_on(step.key)
    if refused is not None and refused.inputs:
        return refused.typed_into(1)[0]

    answer = session.answers.get(step.key)
    if answer is None or answer.raw is None and not answer.parts:
        return None
    return str(answer.raw)


def told(step: TextStep, payload: Any) -> tuple[str, ...]:
    """The responses the step's normalizer tells about what its modal typed."""
    typed = payload.get("inputs") if isinstance(payload, Mapping) else [payload]
    name = step.normalize.name if step.normalize else None
    values = list(typed or [])
    return normalizer_notices([name] * len(values), values)


def parse(
    step: Any, payload: Any, session: FormSession, context: Context
) -> Mapping[str, Answer] | Refusal:
    """The typed text, normalized, checked and transformed, into its answer; Next,
    which types nothing, keeps the answer or refuses while there is none."""
    if payload is None:
        if _answered(step, session) is not None:
            return {}

        name = joined_labels([_name(step, context)], context.locale)
        return Refusal(
            "required_fields",
            {"fields": name},
            target=step.key,
            missing=(step.key,),
        )

    raw_values = payload.get("inputs") if isinstance(payload, Mapping) else [payload]
    values = [str(value) for value in (raw_values or [])]
    typed = tuple(values)
    normalize = normalizer(step.normalize.name if step.normalize else None)

    if normalize:
        values = [normalize.apply(value) for value in values]
    refusal = _validate(step, values[0] if values else "", session, context)
    if refusal:
        return replace(refusal, inputs=typed, target=step.key)
    return {step.key: Answer(_scalar(step, values)), **_looked_up(step, context)}


def _scalar(step: TextStep, values: Sequence[str]) -> Any:
    value = values[0] if values else ""
    rule = transform(step.transform.name) if step.transform else None
    if rule and rule.value_key == step.key:
        transformed = rule.serialize({step.key: value})
        return transformed if transformed is not None else value
    return value


def _looked_up(step: TextStep, context: Context) -> dict[str, Answer]:
    found: dict[str, Answer] = {}
    for key, path in step.lookup_answers.items():
        service, _, field = path.partition(".")
        found[key] = Answer(context.external.get(service, {}).get(field))
    return found


def _validate(
    step: TextStep, value: Any, session: FormSession, context: Context
) -> Refusal | None:
    declared = step.validation
    check = validator(declared.name) if declared else None
    if declared is None or check is None:
        return None

    error = check.check(
        value,
        ValidationContext(
            answers=session.values(),
            items=other_items(session, context.items),
            external=context.external,
            params=declared.params,
        ),
    )
    return Refusal(error, {**check.facts, "typed": str(value)}) if error else None
