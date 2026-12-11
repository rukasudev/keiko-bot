"""The generated docs pages: `docs/index.html`, the index of every doc,
`docs/yaml-reference.html`, the YAML reference, generated from the root model of every
type in `YAML_TYPES`, from the files of each type and from the Portuguese of
`translations.yml`, with its English text per type for agents in
`docs/yaml-reference/<type>.md`, and `docs/design-system.html` with its data in
`docs/design-system/`, its text for agents in `docs/design-system.md` and a text per
component in `docs/design-system/components/<id>.md` (`scripts/keiko/designdoc`).

    make docs                                    # writes every page into docs/
    python -m scripts.keiko docs --check         # exit 1 when a page is stale
    python -m scripts.keiko docs --out /tmp/ref  # writes every page into /tmp/ref
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from app.core.commands import REPOSITORY, YAML_TYPES, YamlType
from scripts.keiko.yamldoc.files import Reading, read_file
from scripts.keiko.yamldoc.index import REFERENCE, index
from scripts.keiko.yamldoc.page import TEXTS, Documented, reference_texts, render
from scripts.keiko.yamldoc.schema import read_schema
from scripts.keiko.yamldoc.translations import load_translations

DOCS = REPOSITORY / "docs"
INDEX = "index.html"


def documented(kind: YamlType) -> Documented:
    """One YAML type with its files, its schema and what its files write."""
    files = {
        path.relative_to(REPOSITORY).as_posix(): path.read_text(encoding="utf-8")
        for path in kind.paths()
    }
    model = kind.model()
    if model is None:
        return Documented(kind, files, None, Reading())

    schema = read_schema(model)
    reading = Reading()
    for path, text in files.items():
        reading.extend(read_file(schema, text, path))
    return Documented(kind, files, schema, reading)


def reference(kinds: Sequence[YamlType] = YAML_TYPES) -> str:
    """The reference page of `kinds`, as `make docs` writes it."""
    return render([documented(kind) for kind in kinds], load_translations())


def docs_index(
    kinds: Sequence[YamlType] = YAML_TYPES, written: Mapping[str, str] | None = None
) -> str:
    """The index of every `docs/*.md`, of the docs `make docs` is `written` to write
    (the design page's text, by name) and of the reference of `kinds`, as `make docs`
    writes it."""
    docs = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(DOCS.glob("*.md"))
    }
    return index({**docs, **(written or {})}, kinds)


def pages() -> dict[str, str | bytes]:
    """Every file `make docs` writes, by its path in `docs/`."""
    design = _design_pages()
    documents = [documented(kind) for kind in YAML_TYPES]
    return {
        INDEX: docs_index(written=_texts(design)),
        REFERENCE: render(documents, load_translations()),
        **reference_texts(documents),
        **design,
    }


def _design_pages() -> dict[str, str | bytes]:
    from scripts.keiko.designdoc.page import pages as design_pages

    return design_pages()


def _texts(built: Mapping[str, str | bytes]) -> dict[str, str]:
    return {
        name: text
        for name, text in built.items()
        if name.endswith(".md") and "/" not in name and isinstance(text, str)
    }


def write(folder: Path) -> list[Path]:
    """Write every page into `folder`, remove the files of the design site and of the
    reference's texts that no build writes any more, and return the paths written."""
    folder.mkdir(parents=True, exist_ok=True)
    built = pages()
    for path in _leftovers(folder, built):
        path.unlink()
    written = []
    for name, content in built.items():
        page = folder / name
        page.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            page.write_bytes(content)
        else:
            page.write_text(content, encoding="utf-8", newline="\n")
        written.append(page)
    return written


def main(argv: Sequence[str]) -> int:
    """`python -m scripts.keiko docs [--out DIR] [--check]`."""
    parser = argparse.ArgumentParser(prog="python -m scripts.keiko docs")
    parser.add_argument("--out", type=Path, default=DOCS, help="folder of the pages")
    parser.add_argument(
        "--check", action="store_true", help="exit 1 when a page on disk is stale"
    )
    options = parser.parse_args(list(argv))
    offline()
    if options.check:
        return _check(options.out)

    for page in write(options.out):
        print(f"wrote {page}")
    return 0


def _check(folder: Path) -> int:
    built = pages()
    stale = [
        folder / name
        for name, content in built.items()
        if not current(folder / name, content)
    ]
    stale += _leftovers(folder, built)
    for page in stale:
        print(f"{page} is stale: run make docs", file=sys.stderr)
    if not stale:
        print(f"{folder} is current")
    return 1 if stale else 0


def current(path: Path, content: str | bytes) -> bool:
    """Whether the file at `path` holds `content`, byte for byte."""
    if not path.is_file():
        return False

    if isinstance(content, bytes):
        return path.read_bytes() == content

    return path.read_text(encoding="utf-8") == content


def _leftovers(folder: Path, built: dict[str, str | bytes]) -> list[Path]:
    from scripts.keiko.designdoc.assets import FOLDER

    return sorted(
        path
        for owned in (FOLDER, TEXTS)
        for path in (folder / owned).rglob("*")
        if path.is_file() and path.relative_to(folder).as_posix() not in built
    )


def offline() -> None:
    """Give `app` the two globals the bot sets at start, so the models import without
    a bot, a Redis or a Mongo."""
    import app

    for name in ("bot", "redis_client"):
        if not hasattr(app, name):
            setattr(app, name, None)
