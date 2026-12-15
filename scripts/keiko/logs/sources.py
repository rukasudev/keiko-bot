"""The one source switch of the log reader.

The last 14 days, the current hour included, are read from Loki, which holds a line
within seconds of the bot logging it. Older hours are read from the local index: the
hourly files R2 keeps 90 days are downloaded into it the first time a command needs
them, and the daily files the logs files channel kept before the deploy are there once
`sync` read them. An hour two sources hold is read from the first of Loki, R2 and the
channel, never twice. Each read is named, so a command ends by saying what it read.
"""

import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.constants import Observability
from app.integrations import r2
from scripts.keiko.logs import fetch, loki, parse, store

LOKI_DAYS = 14
REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
REGEX_SPECIALS = set("\\.+*?()|[]{}^$`")


@dataclass(frozen=True)
class Selection:
    """Which lines a command reads: their levels, the run, server or session they
    belong to, a text their message or traceback holds, and how many of the newest."""

    levels: tuple[str, ...] = ()
    trace_id: str | None = None
    guild_id: str | None = None
    session_id: str | None = None
    text: str | None = None
    newest: int = 0


@dataclass
class Sources:
    """The sources one command reads, the window boundary between them, and what it
    read."""

    connection: sqlite3.Connection
    now: datetime
    environment: str = "prod"
    reader: loki.Reader | None = None
    bucket: r2.ObjectStore | None = None
    read: list[str] = field(default_factory=list)

    def lines(self, selection: Selection, start: datetime) -> list[dict[str, Any]]:
        """The lines `selection` names from `start` until now, oldest first, each hour
        from one source."""
        boundary = loki_boundary(self.now)
        records = self._recent(selection, max(start, boundary))
        if start < boundary:
            records += self._older(selection, start, boundary)

        records.sort(key=lambda record: str(record.get("ts") or ""))
        if selection.text:
            records = [record for record in records if holds(record, selection.text)]
        return records[-selection.newest :] if selection.newest else records

    def _recent(self, selection: Selection, start: datetime) -> list[dict[str, Any]]:
        if self.reader is None:
            self._name(
                f"the index {moment(start)}..now (Loki not read: set "
                f"{', '.join(loki.READ_ENV)})"
            )
            return self._indexed(selection, start, self.now)

        self._name(f"Loki {moment(start)}..now ({self.environment})")
        return self.reader.lines(
            logql(selection, self.environment), start, self.now, selection.newest
        )

    def _older(
        self, selection: Selection, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        if self.bucket is None:
            self._name(
                f"the index {moment(start)}..{moment(end)} (R2 not read: set "
                "R2_ENDPOINT and R2_READ_*)"
            )
        else:
            self._cache(self.bucket, start, end)
            self._name(f"R2 {moment(start)}..{moment(end)}")

        records = self._indexed(selection, start, end)
        if any(not str(record.get("origin")).startswith("r2:") for record in records):
            self._name(f"the channel's daily files {moment(start)}..{moment(end)}")
        return records

    def _cache(self, bucket: r2.ObjectStore, start: datetime, end: datetime) -> None:
        for item in fetch.iter_r2_hours(bucket, start, end):
            if store.already_synced(self.connection, item["message_id"]):
                continue
            records = list(
                parse.parse_attachment(item["filename"], bucket.get(item["key"]))
            )
            store.index_file(
                self.connection, item["message_id"], item["filename"], records
            )

    def _indexed(
        self, selection: Selection, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        rows = store.query(
            self.connection,
            text=selection.text,
            guild_id=selection.guild_id,
            session_id=selection.session_id,
            since=start.isoformat(),
            until=end.isoformat(),
            limit=selection.newest,
            levels=selection.levels,
            trace_id=selection.trace_id,
            environment=self.environment,
        )
        return [dict(row) for row in rows]

    def _name(self, read: str) -> None:
        if read not in self.read:
            self.read.append(read)


def opened(database: str, environment: str, now: datetime) -> Sources:
    """The sources the laptop's environment names: Loki and R2 when their read-only
    tokens are set, and the index at `database`."""
    load_environment()
    return Sources(
        connection=store.connect(database),
        now=now,
        environment=environment,
        reader=loki.reader() if loki.has_loki() else None,
        bucket=fetch.r2_bucket() if fetch.has_r2() else None,
    )


def load_environment() -> None:
    """Read the laptop's `.env` beside the repository, keeping what the shell set."""
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=False)


def now() -> datetime:
    """This moment, in UTC."""
    return datetime.now(timezone.utc)


def loki_boundary(now: datetime) -> datetime:
    """Where Loki's 14 days start, on the hour after, so no hour is split between Loki
    and R2."""
    oldest = now - timedelta(days=LOKI_DAYS)
    hour = oldest.replace(minute=0, second=0, microsecond=0)
    return hour if hour == oldest else hour + timedelta(hours=1)


def logql(selection: Selection, environment: str) -> str:
    """The LogQL query of `selection` over Keiko's lines of `environment`."""
    labels = [f'app="{Observability.LOKI_APP_LABEL}"', f'env="{environment}"']
    if len(selection.levels) == 1:
        labels.append(f'level="{selection.levels[0]}"')
    elif selection.levels:
        labels.append(f'level=~"{"|".join(selection.levels)}"')

    query = "{" + ", ".join(labels) + "}"
    if selection.text:
        query += f" |~ `(?i){escaped(selection.text)}`"
    for name, value in (
        ("trace_id", selection.trace_id),
        ("guild_id", selection.guild_id),
        ("session_id", selection.session_id),
    ):
        if value:
            quoted = str(value).replace("\\", "\\\\").replace('"', '\\"')
            query += f' | {name}="{quoted}"'
    return query


def escaped(text: str) -> str:
    """`text` as a regular expression that matches it inside a JSON line."""
    written = json.dumps(text, ensure_ascii=False)[1:-1]
    return "".join(
        "." if letter == "`" else f"\\{letter}" if letter in REGEX_SPECIALS else letter
        for letter in written
    )


def holds(record: dict[str, Any], text: str) -> bool:
    """Whether a line's message or traceback holds `text`, whatever its case."""
    wanted = text.casefold()
    return any(
        wanted in str(record.get(name) or "").casefold()
        for name in ("message", "traceback")
    )


def moment(value: datetime) -> str:
    """A moment as the `Read:` line writes it."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
