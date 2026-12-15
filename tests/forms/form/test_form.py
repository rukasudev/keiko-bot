"""The form engine, event by event, on the real definitions."""

from datetime import timedelta

import pytest

from app.core import markdown
from app.core.design import picture
from app.core.utils import ml
from app.forms.form import events as form_events
from app.forms.form.actions.action import Context
from app.forms.form.components import (
    Card,
    Choice,
    Gallery,
    Panel,
    Picker,
)
from app.forms.form.effects import (
    Commit,
    OpenChild,
    ResumeParent,
)
from app.forms.form.form import decide
from app.forms.form.form_state import (
    AddItem,
    Answer,
    Edit,
    EditItem,
    Setup,
    Status,
    new_session,
)
from app.forms.form.form_yaml import DiskSource
from app.forms.form.responses.responses import to_document
from app.ui.embed import is_field_refusal
from tests.forms.replay import (
    NOW,
    ORIGIN,
    REGISTRY,
    evt,
    kinds,
    open_part,
    replay,
    screen,
    start,
)
from tests.helpers.forms import index_of, section
from tests.helpers.templates import spelt

pytestmark = pytest.mark.unit


def section_label(definition, step_key, key, locale="pt-br"):
    """The label the section `key` of the card `step_key` reads in `locale`."""
    card = definition.step(step_key)
    return card.sections[index_of(card, key)].label.get(locale)


def _raw_step(steps, key):
    """The step or section `key` of a form's loaded YAML, to edit before compiling."""
    return next(step for step in steps if step.get("key") == key)


BLOCK_LINKS_CARD = REGISTRY.get("block_links").step("link_settings")
EXCEPTIONS = index_of(BLOCK_LINKS_CARD, "exceptions")
CHANNEL_EXCEPTIONS = index_of(BLOCK_LINKS_CARD, "channel_exceptions")
OWN_LINKS = index_of(BLOCK_LINKS_CARD, "own_links")
TWITCH_CARD = REGISTRY.get("notifications_twitch").composition.steps[0]
YOUTUBE_CARD = REGISTRY.get("notifications_youtube_video").composition.steps[0]


def test_started_renders_the_intro_and_reports_the_opening():
    definition, decision = start("block_links")
    assert decision.session.cursor == "form"
    assert kinds(decision) == ["Render"]
    assert [name for name, _ in decision.analytics] == [
        "feature.setup_opened",
        "setup.step_viewed",
    ]
    intro = screen(decision)
    assert intro.frame is not None and (intro.title, intro.description) == ("", "")
    assert intro.frame.description == definition.step("form").description.get("pt-br")
    assert [button.action for button in intro.buttons] == ["confirm"]


@pytest.mark.parametrize("form", DiskSource().list())
def test_the_intro_keeps_one_blank_line_before_its_settings(form):
    """Broke as: StreamElements' intro showed two blank lines before its settings,
    because a YAML block text keeps its trailing newline and the intro appended the
    list after it."""
    _, decision = start(form)

    assert "\n\n\n" not in screen(decision).frame.description


def test_answering_moves_to_the_next_allowed_step_and_skips_the_others():
    definition, decision = start("block_links")
    session = decision.session
    decision = decide(definition, session, evt(form_events.Answered, step_key="form"))
    assert decision.session.cursor == "link_settings"
    assert isinstance(screen(decision).components[0], Card)
    decision = decide(
        definition,
        decision.session,
        evt(form_events.Answered, step_key="link_settings"),
    )
    assert decision.session.on_optionals, "the card's optionals page comes next"
    decision = decide(
        definition,
        decision.session,
        evt(form_events.Answered, step_key="link_settings"),
    )
    assert decision.session.cursor == "confirm", "the card's own list is not walked"
    assert kinds(decision) == ["Render"]


def test_a_gate_answered_no_skips_the_list_it_gates():
    """Block links' add_custom gate is gone (bl-7); the gate contract runs on
    the fixture form with the same gate before a list."""
    from tests.forms.form.gate_fixtures import gated_list

    definition = gated_list()
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60
    )
    opened = decide(definition, session, evt(form_events.Started))
    gate = decide(
        definition, opened.session, evt(form_events.Answered, step_key="form")
    )
    assert gate.session.cursor == "add_now"
    decision = decide(
        definition,
        gate.session,
        evt(form_events.Answered, step_key="add_now", payload=False),
    )
    assert decision.session.cursor == "confirm", "the list is skipped"
    assert any(
        rule.step_key == "things" and rule.skipped for rule in decision.evaluated_rules
    )


def test_a_draft_on_a_card_select_lands_in_the_card_and_keeps_the_card_on_screen():
    definition, decision = start("block_links")
    on_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    drafted = decide(
        definition,
        on_card.session,
        evt(
            form_events.Drafted,
            step_key="link_settings",
            changes={"allowed_chats": ["100"]},
        ),
    )
    assert kinds(drafted) == ["Render"]
    assert drafted.session.cursor == "link_settings"
    assert drafted.session.answers["link_settings"].part("allowed_chats") == "100"
    paged, confirmed = replay(
        definition,
        drafted.session,
        [
            evt(form_events.Answered, step_key="link_settings"),
            evt(form_events.Answered, step_key="link_settings"),
        ],
    )
    assert paged.session.on_optionals
    assert confirmed.session.raw("allowed_chats") == "100"
    assert confirmed.session.cursor == "confirm"


def _role_giving_selects():
    """Every select of every form that gives the roles picked on it, with the card
    that holds it and the mode a session walks that card in."""
    for form in DiskSource().list():
        definition = REGISTRY.get(form)
        composition = definition.composition
        items = composition.steps if composition else ()
        places = [(step, Setup()) for step in definition.steps]
        places += [(step, AddItem()) for step in items]
        for step, mode in places:
            for found in getattr(step, "sections", ()):
                for select in found.picks():
                    if select.type == "assignable_roles":
                        name = f"{form}.{step.key}.{select.key}"
                        yield pytest.param(form, mode, step.key, select.key, id=name)


@pytest.mark.parametrize(("form", "mode", "card", "key"), list(_role_giving_selects()))
def test_every_role_select_drops_a_role_keiko_cannot_give(form, mode, card, key):
    """Step 52 round 4 (B3), on every select that gives roles: a pick of only roles
    Keiko cannot give changes nothing on the card and draws it again at a new
    revision, so every control on it is new and Discord drops the refused role from
    the select, and a warning names the role."""
    definition, started = start(form, mode=mode)
    session = started.session.moved_to(card)

    drafted = decide(
        definition,
        session,
        evt(
            form_events.Drafted,
            step_key=card,
            changes={key: []},
            refused=(("9", "above"),),
        ),
    )

    assert kinds(drafted) == ["Render", "Warn"]
    assert drafted.session.revision > session.revision
    assert drafted.session.answers.get(card) == session.answers.get(card)


def test_the_role_selects_that_give_roles_are_found():
    found = {param.values[0] for param in _role_giving_selects()}

    assert {"default_roles", "reaction_roles"} <= found


def _to_review_events():
    return [
        evt(form_events.Answered, step_key="form"),
        evt(form_events.Answered, step_key="link_settings"),
        evt(form_events.Answered, step_key="link_settings"),
    ]


def _to_review(form="block_links"):
    definition, decision = start(form)
    events = _to_review_events()
    return definition, replay(definition, decision.session, events)[-1].session


def test_the_review_never_repeats_its_own_title_as_a_block_heading():
    """A block titled as the review itself (the command's name) draws no heading of
    its own, since the screen already names it; a block with a title of its own
    keeps it."""
    import copy

    from app.forms.form.components import Panel
    from app.forms.form.form_yaml import compile_form

    raw = copy.deepcopy(DiskSource().load("block_links"))
    step = next(step for step in raw["steps"] if step.get("key") == "link_settings")
    step["title"] = {"en-us": "Link Blocking", "pt-br": "Bloqueio de Links"}
    named = compile_form("block_links", raw)
    shipped = REGISTRY.get("block_links")

    headings = {}
    for definition in (named, shipped):
        session = new_session(
            (definition.key, definition.version),
            Setup(),
            ORIGIN,
            ttl_seconds=60,
            now=NOW,
        )
        events = [evt(form_events.Started), *_to_review_events()]
        review = screen(replay(definition, session, events)[-1])
        panel = next(part for part in review.components if isinstance(part, Panel))
        headings[definition is named] = [group.heading for group in panel.groups]

    assert "### Bloqueio de Links" not in headings[True]
    assert "### Configurações Gerais" in headings[False]


def test_the_review_confirms_into_a_commit_and_completes_on_success():
    definition, session = _to_review()
    committing = decide(
        definition, session, evt(form_events.Answered, step_key="confirm")
    )
    assert committing.session.status is Status.COMMITTING
    assert kinds(committing) == ["Commit"]
    done = decide(
        definition, committing.session, evt(form_events.CommitSucceeded, kind="setup")
    )
    assert done.session.status is Status.COMPLETED
    assert kinds(done) == ["Finalize"]
    assert done.effects[0].kind == "enabled", "the activation embed, then the panel"
    assert "setup.completed" in [name for name, _ in done.analytics]


def test_a_failed_commit_fails_the_session_visibly():
    definition, session = _to_review()
    committing = decide(
        definition, session, evt(form_events.Answered, step_key="confirm")
    )
    failed = decide(
        definition,
        committing.session,
        evt(form_events.CommitFailed, kind="setup", error="boom"),
    )
    assert failed.session.status is Status.FAILED
    assert failed.effects[0].kind == "error"


def test_a_completed_setup_names_the_steps_it_configured_never_their_values():
    definition, session = _to_review()
    committing = decide(
        definition, session, evt(form_events.Answered, step_key="confirm")
    )
    done = decide(
        definition, committing.session, evt(form_events.CommitSucceeded, kind="setup")
    )
    props = dict(done.analytics)["setup.completed"]

    configured = props["configured_steps"]
    declared = [step.key for step in definition.steps]
    assert "link_settings" in configured
    assert "form" not in configured and "confirm" not in configured, (
        "an intro or a review configures nothing"
    )
    assert list(configured) == [key for key in declared if key in configured], (
        "the summary follows the order the form declares"
    )
    assert all(isinstance(value, (int, str, tuple, list)) for value in props.values())
    assert set(configured) <= set(declared), "step keys only, never an answer"


def test_a_failed_commit_reports_the_kind_the_step_and_the_reason():
    definition, session = _to_review()
    committing = decide(
        definition, session, evt(form_events.Answered, step_key="confirm")
    )
    failed = decide(
        definition,
        committing.session,
        evt(form_events.CommitFailed, kind="setup", error="RuntimeError"),
    )

    assert (
        "feature.commit_failed",
        {"commit_kind": "setup", "error_type": "RuntimeError", "step_key": "confirm"},
    ) in failed.analytics


def test_the_document_of_a_default_setup_keeps_the_stored_shape():
    definition, session = _to_review()
    document = to_document(definition.steps, session.answers, "pt-br")
    defaults = definition.step("link_settings").defaults
    assert document["mode"] == defaults["mode"] == "block_all"
    assert document["answer"] == defaults["answer"].get("pt-br")
    assert document["custom_links"] == {"style": "composition", "values": []}
    assert "add_custom" not in document, "the gate left with bl-7"


def test_a_second_confirm_while_committing_is_refused():
    definition, session = _to_review()
    committing = decide(
        definition, session, evt(form_events.Answered, step_key="confirm")
    )
    again = decide(
        definition, committing.session, evt(form_events.Answered, step_key="confirm")
    )
    assert again.rejected == "busy"
    assert again.session is committing.session


