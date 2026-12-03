"""Where the design page reads its data: the catalog of `app/design/`, read by its own
models in `app.core.design`, and the stories, written by the golden run and the
catalog's stories with `--stories DIR`: every golden screen's in
`<form>/<path>.<locale>.json` and every variant's in
`catalog/<component>.<variant>.<locale>.json` (each a list of drawn states), and the
variants no story shows, with their reasons, in `unshown.json`."""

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
    """The catalog laid out in `folder` like `app/design/`; the bot's own, its every
    name checked by `design.catalog()`, when `folder` is `app/design/`."""
    if folder.resolve() == CATALOG.resolve():
        design.catalog.cache_clear()
        design.catalog()
    tokens = validated(folder / "tokens.yml", read(folder / "tokens.yml"))
    components = {
        path.stem: validated(path, read(path))
        for path in sorted((folder / "components").glob("*.yml"))
    }
    flows = validated(folder / "flows.yml", read(folder / "flows.yml"))["flows"]
    styles = folder / "styles.yml"
    written = validated(styles, read(styles)) if styles.exists() else {}
    return Catalog(tokens, components, flows, written)


def stories_in(folder: Path) -> Stories:
    """Every story a run wrote into `folder`, sorted by form, path, locale and state,
    and the unshown variants it listed."""
    found: list[Story] = []
    for path in sorted(folder.glob("*/*.json")):
        found.extend(json.loads(path.read_text(encoding="utf-8")))
    found.sort(key=_order)
    unshown = folder / UNSHOWN
    reasons = json.loads(unshown.read_text(encoding="utf-8")) if unshown.exists() else {}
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
