"""Store the popular websites each block links configuration allows in the code style
its card saves, each read as the website it is (`youtube.com`), where v0.9's panel
left them in the bullet style."""

from app.migrations.helpers import begin

COG = "block_links"
KEY = "options.allowed_links.style"


def up(db):
    """Write the code style on every configuration that keeps the bullet one."""
    with begin(db) as tx:
        restyled = tx.guild.cogs.update_many(
            {"cog": COG, KEY: "bullet"}, {"$set": {KEY: "code"}}
        )
        tx.count("configs_restyled", restyled.modified_count)
