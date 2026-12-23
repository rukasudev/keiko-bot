"""Operational metrics: closed labels, never an id.

Grafana reads these, so a label that can take any value is a series per value,
and a guild or user id as a label is both a privacy leak and an unbounded
number of series. Every label here comes from a fixed list, and the dashboard and
the alerts kept in `docs/grafana/` read only metrics the process exports.
"""

import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import discord
import pytest
from prometheus_client import REGISTRY
from prometheus_client.process_collector import ProcessCollector

from app import integrations
from app.constants import Dependencies
from app.core import analytics, debug_logs, log_cards, metrics
from app.core.threads import to_thread
from app.forms.discord.observability import RUN_OUTCOMES
from app.integrations import failure_reason
from app.integrations.kick.client import KickAPIError, KickClient
from app.integrations.twitch.client import REVOCATION_REASONS, record_revocation
from app.integrations.youtube import hub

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
        metrics.RUNS,
        metrics.SETUPS,
        metrics.SERVER_CHANGES,
        metrics.SUBSCRIPTION_FAILURES,
        metrics.LOG_DELIVERY_FAILURES,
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
        "flow_links",
        "flow_cards",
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


@pytest.fixture
def observed():
    """The launch counters watching what analytics records, as the heartbeat wires them."""
    analytics.register_observer(metrics.observe)
    yield
    analytics.unregister_observer(metrics.observe)


@pytest.mark.parametrize(
    ("props", "labels"),
    [
        (
            {"kind": "slash", "source": "help_button", "outcome": "failed"},
            {"outcome": "failed", "source": "help_button"},
        ),
        (
            {"kind": "prefix", "source": "prefix", "outcome": "ran"},
            {"outcome": "ran", "source": "prefix"},
        ),
        (
            {"kind": "action", "source": "a_typed_place", "outcome": "a_new_outcome"},
            {"outcome": "other", "source": "other"},
        ),
    ],
)
def test_a_run_is_counted_by_how_it_ended_and_its_source(observed, props, labels):
    """Every run's end is one count by its outcome and its source; a value outside
    their lists reads `other`, so no value opens a series of its own."""
    before = sample("keiko_runs_total", **labels)

    analytics.record("command.finished", guild_id="1", cog="help", props=props)

    assert sample("keiko_runs_total", **labels) == before + 1


def test_every_outcome_a_run_card_names_is_a_label_of_its_own():
    """A run that ends in a new outcome gets its card and its count together."""
    outcomes = set(get_args(metrics.RunOutcome))

    assert set(log_cards.RUN_TITLES) == outcomes
    assert set(RUN_OUTCOMES.values()) <= outcomes


def sum_of(name, **labels):
    """Every series of `name` whose labels include `labels`, added up."""
    return sum(
        series.value
        for metric in REGISTRY.collect()
        for series in metric.samples
        if series.name == name and labels.items() <= series.labels.items()
    )


async def test_a_setup_counts_as_finished_or_given_up_and_a_panel_never(deps, observed):
    """A setup saved counts as finished, a setup left alone as given up, and a
    panel left alone adds to the runs it ended but never to the setups."""
    from tests.behavioral.flows import roles
    from tests.behavioral.harness.driver import FormScenario
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    scenario = FormScenario(
        guild=guild,
        user=create_member(guild, id=555, name="Tester"),
        locale="pt-br",
        mongo=deps.mongo_client,
    )
    setups = {
        outcome: sample("keiko_setups_total", outcome=outcome)
        for outcome in ("finished", "given_up")
    }
    runs_given_up = sum_of("keiko_runs_total", outcome="given_up")

    await scenario.start(roles.FORM)
    await scenario.leave()
    await scenario.start(roles.FORM)
    await scenario.confirm()
    await roles.done_with_member_roles(scenario)
    await scenario.confirm()
    await scenario.cancel()
    await scenario.start(roles.FORM)
    await scenario.leave()

    assert sample("keiko_setups_total", outcome="finished") == setups["finished"] + 1
    assert sample("keiko_setups_total", outcome="given_up") == setups["given_up"] + 1
    assert sum_of("keiko_runs_total", outcome="given_up") == runs_given_up + 2


@pytest.mark.parametrize(("kind", "counted"), [("setup", 1), ("panel", 0)])
def test_a_setup_whose_save_failed_counts_as_failed_and_a_panel_never(
    observed, kind, counted
):
    before = sample("keiko_setups_total", outcome="failed")

    analytics.record(
        "command.finished",
        guild_id="1",
        cog="default_roles",
        props={"kind": kind, "source": "setup_dashboard", "outcome": "failed"},
    )

    assert sample("keiko_setups_total", outcome="failed") == before + counted


