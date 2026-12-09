"""/moderations clear: the channel's messages a moderator picks, counted and then
deleted, declared once."""

from app.commands.clear_messages.cog import ClearMessages
from app.core.commands import Command

COMMAND = Command(
    key="clear_messages",
    cogs=(ClearMessages,),
    group="moderations",
)
