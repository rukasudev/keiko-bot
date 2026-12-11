"""From a `Screen` to discord.py objects: an embed and a View, a LayoutView, a Modal.

Every component carries a session-coded custom_id and reports its click to
one dispatcher; the views hold no state. Cancel renders last by construction,
and a Components V2 tree never carries an embed.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import discord

import app.core.markdown as markdown
from app.constants import DiscordLimits
from app.constants import ViewConstants as view_constants
from app.core import app_emojis, members
from app.core.design import colour, component_accent, component_picture, look
from app.core.emoji import leading_emoji, without_leading_emoji
from app.core.images import Asset
from app.core.servers import withheld_roles
from app.core.utils import givable_role_ids, moderates_the_server, why_not_givable
from app.forms.discord.interactions import (
    LATE_TEMPLATE,
    OPEN_PANEL,
    REOPEN,
    REOPEN_TEMPLATE,
    Picked,
    decode,
    encode,
)
from app.forms.form.components import (
    Button,
    Card,
    Choice,
    FileInput,
    Gallery,
    OptionSelect,
    Panel,
    PanelGroup,
    Picker,
    Screen,
    SectionView,
    SelectInput,
    TextInputs,
    cancel_last,
)
from app.forms.form.form_yaml import (
    LOCALES,
    CardStep,
    Extension,
    IntroStep,
    registry,
)
from app.forms.form.looks import Pressed, one_button, option_style
from app.forms.form.responses.validations import (
    ValidationContext,
    uploaded,
    validator,
)
from app.ui.buttons import button_style
from app.ui.embed import (
    card_footer,
    card_frame,
    card_header,
    card_row,
    whole_words,
    with_footer,
)
from app.ui.select import select_option
from app.ui.step_strip import strip_name, strip_png

Dispatch = Callable[[discord.Interaction, str, Any], Awaitable[None]]


class Dispatcher:
    """Where every rendered component sends its interaction."""

    def __init__(self, handle: Dispatch) -> None:
        self.handle = handle


def application_emoji(written: str | None) -> str | None:
    """A button's emoji as Discord draws it: one named `:name:` is the application
    emoji uploaded under that name, none until it is uploaded."""
    if written and len(written) > 2 and written[0] == written[-1] == ":":
        return app_emojis.named(written[1:-1])

    return written or None


class ActionButton(discord.ui.Button[Any]):
    """A button that reports its action and nothing else."""

    def __init__(
        self, dispatcher: Dispatcher, custom_id: str, spec: Button, **kwargs: Any
    ):
        super().__init__(
            label=spec.label or None,
            style=button_style(spec.style),
            emoji=application_emoji(spec.emoji),
            disabled=spec.disabled,
            custom_id=custom_id,
            **kwargs,
        )
        self.dispatcher = dispatcher
        self.desc = spec.description
        self.step_key = (
            spec.action.split(":", 1)[1] if spec.action.startswith("edit:") else None
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        """Report the click."""
        await self.dispatcher.handle(interaction, self.custom_id or "", None)


class ReopenButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]], template=REOPEN_TEMPLATE
):
    """A button that opens its feature, from an expired message or the activation,
    after a restart too."""

    def __init__(self, custom_id: str, label: str, style: discord.ButtonStyle) -> None:
        super().__init__(
            discord.ui.Button(label=label, style=style, custom_id=custom_id)
        )

    @property
    def feature(self) -> str:
        """The feature the button opens, read from its custom id."""
        component = decode(self.custom_id)
        return component.arg or "" if component else ""

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        _match: Any,
    ) -> ReopenButton:
        """The button discord.py found on a message no view holds any more."""
        button = cast(discord.ui.Button[Any], item)
        return cls(button.custom_id or "", button.label or "", button.style)

    async def callback(self, interaction: discord.Interaction) -> None:
        """Report the click to the runtime, which no longer holds the message."""
        from app.forms.discord.callbacks import RUNTIME

        await RUNTIME.handle(interaction, self.custom_id, None)


def reopen_button(feature: str, ids: Ids, label: str) -> ReopenButton:
    """The button that opens `feature` again from its expired message."""
    shown = look("expired", "below", "reopen")
    return ReopenButton(ids(REOPEN, feature), label, button_style(shown.style))


def panel_button(feature: str, ids: Ids, label: str) -> ReopenButton:
    """The grey button that opens the panel of `feature` from its activation."""
    shown = look("activation", "below", "open_panel")
    return ReopenButton(ids(OPEN_PANEL, feature), label, button_style(shown.style))


class LateComponent(
    discord.ui.DynamicItem[discord.ui.Item[Any]], template=LATE_TEMPLATE
):
    """Any control of a form, reached by its custom id when no view holds it."""

    def __init__(self, item: discord.ui.Item[Any]) -> None:
        super().__init__(item)

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        _match: Any,
    ) -> LateComponent:
        """The control discord.py found on the message, a button or a select."""
        return cls(item)

    async def callback(self, interaction: discord.Interaction) -> None:
        """Answer the click when its form is over; a live view answers it otherwise."""
        from app.forms.discord.callbacks import RUNTIME

        await RUNTIME.late(interaction, self.custom_id)


def routed_items() -> tuple[type[discord.ui.DynamicItem[Any]], ...]:
    """The items the bot routes by custom id alone, registered once at startup."""
    return (ReopenButton, LateComponent)


class ValuesSelect:
    """What every select of ours shares: reporting its values on change."""

    dispatcher: Dispatcher

    async def callback(self, interaction: discord.Interaction) -> None:
        """Report the chosen values."""
        select = cast(Any, self)
        chosen = [str(getattr(value, "id", value)) for value in select.values]
        await self.dispatcher.handle(interaction, select.custom_id or "", chosen)


class ChannelPicker(ValuesSelect, discord.ui.ChannelSelect[Any]):
    """A native channel select."""

    def __init__(
        self, dispatcher: Dispatcher, custom_id: str, spec: Picker, **kwargs: Any
    ):
        super().__init__(
            custom_id=custom_id,
            placeholder=spec.placeholder,
            channel_types=_channel_types(spec),
            default_values=[
                discord.SelectDefaultValue(
                    id=int(value), type=discord.SelectDefaultValueType.channel
                )
                for value in spec.selected
                if value.isdigit()
            ],
            **kwargs,
        )
        self.dispatcher = dispatcher


def _channel_types(spec: Picker) -> list[discord.ChannelType]:
    calls = [discord.ChannelType.voice, discord.ChannelType.stage_voice]
    return [discord.ChannelType.text, *(calls if spec.calls else [])]


class RolePicker(ValuesSelect, discord.ui.RoleSelect[Any]):
    """A native role select, which may offer only the roles Keiko can give."""

    def __init__(
        self, dispatcher: Dispatcher, custom_id: str, spec: Picker, **kwargs: Any
    ):
        super().__init__(
            custom_id=custom_id,
            placeholder=spec.placeholder,
            default_values=[
                discord.SelectDefaultValue(
                    id=int(value), type=discord.SelectDefaultValueType.role
                )
                for value in spec.selected
                if value.isdigit()
            ],
            **kwargs,
        )
        self.dispatcher = dispatcher
        self.available_only = spec.available_only
        self.warns_powerful = spec.warns_powerful

    async def callback(self, interaction: discord.Interaction) -> None:
        """Report the picked roles, split into those Keiko can give for this member
        and the rest, each with why, the ones that can moderate the server named apart
        when the select warns of them."""
        guild = interaction.guild
        if not self.available_only or guild is None or guild.me is None:
            await super().callback(interaction)
            return

        givable = givable_role_ids(guild)
        withheld = await withheld_roles(interaction, self.values)
        refused = {
            str(role.id): why_not_givable(role)
            for role in self.values
            if str(role.id) not in givable
        }
        refused.update(
            (role, why) for role, why in withheld.items() if role not in refused
        )
        kept = [role for role in self.values if str(role.id) not in refused]
        reported = Picked(
            tuple(str(role.id) for role in kept),
            tuple(refused.items()),
            tuple(
                str(role.id)
                for role in kept
                if self.warns_powerful and moderates_the_server(role)
            ),
        )
        await self.dispatcher.handle(interaction, self.custom_id or "", reported)


class UserPicker(ValuesSelect, discord.ui.UserSelect[Any]):
    """A native member select."""

    def __init__(
        self, dispatcher: Dispatcher, custom_id: str, spec: Picker, **kwargs: Any
    ):
        super().__init__(
            custom_id=custom_id,
            placeholder=spec.placeholder,
            default_values=[
                discord.SelectDefaultValue(
                    id=int(value), type=discord.SelectDefaultValueType.user
                )
                for value in spec.selected
                if value.isdigit()
            ],
            **kwargs,
        )
        self.dispatcher = dispatcher

    async def callback(self, interaction: discord.Interaction) -> None:
        """Keep the picked members at hand for their pictures, then report them."""
        for member in self.values:
            members.remember(member)
        await super().callback(interaction)


class OptionsPicker(ValuesSelect, discord.ui.Select[Any]):
    """A select over declared options."""

    def __init__(
        self, dispatcher: Dispatcher, custom_id: str, spec: OptionSelect, **kwargs: Any
    ):
        super().__init__(
            custom_id=custom_id,
            placeholder=_fit(spec.placeholder),
            min_values=spec.min_values,
            max_values=spec.max_values,
            options=[
                select_option(
                    option.label, option.value, option.description, option.selected
                )
                for option in spec.options
            ],
            **kwargs,
        )
        self.dispatcher = dispatcher


PICKERS = {"channel": ChannelPicker, "role": RolePicker, "user": UserPicker}


def _fit(text: str | None) -> str | None:
    if text in (None, ""):
        return None

    assert text is not None
    if len(text) <= DiscordLimits.SELECT_OPTION_TEXT:
        return text
    return f"{text[: DiscordLimits.SELECT_OPTION_TEXT - 1]}…"


ANSWERING = ("confirm", "done")


class Ids:
    """Custom ids of one screen: the session, its revision and the step on show."""

    def __init__(self, session_id: str, revision: int, cursor: str | None = None):
        self.session_id = session_id
        self.revision = revision
        self.cursor = cursor
        self.drawn: dict[str, int] = {}

    def __call__(self, action: str, arg: str | None = None) -> str:
        """The custom id of `action` on this screen, never one it already gave, since
        Discord refuses a message that repeats one; an answer names its step."""
        if arg is None and action in ANSWERING:
            arg = self.cursor
        custom_id = encode(self.session_id, self.revision, action, arg)
        copy = self.drawn.get(custom_id, 0)
        self.drawn[custom_id] = copy + 1
        if not copy:
            return custom_id

        return encode(self.session_id, self.revision, action, arg, copy)


def embed_of(screen: Screen) -> discord.Embed:
    """The embed of an embed-flavoured screen."""
    embed = discord.Embed(
        color=int(_colour(screen) or colour("brand"), base=16),
        title=screen.title or None,
        description=screen.description or None,
    )
    for field in screen.fields:
        embed.add_field(name=field.name, value=field.value, inline=False)
    if screen.thumbnail:
        embed.set_thumbnail(url=screen.thumbnail)
    if screen.image:
        embed.set_image(url=screen.image)
    with_footer(embed, screen.footer)
    return embed


def view_of(screen: Screen, ids: Ids, dispatcher: Dispatcher) -> discord.ui.View:
    """The classic view of an embed-flavoured screen: components, then buttons."""
    view = discord.ui.View(timeout=view_constants.LONG_TIMEOUT_SECONDS)
    for component in screen.components:
        if isinstance(component, Choice):
            for option in component.options:
                spec = Button(
                    option.label,
                    f"pick:{option.value}",
                    option_style("single_choice", option.selected, option.style),
                )
                view.add_item(_button(dispatcher, ids, spec))
        elif isinstance(component, (Picker, OptionSelect)):
            view.add_item(_select_item(dispatcher, ids, component))
    for spec in cancel_last(screen.buttons):
        view.add_item(_button(dispatcher, ids, spec))
    return view


def _button(
    dispatcher: Dispatcher, ids: Ids, spec: Button, **kwargs: Any
) -> ActionButton:
    action, _, arg = spec.action.partition(":")
    return ActionButton(dispatcher, ids(action, arg or None), spec, **kwargs)


def _select_item(
    dispatcher: Dispatcher, ids: Ids, component: Any
) -> discord.ui.Item[Any]:
    slot = component.slot or component.step_key
    custom_id = ids(component.action, slot)

    if isinstance(component, Picker):
        picker_type = PICKERS[component.kind]
        return picker_type(
            dispatcher,
            custom_id,
            component,
            min_values=1 if component.required else 0,
            max_values=component.max_values,
        )

    assert isinstance(component, OptionSelect)
    return OptionsPicker(dispatcher, custom_id, component)


def _colour(screen: Screen) -> str | None:
    """The colour a screen draws in: its own, else its component's accent."""
    if screen.color or not screen.component:
        return screen.color
    return component_accent(screen.component)


