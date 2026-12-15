"""The local index of the log reader, the cache of what Loki no longer holds.

SQLite over message and traceback. It holds the cold tail, anything older than the 14
days Loki keeps searchable: the hourly files R2 keeps 90 days, cached here the first
time a command reads them, and the daily files the Discord logs channel kept before
them, indexed by `sync`. Past 90 days this index is the only copy of the logs: keep it
backed up.

Idempotence keys on the Discord message id, never on the filename. Every nightly
attachment is literally `logs/keiko_log.log` — `doRollover` posts `baseFilename`
as-is — so 745 days of history arrive under one name. A filename key skips 744 of
them and reports success.
"""

import json
import os
import re
import sqlite3
from collections.abc import Iterable
from typing import Any

DEFAULT_PATH = os.path.expanduser("~/.keiko/logs.db")

# Bumped when the shape changes; the old index is kept aside before the new shape replaces it.
SCHEMA_VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id            INTEGER PRIMARY KEY,
    ts            TEXT,
    level         TEXT,
    message       TEXT,
    log_type      TEXT,
    guild_id      TEXT,
    user_id       TEXT,
    interaction_id TEXT,
    channel_id    TEXT,
    feature       TEXT,
    source        TEXT,
    session_id    TEXT,
    trace_id      TEXT,
    module        TEXT,
    function      TEXT,
    line          INTEGER,
    traceback     TEXT,
    env           TEXT,
    app_version   TEXT,
    error         TEXT,
    signature     TEXT,
    subject       TEXT,
    origin        TEXT NOT NULL,
    origin_ref    TEXT NOT NULL,
    UNIQUE(origin, origin_ref)
);
CREATE INDEX IF NOT EXISTS entries_ts ON entries(ts);
CREATE INDEX IF NOT EXISTS entries_level_ts ON entries(level, ts);
CREATE INDEX IF NOT EXISTS entries_guild_ts ON entries(guild_id, ts);
CREATE INDEX IF NOT EXISTS entries_session ON entries(session_id);
CREATE INDEX IF NOT EXISTS entries_trace ON entries(trace_id);
CREATE INDEX IF NOT EXISTS entries_origin ON entries(origin);

CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts
USING fts5(message, traceback, content='entries', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS entries_ai AFTER INSERT ON entries BEGIN
    INSERT INTO entries_fts(rowid, message, traceback)
    VALUES (new.id, new.message, new.traceback);
END;

CREATE TABLE IF NOT EXISTS synced_files (
    message_id  TEXT PRIMARY KEY,
    filename    TEXT,
    entries     INTEGER,
    synced_at   TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

COLUMNS = (
    "ts",
    "level",
    "message",
    "log_type",
    "guild_id",
    "user_id",
    "interaction_id",
    "channel_id",
    "feature",
    "source",
    "session_id",
    "trace_id",
    "module",
    "function",
    "line",
    "traceback",
    "env",
    "app_version",
    "error",
    "signature",
    "subject",
)

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

LEGACY_SIGNATURE_LENGTH = 160
NEWEST_TRACES = 3
FRAME = re.compile(
    r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<function>.+)$', re.M
)
OWN_CODE = ("app/", "scripts/", "__main__.py")
IMAGE_ROOT = "/app/"


def connect(path: str = DEFAULT_PATH) -> sqlite3.Connection:
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    _reset_if_stale(connection, path)
    connection.executescript(SCHEMA)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return connection


def _reset_if_stale(connection: sqlite3.Connection, path: str) -> None:
    """An index built by an older shape is copied to `<path>.v<version>`, then dropped.

    `sync` rebuilds what the channel still holds; the copy keeps what it no longer does.
    """
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return

    existing = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','trigger')"
        )
    ]
    if not existing:
        return

    kept = sqlite3.connect(f"{path}.v{version}")
    try:
        connection.backup(kept)
    finally:
        kept.close()

    connection.executescript(
        "DROP TRIGGER IF EXISTS entries_ai;"
        "DROP TABLE IF EXISTS entries_fts;"
        "DROP TABLE IF EXISTS entries;"
        "DROP TABLE IF EXISTS synced_files;"
    )
    connection.commit()


