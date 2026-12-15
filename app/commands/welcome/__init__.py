"""Welcome messages: the card a new member gets, declared once."""

from app.commands.welcome.service import FEATURE, greet, preview_welcome
from app.constants import FeaturePermissions
from app.core.commands import Command, Hooks

COMMAND = Command(
    key="welcome_messages",
    feature=FEATURE,
    category="moderations",
    on_setup=True,
    emoji="🎉",
    channel_permissions=(*FeaturePermissions.SENDS_TO_A_CHANNEL, "attach_files"),
    hooks=Hooks(member_joined=greet),
    previews={"welcome": preview_welcome},
)