def framed_pictures(screen: Screen) -> tuple[Asset, ...]:
    """The pictures a framed screen draws under its head, in order: the strip of the
    step its footer counts, then the intro's `media`."""
    counter = screen.frame.counter if screen.frame is not None else None
    pictures = [_strip(*counter)] if counter else []
    if screen.frame is not None and screen.media:
        pictures.append(Asset(screen.media, Path(screen.media).name, screen.media))
    return tuple(pictures)


def attached_files(
    screen: Screen, links: Mapping[str, str] | None = None
) -> tuple[Asset, ...]:
    """The files a framed screen's message carries: its pictures `links` does not
    draw by link, in the order it draws them."""
    linked = links or {}
    return tuple(
        picture for picture in framed_pictures(screen) if picture.key not in linked
    )


def setup_pictures() -> tuple[Asset, ...]:
    """Every picture a setup screen may draw: each form's intro `media` in every
    locale, and the strip of each step of each count a form's steps can reach (a
    card's optionals page counted as one more)."""
    intros: dict[str, Asset] = {}
    most = 0
    for definition in registry.load_all():
        cards = sum(isinstance(step, CardStep) for step in definition.steps)
        most = max(most, len(definition.steps) + cards)
        for step in definition.steps:
            if not isinstance(step, IntroStep):
                continue
            for locale in LOCALES:
                path = step.media_path(locale)
                if path is not None:
                    intros[str(path)] = Asset(str(path), path.name, str(path))
    strips = [
        _strip(number, count)
        for count in range(1, most + 1)
        for number in range(1, count + 1)
    ]
    return (*strips, *intros.values())