def already_synced(connection: sqlite3.Connection, message_id: str) -> bool:
    """Keyed on the message, because every attachment shares one filename."""
    row = connection.execute(
        "SELECT 1 FROM synced_files WHERE message_id = ?", (str(message_id),)
    ).fetchone()
    return row is not None


def insert_entries(
    connection: sqlite3.Connection,
    records: Iterable[dict[str, Any]],
    origin: str,
) -> int:
    """Returns how many rows were new; re-running the same origin adds none.

    `origin` must be the Discord message id. Using the filename would make every
    day collide on `UNIQUE(origin, origin_ref)`, so two days holding the same
    line would keep only one of them.
    """
    inserted = 0
    statement = (
        f"INSERT OR IGNORE INTO entries ({', '.join(COLUMNS)}, origin, origin_ref) "
        f"VALUES ({', '.join('?' * len(COLUMNS))}, ?, ?)"
    )

    for index, record in enumerate(records):
        values = [record.get(column) for column in COLUMNS]
        cursor = connection.execute(statement, values + [origin, f"{origin}#{index}"])
        inserted += cursor.rowcount

    connection.commit()
    return inserted


def mark_synced(
    connection: sqlite3.Connection, message_id: str, filename: str, entries: int
) -> None:
    connection.execute(
        "INSERT OR REPLACE INTO synced_files (message_id, filename, entries) "
        "VALUES (?, ?, ?)",
        (str(message_id), filename, entries),
    )
    connection.commit()


def index_file(
    connection: sqlite3.Connection,
    origin: str,
    filename: str,
    records: list[dict[str, Any]],
) -> int:
    """Index the lines of one file and remember the file, answering how many were new."""
    inserted = insert_entries(connection, records, origin)
    mark_synced(connection, origin, filename, len(records))
    return inserted


def query(
    connection: sqlite3.Connection,
    text: str | None = None,
    level: str | None = None,
    guild_id: str | None = None,
    session_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 50,
    *,
    levels: Iterable[str] = (),
    trace_id: str | None = None,
    environment: str | None = None,
) -> list[sqlite3.Row]:
    """The newest lines that match, at most `limit` (every one when it is 0), from
    `since` up to, not including, `until`; a line of the channel's daily files is left
    out of an hour an R2 file already holds."""
    clauses = [
        "(origin LIKE 'r2:%' OR substr(ts, 1, 13) NOT IN "
        "(SELECT DISTINCT substr(ts, 1, 13) FROM entries WHERE origin LIKE 'r2:%'))"
    ]
    params: list[Any] = []

    if text:
        clauses.append("(message LIKE ? ESCAPE '\\' OR traceback LIKE ? ESCAPE '\\')")
        pattern = "%" + re.sub(r"([%_\\])", r"\\\1", text) + "%"
        params += [pattern, pattern]
    wanted = [name.upper() for name in levels] or ([level.upper()] if level else [])
    if wanted:
        clauses.append(f"level IN ({', '.join('?' * len(wanted))})")
        params += wanted
    for column, value in (
        ("guild_id", guild_id),
        ("session_id", session_id),
        ("trace_id", trace_id),
    ):
        if value:
            clauses.append(f"{column} = ?")
            params.append(str(value))
    if environment:
        clauses.append("(env = ? OR (env IS NULL AND ? = 'prod'))")
        params += [environment, environment]
    if since:
        clauses.append("ts >= ?")
        params.append(since)
    if until:
        clauses.append("ts < ?")
        params.append(until)

    bounded = " LIMIT ?" if limit else ""
    return connection.execute(
        f"SELECT * FROM entries WHERE {' AND '.join(clauses)} ORDER BY ts DESC"
        f"{bounded}",
        params + ([limit] if limit else []),
    ).fetchall()


