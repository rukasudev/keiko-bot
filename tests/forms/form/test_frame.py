"""The frame every setup screen draws: the command's title beside its picture, what
it does, the strip of its step, the step's subtitle with its emoji after it, the items,
and which step of how many the screen is; and the buttons a setup screen offers below
it."""

import discord
import pytest

from app.core.conditions import Scope
from app.core.design import picture
from app.core.utils import ml
from app.forms.discord.views import Dispatcher, Ids, attached_files, layout_of
from app.forms.form import events as form_events
from app.forms.form.actions.action import (
    Context,
    card_buttons,
    footer_of,
    heading,
    heading_of,
    in_frame,
    setup_buttons,
)
from app.forms.form.components import Frame, Screen
from app.forms.form.form import decide, walked_steps
from app.forms.form.form_state import (
    AddItem,
    Answer,
    Manage,
    Origin,
    Setup,
    new_session,
)
from app.forms.form.form_yaml import DiskSource
from app.ui.embed import whole_words
from app.ui.step_strip import strip_name
from tests.behavioral.flows.welcome import ENABLED as WELCOME_ENABLED
from tests.behavioral.harness.copy_keys import copy_text
from tests.forms.form.gate_fixtures import gated_list
from tests.forms.replay import (
    NOW,
    ORIGIN,
    REGISTRY,
    evt,
    open_part,
    replay,
    screen,
    start,
)

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("form_engine")]

FORMS = DiskSource().list()
LOCALES = ("pt-br", "en-us")


def _opened(form, locale):
    """The first decision of `form`'s setup, in `locale`."""
    definition = REGISTRY.get(form)
    origin = Origin(guild_id="123456789", user_id="555", locale=locale)
    session = new_session(
        (definition.key, definition.version), Setup(), origin, ttl_seconds=60, now=NOW
    )
    return definition, decide(definition, session, evt(form_events.Started))


def _welcome_card(locale="pt-br", *events):
    """The welcome setup on its card, after `events`."""
    definition, opened = _opened("welcome_messages", locale)
    walked = (evt(form_events.Answered, step_key="form"), *events)
    return definition, replay(definition, opened.session, walked)[-1]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("locale", LOCALES)
def test_every_setup_opens_with_the_command_setting_up_beside_its_picture(form, locale):
    definition, opened = _opened(form, locale)
    intro = definition.steps[0]
    emoji, name = intro.title.get(locale).split(" ", 1)

    frame = screen(opened).frame

    assert frame is not None
    setting_up = copy_text("texts.setup_frame.title", locale, feature=name)
    assert frame.title == f"{emoji} {setting_up}"
    assert frame.thumbnail == picture(intro.thumbnail)
    assert frame.description, "what the command does, under its title"


@pytest.mark.parametrize("form", FORMS)
def test_the_intro_is_the_frame_alone(form):
    _definition, opened = _opened(form, "pt-br")

    intro = screen(opened)

    assert intro.is_layout
    assert (intro.title, intro.description, intro.components) == ("", "", ())


def test_a_subtitle_writes_its_emoji_after_its_text():
    ladder = REGISTRY.get("default_roles").step("role_ladder")

    assert heading_of(ladder, "pt-br") == f"{ladder.title.get('pt-br')} {ladder.emoji}"
    assert heading("Resumo", None) == "Resumo"


