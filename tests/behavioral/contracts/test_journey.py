"""One configuration session is one story, told once on the run card it ends with.

Before the journey, the log showed the invocation and nothing else: the steps, the
refused value and the abandonment all happened inside button clicks, which open no
trace. This suite pins the story that replaced that: a timed line for each event of
the session, the outcome its last event set, and one hand-over to the log channels
when the session closes.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest

from app.constants import Commands as constants
from app.constants import LogTypes, ViewConstants
from app.core import analytics, journey
from app.core.app_commands import configure_path
from app.core.trace import trace_scope
from app.core.utils import describe_step
from tests.generators.events import record_event
from tests.helpers.loop import MIN_TICKS, TICK_SECONDS
from tests.mocks import MockMongoCollection

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("journey")]

SESSION = "sess01"

SLASH = "/moderations block links"

READS = ("find", "find_one", "count_documents", "aggregate")


@pytest.fixture(autouse=True)
def journey_isolation():
    journey.clear()
    journey.set_publisher(None)
    yield
    journey.clear()
    journey.set_publisher(None)


@pytest.fixture
def published():
    """Every story the log channels were handed, as it was handed."""
    told = []
    journey.set_publisher(
        lambda story: told.append(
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
    return told


def lines_now(session=SESSION):
    """The story's lines as they stand, before it is told."""
    story = journey.get(session)
    return [line["message"] for line in story.lines] if story else []


def start(name=SLASH, feature="block_links", **kwargs):
    return journey.open_journey(
        SESSION,
        name,
        guild_id="1",
        user_id="9",
        feature=feature,
        source="slash",
        **kwargs,
    )


def event(name, session=SESSION, feature="block_links", ts=None, **props):
    return {
        "type": name,
        "session_id": session,
        "guild_id": "1",
        "actor": {"kind": "user", "id": "9"},
        "cog": feature,
        "props": {"source": "slash", **props},
        "ts": ts,
    }


def walk_steps(count):
    for index in range(count):
        journey.record(
            event("setup.step_viewed", step_key=f"s{index}", step_action="options")
        )


def test_opening_twice_reuses_the_same_story(published):
    first = start()
    second = start()

    assert first is second, "a sub-form shares the session and must not open a second"


@pytest.fixture
def database_reads(monkeypatch):
    """Every read the in-memory database served while the test ran."""
    served = []

    def reading(name, method):
        def read(collection, *args, **kwargs):
            served.append(name)
            return method(collection, *args, **kwargs)

        return read

    for name in READS:
        monkeypatch.setattr(
            MockMongoCollection, name, reading(name, getattr(MockMongoCollection, name))
        )
    return served


@pytest.mark.regression
async def test_opening_a_session_reads_and_posts_nothing(published, database_reads):
    """Opening a session reads no history and posts nothing.

    Broke as: every form that opened (a slash command, a `/setup` button, a manager
    panel) asked `journey.recent_attempts` for the footnote of its log message, and
    that ran `analytics_reports.setup_sessions(feature)`: seven queries that brought
    every setup event of the feature, from every server, for the whole 90 days the
    events live, and threw away all but one server's last 24 hours in Python. It ran
    synchronously inside `Runtime.open_feature`, so the bot's loop stood still for
    the whole read, inside the three seconds Discord gives the first screen, and the
    cost grew with the activity of every server at once.

    Shared behaviour: `journey.open_journey` (every form the platform opens).
    Consumer that exposed it: the review of v1 (finding 3.12), on block_links.

    Guaranteed: opening a session reads no history and posts nothing, so it never
    waits on a read; its story is told once, on the run card it ends with.
    """
    start()
    await asyncio.sleep(TICK_SECONDS * MIN_TICKS)

    assert database_reads == [], "opening a session read the database"
    assert published == [], "opening a session posted its story"


def test_the_session_starts_as_in_progress(published):
    story = start()

    assert story.result == "in progress"
    assert story.finished_at is None


