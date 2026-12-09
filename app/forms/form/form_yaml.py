"""What a form YAML may declare, how it is read and how it is compiled."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import product
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, TypeVar, Union, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PrivateAttr,
    ValidationError,
    model_validator,
)

from app.constants import DiscordLimits, Emojis, FormConstants, ViewConstants
from app.core.commands import Open, command_for, commands, form_file, strict_yaml
from app.core.commands import Text as Text
from app.core.conditions import (
    Leaf,
    Override,
    Scalar,
    Scope,
    When,
    evaluate,
    leaves,
    same_value,
    winner,
)
from app.core.design import ButtonStyle, PictureName
from app.core.facts import (
    TextError,
    context_entry,
    fact_hint,
    finished_texts,
    global_catalog,
    with_context,
    written_texts,
)
from app.core.tokens import Token, TokenError, hint, tokens
from app.forms.form.responses.styles import TOKEN_FORMATTERS, stored_style
from app.forms.form.responses.transforms import NORMALIZERS, TRANSFORMS
from app.forms.form.responses.validations import VALIDATORS


class DefinitionSource(Protocol):
    """A place raw form definitions are read from."""

    def load(self, key: str) -> Mapping[str, Any]:
        """The raw definition of the form `key`."""

    def list(self) -> tuple[str, ...]:
        """Every form key the source knows."""


class DiskSource:
    """The `form.yml` of each command, found through the registry."""

    def load(self, key: str) -> Mapping[str, Any]:
        """The parsed `form.yml` of the command `key`, read as strictly as its copy."""
        path = form_file(command_for(key.lower()).key)
        if path is None:
            raise FileNotFoundError(f"the command {key!r} writes no form")
        loaded = strict_yaml(path.read_text(encoding="utf-8"), str(path)) or {}
        if not isinstance(loaded, Mapping):
            raise ValueError(f"{path} is not a mapping")
        return loaded

    def list(self) -> tuple[str, ...]:
        """Every command key whose folder writes a `form.yml`."""
        return tuple(
            sorted(item.key for item in commands() if form_file(item.key) is not None)
        )


Locale = Literal["en-us", "pt-br"]
LOCALES: tuple[Locale, ...] = ("en-us", "pt-br")

ValueFormat = Literal[
    "channel",
    "role",
    "user",
    "bullet",
    "code_block",
    "numbered",
    "code",
    "boolean",
    "customized",
    "month_day",
    "time_span",
    "words",
]
OPTION_FORMAT = "option"
TOKEN_FORMATS: tuple[str, ...] = (
    *get_args(ValueFormat),
    *TOKEN_FORMATTERS,
    OPTION_FORMAT,
)
Appearance = Literal["everywhere", "setup", "panel"]


def _open(child: str, description: str, *, role: str, required: bool = False) -> Any:
    extra: dict[str, JsonValue] = {"open": child, "role": role}
    if required:
        return Field(description=description, json_schema_extra=extra)
    return Field(default_factory=dict, description=description, json_schema_extra=extra)


def _filled(description: str, *, role: str) -> Any:
    def filled(schema: dict[str, JsonValue]) -> None:
        schema.pop("default", None)
        schema["role"] = role

    return Field(None, description=description, json_schema_extra=filled)


class Node(BaseModel):
    """Base of every definition model: frozen, strict about unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Extension(Node):
    """A registered validator, transform or normalizer and the params it takes."""

    name: str = Field(
        description="The registered name the bot runs the value through: a validator "
        "under `validation`, a transform under `transform`, a normalizer under "
        "`normalize`.",
        examples=["link_or_domain", "date", "normalize_link", "lowercase"],
        json_schema_extra={"role": "behavior"},
    )
    params: Open[str] = _open(
        "the validator's params -> an answer key or a value",
        "What the extension reads besides the typed value; the compiler asks for "
        "exactly the params its declaration names, none for a transform or a "
        "normalizer.",
        role="data",
    )


Default = TypeVar("Default", Text, Text | None)


class TextOverride(Override):
    """Texts that replace the default ones while the rule holds; the first item whose
    rule holds wins and replaces only the texts it writes."""

    title: Text | None = Field(
        None,
        description="The title shown while the rule holds.",
        json_schema_extra={"role": "copy"},
    )
    description: Text | None = Field(
        None,
        description="The description shown while the rule holds.",
        json_schema_extra={"role": "copy"},
    )

    def text(self, part: Literal["title", "description"]) -> Text | None:
        """The item's title or description, None when it replaces only the other."""
        return self.title if part == "title" else self.description


def overridden_text(
    default: Default,
    overrides: Sequence[TextOverride],
    part: Literal["title", "description"],
    scope: Scope | None,
) -> Default | Text:
    """The `part` the first override whose rule holds writes, else `default`."""
    chosen = winner(overrides, scope)
    text = chosen.text(part) if chosen is not None else None
    return default if text is None else text


class ButtonSpec(Node):
    """A button the form labels."""

    label: Text = Field(
        description="The text on the button.",
        json_schema_extra={"role": "copy"},
    )


class GroupButton(ButtonSpec):
    """The button that opens a group from the panel."""

    beside: str | None = Field(
        None,
        description="The `groups` entry whose heading the button sits beside on the "
        "panel; on the panel's last row when left out.",
        examples=["summary"],
        json_schema_extra={"role": "visual"},
    )


class Screen(Node):
    """The texts of a screen of its own: its title and the intro under it."""

    title: Text | None = Field(
        None,
        description="The screen's title; its owner's label when left out.",
        json_schema_extra={"role": "copy"},
    )
    description: Text | None = Field(
        None,
        description="The intro under the screen's title; none when left out.",
        json_schema_extra={"role": "copy"},
    )


class PanelGroupSpec(Node):
    """A heading several settings share on the panel and the review."""

    title: Text | None = Field(
        None,
        description="The heading over the group's rows.",
        json_schema_extra={"role": "copy"},
    )
    emoji: str | None = Field(
        None,
        description="The emoji before the heading.",
        json_schema_extra={"role": "visual"},
    )
    screen: Screen | None = Field(
        None,
        description="The intro of the group's own screen under `description`; the "
        "screen is titled by the group's `title`.",
        json_schema_extra={"role": "structure"},
    )
    overrides: tuple[TextOverride, ...] = Field(
        (),
        description="A heading and a screen intro that replace `title` and "
        "`screen.description` while a rule holds, for a group named after the mode "
        "in force; the first item whose rule holds wins.",
        json_schema_extra={"role": "conditions"},
    )
    opens: Literal["inline", "screen", "button"] = Field(
        "inline",
        description="Where the group's rows are edited: listed on the panel, on a "
        "screen of their own behind one Edit, or on that screen opened from a button "
        "on the panel's last row, for settings that stay out of a list's way.",
        json_schema_extra={"role": "visual"},
    )
    button: GroupButton | None = Field(
        None,
        description="The button that opens the group, with `opens: button`.",
        json_schema_extra={"role": "structure"},
    )
    collapsed: bool = Field(
        False,
        description="With `opens: screen`, draws a list of the group on the panel as "
        "its title and its counter beside the group's Edit, its items, Add and "
        "Remove only on the group's screen.",
        json_schema_extra={"role": "visual"},
    )
    order: int = Field(
        0,
        description="Where the heading sorts among the panel's headings, lowest first.",
        json_schema_extra={"role": "visual"},
    )
    plain_lines: bool = Field(
        False,
        description="Draws the rows under the heading with no emoji each, a value "
        "beside its label, so the heading's own emoji leads the block (a summary of "
        "counts over a list).",
        json_schema_extra={"role": "visual"},
    )

    @model_validator(mode="after")
    def _screen_and_button(self) -> PanelGroupSpec:
        if self.screen is not None and self.screen.title is not None:
            raise ValueError("a group's screen is titled by the group's title")
        if (self.opens == "button") != (self.button is not None):
            raise ValueError("a group opened from a button labels it, and only then")
        if self.collapsed and self.opens != "screen":
            raise ValueError("a collapsed group opens a screen of its own")
        return self

    def opens_own_screen(self) -> bool:
        """True when the group's rows open on a screen of their own."""
        return self.opens != "inline"

    def screen_description(self) -> Text | None:
        """The intro of the group's own screen, None for none."""
        return self.screen.description if self.screen else None


class Option(Node):
    """One choice of a single-choice step or a card section."""

    label: Text = Field(
        description="The text of the choice's button or select row.",
        json_schema_extra={"role": "copy"},
    )
    value: Scalar = Field(
        description="The value stored when the choice is picked, typed as written (a "
        "number stays a number); rules compare with it.",
        json_schema_extra={"role": "data"},
    )
    style: ButtonStyle | None = Field(
        None,
        description="The colour of the choice's button on a single choice step, "
        "grey when left out; a select's option has no button.",
        json_schema_extra={"role": "visual"},
    )
    description: Text | None = Field(
        None,
        description="A line under the choice on its select, or beside it as a block "
        "option on a single choice step, for choices such as modes that need a "
        "sentence each.",
        json_schema_extra={"role": "copy"},
    )

    def needs_premium(self) -> bool:
        """Whether only a server with Keiko Premium picks this choice."""
        return False


class CardOption(Option):
    """One choice of a card's value select, which a server may need Keiko Premium to
    pick."""

    premium: bool = Field(
        False,
        description="A choice only a server with Keiko Premium picks: its select shows "
        "the premium mark beside its label, and picking it without Premium is refused "
        "where it is picked, the select back to the value it had and the reason told "
        "once beside the card.",
        json_schema_extra={"role": "behavior"},
    )

    def needs_premium(self) -> bool:
        """Whether only a server with Keiko Premium picks this choice."""
        return self.premium


class Design(Node):
    """One entry of a design gallery."""

    value: str = Field(
        description="The design id the bot stores and draws a preview of.",
        examples=["server_blur"],
        json_schema_extra={"role": "identity"},
    )
    label: Text = Field(
        description="The design's name on the gallery and summaries.",
        json_schema_extra={"role": "copy"},
    )
    description: Text = Field(
        description="What the design looks like, on the gallery.",
        json_schema_extra={"role": "copy"},
    )


class TextField(Node):
    """One input of a `modal_input` section's modal."""

    key: str | None = Field(
        None,
        description="The state key the input writes; inputs without one are joined "
        "with `;` into the section's `keys.value`.",
        json_schema_extra={"role": "data"},
    )
    label: Text = Field(
        description="The input's label on the modal.",
        json_schema_extra={"role": "copy"},
    )
    placeholder: Text | None = Field(
        None,
        description="The grey hint inside the empty input.",
        json_schema_extra={"role": "copy"},
    )
    description: Text | None = Field(
        None,
        description="The line under the input's label in the modal: what it "
        "accepts, such as the variables a message fills.",
        json_schema_extra={"role": "copy"},
    )
    max_length: int = Field(
        40,
        description="The most characters the input accepts.",
        json_schema_extra={"role": "behavior"},
    )
    required: bool = Field(
        True,
        description="Refuses the modal while it is empty.",
        json_schema_extra={"role": "behavior"},
    )
    multiline: bool = Field(
        False,
        description="Draws a paragraph input instead of a one-line one.",
        json_schema_extra={"role": "visual"},
    )
    normalize: Extension | None = Field(
        None,
        description="The registered normalizer the typed value goes through before it "
        "is checked and kept.",
        json_schema_extra={"role": "behavior"},
    )


class Select(Node):
    """One native select of a selects section."""

    type: Literal["channels", "roles", "assignable_roles"] = Field(
        description="What the select picks: channels, roles, or only the roles Keiko "
        "can assign (`assignable_roles`, which drops a picked role Keiko cannot give "
        "and names it on a warning beside the card).",
        json_schema_extra={"role": "identity"},
    )
    key: str = Field(
        description="The state key the picked ids are written to: one id as itself, "
        "several as a list, none as an empty list.",
        json_schema_extra={"role": "data"},
    )
    emoji: str | None = Field(
        None,
        description="Leads the select's line on the card, the section's emoji when "
        "left out.",
        json_schema_extra={"role": "visual"},
    )
    label: Text = Field(
        description="The name of the picked values on summaries.",
        json_schema_extra={"role": "copy"},
    )
    placeholder: Text = Field(
        description="The grey hint inside the empty select.",
        json_schema_extra={"role": "copy"},
    )
    max: int = Field(
        DiscordLimits.SELECT_VALUES,
        ge=1,
        le=DiscordLimits.SELECT_VALUES,
        description="The most channels or roles the select takes at once, from 1 to "
        "Discord's 25.",
        examples=[10],
        json_schema_extra={"role": "behavior"},
    )
    powerful_roles_warning: Text | None = Field(
        None,
        description="Keeps a picked role that can moderate the server (Administrator, "
        "Manage Server, Manage Roles or Ban Members) and tells the admin this text, "
        "with `$roles`; only on `assignable_roles`.",
        json_schema_extra={"role": "copy"},
    )
    calls: bool = Field(
        False,
        description="Offers the server's calls too, beside its text channels; only on "
        "`channels`.",
        examples=[True],
        json_schema_extra={"role": "behavior"},
    )

    @model_validator(mode="after")
    def _warns_only_on_roles_keiko_gives(self) -> Select:
        if self.powerful_roles_warning is not None and self.type != "assignable_roles":
            raise ValueError(
                "`powerful_roles_warning` is read only on a select of `type: "
                f"assignable_roles`, not `{self.type}`"
            )
        if self.calls and self.type != "channels":
            raise ValueError(
                "`calls` is read only on a select of `type: channels`, not "
                f"`{self.type}`"
            )
        return self

    def value_style(self) -> str:
        """How summaries format the picked ids: as channels or as roles."""
        return "channel" if self.type == "channels" else "role"


class ReviewLine(Node):
    """A line of the review read from an answer the document never keeps."""

    emoji: str = Field(
        "",
        description="Leads the line.",
        json_schema_extra={"role": "visual"},
    )
    label: Text = Field(
        description="The line's label.",
        json_schema_extra={"role": "copy"},
    )
    answer: str = Field(
        description="The answer the line shows; the line is left out while it "
        "is empty.",
        json_schema_extra={"role": "data"},
    )


