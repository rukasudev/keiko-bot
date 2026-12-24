"""Screen-share rooms as the bot keeps them in guild.rooms: one document per room a
member opened, open or over."""

from datetime import datetime, timedelta
from typing import Any


def room_document(
    room: str,
    guild_id: Any,
    owner_id: Any,
    opened_at: datetime,
    *,
    lasted: timedelta | None = None,
    hours: int = 6,
    peak: int = 0,
    channel_id: Any = 100,
    message_id: Any = 1000,
    plan: str = "free",
) -> dict[str, Any]:
    """A room `owner_id` opened in `guild_id` at `opened_at`, ending `hours` later;
    over after `lasted`, with the most people it had at once (`peak`), or open."""
    document: dict[str, Any] = {
        "_id": room,
        "guild_id": str(guild_id),
        "owner_id": str(owner_id),
        "channel_id": str(channel_id),
        "message_id": str(message_id),
        "plan": plan,
        "opened_at": opened_at,
        "expires_at": opened_at + timedelta(hours=hours),
        "state": "open",
    }
    if lasted is not None:
        document.update(
            state="over",
            ended_at=opened_at + lasted,
            reason="owner",
            minutes=int(lasted.total_seconds() // 60),
            peak=peak,
        )
    return document
