"""Keiko's design catalog: `app/design/tokens.yml`, one file per component under
`app/design/components/`, `app/design/flows.yml` and `app/design/styles.yml`, read
once at boot. It loads; a
file its schema refuses, or a name it reads that the catalog does not hold, is refused
naming the file and the closest name; and every reference a file makes resolves: its
buttons in `app/languages/buttons.yml`, its copy keys in both locales, the code that
draws it and the tests that pin its rules. Every check runs over every file."""

import ast
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import get_args

import pytest
import yaml

from app.core import design
from app.core.commands import REPOSITORY, strict_yaml
from app.forms.form.components import SetupPlace
from tests.behavioral.harness.copy_keys import texts_by_key

pytestmark = pytest.mark.unit

COMPONENT_FILES = sorted(design.COMPONENTS.glob("*.yml"))
RULED_FILES = [design.TOKENS, *COMPONENT_FILES, design.FLOWS]
COMPONENT = """\
name: fixture
docs:
  title: Fixture
  category: display
  description: A component written for this test.
  when_to_use: The tests of the catalog.
  notes: Nothing.
keiko:
  tokens:
    color: danger
    image: null
  actions:
  - group: below
    items:
    - name: back
interface:
  slots:
  - name: title
    type: text
    style: title
  variants: []
  source:
    files: [app/forms/form/form.py:delete_screen]
"""
FLOWS = """\
flows:
- name: fixture
  docs:
    title: Fixture
    description: A flow written for this test.
  interface:
    steps:
    - component: fixture
      description: The one screen.
"""
STYLES = """\
docs:
  description: A catalog of styles written for this test.
  fields:
  - name: One value
    component: fixture
    on_step: quoted
    on_review: beside its label
    why: it is short
    proven_by: this test
    when_to_use: always
  colons: Beside its label.
  reviews: []
  panel: As the review.
"""
Write = Callable[..., None]


def _ids(paths: list[Path]) -> list[str]:
    return [path.relative_to(REPOSITORY).as_posix() for path in paths]


@pytest.fixture
def catalog_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Write]:
    """Point the catalog at files written under a temporary folder, read through a
    cache of their own, so the real catalog, read once per process, stays read."""
    folder = tmp_path / "design"
    monkeypatch.setattr(design, "TOKENS", folder / "tokens.yml")
    monkeypatch.setattr(design, "COMPONENTS", folder / "components")
    monkeypatch.setattr(design, "FLOWS", folder / "flows.yml")
    monkeypatch.setattr(design, "STYLES", folder / "styles.yml")
    monkeypatch.setattr(design, "catalog", cache(design.catalog.__wrapped__))

    def write(
        component: str = COMPONENT, flows: str = FLOWS, styles: str = STYLES
    ) -> None:
        (folder / "components").mkdir(parents=True, exist_ok=True)
        tokens = (REPOSITORY / "app" / "design" / "tokens.yml").read_text("utf-8")
        (folder / "tokens.yml").write_text(tokens, encoding="utf-8")
        (folder / "components" / "fixture.yml").write_text(component, "utf-8")
        (folder / "flows.yml").write_text(flows, encoding="utf-8")
        (folder / "styles.yml").write_text(styles, encoding="utf-8")

    yield write
    monkeypatch.undo()


def test_the_catalog_reads_every_file_of_app_design_once():
    catalog = design.catalog()

    assert sorted(catalog.components) == [path.stem for path in COMPONENT_FILES]
    assert design.catalog() is catalog
    assert design.tokens() is catalog.tokens


CATALOG_FILES = sorted((REPOSITORY / "app" / "design").rglob("*.yml"))


def _values(node: yaml.Node) -> Iterator[yaml.Node]:
    if isinstance(node, yaml.MappingNode):
        for _key, value in node.value:
            yield from _values(value)
    elif isinstance(node, yaml.SequenceNode) and node.flow_style:
        yield node
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _values(item)
    elif isinstance(node, yaml.ScalarNode) and node.style not in ("|", ">"):
        yield node