@pytest.mark.parametrize(
    ("event", "change"), [("guild.joined", "joined"), ("guild.removed", "left")]
)
def test_a_server_joining_or_leaving_is_counted(observed, event, change):
    before = sample("keiko_server_changes_total", change=change)

    analytics.record(event, guild_id="921659827523051530")

    assert sample("keiko_server_changes_total", change=change) == before + 1


class KickWithoutAnId:
    """Kick granting a token, then answering a subscription with no id."""

    def post(self, url, **_options):
        body = (
            {"access_token": "kick-token", "expires_in": 3600}
            if "token" in url
            else {"data": [{"error": "not allowed"}]}
        )
        return SimpleNamespace(status_code=200, json=lambda: body)


def failures(platform, reason):
    """The subscriptions `platform` would not make, renew or keep for `reason`."""
    labels = {"platform": platform, "reason": reason}
    return sample("keiko_subscription_failures_total", **labels)


async def test_every_reason_a_platform_records_is_counted_as_itself(
    deps, youtube, observed, monkeypatch
):
    """Each reason a record site types, and Twitch's own revocation statuses, is a
    series of its own, by platform, never `other`; the account is never a label."""
    youtube.add_channel("UC-pewdiepie", "PewDiePie", custom_url="@pewdiepie")
    monkeypatch.setattr(youtube, "subscribe_to_new_video_event", lambda _channel: None)
    monkeypatch.setattr(integrations, "requests", KickWithoutAnId())
    monkeypatch.setattr(deps.bot.config, "KICK_CLIENT_ID", "kick-id", raising=False)
    monkeypatch.setattr(deps.bot.config, "KICK_CLIENT_SECRET", "secret", raising=False)
    lapsed = datetime.now(timezone.utc) - timedelta(days=30)
    renewal = hub.Renewal("pewdiepie", "renewal-1", created_at=lapsed)
    late = hub.HubAnswer(hub.HubOutcome.TRY_LATER, "the hub answered 503", 503)
    expected = [
        ("youtube", "unconfigured"),
        ("youtube", "denied"),
        ("youtube", "expiring"),
        ("kick", "refused"),
        ("twitch", "user_removed"),
        ("twitch", "revoked"),
    ]
    before = {pair: failures(*pair) for pair in expected}
    others = sum_of("keiko_subscription_failures_total", reason="other")

    await hub.follow_channel("pewdiepie", "video")
    await to_thread(hub.record_denial, "UC-never-followed")
    now = datetime.now(timezone.utc)
    await to_thread(
        hub.report_a_coming_lapse, renewal, "renewal-1", now, late, ["video"]
    )
    with pytest.raises(KickAPIError):
        KickClient(deps.bot).subscribe_live_status(676)
    for status in ("user_removed", "a_status_twitch_adds_later"):
        record_revocation({"status": status, "condition": {"broadcaster_user_id": "9"}})

    assert {pair: failures(*pair) - before[pair] for pair in expected} == dict.fromkeys(
        expected, 1
    )
    assert sum_of("keiko_subscription_failures_total", reason="other") == others


def test_every_reason_a_platform_answers_with_is_a_label_of_its_own():
    reasons = set(get_args(metrics.SubscriptionFailure))
    answered = {failure_reason(status) for status in (None, 401, 404, 429, 503)}

    assert answered | REVOCATION_REASONS <= reasons


def test_a_part_outside_the_list_is_counted_as_other(capsys):
    """A log delivery named outside the list still counts, as `other`, and still
    says so on stderr."""
    before = sample("keiko_log_delivery_failures_total", part="other")

    debug_logs.report_flush_failure(ConnectionError("down"), "a_typed_part")

    assert sample("keiko_log_delivery_failures_total", part="other") == before + 1
    assert "failed: ConnectionError: down" in capsys.readouterr().err


LAUNCH_LABELS = {
    "keiko_runs_total": {
        "outcome": {*get_args(metrics.RunOutcome), "other"},
        "source": {*analytics.sources_catalog(), "other"},
    },
    "keiko_setups_total": {"outcome": set(get_args(metrics.SetupOutcome))},
    "keiko_server_changes_total": {"change": set(get_args(metrics.ServerChange))},
    "keiko_subscription_failures_total": {
        "platform": {*Dependencies.NAMES, "other"},
        "reason": {*get_args(metrics.SubscriptionFailure), "other"},
    },
    "keiko_log_delivery_failures_total": {
        "part": {*get_args(metrics.LogDelivery), "other"}
    },
}


def launch_series():
    """Every series the launch counters hold now, as its name and its labels."""
    return [
        (series.name, tuple(sorted(series.labels.items())))
        for metric in REGISTRY.collect()
        for series in metric.samples
        if series.name in LAUNCH_LABELS
    ]


