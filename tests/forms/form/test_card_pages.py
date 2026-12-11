"""A setup step's card in the standard layout: the essentials and, on a card that
asks for it, the optionals page the compiler derives from `required` and
`defaults`, the asterisk on an empty
required field, Next refusing it on its own step, the keys a card requires in one
mode only, two lists of one card over the same list, and a text step drawn as a
card item whose button opens its input."""

import pytest

from app.core.utils import ml
from app.forms.form import events as form_events
from app.forms.form.actions import Refusal
from app.forms.form.actions.action import Context
from app.forms.form.actions.configuration_card import parse, render
from app.forms.form.effects import OpenModal, Render, ShowError
from app.forms.form.form_state import Answer, Setup, new_session
from app.forms.form.form_yaml import (
    CompileError,
    DiskSource,
    Placement,
    compile_form,
    optional_sections,
    placement,
    review_of,
)
from tests.forms.form.card_fixtures import text
from tests.forms.replay import NOW, ORIGIN, REGISTRY, evt, replay, screen

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("form_engine")]

MARK = ml("texts.setup_frame.required_mark", "pt-br")
INTRO = {
    "type": "intro",
    "key": "form",
    "title": text("🧪 Fixture"),
    "description": text("intro"),
}
REVIEW = {
    "type": "review",
    "key": "confirm",
    "title": text("ok?"),
    "description": text("review"),
}
MODE = {
    "type": "value_select",
    "key": "mode",
    "emoji": "🚦",
    "label": text("Mode"),
    "keys": {"value": "mode"},
    "options": [
        {"label": text("All"), "value": "all"},
        {"label": text("Some"), "value": "some"},
    ],
}
SOME = {"key": "mode", "is": "some"}
ALL = {"key": "mode", "is": "all"}
PAGED = {
    "steps": [
        INTRO,
        {
            "type": "card",
            "key": "rules",
            "title": text("Rules"),
            "description": text("rules"),
            "emoji": "🚦",
            "optionals_page": True,
            "required": {
                "all": ["mode"],
                "overrides": [{"when": SOME, "all": ["mode", "links"]}],
            },
            "defaults": {"mode": "all"},
            "sections": [
                MODE,
                {
                    "type": "list",
                    "key": "blocked",
                    "emoji": "📌",
                    "label": text("Blocked"),
                    "list": "links",
                    "when": SOME,
                },
                {
                    "type": "channel_select",
                    "key": "where",
                    "emoji": "#️⃣",
                    "label": text("Where"),
                    "keys": {"value": "where"},
                },
                {
                    "type": "group",
                    "key": "extras",
                    "emoji": "🛡️",
                    "label": text("Extras"),
                    "description": text("what I let through"),
                    "when": ALL,
                    "sections": ["kept", "allowed"],
                },
                {
                    "type": "selects",
                    "key": "kept",
                    "emoji": "🏷️",
                    "label": text("Kept"),
                    "selects": [
                        {
                            "type": "roles",
                            "key": "kept_roles",
                            "emoji": "🏷️",
                            "label": text("Kept roles"),
                            "placeholder": text("Kept roles"),
                        }
                    ],
                },
                {
                    "type": "list",
                    "key": "allowed",
                    "emoji": "🔗",
                    "label": text("Allowed"),
                    "list": "links",
                    "when": ALL,
                },
            ],
        },
        {
            "type": "list",
            "key": "links",
            "title": text("Links"),
            "description": text("links"),
            "items": {"max": 5},
            "steps": [
                {
                    "type": "text",
                    "key": "link",
                    "title": text("Link"),
                    "description": text("a link"),
                    "label": text("Type it"),
                }
            ],
        },
        REVIEW,
    ]
}
TYPED = {
    "steps": [
        INTRO,
        {
            "type": "text",
            "key": "name",
            "title": text("Name"),
            "description": text("whose"),
            "emoji": "🎮",
            "label": text("Their name"),
            "button": {"label": text("Choose the name")},
        },
        REVIEW,
    ]
}


