"""Fakes of the Discord objects Keiko reads, with helpers for test assertions."""

import asyncio
import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

import discord


def _custom_ids(data, path):
    if isinstance(data, dict):
        if "custom_id" in data:
            yield f"{path}.custom_id", data["custom_id"]
        for key, value in data.items():
            yield from _custom_ids(value, f"{path}.{key}")
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from _custom_ids(value, f"{path}.{index}")


def refuse_duplicate_custom_ids(view) -> None:
    """Discord refuses a message whose components repeat a custom id anywhere in
    it, with 50035 naming both places; the send or the edit changes nothing."""
    if view is None:
        return

    seen: dict[str, str] = {}
    for where, custom_id in _custom_ids(view.to_components(), "data.components"):
        if custom_id in seen:
            raise discord.HTTPException(
                SimpleNamespace(status=400, reason="Bad Request"),
                {
                    "code": 50035,
                    "message": "Invalid Form Body",
                    "errors": {
                        where: {
                            "_errors": [
                                {
                                    "code": "COMPONENT_CUSTOM_ID_DUPLICATED",
                                    "message": "Component custom id cannot be duplicated",
                                    "first": seen[custom_id],
                                }
                            ]
                        },
                    },
                },
            )
        seen[custom_id] = where


def labelled_inputs_in_labels(modal) -> list[str]:
    """Where `modal` holds a text input inside a Label that still carries a label of
    its own, which Discord refuses: the Label names the input."""
    return [
        f"data.components.{index}.component.label"
        for index, component in enumerate(modal.to_components())
        if component.get("type") == discord.ComponentType.label.value
        and component["component"].get("type") == discord.ComponentType.text_input.value
        and component["component"].get("label") is not None
    ]


def refuse_labelled_inputs(modal) -> None:
    """Discord refuses with 50035 a modal whose Label wraps a text input that carries
    a label too; the modal never opens."""
    refused = labelled_inputs_in_labels(modal)
    if refused:
        raise discord.HTTPException(
            SimpleNamespace(status=400, reason="Bad Request"),
            {
                "code": 50035,
                "message": "Invalid Form Body",
                "errors": {
                    refused[0]: {
                        "_errors": [
                            {
                                "code": "COMPONENT_LABEL_INVALID",
                                "message": "Cannot set label on a TextInput in a Label component",
                            }
                        ]
                    },
                },
            },
        )


def modal_limits_broken(modal) -> list[str]:
    """Where `modal` breaks a limit Discord holds a modal to that discord.py lets
    through (it refuses a sixth component itself): a label of at most 45 characters,
    counted as Discord counts them (UTF-16), over a description of at most 100."""
    broken = []
    for index, component in enumerate(modal.to_components()):
        if component.get("type") != discord.ComponentType.label.value:
            continue
        label = component.get("label") or ""
        if len(label.encode("utf-16-le")) // 2 > 45:
            broken.append(f"data.components.{index}.label")
        if len(component.get("description") or "") > 100:
            broken.append(f"data.components.{index}.description")
    return broken


def refuse_modals_over_limits(modal) -> None:
    """Discord refuses with 50035 a modal over its limits; the modal never opens."""
    broken = modal_limits_broken(modal)
    if broken:
        raise discord.HTTPException(
            SimpleNamespace(status=400, reason="Bad Request"),
            {
                "code": 50035,
                "message": "Invalid Form Body",
                "errors": {
                    broken[0]: {
                        "_errors": [
                            {
                                "code": "BASE_TYPE_BAD_LENGTH",
                                "message": "Must be 45 or fewer in length.",
                            }
                        ]
                    },
                },
            },
        )


@dataclass
class MockEmoji:
    """A discord.Emoji: one of the server's own emojis, which Keiko can use
    unless a role holds it or Discord turned it off (`usable`)."""

    id: int
    name: str
    animated: bool = False
    usable: bool = True

    def is_usable(self) -> bool:
        return self.usable

    def __str__(self) -> str:
        return f"<{'a' if self.animated else ''}:{self.name}:{self.id}>"


