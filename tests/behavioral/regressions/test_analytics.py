"""Keiko's product analytics, from the count to the operator's screen: the counting
windows in Redis, what is counted (a greeting, a change with the analytics off), the
reports that read stored configuration, and the numbers the reports, the /admin hub,
the weekly digest and Forget analytics show."""

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from app.commands.admin import analytics as admin_analytics
from app.commands.admin import digest as admin_digest
from app.commands.admin import service as admin
from app.commands.setup.service import GreetingsView, guild_history, history_fields
from app.core import analytics, analytics_reports, analytics_writer, cache, log_cards
from app.core.utils import ml
from app.data import wait
from tests.behavioral.flows.block_links import ENABLED, type_link
from tests.behavioral.flows.common import GUILD_ID, seed_document
from tests.generators.events import age_events, record_event
from tests.generators.moderations import recorded_server, seed_cog
from tests.mocks.discord import MockInteraction, create_guild, create_member

pytestmark = [
    pytest.mark.behavioral,
    pytest.mark.regression,
    pytest.mark.shared_contract("analytics_reports"),
]

WINDOW_KEY = "window:reports:80"
WINDOW = 60 * 60 * 24
HOUR = 60 * 60
GREETED_GUILD = 987
FEATURE = "welcome_messages"
LOCALE = "pt-br"


def greeted_guild(database, *channels):
    guild = SimpleNamespace(
        id=GREETED_GUILD,
        system_channel=None,
        text_channels=list(channels),
        me=SimpleNamespace(),
    )
    for channel in channels:
        channel.guild = guild
    recorded_server(database, guild.id)
    return guild


def greeting_channel(writable=True, send=None):
    return SimpleNamespace(
        permissions_for=lambda _member: SimpleNamespace(
            send_messages=writable, attach_files=writable
        ),
        send=send or AsyncMock(),
    )


def greetings(recorded):
    return [
        event["props"]["channel_found"]
        for event in recorded
        if event["type"] == "guild.greeting_sent"
    ]


def field(usage, key):
    return next(row for row in usage["fields"] if row["key"] == key)


def configure_birthdays(deps, guild_id, *, birthdays=1, default_message=True):
    """A guild configured through the real birthday flow, stored as it stores."""
    seed_cog(
        deps.mongo_client,
        "reminders_birthday",
        {
            "guild_id": guild_id,
            "channel": f"chan-{guild_id}",
            "mention": "everyone",
            "notification_time": "09:00",
            **(
                {
                    "default_message": {
                        "mode": "custom",
                        "title": "Happy birthday!",
                        "content": "{user} is one year older today",
                    }
                }
                if default_message
                else {}
            ),
        },
    )
    for index in range(birthdays):
        deps.mongo_client.guild.members.insert_one(
            {
                "_id": f"{guild_id}:u{index}",
                "guild_id": guild_id,
                "user_id": f"u{index}",
                "options": {
                    "reminders_birthday": {"date": "03-15", "month": 3, "day": 15}
                },
            }
        )


def flush_as_of(days):
    """Write what was emitted as if it had happened `days` ago."""
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    batch = analytics.drain()
    for envelope in batch:
        envelope["ts"] = moment
    wait(analytics_writer.persist(batch))


def opened_and_completed(guild_id, session):
    record_event(
        "feature.setup_opened",
        guild_id=guild_id,
        user_id="9",
        feature=FEATURE,
        source="slash",
        session_id=session,
    )
    record_event(
        "setup.completed",
        guild_id=guild_id,
        user_id="9",
        feature=FEATURE,
        source="slash",
        session_id=session,
        duration_ms=1000,
        steps_viewed=3,
    )


def refusing(name):
    def refuse(*_args, **_kwargs):
        raise AssertionError(f"the overview called {name}")

    return refuse


@pytest.fixture
def overview_bot(monkeypatch):
    monkeypatch.setattr(
        cache,
        "redis_client",
        SimpleNamespace(
            scan_iter=refusing("SCAN"),
            get=refusing("GET"),
            dbsize=lambda: 7,
        ),
    )
    return SimpleNamespace(
        ready_time=datetime.now() - timedelta(hours=1),
        latency=0.05,
        status=discord.Status.online,
        activity=SimpleNamespace(name="Keiko"),
        guilds=[],
        extensions={},
        get_guild=lambda guild_id: None,
        twitch=SimpleNamespace(get_subscriptions=refusing("Twitch")),
        config=SimpleNamespace(
            ENVIRONMENT="test", APP_VERSION="test", is_prod=lambda: False
        ),
    )


