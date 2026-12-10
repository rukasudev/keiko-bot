"""Keiko's status on Discord rotates through the lines of app/core/presence.yml.

Guaranteed: the lines load in both languages with each command written as Discord
shows it there, and a file with an unknown key or a value no fact gives is refused at
load; the next line is never the one on show, never a call to action right after
another, and only one whose months hold; the language is drawn by how many servers speak
it; the people Keiko keeps company are written as a person says them ("98 mil",
"98k"); and nothing is shown while an operator pinned the status.
"""

import random
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from app.core import presence
from app.core.design import tokens
from app.core.i18n import CopyError
from app.core.presence import StatusLine
from app.core.utils import ml
from app.data import data
from tests.generators.moderations import recorded_server

pytestmark = pytest.mark.unit

TODAY = date(2027, 2, 10)


class First:
    """A draw that takes the first line it is offered, and remembers what it saw."""

    def __init__(self):
        self.offered = []

    def choices(self, population, weights):
        self.offered.append(dict(zip(population, weights)))
        return [population[0]]


def line(**fields):
    return StatusLine(text={"en-us": "hi", "pt-br": "oi"}, **fields)


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
def test_the_lines_load_with_each_command_as_discord_shows_it(locale):
    lines = presence.presence().lines

    help_name = ml("help.command.slash.name", locale)
    invite_name = ml("help.command.slash.commands.invite.name", locale)
    assert f"/{help_name}" in lines["help"].text.get(locale)
    assert f"/{invite_name}" in lines["invite_command"].text.get(locale)
    assert all("${" not in shown.text.get(locale) for shown in lines.values())


@pytest.mark.parametrize(
    ("written", "refused"),
    [
        (
            "lines:\n  a:\n    text: {en-us: hi, pt-br: oi}\n    colour: red\n",
            ValueError,
        ),
        ("lines:\n  a:\n    text: {en-us: hi $nobody, pt-br: oi}\n", CopyError),
    ],
)
def test_a_line_keiko_cannot_read_is_refused_at_load(
    tmp_path, monkeypatch, written, refused
):
    file = tmp_path / "presence.yml"
    file.write_text(written, encoding="utf-8")
    monkeypatch.setattr(presence, "PRESENCE_FILE", file)
    presence.presence.cache_clear()

    try:
        with pytest.raises(refused):
            presence.presence()
    finally:
        presence.presence.cache_clear()


def test_the_next_line_is_never_the_one_on_show_nor_a_second_call_to_action():
    lines = {
        "help": line(call_to_action=True),
        "site": line(call_to_action=True),
        "wagging": line(),
        "napping": line(),
    }
    draw = First()

    presence.next_line(lines, TODAY, "wagging", draw)
    presence.next_line(lines, TODAY, "help", draw)

    assert [list(offered) for offered in draw.offered] == [
        ["help", "site", "napping"],
        ["wagging", "napping"],
    ]


def test_a_line_shows_only_in_its_months():
    lines = {"christmas": line(months=(12,))}

    assert presence.next_line(lines, TODAY, None, First()) is None
    assert presence.next_line(lines, date(2026, 12, 9), None, First()) == "christmas"


def test_the_language_is_drawn_by_how_many_servers_speak_it():
    draw = First()

    presence.drawn_language({"pt-br": 30, "en-us": 10, "es-es": 5}, draw)

    assert draw.offered == [{"pt-br": 30, "en-us": 10}]
    assert presence.drawn_language({}, draw) == "pt-br"


@pytest.mark.parametrize(
    ("people", "locale", "shown"),
    [
        (840, "pt-br", "Fazendo companhia para 840 pessoas"),
        (98431, "pt-br", "Fazendo companhia para 98 mil pessoas"),
        (98431, "en-us", "Keeping 98k people company"),
        (1234567, "pt-br", "Fazendo companhia para 1.234 mil pessoas"),
    ],
)
def test_the_people_keiko_keeps_company_are_written_as_a_person_says_them(
    people, locale, shown
):
    company = presence.presence().lines["company"]

    assert presence.status_text(company, locale, people) == shown


def keiko(guilds=()):
    return SimpleNamespace(
        guilds=list(guilds),
        status=discord.Status.online,
        activity=None,
        change_presence=AsyncMock(),
    )


async def test_a_line_is_shown_in_the_language_the_servers_speak(deps):
    deps.mongo_client.keiko.settings.insert_one(
        {"_id": "keiko", "options": {"presence": {"rotates": True}}}
    )
    for guild_id in (deps.guild.id, "901"):
        recorded_server(deps.mongo_client, guild_id, language="en-us")
    bot = keiko([SimpleNamespace(member_count=98431)])

    shown = await presence.show_next(bot, None)

    assert bot.activity.name == presence.status_text(
        presence.presence().lines[shown], "en-us", 98431
    )
    bot.change_presence.assert_awaited_once()


async def test_nothing_is_shown_while_an_operator_pinned_the_status(deps):
    deps.mongo_client.keiko.settings.insert_one(
        {"_id": "keiko", "options": {"presence": {"rotates": False}}}
    )
    bot = keiko()

    assert await presence.show_next(bot, "wagging") == "wagging"
    bot.change_presence.assert_not_awaited()


def test_a_status_line_never_repeats_across_many_turns():
    shown, last = [], None
    for _turn in range(200):
        last = presence.next_line(presence.presence().lines, TODAY, last, random)
        shown.append(last)

    assert all(first != second for first, second in zip(shown, shown[1:]))


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
def test_every_status_line_fits_discords_custom_status(locale):
    """Every line, with the longest count of people it may write, fits the
    characters Discord shows in a custom status."""
    limit = tokens().interface.limits.status

    shown = {
        key: presence.status_text(line, locale, 9_999_999)
        for key, line in presence.presence().lines.items()
    }

    assert {key: words for key, words in shown.items() if len(words) > limit} == {}


async def test_the_pin_is_read_once_between_two_saves(deps, monkeypatch):
    """The rotation reads whether an operator pinned the status once, not on every
    turn, so a turn never waits on Mongo; a save makes the next turn read it again."""
    deps.mongo_client.keiko.settings.insert_one(
        {"_id": "keiko", "options": {"presence": {"rotates": True}}}
    )
    settings = data().keiko_settings
    read = settings.find_keiko_settings
    reads = []

    async def counted():
        reads.append(1)
        return await read()

    monkeypatch.setattr(settings, "find_keiko_settings", counted)
    bot = keiko()

    last = await presence.show_next(bot, None)
    await presence.show_next(bot, last)
    presence.forget_rotates()
    await presence.show_next(bot, last)

    assert len(reads) == 2
