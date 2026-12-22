"""Birthdays: the server's reminders and each member's own date, declared once."""

from app.commands.birthdays.celebration import celebrate_on_reminder
from app.commands.birthdays.cog import Birthday
from app.commands.birthdays.service import FEATURE, disable_birthdays
from app.constants import Commands, FeaturePermissions
from app.core.commands import Command, Hooks

COMMAND = Command(
    key="reminders_birthday",
    cogs=(Birthday,),
    feature=FEATURE,
    hooks=Hooks(guild_forgotten=disable_birthdays),
    category="notifications",
    on_setup=True,
    emoji="🎂",
    channel_permissions=FeaturePermissions.SENDS_TO_A_CHANNEL,
    reminders={Commands.REMINDER_API_TITLE_BIRTHDAY: celebrate_on_reminder},
    jobs={Commands.REMINDER_API_TITLE_BIRTHDAY: "Birthday notices"},
)