class CardField(Node):
    """A persisted key of a card and how summaries show it."""

    key: str = Field(
        description="A key the card's Done saves; a state key no field names stays "
        "in the draft.",
        json_schema_extra={"role": "data"},
    )
    label: Text | None = Field(
        None,
        description="The key's name on summaries, the panel and the intro; the label "
        "of the section, select or input that owns the key when left out.",
        json_schema_extra={"role": "copy"},
    )
    emoji: str | None = Field(
        None,
        description="The emoji of the key's line when no section owns the key, for a "
        "value a transform writes.",
        json_schema_extra={"role": "visual"},
    )
    format: ValueFormat | None = Field(
        None,
        description="How summaries format the value; the format of the section or "
        "select that owns the key when left out.",
        json_schema_extra={"role": "visual"},
    )
    hidden: bool = Field(
        False,
        description="Keeps the key off the review, the panel and the intro, for "
        "bookkeeping keys such as a mode or an image url.",
        json_schema_extra={"role": "conditions"},
    )
    button: ButtonSpec | None = Field(
        None,
        description="The Edit beside the key's row, for a row whose Edit only adds; "
        "Edit when left out.",
        json_schema_extra={"role": "structure"},
    )
    group: str | None = Field(
        None,
        description="The `groups` entry whose heading lists the key's row with an "
        "Edit of its own, for a key that belongs with another step's rows.",
        json_schema_extra={"role": "structure"},
    )


class PreviewAnswer(Node):
    """A preview token filled with an answer."""

    answer: str = Field(
        description="The answer whose value replaces the token.",
        json_schema_extra={"role": "data"},
    )
    format: ValueFormat | None = Field(
        None,
        description="How the value is formatted before it replaces it.",
        json_schema_extra={"role": "visual"},
    )

    def value_style(self) -> str | None:
        """The style of the declared format of the answer."""
        return stored_style(self.format)


class PreviewContext(Node):
    """A preview token filled with a value of the interaction."""

    context: Literal["server_name"] = Field(
        description="The interaction value that replaces the token: the server's name.",
        json_schema_extra={"role": "data"},
    )


PreviewToken = Union[PreviewAnswer, PreviewContext]


class SectionKeys(Node):
    """The state keys a card section owns."""

    value: str | None = Field(
        None,
        description="The key the section's value is written to.",
        json_schema_extra={"role": "data"},
    )
    mode: str | None = Field(
        None,
        description="The key holding `default` or `custom` for a section that keeps "
        "a default until it is customized.",
        json_schema_extra={"role": "data"},
    )
    title: str | None = Field(
        None,
        description="The key a `title_content` section writes its title to.",
        json_schema_extra={"role": "data"},
    )
    description: str | None = Field(
        None,
        description="The key a `title_content` section writes its body to.",
        json_schema_extra={"role": "data"},
    )
    image: str | None = Field(
        None,
        description="The key a `file_upload` section, or a `modal_input` whose modal "
        "takes an image, writes the image url to.",
        json_schema_extra={"role": "data"},
    )

    def written(self) -> tuple[str, ...]:
        """Every key the section writes, in declaration order."""
        return tuple(
            key
            for key in (self.value, self.mode, self.title, self.description, self.image)
            if key
        )


class ResetRule(Node):
    """A dependent key a change clears when the validator rejects it with the change."""

    key: str = Field(
        description="The state key the change clears.",
        json_schema_extra={"role": "data"},
    )
    validation: Extension = Field(
        description="The validator that checks the dependent key against the "
        "new value.",
        json_schema_extra={"role": "behavior"},
    )


class ModalSpec(Node):
    """The modal a section opens."""

    title: Text = Field(
        description="The modal's title, after the section's emoji.",
        json_schema_extra={"role": "copy"},
    )


class TitleContentLabels(Node):
    """The labels of a `title_content` modal's two inputs."""

    title: Text | None = Field(
        None,
        description="The label of the title input.",
        json_schema_extra={"role": "copy"},
    )
    description: Text | None = Field(
        None,
        description="The label of the body input.",
        json_schema_extra={"role": "copy"},
    )


class TitleContentModal(ModalSpec):
    """The modal a `title_content` section opens: a title input and a body input."""

    labels: TitleContentLabels = Field(
        default_factory=TitleContentLabels,
        description="The labels of the title and the body inputs.",
        json_schema_extra={"role": "structure"},
    )
    normalize: Extension | None = Field(
        None,
        description="Runs a registered normalizer over the title and the body as "
        "they are saved.",
        json_schema_extra={"role": "behavior"},
    )


class ModalUpload(Node):
    """An optional image a `modal_input` section's modal takes under its inputs."""

    validation: Extension = Field(
        description="Runs a registered validator over the uploaded file's size, "
        "pixels and type before Keiko keeps it, and refuses the file it rejects, "
        "which is never uploaded.",
        examples=[{"name": "image"}],
        json_schema_extra={"role": "behavior"},
    )


class ModalSelect(Node):
    """A select of declared options a `modal_input` section's modal draws above its
    inputs."""

    key: str = Field(
        description="The state key the chosen option's value is written to.",
        json_schema_extra={"role": "data"},
    )
    label: Text = Field(
        description="The select's label on the modal.",
        json_schema_extra={"role": "copy"},
    )
    placeholder: Text | None = Field(
        None,
        description="The grey hint inside the select while nothing is chosen.",
        json_schema_extra={"role": "copy"},
    )
    options: tuple[Option, ...] = Field(
        min_length=1,
        max_length=DiscordLimits.SELECT_OPTIONS,
        description="The choices of the select, the saved one chosen when it opens.",
        json_schema_extra={"role": "structure"},
    )


class InputsModal(ModalSpec):
    """The modal a `modal_input` section opens: its inputs and their check."""

    validation: Extension | None = Field(
        None,
        description="Runs a registered validator on submit, with any lookup it needs.",
        json_schema_extra={"role": "behavior"},
    )
    inputs: tuple[TextField, ...] = Field(
        (),
        description="The modal's inputs, which with its select and its image fit "
        "Discord's five components, each label 45 characters at most and each "
        "description 100.",
        json_schema_extra={"role": "structure"},
    )
    select: ModalSelect | None = Field(
        None,
        description="A select of declared options above the inputs, which the "
        "submit must answer, its value written to its own key (the unit of a time, "
        "chosen before its number is typed).",
        json_schema_extra={"role": "structure"},
    )
    upload: ModalUpload | None = Field(
        None,
        description="An optional image under the inputs, its url written to the "
        "section's `keys.image`; a submit with no file keeps the saved image.",
        json_schema_extra={"role": "structure"},
    )

    def components(self) -> int:
        """How many components the modal draws: its inputs, its select, its image."""
        return len(self.inputs) + (self.select is not None) + (self.upload is not None)


class About(Node):
    """The lines a pictured value reads beside its picture: the answer that holds the
    page the account lives on, drawn as a link over a line asking to check the
    picture."""

    link: str = Field(
        description="The state key or lookup answer that holds the account's page, "
        "drawn as a link under the value, over a line that asks to check the picture.",
        json_schema_extra={"role": "data"},
    )

    def keys(self) -> tuple[str, ...]:
        """The answer keys the lines read."""
        return (self.link,)


class SectionBase(Node):
    """What every card section declares."""

    type: str = Field(
        description="The section type, which decides how it draws and what it edits."
    )
    key: str = Field(
        description="The section's id, unique in its card, named by groups and edits.",
        json_schema_extra={"role": "identity"},
    )
    emoji: str = Field(
        description="Leads the section's heading and lines.",
        json_schema_extra={"role": "visual"},
    )
    label: Text = Field(
        description="The section's heading on the card.",
        json_schema_extra={"role": "copy"},
    )
    description: Text | None = Field(
        None,
        description="Lines under the heading while the card is edited, their "
        "`${answer...}` and `${context...}` tokens filled, for what the admin needs "
        "while editing that part (the variables a message takes).",
        json_schema_extra={"role": "copy"},
    )
    keys: SectionKeys = Field(
        default_factory=SectionKeys,
        description="The state keys the section writes.",
        json_schema_extra={"role": "data"},
    )
    image: str = Field(
        "",
        description="The state key or lookup answer that holds the picture of the "
        "section's value (the account a lookup found): drawn beside the value and its "
        "`about` lines, the section's button on a row under them; while the picture "
        "is unknown the button sits beside the value and no picture shows.",
        json_schema_extra={"role": "visual"},
    )
    about: About | None = Field(
        None,
        description="The link a pictured value reads beside its picture, over a line "
        "that asks to check the picture; only with `image`.",
        json_schema_extra={"role": "visual"},
    )
    when: When | None = Field(
        None,
        description="Shows the section only while the rule over the card's state "
        "holds; a hidden section is never required and reads no line on the review "
        "or the panel.",
        json_schema_extra={"role": "conditions"},
    )
    appears_in: Appearance = Field(
        "everywhere",
        description="Where the card draws the section: always, only while nothing is "
        "saved (`setup`, for what a first setup offers once), or only once something "
        "is (`panel`).",
        json_schema_extra={"role": "conditions"},
    )

    def choices(self) -> tuple[Option, ...]:
        """The values the admin picks among, none for a section without a list."""
        return ()

    def holds_several(self) -> bool:
        """True when the section keeps several of its choices at once."""
        return False

    def picks_one_option(self) -> bool:
        """True when the section keeps one of its declared choices, picked on a
        select."""
        return bool(self.choices()) and not self.holds_several()

    def adds_to(self) -> str:
        """The list the section adds an item to, none for most sections."""
        return ""

    def opened_modal(self) -> ModalSpec | None:
        """The modal the section opens, None for one that opens none."""
        return None

    def inputs(self) -> tuple[TextField, ...]:
        """The inputs of the section's modal, none for most sections."""
        return ()

    def modal_select(self) -> ModalSelect | None:
        """The select of the section's modal, None for most sections."""
        return None

    def modal_components(self) -> int:
        """How many components the section's modal draws."""
        return len(self.inputs())

    def checked_by(self) -> Extension | None:
        """The validator a submitted modal of the section runs, None mostly."""
        return None

    def uploads(self) -> bool:
        """True when the section's modal uploads a file."""
        return False

    def checked_uploads(self) -> tuple[Extension, ...]:
        """The validators of an image a modal of text inputs also takes."""
        return ()

    def normalizers(self) -> tuple[Extension | None, ...]:
        """The normalizer of each text the section's modal types, in its order."""
        return ()

    def validators(self) -> tuple[Extension, ...]:
        """Every validator the section names."""
        checked = self.checked_by()
        return (checked,) if checked else ()

    def offered_designs(self) -> tuple[Design, ...]:
        """The designs a gallery offers, none for any other section."""
        return ()

    def drawn_over(self) -> str:
        """The answer the design previews are drawn over, when the section says."""
        return ""

    def painted(self) -> tuple[str, ...]:
        """The answers the design previews paint, none for any other section."""
        return ()

    def looked_up(self) -> Mapping[str, str]:
        """The values of the section's lookup it keeps as answers."""
        return {}

    def picks(self) -> tuple[Select, ...]:
        """The native selects the section's picker holds, none for most sections."""
        return ()

    def texts_for(self) -> str:
        """The state key whose values each get a text of the section, none for most
        sections."""
        return ""

    def blanks(self) -> tuple[str, ...]:
        """What each value with no text of the section wears, by its place; none for
        most sections."""
        return ()

    def controls_drawn(self) -> int:
        """How many components the section's controls take on its card."""
        return 1 + (2 if self.keys.mode else 1)

    def pictured(self) -> bool:
        """True when the section can draw a picture under its value."""
        return bool(self.image or self.keys.image or self.offered_designs())

    def picks_members(self) -> bool:
        """True when the section's value is a member picked on a member select."""
        return False

    def holds(self) -> tuple[str, ...]:
        """The keys of the card's sections it draws on its own screen, none mostly."""
        return ()

    def panel_group(self) -> str | None:
        """The `groups` entry the review and the panel list the sections it holds
        under, None for a section that holds none."""
        return None

    def collapsed_on_card(self) -> bool:
        """True when the card draws only the line of each section the group holds."""
        return False

    def value_style(self) -> str | None:
        """The style the section's value reads and is saved in, None for as it is."""
        return None

    def pressed_label(self) -> Text | None:
        """The label of the button that opens the section, None for the default."""
        return None

    def select_placeholder(self) -> Text | None:
        """The hint of the section's select on the card, None for the default."""
        return None

    def own_screen_title(self) -> Text | None:
        """The title of the section's own screen, None for its label."""
        return None

    def own_screen_description(self) -> Text | None:
        """The intro of the section's own screen, None for none."""
        return None

    def keeps_a_default(self) -> bool:
        """True when the section shows a value of its own while nothing is seeded, so
        it is never empty."""
        return False

    def screen_components(self) -> int:
        """How many components a screen of the section's own entries takes, none for
        a section without one."""
        return 0

    def one_entry(self) -> bool:
        """True when the section's entries are one, typed in its modal straight from
        its button, with no screen of their own."""
        return False

    def modes(self) -> tuple[str, ...]:
        """The choices of the section's mode select, none for a section without one."""
        return ()

    def typed_at_once(self) -> tuple[TextField, ...]:
        """The keyed inputs one modal of the section types together, whose lines the
        review and the panel read as the card does; none for most sections."""
        return ()

    def typed_on_one_line(self) -> tuple[str, ...]:
        """The keys a modal of one input of one line types, which the review and the
        panel read quoted under their label as the card does; none for most
        sections."""
        return ()

    def written_keys(self) -> tuple[str, ...]:
        """Every key the section writes, in the order its rows read."""
        return self.keys.written()

    def drawn(self, saved: bool) -> bool:
        """True when the section belongs on a card whose answers are `saved` or not."""
        if self.appears_in == "setup":
            return not saved
        if self.appears_in == "panel":
            return saved
        return True


class PressedSection(SectionBase):
    """A section drawn with a button that opens what it edits."""

    button: ButtonSpec | None = Field(
        None,
        description="The button that opens the section, Edit when left out.",
        json_schema_extra={"role": "structure"},
    )

    def pressed_label(self) -> Text | None:
        """The declared button label."""
        return self.button.label if self.button else None


class ScreenSection(SectionBase):
    """A section with a screen of its own: its picker or the sections it groups."""

    screen: Screen | None = Field(
        None,
        description="The title and the intro of the section's own screen; its label "
        "and no intro when left out.",
        json_schema_extra={"role": "structure"},
    )

    def own_screen_title(self) -> Text | None:
        """The declared title of the section's own screen."""
        return self.screen.title if self.screen else None

    def own_screen_description(self) -> Text | None:
        """The declared intro of the section's own screen."""
        return self.screen.description if self.screen else None


class PlaceheldSection(SectionBase):
    """A section drawn as a select of its choices on the card."""

    placeholder: Text | None = Field(
        None,
        description="The grey hint of the section's select on the card; when left "
        "out, the title of the section's own screen, or its label where it has none.",
        json_schema_extra={"role": "copy"},
    )

    def select_placeholder(self) -> Text | None:
        """The declared hint of the section's select."""
        return self.placeholder