@pytest.mark.parametrize("locale", LOCALES)
def test_a_setup_card_draws_its_frame_items_and_counted_footer(locale):
    """The owner's round 2 marks (step 52): a card that is one single configuration
    draws no subtitle, its items right under the frame."""
    definition, on_card = _welcome_card(locale)
    card = definition.step("welcome_config")
    drawn = screen(on_card)
    view = layout_of(drawn, Ids(on_card.session.id, 1), Dispatcher(None))
    container = view.children[0]
    head, strip, divider, item, control, between, *_rest = container.children

    assert not card.subtitle
    assert isinstance(head, discord.ui.Section)
    assert head.children[0].content == f"## {whole_words(drawn.frame.title)}"
    assert head.accessory.media.url == drawn.frame.thumbnail
    assert isinstance(strip, discord.ui.MediaGallery)
    assert strip.items[0].media.url == f"attachment://{strip_name(2, 3)}"
    assert isinstance(divider, discord.ui.Separator)
    channel = card.sections[0]
    mark = ml("texts.setup_frame.required_mark", locale)
    assert item.content == (
        f"{channel.emoji} **{channel.label.get(locale)}**{mark}\n"
        f"> {ml('texts.empty_value', locale)}"
    )
    assert isinstance(control.children[0], discord.ui.ChannelSelect)
    assert isinstance(between, discord.ui.Separator)
    counted = copy_text(
        "texts.setup_frame.step",
        locale,
        step_number=2,
        step_count=3,
        closing=footer_of(card, locale).removeprefix("• "),
    )
    assert container.children[-1].content == f"-# {counted}"


def test_a_card_that_declares_a_subtitle_draws_it_and_its_line_under_the_frame():
    """Bloqueio de Links' general settings, one group among the exceptions on the
    page after them, keep the subtitle the owner approved (round 2)."""
    definition, opened = _opened("block_links", "pt-br")
    on_card = decide(
        definition, opened.session, evt(form_events.Answered, step_key="form")
    )
    card = definition.step("link_settings")
    view = layout_of(screen(on_card), Ids(on_card.session.id, 1), Dispatcher(None))
    _head, _strip, _divider, subtitle, *_rest = view.children[0].children

    assert card.subtitle
    assert subtitle.content == (
        f"## {card.title.get('pt-br')} {card.emoji}\n{card.description.get('pt-br')}"
    )


@pytest.mark.parametrize("locale", LOCALES)
def test_the_review_heads_the_frame_with_its_own_title_and_the_feature_it_turns_on(
    locale,
):
    """The owner's round 2 marks (step 52): the review reads "✅ Tudo certo?" over
    the line naming the feature, beside the command's picture, and no subtitle."""
    definition, opened = _opened("welcome_messages", locale)
    at_review = decide(
        definition, opened.session.moved_to("confirm"), evt(form_events.ScreenRequested)
    )
    drawn = screen(at_review)
    view = layout_of(drawn, Ids(at_review.session.id, 1), Dispatcher(None))
    head, strip, divider, first, *_rest = view.children[0].children
    named = definition.steps[0].title.get(locale).split(" ", 1)[1]

    title, line = (child.content for child in head.children)
    assert title == f"## {ml('texts.setup_frame.review_title', locale)}"
    assert f"**{named}**" in line and "$feature" not in line
    assert head.accessory.media.url == picture("default")
    assert strip.items[0].media.url == f"attachment://{strip_name(3, 3)}"
    assert isinstance(divider, discord.ui.Separator)
    assert not getattr(first, "content", "").startswith("## ")


def _with_media(media):
    from tests.forms.form.card_fixtures import text

    return {
        "steps": [
            {
                "type": "intro",
                "key": "form",
                "title": text("🧪 Fixture"),
                "description": text("intro"),
                "media": media,
            },
            {"type": "review", "key": "confirm"},
        ]
    }


def test_an_intro_with_media_draws_it_under_its_description_and_sends_its_file():
    """A picture of the feature at work, a file under app/assets sent with the
    intro's message, drawn under the description and its step strip; the next screen
    sends only its own strip."""
    from app.forms.form.form_yaml import compile_form

    definition = compile_form("fixture", _with_media("welcome/custom_blur_preview.jpg"))
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    opened = decide(definition, session, evt(form_events.Started))
    intro = screen(opened)
    view = layout_of(intro, Ids(opened.session.id, 1), Dispatcher(None))
    head, strip, picture, divider, *_rest = view.children[0].children
    after = screen(
        decide(definition, opened.session, evt(form_events.Answered, step_key="form"))
    )

    assert intro.media.endswith("app/assets/welcome/custom_blur_preview.jpg")
    assert isinstance(head, discord.ui.Section)
    assert strip.items[0].media.url == f"attachment://{strip_name(1, 2)}"
    assert isinstance(picture, discord.ui.MediaGallery)
    assert picture.items[0].media.url == "attachment://custom_blur_preview.jpg"
    assert isinstance(divider, discord.ui.Separator)
    assert [attached.filename for attached in attached_files(intro)] == [
        strip_name(1, 2),
        "custom_blur_preview.jpg",
    ]
    assert after.media == ""
    assert [attached.filename for attached in attached_files(after)] == [
        strip_name(2, 2)
    ]


