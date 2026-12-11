"""Contract: every setup screen is the standard card.

The owner's standard for the configuration form (step 52, decided 2026-11-26 and
corrected by his round 1 marks on 2026-11-27), on every screen of every form's setup,
walked through each setup path the form records (`tests/behavioral/golden/paths/`)
in each of its locales, and on every screen its panel opens:

- every screen the configuration form draws is a Components V2 card, never an embed:
  each setup screen, the activation after Confirmar, the panel and every screen it
  opens (a notice that deletes itself is a toast, not a screen, and a modal is
  Discord's own);
- the frame: `## <emoji> Configurando <name>` and what the command does beside its
  picture, the same on every screen of a setup, what it does in two phone lines; the
  review heads it with `## ✅ Tudo certo?` and the line that names the feature;
- the intro's picture of the feature at work, when it declares one, is the one file
  its message carries beside its step strip, in the setup's language: gone once
  Configurar opens the first step, carried once again when Voltar comes back to the
  intro;
- the intro is the frame alone; a step draws a subtitle, `## <subtitle> <emoji>`,
  the emoji after the text, with one line under it, only when it declares one (a
  single choice's is its question), and every other `## ` heading under the frame
  writes its emoji after its text too;
- each item of a step reads `<emoji> **<label>**` and ends with its value: a quote
  (a list keeps its bullets, several typed messages their code block, a picture is
  drawn under it); on the review and the panel a value of one line sits beside its
  label, `<emoji> **<label>:** value`, never quoted alone under it, but a line the
  admin typed in a modal of one input, which reads quoted under its bare label as the
  step draws it (round 6), and never starts with an emoji (round 3) but one the admin
  typed, which reads as typed (round 4); a looked-up account's page may follow a
  value as a `-#` link;
- one message reads quoted and only several in their code block, on a step, a review
  and a panel (round 6);
- the footer `-# • Passo N de M | <the report line>` on every setup screen, M the same
  along a setup, N from 1 on the intro to M on the review, one step at a time;
- the step strip right under the frame's head on every screen whose footer counts its
  step, and on no other: the picture of step N of M (the owner's numbered strip,
  round 2), drawn from a file the message carries, which every edit of the setup's
  one message carries again (Configurar, Voltar, Avançar);
- the buttons below the card: the intro only Configurar (blue); a step Avançar (blue)
  and Voltar (grey), after Pré-visualizar (grey) where its card declares one; a screen
  a step opens only Voltar; the review Confirmar (green) and Voltar, after
  Pré-visualizar (grey) where the review declares one; no Cancelar anywhere in a
  setup, inside the card or below it;
- the asterisk only on an empty required field; on a card that asks for an optionals
  page an empty field on its first page is a required one, marked, and a field that
  can stay empty sits on that page, which holds only such fields, none of them
  marked; on a card with no optionals page a field that can stay empty reads
  "(opcional)" after its label (round 3), and on the review too, never on the panel
  (round 5);
- a step draws no person's picture: a section that types one value has its button
  beside its lines (round 3);
- the panel has no Ações button: a feature's own operations are its `### Ações`
  category, one row each, its bold name, what it does in subtext and its button
  beside, the button's emoji drawn once; a panel with Ações heads its settings
  `### Configurações` when their first block has no heading of its own (round 3);
- no screen draws the same emoji twice outside its values and the previews of a
  message the server will post (a quote, a code block), a button repeated with its
  label counted once (round 3), and a block whose heading carries an emoji draws
  the labels under it with none;
- no text Discord draws holds a `:shortcode:`, which a bot's message shows as typed;
- Discord's limits: no custom id twice, at most 40 components and 4000 characters of
  text.

The checks read what Discord receives (`scenario.drawn`), every text by its copy key
and every form from the registry: no form is named here.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import discord
import pytest

from app.core.design import picture, tokens
from app.core.emoji import leading_emoji
from app.core.utils import ml
from app.forms.discord.interactions import decode
from app.forms.form.form_yaml import (
    LOCALES,
    CardStep,
    FormDefinition,
    IntroStep,
    ListStep,
    ReviewStep,
    SingleChoiceStep,
    Step,
    TextStep,
    one_line_keys,
    registry,
)
from app.ui.embed import whole_words
from app.ui.step_strip import strip_png
from tests.behavioral.golden.paths import GoldenPath, all_paths
from tests.behavioral.harness.copy_keys import copy_text
from tests.helpers.components import EMOJI
from tests.helpers.discord_limits import MAX_COMPONENTS, MAX_TOTAL_TEXT

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("form_engine")]


def _recorded(kind: str) -> list[Any]:
    """Every path of `kind`, `setup` or `manager`, in each locale it is recorded in."""
    return [
        pytest.param(path, locale, id=f"{path.form}.{path.name}.{locale}")
        for path in all_paths()
        if path.name.startswith(f"{kind}_")
        for locale in path.locales
    ]


SETUPS = _recorded("setup")
PANELS = _recorded("manager")
SET_UP = sorted({path.form for path in all_paths() if path.name.startswith("setup_")})


def _intro_of(definition: FormDefinition) -> IntroStep:
    return next(step for step in definition.steps if isinstance(step, IntroStep))


PICTURED_INTROS = [
    pytest.param(definition.key, locale, id=f"{definition.key}.{locale}")
    for definition in registry.load_all()
    if _intro_of(definition).media
    for locale in LOCALES
]

CONTAINER = discord.ComponentType.container.value
SECTION = discord.ComponentType.section.value
TEXT = discord.ComponentType.text_display.value
THUMBNAIL = discord.ComponentType.thumbnail.value
PICTURE = discord.ComponentType.media_gallery.value
SEPARATOR = discord.ComponentType.separator.value
ACTION_ROW = discord.ComponentType.action_row.value
BUTTON = discord.ComponentType.button.value

DESCRIPTION_BUDGET = tokens().interface.limits.description
STEP_LINE_BUDGET = tokens().interface.limits.step_line
NUMBER, COUNT = "910001", "910002"
KEYCAP = "\N{COMBINING ENCLOSING KEYCAP}"
LABEL = re.compile(r"^(?P<emoji>\S+) \*\*(?P<label>[^*].*?)\*\*")
UNDER = re.compile(
    r"^(?P<emoji>\S+) \*\*(?P<label>[^*\n]+)\*\*\n> [^\n]*(?:\n(?!> )|$)", re.M
)
BESIDE = re.compile(r"\*\*(?P<label>[^*\n]+):\*\* +(?P<value>\S+)")
INLINE_VALUE = re.compile(r"(\*\*[^*\n]+:\*\*) .*$")
FENCED = re.compile(r"```.*?```", re.S)
SHORTCODE = re.compile(r"(?<![<\w]):[a-z0-9_+-]+:(?!\d)")
HEADING = re.compile(r"^(?:#{1,3} .+|\S+ \*\*[^*\n]+(?<!:)\*\*(?: .*)?)$")
LABELLED = re.compile(r"^(?:> )?(?P<emoji>\S+) \*\*[^*\n]+:\*\*")
VALUE = (">", "- ", "```")


@dataclass(frozen=True)
class Shown:
    """One message state the configuration form drew, as Discord received it."""

    seq: int
    step: str | None
    embed: dict[str, Any] | None
    components_v2: bool
    components: list[dict[str, Any]]
    files: dict[str, bytes]

    @property
    def card(self) -> list[dict[str, Any]]:
        """What the container holds, empty when the message draws none."""
        containers = [part for part in self.components if part["type"] == CONTAINER]
        return containers[0]["components"] if containers else []

    @property
    def below(self) -> list[dict[str, Any]]:
        """The buttons under the card, in the order the admin reads them."""
        return [
            button
            for row in self.components
            if row["type"] == ACTION_ROW
            for button in row["components"]
            if button["type"] == BUTTON
        ]


@dataclass(frozen=True)
class Item:
    """One item of a card: its text, whether a picture follows it, and whether a
    looked-up value's picture sits beside it."""

    text: str
    pictured: bool
    beside: bool = False

    @property
    def first(self) -> str:
        return self.text.split("\n")[0]