def _strip(number: int, count: int) -> Asset:
    name = strip_name(number, count)
    return Asset(name, name, strip_png(number, count))


class Drawing(discord.ui.LayoutView):
    """A Components V2 view that keeps the `Screen` it was drawn from."""

    def __init__(self, screen: Screen, timeout: float | None) -> None:
        super().__init__(timeout=timeout)
        self.screen = screen


def layout_of(
    screen: Screen,
    ids: Ids,
    dispatcher: Dispatcher,
    links: Mapping[str, str] | None = None,
) -> Drawing:
    """The Components V2 view of a layout-flavoured screen, inside the setup frame
    when the screen has one, each picture of the frame drawn from its link in
    `links` when given, else from the message's file."""
    view = Drawing(screen, timeout=view_constants.LONG_TIMEOUT_SECONDS)
    container = card_frame(_accent(screen))
    framed = screen.frame is not None
    is_picker = not screen.components or not isinstance(
        screen.components[0], (Card, Panel, Gallery)
    )

    if framed:
        _frame(container, screen, links or {})
    for component in screen.components:
        if isinstance(component, Card):
            _card(container, component, ids, dispatcher, framed)
        elif isinstance(component, Panel):
            if not framed:
                card_header(
                    container, component.title, component.intro, component.thumbnail
                )
            _panel(container, component, ids, dispatcher)
        elif isinstance(component, Gallery):
            _gallery(container, component, ids, dispatcher, framed)
    if is_picker:
        _picker_screen(container, screen, ids, dispatcher)
    if screen.layout_footer:
        card_footer(container, screen.layout_footer)
    _whole_headings(container)
    view.add_item(container)
    action_buttons = [
        _button(dispatcher, ids, spec) for spec in cancel_last(screen.buttons)
    ]

    for row in _action_rows(action_buttons):
        view.add_item(row)
    return view


