"""What the design page draws besides text, found with no network at build time: the
Twemoji SVG of every emoji it shows (committed beside the template), Keiko's pictures
(local files), the intro GIFs and the platforms' pictures (read from
`app/assets/intros/` and `app/assets/platforms/` by relative path) and every other
attachment a story carried, written once into `docs/design-system/`, named by what it
shows, so a picture another zlib packed keeps its name and its file.

    python -m scripts.keiko design emoji   # fetches the missing Twemoji, the only
                                           # command of the page that uses the network
"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
import os
import re
import urllib.request
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image
from scripts.keiko.designdoc.source import shown

from app.core.commands import REPOSITORY

TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "designdoc"
TWEMOJI = TEMPLATES / "twemoji"
PICTURES = TEMPLATES / "pictures"
KEIKO = PICTURES / "keiko-default.png"
INTROS = REPOSITORY / "app" / "assets" / "intros"
PLATFORMS = REPOSITORY / "app" / "assets" / "platforms"
DOCS = REPOSITORY / "docs"
FOLDER = "design-system"
TWEMOJI_URL = "https://cdn.jsdelivr.net/gh/jdecked/twemoji@15.1.0/assets/svg/{}.svg"
STRIP = re.compile(r"step-(\d+)-of-(\d+)\.png")
LARGEST = 200_000
JOINER = "‍"
VARIATION = "️"
EMOJI = re.compile(
    "(?:[\U0001f1e6-\U0001f1ff]{2}"
    "|[#*0-9]️?⃣"
    "|[©®™‼⁉]️"
    "|[\U0001f000-\U0001faff☀-➿⬀-⯿⌀-⏿〰〽"
    "㊗㊙⤴⤵ℹⓂ▪▫▶◀◻-◾"
    "↔-↙↩↪]"
    "(?:️|[\U0001f3fb-\U0001f3ff])?"
    f"(?:{JOINER}[\U0001f000-\U0001faff☀-➿]️?)*)"
)


class MissingEmoji(LookupError):
    """Emoji the page shows with no Twemoji SVG committed for them."""


class MissingFile(LookupError):
    """An attachment a story names that no local file or drawer gives back as sent."""


def twemoji_name(emoji: str) -> str:
    """Twemoji's file name of `emoji`: its code points in hex, the variation selector
    dropped unless the sequence joins with a zero-width joiner."""
    text = emoji if JOINER in emoji else emoji.replace(VARIATION, "")
    return "-".join(f"{ord(char):x}" for char in text)


def emoji_in(value: Any, found: set[str] | None = None) -> set[str]:
    """Every emoji in the strings of `value`, however deep."""
    found = set() if found is None else found
    if isinstance(value, str):
        found.update(EMOJI.findall(value))
    elif isinstance(value, Mapping):
        for key, item in value.items():
            emoji_in(key, found)
            emoji_in(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            emoji_in(item, found)
    return found


def twemoji(emoji: Iterable[str], folder: Path = TWEMOJI) -> dict[str, Path]:
    """The committed SVG of each emoji; refuses the build naming every one missing."""
    found: dict[str, Path] = {}
    missing: list[str] = []
    for item in sorted(set(emoji)):
        path = folder / f"{twemoji_name(item)}.svg"
        if path.exists():
            found[item] = path
        else:
            missing.append(f"{item} ({twemoji_name(item)}.svg)")
    if missing:
        raise MissingEmoji(
            f"no Twemoji in {shown(folder)} for "
            f"{', '.join(missing)}: run python -m scripts.keiko design emoji"
        )
    return found


def fetch(emoji: Iterable[str], folder: Path = TWEMOJI) -> list[Path]:
    """Download the Twemoji SVG of each emoji that has none yet."""
    written: list[Path] = []
    for item in sorted(set(emoji)):
        path = folder / f"{twemoji_name(item)}.svg"
        if path.exists():
            continue
        request = urllib.request.Request(
            TWEMOJI_URL.format(twemoji_name(item)),
            headers={"User-Agent": "keiko-design-page"},
        )
        with urllib.request.urlopen(request, timeout=30) as answer:
            path.write_bytes(answer.read())
        written.append(path)
    return written


def linked(path: Path) -> str:
    """The path of a repository file as the page in `docs/` links it."""
    return Path(os.path.relpath(path, DOCS)).as_posix()


@dataclass
class Assets:
    """Every file the page links, by a short key, and the files the build writes into
    `docs/design-system/`, by their path under `docs/`."""

    links: dict[str, str] = field(default_factory=dict)
    written: dict[str, bytes] = field(default_factory=dict)
    gaps: set[str] = field(default_factory=set)

    def file(self, key: str, path: Path) -> str:
        """Link the repository file at `path` under `key`."""
        self.links[key] = linked(path)
        return key

    def drawn(self, data: bytes, suffix: str) -> str:
        """Write the picture `data` once into `docs/design-system/`, named by what it
        shows."""
        if len(data) > LARGEST:
            raise MissingFile(f"a {suffix} of {len(data)} bytes is over {LARGEST}")
        name = f"{FOLDER}/{picture_digest(data)[:16]}{suffix}"
        self.written[name] = data
        self.links[f"f:{name}"] = name
        return f"f:{name}"

    def emoji(self, found: Mapping[str, Path]) -> dict[str, str]:
        """Link every emoji's SVG and return each emoji's key."""
        return {
            emoji: self.file(f"e:{path.stem}", path) for emoji, path in found.items()
        }

    def attachment(self, name: str, digest: str) -> str | None:
        """The key of the file a story attached as `name`, checked against its
        `digest` when the story gives one; None, noted as a gap, when no local file
        or drawer gives it back."""
        for folder, kind in ((INTROS, "i"), (PLATFORMS, "a")):
            local = folder / name
            if local.is_file():
                _checked(name, local.read_bytes(), digest)
                return self.file(f"{kind}:{local.stem if kind == 'a' else name}", local)
        strip = STRIP.fullmatch(name)
        if strip:
            from app.ui.step_strip import strip_png

            data = strip_png(int(strip.group(1)), int(strip.group(2)))
            _checked(name, data, digest)
            return self.drawn(data, ".png")

        self.gaps.add(f"The attachment {name} has no local file, so it is drawn blank.")
        return None


def picture_digest(data: bytes) -> str:
    """The digest of what the picture `data` shows, its size and its pixels, the same
    whichever zlib packed it."""
    with Image.open(BytesIO(data)) as picture:
        pixels = picture.convert("RGBA")
    return hashlib.sha256(repr(pixels.size).encode() + pixels.tobytes()).hexdigest()


def holds_picture(path: Path, data: bytes) -> bool:
    """Whether the file at `path` is the picture `data`: the same bytes, or the same
    pixels another zlib packed."""
    if not path.is_file():
        return False

    held = path.read_bytes()
    if held == data:
        return True

    try:
        return picture_digest(held) == picture_digest(data)
    except OSError:
        return False


def write_picture(path: Path, data: bytes) -> None:
    """Write the picture `data` at `path`, keeping a file there that shows it."""
    if not holds_picture(path, data):
        path.write_bytes(data)


def _checked(name: str, data: bytes, digest: str) -> None:
    if digest and hashlib.sha256(data).hexdigest() != digest:
        raise MissingFile(
            f"{name}: the local file differs from the one the story attached"
        )


def data_uri(path: Path) -> str:
    """The file at `path` as a data URI."""
    kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode()
    return f"data:{kind};base64,{encoded}"
