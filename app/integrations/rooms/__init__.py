"""The rooms service's contract on the bot's side: room ids, the personal links the bot
signs for a room's owner and guests, the Discord sign-in it signs for a member who
knocks, and the signature both sides put on what they post each other
(docs/releasing.md, "Screen-share rooms")."""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass

from app.core.utils import verify_hmac_sha256

ROOM_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
TOKEN_CONTEXT = "room.v1."
LOGIN_CONTEXT = "discord.v1."
SIGNATURE_PREFIX = "sha256="


@dataclass(frozen=True)
class RoomClaims:
    """Who a personal link lets into which room: the room, the role it enters with
    (`owner` or `guest`), the member's Discord id, the name and the avatar hash the
    page shows, and when the link was signed and stops working, in unix seconds."""

    room: str
    role: str
    user_id: str
    name: str
    issued_at: int
    expires_at: int
    avatar: str = ""


def room_id() -> str:
    """A new room id: 12 characters of `[a-z2-7]` from 60 random bits."""
    drawn = secrets.randbits(60)
    return "".join(
        ROOM_ID_ALPHABET[(drawn >> (55 - 5 * place)) & 31] for place in range(12)
    )


def mint(secret: str, claims: RoomClaims) -> str:
    """The signed token of `claims`: its JSON in the contract's key order, then its
    HMAC under `secret`, both in unpadded base64url."""
    written: dict[str, object] = {
        "v": 1,
        "room": claims.room,
        "role": claims.role,
        "sub": claims.user_id,
        "name": claims.name,
    }
    if claims.avatar:
        written["av"] = claims.avatar
    written["iat"] = claims.issued_at
    written["exp"] = claims.expires_at
    return _sealed(secret, TOKEN_CONTEXT, written)


def mint_login(secret: str, claims: RoomClaims) -> str:
    """The signed Discord sign-in of the member `claims` names, the one the service
    hands back from its own Discord sign-in: their room, id, name and avatar hash until
    `expires_at`, with no role, so the page shows them and they knock."""
    written = {
        "v": 1,
        "room": claims.room,
        "sub": claims.user_id,
        "name": claims.name,
        "av": claims.avatar or None,
        "exp": claims.expires_at,
    }
    return _sealed(secret, LOGIN_CONTEXT, written)


def room_url(base: str, room: str) -> str:
    """The room's public link."""
    return f"{base.rstrip('/')}/{room}"


def personal_url(base: str, room: str, token: str) -> str:
    """The room's link for one person, the token in the fragment so no server logs it."""
    return f"{room_url(base, room)}#t={token}"


def login_url(base: str, room: str, login: str) -> str:
    """The room's link that signs one person in, the sign-in in the fragment."""
    return f"{room_url(base, room)}#discord={login}"


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """The signature of a request or a report posted at `timestamp` with `body`."""
    message = f"{timestamp}.".encode() + body
    return (
        SIGNATURE_PREFIX
        + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    )


def signed(
    secret: str, timestamp: str, body: bytes, signature: str, now: int, skew: int
) -> bool:
    """Whether `signature` is the one `secret` gives `body` at `timestamp`, and that
    moment is at most `skew` seconds away from `now`."""
    if not secret or not timestamp.isdigit() or abs(now - int(timestamp)) > skew:
        return False

    try:
        message = f"{timestamp}.{body.decode()}"
    except UnicodeDecodeError:
        return False
    return verify_hmac_sha256(secret, message, signature, prefix=SIGNATURE_PREFIX)


def _sealed(secret: str, context: str, written: dict[str, object]) -> str:
    body = _unpadded(json.dumps(written, separators=(",", ":")).encode())
    digest = hmac.new(
        secret.encode(), f"{context}{body}".encode(), hashlib.sha256
    ).digest()
    return f"{body}.{_unpadded(digest)}"


def _unpadded(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