def test_the_attempt_window_ends_a_day_after_the_first_attempt(deps):
    """A counting window closes a fixed time after its first count, however busy it is.

    Broke as: the increment helper sent EXPIRE with every INCRBY, so each attempt pushed the
    end of the window another 24 hours away. A server that opened a feature at least once a
    day never saw its window close, and the log footnote kept telling the operator "the 9th
    run in the last 24h" about runs spread over a week.

    Shared behaviour: `cache.increment_redis_key_with_expiration`, the one helper every
    expiring counter of Redis goes through (the YouTube deliveries and the reports' limit).
    Exposed by: the attempt footnote on a command's log message, which the log cards
    dropped with its counter.

    Guaranteed: the TTL is set by the first count only; a later count adds to the window
    without moving its end, and the first count after the end starts a new window.
    """
    assert cache.increment_redis_key_with_expiration(WINDOW_KEY, 1, WINDOW) == 1

    deps.redis_client.advance(WINDOW - HOUR)
    assert cache.increment_redis_key_with_expiration(WINDOW_KEY, 1, WINDOW) == 2

    deps.redis_client.advance(HOUR)
    after_the_window = cache.increment_redis_key_with_expiration(WINDOW_KEY, 1, WINDOW)

    assert after_the_window == 1, (
        "the second attempt pushed the window's end a day away"
    )


def test_a_later_count_keeps_the_ttl_the_first_one_set(deps):
    cache.increment_redis_key_with_expiration(WINDOW_KEY, 1, WINDOW)
    deps.redis_client.advance(HOUR)
    cache.increment_redis_key_with_expiration(WINDOW_KEY, 2, WINDOW)

    assert deps.redis_client.get(WINDOW_KEY) == "3"
    assert deps.redis_client.ttl(WINDOW_KEY) == WINDOW - HOUR


async def test_a_greeting_discord_refused_is_never_counted_as_sent(
    deps, analytics_events
):
    """A server is counted as greeted only once its greeting is on a channel.

    Broke as: `GreetingsView.send` emitted `guild.greeting_sent` with
    `channel_found=True` before `channel.send`, so a greeting Discord refused (a
    channel override the permission check does not see, an outage) was still counted
    as delivered, and the guild profile stamped `greeting_sent_at` for a server that
    never saw it.

    Shared behaviour: the onboarding greeting (app/commands/setup/service.py), sent by
    `Events.on_guild_join`, and the guild profile and admin digest that read its
    event (app/core/analytics_writer.py, app/commands/admin/analytics.py).

    Guaranteed: a greeting that reached a channel is counted once with
    `channel_found=True`; a greeting whose send failed is never counted as sent; a
    server with no writable channel is still counted with `channel_found=False`.
    """
    refused = discord.Forbidden(
        SimpleNamespace(status=403, reason="Forbidden"), "Missing Access"
    )
    guild = greeted_guild(
        deps.mongo_client, greeting_channel(send=AsyncMock(side_effect=refused))
    )

    with pytest.raises(discord.Forbidden):
        await GreetingsView().send(guild)

    assert greetings(analytics_events) == [], (
        "a greeting Discord refused was counted as posted on a channel"
    )


async def test_a_greeting_on_a_channel_is_counted_once(deps, analytics_events):
    channel = greeting_channel()
    guild = greeted_guild(deps.mongo_client, greeting_channel(writable=False), channel)

    await GreetingsView().send(guild)

    channel.send.assert_awaited_once()
    assert greetings(analytics_events) == [True]


async def test_a_server_without_a_writable_channel_is_counted_as_not_found(
    deps, analytics_events
):
    guild = greeted_guild(deps.mongo_client, greeting_channel(writable=False))

    await GreetingsView().send(guild)

    assert greetings(analytics_events) == [False]


async def test_a_pause_with_analytics_off_still_lists_in_the_history(
    scenario_factory, deps
):
    """A change still reaches the History with the product analytics turned off.

    Broke as: `ANALYTICS_ENABLED=false` made `record` return before it wrote a change, and
    `events.changes` is the only history a server has, so a feature paused, edited or set up while the
    analytics were off never showed in /setup's History or its panel's.

    Shared behaviour: `app.core.analytics.record`, the one writer of every change.
    Consumer that exposed it: every feature's commit (a block links pause here) and the History.
    Guaranteed: the kill switch silences the queue (counts, activity, interactions) and
    the journey, never a `collection: changes` event.
    """
    analytics.configure(SimpleNamespace(ANALYTICS_ENABLED=False))

    seed_document(deps, "block_links", ENABLED)
    scenario = await scenario_factory(locale=LOCALE).start_command("block_links")
    await scenario.click("pause")
    await analytics.written()
    await scenario.finish()

    records = await guild_history(GUILD_ID)
    interaction = SimpleNamespace(
        locale=LOCALE, guild=None, client=SimpleNamespace(user=SimpleNamespace(id=999))
    )
    rendered = "\n".join(history_fields(records, interaction, LOCALE))

    assert [(record["cog"], record["type"]) for record in records] == [
        ("block_links", "feature.paused")
    ]
    feature = ml("block_links.command.setup.label", locale=LOCALE)
    paused = ml("commands.records.history.lines.paused", locale=LOCALE)
    assert f"{feature} · {paused}" in rendered
    assert analytics.drain() == [], "the queue still took events with analytics off"


