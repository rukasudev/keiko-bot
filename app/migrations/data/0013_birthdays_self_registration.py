"""Give each saved birthdays configuration its self sign-up, open as every server
had it, so members keep adding their own birthday with /birthday."""

from app.migrations.helpers import begin

COG = "reminders_birthday"
KEY = "options.self_registration"


def up(db):
    """Open self sign-up on every birthdays configuration that has no choice yet."""
    with begin(db) as tx:
        opened = tx.guild.cogs.update_many(
            {"cog": COG, KEY: {"$exists": False}}, {"$set": {KEY: True}}
        )
        tx.count("configs_opened", opened.modified_count)
