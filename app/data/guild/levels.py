"""guild.levels: each member's XP in a server, the level it reached and the last
milestone with its day, the role by level it last gave, the days they chatted and
spent in a call, the XP of the week and of the month under way, written in bulk from
what Keiko gathered, and what the member chose for their profile."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, Optional

from pymongo import UpdateOne
from pymongo.errors import BulkWriteError

from app.data.collection import Document, Repository

PeriodField = Literal["week", "month"]


def level_id(guild_id: Any, user_id: Any) -> str:
    """The `_id` of a member's document in a server."""
    return f"{guild_id}:{user_id}"


@dataclass(frozen=True)
class Period:
    """A week or a month of a server's calendar as a member's document keeps its XP:
    the field it is stored under and its key (`2026-W48`, `2026-11`)."""

    field: PeriodField
    key: str

    @property
    def xp(self) -> str:
        """The path of the XP a member gathered in it."""
        return f"{self.field}.xp"


def period_on(field: PeriodField, day: date) -> Period:
    """The week, by ISO weeks from Monday, or the month the local `day` falls in."""
    if field == "week":
        year, week, _weekday = day.isocalendar()
        return Period(field, f"{year}-W{week:02d}")
    return Period(field, f"{day.year}-{day.month:02d}")


@dataclass(frozen=True)
class Gain:
    """What one member gathered in a server since the last write: XP, messages and
    seconds in a call, each local day they chatted or spent in a call, the XP of a
    day in a call, each with its day, added only while their last day in a call is
    before it, and the local day of the write, whose week and month its XP is added
    to, a new key starting the period again."""

    guild_id: str
    user_id: str
    xp: int = 0
    messages: int = 0
    voice_seconds: int = 0
    chat_days: tuple[date, ...] = ()
    voice_days: tuple[date, ...] = ()
    day_xp: tuple[tuple[date, int], ...] = ()
    xp_day: Optional[date] = None


@dataclass(frozen=True)
class ProfileChoices:
    """What a member chose for their profile in a server: what they wrote about
    themselves, empty for nothing, and whether it shows their information and their
    place in the ranking."""

    about: str = ""
    show_info: bool = True
    show_rank: bool = True


def profile_choices(document: Optional[Document]) -> ProfileChoices:
    """The choices a member's document keeps, each shown until they hid it."""
    stored = document or {}
    return ProfileChoices(
        about=str(stored.get("about") or ""),
        show_info=stored.get("show_info") is not False,
        show_rank=stored.get("show_rank") is not False,
    )


