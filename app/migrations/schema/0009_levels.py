"""Each member's XP in a server: the ranking by XP, the rankings of the week and of
the month under way, who leveled up on a day, the highest level first, and a
member's XP gone a year after their last write."""

from app.migrations.helpers import index, ttl

STRUCTURE = {
    "guild": {
        "levels": [
            index("guild_id", "-xp", "user_id"),
            index("guild_id", "week.key", "-week.xp", "user_id"),
            index("guild_id", "month.key", "-month.xp", "user_id"),
            index("guild_id", "leveled_on", "-level"),
            ttl("updated_at", days=365),
        ],
    },
}