def test_the_same_event_id_is_applied_once():
    definition, decision = start("block_links")
    event = evt(form_events.Answered, step_key="form")
    first = decide(definition, decision.session, event)
    second = decide(definition, first.session, event)
    assert second.rejected == "duplicate"
    assert second.session.cursor == first.session.cursor
    assert second.effects == ()


def test_a_click_from_an_older_screen_is_stale():
    definition, decision = start("block_links")
    old = decision.session.screen_revision
    moved = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    stale = decide(definition, moved.session, form_events.Answered("late", old, "form"))
    assert stale.rejected == "stale"
    assert kinds(stale) == ["Render"]
    assert stale.session.cursor == moved.session.cursor
    assert stale.session.revision == moved.session.revision


def test_a_closed_session_refuses_everything_but_says_when_it_expired():
    definition, session = _to_review()
    expired = decide(definition, session, evt(form_events.Expired))
    assert expired.session.status is Status.EXPIRED
    assert expired.effects[0].kind == "expired"
    late = decide(
        definition, expired.session, evt(form_events.Answered, step_key="confirm")
    )
    assert late.rejected == "closed"
    assert late.effects[0].kind == "expired"


def _gated_review():
    from tests.forms.form.gate_fixtures import gated_list

    definition = gated_list()
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60
    )
    events = [
        evt(form_events.Started),
        evt(form_events.Answered, step_key="form"),
        evt(form_events.Answered, step_key="add_now", payload=False),
    ]
    return definition, replay(definition, session, events)[-1].session


def test_back_keeps_the_target_answer_as_its_draft_and_the_earlier_ones():
    definition, session = _gated_review()
    back = decide(definition, session, evt(form_events.Back))
    assert back.session.cursor == "add_now"
    assert back.session.raw("add_now") is False, "shown again as the draft"
    assert ("setup.step_back", {"step_key": "confirm"}) in back.analytics

    definition, session = _to_review()
    to_card = decide(definition, session, evt(form_events.Back))
    assert to_card.session.cursor == "link_settings"
    assert to_card.session.on_optionals, "the card's last page, its optionals"
    assert to_card.session.raw("mode") == "block_all", "the card keeps every value"


def test_back_forgets_the_answers_of_the_steps_it_walks_over():
    definition, session = _gated_review()
    assert "things" in session.answers, "the review lists the skipped list"
    to_gate = decide(definition, session, evt(form_events.Back))
    assert to_gate.session.raw("add_now") is False, "the target keeps its draft"
    assert "things" not in to_gate.session.answers, "walked over, forgotten"


def test_back_to_a_card_keeps_the_list_the_card_draws():
    """bl-7: the links added on the card belong to the card, so going back from
    the review to it keeps them."""
    definition, decision = start("block_links")
    link = {"link": Answer("meusite.com.br")}
    events = [
        evt(form_events.Answered, step_key="form"),
        evt(form_events.SectionOpened, step_key="link_settings", index=EXCEPTIONS),
        evt(form_events.SectionOpened, step_key="link_settings", index=OWN_LINKS),
    ]
    opened = replay(definition, decision.session, events)[-1]
    assert kinds(opened) == ["OpenChild"], "the card's Add opens the link sub-form"
    back_on_card = decide(
        definition,
        opened.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=link),
    )
    assert back_on_card.session.cursor == "link_settings", "the card, not the review"
    on_card = decide(definition, back_on_card.session, evt(form_events.PickerClosed))
    review = decide(
        definition, on_card.session, evt(form_events.Answered, step_key="link_settings")
    )
    back = decide(definition, review.session, evt(form_events.Back))
    assert back.session.cursor == "link_settings"
    items = back.session.raw("custom_links")
    assert [item["link"].raw for item in items] == ["meusite.com.br"]


def test_back_lands_on_a_text_step_card_with_what_was_typed():
    from app.forms.form.form_yaml import compile_form
    from tests.forms.form.card_fixtures import text

    options = [
        {"label": text("A"), "value": "a"},
        {"label": text("B"), "value": "b"},
    ]
    definition = compile_form(
        "back_over_modal",
        {
            "steps": [
                {
                    "type": "intro",
                    "key": "form",
                    "title": text("🧪"),
                    "description": text("i"),
                },
                {
                    "type": "single_choice",
                    "key": "first",
                    "title": text("First"),
                    "description": text("f"),
                    "options": options,
                },
                {
                    "type": "text",
                    "key": "name",
                    "title": text("Name"),
                    "description": text("n"),
                    "label": text("Name"),
                },
                {
                    "type": "single_choice",
                    "key": "second",
                    "title": text("Second"),
                    "description": text("s"),
                    "options": options,
                },
                {
                    "type": "review",
                    "key": "confirm",
                    "title": text("ok?"),
                    "description": text("r"),
                },
            ]
        },
    )
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    at_first = decide(definition, session, evt(form_events.Started))
    at_first = decide(
        definition, at_first.session, evt(form_events.Answered, step_key="form")
    )
    at_name = decide(
        definition,
        at_first.session,
        evt(form_events.Answered, step_key="first", payload="a"),
    )
    assert kinds(at_name) == ["Render"], "the text step is a card"
    typed, at_second = replay(
        definition,
        at_name.session,
        [
            evt(form_events.Answered, step_key="name", payload={"inputs": ["x"]}),
            evt(form_events.Answered, step_key="name"),
        ],
    )
    assert typed.session.cursor == "name"
    assert at_second.session.cursor == "second"

    back = decide(definition, at_second.session, evt(form_events.Back))

    assert back.session.cursor == "name" and kinds(back) == ["Render"]
    assert back.session.raw("name") == "x"


def _review_requiring(required, card_required=None):
    """A form of one card with two role selects, whose review requires `required` and
    whose card `card_required`."""
    from app.forms.form.form_yaml import compile_form
    from tests.forms.form.card_fixtures import text

    def select(key):
        return {
            "type": "roles",
            "key": key,
            "label": text(key),
            "placeholder": text(key),
        }

    return compile_form(
        "review_requiring",
        {
            "steps": [
                {
                    "type": "intro",
                    "key": "form",
                    "title": text("🧪"),
                    "description": text("i"),
                },
                {
                    "type": "card",
                    "key": "roles",
                    "title": text("Roles"),
                    "description": text("r"),
                    "sections": [
                        {
                            "type": "selects",
                            "key": "picked",
                            "emoji": "👥",
                            "label": text("Roles"),
                            "selects": [select("members"), select("bots")],
                        }
                    ],
                    **({"required": card_required} if card_required else {}),
                },
                {
                    "type": "review",
                    "key": "confirm",
                    "title": text("ok?"),
                    "description": text("r"),
                    "required": required,
                },
            ]
        },
    )


def _confirmed_review(definition, picked):
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    drafts = (
        [evt(form_events.Drafted, step_key="roles", changes=picked)] if picked else []
    )
    events = [
        evt(form_events.Started),
        evt(form_events.Answered, step_key="form"),
        *drafts,
        evt(form_events.Answered, step_key="roles"),
        evt(form_events.Answered, step_key="confirm"),
    ]
    return replay(definition, session, events)[-1]


@pytest.mark.parametrize(
    ("required", "error"),
    [
        ({"any": ["members", "bots"]}, "fill_one_field"),
        ({"all": ["bots"]}, "required_fields"),
    ],
)
def test_the_review_refuses_confirm_while_what_it_requires_is_empty(required, error):
    """The review's own rule spans the form: Confirm with none of its `any` keys
    given, or one of its `all` keys empty, saves nothing and says what is missing."""
    definition = _review_requiring(required)

    decision = _confirmed_review(
        definition, {"members": ["1"]} if "all" in required else {}
    )

    assert kinds(decision) == ["ShowError"]
    assert decision.effects[0].key == error
    assert decision.session.cursor == "confirm"


def test_the_review_confirms_once_one_key_of_its_rule_holds_a_value():
    definition = _review_requiring({"any": ["members", "bots"]})

    decision = _confirmed_review(definition, {"bots": ["2"]})

    assert "Commit" in kinds(decision)


def test_back_on_the_first_step_shows_the_intro_again_and_forgets_the_card():
    definition, decision = start("block_links")
    at_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    drafted = decide(
        definition,
        at_card.session,
        evt(
            form_events.Drafted,
            step_key="link_settings",
            changes={"allowed_chats": ["100"]},
        ),
    )

    back = decide(definition, drafted.session, evt(form_events.Back))

    assert kinds(back) == ["Render"] and back.session.cursor == "form"
    assert "link_settings" not in back.session.answers
    assert [button.action for button in screen(back).buttons] == ["confirm"]
    assert ("setup.step_back", {"step_key": "link_settings"}) in back.analytics


def _twitch_card():
    definition = REGISTRY.get("notifications_twitch")
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    return definition, decide(definition, child, evt(form_events.Started)).session


def test_back_on_a_childs_first_screen_hands_its_parent_nothing():
    """A child's first screen has nowhere to go back to on its own: Back closes it
    and hands the parent nothing, which shows what it showed before."""
    definition, child = _twitch_card()

    back = decide(definition, child, evt(form_events.Back))

    assert back.session.status is Status.CANCELLED
    [handed] = back.effects
    assert isinstance(handed, ResumeParent)
    assert (handed.parent_id, handed.cancelled, dict(handed.answers)) == (
        "p",
        True,
        {},
    )


def test_back_on_a_panel_edit_saves_nothing():
    definition = REGISTRY.get("block_links")
    session = new_session(
        (definition.key, 1),
        Edit(("link_settings",)),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        parent_id="p",
    )
    context = Context(document={"guild_id": "1", "mode": "block_all"})
    opened = decide(definition, session, evt(form_events.Started), context)
    assert [button.action for button in screen(opened).buttons][-1] == "back"

    back = decide(definition, opened.session, evt(form_events.Back), context)

    assert kinds(back) == ["ResumeParent"] and back.effects[0].cancelled
    assert "Commit" not in kinds(back)


def test_back_on_the_first_item_of_a_walked_list_shows_the_intro_again():
    definition, opened = start("notifications_twitch")
    at_list = decide(
        definition, opened.session, evt(form_events.Answered, step_key="form")
    )
    assert kinds(at_list) == ["OpenChild"]

    back = decide(
        definition,
        at_list.session,
        evt(form_events.ChildFinished, child_mode="add_item", cancelled=True),
    )

    assert kinds(back) == ["Render"] and back.session.cursor == "form"
    assert "notifications" not in back.session.answers


def test_back_on_the_review_of_a_walked_list_reopens_its_last_item():
    definition, opened = start("notifications_twitch")
    at_list = decide(
        definition, opened.session, evt(form_events.Answered, step_key="form")
    )
    item = {"channel": Answer("100"), "streamer": Answer("gaules")}
    review = decide(
        definition,
        at_list.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=item),
    )
    assert review.session.cursor == "confirm"

    back = decide(definition, review.session, evt(form_events.Back))

    [opened_child] = [
        effect for effect in back.effects if isinstance(effect, OpenChild)
    ]
    assert opened_child.session.mode == EditItem(0)
    assert opened_child.session.raw("streamer") == "gaules"
    assert back.session.cursor == "notifications"