@dataclass
class MockRole:
    """A discord.Role."""

    id: int
    name: str
    position: int = 1
    managed: bool = False
    guild: "MockGuild" = None
    bot_id: int | None = None
    permissions: discord.Permissions = field(default_factory=discord.Permissions.none)
    colour: discord.Colour = field(default_factory=discord.Colour.default)

    @property
    def mention(self) -> str:
        return f"<@&{self.id}>"

    def is_default(self) -> bool:
        """The server's @everyone, whose id is the server's, as discord.Role answers."""
        return self.guild is not None and self.id == self.guild.id


@dataclass
class MockChannel:
    """A discord.TextChannel where the bot lacks the `denied` permissions, which
    `permissions_for` denies and `send` refuses with 403, as Discord does."""

    id: int
    name: str
    guild: "MockGuild" = None
    denied: set[str] = field(default_factory=set)

    def __post_init__(self):
        self._sent_messages: list["MockMessage"] = []
        self.bulk_deleted: list[Any] = []
        self._send = AsyncMock(side_effect=self._handle_send)
        self._fetch_message = AsyncMock(side_effect=self._handle_fetch_message)

    def permissions_for(self, member) -> discord.Permissions:
        """Every permission except those in `denied`."""
        permissions = discord.Permissions.all()
        permissions.update(**{name: False for name in self.denied})
        return permissions

    async def _handle_send(
        self, content=None, *, embed=None, view=None, delete_after=None, **kwargs
    ):
        refused = "send_messages" in self.denied or (
            "attach_files" in self.denied
            and (kwargs.get("file") or kwargs.get("files"))
        )
        if refused:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )

        refuse_duplicate_custom_ids(view)
        message = MockMessage(
            id=1000 + len(self._sent_messages),
            content=content or "",
            author=None,
            channel=self,
            guild=self.guild,
            embeds=[embed] if embed else [],
            attachments=[kwargs["file"]]
            if kwargs.get("file")
            else list(kwargs.get("files") or []),
            view=view,
            allowed_mentions=kwargs.get("allowed_mentions"),
        )
        self._sent_messages.append(message)
        return message

    async def send(
        self, content=None, *, embed=None, view=None, delete_after=None, **kwargs
    ):
        """Send a message to the channel."""
        return await self._send(
            content=content, embed=embed, view=view, delete_after=delete_after, **kwargs
        )

    async def _handle_fetch_message(self, message_id: int):
        """The message with this id, given as a number or as text, as Discord takes it."""
        for msg in self._sent_messages:
            if str(msg.id) == str(message_id):
                return msg
        return None

    async def fetch_message(self, message_id: int):
        return await self._fetch_message(message_id)

    async def history(self, *, limit: int | None = 100):
        """The channel's messages, newest first, `limit` at most, as
        discord.TextChannel.history reads them."""
        for message in list(reversed(self._sent_messages))[:limit]:
            yield message

    async def delete_messages(self, messages, *, reason=None):
        """Delete `messages`, given as messages or by their ids (`discord.Object`), as
        discord.TextChannel.delete_messages: more than 100 refused as discord.py
        refuses them, refused with 403 without Manage Messages; one alone is deleted
        on its own, whatever its age, and refused with 404 when it is gone; several are
        Discord's bulk delete, which skips the ones already gone and refuses with 400
        when one of them is older than 14 days."""
        gone = {message.id for message in messages}
        if len(gone) > 100:
            raise discord.ClientException(
                "Can only bulk delete messages up to 100 messages"
            )
        if "manage_messages" in self.denied:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        oldest = discord.utils.utcnow() - timedelta(days=14)
        stored = [message for message in self._sent_messages if message.id in gone]
        if len(gone) == 1 and not stored:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10008, "message": "Unknown Message"},
            )
        if len(gone) > 1 and any(message.created_at <= oldest for message in stored):
            raise discord.HTTPException(
                SimpleNamespace(status=400, reason="Bad Request"),
                {
                    "code": 50034,
                    "message": "You can only bulk delete messages that are under 14 days old.",
                },
            )
        self._sent_messages[:] = [
            sent for sent in self._sent_messages if sent.id not in gone
        ]
        self.bulk_deleted.append((sorted(gone), reason))

    def chat(
        self,
        author: "MockMember",
        count: int = 1,
        *,
        days_ago: float = 0,
        pinned: bool = False,
        content: str = "oi",
        attachments: Sequence[str] = (),
        when: datetime | None = None,
    ) -> list["MockMessage"]:
        """`count` messages `author` sent in the channel `days_ago` days ago, or at the
        moment `at` when given, the newest last, pinned when asked, each saying
        `content` and carrying a file of each name in `attachments`."""
        sent_at = when or discord.utils.utcnow() - timedelta(days=days_ago)
        posted = []
        for _ in range(count):
            message = MockMessage(
                id=5000 + len(self._sent_messages),
                content=content,
                author=author,
                channel=self,
                guild=self.guild,
                pinned=pinned,
                created_at=sent_at,
                attachments=[SimpleNamespace(filename=name) for name in attachments],
            )
            self._sent_messages.append(message)
            posted.append(message)
        return posted

    def register_message(self, message: "MockMessage") -> "MockMessage":
        """Make an already existing message fetchable through fetch_message
        (edits arrive as a raw payload, so the service re-fetches by id)."""
        self._sent_messages.append(message)
        return message

    @property
    def mention(self) -> str:
        return f"<#{self.id}>"

    def assert_message_sent(self, **expected):
        """Assert that a message was sent, with these arguments when given."""
        assert len(self._sent_messages) > 0, "Nenhuma mensagem foi enviada"
        if expected:
            self._send.assert_called_with(**expected)

    def assert_no_message_sent(self):
        """Assert that no message was sent."""
        assert len(self._sent_messages) == 0, (
            f"Mensagens foram enviadas: {len(self._sent_messages)}"
        )

    def get_last_embed(self) -> discord.Embed | None:
        """The last embed sent."""
        if self._sent_messages and self._sent_messages[-1].embeds:
            return self._sent_messages[-1].embeds[0]
        return None

    def get_last_message(self) -> Optional["MockMessage"]:
        """The last message sent."""
        return self._sent_messages[-1] if self._sent_messages else None

    def get_all_messages(self) -> list["MockMessage"]:
        """Every message sent."""
        return self._sent_messages.copy()

    def reset(self):
        """Forget the messages sent."""
        self._sent_messages.clear()
        self._send.reset_mock()


