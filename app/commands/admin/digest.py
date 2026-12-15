"""What Keiko posts on its own on the admin server: the weekly analytics digest, what
needs a decision first, the daily report of the day before and the card of a night's
files."""

from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import discord
from discord.ext import commands, tasks

from app import logger
from app.bot import DiscordBot
from app.constants import Commands as constants
from app.constants import LogChannels
from app.constants import LogTypes as logconstants
from app.core import analytics, analytics_reports, log_cards, logs_archive
from app.core.analytics_writer import metric_key
from app.core.commands import named_jobs
from app.core.threads import to_thread
from app.core.utils import describe_default, describe_step
from app.data import data
from app.data.collection import Document
from app.data.events import EventCollection
from app.forms.features import feature_keys
from app.forms.features.subscriptions import platform_features
from app.integrations import r2
from app.integrations.twitch.client import REVOCATION_REASONS
from app.ui.embed import base_embed

VALUE_LABELS = {
    "block_links": "links blocked",
    "welcome_messages": "welcomes sent",
    "default_roles": "roles assigned",
    "notifications_twitch": "live notifications",
    "notifications_youtube_video": "video notifications",
    "reminders_birthday": "birthdays celebrated",
    "stream_elements_commands": "commands answered",
}


async def build_weekly_digest(
    days: int = constants.ANALYTICS_DIGEST_WINDOW_DAYS,
    guild_count: int | None = None,
) -> discord.Embed:
    """The digest of the last `days`, over the `guild_count` guilds the bot knows."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    keiko_days = await _keiko_days(since)
    servers = await _server_counts(since)

    attention = await _attention_lines(since, servers)
    delivered = _delivered_lines(since, keiko_days)
    unused = await _unused_lines()
    slowest = await _slow_step_lines()

    description = [await _headline(since, keiko_days, servers, guild_count)]

    if attention:
        description += ["", "**⚠️ Needs attention**"] + attention
    if unused:
        description += ["", "**📉 Settings nobody uses**"] + unused
    if slowest:
        description += ["", f"**⏱️ Slowest steps** ({_raw_window()})"] + slowest
    if delivered:
        description += ["", "**✅ Delivered value**"] + delivered

    if not attention:
        description += ["", "Nothing needs a decision this week."]

    first = since + timedelta(days=1)
    window = (
        f"{first.strftime('%d/%m')} to {datetime.now(timezone.utc).strftime('%d/%m')}"
    )
    return base_embed(
        f"📊 Keiko — week of {window}",
        "\n".join(description),
        footer="Open a server with `/admin find:` to dig into it",
    )


def _raw_window() -> str:
    return f"last {constants.EVENTS_INTERACTIONS_TTL_SECONDS // 86400} days"


async def _keiko_days(since: datetime) -> list[Document]:
    return await data().analytics_keiko.find_counters(
        [f"day:{month}" for month in analytics_reports.window_months(since)]
    )


async def _server_counts(since: datetime) -> list[Document]:
    found: list[Document] = []
    for month in analytics_reports.window_months(since):
        found += await data().analytics_counts.find_by_month(month)
    return found


async def _headline(
    since: datetime,
    keiko_days: list[Document],
    servers: list[Document],
    guild_count: int | None = None,
) -> str:
    lifetimes = await data().analytics_lifetime.find_lifetimes()
    live = [profile for profile in lifetimes if not profile.get("removed_at")]

    arrivals = analytics_reports.window_totals(
        keiko_days,
        since,
        {
            metric_key("guild.joined", None): "joined",
            metric_key("guild.removed", None): "removed",
        },
    )
    joined, removed = arrivals.get("joined", 0), arrivals.get("removed", 0)

    line = (
        f"**{guild_count}** guilds"
        if guild_count is not None
        else f"**{len(live)}** guilds seen"
    )
    if joined or removed:
        line += f" ({_signed(joined)} joined, {_signed(-removed)} left)"
    delivering = _guilds_with(servers, since, analytics_reports.value_metrics())
    line += f"\n**{len(delivering)}** of them delivered value this week"
    return line


def _guilds_with(
    servers: list[Document], since: datetime, wanted: dict[str, str]
) -> set[str | None]:
    return {
        document.get("guild_id")
        for document in servers
        if analytics_reports.window_totals([document], since, wanted)
    }


def _signed(value: int) -> str:
    return f"+{value}" if value >= 0 else str(value)


async def _attention_lines(since: datetime, servers: list[Document]) -> list[str]:
    lines = []

    for row in (await analytics_reports.dropoff())[:3]:
        reasons = sorted(row["reasons"].items(), key=lambda item: item[1], reverse=True)
        top_reason = reasons[0][0] if reasons else "unknown"
        setups = "setup" if row["lost"] == 1 else "setups"
        lines.append(
            f"• **{row['feature']}**: {row['lost']} {setups} died "
            f"{_where(row)} ({top_reason.replace('-', ' ')}, {_raw_window()})"
        )

    blocked = _guilds_with(servers, since, _refusal_metrics())
    if blocked:
        lines.append(
            f"• **{len(blocked)}** guilds where Discord refused an action "
            f"(the bot cannot do its job there)"
        )

    dead = [
        row
        for row in await analytics_reports.abandoned_features()
        if row["days_since_setup"] <= 30
    ]
    if dead:
        lines.append(
            f"• **{len(dead)}** features configured in the last 30 days that "
            f"never delivered anything"
        )

    return lines


def _where(row: dict[str, Any]) -> str:
    if not row["step_key"]:
        return "before the first step"
    return f"at `{describe_step(row['feature'], row['step_key'])}`"


def _refusal_metrics() -> dict[str, str]:
    return {
        metric_key("value.blocked_by_permission", feature): feature
        for feature in feature_keys()
    }


async def _unused_lines() -> list[str]:
    lines = []
    seen = set()
    for row in await analytics_reports.unused_settings():
        if row["feature"] in seen:
            continue
        seen.add(row["feature"])
        lines.append(
            f"• **{row['feature']}** / `{row['key']}` — **{row['filled']}** of "
            f"**{row['total']}** guilds{describe_default(row)}"
        )
        if len(lines) == 3:
            break
    return lines


async def _slow_step_lines() -> list[str]:
    lines = []
    for row in (await analytics_reports.step_durations())[:3]:
        seconds = row["median_ms"] / 1000
        readable = f"{seconds:.0f}s" if seconds < 60 else f"{seconds / 60:.1f}min"
        lines.append(
            f"• **{row['feature']}** / `{row['step_key']}` — median {readable}"
        )
    return lines


def _delivered_lines(since: datetime, keiko_days: list[Document]) -> list[str]:
    totals = analytics_reports.value_counts(keiko_days, since)
    if not totals:
        return []

    return [
        f"• **{count}** {VALUE_LABELS.get(feature, feature)}"
        for feature, count in sorted(
            totals.items(), key=lambda item: item[1], reverse=True
        )
    ]


async def build_daily_report(bot: Any, day: date) -> log_cards.DailyReport:
    """The report of the UTC `day`, read from what Mongo kept of it."""
    start, end = log_cards.day_window(day)
    activity = await _day_events(
        data().events_activity,
        (
            "subscription.renewed",
            "subscription.added",
            "subscription.removed",
            "subscription.failed",
            "job.finished",
            "job.files_kept",
        ),
        start,
        end,
    )
    changes = await _day_events(
        data().events_changes, ("guild.joined", "guild.removed"), start, end
    )

    sections = (
        log_cards.Section(None, (_renewals_block(bot, activity),)),
        log_cards.Section("Subscriptions", await _subscription_blocks(bot, activity)),
        log_cards.Section(
            "The rest of the day",
            (
                await _servers_block(changes),
                await _commands_block(bot, day),
                _jobs_block(activity),
                await backup_block(bot, day, activity),
            ),
        ),
    )
    environment = "prod" if bot.config.is_prod() else "dev"
    return log_cards.DailyReport(
        day=day,
        version=f"{bot.user.name} {bot.config.APP_VERSION}",
        sections=sections,
        grafana=log_cards.grafana_explore("", start, end, environment),
        warning=any(block.problems for section in sections for block in section.blocks),
    )


async def _day_events(
    events: EventCollection, types: Sequence[str], start: datetime, end: datetime
) -> list[Document]:
    found = await events.find_by_guild(None, types=types, since=start)
    return [event for event in reversed(found) if log_cards.as_aware(event["ts"]) < end]


def _renewals_block(bot: Any, activity: list[Document]) -> log_cards.Block:
    renewed = _events_of(activity, "subscription.renewed", "youtube")
    title = f"YouTube renewed: {len(renewed):,}"
    if bot.config.is_dev():
        return log_cards.Block("▶️", title, ("Renewals are off in dev",))

    if not renewed:
        return log_cards.Block("▶️", title)

    kinds = Counter(_props(event).get("kind") for event in renewed)
    lives = log_cards.plural(kinds["live"], "live")
    videos = log_cards.plural(kinds["video"], "video")
    return log_cards.Block("▶️", title, (f"{lives} and {videos}",))


def _events_of(
    activity: list[Document], event_type: str, platform: str, kind: str | None = None
) -> list[Document]:
    return [
        event
        for event in activity
        if event["type"] == event_type
        and _props(event).get("platform") == platform
        and (kind is None or _props(event).get("kind") == kind)
    ]


def _props(event: Document) -> dict[str, Any]:
    return dict(event.get("props") or {})


async def _subscription_blocks(
    bot: Any, activity: list[Document]
) -> tuple[log_cards.Block, ...]:
    config = bot.config
    kick_off = (
        ()
        if config.KICK_CLIENT_ID and config.KICK_CLIENT_SECRET
        else ("Kick is off: no client id or secret",)
    )
    followed = (
        ("🟣", "Twitch total", "twitch", "stream", ()),
        ("🎬", "YouTube videos total", "youtube", "video", ()),
        ("🔴", "YouTube lives total", "youtube", "live", ()),
        ("🟩", "Kick total", "kick", "stream", kick_off),
    )

    blocks = []
    for emoji, title, platform, kind, off in followed:
        added = _events_of(activity, "subscription.added", platform, kind)
        removed = _events_of(activity, "subscription.removed", platform, kind)
        failed = _events_of(activity, "subscription.failed", platform, kind)
        total = await _followed_total(platform, kind)
        blocks.append(
            log_cards.Block(
                emoji,
                f"{title}: {total:,} ({_change(len(removed), len(added))})",
                problems=(*await _failure_lines(failed), *off),
            )
        )
    return tuple(blocks)


async def _followed_total(platform: str, kind: str) -> int:
    names: set[str] = set()
    for feature in platform_features(platform):
        if feature.kind == kind:
            names.update(await feature.followed())
    return len(names)


def _change(removed: int, added: int) -> str:
    if removed and added:
        return f"-{removed:,} / +{added:,}"

    if added:
        return f"+{added:,}"

    if removed:
        return f"-{removed:,}"

    return "no change"


async def _failure_lines(failed: list[Document]) -> tuple[str, ...]:
    lines = []
    for event in failed:
        props = _props(event)
        account = await _followed_name(props) or props.get("account_id") or "An account"
        lines.append(f"{account}: {_failure_words(props)}")
    return tuple(dict.fromkeys(lines))


async def _followed_name(props: dict[str, Any]) -> str | None:
    platform, account = str(props.get("platform")), props.get("account_id")
    field = {
        "twitch": "user_id",
        "youtube": "channel_id",
        "kick": "broadcaster_user_id",
    }
    if not account or platform not in field:
        return None

    stored = int(account) if platform == "kick" and str(account).isdigit() else account
    return await data().keiko_subscriptions.find_account(
        platform, field[platform], stored
    )


def _failure_words(props: dict[str, Any]) -> str:
    reason = props.get("reason")
    if reason == "revoked" or reason in REVOCATION_REASONS:
        return f"Twitch revoked it ({reason})"

    if props.get("status"):
        answered = "the hub" if props.get("platform") == "youtube" else "the platform"
        said = f"{answered} answered {props['status']}"
        retry = props.get("retry_at")
        if retry:
            said += f", trying again at {datetime.fromisoformat(retry):%H:%M}"
        return said

    phrases = {
        "refused": "the platform refused it",
        "not_found": "the account was not found",
        "rate_limited": "the platform asked to slow down",
        "server_error": "the platform answered with a server error",
        "unreachable": "the platform did not answer",
        "unconfigured": "the platform's credentials are not configured",
        "expiring": "renewals keep failing, so it lapses soon",
        "denied": "YouTube refused to verify it",
    }
    return phrases.get(str(reason), f"failed ({reason})")


async def _servers_block(changes: list[Document]) -> log_cards.Block:
    joined = [event for event in changes if event["type"] == "guild.joined"]
    left = [event for event in changes if event["type"] == "guild.removed"]
    lines = [await _joined_line(event) for event in joined]
    lines += [_left_line(event) for event in left]
    return log_cards.Block("🏠", _servers_title(len(joined), len(left)), tuple(lines))


def _servers_title(joined: int, left: int) -> str:
    if joined and left:
        return f"{log_cards.plural(joined, 'server')} joined and {left:,} left"

    if joined:
        return f"{log_cards.plural(joined, 'server')} joined"

    if left:
        return f"{log_cards.plural(left, 'server')} left"

    return "No server joined or left"


async def _joined_line(event: Document) -> str:
    actor = event.get("actor") or {}
    if actor.get("kind") == "user" and actor.get("id"):
        return f"One joined, added by <@{actor['id']}>"

    server = await data().guild_settings.find_settings(event.get("guild_id")) or {}
    owner_id = server.get("owner_id")
    return f"One joined, owner <@{owner_id}>" if owner_id else "One joined"


def _left_line(event: Document) -> str:
    days = _props(event).get("days_in_guild")
    if days is None:
        return "One left"

    return f"One left after {log_cards.plural(days, 'day')}"


async def _commands_block(bot: Any, day: date) -> log_cards.Block:
    start, end = log_cards.day_window(day)
    counts = dict(await data().events_commands.count_by_outcome(start, end))
    total = sum(counts.values())
    if not total:
        return log_cards.Block("📋", "No command ran")

    outcomes = [
        f"{counts[outcome]:,} {words}"
        for outcome, words in log_cards.OUTCOME_WORDS
        if counts.get(outcome)
    ]
    return log_cards.Block(
        "📋",
        f"{log_cards.plural(total, 'command')} ran",
        (", ".join(outcomes),) if outcomes else (),
        link=await _thread_link(bot.config, day),
    )


async def _thread_link(config: Any, day: date) -> tuple[str, str] | None:
    kept = await data().guild_messages.find_message(
        config.ADMIN_GUILD_ID,
        config.ADMIN_LOGS_COMMAND_CALL_ID,
        LogChannels.SUBJECT,
        f"day:{day.isoformat()}",
    )
    if not kept:
        return None

    url = f"https://discord.com/channels/{config.ADMIN_GUILD_ID}/{kept['message_id']}"
    return "Open the thread", url


def _jobs_block(activity: list[Document]) -> log_cards.Block:
    finished = [event for event in activity if event["type"] == "job.finished"]
    if not finished:
        return log_cards.Block("⏰", "No job ran", ("Nothing was due",))

    failed = sum(1 for event in finished if _props(event).get("outcome") == "failed")
    outcome = f"{failed:,} failed" if failed else "none failed"
    return log_cards.Block(
        "⏰",
        f"{log_cards.plural(len(finished), 'job')} ran, {outcome}",
        (_job_runs(finished),),
    )


def _job_runs(finished: list[Document]) -> str:
    runs = Counter(str(_props(event).get("job")) for event in finished)
    served: dict[str, int] = {}
    for event in finished:
        props = _props(event)
        if props.get("servers") is not None:
            job = str(props.get("job"))
            served[job] = served.get(job, 0) + int(props["servers"])

    named = named_jobs()
    order = list(named)
    said = []
    for job, count in sorted(
        runs.items(),
        key=lambda run: order.index(run[0]) if run[0] in named else len(order),
    ):
        name = named[job][0] if job in named else job
        if job in served:
            said.append(f"{name} in {log_cards.plural(served[job], 'server')}")
        else:
            said.append(log_cards.plural(count, name))
    return ", ".join(said)


async def backup_block(
    bot: Any, day: date, activity: list[Document]
) -> log_cards.Block:
    """The backup item of the daily report, from the night's `job.files_kept`: stored
    in R2 with its download, else each reason it was not."""
    nights = [
        _props(event)
        for event in activity
        if event["type"] == "job.files_kept" and _props(event).get("kind") == "backup"
    ]
    night = nights[-1] if nights else {}
    held = (
        f"{log_cards.plural(night.get('collections'), 'collection')} and "
        f"{log_cards.plural(night.get('documents'), 'document')}"
    )
    bucket = r2.bucket(bot.config)
    if night.get("outcome") == "kept" and night.get("place") == "r2" and bucket:
        moment = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        link = await to_thread(bucket.presigned_get, r2.backup_key(moment))
        return log_cards.Block(
            "💾", "Backup stored in R2", (held,), link=("Download", link)
        )

    return log_cards.Block(
        "💾",
        "Backup not stored",
        problems=_backup_problems(bot, night),
        whole_bold=True,
    )


def _backup_problems(bot: Any, night: dict[str, Any]) -> tuple[str, ...]:
    problems = []
    missing_key = logs_archive.age_recipient(bot.config.BACKUP_AGE_PUBLIC_KEY) is None
    if night.get("reason") == "no_age_key" or (not night and missing_key):
        problems.append("The age key /keiko/backup/age_public_key is missing")
    elif night.get("outcome") == "failed":
        problems.append(f"The backup failed with {night.get('reason')}")
    elif night.get("outcome") == "skipped":
        problems.append("The backup found nothing to read")
    elif night.get("outcome") == "built":
        problems.append("The backup was built, not posted: Keiko restarted")
    elif not night:
        problems.append("No backup ran that night")
    if r2.settings(bot.config) is None:
        channel = bot.config.ADMIN_LOGS_FILES_CHANNEL_ID
        problems.append(f"R2 not configured, so the files go to <#{channel}>")
    return tuple(problems)


class WeeklyDigest(commands.Cog):
    """Posts the weekly digest on the admin logs channel, on Mondays in UTC."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Start the weekly loop once the bot adds the cog."""
        self.send_weekly_digest.start()

    async def cog_unload(self) -> None:
        """Stop the weekly loop."""
        self.send_weekly_digest.cancel()

    @tasks.loop(time=time(hour=constants.ANALYTICS_DIGEST_HOUR))
    async def send_weekly_digest(self) -> None:
        """Fires daily at its UTC hour and acts on Mondays in UTC."""
        if datetime.now(timezone.utc).weekday() != constants.ANALYTICS_DIGEST_WEEKDAY:
            return

        channel: Any = self.bot.get_channel(self.bot.config.ADMIN_LOGS_CHANNEL_ID)
        if not channel:
            return

        try:
            digest = await build_weekly_digest(guild_count=len(self.bot.guilds))
            await channel.send(embed=digest)
        except Exception as error:
            logger.warn(
                f"Weekly digest failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    @send_weekly_digest.before_loop
    async def before_digest(self) -> None:
        """Wait until Keiko is ready."""
        await self.bot.wait_until_ready()


class DailyReport(commands.Cog):
    """Posts the report of the day before on the admin logs channel, just after
    midnight in UTC."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Start the nightly loop once the bot adds the cog."""
        self.send_daily_report.start()

    async def cog_unload(self) -> None:
        """Stop the nightly loop."""
        self.send_daily_report.cancel()

    @tasks.loop(
        time=time(
            hour=LogChannels.DAILY_REPORT_HOUR,
            minute=LogChannels.DAILY_REPORT_MINUTE,
            tzinfo=timezone.utc,
        )
    )
    async def send_daily_report(self) -> None:
        """Posts the report of the UTC day that just ended."""
        channel: Any = self.bot.get_channel(self.bot.config.ADMIN_LOGS_CHANNEL_ID)
        if not channel:
            return

        day = datetime.now(timezone.utc).date() - timedelta(days=1)
        try:
            await analytics.flush()
            report = await build_daily_report(self.bot, day)
            await channel.send(view=log_cards.daily_report_card(report))
        except Exception as error:
            logger.warn(
                f"Daily report failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    @send_daily_report.before_loop
    async def before_report(self) -> None:
        """Wait until Keiko is ready."""
        await self.bot.wait_until_ready()


async def setup(bot: DiscordBot) -> None:
    """Load the weekly digest and the daily report cogs."""
    await bot.add_cog(WeeklyDigest(bot))
    await bot.add_cog(DailyReport(bot))