def test_a_refused_value_shows_the_error_and_keeps_the_screen():
    definition = REGISTRY.get("stream_elements_commands")
    _, decision = start("stream_elements_commands")
    at_modal = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    assert kinds(at_modal) == ["Render"], "the streamer is a card item"
    refused = decide(
        definition,
        at_modal.session,
        evt(form_events.Answered, step_key="streamer", payload={"inputs": ["nobody"]}),
        Context(external={"twitch": {"user_id": None}}),
    )
    assert kinds(refused) == ["Render", "ShowError"]
    assert refused.effects[-1].key == "streamer_not_found"
    assert refused.session.refused.error_key == "streamer_not_found"
    assert refused.session.cursor == "streamer"
    accepted = decide(
        definition,
        refused.session,
        evt(form_events.Answered, step_key="streamer", payload={"inputs": ["Shroud"]}),
        Context(external={"twitch": {"user_id": "1"}}),
    )
    assert accepted.session.raw("streamer") == "shroud"
    assert accepted.session.cursor == "streamer", "the card shows what was typed"
    moved = decide(
        definition, accepted.session, evt(form_events.Answered, step_key="streamer")
    )
    assert moved.session.cursor == "confirm"


def test_card_done_refuses_missing_required_fields_with_their_labels():
    definition, decision = start("reminders_birthday")
    at_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    refused = decide(
        definition,
        at_card.session,
        evt(form_events.Answered, step_key="birthday_config"),
    )
    assert kinds(refused) == ["Render", "ShowError"]
    error = refused.effects[-1]
    assert is_field_refusal(error.key), "a plain sentence on a message of its own (R3)"
    fields = error.args["fields"]

    def named(key):
        return f"**{section_label(definition, 'birthday_config', key)}**" in fields

    assert named("channel") and named("timezone"), fields
    assert not named("notification_time"), "the time starts on 10:00"
    assert not named("mention_roles"), "a hidden select asks nothing"
    assert screen(refused).components[0].header.lines == (
        screen(at_card).components[0].header.lines
    ), "the card itself shows no error line"
    missing = ("channel", "timezone")
    assert refused.session.refused.missing == missing
    assert (
        "setup.required_missing",
        {
            "card_key": "birthday_config",
            "missing_count": 2,
            "missing_keys": list(missing),
        },
    ) in refused.analytics


def test_card_sections_open_pickers_and_changes_redraw_the_card():
    definition, decision = start("reminders_birthday")
    at_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    card = definition.step("birthday_config")
    picker = decide(
        definition,
        at_card.session,
        evt(
            form_events.SectionOpened,
            step_key="birthday_config",
            index=index_of(card, "channel"),
        ),
    )
    assert isinstance(screen(picker).components[0], Picker)
    chosen = decide(
        definition,
        picker.session,
        evt(form_events.Answered, step_key=section(card, "channel"), payload=["100"]),
    )
    assert isinstance(screen(chosen).components[0], Card)
    assert chosen.session.answers["birthday_config"].part("channel") == "100"
    mentioned = decide(
        definition,
        chosen.session,
        evt(
            form_events.Drafted,
            step_key="birthday_config",
            changes={"mention": ["here"]},
        ),
    )
    assert mentioned.session.answers["birthday_config"].part("mention") == "here"
    assert isinstance(screen(mentioned).components[0], Card)


def _exempt_section(session=None):
    definition, decision = start("block_links")
    on_card = [
        evt(form_events.Answered, step_key="form"),
        evt(form_events.Answered, step_key="link_settings"),
    ]
    at_card = replay(definition, decision.session, on_card)[-1]
    index = index_of(definition.step("link_settings"), "exempt")
    opened = decide(
        definition,
        at_card.session,
        evt(form_events.SectionOpened, step_key="link_settings", index=index),
    )
    return definition, index, opened


def test_a_selects_section_opens_one_screen_with_every_select():
    """bl-6: the channels and roles where Keiko never deletes links are one
    section of the card, and its button opens both selects together."""
    definition, index, opened = _exempt_section()

    pickers = screen(opened).components
    assert [picker.slot for picker in pickers] == ["allowed_chats", "allowed_roles"]
    assert [picker.kind for picker in pickers] == ["channel", "role"]
    assert opened.session.awaiting == f"section:{index}"
    exempt = definition.step("link_settings").sections[index]
    assert screen(opened).description == exempt.screen.description.get("pt-br")


def test_picking_on_a_screen_of_several_selects_keeps_it_open_until_back():
    definition, index, opened = _exempt_section()

    picked = decide(
        definition,
        opened.session,
        evt(
            form_events.Drafted,
            step_key="link_settings",
            changes={"allowed_chats": ["100"]},
        ),
    )
    pickers = screen(picked).components
    assert [picker.selected for picker in pickers] == [("100",), ()]
    roles = decide(
        definition,
        picked.session,
        evt(
            form_events.Drafted,
            step_key="link_settings",
            changes={"allowed_roles": ["7", "8"]},
        ),
    )
    back = decide(definition, roles.session, evt(form_events.PickerClosed))

    card = screen(back).components[0]
    assert isinstance(card, Card)
    group = next(view for view in card.sections if view.key == "exceptions")
    channels, roles = group.preview[:2]
    assert channels.endswith(" <#100>") and roles.endswith(" <@&7>, <@&8>")
    state = back.session.answers["link_settings"].parts
    assert (state["allowed_chats"], state["allowed_roles"]) == ("100", ["7", "8"])


@pytest.mark.parametrize(
    "mode,group,essentials,keys,held",
    [
        (
            "block_all",
            EXCEPTIONS,
            ["mode", "answer"],
            ["exceptions"],
            ["exempt", "allowed_links", "own_links"],
        ),
        (
            "allow_all",
            CHANNEL_EXCEPTIONS,
            ["mode", "blocked_links", "answer"],
            ["channel_exceptions"],
            ["exempt"],
        ),
    ],
)
def test_the_block_links_card_lists_what_it_lets_through_after_channels_and_roles(
    mode, group, essentials, keys, held
):
    """C1 (beta.2 round 3): the popular websites sit under the channels and
    roles; round 5 E draws the exceptions on their own screen; step 52 keeps the
    blocked links of "Bloquear alguns" on the essentials, beside the mode that
    requires them, and the exceptions on the optionals page. A mode picked as one
    value redraws the card with that mode's sections."""
    listed = Answer(({"link": Answer("spam.com")},))
    definition, decision = start("block_links", answers={"custom_links": listed})
    at_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    drafted, paged, opened = replay(
        definition,
        at_card.session,
        [
            evt(form_events.Drafted, step_key="link_settings", changes={"mode": mode}),
            evt(form_events.Answered, step_key="link_settings"),
            evt(form_events.SectionOpened, step_key="link_settings", index=group),
        ],
    )

    assert drafted.session.answers["link_settings"].part("mode") == mode
    card = screen(drafted).components[0]
    assert [view.key for view in card.sections] == essentials
    page = screen(paged).components[0]
    assert [view.key for view in page.sections] == keys
    exceptions = screen(opened).components[0]
    assert [view.key for view in exceptions.sections] == held
    exempt = next(view for view in exceptions.sections if view.key == "exempt")
    empty = ml("texts.empty_value", "pt-br")
    assert [line.endswith(f" {empty}") for line in exempt.preview] == [True, True]


