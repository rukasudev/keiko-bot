"""Keiko's text roles: each written in the Discord markdown `app/design/tokens.yml`
gives it, and read back from that same markdown."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from app.core.design import Markdown, TextRole, markdown_of


@dataclass(frozen=True)
class _Syntax:
    opens: str = ""
    item: str = ""
    closes: str = ""


_SYNTAX: Mapping[Markdown, _Syntax] = MappingProxyType(
    {
        "h2": _Syntax("## "),
        "h3": _Syntax("### "),
        "bold": _Syntax("**", closes="**"),
        "quote": _Syntax("> "),
        "subtext": _Syntax("-# "),
        "dash": _Syntax("- "),
        "code_bullets": _Syntax("```", "• ", "```"),
        "plain": _Syntax(),
    }
)


def written(role: TextRole, text: str) -> str:
    """`text` in the markdown of `role`, marked once, at its start."""
    syntax = _syntax(role)
    return f"{syntax.opens}{syntax.item}{text}{syntax.closes}"


def opens(role: TextRole, text: str) -> bool:
    """True for a text that starts in the markdown of `role`, never for plain text."""
    syntax = _syntax(role)
    return bool(syntax.opens) and text.startswith(syntax.opens)


def unwritten(role: TextRole, text: str) -> str:
    """`text` without the markdown of `role` it starts in, as it was before
    `written`."""
    if not opens(role, text):
        return text

    syntax = _syntax(role)
    return (
        text.removeprefix(syntax.opens)
        .removeprefix(syntax.item)
        .removesuffix(syntax.closes)
    )


def unmarked(role: TextRole, text: str) -> str:
    """`text` with every mark of the markdown of `role` taken off, wherever it
    stands."""
    syntax = _syntax(role)
    for mark in (syntax.opens, syntax.item, syntax.closes):
        text = text.replace(mark, "") if mark else text
    return text


def title(text: str) -> str:
    """A card's title."""
    return written("title", text)


def subtitle(text: str) -> str:
    """A step's subtitle under the setup frame."""
    return written("subtitle", text)


def message_title(text: str) -> str:
    """The title of a card Keiko tells outside a setup and a panel."""
    return written("message_title", text)


def block_heading(text: str) -> str:
    """The heading of a block of the panel or the review."""
    return written("block_heading", text)


def label(text: str) -> str:
    """A setting's label."""
    return written("label", text)


def value(text: str) -> str:
    """A setting's value, every line of it marked, not only its first."""
    return "\n".join(written("value", line) for line in text.split("\n"))


def value_line(text: str) -> str:
    """A value of one line, marked once, at its start."""
    return written("value", text)


def labelled_value(name: str, text: str) -> str:
    """A value of one line led by its label and a colon."""
    return value_line(f"{label(f'{name}:')} {text}")


def secondary(text: str) -> str:
    """A footer, a badge or the line under an operation."""
    return written("secondary", text)


def body(text: str) -> str:
    """A card's running text."""
    return written("body", text)


def list_item(text: str) -> str:
    """One item of a list."""
    return written("list_item", text)


def numbered(index: int, text: str) -> str:
    """The item `index` of a numbered list."""
    return f"{index}. {text}"


def messages(items: Sequence[str]) -> str:
    """A field's messages: one reads as a value, several as one block in the markdown
    of the `messages` role, none as nothing."""
    if not items:
        return ""

    if len(items) == 1:
        return value(items[0])

    syntax = _syntax("messages")
    if not syntax.item:
        return "\n".join(written("messages", item) for item in items)

    listed = "\n".join(f"{syntax.item}{item}" for item in items)
    return f"{syntax.opens}{listed}{syntax.closes}"


def lists(text: str) -> bool:
    """True for a text drawn as a list under its label: its items or a numbered
    list."""
    return opens("list_item", text) or text.startswith(numbered(1, ""))


def spans_lines(text: str) -> bool:
    """True for a text drawn on the lines under its label: a list, a value, a block of
    messages or a text of several lines."""
    return (
        lists(text) or opens("value", text) or opens("messages", text) or "\n" in text
    )


def is_heading(line: str) -> bool:
    """True for a line written as a title or a subtitle."""
    return opens("title", line) or opens("subtitle", line)


def _syntax(role: TextRole) -> _Syntax:
    return _SYNTAX[markdown_of(role)]