class Levels(Repository):
    """Every member's XP and activity days, one document per server and member."""

    async def add_gains(
        self, gains: Sequence[Gain], moment: datetime
    ) -> dict[int, str]:
        """Add each gain to its member's document in one round trip: a day counts
        once, the XP of a day in a call once a day, a streak grows on the day after
        its last and starts again from one after a gap, the best streak is kept,
        and the XP goes to the week and the month of the write too, each replaced
        once its key is a new one; the gains Mongo refused, by position, with its
        reason, and the others written."""
        if not gains:
            return {}

        operations = [
            UpdateOne(
                {"_id": level_id(gain.guild_id, gain.user_id)},
                _added(gain, moment),
                upsert=True,
            )
            for gain in gains
        ]
        try:
            await self._collection.bulk_write(operations, ordered=False)
        except BulkWriteError as error:
            refused = error.details.get("writeErrors") or []
            return {int(entry["index"]): str(entry.get("errmsg")) for entry in refused}
        return {}

    async def find_levels(self, members: Sequence[tuple[str, str]]) -> list[Document]:
        """The documents of these `(guild_id, user_id)` members."""
        ids = [level_id(guild_id, user_id) for guild_id, user_id in members]
        if not ids:
            return []
        return await self._collection.find({"_id": {"$in": ids}}).to_list()

    async def find_level(
        self, guild_id: Any, user_id: Any, today: date, gain: Optional[Gain] = None
    ) -> Optional[Document]:
        """A member's document, with what `gain` adds once it is written when given,
        each streak read as 0 once its last day is older than the day before `today`;
        None when nothing is stored or gained."""
        document = await self._collection.find_one({"_id": level_id(guild_id, user_id)})
        if gain is not None:
            document = _gained(document or {}, gain)
        return _shown(document, today) if document else None

    async def find_ranking(
        self, guild_id: Any, limit: int, skip: int = 0, period: Optional[Period] = None
    ) -> list[Document]:
        """A server's members with XP, the most first, `limit` of them after `skip`:
        their whole XP, or only the XP of `period` for the members whose last XP
        fell in it."""
        score = period.xp if period else "xp"
        cursor = self._collection.find({**_ranked(guild_id, period), score: {"$gt": 0}})
        cursor = cursor.sort([(score, -1), ("user_id", 1)])
        if skip:
            cursor = cursor.skip(skip)
        return await cursor.limit(limit).to_list()

    async def count_ranked(self, guild_id: Any) -> int:
        """How many members of a server have XP."""
        return await self._collection.count_documents(
            {"guild_id": str(guild_id), "xp": {"$gt": 0}}
        )

    async def rank_of(
        self, guild_id: Any, user_id: Any, period: Optional[Period] = None
    ) -> Optional[int]:
        """A member's place in the ranking of their server, by their whole XP or by
        the XP of `period`, the first being 1, or None while they have none there."""
        document = await self._collection.find_one({"_id": level_id(guild_id, user_id)})
        xp = scored(document, period) if document else 0
        if xp <= 0:
            return None

        score = period.xp if period else "xp"
        ahead = await self._collection.count_documents(
            {
                **_ranked(guild_id, period),
                "$or": [
                    {score: {"$gt": xp}},
                    {score: xp, "user_id": {"$lt": str(user_id)}},
                ],
            }
        )
        return ahead + 1

    async def find_reached(self, guild_id: Any, xp: int, limit: int) -> list[Document]:
        """The members of a server with at least `xp`, the most first, `limit` at
        most."""
        cursor = self._collection.find({"guild_id": str(guild_id), "xp": {"$gte": xp}})
        return await cursor.sort([("xp", -1), ("user_id", 1)]).limit(limit).to_list()

    async def find_leveled_on(
        self, guild_id: Any, day: date, limit: int
    ) -> list[Document]:
        """The members of a server whose last milestone was on the local `day`, the
        highest level first, `limit` at most."""
        cursor = self._collection.find(
            {"guild_id": str(guild_id), "leveled_on": day.isoformat()}
        )
        cursor = cursor.sort([("level", -1), ("user_id", 1)])
        return await cursor.limit(limit).to_list()

    async def count_leveled_on(self, guild_id: Any, day: date) -> int:
        """How many members of a server had their last milestone on the local
        `day`."""
        return await self._collection.count_documents(
            {"guild_id": str(guild_id), "leveled_on": day.isoformat()}
        )

    async def raise_level(
        self,
        guild_id: Any,
        user_id: Any,
        level: int,
        day: date,
        milestone: Optional[int] = None,
    ) -> bool:
        """Record that a member reached `level`, only while their document holds a
        lower one, with the `milestone` it reached and the local `day` it did when
        it reached one; True when this call raised it."""
        raised: dict[str, Any] = {"level": level}
        if milestone is not None:
            raised.update(milestone=milestone, leveled_on=day.isoformat())
        result = await self._collection.update_one(
            {"_id": level_id(guild_id, user_id), "level": {"$lt": level}},
            {"$set": raised},
        )
        return bool(result.modified_count)

    async def record_given_role(
        self, guild_id: Any, user_id: Any, role_id: str, day: date
    ) -> None:
        """Record the role by level a write gave a member and the local `day` it gave
        it."""
        await self._collection.update_one(
            {"_id": level_id(guild_id, user_id)},
            {"$set": {"given_role": str(role_id), "given_on": day.isoformat()}},
        )

    async def save_profile(
        self, guild_id: Any, user_id: Any, profile: ProfileChoices, moment: datetime
    ) -> None:
        """Keep what a member wrote about themselves in a server and whether their
        profile shows their information and their place, forgetting what they wrote
        when it is empty; a member with no document yet starts one with no XP."""
        about = profile.about
        written: dict[str, Any] = {
            "$set": {
                "updated_at": moment,
                "show_info": profile.show_info,
                "show_rank": profile.show_rank,
            }
        }
        if about:
            written["$set"]["about"] = about
        else:
            written["$unset"] = {"about": ""}
        await self._collection.update_one(
            {"_id": level_id(guild_id, user_id)},
            {
                **written,
                "$setOnInsert": {
                    "guild_id": str(guild_id),
                    "user_id": str(user_id),
                    "xp": 0,
                    "level": 0,
                },
            },
            upsert=True,
        )

    async def delete_level(self, guild_id: Any, user_id: Any) -> int:
        """Delete a member's document in a server."""
        result = await self._collection.delete_one({"_id": level_id(guild_id, user_id)})
        return result.deleted_count

    async def delete_guild_levels(self, guild_id: Any) -> int:
        """Delete every member's document of a server."""
        result = await self._collection.delete_many({"guild_id": str(guild_id)})
        return result.deleted_count


def scored(document: Document, period: Optional[Period] = None) -> int:
    """A member's whole XP, or the XP of `period`, 0 when their last XP fell in
    another one."""
    if period is None:
        return int(document.get("xp") or 0)
    saved = document.get(period.field)
    if not isinstance(saved, dict) or saved.get("key") != period.key:
        return 0
    return int(saved.get("xp") or 0)


def _ranked(guild_id: Any, period: Optional[Period]) -> dict[str, Any]:
    if period is None:
        return {"guild_id": str(guild_id)}
    return {"guild_id": str(guild_id), f"{period.field}.key": period.key}


