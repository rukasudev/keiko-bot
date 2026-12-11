"""Keiko's own presence, changed one part at a time by /config update: pinning an
activity or a description shows the saved presence with that part changed and pauses
the rotation of Keiko's status, and /config update rotation resumes it or pauses it on
the saved status, as a restart shows it."""

from collections.abc import Mapping
from typing import Any

import discord
from discord.app_commands import Choice

from app.constants import DBConfigs as constants
from app.core import analytics, presence
from app.data import data


async def update_activity(bot: discord.Client, activity: Choice[int]) -> Any:
    """Pin the saved presence with `activity`, show it and save it."""
    return await _pin(bot, {constants.KEIKO_ACTIVITY: activity.value})


async def update_description(bot: discord.Client, description: str) -> Any:
    """Pin the saved presence with `description`, show it and save it."""
    return await _pin(bot, {constants.KEIKO_DESCRIPTION: description})


async def update_status(bot: discord.Client, status: Choice[str]) -> Any:
    """Show `status` beside the activity that runs now, and save it."""
    bot.status = discord.Status(status.value)
    running = bot.activity
    shown = (
        presence.activity_of(running.type, running.name)
        if running is not None
        else presence.activity_of(discord.ActivityType.playing, None)
    )
    await presence.show(bot, shown)

    return await _save_presence({constants.KEIKO_STATUS: status.value})


async def update_rotation(bot: discord.Client, rotate: bool) -> Any:
    """Let Keiko's status rotate again from its next turn, or pause it on the saved
    status, shown at once, as a restart shows it; and save the choice."""
    if not rotate:
        return await _pin(bot, {})

    return await _save_presence({constants.KEIKO_ROTATES: True})


async def _pin(bot: discord.Client, changed: Mapping[str, Any]) -> Any:
    settings = await data().keiko_settings.find_keiko_settings()
    pinned = {**settings[constants.KEIKO_PRESENCE], **changed}
    kind = pinned[constants.KEIKO_ACTIVITY]
    await presence.show(
        bot, presence.activity_of(kind, pinned[constants.KEIKO_DESCRIPTION])
    )

    return await _save_presence({**changed, constants.KEIKO_ROTATES: False})


async def _save_presence(fields: Mapping[str, Any]) -> Any:
    saved = await data().keiko_settings.update_presence(fields)
    presence.forget_rotates()
    analytics.record(
        "keiko.settings_changed",
        props={"group": "presence", "changed_keys": sorted(fields)},
    )
    return saved