@dataclass(frozen=True)
class Walk:
    """One path walked: the screens before the review's Confirmar, and after it."""

    path: str
    definition: FormDefinition
    locale: str
    setup: tuple[Shown, ...]
    after: tuple[Shown, ...]

    @property
    def intro(self) -> IntroStep:
        return next(
            step for step in self.definition.steps if isinstance(step, IntroStep)
        )

    @property
    def review(self) -> ReviewStep:
        return next(
            step for step in self.definition.steps if isinstance(step, ReviewStep)
        )

    def place(self, screen: Shown) -> str:
        """`intro`, `last` (the review) or `step`, by the step it was drawn on."""
        if screen.step in (None, self.intro.key):
            return "intro"

        if screen.step == self.review.key:
            return "last"

        return "step"

    @property
    def activation(self) -> tuple[Shown, ...]:
        """What Confirmar draws first, the review held while it answers left out."""
        held = _undisabled(self.setup[-1].components) if self.setup else None
        drawn = [
            screen for screen in self.after if _undisabled(screen.components) != held
        ]
        return tuple(drawn[:1])

    @property
    def cards(self) -> tuple[Shown, ...]:
        """The setup screens drawn as cards (an embed is the card check's to tell)."""
        return tuple(
            screen for screen in self.setup if screen.components_v2 and not screen.embed
        )

    def label(self, screen: Shown) -> str:
        return f"{self.path} #{screen.seq} ({screen.step})"

    def step(self, screen: Shown) -> Step | None:
        """The step the screen was drawn on, a list's item step included."""
        return _found(self.definition.steps, screen.step)


def _shown(scenario) -> list[Shown]:
    """Every screen the admin was shown: a toast that deletes itself and a message
    posted in the server left out."""
    return [
        Shown(
            seq=drawn.event["seq"],
            step=drawn.event.get("step"),
            embed=drawn.event.get("embed"),
            components_v2=bool(drawn.event.get("components_v2")),
            components=drawn.components,
            files=drawn.files,
        )
        for drawn in scenario.drawn
        if drawn.event.get("ephemeral") and not drawn.event.get("delete_after")
    ]


def _confirmed_at(scenario, review: ReviewStep) -> int | None:
    """When the admin pressed the review's Confirmar, None on a path that never did."""
    return next(
        (
            event["seq"]
            for event in scenario.outputs
            if event["actor"] == "user"
            and event["kind"] == "click"
            and event.get("step") == review.key
            and event.get("target") in ("continue", "confirm")
        ),
        None,
    )


async def _walked(path: GoldenPath, locale: str, scenario_factory, deps) -> Walk:
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()
    definition = registry.get(path.form)
    review = next(step for step in definition.steps if isinstance(step, ReviewStep))
    confirmed = _confirmed_at(scenario, review)
    shown = _shown(scenario)
    before = [step for step in shown if confirmed is None or step.seq < confirmed]
    after = [step for step in shown if confirmed is not None and step.seq > confirmed]
    return Walk(path.name, definition, locale, tuple(before), tuple(after))


def _typed_labels(steps: Sequence[Step], locale: str) -> frozenset[str]:
    """The labels of the fields an admin types in a modal, and of the inputs whose
    lines a modal of several inputs reads under its field (step 52 round 5), shown
    exactly as typed on every screen (step 52 round 4, RS-3): an emoji such a value
    starts with is the admin's, never one Keiko put there."""
    labels: set[str] = set()
    for step in steps:
        if isinstance(step, ListStep):
            labels |= _typed_labels(step.steps, locale)
        if isinstance(step, TextStep):
            labels.add(step.title.get(locale))
        if not isinstance(step, CardStep):
            continue
        typed = {
            key
            for section in step.sections
            for key in (section.keys.value, *(field.key for field in section.inputs()))
            if key and section.inputs()
        }
        labels |= {
            step.label_of(field).get(locale)
            for field in step.fields
            if field.key in typed
        }
        labels |= {
            field.label.get(locale)
            for section in step.sections
            for field in section.typed_at_once()
        }
    return frozenset(labels)


def _one_line_labels(steps: Sequence[Step], locale: str) -> frozenset[str]:
    """The labels of the lines an admin types in a modal of one input, each read
    quoted under its label on the review and the panel as the step draws it."""
    labels: set[str] = set()
    for step in steps:
        if isinstance(step, ListStep):
            labels |= _one_line_labels(step.steps, locale)
        keys = one_line_keys((step,))
        if isinstance(step, TextStep) and step.key in keys:
            labels.add(step.title.get(locale))
        if isinstance(step, CardStep):
            labels |= {
                step.label_of(field).get(locale)
                for field in step.fields
                if field.key in keys and not field.hidden
            }
    return frozenset(labels)


_WALKS: dict[tuple[str, str], Walk] = {}


async def _walk(path: GoldenPath, locale: str, scenario_factory, deps) -> Walk:
    """`path` walked in `locale` once per run: each check reads the same screens."""
    if (path.id, locale) not in _WALKS:
        _WALKS[path.id, locale] = await _walked(path, locale, scenario_factory, deps)
    return _WALKS[path.id, locale]


def _found(steps: Sequence[Step], key: str | None) -> Step | None:
    for step in steps:
        if step.key == key:
            return step

        if isinstance(step, ListStep):
            found = _found(step.steps, key)
            if found is not None:
                return found

    return None


def _undisabled(node: Any) -> Any:
    """`node` with every control's `disabled` flag dropped."""
    if isinstance(node, dict):
        return {
            key: _undisabled(value) for key, value in node.items() if key != "disabled"
        }

    if isinstance(node, list):
        return [_undisabled(item) for item in node]

    return node


