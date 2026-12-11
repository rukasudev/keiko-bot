"""What every action shares: the context it renders in and its common parts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

import app.core.markdown as markdown
from app.constants import ViewConstants
from app.core.conditions import Scope, count_of
from app.core.design import component_picture, picture
from app.core.emoji import ServerEmoji, leading_emoji, without_leading_emoji
from app.core.facts import filled
from app.core.tokens import Token, resolved
from app.forms.form.components import (
    Button,
    DesignCard,
    Frame,
    Gallery,
    Panel,
    PanelGroup,
    Screen,
    SetupPlace,
)
from app.forms.form.copy import optional_text, text
from app.forms.form.form_state import AddItem, Edit, EditItem, FormSession
from app.forms.form.form_yaml import (
    OPTION_FORMAT,
    CardStep,
    ContentStep,
    Design,
    FormDefinition,
    IntroStep,
    Step,
    overridden_text,
)
from app.forms.form.looks import Pressed, button_row
from app.forms.form.responses.styles import token_text
from app.forms.form.responses.summary import (
    ResponseView,
    answer_text,
    item_heading,
    responses,
    step_title,
)

NO_FORM = FormDefinition(key="", steps=())


@dataclass(frozen=True)
class Context:
    """What a decision reads besides its session: the form, what was fetched for it."""

    definition: FormDefinition = NO_FORM
    steps: Sequence[Step] = ()
    locale: str = "en-us"
    scope: Scope = field(default_factory=lambda: Scope({}))
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    ttl_seconds: int = ViewConstants.LONG_TIMEOUT_SECONDS
    document: Mapping[str, Any] = field(default_factory=dict)
    parent_values: Mapping[str, Any] = field(default_factory=dict)
    items: Sequence[Mapping[str, Any]] = ()
    external: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    server_name: str = ""
    prefix: str = ""
    server_language: str = ""
    server_timezone: str = ""
    command: str = ""
    values: Mapping[str, str] = field(default_factory=dict)
    previews: Mapping[str, str] = field(default_factory=dict)
    member_pictures: Mapping[str, str] = field(default_factory=dict)
    accounts: Mapping[str, Mapping[str, Mapping[str, Any]]] = field(
        default_factory=dict
    )
    app_emojis: Mapping[str, str] = field(default_factory=dict)
    server_emojis: tuple[ServerEmoji, ...] = ()
    names: Mapping[str, str] = field(default_factory=dict)
    premium: bool = False
    can_go_back: bool = False
    back_to_opener: bool = False
    done_saves: bool = False
    item_index: int | None = None
    opened_on: tuple[int, int] | None = None


def label(key: str, locale: str) -> str:
    """A button label from the language files."""
    return text(f"buttons.{key}.label", locale)


def caption(key: str, locale: str) -> str:
    """A button's caption on the panel's Help screen, or nothing when it has none."""
    return optional_text(f"buttons.{key}.description", locale)


def block_labels(described: bool, locale: str) -> tuple[str, str]:
    """The Choose and the Chosen of options drawn as blocks, when every option
    explains itself, or none for a grid of buttons named by their options."""
    if not described:
        return "", ""

    return label("choose", locale), label("chosen", locale)


def feature_name(definition: FormDefinition, locale: str) -> str:
    """The feature's name, its intro's title without the emoji, in `locale`."""
    intro = next(
        (step for step in definition.steps if isinstance(step, IntroStep)), None
    )
    return without_leading_emoji(intro.title.get(locale)) if intro else ""


def setup_buttons(
    place: SetupPlace, locale: str, *, back: bool, preview: bool = False
) -> tuple[Button, ...]:
    """The buttons under a setup screen, never a Cancel, in the order and look of the
    setup frame's row of its `place`: Configure on the intro, Next on a step, Confirm
    on the last screen and on a step that saves, Preview before it when `preview`,
    each followed by Back when `back` says it has somewhere to go."""
    moving = {
        "intro": ("configure", "confirm"),
        "step": ("done", "done"),
        "last": ("confirm", "confirm"),
        "saves": ("confirm", "done"),
    }
    name, action = moving[place]
    pressed = {name: Pressed(action)}
    if preview:
        caption_line = caption("preview", locale)
        pressed["preview"] = Pressed("aside:preview", description=caption_line)
    if back:
        pressed["back"] = Pressed("back")
    return button_row("setup_frame", place, pressed, locale)


def card_buttons(
    context: Context, previewed: bool = False, back: bool = False
) -> tuple[Button, ...]:
    """The buttons under a step's card, never a Cancel: its Preview first when the
    card declares one, then a blue Next, or a green Confirm when the step saves, then
    Back when it has somewhere to go (`back`, or a step, the intro or the screen it
    was opened from)."""
    return setup_buttons(
        "saves" if context.done_saves else "step",
        context.locale,
        back=back or context.can_go_back,
        preview=previewed,
    )


def views(session: FormSession, context: Context) -> tuple[ResponseView, ...]:
    """The session's answers as the summary lists them."""
    return responses(context.steps, session.answers, context.locale)


