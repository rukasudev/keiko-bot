"""The first screen: the setup frame alone, the command's title and what it does."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.forms.form.actions.action import Context, footer_of, setup_buttons
from app.forms.form.components import Screen
from app.forms.form.form_state import Answer, FormSession
from app.forms.form.form_yaml import IntroStep


def render(step: Any, session: FormSession, context: Context) -> Screen:
    """The intro: the setup frame alone, with the feature's picture in the session's
    locale under its description when the intro declares one, then Configure, and
    Back only when it gives the message back to whoever opened the setup."""
    intro: IntroStep = step
    media = intro.media_path(context.locale)
    return Screen(
        buttons=setup_buttons("intro", context.locale, back=context.can_go_back),
        flavour="components_v2",
        layout_footer=footer_of(step, context.locale),
        media=str(media) if media else "",
        component="intro",
    )


def parse(
    step: Any, payload: Any, session: FormSession, context: Context
) -> Mapping[str, Answer]:
    """Configure on the intro answers nothing."""
    return {}
