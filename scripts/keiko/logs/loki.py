"""Reads Keiko's lines back from Grafana Cloud Loki, where they are searchable for 14
days, with the laptop's read-only token (`LOKI_URL`, `LOKI_USER`, `LOKI_READ_TOKEN`, an
access policy with `logs:read` only), never the bot's push token.

A read asks `query_range` one UTC day at a time and pages inside the day under the
query's line limit, so a busy day is read whole; a 429 is waited out.
"""

import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import requests

from app.integrations import http_get, loki
from scripts.keiko.logs import parse
from scripts.keiko.logs.fetch import FetchError

READ_ENV = ("LOKI_URL", "LOKI_USER", "LOKI_READ_TOKEN")
QUERY_PATH = "/loki/api/v1/query_range"
LINE_LIMIT = 5000
MAX_ATTEMPTS = 5


def has_loki() -> bool:
    """Whether the read-only Loki token and its stack are set."""
    return all(os.getenv(name) for name in READ_ENV)


def reader() -> "Reader":
    """The reader of the stack the environment names, with the read-only token."""
    stack = loki.settings(
        SimpleNamespace(
            LOKI_URL=os.getenv("LOKI_URL"),
            LOKI_USER=os.getenv("LOKI_USER"),
            LOKI_TOKEN=os.getenv("LOKI_READ_TOKEN"),
        )
    )
    if stack is None:
        raise FetchError(f"Set {', '.join(READ_ENV)} to read Loki.")
    return Reader(stack)


class Reader:
    """The LogQL reads of one Loki stack."""

    def __init__(
        self, stack: loki.Settings, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        """Read the stack `stack` names, waiting with `sleep` when Loki asks to."""
        self.stack = stack
        self.sleep = sleep

    def lines(
        self, query: str, start: datetime, end: datetime, newest: int = 0
    ) -> list[dict[str, Any]]:
        """The lines `query` selects from `start` up to `end`, oldest first, as index
        records; only the newest `newest` of them when it is set."""
        days = day_windows(start, end)
        seen: set[tuple[int, str]] = set()
        found: list[tuple[int, str]] = []

        for day_start, day_end in reversed(days) if newest else days:
            wanted = newest - len(found) if newest else 0
            found += self._day(query, day_start, day_end, wanted, seen)
            if newest and len(found) >= newest:
                break

        found.sort()
        if newest:
            found = found[-newest:]
        records = [parse.parse_jsonl_line(line) for _moment, line in found]
        return [record for record in records if record is not None]

    def _day(
        self,
        query: str,
        start: datetime,
        end: datetime,
        wanted: int,
        seen: set[tuple[int, str]],
    ) -> list[tuple[int, str]]:
        low, high = loki.nanoseconds(start), loki.nanoseconds(end)
        found: list[tuple[int, str]] = []

        while low < high:
            limit = min(LINE_LIMIT, wanted - len(found)) if wanted else LINE_LIMIT
            page = self.query_range(
                query, low, high, limit, "backward" if wanted else "forward"
            )
            fresh = [value for value in page if value not in seen]
            seen.update(fresh)
            found += fresh
            if len(page) < limit or not fresh or (wanted and len(found) >= wanted):
                return found

            if wanted:
                high = min(moment for moment, _line in page) + 1
            else:
                low = max(moment for moment, _line in page)
        return found

    def query_range(
        self, query: str, start: int, end: int, limit: int, direction: str
    ) -> list[tuple[int, str]]:
        """One `query_range` request: each line it answers, with its time in
        nanoseconds."""
        options = {
            "params": {
                "query": query,
                "start": str(start),
                "end": str(end),
                "limit": str(limit),
                "direction": direction,
            },
            "auth": (self.stack.user, self.stack.token),
        }

        for attempt in range(MAX_ATTEMPTS):
            try:
                response = http_get("loki", f"{self.stack.url}{QUERY_PATH}", **options)
            except requests.RequestException as error:
                raise FetchError(f"Could not reach Loki: {error}") from error

            if response.status_code == 429 and attempt < MAX_ATTEMPTS - 1:
                self.sleep(float(response.headers.get("Retry-After") or 2**attempt))
                continue

            return answered(response)

        raise FetchError("Gave up on Loki after repeated rate limits.")


def answered(response: Any) -> list[tuple[int, str]]:
    """The lines of a `query_range` answer, or what Loki refused."""
    status = response.status_code
    if status in (401, 403):
        raise FetchError(
            f"Loki refused the read token ({status}). Is LOKI_READ_TOKEN a token with "
            "logs:read on the stack LOKI_URL and LOKI_USER name?"
        )
    if status >= 300:
        raise FetchError(f"Loki answered {status}: {str(response.text)[:200]}")

    return [
        (int(value[0]), str(value[1]))
        for stream in response.json()["data"]["result"]
        for value in stream["values"]
    ]


def day_windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The UTC days between `start` and `end`, each cut to the window."""
    windows = []
    cursor = start
    while cursor < end:
        midnight = datetime(
            cursor.year, cursor.month, cursor.day, tzinfo=timezone.utc
        ) + timedelta(days=1)
        windows.append((cursor, min(midnight, end)))
        cursor = midnight
    return windows
