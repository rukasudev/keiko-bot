"""Where the design page reads its data: the catalog of `app/design/`, read by its own
models in `app.core.design`, and the stories, written by the golden run and the
catalog's stories with `--stories DIR`: every golden screen's in
`<form>/<path>.<locale>.json` and every variant's in
`catalog/<component>.<variant>.<locale>.json` (each a list of drawn states), and the
variants no story shows, with their reasons, in `unshown.json`.

The page and its edit tool speak their own words for the catalog (a component's
`summary`, `anatomy`, `rows`, `rules`...); this module is the one place that maps the
catalog's keys to them (`page_component`, `page_tokens`, `page_flows`,
`page_styles`) and an edit of the page back to the key it changes (`catalog_path`),
so a key renamed in the catalog is renamed here and nowhere else in the page."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.core import design
from app.core.commands import REPOSITORY, YAML_TYPES, YamlType, strict_yaml

CATALOG = design.DESIGN
UNSHOWN = "unshown.json"
SLOT_KINDS = {"image": "picture"}
"""A slot's `type` the page names otherwise."""
TOKEN_GROUPS: dict[Any, tuple[str, ...]] = {
    "colours": ("keiko", "colors"),
    "platforms": ("keiko", "colors", "platforms"),
    "paint": ("keiko", "colors", "paint"),
    "pictures": ("keiko", "images"),
    "text": ("keiko", "text_styles"),
    "signs": ("keiko", "signs"),
    "buttons": ("keiko", "buttons"),
    "budgets": ("interface", "limits"),
    "rules": ("interface", "tests"),
}
"""Where each group of tokens the page names sits in tokens.yml."""
COMPONENT_PATHS: dict[Any, tuple[str, ...]] = {
    "name": ("docs", "title"),
    "summary": ("docs", "description"),
    "use_for": ("docs", "when_to_use"),
    "do": ("docs", "do"),
    "dont": ("docs", "dont"),
    "in_code": ("docs", "notes"),
    "questions": ("docs", "open_questions"),
    "accent": ("keiko", "tokens", "color"),
    "picture": ("keiko", "tokens", "image"),
    "rows": ("keiko", "actions"),
    "picked_by": ("interface", "props"),
    "anatomy": ("interface", "slots"),
    "variants": ("interface", "variants"),
    "rules": ("interface", "tests"),
    "engine": ("interface", "source", "entry"),
    "drawn_by": ("interface", "source", "files"),
    "copy_keys": ("interface", "source", "content"),
}
"""Where each field the page names sits in a component's file."""
FIELDS: dict[Any, str] = {
    "hex": "$value",
    "url": "$value",
    "use": "$description",
    "says": "description",
    "pinned_by": "by",
    "id": "name",
    "kind": "type",
    "role": "style",
    "copy_keys": "content",
    "keys": "props",
    "at": "name",
}
"""A field of a token or of a list's item the page names otherwise; a rule's `says`
is its `rule`."""
NAMED = {"rows": "group", "variants": "name"}
"""The page's maps that the catalog writes as lists, by the key that names an item."""

Plain = dict[str, Any]
Story = Mapping[str, Any]


@dataclass(frozen=True)
class Catalog:
    """The catalog as plain data: the tokens, every component and every flow by id,
    and the field and screen catalog, each validated by its model and dumped with its
    defaults."""

    tokens: Plain
    components: Mapping[str, Plain]
    flows: Mapping[str, Plain]
    styles: Plain = field(default_factory=dict)


@dataclass(frozen=True)
class Stories:
    """Every drawn state of every golden path and of every variant's story, and each
    variant no story shows with its reason."""

    items: tuple[Story, ...]
    unshown: Mapping[str, str] = field(default_factory=dict)

    def golden(self) -> tuple[Story, ...]:
        """The drawn states of the golden paths."""
        return tuple(story for story in self.items if "variant" not in story)

    def variants(self) -> tuple[Story, ...]:
        """The drawn states of the variants' stories."""
        return tuple(story for story in self.items if "variant" in story)


def kinds() -> tuple[YamlType, ...]:
    """The YAML types of the catalog's files."""
    root = CATALOG.relative_to(REPOSITORY).as_posix() + "/"
    return tuple(kind for kind in YAML_TYPES if kind.files.startswith(root))


def kind_of(path: Path) -> YamlType:
    """The catalog type the file at `path` belongs to, by where it sits in a folder
    laid out like `app/design/`."""
    for kind in kinds():
        if path.match("/".join(Path(kind.files).parts[-2:])):
            return kind
    raise LookupError(f"{path} is no file of the design catalog")