def _member_card():
    definition = REGISTRY.get("reminders_birthday")
    child = new_session(
        (definition.key, 1),
        AddItem(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        parent_id="p",
    )
    return definition, decide(definition, child, evt(form_events.Started))


def _drafted(definition, decision, **changes):
    return decide(
        definition,
        decision.session,
        evt(form_events.Drafted, step_key="birthday_member_config", changes=changes),
    )


def _day(definition):
    return section(definition.composition.steps[0], "day")


def _typed_day(definition, decision, day):
    return decide(
        definition,
        decision.session,
        evt(form_events.Answered, step_key=_day(definition), payload={"inputs": [day]}),
    )


def test_card_done_stores_the_transformed_date_and_the_fields():
    """B3 (beta.2 round 3): the member is chosen on the card itself, so an
    item's sub-form is the card alone."""
    definition, started = _member_card()
    assert started.session.cursor == "birthday_member_config"
    member = _drafted(definition, started, user=["777"])
    month = _drafted(definition, member, month=["05"])
    day = _typed_day(definition, month, "12")
    done = decide(
        definition,
        day.session,
        evt(form_events.Answered, step_key="birthday_member_config"),
    )
    assert done.session.status is Status.COMPLETED
    handed = done.effects[0]
    assert isinstance(handed, ResumeParent)
    assert handed.answers["date"].raw == "05-12"
    assert handed.answers["user"].raw == "777"


def test_an_invalid_day_is_refused_inside_the_card():
    """B1 (beta.2 round 4): the day is typed in its modal again, and a day the
    month does not have is still refused, on a message of its own."""
    definition, started = _member_card()
    month = _drafted(definition, started, month=["02"])
    refused = _typed_day(definition, month, "31")

    assert kinds(refused) == ["Render", "ShowError"]
    assert refused.effects[-1].key == "invalid_date"
    assert refused.session.refused_on(_day(definition)).error_key == "invalid_date"
    assert refused.session.answers["birthday_member_config"].part("day") is None


def test_a_day_typed_before_the_month_waits_for_the_month():
    """B1 (beta.2 round 4): with no month yet, a day some month has is kept and
    a month it does not fit clears it (`dependents`); a text that is no
    day of any month is refused at once."""
    definition, started = _member_card()
    day = _typed_day(definition, started, "31")
    assert kinds(day) == ["Render"]
    month = _drafted(definition, day, month=["02"])
    assert month.session.answers["birthday_member_config"].part("day") is None

    for typed in ("32", "ab", "0"):
        refused = _typed_day(definition, started, typed)
        assert kinds(refused) == ["Render", "ShowError"], typed
        assert refused.effects[-1].key == "invalid_date"


def test_an_item_edit_never_changes_the_member_it_belongs_to():
    """Round 3 B: on a list whose `unique` is `immutable`, an edit draws
    the member as a line, no select, and a pick that still reaches it (an old
    message) changes nothing."""
    definition = REGISTRY.get("reminders_birthday")
    child = new_session(
        (definition.key, 1),
        EditItem(0),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        parent_id="p",
        answers={"user": Answer("777"), "date": Answer("05-12")},
    )
    started = decide(definition, child, evt(form_events.Started))
    [card] = screen(started).components
    member = next(view for view in card.sections if view.key == "member")
    assert (member.preview, member.controls, member.buttons) == (("> <@777>",), (), ())

    picked = _drafted(definition, started, user=["555"])
    assert picked.session.answers["birthday_member_config"].part("user") == "777"


def test_a_card_with_a_preview_leads_its_buttons_with_it():
    """P1 (beta.2): Preview comes first, then Done, Back when there is one; on a
    setup's middle step too since step 52 round 2, where release/v1 had it (the
    notices and the welcome card), before Next and Back."""
    definition = REGISTRY.get("notifications_twitch")
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    saved = Context(document={"guild_id": "1", "notifications": []})
    item = decide(definition, child, evt(form_events.Started), saved)
    in_setup = decide(definition, child, evt(form_events.Started))
    welcome_definition, opened = start("welcome_messages")
    welcome = decide(
        welcome_definition, opened.session, evt(form_events.Answered, step_key="form")
    )

    assert [(button.action, button.style) for button in screen(item).buttons] == [
        ("aside:preview", "secondary"),
        ("done", "success"),
        ("back", "secondary"),
    ]
    for middle in (in_setup, welcome):
        assert [(button.action, button.style) for button in screen(middle).buttons] == [
            ("aside:preview", "secondary"),
            ("done", "primary"),
            ("back", "secondary"),
        ]


def test_a_preview_waits_for_the_keys_its_card_declares_it_needs():
    """H (round 6): Preview with no streamer answers the declared error alone."""
    definition, at_card = _twitch_card()
    empty = decide(definition, at_card, evt(form_events.Aside, name="preview"))
    typed = at_card.with_answer(
        "notification", Answer(None, {"channel": "1", "streamer": "gaules"})
    )
    filled = decide(definition, typed, evt(form_events.Aside, name="preview"))
    listed = decide(
        definition,
        at_card,
        evt(form_events.Aside, name="preview", target="notifications$0"),
    )

    assert kinds(empty) == ["ShowError"]
    assert (empty.effects[0].key, empty.effects[0].warning) == (
        "notifications_twitch.ui.errors.preview_needs_streamer",
        True,
    )
    assert empty.session.answers == at_card.answers
    assert kinds(filled) == ["RunAside"]
    assert kinds(listed) == ["RunAside"], "an item of a list is always complete"


def test_a_preview_with_nothing_declared_always_runs():
    welcome_definition, opened = start("welcome_messages")
    card = decide(
        welcome_definition, opened.session, evt(form_events.Answered, step_key="form")
    )

    aside = decide(
        welcome_definition, card.session, evt(form_events.Aside, name="preview")
    )

    assert kinds(aside) == ["RunAside"]


def _customized(definition, session):
    """The card's messages turned to the admin's own on the mode select."""
    picked = {"notification_messages_mode": ["custom"]}
    drafted = evt(form_events.Drafted, step_key="notification", changes=picked)
    return decide(definition, session, drafted).session


def _messages_screen(definition, session):
    """The panel of the messages' own screen, opened from the card's button."""
    card = definition.composition.steps[0]
    index = index_of(card, "messages")
    opened = evt(form_events.SectionOpened, step_key="notification", index=index)
    return screen(decide(definition, session, opened)).components[0]


def test_the_variables_are_explained_on_the_screen_of_the_messages():
    """P2 (beta.2): the variables sit with the messages they fill, not on top. Since
    step 52 round 3 the admin's messages have a screen of their own, and its heading
    explains them, right above the messages; the card says nothing on top."""
    definition, at_card = _twitch_card()
    card = screen(decide(definition, at_card, evt(form_events.Started))).components[0]
    opened = _messages_screen(definition, _customized(definition, at_card))
    heading = opened.groups[0].parts[0].lines

    link = spelt("stream_link", "pt-br")
    assert link not in card.header.description
    assert not any(section.description for section in card.sections)
    assert "`{streamer}`" in "\n".join(heading)
    assert f"`{link}`" in "\n".join(heading)


def test_the_welcome_card_explains_its_variables_on_its_messages_item():
    """R6 (beta.2 round 2) put the welcome variables on top of the card, since a
    line under the messages was missed; step 52 (2026-11-26) moved them under the
    messages' label; round 3 (the owner: "polui") takes them off the step: they
    read where the admin types, on the messages' own screen and under the
    message's input in its modal."""
    definition = REGISTRY.get("welcome_messages")
    _, started = start("welcome_messages")
    at_card = decide(
        definition, started.session, evt(form_events.Answered, step_key="form")
    )
    card = screen(at_card).components[0]
    index = index_of(definition.step("welcome_config"), "messages")
    custom = decide(
        definition,
        at_card.session,
        evt(
            form_events.Drafted,
            step_key="welcome_config",
            changes={"welcome_messages_mode": ["custom"]},
        ),
    ).session
    opened = decide(
        definition,
        custom,
        evt(form_events.SectionOpened, step_key="welcome_config", index=index),
    )
    modal = decide(
        definition,
        custom,
        evt(
            form_events.SectionOpened, step_key="welcome_config", index=index, entry="0"
        ),
    )
    heading = "\n".join(screen(opened).components[0].groups[0].lines)

    assert not any(section.description for section in card.sections)
    user, count = spelt("user", "pt-br"), spelt("member_count", "pt-br")
    assert f"`{user}`" in heading and f"`{count}`" in heading
    assert user in screen(modal).components[0].inputs[0].description
    assert user not in card.header.description


def test_the_card_keeps_keiko_on_top_and_draws_the_streamer_beside_its_picture():
    """P3 (beta.2, tw-1, tw-2): the picture on top is always Keiko's, the setup
    frame's since step 52. The streamer's picture beside a short label left a hole
    above its button (round 2, t20); since round 4 (D1) the picture sits beside the
    label, the streamer, the link and the bio, the button on a row under them, and
    before the streamer is found the button sits beside the streamer's lines."""

    definition, at_card = _twitch_card()
    shown = screen(decide(definition, at_card, evt(form_events.Started)))
    before = shown.components[0]
    typed = decide(
        definition,
        at_card,
        evt(
            form_events.Answered,
            step_key=section(TWITCH_CARD, "streamer"),
            payload={"inputs": ["gaules"]},
        ),
        Context(
            external={
                "twitch": {
                    "user_id": "1",
                    "profile_image": "https://g.png",
                    "link": "https://www.twitch.tv/gaules",
                }
            }
        ),
    )
    after = screen(typed).components[0]

    def streamer(card):
        return next(section for section in card.sections if section.key == "streamer")

    assert shown.frame.thumbnail == screen(typed).frame.thumbnail == picture("default")
    assert (streamer(before).thumbnail, streamer(before).beside) == ("", True)
    found = streamer(after)
    assert (found.thumbnail, found.beside) == ("https://g.png", False)
    assert found.about[0] == "-# [twitch.tv/gaules](https://www.twitch.tv/gaules)"


def _typed(definition, session, key, inputs, found=None):
    card = definition.composition.steps[0]
    return decide(
        definition,
        session,
        evt(
            form_events.Answered,
            step_key=section(card, key),
            payload={"inputs": inputs},
        ),
        Context(external=found or {}),
    ).session


def _messages(session):
    return session.answers["notification"].part("notification_messages")


MESSAGES = index_of(TWITCH_CARD, "messages")


def _written(definition, session, entry, text):
    """`text` typed in the modal of the message at `entry`, a new one past the last."""
    card = definition.composition.steps[0]
    index = index_of(card, "messages")
    typed = evt(
        form_events.Answered,
        step_key=f"section:{index}${entry}",
        payload={"inputs": [text]},
    )
    return decide(definition, session, typed).session


TWITCH_FOUND = {"twitch": {"user_id": "1", "profile_image": ""}}


def test_the_suggested_message_keeps_its_variables_once_the_streamer_is_chosen():
    """tw-5 (beta.2) wrote the name and the link into the suggested message; since
    step 52 round 3 Keiko's message is kept as its template, like a message the admin
    types, so every message reads one way and the sender fills each live's own."""
    definition, at_card = _twitch_card()

    typed = _typed(definition, at_card, "streamer", ["@Gaules"], TWITCH_FOUND)

    suggested = ml("notifications_twitch.ui.announcement.message", "pt-br")
    assert _messages(typed) == [suggested]
    assert typed.answers["notification"].part("mention") == "everyone", (
        "a new notice mentions @everyone from its own field"
    )


def test_a_new_streamer_leaves_the_messages_as_typed():
    """tw-5 rewrote the old name and link written in the messages; since step 52
    round 3 the messages hold their variables, so a new streamer changes none of
    them: what the admin typed stays exactly as typed."""
    definition, at_card = _twitch_card()
    first = _customized(
        definition, _typed(definition, at_card, "streamer", ["gaules"], TWITCH_FOUND)
    )
    written = first
    for entry, text in enumerate(
        ["Bora GAULES! https://twitch.tv/gaules", "o gaulesfan fica", "{streamer}"]
    ):
        written = _written(definition, written, entry, text)

    changed = _typed(definition, written, "streamer", ["cellbit"], TWITCH_FOUND)

    assert _messages(changed) == [
        "Bora GAULES! https://twitch.tv/gaules",
        "o gaulesfan fica",
        "{streamer}",
    ]


def test_the_chosen_youtuber_leaves_the_typed_message_with_its_variables():
    """yt-3 (beta.2) wrote the channel name in; since step 52 round 3 a message keeps
    every variable, the sender filling the youtuber and the video it announces."""
    definition = REGISTRY.get("notifications_youtube_video")
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    at_card = decide(definition, child, evt(form_events.Started)).session
    custom = _customized(definition, at_card)
    written = _written(definition, custom, 0, "{youtuber} postou: {video_link}")
    found = {"youtube": {"channel_id": "UC1", "profile_image": ""}}

    typed = _typed(definition, written, "youtuber", ["pewdiepie"], found)

    assert _messages(typed) == ["{youtuber} postou: {video_link}"]


def _mode_select(card_screen):
    messages = next(view for view in card_screen.sections if view.key == "messages")
    return messages, messages.controls[0]


def test_a_notice_posts_keiko_s_message_until_the_admin_picks_their_own():
    """Step 52 round 3 (the owner's "Padrão do Keiko ou Personalizado"): the messages
    item reads Keiko's message, filled for the streamer once it is typed, under a
    select on Keiko's default, with no button; the notice saves the mode."""
    definition, at_card = _twitch_card()
    typed = _typed(definition, at_card, "streamer", ["gaules"], TWITCH_FOUND)
    card = screen(
        decide(definition, typed, evt(form_events.ScreenRequested))
    ).components[0]
    messages, select = _mode_select(card)

    assert "{streamer} está ao vivo! {link_da_live}" in "\n".join(messages.preview)
    assert [(option.value, option.selected) for option in select.options] == [
        ("default", True),
        ("custom", False),
    ]
    assert [option.label for option in select.options] == [
        ml("texts.badges.default", "pt-br"),
        ml("texts.badges.custom", "pt-br"),
    ]
    assert messages.buttons == (), "nothing to edit while Keiko's message is kept"
    assert typed.answers["notification"].part("notification_messages_mode") == (
        "default"
    )


def test_picking_custom_starts_from_keiko_s_message_on_a_screen_of_its_own():
    """Step 52 round 3: Personalizado adds Editar mensagens under the select, which
    opens the messages' own screen, headed by the name the card gives them, with Add
    beside it, then Keiko's message as the first one, its Edit only, since a notice
    keeps one message at least."""
    definition, at_card = _twitch_card()
    typed = _typed(definition, at_card, "streamer", ["gaules"], TWITCH_FOUND)
    custom = _customized(definition, typed)
    card = screen(
        decide(definition, custom, evt(form_events.ScreenRequested))
    ).components[0]
    messages, select = _mode_select(card)
    opened = _messages_screen(definition, custom)
    head, first = opened.groups[0].parts[0], opened.groups[1]

    assert [option.selected for option in select.options] == [False, True]
    assert [button.action for button in messages.buttons] == [f"section:{MESSAGES}"]
    section = TWITCH_CARD.sections[MESSAGES]
    assert head.lines[0] == f"## {section.label.get('pt-br')} {section.emoji}"
    assert head.beside is not None
    assert (head.button, head.beside.disabled) == (f"section:{MESSAGES}$1", False)
    assert first.lines == ("**1.** {streamer} está ao vivo! {link_da_live}",)
    assert [button.action for button in first.actions] == [f"section:{MESSAGES}$0"]


def test_messages_are_added_edited_and_removed_one_modal_each():
    """Step 52 round 3: Add opens an empty modal of one input, Edit the message it
    sits beside, the red Remove drops one while two or more are left, and Add goes
    off at the most the notice keeps; the screen stays open through each change."""
    definition, at_card = _twitch_card()
    custom = _customized(definition, at_card)
    index = MESSAGES
    added = decide(
        definition,
        custom,
        evt(form_events.SectionOpened, step_key="notification", index=index, entry="1"),
    )
    edited = decide(
        definition,
        custom,
        evt(form_events.SectionOpened, step_key="notification", index=index, entry="0"),
    )
    opened = decide(
        definition,
        custom,
        evt(form_events.SectionOpened, step_key="notification", index=index),
    ).session
    full = opened
    for entry, text in enumerate(["Bora!", "Ao vivo!"], start=1):
        full = _written(definition, full, entry, text)
    removed = decide(
        definition,
        full,
        evt(form_events.SectionReset, step_key="notification", index=index, entry="1"),
    ).session
    shown = screen(
        decide(definition, full, evt(form_events.ScreenRequested))
    ).components[0]

    assert kinds(added) == ["OpenModal"]
    assert added.effects[0].arg == f"section:{index}$1"
    [field] = added.effects[0].screen.components[0].inputs
    assert field.default is None and field.max_length == 100
    [prefilled] = edited.effects[0].screen.components[0].inputs
    assert prefilled.default == ml(
        "notifications_twitch.ui.announcement.message", "pt-br"
    )
    assert len(_messages(full)) == 3
    adder = shown.groups[0].parts[0].beside
    assert adder is not None and adder.disabled, "Add is off at three messages"
    assert [len(group.actions) for group in shown.groups[1:]] == [2, 2, 2]
    assert shown.groups[1].actions[1].style == "danger"
    assert _messages(removed)[1:] == ["Ao vivo!"]
    assert removed.opened_group == "messages", "the screen stays open"


def test_back_to_keiko_s_default_drops_the_admin_messages():
    """Step 52 round 3: Padrão do Keiko posts Keiko's message again, so the admin's
    are let go and a later Personalizado starts from Keiko's message."""
    definition, at_card = _twitch_card()
    typed = _typed(definition, at_card, "streamer", ["gaules"], TWITCH_FOUND)
    custom = _written(definition, _customized(definition, typed), 0, "Bora!")
    back = {"notification_messages_mode": ["default"]}
    reset = decide(
        definition,
        custom,
        evt(form_events.Drafted, step_key="notification", changes=back),
    ).session

    assert _messages(custom) == ["Bora!"]
    assert _messages(reset) == ["{streamer} está ao vivo! {link_da_live}"]
    assert reset.answers["notification"].part("notification_messages_mode") == (
        "default"
    )


def test_a_notice_saves_whether_it_keeps_keiko_s_message():
    """Step 52 round 3: the notice's item keeps its mode beside its messages, never
    listed on a summary, so the sender knows which to post."""
    definition = REGISTRY.get("notifications_twitch")
    item = {
        "notification_messages": Answer(["Bora!"]),
        "notification_messages_mode": Answer("custom"),
    }

    [saved] = to_document(
        definition.steps, {"notifications": Answer((item,))}, "pt-br"
    )["notifications"]["values"]

    assert saved["notification_messages_mode"]["value"] == "custom"
    assert saved["notification_messages_mode"]["hidden"] is True
    assert saved["notification_messages"]["value"] == ["Bora!"]
    assert saved["notification_messages"]["style"] == "code-block"


NOTICES = (
    "notifications_twitch",
    "notifications_kick",
    "notifications_youtube_live",
    "notifications_youtube_video",
)


@pytest.mark.parametrize("form", NOTICES)
def test_one_message_reads_quoted_and_several_in_their_code_block(form):
    """The owner's marks (step 52 round 6, v40): a notice's step drew its one
    message in a code block, where reaction roles' "Mensagem para o usuário" reads
    quoted under its label. Guaranteed: one message, Keiko's on Padrão do Keiko or
    the admin's on Personalizado, reads quoted with no bullet; several read in their
    code block, one bullet each."""
    definition = REGISTRY.get(form)
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    at_card = decide(definition, child, evt(form_events.Started)).session
    keiko = ml(f"{form}.ui.announcement.message", "pt-br")
    custom = _customized(definition, at_card)
    several = custom
    for entry, typed in enumerate(("Bora!", "Ao vivo!", "Corre!")):
        several = _written(definition, several, entry, typed)

    def drawn(session):
        card = screen(decide(definition, session, evt(form_events.ScreenRequested)))
        return _mode_select(card.components[0])[0].preview

    assert drawn(at_card) == (markdown.value(keiko),)
    assert drawn(custom) == (markdown.value(keiko),)
    assert drawn(several) == ("```• Bora!\n• Ao vivo!\n• Corre!```",)


REACTION_ROLES = REGISTRY.get("reaction_roles")
MENU_CARD = REACTION_ROLES.composition.steps[0]
REPLY = index_of(MENU_CARD, "reply")


def _menu_card():
    child = new_session(
        (REACTION_ROLES.key, 1),
        AddItem(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        parent_id="p",
    )
    return decide(REACTION_ROLES, child, evt(form_events.Started)).session


def _reply_mode(session, mode):
    picked = evt(form_events.Drafted, step_key="menu", changes={"reply_mode": [mode]})
    return decide(REACTION_ROLES, session, picked).session


def _reply(session):
    card = screen(decide(REACTION_ROLES, session, evt(form_events.ScreenRequested)))
    reply = next(view for view in card.components[0].sections if view.key == "reply")
    return reply, reply.controls[0]


def test_a_menus_message_is_keiko_s_the_admins_or_none_on_the_standard_select():
    """The owner's marks (step 52 round 4, v40 and v50): "Mensagem para o usuário"
    drew its message in a code block beside an Editar, out of the standard the other
    commands' messages follow. Guaranteed: the menu's one message reads quoted under
    its label, never in a code block, over the select Padrão do Keiko /
    Personalizado / Nenhuma; Personalizado adds Editar under the select, which opens
    the message's modal at once (there is no list of one message to open); Nenhuma
    draws no message and no Editar, and keeps no message."""
    at_card = _menu_card()
    keiko = ml("reaction_roles.ui.announcement.message", "pt-br")
    badges = [
        ml(f"texts.badges.{mode}", "pt-br") for mode in ("default", "custom", "none")
    ]

    kept, select = _reply(at_card)
    custom = _reply_mode(at_card, "custom")
    opened = decide(
        REACTION_ROLES,
        custom,
        evt(form_events.SectionOpened, step_key="menu", index=REPLY),
    )
    typed = decide(
        REACTION_ROLES,
        custom,
        evt(
            form_events.Answered,
            step_key=f"section:{REPLY}",
            payload={"inputs": ["Oi {user}!"]},
        ),
    ).session
    own, _ = _reply(typed)
    none = _reply_mode(typed, "none")
    nothing, chosen = _reply(none)

    assert kept.preview == (f"> {keiko}",)
    assert [option.label for option in select.options] == badges
    assert [option.selected for option in select.options] == [True, False, False]
    assert kept.buttons == ()
    assert [button.action for button in _reply(custom)[0].buttons] == [
        f"section:{REPLY}"
    ]
    assert kinds(opened) == ["OpenModal"]
    [field] = opened.effects[0].screen.components[0].inputs
    assert field.default == keiko
    assert own.preview == ("> Oi {user}!",)
    assert typed.answers["menu"].part("reply") == ["Oi {user}!"]
    assert (nothing.preview, nothing.buttons) == ((), ())
    assert [option.selected for option in chosen.options] == [False, False, True]
    assert none.answers["menu"].part("reply_mode") == "none"
    assert not none.answers["menu"].part("reply")


def test_an_unknown_streamer_is_told_apart_and_its_modal_keeps_what_was_typed():
    """Broke as (tw-10, PR8 #33): the card lost what the admin typed, and the
    analytics said required fields were missing when a validator had refused
    the value. Since beta.2 round 2 (R3) the error is a message of its own
    again, never a line inside the card."""
    definition, at_card = _twitch_card()
    streamer = index_of(TWITCH_CARD, "streamer")
    refused = decide(
        definition,
        at_card,
        evt(
            form_events.Answered,
            step_key=f"section:{streamer}",
            payload={"inputs": ["naoexiste"]},
        ),
        Context(external={"twitch": {"user_id": None}}),
    )

    names = [name for name, _ in refused.analytics]
    assert "setup.required_missing" not in names, refused.analytics
    assert (
        "setup.validation_failed",
        {
            "step_key": "notification",
            "validation": "streamer-not-found",
            "error_key": "streamer-not-found",
            "tried": "naoexiste",
        },
    ) in refused.analytics
    assert kinds(refused) == ["Render", "ShowError"], kinds(refused)
    assert refused.effects[-1].key == "streamer_not_found"
    card = screen(refused).components[0]
    lines = "\n".join(
        next(section for section in card.sections if section.index == streamer).preview
    )
    assert ml("errors.streamer_not_found.message", "pt-br") not in lines, lines
    assert refused.session.refused.inputs == ("naoexiste",)

    reopened = decide(
        definition,
        refused.session,
        evt(form_events.SectionOpened, step_key="notification", index=streamer),
    )
    modal = screen(reopened).components[0]
    assert modal.inputs[0].default == "naoexiste", "the modal keeps what was typed"


def test_a_refused_text_step_keeps_its_card_and_tells_why_apart():
    """The text step is a card item (step 52): a refused value is never its value,
    so the item still reads empty and marked, the error is told apart, and the
    modal opens again with what was typed."""
    definition = REGISTRY.get("stream_elements_commands")
    _, decision = start("stream_elements_commands")
    at_modal = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    refused = decide(
        definition,
        at_modal.session,
        evt(form_events.Answered, step_key="streamer", payload={"inputs": ["nobody"]}),
        Context(external={"twitch": {"user_id": None}}),
    )

    assert kinds(refused) == ["Render", "ShowError"], kinds(refused)
    card = screen(refused).components[0]
    assert isinstance(card, Card)
    [typed] = card.sections
    lines = "\n".join(typed.preview)
    assert lines == f"> {ml('texts.empty_value', 'pt-br')}", lines
    assert typed.heading.endswith(ml("texts.setup_frame.required_mark", "pt-br"))
    again = decide(
        definition,
        refused.session,
        evt(form_events.SectionOpened, step_key="streamer", index=typed.index),
    )
    assert kinds(again) == ["OpenModal"]
    assert screen(again).components[0].inputs[0].default == "nobody"


def _card_actions(review):
    """What the buttons inside the review's card report, in the order drawn."""
    found = []
    for group in review.components[0].groups:
        for part in group.parts:
            found.append(part.button)
            found += [button.action for button in part.actions]
        found += [button.action for button in group.actions]
    return found


def test_a_composition_opens_a_child_and_its_result_lands_on_the_review():
    definition, decision = start("notifications_twitch")
    opened = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    assert opened.session.status is Status.AWAITING and kinds(opened) == ["OpenChild"]
    child = opened.effects[0].session
    assert child.parent_id == opened.session.id and child.mode == AddItem()
    item = {
        "channel": Answer("100"),
        "streamer": Answer("gaules"),
        "notification_messages": Answer("hi"),
    }
    back = decide(
        definition,
        opened.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=item),
    )
    assert back.session.cursor == "confirm"
    assert len(back.session.answers["notifications"].raw) == 1
    review = screen(back)
    assert [button.action for button in review.buttons] == ["confirm", "back"]
    assert _card_actions(review) == [
        "add:notifications",
        "edit:notifications$0",
        "aside:preview:notifications$0",
    ]
    lines = [line for group in review.components[0].groups for line in group.lines]
    assert any("gaules" in line for line in lines)


def test_the_review_removes_items_by_index_and_offers_remove_only_with_two():
    definition, decision = start("notifications_twitch")
    opened = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    items = [
        {"channel": Answer("100"), "streamer": Answer(name)}
        for name in ("gaules", "cellbit")
    ]
    one = decide(
        definition,
        opened.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=items[0]),
    )
    added = decide(definition, one.session, evt(form_events.AddRequested))
    two = decide(
        definition,
        added.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=items[1]),
    )
    assert "remove:notifications" not in _card_actions(screen(one))
    assert [button.action for button in screen(two).buttons] == ["confirm", "back"]
    assert _card_actions(screen(two))[-1] == "remove:notifications"
    picker = decide(definition, two.session, evt(form_events.RemoveRequested))
    select = screen(picker).components[0]
    assert [option.label for option in select.options] == ["gaules", "cellbit"]
    assert select.max_values == 1, "the list keeps the one streamer it needs"
    chosen = decide(
        definition,
        picker.session,
        evt(form_events.TargetsChosen, values=("notifications$0",)),
    )
    assert "- gaules" in screen(chosen).description
    assert [button.action for button in screen(chosen).buttons] == [
        "remove_items",
        "picker_back",
    ]
    removed = decide(definition, chosen.session, evt(form_events.RemovalConfirmed))
    assert [
        item["streamer"].raw for item in removed.session.answers["notifications"].raw
    ] == ["cellbit"]


