"""The /admin analytics screens.

The reason these are worth pinning: with fewer than a hundred guilds a
percentage without its population is misleading, and the churn screen exists
precisely to compare two tiny groups. The guard rails are part of the feature.
"""

import logging
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.commands.admin import analytics as admin_analytics
from app.commands.admin import service as admin
from app.core import analytics
from app.data import data, wait
from tests.generators.events import record_event, stored
from tests.generators.moderations import seed_cog
from tests.mocks.discord import MockInteraction, create_guild, create_member

pytestmark = pytest.mark.unit


def flush():
    wait(analytics.flush())


def complete_setup(guild_id, feature, session="s"):
    record_event(
        "feature.setup_opened",
        guild_id=guild_id,
        user_id="9",
        feature=feature,
        source="slash",
        session_id=session,
    )
    record_event(
        "setup.completed",
        guild_id=guild_id,
        user_id="9",
        feature=feature,
        source="slash",
        session_id=session,
        duration_ms=1000,
        steps_viewed=3,
    )


def test_the_friction_screen_ranks_the_steps_that_reject_people():
    for _ in range(3):
        record_event(
            "setup.validation_failed",
            guild_id="2",
            user_id="9",
            feature="block_links",
            session_id="s",
            step_key="custom_link",
            validation="validate_link",
            error_key="link-not-recognized",
        )
    record_event(
        "setup.validation_failed",
        guild_id="2",
        user_id="9",
        feature="reminders_birthday",
        session_id="s2",
        step_key="date",
        validation="validate_date",
        error_key="invalid-date",
    )
    flush()

    embed = wait(admin_analytics.build_friction_embed())
    assert embed.description.index("custom_link") < embed.description.index("date")
    assert "link-not-recognized" in embed.description


def test_the_churn_screen_refuses_to_read_a_tiny_population_as_a_conclusion():
    complete_setup("3", "block_links")
    record_event("guild.removed", guild_id="3", days_in_guild=5)
    flush()

    embed = wait(admin_analytics.build_churn_embed())
    assert "N=1" in embed.description
    assert "too small" in embed.description


def test_the_churn_screen_never_claims_a_cause():
    embed = wait(admin_analytics.build_churn_embed())
    assert "correlation, never cause" in embed.description


def test_the_guild_screen_tells_the_story_in_order():
    record_event("guild.joined", guild_id="4", returning=False)
    record_event(
        "guild.greeting_sent", guild_id="4", features_offered=4, channel_found=True
    )
    complete_setup("4", "welcome_messages")
    flush()

    embed = wait(admin_analytics.build_guild_journey_embed("4"))
    description = embed.description
    assert description.index("guild.joined") < description.index("guild.greeting_sent")
    assert description.index("guild.greeting_sent") < description.index(
        "setup.completed"
    )


def test_the_guild_screen_flags_a_greeting_nobody_could_see():
    record_event(
        "guild.greeting_sent", guild_id="5", features_offered=4, channel_found=False
    )
    flush()

    embed = wait(admin_analytics.build_guild_journey_embed("5"))
    assert "no writable channel" in embed.description


def test_the_guild_screen_says_when_the_server_last_got_a_delivery():
    """A server Keiko delivered to says how many days ago the last delivery was."""
    complete_setup("12", "welcome_messages")
    analytics.record_value("12", "welcome_messages")
    flush()

    embed = wait(admin_analytics.build_guild_journey_embed("12"))

    assert "Last delivery **0d** ago" in embed.description


def test_the_abandoned_screen_lists_configured_but_dead_features():
    complete_setup("6", "welcome_messages")
    flush()
    profile = wait(data().analytics_lifetime.find_lifetime("6"))
    profile["features"]["welcome_messages"]["completed_at"] = profile["features"][
        "welcome_messages"
    ]["completed_at"].replace(year=2020)

    embed = wait(admin_analytics.build_abandoned_embed())
    assert "welcome_messages" in embed.description


def test_forgetting_a_guild_removes_every_trace_of_it():
    complete_setup("7", "block_links")
    analytics.record_value("7", "block_links")
    analytics.record(
        "command.finished",
        guild_id="7",
        props={"command": "/help", "kind": "slash", "outcome": "ran"},
    )
    flush()

    assert wait(data().analytics_lifetime.find_lifetime("7"))
    assert wait(data().events_commands.find_by_guild("7"))
    record_event(
        "feature.paused",
        guild_id="7",
        user_id="9",
        feature="block_links",
        source="manager",
    )
    deleted = wait(admin.forget_guild("7"))

    assert deleted["profile"] == 1
    assert deleted["events"] >= 3
    assert wait(data().analytics_lifetime.find_lifetime("7")) is None
    assert stored("7") == []
    assert wait(data().analytics_counts.find_by_guild("7")) == []
    assert wait(data().events_commands.find_by_guild("7")) == []


