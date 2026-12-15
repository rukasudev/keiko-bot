"""XP and levels: XP for chatting and for calls, the levels it reaches, the roles by
XP and the announcement of who levels up, declared once."""

from app.commands.levels.cog import LevelsFlush
from app.commands.levels.members import (
    LevelsMembers,
    member_buttons,
    preview_digest,
    preview_level_up,
    preview_podium,
    send_due_digests,
)
from app.commands.levels.service import (
    FEATURE,
    earn_from_message,
    earn_from_voice,
    forget_member,
    leave_server,
)
from app.core.commands import Command, Hooks

COMMAND = Command(
    key="levels",
    cogs=(LevelsFlush, LevelsMembers),
    feature=FEATURE,
    category="community",
    on_setup=True,
    emoji="⭐",
    hooks=Hooks(
        message_sent=earn_from_message,
        member_left=forget_member,
        voice_changed=earn_from_voice,
        guild_left=leave_server,
        dynamic_items=member_buttons,
    ),
    schedules={"levels_digest": send_due_digests},
    jobs={"levels_digest": "XP digest"},
    previews={
        "level_up": preview_level_up,
        "digest": preview_digest,
        "podium": preview_podium,
    },
)
