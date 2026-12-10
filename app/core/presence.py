"""Keiko's status on Discord: the lines of app/core/presence.yml, each with its weight,
the months it shows in and whether it calls the reader to act, and the rotation that
shows one at a time in the language most servers speak."""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from functools import cache
from typing import Annotated, Any, Protocol

import discord
from pydantic import BaseModel, ConfigDict, Field

from app.constants import Commands, DBConfigs
from app.core import i18n
from app.core.cache import forget_remembered, remembered
from app.core.commands import GLOBAL, REPOSITORY, Open, Text
from app.core.facts import finished_texts
from app.core.utils import fill, parse_locale, rounded_count
from app.data import data

PRESENCE_FILE = REPOSITORY / "app" / "core" / "presence.yml"

Shown = discord.Activity | discord.CustomActivity


class Draw(Protocol):
    """What picks at random: `random` itself, or a `random.Random` a test seeds."""

    def choices(self, population: Sequence[str], weights: Sequence[float]) -> list[str]:
        """Pick one of `population`, each as likely as its weight."""


class StatusLine(BaseModel):
    """One line Keiko's status may show: its words, how often, and when."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: Text = Field(
        description="The words of the status, in each language; `$people` writes how "
        "many people Keiko keeps company, a command is its `${context.commands...}`.",
        examples=[{"en-us": "Use ${context.commands.help}", "pt-br": "Use ..."}],
        json_schema_extra={"role": "copy"},
    )
    weight: int = Field(
        1,
        ge=1,
        description="How often the line shows against the others: a line of weight 2 "
        "shows twice as often as one of weight 1.",
        examples=[2],
        json_schema_extra={"role": "behavior"},
    )
    call_to_action: bool = Field(
        False,
        description="Whether the line asks the reader to do something; two such lines "
        "never show one after the other.",
        json_schema_extra={"role": "behavior"},
    )
    months: tuple[Annotated[int, Field(ge=1, le=12)], ...] = Field(
        (),
        description="The months the line shows in, 1 to 12; every month when empty.",
        examples=[[12]],
        json_schema_extra={"role": "conditions"},
    )

    def weight_on(self, day: date) -> int:
        """How heavy the line is on `day`, none outside its months."""
        if self.months and day.month not in self.months:
            return 0

        return self.weight


class Presence(BaseModel):
    """`app/core/presence.yml`: every line Keiko's status rotates through."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lines: Open[StatusLine] = Field(
        description="The status lines, keyed by what each says.",
        json_schema_extra={"role": "structure"},
    )


@cache
def presence() -> Presence:
    """The status lines, read once, each command a line names written in in both
    languages and every `$name` a fact `app/core/global.yml` declares."""
    loaded = i18n.read(PRESENCE_FILE)
    i18n.checked_tokens(loaded, GLOBAL, "app/core/presence.yml")
    return Presence.model_validate(finished_texts(loaded))


def next_line(
    lines: Mapping[str, StatusLine], day: date, last: str | None, draw: Draw
) -> str | None:
    """The line shown after `last` on `day`, drawn by weight: never `last` again, and
    never a call to action right after one; none when no line shows that day."""
    weights = {key: line.weight_on(day) for key, line in lines.items()}
    acted = last is not None and last in lines and lines[last].call_to_action
    allowed = {
        key: weight
        for key, weight in weights.items()
        if weight and key != last and not (acted and lines[key].call_to_action)
    }
    shown = allowed or {key: weight for key, weight in weights.items() if weight}
    if not shown:
        return None

    [picked] = draw.choices(list(shown), weights=list(shown.values()))
    return picked


def drawn_language(shares: Mapping[str, int], draw: Draw) -> str:
    """A language drawn by how many servers speak it, Portuguese when none is known."""
    spoken = {
        locale: count for locale, count in shares.items() if locale in i18n.locales()
    }
    if not sum(spoken.values()):
        return "pt-br"

    [picked] = draw.choices(list(spoken), weights=list(spoken.values()))
    return picked


def status_text(line: StatusLine, locale: str, people: int) -> str:
    """The words of `line` in `locale`, with how many people Keiko keeps company."""
    words = line.text.get(locale)
    return fill(words, people=rounded_count(people, locale))


def people_of(guilds: Sequence[Any]) -> int:
    """How many people Keiko keeps company: the members of every server, summed."""
    return sum(int(guild.member_count or 0) for guild in guilds)


async def language_shares() -> dict[str, int]:
    """How many servers Keiko is in speak each language, kept in this process for
    `Commands.STATUS_LANGUAGES_SECONDS`."""
    shares: dict[str, int] = await remembered(
        DBConfigs.LANGUAGES_MEMO_KEY,
        _count_languages,
        Commands.STATUS_LANGUAGES_SECONDS,
    )
    return shares


async def rotates() -> bool:
    """Whether Keiko's status rotates, as no operator pinned one, kept in this
    process between two pins and served as last read while Mongo is down."""
    rotating: bool = await remembered(
        DBConfigs.PRESENCE_MEMO_KEY, _read_rotates, DBConfigs.COG_CACHE_TTL_SECONDS
    )
    return rotating


def forget_rotates() -> None:
    """Drop the kept rotation, so the next turn reads what an operator just saved."""
    forget_remembered(DBConfigs.PRESENCE_MEMO_KEY)


def activity_of(kind: int | discord.ActivityType, name: str | None) -> Shown:
    """The status of `kind` and `name` as Discord takes it from a bot: a custom one
    carries its words as its state."""
    shown = (
        kind if isinstance(kind, discord.ActivityType) else discord.ActivityType(kind)
    )
    if shown is discord.ActivityType.custom:
        return discord.CustomActivity(name=name)

    return discord.Activity(type=shown, name=name)


async def show_next(bot: Any, last: str | None, draw: Draw = random) -> str | None:
    """Show the status line that comes after `last`, drawn by `draw`, unless an
    operator pinned one; the key of the line on show."""
    if not await rotates():
        return last

    day = datetime.now(timezone.utc).date()
    picked = next_line(presence().lines, day, last, draw)
    if picked is None:
        return last

    locale = drawn_language(await language_shares(), draw)
    words = status_text(presence().lines[picked], locale, people_of(bot.guilds))
    await show(bot, discord.CustomActivity(name=words))
    return picked


async def show(bot: Any, activity: Shown) -> None:
    """Show `activity` as Keiko's status beside the status dot Keiko has now, and
    keep it as the one a reconnect identifies with."""
    bot.activity = activity
    await bot.change_presence(activity=activity, status=bot.status)


async def _read_rotates() -> bool:
    settings = await data().keiko_settings.find_keiko_settings()
    shown = settings.get(DBConfigs.KEIKO_PRESENCE) or {}
    return bool(shown.get(DBConfigs.KEIKO_ROTATES, True))


async def _count_languages() -> dict[str, int]:
    counted = await data().guild_settings.count_present_by_option(
        Commands.SERVER_LANGUAGE_KEY
    )
    shares: dict[str, int] = {}
    for language, count in counted.items():
        locale = parse_locale(language)
        shares[locale] = shares.get(locale, 0) + count

    return shares
