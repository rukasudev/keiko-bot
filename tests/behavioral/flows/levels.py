"""XP and levels: the saved documents, opening the card, adding a role by level, a
member chatting or in a call in the server, the clock calls are counted on, Keiko
starting, stopping and leaving a server, Keiko writing what it gathered, a member
asking for a profile or the ranking of a period, and editing their profile."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from itertools import count
from types import SimpleNamespace
from typing import Any

import discord
import pytest
from discord import app_commands

from app.commands.levels import members, service
from app.commands.levels.cog import LevelsFlush
from app.commands.levels.members import LevelsMembers
from app.core import dispatch, tallies
from app.core.dates import next_day_start, utc_now, zone_or_utc
from app.core.events import Events
from app.core.utils import ml
from app.data.keiko.schedules import schedule_id
from tests.behavioral.flows.common import GUILD_ID, seed_document
from tests.behavioral.flows.roles import server_where_keiko_gives_every_role
from tests.generators.levels import level_rung, stored_xp
from tests.generators.moderations import recorded_server
from tests.mocks.discord import (
    MockMessage,
    MockVoiceChannel,
    create_member,
    voice_change,
)

FORM = "levels"

ENABLED = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "weight": "balanced",
    "voice_mode": "daily",
    "announce_every": "at_once",
    "announce_where": "chat",
    "levelup_channel": {"style": "channel", "values": None},
    "levelup_message": "🎉 {user} chegou ao nível **{level}**!",
    "no_xp_roles": {"style": "role", "values": []},
    "no_xp_channels": {"style": "channel", "values": []},
    "level_roles": {"style": "composition", "values": []},
    "state": {"counting_since": datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)},
}
"""A server's settings as a setup saves them, counting XP since 2026-11-02 at noon in
the server's São Paulo."""
PAUSED = {**ENABLED, "enabled": False}
TWO_ENTRIES = {
    **ENABLED,
    "announce_where": "channel",
    "levelup_channel": {"style": "channel", "values": "102"},
    "no_xp_roles": {"style": "role", "values": [str(id) for id in range(11, 21)]},
    "no_xp_channels": {"style": "channel", "values": [str(id) for id in range(1, 11)]},
    "level_roles": {
        "style": "composition",
        "values": [level_rung(1, "201"), level_rung(5, "202")],
    },
}
"""The largest saved document the panel and the review draw: a chosen channel,
every list of no XP full and two roles by level."""

LEVEL_TOTALS = {1: 100, 2: 255, 3: 475, 4: 770, 5: 1150, 6: 1625}
"""The XP each level takes in total, on Keiko's curve of 5L²+50L+100 a level."""

NOON = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
"""Noon of 2026-11-23 in the server's São Paulo."""
ZONE = zone_or_utc("America/Sao_Paulo")
"""The time zone the server's days start and end in."""

LADDER_SCREENS = {"setup": "customize:ladder_screen", "panel": "edit:group:ladder"}
ANNOUNCED = (1, 3, 5, 7, 10, 15, 20)
"""Levels Keiko announces: its first milestones, then every five levels."""
_MESSAGE_IDS = count(9000)


def today():
    """The server's day now."""
    return utc_now().astimezone(ZONE).date()


RANKED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
"""The moment the ranking's paths read the ranking at, whatever day the suite runs."""


@contextmanager
def ranked_at(moment: datetime = RANKED_AT) -> Iterator[datetime]:
    """The ranking read at `moment`: its week, its month and its select of periods."""
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(members, "utc_now", lambda: moment)
        yield moment


def seed(deps, **changes: Any) -> None:
    """The enabled document saved, with `changes` over it."""
    seed_document(deps, FORM, {**ENABLED, **changes})


def seed_paused(deps) -> None:
    """The paused document saved."""
    seed_document(deps, FORM, PAUSED)


def seed_rungs(deps, *rungs: tuple, **changes: Any) -> None:
    """The enabled document with these `(level, role_id)` roles by level, each
    counting every member."""
    items = [level_rung(level, role) for level, role in rungs]
    seed(deps, level_roles={"style": "composition", "values": items}, **changes)


def announcing(every: str, where: str = "chat", channel: str | None = None) -> dict:
    """The announcement settings: when (`at_once`, `daily`), where (`chat`,
    `channel`) and the chosen channel."""
    return {
        "announce_every": every,
        "announce_where": where,
        "levelup_channel": {"style": "channel", "values": channel},
    }


async def open_card(scenario_factory, locale: str, guild=None):
    """The setup opened and its intro confirmed: the essentials' card on screen."""
    scenario = await scenario_factory(locale=locale, guild=guild).start_command(FORM)
    await scenario.confirm()
    return scenario