def _card(*sections, **fields):
    """A form whose one card holds `sections`, with `fields` on the card, which draws
    its optionals page unless `fields` say otherwise."""
    card = {
        "type": "card",
        "key": "card",
        "title": text("Card"),
        "description": text("card"),
        "optionals_page": True,
        "sections": list(sections),
        **fields,
    }
    return {"steps": [INTRO, card, REVIEW]}


def _optional(form, review=None):
    definition = compile_form("fixture", form)
    card = definition.step("card")
    return optional_sections(card, review_of(definition, card) if review else None)


def _select(key, **fields):
    return {
        "type": "value_select",
        "key": key,
        "emoji": "🔹",
        "label": text(key),
        "keys": {"value": key},
        "options": [
            {"label": text("A"), "value": "a"},
            {"label": text("Custom"), "value": "custom"},
        ],
        **fields,
    }


def _opened(form, events=(), answers=None, context=None):
    """The fixture `form` compiled, its setup opened and `events` replayed."""
    definition = compile_form("fixture", form)
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        ORIGIN,
        ttl_seconds=60,
        now=NOW,
        answers=answers,
    )
    walked = (
        evt(form_events.Started),
        evt(form_events.Answered, step_key="form"),
        *events,
    )
    return definition, replay(definition, session, walked, context)


def _items(decision):
    [card] = screen(decision).components
    return {view.key: view for view in card.sections}


def test_a_required_or_seeded_section_is_essential_and_one_that_can_stay_empty_waits():
    optional = _optional(
        _card(
            _select("needed"),
            _select("seeded"),
            _select("free"),
            {
                "type": "file_upload",
                "key": "picture",
                "emoji": "🖼️",
                "label": text("Picture"),
                "keys": {"image": "picture", "mode": "picture_mode"},
                "modal": {"title": text("Picture")},
            },
            required={"all": ["needed"]},
            defaults={"seeded": "a"},
        )
    )

    assert optional == {"free"}, "a picture kept default always reads one, never waits"


def test_a_card_that_asks_for_no_optionals_page_keeps_every_section_on_itself():
    optional = _optional(
        _card(_select("needed"), _select("free"), optionals_page=False)
    )

    assert optional == frozenset()


def test_a_section_required_under_its_rule_sits_with_the_one_it_reads():
    image = {
        "type": "file_upload",
        "key": "image",
        "emoji": "🖼️",
        "label": text("Image"),
        "keys": {"image": "image"},
        "when": {"key": "design", "is": "custom"},
        "modal": {"title": text("Image")},
    }

    optional = _optional(
        _card(_select("design"), image, _select("free"), required={"all": ["image"]})
    )

    assert optional == {"free"}, "the design decides whether the image is asked"


def test_any_of_several_and_the_reviews_rule_keep_their_sections_essential():
    any_of = _card(
        _select("one"),
        _select("other"),
        _select("free"),
        required={"any": ["one", "other"]},
    )
    reviewed = _card(_select("one"), _select("free"))
    reviewed["steps"][2] = {**REVIEW, "required": {"all": ["one"]}}

    assert _optional(any_of) == {"free"}
    assert _optional(reviewed, review=True) == {"free"}


def test_a_group_waits_with_what_it_holds_and_never_holds_both_pages():
    group = {
        "type": "group",
        "key": "more",
        "emoji": "🛡️",
        "label": text("More"),
        "sections": ["one", "free"],
    }

    assert _optional(_card(_select("one"), _select("free"), group)) == {
        "one",
        "free",
        "more",
    }
    with pytest.raises(CompileError, match="'more' holds sections of the essentials"):
        _optional(
            _card(_select("one"), _select("free"), group, required={"all": ["one"]})
        )