@dataclass
class MockVoiceChannel:
    """A server's call, as discord.VoiceChannel: its `voice_states` are those of every
    member in it, whether the member cache holds them or not, and its `members` the
    cached ones among them, the way discord.py reads them from the voice states."""

    id: int
    name: str
    guild: "MockGuild" = None

    @property
    def members(self) -> list["MockMember"]:
        return [
            member
            for member in self.guild.members
            if member.voice is not None and member.voice.channel is self
        ]

    @property
    def voice_states(self) -> dict[int, "MockVoiceState"]:
        return {
            member.id: member.voice
            for member in self.guild.server_members.values()
            if member.voice is not None and member.voice.channel is self
        }

    @property
    def mention(self) -> str:
        return f"<#{self.id}>"


@dataclass
class MockVoiceState:
    """A member's voice state, as discord.VoiceState: the call they are in (None out of
    every call), whether they muted or deafened themselves and whether the server did."""

    channel: MockVoiceChannel | None = None
    self_mute: bool = False
    self_deaf: bool = False
    mute: bool = False
    deaf: bool = False

    @property
    def afk(self) -> bool:
        """In the server's AFK call, as discord.py reads it."""
        guild = self.channel.guild if self.channel is not None else None
        return guild is not None and guild.afk_channel is self.channel