def test_an_item_edited_onto_another_items_key_leaves_one_item():
    """The merge looked for another item with the same `unique.key` value but
    compared the loop index with itself, so it never found one."""
    links = tuple(
        {"link": Answer(link)} for link in ("meusite.com.br", "docs.example.org")
    )
    definition, decision = start("block_links", answers={"custom_links": Answer(links)})
    edited = decide(
        definition,
        decision.session,
        evt(
            form_events.ChildFinished,
            child_mode="edit_item",
            answers={"link": Answer("meusite.com.br")},
            index=1,
        ),
    )
    listed = edited.session.answers["custom_links"].raw
    assert [item["link"].raw for item in listed] == ["meusite.com.br"]


def test_back_on_the_remove_dropdown_redraws_the_review():
    definition, decision = start("notifications_twitch")
    opened = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    session = opened.session
    for name in ("gaules", "cellbit"):
        added = decide(
            definition,
            session,
            evt(
                form_events.ChildFinished,
                child_mode="add_item",
                answers={"channel": Answer("100"), "streamer": Answer(name)},
            ),
        )
        session = decide(
            definition, added.session, evt(form_events.AddRequested)
        ).session
    session = session.with_status(Status.ACTIVE)
    picker = decide(definition, session, evt(form_events.RemoveRequested))
    assert [button.action for button in screen(picker).buttons] == ["picker_back"]
    back = decide(definition, picker.session, evt(form_events.PickerClosed))
    assert back.session.status is Status.ACTIVE
    assert back.session.cursor == "confirm"
    groups = screen(back).components[0].groups
    assert any("cellbit" in line for group in groups for line in group.lines)


