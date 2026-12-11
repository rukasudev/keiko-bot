"""`scripts/keiko/designdoc/translations.pt-br.yml` is the Portuguese of the design
catalog's prose, each entry keyed by the exact English it translates, so the design
page can show the whole catalog in pt-br.

Every prose text the catalog holds has an entry, and no entry translates an English
the catalog no longer holds: a changed English shows here as one missing entry and
one stale entry. The entries are sorted by their English, each English once. The
Portuguese carries no em or en dash, and its code in backticks is the English's.
"""

import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core.design import Catalog, Component, Flow, Rule, catalog  # noqa: E402

pytestmark = pytest.mark.unit

TRANSLATIONS = Path(ROOT) / "scripts" / "keiko" / "designdoc" / "translations.pt-br.yml"
CODE = re.compile(r"`[^`]*`")
DASHES = ("—", "–")


def _rules(rules: tuple[Rule, ...]) -> Iterator[str]:
    for rule in rules:
        yield rule.rule


def _component(component: Component) -> Iterator[str]:
    docs, interface = component.docs, component.interface
    yield docs.title
    yield docs.description
    yield docs.when_to_use
    yield interface.source.entry
    for slot in interface.slots:
        yield slot.description
    for group in component.keiko.actions:
        for button in group.items:
            yield button.description
    for variant in interface.variants:
        yield variant.description
    yield from _rules(interface.tests)
    yield from docs.do
    yield from docs.dont
    yield docs.notes
    yield from docs.open_questions


def _flow(flow: Flow) -> Iterator[str]:
    yield flow.docs.title
    yield flow.docs.description
    for step in flow.interface.steps:
        yield step.description
    yield from _rules(flow.interface.tests)


def _prose(found: Catalog) -> set[str]:
    texts: list[str] = [colour.description for colour in found.colours.values()]
    platforms = found.tokens.keiko.colors.platforms
    texts += [colour.description for colour in platforms.values()]
    paint = found.tokens.keiko.colors.paint
    texts += [colour.description for colour in paint.values()]
    texts += [picture.description for picture in found.pictures.values()]
    texts += list(_rules(found.tokens.interface.tests))
    for component in found.components.values():
        texts += list(_component(component))
    for flow in found.flows.values():
        texts += list(_flow(flow))
    return {text for text in texts if text}


def _entries() -> list[dict[str, str]]:
    document = yaml.safe_load(TRANSLATIONS.read_text(encoding="utf-8"))
    assert isinstance(document, list), "the translations are one list of entries"
    for entry in document:
        assert isinstance(entry, dict) and set(entry) == {"en", "pt"}, (
            f"each entry writes exactly `en` and `pt`: {entry!r}"
        )
        assert all(isinstance(entry[key], str) and entry[key] for key in entry), (
            f"`en` and `pt` are texts: {entry!r}"
        )
    return document


def test_every_prose_text_of_the_catalog_is_translated():
    translated = {entry["en"] for entry in _entries()}
    missing = sorted(_prose(catalog()) - translated)

    assert missing == [], (
        f"translate these {len(missing)} texts of app/design/ in "
        "scripts/keiko/designdoc/translations.pt-br.yml:\n" + "\n".join(missing)
    )


def test_no_translation_is_stale():
    prose = _prose(catalog())
    stale = sorted(entry["en"] for entry in _entries() if entry["en"] not in prose)

    assert stale == [], (
        "scripts/keiko/designdoc/translations.pt-br.yml translates English the "
        f"catalog no longer holds; remove or retranslate these {len(stale)}:\n"
        + "\n".join(stale)
    )


def test_the_entries_are_sorted_by_their_english_each_once():
    english = [entry["en"] for entry in _entries()]

    assert english == sorted(english), "sort the entries by their `en`"
    assert len(english) == len(set(english)), "each English is translated once"


def test_the_portuguese_writes_no_em_or_en_dash():
    dashed = [
        entry["pt"]
        for entry in _entries()
        if any(dash in entry["pt"] for dash in DASHES)
    ]

    assert dashed == [], "rewrite with a comma or a period:\n" + "\n".join(dashed)


def test_the_code_in_backticks_is_the_same_on_both_sides():
    changed = [
        entry["en"]
        for entry in _entries()
        if sorted(CODE.findall(entry["en"])) != sorted(CODE.findall(entry["pt"]))
    ]

    assert changed == [], (
        "keep every `code` span of the English unchanged in its Portuguese:\n"
        + "\n".join(changed)
    )