class TitleContentSection(PressedSection):
    """A title plus a body, default or custom."""

    type: Literal["title_content"] = Field(
        description="Draws a title and a body the admin keeps default or customizes.",
        json_schema_extra={"role": "identity"},
    )
    modal: TitleContentModal = Field(
        description="The modal the title and body are typed in.",
        json_schema_extra={"role": "structure"},
    )
    default: str = Field(
        description="The copy block whose `title` and `description` the section shows, "
        "and its modal starts from, until the admin customizes them: the text the "
        "command posts while nobody did.",
        examples=["<command>.ui.announcement.defaults"],
        json_schema_extra={"role": "copy"},
    )

    def opened_modal(self) -> TitleContentModal:
        """The modal that types the title and the body."""
        return self.modal

    def normalizers(self) -> tuple[Extension | None, ...]:
        """The modal's normalizer, over the title and over the body."""
        return (self.modal.normalize, self.modal.normalize)

    def keeps_a_default(self) -> bool:
        """The default title and body show until they are customized."""
        return True


class FileUploadSection(PressedSection):
    """An image, default or uploaded."""

    type: Literal["file_upload"] = Field(
        description="Draws an image the admin keeps default (while `keys.mode` says "
        "so) or uploads; with no `mode` it holds only the uploaded image, set once "
        "there is one.",
        json_schema_extra={"role": "identity"},
    )
    modal: ModalSpec = Field(
        description="The modal the image is uploaded on.",
        json_schema_extra={"role": "structure"},
    )
    validation: Extension | None = Field(
        None,
        description="Runs a registered validator over the uploaded file's size, "
        "pixels and type before Keiko keeps it, and refuses the file it rejects, "
        "which is never uploaded.",
        examples=[{"name": "image"}],
        json_schema_extra={"role": "behavior"},
    )

    def opened_modal(self) -> ModalSpec:
        """The modal that uploads the image."""
        return self.modal

    def checked_by(self) -> Extension | None:
        """The validator the uploaded file goes through."""
        return self.validation

    def uploads(self) -> bool:
        """An image section uploads its file."""
        return True

    def keeps_a_default(self) -> bool:
        """True when a `mode` keeps the default image until one is uploaded."""
        return bool(self.keys.mode)


class ChannelSelectSection(ScreenSection):
    """One channel chosen on a native select."""

    type: Literal["channel_select"] = Field(
        description="Draws one channel picked on a native select.",
        json_schema_extra={"role": "identity"},
    )

    def controls_drawn(self) -> int:
        """The channel select and its row."""
        return 2

    def value_style(self) -> str:
        """A channel reads as its mention."""
        return "channel"


class UserSelectSection(SectionBase):
    """One member chosen on a native member select, the member's picture under it."""

    type: Literal["user_select"] = Field(
        description="Draws one member picked on a native member select.",
        json_schema_extra={"role": "identity"},
    )
    avatar: bool = Field(
        False,
        description="Marks the picked member as pictured, for an item that is about a "
        "member: their avatar is found before the screen is drawn; a step draws no "
        "picture above the member select.",
        json_schema_extra={"role": "visual"},
    )

    def controls_drawn(self) -> int:
        """The member select and its row."""
        return 2

    def pictured(self) -> bool:
        """True when the section draws the chosen member's picture."""
        return self.avatar or bool(self.image)

    def picks_members(self) -> bool:
        """The value is a member."""
        return True

    def value_style(self) -> str:
        """A member reads as their mention."""
        return "user"


class ValueSelectSection(PlaceheldSection):
    """One value chosen on a select of declared options."""

    type: Literal["value_select"] = Field(
        description="Draws one value picked on a select of the declared options.",
        json_schema_extra={"role": "identity"},
    )
    options: tuple[CardOption, ...] = Field(
        description="The values to pick among.",
        json_schema_extra={"role": "structure"},
    )
    dependents: tuple[ResetRule, ...] = Field(
        (),
        description="Keys a change clears when their check fails with the new value, "
        "such as a day the new month does not have.",
        json_schema_extra={"role": "behavior"},
    )

    def choices(self) -> tuple[Option, ...]:
        """The declared options."""
        return self.options

    def validators(self) -> tuple[Extension, ...]:
        """The validators that decide which dependent keys a change clears."""
        return tuple(rule.validation for rule in self.dependents)

    def controls_drawn(self) -> int:
        """The options select and its row."""
        return 2


class ModalInputSection(PressedSection):
    """One text typed into a modal."""

    type: Literal["modal_input"] = Field(
        description="Draws a text the admin types into a modal.",
        json_schema_extra={"role": "identity"},
    )
    format: ValueFormat | None = Field(
        None,
        description="How the typed value reads on the card and on summaries, as it "
        "was typed when left out.",
        json_schema_extra={"role": "visual"},
    )
    modal: InputsModal = Field(
        description="The modal the value is typed in.",
        json_schema_extra={"role": "structure"},
    )
    lookup_answers: Open[str] = _open(
        "hidden answer keys -> service.field of the lookup",
        "Keeps values the modal's lookup found as answers a later line or picture "
        "reads, never listed and never saved.",
        role="data",
    )

    @model_validator(mode="after")
    def _uploads_into_an_image_key(self) -> ModalInputSection:
        if self.modal.upload is not None and not self.keys.image:
            raise ValueError("a modal that takes an image writes it to `keys.image`")
        return self

    def opened_modal(self) -> InputsModal:
        """The modal its inputs are typed in."""
        return self.modal

    def checked_uploads(self) -> tuple[Extension, ...]:
        """The validator of the image the modal takes, when it takes one."""
        upload = self.modal.upload
        return (upload.validation,) if upload else ()

    def typed_at_once(self) -> tuple[TextField, ...]:
        """The keyed inputs of a modal of several inputs."""
        inputs = self.modal.inputs
        return tuple(field for field in inputs if field.key) if len(inputs) > 1 else ()

    def typed_on_one_line(self) -> tuple[str, ...]:
        """The key of a modal of one input of one line and nothing else, when the
        section declares no format of its own."""
        modal = self.modal
        if self.format or modal.components() != 1 or modal.inputs[0].multiline:
            return ()

        return (modal.inputs[0].key or self.keys.value or "",)

    def inputs(self) -> tuple[TextField, ...]:
        """The modal's inputs."""
        return self.modal.inputs

    def modal_select(self) -> ModalSelect | None:
        """The select under the modal's inputs, when it declares one."""
        return self.modal.select

    def modal_components(self) -> int:
        """The modal's inputs, its select and its image."""
        return self.modal.components()

    def checked_by(self) -> Extension | None:
        """The validator the modal runs on submit."""
        return self.modal.validation

    def normalizers(self) -> tuple[Extension | None, ...]:
        """The normalizer each input of the modal declares."""
        return tuple(field.normalize for field in self.modal.inputs)

    def looked_up(self) -> Mapping[str, str]:
        """The lookup values kept as answers, by answer key."""
        return self.lookup_answers

    def value_style(self) -> str | None:
        """The style of the declared format of the typed value."""
        return stored_style(self.format)


class MultiSelectSection(PlaceheldSection, ScreenSection):
    """Several values chosen on a select of declared options."""

    type: Literal["multi_select"] = Field(
        description="Draws several values picked on a select of the declared options.",
        json_schema_extra={"role": "identity"},
    )
    options: tuple[Option, ...] = Field(
        description="The values to pick among.",
        json_schema_extra={"role": "structure"},
    )
    format: Literal["bullet", "code"] = Field(
        "bullet",
        description="How each picked value reads on the review and the panel, one "
        "bullet each: as it is, or in code like a link the admin typed; the card "
        "quotes the picked options' labels on one line.",
        json_schema_extra={"role": "visual"},
    )

    def choices(self) -> tuple[Option, ...]:
        """The declared options."""
        return self.options

    def holds_several(self) -> bool:
        """A multi-select keeps several options."""
        return True

    def controls_drawn(self) -> int:
        """The options select and its row."""
        return 2

    def value_style(self) -> str:
        """Several values read as a bulleted list, each in code when declared."""
        return self.format


class SelectsSection(ScreenSection):
    """Channels or roles picked on native selects, every select on one screen."""

    type: Literal["selects"] = Field(
        description="Draws channels or roles picked on native selects on one screen.",
        json_schema_extra={"role": "identity"},
    )
    selects: tuple[Select, ...] = Field(
        min_length=1,
        description="The native selects, each writing its own key.",
        json_schema_extra={"role": "structure"},
    )

    def picks(self) -> tuple[Select, ...]:
        """The declared selects, each writing its own key."""
        return self.selects

    def controls_drawn(self) -> int:
        """Each select and its row."""
        return 2 * len(self.selects)


class ListSection(SectionBase):
    """A list of the form drawn on the card: its items, Add and Remove."""

    type: Literal["list"] = Field(
        description="Draws a list of the form on the card, with Add and Remove.",
        json_schema_extra={"role": "identity"},
    )
    list: str = Field(
        description="The list step whose items the card draws, adds and removes, for "
        "a list that belongs on the card of its settings; the setup never walks that "
        "list on its own, and the review and the panel draw it as its own block.",
        json_schema_extra={"role": "structure"},
    )

    def adds_to(self) -> str:
        """The list step the section's Add opens an item of."""
        return self.list

    def controls_drawn(self) -> int:
        """Add and Remove and their row."""
        return 3


class GroupSection(PressedSection, ScreenSection):
    """Other sections of the card, drawn on a screen of their own behind a button."""

    type: Literal["group"] = Field(
        description="Draws a button that opens other sections on a screen of "
        "their own, where every pick is a draft the card's Done saves.",
        json_schema_extra={"role": "identity"},
    )
    sections: tuple[str, ...] = Field(
        min_length=1,
        description="The keys of the sections the group's screen draws instead of the "
        "card, no group among them.",
        json_schema_extra={"role": "structure"},
    )
    collapsed: bool = Field(
        False,
        description="Draws on the card only one line per section it holds, a list "
        "by its items' names one per line, beside its button: no heading and no "
        "description.",
        json_schema_extra={"role": "visual"},
    )
    group: str | None = Field(
        None,
        description="The `groups` entry the review and the panel list the sections "
        "it holds under while the group is shown, so they read in the heading the "
        "card draws them in; left out, they stay with the card's other rows.",
        examples=["exceptions"],
        json_schema_extra={"role": "structure"},
    )

    def holds(self) -> tuple[str, ...]:
        """The keys of the sections its screen draws."""
        return self.sections

    def panel_group(self) -> str | None:
        """The `groups` entry the review and the panel list its sections under."""
        return self.group

    def collapsed_on_card(self) -> bool:
        """True when the card draws only the line of each section the group holds."""
        return self.collapsed


class DesignSection(PlaceheldSection):
    """One design chosen on a gallery of previews."""

    type: Literal["design_select"] = Field(
        description="Draws a design picked on a select of the designs, the chosen "
        "design's preview under its line, and the gallery of every design only on a "
        "part edit.",
        json_schema_extra={"role": "identity"},
    )
    options: tuple[Design, ...] = Field(
        description="The designs to pick among, with their previews.",
        json_schema_extra={"role": "structure"},
    )
    background: str = Field(
        "",
        description="The answer the design previews are drawn over; the previews are "
        "drawn again when it changes.",
        json_schema_extra={"role": "behavior"},
    )
    paints: tuple[str, ...] = Field(
        (),
        description="The answers the design previews paint on the picture, such as "
        "its title; the previews are drawn again when one changes.",
        json_schema_extra={"role": "behavior"},
    )

    def choices(self) -> tuple[Option, ...]:
        """The designs as options, labelled by their names."""
        return tuple(
            Option(
                label=design.label, value=design.value, description=design.description
            )
            for design in self.options
        )

    def controls_drawn(self) -> int:
        """The designs select and its row."""
        return 2

    def offered_designs(self) -> tuple[Design, ...]:
        """The declared designs."""
        return self.options

    def drawn_over(self) -> str:
        """The answer the previews are drawn over."""
        return self.background

    def painted(self) -> tuple[str, ...]:
        """The answers the previews paint on the picture."""
        return self.paints


class MessagePart(TextField):
    """A text a message carries besides its body (its title, its footer): its key,
    Keiko's default and the input it is typed in."""

    key: str = Field(
        description="The state key the text is written to.",
        json_schema_extra={"role": "data"},
    )
    default: str = Field(
        description="The copy text Keiko posts while the admin keeps the default.",
        examples=["<command>.ui.announcement.defaults.title"],
        json_schema_extra={"role": "copy"},
    )
    modal: ModalSpec = Field(
        description="The modal the text is typed in, titled for that text.",
        json_schema_extra={"role": "structure"},
    )


class MessagesModal(ModalSpec):
    """The modal a `messages` section opens for one message: its one input."""

    input: TextField = Field(
        description="The input one message is typed in, the message itself while it "
        "is edited.",
        json_schema_extra={"role": "structure"},
    )

    @model_validator(mode="after")
    def _writes_the_messages(self) -> MessagesModal:
        if self.input.key is not None:
            raise ValueError("a message's input writes the messages, never a key")
        return self


