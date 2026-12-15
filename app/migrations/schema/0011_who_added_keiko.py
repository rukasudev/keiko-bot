"""The servers a person added Keiko to."""

from app.migrations.helpers import index

STRUCTURE = {
    "guild": {
        "settings": [
            index("state.added_by"),
        ],
    },
}
