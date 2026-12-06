"""/report, declared once."""

from app.commands.report.cog import Report
from app.commands.report.service import open_report, report_buttons
from app.core.commands import Command, Hooks, MessageActionHandler

COMMAND = Command(
    key="report",
    cogs=(Report,),
    hooks=Hooks(dynamic_items=report_buttons),
    actions={"report_problem": MessageActionHandler(open_report)},
    about_keiko=True,
)
