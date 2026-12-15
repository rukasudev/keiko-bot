"""Contract: every screen is made of the design catalog's components.

Every message state a golden path draws in each locale it records, and every
state a story of the catalog's variants (`tests/behavioral/stories/`) walks through
in both locales (`scenario.drawn`), from a `Screen` names the catalog component that drew it
(`Screen.component`, a file of `app/design/components/`), and each section of its
cards is drawn as a kind (`SectionView.kind`, its section's `type`) that a
component picks: a variant of the field, or a component of its own. Every component, and every variant of the field a section
kind names, is drawn by some path or story in both locales, or is listed in `UNSHOWN` with
its reason, a list that only shrinks. The other variants of a component are not
named by the screen they draw; what a form writes to select one is checked instead:
every key a variant names is a field of the model its component's `props`
names, a dotted key walked through the models it crosses, and every fact a variant
names is declared in `app/core/global.yml`.

A card drawn outside the screen model (by a copy primitive: the activation, an
error card, a question, the history, a refusal; or by a command: a role menu, the
/setup card) names its component through the screen its message keeps
(`app.ui.embed.CardMessage`), and a Components V2 message that keeps none is refused
as naming no component. An embed keeps none, so a component drawn only as an embed
(a notice, a live notice) is listed in `UNSHOWN`. A plain line keeps no screen either:
a line a story shoots (`Walk.shoot_said`, the Refusal's field line) is drawn by the
story's component.

Every card wears what its component says: its frame the component's accent, unless
its screen names a colour of its own (a warning's yellow), and, outside a setup
frame, beside its title the component's picture, or none when the component has
none, unless its screen names a picture of its own. A screen drawn otherwise is
listed in `DRIFT` with the owner's question, a list that only shrinks.
"""

from collections import defaultdict
from typing import Any, get_args, get_origin

import pytest
from pydantic import BaseModel

from app.core.design import (
    Component,
    catalog,
    component,
    component_accent,
    component_picture,
)
from app.core.facts import global_catalog
from app.forms.form.form_yaml import PanelGroupSpec, Section, Step
from app.ui.embed import Response
from tests.behavioral.golden.paths import all_paths
from tests.behavioral.stories import LOCALES, Walk, all_stories

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("design_catalog")]

FIELD = "field"
FRAME = "setup_frame"
PICTURED = "looked_up_picture"
EMBED = "drawn only as an embed, which keeps no screen to name its component"
UNSHOWN = {
    "admin": "the operator screens of the admin server, in English, drawn by no golden "
    "path or story; tests/behavioral/regressions/test_admin.py holds each to its "
    "approved payload",
    "expired": "its line is written over the closed message outside the screen model",
    "live_notice": EMBED,
    "message_actions": "its buttons sit under the message of another component "
    "(error_card, refusal, activation, an embed), which the screen names; its "
    "stories shoot them there",
    "notice": EMBED,
}
"""What no golden path or story draws in both locales, by component or
`field.<kind>`, and why; it only shrinks."""
CASES = [
    pytest.param(path, locale, id=f"{path.id}.{locale}")
    for path in all_paths()
    for locale in path.locales
]
STORIES = [
    pytest.param(story, locale, id=f"{story.id}.{locale}")
    for story in all_stories()
    for locale in LOCALES
]
DRIFT = {
    ("member_picker", "Panel"): "the found item's screen draws the member's picture "
    "beside the item and none of Keiko's beside its title (member_picker.yml asks)",
}
"""The screens that wear another look than their component's, by the component and
the first part the screen holds, and why; it only shrinks."""
CARD = 17
SECTION = 9
THUMBNAIL = 11
SEEN: defaultdict[str, set[str]] = defaultdict(set)
WALKED: set[tuple[str, str]] = set()
DRIFTED: set[tuple[str, str]] = set()


def _kind_variants() -> set[str]:
    """The variants of the field a section kind names: one per section `type`."""
    return {
        variant.name
        for variant in component(FIELD).interface.variants
        if variant.props == ("type",)
    }


def _picked_by_kind() -> dict[str, str]:
    """The component each section `type` picks, by the type."""
    return {
        prop.type: name
        for name, found in catalog().components.items()
        for prop in found.interface.props
        if prop.name == "section" and prop.type
    }