def _frame(
    container: discord.ui.Container[Any], screen: Screen, links: Mapping[str, str]
) -> None:
    frame = screen.frame
    assert frame is not None
    card_header(container, frame.title, frame.description, frame.thumbnail)
    for picture in framed_pictures(screen):
        drawn = links.get(picture.key) or f"attachment://{picture.filename}"
        container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(drawn)))
    container.add_item(discord.ui.Separator())
    title, lines = screen.title, [screen.description]
    first = screen.components[0] if screen.components else None

    if not (title or screen.description) and isinstance(first, Card):
        title, lines = first.header.title, [first.header.description]
        lines += list(first.header.lines)
    elif not (title or screen.description) and isinstance(first, Panel):
        title, lines = first.title, [first.intro]
    shown = [markdown.subtitle(title)] if title else []
    shown += [markdown.body(line) for line in lines if line]
    if shown:
        container.add_item(discord.ui.TextDisplay("\n".join(shown)))


def _accent(screen: Screen) -> discord.Colour | None:
    shown = _colour(screen)
    return discord.Colour(int(shown, 16)) if shown else None


def _picker_screen(
    container: discord.ui.Container[Any],
    screen: Screen,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    if screen.frame is None:
        shown = screen.thumbnail or (
            component_picture(screen.component) if screen.component else ""
        )
        card_header(container, screen.title, screen.description, shown)
    for field in screen.fields:
        shown = f"{markdown.label(field.name)}\n{field.value}"
        container.add_item(discord.ui.TextDisplay(shown))
    for component in screen.components:
        if isinstance(component, (Picker, OptionSelect)):
            container.add_item(
                discord.ui.ActionRow(_select_item(dispatcher, ids, component))
            )
        elif isinstance(component, Choice):
            _choice(container, component, ids, dispatcher)


def _choice(
    container: discord.ui.Container[Any],
    choice: Choice,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    action = f"set:{choice.slot}=" if choice.slot else "pick:"
    if choice.button_label:
        for option in choice.options:
            style = option_style("single_choice", option.selected, option.style)
            named = choice.chosen_label if option.selected else ""
            spec = Button(
                named or choice.button_label, f"{action}{option.value}", style
            )
            emoji = leading_emoji(option.label)
            name = markdown.label(without_leading_emoji(option.label).strip())
            named = f"{emoji} {name}" if emoji else name
            body = f"{named}\n{option.description}"
            card_row(container, body, _button(dispatcher, ids, spec))
        return

    buttons = [
        _button(
            dispatcher,
            ids,
            Button(option.label, f"{action}{option.value}", option.style),
        )
        for option in choice.options
    ]
    row = view_constants.CHOICE_BUTTONS_PER_ROW
    for index in range(0, len(buttons), row):
        container.add_item(discord.ui.ActionRow(*buttons[index : index + row]))


def _panel(
    container: discord.ui.Container[Any], panel: Panel, ids: Ids, dispatcher: Dispatcher
) -> None:
    for index, group in enumerate(panel.groups):
        accessory = _beside_heading(group, ids, dispatcher)
        if group.parts:
            _panel_parts(container, panel, group, ids, dispatcher)
        elif group.actions:
            if group.lines:
                body = "\n".join(group.lines)
                apart = bool(group.heading) or index == 0 or group.apart
                _group_row(container, body, accessory, group, apart)
        elif group.lines:
            if accessory is None and group.key:
                editing = Pressed(f"edit:{group.key}", panel.edit_label)
                spec = one_button("panel", "block", "edit", editing)
                accessory = _button(dispatcher, ids, spec)
            body = "\n".join(group.lines)
            _group_row(container, body, accessory, group, not group.joined)
        _setting_select(container, group, ids, dispatcher)
        if group.media:
            container.add_item(
                discord.ui.MediaGallery(discord.MediaGalleryItem(media=group.media))
            )
        if group.actions:
            row = [_button(dispatcher, ids, spec) for spec in group.actions]
            container.add_item(discord.ui.ActionRow(*row))
        _toggles(container, group, ids, dispatcher)

    if panel.info:
        titled = f"{markdown.block_heading(panel.info_title)}\n"
        heading = titled if panel.info_title else ""
        action = panel.info_action
        accessory = _button(dispatcher, ids, action) if action is not None else None
        card_row(container, f"{heading}{panel.info}", accessory)
    container.add_item(discord.ui.Separator())


def _beside_heading(
    group: PanelGroup, ids: Ids, dispatcher: Dispatcher
) -> ActionButton | None:
    return _button(dispatcher, ids, group.button) if group.button else None


def _panel_parts(
    container: discord.ui.Container[Any],
    panel: Panel,
    group: PanelGroup,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    if group.lines:
        accessory = _beside_heading(group, ids, dispatcher)
        card_row(container, "\n".join(group.lines), accessory)
    for index, part in enumerate(group.parts):
        editing = Pressed(part.button, panel.edit_label)
        spec = part.beside or one_button("panel", "block", "edit", editing)
        if part.thumbnail:
            _separated(container, index == 0 and not group.lines)
            _pictured(container, ("\n".join(part.lines), *part.about), part.thumbnail)
            row = [_button(dispatcher, ids, spec)]
            row += [_button(dispatcher, ids, action) for action in part.actions]
            container.add_item(discord.ui.ActionRow(*row))
            continue
        card_row(
            container,
            "\n".join(part.lines if part.media else (*part.lines, *part.body)),
            _button(dispatcher, ids, spec),
            separated=index == 0 and not group.lines,
        )
        if part.media:
            _picture(container, part.media)
        if part.body and part.media:
            container.add_item(discord.ui.TextDisplay("\n".join(part.body)))
        if part.actions:
            row = [_button(dispatcher, ids, action) for action in part.actions]
            container.add_item(discord.ui.ActionRow(*row))


def _picture(container: discord.ui.Container[Any], media: str) -> None:
    container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media=media)))


