"""A fake Twitch API whose streamers and streams each test sets up."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock


@dataclass
class StreamInfo:
    """A Twitch stream as the API returns it."""

    id: str = "stream-12345"
    user_name: str = "test_streamer"
    user_login: str = "test_streamer"
    game_name: str = "Just Chatting"
    title: str = "Test Stream!"
    viewer_count: int = 1000
    started_at: str = None
    thumbnail_url: str = (
        "https://static-cdn.jtvnw.net/previews-ttv/live_user_{width}x{height}.jpg"
    )

    def __post_init__(self):
        if self.started_at is None:
            self.started_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_name": self.user_name,
            "user_login": self.user_login,
            "game_name": self.game_name,
            "title": self.title,
            "viewer_count": self.viewer_count,
            "started_at": self.started_at,
            "thumbnail_url": self.thumbnail_url,
        }


@dataclass
class UserInfo:
    """A Twitch user as the API returns it."""

    id: str = "12345"
    login: str = "test_streamer"
    display_name: str = "Test Streamer"
    profile_image_url: str = (
        "https://static-cdn.jtvnw.net/user-default-pictures/avatar.jpg"
    )
    description: str = "Test user description"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "login": self.login,
            "display_name": self.display_name,
            "profile_image_url": self.profile_image_url,
            "description": self.description,
        }


class MockTwitchAPI:
    """A fake Twitch client, answering as the real one for the users a test adds."""

    def __init__(self):
        self._users: dict[str, UserInfo] = {}
        self._streams: dict[str, StreamInfo | None] = {}
        self._last_videos: dict[str, str] = {}
        self._subscriptions: list[dict] = []
        self._subscription_counter: int = 0

        self.get_user_info_calls: list[str] = []
        self.get_stream_info_calls: list[str] = []
        self.subscribe_calls: list[dict] = []
        self.unsubscribe_calls: list[str] = []

    def add_user(
        self,
        login: str,
        user_id: str = None,
        display_name: str = None,
        profile_image_url: str = None,
        description: str = None,
    ) -> "MockTwitchAPI":
        """Add a Twitch user that exists."""
        self._users[login.lower()] = UserInfo(
            id=user_id or str(abs(hash(login)) % 1000000),
            login=login.lower(),
            display_name=display_name or login.title(),
            profile_image_url=profile_image_url
            or f"https://static-cdn.jtvnw.net/user-default-pictures/{login}.jpg",
            description=f"Mock user {login}" if description is None else description,
        )
        return self

    def set_stream_online(
        self,
        login: str,
        game: str = "Just Chatting",
        title: str = "Live!",
        viewers: int = 100,
        started_at: datetime = None,
    ) -> "MockTwitchAPI":
        """Put the streamer live."""
        user = self._users.get(login.lower())
        if not user:
            raise ValueError(f"User {login} not added. Call add_user first.")

        self._streams[login.lower()] = StreamInfo(
            id=str(abs(hash(f"{login}-stream")) % 1000000),
            user_name=user.display_name,
            user_login=user.login,
            game_name=game,
            title=title,
            viewer_count=viewers,
            started_at=(started_at or datetime.now(timezone.utc)).isoformat(),
        )
        return self

    def set_last_video(self, login: str, thumbnail_url: str) -> "MockTwitchAPI":
        """Set the streamer's latest recording."""
        user = self._users.get(login.lower())
        if not user:
            raise ValueError(f"User {login} not added. Call add_user first.")

        self._last_videos[user.id] = thumbnail_url
        return self

    def get_last_video_thumbnail(
        self, user_id: str, width: int = 1280, height: int = 720
    ) -> str | None:
        """The latest recording's thumbnail, at the given size."""
        thumbnail = self._last_videos.get(str(user_id))
        if not thumbnail:
            return None

        return thumbnail.replace("%{width}", str(width)).replace(
            "%{height}", str(height)
        )

    def get_user_id_from_login(self, login: str) -> str | None:
        """The user's id, or None when the user does not exist."""
        self.get_user_info_calls.append(login)
        user = self._users.get(login.lower())
        return user.id if user else None

    def get_user_info(self, login: str) -> dict[str, Any] | None:
        """The user's details."""
        self.get_user_info_calls.append(login)
        user = self._users.get(login.lower())
        return user.to_dict() if user else None

    def get_user_info_by_id(self, user_id: str) -> dict[str, Any] | None:
        """The details of the user with this id."""
        for user in self._users.values():
            if user.id == user_id:
                return user.to_dict()
        return None

    def get_stream_info(self, login: str) -> dict[str, Any] | None:
        """The live stream's details, or None when offline."""
        self.get_stream_info_calls.append(login)
        stream = self._streams.get(login.lower())
        return stream.to_dict() if stream else None

    def subscribe_to_stream_online_event(self, user_id: str) -> MagicMock:
        """Subscribe to the user going live, answering 409 when already subscribed."""
        self._subscription_counter += 1
        sub = {
            "id": f"sub-online-{user_id}-{self._subscription_counter}",
            "type": "stream.online",
            "user_id": user_id,
        }
        self.subscribe_calls.append(sub)

        existing = [
            subscription
            for subscription in self._subscriptions
            if subscription["user_id"] == user_id
            and subscription["type"] == "stream.online"
        ]

        response = MagicMock()
        if existing:
            response.status_code = 409  # Conflict - already subscribed
        else:
            self._subscriptions.append(sub)
            response.status_code = 202  # Accepted
        response.json.return_value = sub
        return response

    def subscribe_to_stream_offline_event(self, user_id: str) -> MagicMock:
        """Subscribe to the user's stream ending."""
        self._subscription_counter += 1
        sub = {
            "id": f"sub-offline-{user_id}-{self._subscription_counter}",
            "type": "stream.offline",
            "user_id": user_id,
        }
        self.subscribe_calls.append(sub)

        response = MagicMock()
        self._subscriptions.append(sub)
        response.status_code = 202
        response.json.return_value = sub
        return response

    def unsubscribe_from_stream_event(self, subscription: dict[str, Any]) -> MagicMock:
        """Remove the subscription, as Twitch listed it."""
        subscription_id = subscription["id"]
        self.unsubscribe_calls.append(subscription_id)
        self._subscriptions = [
            kept for kept in self._subscriptions if kept["id"] != subscription_id
        ]

        response = MagicMock()
        response.status_code = 204
        return response

    def get_subscriptions(self) -> dict[str, Any]:
        """Every subscription."""
        return {"data": self._subscriptions.copy()}

    def get_subscription_by_user_id(self, user_id: str) -> dict[str, Any]:
        """The subscriptions of one user id."""
        subs = [
            subscription
            for subscription in self._subscriptions
            if subscription.get("user_id") == user_id
            or subscription.get("condition", {}).get("broadcaster_user_id") == user_id
        ]
        return {"data": subs}

    def assert_subscribed(self, user_id: str, event_type: str = None):
        """Assert that the user got a subscription, of this type when given."""
        matching = [
            subscription
            for subscription in self.subscribe_calls
            if subscription["user_id"] == user_id
        ]
        if event_type:
            matching = [
                subscription
                for subscription in matching
                if subscription["type"] == event_type
            ]
        assert len(matching) > 0, (
            f"Nenhuma subscription criada para user_id={user_id}, type={event_type}"
        )

    def reset(self):
        """Forget the users, streams, subscriptions and recorded calls."""
        self._users.clear()
        self._streams.clear()
        self._subscriptions.clear()
        self.get_user_info_calls.clear()
        self.get_stream_info_calls.clear()
        self.subscribe_calls.clear()
        self.unsubscribe_calls.clear()