@pytest.mark.parametrize("media", ["../constants.py", "welcome/none.gif"])
def test_an_intro_media_must_be_a_file_under_the_assets(media):
    from app.forms.form.form_yaml import CompileError, compile_form

    with pytest.raises(CompileError, match="is no file under app/assets"):
        compile_form("fixture", _with_media(media))


def _assets_with(root, *names):
    from app.constants import FormConstants

    (root / "fonts").symlink_to(FormConstants.ASSETS_ROOT / "fonts")
    for name in names:
        (root / "intros").mkdir(exist_ok=True)
        (root / "intros" / name).write_bytes(b"GIF89a")


@pytest.mark.parametrize(
    "files,locale,drawn",
    [
        pytest.param(
            ("feature.pt-br.gif", "feature.en-us.gif"),
            "en-us",
            "feature.en-us.gif",
            id="english",
        ),
        pytest.param(
            ("feature.pt-br.gif", "feature.en-us.gif"),
            "pt-BR",
            "feature.pt-br.gif",
            id="portuguese",
        ),
        pytest.param(
            ("feature.pt-br.gif",), "en-us", "feature.pt-br.gif", id="falls-back"
        ),
    ],
)
def test_an_intro_media_is_drawn_in_the_setup_locale(
    files, locale, drawn, tmp_path, monkeypatch
):
    """An intro's media names the file its locale files share: the setup draws the
    one of its own locale, and the Portuguese one when its locale has none."""
    from app.constants import FormConstants
    from app.forms.form.form_yaml import compile_form

    _assets_with(tmp_path, *files)
    monkeypatch.setattr(FormConstants, "ASSETS_ROOT", tmp_path)
    definition = compile_form("fixture", _with_media("intros/feature.gif"))
    origin = Origin(guild_id="123456789", user_id="555", locale=locale)
    session = new_session(
        (definition.key, definition.version), Setup(), origin, ttl_seconds=60, now=NOW
    )
    opened = decide(definition, session, evt(form_events.Started))
    view = layout_of(screen(opened), Ids(opened.session.id, 1), Dispatcher(None))
    _head, _strip, picture, *_rest = view.children[0].children

    assert picture.items[0].media.url == f"attachment://{drawn}"


def test_an_intro_media_without_its_portuguese_file_is_refused(tmp_path, monkeypatch):
    """Portuguese is the file every other locale falls back to, so a media whose
    locale files leave it out does not compile."""
    from app.constants import FormConstants
    from app.forms.form.form_yaml import CompileError, compile_form

    _assets_with(tmp_path, "feature.en-us.gif")
    monkeypatch.setattr(FormConstants, "ASSETS_ROOT", tmp_path)

    with pytest.raises(CompileError, match="is no file under app/assets"):
        compile_form("fixture", _with_media("intros/feature.gif"))


def test_the_asterisk_marks_a_required_field_only_while_it_is_empty():
    mark = ml("texts.setup_frame.required_mark", "pt-br")

    def marked(decision):
        [card] = screen(decision).components
        return {view.key for view in card.sections if view.heading.endswith(mark)}

    _definition, empty = _welcome_card()
    _definition, filled = _welcome_card(
        "pt-br",
        evt(
            form_events.Drafted,
            step_key="welcome_config",
            changes={"welcome_messages_channel": "100"},
        ),
    )

    assert marked(empty) == {"channel"}, "the custom image is hidden, never marked"
    assert marked(filled) == set()


