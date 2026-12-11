"""XP and levels as the bot saves them: a role by level as the form keeps it, and a
member's XP as the flush writes it in guild.levels, with the XP of a week or a month
and what the member wrote about themselves."""

from datetime import date, datetime, timezone
from typing import Any

from app.data.guild.levels import level_id


def level_rung(level: int, role_id: str, since: datetime | None = None) -> dict:
    """One role by level, as the form saves it: the lowest level of its range, its
    role and, when given, since when a member who reaches that range counts."""
    rung: dict[str, Any] = {
        "level": {"value": str(level), "title": "Faixa de nível"},
        "role": {"value": str(role_id), "title": "Cargo", "style": "role"},
    }
    if since is not None:
        rung["state"] = {"since": since}
    return rung


def period_xp(key: str, xp: int) -> dict:
    """The XP of a week (`2026-W48`) or a month (`2026-11`) as the flush writes it."""
    return {"key": key, "xp": xp}


def member_xp(
    guild_id: str,
    user_id: str,
    *,
    xp: int = 0,
    level: int = 0,
    messages: int = 0,
    voice_seconds: int = 0,
    chat: dict[str, Any] | None = None,
    voice: dict[str, Any] | None = None,
    leveled_on: date | None = None,
    milestone: int | None = None,
    week: dict[str, Any] | None = None,
    month: dict[str, Any] | None = None,
    about: str | None = None,
    show_info: bool | None = None,
    show_rank: bool | None = None,
) -> dict:
    """A member's document in guild.levels: XP, the level recorded, the counts, the
    chat and call days (`{days, streak, best, last_day}`), the last milestone and
    its day, the XP of a week and of a month (`period_xp`), what they wrote about
    themselves and whether their profile shows their information and their place."""
    document: dict[str, Any] = {
        "_id": level_id(guild_id, user_id),
        "guild_id": str(guild_id),
        "user_id": str(user_id),
        "xp": xp,
        "level": level,
        "messages": messages,
        "voice_seconds": voice_seconds,
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    if chat is not None:
        document["chat"] = chat
    if voice is not None:
        document["voice"] = voice
    if leveled_on is not None:
        document["leveled_on"] = leveled_on.isoformat()
    fields = (("milestone", milestone), ("week", week), ("month", month))
    chosen = (("about", about), ("show_info", show_info), ("show_rank", show_rank))
    for field, value in (*fields, *chosen):
        if value is not None:
            document[field] = value
    return document


def seed_member_xp(database: Any, guild_id: str, user_id: str, **fields: Any) -> dict:
    """Save a member's document in guild.levels, replacing the one before."""
    document = member_xp(guild_id, user_id, **fields)
    database.guild.levels.delete_one({"_id": document["_id"]})
    database.guild.levels.insert_one(document)
    return document


def stored_xp(database: Any, guild_id: str, user_id: str) -> dict | None:
    """A member's document in guild.levels, as stored."""
    return database.guild.levels.find_one({"_id": level_id(guild_id, user_id)})