def test_events_of_the_session_become_timed_lines_in_order(published):
    opened = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
    moments = [opened + timedelta(minutes=minutes) for minutes in range(4)]
    start()
    journey.record(event("feature.setup_opened", ts=moments[0]))
    journey.record(event("setup.step_viewed", ts=moments[1], step_key="form"))
    journey.record(event("setup.step_viewed", ts=moments[2], step_key="confirm"))
    journey.record(event("setup.completed", ts=moments[3], steps_viewed=2))

    story = journey.get(SESSION)
    assert [line["message"] for line in story.lines] == [
        f"Opened with {SLASH}",
        "Intro",
        "Review",
        "Saved",
    ]
    assert [line["ts"] for line in story.lines] == moments, (
        "each line carries the time its event happened"
    )


@pytest.mark.parametrize(
    "form,step_key,named",
    [
        ("reminders_birthday", "form", "Intro"),
        ("reminders_birthday", "birthday_config", "Settings"),
        ("welcome_messages", "welcome_config", "Settings"),
        ("reminders_birthday", "confirm", "Review"),
    ],
)
def test_a_step_is_named_as_the_run_card_names_it(published, form, step_key, named):
    """The opening and the review read Intro and Review, and a card titled as its
    feature reads Settings, in English whatever the server's language."""
    start(feature=form)
    journey.record(event("setup.step_viewed", feature=form, step_key=step_key))

    assert lines_now() == [named]


def test_any_other_step_is_named_by_its_english_title(published):
    """A list reads by its title, and a step inside it by both titles."""
    form = "reminders_birthday"
    start(feature=form)
    for step_key in ("reminders_birthday", "birthday_member_config"):
        journey.record(event("setup.step_viewed", feature=form, step_key=step_key))

    listed = describe_step(form, "reminders_birthday")
    item = describe_step(form, "birthday_member_config")
    assert lines_now() == [listed, f"{listed} › {item}"]


def test_events_of_another_session_are_ignored(published):
    start()
    journey.record(
        event("setup.step_viewed", session="other", step_key="x", step_action="y")
    )

    assert lines_now() == []


@pytest.mark.parametrize(
    "opening,source,name,said",
    [
        ("feature.setup_opened", "slash", SLASH, f"Opened with {SLASH}"),
        ("feature.setup_opened", "setup_dashboard", "block links", None),
        ("feature.manager_opened", "slash", SLASH, f"Opened the panel with {SLASH}"),
    ],
)
def test_the_opening_line_says_where_the_session_was_opened_from(
    published, opening, source, name, said
):
    start(name=name)
    journey.record(event(opening, source=source))

    assert lines_now() == [said or f"Opened from {configure_path()}"]


def test_a_refused_value_names_the_step_and_the_error_never_the_typed_text(
    published,
):
    form = "reminders_birthday"
    start(feature=form)
    journey.record(
        event(
            "setup.validation_failed",
            feature=form,
            step_key="birthday_config",
            error_key="invalid-date",
            attempt_n=2,
            tried="31/02 my secret",
        )
    )

    line = lines_now()[-1]
    assert line == "Refused a value at Settings (invalid date)"
    assert "31/02" not in line and "secret" not in line


def test_an_edit_names_no_value(published):
    start()
    journey.record(
        event("config.changed", changed_keys=["mode", "answer"], changed_count=2)
    )

    assert lines_now() == ["Changed the settings"], "an edit never says what changed"
    assert journey.get(SESSION).last_action == "edited"


def test_a_saved_setup_tells_each_step_once_and_leaves_turning_on_to_its_card():
    """A step drawn again in a row is one line, and a setup's save is told as Saved:
    its card already says the feature was turned on, while a panel that turns the
    feature on tells it as a step."""
    start()
    journey.record(event("feature.setup_opened"))
    for step in ("form", "link_settings", "link_settings", "confirm"):
        journey.record(event("setup.step_viewed", step_key=step))
    journey.record(event("feature.enabled"))
    journey.record(event("setup.completed"))

    assert lines_now() == [
        "Opened with /moderations block links",
        "Intro",
        "General Settings",
        "Review",
        "Saved",
    ]


