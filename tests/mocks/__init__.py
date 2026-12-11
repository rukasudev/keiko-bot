"""Fakes of Discord, the stores and the outside APIs, shared by the tests."""

from tests.mocks.database import (
    MockCursor,
    MockMongoClient,
    MockMongoCollection,
    MockMongoDatabase,
    MockRedisClient,
)
from tests.mocks.discord import (
    MockChannel,
    MockGuild,
    MockInteraction,
    MockMember,
    MockMessage,
    MockRole,
    create_guild,
    create_member,
    create_message,
)
from tests.mocks.kick import MockKickAPI
from tests.mocks.twitch import (
    MockTwitchAPI,
    StreamInfo,
    UserInfo,
)
from tests.mocks.youtube import (
    ChannelInfo,
    MockYouTubeAPI,
    VideoInfo,
)

__all__ = [
    # Discord
    "MockRole",
    "MockChannel",
    "MockMember",
    "MockGuild",
    "MockMessage",
    "MockInteraction",
    "create_guild",
    "create_member",
    "create_message",
    # Twitch
    "MockTwitchAPI",
    "StreamInfo",
    "UserInfo",
    # Kick
    "MockKickAPI",
    # YouTube
    "MockYouTubeAPI",
    "VideoInfo",
    "ChannelInfo",
    # Database
    "MockRedisClient",
    "MockMongoClient",
    "MockMongoDatabase",
    "MockMongoCollection",
    "MockCursor",
]
