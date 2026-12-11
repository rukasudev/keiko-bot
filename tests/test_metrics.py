"""Operational metrics: closed labels, never an id.

Grafana reads these, so a label that can take any value is a series per value,
and a guild or user id as a label is both a privacy leak and an unbounded
number of series. Every label here comes from a fixed list.
"""

from types import SimpleNamespace

import discord
import pytest
from prometheus_client import REGISTRY

from app.core import metrics

pytestmark = pytest.mark.unit


def sample(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


def discord_error(code):
    return discord.NotFound(
        SimpleNamespace(status=404, reason="Not Found"),
        {"code": code, "message": "Unknown interaction"},
    )


def test_an_interaction_is_counted_with_the_code_discord_answered():
    before = sample("keiko_interactions_total", outcome="failed", code="10062")

    metrics.record_interaction("failed", discord_error(10062))

    assert (
        sample("keiko_interactions_total", outcome="failed", code="10062") == before + 1
    )


def test_a_failure_that_is_not_discords_is_counted_without_a_code():
    before = sample("keiko_interactions_total", outcome="failed", code="")

    metrics.record_interaction("failed", KeyError("allowed_links"))

    assert sample("keiko_interactions_total", outcome="failed", code="") == before + 1


def test_an_answer_in_time_carries_no_code():
    before = sample("keiko_interactions_total", outcome="in_time", code="")

    metrics.record_interaction("in_time")

    assert sample("keiko_interactions_total", outcome="in_time", code="") == before + 1


def test_every_tick_is_kept_not_only_the_last_one():
    """A late tick followed by an on-time one still shows the late one."""
    late = "keiko_event_loop_lag_seconds_bucket"
    before = sample("keiko_event_loop_lag_seconds_count") - sample(late, le="1.0")

    metrics.record_loop_lag(2.5)
    metrics.record_loop_lag(0.01)

    after = sample("keiko_event_loop_lag_seconds_count") - sample(late, le="1.0")
    assert after == before + 1


def test_a_tick_that_woke_early_counts_as_on_time():
    on_time = sample("keiko_event_loop_lag_seconds_bucket", le="0.25")
    total = sample("keiko_event_loop_lag_seconds_sum")

    metrics.record_loop_lag(-0.004)

    assert sample("keiko_event_loop_lag_seconds_bucket", le="0.25") == on_time + 1
    assert sample("keiko_event_loop_lag_seconds_sum") == total


def test_the_build_info_names_the_running_version():
    metrics.record_build_info("v1.2.3")

    assert sample("keiko_build_info", version="v1.2.3") == 1.0


def test_a_refused_webhook_request_is_counted_by_route_and_status():
    before = sample(
        "keiko_webhook_refusals_total", route="/v1/webhooks/reminder", status="401"
    )

    metrics.record_webhook_refusal("/v1/webhooks/reminder", 401)

    assert (
        sample(
            "keiko_webhook_refusals_total", route="/v1/webhooks/reminder", status="401"
        )
        == before + 1
    )


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        (discord.InteractionType.application_command, "command"),
        (discord.InteractionType.component, "component"),
        (discord.InteractionType.modal_submit, "modal"),
        (None, "other"),
    ],
)
def test_an_interaction_is_timed_from_its_creation_to_its_first_answer(kind, label):
    """How much of Discord's three seconds an interaction had used when its first
    answer came back, by what the person did: a slash command, a click or a
    modal."""
    from datetime import datetime, timedelta, timezone

    bucket = "keiko_interaction_first_answer_age_seconds_bucket"
    before = {bound: sample(bucket, kind=label, le=bound) for bound in ("2.0", "3.0")}
    created = datetime.now(timezone.utc) - timedelta(seconds=2.4)

    metrics.record_first_answer(SimpleNamespace(type=kind, created_at=created))

    assert sample(bucket, kind=label, le="2.0") == before["2.0"]
    assert sample(bucket, kind=label, le="3.0") == before["3.0"] + 1


def _request(method, path):
    from yarl import URL

    return SimpleNamespace(method=method, url=URL(f"https://discord.com/api/v10{path}"))


@pytest.mark.parametrize(
    ("method", "path", "route"),
    [
        ("POST", "/interactions/12/tok/callback", "callback"),
        ("GET", "/webhooks/34/tok/messages/@original", "original_get"),
        ("POST", "/webhooks/34/tok", "followup_send"),
        ("PATCH", "/webhooks/34/tok/messages/56", "followup_edit"),
        ("PATCH", "/webhooks/34/tok/messages/@original", "followup_edit"),
        ("DELETE", "/webhooks/34/tok/messages/56", "followup_delete"),
        ("POST", "/channels/78/messages", "channel_send"),
        ("POST", "/attachments/refresh-urls", "attachments_refresh"),
        ("GET", "/guilds/90/members/12", "other"),
    ],
)
def test_a_request_to_discord_is_named_by_its_route_never_its_ids(method, path, route):
    assert metrics.discord_route(method, _request(method, path).url.path) == route