def test_a_feature_that_stores_its_own_shape_is_not_reported_as_unused(deps):
    """The reports that read stored configuration must agree with the database.

    The first weekly digest that reached the admin channel said seven settings were
    used by nobody. Five of them were used by everybody: `config_usage` walked the
    raw `guild.<cog_key>` document looking for the keys the YAML names, and a
    feature that keeps its own storage shape — birthdays then stored `channel_id`, a
    nested `default_message`, and the birthdays themselves in another database —
    answered every lookup with `None`. The report is read as "candidates for
    removal", so a false zero is an invitation to delete a setting every guild uses.

    What must stay guaranteed:

    - a feature whose storage shape differs from its form is read through the same
      translation the manager uses, never through the raw document;
    - a setting left on the default its YAML declares is not reported as unused
      without saying so;
    - the digest never prints `None` where a step key belongs;
    - the headline counts the guilds the bot is in, not the guilds analytics
      happened to see since it was deployed.

    The birthdays live in another database, the default message is one object.
    """
    for guild_id in ("1", "2", "3"):
        configure_birthdays(deps, guild_id, birthdays=2)

    usage = wait(analytics_reports.config_usage("reminders_birthday"))

    assert usage["guilds"] == 3
    assert field(usage, "channel")["filled"] == 3
    assert field(usage, "reminders_birthday")["filled"] == 3, (
        "the registered birthdays live in guild.members, not in the guild document"
    )
    assert field(usage, "default_message_title")["filled"] == 3, (
        "the three default_message_* settings are one nested object in storage"
    )


def test_a_guild_that_left_the_optional_parts_empty_still_counts_as_zero(deps):
    configure_birthdays(deps, "1", birthdays=0, default_message=False)

    usage = wait(analytics_reports.config_usage("reminders_birthday"))

    assert field(usage, "channel")["filled"] == 1
    assert field(usage, "reminders_birthday")["filled"] == 0
    assert field(usage, "default_message_title")["filled"] == 0


def test_the_value_a_card_draws_is_not_a_value_a_guild_chose(deps):
    """The mirror image of the false zero, and just as wrong.

    The manager needs every row to render, so a guild that never picked a
    message mode still draws as `default`. Reading that back as configuration
    reported three untouched guilds as having chosen one.
    """
    configure_birthdays(deps, "1", default_message=False)
    configure_birthdays(deps, "2", default_message=False)
    configure_birthdays(deps, "3", default_message=True)

    usage = wait(analytics_reports.config_usage("reminders_birthday"))

    assert field(usage, "default_message_mode")["filled"] == 1, (
        "only the guild that actually chose a mode has one"
    )
    assert field(usage, "default_message_mode")["default"] == "default", (
        "and the YAML still says what the other two are running"
    )


def test_a_choice_nobody_touched_is_not_a_choice_somebody_made(deps):
    """A config that never saved a mention is not one that chose to ping nobody,
    the way `bool(None)` once read as a `False` someone picked."""
    seed_cog(
        deps.mongo_client,
        "reminders_birthday",
        {
            "guild_id": "1",
            "channel": "c1",
        },
    )
    seed_cog(
        deps.mongo_client,
        "reminders_birthday",
        {
            "guild_id": "2",
            "channel": "c2",
            "mention": "none",
        },
    )

    mention = field(
        wait(analytics_reports.config_usage("reminders_birthday")), "mention"
    )

    assert mention["filled"] == 1
    assert mention["values"] == {"none": 1}


def test_a_setting_left_on_its_yaml_default_says_so_instead_of_reading_as_dead(deps):
    """No guild stores `mode`, because block_all is the default nobody changed."""
    for guild_id in ("1", "2"):
        seed_cog(
            deps.mongo_client,
            "block_links",
            {
                "guild_id": guild_id,
                "allowed_links": {"values": ["youtube.com"]},
                "answer": "no links here",
            },
        )

    mode = field(wait(analytics_reports.config_usage("block_links")), "mode")

    assert mode["filled"] == 0
    assert mode["default"] == "block_all", "the YAML declares what the silence means"

    description = wait(
        admin_analytics.build_config_usage_embed("block_links")
    ).description
    assert "block_all" in description


def test_a_setting_with_no_declared_default_stays_a_plain_zero(deps):
    seed_cog(
        deps.mongo_client,
        "block_links",
        {
            "guild_id": "1",
            "answer": "no links here",
        },
    )

    usage = wait(analytics_reports.config_usage("block_links"))
    assert field(usage, "custom_links")["default"] is None