def test_what_was_still_queued_for_a_forgotten_guild_never_comes_back(deps):
    """Broke as: /admin forget deleted what Mongo held, and the next flush wrote what
    the queue still held for the guild, its events, numbers and failed traces, so the
    guild was back a few seconds after the operator was told it was forgotten.

    Guaranteed: forgetting a guild writes the queued events and traces first, then
    deletes them with the rest, and the flush after it brings nothing back."""
    from app.core import trace

    trace.register_sink(trace.keep_run)
    complete_setup("7", "block_links")
    with trace.trace_scope("probe", guild_id="7", user_id="9") as unit:
        unit.add("the probe broke", logging.ERROR)

    wait(admin.forget_guild("7"))
    flush()

    assert stored("7") == []
    assert wait(data().analytics_lifetime.find_lifetime("7")) is None
    assert wait(data().analytics_counts.find_by_guild("7")) == []
    assert list(deps.mongo_client.traces.runs.find({"guild_id": "7"})) == []


def test_forgetting_one_guild_leaves_the_others_alone():
    complete_setup("8", "block_links")
    complete_setup("9", "block_links")
    flush()

    wait(admin.forget_guild("8"))

    assert wait(data().analytics_lifetime.find_lifetime("9"))
    assert stored("9")


async def test_every_section_of_insights_builds_without_data(deps):
    """The menu must open on a fresh install, not only once data exists."""
    for section in admin_analytics.insight_sections():
        embed = await section["build"]()
        assert embed.title
        assert embed.description


def test_the_sections_cover_the_commands_that_were_collapsed():
    keys = {section["key"] for section in admin_analytics.insight_sections()}
    assert {"dropoff", "friction", "abandoned", "funnel", "churn", "pipeline"} <= keys
    assert {"config", "timing"} <= keys, "the two new reports must be reachable"


def test_the_funnel_section_lists_every_feature_that_had_activity():
    complete_setup("20", "block_links")
    complete_setup("21", "welcome_messages")
    flush()

    description = wait(admin_analytics.build_all_funnels_embed()).description
    assert "block_links" in description
    assert "welcome_messages" in description
    assert "notifications_twitch" not in description


def test_the_settings_section_names_what_nobody_fills(deps):
    for index in range(6):
        seed_cog(
            deps.mongo_client,
            "welcome_messages",
            {
                "guild_id": str(index),
                "welcome_messages_channel": {"values": ["1"]},
                "welcome_custom_image": None,
            },
        )

    description = wait(admin_analytics.build_config_usage_embed()).description
    assert "welcome_custom_image" in description
    assert "0** of **6" in description


def test_the_timing_section_states_what_the_number_is_not():
    record_event(
        "setup.step_completed",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id="s",
        step_key="answer",
        step_action="modal",
        ms_on_step=45000,
    )
    flush()

    embed = wait(admin_analytics.build_step_timing_embed())
    assert "My response when blocking" in embed.description, (
        "reports must name the step the user saw, not its YAML key"
    )
    assert "not attention" in embed.description


def test_the_pipeline_screen_reports_what_was_dropped():
    record_event("nope.not_real", value=1)
    embed = wait(admin_analytics.build_pipeline_embed())
    assert "Unknown events: **1**" in embed.description


class Cache(list):
    """Discord's cache of servers, noting the thread of everyone who walks it."""

    def __init__(self, guilds, walkers):
        super().__init__(guilds)
        self.walkers = walkers

    def __iter__(self):
        self.walkers.append(threading.current_thread())
        return super().__iter__()


@pytest.mark.behavioral
@pytest.mark.regression
async def test_the_hub_walks_discords_cache_only_on_the_loop(deps):
    """/admin's hub reads Discord's cache only on the event loop that owns it.

    Reported in the v1 review of the loop and runtime PR: once the overview moved off the
    loop, the whole of it ran on a `keiko-io` thread, its walk over `bot.guilds` and each
    guild's channels included. discord.py changes that cache from the loop, so a server
    joining or a channel created during the walk could stop it with "dictionary changed size
    during iteration".

    Shared behaviour: `health_of` (`app/commands/admin/service.py`), behind the hub of
    `/admin`. Exposed by: the review of what moved to a thread.

    Guaranteed: the hub and its find read servers on the loop, and hand only the Mongo,
    Twitch and reminders reads to a thread.
    """
    from app.commands.admin.cog import Admin

    walkers = []
    guild = create_guild(id=4242, name="Busy server")
    server = SimpleNamespace(id=4242, name="Busy server", member_count=10)
    bot = SimpleNamespace(
        ready_time=datetime.now() - timedelta(hours=1),
        latency=0.05,
        guilds=Cache([server], walkers),
        get_guild=lambda guild_id: None,
        twitch=SimpleNamespace(get_subscriptions=lambda: {"data": []}),
        reminder=SimpleNamespace(get_reminders=lambda: {"data": []}),
        config=SimpleNamespace(
            APP_VERSION="v1.0.0", is_prod=lambda: False, ADMIN_GUILD_ID=4242
        ),
    )
    cog = Admin.__new__(Admin)
    cog.bot = bot
    interaction = MockInteraction(user=create_member(guild), guild=guild)
    interaction.command = SimpleNamespace(qualified_name="admin")

    await Admin.admin.callback(cog, interaction)
    await Admin.admin.callback(cog, interaction, "Busy")

    loop = threading.current_thread()
    assert walkers and all(walker is loop for walker in walkers), [
        walked.name for walked in walkers
    ]
    assert interaction.get_last_response()["type"] == "followup_send"
