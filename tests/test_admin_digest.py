"""The weekly digest — the only surface that does not wait to be asked for.

Because it arrives on its own, the bar is different from a command: it has to
be readable when nothing happened, lead with what needs a decision, and never
break on a fresh install with no data at all.
"""

from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest
from pyrage import x25519

from app.commands.admin import digest as admin_digest
from app.constants import LogChannels, Observability
from app.core import analytics, analytics_writer, log_cards
from app.data import data, wait
from tests.behavioral.flows import kick, twitch, youtube, youtube_live
from tests.behavioral.harness.locators import walk_items
from tests.generators.events import age_events, event, record_event
from tests.generators.moderations import seed_cog
from tests.helpers.components import card_texts, rows_under_the_card
from tests.mocks.r2 import R2_CONFIG, FakeS3

pytestmark = pytest.mark.unit


def flush():
    wait(analytics.flush())


def flush_as_of(days):
    """Write what was emitted as if it had happened `days` ago."""
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    batch = analytics.drain()
    for envelope in batch:
        envelope["ts"] = moment
    wait(analytics_writer.persist(batch))


def age_everything(deps, days):
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    age_events(deps.mongo_client, moment)


def test_it_still_sends_something_on_a_completely_empty_install():
    embed = wait(admin_digest.build_weekly_digest())

    assert embed.title.startswith("📊 Keiko")
    assert "0** guilds" in embed.description
    assert "Nothing needs a decision this week." in embed.description


def test_a_quiet_week_says_so_instead_of_going_silent():
    record_event("guild.joined", guild_id="1", returning=False)
    analytics.record_value("1", "welcome_messages")
    flush()

    description = wait(admin_digest.build_weekly_digest()).description

    assert "Nothing needs a decision this week." in description
    assert "welcomes sent" in description


def test_it_leads_with_what_needs_a_decision(deps):
    record_event(
        "feature.setup_opened",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id="s1",
    )
    record_event(
        "setup.step_viewed",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id="s1",
        step_key="custom_link",
        step_action="modal",
        step_index=2,
    )
    flush()
    age_everything(deps, days=1)

    description = wait(admin_digest.build_weekly_digest()).description

    attention = description.index("Needs attention")
    assert "custom_link" in description
    assert (
        attention < description.index("Delivered value")
        if "Delivered value" in description
        else True
    )


def test_permission_failures_are_called_out_as_the_bot_being_unable_to_work():
    for guild in ("1", "2"):
        record_event(
            "value.blocked_by_permission",
            guild_id=guild,
            feature="block_links",
            error_type="Forbidden",
        )
    flush()

    description = wait(admin_digest.build_weekly_digest()).description
    assert "2** guilds where Discord refused" in description


def test_it_reports_settings_nobody_uses(deps):
    for index in range(5):
        seed_cog(
            deps.mongo_client,
            "welcome_messages",
            {
                "guild_id": str(index),
                "welcome_messages_channel": {"values": ["1"]},
                "welcome_design": "server_blur",
                "welcome_messages_title": "Bem-vindo",
                "welcome_messages_footer": "rodape",
                "welcome_messages": "oi",
                "welcome_messages_mode": "custom",
                "welcome_custom_image": None,
            },
        )

    description = wait(admin_digest.build_weekly_digest()).description
    assert "welcome_custom_image" in description
    assert "0** of **5** guilds" in description


def test_the_unused_block_does_not_get_filled_by_one_noisy_form(deps):
    """Three lines from the same feature would crowd out every other one."""
    for index in range(4):
        seed_cog(deps.mongo_client, "block_links", {"guild_id": str(index)})
        seed_cog(deps.mongo_client, "welcome_messages", {"guild_id": str(index)})

    lines = [
        line
        for line in wait(admin_digest.build_weekly_digest()).description.splitlines()
        if line.startswith("• **") and "guilds" in line
    ]
    features = [line.split("**")[1] for line in lines]

    assert len(features) == len(set(features)), "one line per feature at most"


def test_deliveries_are_summed_from_the_counters_not_from_documents():
    for _ in range(12):
        analytics.record_value("1", "block_links")
    for _ in range(3):
        analytics.record_value("1", "reminders_birthday")
    flush()

    description = wait(admin_digest.build_weekly_digest()).description

    assert "**12** links blocked" in description
    assert "**3** birthdays celebrated" in description


