"""The design system page, `docs/design-system.html`, built from the catalog and the
stories of every golden screen: one template, its style, the renderer of Discord
payloads and the page's app, with the data as one JSON block, every story's payload
on a line of its own so the committed page doubles as a payload record.

The same catalog is written as text for agents into `docs/design-system.md`.

    make docs                                        # writes it with the other pages
    python -m scripts.keiko design bundle OUT.html   # one file, every asset inlined
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from scripts.keiko.designdoc import source
from scripts.keiko.designdoc.assets import DOCS, TEMPLATES, Assets, data_uri
from scripts.keiko.designdoc.render import Inputs, data, emoji_of, markdown

PAGE = "design-system.html"
TEXT = "design-system.md"
TEMPLATE = TEMPLATES / "page.html"
PARTS = (
    ("/*style*/", "page.css"),
    ("/*renderer*/", "renderer.js"),
    ("/*app*/", "app.js"),
)
EDIT = "<!--edit-->"
DATA = "<!--data-->"
FONTS = (
    "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&"
    "family=Source+Sans+3:wght@400;500;600;700&display=swap"
)
BUNDLE_LIMIT = 12_000_000
SHARED = 24
NOTICE = (
    "This edits the catalog in your working tree; the bot only changes after a "
    "reviewed commit and a published version."
)

Pages = dict[str, str | bytes]


@dataclass(frozen=True)
class Built:
    """The page's data, its HTML, the text for agents and the files it writes into
    `docs/design-system/`."""

    data: Mapping[str, Any]
    html: str
    text: str
    files: Mapping[str, bytes]
    assets: Assets


def inputs(
    catalog: Path = source.CATALOG, stories: source.Stories | None = None
) -> Inputs:
    """What the page is built from: the catalog in `catalog` and the stories given,
    this tree's golden stories when none are."""
    sources = {"tokens": catalog / "tokens.yml", "flows": catalog / "flows.yml"}
    sources |= {
        f"component:{path.stem}": path
        for path in sorted((catalog / "components").glob("*.yml"))
    }
    return Inputs(source.catalog(catalog), stories or source.stories(), sources)


def build(
    given: Inputs | None = None, edit: bool = False, inline: bool = False
) -> Built:
    """The page built from `given` (the default inputs when None); with `edit` the
    page the local edit tool serves, with `inline` every asset inlined."""
    page, assets = data(given or inputs())
    if inline:
        page = {**page, "assets": _inlined(page["assets"], assets)}
    html = _html(page, edit)
    text = markdown(page)
    return Built(page, html, text, dict(sorted(assets.written.items())), assets)


def pages() -> Pages:
    """Every file the design page writes into `docs/`, by its path there."""
    built = build()
    return {PAGE: built.html, TEXT: built.text, **built.files}


def needed_emoji() -> set[str]:
    """Every emoji the page shows, found or not."""
    return emoji_of(inputs())


def bundle(target: Path) -> Path:
    """Write the page with every asset inlined into one file at `target`."""
    built = build(inline=True)
    data = built.html.encode("utf-8")
    if len(data) > BUNDLE_LIMIT:
        raise ValueError(f"the bundle is {len(data)} bytes, over {BUNDLE_LIMIT}")
    target.write_bytes(data)
    return target


def _html(page: Mapping[str, Any], edit: bool) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    for marker, name in PARTS:
        template = template.replace(
            marker, (TEMPLATES / name).read_text(encoding="utf-8").rstrip("\n")
        )
    script = ""
    if edit:
        script = (
            "<script>\n"
            + (TEMPLATES / "edit.js").read_text(encoding="utf-8")
            + "</script>"
        )
    template = template.replace("FONTS_LINK", FONTS).replace(EDIT, script)
    if edit:
        template = template.replace(
            ' data-mode="static"', f' data-mode="edit" data-notice="{escape(NOTICE)}"'
        )
    return template.replace(DATA, _blob(page))


def _blob(page: Mapping[str, Any]) -> str:
    payloads, strings = _interned(page["payloads"])
    page = {**page, "payloads": payloads, "strings": strings}
    lines = []
    for key in sorted(page):
        if key == "payloads":
            rows = ",\n".join(_json(item) for item in page[key])
            lines.append(f'"payloads":[\n{rows}\n]')
        elif key in ("stories", "components"):
            items = page[key]
            if isinstance(items, dict):
                rows = ",\n".join(
                    f"{_json(name)}:{_json(item)}"
                    for name, item in sorted(items.items())
                )
                lines.append(f'"{key}":{{\n{rows}\n}}')
            else:
                rows = ",\n".join(_json(item) for item in items)
                lines.append(f'"{key}":[\n{rows}\n]')
        else:
            lines.append(f"{_json(key)}:{_json(page[key])}")
    return ("{\n" + ",\n".join(lines) + "\n}").replace("</", "<\\/")


def _interned(payloads: list[Any]) -> tuple[list[Any], list[str]]:
    """The payloads with every long text two of them share written once, in a table
    of strings, and named in its place as `{"$s": index}`."""
    seen: dict[str, int] = {}
    for text in _long(payloads):
        seen[text] = seen.get(text, 0) + 1
    table = [text for text, count in seen.items() if count > 1]
    index = {text: number for number, text in enumerate(table)}
    return [_swapped(item, index) for item in payloads], table


def _long(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node] if len(node) >= SHARED else []

    if isinstance(node, dict):
        return [text for key in sorted(node) for text in _long(node[key])]

    if isinstance(node, list):
        return [text for item in node for text in _long(item)]
    return []


def _swapped(node: Any, index: Mapping[str, int]) -> Any:
    if isinstance(node, str):
        return {"$s": index[node]} if node in index else node

    if isinstance(node, dict):
        return {key: _swapped(value, index) for key, value in node.items()}

    if isinstance(node, list):
        return [_swapped(item, index) for item in node]
    return node


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _inlined(links: Mapping[str, str], assets: Assets) -> dict[str, str]:
    out = {}
    for key, link in links.items():
        if link in assets.written:
            out[key] = _written_uri(link, assets.written[link])
        else:
            out[key] = data_uri((DOCS / link).resolve())
    return out


def _written_uri(name: str, data: bytes) -> str:
    import base64
    import mimetypes

    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"
