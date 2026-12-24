"""The bot's client of the rooms service's admin API: every call one signed POST to
`{ROOMS_URL}/api/admin` through the shared HTTP client, run off the loop."""

import json
import time
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

import requests

from app.core.threads import to_thread
from app.integrations import http_post
from app.integrations.rooms import (
    RoomClaims,
    login_url,
    mint,
    mint_login,
    personal_url,
    room_url,
    sign,
)

ADMIN_PATH = "/api/admin"
TIMESTAMP_HEADER = "Keiko-Rooms-Timestamp"
SIGNATURE_HEADER = "Keiko-Rooms-Signature"


class RoomsUnavailable(RuntimeError):
    """The rooms service is not configured, did not answer or refused the call."""


class RoomGone(LookupError):
    """The room the call names is over or was never created."""


class RoomsClient:
    """The rooms service at the bot's `ROOMS_URL`, signing with its `ROOMS_SECRET`;
    both empty while the bot runs without it."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot

    @property
    def url(self) -> str:
        """The service's address, with no trailing slash."""
        return str(getattr(self.bot.config, "ROOMS_URL", "") or "").rstrip("/")

    @property
    def secret(self) -> str:
        """The secret the bot and the service sign with."""
        return str(getattr(self.bot.config, "ROOMS_SECRET", "") or "")

    @property
    def configured(self) -> bool:
        """Whether the bot may open rooms: the service's address and secret are set."""
        return bool(self.url and self.secret)

    def public_link(self, room: str) -> str:
        """The room's link anyone may open."""
        return room_url(self.url, room)

    def personal_link(self, claims: RoomClaims) -> str:
        """The room's link for the one person `claims` name."""
        return personal_url(self.url, claims.room, mint(self.secret, claims))

    def login_link(self, claims: RoomClaims) -> str:
        """The room's link that signs the one person `claims` name in with their Discord
        name and picture, to knock with."""
        return login_url(self.url, claims.room, mint_login(self.secret, claims))

    async def create(self, room: str, fields: Mapping[str, Any]) -> Mapping[str, Any]:
        """Create the room with the fields of the contract's `create`."""
        return await self._call("create", room, fields)

    async def update(self, room: str, fields: Mapping[str, Any]) -> Mapping[str, Any]:
        """Change the fields of the contract's `update` on a live room."""
        return await self._call("update", room, fields)

    async def get(self, room: str) -> Mapping[str, Any]:
        """The live room as the service holds it, its password only as a yes or no."""
        return await self._call("get", room, {})

    async def end(self, room: str, reason: str = "owner") -> Mapping[str, Any]:
        """End the room for everyone in it, for `reason` (`owner` or `replaced`)."""
        return await self._call("end", room, {"reason": reason})

    async def _call(
        self, operation: str, room: str, fields: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        if not self.configured:
            raise RoomsUnavailable("the rooms service is not configured")

        body = json.dumps(
            {"op": operation, "room": room, **fields}, separators=(",", ":")
        )
        return await to_thread(self._post, body.encode())

    def _post(self, body: bytes) -> Mapping[str, Any]:
        timestamp = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            TIMESTAMP_HEADER: timestamp,
            SIGNATURE_HEADER: sign(self.secret, timestamp, body),
        }
        try:
            answer = http_post(
                "rooms", f"{self.url}{ADMIN_PATH}", data=body, headers=headers
            )
        except requests.RequestException as error:
            raise RoomsUnavailable(type(error).__name__) from error

        if answer.status_code == HTTPStatus.NOT_FOUND:
            raise RoomGone(answer.text[:200])
        if answer.status_code >= HTTPStatus.BAD_REQUEST:
            raise RoomsUnavailable(f"{answer.status_code}: {answer.text[:200]}")
        try:
            found = answer.json()
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}
