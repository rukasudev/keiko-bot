import asyncio
import random
from dataclasses import replace
from datetime import datetime, time, timedelta, timezone
from typing import Any

from discord.ext import commands, tasks
from pyrage import x25519

from app import logger
from app.bot import DiscordBot, flush_queues
from app.constants import Commands as constants
from app.constants import Dependencies, Observability
from app.constants import LogTypes as logconstants
from app.core import (
    analytics,
    analytics_writer,
    debug_logs,
    dispatch,
    logs_archive,
    presence,
    retention,
    trace,
)
from app.core.threads import to_thread
from app.data import data
from app.integrations import r2

Running = dict[str, "asyncio.Task[None]"]


async def start_due_schedules(
    now: datetime, running: Running
) -> list["asyncio.Task[None]"]:
    """Start the batch of schedules due by `now` of every kind a command runs, each
    kind a task of its own kept in `running` until it ends, and leave out a kind whose
    last batch still runs, so one slow or failing kind never holds back the next."""
    kinds = tuple(kind for kind in dispatch.schedule_kinds() if kind not in running)
    if not kinds:
        return []

    try:
        due = await data().keiko_schedules.find_due_schedules(
            kinds, now, constants.SCHEDULES_DUE_LIMIT
        )
    except Exception as error:
        logger.warn(
            f"Due schedules not read: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return []

    started = []
    for kind in kinds:
        batch = [schedule for schedule in due if schedule.get("kind") == kind]
        if not batch:
            continue
        handed = dispatch.schedules(kind, batch)
        task = asyncio.create_task(
            trace.run_traced(handed, f"due {kind}", source="job", job=kind)
        )
        running[kind] = task
        task.add_done_callback(lambda _done, kind=kind: running.pop(kind, None))
        started.append(task)
    return started


async def hand_due_schedules(now: datetime) -> None:
    """Hand the schedules due by `now` to the commands that own their kinds, and wait
    until every kind's batch ended."""
    await asyncio.gather(*await start_due_schedules(now, {}))


class Analytics(commands.Cog):
    """Keiko's own scheduled work, timed by the bot's loop: it drains the buffered writes
    into storage, ships each hour of the log files to R2, keeps each month's events and
    the daily backup in R2, or on the logs files channel without it, with the old
    files' cleanup there, its files built in a thread, and erases what Keiko kept long
    enough.

    Both queues ride the same loop on purpose: they have the same shape — a
    bounded buffer that must never make a command wait on a database — and a
    second loop would be a second thing to reason about at shutdown.
    """

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.backup: logs_archive.Kept | None = None

    async def cog_load(self) -> None:
        trace.register_sink(trace.keep_run)
        self.flush_events.start()
        self.upload_log_files.start()
        self.archive_months.start()
        self.measure_guild_sizes.start()
        self.erase_expired_data.start()
        self.post_daily_backup.start()

    async def cog_unload(self) -> None:
        """Write both queues, and ship the hour under way with the hours before it."""
        await self._finish_flush()
        self.upload_log_files.cancel()
        self.archive_months.cancel()
        self.measure_guild_sizes.cancel()
        self.erase_expired_data.cancel()
        self.post_daily_backup.cancel()
        await flush_queues()

        this_hour = logs_archive.hour_start(datetime.now(timezone.utc))
        await logs_archive.ship_log_files(
            self.bot.config, this_hour + timedelta(hours=1)
        )

    async def _finish_flush(self) -> None:
        """Let a flush under way end its batch, for a bounded time, before the last one."""
        running = self.flush_events.get_task()
        self.flush_events.stop()
        if running is not None and not running.done():
            await asyncio.wait(
                {running}, timeout=Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS
            )
        self.flush_events.cancel()

    @tasks.loop(seconds=constants.ANALYTICS_FLUSH_SECONDS)
    async def flush_events(self) -> None:
        try:
            await analytics.flush()
        except Exception as error:
            logger.warn(
                f"Analytics flush failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

        await debug_logs.flush()

    @flush_events.before_loop
    async def before_flush(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(
        time=[
            time(hour=hour, minute=Observability.LOG_FILES_UPLOAD_MINUTE)
            for hour in range(24)
        ]
    )
    async def upload_log_files(self) -> None:
        """Ships every hour of the log files that has ended: folded, uploaded to R2 and
        deleted once old (`logs_archive.ship_log_files`)."""
        await logs_archive.ship_log_files(
            self.bot.config, logs_archive.hour_start(datetime.now(timezone.utc))
        )

    @tasks.loop(
        time=time(
            hour=constants.ANALYTICS_ARCHIVE_HOUR,
            minute=constants.ANALYTICS_ARCHIVE_MINUTE,
        )
    )
    async def archive_months(self) -> None:
        """Keeps, oldest first, every complete month the raw events still reach and no
        pass has kept, so a month whose passes all failed is caught up while it lasts,
        in R2 or carried by the files card without it; then posts the night's files
        card."""
        now = datetime.now(timezone.utc)
        archived = await archive_due_months(self.bot, now)
        backup, self.backup = self.backup, None

        refused = ""
        try:
            await logs_archive.post_files_card(self.bot, now, backup, archived)
        except Exception as error:
            logger.error(
                f"Files card failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                exc_info=True,
            )
            refused = type(error).__name__

        carried = [kept for _month, kept in archived]
        if backup is not None:
            carried.append(backup)
        for kept in carried:
            if kept.place == "channel" and kept.outcome == "kept":
                if refused:
                    kept.outcome, kept.reason = "failed", refused
                kept.record()

        channel = self.bot.get_channel(self.bot.config.ADMIN_LOGS_FILES_CHANNEL_ID)
        if backup is not None and backup.place == "channel" and channel is not None:
            kept = backup.outcome == "kept"
            await _clear_old_files(channel, self.bot.user.id, now, kept)

    @archive_months.before_loop
    async def before_archive(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(
        time=time(
            hour=constants.ANALYTICS_ARCHIVE_HOUR,
            minute=constants.ANALYTICS_ARCHIVE_MINUTE,
        )
    )
    async def measure_guild_sizes(self) -> None:
        """Writes every guild's current size bucket on its profile."""
        member_counts = {str(guild.id): guild.member_count for guild in self.bot.guilds}

        try:
            await analytics_writer.record_guild_sizes(
                member_counts, datetime.now(timezone.utc)
            )
        except Exception as error:
            logger.warn(
                f"Guild sizes not recorded: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    @measure_guild_sizes.before_loop
    async def before_measure(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(
        time=time(
            hour=constants.ANALYTICS_ARCHIVE_HOUR,
            minute=constants.ANALYTICS_ARCHIVE_MINUTE,
        )
    )
    async def erase_expired_data(self) -> None:
        """Erases what Keiko kept long enough, half an hour after the night's backup
        (`retention.erase_expired`)."""
        inside = {str(guild.id) for guild in self.bot.guilds}

        try:
            await retention.erase_expired(inside, datetime.now(timezone.utc))
        except Exception as error:
            logger.error(
                f"Expired data not erased: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                exc_info=True,
            )

    @erase_expired_data.before_loop
    async def before_erase(self) -> None:
        await self.bot.wait_until_ready()

    @tasks.loop(time=time(hour=constants.BACKUP_HOUR, minute=constants.BACKUP_MINUTE))
    async def post_daily_backup(self) -> None:
        """Builds the backup off the loop, sealed, and keeps it in R2 as one object, or
        posts it to the logs files channel without R2; then deletes Keiko's old files
        there, the backups only on a day one was kept."""
        now = datetime.now(timezone.utc)
        target = r2.settings(self.bot.config)
        if target is None:
            channel = logs_archive.files_channel(self.bot, "Daily backup")
            if channel is None:
                return
        else:
            channel = self.bot.get_channel(self.bot.config.ADMIN_LOGS_FILES_CHANNEL_ID)

        place = "channel" if target is None else "r2"
        recipient = logs_archive.sealing_key(self.bot, "Daily backup")
        if recipient is None:
            backup = logs_archive.Kept("backup", place, "skipped", reason="no_age_key")
        else:
            backup = await _back_up(now, recipient, target, channel)
        if backup.place == "channel" and backup.outcome == "kept":
            replace(backup, outcome="built").record()
        else:
            backup.record()
        self.backup = backup

        if channel is not None and target is not None:
            kept = backup.outcome == "kept"
            await _clear_old_files(channel, self.bot.user.id, now, kept)

    @post_daily_backup.before_loop
    async def before_backup(self) -> None:
        await self.bot.wait_until_ready()
        await self.catch_up_night(datetime.now(timezone.utc))

    async def catch_up_night(self, now: datetime) -> None:
        """Run the backup of a night a restart or a stop lost, once its hour passed
        today, as the months are caught up; past the files card's hour, post the card
        that carries it too."""
        if not await logs_archive.night_missed(now):
            return

        await self.post_daily_backup()
        card_at = now.replace(
            hour=constants.ANALYTICS_ARCHIVE_HOUR,
            minute=constants.ANALYTICS_ARCHIVE_MINUTE,
            second=0,
            microsecond=0,
        )
        if self.backup is not None and now >= card_at:
            await self.archive_months()


async def archive_due_months(
    bot: DiscordBot, now: datetime
) -> list[tuple[datetime, logs_archive.Kept]]:
    """Keep every complete month no pass kept, oldest first: in R2, or as the files
    the night's card carries; each recorded as `job.files_kept`."""
    try:
        months = await logs_archive.months_to_archive(now)
    except Exception as error:
        logger.error(
            f"Monthly events archive failed: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )
        return []

    if not months:
        return []

    target = r2.settings(bot.config)
    channel = None
    if target is None:
        channel = logs_archive.files_channel(bot, "Monthly events archive")
        if channel is None:
            return []

    recipient = logs_archive.sealing_key(bot, "Monthly events archive")
    if recipient is None:
        return []

    limit = channel.guild.filesize_limit if channel is not None else None
    archived = []
    for month in months:
        try:
            if target is None:
                files = await to_thread(
                    logs_archive.build_month_files, month, limit, recipient
                )
                kept = logs_archive.month_kept(month, files, "channel")
            else:
                files = await logs_archive.store_month(target, month, recipient)
                kept = logs_archive.month_kept(month, files, "r2")
            await logs_archive.mark_archived(month, files, now)
        except Exception as error:
            logger.error(
                f"Monthly events archive failed for {month:%Y-%m}: "
                f"{type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                exc_info=True,
            )
            place = "r2" if target else "channel"
            kept = logs_archive.Kept(
                "events", place, "failed", reason=type(error).__name__
            )
        if kept.place == "r2" or kept.outcome != "kept":
            kept.record()
        archived.append((month, kept))
    return archived


async def _back_up(
    now: datetime,
    recipient: x25519.Recipient,
    target: r2.Settings | None,
    channel: Any,
) -> logs_archive.Kept:
    try:
        if target is not None:
            whole = await logs_archive.store_backup(target, now, recipient)
            return logs_archive.backup_kept(now, [whole] if whole else [], "r2")
        return await _built_backup(channel, now, recipient)
    except Exception as error:
        logger.error(
            f"Daily backup failed: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )
        place = "r2" if target is not None else "channel"
        return logs_archive.Kept("backup", place, "failed", reason=type(error).__name__)


async def _built_backup(
    channel: Any, now: datetime, recipient: x25519.Recipient
) -> logs_archive.Kept:
    limit = channel.guild.filesize_limit
    from app.core import log_cards

    files, skipped = await to_thread(logs_archive.build_backup, now, limit, recipient)
    if skipped:
        collections = log_cards.plural(len(skipped), "collection")
        each = "each over" if len(skipped) > 1 else "over"
        megabytes = limit // 1024 // 1024
        logger.warn(
            f"Daily backup left out {collections}, {each} the channel's "
            f"{megabytes} MB on its own: {log_cards.and_list(skipped)}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
    return logs_archive.backup_kept(now, files, "channel", skipped)


async def _clear_old_files(
    channel: Any, author_id: int, now: datetime, with_backups: bool
) -> None:
    cleared = await logs_archive.delete_old_files(
        channel, author_id, now, with_backups=with_backups
    )
    if cleared.stopped or cleared.failures:
        logger.warn(cleared.report(), log_type=logconstants.COMMAND_WARN_TYPE)
    elif cleared.left:
        logger.info(cleared.report(), log_type=logconstants.COMMAND_INFO_TYPE)


class DueSchedules(commands.Cog):
    """Every `SCHEDULES_CHECK_SECONDS`, hands the schedules due by then to the commands
    that own their kinds, each kind's batch running on its own."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.running: Running = {}

    async def cog_load(self) -> None:
        """Start the loop."""
        self.run_due_schedules.start()

    async def cog_unload(self) -> None:
        """Stop the loop and the batches still running."""
        self.run_due_schedules.cancel()
        for task in list(self.running.values()):
            task.cancel()

    @tasks.loop(seconds=constants.SCHEDULES_CHECK_SECONDS)
    async def run_due_schedules(self) -> None:
        """Start the schedules due by now, leaving out a kind still running."""
        await start_due_schedules(datetime.now(timezone.utc), self.running)

    @run_due_schedules.before_loop
    async def before_due_schedules(self) -> None:
        """Wait for the bot to be ready."""
        await self.bot.wait_until_ready()


class StatusRotation(commands.Cog):
    """Every few minutes, `STATUS_ROTATION_SECONDS` apart at random, shows the next line
    of Keiko's status while no operator pinned one."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.shown: str | None = None

    async def cog_load(self) -> None:
        """Start the loop."""
        self.rotate.start()

    async def cog_unload(self) -> None:
        """Stop the loop."""
        self.rotate.cancel()

    @tasks.loop(seconds=constants.STATUS_ROTATION_SECONDS[0])
    async def rotate(self) -> None:
        """Show the next status line, then wait a while drawn anew."""
        try:
            self.shown = await presence.show_next(self.bot, self.shown)
        except Exception as error:
            logger.warn(
                f"Status rotation failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

        self.rotate.change_interval(
            seconds=random.uniform(*constants.STATUS_ROTATION_SECONDS)
        )

    @rotate.before_loop
    async def before_rotate(self) -> None:
        """Wait for the bot to be ready."""
        await self.bot.wait_until_ready()


async def setup(bot: DiscordBot) -> None:
    await bot.add_cog(Analytics(bot))
    await bot.add_cog(DueSchedules(bot))
    await bot.add_cog(StatusRotation(bot))
