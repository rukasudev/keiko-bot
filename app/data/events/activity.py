"""What a command did on its own: a blocked link, a refused delivery, a greeting.

Written in the analytics writer's batch and kept 90 days.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.data.events import BatchedEvents, counted, grouped, selection


class Activity(BatchedEvents):
    """events.activity: what the commands did, kept 90 days."""

    async def count_by_field(
        self,
        guild_id: Any,
        cog: str,
        field: str,
        types: Sequence[str] | None = None,
        since: datetime | None = None,
        limit: int | None = None,
    ) -> list[tuple[Any, int]]:
        """A server's events of one cog counted by the value at `field`, most first."""
        query = selection(guild_id, cog, types, since)
        return await counted(
            await self._collection.aggregate(grouped(query, field, limit))
        )