def test_the_launch_counters_carry_only_their_closed_labels(observed):
    """Whatever the events said, every series of the launch counters names a value
    of its label's list, `other` included, never an id."""
    analytics.record(
        "command.finished",
        guild_id="1",
        props={"kind": "setup", "source": "921659827523051530", "outcome": "given_up"},
    )
    analytics.record(
        "subscription.failed",
        props={
            "platform": "twitch",
            "reason": "streamer-typed-name",
            "account_id": "9",
        },
    )
    analytics.record("guild.joined", guild_id="921659827523051530")
    debug_logs.report_flush_failure(ConnectionError("loki is down"))

    found = launch_series()
    assert {name for name, _labels in found} == set(LAUNCH_LABELS)
    for name, labels in found:
        for label, value in labels:
            assert value in LAUNCH_LABELS[name][label], (name, label, value)


def test_every_launch_series_exists_at_zero_before_its_first_count():
    """A restart leaves no series missing, so the first failure after it shows in
    `increase()` and `rate()`; at most 367 series, one per combination of labels."""
    metrics.watch_launch()

    found = launch_series()
    combinations = sum(
        math.prod(len(values) for values in labels.values())
        for labels in LAUNCH_LABELS.values()
    )
    assert len(set(found)) == combinations == 367
    nobody_counts = {"platform": "mongo", "reason": "denied"}
    assert (
        REGISTRY.get_sample_value("keiko_subscription_failures_total", nobody_counts)
        == 0.0
    )


GRAFANA = Path(__file__).resolve().parent.parent / "docs" / "grafana"
PROMQL_WORDS = {
    "and",
    "avg",
    "by",
    "count",
    "count_over_time",
    "histogram_quantile",
    "ignoring",
    "increase",
    "max",
    "min",
    "on",
    "or",
    "rate",
    "sum",
    "unless",
    "without",
}


def every_panel(panels):
    """Each panel of the dashboard, the ones a collapsed row holds included."""
    for panel in panels:
        yield panel
        yield from every_panel(panel.get("panels", ()))


def queries():
    """Every query the dashboard and the alerts send, with the kind of data source
    it goes to."""
    dashboard = json.loads((GRAFANA / "keiko-launch.json").read_text())
    alerts = json.loads((GRAFANA / "keiko-launch-alerts.json").read_text())
    kinds = {"${KEIKO_PROMETHEUS_UID}": "prometheus", "${KEIKO_LOKI_UID}": "loki"}
    found = [
        (target["datasource"]["type"], target["expr"])
        for panel in every_panel(dashboard["panels"])
        for target in panel.get("targets", ())
    ]
    found += [
        (kinds[query["datasourceUid"]], query["model"]["expr"])
        for group in alerts["groups"]
        for rule in group["rules"]
        for query in rule["data"]
        if query["datasourceUid"] != "__expr__"
    ]
    return found


def metric_names(expr):
    """The metrics a PromQL expression reads: what is left once its label matchers,
    ranges, grouping clauses and functions are taken out."""
    bare = re.sub(r"\{[^}]*\}|\[[^\]]*\]", " ", expr)
    bare = re.sub(r"\b(?:by|without|on|ignoring)\s*\([^)]*\)", " ", bare)
    return set(re.findall(r"(?<![\w.])[a-zA-Z_:][\w:]*", bare)) - PROMQL_WORDS


SAMPLES = {"counter": ("_total",), "histogram": ("_bucket", "_count", "_sum")}


def exported_names(tmp_path):
    """Every sample name the process exports: the registry's, and what the process
    collector exports on Linux, read from a stand-in for `/proc`."""
    (tmp_path / "self" / "fd").mkdir(parents=True)
    (tmp_path / "stat").write_text("btime 1700000000\n")
    (tmp_path / "self" / "stat").write_text("1 (python) S " + "1 " * 49 + "\n")
    (tmp_path / "self" / "limits").write_text("Max open files 1024 4096 files\n")
    process = ProcessCollector(proc=str(tmp_path), registry=None)
    return {
        family.name + suffix
        for family in [*REGISTRY.collect(), *process.collect()]
        for suffix in SAMPLES.get(family.type, ("",))
    }


def test_the_dashboard_and_the_alerts_read_only_metrics_the_process_exports(
    tmp_path,
):
    """A metric renamed, or a typo in a panel, would draw an empty panel or an alert
    that never fires; every Loki query reads the stream the bot pushes to."""
    from app.core import monitoring  # noqa: F401

    exported = exported_names(tmp_path)
    stream = debug_logs.entry_of(
        {"level": "INFO", "source": "slash", "env": "prod"}
    ).labels
    read = queries()

    assert {kind for kind, _expr in read} == {"prometheus", "loki"}
    for kind, expr in read:
        if kind == "prometheus":
            assert metric_names(expr) <= exported, expr
            continue
        for selector in re.findall(r"\{([^}]*)\}", expr):
            matchers = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', selector))
            assert set(matchers) <= set(stream), expr
            assert matchers["app"] == stream["app"], expr