@dataclass
class MockMember:
    """A discord.Member."""

    id: int
    name: str
    guild: "MockGuild" = None
    roles: list[MockRole] = field(default_factory=list)
    bot: bool = False
    display_name: str = None
    joined_at: datetime | None = None
    voice: MockVoiceState | None = None

    def __post_init__(self):
        if self.display_name is None:
            self.display_name = self.name
        self._avatar_url = f"https://cdn.discordapp.com/avatars/{self.id}/fake.png"
        self._user = SimpleNamespace(id=self.id)
        self._add_roles = AsyncMock()
        self._remove_roles = AsyncMock()

    @property
    def mention(self) -> str:
        return f"<@{self.id}>"

    @property
    def display_avatar(self) -> discord.Asset:
        return discord.Asset(None, url=self._avatar_url, key=f"avatar-{self.id}")

    @property
    def created_at(self) -> datetime:
        """When the account was made, read from its id as discord.Member reads it."""
        return discord.utils.snowflake_time(self.id)

    @property
    def top_role(self) -> MockRole:
        if not self.roles:
            return MockRole(id=0, name="@everyone", position=0)
        return max(self.roles, key=lambda role: role.position)

    @property
    def colour(self) -> discord.Colour:
        """The colour of the highest role that has one, as discord.Member renders it."""
        coloured = [role for role in self.roles if role.colour.value]
        if not coloured:
            return discord.Colour.default()
        return max(coloured, key=lambda role: role.position).colour

    async def add_roles(self, *roles, reason=None):
        await self._add_roles(*roles, reason=reason)
        self.roles.extend(roles)

    async def remove_roles(self, *roles, reason=None):
        await self._remove_roles(*roles, reason=reason)
        for role in roles:
            if role in self.roles:
                self.roles.remove(role)


@dataclass
class ApiMember(MockMember):
    """A member whose role changes reach Discord after a round trip, as the API's do,
    so another click may run in between."""

    async def add_roles(self, *roles, reason=None):
        await asyncio.sleep(0)
        await super().add_roles(*roles, reason=reason)

    async def remove_roles(self, *roles, reason=None):
        await asyncio.sleep(0)
        await super().remove_roles(*roles, reason=reason)


@dataclass
class ClickedMember(MockMember):
    """The member a click carries: the roles held when it was clicked, its role
    changes sent to the server's member, as Discord's payload and API do."""

    server: MockMember | None = None

    async def add_roles(self, *roles, reason=None):
        await self.server.add_roles(*roles, reason=reason)

    async def remove_roles(self, *roles, reason=None):
        await self.server.remove_roles(*roles, reason=reason)


def clicked_by(member: MockMember) -> ClickedMember:
    """`member` as a click carries them: the roles they hold now, a copy that the
    click's own changes never update."""
    return ClickedMember(
        id=member.id,
        name=member.name,
        guild=member.guild,
        roles=list(member.roles),
        bot=member.bot,
        joined_at=member.joined_at,
        server=member,
    )


@dataclass
class MockAutoModRule:
    """One rule of a server's AutoMod, as discord.AutoModRule: what it was created
    with, changed by `edit` and gone from its server once deleted."""

    id: int
    guild: "MockGuild"
    name: str
    event_type: Any
    trigger: discord.AutoModTrigger
    actions: list[discord.AutoModRuleAction]
    enabled: bool
    exempt_roles: list[Any] = field(default_factory=list)
    exempt_channels: list[Any] = field(default_factory=list)

    @property
    def exempt_role_ids(self) -> set[int]:
        return {role.id for role in self.exempt_roles}

    @property
    def exempt_channel_ids(self) -> set[int]:
        return {channel.id for channel in self.exempt_channels}

    async def edit(self, *, reason=None, **changes):
        """Change what `changes` names, as discord.AutoModRule.edit."""
        self.guild._refuse_without_manage_server()
        if self.id not in self.guild.automod_rules:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10066, "message": "Unknown auto moderation rule"},
            )
        for name, value in changes.items():
            setattr(self, name, value)
        self.guild.automod_log.append(("edit", self.id, reason))
        return self

    async def delete(self, *, reason=None):
        """Take the rule out of its server, as discord.AutoModRule.delete."""
        self.guild._refuse_without_manage_server()
        self.guild.automod_rules.pop(self.id, None)
        self.guild.automod_log.append(("delete", self.id, reason))


