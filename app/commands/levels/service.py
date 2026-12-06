"""XP and levels: the XP a member earns chatting and in the calls of a server, held
in memory and written in bulk, the level it reaches on Keiko's curve, the roles by
level that follow it, the card that announces who reaches a milestone level at once,
and the daily digest kept due when the server wants one a day."""

import asyncio
import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any, Optional

import discord
from PIL import Image

from app import bot, logger
from app.commands.levels.profile import LevelUpCard, Portrait, paint_level_up
from app.commands.levels.voice import CallDays, Calls, InCall
from app.constants import Commands as constants
from app.constants import Emojis
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, cache, members, metrics, trace
from app.core.app_commands import feature_path
from app.core.cogs import is_feature_on
from app.core.commands import GuildLeft, MemberLeft, MessageSent, VoiceChanged
from app.core.cooldowns import Cooldowns
from app.core.dates import full_date_label, next_day_start, utc_now
from app.core.design import colour
from app.core.facts import Facts, facts
from app.core.images import fetch_image
from app.core.ladder import (
    Climb,
    Ladder,
    LadderCopy,
    LadderPlan,
    Measure,
    Rung,
    climb_of,
    climbed,
    climbers_question,
    list_answer,
    reached_with,
)
from app.core.servers import server_language, server_zone
from app.core.tallies import Tallies, Written
from app.core.utils import (
    at_least,
    ensure_list,
    fill,
    fill_placeholders,
    join_names,
    ml,
    number_label,
    whole_number,
)
from app.data import data
from app.data.guild.levels import Gain, level_id
from app.data.keiko.schedules import schedule_id
from app.forms import document_values, items_of
from app.forms.features.feature import (
    AsideAction,
    CommitContext,
    CommitResult,
    FollowUp,
    GenericCogFeature,
    JobDone,
    OpenContext,
    Opened,
    job_done,
)
from app.forms.form.form_state import Answer
from app.forms.form.responses.summary import unwrap
from app.ui.confirm_action import Redraw, answer_with
from app.ui.embed import (
    CardMessage,
    response_card,
    response_error_card,
)
from app.ui.message_actions import action_row, error_items

Member = tuple[str, str]


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("levels", **values)


@dataclass(frozen=True)
class LevelsSettings:
    """What a server saved: what earns more XP, how calls earn it, when and where a
    level up is announced and with which message, and where no XP is earned."""

    weight: str
    voice_mode: str
    announce_every: str
    announce_where: str
    channel_id: Optional[str]
    message: str
    no_xp_channels: frozenset[str]
    no_xp_roles: frozenset[str]


def settings_of(config: Mapping[str, Any]) -> LevelsSettings:
    """A server's saved settings, each with its default when it saved none."""
    saved = document_values(config)
    channel = ensure_list(saved.get("levelup_channel"))
    every = str(saved.get("announce_every") or "")
    return LevelsSettings(
        weight=str(saved.get("weight") or "balanced"),
        voice_mode=str(saved.get("voice_mode") or "daily"),
        announce_every="daily" if every == "daily" else "at_once",
        announce_where=str(saved.get("announce_where") or "chat"),
        channel_id=str(channel[0]) if channel else None,
        message=str(saved.get("levelup_message") or ""),
        no_xp_channels=frozenset(map(str, ensure_list(saved.get("no_xp_channels")))),
        no_xp_roles=frozenset(map(str, ensure_list(saved.get("no_xp_roles")))),
    )


def xp_to_next(level: int) -> int:
    """The XP that takes a member from `level` to the next one."""
    square, linear, base = constants.LEVELS_CURVE
    return square * level * level + linear * level + base


def xp_for_level(level: int) -> int:
    """The total XP a member needs to reach `level`, the sum of every step below it."""
    square, linear, base = constants.LEVELS_CURVE
    below = level - 1
    squares = square * below * level * (2 * level - 1) // 6
    return squares + linear * below * level // 2 + base * level


def level_of(xp: int) -> int:
    """The level `xp` reaches: the highest whose total it holds."""
    low, high = 0, 1
    while xp_for_level(high) <= xp:
        low, high = high, high * 2
    while high - low > 1:
        middle = (low + high) // 2
        if xp_for_level(middle) <= xp:
            low = middle
        else:
            high = middle
    return low


def is_milestone(level: int) -> bool:
    """Whether Keiko announces reaching `level`: one of the first levels of its table,
    or, past them, one every few levels."""
    firsts = constants.LEVELS_MILESTONES
    every = constants.LEVELS_MILESTONE_EVERY
    return level in firsts or (level > firsts[-1] and level % every == 0)


def milestone_reached(before: int, level: int) -> Optional[int]:
    """The highest milestone a rise from `before` to `level` reaches, None when it
    reaches none."""
    return next((step for step in range(level, before, -1) if is_milestone(step)), None)


def weighted(xp: int, settings: LevelsSettings, source: str) -> int:
    """`xp` earned from `source` (`chat` or `voice`), times the server's weight when
    the server favours that source."""
    if settings.weight != source:
        return xp
    return math.floor(xp * constants.LEVELS_WEIGHT_MULTIPLIER + 0.5)


def message_xp(settings: LevelsSettings) -> int:
    """The XP one message earns: a random amount of Keiko's table, weighed."""
    return weighted(random.randint(*constants.LEVELS_MESSAGE_XP), settings, "chat")


_gathered: Tallies[Member] = Tallies("levels", lambda bulk: write_gains(bulk))
_cooldowns: Cooldowns[Member] = Cooldowns(
    constants.LEVELS_MESSAGE_COOLDOWN_SECONDS, constants.LEVELS_COOLDOWNS_CEILING
)


def gathered() -> Tallies[Member]:
    """What members gathered and Keiko still holds, written by the command's loop."""
    return _gathered


