"""Cloudflare R2 as boto3's S3 client answers Keiko, kept in memory.

The fake replaces the client `app/integrations/r2.py` builds, so every call still goes
through `r2.ObjectStore`: the metadata, the keys, the pages of a listing and the 404 of a
key the bucket lacks are what R2 answers.

Usage:
    bucket = FakeS3.install(monkeypatch)
    config = SimpleNamespace(**R2_CONFIG, ...)
    bucket.keys("backups/")          # what was stored
    bucket.metadata(key), bucket.body(key)
"""

import io
from types import SimpleNamespace
from typing import Any

from botocore.exceptions import ClientError

from app.integrations import r2

R2_CONFIG = {
    "R2_ENDPOINT": "https://account.r2.example",
    "R2_BUCKET": "keiko-test",
    "R2_ACCESS_KEY_ID": "not-a-key-id",
    "R2_SECRET_ACCESS_KEY": "not-a-secret",
}


class FakeS3:
    """One bucket's objects by key, each with its bytes and metadata; an upload raises
    `failure` while it is set."""

    def __init__(self, page_size: int = 1000) -> None:
        self.objects: dict[str, SimpleNamespace] = {}
        self.clients: list[r2.Settings] = []
        self.page_size = page_size
        self.failure: BaseException | None = None

    @classmethod
    def install(cls, monkeypatch, page_size: int = 1000) -> "FakeS3":
        """Answer every R2 client Keiko builds from this bucket."""
        fake = cls(page_size)

        def client(target: r2.Settings) -> "FakeS3":
            fake.clients.append(target)
            return fake

        monkeypatch.setattr(r2, "s3_client", client)
        return fake

    def upload_file(
        self, Filename: str, Bucket: str, Key: str, ExtraArgs: dict | None = None
    ) -> None:
        with open(Filename, "rb") as source:
            self.upload_fileobj(source, Bucket, Key, ExtraArgs)

    def upload_fileobj(
        self, Fileobj: Any, Bucket: str, Key: str, ExtraArgs: dict | None = None
    ) -> None:
        if self.failure is not None:
            raise self.failure
        self.objects[Key] = SimpleNamespace(
            bucket=Bucket,
            body=Fileobj.read(),
            metadata=dict((ExtraArgs or {}).get("Metadata", {})),
        )

    def generate_presigned_url(
        self, operation: str, Params: dict, ExpiresIn: int
    ) -> str:
        return (
            f"https://r2.example/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"
        )

    def list_objects_v2(
        self, Bucket: str, Prefix: str, ContinuationToken: str | None = None
    ) -> dict[str, Any]:
        keys = sorted(key for key in self.objects if key.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start : start + self.page_size]
        answer: dict[str, Any] = {"Contents": [{"Key": key} for key in page]}
        if start + self.page_size < len(keys):
            answer.update(
                IsTruncated=True, NextContinuationToken=str(start + self.page_size)
            )
        return answer

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"Metadata": self.objects[Key].metadata}

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": io.BytesIO(self.objects[Key].body)}

    def keys(self, prefix: str = "") -> list[str]:
        """Every key stored under `prefix`, sorted."""
        return sorted(key for key in self.objects if key.startswith(prefix))

    def body(self, key: str) -> bytes:
        """The bytes stored as `key`."""
        return self.objects[key].body

    def metadata(self, key: str) -> dict[str, str]:
        """The metadata `key` was stored with."""
        return self.objects[key].metadata
