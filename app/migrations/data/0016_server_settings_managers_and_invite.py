"""Give every server its Gerentes do Keiko, none yet, and its invite choice, shown, as
every server had them before the settings existed."""

from app.migrations.helpers import begin

MANAGERS = "options.managers"
INVITE = "options.invite"


def up(db):
    """Write the two settings on every server that has no choice yet."""
    with begin(db) as tx:
        named = tx.guild.settings.update_many(
            {MANAGERS: {"$exists": False}}, {"$set": {MANAGERS: []}}
        )
        tx.count("servers_with_managers", named.modified_count)
        shown = tx.guild.settings.update_many(
            {INVITE: {"$exists": False}}, {"$set": {INVITE: True}}
        )
        tx.count("servers_with_invite", shown.modified_count)
