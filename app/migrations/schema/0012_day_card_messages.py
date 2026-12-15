"""A day card's message, kept in guild.messages and forgotten after 90 days."""

from app.migrations.helpers import ttl

STRUCTURE = {
    "guild": {
        "messages": [
            ttl("expires_at"),
        ],
    },
}
