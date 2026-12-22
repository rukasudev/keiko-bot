"""What someone changed: a feature's config, a server setting, Keiko's presence.

Written at once by `analytics.record` and kept 400 days
(`app/core/retention.py`).
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.data.collection import Document
from app.data.events import EventCollection, selection


class Changes(EventCollection):
    """events.changes: every change, kept 400 days."""

    async def insert(self, document: Document) -> Any:
        """Write one change."""
        return await self._collection.insert_one(document)

    async def find_story(
        self,
        guild_id: Any,
        since: datetime,
        left_out: Sequence[str],
        skip: int,
        limit: int,
    ) -> list[Document]:
        """One page of a server's story, oldest first: its changes since `since` and
        its runs in `events.commands` whose outcome is not in `left_out`, `limit` of
        them after the first `skip`."""
        page = [*story(guild_id, since, left_out), {"$skip": skip}, {"$limit": limit}]
        return await (await self._collection.aggregate(page)).to_list()

    async def count_story(
        self, guild_id: Any, since: datetime, left_out: Sequence[str]
    ) -> int:
        """How many lines a server's story holds, as `find_story` reads them."""
        counted = [*story(guild_id, since, left_out), {"$count": "lines"}]
        rows = await (await self._collection.aggregate(counted)).to_list()
        return int(rows[0]["lines"]) if rows else 0


def story(guild_id: Any, since: datetime, left_out: Sequence[str]) -> list[Document]:
    """The pipeline of a server's changes and its runs since `since`, a run whose
    outcome is in `left_out` left out, oldest first."""
    since_then = {**selection(guild_id), "ts": {"$gte": since}}
    runs = {**since_then, "props.outcome": {"$nin": list(left_out)}}
    return [
        {"$match": since_then},
        {"$unionWith": {"coll": "commands", "pipeline": [{"$match": runs}]}},
        {"$sort": {"ts": 1}},
    ]
