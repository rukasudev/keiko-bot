"""The stamps every write carries, and the operations that reach any collection."""

import datetime
from collections.abc import AsyncGenerator
from typing import Any

from app.data.collection import Client, Document


def parse_update_timestamp(data: dict[Any, Any]) -> dict[Any, Any]:
    """`data` stamped as updated now."""
    date = datetime.datetime.now(tz=datetime.timezone.utc)
    new_data = {"updated_at": date}
    new_data.update(data)
    return new_data


class Databases:
    """What reaches any collection by name: listing, a server's erasure, a backup."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def collection_names(self, database: str) -> list[str]:
        """The collections `database` holds."""
        return await self._client[database].list_collection_names()

    async def count_guild_rows(
        self, database: str, collection: str, guild_id: Any, field: str = "guild_id"
    ) -> int:
        """Count the documents of one guild, found by `field`."""
        return await self._client[database][collection].count_documents(
            {field: str(guild_id)}
        )

    async def delete_guild_rows(
        self, database: str, collection: str, guild_id: Any, field: str = "guild_id"
    ) -> int:
        """Delete the documents of one guild, found by `field`, and count them."""
        result = await self._client[database][collection].delete_many(
            {field: str(guild_id)}
        )
        return result.deleted_count

    async def delete_before(
        self,
        database: str,
        collection: str,
        field: str,
        moment: datetime.datetime,
        limit: int,
    ) -> int:
        """Delete at most `limit` documents whose `field` is before `moment`, and
        count them."""
        documents = self._client[database][collection]
        found = documents.find({field: {"$lt": moment}}, {"_id": True}).limit(limit)
        old = [document["_id"] async for document in found]
        if not old:
            return 0

        result = await documents.delete_many({"_id": {"$in": old}})
        return result.deleted_count

    async def iter_documents(
        self, database: str, collection: str
    ) -> AsyncGenerator[Document, None]:
        """Stream a collection, so the backup never holds one whole in memory."""
        async for document in self._client[database][collection].find({}):
            yield document
