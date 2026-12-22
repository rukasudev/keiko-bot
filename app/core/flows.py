"""Which flow an interaction belongs to: a command and everything pressed afterwards on
the messages it produced, named by the interaction that began it and found from what
Discord writes on a message of the interaction it answered."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import discord

from app.constants import LogChannels

_FLOWS: OrderedDict[int, int] = OrderedDict()
"""The flow of each interaction and message seen lately, by its id."""


def flow_of(interaction: Any) -> str | None:
    """The flow `interaction` goes on with, or the one it begins, its message kept in it
    for the next press; None for one that Discord gave no id."""
    try:
        own = interaction.id
        if not isinstance(own, int):
            return None

        flow = _FLOWS.get(own) or _continued(interaction.message, own) or own
        _keep(flow, own, getattr(interaction.message, "id", None))
    except Exception:
        return None
    return str(flow)


def posted(interaction: Any, message: Any) -> None:
    """Keep in the flow of `interaction` a message Keiko sent to a channel while
    answering it, which says nothing of the interaction."""
    flow = flow_of(interaction)
    if flow is not None:
        _keep(int(flow), message.id)


def began(flow_id: str) -> datetime:
    """When a flow began: the moment its id holds."""
    return discord.utils.snowflake_time(int(flow_id))


def ends(flow_id: str) -> datetime:
    """When a flow takes no more actions."""
    return began(flow_id) + timedelta(hours=LogChannels.FLOW_HOURS)


def held() -> int:
    """How many interactions and messages are remembered with their flow."""
    return len(_FLOWS)


def reset() -> None:
    """Forget every flow, as a process that starts."""
    _FLOWS.clear()


def _continued(message: Any, own: int) -> int | None:
    if message is None:
        return None

    known = (_FLOWS.get(origin) for origin in _origins(message))
    flow = next((found for found in known if found), None) or _command_of(message)
    if flow is None or discord.utils.snowflake_time(own) >= ends(str(flow)):
        return None
    return flow


def _origins(message: Any) -> Iterator[int]:
    yield message.id
    for told in _told(message):
        for name in ("id", "interacted_message_id", "original_response_message_id"):
            origin = getattr(told, name, None)
            if isinstance(origin, int):
                yield origin


def _told(message: Any) -> list[Any]:
    told = getattr(message, "interaction_metadata", None)
    opener = getattr(told, "modal_interaction", None)
    return [one for one in (told, opener) if one is not None]


def _command_of(message: Any) -> int | None:
    command = discord.InteractionType.application_command
    return next((told.id for told in _told(message) if told.type == command), None)


def _keep(flow: int, *origins: Any) -> None:
    for origin in origins:
        if isinstance(origin, int):
            _FLOWS[origin] = flow
            _FLOWS.move_to_end(origin)
    while len(_FLOWS) > LogChannels.FLOW_LINKS_HELD:
        _FLOWS.popitem(last=False)
