"""Runs the commands' hooks for one event, each hook a part labelled by its key."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from app.core import analytics
from app.core.commands import (
    GuildJoined,
    GuildLeft,
    MemberJoined,
    MemberLeft,
    MessageEdited,
    MessageSent,
    ReactionChanged,
    Reminder,
    VoiceChanged,
    WebhookEvent,
    WebhookReply,
    dynamic_item_hooks,
    edit_hooks,
    guild_join_hooks,
    guild_leave_hooks,
    leave_hooks,
    member_hooks,
    message_hooks,
    prefix_hooks,
    reaction_hooks,
    reminder_handlers,
    schedule_handlers,
    view_hooks,
    voice_hooks,
    webhook_handlers,
)
from app.core.trace import GuildWork, Outcome, current_trace


async def member_joined(work: GuildWork, context: MemberJoined) -> None:
    """Run every member hook, the ones that change the member before the announcers."""
    for key, hook in member_hooks():
        await work.run(key, hook(context))


async def member_left(work: GuildWork, context: MemberLeft) -> None:
    """Run every hook of a member who left a server."""
    for key, hook in leave_hooks():
        await work.run(key, hook(context))


async def voice_changed(work: GuildWork, context: VoiceChanged) -> None:
    """Run every hook of a change in a server's calls."""
    for key, hook in voice_hooks():
        await work.run(key, hook(context))


async def message_sent(
    work: GuildWork, context: MessageSent, prefix: Awaitable[str] | None = None
) -> None:
    """Let the first prefix hook that answers or fails end the prefix chain, then run
    every message hook; a prefix that could not be read ends the chain unstarted."""
    message = context
    if prefix is not None:
        served = await work.run("prefix", prefix)
        if served.outcome is Outcome.DELIVERED:
            message = replace(context, prefix=str(served.value))
        else:
            message = replace(context, prefix_handled=True)

    if message.prefix and message.content.startswith(message.prefix):
        for key, answer in prefix_hooks():
            started = time.monotonic()
            answered = await work.run(key, answer(message))
            if answered.outcome is not Outcome.DELIVERED or answered.value is True:
                _prefix_finished(message, key, answered.outcome, started)
                message = replace(message, prefix_handled=True)
                break

    for key, hook in message_hooks():
        await work.run(key, hook(message))


def _prefix_finished(
    message: MessageSent, key: str, outcome: Outcome, started: float
) -> None:
    failed = outcome is not Outcome.DELIVERED
    analytics.record(
        "command.finished",
        guild_id=message.guild_id,
        cog=key,
        actor=analytics.actor("user", message.user_id),
        props={
            "kind": "prefix",
            "source": "prefix",
            "outcome": "failed" if failed else "ran",
            "reason": "failed" if failed else None,
            "duration_ms": int((time.monotonic() - started) * 1000),
        },
    )


async def message_edited(work: GuildWork, context: MessageEdited) -> None:
    """Run every edit hook on an edited message."""
    for key, hook in edit_hooks():
        await work.run(key, hook(context))


async def guild_joined(work: GuildWork, context: GuildJoined) -> None:
    """Run every hook of a server that added Keiko."""
    for key, hook in guild_join_hooks():
        await work.run(key, hook(context))


async def reaction_changed(work: GuildWork, context: ReactionChanged) -> None:
    """Run every reaction hook on a reaction added to or taken from a message."""
    for key, hook in reaction_hooks():
        await work.run(key, hook(context))


async def guild_left(work: GuildWork, context: GuildLeft) -> None:
    """Run every hook of a server that removed Keiko."""
    for key, hook in guild_leave_hooks():
        await work.run(key, hook(context))


def persistent_views() -> tuple[Any, ...]:
    """Every view Keiko keeps listening to after a restart."""
    return tuple(view for _key, hook in view_hooks() for view in hook())


def dynamic_items() -> tuple[type[Any], ...]:
    """Every item Keiko routes by its custom id alone, whatever message it sits on."""
    return tuple(item for _key, hook in dynamic_item_hooks() for item in hook())


def reminder(fired: Reminder) -> bool:
    """Hand a fired reminder to the command owning its title; False when none does."""
    handler = reminder_handlers().get(fired.title)
    if handler is None:
        return False

    running = current_trace()
    if running is None:
        handler(fired)
        return True

    before, running.job = running.job, fired.title
    try:
        handler(fired)
    finally:
        running.job = before
    return True


def webhook(event: WebhookEvent) -> WebhookReply | None:
    """Hand a posted event to the command that registered it; None when none did."""
    handler = webhook_handlers().get(event.name)
    if handler is None:
        return None

    return handler(event)


def schedule_kinds() -> tuple[str, ...]:
    """Every schedule kind a command runs once it is due."""
    return tuple(schedule_handlers())


async def schedules(kind: str, due: Sequence[Mapping[str, Any]]) -> bool:
    """Hand the due schedules of `kind` to the command owning the kind; False when
    none does."""
    handler = schedule_handlers().get(kind)
    if handler is None:
        return False

    await handler(due)
    return True