class MessagesSection(PressedSection, ScreenSection):
    """Keiko's default message or the admin's own, a few, picked at random."""

    type: Literal["messages"] = Field(
        description="Draws Keiko's default message or the admin's own, picked on a "
        "select, and the button that opens the admin's messages on a screen of their "
        "own, each typed in a modal.",
        json_schema_extra={"role": "identity"},
    )
    default: str = Field(
        description="The copy text Keiko posts while the admin keeps the default, "
        "and the first message of a customization.",
        examples=["<command>.ui.announcement.message"],
        json_schema_extra={"role": "copy"},
    )
    max: int = Field(
        ge=1,
        description="The most messages the admin writes; Add is off once they are "
        "all written. At one, with no title or footer, the message reads quoted like "
        "any typed text and its button opens its modal at once, with no screen.",
        json_schema_extra={"role": "behavior"},
    )
    offers_none: bool = Field(
        False,
        description="Adds a third choice to the select, Nenhuma, under which Keiko "
        "sends no message: the card draws no message and no button, and the review "
        "and the panel read Nenhuma.",
        json_schema_extra={"role": "behavior"},
    )
    modal: MessagesModal = Field(
        description="The modal one message is typed in, from its Edit or from Add.",
        json_schema_extra={"role": "structure"},
    )
    title: MessagePart | None = Field(
        None,
        description="The title the messages share, drawn above them and edited on "
        "their screen.",
        json_schema_extra={"role": "structure"},
    )
    footer: MessagePart | None = Field(
        None,
        description="The footer the messages share, drawn under them and edited on "
        "their screen.",
        json_schema_extra={"role": "structure"},
    )

    @model_validator(mode="after")
    def _keeps_its_messages_and_its_mode(self) -> MessagesSection:
        if not self.keys.value or not self.keys.mode:
            raise ValueError("a messages section writes `keys.value` and `keys.mode`")
        return self

    def parts(self) -> tuple[tuple[str, MessagePart], ...]:
        """The texts the messages carry besides their bodies, by name, in order."""
        named = (("title", self.title), ("footer", self.footer))
        return tuple((name, part) for name, part in named if part is not None)

    def modes(self) -> tuple[str, ...]:
        """The choices of the section's select: Keiko's, the admin's, and none when
        it offers it."""
        return (
            ("default", "custom", "none") if self.offers_none else ("default", "custom")
        )

    def one_entry(self) -> bool:
        """True for one message and no title or footer."""
        return self.max == 1 and not self.parts()

    def typed_on_one_line(self) -> tuple[str, ...]:
        """The title and the footer the messages share, each typed in a modal of its
        own."""
        return tuple(part.key for _name, part in self.parts() if not part.multiline)

    def opened_modal(self) -> MessagesModal:
        """The modal one message is typed in."""
        return self.modal

    def inputs(self) -> tuple[TextField, ...]:
        """The input of the title, of a message and of the footer, in that order."""
        title = (self.title,) if self.title else ()
        footer = (self.footer,) if self.footer else ()
        return (*title, self.modal.input, *footer)

    def modal_components(self) -> int:
        """Each modal holds one input: the title, a message or the footer."""
        return 1

    def written_keys(self) -> tuple[str, ...]:
        """The title, the messages, the footer and the mode, the order rows read."""
        title = (self.title.key,) if self.title else ()
        footer = (self.footer.key,) if self.footer else ()
        return (*title, self.keys.value or "", *footer, self.keys.mode or "")

    def normalizers(self) -> tuple[Extension | None, ...]:
        """The normalizer of the message's input."""
        return (self.modal.input.normalize,)

    def controls_drawn(self) -> int:
        """The mode select and its row, and the button and its row."""
        return 4

    def value_style(self) -> str:
        """The messages read as one code block of their lines, one message as a
        quote."""
        return "quote" if self.one_entry() else "code-block"

    def keeps_a_default(self) -> bool:
        """Keiko's message shows until the admin writes their own."""
        return True

    def screen_components(self) -> int:
        """The frame, the heading with Add, each message with Edit and Remove, each
        part with Edit, the footer and the buttons below; none for one message."""
        if self.one_entry():
            return 0

        parts = len(self.parts())
        headed = 3 if parts else 0
        return 1 + 4 + 1 + 3 + headed + 4 * self.max + 3 * parts + 2 + 3


class ValueTextsModal(ModalSpec):
    """The modal a `value_texts` section opens: one input per value, a line above
    them, and the check each typed text goes through."""

    note: Text | None = Field(
        None,
        description="A line at the top of the modal, drawn only while every fact it "
        "names is known (`$server_emoji`, one of the server's own emojis Keiko can "
        "use, by its name); in the first input's description when the modal has no "
        "room left for it.",
        json_schema_extra={"role": "copy"},
    )
    input: TextField = Field(
        description="The input each value's text is typed in: its label leads with "
        "the value's text now and names the value with `$picked` (a role as "
        "`@Valorant`), cut to Discord's length with an ellipsis, and it opens on that "
        "text; an empty submit leaves the value on its blank.",
        json_schema_extra={"role": "structure"},
    )
    validation: Extension | None = Field(
        None,
        description="Runs a registered validator over each typed text on submit, "
        "`$typed` and `$picked` naming the text and the value in its error; the value "
        "it keeps (a server's emoji typed by its name kept as the emoji) is saved.",
        json_schema_extra={"role": "behavior"},
    )

    @model_validator(mode="after")
    def _writes_the_value_s_text(self) -> ValueTextsModal:
        if self.input.key is not None:
            raise ValueError("a value's input writes the value's text, never a key")
        return self


class UniqueTexts(Node):
    """Refuses a text another value of the same section already wears, its blank
    included."""

    error: str = Field(
        description="The error block a text worn twice is refused with, `$typed` the "
        "text and `$picked` the value it was typed for.",
        examples=["<command>.ui.errors.<name>"],
        json_schema_extra={"role": "copy"},
    )
    normalize: Extension | None = Field(
        None,
        description="Compares the texts through a registered normalizer, so two "
        "texts it reads alike are one (`emoji`: a server's emoji by its id).",
        json_schema_extra={"role": "behavior"},
    )


class ValueTextsSection(PressedSection):
    """One optional text per value another section of the card picked (an emoji per
    role), typed in one modal of a field per value."""

    type: Literal["value_texts"] = Field(
        description="Draws one quoted line per value the `values_of` key holds, its "
        "text before it, and the button that opens one modal with an input per "
        "value; a card of more values than a modal holds gets a button per modal, "
        "each naming the places it opens.",
        json_schema_extra={"role": "identity"},
    )
    values_of: str = Field(
        description="The state key whose values each get a text: a select of the same "
        "card, its values read in its format.",
        json_schema_extra={"role": "data"},
    )
    blank: Literal["empty", "keycap"] = Field(
        "empty",
        description="What a value with no text wears: nothing, or `keycap`, the "
        "number emoji of its place (1️⃣ to 🔟), never one a value already wears.",
        json_schema_extra={"role": "visual"},
    )
    unique: UniqueTexts | None = Field(
        None,
        description="Refuses a text another value already wears, its blank included.",
        json_schema_extra={"role": "behavior"},
    )
    modal: ValueTextsModal = Field(
        description="The modal the values' texts are typed in.",
        json_schema_extra={"role": "structure"},
    )

    @model_validator(mode="after")
    def _keeps_its_texts(self) -> ValueTextsSection:
        if not self.keys.value:
            raise ValueError("a value_texts section writes `keys.value`")
        return self

    def opened_modal(self) -> ValueTextsModal:
        """The modal the values' texts are typed in."""
        return self.modal

    def texts_for(self) -> str:
        """The state key whose values each get a text."""
        return self.values_of

    def blanks(self) -> tuple[str, ...]:
        """The keycaps by place for `keycap`, none for `empty`."""
        return Emojis.KEYCAPS if self.blank == "keycap" else ()

    def keeps_a_default(self) -> bool:
        """A value with no text wears its keycap, so the section is never empty."""
        return self.blank == "keycap"

    def inputs(self) -> tuple[TextField, ...]:
        """The input each value's text is typed in."""
        return (self.modal.input,)

    def modal_components(self) -> int:
        """A modal holds as many values as Discord lets one modal hold."""
        return DiscordLimits.MODAL_INPUTS

    def checked_by(self) -> Extension | None:
        """The validator each typed text runs on submit."""
        return self.modal.validation

    def normalizers(self) -> tuple[Extension | None, ...]:
        """The normalizer of the input, then the one texts are compared through."""
        return (
            self.modal.input.normalize,
            self.unique.normalize if self.unique else None,
        )


Section = Annotated[
    Union[
        TitleContentSection,
        FileUploadSection,
        ChannelSelectSection,
        UserSelectSection,
        ValueSelectSection,
        ModalInputSection,
        MultiSelectSection,
        SelectsSection,
        ListSection,
        GroupSection,
        DesignSection,
        MessagesSection,
        ValueTextsSection,
    ],
    Field(discriminator="type"),
]


class StepBase(Node):
    """What every step declares."""

    type: str = Field(
        description="The step type, which decides how the step draws and what it "
        "answers."
    )
    key: str = Field(
        description="The answer key the step produces, unique among the form's "
        "top-level steps.",
        json_schema_extra={"role": "identity"},
    )
    title: Text = Field(
        description="The step's heading on its screen, its summary rows and the "
        "pickers.",
        json_schema_extra={"role": "copy"},
    )
    description: Text = Field(
        description="The body under the title, with `${answer.<key>}`, "
        "`${plural.<key>|<one>|<many>}` and `${context.<name>}` tokens.",
        json_schema_extra={"role": "copy"},
    )
    footer: Text | None = Field(
        None,
        description="The footer of the step's screen; the shared footer when left "
        "out, none when `null`.",
        json_schema_extra={"role": "copy"},
    )
    emoji: str | None = Field(
        None,
        description="The step's emoji: leads its title, its rows on summaries (where a "
        "section's or a select's own emoji wins for its keys) and, on a card, its "
        "header.",
        json_schema_extra={"role": "visual"},
    )


class ContentStep(StepBase):
    """What every step between the intro and the review declares."""

    appears_in: Appearance = Field(
        "everywhere",
        description="Where the step is asked: in the setup and on the panel, or only "
        "on the panel (`panel`, for a list filled after saving, left out of the setup "
        "and the intro); `setup` is refused, the panel edits every step.",
        json_schema_extra={"role": "conditions"},
    )
    when: When | None = Field(
        None,
        description="Asks the step only while the rule holds.",
        json_schema_extra={"role": "conditions"},
    )
    overrides: tuple[TextOverride, ...] = Field(
        (),
        description="A title and a description that replace the step's own while a "
        "rule holds, for a step worded after the mode in force; the first item whose "
        "rule holds wins, so an item that writes a description, and every item "
        "before it, names only earlier answers, and a later one may name the step's "
        "own.",
        json_schema_extra={"role": "conditions"},
    )

    @model_validator(mode="after")
    def _asked_on_the_panel(self) -> ContentStep:
        if self.appears_in == "setup":
            raise ValueError(
                "the panel edits every step: a step appears everywhere or on the panel"
            )
        return self


class IntroPanel(Node):
    """How the intro reads on the panel."""

    description: Text = Field(
        description="The intro of the panel, written as what the feature is doing.",
        json_schema_extra={"role": "copy"},
    )


class IntroStep(StepBase):
    """The first screen: what the feature does, then Confirm."""

    type: Literal["intro"] = Field(
        description="Draws the first screen: what the feature does, then Confirm.",
        json_schema_extra={"role": "identity"},
    )
    panel: IntroPanel | None = Field(
        None,
        description="How the intro reads on the panel; the step's description when "
        "left out.",
        json_schema_extra={"role": "structure"},
    )
    thumbnail: PictureName = Field(
        "default",
        description="The picture of Keiko beside the title of every screen of the "
        "setup, one of her pictures by name.",
        examples=["cake"],
        json_schema_extra={"role": "visual"},
    )
    app_emoji: str = Field(
        "",
        description="The name of the bot's own application emoji that stands for the "
        "command's emoji on its setup screens and its panel once it is uploaded, such "
        "as a platform's logo; the title's own emoji until then.",
        examples=["platform_logo"],
        json_schema_extra={"role": "visual"},
    )
    media: str | None = Field(
        None,
        description="A picture or GIF of the feature at work, drawn under the intro's "
        "description and sent with the intro's message as its attachment: a file "
        "under `app/assets/`, or the name its locale files share (`intros/x.gif` "
        "for `intros/x.pt-br.gif` and `intros/x.en-us.gif`), the session's locale "
        "picked and Portuguese when that locale has none.",
        examples=["intros/feature_at_work.gif"],
        json_schema_extra={"role": "visual"},
    )
    _media_files: dict[str, Path] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _media_inside_the_assets(self) -> IntroStep:
        if self.media is None:
            return self

        root = FormConstants.ASSETS_ROOT.resolve()
        named = FormConstants.ASSETS_ROOT / self.media
        found: dict[str, Path] = {
            locale: in_locale(named, locale) for locale in LOCALES
        }
        for path in found.values():
            if not path.resolve().is_relative_to(root) or not path.is_file():
                raise ValueError(f"media {self.media!r} is no file under app/assets")
        self._media_files = found
        return self

    def media_path(self, locale: str) -> Path | None:
        """The file of the intro's picture or GIF in `locale`, Portuguese's when that
        locale has none, None when the intro declares none."""
        if self.media is None:
            return None

        fallback = self._media_files[FormConstants.MEDIA_FALLBACK_LOCALE]
        return self._media_files.get(str(locale).lower(), fallback)


def in_locale(named: Path, locale: str) -> Path:
    """The file `named` stands for in `locale`, Portuguese's when it has none."""
    for spoken in (locale, FormConstants.MEDIA_FALLBACK_LOCALE):
        found = named.with_name(f"{named.stem}.{spoken}{named.suffix}")
        if found.is_file():
            return found

    return named


class TextStep(ContentStep):
    """A card of one item whose button opens a modal with one text input."""

    type: Literal["text"] = Field(
        description="Draws a card of one item whose button opens a modal with one "
        "required text input, checked before it is answered.",
        json_schema_extra={"role": "identity"},
    )
    label: Text | None = Field(
        None,
        description="The label of the item and of the input, the step title when "
        "left out.",
        json_schema_extra={"role": "copy"},
    )
    placeholder: Text | None = Field(
        None,
        description="The grey hint inside the empty input.",
        json_schema_extra={"role": "copy"},
    )
    max_length: int = Field(
        40,
        description="The most characters the input accepts.",
        json_schema_extra={"role": "behavior"},
    )
    normalize: Extension | None = Field(
        None,
        description="The registered normalizer the typed value goes through before it "
        "is checked, looked up and kept.",
        json_schema_extra={"role": "behavior"},
    )
    validation: Extension | None = Field(
        None,
        description="Runs a registered validator on submit, with any lookup it needs.",
        json_schema_extra={"role": "behavior"},
    )
    transform: Extension | None = Field(
        None,
        description="Stores the typed value through a registered transform, such as a "
        "normalized link.",
        json_schema_extra={"role": "behavior"},
    )
    format: ValueFormat | None = Field(
        None,
        description="How summaries format the answer, such as a link shown as code.",
        json_schema_extra={"role": "visual"},
    )
    image: str = Field(
        "",
        description="The lookup answer that holds the picture of the step's value, "
        "such as the avatar of the account the lookup found: the step, the review "
        "and the panel draw it beside the value and its `about` lines, the button on "
        "a row under them; while the picture is unknown nothing changes.",
        json_schema_extra={"role": "visual"},
    )
    about: About | None = Field(
        None,
        description="The link a pictured value reads beside its picture, over a line "
        "that asks to check the picture; only with `image`.",
        json_schema_extra={"role": "visual"},
    )
    button: ButtonSpec | None = Field(
        None,
        description="The button beside the step's value on its card, which opens the "
        "input; Edit when left out.",
        json_schema_extra={"role": "structure"},
    )
    subtitle: bool = Field(
        False,
        description="Draws the step's title, its emoji after it, and its description "
        "as a subtitle under the setup frame; left out, the description reads under "
        "the item's label.",
        json_schema_extra={"role": "visual"},
    )
    lookup_answers: Open[str] = _open(
        "hidden answer keys -> service.field of the lookup",
        "Keeps values the validator's lookup found as answers a later description, "
        "line or picture reads, never listed and never saved.",
        role="data",
    )

    def value_style(self) -> str | None:
        """The style of the declared format of the answer."""
        return stored_style(self.format)