def test_the_keys_a_card_requires_in_one_mode_keep_only_that_modes_list_essential():
    definition = compile_form("fixture", PAGED)

    assert optional_sections(definition.step("rules")) == {
        "where",
        "extras",
        "kept",
        "allowed",
    }, "the blocked list is required in its mode; the allowed one never is"


def test_a_key_required_in_one_mode_stays_essential_however_its_rule_is_written():
    """Broke as: a section counted as essential for a key one mode requires only when
    its own rule was spelled exactly as the override's, so `in: [some]` beside the
    override's `is: some` moved the blocked list to the optionals page while that mode
    still required it, and the essentials' Next refused a field it did not draw.
    Shared behaviour: the optionals page the compiler derives (`optional_sections`).
    Guaranteed: the list a mode requires stays on the essentials, whatever equivalent
    rule shows it."""
    rules = {**PAGED["steps"][1]}
    rules["sections"] = [
        {**section, "when": {"key": "mode", "in": ["some"]}}
        if section["key"] == "blocked"
        else section
        for section in rules["sections"]
    ]
    definition = compile_form("fixture", {"steps": [INTRO, rules, *PAGED["steps"][2:]]})

    assert "blocked" not in optional_sections(definition.step("rules"))


def test_two_lists_of_one_card_may_add_to_the_same_list_under_exclusive_rules():
    definition = compile_form("fixture", PAGED)

    lists = [section.adds_to() for section in definition.step("rules").sections]

    assert lists.count("links") == 2


def test_an_override_names_keys_the_card_holds_under_rules_over_its_state():
    unknown = {"all": [], "overrides": [{"when": SOME, "all": ["nowhere"]}]}
    outside = {"all": [], "overrides": [{"when": {"key": "x", "is": "a"}, "all": []}]}

    with pytest.raises(CompileError, match="'nowhere' unknown"):
        compile_form("fixture", _card(MODE, required=unknown))
    with pytest.raises(CompileError, match="'x' is no state key of the card"):
        compile_form("fixture", _card(MODE, required=outside))


def test_only_the_shipped_cards_with_fields_that_can_stay_empty_have_optionals():
    paged = {}
    for form in DiskSource().list():
        definition = REGISTRY.get(form)
        for step in definition.steps:
            optional = getattr(step, "sections", None) and optional_sections(
                step, review_of(definition, step)
            )
            if optional:
                paged[(form, step.key)] = optional

    assert paged == {
        ("block_links", "link_settings"): {
            "exceptions",
            "channel_exceptions",
            "exempt",
            "allowed_links",
            "own_links",
        },
        ("levels", "levels_config"): {
            "ladder_screen",
            "ladder",
            "no_xp_screen",
            "no_xp",
        },
    }, (
        "only Bloqueio de Links and XP e Níveis ask for an optionals page; Cargos "
        "Automáticos is one card"
    )


def test_the_placement_of_a_form_names_each_cards_sections_page_by_page():
    definition = compile_form("fixture", PAGED)

    assert placement(definition) == {
        "rules": Placement(
            essentials=("mode", "blocked"),
            optionals=("where", "extras", "kept", "allowed"),
        ),
    }
    roles = placement(REGISTRY.get("default_roles"))
    assert roles["default_roles_config"] == Placement(
        (
            "default_roles",
            "default_roles_bot",
            "ladder_screen",
            "ladder",
            "ladder_accumulate",
        ),
        (),
    )
    assert roles["rung"] == Placement(("time", "role"), ()), "a list's card too"


def test_an_empty_image_reads_empty_and_a_sent_one_is_its_picture():
    definition = REGISTRY.get("welcome_messages")
    card = definition.step("welcome_config")
    context = Context(definition=definition, steps=definition.steps, locale="pt-br")
    custom = {"welcome_messages_channel": "100", "welcome_design": "custom"}
    session = new_session(("welcome_messages", 1), Setup(), ORIGIN, ttl_seconds=60)
    empty = session.with_answer("welcome_config", Answer(None, custom))
    url = "https://cdn.example/banner.png"
    sent = session.with_answer(
        "welcome_config", Answer(None, {**custom, "welcome_custom_image": url})
    )

    def image(drawn):
        return next(
            view
            for view in render(card, drawn, context).components[0].sections
            if view.key == "image"
        )

    assert image(empty).preview == (f"> {ml('texts.empty_value', 'pt-br')}",)
    assert image(empty).media is None
    assert (image(sent).preview, image(sent).media) == ((), url)