def _pictured(
    container: discord.ui.Container[Any], texts: Sequence[str], picture: str
) -> None:
    shown = [text for text in texts if text]
    beside: discord.ui.Thumbnail[Any] = discord.ui.Thumbnail(picture)
    container.add_item(discord.ui.Section(*shown, accessory=beside))


def _separated(container: discord.ui.Container[Any], separated: bool) -> None:
    last = container.children[-1] if container.children else None
    if separated and not isinstance(last, discord.ui.Separator):
        container.add_item(discord.ui.Separator())


def _toggles(
    container: discord.ui.Container[Any],
    group: PanelGroup,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    """One button per choice, lit when it is on and asking for the other state."""
    items = [
        _button(
            dispatcher,
            ids,
            Button(
                option.label,
                f"{'turn_off' if option.selected else 'turn_on'}:"
                f"{group.choice_target}={option.value}",
                option_style("group", option.selected),
            ),
        )
        for option in group.choices
    ]
    row = view_constants.CHOICE_BUTTONS_PER_ROW
    for index in range(0, len(items), row):
        container.add_item(discord.ui.ActionRow(*items[index : index + row]))


def _setting_select(
    container: discord.ui.Container[Any],
    group: PanelGroup,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    if group.select is not None:
        row = discord.ui.ActionRow(_select_item(dispatcher, ids, group.select))
        container.add_item(row)


def _group_row(
    container: discord.ui.Container[Any],
    body: str,
    accessory: ActionButton | None,
    group: PanelGroup,
    separated: bool = True,
) -> None:
    if not group.thumbnail or accessory is not None:
        card_row(container, body, accessory, separated)
        return

    last = container.children[-1] if container.children else None
    if separated and not isinstance(last, discord.ui.ActionRow):
        _separated(container, separated)
    _pictured(container, (body,), group.thumbnail)


def _card(
    container: discord.ui.Container[Any],
    card: Card,
    ids: Ids,
    dispatcher: Dispatcher,
    framed: bool = False,
) -> None:
    if not framed:
        _card_header(container, card)
    for section in card.sections:
        _card_section(container, section, ids, dispatcher)
        container.add_item(discord.ui.Separator())


def _card_section(
    container: discord.ui.Container[Any],
    section: SectionView,
    ids: Ids,
    dispatcher: Dispatcher,
) -> None:
    texts = (section.heading, section.description, *section.preview)
    shown = "\n".join(line for line in texts if line)
    beside = bool(shown) and section.beside and len(section.buttons) == 1
    beside = beside and not section.controls
    if beside:
        button = _button(dispatcher, ids, section.buttons[0])
        container.add_item(discord.ui.Section(shown, accessory=button))
    elif shown and section.thumbnail:
        _pictured(container, (shown, "\n".join(section.about)), section.thumbnail)
    elif shown:
        container.add_item(discord.ui.TextDisplay(shown))

    if section.media and section.preview:
        _picture(container, section.media)
    for control in section.controls:
        if isinstance(control, Choice):
            _choice(container, control, ids, dispatcher)
            continue
        container.add_item(discord.ui.ActionRow(_select_item(dispatcher, ids, control)))
    if section.media and not section.preview:
        _picture(container, section.media)
    if section.buttons and not beside:
        buttons = [_button(dispatcher, ids, spec) for spec in section.buttons]
        container.add_item(discord.ui.ActionRow(*buttons))


def _card_header(container: discord.ui.Container[Any], card: Card) -> None:
    header = card.header
    lines = [markdown.title(header.title)]

    if header.description:
        lines.append(markdown.body(header.description))
    lines += [markdown.body(line) for line in header.lines]
    if header.thumbnail:
        container.add_item(
            discord.ui.Section(
                *lines[:3], accessory=discord.ui.Thumbnail(header.thumbnail)
            )
        )
        for line in lines[3:]:
            container.add_item(discord.ui.TextDisplay(line))
    else:
        for line in lines:
            container.add_item(discord.ui.TextDisplay(line))
    container.add_item(discord.ui.Separator())


def _gallery(
    container: discord.ui.Container[Any],
    gallery: Gallery,
    ids: Ids,
    dispatcher: Dispatcher,
    framed: bool = False,
) -> None:
    if not framed:
        container.add_item(discord.ui.TextDisplay(gallery.header))
    container.add_item(discord.ui.Separator())

    for index, design in enumerate(gallery.designs):
        container.add_item(
            discord.ui.TextDisplay(
                f"{markdown.label(design.label)}\n{design.description}"
            )
        )
        if design.preview_url:
            container.add_item(
                discord.ui.MediaGallery(
                    discord.MediaGalleryItem(media=design.preview_url)
                )
            )
        selecting = Pressed(f"design:{design.key}", gallery.select_label)
        button = _button(
            dispatcher,
            ids,
            one_button("design_gallery", "design", "select", selecting),
        )
        container.add_item(discord.ui.ActionRow(button))

        if index < len(gallery.designs) - 1:
            container.add_item(discord.ui.Separator())
    container.add_item(discord.ui.Separator())
    container.add_item(discord.ui.TextDisplay(gallery.footer))
    container.add_item(discord.ui.Separator())


def _action_rows(
    items: Sequence[discord.ui.Item[Any]],
) -> list[discord.ui.ActionRow[Any]]:
    return [
        discord.ui.ActionRow(*items[index : index + DiscordLimits.BUTTONS_PER_ROW])
        for index in range(0, len(items), DiscordLimits.BUTTONS_PER_ROW)
    ]


def _whole_headings(container: discord.ui.Container[Any]) -> None:
    for item in container.walk_children():
        if isinstance(item, discord.ui.TextDisplay):
            item.content = "\n".join(
                whole_words(line) if markdown.is_heading(line) else line
                for line in item.content.split("\n")
            )


class FormModal(discord.ui.Modal):
    """A modal that draws its screen's line above its inputs and reports its inputs,
    its chosen options, the url of its uploaded file, or all of them."""

    def __init__(
        self,
        screen: Screen,
        ids: Ids,
        dispatcher: Dispatcher,
        action: str,
        arg: str | None,
    ) -> None:
        super().__init__(
            title=screen.modal_title[: DiscordLimits.MODAL_TITLE],
            timeout=view_constants.SHORT_TIMEOUT_SECONDS,
        )
        self.dispatcher = dispatcher
        self.custom_id = ids(action, arg)
        self.inputs: list[discord.ui.TextInput[Any]] = []
        self.choices: dict[str, discord.ui.Select[Any]] = {}
        self.file_upload: discord.ui.FileUpload[Any] | None = None
        self.check: Extension | None = None

        if screen.description:
            self.add_item(discord.ui.TextDisplay(screen.description))
        for component in screen.components:
            if isinstance(component, TextInputs):
                for spec in component.inputs:
                    label = spec.label[: DiscordLimits.MODAL_INPUT_LABEL]
                    item: discord.ui.TextInput[Any] = discord.ui.TextInput(
                        label=None if spec.description else label,
                        style=discord.TextStyle.long
                        if spec.multiline
                        else discord.TextStyle.short,
                        placeholder=spec.placeholder,
                        default=spec.default,
                        required=spec.required,
                        max_length=spec.max_length,
                    )
                    self.inputs.append(item)
                    if not spec.description:
                        self.add_item(item)
                        continue
                    self.add_item(
                        discord.ui.Label(
                            text=label,
                            description=spec.description[
                                : DiscordLimits.MODAL_INPUT_DESCRIPTION
                            ],
                            component=item,
                        )
                    )
            elif isinstance(component, SelectInput):
                select: discord.ui.Select[Any] = discord.ui.Select(
                    custom_id=f"choice_{component.key}"[: DiscordLimits.CUSTOM_ID],
                    placeholder=component.placeholder,
                    options=[
                        select_option(
                            option.label,
                            option.value,
                            option.description,
                            option.selected,
                        )
                        for option in component.options
                    ],
                    required=True,
                )
                self.choices[component.key] = select
                self.add_item(
                    discord.ui.Label(
                        text=component.label[: DiscordLimits.MODAL_INPUT_LABEL],
                        component=select,
                    )
                )
            elif isinstance(component, FileInput):
                self.check = component.check
                self.file_upload = discord.ui.FileUpload(
                    custom_id="custom_image_upload", required=component.required
                )
                self.add_item(
                    discord.ui.Label(text=component.label, component=self.file_upload)
                )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Report the typed inputs, the chosen options and the uploaded file, whose
        permanent url the runtime asks for once it has answered the submit."""
        payload: dict[str, Any] = {}
        if self.inputs or self.file_upload is None:
            payload["inputs"] = [item.value for item in self.inputs]
        if self.choices:
            payload["chosen"] = {
                key: select.values[0] if select.values else None
                for key, select in self.choices.items()
            }
        if self.file_upload is None:
            await self.dispatcher.handle(interaction, self.custom_id, payload)
            return

        checked, accepted = self._checked()
        payload.update(checked)
        report = PendingUpload(payload, accepted) if accepted is not None else payload
        await self.dispatcher.handle(interaction, self.custom_id, report)

    def _checked(self) -> tuple[dict[str, Any], Any]:
        values = self.file_upload.values if self.file_upload else []
        if not values:
            return {"url": None}, None

        attachment = values[0]
        reported = {
            "size": attachment.size,
            "width": attachment.width,
            "height": attachment.height,
            "content_type": attachment.content_type,
        }
        declared = self.check
        check = validator(declared.name) if declared else None
        context = ValidationContext(
            params=declared.params if declared else {}, upload=uploaded(reported)
        )

        if check is not None and check.check(None, context):
            return {"url": None, "upload": reported}, None

        return {"url": None, "upload": reported}, attachment


@dataclass(frozen=True)
class PendingUpload:
    """A submitted modal's report whose accepted file is sent to the dump channel
    only once the runtime has answered the submit, since Discord gives a modal three
    seconds and a large file takes longer."""

    report: dict[str, Any]
    attachment: Any

    async def resolved(self) -> dict[str, Any]:
        """The report with the file's permanent url."""
        return {**self.report, "url": await upload_attachment(self.attachment)}


async def upload_attachment(attachment: Any) -> str:
    """Re-upload an attachment to the dump channel and return its permanent url."""
    import app as app_module

    bot = cast(Any, app_module).bot
    file_bytes = await attachment.read()
    dump_channel = bot.get_channel(bot.config.ADMIN_DUMP_CHANNEL_ID)
    message = await dump_channel.send(
        file=discord.File(fp=BytesIO(file_bytes), filename=attachment.filename)
    )
    return str(message.attachments[0].url)


def modal_of(
    screen: Screen, ids: Ids, dispatcher: Dispatcher, action: str, arg: str | None
) -> FormModal:
    """The modal of a modal-flavoured screen."""
    return FormModal(screen, ids, dispatcher, action, arg)


def walk(view: Any) -> list[Any]:
    """Every item of `view`, depth first, a section's accessory after the section."""
    found: list[Any] = []

    def visit(node: Any) -> None:
        for item in getattr(node, "children", None) or []:
            found.append(item)
            visit(item)
            accessory = getattr(item, "accessory", None)

            if accessory is not None:
                found.append(accessory)

    if view is not None:
        visit(view)
    return found


def disable(view: Any) -> tuple[Any, ...]:
    """Disable every control of `view` that is enabled, and return those controls."""
    kinds = (
        discord.ui.Button,
        discord.ui.Select,
        discord.ui.ChannelSelect,
        discord.ui.RoleSelect,
        discord.ui.UserSelect,
        discord.ui.MentionableSelect,
    )
    controls = tuple(
        item for item in walk(view) if isinstance(item, kinds) and not item.disabled
    )
    for control in controls:
        control.disabled = True
    return controls


def enable(controls: Sequence[Any]) -> None:
    """Enable the controls `disable` returned."""
    for control in controls:
        control.disabled = False


def finalized_layout(view: discord.ui.LayoutView) -> discord.ui.LayoutView:
    """The same content without a control: the texts and pictures stay, buttons go."""

    def kept(child: Any) -> list[Any]:
        if isinstance(child, discord.ui.ActionRow):
            return []

        if isinstance(getattr(child, "accessory", None), discord.ui.Button):
            return list(child.children)

        if isinstance(child, discord.ui.Container):
            strip(child)
        return [child]

    def strip(parent: Any) -> None:
        children = list(parent.children)
        parent.clear_items()

        for child in children:
            for item in kept(child):
                parent.add_item(item)

    strip(view)
    return view
