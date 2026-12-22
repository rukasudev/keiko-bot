"""Strict fakes for the discord.Interaction surface the form engine uses.

One FakeInteraction is minted per user action, exactly like Discord. The
response object is a state machine: violations of Discord's ordering rules
(second initial response, followup before a response, editing a deleted
message) raise HarnessProtocolError instead of passing silently.

With a `latency`, a first answer takes that long to reach Discord, and
`is_done()` turns true only once it arrived, as in discord.py 2.7. A second
first answer sent while the first is still on the wire gets Discord's 40060.
"""

import asyncio
from types import SimpleNamespace
from typing import Any

import discord

from tests.behavioral.harness.errors import HarnessProtocolError
from tests.behavioral.harness.message_store import (
    FIXED_MESSAGE_TIME,
    MISSING,
    FakeMessage,
    MessageStore,
    is_missing,
    uploads_of,
)
from tests.behavioral.harness.transcript import format_transcript
from tests.mocks.discord import refuse_labelled_inputs, refuse_modals_over_limits

BOT_USER = SimpleNamespace(id=1, mention="<@1>", name="Keiko")


def sent_files(file, files) -> list:
    """The files a send uploads, given as `file` or `files` as discord.py takes either."""
    return ([file] if file is not None else []) + list(files or ())


def already_acknowledged() -> discord.HTTPException:
    return discord.HTTPException(
        SimpleNamespace(status=400, reason="Bad Request"),
        {"code": 40060, "message": "Interaction has already been acknowledged."},
    )


class FakeResponse:
    def __init__(self, interaction: "FakeInteraction"):
        self._interaction = interaction
        self._done = False
        self._in_flight = False

    def is_done(self) -> bool:
        return self._done

    async def _mark(self, api: str) -> None:
        self._interaction.store.refused(api)
        if self._done:
            raise HarnessProtocolError(
                f"{api}: interaction already responded to (Discord would 40060)",
                self._interaction._transcript(),
            )
        if self._in_flight:
            raise already_acknowledged()
        if self._interaction.latency:
            self._in_flight = True
            try:
                await asyncio.sleep(self._interaction.latency)
            finally:
                self._in_flight = False
        self._done = True

    async def send_message(
        self,
        content=None,
        *,
        embed=None,
        embeds=None,
        view=None,
        ephemeral=False,
        delete_after=None,
        file=None,
        files=(),
        **kwargs,
    ):
        """What discord.py 2.7 returns: the callback's response, the message it sent
        as its `resource`."""
        uploads = uploads_of(sent_files(file, files))
        self._interaction.store.requested("response.send_message", uploads)
        await self._mark("response.send_message")
        all_embeds = list(embeds) if embeds else ([embed] if embed else [])
        store = self._interaction.store
        message = store.create(all_embeds, view, ephemeral, sent_files(file, files))
        message.content = content
        message.interaction_metadata = self._interaction.told_of_it()
        self._interaction._original_response = message
        store.record(
            "send",
            message=message.id,
            content=content,
            embeds=all_embeds,
            view=view,
            ephemeral=ephemeral,
            delete_after=delete_after,
        )
        return SimpleNamespace(resource=message, message_id=message.id)

    async def defer(self, *, ephemeral=False, thinking=False):
        self._interaction.store.requested("response.defer")
        await self._mark("response.defer")
        self._interaction.store.record("defer", ephemeral=ephemeral, thinking=thinking)

    async def edit_message(
        self,
        *,
        content=None,
        embed=MISSING,
        view=MISSING,
        attachments=MISSING,
        **kwargs,
    ):
        message = self._interaction.message
        if message is None:
            raise HarnessProtocolError(
                "response.edit_message on an interaction without a component message",
                self._interaction._transcript(),
            )
        self._interaction.store.requested(
            "response.edit_message", uploads_of(attachments=attachments)
        )
        await self._mark("response.edit_message")
        message.apply_edit(
            embed=embed, view=view, content=content, attachments=attachments
        )
        self._interaction.store.record(
            "edit",
            message=message.id,
            embeds=message.embeds,
            view=message.view,
            ephemeral=message.ephemeral,
        )

    async def send_modal(self, modal: discord.ui.Modal):
        self._interaction.store.requested("response.send_modal")
        refuse_labelled_inputs(modal)
        refuse_modals_over_limits(modal)
        await self._mark("response.send_modal")
        self._interaction.store.pending_modal = modal
        self._interaction.store.modal_messages[id(modal)] = self._interaction.message
        self._interaction.store.record("modal", modal=modal)


