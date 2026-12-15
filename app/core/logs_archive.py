"""What Keiko keeps of its logs, its events and its database, where and for how long:
the hourly log files, each month's analytics events and the daily backup.

Every log line goes to the file of its UTC hour (`HourlyLogFiles`, `app/logger.py`).
Once an hour ends, the file is gzipped and uploaded to R2 (`logs/`, kept 90 days by
the bucket), and the local copy is deleted 48 hours later; without R2 it stays on disk
7 days. Each complete month of events goes to R2 once (`events/`, kept for good), with
no server or member in it, and a backup of Keiko's databases goes to R2 every day
(`backups/`, kept 31 days by the bucket), as one object. Both are sealed to one age
public key, so only the holder of the private key opens them.

Without R2 the backup and the archive are posted to the logs files channel as before,
in parts under its upload limit. Right after the backup, Keiko's own files on that
channel past their kind's age are deleted: backups after 30 days, the daily logs of
before the hourly files after 90 (`DAILY_LOGS_RETENTION_DAYS`), the monthly archive
never.
"""

import gzip
import heapq
import io
import json
import os
import re
import secrets
import shutil
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from hashlib import blake2b
from pathlib import Path
from typing import Any

import discord
import pyrage
from bson import json_util
from pyrage import x25519

from app import logger
from app.constants import Commands as constants
from app.constants import DBConfigs, DiscordLimits, Observability
from app.constants import LogTypes as logconstants
from app.core import debug_logs
from app.core.analytics import events_catalog
from app.core.threads import to_thread
from app.core.trace import as_utc
from app.data import data, iterate, wait
from app.integrations import r2
from app.migrations.runner import declared_structure