def model_of(path: Path) -> type[BaseModel]:
    """The model that validates the catalog file at `path`."""
    model = kind_of(path).model()
    assert model is not None
    return model


def files() -> tuple[Path, ...]:
    """Every file of the catalog, sorted by path."""
    return tuple(path for kind in kinds() for path in kind.paths())


def shown(path: Path) -> str:
    """`path` as the page and the tool name it: from the repository's root when it
    is inside it."""
    resolved = path.resolve()
    if resolved.is_relative_to(REPOSITORY):
        return resolved.relative_to(REPOSITORY).as_posix()
    return resolved.as_posix()


def read(path: Path) -> Any:
    """The raw document of one catalog file, read strictly."""
    return strict_yaml(path.read_text(encoding="utf-8"), path.name)


def validated(path: Path, document: Any) -> Plain:
    """`document` validated as the file at `path`, dumped with its defaults."""
    model = model_of(path)
    dumped: Plain = model.model_validate(document).model_dump(mode="json")
    return dumped


def catalog(folder: Path = CATALOG) -> Catalog:
    """The catalog laid out in `folder` like `app/design/`, in the page's words; the
    bot's own, its every name checked by `design.catalog()`, when `folder` is
    `app/design/`."""
    if folder.resolve() == CATALOG.resolve():
        design.catalog.cache_clear()
        design.catalog()
    tokens = validated(folder / "tokens.yml", read(folder / "tokens.yml"))
    components = {
        path.stem: page_component(validated(path, read(path)))
        for path in sorted((folder / "components").glob("*.yml"))
    }
    flows = validated(folder / "flows.yml", read(folder / "flows.yml"))
    styles = folder / "styles.yml"
    written = page_styles(validated(styles, read(styles))) if styles.exists() else {}
    return Catalog(page_tokens(tokens), components, page_flows(flows), written)


def page_component(spec: Plain) -> Plain:
    """A component validated and dumped, in the page's words."""
    docs, keiko, interface = spec["docs"], spec["keiko"], spec["interface"]
    return {
        "name": docs["title"],
        "summary": docs["description"],
        "use_for": docs["when_to_use"],
        "picked_by": [
            {"at": prop["name"], "type": prop["type"], "key": prop["key"]}
            for prop in interface["props"]
        ],
        "engine": interface["source"]["entry"],
        "drawn_by": interface["source"]["files"],
        "accent": keiko["tokens"]["color"],
        "picture": keiko["tokens"]["image"],
        "copy_keys": interface["source"]["content"],
        "anatomy": [
            {
                "id": slot["name"],
                "kind": SLOT_KINDS.get(slot["type"], slot["type"]),
                "role": slot["style"],
                "copy_keys": slot["content"],
                "says": slot["description"],
            }
            for slot in interface["slots"]
        ],
        "rows": {
            group["group"]: [_page_button(item) for item in group["items"]]
            for group in keiko["actions"]
        },
        "variants": {
            variant["name"]: {
                "says": variant["description"],
                "keys": variant["props"],
                "facts": variant["facts"],
            }
            for variant in interface["variants"]
        },
        "rules": [_page_rule(rule) for rule in interface["tests"]],
        "do": docs["do"],
        "dont": docs["dont"],
        "in_code": docs["notes"],
        "questions": docs["open_questions"],
    }


def page_tokens(spec: Plain) -> Plain:
    """The tokens validated and dumped, in the page's words."""
    keiko, interface = spec["keiko"], spec["interface"]
    colors = keiko["colors"]
    return {
        "colours": {
            name: _page_colour(colour)
            for name, colour in colors.items()
            if name not in ("type", "platforms", "paint")
        },
        "platforms": {
            name: _page_colour(colour) for name, colour in colors["platforms"].items()
        },
        "paint": {
            name: _page_colour(colour) for name, colour in colors["paint"].items()
        },
        "pictures": {
            name: {"url": image["value"], "use": image["description"]}
            for name, image in keiko["images"].items()
        },
        "signs": keiko["signs"],
        "text": keiko["text_styles"],
        "buttons": keiko["buttons"],
        "budgets": interface["limits"],
        "rules": [_page_rule(rule) for rule in interface["tests"]],
    }