def test_guild_movement_shows_both_directions():
    record_event("guild.joined", guild_id="1", returning=False)
    record_event("guild.joined", guild_id="2", returning=False)
    record_event("guild.removed", guild_id="3", days_in_guild=10)
    flush()

    description = wait(admin_digest.build_weekly_digest()).description
    assert "+2 joined" in description
    assert "-1 left" in description


def test_events_older_than_the_window_do_not_count(deps):
    record_event("guild.joined", guild_id="1", returning=False)
    flush_as_of(days=30)

    description = wait(admin_digest.build_weekly_digest(days=7)).description
    assert "joined" not in description


def test_the_week_counts_seven_days_and_names_them():
    """Broke as: the window ran from the day a week ago to today, both included, so the
    digest summed eight calendar days, a server that joined on last Monday counted in
    two digests, and its title named eight dates.

    Guaranteed: the digest counts today and the six days before it, an arrival seven
    days ago is left to last week's digest, and the title names those seven days."""
    record_event("guild.joined", guild_id="1", returning=False)
    flush_as_of(days=6)
    record_event("guild.joined", guild_id="2", returning=False)
    flush_as_of(days=7)

    embed = wait(admin_digest.build_weekly_digest(days=7))

    first = datetime.now(timezone.utc) - timedelta(days=6)
    today = datetime.now(timezone.utc)
    assert "+1 joined" in embed.description
    assert embed.title == (
        f"📊 Keiko — week of {first.strftime('%d/%m')} to {today.strftime('%d/%m')}"
    )


def test_it_points_at_where_to_dig_deeper():
    assert "/admin find:" in wait(admin_digest.build_weekly_digest()).description


class SentTo:
    """The logs channel the digest is posted to."""

    def __init__(self):
        self.embeds = []

    async def send(self, embed):
        self.embeds.append(embed)


async def test_the_digest_goes_out_on_monday_in_utc_whatever_the_host_clock_says(
    monkeypatch,
):
    """Broke as: the loop fires at `ANALYTICS_DIGEST_HOUR` UTC, and the weekday it
    checked was the host's local one, so on a host behind UTC a Monday 09:00 UTC run
    read Sunday and the week's digest never went out. Guaranteed: the digest is
    sent when it is Monday in UTC."""
    from app.commands.admin import digest as analytics_cog

    monday = datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc)

    class HostBehindUtc(datetime):
        @classmethod
        def now(cls, tz=None):
            return monday if tz else (monday - timedelta(hours=10)).replace(tzinfo=None)

    monkeypatch.setattr(analytics_cog, "datetime", HostBehindUtc)
    channel = SentTo()
    cog = analytics_cog.WeeklyDigest.__new__(analytics_cog.WeeklyDigest)
    cog.bot = SimpleNamespace(
        get_channel=lambda channel_id: channel,
        config=SimpleNamespace(ADMIN_LOGS_CHANNEL_ID=1),
        guilds=[],
    )

    await analytics_cog.WeeklyDigest.send_weekly_digest.coro(cog)

    assert len(channel.embeds) == 1, "Monday in UTC sent no digest"


REPORTED_DAY = date(2026, 12, 2)
DURING_THE_DAY = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
ADMIN_GUILD = 900000000000000042
COMMAND_CALLS = 900000000000000043
FILES_CHANNEL = 900000000000000044
SYSTEM_CHANNEL = 900000000000000045
INVITED = "900000000000000101"
OWNED = "900000000000000102"
GONE = "900000000000000103"
DAY_THREAD = 900000000000000777


def operator_bot(environment, name, version, **settings):
    """The bot a report reads: its name, its version, where it runs and its
    settings, nothing configured unless given."""
    config = {
        "APP_VERSION": version,
        "KICK_CLIENT_ID": "",
        "KICK_CLIENT_SECRET": "",
        "BACKUP_AGE_PUBLIC_KEY": "",
        "ADMIN_GUILD_ID": ADMIN_GUILD,
        "ADMIN_LOGS_COMMAND_CALL_ID": COMMAND_CALLS,
        "ADMIN_LOGS_FILES_CHANNEL_ID": FILES_CHANNEL,
        "ADMIN_LOGS_CHANNEL_ID": SYSTEM_CHANNEL,
        **settings,
    }
    return SimpleNamespace(
        user=SimpleNamespace(name=name),
        config=SimpleNamespace(
            is_dev=lambda: environment == "dev",
            is_prod=lambda: environment == "prod",
            **config,
        ),
    )