class SingleChoiceStep(ContentStep):
    """Buttons to pick one option from."""

    type: Literal["single_choice"] = Field(
        description="Draws buttons to pick one option from.",
        json_schema_extra={"role": "identity"},
    )
    options: tuple[Option, ...] = Field(
        min_length=1,
        description="One button per option.",
        json_schema_extra={"role": "structure"},
    )
    required: bool = Field(
        False,
        description="Refuses Next while nothing is chosen.",
        json_schema_extra={"role": "behavior"},
    )
    format: ValueFormat | None = Field(
        None,
        description="How summaries format the answer; the chosen option's label when "
        "left out.",
        json_schema_extra={"role": "visual"},
    )

    def value_style(self) -> str | None:
        """The style of the declared format of the answer."""
        return stored_style(self.format)


def owned_keys(section: Section) -> tuple[str, ...]:
    """The state keys a section writes, its modal's keyed inputs and its selects."""
    keys = list(section.written_keys())
    keys += [select.key for select in section.picks() if select.key not in keys]
    keys += [
        field.key for field in section.inputs() if field.key and field.key not in keys
    ]
    chosen = section.modal_select()
    if chosen is not None and chosen.key not in keys:
        keys.append(chosen.key)
    return tuple(keys)


class Required(Node):
    """Keys that must hold a value: every one of some, or any one of others."""

    all: tuple[str, ...] = Field(
        (),
        description="Refuses while one of these keys is shown and empty.",
        json_schema_extra={"role": "behavior"},
    )
    any: tuple[str, ...] = Field(
        (),
        description="Refuses while every one of these shown keys is empty, for "
        "settings any one of which is enough.",
        json_schema_extra={"role": "behavior"},
    )

    def named(self) -> tuple[str, ...]:
        """Every key the rule names, `all` first."""
        return (*self.all, *self.any)


class RequiredOverride(Override):
    """The keys a card requires instead of its own while a rule over its state
    holds."""

    all: tuple[str, ...] = Field(
        (),
        description="Refuses while one of these keys is shown and empty.",
        json_schema_extra={"role": "behavior"},
    )
    any: tuple[str, ...] = Field(
        (),
        description="Refuses while every one of these shown keys is empty, for "
        "settings any one of which is enough.",
        json_schema_extra={"role": "behavior"},
    )

    def named(self) -> tuple[str, ...]:
        """Every key the item names, `all` first."""
        return (*self.all, *self.any)


class DefaultsOverride(Override):
    """The defaults a card seeds instead of its own while a rule over its state
    holds."""

    defaults: Open[Scalar | Text] = _open(
        "state keys of the card -> a value or a text",
        "The defaults that replace the card's own while the rule holds.",
        role="behavior",
        required=True,
    )


class CardRequired(Required):
    """The keys a card requires, and the keys it requires instead under a rule."""

    overrides: tuple[RequiredOverride, ...] = Field(
        (),
        description="Keys that replace the card's `all` and `any` while a rule over "
        "its state holds, for a setting required only in one mode; the first item "
        "whose rule holds wins.",
        json_schema_extra={"role": "conditions"},
    )

    def named(self) -> tuple[str, ...]:
        """Every key the rule and its overrides name, `all` first, each once."""
        keys = list(super().named())
        for item in self.overrides:
            keys += [key for key in item.named() if key not in keys]
        return tuple(keys)

    def now(self, scope: Scope) -> Required:
        """The keys required in `scope`: the first override whose rule holds, or the
        card's own."""
        held = winner(self.overrides, scope) or self
        return Required(all=held.all, any=held.any)


class CardPreview(Node):
    """The Preview of a card that waits on keys or fills tokens."""

    required: Required = Field(
        default_factory=Required,
        description="Keys the preview is drawn from: while they are empty, Preview "
        "answers `error` on Keiko's warning card and the card stays as it was, never "
        "for a list item's Preview, which runs over an item Done already accepted.",
        json_schema_extra={"role": "behavior"},
    )
    error: str = Field(
        "",
        description="The error block whose message Preview answers while a key it "
        "requires is empty.",
        examples=["<command>.ui.errors.preview_needs_<key>"],
        json_schema_extra={"role": "copy"},
    )
    tokens: Open[PreviewToken] = _open(
        "preview tokens -> an answer or a context value",
        "Fills these `{token}` names in the previews of the messages the admin types, "
        "such as the member, the server and the date, read from the card's own draft "
        "first, a value its `transform` derives included.",
        role="data",
    )

    @model_validator(mode="after")
    def _written_as_needed(self) -> CardPreview:
        waits = bool(self.required.named())
        if waits != bool(self.error):
            raise ValueError(
                "a preview that requires keys names its error, and only then"
            )
        if not waits and not self.tokens:
            raise ValueError("a preview that waits on nothing is written `true`")
        return self


class CardStep(ContentStep):
    """A Components V2 card whose sections each edit part of the answer."""

    type: Literal["card"] = Field(
        description="Draws a card whose sections each edit part of the answer.",
        json_schema_extra={"role": "identity"},
    )
    title: Text = _filled(
        "The card's heading on its summary rows and the pickers, and its subtitle "
        "with `subtitle`; a top-level card left without one reads the intro's, a card "
        "inside a list writes it.",
        role="copy",
    )
    description: Text | None = Field(  # type: ignore[assignment]
        None,
        description="The line under the card's subtitle, written only with `subtitle`.",
        json_schema_extra={"role": "copy"},
    )
    subtitle: bool = Field(
        False,
        description="Draws the card's title, its emoji after it, and its description "
        "as a subtitle under the setup frame, for a card that is one group among "
        "several (general settings with an optionals page after them); left out, the "
        "card draws only its items.",
        json_schema_extra={"role": "visual"},
    )
    optionals_page: bool = Field(
        False,
        description="Draws the sections that can stay empty (none of their keys "
        "required or seeded) on a page of their own after Next, the essentials "
        "first; left out, every section is on the card and each that can stay empty "
        'reads "(optional)" after its label there and on the review, never on the '
        "panel.",
        json_schema_extra={"role": "structure"},
    )
    edit: Literal["card", "field"] = Field(
        "card",
        description="What one Edit opens on the panel and the review: the whole card, "
        "or only the section of each line (`field`, refused inside a list).",
        json_schema_extra={"role": "visual"},
    )
    preview: CardPreview | bool = Field(
        False,
        description="`true` draws a Preview first under the card, and beside each item "
        "of a list for an item card; the object for a preview that waits on keys or "
        "fills tokens.",
        json_schema_extra={"role": "visual"},
    )
    required: CardRequired = Field(
        default_factory=CardRequired,
        description="Keys that refuse the card's Next while they are empty (a list the "
        "card draws by the list's key), each marked with an asterisk while it is empty "
        "and drawn on the essentials page.",
        json_schema_extra={"role": "behavior"},
    )
    transform: Extension | None = Field(
        None,
        description="Writes a value derived from the card's state on Done and seeds "
        "its parts back on an edit, such as a date from a day and a month.",
        json_schema_extra={"role": "behavior"},
    )
    group: str | None = Field(
        None,
        description="The `groups` entry whose heading lists the card's rows.",
        json_schema_extra={"role": "structure"},
    )
    fields: tuple[CardField, ...] = Field(
        (),
        description="The keys Done saves, and how summaries and the intro show them.",
        json_schema_extra={"role": "data"},
    )
    sections: tuple[Section, ...] = Field(
        description="The card's editable parts.",
        json_schema_extra={"role": "structure"},
    )
    defaults: Open[Scalar | Text] = _open(
        "state keys of the card -> a value or a text",
        "Seeds the card's state with these values while nothing is answered or saved.",
        role="behavior",
    )
    default_overrides: tuple[DefaultsOverride, ...] = Field(
        (),
        description="Defaults that follow the card's state: the first item whose rule "
        "holds seeds its defaults in place of the card's own, and a change that makes "
        "another default win replaces a key still holding the default it had, never "
        "a value the admin wrote (a menu's text per kind).",
        json_schema_extra={"role": "behavior"},
    )

    @model_validator(mode="after")
    def _titled(self) -> CardStep:
        if self.title is None:
            raise ValueError("a card inside a list writes its title")
        return self

    def previewed(self) -> bool:
        """True when the card draws a Preview button."""
        return self.preview is not False

    def preview_spec(self) -> CardPreview | None:
        """The preview's keys, error and tokens, None for `true` or `false`."""
        return self.preview if isinstance(self.preview, CardPreview) else None

    def preview_tokens(self) -> Mapping[str, PreviewToken]:
        """The tokens the previews of the card's messages fill."""
        spec = self.preview_spec()
        return spec.tokens if spec else {}

    def default_of(self, key: str, scope: Scope) -> Scalar | Text | None:
        """The default the card seeds `key` with over the state `scope` reads: the
        first override whose rule holds and writes the key, else the card's own."""
        chosen = next(
            (
                item.defaults[key]
                for item in self.default_overrides
                if key in item.defaults and evaluate(item.when, scope)
            ),
            None,
        )
        return chosen if chosen is not None else self.defaults.get(key)

    def following_defaults(self) -> tuple[str, ...]:
        """The keys whose default follows the card's state."""
        written = [key for item in self.default_overrides for key in item.defaults]
        return tuple(dict.fromkeys(written))

    def state_keys(self) -> tuple[str, ...]:
        """Every state key the sections own, in declaration order."""
        keys: list[str] = []
        for section in self.sections:
            for key in owned_keys(section):
                if key not in keys:
                    keys.append(key)
        return tuple(keys)

    def drawn_keys(self) -> tuple[str, ...]:
        """Every key the card holds in the order it draws them: each section's keys,
        the value its transform derives right after the first of its parts, then a
        field no section owns."""
        keys = list(self.state_keys())
        rule = TRANSFORMS.get(self.transform.name) if self.transform else None
        parts = (
            [keys.index(part) for part in rule.part_keys if part in keys]
            if rule
            else []
        )

        if rule is not None and parts and rule.value_key not in keys:
            keys.insert(min(parts) + 1, rule.value_key)
        return (*keys, *(field.key for field in self.fields if field.key not in keys))

    def _owners(self) -> dict[str, tuple[Text, str | None]]:
        owners: dict[str, tuple[Text, str | None]] = {}
        for section in self.sections:
            for select in section.picks():
                owners.setdefault(select.key, (select.label, select.value_style()))
            for key in section.keys.written():
                shown = section.value_style() if key == section.keys.value else None
                owners.setdefault(key, (section.label, shown))
            for field in section.inputs():
                if field.key:
                    owners.setdefault(field.key, (field.label, None))
            chosen = section.modal_select()
            if chosen is not None:
                owners.setdefault(chosen.key, (chosen.label, None))
        return owners

    def label_of(self, field: CardField) -> Text:
        """The field's label, or the label of what owns its key."""
        return field.label or self._owners()[field.key][0]

    def style_of(self, field: CardField) -> str | None:
        """The style of the field's format, or the style of what owns its key."""
        if field.format is not None:
            return stored_style(field.format)
        owner = self._owners().get(field.key)
        return owner[1] if owner else None

    def unlabelled(self) -> tuple[str, ...]:
        """The fields that write no label over a key nothing on the card owns."""
        owners = self._owners()
        return tuple(
            field.key
            for field in self.fields
            if field.label is None and field.key not in owners
        )


class Unique(Node):
    """The item key two items of a list may not share."""

    key: str = Field(
        description="The item key two items may not share, which also names an item.",
        json_schema_extra={"role": "data"},
    )
    immutable: bool = Field(
        False,
        description="Draws the key's value of an edited item as a line with no "
        "control, so the member an item is about stays fixed.",
        json_schema_extra={"role": "behavior"},
    )
    normalize: Extension | None = Field(
        None,
        description="Compares the key's values through a registered normalizer, so "
        "two values it reads alike are one item (`calendar_span`: 4 weeks and 28 "
        "days).",
        json_schema_extra={"role": "behavior"},
    )

    def compared(self, value: Any) -> str | None:
        """The value two items are told apart by, None for no value."""
        if value in (None, ""):
            return None
        rule = NORMALIZERS.get(self.normalize.name) if self.normalize else None
        return rule.apply(str(value)) if rule else str(value)


class ItemsSpec(Node):
    """How many items a list holds and what tells them apart."""

    max: int = Field(
        description="The most items the list holds; Add is off when full.",
        json_schema_extra={"role": "behavior"},
    )
    min: int = Field(
        0,
        ge=0,
        le=1,
        description="`1` keeps the list from being emptied: Remove leaves the last "
        "item, or warns that the feature turns off with it.",
        json_schema_extra={"role": "behavior"},
    )
    unique: Unique | None = Field(
        None,
        description="The item key two items may not share.",
        json_schema_extra={"role": "behavior"},
    )
    name: Text | None = Field(
        None,
        description="What an item reads as on the panel, the review and its card, "
        "written from the item's own answers; its `unique.key` value when left out, "
        "and on a select of items, which draws no mention, in the words of its format.",
        examples=[
            {
                "en-us": "${answer.role:role} → ${answer.time:time_span}",
                "pt-br": "${answer.role:role} → ${answer.time:time_span}",
            }
        ],
        json_schema_extra={"role": "copy"},
    )
    label: Text | None = Field(
        None,
        description="What the items are called together, the subtitle over them on "
        "the screen of a collapsed group titled like the list, its counter beside it "
        "in brackets; the list's title when left out.",
        examples=[{"en-us": "Roles", "pt-br": "Cargos"}],
        json_schema_extra={"role": "copy"},
    )

    def unique_key(self) -> str | None:
        """The item key two items may not share, None when items may repeat."""
        return self.unique.key if self.unique else None

    def same_item(self, value: Any, other: Any) -> bool:
        """True when two values of the unique key make one item, as it compares them."""
        if self.unique is None:
            return False
        compared = self.unique.compared(value)
        return compared is not None and compared == self.unique.compared(other)