def earn(
    guild_id: str,
    user_id: str,
    *,
    xp: int = 0,
    messages: int = 0,
    voice_seconds: int = 0,
    chat_day: Optional[date] = None,
    voice_day: Optional[date] = None,
    day_xp: int = 0,
    channel_id: Optional[str] = None,
) -> None:
    """Hold what a member earned in a server for the next write: XP, messages and
    seconds in a call, the local day they chatted or spent in a call, the XP of that
    day in a call, written only while they had no day in a call on it yet, and the
    channel a level up it brings is announced in."""
    deltas = {"xp": xp, "messages": messages, "voice_seconds": voice_seconds}
    if chat_day is not None:
        deltas[f"chat:{chat_day.isoformat()}"] = 1
    if voice_day is not None:
        deltas[f"voice:{voice_day.isoformat()}"] = 1
    if voice_day is not None and day_xp:
        deltas[f"day_xp:{voice_day.isoformat()}"] = day_xp
    if channel_id is not None:
        deltas[f"channel:{channel_id}"] = 1
    _gathered.add((guild_id, user_id), deltas)


async def local_day(guild_id: str, moment: datetime) -> date:
    """The day `moment` falls on in the server's time zone."""
    return moment.astimezone(await server_zone(guild_id)).date()


async def earn_from_message(sent: MessageSent) -> None:
    """Count a member's message in a server: the day they chatted, and XP once a
    minute at most, outside the channels and roles the server keeps without XP."""
    if sent.guild_id is None or sent.message.author.bot:
        return
    config = await cache.remembered_cog_data(sent.guild_id, "levels")
    if not config:
        return

    metrics.record_hook_message("levels", "seen")
    settings = settings_of(config)
    day = await local_day(sent.guild_id, utc_now())
    xp = 0
    if _earns(sent, settings) and _cooldowns.take((sent.guild_id, sent.user_id)):
        xp = message_xp(settings)
        metrics.record_hook_message("levels", "counted")
    earn(
        sent.guild_id,
        sent.user_id,
        xp=xp,
        messages=1,
        chat_day=day,
        channel_id=sent.channel_id if xp else None,
    )


def _earns(sent: MessageSent, settings: LevelsSettings) -> bool:
    parent = getattr(sent.message.channel, "parent_id", None)
    channels = {sent.channel_id, str(parent) if parent else ""}
    if channels & settings.no_xp_channels:
        return False
    roles = {str(role.id) for role in sent.message.author.roles}
    return not roles & settings.no_xp_roles


async def forget_member(left: MemberLeft) -> None:
    """Delete the XP of a member who left a server, with what Keiko still held of it,
    their time in a call included."""
    member = (left.guild_id, left.user_id)
    _gathered.forget(member)
    _cooldowns.forget(member)
    _calls.take(left.guild_id, left.user_id)
    _call_days.forget(member)
    await data().guild_levels.delete_level(left.guild_id, left.user_id)


async def reset_server(guild_id: str) -> int:
    """Delete every member's XP in a server, with what Keiko still held of it, the
    time in its calls counted again from now; how many members had some."""
    _forget_held(guild_id)
    _calls.forget_time(guild_id, utc_now())
    return await data().guild_levels.delete_guild_levels(guild_id)


async def counting_since(guild_id: str, config: Mapping[str, Any], locale: str) -> str:
    """The closing line that says since when Keiko counts the server's XP, the day
    of its setup or of its last reset in the server's time zone, in `locale`; empty
    when the saved settings keep no such day."""
    state = config.get("state")
    since = state.get("counting_since") if isinstance(state, Mapping) else None
    if not isinstance(since, datetime):
        return ""
    day = await local_day(guild_id, aware(since))
    return fill(
        ml("levels.ui.texts.counting_since", locale),
        date=full_date_label(day, locale),
    )


async def forget_server(guild_id: str) -> int:
    """Delete every member's XP in a server and all Keiko holds of it, its calls no
    longer followed; how many members had some."""
    _forget_held(guild_id)
    _calls.drop_server(guild_id)
    return await data().guild_levels.delete_guild_levels(guild_id)


async def leave_server(left: GuildLeft) -> None:
    """Delete the XP of a server that removed Keiko."""
    await forget_server(left.guild_id)


def _forget_held(guild_id: str) -> None:
    _gathered.drop(lambda key: key[0] == guild_id)
    _cooldowns.drop(lambda key: key[0] == guild_id)
    _call_days.drop(lambda key: key[0] == guild_id)


_calls = Calls(constants.LEVELS_VOICE_MEMBERS_CEILING)
_call_days = CallDays(constants.LEVELS_VOICE_DAYS_CEILING)
metrics.watch_voice_members("levels", lambda: _calls.humans())
metrics.watch_held_entries("levels_calls", lambda: _calls.held())
metrics.watch_held_entries("levels_call_days", lambda: _call_days.held())


def calls() -> Calls:
    """Who Keiko follows in the calls of every server now."""
    return _calls


def forget_calls() -> None:
    """Forget who is in a call and who was in one today, as a fresh process would."""
    _calls.clear()
    _call_days.clear()


@dataclass(frozen=True)
class CallRules:
    """What a server's calls are counted with now: its settings, its AFK call and
    its local day."""

    settings: LevelsSettings
    afk_channel_id: Optional[str]
    day: date

    def earns_in(self, channel_id: str, occupant: InCall) -> bool:
        """Whether `occupant` earns XP in this call, outside the calls and roles the
        server keeps without XP."""
        return channel_id not in self.settings.no_xp_channels and not occupant.no_xp


async def call_rules(guild_id: str, guild: Any) -> Optional[CallRules]:
    """What a server's calls are counted with now, None while its XP is off."""
    config = await cache.remembered_cog_data(guild_id, "levels")
    if not config:
        return None

    zone = await server_zone(guild_id)
    afk = guild.afk_channel
    day = utc_now().astimezone(zone).date()
    return CallRules(settings_of(config), str(afk.id) if afk else None, day)