def _kind_names(kind: str) -> set[str]:
    """What a section kind draws of the catalog: the component it names or that
    picks it, and its variant when that is the field; nothing for another kind."""
    components = catalog().components
    picked = _picked_by_kind().get(kind, kind if kind in components else None)
    if picked is None:
        return set()
    return {picked, f"{FIELD}.{kind}"} if picked == FIELD else {picked}


def _drawn_names(screen: Any) -> set[str]:
    """What a screen shows of the catalog: its component, the setup frame it sits
    in, a looked-up value's picture, and the components and the field's variants its
    sections are drawn as."""
    shown = {screen.component}
    if screen.frame is not None:
        shown.add(FRAME)
    if _pictured(screen):
        shown.add(PICTURED)
    for kind in _kinds(screen):
        shown |= _kind_names(kind)
    return shown


def _pictured(screen: Any) -> bool:
    """Whether a section or a panel part shows a looked-up value's picture."""
    views = [
        view for item in screen.components for view in getattr(item, "sections", ())
    ]
    parts = [
        part
        for item in screen.components
        for group in getattr(item, "groups", ())
        for part in group.parts
    ]
    return any(one.thumbnail for one in (*views, *parts))


def _kinds(screen: Any) -> list[str]:
    return [
        view.kind
        for item in screen.components
        for view in getattr(item, "sections", ())
    ]


def _beside_title(card: dict[str, Any]) -> str:
    """The address of the picture beside a card's title, empty when none is."""
    first = next(iter(card.get("components") or []), {})
    accessory = first.get("accessory") or {} if first.get("type") == SECTION else {}
    return accessory["media"]["url"] if accessory.get("type") == THUMBNAIL else ""


def _worn_apart(screen: Any, card: dict[str, Any]) -> list[str]:
    """What a drawn card wears that its component does not say: another accent,
    unless its screen names a colour of its own, and outside a setup frame another
    picture beside its title, unless its screen names a picture of its own."""
    apart = []
    accent = component_accent(screen.component)
    own_colour = getattr(screen, "color", None)
    if accent and not own_colour and card.get("accent_color") != int(accent, 16):
        apart.append(f"accent {card.get('accent_color')}, not {accent}")
    own_picture = getattr(screen, "thumbnail", None)
    beside = _beside_title(card)
    if screen.frame is None and not own_picture:
        if beside != component_picture(screen.component):
            apart.append(f"picture {beside or 'none'}")
    return apart


def _drift(screen: Any) -> tuple[str, str]:
    parts = getattr(screen, "components", ())
    return screen.component, type(parts[0]).__name__ if parts else ""


def _checked(scenarios: Any, locale: str) -> tuple[list, list, list]:
    """Each drawn screen of `scenarios` that names no catalog component, a Components
    V2 message that keeps no screen included, each section drawn as a kind the catalog
    does not hold, and each card that wears another look than its component's; what
    the rest draws is seen in `locale`."""
    components = catalog().components
    unnamed, unknown, worn = [], [], []
    for scenario in scenarios:
        for drawn in scenario.drawn:
            screen = drawn.screen
            if screen is None:
                if drawn.event.get("components_v2"):
                    unnamed.append((drawn.event["seq"], None))
                continue
            if screen.component not in components:
                unnamed.append((drawn.event["seq"], screen.component))
                continue
            unknown += [
                (drawn.event["seq"], kind)
                for kind in _kinds(screen)
                if not _kind_names(kind)
            ]
            card = next((one for one in drawn.components if one["type"] == CARD), {})
            apart = _worn_apart(screen, card) if card else []
            if apart and _drift(screen) in DRIFT:
                DRIFTED.add(_drift(screen))
            elif apart:
                worn.append((drawn.event["seq"], screen.component, apart))
            for name in _drawn_names(screen):
                SEEN[name].add(locale)
    return unnamed, unknown, worn


@pytest.mark.parametrize("path,locale", CASES)
async def test_every_drawn_screen_names_a_catalog_component(
    path, locale, scenario_factory, deps
):
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    unnamed, unknown, worn = _checked([scenario], locale)
    WALKED.add((path.id, locale))

    assert unnamed == [], "a screen names no component of app/design/components"
    assert unknown == [], "a section is drawn as a kind the catalog does not hold"
    assert worn == [], "a card wears another accent or picture than its component's"