class Search(Node):
    """How an admin finds an item of a list by its member."""

    screen: Screen | None = Field(
        None,
        description="The title of a found item's screen, with `$item`; the list's "
        "emoji and the item's name when left out.",
        json_schema_extra={"role": "structure"},
    )

    @model_validator(mode="after")
    def _titled_only(self) -> Search:
        if self.screen is not None and self.screen.description is not None:
            raise ValueError("a found item's screen draws no description")
        return self

    def title(self) -> Text | None:
        """The declared title of a found item's screen."""
        return self.screen.title if self.screen else None


class InfoOverride(Override):
    """A review's closing note that replaces its own while the rule holds."""

    info: Text = Field(
        description="The note shown while the rule holds.",
        json_schema_extra={"role": "copy"},
    )


class ReviewStep(StepBase):
    """The last screen: the summary and the final Confirm."""

    type: Literal["review"] = Field(
        description="Draws the last screen: the summary and the final Confirm, which "
        "saves the setup and turns the summary into the activation card.",
        json_schema_extra={"role": "identity"},
    )
    title: Text = _filled(
        "The review's heading; the intro's title when left out.",
        role="copy",
    )
    description: Text = _filled(
        "The body under the title, with `${answer.<key>}`, "
        "`${plural.<key>|<one>|<many>}` and `${context.<name>}` tokens; the shared "
        "`fallbacks.review_description` when left out.",
        role="copy",
    )
    preview: bool = Field(
        False,
        description="Shows a Preview on the review while no list item previews itself.",
        json_schema_extra={"role": "visual"},
    )
    info: Text | None = Field(
        None,
        description="A closing note above the footer, such as how members add their "
        "own items.",
        json_schema_extra={"role": "copy"},
    )
    overrides: tuple[InfoOverride, ...] = Field(
        (),
        description="Closing notes that replace `info` while a rule over the form's "
        "answers holds, for a note true only in one setting (how members add their "
        "own items, only while they may); the first item whose rule holds wins.",
        json_schema_extra={"role": "conditions"},
    )
    lines: tuple[ReviewLine, ...] = Field(
        (),
        description="Lines read from answers the document never keeps, such as what a "
        "lookup found.",
        json_schema_extra={"role": "data"},
    )
    required: Required = Field(
        default_factory=Required,
        description="Refuses Confirm while a key of `all` is empty, or every key of "
        "`any`, across the form's steps (a key of a step or a section its rule hides "
        "never counts), and the panel refuses an edit or a removal that would leave "
        "it unmet.",
        examples=[{"any": ["members_roles", "bots_roles"]}],
        json_schema_extra={"role": "behavior"},
    )

    @model_validator(mode="after")
    def _written_out(self) -> ReviewStep:
        if self.title is None or self.description is None:
            raise ValueError("a review reads its title from an intro")
        return self

    def info_in(self, scope: Scope | None) -> Text | None:
        """The closing note the first override whose rule holds writes, else `info`."""
        chosen = winner(self.overrides, scope)
        return chosen.info if chosen is not None else self.info


class ListStep(ContentStep):
    """A list of items, each built by a child session over `steps`."""

    type: Literal["list"] = Field(
        description="Draws a list of items, each built by a child session over "
        "`steps`.",
        json_schema_extra={"role": "identity"},
    )
    items: ItemsSpec = Field(
        description="How many items the list holds and how.",
        json_schema_extra={"role": "structure"},
    )
    edit: Literal["list", "item"] = Field(
        "list",
        description="What one Edit opens on the panel and the review: the whole list, "
        "or one item, each drawn as its own block with Edit and Preview (`item`, for "
        "a list of a few items).",
        json_schema_extra={"role": "visual"},
    )
    remove: Literal["list", "item"] = Field(
        "list",
        description="Where items are removed: on the list's own screen, or with a red "
        "Remove beside each item on the panel (`item`, needs `edit: item`).",
        json_schema_extra={"role": "visual"},
    )
    search: Search | None = Field(
        None,
        description="Adds a Search to the panel's last row while the list holds an "
        "item, which asks for a member and shows that member's item on a screen of "
        "its own, for a list whose `unique.key` picks a member.",
        json_schema_extra={"role": "behavior"},
    )
    counter: Text | None = Field(
        None,
        description="The value beside the list's title on the panel and the review, "
        "with `$count` and `$max`; a list with no item reads the empty value instead.",
        json_schema_extra={"role": "copy"},
    )
    last_item_warning: Text | None = Field(
        None,
        description="The warning before removing the last item of a list with "
        "`items.min: 1`, with `$item` and `$feature`.",
        json_schema_extra={"role": "copy"},
    )
    group: str | None = Field(
        None,
        description="The `groups` entry whose heading lists the list's rows.",
        json_schema_extra={"role": "structure"},
    )
    steps: tuple[Step, ...] = Field(
        description="The item's own steps, run as a child session for each item.",
        json_schema_extra={"role": "structure"},
    )


Step = Annotated[
    Union[IntroStep, TextStep, SingleChoiceStep, CardStep, ListStep, ReviewStep],
    Field(discriminator="type"),
]

SILENT = ("intro", "review")


def one_line_keys(steps: Sequence[Step]) -> frozenset[str]:
    """The keys an admin types on one line in a modal of one input, with no format of
    their own: the review and the panel read each quoted under its label, as the card
    draws it."""
    keys: set[str] = set()
    for step in steps:
        if isinstance(step, TextStep) and step.format is None:
            keys.add(step.key)
        if isinstance(step, CardStep):
            formatted = {field.key for field in step.fields if field.format}
            typed = {key for one in step.sections for key in one.typed_on_one_line()}
            keys |= typed - formatted
    return frozenset(keys - {""})


def listed_on_cards(steps: Sequence[Step]) -> frozenset[str]:
    """The lists a card among `steps` draws and adds to, which a setup never walks."""
    return frozenset(
        section.adds_to()
        for step in steps
        if isinstance(step, CardStep)
        for section in step.sections
        if section.adds_to()
    )


def _essential(section: Section, card: CardStep, required: set[str]) -> bool:
    keys = {*owned_keys(section), section.adds_to()} - {""}
    conditional = {
        key
        for item in card.required.overrides
        if _shown_while(section, item.when, card)
        for key in item.named()
    }
    seeded = keys & set(card.defaults)
    return bool(keys & (required | conditional) or seeded) or section.keeps_a_default()


def _shown_while(section: Section, rule: When, card: CardStep) -> bool:
    if section.when is None:
        return True

    return any(
        scope is None or (evaluate(section.when, scope) and evaluate(rule, scope))
        for scope in _branches(card, (rule,))
    )


def optional_sections(card: CardStep, review: Required | None = None) -> frozenset[str]:
    """The keys of the card's sections a setup draws on its optionals page, after the
    essentials (`can_stay_empty`); none for a card that keeps every section on
    itself."""
    return can_stay_empty(card, review) if card.optionals_page else frozenset()


def marked_optional(card: CardStep, review: Required | None = None) -> frozenset[str]:
    """The keys of the card's sections that read "(optional)" after their label: the
    ones that can stay empty on a card with no optionals page to gather them."""
    return frozenset() if card.optionals_page else can_stay_empty(card, review)


def marked_optional_keys(definition: FormDefinition) -> frozenset[str]:
    """The keys the review reads "(optional)" after: the ones each of the form's
    own cards marks on itself (`marked_optional`), its sections' keys and the lists
    they draw."""
    keys: set[str] = set()
    for step in definition.steps:
        if not isinstance(step, CardStep):
            continue
        marked = marked_optional(step, review_of(definition, step))
        for section in step.sections:
            if section.key in marked:
                keys.update(owned_keys(section))
                keys.update({section.adds_to()} - {""})
    return frozenset(keys)


def can_stay_empty(card: CardStep, review: Required | None = None) -> frozenset[str]:
    """The keys of the card's sections that can stay empty: none of their keys
    required (by the card, one of its overrides or the `review`) or seeded, with no
    default of their own and no rule of an essential section reading them; a group
    when every section it holds is one."""
    required = {*card.required.all, *card.required.any}
    required |= set(review.named()) if review is not None else set()
    owners: dict[str, list[str]] = {}
    for section in card.sections:
        for key in owned_keys(section):
            owners.setdefault(key, []).append(section.key)
    essential = {
        section.key for section in card.sections if _essential(section, card, required)
    }
    grown = True
    while grown:
        before = len(essential)
        for section in card.sections:
            if section.key not in essential and essential & set(section.holds()):
                essential.add(section.key)
            if section.key in essential:
                essential.update(
                    owner
                    for leaf in leaves(section.when)
                    for owner in owners.get(leaf.key, ())
                )
        grown = len(essential) > before
    return frozenset(
        section.key for section in card.sections if section.key not in essential
    )


@dataclass(frozen=True)
class Placement:
    """The keys of a card's sections a setup draws on its essentials, and on its
    optionals page, each in the card's order."""

    essentials: tuple[str, ...]
    optionals: tuple[str, ...]


def placement(definition: FormDefinition) -> dict[str, Placement]:
    """Where a setup draws the sections of every card of the form, a list's item
    cards included, by the card's key."""
    placed: dict[str, Placement] = {}
    for step in _walk(definition.steps):
        if not isinstance(step, CardStep):
            continue
        optional = optional_sections(step, review_of(definition, step))
        keys = [section.key for section in step.sections]
        placed[step.key] = Placement(
            tuple(key for key in keys if key not in optional),
            tuple(key for key in keys if key in optional),
        )
    return placed


def review_of(definition: FormDefinition, card: CardStep) -> Required | None:
    """The review's `required` when `card` is one of the form's own steps, which
    the review checks across them; None for a card inside a list."""
    review = definition.steps[-1] if definition.steps else None
    if not isinstance(review, ReviewStep):
        return None

    if not any(step is card for step in definition.steps):
        return None

    return review.required


class FormFile(Node):
    """What a command's form.yml declares."""

    version: int = Field(
        1,
        description="The definition version a session is pinned to; every form is "
        "at 1 until one needs two live versions.",
        json_schema_extra={"role": "identity"},
    )
    steps: tuple[Step, ...] = Field(
        description="The form's screens in order, the intro first and the review last.",
        json_schema_extra={"role": "structure"},
    )
    groups: Open[PanelGroupSpec] = _open(
        "group ids -> a panel group",
        "Headings that steps and card fields name with `group` to share them on the "
        "panel and the review.",
        role="structure",
    )


class FormDefinition(FormFile):
    """A compiled, versioned form: the only thing the engine reads at runtime."""

    key: str = Field(description="The form key, the command folder of its form.yml.")

    def drawn_from(self) -> tuple[str, ...]:
        """The answers the design previews are drawn from, the picture they are drawn
        over first, when a gallery declares them."""
        for step in self.steps:
            if not isinstance(step, CardStep):
                continue
            for section in step.sections:
                drawn = (section.drawn_over(), *section.painted())
                if any(drawn):
                    return tuple(key for key in drawn if key)
        return ()

    def designs(self) -> tuple[Design, ...]:
        """Every design a gallery of this form offers, in declaration order."""
        found: list[Design] = []
        for step in self.steps:
            if isinstance(step, CardStep):
                for section in step.sections:
                    found += section.offered_designs()
        return tuple(found)

    def step(self, key: str) -> Step:
        """The top-level step with `key`."""
        for step in self.steps:
            if step.key == key:
                return step
        raise KeyError(key)

    @property
    def composition(self) -> ListStep | None:
        """The list step, when the form has one."""
        for step in self.steps:
            if isinstance(step, ListStep):
                return step
        return None

    @property
    def items(self) -> ItemsSpec | None:
        """The item limits of the list step, when the form has one."""
        composition = self.composition
        return composition.items if composition else None


TextOverride.model_rebuild()
SectionBase.model_rebuild()
ListStep.model_rebuild()
FormDefinition.model_rebuild()


class Fallbacks(Node):
    """The copy a step reads in place of a field it leaves out."""

    footer: Text = Field(
        description="The footer of every step that writes no `footer`, at any depth, "
        "and the closing line of every embed and card that writes none.",
        json_schema_extra={"role": "copy"},
    )
    review_description: Text = Field(
        description="The description of every review that writes none, naming the "
        "command it turns on with `${context.command}`.",
        json_schema_extra={"role": "copy"},
    )


class Vocabulary(Node):
    """The copy every form shares: its fallbacks and the texts `${ref.<name>}` names."""

    fallbacks: Fallbacks = Field(
        description="The texts every form falls back to when a step leaves one out.",
        json_schema_extra={"role": "structure"},
    )
    texts: Open[Text] = _open(
        "ref names -> a text",
        "The texts a form or a copy file names with `${ref.<name>}` wherever a text "
        "is allowed.",
        role="copy",
    )


def vocabulary_from(path: Path) -> Vocabulary:
    """The vocabulary a file at `path` declares, read as strictly as a form, each
    `$name` and `${context...}` of its texts declared."""
    name = str(path)
    loaded = with_context(strict_yaml(path.read_text(encoding="utf-8"), name), name)
    for where, words in written_texts(loaded):
        for token in tokens(words):
            problem = _fact_problem(token) or _context_problem(token)
            if problem:
                raise TextError(name, where, problem)
    return Vocabulary.model_validate(loaded)


@cache
def shared_vocabulary() -> Vocabulary:
    """The vocabulary of `app/forms/vocabulary.yml`, read once."""
    return vocabulary_from(Path(__file__).parents[1] / "vocabulary.yml")


CV2_MAX_COMPONENTS = 40


class CompileError(Exception):
    """A definition that cannot become a form, with where and why."""

    def __init__(self, form: str, step_key: str | None, field: str, reason: str):
        self.form = form
        self.step_key = step_key
        self.field = field
        self.reason = reason
        where = f"{form}.{step_key}" if step_key else form
        super().__init__(f"{where}: {field}: {reason}")


def compile_form(
    key: str, raw: Mapping[str, Any], vocabulary: Vocabulary | None = None
) -> FormDefinition:
    """Write out, validate and check `raw`: the definition of `key` or a refusal."""
    if "key" in raw:
        raise CompileError(key, None, "key", "unknown field, the key is the folder")
    payload = {**written_out(key, raw, vocabulary), "key": key}
    definition = _validated(key, payload)

    _check_shape(definition)
    _check_scope(definition, definition.steps, outer=())
    _check_tokens(key, payload, definition)
    _check_panel_groups(definition)
    _check_registries(definition)
    _check_limits(definition)
    shown = finished_texts(payload)
    return definition if shown == payload else _validated(key, shown)


def _validated(key: str, payload: Mapping[str, Any]) -> FormDefinition:
    try:
        return FormDefinition.model_validate(payload)
    except ValidationError as error:
        raise _as_compile_error(key, error) from None


