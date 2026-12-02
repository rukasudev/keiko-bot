"""Give every auto roles document saved before the choice of stacking the roles by
time that choice, off, so each member keeps only the highest time role as before."""

from app.migrations.helpers import begin

COG = "default_roles"
KEY = "options.role_ladder_accumulate"
ONLY_THE_HIGHEST = {"style": "boolean", "values": False}


def up(db):
    """Write the choice once; a document that holds one keeps it."""
    with begin(db) as tx:
        written = tx.guild.cogs.update_many(
            {"cog": COG, KEY: {"$exists": False}}, {"$set": {KEY: ONLY_THE_HIGHEST}}
        )
        tx.count("choices_added", written.modified_count)