async def earn_from_voice(changed: VoiceChanged) -> None:
    """Follow a member into, between and out of a server's calls, where Discord says
    they are once the settings are read: the day and, once a day, the XP of a call
    with someone from the moment they are with someone, and the time they spent
    there credited when they leave; nothing while XP is off."""
    rules = await call_rules(changed.guild_id, changed.member.guild)
    if rules is None:
        return

    now = utc_now()
    guild_id, user_id = changed.guild_id, changed.user_id
    state = changed.member.voice
    channel = state.channel if state is not None else None
    to = str(channel.id) if channel is not None else None
    was = _calls.where(guild_id, user_id)
    occupant = _calls.get(guild_id, user_id)
    if occupant is not None and was != to:
        _calls.take(guild_id, user_id)
        _credit(guild_id, str(was), occupant, rules.settings, now)
        _settle(guild_id, str(was), rules, now)
    if to is None:
        return

    occupant = occupant or InCall(user_id, joined_at=now, checkpoint=now, since=now)
    _seated(occupant, changed.member, state, rules.settings)
    if _calls.put(guild_id, to, occupant):
        _settle(guild_id, to, rules, now)


def _seated(
    occupant: InCall, member: Any, state: Any, settings: LevelsSettings
) -> None:
    occupant.self_mute, occupant.self_deaf = state.self_mute, state.self_deaf
    occupant.mute, occupant.deaf = state.mute, state.deaf
    if member is not None:
        occupant.bot = bool(member.bot)
        roles = {str(role.id) for role in member.roles}
        occupant.no_xp = bool(roles & settings.no_xp_roles)


def _settle(guild_id: str, channel_id: str, rules: CallRules, now: datetime) -> None:
    occupants = _calls.in_call(guild_id, channel_id)
    for occupant in occupants:
        occupant.accrue(now)

    people = sum(not occupant.bot for occupant in occupants)
    afk = channel_id == rules.afk_channel_id
    per_minute = rules.settings.voice_mode == "minute"
    for occupant in occupants:
        occupant.company = people > 1 and not occupant.bot and not afk
        occupant.earning = (
            occupant.company
            and per_minute
            and not occupant.silenced
            and rules.earns_in(channel_id, occupant)
        )
        if occupant.company:
            _count_day(guild_id, channel_id, occupant, rules)


def _count_day(
    guild_id: str, channel_id: str, occupant: InCall, rules: CallRules
) -> None:
    if not _call_days.first((guild_id, occupant.user_id), rules.day):
        return

    xp = 0
    if rules.settings.voice_mode == "daily" and rules.earns_in(channel_id, occupant):
        xp = weighted(constants.LEVELS_VOICE_JOIN_XP, rules.settings, "voice")
        metrics.record_voice_credit("levels", "xp", xp)
    earn(
        guild_id,
        occupant.user_id,
        voice_day=rules.day,
        day_xp=xp,
        channel_id=channel_id if xp else None,
    )


def _credit(
    guild_id: str,
    channel_id: str,
    occupant: InCall,
    settings: LevelsSettings,
    now: datetime,
) -> None:
    seconds, minutes = occupant.credit(now)
    xp = 0
    if minutes:
        xp = weighted(minutes * constants.LEVELS_VOICE_MINUTE_XP, settings, "voice")
    if not seconds and not xp:
        return

    metrics.record_voice_credit("levels", "seconds", seconds)
    metrics.record_voice_credit("levels", "xp", xp)
    earn(
        guild_id,
        occupant.user_id,
        xp=xp,
        voice_seconds=seconds,
        channel_id=channel_id if xp else None,
    )


async def checkpoint_calls() -> None:
    """Credit what every member in a call spent there since the last pass, stop
    following whoever left a call unseen, follow whoever is in one unseen, and count
    a new day for whoever is still with someone, a few servers at a time."""
    await trace.fan_out(
        "levels_calls",
        [(guild_id, _checkpoint(guild_id)) for guild_id in _calls.guilds()],
        at_once=constants.LEVELS_SERVERS_AT_ONCE,
    )


async def _checkpoint(guild_id: str) -> None:
    guild: Any = bot.get_guild(int(guild_id))
    rules = await call_rules(guild_id, guild) if guild is not None else None
    if guild is None or rules is None:
        _calls.drop_server(guild_id)
        return

    now = utc_now()
    found = _voice_states(guild)
    for channel_id in _calls.channels(guild_id):
        present = set(map(str, found.get(channel_id, {})))
        for occupant in _calls.in_call(guild_id, channel_id):
            if occupant.user_id not in present:
                _calls.take(guild_id, occupant.user_id)
    await _follow(guild, found, rules.settings, now)

    for channel_id in _calls.channels(guild_id):
        _settle(guild_id, channel_id, rules, now)
        for occupant in _calls.in_call(guild_id, channel_id):
            _credit(guild_id, channel_id, occupant, rules.settings, now)


def _voice_states(guild: Any) -> dict[str, Mapping[Any, Any]]:
    return {
        str(channel.id): states
        for channel in (*guild.voice_channels, *guild.stage_channels)
        if (states := channel.voice_states)
    }


async def _follow(
    guild: Any,
    found: Mapping[str, Mapping[Any, Any]],
    settings: LevelsSettings,
    now: datetime,
) -> None:
    guild_id = str(guild.id)
    for channel_id, states in found.items():
        for user_id, state in states.items():
            if _calls.where(guild_id, str(user_id)) is not None:
                continue
            member = await member_or_none(guild, user_id)
            if member is None:
                continue
            occupant = InCall(str(user_id), joined_at=now, checkpoint=now, since=now)
            _seated(occupant, member, state, settings)
            _calls.put(guild_id, channel_id, occupant)


async def member_or_none(guild: Any, user_id: Any) -> Any:
    """The member `user_id` of `guild`, asked to Discord when no cache has it; None
    when they left or Discord could not say."""
    try:
        return await members.find(guild, user_id)
    except discord.HTTPException:
        return None


async def rebuild_calls(guilds: Iterable[Any]) -> None:
    """Follow the members already in a call when Keiko starts, from the voice states
    each server arrived with, in every server whose XP is on: a member Discord's
    cache does not hold is looked up, so a bot never counts as a person."""
    shares = [
        (guild.id, _rebuild(guild, found))
        for guild in guilds
        if (found := _voice_states(guild))
    ]
    await trace.fan_out(
        "levels_calls", shares, at_once=constants.LEVELS_SERVERS_AT_ONCE
    )


