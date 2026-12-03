"""The picture of a looked-up value and the lines beside it: what its lookup kept as
answers, else what the adapter found for the value, read the same on a step, a
review and a panel."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import app.core.markdown as markdown
from app.forms.form.components import PanelGroup, PanelPart
from app.forms.form.copy import text
from app.forms.form.form_yaml import About, CardStep, FormDefinition, TextStep
from app.forms.form.responses.links import without_scheme
from app.forms.form.responses.responses import items_of
from app.forms.form.responses.summary import unwrap

Accounts = Mapping[str, Mapping[str, Mapping[str, Any]]]


@dataclass(frozen=True)
class Pictured:
    """What draws a value's picture: its answer key, its `about` lines and the
    lookup path of each answer."""

    image: str
    about: About | None
    paths: Mapping[str, str]


@dataclass(frozen=True)
class Profile:
    """A value's picture, its account's page and the line asking to check it."""

    picture: str
    page: str = ""
    check: str = ""

    @property
    def lines(self) -> tuple[str, ...]:
        """The page and the check line in subtext, as a step draws them."""
        return (*page_line(self.page), *_subtext(self.check))


def profile(
    pictured: Pictured,
    value: Any,
    known: Mapping[str, Any],
    accounts: Accounts,
    locale: str,
) -> Profile | None:
    """The profile of `value`, None while its picture is unknown."""
    if not pictured.image or value in (None, ""):
        return None

    picture = _answer(pictured, value, known, accounts, pictured.image)
    if not picture:
        return None

    if pictured.about is None:
        return Profile(picture)

    link = _answer(pictured, value, known, accounts, pictured.about.link)
    return Profile(picture, link, text("texts.check_picture", locale))


def unpictured_page(
    pictured: Pictured, value: Any, known: Mapping[str, Any], accounts: Accounts
) -> tuple[str, ...]:
    """The account's page under a value whose picture is unknown (Kick's), nothing
    when the lookup found no page."""
    if pictured.about is None or value in (None, ""):
        return ()

    return page_line(_answer(pictured, value, known, accounts, pictured.about.link))


def page_line(link: str) -> tuple[str, ...]:
    """The account's page as a link in subtext, nothing without one."""
    return _subtext(_linked(link))


def _linked(link: str) -> str:
    return f"[{without_scheme(link)}]({link})" if link else ""


def _subtext(line: str) -> tuple[str, ...]:
    return (markdown.secondary(line),) if line else ()


def _answer(
    pictured: Pictured,
    value: Any,
    known: Mapping[str, Any],
    accounts: Accounts,
    key: str,
) -> str:
    held = known.get(key)
    if held not in (None, ""):
        return str(held)

    service, _, field = pictured.paths.get(key, "").partition(".")
    found = accounts.get(str(value).lower(), {})
    return str(found.get(service, {}).get(field) or "")


def pictured_groups(
    groups: tuple[PanelGroup, ...],
    definition: FormDefinition,
    document: Mapping[str, Any],
    found: Looked,
) -> tuple[PanelGroup, ...]:
    """The groups of a review or a panel with each looked-up value's picture: beside
    the block of the item it names, or beside a step's value, its link and the line
    asking to check the picture, the step's Edit then on a row under them."""
    return tuple(_pictured(group, definition, document, found) for group in groups)


@dataclass(frozen=True)
class Looked:
    """What a review or a panel knows of its looked-up values: the answers its
    lookups kept, the accounts the adapter found, and the reader's language."""

    known: Mapping[str, Any]
    accounts: Accounts
    locale: str


def _pictured(
    group: PanelGroup,
    definition: FormDefinition,
    document: Mapping[str, Any],
    found: Looked,
) -> PanelGroup:
    if group.key and not group.parts and len(group.lines) == 1:
        lone = PanelPart(group.key, group.lines)
        drawn = _pictured_part(lone, definition, document, found)
        if drawn is not lone:
            return replace(group, lines=(), parts=(drawn,))

    if group.parts:
        parts = tuple(
            _pictured_part(part, definition, document, found) for part in group.parts
        )
        return replace(group, parts=parts)

    target = group.keys[0] if len(group.keys) == 1 else ""
    key, _, number = target.partition("$")
    composition = definition.composition
    if not number.isdigit() or composition is None or composition.key != key:
        return group

    items = items_of(document, key)
    if int(number) >= len(items):
        return group

    item = items[int(number)]
    for card in composition.steps:
        for section in card.sections if isinstance(card, CardStep) else ():
            pictured = Pictured(section.image, section.about, section.looked_up())
            value = unwrap(item.get(section.keys.value or ""))
            shown = profile(pictured, value, {}, found.accounts, found.locale)
            if shown is not None:
                return replace(group, thumbnail=shown.picture)

    return group


def _pictured_part(
    part: PanelPart,
    definition: FormDefinition,
    document: Mapping[str, Any],
    found: Looked,
) -> PanelPart:
    step = next(
        (
            step
            for step in definition.steps
            if isinstance(step, TextStep) and step.key == part.target
        ),
        None,
    )
    if step is None:
        return part

    value = unwrap(document.get(step.key))
    pictured = Pictured(step.image, step.about, step.lookup_answers)
    shown = profile(pictured, value, found.known, found.accounts, found.locale)
    if shown is None:
        return part

    page = (_linked(shown.page),) if shown.page else ()
    return replace(part, about=(*page, *_subtext(shown.check)), thumbnail=shown.picture)