@dataclass
class MockGuild:
    """A discord.Guild."""

    id: int
    name: str
    text_channels: list[MockChannel] = field(default_factory=list)
    voice_channels: list[MockVoiceChannel] = field(default_factory=list)
    stage_channels: list[MockVoiceChannel] = field(default_factory=list)
    afk_channel: MockVoiceChannel | None = None
    roles: list[MockRole] = field(default_factory=list)
    members: list[MockMember] = field(default_factory=list)
    me: MockMember = None
    owner_id: int = 313
    system_channel: MockChannel | None = None
    self_role: MockRole | None = None
    emojis: list[MockEmoji] = field(default_factory=list)
    automod_rules: dict[int, "MockAutoModRule"] = field(default_factory=dict)

    def __post_init__(self):
        self._icon_url = f"https://cdn.discordapp.com/icons/{self.id}/fake.png"
        self._channel_map: dict[int, MockChannel] = {}
        # Every member Discord knows, cached by the gateway (`members`) or not.
        self.server_members: dict[int, MockMember] = {
            member.id: member for member in self.members
        }
        self.fetched: list[int] = []
        self.pages_fetched = 0
        # Every change Keiko made to the server's AutoMod, oldest first.
        self.automod_log: list[Any] = []
        self.audit_logs = audit_log()

        for channel in [*self.text_channels, *self.voice_channels]:
            channel.guild = self
            self._channel_map[channel.id] = channel

        for role in self.roles:
            role.guild = self

    @property
    def member_count(self) -> int:
        """Everyone Discord counts in the server, whether the gateway cached them or not."""
        return len(self.server_members)

    @property
    def icon(self):
        mock = MagicMock()
        mock.url = self._icon_url
        return mock

    def get_channel(self, channel_id: int) -> MockChannel | None:
        return self._channel_map.get(channel_id)

    def get_channel_or_thread(self, channel_id: int) -> MockChannel | None:
        return self.get_channel(channel_id)

    def get_role(self, role_id: int) -> MockRole | None:
        return next((role for role in self.roles if role.id == role_id), None)

    def get_member(self, member_id: int) -> MockMember | None:
        return next((member for member in self.members if member.id == member_id), None)

    def get_emoji(self, emoji_id: int) -> MockEmoji | None:
        """One of the server's own emojis by its id, as discord.py's cache finds it."""
        return next((emoji for emoji in self.emojis if emoji.id == emoji_id), None)

    async def fetch_member(self, member_id: int) -> MockMember:
        """The API's answer, never cached, as discord.Guild.fetch_member."""
        self.fetched.append(member_id)
        member = self.server_members.get(member_id)
        if member is None:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10007, "message": "Unknown Member"},
            )
        return member

    async def fetch_members(self, *, limit: int | None = 1000, after=None):
        """Every member, a page of 1000 per request, as discord.Guild.fetch_members."""
        everyone = list(self.server_members.values())[:limit]
        for start in range(0, max(len(everyone), 1), 1000):
            self.pages_fetched += 1
            for member in everyone[start : start + 1000]:
                yield member

    def _refuse_without_manage_server(self) -> None:
        if not self.me.guild_permissions.manage_guild:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )

    async def create_automod_rule(
        self,
        *,
        name,
        event_type,
        trigger,
        actions,
        enabled=False,
        exempt_roles=(),
        exempt_channels=(),
        reason=None,
    ):
        """A new AutoMod rule, as discord.Guild.create_automod_rule: refused with 403
        without Manage Server, and with Discord's 30035 once the server holds its
        most keyword rules."""
        self._refuse_without_manage_server()
        keyword = discord.AutoModRuleTriggerType.keyword
        held = [
            rule for rule in self.automod_rules.values() if rule.trigger.type is keyword
        ]
        if trigger.type is keyword and len(held) >= 6:
            raise discord.HTTPException(
                SimpleNamespace(status=400, reason="Bad Request"),
                {
                    "code": 30035,
                    "message": "Maximum number of rules of this type reached",
                },
            )
        rule = MockAutoModRule(
            id=7000 + len(self.automod_log),
            guild=self,
            name=name,
            event_type=event_type,
            trigger=trigger,
            actions=list(actions),
            enabled=enabled,
            exempt_roles=list(exempt_roles),
            exempt_channels=list(exempt_channels),
        )
        self.automod_rules[rule.id] = rule
        self.automod_log.append(("create", rule.id, reason))
        return rule

    async def fetch_automod_rule(self, rule_id: int):
        """The AutoMod rule `rule_id`, as discord.Guild.fetch_automod_rule: 404 once
        the server has none by that id."""
        self._refuse_without_manage_server()
        rule = self.automod_rules.get(int(rule_id))
        if rule is None:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10066, "message": "Unknown auto moderation rule"},
            )
        return rule

    async def fetch_automod_rules(self):
        """Every AutoMod rule of the server, as discord.Guild.fetch_automod_rules."""
        self._refuse_without_manage_server()
        return list(self.automod_rules.values())

    def add_channel(self, channel: MockChannel):
        """Add a text channel to the server."""
        channel.guild = self
        self.text_channels.append(channel)
        self._channel_map[channel.id] = channel

    def add_voice_channel(self, channel: MockVoiceChannel, afk: bool = False):
        """A call of the server, its AFK call when `afk`."""
        channel.guild = self
        self.voice_channels.append(channel)
        self._channel_map[channel.id] = channel
        if afk:
            self.afk_channel = channel
        return channel