def test_next_on_the_essentials_opens_the_optionals_page_then_the_review():
    _definition, decisions = _opened(
        PAGED,
        (
            evt(form_events.Answered, step_key="rules"),
            evt(form_events.Answered, step_key="rules"),
        ),
    )
    card, optionals, review = decisions[1:]

    assert set(_items(card)) == {"mode"}, "the blocked list is hidden in this mode"
    assert screen(card).frame.counter == (2, 4)
    [page] = screen(optionals).components
    assert page.header.title == ml("texts.setup_frame.optionals_title", "pt-br")
    assert page.header.description == ml(
        "texts.setup_frame.optionals_description", "pt-br"
    )
    assert [view.key for view in page.sections] == ["where", "extras"]
    assert screen(optionals).frame.counter == (3, 4)
    assert [button.action for button in screen(card).buttons] == ["done", "back"], (
        "Back on the first step after the intro shows the intro"
    )
    assert [button.action for button in screen(optionals).buttons][:2] == [
        "done",
        "back",
    ], "Back always returns from the page to the essentials"
    assert optionals.session.cursor == "rules" and optionals.session.on_optionals
    assert ("setup.step_viewed", "optionals") in {
        (name, props.get("step_action")) for name, props in optionals.analytics
    }
    assert review.session.cursor == "confirm"
    assert screen(review).frame.counter == (4, 4)


def test_every_item_of_the_optionals_page_reads_its_value_and_configure():
    _definition, decisions = _opened(
        PAGED, (evt(form_events.Answered, step_key="rules"),)
    )
    items = _items(decisions[-1])
    configure = ml("buttons.configure.label", "pt-br")
    empty = ml("texts.empty_value", "pt-br")

    assert items["where"].heading == "#️⃣ **Where**"
    assert items["where"].preview == (f"> {empty}",)
    assert [(button.label, button.action) for button in items["where"].buttons] == [
        (configure, "section:2")
    ]
    assert items["where"].controls == (), "its select waits behind Configurar"
    assert items["extras"].heading == "🛡️ **Extras**"
    assert items["extras"].description == "what I let through"
    assert items["extras"].preview == (
        f"> **Kept roles:** {empty}",
        f"> **Links:** {empty}",
    )
    assert [(button.label, button.action) for button in items["extras"].buttons] == [
        (configure, "section:3")
    ]


def test_configure_opens_a_screen_titled_with_its_emoji_after_its_text():
    _definition, decisions = _opened(
        PAGED,
        (
            evt(form_events.Answered, step_key="rules"),
            evt(form_events.SectionOpened, step_key="rules", index=2),
        ),
    )
    drawn = screen(decisions[-1])

    assert drawn.title == "Where #️⃣"
    assert drawn.frame.counter == (3, 4), "the screen keeps the page's step"


def test_back_on_the_optionals_page_shows_the_essentials_with_the_draft_kept():
    _definition, decisions = _opened(
        PAGED,
        (
            evt(form_events.Answered, step_key="rules"),
            evt(form_events.Drafted, step_key="rules", changes={"where": "100"}),
            evt(form_events.Back),
        ),
    )
    back = decisions[-1]

    assert not back.session.on_optionals and back.session.cursor == "rules"
    assert set(_items(back)) == {"mode"}
    assert back.session.answers["rules"].parts["where"] == "100"
    assert screen(back).frame.counter == (2, 4)


