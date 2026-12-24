"""The screen-share rooms each member opened in a server: a member's rooms by their
opening, newest first, for the open ones, the day's time and the history, and a
room forgotten 90 days after it opened."""

from app.migrations.helpers import index, ttl

STRUCTURE = {
    "guild": {
        "rooms": [
            index("guild_id", "owner_id", "-opened_at"),
            ttl("opened_at", days=90),
        ],
    },
}