class FakeFollowup:
    def __init__(self, interaction: "FakeInteraction"):
        self._interaction = interaction
        # A copy given an earlier token edits only what that interaction sent.
        self.token = interaction.token

    def _require_done(self, api: str) -> None:
        if not self._interaction.response.is_done():
            raise HarnessProtocolError(
                f"{api} before any initial response (Discord requires one)",
                self._interaction._transcript(),
            )

    async def send(
        self,
        content=None,
        *,
        embed=None,
        embeds=None,
        view=MISSING,
        ephemeral=False,
        file=None,
        files=(),
        wait=False,
        **kwargs,
    ) -> FakeMessage | None:
        """What discord.py's `Webhook.send` returns: the message it sent only when
        the call waits for it (`wait=True`), None otherwise."""
        if "delete_after" in kwargs:
            raise TypeError(
                "Webhook.send() got an unexpected keyword argument 'delete_after'"
            )
        self._require_done("followup.send")
        self._interaction.store.requested(
            "followup.send", uploads_of(sent_files(file, files))
        )
        self._interaction.store.refused("followup.send")
        if view is None:
            raise HarnessProtocolError(
                "followup.send(view=None): discord.py raises TypeError, omit the view",
                self._interaction._transcript(),
            )
        view = None if is_missing(view) else view
        all_embeds = list(embeds) if embeds else ([embed] if embed else [])
        store = self._interaction.store
        message = store.create(all_embeds, view, ephemeral, sent_files(file, files))
        message.content, message.sent_with = content, self.token
        message.interaction_metadata = self._interaction.told_of_it()
        store.record(
            "followup_send",
            message=message.id,
            content=content,
            embeds=all_embeds,
            view=view,
            ephemeral=ephemeral,
        )
        return message if wait else None

    async def edit_message(
        self,
        message_id: int,
        *,
        content=None,
        embed=MISSING,
        view=MISSING,
        attachments=MISSING,
        **kwargs,
    ) -> FakeMessage:
        store = self._interaction.store
        store.requested("followup.edit_message", uploads_of(attachments=attachments))
        store.refused("followup.edit_message")
        message = store.messages.get(message_id)
        if message is not None and message.dismissed:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10008, "message": "Unknown Message"},
            )
        if message is None or message.deleted:
            raise HarnessProtocolError(
                f"followup.edit_message on missing/deleted message {message_id}",
                self._interaction._transcript(),
            )
        if self.token != self._interaction.token and message.sent_with != self.token:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"),
                {"code": 10008, "message": "Unknown Message"},
            )
        message.apply_edit(
            embed=embed, view=view, content=content, attachments=attachments
        )
        store.record(
            "followup_edit",
            message=message.id,
            content=content,
            embeds=message.embeds,
            view=message.view,
            ephemeral=message.ephemeral,
        )
        return message

    async def delete_message(self, message_id: int) -> None:
        store = self._interaction.store
        store.requested("followup.delete_message")
        store.refused("followup.delete_message")
        message = store.messages.get(message_id)
        if message is None:
            raise HarnessProtocolError(
                f"followup.delete_message on unknown message {message_id}",
                self._interaction._transcript(),
            )
        message.deleted = True
        store.record("delete", message=message.id)


