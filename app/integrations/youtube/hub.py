"""YouTube's WebSub hub, followed for every command that follows a YouTube channel:
the channel behind a handle found, a channel subscribed when the first server follows
it, one renewal kept per channel, every followed channel subscribed again at start,
the last one let go unsubscribed."""

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from http import HTTPStatus
from typing import Any

import discord
from requests import RequestException

from app import bot, logger
from app.constants import Commands as constants
from app.constants import LogTypes as logconstants
from app.core import analytics
from app.core.commands import Reminder
from app.core.threads import to_thread
from app.core.trace import as_utc
from app.data import data, wait
from app.data.collection import Document
from app.data.keiko import schedules
from app.exceptions import ErrorContext
from app.forms.features.subscriptions import (
    Account,
    platform_announcers,
    platform_followed,
    platform_followers,
    platform_kinds,
)
from app.integrations import failure_reason, followed_account
from app.integrations.reminders.client import REMINDER_TIMEZONE, reminder_time


class HubOutcome(Enum):
    """How asking YouTube's hub about one youtuber went."""

    DONE = "done"
    NO_SECRET = "no hub secret"
    NO_CHANNEL = "no channel"
    REFUSED = "refused"
    TRY_LATER = "try later"


@dataclass(frozen=True)
class HubAnswer:
    """The outcome of one request to the hub, in words a log line can carry."""

    outcome: HubOutcome
    detail: str
    status: int | None = None
    channel_id: str | None = None


def ask_the_hub(youtuber: str, mode: str) -> HubAnswer:
    """Find a youtuber's channel and send the hub one (un)subscribe; a failed request is
    an answer too."""
    try:
        channel_id = bot.youtube.get_channel_id_from_username(youtuber)
    except RequestException as error:
        return HubAnswer(HubOutcome.TRY_LATER, f"{type(error).__name__}: {error}")

    if not channel_id:
        return HubAnswer(HubOutcome.NO_CHANNEL, "YouTube has no channel by that name")

    wait(remember_channel(youtuber, channel_id))
    return send_to_hub(channel_id, mode)


async def remember_channel(youtuber: str, channel_id: str) -> None:
    """Keep the channel id a followed youtuber has, so a hub callback that names only
    the channel is told by the name servers follow."""
    await data().keiko_subscriptions.update_subscription_state(
        "youtube", youtuber, {"channel_id": channel_id}
    )


def send_to_hub(channel_id: str, mode: str) -> HubAnswer:
    """Send the hub one subscribe or unsubscribe and read its answer, never raising."""
    send = (
        bot.youtube.subscribe_to_new_video_event
        if mode == "subscribe"
        else bot.youtube.unsubscribe_from_new_video_event
    )

    try:
        response = send(channel_id)
    except RequestException as error:
        return HubAnswer(
            HubOutcome.TRY_LATER,
            f"{type(error).__name__}: {error}",
            channel_id=channel_id,
        )

    if response is None:
        return HubAnswer(
            HubOutcome.NO_SECRET, "no hub secret is configured", channel_id=channel_id
        )

    status = response.status_code
    detail = f"the hub answered {status}"
    if 200 <= status < 300:
        return HubAnswer(HubOutcome.DONE, detail, status, channel_id)

    if (
        status >= HTTPStatus.INTERNAL_SERVER_ERROR
        or status == HTTPStatus.TOO_MANY_REQUESTS
    ):
        return HubAnswer(HubOutcome.TRY_LATER, detail, status, channel_id)
    return HubAnswer(HubOutcome.REFUSED, detail, status, channel_id)


@dataclass(frozen=True)
class Renewal:
    """One youtuber's hub renewal, as Keiko keeps it in its schedules."""

    youtuber: str
    reminder_id: str
    created_at: datetime | None = None
    expires_at: datetime | None = None


_RENEWALS = asyncio.Lock()


def youtube_renewal_id(handle: str) -> str:
    """The schedule of one youtuber's hub renewal."""
    return schedules.schedule_id("youtube_renewal", handle)


async def find_reminder_by_value(youtuber: str) -> Renewal | None:
    """The youtuber's renewal, or None."""
    return _renewal(
        await data().keiko_schedules.find_schedule(youtube_renewal_id(youtuber))
    )


async def find_reminder_by_id(reminder_id: Any) -> Renewal | None:
    """A renewal reminder Keiko created, found by the id the reminders API gave it."""
    schedule = await data().keiko_schedules.find_schedule_by_reminder(reminder_id)
    if not schedule or schedule.get("kind") != "youtube_renewal":
        return None
    return _renewal(schedule)