def test_back_from_the_review_lands_on_the_optionals_page():
    _definition, decisions = _opened(
        PAGED,
        (
            evt(form_events.Answered, step_key="rules"),
            evt(form_events.Answered, step_key="rules"),
            evt(form_events.Back),
        ),
    )
    back = decisions[-1]

    assert back.session.cursor == "rules" and back.session.on_optionals
    assert screen(back).frame.counter == (3, 4)


def test_a_mode_that_requires_a_list_marks_it_and_next_refuses_until_it_holds_one():
    some = evt(form_events.Drafted, step_key="rules", changes={"mode": "some"})
    _definition, decisions = _opened(
        PAGED, (some, evt(form_events.Answered, step_key="rules"))
    )
    drafted, refused = decisions[2:]

    assert _items(drafted)["blocked"].heading == f"📌 **Links**{MARK}"
    assert refused.session.cursor == "rules" and not refused.session.on_optionals
    [error] = [effect for effect in refused.effects if isinstance(effect, ShowError)]
    assert error.key == "required_fields"
    assert error.args["fields"] == "**Blocked**"

    link = ({"link": Answer("site.com")},)
    _definition, decisions = _opened(
        PAGED,
        (some, evt(form_events.Answered, step_key="rules")),
        answers={"links": Answer(link)},
    )
    held, optionals = decisions[2:]
    assert _items(held)["blocked"].heading == "📌 **Links**"
    assert optionals.session.on_optionals
    assert [view.key for view in screen(optionals).components[0].sections] == [
        "where",
        "kept",
    ], "the extras are hidden in this mode, so what only they held is an item"


def test_the_asterisk_follows_a_label_only_while_its_required_field_is_empty():
    definition = REGISTRY.get("welcome_messages")
    card = definition.step("welcome_config")
    session = new_session(("welcome_messages", 1), Setup(), ORIGIN, ttl_seconds=60)
    context = Context(definition=definition, steps=definition.steps, locale="pt-br")
    filled = session.with_answer(
        "welcome_config",
        Answer(None, {"welcome_messages_channel": "100", "welcome_design": "custom"}),
    )

    empty = {
        view.key: view.heading
        for view in render(card, session, context).components[0].sections
    }
    drawn = {
        view.key: view.heading
        for view in render(card, filled, context).components[0].sections
    }

    assert empty["channel"] == f"📺 **{card.sections[0].label.get('pt-br')}**{MARK}"
    assert "image" not in empty, "hidden while the design is the server's"
    assert not drawn["channel"].endswith(MARK)
    assert drawn["image"].endswith(MARK), "shown with its design, and still empty"


def test_next_refuses_an_empty_required_field_on_its_own_step():
    definition = REGISTRY.get("welcome_messages")
    card = definition.step("welcome_config")
    session = new_session(("welcome_messages", 1), Setup(), ORIGIN, ttl_seconds=60)
    context = Context(definition=definition, steps=definition.steps, locale="pt-br")

    refused = parse(card, None, session, context)

    assert isinstance(refused, Refusal)
    assert refused.error_key == "required_fields"
    assert refused.missing == ("welcome_messages_channel",)


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
def test_a_card_with_a_preview_leads_its_buttons_with_it_on_a_setup_and_an_edit(locale):
    """The owner's round 2 marks (step 52): Pré-visualizar comes back on the steps
    where release/v1 had it, grey and first, before the blue Next of a setup and the
    green Confirm of an edit that saves."""
    definition = REGISTRY.get("notifications_twitch")
    card = definition.step("notifications").steps[0]
    session = new_session(("notifications_twitch", 1), Setup(), ORIGIN, ttl_seconds=60)
    setup = Context(definition=definition, locale=locale)
    saving = Context(definition=definition, locale=locale, done_saves=True)

    drawn = [
        (button.action, button.style) for button in render(card, session, setup).buttons
    ]
    saved = [
        (button.action, button.style)
        for button in render(card, session, saving).buttons
    ]

    assert card.previewed()
    assert drawn[:2] == [("aside:preview", "secondary"), ("done", "primary")]
    assert saved[:2] == [("aside:preview", "secondary"), ("done", "success")]


