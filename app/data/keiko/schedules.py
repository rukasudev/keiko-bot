"""keiko.schedules: what Keiko set for a time, on the reminders API or due on its own
loop, one document per thing scheduled."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.data.collection import Document, Repository
from app.data.util import parse_update_timestamp


def schedule_id(kind: str, *subject: Any) -> str:
    """The `_id` of the schedule of `kind` about `subject`, each part after the kind."""
    return ":".join([kind, *(str(part) for part in subject)])


def schedule_subject(schedule: dict[str, Any]) -> tuple[str, ...]:
    """What a schedule is about, read from its `_id` after the kind."""
    return tuple(str(schedule["_id"]).split(":")[1:])


class Schedules(Repository):
    """Everything Keiko scheduled for a time."""

    async def find_schedule(self, schedule_id: str) -> Document | None:
        """The schedule saved under `schedule_id`."""
        return await self._collection.find_one({"_id": schedule_id})

    async def find_schedule_by_reminder(self, reminder_id: Any) -> Document | None:
        """The schedule a reminder of the reminders API belongs to, its id read as
        text."""
        return await self._collection.find_one({"reminder_id": str(reminder_id)})

    async def find_schedules_by_kind(self, kind: str) -> list[Document]:
        """Every schedule of `kind`."""
        return await self._collection.find({"kind": kind}).to_list()

    async def find_schedules_of(self, kind: str, owner: Any) -> list[Document]:
        """Every schedule of `kind` about something of `owner`, its id
        `<kind>:<owner>:...`."""
        return await self._collection.find(_of(kind, owner)).to_list()

    async def delete_schedules_of(self, kind: str, owner: Any) -> int:
        """Delete the schedule of `kind` about `owner` and every one about something of
        it."""
        result = await self._collection.delete_many(
            {"$or": [{"_id": schedule_id(kind, owner)}, _of(kind, owner)]}
        )
        return result.deleted_count

    async def find_schedules_by_reminder(
        self, reminder_id: Any, kind: str | None = None
    ) -> list[Document]:
        """Every schedule one reminder serves, only those of `kind` when given."""
        query: dict[str, Any] = {"reminder_id": str(reminder_id)}
        if kind is not None:
            query["kind"] = kind
        return await self._collection.find(query).to_list()

    async def find_due_schedules(
        self, kinds: Sequence[str], now: datetime, limit: int
    ) -> list[Document]:
        """Schedules of `kinds` due at `now` or before, the longest overdue first."""
        cursor = self._collection.find(
            {"kind": {"$in": list(kinds)}, "due_at": {"$lte": now}}
        )
        return await cursor.sort("due_at", 1).limit(limit).to_list()

    async def find_schedules_missing_reminder(
        self, kind: str, limit: int
    ) -> list[Document]:
        """Schedules of `kind` whose reminder could not be created yet, the soonest due
        first."""
        cursor = self._collection.find({"reminder_id": None, "kind": kind})
        return await cursor.sort("due_at", 1).limit(limit).to_list()

    async def upsert_schedule(
        self,
        schedule_id: str,
        kind: str,
        reminder_id: Any,
        due_at: datetime | None = None,
        expires_at: datetime | None = None,
        attempt: int | None = None,
    ) -> Document:
        """Save a schedule; a `due_at`, `expires_at` or `attempt` left out keeps the
        stored one."""
        fields: dict[str, Any] = {
            "kind": kind,
            "reminder_id": None if reminder_id is None else str(reminder_id),
        }
        if due_at is not None:
            fields["due_at"] = due_at
        if expires_at is not None:
            fields["expires_at"] = expires_at
        if attempt is not None:
            fields["attempt"] = attempt

        update = parse_update_timestamp(fields)
        await self._collection.update_one(
            {"_id": schedule_id},
            {"$set": update, "$setOnInsert": {"created_at": update["updated_at"]}},
            upsert=True,
        )
        return {"_id": schedule_id, **update}

    async def set_schedule_due(self, schedule_id: str, due_at: datetime) -> int:
        """Record when the reminder of a saved schedule fires next."""
        result = await self._collection.update_one(
            {"_id": schedule_id},
            {"$set": parse_update_timestamp({"due_at": due_at})},
        )
        return result.modified_count

    async def extend_schedule_expiry(
        self, schedule_id: str, expires_at: datetime
    ) -> int:
        """Move the expiry of a schedule that has one."""
        result = await self._collection.update_one(
            {"_id": schedule_id, "expires_at": {"$exists": True}},
            {"$set": {"expires_at": expires_at}},
        )
        return result.modified_count

    async def delete_schedule_without_reminder(self, schedule_id: str) -> int:
        """Delete a schedule while it still has no reminder."""
        result = await self._collection.delete_one(
            {"_id": schedule_id, "reminder_id": None}
        )
        return result.deleted_count

    async def delete_schedule(self, schedule_id: str) -> int:
        """Delete the schedule saved under `schedule_id`."""
        result = await self._collection.delete_one({"_id": schedule_id})
        return result.deleted_count


def _of(kind: str, owner: Any) -> dict[str, Any]:
    first = schedule_id(kind, owner, "")
    return {"_id": {"$gte": first, "$lt": first[:-1] + ";"}}