async def insert_renewal_reminder(
    reminder_id: Any, youtuber: str, due_at: datetime | None = None
) -> None:
    """Schedule a youtuber's renewal reminder, kept until nothing renews it a while."""
    await data().keiko_schedules.upsert_schedule(
        youtube_renewal_id(youtuber),
        "youtube_renewal",
        reminder_id,
        due_at=due_at,
        expires_at=_kept_until(datetime.now(timezone.utc)),
    )


async def delete_reminder_by_id(reminder_id: Any) -> None:
    """Forget the schedule of the renewal the reminders API knows as `reminder_id`."""
    renewal = await find_reminder_by_id(reminder_id)
    if renewal:
        await data().keiko_schedules.delete_schedule(
            youtube_renewal_id(renewal.youtuber)
        )


def _renewal(schedule: Document | None) -> Renewal | None:
    if not schedule:
        return None

    (youtuber,) = schedules.schedule_subject(schedule)
    return Renewal(
        youtuber=youtuber,
        reminder_id=str(schedule.get("reminder_id")),
        created_at=schedule.get("created_at"),
        expires_at=schedule.get("expires_at"),
    )


def _kept_until(renewed_at: datetime) -> datetime:
    return renewed_at + timedelta(seconds=constants.YOUTUBE_RENEWAL_ROW_SECONDS)


async def find_channel(handle: str) -> Account:
    """The YouTube channel behind a handle, its picture and page, in one
    request."""
    channel = await to_thread(bot.youtube.get_channel_by_handle, handle) or {}
    found = channel.get("id")
    if not found:
        return Account(found, "")

    snippet = channel.get("snippet") or {}
    named = str(snippet.get("customUrl") or f"@{handle.lstrip('@')}")
    return Account(
        found,
        _channel_picture(snippet),
        f"https://www.youtube.com/{named}",
    )


def _channel_picture(snippet: Mapping[str, Any]) -> str:
    thumbnails = snippet.get("thumbnails") or {}
    picture = thumbnails.get("medium") or thumbnails.get("default") or {}
    return str(picture.get("url") or "")


async def channel_with_latest_upload(
    handle: str,
) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    """The channel behind a handle, with its snippet, and the snippet of its newest
    upload, as a preview draws them; raises when YouTube does not answer."""
    channel = await to_thread(bot.youtube.get_channel_by_handle, handle)
    uploads = ((channel or {}).get("contentDetails") or {}).get(
        "relatedPlaylists"
    ) or {}
    latest = (
        await to_thread(bot.youtube.get_latest_upload, uploads["uploads"])
        if uploads.get("uploads")
        else None
    )
    return channel, latest


