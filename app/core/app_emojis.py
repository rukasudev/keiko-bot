"""The bot's own application emojis by name, read from Discord once at startup: each
application (Keiko, Keiko Canary) finds the ones uploaded to it, none until then."""

from collections.abc import Iterable, Mapping
from typing import Any

from app import logger
from app.constants import LogTypes as logconstants

_FOUND: dict[str, str] = {}


async def load(client: Any) -> None:
    """Read the application's emojis from Discord and keep them by name; keep none
    when Discord does not answer."""
    try:
        emojis = await client.fetch_application_emojis()
    except Exception as error:
        logger.warn(
            f"application emojis not read: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        emojis = []
    keep(emojis)


def keep(emojis: Iterable[Any]) -> None:
    """Keep `emojis`, each written the way Discord writes it, under its name."""
    _FOUND.clear()
    _FOUND.update({str(emoji.name): str(emoji) for emoji in emojis})


def named(name: str) -> str | None:
    """The application emoji uploaded as `name`, None when there is none."""
    return _FOUND.get(name) if name else None


def every() -> Mapping[str, str]:
    """Every application emoji kept, by name."""
    return dict(_FOUND)
