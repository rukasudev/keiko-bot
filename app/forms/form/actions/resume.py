"""The last screen: every answer in its blocks, then Preview, Confirm and Back."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from app.core.conditions import Scope, evaluate
from app.core.design import picture
from app.core.facts import filled
from app.forms.form.actions import Refusal
from app.forms.form.actions.action import (
    Context,
    apply_tokens,
    description_of,
    feature_name,
    footer_of,
    label,
    setup_buttons,
    title_of,
)
from app.forms.form.actions.configuration_card import (
    hidden_keys,
    joined_labels,
    required_labels,
    state_of,
    unfilled,
)
from app.forms.form.components import Panel, PanelGroup, Screen
from app.forms.form.copy import text
from app.forms.form.form_state import Answer, FormSession
from app.forms.form.form_yaml import (
    CardStep,
    ContentStep,
    FormDefinition,
    ReviewStep,
    Step,
    TextStep,
    marked_optional_keys,
    produced_keys,
)
from app.forms.form.profiles import Looked, pictured_groups
from app.forms.form.responses.responses import to_document
from app.forms.form.responses.summary import (
    panel_groups,
    panel_rows,
    section_gates,
    valued,
)


def render(step: Any, session: FormSession, context: Context) -> Screen:
    """The review: its own title and line heading the frame, every answer in its
    blocks, each block's own buttons inside it, a collapsed group's list beside the
    one Edit that opens its screen, then Preview where declared, Confirm and Back."""
    locale = context.locale
    document = to_document(context.steps, session.answers, locale)
    optional = marked_optional_keys(context.definition)
    mark = text("texts.setup_frame.optional_mark", locale)
    rows = [
        replace(
            row,
            group_screen=row.group_collapsed,
            group_footer="",
            mark=mark if row.key in optional else "",
        )
        for row in panel_rows(context.definition, document, locale)
    ]
    groups = panel_groups(rows, title_of(step, locale), locale)
    looked = Looked(session.values(), context.accounts, locale)
    groups = pictured_groups(groups, context.definition, document, looked)
    looked_up = _looked_up(step, session, locale)

    groups = _with_media(groups, context.steps, session)
    if looked_up is not None:
        groups = (*groups, looked_up)
    note = step.info_in(context.scope)
    info = apply_tokens(note.get(locale), session, context) if note else ""
    panel = Panel(
        title="",
        intro="",
        groups=groups,
        thumbnail=picture("cake"),
        edit_label=label("edit", locale),
        info=info.rstrip(),
    )
    buttons = setup_buttons(
        "last", locale, back=context.can_go_back, preview=_previewed(step, groups)
    )
    described = description_of(step, session, context)
    return Screen(
        title=text("texts.setup_frame.review_title", locale),
        description=filled(
            described, {"feature": feature_name(context.definition, context.locale)}
        ),
        components=(panel,),
        buttons=buttons,
        flavour="components_v2",
        layout_footer=footer_of(step, locale),
        heads_frame=True,
        component="review",
    )


def _with_media(
    groups: Sequence[PanelGroup], steps: Sequence[Step], session: FormSession
) -> tuple[PanelGroup, ...]:
    pictures = {
        step.key: str(session.raw(step.image) or "")
        for step in steps
        if isinstance(step, TextStep) and step.image
    }
    return tuple(
        replace(group, thumbnail=pictures[group.key])
        if group.key in pictures and not group.media
        else group
        for group in groups
    )


def _looked_up(step: Any, session: FormSession, locale: str) -> PanelGroup | None:
    """The step's own lines, read from answers the document never keeps."""
    lines = []
    for line in step.lines:
        value = session.raw(line.answer)
        if value in (None, "", [], (), {}):
            continue
        lines.append(valued(line.emoji, line.label.get(locale), str(value)))
    return PanelGroup(None, "", tuple(lines)) if lines else None


def _previewed(step: ReviewStep, groups: Sequence[PanelGroup]) -> bool:
    actions = {part.button for group in groups for part in group.parts}
    actions |= {button.action for group in groups for button in group.actions}
    return step.preview and not any(
        action.startswith("aside:preview:") for action in actions
    )


def parse(
    step: Any, payload: Any, session: FormSession, context: Context
) -> Mapping[str, Answer] | Refusal:
    """Confirming the review answers nothing, once every key it requires is given."""
    review: ReviewStep = step
    if not review.required.named():
        return {}

    values, hidden, labels = _settings(session, context)
    missing, alternatives = unfilled(review.required, values, hidden)

    if alternatives:
        return Refusal("fill_one_field", missing=alternatives)

    if missing:
        named = [labels.get(key, key) for key in missing]
        return Refusal(
            "required_fields",
            {"fields": joined_labels(named, context.locale)},
            missing=missing,
        )
    return {}


def _settings(
    session: FormSession, context: Context
) -> tuple[dict[str, Any], set[str], dict[str, str]]:
    values = dict(session.values())
    hidden: set[str] = set()
    labels: dict[str, str] = {}

    for step in context.definition.steps:
        if not isinstance(step, ContentStep):
            continue
        keys = produced_keys(step)
        labels.update({key: step.title.get(context.locale) for key in keys})
        if isinstance(step, CardStep):
            state = state_of(step, session, context)
            values.update(state)
            hidden.update(hidden_keys(step, state, context))
            labels.update(required_labels(step, context.locale))
        if step.appears_in == "panel" or not evaluate(step.when, context.scope):
            hidden.update(keys)
    return values, hidden, labels


def kept(
    definition: FormDefinition, values: Mapping[str, Any], locale: str
) -> Refusal | None:
    """The refusal of a change to a saved feature that leaves the review's rule unmet,
    None while the rule still holds."""
    review = definition.steps[-1] if definition.steps else None
    if not isinstance(review, ReviewStep) or not review.required.named():
        return None

    scope = Scope(dict(values))
    gates = section_gates(definition.steps)
    hidden = {key for key, gate in gates.items() if not evaluate(gate, scope)}
    labels: dict[str, str] = {}

    for step in definition.steps:
        if not isinstance(step, ContentStep):
            continue
        keys = produced_keys(step)
        labels.update({key: step.title.get(locale) for key in keys})
        if isinstance(step, CardStep):
            labels.update(required_labels(step, locale))
        if step.appears_in == "setup" or not evaluate(step.when, scope):
            hidden.update(keys)
    missing, alternatives = unfilled(review.required, values, hidden)

    named = [labels.get(key, key) for key in alternatives or missing]
    if not named:
        return None

    fields = {"fields": joined_labels(named, locale)}
    if alternatives:
        return Refusal("commands.responses.keep_one_field", fields, warning=True)
    return Refusal("required_fields", fields)
