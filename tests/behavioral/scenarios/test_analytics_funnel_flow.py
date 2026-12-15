"""Behavioral scenarios: what a real configuration flow reports.

These drive the real engine and assert the product events that come out of it.
The point of the architecture is that no command was instrumented — every event
below is produced by shared code, so a new YAML command inherits all of it.
"""

import pytest

from app.core import analytics
from tests.behavioral.flows import block_links

pytestmark = pytest.mark.behavioral

GUILD_ID = "123456789"


def events_named(recorded, name):
    return [event for event in recorded if event["type"] == name]


def names(recorded):
    return [event["type"] for event in recorded]


async def test_a_completed_setup_reports_the_whole_funnel(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    assert events_named(analytics_events, "feature.setup_opened")
    assert events_named(analytics_events, "setup.step_viewed")

    completed = events_named(analytics_events, "setup.completed")
    assert len(completed) == 1
    assert completed[0]["cog"] == "block_links"
    assert completed[0]["guild_id"] == GUILD_ID
    assert completed[0]["props"]["steps_viewed"] > 0
    assert completed[0]["props"]["duration_bucket"] == "<1m"

    assert events_named(analytics_events, "feature.enabled")
    await scenario.finish()


async def test_every_event_of_one_attempt_shares_a_session_id(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    sessions = {
        event["session_id"]
        for event in analytics_events
        if event["type"].startswith(("setup.", "feature.setup"))
    }
    assert len(sessions) == 1
    await scenario.finish()


async def test_the_origin_is_carried_from_the_entry_point_to_the_end(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    completed = events_named(analytics_events, "setup.completed")[0]
    assert completed["props"]["source"] == "slash"
    await scenario.finish()


async def test_steps_are_reported_with_their_key_and_action_not_their_answer(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    steps = events_named(analytics_events, "setup.step_viewed")
    assert steps
    for step in steps:
        assert step["props"]["step_key"]
        assert step["props"]["step_action"]
        assert "value" not in step["props"]
        assert "answer" not in step["props"]
    await scenario.finish()


async def test_no_typed_text_ever_reaches_an_event(
    scenario_factory, analytics_events, stored_lines
):
    """The privacy rule as an executable assertion, not documentation: a value Keiko
    accepted is in no event, the run's summary included, and in no log line."""
    secret = "meu servidor secreto convite discord.gg/xyz"

    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("customize:answer")
    await scenario.submit_modal({block_links.ANSWER_FIELD["pt-br"]: secret})
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    await scenario.finish()

    assert events_named(analytics_events, "command.finished")
    for event in analytics_events:
        for value in (event.get("props") or {}).values():
            assert secret not in str(value), event["type"]
    assert [line for line in stored_lines() if secret in line] == []


async def test_a_refused_value_reaches_only_its_refusal_event(
    scenario_factory, analytics_events, stored_lines
):
    """The one exception: a value Keiko refused is kept, cut at 100 characters, in
    its refusal event alone; the run names the field and the error, and no log line
    holds it."""
    secret = ("segredo do servidor " * 8)[:150]

    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click(block_links.EXCEPTIONS)
    await scenario.click(block_links.CUSTOM_LINKS)
    await block_links.type_link(scenario, secret)
    await scenario.leave()

    [refused] = events_named(analytics_events, "setup.validation_failed")
    assert refused["props"]["error_key"] == "link-not-recognized"
    assert refused["props"]["tried"] == secret[:100]
    others = [event for event in analytics_events if event is not refused]
    assert [event["type"] for event in others if secret[:20] in str(event)] == []
    [run] = events_named(analytics_events, "command.finished")
    assert run["props"]["last_refusal"] == "link-not-recognized"
    assert run["props"]["last_refusal_field"] == "link"
    assert [line for line in stored_lines() if secret[:20] in line] == []


async def test_every_click_of_a_setup_is_recorded_once_by_its_control(
    scenario_factory, analytics_events
):
    """A section, a sub-flow, a typed link, a Back inside the sub-flow and the
    review each leave one `form.clicked` named by the YAML's keys, with no payload,
    and the sub-flow its one `form.entered`."""
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click(block_links.EXCEPTIONS)
    await scenario.click(block_links.CUSTOM_LINKS)
    await block_links.type_link(scenario, "meusite.com.br")
    await scenario.go_back()

    clicks = events_named(analytics_events, "form.clicked")
    assert [click["props"]["control"] for click in clicks] == [
        "answer:form",
        "answer:link_settings",
        "section:exceptions",
        "section:own_links",
        "section:link",
        "answer:link",
        "back",
    ]
    assert all(click["trace_id"] for click in clicks)
    assert all("meusite" not in str(click["props"]) for click in clicks)
    [entered] = events_named(analytics_events, "form.entered")
    assert entered["props"]["mode"] == "add_item"
    await scenario.finish()


async def test_each_step_reports_how_long_it_was_on_screen(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    completed = events_named(analytics_events, "setup.step_completed")
    assert completed, "no step reported its time"

    for event in completed:
        assert event["props"]["step_key"]
        assert event["props"]["step_action"]

    measured = [
        completion for completion in completed if "ms_on_step" in completion["props"]
    ]
    assert measured, "at least the steps after the first must be measured"
    assert all(completion["props"]["ms_on_step"] >= 0 for completion in measured)

    steps_seen = {completion["props"]["step_key"] for completion in completed}
    assert "link_settings" in steps_seen
    await scenario.finish()


async def test_a_declared_option_is_recorded_but_a_typed_answer_is_not(
    scenario_factory, analytics_events
):
    """The card's `mode` comes from a list written in the YAML; the `answer`
    is typed. Only the first may ever be tabulated."""
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("customize:answer")
    await scenario.submit_modal(
        {block_links.ANSWER_FIELD["pt-br"]: "texto que ninguem deve ver"}
    )
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    for event in events_named(analytics_events, "setup.step_completed"):
        choice = event["props"].get("choice")
        assert "texto que ninguem deve ver" not in str(choice)

    await scenario.finish()


async def test_going_back_is_reported_and_counted(scenario_factory, analytics_events):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("customize:exceptions")
    await scenario.click("customize:own_links")
    await block_links.add_link(scenario, "youtube.com/watch?v=abc123")
    await scenario.click("back")

    assert events_named(analytics_events, "setup.step_back")
    await scenario.finish()


async def test_an_abandoned_setup_reports_no_completion(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.select_option("allow_all", target="mode")
    await scenario.leave()

    assert events_named(analytics_events, "setup.abandoned")
    assert not events_named(analytics_events, "setup.completed")
    assert not events_named(analytics_events, "feature.enabled")
    await scenario.finish()


async def test_back_to_the_intro_is_a_step_back_and_discards_nothing(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.select_option("allow_all", target="mode")
    await scenario.go_back()

    assert events_named(analytics_events, "setup.step_back")
    assert not events_named(analytics_events, "setup.discarded")
    assert not events_named(analytics_events, "setup.discard_recovered")
    await scenario.finish()


async def test_the_manager_reports_an_opening_not_a_setup(
    scenario_factory, analytics_events
):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    await scenario.finish()

    analytics_events.clear()

    cog_data = {"guild_id": GUILD_ID, "enabled": True, "mode": "block_all"}
    manager = await scenario_factory(locale="pt-br").start_manager(
        "block_links", cog_data
    )
    assert events_named(analytics_events, "feature.manager_opened")
    assert not events_named(analytics_events, "feature.setup_opened")
    await manager.finish()


async def test_analytics_failure_never_breaks_the_flow(scenario_factory, monkeypatch):
    """The requirement that made the queue lossy: a broken analytics writer costs an
    event, never a configuration."""

    def explode(*args, **kwargs):
        raise RuntimeError("analytics is down")

    monkeypatch.setattr(analytics, "_record", explode)

    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    scenario.expect_persisted(
        "guild", "block_links", {"guild_id": GUILD_ID}, {"enabled": True}
    )
    await scenario.finish()