def _every(components: Sequence[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for component in components:
        yield component
        yield from _every(component.get("components") or ())
        if component.get("accessory"):
            yield component["accessory"]


def _texts(component: dict[str, Any]) -> str:
    """What a text display, or the texts of a section, read."""
    if component["type"] == TEXT:
        return component["content"]

    return "\n".join(
        child["content"]
        for child in component.get("components") or ()
        if child["type"] == TEXT
    )


def _is_footer(component: dict[str, Any]) -> bool:
    return component["type"] == TEXT and component["content"].startswith("-# ")


def _header(screen: Shown) -> dict[str, Any] | None:
    card = screen.card
    return card[0] if card and card[0]["type"] == SECTION else None


def _strip(screen: Shown) -> str | None:
    """The file the picture right under the frame's head draws, None when no picture
    sits there."""
    card = screen.card
    if len(card) < 2 or card[1]["type"] != PICTURE:
        return None

    return card[1]["items"][0]["media"]["url"].removeprefix("attachment://")


def _pictures(screen: Shown) -> list[str]:
    """The files of the message the card's pictures draw, top to bottom."""
    urls = [
        item["media"]["url"]
        for part in screen.card
        if part["type"] == PICTURE
        for item in part["items"]
    ]
    attached = "attachment://"
    return [url.removeprefix(attached) for url in urls if url.startswith(attached)]


def _under_the_strip(screen: Shown) -> list[str]:
    """The pictures right under the step strip, a link or a file of the message,
    by file name; none when the next part is no picture."""
    card = screen.card
    if not _strip(screen) or len(card) < 3 or card[2]["type"] != PICTURE:
        return []

    urls = [item["media"]["url"] for item in card[2]["items"]]
    for url in urls:
        name = url.removeprefix("attachment://")
        assert name == url or name in screen.files, f"{name} is no file it carries"
    return [Path(urlparse(url.removeprefix("attachment://")).path).name for url in urls]


def _body(screen: Shown) -> list[dict[str, Any]]:
    """The card between its header, with the strip under it, and its footer,
    separators left out."""
    under = screen.card[2:] if _strip(screen) else screen.card[1:]
    card = [part for part in under if part["type"] != SEPARATOR]
    return card[:-1] if card and _is_footer(card[-1]) else card


def _footer(screen: Shown) -> str:
    card = screen.card
    return card[-1]["content"] if card and _is_footer(card[-1]) else ""


def _subtitle(screen: Shown) -> str | None:
    """The text that opens the card's body, when it is a `## ` heading."""
    body = _body(screen)
    if body and body[0]["type"] == TEXT and body[0]["content"].startswith("## "):
        return body[0]["content"]

    return None


def _items(screen: Shown) -> list[Item]:
    """The items of a card: every text of its body after the subtitle, but an
    option drawn as a block beside its Choose, which is the step's control and
    holds no value of its own."""
    body = _body(screen)[1:] if _subtitle(screen) else _body(screen)
    items = []
    for index, part in enumerate(body):
        text = _texts(part) if part["type"] in (TEXT, SECTION) else ""
        accessory = part.get("accessory") or {}
        if not text or text.startswith("-# ") or _action(accessory) == "set":
            continue
        after = body[index + 1] if index + 1 < len(body) else {}
        beside = accessory.get("type") == THUMBNAIL
        items.append(Item(text, after.get("type") == PICTURE, beside))
    return items


def _style(button: dict[str, Any]) -> str:
    return discord.ButtonStyle(button["style"]).name


def _action(button: dict[str, Any]) -> str | None:
    component = decode(button.get("custom_id") or "")
    return component.action if component else None


def _drawn_below(screen: Shown) -> list[tuple[str, str]]:
    return [(button.get("label") or "", _style(button)) for button in screen.below]


def _is_emoji(token: str) -> bool:
    """A character emoji (a keycap included), never a word or a `:shortcode:`."""
    pictured = any(
        unicodedata.category(character) == "So" or character == KEYCAP
        for character in token
    )
    worded = any(unicodedata.category(character).startswith("L") for character in token)
    return pictured and not worded


def _is_optionals(screen: Shown, locale: str) -> bool:
    title = copy_text("texts.setup_frame.optionals_title", locale)
    subtitle = _subtitle(screen)
    return subtitle is not None and subtitle.split("\n")[0] == f"## {title}"


def _opens_the_next_step(screen: Shown) -> bool:
    return any(_action(button) == "done" for button in screen.below)


def _counter(footer: str, locale: str) -> tuple[int, int] | None:
    """(N, M) of a footer `-# • Passo N de M | <the report line>`, else None."""
    closing = copy_text("vocabulary.fallbacks.footer", locale).removeprefix("• ")
    written = copy_text(
        "texts.setup_frame.step",
        locale,
        step_number=NUMBER,
        step_count=COUNT,
        closing=closing,
    )
    pattern = re.escape(f"-# {written}")
    pattern = pattern.replace(NUMBER, r"(\d+)").replace(COUNT, r"(\d+)")
    found = re.fullmatch(pattern, footer)
    return (int(found.group(1)), int(found.group(2))) if found else None


def _marked(item: Item, locale: str) -> bool:
    mark = ml("texts.setup_frame.required_mark", locale)
    return f"{mark}**" in item.first or f"**{mark}" in item.first


def _unmarked(item: Item, locale: str) -> str:
    """The item's first line without the required mark."""
    mark = ml("texts.setup_frame.required_mark", locale)
    return item.first.replace(f"{mark}**", "**").replace(f"**{mark}", "**")


def _label(item: Item, locale: str) -> re.Match | None:
    """The item's `<emoji> **<label>**`, read without the required mark."""
    return LABEL.match(_unmarked(item, locale))


def _reads_empty(item: Item, locale: str) -> bool:
    """The item shows no value, or every value it quotes reads empty."""
    empty = ml("texts.empty_value", locale)
    lines = item.text.split("\n")
    values = [line for line in lines[1:] if line.startswith(VALUE)]
    if item.pictured or any(not line.startswith(">") for line in values):
        return False

    if values:
        return all(line.rstrip().endswith(empty) for line in values)

    first = _unmarked(item, locale)
    label = LABEL.match(first)
    after = first[label.end() :].strip() if label else ""
    return not after or after.endswith(empty)


def _value_problem(item: Item) -> str | None:
    """Why the item does not end with its value: a quote, a list, a typed message
    in its code block, or a picture under it."""
    lines = item.text.split("\n")[1:]
    start = next(
        (index for index, line in enumerate(lines) if line.startswith(VALUE)), None
    )
    if start is None:
        return None if item.pictured else "no value as a quote"

    fenced = False
    for line in lines[start:]:
        if fenced:
            fenced = "```" not in line
        elif line.startswith("```"):
            fenced = line.count("```") % 2 == 1
        elif line.startswith("-# ") and (item.beside or line.startswith("-# [")):
            continue
        elif not line.startswith(VALUE):
            return f"a line after its value is not quoted: {line[:40]!r}"

    return None


def _pages_its_optionals(step: Step | None) -> bool:
    return isinstance(step, CardStep) and step.optionals_page


def _first_steps(walk: Walk) -> list[Shown]:
    """The first draw of each step's own screen, the optionals page apart: the step
    before anything on it was answered."""
    seen, first = set(), []
    for screen in walk.cards:
        if walk.place(screen) != "step" or not _opens_the_next_step(screen):
            continue
        if _is_optionals(screen, walk.locale) or screen.step in seen:
            continue
        seen.add(screen.step)
        first.append(screen)
    return first


def _reported(problems: Sequence[str]) -> str:
    return "\n".join(dict.fromkeys(problems))


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_screen_of_a_setup_is_a_card(path, locale, scenario_factory, deps):
    """Every setup screen, and the activation Confirmar draws, is a Components V2
    card, never an embed."""
    walk = await _walk(path, locale, scenario_factory, deps)

    embeds = [
        f"{walk.label(screen)} {(screen.embed or {}).get('title')!r}"
        for screen in (*walk.setup, *walk.activation)
        if screen.embed or not screen.components_v2
    ]
    assert not embeds, f"drawn as an embed, not a card:\n{_reported(embeds)}"


@pytest.mark.parametrize("path,locale", PANELS)
async def test_every_screen_the_panel_opens_is_a_card(
    path, locale, scenario_factory, deps
):
    """The panel and every screen it opens (its questions, pickers, history, edits
    and the message it closes with) is a Components V2 card, never an embed."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    embeds = [
        f"{path.name} #{screen.seq} {(screen.embed or {}).get('title')!r}"
        for screen in _shown(scenario)
        if screen.embed or not screen.components_v2
    ]
    assert not embeds, f"drawn as an embed, not a card:\n{_reported(embeds)}"


def _frame_title(form: str, intro: IntroStep, locale: str) -> str:
    emoji = intro.emoji or leading_emoji(intro.title.get(locale))
    name = ml(f"{form}.command.setup.label", locale)
    title = copy_text("texts.setup_frame.title", locale, feature=name)
    return f"## {whole_words(f'{emoji} {title}')}"


def _opens_the_review(screen: Shown, locale: str) -> bool:
    header = _header(screen) or {}
    texts = [part["content"] for part in header.get("components") or ()]
    return (
        bool(texts) and texts[0] == f"## {ml('texts.setup_frame.review_title', locale)}"
    )


def _standard_review(locale: str) -> Any:
    from app.forms.form.form_yaml import shared_vocabulary

    return shared_vocabulary().fallbacks.review_description


def _subtitle_problem(screen: Shown) -> str | None:
    """Why the screen's `## ` heading under its frame does not read `## <subtitle>
    <emoji>`, None when it does or when the screen draws none."""
    subtitle = _subtitle(screen)
    if subtitle is None:
        return None

    heading = subtitle.split("\n")[0]
    words = heading.removeprefix("## ").split(" ")
    if not _is_emoji(words[-1]) or _is_emoji(words[0]):
        return repr(heading)

    return None


def _declares_a_subtitle(step: Step | None) -> bool:
    """A card or a text step that declares one; a single choice, whose subtitle is
    its question."""
    if isinstance(step, SingleChoiceStep):
        return True

    return isinstance(step, (CardStep, TextStep)) and step.subtitle


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_setup_screen_draws_the_frame(path, locale, scenario_factory, deps):
    """`## <emoji> Configurando <name>` and what the command does beside the
    command's picture, the same on every screen of the setup; the review heads it
    with `## ✅ Tudo certo?` over the line that names the feature in bold."""
    walk = await _walk(path, locale, scenario_factory, deps)
    intro = walk.intro
    emoji = intro.emoji or leading_emoji(intro.title.get(locale))
    title = _frame_title(path.form, intro, locale)
    keiko = picture(intro.thumbnail)
    review = f"## {ml('texts.setup_frame.review_title', locale)}"
    named = f"**{ml(f'{path.form}.command.setup.label', locale)}**"

    assert _is_emoji(emoji), f"the frame opens with an emoji, not {emoji!r}"
    problems, heads = [], set()
    for screen in walk.cards:
        header = _header(screen) or {}
        texts = [part["content"] for part in header.get("components") or ()]
        accessory = header.get("accessory") or {}
        if walk.place(screen) == "last" and _opens_the_review(screen, locale):
            if walk.review.description == _standard_review(locale):
                if len(texts) < 2 or named not in texts[1]:
                    problems.append(f"{walk.label(screen)} names no feature {texts}")
            if (accessory.get("media") or {}).get("url") != keiko:
                problems.append(f"{walk.label(screen)} without the command's picture")
            continue
        if not texts or texts[0] != title:
            problems.append(f"{walk.label(screen)} titled {texts[:1]}")
        if len(texts) != 2 or not texts[1]:
            problems.append(f"{walk.label(screen)} says what it does in {texts}")
        if (accessory.get("media") or {}).get("url") != keiko:
            problems.append(f"{walk.label(screen)} without the command's picture")
        heads.add(tuple(texts))
    assert not problems, _reported(problems)
    assert len(heads) == 1, f"the frame changes along the setup: {sorted(heads)}"
    reviewed = [card for card in walk.cards if walk.place(card) == "last"]
    assert all(_opens_the_review(card, locale) for card in reviewed), (
        f"a review not headed {review!r}"
    )


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_intro_is_the_frame_alone_and_a_step_has_a_subtitle_only_if_declared(
    path, locale, scenario_factory, deps
):
    """The intro shows only the frame (and the picture of the feature at work under
    its description, when it declares one); a step's own screen opens its card with
    `## <subtitle> <emoji>` only when the step declares a subtitle, and no screen of
    the setup writes a `## ` heading with its emoji first."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems = []
    for screen in walk.cards:
        if walk.place(screen) == "intro":
            if [part for part in _body(screen) if part["type"] != PICTURE]:
                problems.append(f"{walk.label(screen)} intro shows more than the frame")
            continue
        if problem := _subtitle_problem(screen):
            problems.append(f"{walk.label(screen)} {problem}")
        own = walk.place(screen) == "step" and _opens_the_next_step(screen)
        if not own or _is_optionals(screen, locale):
            continue
        declared = _declares_a_subtitle(walk.step(screen))
        if declared != (_subtitle(screen) is not None):
            drawn = "draws" if _subtitle(screen) else "draws no"
            problems.append(f"{walk.label(screen)} {drawn} subtitle")
    assert not problems, _reported(problems)


def _framed_edit(screen: Shown, form: str, locale: str) -> bool:
    """A screen the panel opens inside the frame, an edit's card or a picker of it,
    whose items keep their values quoted under their labels: headed by the line
    that names the feature it edits, or by the setup's own title."""
    header = _header(screen) or {}
    texts = [part.get("content") for part in header.get("components") or ()]
    intro = next(
        step for step in registry.get(form).steps if isinstance(step, IntroStep)
    )
    name = ml(f"{form}.command.setup.label", locale)
    editing = copy_text("texts.setup_frame.editing", locale, feature=name)
    return bool(texts) and (
        texts[0] == _frame_title(form, intro, locale) or texts[1:] == [editing]
    )


@pytest.mark.parametrize("path,locale", PANELS)
async def test_every_framed_screen_the_panel_opens_has_its_subtitle_and_the_report_line(  # noqa: C901
    path, locale, scenario_factory, deps
):
    """Broke as: the design gallery of Mensagens de Boas-Vindas, opened from the
    panel's Editar, drew the frame with no subtitle and closed on its own scroll hint
    instead of the report line, since the gallery was the one screen a section opens
    that was not built as that section's screen; then every edit the panel opened
    was titled "Configurando ..." over the setup's description (round 4 critic, X-2),
    and the birthday the panel adds drew its member with no value under the label
    (BW-3). Shared behaviour: the screens a card's section opens
    (`configuration_card`), the frame (`action.setup_frame`) and their layout
    (`views.layout_of`). Consumer that exposed it: welcome_messages, then every
    panel. Guaranteed: every screen a panel opens inside the frame is titled for
    what it edits over the line that names the feature, never "Configurando",
    closes with the report line, writes a `## ` heading under its frame with its
    emoji after its text (since round 2 a card draws a subtitle only when its step
    declares one), and each item of its card reads its label, then its value."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()
    definition = registry.get(path.form)
    intro = next(step for step in definition.steps if isinstance(step, IntroStep))
    setup = _frame_title(path.form, intro, locale)
    name = ml(f"{path.form}.command.setup.label", locale)
    editing = copy_text("texts.setup_frame.editing", locale, feature=name)
    report = f"-# {copy_text('vocabulary.fallbacks.footer', locale)}"

    problems = []
    for screen in _shown(scenario):
        header = _header(screen) or {}
        texts = [part.get("content") for part in header.get("components") or ()]
        if not _framed_edit(screen, path.form, locale):
            continue
        label = f"{path.name} #{screen.seq} ({screen.step})"
        if texts[0] == setup or texts[1:] != [editing]:
            problems.append(f"{label} titled {texts}")
        if problem := _subtitle_problem(screen):
            problems.append(f"{label} {problem}")
        if _footer(screen) != report:
            problems.append(f"{label} closes with {_footer(screen)!r}")
        if not _opens_the_next_step(screen):
            continue
        for item in _items(screen):
            under = item.text.split("\n")[1:]
            if under and all(line.startswith("-# ") for line in under):
                continue
            if (shown := _label(item, locale)) is None or not _is_emoji(shown["emoji"]):
                problems.append(f"{label} {item.first!r}: no label")
            elif problem := _value_problem(item):
                problems.append(f"{label} {item.first!r}: {problem}")
    assert not problems, _reported(problems)


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_item_reads_its_label_then_its_value(
    path, locale, scenario_factory, deps
):
    """Each item of a step reads `<emoji> **<label>**`, the emoji outside the bold,
    and ends with its value: a quote, a list, a typed message in its code block or
    the picture under it."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems = []
    for screen in walk.cards:
        if walk.place(screen) != "step" or not _opens_the_next_step(screen):
            continue
        for item in _items(screen):
            label = _label(item, locale)
            if label is None or not _is_emoji(label.group("emoji")):
                problems.append(f"{walk.label(screen)} {item.first!r}: no label")
            elif problem := _value_problem(item):
                problems.append(f"{walk.label(screen)} {item.first!r}: {problem}")
    assert not problems, _reported(problems)


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_setup_screen_counts_its_step(path, locale, scenario_factory, deps):
    """Every setup screen closes with `-# • Passo N de M | <the report line>`."""
    walk = await _walk(path, locale, scenario_factory, deps)

    uncounted = [
        f"{walk.label(screen)} {_footer(screen)!r}"
        for screen in walk.cards
        if _counter(_footer(screen), locale) is None
    ]
    assert not uncounted, _reported(uncounted)


def _strip_problem(screen: Shown, locale: str) -> str | None:
    """Why the screen's strip is not the picture of the step its footer counts, None
    when it is, or when it counts no step and draws no picture under its head."""
    counter, name = _counter(_footer(screen), locale), _strip(screen)
    if counter is None:
        return f"draws {name} and counts no step" if name else None

    if name is None:
        return f"counts step {counter} and draws no strip"

    if name not in screen.files:
        return f"draws {name}, a file the message does not carry"

    if screen.files[name] != strip_png(*counter):
        return f"draws {name}, which is not the strip of step {counter}"

    return None


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_counted_screen_draws_the_strip_of_its_step(
    path, locale, scenario_factory, deps
):
    """Right under the frame's head, every screen whose footer counts step N of M
    draws the strip of step N of M, from a file the message carries; a screen that
    counts no step, the activation and the panel after Confirmar among them, draws
    none."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems = [
        f"{walk.label(screen)} {problem}"
        for screen in (*walk.setup, *walk.after)
        if screen.components_v2 and (problem := _strip_problem(screen, locale))
    ]
    assert not problems, _reported(problems)


@pytest.mark.parametrize("path,locale", PANELS)
async def test_no_screen_the_panel_opens_draws_a_strip(
    path, locale, scenario_factory, deps
):
    """The panel counts no step, so neither it nor any screen it opens draws the
    strip, nor carries a file for one."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    problems = [
        f"{path.name} #{screen.seq} ({screen.step}) {problem}"
        for screen in _shown(scenario)
        if screen.components_v2 and (problem := _strip_problem(screen, locale))
    ]
    assert not problems, _reported(problems)


@pytest.mark.parametrize("form", SET_UP)
async def test_the_strip_and_its_file_survive_configurar_voltar_and_configurar(
    form, scenario_factory, deps
):
    """The setup draws every screen on one message: after Configurar, Voltar and
    Configurar again, each edit leaves that message carrying exactly the files its
    pictures draw, the strip of the step it shows first."""
    scenario = await scenario_factory(locale="pt-br").start(form)
    opened = scenario.current_message

    counted, problems = [], []
    for move in (scenario.configure, scenario.go_back, scenario.configure):
        await move()
        screen = _shown(scenario)[-1]
        carried = [attachment.filename for attachment in opened.attachments]
        counted.append(_counter(_footer(screen), "pt-br"))
        if problem := _strip_problem(screen, "pt-br"):
            problems.append(problem)
        if scenario.current_message is not opened or carried != _pictures(screen):
            problems.append(f"the setup's message carries {carried}")
    await scenario.finish()

    assert not problems, _reported(problems)
    assert [number for number, _count in counted] == [2, 1, 2]
    assert len({count for _number, count in counted}) == 1


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_setup_counts_one_step_at_a_time_from_the_intro_to_the_review(
    path, locale, scenario_factory, deps
):
    """M stays the same along a setup; N reads 1 on the intro and moves one step at
    a time; on a setup that reaches the review N reads M there, every step between
    shown."""
    walk = await _walk(path, locale, scenario_factory, deps)
    counted = [(screen, _counter(_footer(screen), locale)) for screen in walk.cards]
    counters = [(screen, counter) for screen, counter in counted if counter]
    numbers = [number for _screen, (number, _count) in counters]
    totals = {count for _screen, (_number, count) in counters}
    on_review = {
        position for screen, (position, _m) in counters if walk.place(screen) == "last"
    }
    jumps = [
        (current, following)
        for current, following in zip(numbers, numbers[1:])
        if abs(following - current) > 1
    ]

    assert counters, "no screen of the setup counts its step"
    assert len(totals) == 1, (
        f"M changes along the setup: {[total for _s, total in counters]}"
    )
    assert numbers[0] == 1, f"the setup opens on step {numbers[0]}"
    assert not jumps, f"N skips a step: {numbers}"
    if on_review:
        assert on_review == totals, f"the review reads {on_review} of {totals}"
        assert set(numbers) == set(range(1, max(totals) + 1)), f"steps shown {numbers}"


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_buttons_below_a_setup_screen_are_the_ones_its_place_offers(
    path, locale, scenario_factory, deps
):
    """The intro offers Configurar (blue); a step Avançar (blue) and Voltar (grey),
    after Pré-visualizar (grey) where its card declares one, as on release/v1 (round
    2); a screen a step opens, Voltar; the review Confirmar (green) and Voltar, after
    Pré-visualizar (grey) only where the review declares one."""
    walk = await _walk(path, locale, scenario_factory, deps)
    back = (ml("buttons.back.label", locale), "secondary")
    confirm = [(ml("buttons.confirm.label", locale), "success"), back]
    preview = (ml("buttons.preview.label", locale), "secondary")
    step = [(ml("buttons.done.label", locale), "primary"), back]
    offered = {
        "intro": [[(ml("buttons.configure.label", locale), "primary")]],
        "step": [step],
        "previewed": [[preview, *step]],
        "opened": [[back]],
        "last": [confirm, [preview, *confirm]] if walk.review.preview else [confirm],
    }

    wrong = []
    for screen in walk.cards:
        place = walk.place(screen)
        if place == "step" and not _opens_the_next_step(screen):
            place = "opened"
        drawn = walk.step(screen)
        if place == "step" and isinstance(drawn, CardStep) and drawn.previewed():
            place = "previewed"
        if _drawn_below(screen) not in offered[place]:
            wrong.append(f"{walk.label(screen)} {place}: {_drawn_below(screen)}")
    assert not wrong, _reported(wrong)


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_no_setup_screen_offers_cancelar(path, locale, scenario_factory, deps):
    """The admin leaves a setup by leaving its message: no Cancelar, inside the card
    or below it, on any screen of the setup."""
    walk = await _walk(path, locale, scenario_factory, deps)
    cancel = ml("buttons.cancel.label", locale)

    offered = [
        walk.label(screen)
        for screen in walk.setup
        for button in _every(screen.components)
        if button["type"] == BUTTON
        and (button.get("label") == cancel or _action(button) == "cancel")
    ]
    assert not offered, f"Cancelar offered on:\n{_reported(offered)}"


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_asterisk_marks_only_an_empty_required_field(
    path, locale, scenario_factory, deps
):
    """A marked field reads empty on every screen; on the first draw of a card that
    asks for an optionals page every field that reads empty is a required one, so it
    carries the mark (a field that can stay empty belongs to that page)."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems = [
        f"{walk.label(screen)} {item.first!r}: marked, not empty"
        for screen in walk.cards
        for item in _items(screen)
        if _marked(item, locale) and not _reads_empty(item, locale)
    ]
    problems += [
        f"{walk.label(screen)} {item.first!r}: empty, not marked"
        for screen in _first_steps(walk)
        if _pages_its_optionals(walk.step(screen))
        for item in _items(screen)
        if _reads_empty(item, locale) and not _marked(item, locale)
    ]
    assert not problems, _reported(problems)


def _marked_optional(screens: Sequence[Shown], locale: str) -> set[str]:
    """The labels the screens read "(opcional)" after, outside their bold."""
    mark = re.escape(ml("texts.setup_frame.optional_mark", locale))
    after = re.compile(rf"\*\*(?P<label>[^*\n]+)\*\*{mark}")
    return {
        found.group("label")
        for screen in screens
        for part in screen.card
        for found in after.finditer(_texts(part))
    }


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_review_marks_optional_what_the_card_marks(
    path, locale, scenario_factory, deps
):
    """The owner's request (step 52 round 5): a field its card reads "(opcional)"
    after (a card with no optionals page, today Cargos Automáticos' bots' roles and
    roles by time) read bare on the review. Guaranteed: on the review such a field
    reads "(opcional)" after its label too, outside the bold, and no other does."""
    walk = await _walk(path, locale, scenario_factory, deps)
    reviews = [screen for screen in walk.cards if walk.place(screen) == "last"]
    steps = [screen for screen in walk.cards if walk.place(screen) == "step"]
    on_cards = _marked_optional(steps, locale)
    reviewed = "\n".join(_texts(part) for screen in reviews for part in screen.card)

    shown = {label for label in on_cards if f"**{label}" in reviewed}
    assert _marked_optional(reviews, locale) == shown


@pytest.mark.parametrize("path,locale", PANELS)
async def test_the_panel_marks_nothing_optional(path, locale, scenario_factory, deps):
    """The owner's request (step 52 round 5): the review marks what can stay empty,
    the panel does not, its edits' own cards apart."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    marked = _marked_optional(
        [
            screen
            for screen in _shown(scenario)
            if not _framed_edit(screen, path.form, locale)
        ],
        locale,
    )
    assert not marked


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_optionals_page_holds_only_the_fields_that_can_stay_empty(
    path, locale, scenario_factory, deps
):
    """The optionals page shows at least one field, each empty when the page first
    opens, and never the asterisk."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems, opened = [], set()
    for page in (screen for screen in walk.cards if _is_optionals(screen, locale)):
        items = _items(page)
        if not items:
            problems.append(f"{walk.label(page)} holds no field")
        for item in items:
            if _marked(item, locale):
                problems.append(f"{walk.label(page)} {item.first!r}: marked")
            if page.step not in opened and not _reads_empty(item, locale):
                problems.append(f"{walk.label(page)} {item.first!r}: opens filled")
        opened.add(page.step)
    assert not problems, _reported(problems)


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_setup_screen_is_within_discord_limits(
    path, locale, scenario_factory, deps
):
    """No custom id twice, at most 40 components and 4000 characters of text:
    Discord refuses the whole message otherwise."""
    walk = await _walk(path, locale, scenario_factory, deps)

    problems = []
    for screen in walk.setup:
        parts = list(_every(screen.components))
        ids = [part["custom_id"] for part in parts if part.get("custom_id")]
        text = sum(len(part["content"]) for part in parts if part["type"] == TEXT)
        if len(ids) != len(set(ids)):
            problems.append(f"{walk.label(screen)} repeats a custom id")
        if len(parts) > MAX_COMPONENTS:
            problems.append(f"{walk.label(screen)} holds {len(parts)} components")
        if text > MAX_TOTAL_TEXT:
            problems.append(f"{walk.label(screen)} holds {text} characters")
    assert not problems, _reported(problems)


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_the_frame_and_each_step_line_keep_to_their_budget(
    path, locale, scenario_factory, deps
):
    """What the command does fits two phone lines (150 characters); a step's
    subtitle has one line under it, of 100 characters at most."""
    walk = await _walk(path, locale, scenario_factory, deps)

    long = {}
    for screen in walk.cards:
        header = _header(screen) or {}
        texts = [part["content"] for part in header.get("components") or ()]
        if len(texts) > 1 and len(texts[1]) > DESCRIPTION_BUDGET:
            long["the frame"] = f"says what the command does in {len(texts[1])}"
        subtitle = _subtitle(screen)
        if not (subtitle and _opens_the_next_step(screen)):
            continue
        heading, *lines = subtitle.split("\n")
        if len(lines) > 1 or any(len(line) > STEP_LINE_BUDGET for line in lines):
            long[heading] = f"has the lines {[len(line) for line in lines]} under it"
    assert not long, "\n".join(f"{where} {what}" for where, what in long.items())


def _quoted_alone(screen: Shown, typed: frozenset[str] = frozenset()) -> list[str]:
    """Every value of one line the card quotes alone under a label led by an emoji,
    but a line the admin typed (`_one_line_labels`)."""
    found = []
    for part in _every(screen.card):
        if part["type"] != TEXT:
            continue
        for match in UNDER.finditer(part["content"]):
            if _is_emoji(match.group("emoji")) and match.group("label") not in typed:
                found.append(match.group(0).strip())
    return found


def _typed_beside(screen: Shown, typed: frozenset[str]) -> list[str]:
    """Every line the admin typed that sits beside its label, not under it."""
    return [
        match.group(0)
        for part in _every(screen.card)
        if part["type"] == TEXT
        for match in BESIDE.finditer(FENCED.sub("", part["content"]))
        if match.group("label") in typed
    ]


def _one_message_fenced(screen: Shown) -> list[str]:
    """Every code block of messages that holds one message."""
    return [
        block.group(0)
        for part in _every(screen.components)
        if part["type"] == TEXT
        for block in FENCED.finditer(part["content"])
        if block.group(0).startswith("```• ") and "\n• " not in block.group(0)
    ]


def _led_by_an_emoji(screen: Shown, typed: frozenset[str] = frozenset()) -> list[str]:
    """Every value beside its label that starts with an emoji, but a value of a
    field the admin types (`_typed_labels`)."""
    return [
        match.group(0)
        for part in _every(screen.card)
        if part["type"] == TEXT
        for match in BESIDE.finditer(FENCED.sub("", part["content"]))
        if EMOJI.match(match.group("value")) and match.group("label") not in typed
    ]


@pytest.mark.parametrize("path,locale", SETUPS)
async def test_every_value_of_the_review_sits_beside_its_label_but_a_typed_line(
    path, locale, scenario_factory, deps
):
    """The owner's round 2 marks (step 52, t15 and t16: "esse tava melhor inline"):
    a value of one line sits beside its label on the review, `<emoji> **Label:**
    value`, never quoted alone under it, and never starts with an emoji (a list and
    several messages' code block stay under their label). His round 6 marks (v40):
    a line the admin typed in a modal of one input reads quoted under its bare
    label, as the step and a message to the member draw it."""
    walk = await _walk(path, locale, scenario_factory, deps)
    typed = _typed_labels(walk.definition.steps, locale)
    one_line = _one_line_labels(walk.definition.steps, locale)

    found = [
        f"{walk.label(screen)} {line!r}"
        for screen in walk.cards
        if walk.place(screen) == "last"
        for line in (
            *_quoted_alone(screen, one_line),
            *_typed_beside(screen, one_line),
            *_led_by_an_emoji(screen, typed),
        )
    ]
    assert not found, _reported(found)


@pytest.mark.parametrize("path,locale", PANELS)
async def test_every_value_of_the_panel_sits_beside_its_label_but_a_typed_line(
    path, locale, scenario_factory, deps
):
    """The owner's round 2 marks (step 52, t29 and t30: "inline tava melhor"): the
    panel and every screen it opens, but a step's card, write a value of one line
    beside its label, never quoted alone under a label led by an emoji, and never
    led by an emoji itself. His round 6 marks (v40): a line the admin typed in a
    modal of one input reads quoted under its bare label, as the step draws it."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()
    steps = registry.get(path.form).steps
    typed, one_line = _typed_labels(steps, locale), _one_line_labels(steps, locale)

    found = [
        f"{path.name} #{screen.seq} {line!r}"
        for screen in _shown(scenario)
        if not _framed_edit(screen, path.form, locale)
        for line in (
            *_quoted_alone(screen, one_line),
            *_typed_beside(screen, one_line),
            *_led_by_an_emoji(screen, typed),
        )
    ]
    assert not found, _reported(found)


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_one_message_reads_quoted_and_only_several_in_a_code_block(
    path, locale, scenario_factory, deps
):
    """The owner's round 6 marks (step 52, v40): a notice's one message, Keiko's or
    the admin's, read in a code block on its step, its review and its panel, where
    reaction roles' "Mensagem para o usuário" reads quoted under its label.
    Guaranteed: no screen of a setup or a panel draws a code block holding one
    message; one message reads quoted, several in their code block."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    found = [
        f"{path.name} #{screen.seq} ({screen.step}) {block!r}"
        for screen in _shown(scenario)
        for block in _one_message_fenced(screen)
    ]
    assert not found, _reported(found)


@pytest.mark.parametrize("path,locale", PANELS)
async def test_the_panel_draws_its_operations_as_an_actions_category(  # noqa: C901
    path, locale, scenario_factory, deps
):
    """The owner's round 2 marks (step 52): no Ações button under the panel; a
    feature's own operations are a `### Ações` category inside the card, each
    operation a row of its bold name, what it does in subtext and its button beside,
    whose emoji is drawn only on the button (round 3, t10 and t30: the emoji twice);
    the settings above read as its sibling, under a heading of their own
    (`### Configurações` when their first block has none, t10)."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()
    removed = "Ações" if locale == "pt-br" else "Actions"
    heading = f"### {ml('texts.panel_actions.title', locale)}"

    problems = []
    for screen in _shown(scenario):
        label = f"{path.name} #{screen.seq}"
        if any(button.get("label") == removed for button in screen.below):
            problems.append(f"{label} draws an Ações button")
        card = screen.card
        starts = [index for index, part in enumerate(card) if _texts(part) == heading]
        body = [part for part in card[1:] if part["type"] in (TEXT, SECTION)]
        if starts and (not body or not _texts(body[0]).startswith("### ")):
            problems.append(f"{label} draws Ações under settings with no heading")
        for start in starts:
            rows = [part for part in card[start + 1 :] if part["type"] == SECTION]
            if not rows:
                problems.append(f"{label} draws Ações with no operation")
            for row in rows[:1]:
                name, *rest = _texts(row).split("\n")
                beside = row.get("accessory") or {}
                emoji = (beside.get("emoji") or {}).get("name") or ""
                if not re.fullmatch(r"\*\*[^*]+\*\*", name):
                    problems.append(f"{label} operation named {name!r}")
                if not rest or not rest[0].startswith("-# "):
                    problems.append(f"{label} operation {_texts(row)!r}")
                if beside.get("type") != BUTTON:
                    problems.append(f"{label} operation without its button beside")
                if emoji and emoji in _texts(row):
                    problems.append(f"{label} operation draws {emoji} twice")
    assert not problems, _reported(problems)


def _emojis_drawn(screen: Shown) -> list[str]:
    """The emojis a screen draws itself: in its texts, but a value and the preview
    of a message the server will post (a quoted line, a value beside its label or a
    code block: the message's own content, never the screen's), on its buttons (a
    button repeated with its label once) and in the option a select shows."""
    drawn, buttons = [], set()
    for part in _every(screen.components):
        if part["type"] == TEXT:
            for line in FENCED.sub("", part["content"]).split("\n"):
                if not line.startswith(">"):
                    drawn += EMOJI.findall(INLINE_VALUE.sub(r"\1", line))
        elif part["type"] == BUTTON:
            emoji = (part.get("emoji") or {}).get("name") or ""
            if emoji and (part.get("label"), emoji) not in buttons:
                buttons.add((part.get("label"), emoji))
                drawn.append(emoji)
        for option in part.get("options") or ():
            if option.get("default"):
                drawn += EMOJI.findall(option.get("label") or "")
                drawn += [(option.get("emoji") or {}).get("name") or ""]
    return [emoji for emoji in drawn if emoji]


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_no_screen_draws_an_emoji_twice(path, locale, scenario_factory, deps):
    """Broke as: the panel of Bloqueio de Links drew the magnifier three times (an
    operation's name, its button and the closing note's heading), auto roles'
    operation drew 🔄 on its name and its button, the StreamElements streamer wore
    the command's 🎮, a list's heading the command's own emoji, and the paused
    YouTube Vídeos panel its ▶️ on its title and on Despausar (an arrow the check
    did not read as an emoji until round 4). Shared behaviour: the panel's
    operations (`manager._operations`), its buttons (`manager.panel_buttons`), the
    summaries' lines (`summary.row_line`) and every form's `emoji`. Consumer that
    exposed it: the owner's round 2 marks of step 52 (t30: "emoji lupa duplicado"),
    then every command. Guaranteed: no setup screen, panel or screen a panel opens draws the
    same emoji twice outside its values and the previews of a message the server
    will post, a button repeated with its label counted once."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    twice = []
    for screen in _shown(scenario):
        counted = Counter(_emojis_drawn(screen))
        twice += [
            f"{path.name} #{screen.seq} ({screen.step}) {emoji} x{count}"
            for emoji, count in counted.items()
            if count > 1
        ]
    assert not twice, _reported(twice)


def _labelled_under_a_heading(screen: Shown) -> list[str]:
    """Every line of a text, labelled and led by an emoji, under the text's first
    line when that line heads the block with an emoji of its own, not when it is the
    label of the one quoted line under it."""
    found = []
    for part in _every(screen.components):
        if part["type"] != TEXT:
            continue
        content = FENCED.sub("", part["content"])
        head, *lines = content.split("\n")
        if not (HEADING.match(head) and EMOJI.search(head)) or UNDER.match(content):
            continue
        found += [
            line
            for line in lines
            if (labelled := LABELLED.match(line)) and _is_emoji(labelled["emoji"])
        ]
    return found


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_no_line_under_an_emoji_heading_wears_an_emoji(
    path, locale, scenario_factory, deps
):
    """Broke as: Bloqueio de Links' Exceções, headed by its 🛡️, quoted its four
    settings each led by an emoji of its own (#️⃣ 🏷️ 🔗 📌) on the optionals page,
    and its channels and roles screen did the same under its 🔓. Shared behaviour:
    the lines a card `group` section and a `selects` section of several selects
    draw under their heading (`_held_lines` and `_selects_preview` in
    `configuration_card.py`). Consumer that exposed it: block_links (step 52 round
    3 critic, M4). Guaranteed: a block whose heading carries an emoji draws the
    labels under it with none, so each block wears one emoji, on its heading."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    found = [
        f"{path.name} #{screen.seq} ({screen.step}) {line!r}"
        for screen in _shown(scenario)
        for line in _labelled_under_a_heading(screen)
    ]
    assert not found, _reported(found)


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_no_screen_draws_an_emoji_shortcode(path, locale, scenario_factory, deps):
    """Broke as: the notices' lists led their title with `:busts_in_silhouette:`,
    which a bot's message shows as typed, so the review and the panel read
    ":busts_in_silhouette: **Notificações:**" on Discord. Shared behaviour: a form's
    `emoji`, drawn as written by the summaries (`summary.row_line`). Consumer that
    exposed it: notifications_twitch, notifications_youtube_video,
    notifications_youtube_live and notifications_kick. Guaranteed: no text of a
    setup screen, of the panel or of a screen it opens holds a `:shortcode:`."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    found = [
        f"{path.name} #{screen.seq} {match!r}"
        for screen in _shown(scenario)
        for part in _every(screen.components)
        if part["type"] == TEXT
        for match in SHORTCODE.findall(part["content"])
    ]
    assert not found, _reported(found)


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_no_card_draws_two_dividers_in_a_row(
    path, locale, scenario_factory, deps
):
    """Broke as: once the review drew no subtitle (round 2), the frame's divider and
    the divider over its first block sat one under the other. Shared behaviour: a
    panel block's row (`card_row` in `app/ui/embed.py`) under the setup frame
    (`views._frame`). Consumer that exposed it: every review. Guaranteed: a card
    never draws two dividers in a row."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    doubled = [
        f"{path.name} #{screen.seq} ({screen.step})"
        for screen in _shown(scenario)
        if any(
            first["type"] == second["type"] == SEPARATOR
            for first, second in zip(screen.card, screen.card[1:])
        )
    ]
    assert not doubled, _reported(doubled)


