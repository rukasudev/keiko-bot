"""Grafana Cloud Loki, where Keiko's log lines are searchable for 14 days."""

import gzip
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.integrations import http_post

PUSH_PATH = "/loki/api/v1/push"


@dataclass(frozen=True)
class Settings:
    """The Loki stack Keiko pushes to and the account it pushes as."""

    url: str
    user: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class Entry:
    """One log line: the labels of its stream, its time, its text and its metadata."""

    labels: dict[str, str]
    ts: datetime
    line: str
    metadata: dict[str, str] = field(default_factory=dict)


def settings(config: Any) -> Settings | None:
    """The stack `config` names, or None when its URL, user or token is missing."""
    values = [
        getattr(config, name, "") or ""
        for name in ("LOKI_URL", "LOKI_USER", "LOKI_TOKEN")
    ]
    if not all(values):
        return None

    url, user, token = values
    return Settings(url.rstrip("/").removesuffix(PUSH_PATH), user, token)


def push(stack: Settings, entries: Iterable[Entry]) -> int:
    """Send `entries` in one gzipped request and answer the status Loki gave."""
    response = http_post(
        "loki",
        f"{stack.url}{PUSH_PATH}",
        data=gzip.compress(json.dumps(payload(entries)).encode("utf-8")),
        headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
        auth=(stack.user, stack.token),
    )
    status: int = response.status_code
    return status


def payload(entries: Iterable[Entry]) -> dict[str, Any]:
    """The push body: one stream per set of labels, each entry with its metadata."""
    streams: dict[tuple[tuple[str, str], ...], list[list[Any]]] = {}

    for entry in entries:
        key = tuple(sorted(entry.labels.items()))
        value: list[Any] = [str(nanoseconds(entry.ts)), entry.line]
        if entry.metadata:
            value.append(entry.metadata)
        streams.setdefault(key, []).append(value)

    return {
        "streams": [
            {"stream": dict(labels), "values": values}
            for labels, values in streams.items()
        ]
    }


def nanoseconds(moment: datetime) -> int:
    """A moment as Loki counts time: nanoseconds since the epoch."""
    return int(moment.timestamp()) * 1_000_000_000 + moment.microsecond * 1000