async def follow_channel(
    youtuber: str, kind: str, interaction: discord.Interaction | None = None
) -> None:
    """Subscribe on the hub a channel a server starts following for its `kind` of
    notice, with its one renewal, unless a YouTube command already announces it; only a
    failed lookup raises."""
    async with _RENEWALS:
        subscribed = await platform_announcers("youtube", youtuber) > 0 and bool(
            await find_reminder_by_value(youtuber)
        )

    if subscribed:
        logger.info(
            f"Youtuber **{youtuber}** already subscribed",
            interaction=interaction,
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        return

    channel_id = await to_thread(bot.youtube.get_channel_id_from_username, youtuber)
    if channel_id:
        await remember_channel(youtuber, channel_id)
    answer = (
        await to_thread(send_to_hub, channel_id, "subscribe")
        if channel_id
        else HubAnswer(HubOutcome.NO_CHANNEL, "YouTube has no channel by that name")
    )
    _record_answer(answer, "subscribe", [kind])

    if answer.outcome is HubOutcome.TRY_LATER:
        logger.warn(
            f"Youtuber **{youtuber}** not subscribed yet — {answer.detail}; "
            "its renewal tries again within the hour",
            interaction=interaction,
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
    elif answer.outcome in (HubOutcome.REFUSED, HubOutcome.NO_CHANNEL):
        logger.error(
            f"Youtuber **{youtuber}** not subscribed — {answer.detail}",
            interaction=interaction,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            context=ErrorContext(
                flow="youtube_subscribe",
                extra={"youtuber": youtuber, "status": answer.status},
            ),
        )
    elif answer.outcome is HubOutcome.DONE:
        logger.info(
            f"Youtuber **{youtuber}** subscribed — {answer.detail}",
            interaction=interaction,
            log_type=logconstants.COMMAND_INFO_TYPE,
        )

    await ensure_renewal(youtuber, answer, interaction)


async def ensure_renewal(
    youtuber: str, answer: HubAnswer, interaction: discord.Interaction | None = None
) -> None:
    """Schedule a youtuber's renewal unless it has one, within the hour when the hub
    could not take the subscription now."""
    delay = (
        constants.YOUTUBE_RENEWAL_RETRY_SECONDS
        if answer.outcome is HubOutcome.TRY_LATER
        else constants.YOUTUBE_RENEWAL_INTERVAL_SECONDS
    )
    renewal = reminder_time(timedelta(seconds=delay))

    async with _RENEWALS:
        if await find_reminder_by_value(youtuber):
            return

        try:
            reminder = await to_thread(
                bot.reminder.create_reminder,
                {
                    "title": constants.YOUTUBE_RENEWAL_REMINDER_TITLE,
                    "notes": youtuber,
                    "date_tz": renewal.date(),
                    "time_tz": f"{renewal:%H:%M}",
                },
            )
            reminder_id = reminder.get("id") if isinstance(reminder, dict) else None
        except Exception as error:
            reminder_id = None
            logger.error(
                f"Failed to create renewal reminder for youtuber {youtuber}: "
                f"{type(error).__name__}: {error}",
                interaction=interaction,
                log_type=logconstants.COMMAND_ERROR_TYPE,
            )

        if not reminder_id:
            logger.warn(
                f"Youtuber {youtuber} subscribed without a renewal reminder",
                interaction=interaction,
                log_type=logconstants.COMMAND_WARN_TYPE,
            )
            return

        await insert_renewal_reminder(
            reminder_id, youtuber, renewal.astimezone(timezone.utc)
        )

    logger.info(
        f"renewal of **{youtuber}** scheduled for "
        f"{renewal:%Y-%m-%d %H:%M} ({REMINDER_TIMEZONE})",
        interaction=interaction,
        log_type=logconstants.COMMAND_INFO_TYPE,
    )


async def drop_unfollowed_renewal(renewal: Renewal) -> bool:
    """Forget a renewal no server Keiko is in follows under the subscribe's lock, then
    delete its reminder outside it."""
    async with _RENEWALS:
        if await platform_followers("youtube", renewal.youtuber):
            return False

        await delete_reminder_by_id(renewal.reminder_id)

    await to_thread(bot.reminder.delete_reminder, renewal.reminder_id)
    return True


async def record_hub_confirmation(youtuber: str, moment: datetime) -> None:
    """Record that the hub took the youtuber's subscription at `moment`, keeping its
    renewal a while after."""
    await data().keiko_subscriptions.update_subscription_state(
        "youtube", youtuber, {"hub_confirmed_at": moment, "lapse_reported_at": None}
    )
    await data().keiko_schedules.extend_schedule_expiry(
        youtube_renewal_id(youtuber), _kept_until(moment)
    )


async def resubscribe_followed_channels() -> int:
    """Subscribe every followed channel again, giving one without a renewal its renewal;
    how many the hub took."""
    if bot.config.is_dev():
        return 0

    if not bot.config.YOUTUBE_HUB_SECRET:
        logger.warn(
            "youtube subscriptions not renewed — no hub secret is configured",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return 0

    youtubers = await platform_followed("youtube")
    renewed = 0

    for youtuber in youtubers:
        try:
            answer = await to_thread(ask_the_hub, youtuber, "subscribe")
        except Exception as error:
            answer = HubAnswer(HubOutcome.TRY_LATER, f"{type(error).__name__}: {error}")

        try:
            await ensure_renewal(youtuber, answer)
        except Exception as error:
            logger.warn(
                f"youtuber **{youtuber}** still has no renewal "
                f"— {type(error).__name__}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

        kinds = await platform_kinds("youtube", youtuber)
        _record_answer(answer, "subscribe", kinds, renewing=True)
        if answer.outcome is HubOutcome.DONE:
            await record_hub_confirmation(
                youtuber, reminder_time().astimezone(timezone.utc)
            )
            renewed += 1
            continue
        logger.warn(
            f"youtuber **{youtuber}** not subscribed again — {answer.detail}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )

    logger.info(
        f"youtube subscriptions renewed — {renewed} of {len(youtubers)}",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )
    return renewed


async def unfollow_channel(
    youtuber: str, kind: str, interaction: discord.Interaction | None = None
) -> None:
    """Unsubscribe from the hub a channel no other server follows on any YouTube
    command, the last one following it for its `kind` of notice; the renewal ends on
    its own."""
    followers = await platform_followers("youtube", youtuber)

    if followers > 1:
        logger.warn(
            f"Youtuber **{youtuber}** is still followed by another server "
            "and stays subscribed",
            interaction=interaction,
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return

    answer = await to_thread(ask_the_hub, youtuber, "unsubscribe")
    _record_answer(answer, "unsubscribe", [kind])

    if answer.outcome in (HubOutcome.REFUSED, HubOutcome.TRY_LATER):
        logger.error(
            f"Youtuber **{youtuber}** not unsubscribed from the hub — {answer.detail}; "
            "the subscription ends with its lease once its renewal "
            "finds no server following",
            interaction=interaction,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            context=ErrorContext(
                flow="youtube_unsubscribe",
                extra={"youtuber": youtuber, "status": answer.status},
            ),
        )
    elif answer.outcome is HubOutcome.DONE:
        logger.info(
            f"Youtuber **{youtuber}** unsubscribed — {answer.detail}",
            interaction=interaction,
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
    else:
        logger.info(
            f"Youtuber **{youtuber}** had nothing to unsubscribe — {answer.detail}",
            interaction=interaction,
            log_type=logconstants.COMMAND_INFO_TYPE,
        )


async def renewals() -> Mapping[str, str]:
    """The youtuber of every renewal reminder Keiko keeps, by reminder id."""
    return {
        schedule["reminder_id"]: schedules.schedule_subject(schedule)[0]
        for schedule in await data().keiko_schedules.find_schedules_by_kind(
            "youtube_renewal"
        )
    }


async def forget_renewal(reminder_id: str) -> None:
    """Delete a renewal reminder on the reminders API, then its schedule."""
    await to_thread(bot.reminder.delete_reminder, reminder_id)
    await delete_reminder_by_id(reminder_id)


def renew_on_reminder(fired: Reminder) -> None:
    """Renew the hub subscription a renewal reminder fired for."""
    renew_youtube_subscription(fired.id)


def renew_youtube_subscription(reminder_id: Any) -> None:
    """Subscribe the youtuber of a renewal reminder again and move the reminder to the
    next renewal, or to a retry when the hub asks to try later."""
    renewal = wait(find_reminder_by_id(reminder_id))

    if not renewal:
        logger.warn(
            f"youtube reminder {reminder_id} — not one of **Keiko**'s, ignored",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return

    youtuber = renewal.youtuber

    if wait(drop_unfollowed_renewal(renewal)):
        logger.info(
            f"renewal of **{youtuber}** dropped — no server follows them any more",
            log_type=logconstants.COMMAND_INFO_TYPE,
        )
        return

    logger.info(
        f"renewing subscription — **{youtuber}**",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )
    answer = ask_the_hub(youtuber, "subscribe")
    now = reminder_time()
    kinds = wait(platform_kinds("youtube", youtuber))
    retry = (
        now + timedelta(seconds=constants.YOUTUBE_RENEWAL_RETRY_SECONDS)
        if answer.outcome is HubOutcome.TRY_LATER
        else None
    )
    _record_answer(answer, "subscribe", kinds, renewing=True, retry=retry)

    if retry is not None:
        logger.warn(
            f"renewal of **{youtuber}** failed — {answer.detail}; "
            f"trying again at {retry:%H:%M} ({REMINDER_TIMEZONE})",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        report_a_coming_lapse(renewal, reminder_id, now, answer, kinds)
        bot.reminder.update_reminder(
            renewal.reminder_id, str(retry.date()), time_tz=f"{retry:%H:%M}"
        )
        record_renewal_due(youtuber, retry)
        return

    if answer.outcome is HubOutcome.DONE:
        wait(record_hub_confirmation(youtuber, now.astimezone(timezone.utc)))
    elif answer.outcome in (HubOutcome.NO_CHANNEL, HubOutcome.REFUSED):
        logger.error(
            f"renewal of **{youtuber}** failed — {answer.detail}; "
            "the next renewal tries again",
            log_type=logconstants.COMMAND_ERROR_TYPE,
            context=ErrorContext(
                flow="youtube_renewal",
                extra={
                    "reminder_id": reminder_id,
                    "youtuber": youtuber,
                    "status": answer.status,
                },
            ),
        )

    next_renewal = now + timedelta(seconds=constants.YOUTUBE_RENEWAL_INTERVAL_SECONDS)
    bot.reminder.update_reminder(
        renewal.reminder_id, str(next_renewal.date()), time_tz=f"{next_renewal:%H:%M}"
    )
    record_renewal_due(youtuber, next_renewal)
    logger.info(
        f"renewal scheduled for {next_renewal:%Y-%m-%d %H:%M} ({REMINDER_TIMEZONE})",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )


def record_renewal_due(youtuber: str, moment: datetime) -> None:
    """Keep on the renewal's schedule when its reminder fires next."""
    due_at = moment.astimezone(timezone.utc)
    wait(data().keiko_schedules.set_schedule_due(youtube_renewal_id(youtuber), due_at))


def report_a_coming_lapse(
    renewal: Renewal,
    reminder_id: Any,
    now: datetime,
    answer: HubAnswer,
    kinds: Iterable[str],
) -> None:
    """Tell the error channel once that a renewal failing for days is about to let its
    lease end, and record the subscription as expiring."""
    subscriptions = data().keiko_subscriptions
    youtuber = renewal.youtuber
    hub = wait(subscriptions.subscription_state("youtube", youtuber))
    confirmed = as_utc(hub.get("hub_confirmed_at") or renewal.created_at)
    lease = timedelta(seconds=constants.YOUTUBE_HUB_LEASE_SECONDS)
    lapses_at = (confirmed + lease if confirmed else now).astimezone(timezone.utc)
    margin = timedelta(seconds=constants.YOUTUBE_HUB_LEASE_MARGIN_SECONDS)

    if hub.get("lapse_reported_at") or now < lapses_at - margin:
        return

    logger.error(
        f"renewal of **{youtuber}** keeps failing — its hub subscription lapses at "
        f"{lapses_at:%Y-%m-%d %H:%M} UTC",
        log_type=logconstants.COMMAND_ERROR_TYPE,
        context=ErrorContext(
            flow="youtube_renewal",
            extra={
                "reminder_id": reminder_id,
                "youtuber": youtuber,
                "lease_lapses_at": lapses_at.isoformat(),
            },
        ),
    )
    wait(
        subscriptions.update_subscription_state(
            "youtube", youtuber, {"lapse_reported_at": now.astimezone(timezone.utc)}
        )
    )
    known = replace(answer, channel_id=answer.channel_id or hub.get("channel_id"))
    for kind in kinds:
        analytics.record(
            "subscription.failed",
            props={**_channel_props(known, kind), "reason": "expiring"},
        )


def record_denial(channel_id: str) -> None:
    """Record a subscription the hub refused to verify as failed, once per kind of
    notice its channel is followed for, the youtuber found by the channel id Keiko
    kept when it subscribed; only the hub's own callback, which names a channel,
    calls it."""
    youtuber = followed_account("youtube", "channel_id", channel_id)
    kinds = wait(platform_kinds("youtube", youtuber)) if youtuber else []
    answer = HubAnswer(HubOutcome.REFUSED, "denied", channel_id=channel_id)
    for kind in kinds or [""]:
        analytics.record(
            "subscription.failed",
            props={**_channel_props(answer, kind), "reason": "denied"},
        )


def _record_answer(
    answer: HubAnswer,
    mode: str,
    kinds: Iterable[str],
    renewing: bool = False,
    retry: datetime | None = None,
) -> None:
    for kind in kinds:
        channel = _channel_props(answer, kind)
        if answer.outcome is not HubOutcome.DONE:
            retry_at = retry.astimezone(timezone.utc) if retry is not None else None
            analytics.record(
                "subscription.failed",
                props={
                    **channel,
                    "reason": _failure_reason(answer),
                    "status": answer.status,
                    "retry_at": retry_at.isoformat(timespec="minutes")
                    if retry_at
                    else None,
                },
            )
        elif renewing:
            analytics.record("subscription.renewed", props=channel)
        elif mode == "subscribe":
            analytics.record(
                "subscription.added", props={**channel, "reason": "followed"}
            )
        else:
            analytics.record(
                "subscription.removed", props={**channel, "reason": "unfollowed"}
            )


def _channel_props(answer: HubAnswer, kind: str) -> dict[str, Any]:
    return {
        "platform": "youtube",
        "kind": kind or None,
        "account_id": answer.channel_id,
    }


def _failure_reason(answer: HubAnswer) -> str:
    if answer.outcome is HubOutcome.NO_SECRET:
        return "unconfigured"

    if answer.outcome is HubOutcome.NO_CHANNEL:
        return "not_found"
    return failure_reason(answer.status)