def test_the_digest_never_prints_none_where_a_step_belongs(deps):
    """A setup abandoned on the opening screen reached no step at all."""
    record_event(
        "feature.setup_opened",
        guild_id="1",
        user_id="9",
        feature="reminders_birthday",
        source="slash",
        session_id="s1",
    )
    wait(analytics.flush())
    age_events(deps.mongo_client, datetime.now(timezone.utc) - timedelta(days=1))

    description = wait(admin_digest.build_weekly_digest()).description

    assert "None" not in description
    assert "died before the first step" in description


def test_the_headline_counts_the_guilds_the_bot_is_in(deps):
    """A guild with no event since the deploy has no profile, and still exists."""
    analytics.record_value("1", "welcome_messages")
    wait(analytics.flush())

    description = wait(admin_digest.build_weekly_digest(guild_count=73)).description

    assert "**73** guilds" in description
    assert "**1** of them delivered value" in description


def test_no_step_of_the_funnel_holds_more_servers_than_the_setups_opened(deps):
    """The operator screens read numbers the analytics writer already added up, and
    those agree with what happened.

    Each test of the operator screens drives the events through `analytics.record` and
    the analytics writer, then reads the screen an operator opens (`/admin insights`,
    `/admin guild`, `/admin overview`, the weekly digest, `/admin forget`), so it
    asserts what the operator sees.

    Broke as (the inventory of database PR 2):

    - the funnel divided guild counts kept for good by setup events kept 90 days, so a
      step could hold more servers than the step before it (200% of the setups opened);
    - `feature.disabled` stamped `disabled_at` and nothing cleared it, so a feature turned
      off and on again was never active again on `/admin guild`;
    - at-risk read only servers that once delivered value, so a server that added Keiko
      and never got anything from it, the likeliest to leave, was never listed;
    - drop-off ignored `setup.abandoned` and guessed expiry from the clock, so a session
      the engine had just closed as abandoned still read as open and was not counted;
    - the overview walked Redis for counters no event fed and asked Twitch live on every
      open, so a command's calls came from a second counting path and Twitch's outage
      emptied the integrations line;
    - the digest put the 90-day drop-off and step times under a week's title;
    - `/admin guild` read every event of a server to show 25;
    - `/admin forget` erased three old collections and left the numbers, the traces and
      the block records of the server behind.

    Shared behaviour: the analytics writer (`app/core/analytics_writer.py`), the reports
    (`app/core/analytics_reports.py`), the admin services and the report browser.
    """
    for guild_id in ("101", "102"):
        opened_and_completed(guild_id, f"s{guild_id}")
        analytics.record_value(guild_id, FEATURE)
    wait(analytics.flush())
    deps.mongo_client.guild.analytics_events.delete_many({})
    record_event(
        "feature.setup_opened",
        guild_id="103",
        user_id="9",
        feature=FEATURE,
        source="slash",
        session_id="s103",
    )
    wait(analytics.flush())

    description = wait(admin_analytics.build_all_funnels_embed()).description

    assert f"**{FEATURE}** — opened 3, completed 2, delivered 2" in description


def test_a_feature_turned_off_and_on_again_counts_as_active(deps):
    opened_and_completed("111", "s111")
    record_event("feature.disabled", guild_id="111", feature=FEATURE, source="manager")
    wait(analytics.flush())
    record_event("feature.enabled", guild_id="111", feature=FEATURE, source="manager")
    wait(analytics.flush())

    description = wait(admin_analytics.build_guild_journey_embed("111")).description

    assert "**1** active of **1** configured" in description, description


def test_a_server_that_never_got_value_is_at_risk_once_it_is_old_enough(deps):
    record_event("guild.joined", guild_id="121", returning=False)
    flush_as_of(days=30)
    record_event("guild.joined", guild_id="122", returning=False)
    wait(analytics.flush())

    description = wait(admin_analytics.build_churn_embed()).description

    assert "**At risk** (1 guilds quiet for 14+ days)" in description, description
    assert "`121` — quiet **30d**, never delivered" in description
    assert "`122`" not in description, "a server that just arrived is not at risk"


def test_a_session_the_engine_closed_as_abandoned_is_counted_where_it_died(deps):
    session = dict(guild_id="131", user_id="9", feature=FEATURE, source="slash")
    record_event("feature.setup_opened", session_id="s131", **session)
    record_event(
        "setup.step_viewed",
        session_id="s131",
        step_key="channel",
        step_action="select",
        step_index=1,
        **session,
    )
    record_event("setup.abandoned", session_id="s131", step_key="channel", **session)
    wait(analytics.flush())

    description = wait(admin_analytics.build_dropoff_embed(FEATURE)).description

    assert "`1x` **welcome_messages**" in description, description
    assert "0 discarded, 1 expired" in description


async def test_the_hub_counts_the_failed_commands_from_their_events(deps, overview_bot):
    """The /admin hub says how many commands failed in its window, counted from the
    command events every run records."""
    for _ in range(2):
        record_event(
            "command.invoked", guild_id="141", command="birthday", source="slash"
        )
    record_event(
        "command.failed", guild_id="141", command="birthday", error_type="KeyError"
    )
    await analytics.flush()

    health = await admin.health_of(overview_bot)

    assert health.failed == "50% of commands failed in 30 days"