@dataclass
class MockMessage:
    """A discord.Message."""

    id: int
    content: str
    author: MockMember
    channel: MockChannel
    guild: MockGuild = None
    embeds: list[Any] = field(default_factory=list)
    attachments: list[Any] = field(default_factory=list)
    view: Any = None
    allowed_mentions: discord.AllowedMentions | None = None
    pinned: bool = False
    created_at: datetime = field(default_factory=discord.utils.utcnow)

    def __post_init__(self):
        self._delete = AsyncMock()
        self._edit = AsyncMock()
        self._reply = AsyncMock()
        self.reactions = []
        if self.guild is None and self.channel:
            self.guild = self.channel.guild

    @property
    def raw_mentions(self) -> list[int]:
        """The ids of the users the text mentions, read as discord.py reads them."""
        return [
            int(found) for found in re.findall(r"<@!?([0-9]{15,20})>", self.content)
        ]

    @property
    def raw_role_mentions(self) -> list[int]:
        """The ids of the roles the text mentions, read as discord.py reads them."""
        return [int(found) for found in re.findall(r"<@&([0-9]{15,20})>", self.content)]

    async def add_reaction(self, emoji):
        """Records the reaction the bot put on the message, refused with 403 as on
        Discord in a channel that denies it Add Reactions."""
        if self.channel is not None and "add_reactions" in self.channel.denied:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        self.reactions.append(str(emoji))

    async def delete(self, *, delay=None):
        await self._delete(delay=delay)

    async def edit(self, **kwargs):
        if "embed" in kwargs:
            self.embeds = [kwargs["embed"]]
        if "view" in kwargs:
            self.view = kwargs["view"]
        await self._edit(**kwargs)

    async def reply(self, content=None, **kwargs):
        return await self._reply(content=content, **kwargs)

    def assert_deleted(self):
        """Assert that the message was deleted."""
        self._delete.assert_called_once()

    def assert_not_deleted(self):
        """Assert that the message was not deleted."""
        self._delete.assert_not_called()


