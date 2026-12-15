"""Grafana Cloud Loki as Keiko's log push and the log reader see it, answered without
a network.

The fake stands in for the HTTP call of `app/integrations/loki.py`, so every push still
builds its real body: gzipped JSON, one stream per set of labels. It answers 204 unless
told to answer otherwise, and keeps the lines of every push it accepted. The reader of
`scripts/keiko/logs` gets those lines back from `query_range`, which reads the LogQL
the reader writes (label matchers, `| key="value"` on labels and metadata, `|~` on the
line), the window, the direction and the line limit, as Loki does.

Usage:
    loki = FakeLoki.install(monkeypatch)
    loki.answers = [429]            # the next push is refused, the one after accepted
    loki.documents                  # every line Loki accepted, as a dict
    monkeypatch.setattr(reader_module, "http_get", loki.query_range)
    loki.read_answers = [429]       # the next read is refused, the one after answered
    loki.reads                      # every read asked, its query and window
"""

import gzip
import json
import re
from types import SimpleNamespace
from typing import Any

from app.core import debug_logs
from app.integrations import loki

CONFIG = {
    "LOKI_URL": "https://logs-prod-000.grafana.example",
    "LOKI_USER": "123456",
    "LOKI_TOKEN": "glc-not-a-token",
}


class FakeLoki:
    """Records every push, answers each with the next of `answers` (a status or an
    exception to raise), then 204."""

    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.attempts: list[SimpleNamespace] = []
        self.accepted: list[SimpleNamespace] = []
        self.read_answers: list[int] = []
        self.reads: list[SimpleNamespace] = []

    @classmethod
    def install(cls, monkeypatch, environment: str = "dev") -> "FakeLoki":
        """Configure the sink with a Loki stack and answer its pushes from memory."""
        fake = cls()
        monkeypatch.setattr(loki, "http_post", fake.post)
        debug_logs.configure(
            SimpleNamespace(
                **CONFIG,
                DEBUG_LOGS_ENABLED=True,
                is_prod=lambda: environment == "prod",
            )
        )
        return fake

    def post(self, dependency: str, url: str, **options: Any) -> SimpleNamespace:
        body = json.loads(gzip.decompress(options["data"]))
        request = SimpleNamespace(
            dependency=dependency,
            url=url,
            headers=options.get("headers", {}),
            auth=options.get("auth"),
            streams=body["streams"],
        )
        self.attempts.append(request)

        answer = self.answers.pop(0) if self.answers else 204
        if isinstance(answer, BaseException):
            raise answer
        if answer < 300:
            self.accepted.append(request)
        return SimpleNamespace(status_code=answer)

    @property
    def documents(self) -> list[dict[str, Any]]:
        """Every line Loki accepted, decoded, in the order it arrived."""
        return [json.loads(value[1]) for value in self.values()]

    @property
    def messages(self) -> list[str]:
        """The message of every line Loki accepted."""
        return [document["message"] for document in self.documents]

    def values(self) -> list[list[Any]]:
        """Every accepted entry as Loki stores it: time, line and metadata."""
        return [
            value
            for request in self.accepted
            for stream in request.streams
            for value in stream["values"]
        ]

    def streams(self) -> list[dict[str, str]]:
        """The labels of every stream Loki accepted a line in."""
        return [
            stream["stream"] for request in self.accepted for stream in request.streams
        ]

    def query_range(self, dependency: str, url: str, **options: Any) -> SimpleNamespace:
        """Answer a `query_range` read from the lines accepted so far."""
        asked = SimpleNamespace(dependency=dependency, url=url, **options["params"])
        asked.auth = options.get("auth")
        self.reads.append(asked)

        status = self.read_answers.pop(0) if self.read_answers else 200
        if status != 200:
            return SimpleNamespace(
                status_code=status, headers={"Retry-After": "1"}, text="refused"
            )

        found = [
            entry
            for entry in self.entries()
            if int(asked.start) <= entry[0] < int(asked.end)
            and selects(asked.query, entry[2], entry[1])
        ]
        found.sort(key=lambda entry: entry[0], reverse=asked.direction == "backward")
        streams: dict[str, dict[str, Any]] = {}
        for moment, line, labels in found[: int(asked.limit)]:
            key = json.dumps(labels, sort_keys=True)
            stream = streams.setdefault(key, {"stream": labels, "values": []})
            stream["values"].append([str(moment), line])
        body = {"status": "success", "data": {"result": list(streams.values())}}
        return SimpleNamespace(status_code=200, headers={}, text="", json=lambda: body)

    def entries(self) -> list[tuple[int, str, dict[str, str]]]:
        """Every accepted line: its time, its text, and its labels with its metadata."""
        return [
            (int(value[0]), value[1], {**stream["stream"], **(value[2:] or [{}])[0]})
            for request in self.accepted
            for stream in request.streams
            for value in stream["values"]
        ]


SELECTOR = re.compile(r"^\{(?P<labels>[^}]*)\}(?P<stages>.*)$")
MATCHER = re.compile(r'(\w+)(=~|=)"([^"]*)"')
STAGE = re.compile(r'\|~ `(?P<pattern>[^`]*)`|\| (?P<name>\w+)="(?P<value>[^"]*)"')


def selects(query: str, labels: dict[str, str], line: str) -> bool:
    """Whether the LogQL `query` keeps a line of these labels and metadata."""
    parsed = SELECTOR.match(query)
    assert parsed, f"not a LogQL query the reader writes: {query}"
    for name, operator, wanted in MATCHER.findall(parsed["labels"]):
        value = labels.get(name, "")
        if (operator == "=" and value != wanted) or (
            operator == "=~" and not re.fullmatch(wanted, value)
        ):
            return False

    for stage in STAGE.finditer(parsed["stages"]):
        if stage["pattern"] is not None and not re.search(stage["pattern"], line):
            return False

        if stage["name"] and labels.get(stage["name"]) != stage["value"]:
            return False
    return True