def written_out(
    key: str, raw: Mapping[str, Any], vocabulary: Vocabulary | None = None
) -> Mapping[str, Any]:
    """The raw definition of `key` with what its texts read at load written in (each
    `${ref.<name>}` and each command and group of `${context...}`) and every
    fallback written."""
    shared = vocabulary if vocabulary is not None else shared_vocabulary()
    try:
        loaded = with_context(raw, "", shared.texts)
    except TextError as error:
        step_key, field = _within_step(raw, error.where)
        raise CompileError(key, step_key, field, error.problem) from None
    steps = loaded.get("steps")

    if not isinstance(steps, list) or not steps:
        raise CompileError(key, None, "steps", "a form declares a non-empty steps list")
    intro = steps[0].get("title") if steps[0].get("type") == "intro" else None
    _fill_fallbacks(steps, shared.fallbacks, intro)
    return dict(loaded)


def _within_step(raw: Mapping[str, Any], where: str) -> tuple[str | None, str]:
    step_key: str | None = None
    node: Any = raw
    while where.startswith("steps[") and isinstance(node, Mapping):
        index, _bracket, rest = where[len("steps[") :].partition("]")
        found = node.get("steps")
        if not index.isdigit() or not isinstance(found, list):
            break
        node = found[int(index)] if int(index) < len(found) else {}
        named = node.get("key") if isinstance(node, Mapping) else None
        step_key = str(named) if named else step_key
        where = rest.removeprefix(".")
    return step_key, where


def _as_compile_error(form: str, error: ValidationError) -> CompileError:
    first = error.errors()[0]
    location = [str(part) for part in first["loc"]]
    step_key = None
    if len(location) >= 2 and location[0] == "steps" and location[1].isdigit():
        step_key = f"steps[{location[1]}]"
    field = ".".join(location) or "definition"
    reason = first["msg"]
    if first["type"] == "extra_forbidden":
        reason = "unknown field"
    return CompileError(form, step_key, field, reason)


def _fill_fallbacks(
    steps: Sequence[dict[str, Any]], fallbacks: Fallbacks, intro: Any
) -> None:
    for step in steps:
        kind = step.get("type")
        step.setdefault("footer", fallbacks.footer.model_dump(by_alias=True))
        if kind == "review":
            described = fallbacks.review_description.model_dump(by_alias=True)
            step.setdefault("description", described)
        if intro is not None and kind in ("card", "review"):
            step.setdefault("title", intro)
        if kind == "list" and isinstance(step.get("steps"), list):
            _fill_fallbacks(step["steps"], fallbacks, None)


def _check_shape(definition: FormDefinition) -> None:
    steps = definition.steps
    if steps[0].type != "intro":
        raise CompileError(
            definition.key, steps[0].key, "type", "the first step is intro"
        )
    if steps[-1].type != "review":
        raise CompileError(
            definition.key, steps[-1].key, "type", "the last step is review"
        )
    seen: set[str] = set()
    for step in steps:
        if step.key in seen:
            raise CompileError(definition.key, step.key, "key", "duplicated step key")
        seen.add(step.key)


def produced_keys(step: Step) -> tuple[str, ...]:
    """The answer keys a step writes: its own plus its card and lookup keys."""
    keys = [step.key]
    if isinstance(step, TextStep):
        keys += list(step.lookup_answers)
    if isinstance(step, CardStep):
        keys += [key for key in step.drawn_keys() if key not in keys]
    return tuple(keys)


def options_for(steps: Sequence[Step], key: str) -> tuple[Option, ...] | None:
    """The declared options behind `key`, when the producing step has them."""
    for step in steps:
        if isinstance(step, SingleChoiceStep) and step.key == key:
            return step.options
        if isinstance(step, CardStep):
            for section in step.sections:
                choices = section.choices()
                if choices and section.keys.value == key:
                    return choices
    return None


def option_value(options: Sequence[Option], picked: Any) -> Any:
    """The declared value of the option a select reported as `picked`, a number or a
    yes or no kept as such, or `picked` itself when no option names it."""
    return next(
        (option.value for option in options if str(option.value) == str(picked)),
        picked,
    )


def _check_leaf(
    form: str,
    step_key: str | None,
    leaf: Leaf,
    scopes: Sequence[tuple[tuple[str, ...], Sequence[Step]]],
) -> None:
    key = leaf.key
    depth = 0

    while key.startswith("parent."):
        key = key[len("parent.") :]
        depth += 1
    if key.startswith("item.") or key == "items.count":
        return
    if depth >= len(scopes):
        raise CompileError(form, step_key, "when", f"{leaf.key!r} has no such scope")
    produced, steps = scopes[-1 - depth]
    if key not in produced:
        raise CompileError(
            form, step_key, "when", f"{leaf.key!r} is not produced earlier"
        )
    options = options_for(steps, key)
    values = list(leaf.in_ or ()) + list(leaf.not_in or ())

    if leaf.is_ is not None:
        values.append(leaf.is_)
    if options is None:
        return
    for value in values:
        if not any(same_value(value, option.value) for option in options):
            raise CompileError(
                form, step_key, "when", f"{value!r} is not an option of {key!r}"
            )


def _check_scope(
    definition: FormDefinition,
    steps: Sequence[Step],
    outer: Sequence[tuple[tuple[str, ...], Sequence[Step]]],
) -> None:
    produced: list[str] = []
    for step in steps:
        scopes = list(outer) + [(tuple(produced), steps)]
        saved = list(outer) + [(tuple(produced) + produced_keys(step), steps)]
        if isinstance(step, ContentStep):
            _check_rules(definition.key, step, scopes, saved)
        if isinstance(step, CardStep):
            _check_card(definition, step)
        if isinstance(step, ListStep):
            _check_scope(
                definition, step.steps, list(outer) + [(tuple(produced), steps)]
            )
        if isinstance(step, ReviewStep):
            for item in step.overrides:
                for leaf in leaves(item.when):
                    _check_leaf(definition.key, step.key, leaf, scopes)
            for key in step.required.named():
                if key not in produced:
                    raise CompileError(
                        definition.key,
                        step.key,
                        "required",
                        f"{key!r} is not produced earlier",
                    )
        produced.extend(produced_keys(step))


def _check_rules(
    form: str,
    step: ContentStep,
    scopes: Sequence[tuple[tuple[str, ...], Sequence[Step]]],
    saved: Sequence[tuple[tuple[str, ...], Sequence[Step]]],
) -> None:
    for leaf in leaves(step.when):
        _check_leaf(form, step.key, leaf, scopes)
    described = [item.description is not None for item in step.overrides]
    last = len(described) - described[::-1].index(True) if any(described) else 0
    for index, item in enumerate(step.overrides):
        known = scopes if index < last else saved
        for leaf in leaves(item.when):
            _check_leaf(form, step.key, leaf, known)


def _check_tokens(
    form: str, payload: Mapping[str, Any], definition: FormDefinition
) -> None:
    every = tuple(key for step in definition.steps for key in produced_keys(step))
    root = {name: value for name, value in payload.items() if name != "steps"}
    _check_texts(form, None, root, every)
    _check_step_texts(form, payload["steps"], definition.steps)


def _check_step_texts(
    form: str, written: Sequence[Mapping[str, Any]], steps: Sequence[Step]
) -> None:
    produced: list[str] = []
    for raw, step in zip(written, steps):
        nested = isinstance(step, ListStep)
        own = {
            name: value
            for name, value in raw.items()
            if not nested or name not in ("steps", "items")
        }
        _check_texts(form, step.key, own, (*produced, *produced_keys(step)))
        if isinstance(step, ListStep):
            item_keys = [key for child in step.steps for key in produced_keys(child)]
            items = {"items": raw.get("items") or {}}
            _check_texts(form, step.key, items, (*produced, *item_keys))
            _check_step_texts(form, raw["steps"], step.steps)
        produced.extend(produced_keys(step))


def _check_texts(
    form: str, step_key: str | None, node: Mapping[str, Any], known: Sequence[str]
) -> None:
    for path, words in written_texts(node):
        try:
            found = tokens(words)
        except TokenError as error:
            raise CompileError(form, step_key, path, str(error)) from None
        for token in found:
            problem = _token_problem(token, known)
            if problem:
                raise CompileError(form, step_key, path, problem)


def _token_problem(token: Token, known: Sequence[str]) -> str:
    if token.kind == "fact":
        return _fact_problem(token)
    if token.kind == "context":
        return _context_problem(token)
    if token.name not in known:
        closest = hint(token.name, known, lambda key: f"${{{token.kind}.{key}}}")
        return f"{token.written}: {token.name!r} is not produced earlier{closest}"
    if token.format and token.format not in TOKEN_FORMATS:
        closest = hint(token.format, TOKEN_FORMATS, lambda name: f":{name}")
        return (
            f"{token.written}: {token.format!r} is no format "
            f"({', '.join(TOKEN_FORMATS)}){closest}"
        )
    return ""


def _fact_problem(token: Token) -> str:
    names = global_catalog().facts
    if token.kind != "fact" or token.name in names:
        return ""
    return (
        f"{token.written} is no fact of app/core/global.yml"
        f"{fact_hint(token.name, names)}"
    )


def _context_problem(token: Token) -> str:
    if token.kind != "context" or context_entry(token.name) is not None:
        return ""
    closest = hint(
        token.name, global_catalog().context, lambda name: f"${{context.{name}}}"
    )
    return f"{token.written} is no context entry of app/core/global.yml{closest}"


def panel_group_of(step: Step) -> str | None:
    """The panel group a card or a list names, None for any other step."""
    if isinstance(step, (CardStep, ListStep)):
        return step.group
    return None