@pytest.mark.parametrize("story,locale", STORIES)
async def test_every_screen_a_story_draws_names_a_catalog_component(
    story, locale, scenario_factory, deps, monkeypatch
):
    walk = Walk(story, scenario_factory, deps, locale, monkeypatch)
    await story.run(walk)

    unnamed, unknown, worn = _checked(walk.scenarios, locale)
    if any(shot.said is not None for shot in walk.shots):
        SEEN[story.component].add(locale)
    WALKED.add((story.id, locale))

    assert unnamed == [], "a screen names no component of app/design/components"
    assert unknown == [], "a section is drawn as a kind the catalog does not hold"
    assert worn == [], "a card wears another accent or picture than its component's"


def test_every_component_and_section_kind_is_drawn_in_both_locales():
    walks = [*CASES, *STORIES]
    if WALKED != {(case.values[0].id, case.values[1]) for case in walks}:
        pytest.skip("needs every golden path and story of this module walked first")
    expected = {
        *catalog().components,
        *(f"{FIELD}.{name}" for name in _kind_variants()),
    }
    locales = {locale for path in all_paths() for locale in path.locales} | set(LOCALES)

    missing = {
        name: sorted(SEEN.get(name, set()))
        for name in sorted(expected - set(UNSHOWN))
        if not locales <= SEEN.get(name, set())
    }
    shown_now = sorted(name for name in UNSHOWN if locales <= SEEN.get(name, set()))
    assert missing == {}, "drawn in no locale or one: draw it or list it in UNSHOWN"
    assert shown_now == [], "drawn now in both locales: take it out of UNSHOWN"
    assert sorted(set(UNSHOWN) - expected) == [], (
        "UNSHOWN names nothing the catalog has"
    )
    worn_now = sorted(set(DRIFT) - DRIFTED)
    assert worn_now == [], "worn as its component says now: take it out of DRIFT"


def _members(union: Any) -> tuple[type[BaseModel], ...]:
    """The models of an annotated union of models, or of one model."""
    found = []
    pending = [union]
    while pending:
        item = pending.pop()
        if isinstance(item, type) and issubclass(item, BaseModel):
            found.append(item)
            continue
        pending.extend(get_args(item))
    return tuple(found)


def _typed(union: Any) -> dict[str, type[BaseModel]]:
    """Each model of the union by the literal of its `type` field."""
    found = {}
    for model in _members(union):
        for literal in get_args(model.model_fields["type"].annotation):
            found[literal] = model
    return found


def _picked_models(found: Component) -> tuple[type[BaseModel], ...]:
    """The models a form writes the component's keys in: the step or section its
    `props` name by type (every one declaring the key when it names none), a root
    group or a Response block; a component no form picks, one the engine draws around
    every step, reads the keys any step writes."""
    steps, sections = _typed(Step), _typed(Section)
    models: list[type[BaseModel]] = []
    for prop in found.interface.props:
        if prop.name == "group":
            models.append(PanelGroupSpec)
        elif prop.name == "response":
            models.append(Response)
        else:
            typed = steps if prop.name == "step" else sections
            if prop.type:
                models.append(typed[prop.type])
            else:
                models += [
                    model for model in typed.values() if prop.key in model.model_fields
                ]
    return tuple(models) or tuple(steps.values())


def _nested(annotation: Any) -> tuple[type[BaseModel], ...]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return (annotation,)

    if get_origin(annotation) is not None or isinstance(annotation, type(int | str)):
        return _members(annotation)
    return ()


def _declares(models: tuple[type[BaseModel], ...], dotted: str) -> bool:
    """Whether some model of `models` declares the dotted key, walked through the
    models each of its parts holds."""
    reached = models
    *parts, last = dotted.split(".")
    for part in parts:
        reached = tuple(
            nested
            for model in reached
            if part in model.model_fields
            for nested in _nested(model.model_fields[part].annotation)
        )
    return any(last in model.model_fields for model in reached)


def test_every_variant_key_is_a_field_of_the_model_that_picks_its_component():
    wrong = sorted(
        (name, variant.name, key)
        for name, found in catalog().components.items()
        for variant in found.interface.variants
        for key in variant.props
        if not _declares(_picked_models(found), key)
    )
    assert wrong == [], "a variant names a key no form can write where it is picked"


def test_every_variant_fact_is_declared_in_the_global_catalog():
    declared = set(global_catalog().facts)
    wrong = sorted(
        (name, variant.name, fact)
        for name, found in catalog().components.items()
        for variant in found.interface.variants
        for fact in variant.facts
        if fact.removeprefix("global.facts.") not in declared
        or not fact.startswith("global.facts.")
    )
    assert wrong == [], "a variant names a fact app/core/global.yml does not declare"