@pytest.mark.parametrize("form,locale", PICTURED_INTROS)
async def test_the_intro_carries_its_picture_once_in_the_setup_language(
    form, locale, scenario_factory
):
    """Under its step strip, the intro draws its picture of the feature at work, the
    one of the setup's language, from its link or, while Keiko keeps none, from a
    file its message carries; the first step draws no picture beside its strip and
    its message carries no other file, and Voltar back to the intro draws the
    picture once again."""
    named = Path(_intro_of(registry.get(form)).media)
    own = f"{named.stem}.{locale}{named.suffix}"
    scenario = await scenario_factory(locale=locale).start(form)

    def beside_the_strip() -> list[str]:
        screen = _shown(scenario)[-1]
        drawn = _under_the_strip(screen)
        carried = [file.filename for file in scenario.current_message.attachments]
        assert set(carried) <= {_strip(screen), *drawn}, f"it carries {carried}"
        return drawn

    drawn = [beside_the_strip()]
    await scenario.configure()
    drawn.append(beside_the_strip())
    await scenario.go_back()
    drawn.append(beside_the_strip())

    assert drawn == [[own], [], [own]]


HYPHENATED = re.compile(r"\w-(?!⁠)\w")


@pytest.mark.parametrize("path,locale", [*SETUPS, *PANELS])
async def test_no_heading_breaks_inside_a_hyphenated_word(
    path, locale, scenario_factory, deps
):
    """Broke as: the frame of Mensagens de Boas-Vindas read "Configurando Mensagens
    de Boas-" over "Vindas" on eight screens, Discord breaking the line after the
    hyphen beside Keiko's picture. Shared behaviour: the `## ` headings a card draws
    (`card_header` in `app/ui/embed.py`, the subtitle in `views._frame`). Consumer
    that exposed it: welcome_messages (step 52 round 4 critic, BW-1). Guaranteed: a
    hyphen inside a word of a `## ` heading is joined to the word after it by a word
    joiner, so the line breaks before the whole word, never after its hyphen."""
    scenario = await path.run(scenario_factory, deps, locale)
    await scenario.finish()

    broken = [
        f"{path.name} #{screen.seq} {line!r}"
        for screen in _shown(scenario)
        for part in _every(screen.components)
        if part["type"] == TEXT
        for line in part["content"].split("\n")
        if line.startswith("## ") and HYPHENATED.search(line)
    ]
    assert not broken, _reported(broken)
