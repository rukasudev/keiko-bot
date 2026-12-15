"""guild.messages: the messages Keiko posted in a server and edits later, one per
channel, cog and subject."""

from datetime import datetime, timezone
from typing import Any

from app.data.collection import Document, Repository


class Messages(Repository):
    """The messages Keiko keeps editing, by channel, cog and subject."""

    async def find_message(
        self, guild_id: Any, channel_id: Any, cog: str, subject: str
    ) -> Document | None:
        """The message a cog posted about `subject` in one channel of a server."""
        return await self._collection.find_one(
            {"_id": f"{guild_id}:{channel_id}:{cog}:{subject}"}
        )

    async def count_messages(self, cog: str, subject: str) -> int:
        """How many messages a cog posted about `subject`, in every server."""
        return await self._collection.count_documents({"cog": cog, "subject": subject})

    async def save_message(
        self,
        guild_id: Any,
        channel_id: Any,
        cog: str,
        subject: str,
        message_id: Any,
        expires_at: datetime | None = None,
    ) -> None:
        """Keep the id of the message a cog posted about `subject`, replacing the one
        before, forgotten at `expires_at` when given."""
        kept: dict[str, Any] = {
            "message_id": str(message_id),
            "updated_at": datetime.now(timezone.utc),
        }
        if expires_at is not None:
            kept["expires_at"] = expires_at
        await self._collection.update_one(
            {"_id": f"{guild_id}:{channel_id}:{cog}:{subject}"},
            {
                "$set": kept,
                "$setOnInsert": {
                    "guild_id": str(guild_id),
                    "channel_id": str(channel_id),
                    "cog": cog,
                    "subject": subject,
                },
            },
            upsert=True,
        )

    async def delete_message(
        self, guild_id: Any, channel_id: Any, cog: str, subject: str
    ) -> None:
        """Forget the message a cog posted about `subject` in a channel of a server."""
        await self._collection.delete_one(
            {"_id": f"{guild_id}:{channel_id}:{cog}:{subject}"}
        )
