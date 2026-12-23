"""guild.settings: one document per server, its language, time zone and prefix in
`options`, its owner, who added Keiko, its name and Keiko's presence in `state`, read
as the flat server document."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from app.data.collection import Document, Repository


class Settings(Repository):
    """Every server's settings."""

    async def find_settings(self, guild_id: Any) -> Document | None:
        """The server document: `guild_id`, the options at the top, its owner, who
        added Keiko, its name, Keiko's presence and the stamps."""
        stored = await self._collection.find_one({"_id": str(guild_id)})
        return None if stored is None else _flat(stored)

    async def find_present_ids(self) -> set[str]:
        """The servers recorded as having Keiko."""
        found = self._collection.find({"state.present": True}, {"_id": True})
        return {str(document["_id"]) async for document in found}

    async def find_ids_left_before(self, moment: datetime, limit: int) -> list[str]:
        """At most `limit` servers Keiko left at `moment` or before and never came back
        to, the longest gone first."""
        found = self._collection.find(_left_before(moment), {"_id": True})
        found = found.sort("state.left_at", 1).limit(limit)
        return [str(document["_id"]) async for document in found]

    async def record_join(
        self,
        guild_id: Any,
        owner_id: str,
        options: Mapping[str, Any],
        name: str,
        added_by: str | None = None,
    ) -> Any:
        """Keiko is in the server called `name` from now, owned by `owner_id` and added
        by `added_by`, none when unknown; `options` only where the server has none
        saved. A server Discord cannot show has no name, and keeps the name and the
        owner of before."""
        now = datetime.now(tz=timezone.utc)
        joined: dict[str, Any] = {
            "$set": {
                "state.present": True,
                "state.joined_at": now,
                "updated_at": now,
            },
            "$setOnInsert": {"options": dict(options), "created_at": now},
        }
        shown = {"state.owner_id": str(owner_id), "state.name": name}
        joined["$set" if name else "$setOnInsert"].update(shown)
        if added_by is None:
            joined["$unset"] = {"state.added_by": ""}
        else:
            joined["$set"]["state.added_by"] = str(added_by)
        return await self._collection.update_one(
            {"_id": str(guild_id)}, joined, upsert=True
        )

    async def record_leave(self, guild_id: Any) -> Any:
        """Keiko left the server now."""
        now = datetime.now(tz=timezone.utc)
        return await self._collection.update_one(
            {"_id": str(guild_id)},
            {"$set": {"state.present": False, "state.left_at": now, "updated_at": now}},
        )

    async def is_left_before(self, guild_id: Any, moment: datetime) -> bool:
        """Whether Keiko left the server at `moment` or before and never came back."""
        found = await self._collection.find_one(
            {"_id": str(guild_id), **_left_before(moment)}, {"_id": True}
        )
        return found is not None

    async def delete_left(self, guild_id: Any, moment: datetime) -> int:
        """Forget the server while it is still one Keiko left at `moment` or before."""
        result = await self._collection.delete_one(
            {"_id": str(guild_id), **_left_before(moment)}
        )
        return result.deleted_count

    async def set_name(self, guild_id: Any, name: str) -> Any:
        """The server is called `name` from now."""
        return await self._collection.update_one(
            {"_id": str(guild_id)},
            {"$set": {"state.name": name, "updated_at": datetime.now(tz=timezone.utc)}},
        )

    async def set_option(self, guild_id: Any, key: str, value: Any) -> Any:
        """Save one of the server's options."""
        return await self._collection.update_one(
            {"_id": str(guild_id)},
            {
                "$set": {
                    f"options.{key}": value,
                    "updated_at": datetime.now(tz=timezone.utc),
                }
            },
        )

    async def count_servers_by_owner(self, owner_id: str) -> int:
        """How many servers `owner_id` owns."""
        return await self._collection.count_documents({"state.owner_id": str(owner_id)})

    async def find_servers_by_owner(self, owner_id: str) -> list[Document]:
        """The server documents of the servers `owner_id` owns."""
        found = self._collection.find({"state.owner_id": str(owner_id)})
        return [_flat(stored) async for stored in found]

    async def find_servers_by_added_by(self, user_id: str) -> list[Document]:
        """The server documents of the servers `user_id` added Keiko to."""
        found = self._collection.find({"state.added_by": str(user_id)})
        return [_flat(stored) async for stored in found]

    async def count_absent(self, guild_ids: Sequence[Any]) -> int:
        """How many of `guild_ids` Keiko is no longer in."""
        return await self._collection.count_documents(
            {
                "_id": {"$in": [str(guild_id) for guild_id in guild_ids]},
                "state.present": False,
            }
        )

    async def count_present_by_option(self, key: str) -> dict[str, int]:
        """How many servers Keiko is in hold each value of their option `key`."""
        rows = await self._collection.aggregate(
            [
                {"$match": {"state.present": True}},
                {"$group": {"_id": f"$options.{key}", "count": {"$sum": 1}}},
            ]
        )
        return {
            str(row["_id"]): int(row["count"])
            for row in await rows.to_list()
            if row["_id"] is not None
        }

    async def find_every_server(self) -> list[Document]:
        """Every server document Keiko recorded, the ones it left included."""
        return [_flat(stored) async for stored in self._collection.find({})]


def _left_before(moment: datetime) -> dict[str, Any]:
    return {"state.present": False, "state.left_at": {"$lte": moment}}


def _flat(stored: Mapping[str, Any]) -> Document:
    state = stored.get("state") or {}
    document: Document = {"guild_id": str(stored["_id"])}
    document.update(stored.get("options") or {})
    for field in ("owner_id", "added_by", "name", "present", "joined_at", "left_at"):
        document[field] = state.get(field)
    for stamp in ("created_at", "updated_at"):
        document[stamp] = stored.get(stamp)
    return document
