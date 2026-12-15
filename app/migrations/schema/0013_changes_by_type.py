"""The day's servers joined and left, read from events.changes by their type."""

from app.migrations.helpers import index

STRUCTURE = {
    "events": {
        "changes": [
            index("type", "-ts"),
        ],
    },
}
