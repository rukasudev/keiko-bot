"""What a step looks like, with no Discord in it.

A screen carries resolved copy and abstract components; the renderer turns it
into an embed with a view, a Components V2 container or a modal. Buttons are
declared in the order they render, with Cancel last by construction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Union

from app.core.design import ButtonStyle

if TYPE_CHECKING:
    from app.forms.form.form_yaml import Extension

Flavour = Literal["embed", "components_v2", "modal"]
SetupPlace = Literal["intro", "step", "last", "saves"]


@dataclass(frozen=True)
class Button:
    """A clickable button and the action it reports."""

    label: str
    action: str
    style: ButtonStyle = "secondary"
    emoji: str | None = None
    disabled: bool = False
    description: str = ""


@dataclass(frozen=True)
class ChoiceOption:
    """One option of a choice, with its current selection."""

    label: str
    value: str
    style: ButtonStyle = "secondary"
    selected: bool = False
    description: str = ""


@dataclass(frozen=True)
class Choice:
    """A grid of option buttons, or one block per option beside its own button, the
    chosen option's reading `chosen_label`."""

    step_key: str
    options: tuple[ChoiceOption, ...]
    button_label: str = ""
    chosen_label: str = ""
    slot: str | None = None


@dataclass(frozen=True)
class Picker:
    """A native select of channels, roles or members."""

    step_key: str
    kind: Literal["channel", "role", "user"]
    placeholder: str
    selected: tuple[str, ...] = ()
    max_values: int = 1
    slot: str | None = None
    available_only: bool = False
    warns_powerful: bool = False
    calls: bool = False
    action: str = "draft"
    required: bool = False


@dataclass(frozen=True)
class OptionSelect:
    """A select over declared options."""

    step_key: str
    placeholder: str
    options: tuple[ChoiceOption, ...]
    min_values: int = 1
    max_values: int = 1
    slot: str | None = None
    action: str = "draft"


@dataclass(frozen=True)
class Input:
    """One text input of a modal, and the line under its label."""

    label: str
    key: str | None = None
    placeholder: str | None = None
    default: str | None = None
    required: bool = True
    max_length: int = 40
    multiline: bool = False
    description: str = ""


@dataclass(frozen=True)
class TextInputs:
    """The inputs of a modal."""

    step_key: str
    inputs: tuple[Input, ...]
    slot: str | None = None


@dataclass(frozen=True)
class SelectInput:
    """A select of declared options in a modal, its saved option chosen."""

    step_key: str
    label: str
    key: str
    options: tuple[ChoiceOption, ...]
    placeholder: str | None = None
    slot: str | None = None


@dataclass(frozen=True)
class FileInput:
    """A file input of a modal, and the validator its file goes through first."""

    step_key: str
    label: str
    slot: str | None = None
    check: Extension | None = None
    required: bool = True


@dataclass(frozen=True)
class DesignCard:
    """One entry of a design gallery."""

    key: str
    label: str
    description: str
    preview_url: str | None


@dataclass(frozen=True)
class Gallery:
    """A design gallery: header, one card per design, footer."""

    step_key: str
    header: str
    designs: tuple[DesignCard, ...]
    footer: str
    select_label: str


@dataclass(frozen=True)
class CardHeader:
    """The head of a card: title, description, lines and thumbnail."""

    title: str
    description: str
    lines: tuple[str, ...] = ()
    thumbnail: str = ""


@dataclass(frozen=True)
class SectionView:
    """One rendered card section: heading, description, preview, its controls, a
    picture drawn under them (`media`), whether its one button sits beside its lines
    (`beside`), a looked-up value's picture beside them with its `about` lines, its
    button then on a row under them, and the `kind` it is drawn as: its section's
    `type`, a variant of the field or a component of the design catalog."""

    index: int
    key: str
    heading: str
    preview: tuple[str, ...]
    buttons: tuple[Button, ...]
    media: str | None = None
    description: str = ""
    controls: tuple[Picker | OptionSelect | Choice, ...] = ()
    beside: bool = False
    thumbnail: str = ""
    about: tuple[str, ...] = ()
    kind: str = ""


