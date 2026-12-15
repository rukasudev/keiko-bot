"""/admin, its two menus and the operator's daily and weekly reports, declared once."""

from app.commands.admin.cog import Admin
from app.commands.admin.digest import DailyReport, WeeklyDigest
from app.commands.admin.log import Log, inspect_server, open_hub, server_day
from app.core.commands import Command, MessageActionHandler
from app.core.design import look

COMMAND = Command(
    key="admin",
    cogs=(Admin, Log, WeeklyDigest, DailyReport),
    lazy=True,
    actions={
        "inspect_server": MessageActionHandler(
            inspect_server,
            label="Inspect",
            look=lambda: look("admin", "log_cards", "inspect"),
        ),
        "server_day": MessageActionHandler(
            server_day,
            control="Server select under the day card",
            run_line="Picked a server under the day card",
        ),
        "open_hub": MessageActionHandler(
            open_hub,
            label="Open /admin",
            look=lambda: look("admin", "log_cards", "open_hub"),
        ),
    },
)