async def open_optional(scenario_factory, locale: str, guild=None):
    """The setup past its essentials: the optional card on screen, the roles by level
    and who and where XP doesn't count."""
    scenario = await open_card(scenario_factory, locale, guild)
    await scenario.click("done")
    return scenario


async def add_rung(scenario, level: int, role: str, where: str = "setup") -> None:
    """A role by level for the range starting at `level`, giving `role`, added with
    Add on the ladder's own screen, the same screen `where` it opens: the optional
    card's Configurar in the setup, back on that card after; the panel's Edit, where
    the screen stays."""
    await scenario.click(LADDER_SCREENS[where])
    await scenario.click("add:level_roles")
    await scenario.select_option(str(level), target="level")
    await scenario.select_option(role, target="role")
    await scenario.click("done")
    if where == "setup":
        await scenario.click("back")


def in_discord(deps, guild) -> None:
    """Keiko's cache holds `guild`, as Discord's gateway gives it."""
    deps.bot.get_guild = lambda guild_id: guild if int(guild_id) == guild.id else None
    deps.bot.guilds = [guild]


def chatty_server(deps):
    """The server members chat and talk in, its settings recorded and Discord's cache
    holding it: #general (100), #welcome (101), #announcements (102), the calls Lounge
    (300) and Games (301) and the AFK call (309); Moderator (201) and Member (202)
    below Keiko's role."""
    guild = server_where_keiko_gives_every_role()
    for channel_id, name in ((300, "Lounge"), (301, "Games")):
        guild.add_voice_channel(MockVoiceChannel(id=channel_id, name=name))
    guild.add_voice_channel(MockVoiceChannel(id=309, name="AFK"), afk=True)
    recorded_server(deps.mongo_client, guild.id)
    in_discord(deps, guild)
    return guild


def pair(guild):
    """Ana (771) and Bia (772), members of the server."""
    return (
        create_member(guild, id=771, name="Ana"),
        create_member(guild, id=772, name="Bia"),
    )


def in_calls(deps, user):
    """What member `user` has from the calls: XP, seconds in a call with someone and
    days in a call with someone."""
    stored = stored_xp(deps.mongo_client, GUILD_ID, user) or {}
    days = (stored.get("voice") or {}).get("days", 0)
    return stored.get("xp", 0), stored.get("voice_seconds", 0), days


async def says(member, channel, text: str = "oi") -> None:
    """`member` sends `text` in `channel`, as Discord delivers a message."""
    message = MockMessage(
        id=next(_MESSAGE_IDS),
        content=text,
        author=member,
        channel=channel,
        guild=member.guild,
    )
    message.created_at = datetime.now(timezone.utc)
    await Events(SimpleNamespace()).on_message(message)


async def keiko_writes() -> None:
    """The loop writes what the members gathered since its last pass, and what a
    write leaves for after it (the level ups, the roles by XP) ends."""
    await tallies.flush_every()


async def the_write_loop_passes() -> None:
    """The write loop passes once, as every few seconds, without waiting on what the
    write leaves for after it."""
    await keiko_loop().flush_tallies.coro()


async def asks_profile(scenario, bot, member=None) -> None:
    """The scenario's member runs the profile command alone, for their own profile,
    or naming `member` (themselves included)."""
    arguments = () if member is None else (member,)
    await scenario.run_command(LevelsMembers.profile, LevelsMembers(bot), *arguments)


async def asks_ranking(scenario, bot, period: str | None = None) -> None:
    """The scenario's member runs the ranking command, of the `period` they pick
    (`week`, `month` or `all`), or with nothing picked."""
    picked = () if period is None else (app_commands.Choice(name=period, value=period),)
    await scenario.run_command(LevelsMembers.ranking, LevelsMembers(bot), *picked)


def edit_profile_button(message) -> discord.ui.DynamicItem | None:
    """The Edit profile button under the profile card of `message`, None when the
    card has none."""
    return next(
        (
            item
            for item in message.registered_items
            if isinstance(item, discord.ui.DynamicItem)
            and item.custom_id.startswith("levels:profile:edit")
        ),
        None,
    )


async def clicks_edit_profile(scenario, after_restart: bool = False) -> None:
    """The scenario's member clicks Edit profile under their profile card on screen,
    after Keiko restarted when `after_restart`."""
    message = scenario.current_message
    button = edit_profile_button(message)
    if after_restart:
        await scenario.click_after_restart(button, on_message=message)
        return

    await scenario.click(button, on_message=message)


