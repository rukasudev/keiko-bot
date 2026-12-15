"""Reads the `traces.runs` records of one run by its trace id, read-only.

`--mongo dev`, the default, reads `MONGO_URL`, the local development database.
`--mongo prod` reads `MONGO_URL_PROD`, a user with the `read` role only, and an agent
passes it only after the maintainer's OK. Nothing here writes.
"""

import logging
import os
from typing import Any

from scripts.keiko.logs.fetch import FetchError

DATABASES = {"dev": "MONGO_URL", "prod": "MONGO_URL_PROD"}
TIMEOUT_MS = 5000
RECORDS_SHOWN = 5


def read(trace_id: str, database: str = "dev") -> list[dict[str, Any]]:
    """Every `traces.runs` record of `trace_id`, newest first, from `database`."""
    variable = DATABASES[database]
    url = os.getenv(variable)
    if not url:
        raise FetchError(f"Set {variable} to read traces.runs ({database}).")

    from pymongo.errors import PyMongoError

    try:
        cursor = connect(url)["traces"]["runs"].find({"trace_id": trace_id})
        return list(cursor.sort("ts", -1).limit(RECORDS_SHOWN))
    except PyMongoError as error:
        raise FetchError(f"Could not read traces.runs ({database}): {error}") from error


def connect(url: str) -> Any:
    """A client of the database `url` names, giving up after a few seconds."""
    import certifi
    from pymongo import MongoClient

    secure = {"tlsCAFile": certifi.where()} if url.startswith("mongodb+srv") else {}
    return MongoClient(url, serverSelectionTimeoutMS=TIMEOUT_MS, **secure)


def error_of(record: dict[str, Any]) -> str | None:
    """The first line of a run's timeline at ERROR and above."""
    for line in record.get("lines") or []:
        if int(line.get("levelno") or 0) >= logging.ERROR:
            return str(line.get("message") or "")
    return None