def test_the_digest_says_which_sections_cover_ninety_days(deps):
    session = dict(guild_id="151", user_id="9", feature=FEATURE, source="slash")
    record_event("feature.setup_opened", session_id="s151", **session)
    record_event(
        "setup.step_completed",
        session_id="s151",
        step_key="channel",
        step_action="select",
        step_index=1,
        ms_on_step=4000,
        **session,
    )
    record_event("setup.discarded", session_id="s151", step_key="channel", **session)
    wait(analytics.flush())

    description = wait(admin_digest.build_weekly_digest()).description

    assert "**⏱️ Slowest steps** (last 90 days)" in description, description
    assert re.search(r"died at `[^`]+` \([^)]*, last 90 days\)", description), (
        description
    )


def test_a_servers_story_reads_only_the_events_it_shows(deps, monkeypatch):
    for index in range(60):
        record_event(
            "feature.setup_opened",
            guild_id="161",
            user_id="9",
            feature=FEATURE,
            source="slash",
            session_id=f"s{index}",
        )
    wait(analytics.flush())
    collection = deps.mongo_client.events.interactions
    find, yielded = collection.find, []

    def counting_find(*args, **kwargs):
        cursor = find(*args, **kwargs)
        iterate = cursor.__iter__
        cursor.__class__ = type(
            "Counted",
            (cursor.__class__,),
            {
                "__iter__": lambda self: (
                    yielded.append(row) or row for row in iterate()
                ),
            },
        )
        return cursor

    monkeypatch.setattr(collection, "find", counting_find)

    wait(admin_analytics.build_guild_journey_embed("161"))

    assert 0 < len(yielded) <= 25, f"read {len(yielded)} events to show 25"


async def test_forgetting_a_server_erases_its_events_numbers_traces_and_records(deps):
    opened_and_completed("171", "s171")
    analytics.record_value("171", FEATURE)
    record_event("feature.paused", guild_id="171", user_id="9", feature=FEATURE)
    await analytics.written()
    await analytics.flush()
    deps.mongo_client.guild.blocked_links.insert_one(
        {"guild_id": "171", "host": "x.io"}
    )
    deps.mongo_client.guild.analytics_events.insert_one({"guild_id": "171"})
    deps.mongo_client.events[FEATURE].insert_one({"guild_id": "171"})
    deps.mongo_client.traces.runs.insert_one({"trace_id": "abc123", "guild_id": "171"})
    opened_and_completed("172", "s172")
    await analytics.flush()

    await admin.forget_guild(guild_id="171")

    left = {
        f"{database}.{name}": deps.mongo_client[database][name].count_documents(
            {"guild_id": "171"}
        )
        + deps.mongo_client[database][name].count_documents({"_id": "171"})
        for database, name in (
            ("events", "changes"),
            ("events", "activity"),
            ("events", "interactions"),
            ("events", FEATURE),
            ("guild", "analytics_events"),
            ("guild", "blocked_links"),
            ("analytics", "counts"),
            ("analytics", "lifetime"),
            ("traces", "runs"),
        )
    }
    assert left == {name: 0 for name in left}, left
    assert deps.mongo_client.analytics.lifetime.find_one({"_id": "172"})
    assert deps.mongo_client.events.interactions.count_documents({"guild_id": "172"})


def runs(recorded):
    """The props of every `command.finished` recorded, with the run's feature."""
    return [
        {**event["props"], "cog": event["cog"]}
        for event in recorded
        if event["type"] == "command.finished"
    ]


async def open_and_stop_by_idle(scenario_factory, deps):
    scenario = await scenario_factory(locale=LOCALE).start("block_links")
    await scenario.confirm()
    await scenario.leave()


async def open_and_stop_by_a_restart(scenario_factory, deps):
    scenario = await scenario_factory(locale=LOCALE).start("block_links")
    await scenario.confirm()
    await scenario.stop()


def opened_from_a_card(scenario_factory):
    """A scenario whose commands open from a card with a Voltar back to it, as
    /configurar's rows open them."""

    async def came_from():
        view = discord.ui.LayoutView()
        view.add_item(discord.ui.Container(discord.ui.TextDisplay("came from")))
        return view

    return scenario_factory(locale=LOCALE).open_from(
        discord.ui.LayoutView(), source="setup_dashboard", back=came_from
    )


async def open_and_go_back(scenario_factory, deps):
    scenario = await opened_from_a_card(scenario_factory).start_command("block_links")
    await scenario.go_back()


async def open_the_panel_and_go_back(scenario_factory, deps):
    scenario = opened_from_a_card(scenario_factory)
    seed_document(deps, "block_links", ENABLED)
    await scenario.start_command("block_links")
    await scenario.go_back()