async def edits_profile(
    scenario,
    about: str | None = None,
    info: bool | None = None,
    rank: bool | None = None,
    locale: str = "pt-br",
) -> None:
    """The member submits the profile modal: `about` typed in About me, and a yes or
    a no picked on the information and on the place in the ranking; what is None
    stays as the modal opened."""

    def label(name: str) -> str:
        return ml(f"levels.ui.texts.profile_modal.{name}_label", locale)

    def answer(shown: bool) -> str:
        return ml(f"texts.boolean.{'yes' if shown else 'no'}", locale)

    fields = {}
    if about is not None:
        fields[label("about")] = about
    if info is not None:
        fields[label("info")] = answer(info)
    if rank is not None:
        fields[label("rank")] = answer(rank)
    await scenario.submit_modal(fields)


def drawn_profiles(monkeypatch) -> list:
    """Every profile card Keiko paints from now on, in order, each still painted:
    what the picture shows, read before it becomes pixels."""
    painted = members.paint_profile
    drawn: list = []

    async def recorded(card):
        drawn.append(card)
        return await painted(card)

    monkeypatch.setattr(members, "paint_profile", recorded)
    return drawn


class CallClock:
    """The clock calls are counted on, moved by hand: it reads `start` until a test
    moves it."""

    def __init__(self, monkeypatch, start: datetime) -> None:
        self.now = start
        monkeypatch.setattr(service, "utc_now", lambda: self.now)

    def minutes_later(self, minutes: float) -> None:
        """`minutes` pass."""
        self.now += timedelta(minutes=minutes)


async def joins(member, channel, **state: bool) -> None:
    """`member` is in `channel`, muted or deafened as `state` says (`self_mute`,
    `self_deaf`, `mute`, `deaf`), or out of every call when `channel` is None, as
    Discord reports it."""
    before, after = voice_change(member, channel, **state)
    await Events(SimpleNamespace()).on_voice_state_update(member, before, after)


async def leaves(member) -> None:
    """`member` leaves the call they are in."""
    await joins(member, None)


async def asks_for_the_reset(scenario) -> None:
    """The admin asks the panel's Ações to reset the server's XP."""
    await scenario.click("aside:reset")


async def resets_the_xp(scenario, typed: str, asked: bool = False) -> None:
    """The admin asks the panel to reset the server's XP (or has `asked` already),
    presses the red button of the question and types `typed` in the modal it
    opens."""
    if not asked:
        await asks_for_the_reset(scenario)
    await scenario.click(reset_button(scenario.locale_str))
    (field,) = scenario.pending_modal_fields()
    await scenario.submit_modal({field: typed})


def _question(key: str):
    from app.core import i18n
    from app.ui.embed import Response

    return i18n.block(f"levels.ui.responses.{key}", Response)


def reset_button(locale: str) -> str:
    """The label of the reset question's red button."""
    answers = _question("reset_confirm").answers
    assert answers is not None
    return answers.now.get(locale)


def give_now_button(locale: str) -> str:
    """The label of the yes of the question a rung asks about members already past
    it."""
    answers = _question("ladder_confirm").answers
    assert answers is not None
    return answers.now.get(locale)


def reset_phrase(locale: str) -> str:
    """The words the reset question asks the admin to type."""
    typed = _question("reset_confirm").typed
    assert typed is not None
    return typed.phrase.get(locale)


def filled_message(template: str, **values: Any) -> str:
    """An admin's level up message with its variables filled as Keiko fills them,
    in either spelling (`{user}` or `{usuario}`)."""
    from app.core.utils import fill_placeholders

    return fill_placeholders(
        template, {name: str(value) for name, value in values.items()}
    )


def keiko_loop() -> LevelsFlush:
    """The cog whose loops write the XP and credit the calls, on the test's bot."""
    from app import bot

    return LevelsFlush(bot)


async def checkpoint_passes() -> None:
    """The calls' loop passes once, crediting what every member in a call spent there
    since the pass before, then Keiko writes."""
    await keiko_loop().credit_calls.coro()
    await keiko_writes()


async def keiko_restarts() -> None:
    """Keiko starts again: what it followed in the calls is forgotten, then followed
    again from the voice states the servers arrive with."""
    service.forget_calls()
    await keiko_loop().follow_calls()


async def keiko_stops() -> None:
    """Keiko stops: its loops unload, the calls credited before the last write."""
    await keiko_loop().cog_unload()


async def the_day_ends() -> None:
    """The server's midnight passes: its daily digest is due and Keiko sends it."""
    due = next_day_start(ZONE, utc_now())
    with pytest.MonkeyPatch.context() as later:
        later.setattr(service, "utc_now", lambda: due + timedelta(seconds=5))
        await dispatch.schedules(
            "levels_digest",
            [{"_id": schedule_id("levels_digest", GUILD_ID), "due_at": due}],
        )


async def keiko_leaves(guild) -> None:
    """Keiko is removed from `guild`, as Discord tells it."""
    from app import bot

    await Events(bot).on_guild_remove(guild)
