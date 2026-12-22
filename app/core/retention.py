"""How long Keiko keeps what names a server it left and what happened long ago, and
where a server's documents live."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from app import logger
from app.constants import Commands as constants
from app.constants import LogTypes as logconstants
from app.core import analytics, dispatch
from app.core.commands import guild_forgotten_hooks
from app.data import data
from app.data.keiko.schedules import schedule_id

OF_A_SERVER = ("guild", "events", "notifications", "reminders")
"""The databases whose every collection belongs to servers, the last two of v0.9."""

NAMED_BY_ID = ("analytics_guild_profile", "lifetime")
"""The collections of one document per server, its `_id` the server's."""

EVENTS = ("changes", "activity", "interactions", "commands")
"""The event collections of now; any other of `events` is an audit of v0.9."""


@dataclass(frozen=True)
class Place:
    """A collection that may hold documents of a server, and the field that names it."""

    database: str
    collection: str
    field: str


async def places() -> list[Place]:
    """Every collection a server may have documents in, read from the databases so a
    new one is never left out; all but `guild.settings`, which says when Keiko left."""
    databases = data().databases
    named = [
        (database, collection)
        for database in OF_A_SERVER
        for collection in await databases.collection_names(database)
        if (database, collection) != ("guild", "settings")
    ]
    named += [("analytics", "counts"), ("analytics", "lifetime"), ("traces", "runs")]
    return [
        Place(database, name, "_id" if name in NAMED_BY_ID else "guild_id")
        for database, name in named
    ]


async def erase_expired(inside: Collection[str], now: datetime) -> None:
    """Erase the servers Keiko left `RETENTION_DAYS` before `now` and is not `inside`,
    at most a night's share, then the changes and the runs older than that."""
    expired = now - timedelta(days=constants.RETENTION_DAYS)
    left = await data().guild_settings.find_ids_left_before(
        expired, constants.RETENTION_SERVERS_PER_NIGHT
    )
    servers, failed = 0, []
    for guild_id in left:
        if guild_id in inside:
            continue

        try:
            servers += await _erase_server(guild_id, expired)
        except Exception as error:
            failed.append((guild_id, error))

    if failed:
        first, reason = failed[0]
        logger.error(
            f"Servers not erased, tried again tomorrow: {len(failed)}, the first by "
            f"{type(reason).__name__}: {reason}",
            guild_id=first,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=reason,
        )

    records = await _erase_history(expired)
    if servers or records:
        logger.info(
            f"Erased after {constants.RETENTION_DAYS} days: servers Keiko left, "
            f"{servers}; old changes and runs, {records}",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )


async def _erase_server(guild_id: str, expired: datetime) -> int:
    for _key, forget in guild_forgotten_hooks():
        await forget(guild_id)
    for kind in dispatch.schedule_kinds():
        await data().keiko_schedules.delete_schedule(schedule_id(kind, guild_id))
    for place in await places():
        await data().databases.delete_guild_rows(
            place.database, place.collection, guild_id, place.field
        )

    erased = await data().guild_settings.delete_left(guild_id, expired)
    if erased:
        analytics.record("guild.forgotten")
        await analytics.flush()
    return erased


async def _erase_history(expired: datetime) -> int:
    events = await data().databases.collection_names("events")
    dated = [
        ("events", "changes", "ts"),
        ("events", "commands", "ts"),
        *(("events", name, "datetime") for name in events if name not in EVENTS),
        ("audit", "errors", "created_at"),
    ]
    erased = 0
    for database, collection, field in dated:
        batch = constants.RETENTION_DELETE_BATCH
        while batch == constants.RETENTION_DELETE_BATCH:
            batch = await data().databases.delete_before(
                database, collection, field, expired, constants.RETENTION_DELETE_BATCH
            )
            erased += batch
    return erased
