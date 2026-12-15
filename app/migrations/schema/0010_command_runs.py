"""One document per run of any command, kept for good: a server's runs newest first,
and every server's runs of a day."""

from app.migrations.helpers import index

STRUCTURE = {
    "events": {
        "commands": [
            index("guild_id", "-ts"),
            index("ts"),
        ],
    },
}