def production_bot(**settings):
    """Keiko in production, with Kick and the backup's age key configured, and any
    other `settings`."""
    return operator_bot(
        "prod",
        "Keiko",
        "v1.0.0",
        KICK_CLIENT_ID="kick-id",
        KICK_CLIENT_SECRET="kick-secret",
        BACKUP_AGE_PUBLIC_KEY=str(x25519.Identity.generate().to_public()),
        **settings,
    )


def canary_bot():
    """Keiko's dev canary, with nothing configured."""
    return operator_bot("dev", "Keiko Canary", "dev")


def happened(event_type, moment=DURING_THE_DAY, **props):
    """One event Keiko recorded on its own, during the reported day unless `moment`."""
    recorded = event(
        event_type, actor={"kind": "bot", "id": None}, props=props, ts=moment
    )
    wait(data().events_activity.insert_many([recorded]))


def subscription(event_type, platform, kind, **props):
    """A subscription event of the reported day on one platform and kind."""
    happened(f"subscription.{event_type}", platform=platform, kind=kind, **props)


def server_change(event_type, guild_id, moment=DURING_THE_DAY, actor=None, **props):
    """A server joining or leaving during the reported day."""
    recorded = event(
        event_type,
        guild_id=guild_id,
        actor=actor or {"kind": "bot", "id": None},
        props=props,
        ts=moment,
    )
    wait(data().events_changes.insert(recorded))


def commands_ended(**outcomes):
    """The day's runs, as many of each outcome as given."""
    runs = [
        event(
            "command.finished",
            guild_id=INVITED,
            props={"kind": "slash", "outcome": outcome},
            ts=DURING_THE_DAY,
        )
        for outcome, count in outcomes.items()
        for _ in range(count)
    ]
    wait(data().events_commands.insert_many(runs))


def seed_a_busy_day(deps):
    """A day of production: accounts followed on every platform, YouTube renewals,
    follows, unfollows and failures, a server added by a member, one added with no
    one named, one gone, the day's runs and their thread, and the night's jobs."""
    twitch.seed(deps)
    youtube.seed_two_entries(deps)
    youtube_live.seed(deps)
    kick.seed(deps)

    for platform, account, field, value in (
        ("twitch", "cellbit", "user_id", "41"),
        ("youtube", "pewdiepie", "channel_id", "UC-lHJZR3Gqxm24_Vd_AJ5Yw"),
        ("kick", "xqc", "broadcaster_user_id", 668),
    ):
        wait(
            data().keiko_subscriptions.update_subscription_state(
                platform, account, {field: value}
            )
        )
    for _ in range(5):
        subscription("renewed", "youtube", "live", account_id="UC-pewdiepie")
    for _ in range(10):
        subscription("renewed", "youtube", "video", account_id="UC-mrbeast")
    for account_id in ("40", "41"):
        subscription("added", "twitch", "stream", account_id=account_id)
        subscription("removed", "twitch", "stream", account_id=account_id)
    subscription(
        "failed", "twitch", "stream", account_id="41", reason="authorization_revoked"
    )
    subscription("added", "youtube", "video", account_id="UC-mrbeast")
    subscription("removed", "youtube", "live", account_id="UC-mrbeast")
    subscription(
        "failed",
        "youtube",
        "live",
        account_id="UC-lHJZR3Gqxm24_Vd_AJ5Yw",
        reason="server_error",
        status=503,
        retry_at="2026-12-02T14:00+00:00",
    )
    subscription(
        "failed",
        "youtube",
        "video",
        account_id="UC-lHJZR3Gqxm24_Vd_AJ5Yw",
        reason="denied",
    )
    subscription("failed", "kick", "stream", account_id="668", reason="refused")
    for outside in (
        DURING_THE_DAY - timedelta(days=1),
        DURING_THE_DAY + timedelta(days=1),
    ):
        happened("subscription.added", moment=outside, platform="kick", kind="stream")

    morning, evening = DURING_THE_DAY - timedelta(hours=2), DURING_THE_DAY
    server_change("guild.joined", INVITED, morning, {"kind": "user", "id": "777"})
    wait(data().guild_settings.record_join(OWNED, "888", {}, "Secret Server"))
    server_change("guild.joined", OWNED, evening)
    server_change("guild.removed", GONE, evening, days_in_guild=12)

    commands_ended(saved=2, turned_off=1, given_up=4, ran=1)
    wait(
        data().guild_messages.save_message(
            ADMIN_GUILD,
            COMMAND_CALLS,
            LogChannels.SUBJECT,
            f"day:{REPORTED_DAY.isoformat()}",
            DAY_THREAD,
        )
    )

    for served in (1, 1, 1, 0):
        happened("job.finished", job="role_ladder", outcome="succeeded", servers=served)
    for _ in range(9):
        happened("job.finished", job="youtube_live", outcome="succeeded")
    happened("job.finished", job="levels_digest", outcome="succeeded")
    the_night_kept(place="channel", outcome="kept")


