"""/tela: screen-share rooms a member in a call sets up and starts, their invite in the
channel, their owner's controls and the rooms service's reports, declared once."""

from app.commands.screen_share.cog import ScreenShare
from app.commands.screen_share.service import (
    answer_ask,
    ask_to_end,
    ask_to_watch,
    copy_room_link,
    enter_room,
    open_settings,
    reset_room_time,
    room_reported,
    show_history,
)
from app.core.commands import Command, MessageActionHandler

COMMAND = Command(
    key="screen_share",
    cogs=(ScreenShare,),
    webhooks={
        "rooms.room.started": room_reported,
        "rooms.room.updated": room_reported,
        "rooms.room.ended": room_reported,
    },
    actions={
        "room_copy": MessageActionHandler(copy_room_link, label="Copy link"),
        "room_enter": MessageActionHandler(enter_room, label="Join"),
        "room_ask": MessageActionHandler(ask_to_watch, label="Ask to watch"),
        "room_answer": MessageActionHandler(
            answer_ask,
            control="Approve or Decline on an ask to watch",
            run_line="Answered an ask to watch",
        ),
        "room_settings": MessageActionHandler(open_settings, label="Edit the settings"),
        "room_history": MessageActionHandler(show_history, label="My rooms"),
        "room_reset": MessageActionHandler(reset_room_time, label="Reset room time"),
        "room_end": MessageActionHandler(ask_to_end, label="End room"),
    },
)