def test_the_gallery_and_the_file_upload_follow_the_design():
    definition, decision = start("welcome_messages")
    card = definition.step("welcome_config")
    at_card = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    assert isinstance(screen(at_card).components[0], Card)
    gallery = decide(
        definition,
        at_card.session,
        evt(
            form_events.SectionOpened,
            step_key="welcome_config",
            index=index_of(card, "design"),
        ),
    )
    assert isinstance(screen(gallery).components[0], Gallery)

    design = section(card, "design")
    custom = decide(
        definition,
        gallery.session,
        evt(form_events.Answered, step_key=design, payload="custom_only"),
    )
    assert "image" in [view.key for view in screen(custom).components[0].sections]
    server = decide(
        definition,
        gallery.session,
        evt(form_events.Answered, step_key=design, payload="server_blur"),
    )
    shown = [view.key for view in screen(server).components[0].sections]
    assert "image" not in shown


def test_choice_steps_type_their_values():
    from tests.forms.form.gate_fixtures import gated_list

    definition = gated_list()
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60
    )
    opened = decide(definition, session, evt(form_events.Started))
    gate = decide(
        definition, opened.session, evt(form_events.Answered, step_key="form")
    )
    assert isinstance(screen(gate).components[0], Choice)
    yes = decide(
        definition,
        gate.session,
        evt(form_events.Answered, step_key="add_now", payload="True"),
    )
    assert yes.session.raw("add_now") is True
    assert kinds(yes) == ["OpenChild"], "the composition opens right away"


def test_an_accepted_event_moves_the_deadline_forward():
    """Found running the local bot: a session died thirty minutes after it
    opened, however recently the admin had clicked, because `expires_at` was
    fixed at creation. A discord.py view, which the old engine used, counted its
    timeout from the last interaction."""
    definition, decision = start("block_links")
    later = NOW + timedelta(seconds=45)

    moved = decide(
        definition,
        decision.session,
        evt(form_events.Answered, step_key="form"),
        Context(now=later, ttl_seconds=60),
    )

    assert moved.session.expires_at == later + timedelta(seconds=60)


def test_a_rejected_event_leaves_the_deadline_where_it_was():
    definition, decision = start("block_links")
    answered = evt(form_events.Answered, step_key="form")
    first = decide(
        definition,
        decision.session,
        answered,
        Context(now=NOW + timedelta(seconds=10), ttl_seconds=60),
    )

    again = decide(
        definition,
        first.session,
        answered,
        Context(now=NOW + timedelta(seconds=50), ttl_seconds=60),
    )

    assert again.rejected is not None
    assert again.session.expires_at == first.session.expires_at


def test_a_card_that_needs_one_of_its_selects_refuses_done_when_every_one_is_empty():
    """Broke as: default roles saved with both dropdowns empty. Since beta.2
    (dr-2) the roles are a card, and `required.any` keeps that refusal: Done
    stays on the card and says, on a message of its own, that one is needed.
    Auto roles moved its rule to the summary once a rung could stand in for the
    roles (PR10); the card's rule stays for every card that declares it."""
    definition = _review_requiring({}, card_required={"any": ["members", "bots"]})
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    step = replay(
        definition,
        session,
        [evt(form_events.Started), evt(form_events.Answered, step_key="form")],
    )[-1]
    assert step.session.cursor == "roles"

    empty = decide(
        definition, step.session, evt(form_events.Answered, step_key="roles")
    )
    assert kinds(empty) == ["Render", "ShowError"]
    assert empty.effects[-1].key == "fill_one_field"
    assert empty.session.refused.missing == ("members", "bots")
    header = screen(empty).components[0].header
    assert header.lines == screen(step).components[0].header.lines, (
        "the card itself shows no error line"
    )
    assert empty.session.cursor == "roles"
    drafted = decide(
        definition,
        empty.session,
        evt(form_events.Drafted, step_key="roles", changes={"members": ["202"]}),
    )
    one = decide(
        definition, drafted.session, evt(form_events.Answered, step_key="roles")
    )
    assert one.session.cursor == "confirm"


def test_confirming_the_member_picker_on_the_review_does_not_save():
    """Broke as: Confirm on the member picker opened from the birthday review ran
    the review's Confirm and saved the whole setup."""
    definition = REGISTRY.get("reminders_birthday")
    session = (
        new_session(
            (definition.key, definition.version),
            Setup(),
            ORIGIN,
            ttl_seconds=60,
            now=NOW,
            answers={"reminders_birthday": Answer([{"user": Answer("777")}])},
        )
        .moved_to("confirm")
        .with_status(Status.AWAITING, awaiting="edit")
    )
    picker = decide(
        definition, session, evt(form_events.TargetChosen, value="reminders_birthday")
    )
    assert picker.session.awaiting == "member:edit"
    drafted = decide(
        definition,
        picker.session,
        evt(form_events.Drafted, step_key="confirm", changes={"member": ["777"]}),
    )
    confirmed = decide(
        definition, drafted.session, evt(form_events.Answered, step_key="confirm")
    )
    assert not [effect for effect in confirmed.effects if isinstance(effect, Commit)]
    assert kinds(confirmed) == ["OpenChild"]


def _youtube_typed(external, items=()):
    definition = REGISTRY.get("notifications_youtube_video")
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    at_card = decide(definition, child, evt(form_events.Started)).session
    typed = evt(
        form_events.Answered,
        step_key=section(YOUTUBE_CARD, "youtuber"),
        payload={"inputs": ["ghost"]},
    )
    return decide(definition, at_card, typed, Context(external=external, items=items))


def test_a_youtube_refusal_names_the_error_block_of_its_copy():
    """The YouTube channel errors live in its copy, in snake_case like every key of
    a schema-checked copy."""
    missing = _youtube_typed({"youtube": {"channel_id": None}})
    taken = _youtube_typed(
        {"youtube": {"channel_id": "UC1"}}, ({"youtuber": {"value": "ghost"}},)
    )

    block = "notifications_youtube_video.ui.errors.youtuber"
    assert missing.effects[-1].key == f"{block}_not_found"
    assert taken.effects[-1].key == f"{block}_already_registered"


def _recorded(decision):
    return [
        props["error_key"]
        for name, props in decision.analytics
        if name == "setup.validation_failed"
    ]


def _twitch_typed(external, items=()):
    definition, at_card = _twitch_card()
    typed = evt(
        form_events.Answered,
        step_key=section(TWITCH_CARD, "streamer"),
        payload={"inputs": ["gaules"]},
    )
    return decide(definition, at_card, typed, Context(external=external, items=items))


def _thirty_first_of_february():
    definition, started = _member_card()
    return _typed_day(definition, _drafted(definition, started, month=["02"]), "31")


@pytest.mark.parametrize(
    "refused, released",
    [
        (lambda: _twitch_typed({"twitch": {"user_id": None}}), "streamer-not-found"),
        (
            lambda: _twitch_typed(TWITCH_FOUND, ({"streamer": {"value": "gaules"}},)),
            "streamer-already-registered",
        ),
        (
            lambda: _youtube_typed({"youtube": {"channel_id": None}}),
            "youtuber-not-found",
        ),
        (
            lambda: _youtube_typed(
                {"youtube": {"channel_id": "UC1"}}, ({"youtuber": {"value": "ghost"}},)
            ),
            "youtuber-already-registered",
        ),
        (_thirty_first_of_february, "invalid-date"),
    ],
    ids=[
        "streamer-missing",
        "streamer-taken",
        "youtuber-missing",
        "youtuber-taken",
        "day",
    ],
)
def test_a_refusal_is_recorded_under_the_name_released_versions_recorded(
    refused, released
):
    """Broke as: the copy schema renamed the error blocks to snake_case and moved
    YouTube's into its copy, so `setup.validation_failed` recorded
    `notifications_youtube_video.errors.youtuber-not-found` where every released
    version recorded `youtuber-not-found`, splitting the series the friction and
    drop-off reports count by. Shared behaviour: the one seam that spells a
    recorded error name (`Form.refuse`). Guaranteed: a refusal is recorded under
    its bare error name, kebab-case, without its copy path, as released versions
    recorded it."""
    assert _recorded(refused()) == [released]


