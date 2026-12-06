"""The looks the engine reads from the design catalog: a component's rows of
buttons."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.core.design import ButtonLook, ButtonStyle, look, row
from app.forms.form.components import Button
from app.forms.form.copy import text


@dataclass(frozen=True)
class Pressed:
    """A button the engine shows: the action it reports, the label it wears when not
    its own, whether it is off, and the caption the panel's Help screen lists."""

    action: str
    label: str | None = None
    disabled: bool = False
    description: str = ""


def button_row(
    name: str,
    row_name: str,
    pressed: Mapping[str, Pressed],
    locale: str,
    features: Sequence[Button] = (),
) -> tuple[Button, ...]:
    """The buttons of the row `row_name` of the component `name` that `pressed`
    names, in the catalog's order and look, each labelled by its own label or its
    buttons.yml one; the buttons a feature builds (`features`) sit where the row
    marks their place."""
    placed = row(name, row_name)
    unknown = sorted(set(pressed) - {button.name for button in placed})
    if unknown:
        look(name, row_name, unknown[0])
    buttons: list[Button] = []
    for button in placed:
        if button.feature:
            buttons += features
            continue
        shown = pressed.get(button.name)
        if shown is None:
            continue
        own = text(f"buttons.{button.name}.label", locale)
        buttons.append(_drawn(look(name, row_name, button.name), shown, own))
    return tuple(buttons)


def one_button(name: str, row_name: str, button: str, pressed: Pressed) -> Button:
    """The button `button` of the row `row_name` of the component `name`, labelled
    by `pressed`, for a screen that already holds its label."""
    return _drawn(look(name, row_name, button), pressed, "")


def option_style(
    name: str, chosen: bool, declared: ButtonStyle | None = None
) -> ButtonStyle:
    """The colour of an option's button on the component `name`: its row `chosen`'s
    while the option is the current one, else the colour the form declares for it,
    else its row `option`'s."""
    if chosen:
        return _first(name, "chosen").style
    return declared or _first(name, "option").style


def _drawn(shown: ButtonLook, pressed: Pressed, own: str) -> Button:
    return Button(
        own if pressed.label is None else pressed.label,
        pressed.action,
        shown.style,
        shown.emoji or None,
        pressed.disabled,
        pressed.description,
    )


def _first(name: str, row_name: str) -> ButtonLook:
    return look(name, row_name, row(name, row_name)[0].name)