@pytest.mark.parametrize("path", CATALOG_FILES, ids=lambda path: path.name)
def test_no_value_of_the_catalog_is_cut_short_by_a_comment(path: Path):
    """A ` #` left unquoted in a sentence once turned the rest of it into a YAML
    comment, and the page and the bot read the sentence cut; a value, or a list
    written on one line, must end its line."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    cut = [
        f"{path.name}:{node.end_mark.line + 1}"
        for node in _values(yaml.compose(text))
        if lines[node.end_mark.line][node.end_mark.column :].strip()
    ]

    assert cut == []


def test_a_written_catalog_loads(catalog_files: Write):
    catalog_files()

    assert design.row("fixture", "below")[0].name == "back"
    assert design.catalog().flows["fixture"].interface.steps[0].component == "fixture"


@pytest.mark.parametrize(
    "broken, says",
    [
        pytest.param("name: [unclosed\n", "", id="broken-yaml"),
        pytest.param(COMPONENT + "colour: red\n", "colour", id="unknown-key"),
        pytest.param(
            COMPONENT.replace("color: danger", "color: red"), "color", id="color"
        ),
        pytest.param(
            COMPONENT.replace("style: title", "style: heading"),
            "style",
            id="text-style",
        ),
        pytest.param(
            COMPONENT.replace("name: back", "name: bakc"),
            "keiko.actions.below[0] names the button 'bakc', which "
            "app/design/tokens.yml does not hold; did you mean back?",
            id="row-button",
        ),
        pytest.param(
            COMPONENT.replace(
                "    - name: back\n", "    - name: back\n      feature: true\n"
            ),
            "the place of a feature's buttons names no button or look",
            id="feature-place-naming-a-button",
        ),
        pytest.param(
            COMPONENT.replace("    - name: back\n", "    - description: Nothing.\n"),
            "a row's button names its button of buttons.yml",
            id="row-button-without-a-name",
        ),
        pytest.param(
            COMPONENT.replace("name: fixture", "name: fixtures"),
            "name is 'fixtures'; a component's name is its file's, 'fixture'",
            id="name-not-its-file",
        ),
        pytest.param(
            COMPONENT.replace(
                "  - group: below", "  - group: below\n    items: []\n  - group: below"
            ),
            "keiko.actions names below more than once",
            id="row-twice",
        ),
        pytest.param(
            COMPONENT.replace(
                "    style: title\n",
                "    style: title\n    content: [texts.empty_value]\n",
            ),
            "interface.source.content lists no texts.empty_value",
            id="slot-content-not-listed",
        ),
    ],
)
def test_a_component_file_the_catalog_cannot_read_is_refused_naming_it(
    catalog_files: Write, broken: str, says: str
):
    catalog_files(component=broken)

    with pytest.raises(design.DesignError) as refused:
        design.catalog()

    assert "fixture.yml" in str(refused.value)
    assert says in str(refused.value)


def test_a_flow_naming_a_component_no_file_declares_names_the_closest(
    catalog_files: Write,
):
    catalog_files(flows=FLOWS.replace("component: fixture", "component: fixtur"))

    with pytest.raises(design.DesignError) as refused:
        design.catalog()

    assert "flows.yml" in str(refused.value)
    assert "did you mean fixture" in str(refused.value)


def test_a_style_naming_a_component_no_file_declares_names_the_closest(
    catalog_files: Write,
):
    catalog_files(styles=STYLES.replace("component: fixture", "component: fixtur"))

    with pytest.raises(design.DesignError) as refused:
        design.catalog()

    assert "styles.yml" in str(refused.value)
    assert "did you mean fixture" in str(refused.value)


def test_a_component_no_file_declares_is_refused_naming_its_file_and_the_closest():
    known = COMPONENT_FILES[0].stem

    with pytest.raises(design.DesignError) as refused:
        design.component(known[:-1])

    assert f"app/design/components/{known[:-1]}.yml" in str(refused.value)
    assert f"did you mean {known}" in str(refused.value)


@pytest.mark.parametrize(
    "read, known",
    [
        pytest.param(design.colour, "brand", id="colour"),
        pytest.param(design.picture, "nerd", id="picture"),
        pytest.param(design.markdown_of, "subtitle", id="text-role"),
        pytest.param(design.platform_colour, "twitch", id="platform"),
        pytest.param(design.paint, "canvas", id="paint"),
        pytest.param(design.button, "history", id="button"),
    ],
)
def test_a_token_tokens_yml_lacks_is_refused_naming_the_closest(
    read: Callable[[str], object], known: str
):
    with pytest.raises(design.DesignError, match=f"tokens.yml: .*did you mean {known}"):
        read(known[:-1])


@pytest.mark.parametrize(
    "names, tokens",
    [
        pytest.param(
            design.ColourName,
            lambda: design.tokens().keiko.colors.by_name(),
            id="colours",
        ),
        pytest.param(
            design.PictureName, lambda: dict(design.tokens().keiko.images), id="images"
        ),
        pytest.param(
            design.TextRole,
            lambda: dict(design.tokens().keiko.text_styles),
            id="text-styles",
        ),
    ],
)
def test_every_token_name_the_code_may_read_is_a_token_of_its_kind(
    names: object, tokens: Callable[[], dict[str, object]]
):
    assert get_args(names) == tuple(tokens())


def test_a_picture_colour_is_read_solid_or_laid_over_as_tokens_yml_writes_it():
    """Six hex digits are a solid colour and eight a colour laid over what is under
    it; reading one as the other is refused, so no cover is lost or invented."""
    assert design.paint_over("veil") == (14, 16, 20, 180)
    assert design.paint("canvas") == (30, 33, 38)
    with pytest.raises(design.DesignError, match="'veil' is laid over"):
        design.paint("veil")
    with pytest.raises(design.DesignError, match="'canvas' is solid"):
        design.paint_over("canvas")


def test_every_picture_colour_is_read_by_the_painter():
    """A colour of the pictures that no `paint` or `paint_over` of `app/` reads is a
    colour nothing paints."""
    read = {
        argument.value
        for _path, node in _calls()
        if _called(node) in ("paint", "paint_over")
        for argument in node.args
        if isinstance(argument, ast.Constant)
    }

    assert sorted(set(design.tokens().keiko.colors.paint) - read) == []


def test_every_button_look_is_a_button_of_the_shared_buttons():
    path = REPOSITORY / "app" / "languages" / "buttons.yml"
    buttons = strict_yaml(path.read_text(encoding="utf-8"), path.name)

    assert sorted(set(design.tokens().keiko.buttons) - set(buttons)) == []


@pytest.mark.parametrize("path", COMPONENT_FILES, ids=_ids(COMPONENT_FILES))
def test_every_copy_key_a_component_names_reads_in_both_locales(path: Path):
    named = design.component(path.stem).interface.source.content
    texts = texts_by_key()

    missing = [
        key
        for key in named
        if key not in texts and not any(known.startswith(f"{key}.") for known in texts)
    ]
    assert missing == [], f"{path.name} names copy no file writes"


@pytest.mark.parametrize("path", COMPONENT_FILES, ids=_ids(COMPONENT_FILES))
def test_every_function_a_component_names_draws_in_the_code(path: Path):
    found = design.component(path.stem)

    files = found.interface.source.files
    missing = [where for where in files if not _defined(*where.split(":", 1))]
    assert missing == [], f"{path.name} names code that does not exist"


@pytest.mark.parametrize("path", RULED_FILES, ids=_ids(RULED_FILES))
def test_every_test_a_rule_names_exists(path: Path):
    rules = _rules(path)

    missing = [
        test
        for rule in rules
        for test in rule.by
        if "::" not in test or not _defined(*test.split("::", 1))
    ]
    assert missing == [], f"{path.name} pins its rules on tests that do not exist"


def _rules(path: Path) -> list[design.Rule]:
    catalog = design.catalog()
    if path == design.TOKENS:
        return list(catalog.tokens.interface.tests)

    if path == design.FLOWS:
        return [
            rule for flow in catalog.flows.values() for rule in flow.interface.tests
        ]
    return list(design.component(path.stem).interface.tests)


def _defined(module: str, name: str) -> bool:
    """Whether the file `module` defines `name`: a function or a class, `Class.method`
    or `Class::method`, a test's parameters in brackets left out."""
    source = REPOSITORY / module
    if not source.is_file():
        return False

    parts = name.partition("[")[0].replace("::", ".").split(".")
    scope: list[ast.stmt] = ast.parse(source.read_text(encoding="utf-8")).body
    for part in parts:
        found = next((node for node in scope if _named(node) == part), None)
        if found is None:
            return False

        scope = found.body if isinstance(found, ast.ClassDef) else []
    return True


