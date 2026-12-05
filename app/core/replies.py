"""A member's private reply to a click on a public message, its text and the controls
under it, kept while Discord keeps the click's token, so the member's next click on that
message edits it in place instead of sending one more; a message is named by its
subject, the id it is kept under."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

import discord
from redis.exceptions import RedisError

from app import logger
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants
from app.core.cache import get_data_from_redis, set_data_in_redis_with_expiration
from app.core.threads import to_thread


@dataclass(frozen=True)
class KeptReply:
    """The reply a member got: the token of the click that sent it, and its id."""

    token: str
    message_id: int


async def reply_in_place(
    interaction: Any, content: str, subject: str, view: Any = discord.utils.MISSING
) -> None:
    """Edit the member's reply to a click on the message of `subject` to `content` and
    `view` when given, or, with none Keiko can still edit, send them privately and
    keep the reply."""
    if await edit_in_place(interaction, content, subject, view):
        return

    sent = await interaction.followup.send(
        content,
        view=view,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
        wait=True,
    )
    kept = {"token": interaction.token, "message_id": sent.id}
    try:
        await to_thread(
            set_data_in_redis_with_expiration,
            _key(interaction, subject),
            kept,
            ViewConstants.KEPT_REPLY_SECONDS,
        )
    except RedisError as error:
        _warn("keep", error)


async def edit_in_place(
    interaction: Any, content: str, subject: str, view: Any = discord.utils.MISSING
) -> bool:
    """Edit the member's kept reply to a click on the message of `subject` to
    `content` and `view` when given; False when there is none, or Discord no longer
    takes the edit."""
    kept = await _kept(interaction, subject)
    if kept is None:
        return False

    earlier = copy.copy(interaction.followup)
    earlier.token = kept.token
    try:
        await earlier.edit_message(
            kept.message_id,
            content=content,
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException as error:
        _warn("edit", error)
        return False
    return True


async def _kept(interaction: Any, subject: str) -> KeptReply | None:
    try:
        found = await to_thread(get_data_from_redis, _key(interaction, subject))
    except RedisError as error:
        _warn("read", error)
        return None

    if not found.get("token") or not found.get("message_id"):
        return None
    return KeptReply(str(found["token"]), int(found["message_id"]))


def _key(interaction: Any, subject: str) -> str:
    return ViewConstants.REDIS_KEPT_REPLY.format(
        guild_id=interaction.guild_id, subject=subject, user_id=interaction.user.id
    )


def _warn(step: str, error: Exception) -> None:
    logger.warn(
        f"Could not {step} a member's kept reply: {type(error).__name__}: {error}",
        log_type=logconstants.COMMAND_WARN_TYPE,
    )