async def _rebuild(guild: Any, found: Mapping[str, Mapping[Any, Any]]) -> None:
    guild_id = str(guild.id)
    rules = await call_rules(guild_id, guild)
    if rules is None:
        return

    members_in_calls = [
        (guild_id, str(user_id)) for states in found.values() for user_id in states
    ]
    stored = await data().guild_levels.find_levels(members_in_calls)

    today = rules.day.isoformat()
    for document in stored:
        if (document.get("voice") or {}).get("last_day") == today:
            _call_days.mark((guild_id, str(document["user_id"])), rules.day)

    now = utc_now()
    await _follow(guild, found, rules.settings, now)
    for channel_id in _calls.channels(guild_id):
        _settle(guild_id, channel_id, rules, now)


@dataclass(frozen=True)
class Gathered:
    """One member's share of a write: what the database adds, the channel a level up
    it brings is announced in, and the last local day of what they did, None when
    no day was held."""

    gain: Gain
    channel_id: Optional[str]
    day: Optional[date] = None


def gathered_of(
    member: Member, deltas: Mapping[str, int], today: Optional[date] = None
) -> Gathered:
    """What `earn` held for a member, read back as a gain written on the server's
    local day `today`, its channel and its last day."""
    days: dict[str, list[date]] = defaultdict(list)
    day_xp: dict[date, int] = {}
    channels: Counter[str] = Counter()
    for field, amount in deltas.items():
        kind, _, value = field.partition(":")
        if kind in ("chat", "voice") and value:
            days[kind].append(date.fromisoformat(value))
        elif kind == "day_xp" and value:
            day_xp[date.fromisoformat(value)] = amount
        elif kind == "channel" and value:
            channels[value] += amount

    guild_id, user_id = member
    gain = Gain(
        guild_id,
        user_id,
        xp=deltas.get("xp", 0),
        messages=deltas.get("messages", 0),
        voice_seconds=deltas.get("voice_seconds", 0),
        chat_days=tuple(sorted(days["chat"])),
        voice_days=tuple(sorted(days["voice"])),
        day_xp=tuple(sorted(day_xp.items())),
        xp_day=today,
    )
    channel = channels.most_common(1)[0][0] if channels else None
    every = [*days["chat"], *days["voice"]]
    return Gathered(gain, channel, max(every) if every else None)


@dataclass(frozen=True)
class Rise:
    """A member whose XP a write raised: the level recorded and the one the XP reaches
    now, the XP before and after the write, the channel a level up it brings is
    announced in, and the local day of what brought it, None when unknown."""

    user_id: str
    before: int
    level: int
    xp: int
    gained: int
    channel_id: Optional[str]
    day: Optional[date] = None

    @property
    def leveled(self) -> bool:
        """Whether the XP reaches a higher level than the one recorded."""
        return self.level > self.before

    @property
    def milestone(self) -> Optional[int]:
        """The milestone level the rise reaches, None when it reaches none."""
        return milestone_reached(self.before, self.level)


async def write_gains(bulk: Sequence[tuple[Member, Mapping[str, int]]]) -> Written:
    """Write a bulk of what members gathered in one round trip, the XP into the week
    and the month of each server's own day, and hand back how many members Mongo
    refused and the celebration of whoever it raised, which runs after the write, on
    its own."""
    moment = utc_now()
    servers = {guild_id for (guild_id, _user_id), _deltas in bulk}
    days = {guild_id: await local_day(guild_id, moment) for guild_id in servers}
    shares = [gathered_of(member, deltas, days[member[0]]) for member, deltas in bulk]
    refused = await data().guild_levels.add_gains(
        [share.gain for share in shares], moment
    )
    written = [share for index, share in enumerate(shares) if index not in refused]

    stored = await data().guild_levels.find_levels(
        [(share.gain.guild_id, share.gain.user_id) for share in written]
    )
    by_id = {document["_id"]: document for document in stored}
    rises: dict[str, list[Rise]] = defaultdict(list)
    for share in written:
        gain = share.gain
        document = by_id.get(level_id(gain.guild_id, gain.user_id))
        rise = _risen(document, share) if document else None
        if rise is not None:
            rises[gain.guild_id].append(rise)

    reason = next(iter(refused.values()), "")
    after = (lambda: celebrate_every(rises)) if rises else None
    return Written(lost=len(refused), reason=reason, after=after)


async def celebrate_every(rises: Mapping[str, Sequence[Rise]]) -> None:
    """Celebrate whoever a write raised, server by server, a few servers at a time."""
    await trace.fan_out(
        "levels",
        [(guild_id, celebrate(guild_id, risen)) for guild_id, risen in rises.items()],
        at_once=constants.LEVELS_SERVERS_AT_ONCE,
    )


def _risen(document: Mapping[str, Any], share: Gathered) -> Optional[Rise]:
    xp = int(document.get("xp") or 0)
    before = int(document.get("level") or 0)
    day_xp = sum(amount for _day, amount in share.gain.day_xp)
    gained = max(share.gain.xp + day_xp, 0)
    rise = Rise(
        share.gain.user_id,
        before,
        level_of(xp),
        xp,
        gained,
        share.channel_id,
        share.day,
    )
    return rise if gained or rise.leveled else None


async def celebrate(guild_id: str, rises: Sequence[Rise]) -> None:
    """Record each level up once, and a milestone on the day of what brought it,
    then, while the feature is on, move the roles by level of every member the write
    took to a higher level or past a level range, and announce the milestones as the
    server chose."""
    today = await local_day(guild_id, utc_now())
    raised = [
        rise
        for rise in rises
        if rise.leveled
        and await data().guild_levels.raise_level(
            guild_id, rise.user_id, rise.level, rise.day or today, rise.milestone
        )
    ]
    for rise in raised:
        analytics.record(
            "level.reached",
            guild_id=guild_id,
            cog="levels",
            actor=analytics.actor("user", rise.user_id),
            props={"level": rise.level},
        )

    config = await cache.remembered_cog_data(guild_id, "levels")
    guild = bot.get_guild(int(guild_id))
    if not config or guild is None:
        return
    settings = settings_of(config)
    given = await _climb_with_level(guild, config, rises, raised, today)
    if raised and settings.announce_every == "at_once":
        shown = [rise for rise in raised if rise.milestone is not None]
        await announce(guild, settings, shown, given)