def _named(node: ast.stmt) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    return ""


READERS = {
    "button_row": 2,
    "component": 1,
    "component_accent": 1,
    "component_picture": 1,
    "look": 3,
    "one_button": 3,
    "option_style": 1,
    "row": 2,
}
"""The calls that read the catalog by a component's id, by how many of their first
arguments name it: the component, then a row of it, then a button of that row."""
CHOICE_ROWS = ("option", "chosen")
APP = REPOSITORY / "app"


def _literals(node: ast.expr) -> list[str] | None:
    """The strings an argument can be: a literal, or both sides of a conditional of
    literals; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]

    if isinstance(node, ast.IfExp):
        body, orelse = _literals(node.body), _literals(node.orelse)
        return body + orelse if body is not None and orelse is not None else None
    return None


def _reads() -> list[tuple[str, int, tuple[str, ...]]]:
    """Every literal read of the catalog in `app/`: its file and line, and the
    component, row and button it names, as far as the call names them."""
    found = []
    for path, node in _calls():
        name = _called(node)
        width = READERS.get(name, 0)
        named = [_literals(argument) for argument in node.args[:width]]
        if not named or named[0] is None:
            continue
        where = (path.relative_to(REPOSITORY).as_posix(), node.lineno)
        if name == "option_style":
            found += [(*where, (named[0][0], row)) for row in CHOICE_ROWS]
            continue
        parts = [part for part in named if part is not None]
        for combination in _combinations(parts):
            found.append((*where, combination))
    return found


def _calls() -> Iterator[tuple[Path, ast.Call]]:
    """Every call written in `app/`, with its file."""
    for path in sorted(APP.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                yield path, node


def _called(node: ast.Call) -> str:
    called = node.func
    if isinstance(called, ast.Attribute):
        return called.attr
    return called.id if isinstance(called, ast.Name) else ""


def _combinations(parts: list[list[str]]) -> list[tuple[str, ...]]:
    combined: list[tuple[str, ...]] = [()]
    for choices in parts:
        combined = [(*done, choice) for done in combined for choice in choices]
    return combined


def _unresolved(names: tuple[str, ...]) -> str:
    components = design.catalog().components
    found = components.get(names[0])
    if found is None:
        return f"no component {names[0]!r}"

    rows = found.action_groups()
    if len(names) > 1 and names[1] not in rows:
        return f"no row {names[1]!r} in {names[0]}"

    if len(names) > 2 and names[2] not in {one.name for one in rows[names[1]]}:
        return f"no {names[2]!r} in {names[0]}.{names[1]}"
    return ""


def test_every_component_and_row_the_code_names_resolves():
    wrong = [
        (path, line, _unresolved(names))
        for path, line, names in _reads()
        if _unresolved(names)
    ]
    assert wrong == []


def test_every_row_of_the_catalog_is_read_by_the_code():
    """Every row is read by a call that names it, but the setup frame's, one per
    place of a setup, which setup_buttons reads by the place it is given."""
    read = {names[:2] for _path, _line, names in _reads() if len(names) > 1}
    read |= {("setup_frame", place) for place in get_args(SetupPlace)}
    rows = {
        (name, row)
        for name, found in design.catalog().components.items()
        for row in found.action_groups()
    }

    assert sorted(rows - read) == []


TOKEN_READERS = {
    "button": "",
    "button_look": "buttons.",
    "copy_button": "buttons.",
    "panel_button": "buttons.",
}
"""The calls that read a button's token by its name outside a row, by the prefix the
name takes in the literal they are given."""


def _token_reads() -> set[str]:
    """Every button token `app/` names in a literal one of `TOKEN_READERS` is given."""
    found = set()
    for _path, node in _calls():
        prefix = TOKEN_READERS.get(_called(node))
        if prefix is None:
            continue
        for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
            written = argument.value if isinstance(argument, ast.Constant) else None
            if isinstance(written, str) and written.startswith(prefix):
                found.add(written.removeprefix(prefix))
    return found


def test_every_button_token_is_read_by_a_row_or_the_code():
    """A button of tokens.yml that no row places and no code reads by name is a look
    nothing draws."""
    placed = {
        button.name
        for found in design.catalog().components.values()
        for buttons in found.action_groups().values()
        for button in buttons
    }

    unread = set(design.tokens().keiko.buttons) - placed - _token_reads()
    assert sorted(unread) == []


def test_every_place_of_a_setup_is_a_row_of_the_setup_frame():
    rows = design.component("setup_frame").action_groups()

    assert sorted(rows) == sorted(get_args(SetupPlace))