class MockInteraction:
    """A discord.Interaction."""

    def __init__(
        self,
        user: MockMember,
        guild: MockGuild,
        channel: MockChannel = None,
        locale: str = "en-US",
    ):
        self.user = user
        self.guild = guild
        self.guild_id = guild.id
        self.channel = channel or (
            guild.text_channels[0] if guild.text_channels else None
        )
        self.channel_id = self.channel.id if self.channel else None
        self.locale = discord.Locale(locale)
        self.message = None
        self.extras: dict = {}

        self._responses: list[dict] = []
        self._current_modal = None

        self.response = self._create_response()
        self.followup = self._create_followup()

    def _create_response(self):
        response = MagicMock()

        async def send_message(
            content=None,
            *,
            embed=None,
            view=None,
            ephemeral=False,
            delete_after=None,
            **kwargs,
        ):
            self._responses.append(
                {
                    "type": "send_message",
                    "content": content,
                    "embed": embed,
                    "view": view,
                    "ephemeral": ephemeral,
                    "delete_after": delete_after,
                }
            )

        async def edit_message(*, content=None, embed=None, view=None, **kwargs):
            self._responses.append(
                {
                    "type": "edit_message",
                    "content": content,
                    "embed": embed,
                    "view": view,
                }
            )

        async def send_modal(modal):
            refuse_labelled_inputs(modal)
            self._current_modal = modal
            self._responses.append({"type": "send_modal", "modal": modal})

        async def defer(*, ephemeral=False, thinking=False):
            self._responses.append({"type": "defer", "ephemeral": ephemeral})

        response.send_message = AsyncMock(side_effect=send_message)
        response.edit_message = AsyncMock(side_effect=edit_message)
        response.send_modal = AsyncMock(side_effect=send_modal)
        response.defer = AsyncMock(side_effect=defer)
        response.is_done = MagicMock(return_value=False)

        return response

    def _create_followup(self):
        followup = MagicMock()

        async def edit_message(message_id, *, embed=None, view=None, **kwargs):
            self._responses.append(
                {
                    "type": "followup_edit",
                    "message_id": message_id,
                    "embed": embed,
                    "view": view,
                }
            )

        async def send(
            content=None, *, embed=None, view=None, ephemeral=False, **kwargs
        ):
            self._responses.append(
                {
                    "type": "followup_send",
                    "content": content,
                    "embed": embed,
                    "view": view,
                    "ephemeral": ephemeral,
                }
            )

        followup.edit_message = AsyncMock(side_effect=edit_message)
        followup.send = AsyncMock(side_effect=send)

        return followup

    @property
    def permissions(self) -> discord.Permissions:
        """What the member may do in the channel: their own permissions, none when the
        test gave them none."""
        given = getattr(self.user, "guild_permissions", None)
        return (
            given
            if isinstance(given, discord.Permissions)
            else discord.Permissions.none()
        )

    def get_last_response(self) -> dict | None:
        return self._responses[-1] if self._responses else None

    def get_last_embed(self) -> discord.Embed | None:
        for resp in reversed(self._responses):
            if resp.get("embed"):
                return resp["embed"]
        return None

    def assert_response_sent(self, response_type: str = None, ephemeral: bool = None):
        """Assert that a response was sent, of this type and visibility when given."""
        assert len(self._responses) > 0, "Nenhuma resposta foi enviada"
        if response_type:
            assert any(
                response.get("type") == response_type for response in self._responses
            ), f"Resposta do tipo '{response_type}' nao encontrada"
        if ephemeral is not None:
            assert any(
                response.get("ephemeral") == ephemeral for response in self._responses
            ), f"Resposta ephemeral={ephemeral} nao encontrada"


def create_guild(
    id: int = 123456789,
    name: str = "Test Server",
    channels: list[str] = None,
    roles: list[str] = None,
) -> MockGuild:
    """A MockGuild with these channels and roles, or default ones, and Keiko in it."""
    channel_list = []
    if channels:
        for index, channel_name in enumerate(channels):
            channel_list.append(MockChannel(id=100 + index, name=channel_name))
    else:
        channel_list = [
            MockChannel(id=100, name="general"),
            MockChannel(id=101, name="welcome"),
            MockChannel(id=102, name="announcements"),
        ]

    role_list = []
    if roles:
        for index, role_name in enumerate(roles):
            role_list.append(
                MockRole(id=200 + index, name=role_name, position=len(roles) - index)
            )
    else:
        role_list = [
            MockRole(id=200, name="Admin", position=10),
            MockRole(id=201, name="Moderator", position=5),
            MockRole(id=202, name="Member", position=1),
        ]

    guild = MockGuild(id=id, name=name, text_channels=channel_list, roles=role_list)

    guild.me = MockMember(
        id=999,
        name="Keiko",
        guild=guild,
        roles=[MockRole(id=999, name="Bot", position=8)],
    )
    guild.me.guild_permissions = discord.Permissions.all()

    return guild


def audit_log(*entries: Any, refused: bool = False) -> Any:
    """A server's audit log as discord.Guild.audit_logs reads it: `entries`, newest
    first, those of the action asked, or Discord's 403 for a bot without View Audit
    Log."""

    async def read(*, action: Any = None, limit: int | None = 100, **_filters: Any):
        if refused:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )

        asked = [entry for entry in entries if action in (None, entry.action)]
        for entry in asked[:limit]:
            yield entry

    return read


