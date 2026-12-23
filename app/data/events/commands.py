"""One document per run of any command, kept 400 days (`app/core/retention.py`): how
it started and how it ended.

Written in the analytics writer's batch, erased by Forget analytics on a server's
/admin card.
"""

from datetime import datetime
from typing import Any

from app.data.collection import Document
from app.data.events import BatchedEvents, counted, grouped, newest_first, selection


class Commands(BatchedEvents):
    """events.commands: one document per run, kept 400 days."""

    async def find_runs(
        self, guild_id: Any, since: datetime, until: datetime
    ) -> list[Document]:
        """A server's runs from `since` up to `until`, newest first."""
        query = {**selection(guild_id), "ts": {"$gte": since, "$lt": until}}
        found = self._collection.find(query, {"_id": False})
        return await newest_first(found, None).to_list()

    async def find_day(self, since: datetime, until: datetime) -> list[Document]:
        """Every server's runs from `since` up to `until`, oldest first."""
        found = self._collection.find(
            {"ts": {"$gte": since, "$lt": until}}, {"_id": False}
        )
        return await found.sort("ts", 1).to_list()

    async def count_by_outcome(
        self, since: datetime, until: datetime
    ) -> list[tuple[Any, int]]:
        """Every server's runs from `since` up to `until`, counted by outcome."""
        query = {"ts": {"$gte": since, "$lt": until}}
        return await counted(
            await self._collection.aggregate(grouped(query, "props.outcome"))
        )