def files_channel(bot: Any, job: str) -> Any:
    """The logs files channel `job` posts to, or None, and a warning, when it is missing."""
    channel = bot.get_channel(bot.config.ADMIN_LOGS_FILES_CHANNEL_ID)
    if not channel:
        logger.warn(
            f"{job} not posted: the logs files channel was not found",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return None
    return channel


def sealing_key(bot: Any, job: str) -> x25519.Recipient | None:
    """Who `job`'s files are sealed to, or None, and a warning, without a valid key."""
    recipient = age_recipient(bot.config.BACKUP_AGE_PUBLIC_KEY)
    if recipient is None:
        logger.warn(
            f"{job} not posted: /keiko/backup/age_public_key "
            "(BACKUP_AGE_PUBLIC_KEY locally) is missing or is not an age public key, "
            "and a file is never posted unencrypted",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
    return recipient


def gzip_lines(lines: Iterable[str]) -> tuple[bytes | None, int]:
    """Stream lines into one gzip buffer. Returns (payload, line count), (None, 0) for none."""
    buffer = io.BytesIO()
    written = 0

    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as stream:
        for line in lines:
            stream.write((line + "\n").encode("utf-8"))
            written += 1

    if not written:
        return None, 0

    return buffer.getvalue(), written


def part_names(stem: str, extension: str, total: int) -> list[str]:
    """The names of a file sent in `total` parts: `stem.ext`, or `stem_1-of-3.ext` and on."""
    if total == 1:
        return [f"{stem}{extension}"]
    return [f"{stem}_{index}-of-{total}{extension}" for index in range(1, total + 1)]


def build_file(filename: str, payload: bytes) -> discord.File:
    """A payload as the attachment a channel receives."""
    return discord.File(io.BytesIO(payload), filename=filename)


def age_recipient(public_key: str | None) -> x25519.Recipient | None:
    """Who a file is sealed to; None without a valid age public key."""
    try:
        return x25519.Recipient.from_str((public_key or "").strip())
    except pyrage.RecipientError:
        return None


def seal(payload: bytes, recipient: x25519.Recipient) -> bytes:
    """`payload` encrypted to `recipient`, so only the matching private key opens it."""
    return pyrage.encrypt(payload, [recipient])


def plaintext_limit(limit: int) -> int:
    """The largest payload whose sealed file still fits in `limit` bytes."""
    chunks = -(-limit // DBConfigs.AGE_CHUNK_BYTES)
    return limit - DBConfigs.AGE_HEADER_BYTES - DBConfigs.AGE_TAG_BYTES * chunks


@dataclass(frozen=True)
class ArchiveFile:
    """One sealed file of a month's archive: its name, its bytes and how many events."""

    filename: str
    payload: bytes
    count: int


def last_month(now: datetime) -> datetime:
    """The first moment, in UTC, of the month before the one `now` is in."""
    this_month = now.astimezone(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return (this_month - timedelta(days=1)).replace(day=1)


async def is_archived(month: datetime) -> bool:
    """Whether the month's events were already posted."""
    archives = data().guild_analytics_archives
    return await archives.find_archived_month(month.strftime("%Y-%m")) is not None


async def months_to_archive(now: datetime) -> list[datetime]:
    """Every complete month never posted whose start the events still reach, oldest first."""
    reached = now - timedelta(seconds=constants.EVENTS_INTERACTIONS_TTL_SECONDS)
    months = []

    month = last_month(now)
    while month >= reached:
        months.append(month)
        month = last_month(month)

    return [month for month in reversed(months) if not await is_archived(month)]


async def night_missed(now: datetime) -> bool:
    """Whether the backup of `now`'s UTC day, due by `now`, was never kept or skipped
    since its hour: the night a restart or a stop lost."""
    due = now.astimezone(timezone.utc).replace(
        hour=constants.BACKUP_HOUR,
        minute=constants.BACKUP_MINUTE,
        second=0,
        microsecond=0,
    )
    if now < due:
        return False

    nights = await data().events_activity.find_by_guild(
        None, types=("job.files_kept",), since=due
    )
    return not any(
        night["props"].get("kind") == "backup"
        and night["props"].get("outcome") in ("kept", "skipped")
        for night in nights
    )


def build_month_files(
    month: datetime, limit: int | None, recipient: x25519.Recipient
) -> list[ArchiveFile]:
    """The month's events as gzipped Extended JSON Lines sealed to `recipient`, in halves
    of the month until every file fits in `limit` bytes, or in one file without a
    limit; none when nothing was recorded. Sessions are hashed with a key drawn for
    this pass alone and never kept."""
    key = secrets.token_bytes(32)
    budget = plaintext_limit(limit) if limit else None
    parts = _parts(month, _month_after(month), budget, key)
    names = part_names(f"keiko_events_{month:%Y-%m}", ".jsonl.gz.age", len(parts))

    return [
        ArchiveFile(name, seal(payload, recipient), count)
        for name, (payload, count) in zip(names, parts)
    ]


async def mark_archived(
    month: datetime, files: list[ArchiveFile], now: datetime
) -> None:
    """Remember the month went out, so no later pass posts it again."""
    await data().guild_analytics_archives.mark_month_archived(
        month.strftime("%Y-%m"),
        {
            "posted_at": now,
            "events": sum(part.count for part in files),
            "files": len(files),
        },
    )


def without_identity(event: Mapping[str, Any], key: bytes) -> dict[str, Any]:
    """An event with no server, member or other Discord id: only the envelope fields the
    archive keeps, the actor's kind without its id, no property named after an id or
    declared private, and its session hashed under `key`."""
    kept = {
        field: event[field]
        for field in constants.ANALYTICS_ARCHIVE_FIELDS
        if field in event
    }

    if "actor" in kept:
        kept["actor"] = {"kind": (kept["actor"] or {}).get("kind")}

    if "props" in kept:
        declaration = events_catalog().get(event.get("type"))
        private = set(declaration.private_props if declaration else ())
        kept["props"] = {
            name: value
            for name, value in (kept["props"] or {}).items()
            if not name.endswith("_id") and name not in private
        }

    if kept.get("session_id"):
        kept["session_id"] = blake2b(
            str(kept["session_id"]).encode("utf-8"), key=key, digest_size=8
        ).hexdigest()

    return kept


def _parts(
    start: datetime, end: datetime, limit: int | None, key: bytes
) -> list[tuple[bytes, int]]:
    payload, count = gzip_lines(
        json_util.dumps(
            without_identity(event, key), json_options=json_util.RELAXED_JSON_OPTIONS
        )
        for event in heapq.merge(
            iterate(data().events_activity.iter_between(start, end)),
            iterate(data().events_interactions.iter_between(start, end)),
            key=lambda event: as_utc(event["ts"]),
        )
    )
    if not payload:
        return []

    middle = start + (end - start) / 2
    if limit is None or len(payload) <= limit or count == 1 or middle == start:
        return [(payload, count)]
    return _parts(start, middle, limit, key) + _parts(middle, end, limit, key)


def _month_after(month: datetime) -> datetime:
    return (month + timedelta(days=32)).replace(day=1)


@dataclass(frozen=True)
class BackupFile:
    """One sealed zip of the backup: its name, its bytes and the documents of each collection."""

    filename: str
    payload: bytes
    counts: dict[str, int]


@dataclass(frozen=True)
class _Single:
    pair: tuple[str, str]
    payload: bytes
    counts: dict[str, int]


def backed_up_collections() -> list[tuple[str, str]]:
    """Every (database, collection) the backup copies: settings first, and last the
    collections whose documents expire a fixed time after they are written."""
    expiring = {
        (database, collection)
        for database, collections in declared_structure().items()
        for collection, indexes in collections.items()
        if any(spec.get("expireAfterSeconds", 0) > 0 for spec in indexes.values())
    }
    found = []

    for database, wanted in DBConfigs.BACKUP_COLLECTIONS.items():
        present = wait(data().databases.collection_names(database))
        names = (
            present if wanted is None else [name for name in present if name in wanted]
        )
        for collection in sorted(names):
            skipped = f"{database}.{collection}" in DBConfigs.BACKUP_SKIPPED_COLLECTIONS
            if not skipped and not collection.startswith("system."):
                found.append((database, collection))

    return sorted(found, key=lambda pair: pair in expiring)


def build_backup(
    now: datetime, limit: int | None, recipient: x25519.Recipient
) -> tuple[list[BackupFile], list[str]]:
    """Sealed zips of at most `limit` bytes, packed one collection at a time in order,
    and the collections too large on their own; one zip of every collection without a
    limit."""
    budget = plaintext_limit(limit) if limit else None
    singles: list[_Single] = []
    skipped: list[str] = []

    for pair in backed_up_collections():
        zipped = _zipped(pair, now, budget)
        if zipped is None:
            skipped.append(f"{pair[0]}.{pair[1]}")
        else:
            singles.append(_Single(pair, *zipped))

    sealed: list[tuple[bytes, dict[str, int]]] = []
    for pack in _packs(singles, budget):
        payload, counts = _merged(pack, now)
        encrypted = seal(payload, recipient)
        if limit and len(encrypted) > limit:
            skipped.extend(counts)
        else:
            sealed.append((encrypted, counts))

    names = part_names(f"keiko_backup_{now:%Y-%m-%d}", ".zip.age", len(sealed))
    files = [
        BackupFile(name, payload, counts)
        for name, (payload, counts) in zip(names, sealed)
    ]
    return files, skipped


def _packs(singles: list[_Single], limit: int | None) -> list[list[_Single]]:
    packs: list[list[_Single]] = []
    current: list[_Single] = []
    size = 0

    for single in singles:
        if current and limit and size + len(single.payload) > limit:
            packs.append(current)
            current, size = [], 0
        current.append(single)
        size += len(single.payload)

    if current:
        packs.append(current)
    return packs


def _merged(pack: list[_Single], now: datetime) -> tuple[bytes, dict[str, int]]:
    counts: dict[str, int] = {}
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for single in pack:
            name = f"{single.pair[0]}/{single.pair[1]}.jsonl"
            with zipfile.ZipFile(io.BytesIO(single.payload)) as alone:
                with alone.open(name) as source, archive.open(name, "w") as target:
                    shutil.copyfileobj(source, target)
            counts.update(single.counts)

        manifest = {"created_at": now.isoformat(), "collections": counts}
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))

    return buffer.getvalue(), counts


def _zipped(
    pair: tuple[str, str], now: datetime, limit: int | None
) -> tuple[bytes, dict[str, int]] | None:
    database, collection = pair
    written = 0
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        with archive.open(f"{database}/{collection}.jsonl", "w") as stream:
            for document in iterate(
                data().databases.iter_documents(database, collection)
            ):
                line = json_util.dumps(
                    document, json_options=json_util.CANONICAL_JSON_OPTIONS
                )
                stream.write((line + "\n").encode("utf-8"))
                written += 1
                if limit and buffer.tell() > limit:
                    return None

        counts = {f"{database}.{collection}": written}
        manifest = {"created_at": now.isoformat(), "collections": counts}
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))

    payload = buffer.getvalue()
    return (payload, counts) if not limit or len(payload) <= limit else None