def the_night_kept(**props):
    """What the night's backup job recorded: where the backup went and how it ended,
    with 44 collections and 2,847 documents when it was kept."""
    happened(
        "job.files_kept",
        moment=DURING_THE_DAY.replace(hour=1),
        kind="backup",
        collections=44,
        documents=2847,
        **props,
    )


def links(view):
    """Every link button a card carries, as its label and where it opens."""
    return [
        (item.label, item.url)
        for item in walk_items(view)
        if isinstance(item, discord.ui.Button) and item.url
    ]


def test_the_daily_report_tells_a_busy_day_in_production(deps, monkeypatch):
    """The report of the day before reads, in production: the YouTube renewals by
    kind; each platform's total, the day's follows and unfollows and each failure in
    words, by the name servers follow the account by, read from the id the event
    keeps; the servers that came by who added them or who owns
    them and the one that left by how long it stayed; the runs by how they ended,
    with the day's thread; the jobs by name; the backup not stored without R2; and
    the day in Grafana, in the warning colour."""
    monkeypatch.setattr(Observability, "GRAFANA_URL", "https://grafana.example")
    monkeypatch.setattr(Observability, "GRAFANA_LOGS_DATASOURCE", "loki")
    seed_a_busy_day(deps)

    report = wait(admin_digest.build_daily_report(production_bot(), REPORTED_DAY))
    view = log_cards.daily_report_card(report)

    assert card_texts(view) == [
        "## 📋 Daily report for December 2",
        "Keiko v1.0.0",
        "-# Times in UTC",
        "▶️ **YouTube renewed: 15**\n-# 5 lives and 10 videos",
        "## Subscriptions",
        "🟣 **Twitch total: 2 (-2 / +2)**\n"
        "> ⚠️ cellbit: Twitch revoked it (authorization_revoked)",
        "🎬 **YouTube videos total: 2 (+1)**\n"
        "> ⚠️ pewdiepie: YouTube refused to verify it",
        "🔴 **YouTube lives total: 1 (-1)**\n"
        "> ⚠️ pewdiepie: the hub answered 503, trying again at 14:00",
        "🟩 **Kick total: 1 (no change)**\n> ⚠️ xqc: the platform refused it",
        "## The rest of the day",
        "🏠 **2 servers joined and 1 left**\n"
        "-# One joined, added by <@777>\n"
        "-# One joined, owner <@888>\n"
        "-# One left after 12 days",
        "📋 **8 commands ran**\n-# 2 saved, 1 turned off, 4 given up",
        "⏰ **14 jobs ran, none failed**\n"
        "-# Roles by time in 3 servers, 9 YouTube live checks, 1 XP digest",
        "**💾 Backup not stored**\n"
        f"> ⚠️ R2 not configured, so the files go to <#{FILES_CHANNEL}>",
    ]
    assert links(view)[0] == (
        "Open the thread",
        f"https://discord.com/channels/{ADMIN_GUILD}/{DAY_THREAD}",
    )
    assert rows_under_the_card(view) == [["Open the day in Grafana"]]
    assert report.warning


def test_a_quiet_day_on_the_dev_canary_says_what_is_off(deps):
    """With nothing stored, the dev canary's report says renewals are off in dev,
    every platform at zero with no change, Kick off for want of its id and secret,
    no server, command or job, and the backup not stored for each missing piece, in
    the warning colour."""
    report = wait(admin_digest.build_daily_report(canary_bot(), REPORTED_DAY))
    view = log_cards.daily_report_card(report)

    assert card_texts(view) == [
        "## 📋 Daily report for December 2",
        "Keiko Canary dev",
        "-# Times in UTC",
        "▶️ **YouTube renewed: 0**\n-# Renewals are off in dev",
        "## Subscriptions",
        "🟣 **Twitch total: 0 (no change)**",
        "🎬 **YouTube videos total: 0 (no change)**",
        "🔴 **YouTube lives total: 0 (no change)**",
        "🟩 **Kick total: 0 (no change)**\n> ⚠️ Kick is off: no client id or secret",
        "## The rest of the day",
        "🏠 **No server joined or left**",
        "📋 **No command ran**",
        "⏰ **No job ran**\n-# Nothing was due",
        "**💾 Backup not stored**\n"
        "> ⚠️ The age key /keiko/backup/age_public_key is missing\n"
        f"> ⚠️ R2 not configured, so the files go to <#{FILES_CHANNEL}>",
    ]
    assert links(view) == []
    assert report.warning