class FakeInteraction:
    """Covers the attribute surface the form engine touches (verified by audit)."""

    _next_id = 0

    def __init__(
        self,
        store: MessageStore,
        *,
        guild,
        user,
        locale: discord.Locale,
        message: FakeMessage | None = None,
        data: dict[str, Any] | None = None,
        latency: float = 0.0,
        tree=None,
    ):
        FakeInteraction._next_id += 1
        self._serial = FakeInteraction._next_id
        self.store = store
        self.guild = guild
        self.guild_id = str(guild.id)
        self.user = user
        self.channel = guild.text_channels[0] if guild.text_channels else None
        self.locale = locale  # engine reassigns this; keep writable
        self.message = message
        self.data = data or {}
        self.latency = latency
        # When Discord created the click: the snowflake time of a real interaction.
        self.created_at = FIXED_MESSAGE_TIME
        self.client = SimpleNamespace(app_commands=[], user=BOT_USER, tree=tree)
        self.command = None
        self.extras: dict[str, Any] = {}
        # Discord's token of this interaction, which its followups post and edit with.
        self.token = f"interaction-token-{self._serial}"
        self.application_id = BOT_USER.id
        self.response = FakeResponse(self)
        self.followup = FakeFollowup(self)
        self._original_response: FakeMessage | None = None

    @property
    def id(self) -> int:
        """Its snowflake, which holds when Discord created it."""
        return discord.utils.time_snowflake(self.created_at) + self._serial

    def told_of_it(self) -> SimpleNamespace:
        """What Discord writes of this interaction on every message that answers it:
        its id, whether a command or a press began it, and the message pressed."""
        kinds = discord.InteractionType
        pressed = self.message
        return SimpleNamespace(
            id=self.id,
            type=kinds.component if pressed else kinds.application_command,
            user=self.user,
            original_response_message_id=None,
            interacted_message_id=pressed.id if pressed else None,
            modal_interaction=None,
        )

    @property
    def permissions(self) -> discord.Permissions:
        """What the member who acted may do in the interaction's channel, as Discord
        resolves it: the member's own permissions when the test gave some, every one
        otherwise, as the admin the harness plays."""
        given = getattr(self.user, "guild_permissions", None)
        return discord.Permissions.all() if given is None else given

    @property
    def app_permissions(self) -> discord.Permissions:
        """What Keiko may do in the interaction's channel, as Discord resolves it."""
        if self.channel is None:
            return self.guild.me.guild_permissions
        return self.channel.permissions_for(self.guild.me)

    def _transcript(self) -> str:
        return format_transcript(self.store.events)

    def _original_target(self) -> FakeMessage:
        target = self._original_response or self.message
        if target is None:
            raise HarnessProtocolError(
                "edit/delete_original_response without an original response or "
                "component message",
                self._transcript(),
            )
        return target

    async def original_response(self) -> FakeMessage:
        self.store.requested("original_response")
        return self._original_target()

    async def edit_original_response(
        self,
        *,
        content=None,
        embed=MISSING,
        view=MISSING,
        attachments=MISSING,
        **kwargs,
    ) -> FakeMessage:
        self.store.requested(
            "edit_original_response", uploads_of(attachments=attachments)
        )
        self.store.refused("edit_original_response")
        message = self._original_target()
        if message.deleted:
            raise discord.NotFound(
                SimpleNamespace(status=404),
                {"code": 10008, "message": "Unknown Message"},
            )
        message.apply_edit(
            embed=embed, view=view, content=content, attachments=attachments
        )
        self.store.record(
            "edit_original",
            message=message.id,
            content=content,
            embeds=message.embeds,
            view=message.view,
            ephemeral=message.ephemeral,
        )
        return message

    async def delete_original_response(self) -> None:
        self.store.requested("delete_original_response")
        self.store.refused("delete_original_response")
        message = self._original_target()
        if message.deleted:
            raise discord.NotFound(
                SimpleNamespace(status=404),
                {"code": 10008, "message": "Unknown Message"},
            )
        message.deleted = True
        self.store.record("delete_original", message=message.id)