def page_flows(spec: Plain) -> dict[str, Plain]:
    """The flows validated and dumped, in the page's words, by id."""
    return {
        flow["name"]: {
            "name": flow["docs"]["title"],
            "summary": flow["docs"]["description"],
            "steps": [
                {"component": step["component"], "says": step["description"]}
                for step in flow["interface"]["steps"]
            ],
            "rules": [_page_rule(rule) for rule in flow["interface"]["tests"]],
        }
        for flow in spec["flows"]
    }


def page_styles(spec: Plain) -> Plain:
    """The field and screen catalog validated and dumped, in the page's words."""
    docs = spec["docs"]
    return {
        "summary": docs["description"],
        "fields": [
            {
                "data": style["name"],
                "component": style["component"],
                "step": style["on_step"],
                "review": style["on_review"],
                "why": style["why"],
                "proven_by": style["proven_by"],
                "use_when": style["when_to_use"],
            }
            for style in docs["fields"]
        ],
        "colons": docs["colons"],
        "reviews": [
            {
                "name": review["name"],
                "draws": review["description"],
                "why": review["why"],
                "commands": review["commands"],
            }
            for review in docs["reviews"]
        ],
        "panel": docs["panel"],
        "by_design": docs["by_design"],
        "drifts": docs["drifts"],
    }


def catalog_path(
    document: Any, file: str, path: Sequence[Any]
) -> tuple[list[Any], Any]:
    """Where the page's edit at `path` (in the page's words) writes in the catalog
    file `document`, and how its value is written there (a colour's hex takes its
    `#`); `file` is `tokens` or `component`."""
    steps = list(path)
    head = steps[0] if steps else None
    groups = TOKEN_GROUPS if file == "tokens" else COMPONENT_PATHS
    where = list(groups.get(head, (head,)))
    rest = steps[1:]
    if head in NAMED and file != "tokens" and rest:
        listed = _at(document, where)
        names = [item.get(NAMED[str(head)]) for item in listed or ()]
        where.append(names.index(rest[0]) if rest[0] in names else -1)
        where += ["items"] if head == "rows" else []
        rest = rest[1:]
    last = rest[-1] if rest else None
    of_an_item = len(rest) > 1 or head in NAMED
    if last in FIELDS and of_an_item:
        field = "rule" if head == "rules" and last == "says" else FIELDS[last]
        rest = [*rest[:-1], field]
    written = _with_hash if last == "hex" else _same
    return [*where, *rest], written


def _at(document: Any, steps: Sequence[str]) -> Any:
    node = document
    for step in steps:
        node = node.get(step) if isinstance(node, dict) else None
    return node


def _page_button(item: Plain) -> Plain:
    return {
        "name": item["name"],
        "style": item["style"],
        "emoji": item["emoji"],
        "feature": item["feature"],
        "says": item["description"],
    }


def _page_rule(rule: Plain) -> Plain:
    return {"says": rule["rule"], "pinned_by": rule["by"]}


def _page_colour(colour: Plain) -> Plain:
    return {"hex": str(colour["value"]).removeprefix("#"), "use": colour["description"]}


def _same(value: Any) -> Any:
    return value


def _with_hash(value: Any) -> Any:
    return f"#{value}" if isinstance(value, str) else value


def stories_in(folder: Path) -> Stories:
    """Every story a run wrote into `folder`, sorted by form, path, locale and state,
    and the unshown variants it listed."""
    found: list[Story] = []
    for path in sorted(folder.glob("*/*.json")):
        found.extend(json.loads(path.read_text(encoding="utf-8")))
    found.sort(key=_order)
    unshown = folder / UNSHOWN
    reasons = (
        json.loads(unshown.read_text(encoding="utf-8")) if unshown.exists() else {}
    )
    return Stories(tuple(found), dict(sorted(reasons.items())))


def snapshot_of(tree: Path) -> Stories:
    """The stories of the golden paths of `tree` in both locales, drawn now."""
    from scripts.keiko.designdoc.stories import snapshot

    with tempfile.TemporaryDirectory(prefix="keiko-design-page-") as folder:
        snapshot(tree, Path(folder), every_locale=True)
        return stories_in(Path(folder))


@cache
def stories() -> Stories:
    """The stories of this tree's golden paths, drawn once per process."""
    return snapshot_of(REPOSITORY)


def _order(story: Story) -> tuple[str, str, str, int]:
    return (story["form"], story["path"], story["locale"], int(story["state"]))


def locales(items: Sequence[Story]) -> tuple[str, ...]:
    """The locales the stories are drawn in, Portuguese first."""
    return tuple(sorted({story["locale"] for story in items}, reverse=True))
