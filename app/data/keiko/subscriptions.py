"""keiko.subscriptions: the external accounts Keiko follows, one document per
`{platform}:{account}`."""

from collections.abc import Mapping, Sequence
from typing import Any

from app.data.collection import Repository


class Subscriptions(Repository):
    """The accounts Keiko follows on every platform."""

    async def subscription_state(self, platform: str, account: str) -> dict[str, Any]:
        """What Keiko learned about one account on one platform, empty when it follows
        none."""
        stored = await self._collection.find_one(
            {"_id": f"{platform}:{account}"}, {"state": True}
        )
        return dict((stored or {}).get("state") or {})

    async def update_subscription_state(
        self, platform: str, account: str, fields: Mapping[str, Any]
    ) -> None:
        """Set `fields` in the account's `state`, creating its subscription when it has
        none."""
        await self._collection.update_one(
            {"_id": f"{platform}:{account}"},
            {
                "$set": {f"state.{name}": value for name, value in fields.items()},
                "$setOnInsert": {"platform": platform, "account": account},
            },
            upsert=True,
        )

    async def find_account(self, platform: str, field: str, value: Any) -> str | None:
        """The account on one platform whose `state.<field>` Keiko stored as `value`,
        None when it stored none."""
        stored = await self._collection.find_one(
            {
                "_id": {"$gte": f"{platform}:", "$lt": f"{platform};"},
                f"state.{field}": value,
            },
            {"_id": True},
        )
        return str(stored["_id"]).partition(":")[2] if stored else None

    async def clear_subscription_ids(
        self, platform: str, subscription_ids: Sequence[str]
    ) -> None:
        """Forget each of `subscription_ids` an account on one platform names, once the
        platform no longer holds it."""
        await self._collection.update_many(
            {
                "_id": {"$gte": f"{platform}:", "$lt": f"{platform};"},
                "state.subscription_id": {"$in": list(subscription_ids)},
            },
            {"$set": {"state.subscription_id": None}},
        )
