"""guild.logs_files, how far the logs files channel is cleared; guild.logs is no
longer written and has no repository until a later release drops it."""

from collections.abc import Mapping
from typing import Any

from app.data.collection import Document, Repository


class LogsFiles(Repository):
    """What Keiko knows of the logs files channel."""

    async def find_retention(self) -> Document | None:
        """How far back the logs files channel is known to hold none of Keiko's files
        past their age."""
        return await self._collection.find_one({"_id": "retention"})

    async def update_retention(self, fields: Mapping[str, Any]) -> Any:
        """Save how far back the channel is cleared."""
        return await self._collection.update_one(
            {"_id": "retention"}, {"$set": dict(fields)}, upsert=True
        )