def test_each_interaction_counts_the_requests_it_sent_to_discord_by_route():
    """Every route is observed once per interaction, a route it never used as 0, so
    `_sum / _count` reads requests per interaction; a request outside any
    interaction is not counted."""
    name = "keiko_interaction_discord_requests"
    routes = ("callback", "followup_edit", "other")
    before = {
        route: (
            sample(f"{name}_sum", route=route),
            sample(f"{name}_count", route=route),
        )
        for route in routes
    }

    metrics.count_discord_request(_request("POST", "/interactions/1/t/callback"))
    with metrics.counting_discord_requests():
        metrics.count_discord_request(_request("POST", "/interactions/1/t/callback"))
        metrics.count_discord_request(_request("PATCH", "/webhooks/2/t/messages/3"))
        metrics.count_discord_request(_request("PATCH", "/webhooks/2/t/messages/3"))

    after = {
        route: (
            sample(f"{name}_sum", route=route),
            sample(f"{name}_count", route=route),
        )
        for route in routes
    }
    added = {
        route: (after[route][0] - before[route][0], after[route][1] - before[route][1])
        for route in routes
    }
    assert added == {"callback": (1, 1), "followup_edit": (2, 1), "other": (0, 1)}


def test_no_metric_is_labelled_by_a_guild_or_a_user():
    every_metric = (
        metrics.INTERACTIONS,
        metrics.LOOP_LAG,
        metrics.BUILD_INFO,
        metrics.WEBHOOK_REFUSALS,
        metrics.FIRST_ANSWER_AGE,
        metrics.INTERACTION_REQUESTS,
    )
    for metric in every_metric:
        assert not {"guild_id", "user_id", "guild", "user"} & set(metric._labelnames)


async def test_each_structure_that_can_grow_is_a_series_of_its_own(deps):
    """The sizes the memory alert reads: one closed label per structure, read at
    the scrape; a structure that cannot be read is NaN and the scrape goes on."""
    import math

    from app.core.monitoring import watch_held_entries
    from tests.behavioral.harness.driver import FormScenario
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    scenario = FormScenario(
        guild=guild,
        user=create_member(guild, id=555, name="Tester"),
        locale="pt-br",
        mongo=deps.mongo_client,
    )
    scenario.restart()
    await scenario.start("default_roles")
    bot = SimpleNamespace(
        cached_messages=["one", "two"],
        guilds=[SimpleNamespace(members=[1, 2, 3]), SimpleNamespace(members=[4])],
    )
    watch_held_entries(bot)

    assert sample("keiko_held_entries", structure="discord_messages") == 2
    assert sample("keiko_held_entries", structure="discord_members") == 4
    assert sample("keiko_held_entries", structure="form_sessions") == 1
    scenario.restart()
    structures = {
        series.labels["structure"]
        for metric in REGISTRY.collect()
        if metric.name == "keiko_held_entries"
        for series in metric.samples
    }
    assert structures == {
        "form_sessions",
        "journeys",
        "settings_cache",
        "images",
        "analytics_queue",
        "debug_logs_queue",
        "discord_messages",
        "discord_members",
        "recent_members",
        "looked_up_accounts",
        "tallies",
        "cooldowns",
        "levels_calls",
        "levels_call_days",
    }

    watch_held_entries(SimpleNamespace())

    assert math.isnan(
        REGISTRY.get_sample_value(
            "keiko_held_entries", {"structure": "discord_messages"}
        )
    )


def test_a_message_hook_counts_what_it_read_apart_from_what_it_counted():
    seen = sample("keiko_hook_messages_total", command="levels", outcome="seen")
    counted = sample("keiko_hook_messages_total", command="levels", outcome="counted")

    metrics.record_hook_message("levels", "seen")
    metrics.record_hook_message("levels", "seen")
    metrics.record_hook_message("levels", "counted")

    assert sample("keiko_hook_messages_total", command="levels", outcome="seen") == (
        seen + 2
    )
    assert (
        sample("keiko_hook_messages_total", command="levels", outcome="counted")
        == counted + 1
    )


def test_the_members_in_a_call_and_what_a_voice_hook_credits_are_counted():
    before = sample("keiko_voice_credited_total", command="levels", unit="xp")

    metrics.watch_voice_members("tests", lambda: 3)
    metrics.record_voice_credit("levels", "xp", 25)
    metrics.record_voice_credit("levels", "xp", 0)

    assert sample("keiko_voice_members", command="tests") == 3
    assert sample("keiko_voice_credited_total", command="levels", unit="xp") == (
        before + 25
    )
