"""The emoji a label or a title starts with, told apart from its text, the one
Discord draws as a picture in a component's emoji field, and the emoji an admin types
for a value: a character emoji or one of the server's own."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

EMOJI_PREFIX = re.compile(
    r"^(?:(?:[\U0001F000-\U0001FAFF←-⇿⌀-⏿■-➿"
    r"⬀-⯿️‍])+\s*|[#*0-9]️?⃣\s*|:[a-z0-9_+-]+:\s+)"
)
PRESENTED = frozenset(
    "⌚⌛⏩⏪⏫⏬⏰⏳◽◾☔☕♈♉♊♋♌♍♎♏♐♑♒♓♿⚓⚡⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽"
    "✅✊✋✨❌❎❓❔❕❗➕➖➗➰➿⬛⬜⭐⭕"
)
MODIFIERS = frozenset("️⃣\U0001f3fb\U0001f3fc\U0001f3fd\U0001f3fe\U0001f3ff")
JOINER = "‍"


def without_leading_emoji(value: str) -> str:
    """A label or a title without its leading emoji, a character or a shortcode."""
    return EMOJI_PREFIX.sub("", value, count=1) or value


def leading_emoji(value: str) -> str:
    """The emoji a label or a title starts with, a character or a shortcode, or
    nothing when it starts with none."""
    found = EMOJI_PREFIX.match(value)
    return found.group(0).strip() if found and found.end() < len(value) else ""


def drawn_emoji(value: str) -> tuple[str, str]:
    """The one emoji a label starts with that Discord draws as a picture in an
    emoji field, and the text after it; no emoji and the label as it is when it
    starts with none Discord takes there."""
    emoji = leading_emoji(value)
    if not emoji or not _one_picture(emoji):
        return "", value

    return emoji, without_leading_emoji(value).strip()


def _one_picture(run: str) -> bool:
    bases = [mark for mark in run if mark not in MODIFIERS]
    if not bases or (len(bases) == len(run) and not _presented(bases)):
        return False

    if all(0x1F1E6 <= ord(mark) <= 0x1F1FF for mark in bases):
        return len(bases) == 2

    return all(len(part) == 1 for part in "".join(bases).split(JOINER))


def _presented(bases: list[str]) -> bool:
    return all(
        ord(mark) >= 0x1F000 or mark in PRESENTED or mark == JOINER for mark in bases
    )


CUSTOM = re.compile(r"^<(a?):(\w{2,32}):(\d{15,25})>$")
VARIATION = "️"


@dataclass(frozen=True)
class ServerEmoji:
    """One of a server's own emojis: its id, its name, whether it moves, and whether
    Keiko can use it there."""

    id: str
    name: str
    animated: bool = False
    usable: bool = True

    @property
    def text(self) -> str:
        """The emoji as a message writes it, `<:name:id>`."""
        return f"<{'a' if self.animated else ''}:{self.name}:{self.id}>"


@dataclass(frozen=True)
class Found:
    """What an emoji an admin typed is: the text Keiko keeps (`<:name:id>` for a
    server's emoji), or why it is refused (`not_found`, `not_usable`)."""

    text: str = ""
    problem: str = ""


def is_one_emoji(value: str) -> bool:
    """Whether `value` is one character emoji Discord draws as a picture, and nothing
    else."""
    run = value.strip()
    return bool(
        EMOJI_PREFIX.fullmatch(run) and not run.startswith(":") and _one_picture(run)
    )


def emoji_key(value: str) -> str:
    """What tells one emoji from another: a server's emoji by its id, whatever it is
    called now, and a character emoji without its variation selector."""
    run = value.strip()
    custom = CUSTOM.match(run)
    return custom.group(3) if custom else run.replace(VARIATION, "")


def found_emoji(typed: str, emojis: Sequence[ServerEmoji]) -> Found:
    """The emoji an admin typed: a character emoji as typed, or one of the server's
    `emojis` by its name (`:valorant:` or `valorant`, its case first) or pasted whole
    (`<:valorant:123>`), refused when the server has none such or Keiko cannot use
    it."""
    run = typed.strip()
    if is_one_emoji(run):
        return Found(run)

    custom = CUSTOM.match(run)
    name = run.strip(":")
    named = (
        [emoji for emoji in emojis if emoji.id == custom.group(3)]
        if custom
        else [emoji for emoji in emojis if emoji.name == name]
        or [emoji for emoji in emojis if emoji.name.lower() == name.lower()]
    )
    if not run or not named:
        return Found(problem="not_found")

    emoji = named[0]
    return Found(emoji.text) if emoji.usable else Found(problem="not_usable")


def plain_emoji(text: str, emojis: Sequence[ServerEmoji]) -> str:
    """An emoji as a text that draws no markup reads it: a server's emoji by its name
    now, `:valorant:`, and a character emoji as it is."""
    custom = CUSTOM.match(text.strip())
    if custom is None:
        return text

    named = next((emoji.name for emoji in emojis if emoji.id == custom.group(3)), "")
    return f":{named or custom.group(2)}:"


def worn_emojis(
    values: Sequence[str], chosen: Mapping[str, str], blanks: Sequence[str]
) -> dict[str, str]:
    """The emoji each of `values` wears: its chosen one unless an earlier value
    already wears it, else the blank of its place, else the first blank no value
    wears; never one emoji on two values."""
    worn: dict[str, str] = {}
    taken: set[str] = set()
    for value in values:
        text = chosen.get(value, "")
        if text and emoji_key(text) not in taken:
            worn[value] = text
            taken.add(emoji_key(text))

    for place, value in enumerate(values):
        if value in worn:
            continue
        own = blanks[place] if place < len(blanks) else ""
        free = [blank for blank in blanks if emoji_key(blank) not in taken]
        blank = own if own and emoji_key(own) not in taken else next(iter(free), "")
        worn[value] = blank
        taken.add(emoji_key(blank))
    return {value: worn[value] for value in values}
