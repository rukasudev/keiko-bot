from dataclasses import dataclass, field
from typing import Any


@dataclass
class ErrorContext:
    """Structured context attached to an error so it can be investigated."""

    flow: str
    guild_id: str | None = None
    user_id: str | None = None
    channel_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result = {
            "flow": self.flow,
            "guild_id": self.guild_id,
            "user_id": self.user_id,
            "channel_id": self.channel_id,
        }
        result.update(self.extra)
        return {key: value for key, value in result.items() if value is not None}

    @classmethod
    def from_member(cls, flow: str, member, **extra) -> "ErrorContext":
        """Build the context from a discord.Member."""
        return cls(
            flow=flow,
            guild_id=str(member.guild.id),
            user_id=str(member.id),
            extra={
                "user_name": member.name,
                "user_avatar": str(member.display_avatar.url),
                **extra,
            },
        )

    @classmethod
    def from_message(cls, flow: str, message, **extra) -> "ErrorContext":
        """Build the context from a discord.Message, without its text."""
        return cls(
            flow=flow,
            guild_id=str(message.guild.id),
            user_id=str(message.author.id),
            channel_id=str(message.channel.id),
            extra={
                "user_name": message.author.name,
                "message_length": len(message.content or ""),
                **extra,
            },
        )

    @classmethod
    def from_interaction(cls, flow: str, interaction, **extra) -> "ErrorContext":
        """Build the context from a discord.Interaction."""
        return cls(
            flow=flow,
            guild_id=str(interaction.guild.id) if interaction.guild else None,
            user_id=str(interaction.user.id),
            channel_id=str(interaction.channel.id) if interaction.channel else None,
            extra={
                "user_name": interaction.user.name,
                "interaction_id": str(interaction.id),
                **extra,
            },
        )


class DestinationNotFound(Exception):
    """The guild or channel Keiko was asked to post in is not there any more."""


class StreamElementsUnavailable(Exception):
    """StreamElements could not say which commands a streamer has."""


class ServerSettingsMissing(Exception):
    """A server Keiko reads has no saved settings."""

    def __init__(self, guild_id: Any) -> None:
        super().__init__(f"guild {guild_id} has no server settings")


class InvalidServerSetting(Exception):
    """A server setting refused before it was saved: an unknown key or a value it cannot hold."""

    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"invalid server setting {key}")
