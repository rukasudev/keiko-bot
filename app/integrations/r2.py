"""Cloudflare R2, the bucket that keeps Keiko's hourly log files, the daily backup and
the monthly events archive."""

import io
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.constants import Dependencies, Observability
from app.core import metrics

LOGS_PREFIX = "logs/"


@dataclass(frozen=True)
class Settings:
    """The bucket Keiko writes to, where it lives and the token it writes with."""

    endpoint: str
    bucket: str
    access_key_id: str
    secret_access_key: str = field(repr=False)


def settings(config: Any) -> Settings | None:
    """The bucket `config` names, or None when any of its four values is missing."""
    values = [
        getattr(config, name, "") or ""
        for name in (
            "R2_ENDPOINT",
            "R2_BUCKET",
            "R2_ACCESS_KEY_ID",
            "R2_SECRET_ACCESS_KEY",
        )
    ]
    if not all(values):
        return None
    return Settings(*values)


def s3_client(target: Settings) -> Any:
    """An S3 client of R2's own, apart from the SSM one, so neither provider's keys
    reach the other."""
    return boto3.client(
        "s3",
        endpoint_url=target.endpoint,
        region_name="auto",
        aws_access_key_id=target.access_key_id,
        aws_secret_access_key=target.secret_access_key,
        config=Config(
            connect_timeout=Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS,
            read_timeout=Dependencies.HTTP_READ_TIMEOUT_SECONDS,
            retries={"max_attempts": Observability.R2_ATTEMPTS, "mode": "standard"},
        ),
    )


class ObjectStore:
    """The calls Keiko makes to its bucket, each timed as the dependency `r2`; every one
    blocks, so the loop hands it to `app.core.threads.to_thread`."""

    def __init__(self, target: Settings) -> None:
        """Open a client on the bucket `target` names."""
        self.name = target.bucket
        self.client = s3_client(target)

    def put_file(self, key: str, path: str, metadata: dict[str, str]) -> None:
        """Upload the file at `path` as `key`, in parts when it is large."""
        with metrics.timed("r2"):
            self.client.upload_file(
                path, self.name, key, ExtraArgs={"Metadata": metadata}
            )

    def put_bytes(self, key: str, payload: bytes, metadata: dict[str, str]) -> None:
        """Upload `payload` as `key`, in parts when it is large."""
        with metrics.timed("r2"):
            self.client.upload_fileobj(
                io.BytesIO(payload), self.name, key, ExtraArgs={"Metadata": metadata}
            )

    def presigned_get(
        self, key: str, seconds: int = Observability.R2_LINK_SECONDS
    ) -> str:
        """A link that downloads `key` without a token, for `seconds`."""
        with metrics.timed("r2"):
            link: str = self.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.name, "Key": key},
                ExpiresIn=seconds,
            )
        return link

    def list_keys(self, prefix: str) -> list[str]:
        """Every key under `prefix`, in the bucket's order."""
        keys: list[str] = []
        options: dict[str, str] = {"Bucket": self.name, "Prefix": prefix}

        while True:
            with metrics.timed("r2"):
                page = self.client.list_objects_v2(**options)
            keys.extend(item["Key"] for item in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return keys

            options["ContinuationToken"] = page["NextContinuationToken"]

    def head(self, key: str) -> dict[str, str] | None:
        """The metadata `key` was stored with, or None when the bucket lacks it."""
        try:
            with metrics.timed("r2"):
                answer = self.client.head_object(Bucket=self.name, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"404", "NoSuchKey"}:
                return None

            raise

        metadata: dict[str, str] = answer.get("Metadata", {})
        return metadata

    def get(self, key: str) -> bytes:
        """The bytes stored as `key`."""
        with metrics.timed("r2"):
            body: bytes = self.client.get_object(Bucket=self.name, Key=key)[
                "Body"
            ].read()
        return body


def bucket(config: Any) -> ObjectStore | None:
    """Keiko's bucket as `config` names it, or None when R2 is not configured."""
    named = settings(config)
    return ObjectStore(named) if named else None


def log_key(hour: datetime) -> str:
    """Where the hourly log file of `hour` is kept: one folder per UTC day."""
    stem = hour.strftime(Observability.LOG_FILE_STEM)
    return f"{LOGS_PREFIX}{hour:%Y/%m/%d}/{stem}.jsonl.gz"


def backup_key(day: datetime) -> str:
    """Where the sealed backup of `day` is kept: one folder per month."""
    return f"backups/{day:%Y/%m}/keiko_backup_{day:%Y-%m-%d}.zip.age"


def events_key(month: datetime) -> str:
    """Where the sealed events archive of `month` is kept, for good."""
    return f"events/keiko_events_{month:%Y-%m}.jsonl.gz.age"
