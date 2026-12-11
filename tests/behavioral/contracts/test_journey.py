"""One configuration session is one Discord message, edited until it ends.

Before this, the log showed the invocation and nothing else: the steps, the
rejected value and the abandonment all happened inside button clicks, which
open no trace. This suite pins the message that replaced that.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.constants import Commands as constants
from app.core import analytics, journey
from app.core.trace import trace_scope
from app.data import wait
from tests.generators.events import age_events, record_event
from tests.helpers.loop import MIN_TICKS, TICK_SECONDS, slow, ticks_while

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("journey")]

SESSION = "sess01"


@pytest.fixture(autouse=True)
def journey_isolation():
    journey.clear()
    journey.set_publisher(None)
    yield
    journey.clear()
    journey.set_publisher(None)


@pytest.fixture
def published():
    """Captures every render the publisher was asked to do."""
    renders = []
    journey.set_publisher(
        lambda story: renders.append(
            {
                "id": story.id,
                "result": story.result,
                "lines": [line["message"] for line in story.lines],
                "finished": bool(story.finished_at),
                "is_journey": story.is_journey,
                "truncated": story.truncated,
            }
        )
    )
    return renders


def lines_now(session=SESSION):
    """The story as it stands, published or not."""
    story = journey.get(session)
    return [line["message"] for line in story.lines] if story else []


def start(**kwargs):
    return journey.open_journey(
        SESSION,
        "moderations block links",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        **kwargs,
    )


def event(name, session=SESSION, **props):
    return {
        "type": name,
        "session_id": session,
        "guild_id": "1",
        "actor": {"kind": "user", "id": "9"},
        "cog": "block_links",
        "props": {"source": "slash", **props},
        "ts": None,
    }


def test_opening_twice_reuses_the_same_story(published):
    first = start()
    second = start()

    assert first is second, (
        "a sub-form shares the session and must not open a second message"
    )


def test_the_session_starts_as_in_progress(published):
    start()
    assert published[-1]["result"] == "in progress"
    assert published[-1]["finished"] is False


def test_events_of_the_session_become_lines_in_order(published):
    start()
    journey.record(event("feature.setup_opened"))
    journey.record(event("setup.step_viewed", step_key="mode", step_action="options"))
    journey.record(
        event("setup.step_viewed", step_key="custom_links", step_action="roles")
    )

    assert lines_now() == [
        "setup opened",
        "step: Blocking mode (options)",
        "step: Allowed custom links (roles)",
    ], "step keys must render as the title the user actually saw"


def test_events_of_another_session_are_ignored(published):
    start()
    journey.record(
        event("setup.step_viewed", session="other", step_key="x", step_action="y")
    )

    assert lines_now() == []


def test_a_rejected_value_names_the_field_and_the_error_never_the_text(published):
    start()
    journey.record(
        event(
            "setup.validation_failed",
            step_key="custom_link",
            error_key="link-not-recognized",
            attempt_n=2,
        )
    )

    line = lines_now()[-1]
    assert "custom_link" in line
    assert "link-not-recognized" in line
    assert "try 2" in line


def test_an_edit_lists_the_fields_that_changed_and_no_values(published):
    start()
    journey.record(event("config.changed", changed_keys=["mode", "answer"]))

    line = lines_now()[-1]
    assert "`mode`" in line and "`answer`" in line
    assert journey.get(SESSION).last_action == "edited"


def test_an_edit_without_key_names_still_says_how_many_changed(published):
    start()
    journey.record(event("config.changed", changed_count=3))

    assert "3 field(s)" in lines_now()[-1]


@pytest.mark.parametrize(
    "event_name,action",
    [
        ("config.changed", "edited"),
        ("feature.paused", "paused"),
        ("feature.unpaused", "resumed"),
    ],
)
def test_a_panel_change_is_a_step_named_by_its_action(published, event_name, action):
    """The panel stays open after an edit, a pause and a resume, so each is a step
    of its story, which the panel closes when it ends, named by its last action."""
    start()
    journey.record(event(event_name))

    story = journey.get(SESSION)
    assert story is not None and story.finished_at is None
    assert story.result == "in progress"
    assert story.last_action == action


def test_a_rebuilt_panel_that_expired_after_a_pause_reads_as_paused(deps):
    from datetime import datetime, timedelta, timezone

    analytics.reset()
    journey.install()
    start()
    record_event(
        "feature.manager_opened",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
        enabled=True,
    )
    record_event(
        "feature.paused",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
    )
    wait(analytics.flush())
    journey.clear()

    age_events(deps.mongo_client, datetime.now(timezone.utc) - timedelta(hours=3))

    assert wait(journey.rebuild(SESSION)).result == "paused"


@pytest.mark.parametrize(
    "event_name,outcome",
    [
        ("setup.completed", "saved"),
        ("setup.discarded", "discarded"),
        ("setup.abandoned", "abandoned"),
        ("feature.disabled", "disabled"),
        ("feature.commit_failed", "failure"),
    ],
)
def test_each_terminal_event_closes_the_story_with_its_own_outcome(
    published, event_name, outcome
):
    start()
    journey.record(event(event_name, step_key="mode", steps_viewed=2))

    assert published[-1]["result"] == outcome
    assert published[-1]["finished"] is True
    assert journey.get(SESSION) is None, "a closed session must not keep collecting"


def test_finalizing_twice_does_not_reopen_or_duplicate(published):
    start()
    journey.record(event("setup.completed", steps_viewed=2))
    renders_after_close = len(published)

    journey.finalize(SESSION, "abandoned")

    assert len(published) == renders_after_close, (
        "a timeout firing after a save must not publish again"
    )


def test_lines_arriving_after_the_close_are_dropped(published):
    start()
    journey.record(event("setup.completed", steps_viewed=1))
    journey.record(event("setup.step_viewed", step_key="late", step_action="options"))

    assert "step: late (options)" not in published[-1]["lines"]


def test_an_event_with_no_sentence_adds_no_line(published):
    start()
    journey.record(event("setup.step_completed", step_key="mode", ms_on_step=100))

    assert lines_now() == []


def test_the_message_is_not_rewritten_on_every_step(published):
    """The Discord edit bucket is per channel, and every session in the bot
    shares one. Rewriting on each step would saturate that channel long before
    any single session was noisy, so the story is published when it opens and
    when it ends — the middle is a click away."""
    start()
    assert len(published) == 1, "opening posts the message"

    for index in range(10):
        journey.record(
            event("setup.step_viewed", step_key=f"s{index}", step_action="options")
        )

    assert len(published) == 1, "ten steps must not cost ten edits"

    journey.record(event("setup.completed", steps_viewed=10))
    assert len(published) == 2, "the outcome is worth one edit"


def test_a_failure_is_published_immediately(published):
    """The one thing not worth waiting for."""
    start()
    journey.record(event("setup.step_viewed", step_key="mode", step_action="options"))
    assert len(published) == 1

    journey.record(event("command.failed", error_type="TimeoutError"))
    assert len(published) == 2


def test_a_story_can_be_rebuilt_from_storage_for_the_refresh_button(deps):
    """Refreshing costs one read: the steps were never only in memory."""

    analytics.reset()
    journey.install()
    start()
    for step in ("mode", "custom_links"):
        record_event(
            "setup.step_viewed",
            guild_id="1",
            user_id="9",
            feature="block_links",
            source="slash",
            session_id=SESSION,
            step_key=step,
            step_action="options",
            step_index=1,
        )
    wait(analytics.flush())
    journey.clear()

    rebuilt = wait(journey.rebuild(SESSION))

    assert rebuilt is not None
    messages = [line["message"] for line in rebuilt.lines]
    assert "step: Blocking mode (options)" in messages
    assert "step: Allowed custom links (options)" in messages


def test_refreshing_a_stored_session_renders_without_a_timezone_clash(deps):
    """Regression: Mongo hands timestamps back without a timezone, while the
    trace clock is UTC-aware. Subtracting them raised TypeError inside the
    button callback, so the refresh silently failed and Discord showed the user
    an interaction timeout."""
    from app.logger import build_trace_embed

    analytics.reset()
    journey.install()
    start()
    record_event(
        "setup.step_viewed",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
        step_key="mode",
        step_action="options",
        step_index=1,
    )
    wait(analytics.flush())
    journey.clear()

    for document in deps.mongo_client.events.interactions._data:
        document["ts"] = document["ts"].replace(tzinfo=None)

    story = wait(journey.rebuild(SESSION))

    assert isinstance(story.duration_ms, int)
    assert build_trace_embed(story).description


def test_rebuilding_an_unfinished_session_reports_it_as_in_progress(deps):

    analytics.reset()
    journey.install()
    start()
    record_event(
        "setup.step_viewed",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
        step_key="mode",
        step_action="options",
        step_index=1,
    )
    wait(analytics.flush())

    assert wait(journey.rebuild(SESSION)).result == "in progress"


def test_rebuilding_a_session_whose_view_expired_says_abandoned(deps):
    from datetime import datetime, timedelta, timezone

    analytics.reset()
    journey.install()
    start()
    record_event(
        "setup.step_viewed",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
        step_key="mode",
        step_action="options",
        step_index=1,
    )
    wait(analytics.flush())
    journey.clear()

    old = datetime.now(timezone.utc) - timedelta(hours=3)
    age_events(deps.mongo_client, old)

    assert wait(journey.rebuild(SESSION)).result == "abandoned", (
        "a message left stale by a restart must repair itself when refreshed"
    )


def test_the_interaction_trace_hands_its_lines_over_instead_of_posting_twice():
    with trace_scope(
        "moderations block links", guild_id="1", user_id="9", source="slash"
    ) as trace:
        trace.add("command invoked")
        story = start()
        story.is_journey = True
        trace.supersede(story)

    assert [line["message"] for line in story.lines] == ["command invoked"]
    assert trace.is_noteworthy is False, "the trace must not post its own message"


def test_a_publisher_that_explodes_never_breaks_the_session():
    journey.set_publisher(lambda story: 1 / 0)
    start()
    journey.record(event("setup.step_viewed", step_key="mode", step_action="options"))
    journey.finalize(SESSION, "saved")


def test_the_observer_reaches_the_journey_through_a_normal_emit(published):
    analytics.reset()
    journey.install()
    start()

    record_event(
        "feature.setup_opened",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
    )

    assert "setup opened" in lines_now()


def test_an_observer_that_explodes_never_breaks_the_emit():
    analytics.reset()
    analytics.register_observer(lambda envelope: 1 / 0)

    assert record_event("command.invoked", command="ping", source="slash")
    assert analytics.stats()["observer_errors"] == 1


def test_the_timeline_cap_still_applies_to_a_long_session(published):
    start()
    for index in range(constants.ANALYTICS_MAX_PROPS + 40):
        journey.record(
            event("setup.step_viewed", step_key=f"s{index}", step_action="options")
        )

    from app.constants import LogTypes as logconstants

    assert len(lines_now()) <= logconstants.TRACE_MAX_LINES


def test_a_second_item_added_still_reaches_the_timeline(published):
    """Broke as: `feature.item_added` was made a terminal outcome so the log
    embed could be titled "Item Added". That closed the session on the first
    item and dropped the message from `_JOURNEYS`, so everything after it —
    further items, and the `saved` that ends the setup — reached nothing.

    A manager exists to add several items. `_line_for` renders these as steps,
    which is what they are.
    """
    start()
    journey.record(event("feature.item_added"))
    journey.record(event("feature.item_added"))
    journey.record(event("feature.item_removed"))

    assert lines_now().count("➕ item added") == 2
    assert "➖ item removed" in lines_now()


def test_adding_an_item_leaves_the_session_open(published):
    start()
    journey.record(event("feature.item_added"))

    story = journey.get(SESSION)
    assert story is not None, "the session was closed by a step"
    assert story.finished_at is None
    assert story.result == "in progress"


def test_a_setup_that_adds_items_still_records_the_save(published):
    start()
    journey.record(event("feature.item_added"))
    journey.record(event("setup.completed", steps_viewed=3))

    assert published[-1]["result"] == "saved"
    assert published[-1]["finished"] is True


def test_the_last_action_is_remembered_for_the_title(published):
    """What the embed title needs, without touching the session lifecycle."""
    start()
    journey.record(event("feature.item_added"))

    assert journey.get(SESSION).last_action == "added"


def test_a_terminal_outcome_outranks_the_last_action(published):
    start()
    journey.record(event("feature.item_added"))
    journey.record(event("setup.discarded"))

    story = published[-1]
    assert story["result"] == "discarded"


def test_opening_from_a_trace_moves_the_opening_line_exactly_once():
    """Reported from the log channel: every session message began with the
    `started` line twice, because the journey copied the interaction's lines
    and the interaction then handed the same lines over again."""
    with trace_scope(
        "moderations block links", guild_id="1", user_id="9", source="slash"
    ) as trace:
        trace.add("`/moderations block links` started")
        story = start(inherit=trace)

    assert [line["message"] for line in story.lines] == [
        "`/moderations block links` started"
    ]
    assert trace.is_noteworthy is False, "the interaction hands its message over"


def test_the_first_render_is_already_labelled_a_session(published):
    start()

    assert published[0]["is_journey"] is True, (
        "the footer of the first render must say session, not trace"
    )


def _walk_steps(count):
    for index in range(count):
        journey.record(
            event("setup.step_viewed", step_key=f"s{index}", step_action="options")
        )


def test_a_saved_session_condenses_to_its_milestones_and_a_summary(published):
    """A save is read for what it configured; the step by step belongs to a
    session that went wrong."""
    start()
    _walk_steps(3)
    journey.record(
        event(
            "setup.validation_failed",
            step_key="s1",
            error_key="invalid-link",
            attempt_n=1,
        )
    )
    journey.record(event("feature.enabled"))
    journey.record(
        event(
            "setup.completed",
            configured_steps=["link_settings", "custom_links"],
            item_count=2,
            steps_viewed=3,
            duration_bucket="1-5m",
        )
    )

    lines = published[-1]["lines"]
    assert not any(line.startswith("step:") for line in lines)
    assert any(line.startswith("⚠️") for line in lines), "friction is a milestone"
    assert "🟢 feature enabled" in lines
    assert (
        lines[-1]
        == "✅ saved: General Settings, Allowed custom links · 2 items · 3 steps, 1-5m"
    )


@pytest.mark.parametrize("ending", ["setup.discarded", "setup.abandoned"])
def test_a_discarded_or_expired_session_keeps_every_step(published, ending):
    start()
    _walk_steps(3)
    journey.record(event(ending, step_key="s2"))

    assert sum(line.startswith("step:") for line in published[-1]["lines"]) == 3


def test_the_summary_line_survives_a_session_longer_than_the_cap(published):
    from app.constants import LogTypes

    start()
    _walk_steps(LogTypes.TRACE_MAX_LINES + 5)
    journey.record(
        event(
            "setup.completed",
            configured_steps=["custom_links"],
            steps_viewed=25,
            duration_bucket="1-5m",
        )
    )

    assert published[-1]["lines"][-1].startswith("✅ saved: "), (
        "a long session must never lose the line that says how it ended"
    )
    assert published[-1]["truncated"] == 0


def test_a_failed_commit_names_the_step_and_the_reason_and_closes_as_failure(
    published,
):
    start()
    _walk_steps(2)
    journey.record(
        event(
            "feature.commit_failed",
            commit_kind="setup",
            error_type="RuntimeError",
            step_key="custom_links",
        )
    )

    last = published[-1]
    assert last["result"] == "failure" and last["finished"] is True
    assert (
        last["lines"][-1] == "❌ setup failed at `Allowed custom links`: RuntimeError"
    )
    assert sum(line.startswith("step:") for line in last["lines"]) == 2, (
        "a failure keeps the step by step"
    )


def test_a_rebuilt_saved_session_is_condensed_the_same_way(deps):
    analytics.reset()
    journey.install()
    start()
    identity = dict(
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
    )
    for step in ("mode", "custom_links"):
        record_event(
            "setup.step_viewed",
            step_key=step,
            step_action="options",
            step_index=1,
            **identity,
        )
    record_event(
        "setup.completed",
        duration_ms=1000,
        steps_viewed=2,
        duration_bucket="<1m",
        configured_steps=["custom_links"],
        **identity,
    )
    wait(analytics.flush())
    journey.clear()

    rebuilt = wait(journey.rebuild(SESSION))

    messages = [line["message"] for line in rebuilt.lines]
    assert not any(message.startswith("step:") for message in messages)
    assert messages[-1] == "✅ saved: Allowed custom links · 2 steps, <1m", (
        "refreshing must show the same message the session posted"
    )
    assert rebuilt.result == "saved"


def test_the_story_carries_whether_the_person_was_an_admin(published):
    story = start(is_admin=True)

    assert story.is_admin is True


def test_a_rebuilt_story_still_says_whether_the_person_was_an_admin(deps):
    analytics.reset()
    journey.install()
    start(is_admin=True)
    record_event(
        "feature.setup_opened",
        guild_id="1",
        user_id="9",
        feature="block_links",
        source="slash",
        session_id=SESSION,
        is_admin=True,
    )
    wait(analytics.flush())
    journey.clear()

    assert wait(journey.rebuild(SESSION)).is_admin is True


FEATURE = "block_links"


HERE = "1"


ELSEWHERE = "2"


def attempt(session, guild, step="mode"):
    record_event(
        "feature.setup_opened",
        guild_id=guild,
        user_id="9",
        feature=FEATURE,
        source="slash",
        session_id=session,
    )
    record_event(
        "setup.step_viewed",
        guild_id=guild,
        user_id="9",
        feature=FEATURE,
        source="slash",
        session_id=session,
        step_key=step,
        step_action="options",
        step_index=1,
    )


def age(deps, session, hours):
    age_events(
        deps.mongo_client, datetime.now(timezone.utc) - timedelta(hours=hours), session
    )


def documents_read(deps, monkeypatch):
    """Every event document a query on the collection handed back."""
    collection = deps.mongo_client.events.interactions
    original = collection.find
    read = []

    def find(filter_dict=None, projection=None):
        cursor = original(filter_dict, projection)
        read.extend(cursor)
        return cursor

    monkeypatch.setattr(collection, "find", find)
    return read


def open_panel(session="s-new"):
    return journey.open_journey(
        session,
        "moderations block links",
        guild_id=HERE,
        user_id="9",
        feature=FEATURE,
        source="slash",
    )


@pytest.mark.regression
def test_opening_a_panel_reads_only_this_servers_last_day(deps, monkeypatch):
    """Opening a panel reads one server's last day, and never on the event loop.

    Broke as: every form that opened (a slash command, a `/setup` button, a manager
    panel) asked `journey.recent_attempts` for the footnote of its log message, and
    that ran `analytics_reports.setup_sessions(feature)`: seven queries that brought
    every setup event of the feature, from every server, for the whole 90 days the
    events live, and threw away all but one server's last 24 hours in Python. It ran
    synchronously inside `Runtime.open_feature`, so the bot's loop stood still for
    the whole read, inside the three seconds Discord gives the first screen, and the
    cost grew with the activity of every server at once.

    Shared behaviour: `journey.open_journey` and `recent_attempts` (every form the
    platform opens), `analytics_reports.setup_sessions` (also the `/admin insights`
    drop-off report). Consumer that exposed it: the review of v1 (finding 3.12),
    on block_links.

    Guaranteed: the footnote still lists what this server tried on this feature in
    the last 24 hours, read from this server's events of that window only, so the
    read is bounded by the window and not by the whole bot, and the read runs in a
    worker thread whenever a loop runs, so opening a panel never waits on it.
    """
    attempt("s-recent", HERE)
    attempt("s-elsewhere", ELSEWHERE)
    attempt("s-old", HERE, step="custom_links")
    wait(analytics.flush())
    age(deps, "s-old", hours=48)
    read = documents_read(deps, monkeypatch)

    story = open_panel()

    assert story.footnote and "this guild" in story.footnote
    assert story.footnote.count("\n") == 1, "one earlier attempt in the last day"
    assert read, "the history was read"
    assert {document["guild_id"] for document in read} == {HERE}, (
        "another server's events were brought back to be thrown away"
    )
    assert "s-old" not in {document["session_id"] for document in read}, (
        "events older than the 24 hours on the message were read"
    )


@pytest.mark.regression
async def test_opening_a_panel_never_waits_on_its_history(deps, monkeypatch):
    earlier = datetime.now(timezone.utc) - timedelta(minutes=5)
    stored = [
        {
            "type": "feature.setup_opened",
            "session_id": "s-recent",
            "guild_id": HERE,
            "actor": {"kind": "user", "id": "9"},
            "cog": FEATURE,
            "props": {"source": "slash"},
            "ts": earlier,
        },
    ]
    monkeypatch.setattr(deps.data.events_interactions, "find_by_guild", slow(stored))

    async def open_and_read():
        story = open_panel()
        while story.footnote is None:
            await asyncio.sleep(TICK_SECONDS)
        return story

    ticks = await ticks_while(asyncio.wait_for(open_and_read(), timeout=5))

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times while the panel read its history"
    )
