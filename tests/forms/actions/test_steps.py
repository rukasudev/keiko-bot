"""The middle steps and the last screen of a setup: a single choice and a text step
are cards like the others, Next answers them, Back goes one step back, and the
review closes with Preview where declared, a green Confirm and Back."""

import pytest

from app.core.utils import ml
from app.forms.form import events as form_events
from app.forms.form.actions.action import Context
from app.forms.form.components import Card, Choice
from app.forms.form.effects import OpenModal, ResumeParent, ShowError
from app.forms.form.form import decide
from app.forms.form.form_state import AddItem, Answer, Setup, new_session
from app.forms.form.form_yaml import compile_form
from tests.forms.form.card_fixtures import text
from tests.forms.replay import NOW, ORIGIN, REGISTRY, evt, kinds, replay, screen

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("form_engine")]

NEXT = ("done", "primary")
BACK = ("back", "secondary")


def _drawn(buttons):
    return [(button.action, button.style) for button in buttons]


def _choice_and_name(subtitle=False):
    """A setup of a single choice, a text step with its own button label, a review."""
    return compile_form(
        "choice_and_name",
        {
            "steps": [
                {
                    "type": "intro",
                    "key": "form",
                    "title": text("🧪 Fixture"),
                    "description": text("intro"),
                },
                {
                    "type": "single_choice",
                    "key": "reach",
                    "emoji": "🎯",
                    "title": text("Reach"),
                    "description": text("how far"),
                    "required": True,
                    "options": [
                        {"label": text("Site"), "value": "domain"},
                        {"label": text("Link"), "value": "exact", "style": "success"},
                    ],
                },
                {
                    "type": "text",
                    "key": "name",
                    "emoji": "🏷️",
                    "title": text("Name"),
                    "description": text("who"),
                    "label": text("Your name"),
                    "button": {"label": text("Type the name")},
                    "subtitle": subtitle,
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


def _on(definition, *events):
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    opened = decide(definition, session, evt(form_events.Started))
    walked = [evt(form_events.Answered, step_key="form"), *events]
    return replay(definition, opened.session, walked)[-1]


def test_a_single_choice_is_a_card_of_its_options_then_next_and_back():
    """P9: the choice's subtitle (its emoji after its title) and line, its options
    as buttons, none picked yet, then Next and Back below."""
    definition = _choice_and_name()

    drawn = screen(_on(definition))

    assert drawn.is_layout and drawn.frame is not None
    assert (drawn.title, drawn.description) == ("Reach 🎯", "how far")
    [choice] = drawn.components
    assert isinstance(choice, Choice) and choice.slot == "reach"
    assert [
        (option.label, option.style, option.selected) for option in choice.options
    ] == [
        ("Site", "secondary", False),
        ("Link", "success", False),
    ]
    assert _drawn(drawn.buttons) == [NEXT, BACK]


def test_a_press_on_an_option_marks_it_blue_and_moves_nowhere():
    definition = _choice_and_name()

    picked = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "exact"}),
    )

    assert picked.session.cursor == "reach", "no auto-advance"
    assert kinds(picked) == ["Render"]
    [choice] = screen(picked).components
    assert [
        (option.value, option.style, option.selected) for option in choice.options
    ] == [
        ("domain", "secondary", False),
        ("exact", "primary", True),
    ]


def test_next_refuses_a_single_choice_with_nothing_picked():
    definition = _choice_and_name()

    refused = _on(definition, evt(form_events.Answered, step_key="reach"))

    assert refused.session.cursor == "reach"
    assert [
        effect.key for effect in refused.effects if isinstance(effect, ShowError)
    ] == ["command_required_interaction"]


def test_next_answers_the_option_picked_typed_as_declared_and_shows_the_next_step():
    definition = _choice_and_name()

    answered = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "domain"}),
        evt(form_events.Answered, step_key="reach"),
    )

    assert answered.session.cursor == "name"
    assert answered.session.raw("reach") == "domain"
    assert (
        "setup.step_completed",
        {"step_key": "reach", "step_action": "single_choice"},
    ) in answered.analytics


def test_back_on_the_first_step_after_the_intro_shows_the_intro():
    definition = _choice_and_name()

    back = _on(definition, evt(form_events.Back))

    assert back.session.cursor == "form"
    assert _drawn(screen(back).buttons) == [("confirm", "primary")]


def _item(decision):
    [card] = screen(decision).components
    assert isinstance(card, Card)
    [item] = card.sections
    return card, item