async def store_backup(
    target: r2.Settings, now: datetime, recipient: x25519.Recipient
) -> BackupFile | None:
    """Build the backup of every collection off the loop as one sealed object, with no
    parts, and keep it in R2 under its day; None when there was nothing to read."""
    files, _skipped = await to_thread(build_backup, now, None, recipient)
    if not files:
        return None

    whole = files[0]
    collections, documents = len(whole.counts), sum(whole.counts.values())
    await _put(
        target,
        r2.backup_key(now),
        whole.payload,
        {"collections": str(collections), "documents": str(documents)},
    )
    logger.info(
        f"Daily backup kept in R2 as {r2.backup_key(now)}: {collections} collections, "
        f"{documents} documents",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )
    return whole


async def store_month(
    target: r2.Settings, month: datetime, recipient: x25519.Recipient
) -> list[ArchiveFile]:
    """Build the month's events off the loop as one sealed object and keep it in R2 for
    good; nothing is kept for a month without events."""
    files = await to_thread(build_month_files, month, None, recipient)
    for archived in files:
        await _put(
            target,
            r2.events_key(month),
            archived.payload,
            {"events": str(archived.count)},
        )
        logger.info(
            f"Events archive of {month:%Y-%m} kept in R2 as {r2.events_key(month)}: "
            f"{archived.count} events",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
    return files


async def _put(
    target: r2.Settings, key: str, payload: bytes, metadata: dict[str, str]
) -> None:
    bucket = await to_thread(r2.ObjectStore, target)
    await to_thread(bucket.put_bytes, key, payload, metadata)


@dataclass(frozen=True)
class Shipped:
    """One pass over the hourly log files: the hours folded, the files uploaded and
    deleted, and the failure that stopped the uploads."""

    folded: int
    uploaded: int
    deleted: int
    failure: str | None


def hour_start(moment: datetime) -> datetime:
    """The first moment, in UTC, of the hour `moment` is in."""
    return moment.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


async def ship_log_files(config: Any, before: datetime) -> Shipped | None:
    """Close the hours of the log files that began before `before`, fold each into its
    gzip file, upload what R2 lacks and delete the old files, off the loop; None
    without hourly files. Never logs: a failure goes to stderr and to the counters of
    `debug_logs.stats()`."""
    files = logger.hourly_files()
    if files is None:
        return None

    files.close_hours_before(before)
    try:
        shipped = await to_thread(
            ship_hours,
            files.directory,
            r2.settings(config),
            before,
            datetime.now(timezone.utc),
        )
    except Exception as error:  # noqa: BLE001 - reported out of band, never logged
        debug_logs.report_flush_failure(error, "log files pass")
        shipped = Shipped(0, 0, 0, f"{type(error).__name__}: {error}")

    debug_logs.count_uploads(shipped.uploaded, shipped.failure is not None)
    return shipped


def ship_hours(
    directory: Path, target: r2.Settings | None, before: datetime, now: datetime
) -> Shipped:
    """Fold every hour before `before`, upload the folded files to `target` when there
    is one, and delete the files past their age: uploaded after
    `LOG_FILES_KEPT_HOURS`, never uploaded after `LOG_FILES_UNSENT_DAYS`."""
    folded = 0
    for path in sorted([*directory.glob("*.jsonl"), *directory.glob("*.folding")]):
        hour = hour_of(path.name)
        if hour is not None and hour < before:
            _fold(directory, path, hour)
            folded += 1

    uploaded, failure = (
        _upload(directory, r2.ObjectStore(target)) if target else (0, None)
    )
    deleted = _delete_old(
        directory / Observability.LOG_FILES_UPLOADED_FOLDER,
        now - timedelta(hours=Observability.LOG_FILES_KEPT_HOURS),
    ) + _delete_old(
        directory, now - timedelta(days=Observability.LOG_FILES_UNSENT_DAYS)
    )
    return Shipped(folded, uploaded, deleted, failure)


def day_lines(directory: Path, day: date) -> bytes:
    """Every line the hourly files of `day` hold, hour by hour: the ones folded and
    the ones uploaded included, the open hour as far as it is written."""
    found = []
    for path in [
        *directory.glob("*.jsonl*"),
        *(directory / Observability.LOG_FILES_UPLOADED_FOLDER).glob("*.jsonl.gz"),
    ]:
        hour = hour_of(path.name)
        if hour is None or hour.date() != day or path.suffix == ".writing":
            continue
        found.append((hour, path.suffix != ".gz", path.name, path))

    lines = b""
    for _hour, raw, _name, path in sorted(found):
        held = path.read_bytes()
        lines += held if raw else gzip.decompress(held)
    return lines


def hour_of(name: str) -> datetime | None:
    """The hour a log file's name holds, or None for any other file."""
    try:
        hour = datetime.strptime(name.split(".")[0], Observability.LOG_FILE_STEM)
    except ValueError:
        return None
    return hour.replace(tzinfo=timezone.utc)


def _fold(directory: Path, path: Path, hour: datetime) -> None:
    taken = (
        path if path.suffix == ".folding" else path.with_name(f"{path.name}.folding")
    )
    if taken != path:
        os.replace(path, taken)

    folded = directory / f"{hour.strftime(Observability.LOG_FILE_STEM)}.jsonl.gz"
    sent = directory / Observability.LOG_FILES_UPLOADED_FOLDER / folded.name
    earlier = next((file for file in (folded, sent) if file.exists()), None)
    lines = gzip.decompress(earlier.read_bytes()) if earlier else b""

    writing = folded.with_name(f"{folded.name}.writing")
    writing.write_bytes(gzip.compress(lines + taken.read_bytes(), mtime=0))
    os.replace(writing, folded)
    sent.unlink(missing_ok=True)
    taken.unlink()


def _upload(directory: Path, bucket: r2.ObjectStore) -> tuple[int, str | None]:
    (directory / Observability.LOG_FILES_UPLOADED_FOLDER).mkdir(exist_ok=True)
    uploaded = 0

    for path in sorted(directory.glob("*.jsonl.gz")):
        hour = hour_of(path.name)
        if hour is None:
            continue

        records = gzip.decompress(path.read_bytes()).count(b"\n")
        try:
            bucket.put_file(r2.log_key(hour), str(path), {"records": str(records)})
        except Exception as error:  # noqa: BLE001 - reported out of band, never logged
            debug_logs.report_flush_failure(error, "log file upload")
            return uploaded, f"{type(error).__name__}: {error}"

        os.replace(
            path, directory / Observability.LOG_FILES_UPLOADED_FOLDER / path.name
        )
        uploaded += 1

    return uploaded, None


def _delete_old(directory: Path, cutoff: datetime) -> int:
    deleted = 0
    for path in directory.glob("*.jsonl.gz"):
        hour = hour_of(path.name)
        if hour is not None and hour < cutoff:
            path.unlink(missing_ok=True)
            deleted += 1
    return deleted


@dataclass(frozen=True)
class Kind:
    """Files Keiko posts under names that fully match `pattern`, kept `days` after posting."""

    pattern: str
    days: int


@dataclass(frozen=True)
class Cleared:
    """One pass: the files it deleted, the old files it left (the ones it failed to
    delete included), each delete error with how many files it hit, and what stopped it."""

    deleted: int
    left: int
    failures: dict[str, int]
    stopped: str | None

    def report(self) -> str:
        """The pass in one line for the log channel."""
        if self.stopped:
            line = (
                "Deleting old files from the logs files channel stopped after "
                f"{self.deleted} deleted ({self.stopped})"
            )
        else:
            line = f"Deleted {self.deleted} old file(s) from the logs files channel"

        if self.left:
            line += f", {self.left} left for the next passes"

        if self.failures:
            errors = "; ".join(
                f"{error} ({count})" for error, count in self.failures.items()
            )
            line += f"; {sum(self.failures.values())} could not be deleted: {errors}"

        return line


def daily_logs() -> Kind:
    """The daily log files of before the hourly ones: the structured export and the
    text log the rotating handler posted."""
    return Kind(
        r"keiko_logs_\d{4}-\d{2}-\d{2}\.jsonl\.gz|keiko_log\.log",
        constants.DAILY_LOGS_RETENTION_DAYS,
    )


def expiring_kinds(with_backups: bool) -> list[Kind]:
    """What a pass deletes once old: the daily logs, and the backups on a day one went out."""
    kinds = [daily_logs()]

    if with_backups:
        kinds.append(
            Kind(
                r"keiko_backup_\d{4}-\d{2}-\d{2}(?:_\d+-of-\d+)?\.zip\.age",
                constants.BACKUP_RETENTION_DAYS,
            )
        )

    return kinds


def kind_of(message: Any, author_id: int, kinds: list[Kind]) -> Kind | None:
    """The kind of a message `author_id` posted whose files all belong to it, else none."""
    names = [attachment.filename for attachment in message.attachments]
    if message.author.id != author_id or not names:
        return None

    return next(
        (
            kind
            for kind in kinds
            if all(re.fullmatch(kind.pattern, name) for name in names)
        ),
        None,
    )


async def delete_old_files(
    channel: Any, author_id: int, now: datetime, with_backups: bool
) -> Cleared:
    """Delete, oldest first and in at most LOGS_FILES_DELETES_PER_PASS attempts, the files
    `author_id` posted on `channel` past their kind's age, walking only the history after
    the last pass that had every kind and left nothing behind; an error stops the pass,
    and the result says how far it got."""
    kinds = expiring_kinds(with_backups)
    deleted, attempts, beyond_cap = 0, 0, 0
    failures: Counter[str] = Counter()
    stopped = None

    try:
        retention = await data().guild_logs_files.find_retention()
        async for message in channel.history(
            limit=None,
            after=as_utc(retention["cleared_until"]) if retention else None,
            before=now - timedelta(days=min(kind.days for kind in kinds)),
            oldest_first=True,
        ):
            kind = kind_of(message, author_id, kinds)
            if kind is None or message.created_at > now - timedelta(days=kind.days):
                continue

            if attempts >= constants.LOGS_FILES_DELETES_PER_PASS:
                beyond_cap += 1
                continue

            attempts += 1
            try:
                await message.delete()
            except discord.NotFound:
                deleted += 1
            except discord.HTTPException as error:
                failures[f"{type(error).__name__}: {error}"] += 1
            else:
                deleted += 1

        if with_backups and not beyond_cap and not failures:
            cleared_until = now - timedelta(days=max(kind.days for kind in kinds))
            await data().guild_logs_files.update_retention(
                {"cleared_until": cleared_until}
            )
    except Exception as error:
        stopped = f"{type(error).__name__}: {error}"

    return Cleared(
        deleted=deleted,
        left=beyond_cap + attempts - deleted,
        failures=dict(failures),
        stopped=stopped,
    )


@dataclass
class Kept:
    """What one night kept of one kind of file: where (`r2`, `channel` or nowhere),
    whether it was kept, failed or skipped and why, what it held, and the files a
    card attaches when no bucket keeps them."""

    kind: str
    place: str
    outcome: str
    key: str = ""
    collections: int = 0
    documents: int = 0
    events: int = 0
    reason: str = ""
    files: list[tuple[str, bytes]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def record(self) -> None:
        """Record the night's outcome as `job.files_kept`, for the daily report."""
        from app.core import analytics

        analytics.record(
            "job.files_kept",
            props={
                "kind": self.kind,
                "place": self.place,
                "outcome": self.outcome,
                "files": len(self.files) or (1 if self.key else 0),
                "collections": self.collections,
                "documents": self.documents,
                "events": self.events,
                "reason": self.reason or None,
            },
        )


def backup_kept(
    now: datetime, files: list[BackupFile], place: str, skipped: list[str] = ()
) -> Kept:
    """The backup a night built, as kept in R2 under its day or as the files the
    card carries."""
    counts = {name: count for part in files for name, count in part.counts.items()}
    return Kept(
        "backup",
        place,
        "kept" if files else "skipped",
        key=r2.backup_key(now) if place == "r2" else "",
        collections=len(counts),
        documents=sum(counts.values()),
        reason="" if files else "nothing_to_read",
        files=[]
        if place == "r2"
        else [(part.filename, part.payload) for part in files],
        skipped=list(skipped),
    )


def month_kept(month: datetime, files: list[ArchiveFile], place: str) -> Kept:
    """A month's events a night archived, as kept in R2 or as the files the card
    carries."""
    return Kept(
        "events",
        place,
        "kept" if files else "skipped",
        key=r2.events_key(month) if place == "r2" else "",
        events=sum(part.count for part in files),
        files=[]
        if place == "r2"
        else [(part.filename, part.payload) for part in files],
    )


async def post_files_card(
    bot: Any, now: datetime, backup: Kept | None, events: list[tuple[datetime, Kept]]
) -> bool:
    """Post the night's files card to the logs files channel: the backup, the logs of
    the day before and the months archived, each a download link when R2 keeps it,
    else carried inside the card; False when the channel is missing."""
    from app.core import log_cards

    channel = files_channel(bot, "Files card")
    if channel is None:
        return False

    target = r2.settings(bot.config)
    if target is not None:
        environment = "prod" if getattr(bot.config, "is_prod", bool)() else "dev"
        night = await to_thread(_stored_night, target, now, backup, events, environment)
        await channel.send(view=log_cards.files_card(night))
        return True

    night, carried, after = await to_thread(
        _attached_night, now, backup, events, channel.guild.filesize_limit
    )
    await channel.send(
        view=log_cards.files_card(night),
        files=[build_file(name, payload) for name, payload in carried],
    )
    for name, payload in after:
        await channel.send(file=build_file(name, payload))
    return True


def _stored_night(
    target: r2.Settings,
    now: datetime,
    backup: Kept | None,
    events: list[tuple[datetime, Kept]],
    environment: str,
) -> Any:
    from app.core import log_cards

    bucket = r2.ObjectStore(target)
    day = now.date()
    stored = []
    if backup is not None and backup.outcome == "kept":
        stored.append(
            log_cards.StoredFile(
                "💾",
                f"Backup of {log_cards.day_name(day)}",
                (
                    _held(backup),
                    f"Sealed with age and kept {Observability.BACKUPS_KEPT_DAYS} days",
                ),
                link=("Download", bucket.presigned_get(backup.key)),
            )
        )

    yesterday = day - timedelta(days=1)
    start, end = log_cards.day_window(yesterday)
    keys = bucket.list_keys(f"{r2.LOGS_PREFIX}{yesterday:%Y/%m/%d}/")
    records = sum(int((bucket.head(key) or {}).get("records") or 0) for key in keys)
    grafana = log_cards.grafana_explore("", start, end, environment)
    stored.append(
        log_cards.StoredFile(
            "🗂️",
            f"Logs of {log_cards.day_name(yesterday)}",
            (
                f"{log_cards.plural(records, 'record')} in "
                f"{log_cards.plural(len(keys), 'hourly file')}",
                "Kept 90 days and searchable for 14",
            ),
            link=("Open in Grafana", grafana) if grafana else None,
        )
    )

    for month, kept in events:
        if kept.outcome == "kept":
            stored.append(
                log_cards.StoredFile(
                    "🗃️",
                    f"Events of {month:%B}",
                    (
                        f"{log_cards.plural(kept.events, 'event')} sealed with age",
                        "Kept for good and posted on the 1st",
                    ),
                    link=("Download", bucket.presigned_get(kept.key)),
                )
            )
    return log_cards.NightFiles(day, tuple(stored), bucket=target.bucket)


def _attached_night(
    now: datetime,
    backup: Kept | None,
    events: list[tuple[datetime, Kept]],
    limit: int,
) -> tuple[Any, list[tuple[str, bytes]], list[tuple[str, bytes]]]:
    from app.core import log_cards

    day = now.date()
    yesterday = day - timedelta(days=1)
    kinds: list[tuple[Any, list[tuple[str, bytes]]]] = []
    if backup is not None and backup.files:
        said = (_held(backup), "Sealed with age", *_parts_said(backup))
        title = f"Backup of {log_cards.day_name(day)}"
        shown = log_cards.StoredFile("💾", title, said, problems=_left_out(backup))
        kinds.append((shown, backup.files))

    logs = _day_of_logs(yesterday)
    if logs is not None:
        name, payload, records = logs
        said = (log_cards.plural(records, "record"),)
        title = f"Logs of {log_cards.day_name(yesterday)}"
        kinds.append((log_cards.StoredFile("🗂️", title, said), [(name, payload)]))

    for month, kept in events:
        if kept.files:
            sealed = f"{log_cards.plural(kept.events, 'event')} sealed with age"
            said = (sealed, *_parts_said(kept))
            title = f"Events of {month:%B}"
            kinds.append((log_cards.StoredFile("🗃️", title, said), kept.files))

    carried: list[tuple[str, bytes]] = []
    after: list[tuple[str, bytes]] = []
    stored = []
    for shown, files in kinds:
        first = files[0]
        fits = len(carried) < DiscordLimits.FILES_PER_MESSAGE and (
            sum(len(payload) for _name, payload in carried) + len(first[1]) <= limit
        )
        (carried if fits else after).append(first)
        after.extend(files[1:])
        stored.append(replace(shown, attachment=first[0] if fits else None))
    return log_cards.NightFiles(day, tuple(stored)), carried, after


def _parts_said(kept: Kept) -> list[str]:
    from app.core import log_cards

    if len(kept.files) > 1:
        return [f"In {log_cards.plural(len(kept.files), 'file')}, one per message"]
    return []


def _left_out(kept: Kept) -> tuple[str, ...]:
    from app.core import log_cards

    if not kept.skipped:
        return ()

    names = log_cards.and_list([f"`{name}`" for name in kept.skipped])
    copies = "it" if len(kept.skipped) == 1 else "them"
    return (
        f"Left out of the backup, too large for this channel: {names}. "
        f"A manual `mongodump` still copies {copies}",
    )


def _held(backup: Kept) -> str:
    from app.core import log_cards

    collections = log_cards.plural(backup.collections, "collection")
    return f"{collections} and {log_cards.plural(backup.documents, 'document')}"


def _day_of_logs(day: Any) -> tuple[str, bytes, int] | None:
    files = logger.hourly_files()
    if files is None:
        return None

    lines = day_lines(files.directory, day)
    if not lines:
        return None

    name = f"keiko_logs_{day:%Y-%m-%d}.jsonl.gz"
    return name, gzip.compress(lines, mtime=0), lines.count(b"\n")
