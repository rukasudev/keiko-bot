from collections.abc import Callable
from datetime import datetime, time
from typing import Any

from app import bot, logger
from app.constants import LogTypes as logconstants
from app.core.calendar import parse_mm_dd
from app.core.dates import next_mm_dd_occurrence, zone_or_utc

REFUSAL_PREVIEW = 300


def mm_dd_yearly_rrule(mm_dd: str) -> str:
    month, day = parse_mm_dd(mm_dd)
    if month == 2 and day == 29:
        return "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=28,29;BYSETPOS=-1"
    return f"FREQ=YEARLY;BYMONTH={month};BYMONTHDAY={day}"


def next_mm_dd_occurrence_for_timezone(
    mm_dd: str,
    timezone_name: str | None = None,
    notification_time: str | None = None,
) -> datetime:
    zone = zone_or_utc(timezone_name)
    today = datetime.now(zone).date()
    occurrence = next_mm_dd_occurrence(mm_dd, today).date()
    return datetime.combine(
        occurrence, _parse_notification_time(notification_time), tzinfo=zone
    )


def _parse_notification_time(notification_time: str | None) -> time:
    if not notification_time:
        return time(12, 0)

    hour, minute = [int(part) for part in str(notification_time).split(":", 1)]
    return time(hour, minute)


def clock(notification_time: str | None) -> str | None:
    """`time_tz` as the API documents it, or None to let the API pick its default."""
    if not notification_time:
        return None

    parsed = _parse_notification_time(notification_time)
    return f"{parsed.hour:02d}:{parsed.minute:02d}"


def describe_response(response: Any) -> str:
    """What the API said, short enough to live on one log line."""
    text = str(response)
    return text[:REFUSAL_PREVIEW] if text else "empty response"


def create_reminder(
    title: str,
    mm_dd: str,
    notes: str = "",
    timezone_name: str | None = None,
    notification_time: str | None = None,
) -> str | None:
    """The reminder id, or None with the reason on the log."""
    if bot.config.is_dev():
        return None

    occurrence = next_mm_dd_occurrence_for_timezone(
        mm_dd, timezone_name, notification_time
    )

    try:
        response = bot.reminder.create_reminder(
            {
                "title": title,
                "date_tz": occurrence.date(),
                "time_tz": clock(notification_time),
                "rrule": mm_dd_yearly_rrule(mm_dd),
                "timezone": timezone_name or "UTC",
                "notes": notes or mm_dd,
            }
        )
    except Exception as error:
        logger.error(
            f"Failed to create reminder title={title} date={mm_dd}: "
            f"{type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
        )
        return None

    reminder_id = response.get("id") if isinstance(response, dict) else None
    if not reminder_id:
        logger.error(
            f"Failed to create reminder title={title} date={mm_dd}: "
            f"{describe_response(response)}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
        )
        return None
    return str(reminder_id)


def update_reminder(
    reminder_id: str | None,
    mm_dd: str,
    timezone_name: str | None = None,
    notification_time: str | None = None,
) -> None:
    """Move a reminder to its new zone and hour, logging a refusal of the API."""
    if not reminder_id or bot.config.is_dev():
        return

    try:
        occurrence = next_mm_dd_occurrence_for_timezone(
            mm_dd, timezone_name, notification_time
        )
        bot.reminder.update_reminder(
            reminder_id,
            occurrence.date(),
            rrule=mm_dd_yearly_rrule(mm_dd),
            timezone=timezone_name or "UTC",
            time_tz=clock(notification_time),
        )
    except Exception as error:
        logger.warn(
            f"Failed to update reminder {reminder_id}: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return False
    return True


def delete_reminder(reminder_id: str | None) -> None:
    if not reminder_id or bot.config.is_dev():
        return

    try:
        bot.reminder.delete_reminder(reminder_id)
    except Exception as error:
        logger.warn(
            f"Failed to delete reminder {reminder_id}: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


def cleanup_reminder_if_unused(
    reminder_id: str | None,
    count_remaining: Callable[[], int],
) -> None:
    if not reminder_id or count_remaining() > 0:
        return

    delete_reminder(reminder_id)