def test_the_counter_counts_only_the_steps_a_setup_walks_now():
    roles = REGISTRY.get("default_roles")
    birthdays = REGISTRY.get("reminders_birthday")
    gated = gated_list()

    assert walked_steps(roles, Scope({})) == ("form", "default_roles_config", "confirm")
    assert walked_steps(birthdays, Scope({})) == ("form", "birthday_config", "confirm")
    assert walked_steps(gated, Scope({"add_now": False})) == (
        "form",
        "add_now",
        "confirm",
    )
    assert walked_steps(gated, Scope({"add_now": True})) == (
        "form",
        "add_now",
        "things",
        "confirm",
    )


def test_every_screen_of_a_setup_counts_one_more_step_of_the_same_total():
    """The optionals page of the card counts as a step of its own."""
    definition, opened = start("block_links")
    walked = replay(
        definition,
        opened.session,
        [
            evt(form_events.Answered, step_key="form"),
            evt(form_events.Answered, step_key="link_settings"),
            evt(form_events.Answered, step_key="link_settings"),
        ],
    )

    counters = [screen(decision).frame.counter for decision in (opened, *walked)]

    assert counters == [(1, 4), (2, 4), (3, 4), (4, 4)]


def test_a_child_of_the_panel_draws_the_frame_with_no_counter():
    definition = REGISTRY.get("welcome_messages")
    context = Context(document=WELCOME_ENABLED)
    _panel, panel = start("welcome_messages", mode=Manage(), context=context)

    _opened_part, child = open_part(
        definition, panel.session, context, "welcome_config/channel"
    )

    drawn = screen(child)
    view = layout_of(drawn, Ids(child.session.id, 1), Dispatcher(None))
    assert drawn.frame is not None and drawn.frame.counter is None
    assert attached_files(drawn) == ()
    assert not any(
        isinstance(item, discord.ui.MediaGallery) for item in view.children[0].children
    )


def test_a_screen_without_a_footer_counts_no_step_and_draws_no_strip():
    frame = Frame("🧪 Fixture", "intro", picture("default"), (2, 3))

    counted = in_frame(Screen(footer="• report"), frame, "pt-br")
    silent = in_frame(Screen(footer=""), frame, "pt-br")

    assert counted.frame.counter == (2, 3)
    assert [attached.filename for attached in attached_files(counted)] == [
        strip_name(2, 3)
    ]
    assert (silent.frame.counter, silent.layout_footer) == (None, "")
    assert attached_files(silent) == ()


def test_a_child_of_the_setup_reads_the_step_its_parent_is_on():
    definition = REGISTRY.get("notifications_twitch")
    session = new_session(
        (definition.key, definition.version),
        AddItem(),
        Origin(guild_id="123456789", user_id="555", locale="pt-br"),
        ttl_seconds=60,
        now=NOW,
        answers={"notifications": Answer(())},
    )

    child = decide(
        definition, session, evt(form_events.Started), Context(opened_on=(2, 3))
    )

    assert screen(child).frame.counter == (2, 3)


@pytest.mark.parametrize("locale", LOCALES)
def test_the_buttons_under_a_setup_screen_follow_its_place(locale):
    def drawn(buttons):
        return [(button.label, button.action, button.style) for button in buttons]

    configure = (ml("buttons.configure.label", locale), "confirm", "primary")
    advance = (ml("buttons.done.label", locale), "done", "primary")
    confirm = (ml("buttons.confirm.label", locale), "confirm", "success")
    preview = (ml("buttons.preview.label", locale), "aside:preview", "secondary")
    back = (ml("buttons.back.label", locale), "back", "secondary")

    assert drawn(setup_buttons("intro", locale, back=False)) == [configure]
    assert drawn(card_buttons(Context(locale=locale), back=True)) == [advance, back]
    assert drawn(setup_buttons("last", locale, back=True)) == [confirm, back]
    assert drawn(setup_buttons("last", locale, back=True, preview=True)) == [
        preview,
        confirm,
        back,
    ]