def test_a_text_step_is_a_card_of_one_item_marked_while_empty():
    """The text field is a card item, its line under its label, its value a quote
    and its own button opening the input, never a modal opened by Next; a step that
    declares no subtitle draws none."""
    definition = _choice_and_name()
    mark = ml("texts.setup_frame.required_mark", "pt-br")

    at_name = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "domain"}),
        evt(form_events.Answered, step_key="reach"),
    )

    assert kinds(at_name) == ["Render"], "the card, not a modal"
    card, item = _item(at_name)
    assert (card.header.title, card.header.description) == ("", "")
    assert item.heading == f"🏷️ **Your name**{mark}"
    assert item.description == "who"
    assert item.preview == (f"> {ml('texts.empty_value', 'pt-br')}",)
    assert [(button.label, button.action) for button in item.buttons] == [
        ("Type the name", "section:0")
    ]
    assert _drawn(screen(at_name).buttons) == [NEXT, BACK]


def test_a_text_step_that_declares_a_subtitle_draws_its_title_and_line_over_it():
    definition = _choice_and_name(subtitle=True)

    at_name = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "domain"}),
        evt(form_events.Answered, step_key="reach"),
    )

    card, item = _item(at_name)
    assert (card.header.title, card.header.description) == ("Name 🏷️", "who")
    assert item.description == ""


def test_the_items_button_opens_the_modal_and_a_submit_keeps_the_card():
    definition = _choice_and_name()
    at_name = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "domain"}),
        evt(form_events.Answered, step_key="reach"),
    )

    opened = decide(
        definition,
        at_name.session,
        evt(form_events.SectionOpened, step_key="name", index=0),
    )
    [modal] = opened.effects
    assert isinstance(modal, OpenModal) and modal.screen.flavour == "modal"
    typed = decide(
        definition,
        at_name.session,
        evt(form_events.Answered, step_key="name", payload={"inputs": ["Ana"]}),
    )

    assert typed.session.cursor == "name" and typed.session.raw("name") == "Ana"
    _card, item = _item(typed)
    assert item.heading == "🏷️ **Your name**", "no mark once it holds a value"
    assert item.preview == ("> Ana",)
    advanced = decide(
        definition, typed.session, evt(form_events.Answered, step_key="name")
    )
    assert advanced.session.cursor == "confirm"


def test_next_refuses_an_empty_text_step_naming_its_field():
    definition = _choice_and_name()
    at_name = _on(
        definition,
        evt(form_events.Drafted, step_key="reach", changes={"reach": "domain"}),
        evt(form_events.Answered, step_key="reach"),
    )

    refused = decide(
        definition, at_name.session, evt(form_events.Answered, step_key="name")
    )

    assert refused.session.cursor == "name"
    [error] = [effect for effect in refused.effects if isinstance(effect, ShowError)]
    assert (error.key, error.args) == ("required_fields", {"fields": "**Your name**"})
    assert (
        "setup.required_missing",
        {"card_key": "name", "missing_count": 1, "missing_keys": ["name"]},
    ) in refused.analytics


def test_the_text_step_first_in_a_child_goes_back_to_its_parent():
    definition = REGISTRY.get("block_links")
    child = new_session(
        (definition.key, 1), AddItem(), ORIGIN, ttl_seconds=60, now=NOW, parent_id="p"
    )
    started = decide(definition, child, evt(form_events.Started))
    assert started.session.cursor == "link" and kinds(started) == ["Render"]
    assert _drawn(screen(started).buttons) == [NEXT, BACK]

    back = decide(definition, started.session, evt(form_events.Back))

    [handed] = back.effects
    assert isinstance(handed, ResumeParent) and handed.cancelled


def test_the_review_closes_with_preview_where_declared_confirm_and_back():
    """The last screen's buttons: Preview (grey, first) only where the review
    declares it, a green Confirm, then Back; it heads the frame with the shared
    "✅ Tudo certo?" and draws no subtitle."""
    birthdays = REGISTRY.get("reminders_birthday")
    roles = REGISTRY.get("default_roles")

    def reviewed(definition, answers):
        session = new_session(
            (definition.key, definition.version),
            Setup(),
            ORIGIN,
            ttl_seconds=60,
            now=NOW,
            answers=answers,
        ).moved_to("confirm")
        return screen(
            decide(definition, session, evt(form_events.ScreenRequested), Context())
        )

    with_preview = reviewed(birthdays, {})
    without = reviewed(roles, {"default_roles": Answer(["201"])})

    assert _drawn(with_preview.buttons) == [
        ("aside:preview", "secondary"),
        ("confirm", "success"),
        BACK,
    ]
    assert _drawn(without.buttons) == [("confirm", "success"), BACK]
    title = ml("texts.setup_frame.review_title", "pt-br")
    assert without.frame is not None and without.frame.title == title
    assert title.startswith("✅ ")
    assert "**Cargos Automáticos**" in without.frame.description
    assert (without.title, without.description) == ("", "")
    assert (without.components[0].title, without.components[0].intro) == ("", "")