def ladder() -> Ladder:
    """The roles by level: the rungs of `level_roles`, each the lowest level of a
    range and the role it gives."""
    return Ladder(key="level_roles", threshold="level", measure=Measure.NUMBER)


async def _climb_with_level(
    guild: Any,
    config: Mapping[str, Any],
    rises: Sequence[Rise],
    raised: Sequence[Rise],
    today: date,
) -> dict[str, str]:
    plan = ladder().plan(config, guild)
    given: dict[str, str] = {}
    if not plan.rungs:
        return given

    for rise in rises:
        floor = level_of(rise.xp - rise.gained)
        passed = any(_passed(rung, floor, rise.level) for rung in plan.rungs)
        if not passed and rise not in raised:
            continue
        member = await members.find(guild, rise.user_id)
        if member is None or member.bot:
            continue
        reached = [rung for rung in plan.rungs if reached_with(rung, rise.level)]
        held = {str(role.id) for role in member.roles}
        climb = climb_of(held, reached, plan, lambda rung: _counts(rung, floor))
        if climb is None:
            continue
        try:
            if await climbed(member, climb, "levels") and climb.give:
                given[rise.user_id] = str(climb.give[0].id)
        except discord.Forbidden:
            break
        if rise.user_id in given:
            await data().guild_levels.record_given_role(
                str(guild.id), rise.user_id, given[rise.user_id], rise.day or today
            )
    return given


def _passed(rung: Rung, floor: int, level: int) -> bool:
    return floor < (whole_number(rung.threshold) or 0) <= level


def _counts(rung: Rung, floor: int) -> bool:
    return rung.since is None or (whole_number(rung.threshold) or 0) > floor


@dataclass(frozen=True)
class LevelUp:
    """One level up as Keiko announces it: who, the milestone level they reached and
    the role by level that came with it, None when none did."""

    user_id: str
    level: int
    role_id: Optional[str] = None


def announcement_text(level_up: LevelUp, template: str, server_name: str) -> str:
    """The server's level up message filled for one member: their mention, the level
    they reached and the server's name."""
    return fill_placeholders(
        template,
        {
            "user": f"<@{level_up.user_id}>",
            "level": str(level_up.level),
            "server": discord.utils.escape_markdown(server_name),
        },
    )