def _group_members(steps: Sequence[Step]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for step in steps:
        named = panel_group_of(step)
        if named:
            found.append((step.key, named))
        if isinstance(step, CardStep):
            found += [(step.key, field.group) for field in step.fields if field.group]
            found += [
                (step.key, held)
                for section in step.sections
                if (held := section.panel_group())
            ]
    return found


def card_screens_of(
    steps: Sequence[Step], group: str
) -> tuple[tuple[CardStep, Section], ...]:
    """Each card and its `group` section whose own screen draws what the root heading
    `group` lists, a list of that heading included, in the cards' order."""
    named = {step.key for step in steps if panel_group_of(step) == group}
    found: list[tuple[CardStep, Section]] = []
    for step in steps:
        if not isinstance(step, CardStep):
            continue
        for holder in step.sections:
            drawn = any(
                section.adds_to() in named
                for section in step.sections
                if section.key in holder.holds()
            )
            if holder.holds() and (holder.panel_group() == group or drawn):
                found.append((step, holder))
    return tuple(found)


def held_in_groups(steps: Sequence[Step]) -> tuple[tuple[str, str, When | None], ...]:
    """Each key a card `group` section holds, the `groups` entry it names and the
    rule that shows it: a section's keys and the list a `list` section draws."""
    found: list[tuple[str, str, When | None]] = []
    for step in steps:
        if not isinstance(step, CardStep):
            continue
        for group in step.sections:
            named = group.panel_group()
            if named is None:
                continue
            for section in step.sections:
                if section.key not in group.holds():
                    continue
                drawn = section.adds_to()
                keys = (*owned_keys(section), *((drawn,) if drawn else ()))
                found += [(key, named, group.when) for key in keys]
    return tuple(found)


def _check_panel_groups(definition: FormDefinition) -> None:
    form, groups = definition.key, definition.groups
    named: set[str] = set()
    for step_key, member_of in _group_members(definition.steps):
        if member_of not in groups:
            raise CompileError(
                form,
                step_key,
                "group",
                f"{member_of!r} is no entry of groups",
            )
        named.add(member_of)
    for step in definition.steps:
        if isinstance(step, ListStep) and _group_members(step.steps):
            raise CompileError(form, step.key, "group", "a list item names no group")
    produced = tuple(key for step in definition.steps for key in produced_keys(step))
    for group_key, group in groups.items():
        if group_key not in named:
            raise CompileError(
                form, None, f"groups.{group_key}", "no step or field names it"
            )
        for item in group.overrides:
            for leaf in leaves(item.when):
                _check_leaf(form, None, leaf, [(produced, definition.steps)])
        beside = group.button.beside if group.button else None
        if beside is not None and (beside == group_key or beside not in groups):
            raise CompileError(
                form,
                None,
                f"groups.{group_key}.button.beside",
                f"{beside!r} is no other entry of groups",
            )


def _check_modal(definition: FormDefinition, card: CardStep, section: Section) -> None:
    fields = section.inputs()
    if section.modal_components() > DiscordLimits.MODAL_INPUTS:
        raise CompileError(
            definition.key,
            card.key,
            "modal",
            f"a modal holds at most {DiscordLimits.MODAL_INPUTS} inputs",
        )
    if any(field.key is None for field in fields) and not section.keys.value:
        raise CompileError(
            definition.key,
            card.key,
            "keys",
            "inputs without a key need keys.value",
        )
    keyed = [field.key for field in fields if field.key]
    rule = TRANSFORMS.get(card.transform.name) if card.transform else None
    derived = rule is not None and rule.value_key == section.keys.value

    if (
        fields
        and len(keyed) == len(fields)
        and section.keys.value not in keyed
        and not derived
    ):
        raise CompileError(
            definition.key,
            card.key,
            "keys",
            "keys.value names none of the inputs",
        )


def _check_lists(definition: FormDefinition, card: CardStep) -> None:
    lists = {step.key for step in definition.steps if isinstance(step, ListStep)}
    for section in card.sections:
        if section.adds_to() and section.adds_to() not in lists:
            raise CompileError(
                definition.key,
                card.key,
                "list",
                f"{section.adds_to()!r} is no list of the form",
            )


def _check_card(definition: FormDefinition, card: CardStep) -> None:
    _check_lists(definition, card)
    state_keys = set(card.state_keys())
    drawn = {section.adds_to() for section in card.sections} - {""}
    for section in card.sections:
        _check_modal(definition, card, section)
    for section in card.sections:
        for leaf in leaves(section.when):
            if leaf.key not in state_keys | drawn:
                raise CompileError(
                    definition.key, card.key, "when", f"{leaf.key!r} unknown"
                )
    _check_groups(definition, card)
    _check_placement(definition, card)
    known = state_keys | {field.key for field in card.fields}
    drawn = {section.adds_to() for section in card.sections} - {""}
    spec = card.preview_spec()
    for name, keys, allowed in (
        ("required", card.required.named(), known | drawn),
        ("preview.required", spec.required.named() if spec else (), known),
        ("defaults", tuple(card.defaults), known),
    ):
        for key in keys:
            if key not in allowed:
                raise CompileError(definition.key, card.key, name, f"{key!r} unknown")
    _check_overrides(definition, card, state_keys)
    _check_default_overrides(definition, card, state_keys)
    for key in card.unlabelled():
        raise CompileError(
            definition.key,
            card.key,
            "fields",
            f"{key!r} is owned by no section, so it writes its own label",
        )
    _check_section_keys(definition, card, state_keys)


def _check_groups(definition: FormDefinition, card: CardStep) -> None:
    sections = {section.key: section for section in card.sections}
    for group in card.sections:
        for key in group.holds():
            held = sections.get(key)
            if held is None:
                raise CompileError(
                    definition.key, card.key, "sections", f"{key!r} is no section"
                )
            if held.holds():
                raise CompileError(
                    definition.key,
                    card.key,
                    "sections",
                    f"{key!r} is a group, and a group holds no group",
                )


def _check_overrides(
    definition: FormDefinition, card: CardStep, state_keys: set[str]
) -> None:
    for item in card.required.overrides:
        for leaf in leaves(item.when):
            if leaf.key not in state_keys:
                raise CompileError(
                    definition.key,
                    card.key,
                    "required.overrides",
                    f"{leaf.key!r} is no state key of the card",
                )


def _check_default_overrides(
    definition: FormDefinition, card: CardStep, state_keys: set[str]
) -> None:
    for item in card.default_overrides:
        for leaf in leaves(item.when):
            if leaf.key not in state_keys:
                raise CompileError(
                    definition.key,
                    card.key,
                    "default_overrides",
                    f"{leaf.key!r} is no state key of the card",
                )
        for key in item.defaults:
            if key not in card.defaults:
                raise CompileError(
                    definition.key,
                    card.key,
                    "default_overrides",
                    f"{key!r} has no default of the card's own to replace",
                )


def _check_placement(definition: FormDefinition, card: CardStep) -> None:
    optional = optional_sections(card, review_of(definition, card))
    for group in card.sections:
        pages = {key in optional for key in (group.key, *group.holds())}
        if group.holds() and len(pages) > 1:
            raise CompileError(
                definition.key,
                card.key,
                "sections",
                f"{group.key!r} holds sections of the essentials and of the "
                "optionals page",
            )


def _check_section_keys(
    definition: FormDefinition, card: CardStep, state_keys: set[str]
) -> None:
    looked_up = {key for section in card.sections for key in section.looked_up()}
    for section in card.sections:
        if section.image and section.image not in state_keys | looked_up:
            raise CompileError(
                definition.key,
                card.key,
                "image",
                f"{section.image!r} is no state key or lookup answer of the card",
            )
        about = section.about.keys() if section.about else ()
        unknown = [key for key in about if key not in state_keys | looked_up]
        if unknown or (about and not section.image):
            raise CompileError(
                definition.key,
                card.key,
                "about",
                f"{unknown or about!r} needs a picture and lookup answers of the card",
            )
        texted = section.texts_for()
        if texted and texted not in state_keys:
            raise CompileError(
                definition.key,
                card.key,
                "values_of",
                f"{texted!r} is no state key of the card",
            )
        for painted in section.painted():
            if painted not in state_keys:
                raise CompileError(
                    definition.key,
                    card.key,
                    "paints",
                    f"{painted!r} is no state key of the card",
                )


def _walk(steps: Sequence[Step]) -> list[Step]:
    found: list[Step] = []
    for step in steps:
        found.append(step)
        if isinstance(step, ListStep):
            found.extend(_walk(step.steps))
    return found


def _check_field_edit(definition: FormDefinition) -> None:
    for outer in definition.steps:
        if not isinstance(outer, ListStep):
            continue
        for inner in outer.steps:
            if isinstance(inner, CardStep) and inner.edit == "field":
                raise CompileError(
                    definition.key,
                    inner.key,
                    "edit",
                    "a card inside a list is edited whole, not by field",
                )


def _check_lookup_answers(definition: FormDefinition) -> None:
    for step in _walk(definition.steps):
        if not isinstance(step, TextStep):
            continue
        for path in step.lookup_answers.values():
            service, _, field = path.partition(".")
            if not service or not field or "." in field:
                raise CompileError(
                    definition.key,
                    step.key,
                    "lookup_answers",
                    "lookup_answers names service.field",
                )
        if step.image and step.image not in step.lookup_answers:
            raise CompileError(
                definition.key,
                step.key,
                "image",
                f"{step.image!r} is no lookup answer of the step",
            )
        about = step.about.keys() if step.about else ()
        unknown = [key for key in about if key not in step.lookup_answers]
        if unknown or (about and not step.image):
            raise CompileError(
                definition.key,
                step.key,
                "about",
                f"{unknown or about!r} needs a picture and lookup answers of the step",
            )


def _check_item_keys(definition: FormDefinition) -> None:
    for step in _walk(definition.steps):
        if not isinstance(step, ListStep):
            continue
        produced = {key for inner in step.steps for key in produced_keys(inner)}
        unique = step.items.unique_key() or ""
        if unique and unique not in produced:
            raise CompileError(
                definition.key, step.key, "unique.key", f"{unique!r} is no item key"
            )
        if step.search is not None and not picks_a_member(step.steps, unique):
            raise CompileError(
                definition.key,
                step.key,
                "search",
                "search finds an item by its member: unique.key is picked on a "
                "member select",
            )
        if step.remove == "item" and step.edit != "item":
            raise CompileError(
                definition.key,
                step.key,
                "remove",
                "a Remove beside each item needs edit: item",
            )
        if step.remove == "item" and step.items.min and not step.last_item_warning:
            raise CompileError(
                definition.key,
                step.key,
                "last_item_warning",
                "removing the last item of a required list turns it off: say so",
            )


def _check_registries(definition: FormDefinition) -> None:
    _check_field_edit(definition)
    _check_lookup_answers(definition)
    _check_item_keys(definition)
    for step in _walk(definition.steps):
        validations = list(_card_validations(step))
        if isinstance(step, TextStep) and step.validation:
            validations.append(step.validation)
        for validation in validations:
            registered = VALIDATORS.get(validation.name)
            declared = registered.params if registered else None
            _check_extension(
                definition.key,
                step.key,
                ("validation", "validator"),
                validation,
                declared,
            )
        transform = step.transform if isinstance(step, (TextStep, CardStep)) else None
        if transform:
            known = () if transform.name in TRANSFORMS else None
            _check_extension(
                definition.key, step.key, ("transform", "transform"), transform, known
            )
        for normalize in _normalizers(step):
            known = () if normalize.name in NORMALIZERS else None
            _check_extension(
                definition.key, step.key, ("normalize", "normalizer"), normalize, known
            )
        _check_uploads(definition.key, step)


def _check_uploads(form: str, step: Step) -> None:
    checked: list[tuple[bool, Extension]] = []
    if isinstance(step, TextStep) and step.validation:
        checked.append((False, step.validation))
    if isinstance(step, CardStep):
        checked += [
            (section.uploads(), validation)
            for section in step.sections
            for validation in section.validators()
        ]
        checked += [
            (True, validation)
            for section in step.sections
            for validation in section.checked_uploads()
        ]
    for uploads, validation in checked:
        reads_upload = "upload" in VALIDATORS[validation.name].needs
        if reads_upload and not uploads:
            raise CompileError(
                form, step.key, "validation", f"{validation.name} checks an upload"
            )
        if uploads and not reads_upload:
            raise CompileError(
                form,
                step.key,
                "validation",
                f"an upload is checked by a validator of uploads, not "
                f"{validation.name}",
            )


def _normalizers(step: Step) -> list[Extension]:
    found: list[Extension] = []
    if isinstance(step, TextStep) and step.normalize:
        found.append(step.normalize)
    if isinstance(step, ListStep) and step.items.unique and step.items.unique.normalize:
        found.append(step.items.unique.normalize)
    if isinstance(step, CardStep):
        for section in step.sections:
            found += [rule for rule in section.normalizers() if rule]
    return found


def _check_extension(
    form: str,
    step_key: str,
    named: tuple[str, str],
    reference: Extension,
    declared: Sequence[str] | None,
) -> None:
    field, kind = named
    if declared is None:
        raise CompileError(form, step_key, field, f"unknown {kind} {reference.name!r}")
    if set(reference.params) != set(declared):
        raise CompileError(
            form,
            step_key,
            field,
            f"{reference.name} takes the params {sorted(declared)}",
        )


def _card_validations(step: Step) -> list[Extension]:
    if not isinstance(step, CardStep):
        return []
    validations: list[Extension] = []
    for section in step.sections:
        validations += section.validators()
    return validations


def _section_components(section: Section) -> int:
    return 2 + section.controls_drawn() + int(section.pictured())


def _held_components(card: CardStep, group: Section) -> int:
    return sum(
        _section_components(section)
        for section in card.sections
        if section.key in group.holds()
    )


def _branches(card: CardStep, rules: Sequence[When] = ()) -> list[Scope | None]:
    keys = sorted(
        {leaf.key for section in card.sections for leaf in leaves(section.when)}
        | {leaf.key for rule in rules for leaf in leaves(rule)}
    )
    choices: list[list[Any]] = []
    for key in keys:
        options = options_for([card], key)
        if not options:
            return [None]

        values: list[Any] = [option.value for option in options]
        choices.append(values if key in card.defaults else [*values, None])
    combinations = list(product(*choices))
    if len(combinations) > FormConstants.CARD_BRANCHES_MAX:
        return [None]

    return [Scope(dict(zip(keys, combination))) for combination in combinations]


def _shown(card: CardStep, saved: bool, scope: Scope | None) -> list[Section]:
    return [
        section
        for section in card.sections
        if section.drawn(saved) and (scope is None or evaluate(section.when, scope))
    ]


def _page_components(page: Sequence[Section]) -> int:
    held = {key for group in page for key in group.holds()}
    return sum(
        _section_components(section) for section in page if section.key not in held
    )


def card_components(card: CardStep, back: bool = True) -> int:
    """How many components the card can take on Discord: the largest of the screens
    it draws (each page of a setup and the whole card of an edit) under each
    combination of the values its sections' rules read, so sections that never show
    together are never counted together, a group as the lines and the button it
    draws there (its own screen is counted by `group_components`); the frame counts
    its head, its step strip, its divider and its footer."""
    frame = 1 + 4 + 1 + 1 + 1
    optional = optional_sections(card)
    pages: list[list[Section]] = []
    for scope in _branches(card):
        setup = _shown(card, False, scope)
        pages.append([section for section in setup if section.key not in optional])
        pages.append([section for section in setup if section.key in optional])
        pages.append(_shown(card, True, scope))
    sections = max(_page_components(page) for page in pages)
    buttons = 2 + int(back) + int(card.previewed())
    rows = -(-buttons // DiscordLimits.BUTTONS_PER_ROW)
    return frame + sections + rows + buttons


def _panel_block_components(listed: ListStep | None) -> int:
    if listed is None:
        return 4
    previewed = any(
        isinstance(step, CardStep) and step.previewed() for step in listed.steps
    )
    return 4 + listed.items.max * (4 + int(previewed))


def group_components(
    card: CardStep, group: Section, lists: Mapping[str, ListStep] | None = None
) -> int:
    """How many components a group's own screen can take: the frame (its head, its
    step strip, its divider, its subtitle and its footer) and Back, around its
    sections, or around the panel's blocks and their closing divider on a collapsed
    group's, a list of `lists` one block per item at its most."""
    frame = 1 + 4 + 1 + 1 + 1 + 1
    if not group.collapsed_on_card():
        return frame + _held_components(card, group) + 2

    drawn = sum(
        _panel_block_components((lists or {}).get(section.adds_to()))
        for section in card.sections
        if section.key in group.holds()
    )
    return frame + drawn + 1 + 2


def cards_with_back(steps: Sequence[Step]) -> Iterator[tuple[CardStep, bool]]:
    """Every card of `steps` and of their lists, and whether Back may show on it."""
    for index, step in enumerate(steps):
        if isinstance(step, CardStep):
            yield step, any(before.type != "intro" for before in steps[:index])
        if isinstance(step, ListStep):
            yield from cards_with_back(step.steps)


def picks_a_member(steps: Sequence[Step], key: str) -> bool:
    """True when the step that produces `key` picks it on a member select."""
    return any(
        isinstance(step, CardStep)
        and any(
            section.picks_members() and key in owned_keys(section)
            for section in step.sections
        )
        for step in steps
    )


def _check_limits(definition: FormDefinition) -> None:
    for step in _walk(definition.steps):
        limit = ViewConstants.EDIT_BY_ITEM_MAX
        if isinstance(step, ListStep) and step.edit == "item":
            if step.items.max > limit:
                raise CompileError(
                    definition.key,
                    step.key,
                    "edit",
                    f"{step.items.max} items, at most {limit} items "
                    "can each carry an Edit",
                )
    lists = {
        listed.key: listed
        for listed in _walk(definition.steps)
        if isinstance(listed, ListStep)
    }
    for step, back in cards_with_back(definition.steps):
        screens = [("sections", card_components(step, back))]
        screens += [
            (f"{group.key}.sections", group_components(step, group, lists))
            for group in step.sections
            if group.holds()
        ]
        screens += [
            (f"{section.key}.max", section.screen_components())
            for section in step.sections
            if section.screen_components()
        ]
        for field, estimate in screens:
            if estimate > CV2_MAX_COMPONENTS:
                raise CompileError(
                    definition.key,
                    step.key,
                    field,
                    f"about {estimate} components, Discord allows {CV2_MAX_COMPONENTS}",
                )


class DefinitionRegistry:
    """The compiled forms of one source."""

    def __init__(self, source: DefinitionSource | None = None) -> None:
        self.source: DefinitionSource = source or DiskSource()
        self._definitions: dict[tuple[str, int], FormDefinition] = {}
        self._latest: dict[str, int] = {}

    def load_all(self) -> tuple[FormDefinition, ...]:
        """Compile every form the source lists; a bad one raises `CompileError`."""
        for key in self.source.list():
            self._register(compile_form(key, self.source.load(key)))
        return tuple(self._definitions.values())

    def _register(self, definition: FormDefinition) -> None:
        self._definitions[(definition.key, definition.version)] = definition
        self._latest[definition.key] = max(
            definition.version, self._latest.get(definition.key, 0)
        )

    def get(self, key: str, version: int | None = None) -> FormDefinition:
        """The definition of `key` at `version`, the latest when not given."""
        if key not in self._latest:
            self._register(compile_form(key, self.source.load(key)))
        return self._definitions[(key, version or self._latest[key])]


registry = DefinitionRegistry()