def apply_tokens(
    body: str,
    session: FormSession,
    context: Context,
    state: Mapping[str, Any] | None = None,
) -> str:
    """`body` with its `${answer...}`, `${plural...}` and `${context...}` filled in,
    in one pass: an answer put in is never read again."""
    by_key = {view.key: view for view in views(session, context)}
    drafted = state or {}
    around = _known(context)

    def saved(token: Token) -> Any:
        if token.name in drafted:
            return drafted[token.name]
        return session.raw(token.name)

    def shown(token: Token) -> Any:
        view = by_key.get(token.name)
        if view is None or token.name in drafted:
            return saved(token)
        return view.value

    def value(token: Token) -> str | None:
        if token.kind == "answer" and token.format == OPTION_FORMAT:
            return answer_text(token, saved(token), context.steps, context.locale)

        if token.kind == "answer":
            return token_text(token, shown(token), context.locale)

        if token.kind == "plural":
            return token.many if count_of(saved(token)) > 1 else token.one

        if token.kind == "context":
            return str(around.get(token.name, ""))
        return None

    return resolved(body, value)


def context_tokens(body: str, context: Context) -> str:
    """`body` with its `${context...}` filled in from what the form knows."""
    around = _known(context)

    def value(token: Token) -> str | None:
        if token.kind == "context":
            return str(around.get(token.name, ""))
        return None

    return resolved(body, value)


def _known(context: Context) -> dict[str, Any]:
    return {
        **context.values,
        "server_name": context.server_name,
        "prefix": context.prefix,
        "command": context.command,
        "server_language": context.server_language,
        "server_timezone": context.server_timezone,
    }


def description_of(step: Step, session: FormSession, context: Context) -> str:
    """The step description, its active variant chosen and tokens resolved."""
    overrides = step.overrides if isinstance(step, ContentStep) else ()
    described = overridden_text(
        step.description, overrides, "description", context.scope
    )
    if described is None:
        return ""

    return apply_tokens(described.get(context.locale), session, context).rstrip()


def title_of(step: Step, locale: str, scope: Scope | None = None) -> str:
    """The step title for the scope, with its emoji in front."""
    title = step_title(step, locale, scope)
    return f"{step.emoji} {title}" if step.emoji else title


def footer_of(step: Step, locale: str) -> str:
    """The step footer, empty when the step has none."""
    return step.footer.get(locale) if step.footer else ""


def heading(title: str, emoji: str | None) -> str:
    """A setup screen's subtitle: its text, then its emoji."""
    return f"{title} {emoji}" if emoji else title


def heading_of(step: Step, locale: str, scope: Scope | None = None) -> str:
    """The step's subtitle on its setup screen, its emoji after its title."""
    return heading(step_title(step, locale, scope), step.emoji)


