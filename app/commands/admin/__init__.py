"""/admin, its two menus and the operator's daily and weekly reports, declared once."""

from app.commands.admin.cog import Admin
from app.commands.admin.digest import DailyReport, WeeklyDigest
from app.commands.admin.log import (
    Log,
    inspect_server,
    open_hub,
    server_day,
    turn_day,
)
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
        "previous_day_page": MessageActionHandler(
            turn_day,
            label="Previous",
            look=lambda: look("records", "pages", "previous_page"),
            a_run=False,
        ),
        "next_day_page": MessageActionHandler(
            turn_day,
            label="Next",
            look=lambda: look("records", "pages", "next_page"),
            a_run=False,
        ),
        "open_hub": MessageActionHandler(
            open_hub,
            label="Open /admin",
            look=lambda: look("admin", "log_cards", "open_hub"),
        ),
    },
)
