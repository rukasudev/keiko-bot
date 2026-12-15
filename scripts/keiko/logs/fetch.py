"""Reads the hourly log files in R2, and the daily ones the Discord logs channel kept
before them. No gateway, no bot.

R2 holds one file per hour under `logs/` for 90 days, read with the laptop's read-only
token (`R2_ENDPOINT`, `R2_READ_ACCESS_KEY_ID`, `R2_READ_SECRET_ACCESS_KEY`,
`R2_READ_BUCKET`), never the bot's own write token. The bucket layout is the bot's,
`app/integrations/r2.py`.

The channel is read over REST: instantiating `DiscordBot` to read message history
would run `setup_hook`, load every cog and open a gateway session with the production
token — a large side effect for a read. The channel holds one message per day, so a
full backfill of several years is roughly a dozen requests.
"""

import os
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

from app.integrations import r2

API = "https://discord.com/api/v10"
R2_READ_ENV = (
    "R2_ENDPOINT",
    "R2_READ_BUCKET",
    "R2_READ_ACCESS_KEY_ID",
    "R2_READ_SECRET_ACCESS_KEY",
)
PAGE = 100
MAX_ATTEMPTS = 5


class FetchError(RuntimeError):
    pass


def token() -> str:
    value = os.getenv("DISCORD_BOT_TOKEN_PROD") or os.getenv("DISCORD_BOT_TOKEN")
    if not value:
        raise FetchError(
            "Set DISCORD_BOT_TOKEN_PROD (a bot in the admin guild) before syncing."
        )
    return value


def channel_id() -> str:
    value = os.getenv("ADMIN_LOGS_FILES_CHANNEL_ID")
    if not value:
        raise FetchError("Set ADMIN_LOGS_FILES_CHANNEL_ID to the log files channel.")
    return value


def iter_messages(channel: str | None = None) -> Iterator[dict[str, Any]]:
    """Walks the channel backwards, newest first, one page at a time."""
    channel = channel or channel_id()
    headers = {
        "Authorization": f"Bot {token()}",
        "User-Agent": "KeikoLogTool (internal, +https://github.com/rukasudev/keiko-bot)",
    }

    import json

    before = None
    while True:
        url = f"{API}/channels/{channel}/messages?limit={PAGE}"
        if before:
            url += f"&before={before}"

        page: list[dict[str, Any]] = json.loads(_request(url, headers))
        if not page:
            return

        for message in page:
            yield message

        before = page[-1]["id"]
        if len(page) < PAGE:
            return


def _request(url: str, headers: dict[str, str]) -> bytes:
    """Honours Retry-After instead of hammering a rate limit."""
    for attempt in range(MAX_ATTEMPTS):
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < MAX_ATTEMPTS - 1:
                time.sleep(float(error.headers.get("Retry-After", 2)) + 0.5)
                continue
            if error.code in (401, 403):
                raise FetchError(
                    f"Discord refused the request ({error.code}). "
                    "Is the token in the admin guild and able to read that channel?"
                ) from error
            raise FetchError(f"Discord returned {error.code} for {url}") from error
        except urllib.error.URLError as error:
            raise FetchError(f"Could not reach Discord: {error.reason}") from error

    raise FetchError("Gave up after repeated rate limits.")


def iter_log_attachments(channel: str | None = None) -> Iterator[dict[str, Any]]:
    """Every attachment that looks like a Keiko log file, newest first."""
    for message in iter_messages(channel):
        for attachment in message.get("attachments") or []:
            name = attachment.get("filename", "")
            if name.endswith(".log") or name.endswith(".jsonl.gz"):
                yield {
                    "filename": name,
                    "url": attachment["url"],
                    "size": attachment.get("size", 0),
                    "message_id": message["id"],
                }


def download(url: str) -> bytes:
    return _request(url, {"User-Agent": "KeikoLogTool (internal)"})


def has_r2() -> bool:
    """Whether the read-only R2 token is set."""
    return all(os.getenv(name) for name in R2_READ_ENV)


def has_channel() -> bool:
    """Whether a bot token and the logs files channel are set."""
    return bool(
        (os.getenv("DISCORD_BOT_TOKEN_PROD") or os.getenv("DISCORD_BOT_TOKEN"))
        and os.getenv("ADMIN_LOGS_FILES_CHANNEL_ID")
    )


def r2_bucket() -> r2.ObjectStore:
    """The bucket of the hourly files, read with the read-only token."""
    if not has_r2():
        raise FetchError(
            f"Set {', '.join(R2_READ_ENV)} (the read-only R2 token) before syncing "
            "from R2."
        )

    endpoint, bucket, key_id, secret = (os.environ[name] for name in R2_READ_ENV)
    return r2.ObjectStore(r2.Settings(endpoint, bucket, key_id, secret))


def iter_r2_log_files(bucket: r2.ObjectStore) -> Iterator[dict[str, Any]]:
    """Every hourly log file in R2, newest first, named by its key."""
    for key in sorted(bucket.list_keys(r2.LOGS_PREFIX), reverse=True):
        yield {
            "filename": os.path.basename(key),
            "key": key,
            "message_id": f"r2:{key}",
        }


def iter_r2_hours(
    bucket: r2.ObjectStore, start: datetime, end: datetime
) -> Iterator[dict[str, Any]]:
    """The hourly log files R2 keeps for the hours from `start` up to `end`, oldest
    first, named by key: one listing per UTC day."""
    hour = start.replace(minute=0, second=0, microsecond=0)
    kept: set[str] = set()
    listed = None

    while hour < end:
        if listed != hour.date():
            listed = hour.date()
            kept = set(bucket.list_keys(os.path.dirname(r2.log_key(hour)) + "/"))
        key = r2.log_key(hour)
        if key in kept:
            yield {
                "filename": os.path.basename(key),
                "key": key,
                "message_id": f"r2:{key}",
            }
        hour += timedelta(hours=1)
