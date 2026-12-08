"""Block words: the words a server's AutoMod blocks, in one rule Keiko keeps,
declared once."""

from app.commands.block_words.service import FEATURE
from app.core.commands import Command

COMMAND = Command(
    key="block_words",
    feature=FEATURE,
    category="moderations",
    on_setup=True,
    emoji="🔇",
    server_permissions=("manage_guild",),
)
