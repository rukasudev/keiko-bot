"""Registered value styles: how a stored value reads in a summary or a panel.

Saved documents keep the style spellings released before a form's `format`
values became snake_case, so a declared format goes through `stored_style`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import app.core.markdown as markdown
from app.constants import ViewConstants
from app.core.calendar import mm_dd_label, stored_span_label
from app.core.facts import filled
from app.core.tokens import Token
from app.forms.form.copy import text
from app.forms.form.responses.links import link_host

STYLES: tuple[str, ...] = (
    "channel",
    "role",
    "user",
    "bullet",
    "code-block",
    "numbered",
    "code",
    "boolean",
    "boolean-mode",
    "mm_dd",
    "time_span",
    "composition",
    "quote",
    "words",
)
WORDED: tuple[str, ...] = ("mm_dd", "time_span")
SAVED_AS: dict[str, str] = {
    "code_block": "code-block",
    "month_day": "mm_dd",
    "customized": "boolean-mode",
}
TOKEN_FORMATTERS: dict[str, Callable[[str], str]] = {"host": link_host}


def stored_style(declared: str | None) -> str | None:
    """The style a form's declared `format` reads and is saved in, as released."""
    return SAVED_AS.get(declared, declared) if declared else None


def format_boolean(value: Any, locale: str) -> str:
    """Yes or no in the locale's words."""
    key = "texts.boolean.yes" if _truthy(value) else "texts.boolean.no"
    return text(key, locale)


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no", "não", "nao", "0", "")
    return bool(value)


def format_mm_dd(value: Any, locale: str) -> str:
    """`12 de maio` or `May 12` from a stored `MM-DD`."""
    return mm_dd_label(str(value), lambda key: text(key, locale))


def format_time_span(value: Any, locale: str) -> str:
    """`5 meses` or `1 week` from a stored span such as `P5M`."""
    return stored_span_label(value, lambda key: text(key, locale))


def format_words(value: Any, locale: str) -> str:
    """Words kept one per line, each in backticks on one line: the first
    `ViewConstants.WORDS_SHOWN`, then how many more."""
    words = [word for word in str(value).split("\n") if word]
    shown = ", ".join(f"`{word}`" for word in words[: ViewConstants.WORDS_SHOWN])
    hidden = len(words) - ViewConstants.WORDS_SHOWN
    if hidden <= 0:
        return shown

    more = filled(text("texts.and_more", locale), {"count": hidden})
    return f"{shown} {more}"


def worded(value: Any, style: str | None, locale: str) -> str:
    """A stored value in the words of a style that reads as words, `12 de maio` or
    `5 meses`, for a select that draws no mention; any other value as it is."""
    if style in WORDED and value not in (None, ""):
        return format_single(value, style, locale)
    return str(value)


def format_single(value: Any, style: str | None, locale: str) -> str:
    """One scalar value in `style`."""
    if style == "boolean-mode":
        return format_boolean(value == "custom", locale)

    if value in ("default", "custom"):
        return text(f"texts.badges.{value}", locale) or str(value)

    if style == "boolean":
        return format_boolean(value, locale)

    if style == "mm_dd":
        return format_mm_dd(value, locale)

    if style == "time_span":
        return format_time_span(value, locale)

    if value is None:
        return empty_value(locale)

    mentions: dict[str, Callable[[Any], str]] = {
        "channel": lambda value: f"<#{value}>",
        "role": lambda value: f"<@&{value}>",
        "user": lambda value: f"<@{value}>",
        "code": lambda value: f"`{value}`",
    }
    if style in mentions:
        return mentions[style](value)

    if style in ("bullet", "code-block", "numbered"):
        return _lines([part.lstrip() for part in str(value).split(";")], style)

    if style == "quote":
        return _lines([str(value)], style)

    return str(value)


def _lines(items: Sequence[str], style: str) -> str:
    if not items:
        return ""

    if style == "quote":
        return "".join(f"\n{markdown.value(item)}" for item in items)

    if style == "code-block":
        return f"\n{markdown.messages(items)}"

    if style == "numbered":
        return "".join(
            f"\n{markdown.numbered(index, item)}" for index, item in enumerate(items, 1)
        )

    if style == "code":
        return "".join(f"\n{markdown.list_item(f'`{item}`')}" for item in items)
    return "".join(f"\n{markdown.list_item(item)}" for item in items)


def format_list(values: Sequence[Any], style: str | None) -> str:
    """A list of values in `style`."""
    mentions = {"channel": "<#{}>", "role": "<@&{}>", "user": "<@{}>"}
    if style in mentions:
        return ", ".join(mentions[style].format(value) for value in values)

    if style in ("code", "bullet", "code-block", "numbered", "quote"):
        return _lines([str(value) for value in values], style)
    return ", ".join(str(value) for value in values)


def empty_value(locale: str) -> str:
    """What a setting with nothing in it reads as, wherever it is shown."""
    return text("texts.empty_value", locale) or "-"


def format_value(value: Any, style: str | None, locale: str) -> str:
    """A stored value as the user reads it, scalar or list."""
    if style == "words":
        return format_words(value or "", locale) or empty_value(locale)

    if isinstance(value, (str, bool, int, float)) or value is None:
        return format_single(value, style, locale)
    return format_list(list(value), style)


def token_text(token: Token, value: Any, locale: str) -> str:
    """An answer a `${answer...}` token reads, in its format, or its fallback."""
    if value in (None, "", [], ()):
        return token.fallback

    style = stored_style(token.format)
    if style in STYLES:
        return format_value(value, style, locale)

    if isinstance(value, (list, tuple)):
        value = ", ".join(str(item) for item in value)
    if token.format in TOKEN_FORMATTERS:
        return TOKEN_FORMATTERS[token.format](str(value))
    return str(value)
