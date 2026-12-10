"""Take the invite choice off every server, a setting Keiko no longer offers."""

from app.migrations.helpers import begin

INVITE = "options.invite"


def up(db):
    """Unset the invite choice on every server that has one."""
    with begin(db) as tx:
        taken = tx.guild.settings.update_many(
            {INVITE: {"$exists": True}}, {"$unset": {INVITE: ""}}
        )
        tx.count("servers_without_invite", taken.modified_count)
