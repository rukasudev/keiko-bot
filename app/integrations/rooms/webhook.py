"""The route the rooms service posts its signed reports to: one room's start, change or
end per request."""

import json
import time

from flask import request

from app import logger
from app.constants import Commands
from app.constants import LogTypes as logconstants
from app.core import dispatch
from app.core.commands import WebhookEvent
from app.integrations.http import first_delivery, give_back, webhooks
from app.integrations.rooms import signed
from app.integrations.rooms.client import SIGNATURE_HEADER, TIMESTAMP_HEADER

EVENTS = ("room.started", "room.updated", "room.ended")


@webhooks.route("/rooms", methods=["POST"])
def rooms_webhook() -> tuple[str, int]:
    """Check the service's signature and clock, take each report once and hand it to
    the command that owns rooms."""
    from app import bot

    secret = bot.rooms.secret
    if not secret:
        logger.warn(
            "rooms report sent back — the bot has no rooms secret",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return "Rooms are not configured", 503

    body = request.get_data()
    if not signed(
        secret,
        request.headers.get(TIMESTAMP_HEADER, ""),
        body,
        request.headers.get(SIGNATURE_HEADER, ""),
        int(time.time()),
        Commands.ROOMS_REPORT_SKEW_SECONDS,
    ):
        logger.warn(
            "rooms report refused — missing or wrong signature, or its clock is off",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return "Invalid signature", 403

    report = _report(body)
    if report is None:
        logger.warn(
            "rooms report refused — not an object with its event and room",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return "Malformed report", 400

    event, room = str(report["event"]), str(report["room"])
    if event not in EVENTS:
        logger.info(
            f"rooms {event} ignored. No action taken.",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        return "Webhook processed", 200

    claim = Commands.REDIS_ROOMS_REPORT_CLAIM.format(
        room=room, event=event, at=report.get("at", "")
    )
    named = f"rooms report of {room}"
    if not first_delivery(claim, Commands.ROOMS_REPORT_CLAIM_SECONDS, named):
        logger.info(
            f"rooms {event} of {room} was already handled. No action taken.",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        return "Already handled", 200

    try:
        reply = dispatch.webhook(WebhookEvent(f"rooms.{event}", room, report))
    except Exception:
        give_back(claim, named)
        raise
    if reply is None:
        return "Webhook processed", 200

    if reply.status >= 500:
        give_back(claim, named)
    return reply.body, reply.status


def _report(body: bytes) -> dict | None:
    try:
        report = json.loads(body)
    except ValueError:
        return None

    if (
        not isinstance(report, dict)
        or not report.get("event")
        or not report.get("room")
    ):
        return None
    return report