def test_a_card_modal_is_validated_with_the_other_items_and_the_lookup():
    """A card modal validated with its answers only: a streamer check that needs
    the Twitch lookup and the other items always refused."""
    from tests.helpers.forms import streamer_card

    definition = streamer_card()
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    ).moved_to("streamer_card")
    streamer = section(definition.step("streamer_card"), "streamer")
    typed = evt(
        form_events.Answered, step_key=streamer, payload={"inputs": ["@Shroud"]}
    )

    missing = decide(
        definition, session, typed, Context(external={"twitch": {"user_id": None}})
    )
    assert kinds(missing) == ["Render", "ShowError"]
    assert missing.session.refused_on(streamer).error_key == "streamer_not_found"

    found = decide(
        definition, session, typed, Context(external={"twitch": {"user_id": "1"}})
    )
    assert found.session.answers["streamer_card"].part("streamer") == "shroud"

    taken = decide(
        definition,
        session,
        typed,
        Context(
            external={"twitch": {"user_id": "1"}},
            items=({"streamer": {"value": "shroud"}},),
        ),
    )
    assert taken.session.refused.error_key == "streamer_already_registered"


def _welcome_card_session(answers=None):
    from tests.forms.form.card_fixtures import welcome_like_card

    definition = welcome_like_card()
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers=answers,
    ).moved_to("welcome_card")
    return definition, session


def _welcome_section(definition, key):
    return section(definition.step("welcome_card"), key)


def test_a_modal_input_section_keeps_every_field_and_joins_unkeyed_ones():
    definition, session = _welcome_card_session()
    typed = evt(
        form_events.Answered,
        step_key=_welcome_section(definition, "messages"),
        payload={"inputs": ["Oi!", "Bem-vindo {user}", "Divirta-se", "Até mais"]},
    )

    changed = decide(definition, session, typed)

    state = changed.session.answers["welcome_card"].parts
    assert state["title"] == "Oi!"
    assert state["messages"] == "Bem-vindo {user};Divirta-se"
    assert state["footer"] == "Até mais"


def test_a_dependent_key_survives_a_change_its_validator_accepts():
    """Broke as: the dependents handed the validator the whole card state
    instead of the dependent value, so every validator but validate_date read a
    stringified mapping, found a space in it, and cleared the key on any change.
    Shared behaviour: the Check contract of app/forms/form/responses/
    validations.py. Consumer that exposed it: a card section whose reset rule
    names any validator other than validate_date. What must stay guaranteed: a
    reset rule clears its key only when the validator refuses that key's own
    value."""
    from tests.forms.form.card_fixtures import dependents_card

    definition = dependents_card()
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers={"mode": Answer("block"), "link": Answer("example.com")},
    ).moved_to("site_card")

    changed = decide(
        definition,
        session,
        evt(
            form_events.Answered,
            step_key=section(definition.step("site_card"), "mode"),
            payload="allow",
        ),
    )

    state = changed.session.answers["site_card"].parts
    assert state["mode"] == "allow"
    assert state["link"] == "example.com"


def test_a_dependent_key_is_cleared_when_its_own_value_stops_being_valid():
    from tests.forms.form.card_fixtures import dependents_card

    definition = dependents_card()
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers={"mode": Answer("block"), "link": Answer("not a link")},
    ).moved_to("site_card")

    changed = decide(
        definition,
        session,
        evt(
            form_events.Answered,
            step_key=section(definition.step("site_card"), "mode"),
            payload="allow",
        ),
    )

    assert changed.session.answers["site_card"].parts["link"] is None


def test_a_card_modal_asks_for_the_long_box_its_fields_declare():
    """Broke as: moving the message steps into card sections dropped their
    `multiline`, so a hundred character message typed in a one line box."""
    from app.forms.form.form_yaml import DiskSource, compile_form

    definition = compile_form("welcome_messages", DiskSource().load("welcome_messages"))
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
    ).moved_to("welcome_config")
    card = definition.step("welcome_config")
    index = next(
        position
        for position, section in enumerate(card.sections)
        if section.key == "messages"
    )

    inputs = [
        screen(
            decide(
                definition,
                session,
                evt(
                    form_events.SectionOpened,
                    step_key="welcome_config",
                    index=index,
                    entry=entry,
                ),
            )
        )
        .components[0]
        .inputs[0]
        for entry in ("title", "0", "footer")
    ]
    section = card.sections[index]
    declared = (section.title, section.modal.input, section.footer)
    assert [one.multiline for one in inputs] == [field.multiline for field in declared]


def test_a_multi_field_modal_opens_with_the_saved_values():
    definition, session = _welcome_card_session(
        {"title": Answer("Oi!"), "messages": Answer("A;B"), "footer": Answer("F")}
    )

    card = definition.step("welcome_card")
    opened = decide(
        definition,
        session,
        evt(
            form_events.SectionOpened,
            step_key="welcome_card",
            index=index_of(card, "messages"),
        ),
    )

    inputs = screen(opened).components[0].inputs
    assert [text_input.default for text_input in inputs] == ["Oi!", "A", "B", "F"]


def test_a_design_section_opens_the_gallery_and_keeps_the_chosen_design():
    definition, session = _welcome_card_session()
    card = definition.step("welcome_card")
    design = _welcome_section(definition, "design")

    opened = decide(
        definition,
        session,
        evt(
            form_events.SectionOpened,
            step_key="welcome_card",
            index=index_of(card, "design"),
        ),
    )
    gallery = screen(opened).components[0]
    assert isinstance(gallery, Gallery)
    assert [shown.key for shown in gallery.designs] == ["server_blur", "custom_only"]
    assert [button.action for button in screen(opened).buttons] == ["picker_back"]
    assert opened.session.awaiting == design

    chosen = decide(
        definition,
        opened.session,
        evt(form_events.Answered, step_key=design, payload="custom_only"),
    )
    assert chosen.session.answers["welcome_card"].part("design") == "custom_only"
    refused = decide(
        definition,
        chosen.session.with_status(Status.ACTIVE, awaiting=design),
        evt(form_events.Answered, step_key=design, payload="nope"),
    )
    assert refused.session.answers["welcome_card"].part("design") == "custom_only"


def test_a_file_upload_section_without_a_mode_counts_as_set_once_it_has_an_image():
    definition, session = _welcome_card_session({"channel": Answer("100")})
    design = _welcome_section(definition, "design")
    custom = decide(
        definition,
        session.with_status(Status.ACTIVE, awaiting=design),
        evt(form_events.Answered, step_key=design, payload="custom_only"),
    )

    missing = decide(
        definition, custom.session, evt(form_events.Answered, step_key="welcome_card")
    )
    assert kinds(missing) == ["Render", "ShowError"]
    assert missing.session.refused.missing == ("image",)

    uploaded = decide(
        definition,
        custom.session,
        evt(
            form_events.Answered,
            step_key=_welcome_section(definition, "image"),
            payload={"url": "https://x/i.png"},
        ),
    )
    state = uploaded.session.answers["welcome_card"].parts
    assert state["image"] == "https://x/i.png" and "" not in state
    done = decide(
        definition, uploaded.session, evt(form_events.Answered, step_key="welcome_card")
    )
    assert not done.session.on_optionals, "a card with no optionals page moves on"
    assert done.session.answers["image"].raw == "https://x/i.png"


def test_a_part_edit_from_the_review_returns_to_the_review():
    from tests.forms.form.card_fixtures import welcome_like_card

    definition = welcome_like_card(by_field=True)
    answers = {
        "channel": Answer("100"),
        "design": Answer("server_blur"),
        "title": Answer("Oi!"),
        "messages": Answer("A;B"),
        "footer": Answer("F"),
    }
    review = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers=answers,
    ).moved_to("confirm")
    opened, started = open_part(definition, review, Context(), "welcome_card/channel")
    chosen = decide(
        definition,
        started.session,
        evt(form_events.Drafted, step_key="welcome_card", changes={"channel": ["101"]}),
    )
    handed = next(
        effect for effect in chosen.effects if isinstance(effect, ResumeParent)
    )
    back = decide(
        definition,
        opened.session,
        evt(form_events.ChildFinished, child_mode="edit", answers=handed.answers),
    )
    assert back.session.cursor == "confirm" and back.session.raw("channel") == "101"
    assert not [effect for effect in back.effects if isinstance(effect, Commit)]


def test_the_review_is_a_card_with_the_panel_groups_and_its_buttons_below():
    definition, decision = start("notifications_twitch")
    opened = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    item = {
        "channel": Answer("100"),
        "streamer": Answer("gaules"),
        "notification_messages": Answer("hi;hello"),
    }
    back = decide(
        definition,
        opened.session,
        evt(form_events.ChildFinished, child_mode="add_item", answers=item),
    )

    review = screen(back)
    assert review.flavour == "components_v2"
    panel = review.components[0]
    assert isinstance(panel, Panel)
    lines = [line for group in panel.groups for line in group.lines]
    assert any("gaules" in line for line in lines)
    assert any("```• hi\n• hello```" in line for line in lines), (
        "the messages read in a code block (R2)"
    )
    assert [button.action for button in review.buttons] == ["confirm", "back"]


def test_the_review_names_the_feature_it_turns_on_and_closes_with_confirm():
    """The owner's round 2 marks (step 52): the review heads its frame with "✅ Tudo
    certo?" and the line that names the feature it turns on, in bold."""
    definition = REGISTRY.get("default_roles")
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers={"default_roles": Answer(["201"])},
    ).moved_to("confirm")

    drawn = decide(
        definition,
        session,
        evt(form_events.ScreenRequested),
        Context(command="moderações cargos padrão"),
    )

    review = screen(drawn)
    assert review.frame is not None
    assert "**Cargos Automáticos**" in review.frame.description
    assert review.frame.title == ml("texts.setup_frame.review_title", "pt-br")
    [confirm] = [button for button in review.buttons if button.action == "confirm"]
    assert (confirm.label, confirm.emoji, confirm.style) == (
        ml("buttons.confirm.label", "pt-br"),
        None,
        "success",
    ), "the review closes with a plain green Confirmar (R1)"
    assert [
        (shown_button.action, shown_button.style) for shown_button in review.buttons
    ][-1] == ("back", "secondary")


def _review_of(form):
    definition = REGISTRY.get(form)
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    ).moved_to("confirm")
    drawn = decide(
        definition,
        session,
        evt(form_events.ScreenRequested),
        Context(command="comando"),
    )
    return screen(drawn)


def test_the_review_info_is_the_note_that_closes_it_not_its_description():
    """`info` on a review is the panel's closing note, drawn above the footer."""
    birthday = _review_of("reminders_birthday")
    roles = _review_of("default_roles")
    review = REGISTRY.get("reminders_birthday").step("confirm")
    info = review.info.get("pt-br")
    description = review.description.get("pt-br")

    assert birthday.components[0].info == info
    assert birthday.frame.description == description.replace(
        "$feature", "Lembretes de Aniversário"
    )
    assert roles.components[0].info == "", "a review without `info` closes with none"


def test_the_review_description_resolves_response_tokens():
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form

    raw = copy.deepcopy(DiskSource().load("stream_elements_commands"))
    _raw_step(raw["steps"], "confirm")["description"] = {
        "en-us": "Commands of ${answer.streamer|nobody}",
        "pt-br": "Comandos de ${answer.streamer|ninguém}",
    }
    definition = compile_form("stream_elements_commands", raw)
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers={"streamer": Answer("shroud")},
    ).moved_to("confirm")

    drawn = decide(definition, session, evt(form_events.ScreenRequested))

    assert screen(drawn).frame.description == "Comandos de shroud"


