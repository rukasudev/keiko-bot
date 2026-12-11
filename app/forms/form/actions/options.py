"""A choice of options drawn as buttons, or as blocks when each option explains
itself, the current one blue, then Next."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.forms.form.actions import Refusal
from app.forms.form.actions.action import (
    Context,
    block_labels,
    card_buttons,
    description_of,
    footer_of,
    heading_of,
)
from app.forms.form.components import Choice, ChoiceOption, Screen
from app.forms.form.form_state import Answer, FormSession
from app.forms.form.form_yaml import SingleChoiceStep
from app.forms.form.looks import option_style


def render(step: Any, session: FormSession, context: Context) -> Screen:
    """The step's subtitle and line, its options as buttons with the chosen one
    blue, or one block per option over its sentence when every option declares
    one, then Next and Back; a press only marks the option."""
    locale = context.locale
    selected = _selected(step, session)
    options = tuple(
        ChoiceOption(
            label=option.label.get(locale),
            value=str(option.value),
            style=option_style(
                "single_choice", str(option.value) in selected, option.style
            ),
            selected=str(option.value) in selected,
            description=option.description.get(locale) if option.description else "",
        )
        for option in step.options
    )
    choose, chosen = block_labels(
        all(option.description for option in step.options), locale
    )
    choice = Choice(
        step.key, options, button_label=choose, chosen_label=chosen, slot=step.key
    )
    return Screen(
        title=heading_of(step, locale, context.scope),
        description=description_of(step, session, context),
        components=(choice,),
        buttons=card_buttons(context),
        flavour="components_v2",
        layout_footer=footer_of(step, locale),
        component="single_choice",
    )


def _selected(step: SingleChoiceStep, session: FormSession) -> list[str]:
    answer = session.answers.get(step.key)
    if answer is None or answer.raw is None:
        return []

    raw = answer.raw
    return [str(value) for value in (raw if isinstance(raw, (list, tuple)) else [raw])]


def parse(
    step: Any, payload: Any, session: FormSession, context: Context
) -> Mapping[str, Answer] | Refusal:
    """The chosen option value, typed as the definition declares it."""
    chosen = payload if payload is not None else session.raw(step.key)
    values = chosen if isinstance(chosen, (list, tuple)) else [chosen]
    typed = [_option_value(step, value) for value in values if value is not None]
    typed = [value for value in typed if value is not None]

    if not typed:
        if step.required:
            return Refusal("command_required_interaction")
        return {step.key: Answer([])}

    if len(typed) == 1:
        return {step.key: Answer(typed[0])}
    return {step.key: Answer(typed)}


def _option_value(step: SingleChoiceStep, value: Any) -> Any:
    for option in step.options:
        if str(option.value) == str(value):
            return option.value
    return None