async def picture(asset: Any, size: int) -> Optional[Image.Image]:
    """The picture of a Discord asset `size` pixels wide, through the shared download
    cache; None when there is none or it can't be read, the picture then drawn
    without it."""
    if asset is None:
        return None
    try:
        return await fetch_image(asset.with_size(size).url)
    except Exception as error:
        logger.warn(
            f"Levels picture not read, drawn without it: {type(error).__name__}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return None


async def portrait_of(member: Any) -> Portrait:
    """`member` as the pictures of XP draw them: the name they go by, their avatar and
    their colour, Keiko's blue when they have none."""
    return Portrait(
        name=member.display_name,
        avatar=await picture(
            member.display_avatar, constants.LEVELS_PROFILE_AVATAR_SIZE
        ),
        accent=member.colour.value or int(colour("brand"), 16),
    )


async def level_up_message(
    member: Any, guild: Any, level_up: LevelUp, template: str, locale: str
) -> tuple[CardMessage, discord.File]:
    """The card that announces the level up of `member` in `guild`, in `locale`: the
    server's message filled for them above the picture of their level, ringed in the
    colour of the role by level it gave (Keiko's orange without one), the line of
    that role under it, and the file the picture is sent in."""
    portrait, icon = await asyncio.gather(
        portrait_of(member), picture(guild.icon, constants.LEVELS_PROFILE_ICON_SIZE)
    )
    given = guild.get_role(int(level_up.role_id)) if level_up.role_id else None
    ring = given.colour.value if given is not None else 0
    painted = await paint_level_up(
        LevelUpCard(
            portrait,
            str(level_up.level),
            guild.name,
            icon,
            ring or int(colour("secondary"), 16),
        )
    )
    file = discord.File(BytesIO(painted), filename=constants.LEVELS_LEVEL_UP_FILENAME)
    role = f"<@&{level_up.role_id}>" if level_up.role_id else ""
    card = response_card(
        "levels.ui.responses.level_up",
        locale,
        facts=command_facts(
            announcement=announcement_text(level_up, template, guild.name),
            given_role=role,
        ),
        attachment=file,
        component="level_up",
    )
    return CardMessage(card), file


async def announce(
    guild: Any,
    settings: LevelsSettings,
    rises: Sequence[Rise],
    given: Mapping[str, str],
) -> None:
    """Announce each milestone with its card in the channel the server chose, or the
    one the member chatted in, in the server's language, its mentions pinging
    nobody, then react to it so the members congratulate them."""
    locale = await server_language(str(guild.id))
    for rise in rises:
        chosen = settings.announce_where == "channel"
        channel_id = settings.channel_id if chosen else rise.channel_id
        channel = guild.get_channel(int(channel_id)) if channel_id else None
        member = await member_or_none(guild, rise.user_id) if channel else None
        if channel is None or member is None:
            continue
        level_up = LevelUp(
            rise.user_id, rise.milestone or rise.level, given.get(rise.user_id)
        )
        try:
            await post_level_up(
                channel, (member, guild), level_up, settings.message, locale
            )
        except discord.Forbidden as error:
            analytics.record_permission_failure(guild.id, "levels", error)
            continue
        analytics.record_value(guild.id, "levels")


async def post_level_up(
    channel: Any,
    whose: tuple[Any, Any],
    level_up: LevelUp,
    template: str,
    locale: str,
) -> Any:
    """Post the card of `level_up` of a member of a server (`whose`) in `channel`, in
    `locale`, its mentions pinging nobody, then react to it so the members
    congratulate them; the message sent, Discord's refusal to send raised."""
    member, guild = whose
    view, file = await level_up_message(member, guild, level_up, template, locale)
    sent = await channel.send(
        view=view, file=file, allowed_mentions=discord.AllowedMentions.none()
    )
    await _reacted(sent, guild.id)
    return sent


async def _reacted(sent: Any, guild_id: Any) -> None:
    try:
        await sent.add_reaction(Emojis.LEVEL_UP)
    except discord.HTTPException as error:
        logger.warn(
            f"Levels of guild {guild_id}: the level up card got no reaction in "
            f"channel {sent.channel.id}: {type(error).__name__}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


def digest_schedule(guild_id: Any) -> str:
    """The schedule a server's daily digest waits under."""
    return schedule_id("levels_digest", guild_id)


async def arm_digest(
    guild_id: str, now: datetime, keep_due: bool = True
) -> Optional[Mapping[str, Any]]:
    """Keep the server's daily digest due at its next midnight while it announces
    once a day, or when `keep_due` still at a time already due, and hand back its
    settings; drop the digest and hand back nothing otherwise."""
    config = await data().guild_cogs.find_cog_by_guild_id(guild_id, "levels")
    entry = digest_schedule(guild_id)

    if config is None or not is_feature_on(config):
        await data().keiko_schedules.delete_schedule(entry)
        return None
    if settings_of(config).announce_every != "daily":
        await data().keiko_schedules.delete_schedule(entry)
        return None
    if keep_due:
        armed = await data().keiko_schedules.find_schedule(entry)
        if armed is not None and aware(armed["due_at"]) <= now:
            return config
    due_at = next_day_start(await server_zone(guild_id), now)
    await data().keiko_schedules.upsert_schedule(
        entry, "levels_digest", None, due_at=due_at
    )
    return config


@dataclass(frozen=True)
class Climber:
    """A member a yes gives a role by level, and the level they are at."""

    id: str
    level: int


def _ladder_copy() -> LadderCopy:
    return LadderCopy(
        question="levels.ui.responses.ladder_confirm",
        group="levels.ui.texts.ladder_group",
        records="levels.ui.records.climbers",
    )


def _climber_line(climber: Climber, locale: str) -> str:
    return fill(
        ml("levels.ui.texts.ladder_member", locale),
        user=f"<@{climber.id}>",
        level=climber.level,
    )


def _lowest_xp(rungs: Sequence[Rung]) -> int:
    return xp_for_level(min(whole_number(rung.threshold) or 0 for rung in rungs))


async def climbers_by_role(
    config: Mapping[str, Any],
    guild: Any,
    level: Optional[str] = None,
    limit: int = constants.LEVELS_CLIMBERS_MAX,
) -> Optional[dict[str, list[Climber]]]:
    """The members a yes would give the role of the rung of `level`, of any rung
    when None, by the role they get, read from the members with at least the XP of
    its level; None when more than `limit` have it."""
    rungs = ladder()
    plan = rungs.plan(rungs.holding(config, rungs.started_over(config, level)), guild)
    asked = [
        rung
        for rung in plan.rungs
        if level is None or rungs.same(rung.threshold, level)
    ]
    if not asked:
        return {}

    lowest = _lowest_xp(asked)
    reached = await data().guild_levels.find_reached(guild.id, lowest, limit + 1)
    if len(reached) > limit:
        return None
    found: dict[str, list[Climber]] = {
        role: [] for role in dict.fromkeys(rung.role for rung in asked)
    }
    for document in reached:
        xp = int(document.get("xp") or 0)
        climber = Climber(str(document["user_id"]), level_of(xp))
        member = await members.find(guild, climber.id)
        climb = _climb_now(member, plan, climber.level) if member is not None else None
        given = [str(role.id) for role in climb.give] if climb is not None else []
        role = next((role for role in given if role in found), None)
        if role is not None:
            found[role].append(climber)
    return {role: climbers for role, climbers in found.items() if climbers}


def _climb_now(member: Any, plan: LadderPlan, level: int) -> Optional[Climb]:
    if member.bot:
        return None
    reached = [rung for rung in plan.rungs if reached_with(rung, level)]
    held = {str(role.id) for role in member.roles}
    return climb_of(held, reached, plan, lambda _rung: True)


async def ladder_question(
    document: Mapping[str, Any],
    context: CommitContext,
    level: Optional[str] = None,
    target: str = "",
) -> Optional[FollowUp]:
    """The question about the members already in the range of the rung of `level`,
    every rung when None, with who a yes would give its role; none when nobody is."""
    guild = context.guild
    if guild is None:
        return None
    found = await climbers_by_role(document, guild, level)
    uncounted = fill(
        ml("levels.ui.texts.ladder_uncounted", context.locale),
        members_count=at_least(constants.LEVELS_CLIMBERS_MAX, context.locale),
    )
    return climbers_question(
        found,
        lambda climber: _climber_line(climber, context.locale),
        guild,
        _ladder_copy(),
        context.locale,
        aside="ladder" if level is None else "rung",
        target=target,
        uncounted=uncounted,
    )


async def climb_reached(
    guild: Any, config: Mapping[str, Any], level: Optional[str]
) -> int:
    """Give every member already in the range of the rung of `level`, every rung when
    None, the role of the highest rung they reached and take the others; how many
    changed."""
    rungs = ladder()
    plan = rungs.plan(config, guild)
    asked = [
        rung
        for rung in plan.rungs
        if level is None or rungs.same(rung.threshold, level)
    ]
    if not asked:
        return 0

    reached = await data().guild_levels.find_reached(
        guild.id, _lowest_xp(asked), constants.LEVELS_LADDER_MEMBERS_MAX
    )
    changed = 0
    for document in reached:
        member = await members.find(guild, document["user_id"])
        level_now = level_of(int(document.get("xp") or 0))
        climb = _climb_now(member, plan, level_now) if member is not None else None
        if climb is not None and await climbed(member, climb, "levels"):
            changed += 1
    return changed


class LevelsFeature(GenericCogFeature):
    """XP and levels: the settings and the roles by level, the question a new rung
    asks, the preview of the announcement, the daily digest kept due, the reset of
    the server's XP, and the XP deleted with the feature."""

    panel_asides = ("reset",)

    def __init__(self) -> None:
        super().__init__("levels")

    async def open(self, context: OpenContext) -> Opened:
        """The document, its list of roles by level always there for the panel's
        Add, and the numbers of Keiko's table its card tells."""
        opened = await super().open(context)
        opened = replace(opened, values={**opened.values, **_table(context.locale)})
        if opened.document is None:
            return opened
        document = dict(opened.document)
        document.setdefault("level_roles", list_answer([]))
        return replace(opened, document=document)

    def item_document(self, item: Mapping[str, Answer], locale: str) -> dict[str, Any]:
        """A rung as the document stores it, counted from now until a yes clears its
        start."""
        return {**super().item_document(item, locale), "state": _started_now()}

    def edited_state(
        self, old: Mapping[str, Any], new: Mapping[str, Any]
    ) -> Mapping[str, Any] | None:
        """A role by level keeps its start while its level range stays the same, and
        counts from now once it changes."""
        if not ladder().same(_rung_level(old), _rung_level(new)):
            return _started_now()
        return dict(old.get("state") or {})

    async def before_setup(
        self,
        document: dict[str, Any],
        _answers: Mapping[str, Answer],
        _context: CommitContext,
    ) -> dict[str, Any]:
        """A setup saves the roles by level even with no rung, so the panel offers
        its Add, counts every rung from now until a yes clears its start, and keeps
        the moment Keiko starts counting the server's XP."""
        rungs = [
            {**item, "state": _started_now()}
            for item in items_of(document, ladder().key)
        ]
        return {
            **document,
            ladder().key: list_answer(ladder().lowest_first(rungs)),
            "state": {**dict(document.get("state") or {}), **_counting_now()},
        }

    async def save_items(
        self, context: CommitContext, saved: Any, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Store the roles by level, the lowest level range first."""
        return await super().save_items(context, saved, ladder().lowest_first(items))

    async def commit(
        self, kind: str, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Write the change, then keep the daily digest due only while the server
        announces once a day."""
        result = await super().commit(kind, payload, context)
        await self.best_effort(arm_digest(context.guild_id, utc_now()), context)
        return result

    async def commit_setup(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Save the settings, then ask about the members already past a rung."""
        result = await super().commit_setup(payload, context)
        document = dict(result.document or {})
        if not ladder().rungs(document):
            return result
        asks = await self.best_effort(ladder_question(document, context), context)
        return replace(result, asks=(asks,) if asks is not None else ())

    async def commit_add_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Save the rung, then ask about the members already in its range."""
        result = await super().commit_add_item(payload, context)
        added = self.item_document(payload["answers"], context.locale)
        return await self.asked_about(result, _rung_level(added), context)

    async def commit_edit_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Save the rung, and ask like a new one when its level range changed."""
        edited = self.shown_item(context, payload.get("index"))
        result = await super().commit_edit_item(payload, context)
        level = _rung_level(self.item_document(payload["answers"], context.locale))
        if ladder().same(level, _rung_level(edited)):
            return result
        return await self.asked_about(result, level, context)

    async def asked_about(
        self, result: CommitResult, level: Optional[str], context: CommitContext
    ) -> CommitResult:
        """The save with the question about the members already in the range of the
        rung of `level`, one item of the list."""
        document = dict(result.document or {})
        items = items_of(document, ladder().key)
        position = next(
            (
                index
                for index, item in enumerate(items)
                if ladder().same(_rung_level(item), level)
            ),
            None,
        )
        if position is None:
            return result
        target = f"{ladder().key}${position}"
        asks = await self.best_effort(
            ladder_question(document, context, level, target), context
        )
        return replace(result, asks=(asks,) if asks is not None else ())

    async def after_disable(
        self, _document: Mapping[str, Any], context: CommitContext
    ) -> None:
        """Delete every member's XP in the server, with all Keiko held of it."""
        deleted = await forget_server(context.guild_id)
        logger.info(
            f"Levels of guild {context.guild_id} deleted with the feature: "
            f"{deleted} member(s)",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )

    def asides(self) -> Mapping[str, AsideAction]:
        """The statistics, the preview of the announcement, the reset of the
        server's XP, asked first and typed, and the question a rung asks: every rung
        after the setup, one rung on the panel."""

        async def preview(interaction: Any, responses: Any) -> None:
            await send_preview(interaction, list(responses))

        async def reset(interaction: Any, _responses: Any) -> None:
            await self.reset_from_panel(interaction)

        async def every_rung(interaction: Any, _responses: Any) -> None:
            await self.give_rungs_now(interaction, None)

        async def rung(interaction: Any, responses: Any) -> None:
            await self.give_rungs_now(interaction, _level_shown(responses))

        async def climbed(interaction: Any, _responses: Any) -> JobDone:
            return await self.climbed_roles(interaction)

        return {
            **super().asides(),
            "preview": AsideAction(
                preview, defer=True, cooldown=view_constants.ACTION_COOLDOWN_SECONDS
            ),
            "reset": AsideAction(
                reset,
                confirm="levels.ui.responses.reset_confirm",
                confirm_values=_members_with_xp,
            ),
            "ladder": AsideAction(
                every_rung, confirm="levels.ui.responses.ladder_confirm", job=climbed
            ),
            "rung": AsideAction(rung, confirm="levels.ui.responses.ladder_confirm"),
        }

    async def give_rungs_now(
        self, interaction: discord.Interaction, level: Optional[str]
    ) -> None:
        """Say the roles by level are on their way over the question, then, outside
        the click, clear the start of the rung of `level` (every rung when None) and
        give its role to the members already in its range."""
        guild = interaction.guild
        if guild is None:
            return

        locale = str(interaction.locale)
        config = await data().guild_cogs.find_cog_by_guild_id(str(guild.id), self.key)
        if config is None or not is_feature_on(config):
            card = response_error_card("levels.ui.errors.ladder_deactivated", locale)
            await answer_with(interaction, card)
            return

        giving = response_card("levels.ui.responses.ladder_giving", locale, image=True)
        redraw = await answer_with(interaction, giving)
        context = _commit_context(interaction, guild, config)
        about = feature_path(interaction.client, self.key)
        self.in_background(
            self.climb_from_scratch(redraw, level, context, about), context
        )

    async def climbed_roles(self, interaction: discord.Interaction) -> JobDone:
        """Give every role by level to the members already in its range, after a
        setup's yes: the roles given, or that it failed and what to do."""
        guild = interaction.guild
        config = (
            await data().guild_cogs.find_cog_by_guild_id(str(guild.id), self.key)
            if guild is not None
            else None
        )
        work = (
            self.climbed_from_scratch(None, _commit_context(interaction, guild, config))
            if guild is not None and config is not None and is_feature_on(config)
            else None
        )
        return await job_done(
            work,
            "levels.ui.texts.done",
            "climbed",
            "ladder_failed",
            str(interaction.locale),
        )

    async def climbed_from_scratch(
        self, level: Optional[str], context: CommitContext
    ) -> int:
        """Clear the asked rungs' start, then give each member in their range their
        role; how many climbed."""
        started = ladder().started_over(context.document, level)
        document = await self.save_items(
            context, context.document.get(ladder().key), started
        )
        return await climb_reached(context.guild, document, level)

    async def climb_from_scratch(
        self,
        redraw: Redraw,
        level: Optional[str],
        context: CommitContext,
        about: str = "",
    ) -> None:
        """Clear the asked rungs' start, then give each member in their range their
        role, and say how many climbed; a failure is told with the generic error and
        the buttons it names, a report `about` this command among them."""
        try:
            changed = await self.climbed_from_scratch(level, context)
        except Exception:
            failed = response_error_card("generic", context.locale)
            items = error_items("generic", context.locale, admin=False, about=about)
            await redraw(failed, *action_row(items))
            raise

        given = response_card(
            "levels.ui.responses.ladder_given",
            context.locale,
            image=True,
            facts=command_facts(climbed=changed),
        )
        await redraw(given)

    async def reset_from_panel(self, interaction: discord.Interaction) -> None:
        """Delete every member's XP in the server of the click, count it again from
        now and say over the question how many members had some, then, outside the
        click, take the roles by level from whoever has one."""
        guild = interaction.guild
        if guild is None:
            return

        guild_id = str(guild.id)
        deleted = await reset_server(guild_id)
        await self.update_document(
            guild_id, {"state": _counting_now()}, str(interaction.user.id)
        )
        logger.info(
            f"Levels of guild {guild_id} reset by {interaction.user.id}: "
            f"{deleted} member(s)",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        done = response_card(
            "levels.ui.responses.reset_done",
            str(interaction.locale),
            image=True,
            facts=command_facts(count=deleted),
        )
        await answer_with(interaction, done)

        config = await data().guild_cogs.find_cog_by_guild_id(guild_id, self.key)
        if config is None or not ladder().rungs(config):
            return

        context = _commit_context(interaction, guild, config)
        self.in_background(take_level_roles(guild, config), context)


def _commit_context(
    interaction: discord.Interaction, guild: Any, config: Mapping[str, Any]
) -> CommitContext:
    return CommitContext(
        guild_id=str(guild.id),
        user_id=str(interaction.user.id),
        locale=str(interaction.locale),
        document=config,
        when=interaction.created_at,
        guild=guild,
    )


async def take_level_roles(guild: Any, config: Mapping[str, Any]) -> int:
    """Take every role by level from the members of the server who have one, one
    member at a time; how many lost one."""
    plan = ladder().plan(config, guild)
    ladder_roles = {rung.role for rung in plan.rungs} & set(plan.roles)
    taken = 0
    async for member in members.every_member(guild):
        held = [str(role.id) for role in member.roles]
        take = tuple(plan.roles[role] for role in held if role in ladder_roles)
        if member.bot or not take:
            continue
        try:
            await member.remove_roles(*take)
        except discord.Forbidden as error:
            analytics.record_permission_failure(guild.id, "levels", error)
            break
        except discord.HTTPException as error:
            logger.warn(
                f"Levels of guild {guild.id} kept the roles by level of member "
                f"{member.id}: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )
            continue
        taken += 1
    logger.info(
        f"Levels of guild {guild.id} reset: roles by level taken from {taken} "
        "member(s)",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )
    return taken


async def _members_with_xp(
    _document: Mapping[str, Any], locale: str, guild: Any = None
) -> Mapping[str, str]:
    count = await data().guild_levels.count_ranked(guild.id) if guild else 0
    return {"members_with_xp": number_label(count, locale)}


def _table(locale: str) -> dict[str, str]:
    milestones = [number_label(level, locale) for level in constants.LEVELS_MILESTONES]
    return {
        "weight_multiplier": number_label(constants.LEVELS_WEIGHT_MULTIPLIER, locale),
        "call_join_xp": number_label(constants.LEVELS_VOICE_JOIN_XP, locale),
        "call_minute_xp": number_label(constants.LEVELS_VOICE_MINUTE_XP, locale),
        "level_milestones": join_names(milestones, locale),
        "milestone_every": number_label(constants.LEVELS_MILESTONE_EVERY, locale),
    }


async def send_preview(
    interaction: discord.Interaction, responses: Sequence[Mapping[str, Any]]
) -> None:
    """Show the admin, privately, the card they would get on reaching the level range
    of the first role by level on screen, with its role, or the first milestone when
    there is none, read with the message on screen."""
    locale = str(interaction.locale)
    rows = {str(row.get("key")): row for row in responses}
    message = str(unwrap(rows.get("levelup_message", {})) or "")
    level = whole_number(_level_shown(responses))
    roles = ensure_list(unwrap(rows.get("role", {})))
    level_up = LevelUp(
        str(interaction.user.id),
        level or constants.LEVELS_MILESTONES[0],
        str(roles[0]) if level and roles else None,
    )
    view, file = await level_up_message(
        interaction.user, interaction.guild, level_up, message, locale
    )
    await interaction.followup.send(
        view=view,
        file=file,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


def _rung_level(item: Mapping[str, Any]) -> Optional[str]:
    return ladder().threshold_of(item)


def _level_shown(responses: Sequence[Mapping[str, Any]]) -> Optional[str]:
    shown = next((row for row in responses if row.get("key") == "level"), None)
    return None if shown is None else str(unwrap(shown))


def _started_now() -> dict[str, Any]:
    return {"since": utc_now()}


def _counting_now() -> dict[str, Any]:
    return {"counting_since": utc_now()}


def aware(moment: datetime) -> datetime:
    """`moment` as Mongo gives it back, in UTC when it carries no time zone."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


FEATURE = LevelsFeature()