async def open_twice_and_leave_the_first(scenario_factory, deps):
    guild = create_guild()
    first = await scenario_factory(locale=LOCALE, guild=guild).start("block_links")
    await scenario_factory(locale=LOCALE, guild=guild).start("block_links")
    await first.leave()


async def refuse_twice_and_leave(scenario_factory, deps):
    scenario = await scenario_factory(locale=LOCALE).start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("customize:exceptions")
    await scenario.click("customize:own_links")
    await type_link(scenario, "não é um link")
    await type_link(scenario, "também não")
    await scenario.leave()


async def refuse_a_member(scenario_factory, deps):
    await scenario_factory(locale=LOCALE).click_custom_id("ka:permissions:")


@pytest.mark.regression
async def test_a_command_that_answers_leaves_one_run_that_ran(
    scenario_factory, analytics_events, deps
):
    """Broke as: a run was only an event kept 90 days, so who ran what and how it
    ended was gone after three months.
    Shared behaviour: `Events.on_app_command_completion`, the one seam every slash
    command and context menu passes once it answered.
    Exposed by: /help, a plain command with no form.
    Guaranteed: one run of /help is one `command.finished`, which says it was a
    slash command that ran.
    """
    from app.commands.help.cog import Help

    scenario = scenario_factory(locale=LOCALE)
    await scenario.run_command(Help.help, Help(deps.bot))

    [run] = runs(analytics_events)
    assert (run["kind"], run["source"], run["outcome"]) == ("slash", "slash", "ran")
    assert run["command"]


@pytest.mark.regression
async def test_an_abandoned_setup_leaves_one_run_that_says_where_it_stopped(
    scenario_factory, deps, analytics_events
):
    """Broke as: an abandoned setup said only its step key, never which step of how
    many, so where setups die could not be told from how long they are.
    Shared behaviour: `journey.finalize`, which records the run of a form session.
    Exposed by: block links left on its card.
    Guaranteed: the run names the step it stopped on, its place and how many steps
    the form walks.
    """
    from app.forms.form.form_yaml import registry

    await open_and_stop_by_idle(scenario_factory, deps)

    [run] = runs(analytics_events)
    steps = [step.key for step in registry.get("block_links").steps]
    assert (run["kind"], run["outcome"], run["reason"]) == ("setup", "given_up", "idle")
    assert run["steps_total"] == len(steps)
    assert run["step_index"] == steps.index(run["step_key"])
    assert run["cog"] == "block_links"


async def test_a_log_card_counts_the_steps_of_a_form_from_1(
    scenario_factory, deps, analytics_events
):
    """Broke as: the log cards wrote the recorded index as the step's number, so a form
    left on its last step read "step 2 of 3" and one left on its first said no number.
    Shared behaviour: `log_cards.step_place`, which every log card that tells where a
    form stopped goes through.
    Exposed by: welcome messages left on its review, on the day card.
    Guaranteed: a card counts the steps of a form from 1, the first and the last too.
    """
    await open_and_stop_by_idle(scenario_factory, deps)

    [event] = [one for one in analytics_events if one["type"] == "command.finished"]
    left = log_cards.run_of(event)
    total = event["props"]["steps_total"]

    told = {
        index: log_cards.step_place(replace(left, step_index=index))
        for index in (0, total - 1)
    }

    place = f"{left.step}, step {event['props']['step_index'] + 1} of {total}"
    assert log_cards.stop_line(left) == f"Stopped at {place}"
    assert told == {
        0: f"{left.step}, step 1 of {total}",
        total - 1: f"{left.step}, step {total} of {total}",
    }


@pytest.mark.regression
@pytest.mark.parametrize(
    ("walk", "outcome", "reason"),
    [
        pytest.param(open_and_stop_by_idle, "given_up", "idle", id="idle"),
        pytest.param(open_and_stop_by_a_restart, "given_up", "restart", id="restart"),
        pytest.param(open_and_go_back, "given_up", "went_back", id="went_back"),
        pytest.param(
            open_the_panel_and_go_back,
            "given_up",
            "closed_no_change",
            id="closed_no_change",
        ),
        pytest.param(
            open_twice_and_leave_the_first, "given_up", "superseded", id="superseded"
        ),
        pytest.param(refuse_twice_and_leave, "given_up", "refused", id="refused"),
        pytest.param(refuse_a_member, "stopped", "no_permission", id="no_permission"),
    ],
)
async def test_each_stop_leaves_its_own_reason_on_the_run(
    scenario_factory, deps, analytics_events, walk, outcome, reason
):
    """Broke as: a restart read as a timeout, and a second session, a member
    refused or a setup left after refusals left no trace of why the run stopped.
    Shared behaviour: the run each seam records (`journey.finalize`,
    `Runtime.interrupt`, `refuse_member`).
    Exposed by: block links' setup and a routed admin button.
    Guaranteed: the first run recorded names how it ended and why.
    """
    await walk(scenario_factory, deps)

    first = runs(analytics_events)[0]
    assert (first["outcome"], first["reason"]) == (outcome, reason)


