"""Who is in each call of a server now, as Keiko follows them for XP: the members of
each call within a ceiling, how muted each is and the seconds each spent there with
someone and earning, and the local day each was last in a call with someone."""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from app import logger
from app.constants import LogTypes as logconstants
from app.core import trace

Member = tuple[str, str]


@dataclass(slots=True)
class InCall:
    """A member in a call now: when they joined and when their time was last
    credited; whether they are a bot, muted or deafened by themselves or by the
    server, or hold a role without XP; whether they are with someone and earning
    since `since`, and the seconds of each not credited yet."""

    user_id: str
    joined_at: datetime
    checkpoint: datetime
    since: datetime
    bot: bool = False
    self_mute: bool = False
    self_deaf: bool = False
    mute: bool = False
    deaf: bool = False
    no_xp: bool = False
    company: bool = False
    earning: bool = False
    company_seconds: float = 0.0
    earning_seconds: float = 0.0

    @property
    def silenced(self) -> bool:
        """Whether they are muted or deafened, by themselves or by the server."""
        return self.self_mute or self.self_deaf or self.mute or self.deaf

    def accrue(self, now: datetime) -> None:
        """Count the time since `since` as they were, with someone or alone, earning
        or not, and start counting again from `now`."""
        elapsed = max(0.0, (now - self.since).total_seconds())
        if self.company:
            self.company_seconds += elapsed
        if self.earning:
            self.earning_seconds += elapsed
        self.since = now

    def credit(self, now: datetime) -> tuple[int, int]:
        """The whole seconds with someone and the whole minutes earning up to `now`,
        taken; what is left of a second or a minute waits for the next credit."""
        self.accrue(now)
        seconds = int(self.company_seconds)
        minutes = int(self.earning_seconds // 60)
        self.company_seconds -= seconds
        self.earning_seconds -= minutes * 60
        self.checkpoint = now
        return seconds, minutes


class Calls:
    """The members in each call of each server, held within `ceiling`: a member who
    joins a call at the ceiling is left out, counted and logged, until someone
    leaves."""

    def __init__(self, ceiling: int) -> None:
        self.left_out = 0
        self._ceiling = ceiling
        self._held: dict[str, dict[str, dict[str, InCall]]] = {}
        self._where: dict[Member, str] = {}
        self._full = False

    def held(self) -> int:
        """How many members Keiko follows in a call."""
        return len(self._where)

    def humans(self) -> int:
        """How many of them are not bots."""
        return sum(
            not occupant.bot
            for channels in self._held.values()
            for occupants in channels.values()
            for occupant in occupants.values()
        )

    def guilds(self) -> list[str]:
        """The servers with someone in a call."""
        return list(self._held)

    def channels(self, guild_id: str) -> list[str]:
        """The calls of a server with someone in them."""
        return list(self._held.get(guild_id, {}))

    def where(self, guild_id: str, user_id: str) -> Optional[str]:
        """The call a member is in, None out of every call."""
        return self._where.get((guild_id, user_id))

    def get(self, guild_id: str, user_id: str) -> Optional[InCall]:
        """A member in a call, None out of every call."""
        channel_id = self.where(guild_id, user_id)
        if channel_id is None:
            return None
        return self._held[guild_id][channel_id][user_id]

    def in_call(self, guild_id: str, channel_id: str) -> list[InCall]:
        """The members of one call."""
        return list(self._held.get(guild_id, {}).get(channel_id, {}).values())

    def put(self, guild_id: str, channel_id: str, occupant: InCall) -> bool:
        """Follow `occupant` in a call; False when the ceiling leaves them out."""
        member = (guild_id, occupant.user_id)
        if member not in self._where and len(self._where) >= self._ceiling:
            self.left_out += 1
            if not self._full:
                self._full = True
                with trace.outside_any_trace():
                    logger.warn(
                        f"Calls reached {self._ceiling} members: a new one is left "
                        "out until someone leaves",
                        log_type=logconstants.COMMAND_WARN_TYPE,
                    )
            return False

        self.take(guild_id, occupant.user_id)
        self._held.setdefault(guild_id, {}).setdefault(channel_id, {})[
            occupant.user_id
        ] = occupant
        self._where[member] = channel_id
        return True

    def take(self, guild_id: str, user_id: str) -> Optional[InCall]:
        """Stop following a member, handing back what they had in their call."""
        channel_id = self._where.pop((guild_id, user_id), None)
        if channel_id is None:
            return None

        channels = self._held[guild_id]
        occupant = channels[channel_id].pop(user_id)
        if not channels[channel_id]:
            del channels[channel_id]
        if not channels:
            del self._held[guild_id]
        self._full = False
        return occupant

    def drop_server(self, guild_id: str) -> int:
        """Stop following every member in a server's calls, nothing credited; how
        many."""
        dropped = [
            user_id
            for occupants in self._held.get(guild_id, {}).values()
            for user_id in occupants
        ]
        for user_id in dropped:
            self.take(guild_id, user_id)
        return len(dropped)

    def forget_time(self, guild_id: str, now: datetime) -> None:
        """Forget the time not credited yet of everyone in a server's calls, counted
        again from `now`."""
        for occupants in self._held.get(guild_id, {}).values():
            for occupant in occupants.values():
                occupant.company_seconds = occupant.earning_seconds = 0.0
                occupant.since = occupant.checkpoint = now

    def clear(self) -> None:
        """Follow no one, as a fresh process would."""
        self._held.clear()
        self._where.clear()
        self._full = False


class CallDays:
    """The local day each member was last in a call with someone, held within
    `ceiling`: at the ceiling, and two days after it, the one counted longest ago is
    forgotten, so a member may count twice in a day rather than the process grow."""

    def __init__(self, ceiling: int) -> None:
        self._ceiling = ceiling
        self._held: OrderedDict[Member, date] = OrderedDict()

    def first(self, member: Member, day: date) -> bool:
        """Whether `member` is in a call with someone for the first time on `day`,
        counted when they are."""
        if self._held.get(member) == day:
            return False
        self.mark(member, day)
        return True

    def mark(self, member: Member, day: date) -> None:
        """Count `day` as one `member` was already in a call with someone."""
        self._held[member] = day
        self._held.move_to_end(member)
        stale = day - timedelta(days=2)
        while self._held and (
            len(self._held) > self._ceiling or next(iter(self._held.values())) < stale
        ):
            self._held.popitem(last=False)

    def forget(self, member: Member) -> None:
        """Forget the day `member` was last in a call with someone."""
        self._held.pop(member, None)

    def drop(self, match: Callable[[Member], bool]) -> int:
        """Forget the members `match` picks; how many."""
        dropped = [member for member in self._held if match(member)]
        for member in dropped:
            del self._held[member]
        return len(dropped)

    def held(self) -> int:
        """How many members were counted lately."""
        return len(self._held)

    def clear(self) -> None:
        """Count no one, as a fresh process would."""
        self._held.clear()