def setup_frame(
    definition: FormDefinition,
    session: FormSession,
    context: Context,
    counter: tuple[int, int] | None = None,
) -> Frame | None:
    """The frame of every setup screen of `definition`, read from its intro: the
    command's emoji and name, its description and its picture, and `counter`."""
    intro = next(
        (step for step in definition.steps if isinstance(step, IntroStep)), None
    )
    if intro is None:
        return None

    locale = context.locale
    named = intro.title.get(locale)
    own = context.app_emojis.get(intro.app_emoji)
    emoji = own or intro.emoji or leading_emoji(named)
    feature = {"feature": feature_name(definition, locale)}
    title = filled(text("texts.setup_frame.title", locale), feature)
    described = description_of(intro, session, context)
    edited = _edited(definition, session, locale) if context.document else ""
    if edited:
        title = edited
        described = filled(text("texts.setup_frame.editing", locale), feature)
    return Frame(
        title=f"{emoji} {title}" if emoji else title,
        description=described,
        thumbnail=picture(intro.thumbnail),
        counter=counter,
    )


def _edited(definition: FormDefinition, session: FormSession, locale: str) -> str:
    mode, composition = session.mode, definition.composition
    if isinstance(mode, (AddItem, EditItem)) and composition is not None:
        if isinstance(mode, EditItem) and composition.edit == "item":
            shown = item_heading(composition, mode.index, locale)
            return markdown.unwritten("block_heading", shown)

        return step_title(composition.steps[0], locale)

    if not isinstance(mode, Edit) or not mode.keys:
        return ""

    step = next((one for one in definition.steps if one.key == mode.keys[0]), None)
    if isinstance(step, CardStep) and mode.part:
        part = next((one for one in step.sections if one.key == mode.part), None)
        if part is not None:
            return without_leading_emoji(part.label.get(locale))

    return without_leading_emoji(step_title(step, locale)) if step else ""


def counted_footer(footer: str, counter: tuple[int, int] | None, locale: str) -> str:
    """`footer` with the step of how many before it (`• Passo 2 de 4 | ...`), as it
    is without a counter or when the screen draws no footer."""
    if counter is None or not footer:
        return footer

    number, count = counter
    values = {
        "step_number": number,
        "step_count": count,
        "closing": footer.removeprefix("• "),
    }
    return filled(text("texts.setup_frame.step", locale), values)


def in_frame(screen: Screen, frame: Frame, locale: str) -> Screen:
    """`screen` drawn as a card inside `frame`, its footer counted, under its own
    title and description when it heads the frame; a screen with no footer counts
    no step; a modal stays a modal, since Discord draws it."""
    if screen.flavour == "modal":
        return screen

    footer = screen.layout_footer or screen.footer
    if not footer:
        frame = replace(frame, counter=None)
    if screen.heads_frame:
        frame = replace(frame, title=screen.title, description=screen.description)
        screen = replace(screen, title="", description="")
    return replace(
        screen,
        flavour="components_v2",
        frame=frame,
        footer="",
        layout_footer=counted_footer(footer, frame.counter, locale),
    )


def group_screen_of(
    title: str,
    intro: str,
    blocks: Sequence[PanelGroup],
    locale: str,
    footer: str,
) -> Screen:
    """A group's own screen, the same on a setup and a panel: its title and intro
    beside Keiko's picture, its blocks, then Back."""
    shown = Panel(
        title=title,
        intro=intro,
        groups=tuple(blocks),
        thumbnail=component_picture("group"),
        edit_label=label("edit", locale),
        remove_label=label("remove_item", locale),
    )
    return Screen(
        components=(shown,),
        buttons=button_row("group", "screen", {"back": Pressed("picker_back")}, locale),
        flavour="components_v2",
        layout_footer=footer,
        component="group",
    )


def other_items(
    session: FormSession, items: Sequence[Mapping[str, Any]]
) -> tuple[Mapping[str, Any], ...]:
    """The composition's items except the one this session edits."""
    mode = session.mode
    if isinstance(mode, EditItem):
        return tuple(item for index, item in enumerate(items) if index != mode.index)
    return tuple(items)


def design_gallery(
    step_key: str, designs: Sequence[Design], context: Context
) -> Gallery:
    """A gallery of `designs` with their previews, header, footer and Select."""
    locale = context.locale
    return Gallery(
        step_key=step_key,
        header=text("texts.design_gallery.header", locale),
        designs=tuple(
            DesignCard(
                key=design.value,
                label=design.label.get(locale),
                description=design.description.get(locale),
                preview_url=context.previews.get(design.value),
            )
            for design in designs
        ),
        footer=text("texts.design_gallery.footer", locale),
        select_label=label("select", locale),
    )
