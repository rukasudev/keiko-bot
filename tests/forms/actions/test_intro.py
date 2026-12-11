"""The first screen is the setup frame alone, the command's title and what it does,
with one blue Configurar below it; Back appears only when the setup can give its
message back to whoever opened it."""

import pytest

from app.core.utils import ml
from app.forms.form import events
from app.forms.form.actions.action import Context
from app.forms.form.form import decide
from app.forms.form.form_state import Origin, Setup, new_session
from app.forms.form.form_yaml import DiskSource
from tests.forms.replay import NOW, REGISTRY, evt, replay, screen

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("form_engine")]

FORMS = DiskSource().list()
LOCALES = ("pt-br", "en-us")


def _opened(form, locale="pt-br", context=None):
    definition = REGISTRY.get(form)
    origin = Origin(guild_id="123456789", user_id="555", locale=locale)
    session = new_session(
        (definition.key, definition.version), Setup(), origin, ttl_seconds=60, now=NOW
    )
    return definition, decide(definition, session, evt(events.Started), context)


def _drawn(buttons):
    return [(button.label, button.action, button.style) for button in buttons]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("locale", LOCALES)
def test_the_intro_draws_no_settings_list_and_one_blue_configure(form, locale):
    """Broke as: the intro listed every setting the form would ask, field by field,
    and that list kept breaking (an empty list once the steps became one card, a
    whole numbered description under one setting, a question mark followed by a
    colon); the intro now shows only the command's title and what it does."""
    _definition, opened = _opened(form, locale)

    intro = screen(opened)

    assert (intro.title, intro.description, intro.components, intro.fields) == (
        "",
        "",
        (),
        (),
    )
    assert intro.frame is not None and intro.frame.description
    assert _drawn(intro.buttons) == [
        (ml("buttons.configure.label", locale), "confirm", "primary")
    ]


def test_configure_shows_the_first_step():
    definition, opened = _opened("block_links")

    [configured] = replay(
        definition, opened.session, [evt(events.Answered, step_key="form")]
    )

    assert configured.session.cursor == "link_settings"
    assert screen(configured).frame.counter[0] == 2


@pytest.mark.parametrize("locale", LOCALES)
def test_an_intro_opened_with_a_way_back_adds_a_grey_back_after_configure(locale):
    _definition, opened = _opened("block_links", locale, Context(back_to_opener=True))

    assert _drawn(screen(opened).buttons) == [
        (ml("buttons.configure.label", locale), "confirm", "primary"),
        (ml("buttons.back.label", locale), "back", "secondary"),
    ]