def test_a_text_step_is_a_card_item_whose_button_opens_its_input():
    _definition, decisions = _opened(TYPED)
    drawn = screen(decisions[-1])
    [card] = drawn.components
    [item] = card.sections
    empty = ml("texts.empty_value", "pt-br")

    assert drawn.is_layout
    assert (card.header.title, card.header.description) == ("", "")
    assert item.heading == f"🎮 **Their name**{MARK}"
    assert item.description == "whose", "its line reads under its label"
    assert item.preview == (f"> {empty}",)
    assert [(button.label, button.action) for button in item.buttons] == [
        ("Choose the name", "section:0")
    ]
    assert drawn.buttons[0].action == "done"


def test_a_text_step_without_a_button_label_reads_edit():
    form = {"steps": [INTRO, {**TYPED["steps"][1], "button": None}, REVIEW]}
    del form["steps"][1]["button"]
    _definition, decisions = _opened(form)
    [item] = screen(decisions[-1]).components[0].sections

    assert [button.label for button in item.buttons] == [
        ml("buttons.edit.label", "pt-br")
    ]


def test_a_typed_text_stays_on_its_card_and_next_moves_on_once_it_holds_one():
    _definition, decisions = _opened(
        TYPED,
        (
            evt(form_events.Answered, step_key="name"),
            evt(form_events.SectionOpened, step_key="name", index=0),
            evt(form_events.Answered, step_key="name", payload={"inputs": ["shroud"]}),
            evt(form_events.Answered, step_key="name"),
        ),
    )
    refused, opened, typed, moved = decisions[2:]

    [error] = [effect for effect in refused.effects if isinstance(effect, ShowError)]
    assert error.key == "required_fields"
    assert refused.session.cursor == "name"
    assert [type(effect) for effect in opened.effects] == [OpenModal]
    assert screen(opened).flavour == "modal"
    assert any(isinstance(effect, Render) for effect in typed.effects)
    [item] = screen(typed).components[0].sections
    assert item.preview == ("> shroud",)
    assert item.heading == "🎮 **Their name**"
    assert typed.session.cursor == "name"
    assert moved.session.cursor == "confirm"


def _branchy(count, ruled=True):
    """A card whose `count` selects under each mode would not fit Discord together."""
    rules = (ALL, SOME) if ruled else (None, None)
    sections = [MODE]
    for rule, name in zip(rules, ("all", "some")):
        sections += [
            _select(f"{name}{index}", **({"when": rule} if rule else {}))
            for index in range(count)
        ]
    return _card(*sections, defaults={"mode": "all"})


def test_the_compiler_counts_together_only_the_sections_that_show_together():
    """Broke as: the 40-component estimate summed every section of a card, so
    Bloqueio de Links' blocked links (Bloquear alguns) and its exceptions screen
    (Bloquear todos), which never show together, counted 44 and the card was
    refused. Shared: `card_components` in `form_yaml.py`, the compiler's limit
    check of every card. Guaranteed: each page of a setup and the edit of a saved
    feature are counted under each combination of the values the sections' rules
    read, and sections shown together beyond Discord's limit are still refused."""
    from app.forms.form.form_yaml import CV2_MAX_COMPONENTS, card_components

    def estimate(form):
        return card_components(compile_form("fixture", form).step("card"))

    assert estimate(_branchy(6)) <= CV2_MAX_COMPONENTS
    assert estimate(_branchy(3, ruled=False)) > estimate(_branchy(3))
    with pytest.raises(CompileError, match="Discord allows 40"):
        compile_form("fixture", _branchy(6, ruled=False))
    shipped = REGISTRY.get("block_links").step("link_settings")
    assert card_components(shipped) <= CV2_MAX_COMPONENTS