def test_edit_beside_a_review_group_returns_to_the_review():
    definition = REGISTRY.get("stream_elements_commands")
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers={"streamer": Answer("shroud")},
    ).moved_to("confirm")
    review = decide(definition, session, evt(form_events.ScreenRequested))
    [group] = screen(review).components[0].groups

    opened = decide(
        definition, review.session, evt(form_events.EditRequested, target=group.key)
    )
    assert opened.effects[0].session.mode == Edit(("streamer",))
    back = decide(
        definition,
        opened.session,
        evt(
            form_events.ChildFinished,
            child_mode="edit",
            answers={"streamer": Answer("gaules")},
        ),
    )

    assert back.session.cursor == "confirm" and back.session.raw("streamer") == "gaules"
    assert isinstance(screen(back).components[0], Panel)


def _stream_elements_counting():
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form

    raw = copy.deepcopy(DiskSource().load("stream_elements_commands"))
    modal = _raw_step(raw["steps"], "streamer")
    modal["lookup_answers"] = {
        "stream_elements_commands_count": "stream_elements.enabled_commands",
        "stream_elements_top_commands": "stream_elements.top_commands",
    }
    modal.pop("image", None)
    modal.pop("about", None)
    _raw_step(raw["steps"], "confirm")["description"] = {
        "en-us": "${answer.stream_elements_commands_count|0} commands",
        "pt-br": "${answer.stream_elements_commands_count|0} comandos",
    }
    return compile_form("stream_elements_commands", raw)


def _typed_streamer(definition):
    context = Context(
        external={
            "twitch": {"user_id": "1"},
            "stream_elements": {"enabled_commands": 12},
        }
    )
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    ).moved_to("streamer")
    typed = evt(
        form_events.Answered, step_key="streamer", payload={"inputs": ["shroud"]}
    )
    moved = evt(form_events.Answered, step_key="streamer")
    return replay(definition, session, [typed, moved], context)[-1]


def test_a_card_nobody_touched_yet_still_shows_its_defaults():
    """Broke as: Preview answered nothing when pressed right after the welcome
    card opened. Until the first change a card has no draft at all, so the
    session held none of the values the admin was reading on the screen."""
    from app.forms.form.form import shown_answers

    definition, opened = start("welcome_messages")
    answered = decide(
        definition,
        opened.session,
        evt(form_events.Answered, step_key="form", payload=None),
        Context(),
    )

    shown = shown_answers(definition, answered.session, Context())

    state = shown["welcome_config"].parts
    defaults = "welcome_messages.ui.announcement.defaults"
    assert state["welcome_messages_title"] == ml(f"{defaults}.title", "pt-br")
    assert ";".join(state["welcome_messages"]) == ml(f"{defaults}.description", "pt-br")
    assert not answered.session.answers.get("welcome_config"), "no draft yet"


def test_a_lookup_answer_is_kept_hidden_and_never_saved():
    """A looked up answer may be shown, as the review's own line, but it is
    never written to the document and never becomes a setting with an Edit."""
    definition = _stream_elements_counting()

    reviewed = _typed_streamer(definition)

    assert reviewed.session.raw("stream_elements_commands_count") == 12
    assert screen(reviewed).frame.description == "12 comandos"
    saved = to_document(definition.steps, reviewed.session.answers, "pt-br")
    assert "stream_elements_commands_count" not in saved
    groups = screen(reviewed).components[0].groups
    assert not any(
        "12" in line for group in groups if group.key for line in group.lines
    )


def test_the_review_lists_the_commands_it_found_under_the_streamer():
    """Lucas: the count belongs in a field of its own under the streamer, not
    buried in the paragraph above it; the streamer's picture sits under the
    streamer's line, and the card's own picture is Keiko's (P3)."""

    definition, decision = start("stream_elements_commands")
    context = Context(
        external={
            "twitch": {
                "user_id": "1",
                "profile_image": "https://static-cdn.jtvnw.net/shroud.png",
            },
            "stream_elements": {
                "enabled_commands": 12,
                "top_commands": "`!mouse`, `!setup`",
            },
        }
    )
    typed = evt(
        form_events.Answered, step_key="streamer", payload={"inputs": ["shroud"]}
    )
    moved = evt(form_events.Answered, step_key="streamer")

    reviewed = replay(
        definition, decision.session.moved_to("streamer"), [typed, moved], context
    )[-1]

    panel = screen(reviewed).components[0]
    lines = [line for group in panel.groups for line in group.lines] + [
        line for group in panel.groups for part in group.parts for line in part.lines
    ]
    assert "12" not in panel.intro, "the count is a field, not a paragraph"
    [count] = [
        line
        for line in definition.step("confirm").lines
        if line.answer == "stream_elements_commands_count"
    ]
    assert any(count.label.get("pt-br") in line and "12" in line for line in lines)
    assert any("`!mouse`, `!setup`" in line for line in lines), lines
    streamer = next(group for group in panel.groups if group.key == "streamer")
    assert [part.thumbnail for part in streamer.parts] == [
        "https://static-cdn.jtvnw.net/shroud.png"
    ], "the streamer's picture beside its line, its Edit under it (round 4, D1)"
    assert panel.thumbnail == picture("cake"), "the card picture is always Keiko's"


def test_a_lookup_answer_belongs_to_the_step_that_looked_it_up():
    """Back forgets the answers its steps produce, so a lookup answer goes with
    the modal that ran the lookup."""
    from app.forms.form.form_yaml import produced_keys

    definition = _stream_elements_counting()

    assert "stream_elements_commands_count" in produced_keys(
        definition.step("streamer")
    )


def _default_roles_card(context):
    definition, decision = start("default_roles", context=context)
    at_card = decide(
        definition,
        decision.session,
        evt(form_events.Answered, step_key="form"),
        context,
    )
    return definition, at_card


def _past_the_roles_card(context, roles=("202", "203")):
    definition, at_card = _default_roles_card(context)
    drafted = decide(
        definition,
        at_card.session,
        evt(
            form_events.Drafted,
            step_key="default_roles_config",
            changes={"default_roles": list(roles)},
        ),
        context,
    )
    done = decide(
        definition,
        drafted.session,
        evt(form_events.Answered, step_key="default_roles_config"),
        context,
    )
    assert not done.session.on_optionals, "Cargos Automáticos is one card again"
    return definition, done


def test_the_roles_card_goes_on_to_the_review_with_no_question_in_between():
    """The question about giving the roles to whoever is already in the server is
    asked after Confirmar, outside the steps, so Next on the card shows the review."""
    definition, asked = _past_the_roles_card(Context())

    assert asked.session.cursor == "confirm"
    assert "sync_existing" not in [step.key for step in definition.steps]


def test_the_roles_card_has_no_toggle_to_give_the_roles_now():
    definition, at_card = _default_roles_card(Context())

    shown = [section.key for section in screen(at_card).components[0].sections]
    assert shown == ["default_roles", "default_roles_bot", "ladder_screen"], (
        "the members', the bots' and the time roles, the order of the review and "
        "the panel too (round 3)"
    )


def test_a_list_step_is_recorded_under_the_action_every_release_recorded():
    """The step type `composition` became `list` in the form; analytics keeps the
    `step_action` released versions recorded, so a series reads the same."""
    definition, decision = start("notifications_twitch")
    listed = decide(
        definition, decision.session, evt(form_events.Answered, step_key="form")
    )
    passed = decide(
        definition,
        listed.session.with_status(Status.ACTIVE),
        evt(form_events.Answered, step_key="notifications"),
    )

    assert (
        "setup.step_completed",
        {"step_key": "notifications", "step_action": "composition"},
    ) in passed.analytics


@pytest.mark.parametrize(
    "declared,saved",
    [
        ("code_block", "code-block"),
        ("month_day", "mm_dd"),
        ("customized", "boolean-mode"),
    ],
)
def test_a_declared_format_is_saved_in_the_style_spelling_documents_keep(
    declared, saved
):
    """The form's `format` values became snake_case; the `{style, values}` envelope
    of a saved document keeps the spellings every saved document already holds."""
    from app.forms.form.form_yaml import compile_form

    text = {"en-us": "x", "pt-br": "x"}
    definition = compile_form(
        "fixture",
        {
            "steps": [
                {"type": "intro", "key": "form", "title": text, "description": text},
                {
                    "type": "text",
                    "key": "value",
                    "title": text,
                    "description": text,
                    "format": declared,
                },
                {"type": "review", "key": "confirm"},
            ]
        },
    )
    document = to_document(definition.steps, {"value": Answer("05-12")}, "en-us")

    assert document["value"] == {"style": saved, "values": "05-12"}


def _birthday_with(section_update):
    """The birthday form with `section_update` written on its channel section."""
    import copy

    from app.forms.form.form_yaml import compile_form

    raw = copy.deepcopy(DiskSource().load("reminders_birthday"))
    card = _raw_step(raw["steps"], "birthday_config")
    _raw_step(card["sections"], "channel").update(section_update)
    return compile_form("reminders_birthday", raw)


def test_a_channel_select_draws_the_description_of_its_screen():
    """Every section with a screen of its own reads `screen: {title, description}`;
    the channel select drew only a title before."""
    definition = _birthday_with(
        {"screen": {"description": {"en-us": "Pick one.", "pt-br": "Escolha um."}}}
    )
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    started = decide(definition, session, evt(form_events.Started))
    at_card = decide(
        definition, started.session, evt(form_events.Answered, step_key="form")
    )
    channel = index_of(definition.step("birthday_config"), "channel")
    picker = decide(
        definition,
        at_card.session,
        evt(form_events.SectionOpened, step_key="birthday_config", index=channel),
    )

    assert screen(picker).description == "Escolha um."


@pytest.mark.parametrize(
    "appears_in,on_setup,on_panel",
    [("everywhere", True, True), ("setup", True, False), ("panel", False, True)],
)
def test_a_section_appears_where_it_says(appears_in, on_setup, on_panel):
    from app.forms.form.actions.configuration_card import visible

    definition = _birthday_with({"appears_in": appears_in})
    card = definition.step("birthday_config")
    channel = card.sections[index_of(card, "channel")]
    saved = Context(definition=definition, document={"enabled": True})

    assert visible(channel, {}, Context(definition=definition)) is on_setup
    assert visible(channel, {}, saved) is on_panel


def test_a_preview_waits_for_any_one_of_the_keys_it_requires():
    """`preview.required` is the card's own `{all, any}`: Preview answers its error
    while every `any` key is empty, and draws once one of them holds a value."""
    import copy

    from app.forms.form.actions.configuration_card import preview_refusal
    from app.forms.form.form_yaml import compile_form

    raw = copy.deepcopy(DiskSource().load("notifications_twitch"))
    card = _raw_step(_raw_step(raw["steps"], "notifications")["steps"], "notification")
    card["preview"]["required"] = {"any": ["channel", "streamer"]}
    definition = compile_form("notifications_twitch", raw)
    step = definition.composition.steps[0]

    def refused(parts):
        session = new_session(
            (definition.key, definition.version),
            Setup(),
            ORIGIN,
            ttl_seconds=60,
            now=NOW,
            answers={step.key: Answer(None, parts)},
        )
        return preview_refusal(step, session, Context(definition=definition))

    assert refused({}).error_key == step.preview.error
    assert refused({"channel": "100"}) is None