@pytest.mark.regression
async def test_a_setup_left_after_two_refusals_names_the_last_one(
    scenario_factory, deps, analytics_events
):
    """Broke as: the end of a setup said nothing of the refusals before it, so a
    field that drives people away could not be found.
    Shared behaviour: `Friction` in the adapter and the run of `journey.finalize`.
    Exposed by: block links' own link, refused twice.
    Guaranteed: the run counts the refusals on its last step and names the last
    error and its field, never the value.
    """
    await refuse_twice_and_leave(scenario_factory, deps)

    run = runs(analytics_events)[0]
    assert run["refusals"] == 2
    assert (run["last_refusal"], run["last_refusal_field"]) == (
        "link-not-recognized",
        "link",
    )
    assert "também não" not in str(run)


def admin_scenario(scenario_factory):
    """A scenario whose member is an admin of the server."""
    guild = create_guild()
    admin = create_member(guild, id=555, name="Admin")
    admin.guild_permissions = discord.Permissions.all()
    return scenario_factory(locale=LOCALE, guild=guild, user=admin)


async def configure_with_no_option(scenario_factory, deps):
    from app.commands.setup.cog import Setup

    scenario = admin_scenario(scenario_factory)
    await scenario.run_command(Setup.setup, Setup(deps.bot))


async def configure_by_its_option(scenario_factory, deps):
    from app.commands.setup.cog import Setup

    scenario = admin_scenario(scenario_factory)
    await scenario.run_command(Setup.setup, Setup(deps.bot), "block_links")
    await scenario.leave()


async def click_a_greetings_feature_button(scenario_factory, _deps):
    from app.commands.setup.service import SetupButton

    scenario = admin_scenario(scenario_factory)
    greeting = discord.ui.View()
    greeting.add_item(
        SetupButton("block_links", "Links", "🔗", "greetings:setup:block_links")
    )
    scenario.post(greeting)
    await scenario.click("greetings:setup:block_links")
    await scenario.leave()


async def open_the_panel_from_its_activation(scenario_factory, deps):
    scenario = admin_scenario(scenario_factory)
    seed_document(deps, "block_links", ENABLED)
    await scenario.click_custom_id("k:block_links-0:1:open_panel:block_links")
    await scenario.leave()


async def click_a_routed_button(scenario_factory, _deps):
    await scenario_factory(locale=LOCALE).click_custom_id("ka:report_problem:/ping")


async def run_a_context_menu(_scenario_factory, _deps):
    from app.core.events import Events

    async def answered(
        _interaction: discord.Interaction, _message: discord.Message
    ) -> None:
        return None

    menu = discord.app_commands.ContextMenu(name="Translate", callback=answered)
    guild = create_guild()
    interaction = MockInteraction(user=create_member(guild), guild=guild)
    interaction.command = menu
    interaction.type = discord.InteractionType.application_command
    events = Events(SimpleNamespace())
    await events.on_interaction(interaction)
    await events.on_app_command_completion(interaction, menu)


async def type_a_prefix_command(scenario_factory, deps):
    from app.core.events import Events
    from app.core.servers import default_prefix
    from tests.mocks.discord import create_message

    scenario = scenario_factory(locale=LOCALE)
    channel = scenario.guild.text_channels[0]
    await Events(deps.bot).on_message(
        create_message(channel, scenario.user, f"{default_prefix()}ping")
    )


@pytest.mark.regression
@pytest.mark.parametrize(
    ("walk", "kind", "source"),
    [
        pytest.param(configure_with_no_option, "slash", "slash", id="configurar"),
        pytest.param(configure_by_its_option, "setup", "setup_option", id="option"),
        pytest.param(
            click_a_greetings_feature_button, "setup", "greeting_button", id="greeting"
        ),
        pytest.param(
            open_the_panel_from_its_activation,
            "panel",
            "activation_button",
            id="panel_button",
        ),
        pytest.param(
            click_a_routed_button, "action", "message_action", id="routed_button"
        ),
        pytest.param(run_a_context_menu, "context_menu", "context_menu", id="menu"),
        pytest.param(type_a_prefix_command, "prefix", "prefix", id="prefix"),
    ],
)
async def test_each_entry_point_leaves_its_own_source_on_the_run(
    scenario_factory, deps, analytics_events, walk, kind, source
):
    """Broke as: /configurar's option, a routed button on a message, a context menu
    and a prefix command all read as `slash`, and no run kept where it came from for
    good, so how people reach Keiko could not be told apart.
    Shared behaviour: `mark_source` where each entry starts, read by the run each
    seam records.
    Exposed by: /configurar alone and on block links, a greeting's feature button,
    the activation's Abrir painel, the report button, a message menu and a prefix
    command.
    Guaranteed: the run says which kind of entry it was and where it came from.
    """
    await walk(scenario_factory, deps)

    first = runs(analytics_events)[0]
    assert (first["kind"], first["source"]) == (kind, source)