def bot_added(user_id: int, bot_id: int) -> SimpleNamespace:
    """The audit log entry Discord writes when `user_id` adds the bot `bot_id` to a
    server."""
    return SimpleNamespace(
        action=discord.AuditLogAction.bot_add,
        user_id=user_id,
        target=SimpleNamespace(id=bot_id),
    )


def create_member(
    guild: MockGuild,
    id: int = 111,
    name: str = "TestUser",
    roles: list[str] = None,
    bot: bool = False,
    cached: bool = True,
    joined_at: datetime | None = None,
    round_trip: bool = False,
) -> MockMember:
    """A MockMember of `guild`; `round_trip` makes its role changes wait for
    Discord's answer, as an `ApiMember`."""
    role_list = []
    if roles:
        for role_name in roles:
            role = next(
                (found for found in guild.roles if found.name == role_name), None
            )
            if role:
                role_list.append(role)

    member_type = ApiMember if round_trip else MockMember
    member = member_type(
        id=id,
        name=name,
        guild=guild,
        roles=role_list,
        bot=bot,
        joined_at=joined_at,
    )

    guild.server_members[member.id] = member
    if cached:
        guild.members.append(member)
    return member


def create_message(
    channel: MockChannel, author: MockMember, content: str = "Test message"
) -> MockMessage:
    """A MockMessage sent by `author` in `channel`."""
    return MockMessage(id=500, content=content, author=author, channel=channel)


def voice_change(
    member: MockMember, channel: MockVoiceChannel | None = None, **state: bool
):
    """Put `member` in `channel`, muted or deafened as `state` says (`self_mute`,
    `self_deaf`, `mute`, `deaf`), or out of every call when `channel` is None, as
    Discord reports it: the voice states before and after, for
    `Events.on_voice_state_update(member, before, after)`."""
    before = member.voice or MockVoiceState()
    after = (
        MockVoiceState(channel=channel, **state)
        if channel is not None
        else MockVoiceState()
    )
    member.voice = after if channel is not None else None
    return before, after


def member_removed(member: MockMember) -> SimpleNamespace:
    """`member` leaving their server, as Discord sends it whether its cache held them or
    not: the raw event, for `Events.on_raw_member_remove(payload)`."""
    guild = member.guild
    guild.server_members.pop(member.id, None)
    if member in guild.members:
        guild.members.remove(member)
    return SimpleNamespace(guild_id=guild.id, user=member)


async def the_tree_checks(interaction: Any) -> None:
    """What discord.py does before any app command runs: Keiko's own bot's tree checks
    the interaction, which speaks the server's language from then on."""
    assert await _keiko().tree.interaction_check(interaction)


def keiko_bot() -> Any:
    """Keiko's own bot, built once from a fake config and never connected."""
    return _keiko()


@functools.lru_cache(maxsize=None)
def _keiko() -> Any:
    from app.bot import DiscordBot

    return DiscordBot(
        SimpleNamespace(
            PREFIX="ke!",
            APPLICATION_ID=1,
            OWNER_ID=2,
            STATUS=discord.Status.online,
            ACTIVITY=discord.ActivityType.playing,
            DESCRIPTION="Keiko",
            WEBHOOK_URL="https://keiko.test/v1/webhooks",
            NOTION_TOKEN="token",
            NOTION_DATABASE_ID="database",
            NOTION_ENABLED=False,
            YOUTUBE_API_KEY="key",
            REMINDER_APPLICATION_ID="1",
            REMINDER_API_KEY="api-key",
        )
    )


class FakeEmoji:
    """One of the bot's application emojis as Discord lists it: its name, its id and
    the text Discord writes it as."""

    def __init__(self, name: str, emoji_id: int) -> None:
        self.name = name
        self.id = emoji_id

    def __str__(self) -> str:
        return f"<:{self.name}:{self.id}>"


class FakeApplication:
    """A client whose application holds `emojis`, or whose emoji list Discord refuses."""

    def __init__(self, emojis=(), refused: bool = False) -> None:
        self.emojis = list(emojis)
        self.refused = refused

    async def fetch_application_emojis(self):
        if self.refused:
            raise RuntimeError("Discord answered 503")
        return self.emojis