@pytest.mark.parametrize(
    "event_name,line,action",
    [
        ("config.changed", "Changed the settings", "edited"),
        ("feature.paused", "Paused", "paused"),
        ("feature.unpaused", "Resumed", "resumed"),
        ("feature.enabled", "Turned on", "enabled"),
    ],
)
def test_a_panel_change_is_a_step_named_by_its_action(
    published, event_name, line, action
):
    """The panel stays open after an edit, a pause and a resume, so each is a step
    of its story, which the panel closes when it ends, named by its last action."""
    start()
    journey.record(event(event_name))

    story = journey.get(SESSION)
    assert story is not None and story.finished_at is None
    assert story.result == "in progress"
    assert story.last_action == action
    assert lines_now() == [line]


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
def test_a_terminal_event_sets_the_outcome_and_leaves_the_story_open(
    published, event_name, outcome
):
    """How a session ended is known from its last event, but its story is told only
    when the session closes, so what the closing still records reaches it."""
    start()
    journey.record(event(event_name, step_key="mode", steps_viewed=2))
    journey.record(event("setup.step_viewed", step_key="form"))

    story = journey.get(SESSION)
    assert story is not None, "the ending closed the story before the session"
    assert story.result == outcome
    assert story.finished_at is None
    assert lines_now()[-1] == "Intro"
    assert published == []


@pytest.mark.parametrize(
    "reason,said",
    [
        (
            "idle",
            f"Closed after {ViewConstants.LONG_TIMEOUT_SECONDS // 60} minutes "
            "without an answer",
        ),
        ("restart", "Stopped when Keiko restarted"),
    ],
)
def test_a_stopped_session_says_why_it_stopped(published, reason, said):
    start()
    journey.record(event("setup.abandoned", step_key="mode", reason=reason))

    assert lines_now() == [said]
    assert journey.get(SESSION).result == "abandoned"


def test_finalizing_tells_the_story_once_and_a_second_call_adds_nothing(published):
    """A timeout firing after a save must not tell the story again."""
    start()
    journey.record(event("setup.step_viewed", step_key="form"))
    journey.record(event("setup.completed", steps_viewed=1))

    journey.finalize(SESSION, "saved")
    journey.finalize(SESSION, "abandoned")

    assert len(published) == 1
    told = published[0]
    assert told["finished"] is True and told["result"] == "saved"
    assert told["is_journey"] is True, "the run card must say session, not trace"
    assert told["lines"] == ["Intro", "Saved"]
    assert journey.get(SESSION) is None, "a closed session must not keep collecting"


def test_lines_arriving_after_the_close_are_dropped(published):
    story = start()
    journey.record(event("setup.completed", steps_viewed=1))
    journey.finalize(SESSION, "saved")

    journey.record(event("setup.step_viewed", step_key="form"))

    assert [line["message"] for line in story.lines] == ["Saved"]
    assert published[-1]["lines"] == ["Saved"]


def test_an_event_with_no_sentence_adds_no_line(published):
    start()
    journey.record(event("setup.step_completed", step_key="mode", ms_on_step=100))

    assert lines_now() == []


def test_nothing_is_published_before_the_session_ends(published):
    """The Discord edit bucket is per channel, and every session in the bot shares
    one, so a session is told once, on the run card it ends with: ten steps and a
    failure along the way post nothing until it closes."""
    start()
    walk_steps(10)
    journey.record(event("command.failed", error_type="TimeoutError"))

    assert published == [], "a step or a failure posted before the session ended"

    journey.finalize(SESSION, "failure")

    assert len(published) == 1, "the end is told once"


