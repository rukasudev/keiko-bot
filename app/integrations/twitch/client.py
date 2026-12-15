import time
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

import requests
from requests import RequestException

from app.core import analytics
from app.core.utils import verify_hmac_sha256
from app.integrations import failure_reason, http_delete, http_get, http_post

TWITCH_MESSAGE_ID = "Twitch-Eventsub-Message-Id".lower()
TWITCH_MESSAGE_TIMESTAMP = "Twitch-Eventsub-Message-Timestamp".lower()
TWITCH_MESSAGE_SIGNATURE = "Twitch-Eventsub-Message-Signature".lower()
HMAC_PREFIX = "sha256="

MESSAGE_TYPE = "Twitch-Eventsub-Message-Type".lower()
MESSAGE_TYPE_CHALLENGE = "webhook_callback_verification"
MESSAGE_TYPE_REVOCATION = "revocation"
REVOCATION_REASONS = frozenset(
    {
        "authorization_revoked",
        "user_removed",
        "notification_failures_exceeded",
        "version_removed",
    }
)
STREAM_ONLINE = "stream.online"
TWITCH_API_URL = "https://api.twitch.tv/helix"
TWITCH_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
TWITCH_PAGE_URL = "https://www.twitch.tv/{name}"


class TwitchClient:
    def __init__(self, bot):
        from app import DiscordBot

        self.bot: DiscordBot = bot
        self.token = None
        self.token_expiration_time = None
        self.webhook_url = f"{self.bot.config.WEBHOOK_URL}/twitch"

    def _get_hmac_message(self, request: requests.Request) -> str:
        return (
            request.headers.get(TWITCH_MESSAGE_ID, "")
            + request.headers.get(TWITCH_MESSAGE_TIMESTAMP, "")
            + request.data.decode("utf-8")
        )

    def check_request_is_a_challenge(self, request: requests.Request) -> bool:
        return MESSAGE_TYPE_CHALLENGE == request.headers.get(MESSAGE_TYPE, "")

    def verify_twitch_signature(self, request: requests.Request) -> bool:
        return verify_hmac_sha256(
            self.bot.config.TWITCH_HMAC_SECRET,
            self._get_hmac_message(request),
            request.headers.get(TWITCH_MESSAGE_SIGNATURE, ""),
            prefix=HMAC_PREFIX,
        )

    def check_auth_token(func):
        def wrapper(self, *args, **kwargs):
            current_time = time.time()
            if (
                not self.token_expiration_time
                or current_time >= self.token_expiration_time
            ):
                self.authenticate()
            return func(self, *args, **kwargs)

        return wrapper

    def authenticate(self):
        response = http_post(
            "twitch",
            TWITCH_TOKEN_URL,
            data={
                "client_id": self.bot.config.TWITCH_CLIENT_ID,
                "client_secret": self.bot.config.TWITCH_SECRET,
                "grant_type": "client_credentials",
            },
        )
        response_data = response.json()
        self.token = response_data["access_token"]
        self.token_expiration_time = time.time() + int(response_data["expires_in"])
        return self.token

    @check_auth_token
    def get_user_id_from_login(self, login: str) -> str:
        request_url = f"{TWITCH_API_URL}/users?login={login}"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        data = response.json().get("data")
        if not data:
            return None
        return data[0]["id"]

    @check_auth_token
    def get_user_info(self, login: str) -> dict:
        """The Twitch user behind a login, None when Twitch has no such user; raises
        when Twitch does not answer or answers with an error."""
        request_url = f"{TWITCH_API_URL}/users?login={login}"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        if not response.ok:
            raise requests.HTTPError(f"Twitch's users answered {response.status_code}")

        data = response.json().get("data")
        return data[0] if data else None

    @check_auth_token
    def get_user_info_by_id(self, user_id: str) -> dict:
        request_url = f"{TWITCH_API_URL}/users?id={user_id}"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        data = response.json().get("data")
        return data[0] if data else None

    @check_auth_token
    def get_last_video_thumbnail(
        self, user_id: str, width: int = 1280, height: int = 720
    ) -> str:
        """The picture of this channel's last stream, already sized."""
        request_url = f"{TWITCH_API_URL}/videos?user_id={user_id}&type=archive&first=1"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        data = response.json().get("data")
        if not data:
            return None

        thumbnail = data[0].get("thumbnail_url") or ""
        return (
            thumbnail.replace("%{width}", str(width)).replace("%{height}", str(height))
            or None
        )

    @check_auth_token
    def get_stream_info(self, login: str) -> dict:
        request_url = f"{TWITCH_API_URL}/streams?user_login={login}&first=1"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        data = response.json().get("data")
        return data[0] if data else None

    @check_auth_token
    def subscribe_to_stream_online_event(self, user_id: str) -> requests.Response:
        """Ask Twitch to tell Keiko when the user goes live."""
        return self._subscribe(STREAM_ONLINE, user_id)

    @check_auth_token
    def subscribe_to_stream_offline_event(self, user_id: str) -> requests.Response:
        """Ask Twitch to tell Keiko when the user's live ends."""
        return self._subscribe("stream.offline", user_id)

    @check_auth_token
    def unsubscribe_from_stream_event(
        self, subscription: Mapping[str, Any]
    ) -> requests.Response:
        """Delete one EventSub subscription as Twitch listed it."""
        request_url = (
            f"{TWITCH_API_URL}/eventsub/subscriptions?id={subscription.get('id')}"
        )
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        user_id = _broadcaster_of(subscription)
        try:
            response = http_delete("twitch", request_url, headers=headers)
        except RequestException:
            _record_failure(user_id, None)
            raise

        if response.status_code != HTTPStatus.NO_CONTENT:
            _record_failure(user_id, response.status_code)
        elif subscription.get("type") == STREAM_ONLINE:
            analytics.record(
                "subscription.removed",
                props={**_stream_props(user_id), "reason": "unfollowed"},
            )
        return response

    @check_auth_token
    def get_subscriptions(self) -> dict:
        request_url = f"{TWITCH_API_URL}/eventsub/subscriptions"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        return response.json()

    @check_auth_token
    def get_subscription_by_user_id(self, user_id: str) -> dict:
        request_url = f"{TWITCH_API_URL}/eventsub/subscriptions?user_id={user_id}"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
        }
        response = http_get("twitch", request_url, headers=headers)
        return response.json()

    def _subscribe(self, event_type: str, user_id: str) -> requests.Response:
        request_url = f"{TWITCH_API_URL}/eventsub/subscriptions"
        headers = {
            "Client-ID": self.bot.config.TWITCH_CLIENT_ID,
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        data = {
            "type": event_type,
            "version": "1",
            "condition": {"broadcaster_user_id": user_id},
            "transport": {
                "method": "webhook",
                "callback": f"{self.bot.config.WEBHOOK_URL}/twitch",
                "secret": self.bot.config.TWITCH_HMAC_SECRET,
            },
        }
        try:
            response = http_post("twitch", request_url, headers=headers, json=data)
        except RequestException:
            _record_failure(user_id, None)
            raise

        status = response.status_code
        if status == HTTPStatus.ACCEPTED and event_type == STREAM_ONLINE:
            analytics.record(
                "subscription.added",
                props={**_stream_props(user_id), "reason": "followed"},
            )
        elif status not in (HTTPStatus.ACCEPTED, HTTPStatus.CONFLICT):
            _record_failure(user_id, status)
        return response


def record_revocation(subscription: Mapping[str, Any]) -> None:
    """Record a subscription Twitch revoked as failed, for the reason Twitch gave."""
    status = subscription.get("status")
    analytics.record(
        "subscription.failed",
        props={
            **_stream_props(_broadcaster_of(subscription)),
            "reason": str(status) if status in REVOCATION_REASONS else "revoked",
        },
    )


def _broadcaster_of(subscription: Mapping[str, Any]) -> Any:
    return (subscription.get("condition") or {}).get("broadcaster_user_id")


def _record_failure(user_id: Any, status: int | None) -> None:
    analytics.record(
        "subscription.failed",
        props={**_stream_props(user_id), "reason": failure_reason(status)},
    )


def _stream_props(user_id: Any) -> dict[str, Any]:
    return {
        "platform": "twitch",
        "kind": "stream",
        "account_id": str(user_id) if user_id else None,
    }