def test_the_daily_report_never_names_a_server_nor_writes_a_middle_dot(deps):
    """The servers that came and went are told by who added them, who owns them and
    how long they stayed, never by their name or their ID, and no line of the report
    is joined with a middle dot."""
    seed_a_busy_day(deps)

    report = wait(admin_digest.build_daily_report(production_bot(), REPORTED_DAY))
    shown = "\n".join(card_texts(log_cards.daily_report_card(report)))

    assert "Secret Server" not in shown
    assert not any(server in shown for server in (INVITED, OWNED, GONE))
    assert "·" not in shown


def test_a_backup_stored_in_r2_is_counted_and_downloaded(deps, monkeypatch):
    """A backup the night stored in R2 reads as stored in R2, with how many
    collections and documents it holds and a button that downloads that day's
    object, and raises no warning."""
    FakeS3.install(monkeypatch)
    the_night_kept(place="r2", outcome="kept")

    report = wait(
        admin_digest.build_daily_report(production_bot(**R2_CONFIG), REPORTED_DAY)
    )
    block = report.sections[-1].blocks[-1]

    assert log_cards.block_text(block) == (
        "💾 **Backup stored in R2**\n-# 44 collections and 2,847 documents"
    )
    assert block.link == (
        "Download",
        "https://r2.example/keiko-test/backups/2026/12/keiko_backup_2026-12-02.zip.age"
        f"?expires={Observability.R2_LINK_SECONDS}",
    )
    assert not block.problems


@pytest.mark.parametrize(
    "night, said",
    [
        (
            {"place": "r2", "outcome": "failed", "reason": "ConnectionError"},
            ["The backup failed with ConnectionError"],
        ),
        (
            {"place": "r2", "outcome": "skipped", "reason": "no_age_key"},
            ["The age key /keiko/backup/age_public_key is missing"],
        ),
        (
            {"place": "channel", "outcome": "built"},
            ["The backup was built, not posted: Keiko restarted"],
        ),
        (None, ["No backup ran that night"]),
    ],
)
def test_a_backup_not_stored_says_what_the_night_recorded(
    deps, monkeypatch, night, said
):
    """A backup the night did not store says why, from what the backup job recorded:
    the error it failed with, the age key it lacked, a backup built that a restart
    kept from its card, or that no backup ran at all."""
    FakeS3.install(monkeypatch)
    if night is not None:
        the_night_kept(**night)

    report = wait(
        admin_digest.build_daily_report(production_bot(**R2_CONFIG), REPORTED_DAY)
    )
    block = report.sections[-1].blocks[-1]

    assert block.title == "Backup not stored"
    assert list(block.problems) == said
    assert report.warning


class SystemChannel:
    """The system logs channel: every message posted to it."""

    def __init__(self):
        self.posted = []

    async def send(self, **message):
        self.posted.append(message)


async def test_the_daily_report_goes_out_after_midnight_in_utc_to_the_system_channel(
    monkeypatch,
):
    """The report is due a few minutes after midnight in UTC, is posted to the system
    logs channel, and tells the UTC day that just ended even on a host whose clock
    still reads the day before."""
    after_midnight = datetime(2026, 12, 3, 0, 5, tzinfo=timezone.utc)

    class HostBehindUtc(datetime):
        @classmethod
        def now(cls, tz=None):
            behind = (after_midnight - timedelta(hours=10)).replace(tzinfo=None)
            return after_midnight if tz else behind

    monkeypatch.setattr(admin_digest, "datetime", HostBehindUtc)
    channel = SystemChannel()
    bot = canary_bot()
    bot.get_channel = {SYSTEM_CHANNEL: channel}.get
    cog = admin_digest.DailyReport.__new__(admin_digest.DailyReport)
    cog.bot = bot

    await admin_digest.DailyReport.send_daily_report.coro(cog)

    due = time(
        LogChannels.DAILY_REPORT_HOUR,
        LogChannels.DAILY_REPORT_MINUTE,
        tzinfo=timezone.utc,
    )
    assert admin_digest.DailyReport.send_daily_report.time == [due]
    [posted] = channel.posted
    assert card_texts(posted["view"])[0] == "## 📋 Daily report for December 2"