@pytest.mark.parametrize(
    "event_name,error_type,said",
    [
        ("feature.commit_failed", "RuntimeError", "Failed to save: RuntimeError"),
        ("command.failed", "TimeoutError", "Failed with TimeoutError"),
    ],
)
def test_a_failure_is_an_error_line_with_its_error_type(
    published, event_name, error_type, said
):
    start()
    walk_steps(2)
    walked = lines_now()
    journey.record(
        event(
            event_name,
            commit_kind="setup",
            error_type=error_type,
            step_key="custom_links",
        )
    )

    story = journey.get(SESSION)
    assert lines_now() == [*walked, said], "a failure keeps the step by step"
    assert story.lines[-1]["levelno"] == logging.ERROR
    assert story.has_error is True


@pytest.mark.parametrize(
    "ending", ["setup.completed", "setup.discarded", "setup.abandoned"]
)
def test_every_ending_keeps_every_step(published, ending):
    start()
    walk_steps(3)
    walked = lines_now()
    journey.record(event(ending, step_key="s2", steps_viewed=3))

    assert len(walked) == 3
    assert lines_now()[: len(walked)] == walked, "the ending condensed the steps"


def test_a_session_longer_than_the_cap_still_ends_with_its_outcome(published):
    start()
    walk_steps(LogTypes.TRACE_MAX_LINES + 5)
    journey.record(event("setup.completed", steps_viewed=25))

    assert journey.get(SESSION).result == "saved", (
        "a long session must never lose how it ended"
    )

    journey.finalize(SESSION, "saved")

    assert published[-1]["result"] == "saved"
    assert published[-1]["truncated"] > 0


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

    assert journey.get(SESSION) is None, "the session closed despite the publisher"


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

    assert lines_now() == [f"Opened with {SLASH}"]


def test_an_observer_that_explodes_never_breaks_the_emit():
    analytics.reset()
    analytics.register_observer(lambda envelope: 1 / 0)

    assert record_event("command.invoked", command="ping", source="slash")
    assert analytics.stats()["observer_errors"] == 1


def test_the_timeline_cap_still_applies_to_a_long_session(published):
    start()
    walk_steps(constants.ANALYTICS_MAX_PROPS + 40)

    assert len(lines_now()) <= LogTypes.TRACE_MAX_LINES


def test_a_second_item_added_still_reaches_the_timeline(published):
    """Broke as: `feature.item_added` was made a terminal outcome so the log
    embed could be titled "Item Added". That closed the session on the first
    item and dropped the message from `_JOURNEYS`, so everything after it —
    further items, and the `saved` that ends the setup — reached nothing.

    Guaranteed: a manager exists to add several items, so every item added or
    removed is a line of the session's story, and the save that ends the session
    still reaches it.
    """
    start()
    journey.record(event("feature.item_added"))
    journey.record(event("feature.item_added"))
    journey.record(event("feature.item_removed"))
    journey.record(event("setup.completed", steps_viewed=3))

    lines = lines_now()
    assert lines.count("Link added") == 2
    assert "Link removed" in lines
    assert lines[-1] == "Saved"
    assert journey.get(SESSION).result == "saved"


def test_adding_an_item_leaves_the_session_open(published):
    start()
    journey.record(event("feature.item_added"))

    story = journey.get(SESSION)
    assert story is not None, "the session was closed by a step"
    assert story.finished_at is None
    assert story.result == "in progress"


def test_the_last_action_is_remembered_for_the_title(published):
    """What the run card's title needs, without touching the session lifecycle."""
    start()
    journey.record(event("feature.item_added"))

    assert journey.get(SESSION).last_action == "added"


def test_a_terminal_outcome_outranks_the_last_action(published):
    start()
    journey.record(event("feature.item_added"))
    journey.record(event("setup.discarded"))

    story = journey.get(SESSION)
    assert story.result == "discarded"
    assert story.last_action == "added"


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


def test_the_story_carries_whether_the_person_was_an_admin(published):
    story = start(is_admin=True)

    assert story.is_admin is True
