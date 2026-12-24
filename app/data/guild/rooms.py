"""guild.rooms: one document per screen-share room a member opened in a server, when
it opened, until when it lasts, when its screen started and when it ended, how long
its screen was shared and the most people at once; forgotten 90 days after it opened."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.data.collection import Document, Repository


@dataclass(frozen=True)
class OpenedRoom:
    """A room as the member opened it: its id, where its card was posted, its plan,
    when it opened and when it ends, None for a room with no end."""

    room: str
    guild_id: str
    owner_id: str
    channel_id: str
    message_id: str
    plan: str
    opened_at: datetime
    expires_at: datetime | None


class Rooms(Repository):
    """The screen-share rooms of every server, by server and owner."""

    async def insert_room(self, opened: OpenedRoom) -> None:
        """Keep a room the moment it opens."""
        await self._collection.insert_one(
            {
                "_id": opened.room,
                "guild_id": opened.guild_id,
                "owner_id": opened.owner_id,
                "channel_id": opened.channel_id,
                "message_id": opened.message_id,
                "plan": opened.plan,
                "opened_at": opened.opened_at,
                "expires_at": opened.expires_at,
                "state": "open",
            }
        )

    async def find_room(self, room: str) -> Document | None:
        """The room kept under `room`, None once it is forgotten or was never kept."""
        return await self._collection.find_one({"_id": room})

    async def start_room(self, room: str, started_at: datetime) -> None:
        """Mark when a room's screen first started, once."""
        await self._collection.update_one(
            {"_id": room, "started_at": None}, {"$set": {"started_at": started_at}}
        )

    async def change_room(self, room: str, expires_at: datetime | None) -> None:
        """Keep the end a room's owner moved it to, None for a room with no end."""
        await self._collection.update_one(
            {"_id": room}, {"$set": {"expires_at": expires_at}}
        )

    async def end_room(
        self,
        room: str,
        ended_at: datetime,
        reason: str,
        minutes: int | None = None,
        peak: int | None = None,
    ) -> None:
        """Mark a room over: the first end it was given, why, and, when the service
        reports them, how long its screen was shared and the most people at once."""
        ended: dict[str, Any] = {"state": "over", "reason": reason}
        if minutes is not None:
            ended["minutes"] = minutes
        if peak is not None:
            ended["peak"] = peak
        await self._collection.update_one(
            {"_id": room}, {"$set": ended, "$min": {"ended_at": ended_at}}
        )

    async def find_open_rooms(
        self, guild_id: Any, owner_id: Any, now: datetime
    ) -> list[Document]:
        """A member's rooms in a server still open at `now`, the newest first."""
        cursor = self._collection.find(
            {
                "guild_id": str(guild_id),
                "owner_id": str(owner_id),
                "state": "open",
                "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}],
            }
        )
        return await cursor.sort([("opened_at", -1)]).to_list()

    async def find_rooms_since(
        self, guild_id: Any, owner_id: Any, since: datetime
    ) -> list[Document]:
        """A member's rooms in a server opened at `since` or later, the newest first."""
        cursor = self._collection.find(
            {
                "guild_id": str(guild_id),
                "owner_id": str(owner_id),
                "opened_at": {"$gte": since},
            }
        )
        return await cursor.sort([("opened_at", -1)]).to_list()

    async def find_rooms_by_owner(
        self, guild_id: Any, owner_id: Any, limit: int
    ) -> list[Document]:
        """A member's latest rooms in a server, the newest first, at most `limit`."""
        cursor = self._collection.find(
            {"guild_id": str(guild_id), "owner_id": str(owner_id)}
        )
        return await cursor.sort([("opened_at", -1)]).limit(limit).to_list()