@dataclass(frozen=True)
class Card:
    """A Components V2 card with customizable sections."""

    step_key: str
    header: CardHeader
    sections: tuple[SectionView, ...]


@dataclass(frozen=True)
class PanelPart:
    """A field or a list of a group: its lines, the button `beside` them when it is
    not the Edit of its target, the picture it shows, a list's items below, and a
    looked-up value's picture beside its lines with its `about` lines, its button
    then on a row under them."""

    target: str
    lines: tuple[str, ...]
    beside: Button | None = None
    body: tuple[str, ...] = ()
    actions: tuple[Button, ...] = ()
    media: str = ""
    thumbnail: str = ""
    about: tuple[str, ...] = ()

    @property
    def button(self) -> str:
        """The action its button reports: its own, or the Edit of its target."""
        return self.beside.action if self.beside else f"edit:{self.target}"

    @property
    def edits(self) -> bool:
        """Whether its button is the Edit of its target."""
        return self.button == f"edit:{self.target}"


@dataclass(frozen=True)
class PanelGroup:
    """A group of panel lines and the step whose button edits them, or the `button`
    that sits beside its heading in place of that Edit; a picture under its lines
    (`media`) or a person's, small beside them (`thumbnail`); the `select` of declared
    options its setting is picked on, under its lines; `apart` draws a divider above a
    block with no heading of its own, and `joined` none above a block of lines alone
    that reads on from the row above it."""

    key: str | None
    heading: str
    lines: tuple[str, ...]
    parts: tuple[PanelPart, ...] = ()
    actions: tuple[Button, ...] = ()
    choices: tuple[ChoiceOption, ...] = ()
    choice_target: str = ""
    keys: tuple[str, ...] = ()
    media: str = ""
    button: Button | None = None
    thumbnail: str = ""
    apart: bool = False
    joined: bool = False
    select: OptionSelect | None = None


@dataclass(frozen=True)
class Panel:
    """The manager panel: header, grouped settings, info, buttons."""

    title: str
    intro: str
    groups: tuple[PanelGroup, ...]
    info: str = ""
    info_title: str = ""
    info_action: Button | None = None
    thumbnail: str = ""
    edit_label: str = ""
    remove_label: str = ""


Component = Union[
    Choice,
    Picker,
    OptionSelect,
    TextInputs,
    SelectInput,
    FileInput,
    Gallery,
    Card,
    Panel,
]


@dataclass(frozen=True)
class Field:
    """One named paragraph of an embed."""

    name: str
    value: str


@dataclass(frozen=True)
class Frame:
    """The head and foot every setup screen draws from its form: the command's title
    beside its picture, what it does, and which step of how many the screen is, which
    its footer counts and its step strip draws."""

    title: str
    description: str
    thumbnail: str
    counter: tuple[int, int] | None = None


@dataclass(frozen=True)
class Screen:
    """A whole message: copy, components and buttons, in one flavour; inside a
    `frame`, its `title` and `description` are the step's subtitle and its line, or
    the frame's own title and description when the screen `heads_frame` (the
    review); `media` is a file the message sends, drawn under the frame's
    description and its step strip (the intro's picture); a modal draws its
    `description` as a line above its inputs; `component` is the id of the design
    catalog's component that draws it."""

    title: str = ""
    description: str = ""
    footer: str = ""
    fields: tuple[Field, ...] = ()
    components: tuple[Component, ...] = ()
    buttons: tuple[Button, ...] = ()
    flavour: Flavour = "embed"
    thumbnail: str | None = None
    image: str | None = None
    color: str | None = None
    modal_title: str = ""
    keep_previous: bool = False
    layout_footer: str = ""
    frame: Frame | None = None
    heads_frame: bool = False
    media: str = ""
    component: str = ""

    @property
    def is_layout(self) -> bool:
        """True for a Components V2 message."""
        return self.flavour == "components_v2"


def cancel_last(buttons: tuple[Button, ...]) -> tuple[Button, ...]:
    """The same buttons with every `cancel` at the end, in their order."""
    others = tuple(button for button in buttons if button.action != "cancel")
    cancels = tuple(button for button in buttons if button.action == "cancel")
    return others + cancels
