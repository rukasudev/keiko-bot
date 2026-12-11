"""Event documents as `analytics.record` writes them, for tests that seed the three
event collections directly."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core import analytics
from app.data import data, wait

BLOCK_LINKS = "block_links"
LINK_PROPS = (
    "channel_id",
    "link",
    "host",
    "mode",
    "reason",
    "rule",
    "match",
    "deleted",
)


def event(
    event_type: str,
    *,
    guild_id: str | None = None,
    cog: str | None = None,
    actor: Mapping[str, Any] | None = None,
    props: Mapping[str, Any] | None = None,
    session_id: str | None = None,
    ts: datetime | None = None,
) -> dict[str, Any]:
    """One envelope, with the fields `record` fills in."""
    return {
        "ts": ts or datetime.now(timezone.utc),
        "type": event_type,
        "guild_id": guild_id,
        "cog": cog,
        "actor": dict(actor or {"kind": "user", "id": None}),
        "trace_id": None,
        "session_id": session_id,
        "props": dict(props or {}),
        "v": 1,
    }


def blocked_link(row: Mapping[str, Any]) -> dict[str, Any]:
    """A `link.blocked` event from the fields a blocked-link row used to hold."""
    return event(
        "link.blocked",
        guild_id=row.get("guild_id"),
        cog=BLOCK_LINKS,
        actor={"kind": "user", "id": row.get("user_id")},
        props={name: row[name] for name in LINK_PROPS if name in row},
        ts=row.get("created_at"),
    )


def insert_blocked_link(row: Mapping[str, Any]) -> None:
    """Seed one blocked link the way the analytics writer writes it."""
    wait(data().events_activity.insert_many([blocked_link(row)]))


def blocked_links(guild_id: str) -> list[dict[str, Any]]:
    """A server's blocked links, newest first, as the records list reads them."""
    return wait(
        data().events_activity.find_by_guild(
            guild_id, cog=BLOCK_LINKS, types=["link.blocked"]
        )
    )


def record_event(
    event_type: str,
    *,
    guild_id: Any = None,
    user_id: Any = None,
    feature: str | None = None,
    session_id: str | None = None,
    **props: Any,
) -> dict[str, Any] | None:
    """`analytics.record` with the server, the member, the cog and the session named the
    way a test reads them, every other keyword a prop."""
    return analytics.record(
        event_type,
        guild_id=guild_id,
        cog=feature,
        actor=analytics.actor("user", user_id) if user_id else None,
        props=props,
        session_id=session_id,
    )


def stored(guild_id: str) -> list[dict[str, Any]]:
    """Every event a server has in the three collections, newest first."""
    found = [
        *wait(data().events_changes.find_by_guild(guild_id)),
        *wait(data().events_activity.find_by_guild(guild_id)),
        *wait(data().events_interactions.find_by_guild(guild_id)),
    ]
    return sorted(found, key=lambda document: document["ts"], reverse=True)


def age_events(
    mongo_client: Any, moment: datetime, session_id: str | None = None
) -> None:
    """Move the stored events, or one session's, to `moment` in the in-memory database."""
    for name in ("changes", "activity", "interactions"):
        for document in mongo_client.events[name]._data:
            if session_id is None or document.get("session_id") == session_id:
                document["ts"] = moment


def lifecycle(mongo_client: Any, guild_id: str, cog: str) -> list[str]:
    """The lifecycle keys of a cog's changes in a server, in the order they were written."""
    from app.core.cogs import lifecycle_key

    return [
        lifecycle_key(document["type"])
        for document in mongo_client.events.changes.find(
            {"guild_id": guild_id, "cog": cog}
        )
    ]


def day_count(
    mongo: Any,
    *,
    guild_id: str,
    key: str,
    event: str,
    count: int = 1,
    days_ago: int = 1,
) -> None:
    """Seed `count` of `event` for the feature `key`, `days_ago` days back, as
    `analytics.counts` keeps a server's month of counts by day."""
    moment = datetime.now(timezone.utc) - timedelta(days=days_ago)
    mongo.analytics.counts.insert_one(
        {
            "_id": f"{guild_id}|{moment:%Y-%m}|{key}|{days_ago}|{event}",
            "guild_id": guild_id,
            "month": f"{moment:%Y-%m}",
            "days": {f"{moment:%d}": {f"{event}|{key}": count}},
        }
    )
