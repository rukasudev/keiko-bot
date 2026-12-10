"""Let Keiko's status rotate, as no operator has pinned one yet."""

from app.migrations.helpers import begin

ROTATES = "options.presence.rotates"


def up(db):
    """Write the rotation on Keiko's document while it has no choice yet."""
    with begin(db) as tx:
        written = tx.keiko.settings.update_one(
            {"_id": "keiko", ROTATES: {"$exists": False}}, {"$set": {ROTATES: True}}
        )
        tx.count("presence_rotates", written.modified_count)