def signatures(
    connection: sqlite3.Connection,
    level: str = "ERROR",
    since: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """The indexed failures at `level` and above, one group per error signature."""
    rows = query(connection, levels=at_and_above(level), since=since, limit=0)
    return group_signatures([dict(row) for row in rows])[:limit]


def group_signatures(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group repeated failures by the signature their error card shows, the most
    frequent first, instead of printing the same line 300 times.

    An agent reading this has a context budget; 300 copies of one stack trace
    spends it without adding information.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in sorted(records, key=lambda record: str(record.get("ts") or "")):
        groups.setdefault(signature_of(record), []).append(record)

    blocks = [_block(signature, lines) for signature, lines in groups.items()]
    return sorted(
        blocks,
        key=lambda block: (block["occurrences"], block["last_seen"]),
        reverse=True,
    )


def signature_of(record: dict[str, Any]) -> str:
    """The error card's signature a line carries, or, for a line logged before lines
    carried one, its exception or its message."""
    stored = record.get("signature")
    if stored:
        return str(stored)
    return (exception_line(record.get("traceback")) or record.get("message") or "")[
        :LEGACY_SIGNATURE_LENGTH
    ]


def _block(signature: str, lines: list[dict[str, Any]]) -> dict[str, Any]:
    newest = lines[-1]
    guild_ids = _distinct(line.get("guild_id") for line in lines)
    return {
        "signature": signature,
        "error": error_of(newest),
        "occurrences": len(lines),
        "first_seen": str(lines[0].get("ts") or ""),
        "last_seen": str(newest.get("ts") or ""),
        "guilds": len(guild_ids),
        "guild_ids": guild_ids,
        "subjects": _distinct(line.get("subject") for line in lines),
        "trace_ids": _distinct(line.get("trace_id") for line in reversed(lines))[
            :NEWEST_TRACES
        ],
        "frame": top_frame(newest.get("traceback")),
        "module": newest.get("module"),
    }


def _distinct(values: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values if value))


def error_of(record: dict[str, Any]) -> str:
    """What failed, as the error card's title says it, else the exception or the first
    line of the message."""
    message = str(record.get("message") or "").split("\n")[0]
    return str(
        record.get("error") or exception_line(record.get("traceback")) or message
    )


def exception_line(traceback: str | None) -> str | None:
    """The line of a traceback that names the exception and its message."""
    if not traceback:
        return None

    lines = [line for line in traceback.splitlines() if line.strip()]
    named = [line for line in lines if not line[:1].isspace()]
    if not named or named[-1].startswith("Traceback ("):
        return None

    exception = named[-1]
    kind, separator, rest = exception.partition(": ")
    return f"{kind.rsplit('.', 1)[-1]}{separator}{rest}"


def top_frame(traceback: str | None) -> str | None:
    """The innermost frame of Keiko's own code in a traceback, `file:line in function`,
    else its innermost frame."""
    frames = [
        f"{shown_path(match['path'])}:{match['line']} in {match['function']}"
        for match in FRAME.finditer(traceback or "")
    ]
    own = [frame for frame in frames if frame.startswith(OWN_CODE)]
    return (own or frames or [None])[-1]


def shown_path(path: str) -> str:
    """A traceback's file from the repository's root, or from its library's package."""
    if "site-packages/" in path:
        return path.split("site-packages/", 1)[1]

    if path.startswith(IMAGE_ROOT):
        return path.removeprefix(IMAGE_ROOT)

    _head, found, tail = path.rpartition("/app/")
    return f"app/{tail}" if found else os.path.basename(path)


def at_and_above(level: str) -> list[str]:
    """`level` and every level more severe than it; an unknown name stands alone."""
    name = level.upper()

    if name not in LEVELS:
        return [name]
    return list(LEVELS[LEVELS.index(name) :])


def summary(connection: sqlite3.Connection) -> dict[str, Any]:
    row = connection.execute(
        "SELECT COUNT(*) AS total, MIN(ts) AS oldest, MAX(ts) AS newest FROM entries"
    ).fetchone()
    files = connection.execute("SELECT COUNT(*) AS files FROM synced_files").fetchone()
    levels = connection.execute(
        "SELECT level, COUNT(*) AS total FROM entries GROUP BY level ORDER BY total DESC"
    ).fetchall()

    return {
        "total": row["total"],
        "oldest": row["oldest"],
        "newest": row["newest"],
        "files": files["files"],
        "levels": {item["level"]: item["total"] for item in levels},
    }


def to_json(rows: Iterable[sqlite3.Row]) -> str:
    return json.dumps([dict(row) for row in rows], ensure_ascii=False, indent=2)