def _periods(gain: Gain) -> list[Period]:
    if gain.xp_day is None or not (gain.xp or gain.day_xp):
        return []
    return [period_on("week", gain.xp_day), period_on("month", gain.xp_day)]


def _added(gain: Gain, moment: datetime) -> list[dict[str, Any]]:
    periods = _periods(gain)
    totals = {
        "guild_id": gain.guild_id,
        "user_id": gain.user_id,
        "xp": _sum("xp", gain.xp),
        "level": {"$ifNull": ["$level", 0]},
        "messages": _sum("messages", gain.messages),
        "voice_seconds": _sum("voice_seconds", gain.voice_seconds),
        "updated_at": moment,
    }
    for period in periods:
        totals.update(_period_added(period, gain.xp))

    days = [_marked("chat", day) for day in sorted(set(gain.chat_days))]
    earned = dict(gain.day_xp)
    for day in sorted({*gain.voice_days, *earned}):
        if earned.get(day):
            days.append(_first_in_a_call(day, earned[day], periods))
        days.append(_marked("voice", day))
    return [{"$set": totals}, *days]


def _sum(field: str, amount: int) -> dict[str, Any]:
    return {"$add": [{"$ifNull": [f"${field}", 0]}, amount]}


def _period_added(period: Period, xp: int) -> dict[str, Any]:
    current = {"$eq": [f"${period.field}.key", period.key]}
    kept = {"$cond": [current, {"$ifNull": [f"${period.xp}", 0]}, 0]}
    return {f"{period.field}.key": period.key, period.xp: {"$add": [kept, xp]}}


def _first_in_a_call(day: date, xp: int, periods: Sequence[Period]) -> dict[str, Any]:
    last = {"$ifNull": ["$voice.last_day", ""]}
    added = {"$cond": [{"$lt": [last, day.isoformat()]}, xp, 0]}
    paths = ["xp", *(period.xp for period in periods)]
    return {"$set": {path: {"$add": [f"${path}", added]} for path in paths}}


def _marked(activity: str, day: date) -> dict[str, Any]:
    marked = day.isoformat()
    before = (day - timedelta(days=1)).isoformat()
    last = {"$ifNull": [f"${activity}.last_day", ""]}
    days = {"$ifNull": [f"${activity}.days", 0]}
    streak = {"$ifNull": [f"${activity}.streak", 0]}
    seen = {"$gte": [last, marked]}
    grown = {"$cond": [{"$eq": [last, before]}, {"$add": [streak, 1]}, 1]}
    counted = {"$cond": [seen, streak, grown]}
    return {
        "$set": {
            f"{activity}.days": {"$cond": [seen, days, {"$add": [days, 1]}]},
            f"{activity}.streak": counted,
            f"{activity}.best": {
                "$max": [{"$ifNull": [f"${activity}.best", 0]}, counted]
            },
            f"{activity}.last_day": {"$max": [last, marked]},
        }
    }


def _gained(document: Document, gain: Gain) -> Document:
    voice_days = (*gain.voice_days, *(day for day, _xp in gain.day_xp))
    xp = gain.xp + _first_days_xp(document.get("voice"), gain.day_xp)
    gained = {
        **document,
        "guild_id": gain.guild_id,
        "user_id": gain.user_id,
        "xp": int(document.get("xp") or 0) + xp,
        "level": int(document.get("level") or 0),
        "messages": int(document.get("messages") or 0) + gain.messages,
        "voice_seconds": int(document.get("voice_seconds") or 0) + gain.voice_seconds,
    }
    for activity, days in (("chat", gain.chat_days), ("voice", voice_days)):
        if days:
            gained[activity] = _counted(document.get(activity), days)
    for period in _periods(gain):
        gained[period.field] = {"key": period.key, "xp": scored(document, period) + xp}
    return gained


def _first_days_xp(saved: Any, earned: Sequence[tuple[date, int]]) -> int:
    last = str(saved.get("last_day") or "") if isinstance(saved, dict) else ""
    added = 0
    for day, xp in sorted(earned):
        if last < day.isoformat():
            added += xp
            last = day.isoformat()
    return added


def _counted(saved: Any, marked: Sequence[date]) -> dict[str, Any]:
    counts = dict(saved) if isinstance(saved, dict) else {}
    last = str(counts.get("last_day") or "")
    days, streak, best = (
        int(counts.get(name) or 0) for name in ("days", "streak", "best")
    )
    for day in sorted(set(marked)):
        if last >= day.isoformat():
            continue
        streak = streak + 1 if last == (day - timedelta(days=1)).isoformat() else 1
        days, best, last = days + 1, max(best, streak), day.isoformat()
    return {**counts, "days": days, "streak": streak, "best": best, "last_day": last}


def _shown(document: Document, today: date) -> Document:
    yesterday = (today - timedelta(days=1)).isoformat()
    shown = dict(document)
    for activity in ("chat", "voice"):
        days = shown.get(activity)
        if isinstance(days, dict) and str(days.get("last_day") or "") < yesterday:
            shown[activity] = {**days, "streak": 0}
    return shown