@pytest.mark.regression
@pytest.mark.parametrize(
    ("button", "source"),
    [("help", "help_button"), ("commands", "commands_button")],
)
async def test_the_two_help_screens_name_their_own_configure_button(
    scenario_factory, analytics_events, button, source
):
    """Broke as: /ajuda's Configurar and /comandos' Configurar both said
    `help_button`, so which help screen leads people to configure Keiko was lost.
    Shared behaviour: `mark_source` on the button each help screen draws.
    Exposed by: the Configurar button of /ajuda and of /comandos.
    Guaranteed: the dashboard each one opens records its own source.
    """
    from app.commands.help.service import send_commands, send_help

    guild = create_guild()
    admin = create_member(guild, id=555, name="Admin")
    admin.guild_permissions = discord.Permissions.all()
    scenario = scenario_factory(locale=LOCALE, guild=guild, user=admin)
    await scenario.run({"help": send_help, "commands": send_commands}[button])
    await scenario.click(ml("setup.ui.buttons.dashboard.label", LOCALE))

    opened = [
        event["props"]["source"]
        for event in analytics_events
        if event["type"] == "dashboard.opened"
    ]
    assert opened == [source]


@pytest.mark.regression
async def test_a_setup_that_cannot_save_leaves_a_failed_run(
    scenario_factory, analytics_events, monkeypatch
):
    """Broke as: a failed save was only `feature.commit_failed`, kept 90 days, so a
    run that broke on save was gone from the run log.
    Shared behaviour: the run `close_journey` records for a session that failed.
    Exposed by: birthdays' setup confirmed while the database refuses writes.
    Guaranteed: the run says it failed, why and with which error.
    """
    from app.data import data
    from tests.behavioral.flows import birthdays

    scenario = await birthdays.open_setup(scenario_factory, LOCALE)
    await scenario.confirm()
    await birthdays.complete_settings_card(scenario)

    async def refused(*_args, **_kwargs):
        raise RuntimeError("the database is down")

    for write in ("set_cog_state", "update_cog_if_unchanged", "update_cog_by_guild"):
        monkeypatch.setattr(data().guild_cogs, write, refused)
    await scenario.confirm()

    [run] = runs(analytics_events)
    assert (run["outcome"], run["reason"]) == ("failed", "failed")
    assert run["error_type"]


def clicks(recorded):
    """The controls of every `component.clicked` recorded."""
    return [
        event["props"]["control"]
        for event in recorded
        if event["type"] == "component.clicked"
    ]


@pytest.mark.regression
@pytest.mark.parametrize(
    ("custom_id", "control"),
    [
        ("ka:report_problem:/ping", ["action:report_problem"]),
        ("ks:server_day:2026-12-11", ["select:server_day"]),
        ("ka:next_day_page:2026-12-11:2", ["action:next_day_page"]),
        ("journey:refresh:block_links-1", []),
        ("k:block_links-1:3:done:link_settings", []),
        ("3f2b0c1e9d8a7b6c5d4e3f2a1b0c9d8e", []),
    ],
)
async def test_a_click_outside_a_form_is_recorded_by_its_control(
    analytics_events, custom_id, control
):
    """Broke as: action buttons on messages, the persistent buttons and every view
    outside a form recorded no click, so what people press could not be counted.
    Shared behaviour: `Events.on_interaction` and `analytics.resolve_control`.
    Exposed by: a routed button, a routed select, the journey's refresh, a form's
    control and a view's random id.
    Guaranteed: a click outside a form is one `component.clicked` named by its
    control, and a form's click or an id no item names records none here.
    """
    from app.core.events import Events

    guild = create_guild()
    interaction = MockInteraction(user=create_member(guild), guild=guild)
    interaction.type = discord.InteractionType.component
    interaction.data = {"custom_id": custom_id}
    interaction.command = None

    await Events(SimpleNamespace()).on_interaction(interaction)

    assert clicks(analytics_events) == control


@pytest.mark.regression
async def test_a_page_turn_of_a_generic_view_is_recorded_by_its_button(
    scenario_factory, analytics_events
):
    """Broke as: the views of app/ui draw items with random ids, so their clicks
    were never counted. Shared behaviour: `analytics.clicked` in `PaginationView`.
    Exposed by: /comandos, paged. Guaranteed: each page turn is one
    `component.clicked` named after its button in the design catalog."""
    from app.commands.help.service import send_commands

    guild = create_guild()
    admin = create_member(guild, id=555, name="Admin")
    admin.guild_permissions = discord.Permissions.all()
    scenario = scenario_factory(locale=LOCALE, guild=guild, user=admin)
    await scenario.run(send_commands)
    await scenario.click(">")

    assert clicks(analytics_events) == ["next_page"]
