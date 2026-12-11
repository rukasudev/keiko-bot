"""Keiko asks Discord only for the gateway events it reads.

`discord.Intents.all()` asked for presences, a privileged intent nothing reads,
and for every event type the code ignores. Guaranteed: presences stay off, what
the code does read (its guilds, their members, messages and their text, and the
reactions members add to a server's messages, which a role menu of reactions
reads since step 52 round 9, and who is in their calls, which XP reads) stays on,
and no code reads a member's presence, so leaving it off costs nothing.
"""

import os
import re

import pytest

from app.bot import gateway_intents

pytestmark = pytest.mark.unit

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
READS_PRESENCE = re.compile(
    r"\.(?:activities|raw_status|desktop_status|mobile_status|web_status|client_status)\b"
    r"|is_on_mobile|on_presence_update|(?<!bot)(?<!events)\.activity\b"
    r"|presences\s*=\s*True"
    r"|(?:member|user|author)\.status\b"
)


def test_presences_are_never_requested():
    assert gateway_intents().presences is False


def test_what_the_code_reads_is_requested():
    intents = gateway_intents()

    assert intents.guilds and intents.members
    assert intents.guild_messages and intents.message_content
    assert intents.guild_reactions
    assert intents.voice_states


def test_events_nobody_listens_to_are_not_requested():
    intents = gateway_intents()

    assert not (intents.typing or intents.dm_reactions)
    assert not (intents.invites or intents.webhooks or intents.integrations)
    assert not (intents.moderation or intents.emojis_and_stickers)
    assert not (intents.guild_scheduled_events or intents.auto_moderation)


def test_nothing_reads_a_members_presence():
    """Only the bot's own activity and status are read, and those need no intent."""
    offenders = []
    for folder, _subfolders, filenames in os.walk(APP):
        for filename in filenames:
            if not filename.endswith(".py"):
                continue
            path = os.path.join(folder, filename)
            with open(path, encoding="utf-8") as handle:
                if READS_PRESENCE.search(handle.read()):
                    offenders.append(os.path.relpath(path, APP))

    assert offenders == []


def test_members_and_messages_are_never_held_in_bulk():
    """A cached member with its user costs about 736 bytes, so the member list of
    every server read at start held about 19 MB for 26 thousand members, and a
    server of a million members would hold about 740 MB. Guaranteed: no server's
    members are downloaded at start, discord.py keeps only the members who join
    while Keiko runs, and no message is cached (edits arrive as raw events). The
    member cache of calls stays off: with it, discord.py kept every member who ever
    joined a call until Keiko restarted, the joined cache being on too. The voice
    states still arrive and leave with each call (about 150 bytes each), and XP
    keeps its own bounded list of who is in a call
    (`keiko_held_entries{structure="levels_calls"}`)."""
    from tests.mocks.discord import keiko_bot

    state = keiko_bot()._connection

    assert state._chunk_guilds is False
    assert state.member_cache_flags.joined is True
    assert state.member_cache_flags.voice is False
    assert state.max_messages is None
    assert list(keiko_bot().cached_messages) == []
