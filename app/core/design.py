"""Keiko's design catalog, read once from `app/design/`: the tokens every screen is
drawn with, the components every screen is made of, the flows that join them and the
field and screen catalog of what each style is for."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic.config import JsonDict

from app.core.commands import REPOSITORY, Open, RefusedFile, strict_yaml
from app.core.tokens import hint

DESIGN = REPOSITORY / "app" / "design"
TOKENS = DESIGN / "tokens.yml"
COMPONENTS = DESIGN / "components"
FLOWS = DESIGN / "flows.yml"
STYLES = DESIGN / "styles.yml"

ColourName = Literal[
    "brand", "danger", "warning", "success", "muted", "gallery", "secondary"
]
PictureName = Literal["default", "nerd", "cake"]
TextRole = Literal[
    "title",
    "subtitle",
    "message_title",
    "block_heading",
    "label",
    "value",
    "secondary",
    "body",
    "list_item",
    "messages",
]
Markdown = Literal[
    "h2", "h3", "bold", "quote", "subtext", "dash", "code_bullets", "plain"
]
ButtonStyle = Literal["primary", "secondary", "success", "danger"]
SlotType = Literal["text", "image", "divider", "control", "buttons", "body"]
PickedAt = Literal["step", "section", "group", "response"]
Category = Literal["input", "feedback", "layout", "navigation", "overlay", "display"]

COMMENTS = {
    "docs": "Docs: read by people and agents; the bot ignores it.",
    "keiko": "Keiko: what the bot reads to draw; changing it changes the screen.",
    "interface": "Interface: the screen's contract, checked by the code and the tests.",
    "props": "Props: what you write in form.yml or copy.yml to get it.",
    "slots": "Slots: what appears on screen, top to bottom.",
    "variants": "Variants: the forms it takes, and what makes each appear.",
    "tests": "Tests: the rules it must keep, and the tests that guarantee them.",
    "source": "Source: the code that draws it.",
    "limits": "Limits: the most characters a setup's texts may hold.",
    "steps": "Steps: the screens of the flow, in the order the admin meets them.",
}
"""The one comment line a catalog file writes above each block, by the block's key:
the writer of the design page's edit tool writes it and the layout check asks it."""

_Model = TypeVar("_Model", bound=BaseModel)
_Named = TypeVar("_Named")


def _block(role: str, key: str) -> JsonDict:
    return {"role": role, "comment": COMMENTS[key]}


class DesignError(ValueError):
    """A catalog file its schema refuses, a name it reads that the catalog does not
    hold, or a component no file declares, naming the file and the closest name."""


class Node(BaseModel):
    """Base of the catalog's models: frozen, strict about unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ColorToken(Node):
    """One colour of the catalog and what it is for, a design token in the W3C
    format."""

    value: str = Field(
        alias="$value",
        pattern=r"^#[0-9A-F]{6}$",
        description="The colour as `#` and six upper-case hex digits, drawn as a "
        "card's accent, an embed's colour or a picture's paint.",
        examples=["#4F97F9"],
        json_schema_extra={"role": "visual"},
    )
    description: str = Field(
        alias="$description",
        description="What the colour is for, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )

    @property
    def hex(self) -> str:
        """The six hex digits of the colour, without its `#`."""
        return self.value.removeprefix("#")


class PaintToken(Node):
    """One colour of the pictures Keiko paints, solid or laid over what is under it,
    a design token in the W3C format."""

    value: str = Field(
        alias="$value",
        pattern=r"^#[0-9A-F]{6}([0-9A-F]{2})?$",
        description="The colour as `#` and six upper-case hex digits, and two more "
        "for how much it covers when what is under it shows through.",
        examples=["#1E2126", "#0E1014B4"],
        json_schema_extra={"role": "visual"},
    )
    description: str = Field(
        alias="$description",
        description="What the colour paints, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )

    @property
    def channels(self) -> tuple[int, ...]:
        """The red, green and blue of the colour, and its cover when it has one."""
        digits = self.value.removeprefix("#")
        return tuple(
            int(digits[start : start + 2], 16) for start in range(0, len(digits), 2)
        )


class Colors(Node):
    """Every colour Keiko draws with, by its role, each platform's and the
    pictures'."""

    type: Literal["color"] = Field(
        alias="$type",
        description="The W3C token type of every colour of the group.",
        json_schema_extra={"role": "identity"},
    )
    brand: ColorToken = Field(
        description="Keiko blue, the accent of every card and embed by default.",
        json_schema_extra={"role": "visual"},
    )
    danger: ColorToken = Field(
        description="The red of an error and of a question that deletes or removes.",
        json_schema_extra={"role": "visual"},
    )
    warning: ColorToken = Field(
        description="The yellow of a warning, when Keiko kept or changed something "
        "and nothing needs fixing.",
        json_schema_extra={"role": "visual"},
    )
    success: ColorToken = Field(
        description="The green of a report a member sent or answered, and of a "
        "resolved ticket.",
        json_schema_extra={"role": "visual"},
    )
    muted: ColorToken = Field(
        description="The grey of the step strip's next steps.",
        json_schema_extra={"role": "visual"},
    )
    gallery: ColorToken = Field(
        description="The accent of the design gallery's card.",
        json_schema_extra={"role": "visual"},
    )
    secondary: ColorToken = Field(
        description="Keiko's orange, the ring of a drawn level up when it gives no "
        "role.",
        json_schema_extra={"role": "visual"},
    )
    platforms: Open[ColorToken] = Field(
        description="The colour of each service Keiko posts a live notice about, by "
        "the name its command reads it under.",
        json_schema_extra={"role": "structure"},
    )
    paint: Open[PaintToken] = Field(
        description="The colours of the pictures Keiko paints, the profile, the "
        "ranking, the level up and the day's digest, by the name the painter reads "
        "each under.",
        json_schema_extra={"role": "structure"},
    )

    def by_name(self) -> dict[str, ColorToken]:
        """Each colour of a role, by its name."""
        return {
            "brand": self.brand,
            "danger": self.danger,
            "warning": self.warning,
            "success": self.success,
            "muted": self.muted,
            "gallery": self.gallery,
            "secondary": self.secondary,
        }


class ImageToken(Node):
    """One picture of Keiko and where it shows, a design token in the W3C format."""

    value: str = Field(
        alias="$value",
        description="The address Discord loads the picture from.",
        json_schema_extra={"role": "visual"},
    )
    description: str = Field(
        alias="$description",
        description="Where the picture shows, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )


class Images(Node):
    """Keiko's pictures, by the name a form's intro gives its `thumbnail`."""

    default: ImageToken = Field(
        description="Keiko's picture beside the title of every card by default.",
        json_schema_extra={"role": "visual"},
    )
    nerd: ImageToken = Field(
        description="Keiko with glasses, beside help, history, records and /setup.",
        json_schema_extra={"role": "visual"},
    )
    cake: ImageToken = Field(
        description="Keiko with a cake, beside the reminders of a member's day.",
        json_schema_extra={"role": "visual"},
    )


class Signs(Node):
    """The emoji that opens the title of an error and of a warning."""

    error: str = Field(
        description="The emoji before an error's title, on its red embed or card.",
        examples=["🚨"],
        json_schema_extra={"role": "visual"},
    )
    warning: str = Field(
        description="The emoji before a warning's title, on its yellow card.",
        examples=["⚠️"],
        json_schema_extra={"role": "visual"},
    )


class TextStyles(Node):
    """The Discord markdown each text style of a screen is written in."""

    title: Markdown = Field(
        description="The markdown of a card's title.",
        json_schema_extra={"role": "visual"},
    )
    subtitle: Markdown = Field(
        description="The markdown of a step's subtitle under the frame.",
        json_schema_extra={"role": "visual"},
    )
    message_title: Markdown = Field(
        description="The markdown of the title of a card Keiko tells outside a "
        "setup and a panel: a success, an error, a warning, a notice.",
        json_schema_extra={"role": "visual"},
    )
    block_heading: Markdown = Field(
        description="The markdown of a block's heading on the panel and the review.",
        json_schema_extra={"role": "visual"},
    )
    label: Markdown = Field(
        description="The markdown of a setting's label.",
        json_schema_extra={"role": "visual"},
    )
    value: Markdown = Field(
        description="The markdown of a setting's value under its label.",
        json_schema_extra={"role": "visual"},
    )
    secondary: Markdown = Field(
        description="The markdown of a footer, a badge or an operation's line.",
        json_schema_extra={"role": "visual"},
    )
    body: Markdown = Field(
        description="The markdown of a card's running text.",
        json_schema_extra={"role": "visual"},
    )
    list_item: Markdown = Field(
        description="The markdown of one item of a list.",
        json_schema_extra={"role": "visual"},
    )
    messages: Markdown = Field(
        description="The markdown of a field of several messages.",
        json_schema_extra={"role": "visual"},
    )


class ButtonLook(Node):
    """How one button of app/languages/buttons.yml looks wherever no row says
    otherwise."""

    style: ButtonStyle = Field(
        "secondary",
        description="The button's colour: blue `primary`, grey `secondary`, green "
        "`success` or red `danger`.",
        json_schema_extra={"role": "visual"},
    )
    emoji: str = Field(
        "",
        description="The emoji before the button's label: empty for none, "
        "`:name:` for one of Keiko's application emojis.",
        examples=["✏️", ":adicionar:"],
        json_schema_extra={"role": "visual"},
    )


class Limits(Node):
    """The most characters a text of a setup screen, or a line of Keiko's status, may
    hold."""

    description: int = Field(
        description="The most characters of a setup's description under its title, "
        "which the tests hold every setup to.",
        examples=[150],
        json_schema_extra={"role": "docs"},
    )
    step_line: int = Field(
        description="The most characters of the line under a step's subtitle, which "
        "the tests hold every step to.",
        examples=[100],
        json_schema_extra={"role": "docs"},
    )
    status: int = Field(
        description="The most characters of a line of Keiko's status on Discord, "
        "Discord's limit for a custom status, which the tests hold every line of "
        "app/core/presence.yml to in both languages.",
        examples=[128],
        json_schema_extra={"role": "docs"},
    )


class Rule(Node):
    """One rule of the design and the tests that guarantee it."""

    rule: str = Field(
        description="The rule in one or two sentences, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )
    by: tuple[str, ...] = Field(
        (),
        description="The tests that fail when the rule breaks, each "
        "`<test file>::<test function>`.",
        examples=[
            ["tests/behavioral/contracts/test_every_list_add_is_grey.py::test_x"]
        ],
        json_schema_extra={"role": "docs"},
    )


class TokensKeiko(Node):
    """The tokens the bot reads to draw every screen."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    colors: Colors = Field(
        description="The colours of every card, embed and picture Keiko draws.",
        json_schema_extra={"role": "structure"},
    )
    images: Images = Field(
        description="Keiko's pictures, by name.",
        json_schema_extra={"role": "structure"},
    )
    text_styles: TextStyles = Field(
        description="The markdown each text style of a screen is written in.",
        json_schema_extra={"role": "structure"},
    )
    signs: Signs = Field(
        description="The emoji before the title of an error and of a warning.",
        json_schema_extra={"role": "structure"},
    )
    buttons: Open[ButtonLook] = Field(
        description="How each button of app/languages/buttons.yml looks, by its "
        "name there.",
        json_schema_extra={"role": "structure"},
    )


class TokensInterface(Node):
    """What the tests hold every screen to: the limits of a setup's texts and the
    rules every screen keeps."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    limits: Limits = Field(
        description="How long a setup's description and a step's line may be.",
        json_schema_extra=_block("structure", "limits"),
    )
    tests: tuple[Rule, ...] = Field(
        (),
        description="The rules every screen keeps, each with the tests that guarantee "
        "it.",
        json_schema_extra=_block("structure", "tests"),
    )


class Tokens(Node):
    """`app/design/tokens.yml`: the foundations every component reads."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    keiko: TokensKeiko = Field(
        description="The colours, pictures, text styles, signs and button looks the "
        "bot draws with.",
        json_schema_extra=_block("structure", "keiko"),
    )
    interface: TokensInterface = Field(
        description="The limits and the rules the tests hold every screen to.",
        json_schema_extra=_block("structure", "interface"),
    )


class Action(Node):
    """One button of a component's row: its name, and a style or an emoji of its own
    in this row; or the place of the buttons a feature adds, which wear their own."""

    name: str = Field(
        "",
        description="The button's name in app/languages/buttons.yml, whose label and "
        "look it takes; an operator's own button, labelled in its code, when the row "
        "writes both its style and its emoji; left out for the place of a feature's "
        "buttons.",
        examples=["edit"],
        json_schema_extra={"role": "identity"},
    )
    style: ButtonStyle | None = Field(
        None,
        description="A colour of its own in this row; the button's look in "
        "tokens.yml when left out.",
        json_schema_extra={"role": "visual"},
    )
    emoji: str | None = Field(
        None,
        description="An emoji of its own in this row, empty for none; the button's "
        "look in tokens.yml when left out.",
        json_schema_extra={"role": "visual"},
    )
    feature: bool = Field(
        False,
        description="Marks the place of the buttons a feature adds to the row, each "
        "in the look its copy writes, in place of a button of the catalog.",
        json_schema_extra={"role": "structure"},
    )
    description: str = Field(
        "",
        description="When the button shows or what it does, as the design page says "
        "it.",
        json_schema_extra={"role": "docs"},
    )

    @model_validator(mode="after")
    def _a_button_or_the_place_of_a_features(self) -> Action:
        if self.feature and (self.name or self.style or self.emoji is not None):
            raise ValueError("the place of a feature's buttons names no button or look")
        if not self.feature and not self.name:
            raise ValueError("a row's button names its button of buttons.yml")
        return self


class ActionGroup(Node):
    """One row of a component's buttons, by the name the code reads it under."""

    group: str = Field(
        description="The row's name, unique in its component, as the code reads it.",
        examples=["below"],
        json_schema_extra={"role": "identity"},
    )
    items: tuple[Action, ...] = Field(
        description="The row's buttons, in order.",
        json_schema_extra={"role": "structure"},
    )


class ComponentTokens(Node):
    """The colour and the picture the bot draws the component's card with."""

    color: ColourName | None = Field(
        description="The colour of the component's card, by its name in tokens.yml; "
        "null when the code picks it among the colours, as `notes` says.",
        json_schema_extra={"role": "visual"},
    )
    image: PictureName | None = Field(
        description="Keiko's picture beside the component's title, by its name in "
        "tokens.yml; null when it has no picture of its own.",
        json_schema_extra={"role": "visual"},
    )


class ComponentKeiko(Node):
    """What the bot reads to draw the component: its colour, its picture and its
    rows of buttons."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    tokens: ComponentTokens = Field(
        description="The colour and the picture of the component's card.",
        json_schema_extra={"role": "structure"},
    )
    actions: tuple[ActionGroup, ...] = Field(
        description="The component's rows of buttons, each its buttons in order.",
        json_schema_extra={"role": "structure"},
    )


class ComponentDocs(Node):
    """What people and agents read about the component, which the bot never reads."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    title: str = Field(
        description="The component's name on the design page.",
        examples=["Messages field"],
        json_schema_extra={"role": "docs"},
    )
    category: Category = Field(
        description="The kind of piece the component is: an input, a feedback, a "
        "layout, a navigation, an overlay or a display.",
        json_schema_extra={"role": "docs"},
    )
    description: str = Field(
        description="What the component is and how it draws, in a few sentences.",
        json_schema_extra={"role": "docs"},
    )
    when_to_use: str = Field(
        description="What the component is used for.",
        json_schema_extra={"role": "docs"},
    )
    do: tuple[str, ...] = Field(
        (),
        description="What to do when a form uses the component.",
        json_schema_extra={"role": "docs"},
    )
    dont: tuple[str, ...] = Field(
        (),
        description="What never to do with the component.",
        json_schema_extra={"role": "docs"},
    )
    notes: str = Field(
        description="What the code decides and the page cannot change.",
        json_schema_extra={"role": "docs"},
    )
    open_questions: tuple[str, ...] = Field(
        (),
        description="Where the code and the design system disagree today, each a "
        "question for the owner, never a fix.",
        json_schema_extra={"role": "docs"},
    )


class Prop(Node):
    """Where a form picks the component: a step or section `type`, or a key."""

    name: PickedAt = Field(
        description="Where in a form the component is picked: a step, a card "
        "section, a root group or a Response block.",
        json_schema_extra={"role": "identity"},
    )
    type: str = Field(
        "",
        description="The step or section `type` that picks the component.",
        examples=["messages"],
        json_schema_extra={"role": "identity"},
    )
    key: str = Field(
        "",
        description="The key that picks the component where no `type` does.",
        examples=["card"],
        json_schema_extra={"role": "identity"},
    )


class Slot(Node):
    """One part of the component's screen, top to bottom, and the style its text
    takes."""

    name: str = Field(
        description="The part's name, unique in its component.",
        examples=["title"],
        json_schema_extra={"role": "identity"},
    )
    type: SlotType = Field(
        description="What the part is: a text, an image, a divider, a control, "
        "buttons or the body other components fill.",
        json_schema_extra={"role": "identity"},
    )
    style: TextRole | None = Field(
        None,
        description="The text style a text part is written in, from tokens.yml, as "
        "the design page says it.",
        json_schema_extra={"role": "docs"},
    )
    content: tuple[str, ...] = Field(
        (),
        description="The copy keys the part's words come from.",
        examples=[["texts.setup_frame.title"]],
        json_schema_extra={"role": "docs"},
    )
    description: str = Field(
        "",
        description="What the part shows, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )


class Variant(Node):
    """One way the component draws, and the keys or facts that select it."""

    name: str = Field(
        description="The variant's name, unique in its component.",
        examples=["paused"],
        json_schema_extra={"role": "identity"},
    )
    props: tuple[str, ...] = Field(
        (),
        description="The YAML keys a form writes to draw this way, as the design page "
        "lists them.",
        examples=[["max"]],
        json_schema_extra={"role": "docs"},
    )
    facts: tuple[str, ...] = Field(
        (),
        description="The facts whose value draws this way, as the design page lists "
        "them.",
        examples=[["global.facts.feature_state"]],
        json_schema_extra={"role": "docs"},
    )
    description: str = Field(
        description="How the component draws this way, as the design page says it.",
        json_schema_extra={"role": "docs"},
    )


class Source(Node):
    """The code that draws the component, and the copy it draws."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    entry: str = Field(
        "",
        description="When the engine draws the component unasked, for one no form "
        "picks.",
        json_schema_extra={"role": "docs"},
    )
    files: tuple[str, ...] = Field(
        description="The functions that draw the component, each "
        "`<module path>:<function>`.",
        examples=[["app/forms/form/form.py:delete_screen"]],
        json_schema_extra={"role": "docs"},
    )
    content: tuple[str, ...] = Field(
        (),
        description="Every copy key the component's words come from, its slots' among "
        "them, in the order the design page lists them.",
        examples=[["commands.responses.delete"]],
        json_schema_extra={"role": "docs"},
    )


class ComponentInterface(Node):
    """The component's contract: where a form picks it, its parts, its variants, its
    rules and its code, checked by the loader and the tests."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    props: tuple[Prop, ...] = Field(
        (),
        description="Where a form picks the component; none when only the engine "
        "draws it.",
        json_schema_extra=_block("structure", "props"),
    )
    slots: tuple[Slot, ...] = Field(
        description="The component's parts, top to bottom.",
        json_schema_extra=_block("structure", "slots"),
    )
    variants: tuple[Variant, ...] = Field(
        description="The ways the component draws, by name.",
        json_schema_extra=_block("structure", "variants"),
    )
    tests: tuple[Rule, ...] = Field(
        (),
        description="The component's rules, each with the tests that guarantee it.",
        json_schema_extra=_block("structure", "tests"),
    )
    source: Source = Field(
        description="The functions that draw the component and the copy it draws.",
        json_schema_extra=_block("structure", "source"),
    )


class Component(Node):
    """`app/design/components/<id>.yml`: one piece every screen is made of; its name
    is its file's name."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    name: str = Field(
        description="The component's id, the name of its file without `.yml`.",
        examples=["messages"],
        json_schema_extra={"role": "identity"},
    )
    docs: ComponentDocs = Field(
        description="What people and agents read about the component.",
        json_schema_extra=_block("structure", "docs"),
    )
    keiko: ComponentKeiko = Field(
        description="What the bot reads to draw the component.",
        json_schema_extra=_block("structure", "keiko"),
    )
    interface: ComponentInterface = Field(
        description="The component's contract, checked by the code and the tests.",
        json_schema_extra=_block("structure", "interface"),
    )

    @model_validator(mode="after")
    def _each_name_once(self) -> Component:
        _unique([group.group for group in self.keiko.actions], "keiko.actions")
        _unique([slot.name for slot in self.interface.slots], "interface.slots")
        _unique([one.name for one in self.interface.variants], "interface.variants")
        named = [key for slot in self.interface.slots for key in slot.content]
        missing = [key for key in named if key not in self.interface.source.content]
        if missing:
            raise ValueError(
                f"interface.source.content lists no {', '.join(missing)}, which a "
                "slot's content names"
            )
        return self

    def action_groups(self) -> dict[str, tuple[Action, ...]]:
        """The component's rows of buttons, each by its name."""
        return {group.group: group.items for group in self.keiko.actions}

    def variant(self, name: str) -> Variant:
        """The variant `name` of the component."""
        return next(one for one in self.interface.variants if one.name == name)


class FlowStep(Node):
    """One screen of a flow: the component that draws it and what happens there."""

    component: str = Field(
        description="The id of the component that draws the screen.",
        examples=["dialog_delete"],
        json_schema_extra={"role": "identity"},
    )
    description: str = Field(
        description="What the screen shows or what the admin does there, as the "
        "design page says it.",
        json_schema_extra={"role": "docs"},
    )


class FlowDocs(Node):
    """What people and agents read about a flow."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    title: str = Field(
        description="The flow's name on the design page.",
        examples=["Disable"],
        json_schema_extra={"role": "docs"},
    )
    description: str = Field(
        description="What the flow is for and how it goes, in a few sentences.",
        json_schema_extra={"role": "docs"},
    )


class FlowInterface(Node):
    """A flow's screens, each drawn by a component the loader checks, and its
    rules."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    steps: tuple[FlowStep, ...] = Field(
        description="The flow's screens in the order the admin meets them.",
        json_schema_extra=_block("structure", "steps"),
    )
    tests: tuple[Rule, ...] = Field(
        (),
        description="The flow's rules, each with the tests that guarantee it.",
        json_schema_extra=_block("structure", "tests"),
    )


class Flow(Node):
    """One flow: the screens an admin walks through, in order, and its rules."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    name: str = Field(
        description="The flow's id, unique in the file.",
        examples=["disable"],
        json_schema_extra={"role": "identity"},
    )
    docs: FlowDocs = Field(
        description="What people and agents read about the flow.",
        json_schema_extra=_block("structure", "docs"),
    )
    interface: FlowInterface = Field(
        description="The flow's screens and its rules.",
        json_schema_extra=_block("structure", "interface"),
    )


class Flows(Node):
    """`app/design/flows.yml`: the flows that join the components into journeys."""

    flows: tuple[Flow, ...] = Field(
        description="Every flow, each with its id.",
        json_schema_extra={"role": "structure"},
    )

    @model_validator(mode="after")
    def _each_flow_once(self) -> Flows:
        _unique([flow.name for flow in self.flows], "flows")
        return self


class FieldStyle(Node):
    """One style a field draws its data in, why, and when a new command picks it."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    name: str = Field(
        description="The data the style draws, as the field and screen catalog names "
        "it.",
        examples=["A channel, a role, a member"],
        json_schema_extra={"role": "docs"},
    )
    component: str = Field(
        description="The id of the component that draws the style.",
        examples=["field"],
        json_schema_extra={"role": "identity"},
    )
    on_step: str = Field(
        description="How a setup step draws the data.",
        json_schema_extra={"role": "docs"},
    )
    on_review: str = Field(
        description="How the review and the panel read the data.",
        json_schema_extra={"role": "docs"},
    )
    why: str = Field(
        description="Why the data reads best in this style.",
        json_schema_extra={"role": "docs"},
    )
    proven_by: str = Field(
        description="The forms and keys that draw the style today.",
        json_schema_extra={"role": "docs"},
    )
    when_to_use: str = Field(
        description="When a new command picks the style for its data.",
        json_schema_extra={"role": "docs"},
    )


class ReviewPattern(Node):
    """One way a review draws its blocks, why, and the commands that draw it."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    name: str = Field(
        description="The pattern's letter and name.",
        examples=["A. One block, an emoji on each label"],
        json_schema_extra={"role": "identity"},
    )
    commands: tuple[str, ...] = Field(
        description="The commands whose review draws the pattern, each as the code "
        "names it.",
        json_schema_extra={"role": "docs"},
    )
    why: str = Field(
        description="Why the review draws its blocks this way.",
        json_schema_extra={"role": "docs"},
    )
    description: str = Field(
        description="What the review draws in this pattern.",
        json_schema_extra={"role": "docs"},
    )


class StylesDocs(Node):
    """The field and screen catalog, what each style a field draws in is for."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    description: str = Field(
        description="Why two fields of one command may look different on purpose, "
        "and how a new command reads the catalog.",
        json_schema_extra={"role": "docs"},
    )
    fields: tuple[FieldStyle, ...] = Field(
        description="Each style in use, by the data it draws.",
        json_schema_extra={"role": "structure"},
    )
    colons: str = Field(
        description="When a value follows its label after a colon and when it reads "
        "under the bare label.",
        json_schema_extra={"role": "docs"},
    )
    reviews: tuple[ReviewPattern, ...] = Field(
        description="The ways a review draws its blocks.",
        json_schema_extra={"role": "structure"},
    )
    panel: str = Field(
        description="How the panel draws its review's blocks.",
        json_schema_extra={"role": "docs"},
    )
    by_design: tuple[str, ...] = Field(
        (),
        description="The screens that differ from one command to another on purpose.",
        json_schema_extra={"role": "docs"},
    )
    drifts: tuple[str, ...] = Field(
        (),
        description="Where a command draws otherwise than its style today, left for a "
        "later round, never fixed silently.",
        json_schema_extra={"role": "docs"},
    )


class Styles(Node):
    """`app/design/styles.yml`: the field and screen catalog, what each style a
    field draws in is for, so a new command picks the style that fits its data."""

    model_config = ConfigDict(json_schema_extra={"in_order": True})

    docs: StylesDocs = Field(
        description="The field and screen catalog, which the bot never reads.",
        json_schema_extra=_block("structure", "docs"),
    )


def _unique(names: list[str], where: str) -> None:
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise ValueError(f"{where} names {', '.join(twice)} more than once")


@dataclass(frozen=True)
class Catalog:
    """The tokens, every component and every flow, by id, the field and screen
    catalog, and the tokens' colours, pictures and text styles, by name."""

    tokens: Tokens
    components: Mapping[str, Component]
    flows: Mapping[str, Flow]
    styles: Styles
    colours: Mapping[str, ColorToken]
    pictures: Mapping[str, ImageToken]
    text: Mapping[str, Markdown]


@cache
def catalog() -> Catalog:
    """The catalog, read once and strictly, every name it reads checked."""
    tokens = _read(TOKENS, Tokens)
    components = {}
    for path in sorted(COMPONENTS.glob("*.yml")):
        found = _read(path, Component)
        _check(found, tokens, path)
        components[path.stem] = found
    flows = {flow.name: flow for flow in _read(FLOWS, Flows).flows}
    _check_flows(flows, components, _name(FLOWS))
    styles = _read(STYLES, Styles)
    _check_styles(styles, components, _name(STYLES))
    return Catalog(
        tokens,
        MappingProxyType(components),
        MappingProxyType(flows),
        styles,
        MappingProxyType(tokens.keiko.colors.by_name()),
        MappingProxyType(dict(tokens.keiko.images)),
        MappingProxyType(dict(tokens.keiko.text_styles)),
    )


def tokens() -> Tokens:
    """The tokens every component reads."""
    return catalog().tokens


def component(name: str) -> Component:
    """The component `name`, refused naming its file and the closest id."""
    path = COMPONENTS / f"{name}.yml"
    return _named(catalog().components, name, "component", path)


def row(name: str, row_name: str) -> tuple[Action, ...]:
    """The buttons of the row `row_name` of the component `name`, in order, refused
    naming the component's file and its closest row."""
    path = COMPONENTS / f"{name}.yml"
    return _named(component(name).action_groups(), row_name, "row", path)


def button(name: str) -> ButtonLook:
    """How the button `name` of app/languages/buttons.yml looks wherever no row says
    otherwise, refused naming the closest button."""
    return _named(tokens().keiko.buttons, name, "button", TOKENS)


def look(name: str, row_name: str, button_name: str) -> ButtonLook:
    """How the button `button_name` of the row `row_name` of the component `name`
    looks: the style and the emoji the row gives it, else its button's; a row that
    gives both needs no button of app/languages/buttons.yml."""
    placed = row(name, row_name)
    found = next((one for one in placed if one.name == button_name), None)
    if found is None:
        closest = hint(button_name, [one.name for one in placed], str)
        path = _name(COMPONENTS / f"{name}.yml")
        raise DesignError(
            f"{path}: keiko.actions.{row_name} has no {button_name!r}{closest}"
        )

    if found.style is not None and found.emoji is not None:
        return ButtonLook(style=found.style, emoji=found.emoji)

    token = button(button_name)
    return ButtonLook(
        style=token.style if found.style is None else found.style,
        emoji=token.emoji if found.emoji is None else found.emoji,
    )


def component_accent(name: str) -> str | None:
    """The six hex digits of the accent of the component `name`, none when its code
    picks it."""
    found = component(name).keiko.tokens.color
    return colour(found) if found is not None else None


def component_picture(name: str) -> str:
    """The address of Keiko's picture beside the title of the component `name`,
    empty when it has none of its own."""
    found = component(name).keiko.tokens.image
    return picture(found) if found is not None else ""


def colour(name: ColourName) -> str:
    """The six hex digits of the colour `name`, refused naming the closest colour."""
    return _named(catalog().colours, name, "colour", TOKENS).hex


def platform_colour(name: str) -> str:
    """The six hex digits of the colour of the platform `name`, refused naming the
    closest platform."""
    return _named(tokens().keiko.colors.platforms, name, "platform", TOKENS).hex


def paint(name: str) -> tuple[int, int, int]:
    """The red, green and blue of the solid picture colour `name`, refused naming
    the closest colour of the pictures, or when it lets what is under it show."""
    red, green, blue, *cover = _paint(name).channels
    if cover:
        raise DesignError(
            f"{_name(TOKENS)}: the paint {name!r} is laid over; read it with paint_over"
        )
    return red, green, blue


def paint_over(name: str) -> tuple[int, int, int, int]:
    """The red, green, blue and cover of the picture colour `name` laid over what is
    under it, refused naming the closest colour of the pictures, or when it is
    solid."""
    channels = _paint(name).channels
    if len(channels) != 4:
        raise DesignError(
            f"{_name(TOKENS)}: the paint {name!r} is solid; read it with paint"
        )
    red, green, blue, cover = channels
    return red, green, blue, cover


def _paint(name: str) -> PaintToken:
    return _named(tokens().keiko.colors.paint, name, "paint", TOKENS)


def picture(name: PictureName) -> str:
    """The address of Keiko's picture `name`, refused naming the closest picture."""
    return _named(catalog().pictures, name, "picture", TOKENS).value


def markdown_of(role: TextRole) -> Markdown:
    """The Discord markdown the text style `role` is written in, refused naming the
    closest style."""
    return _named(catalog().text, role, "text role", TOKENS)


def _named(found: Mapping[str, _Named], name: str, kind: str, path: Path) -> _Named:
    shown = found.get(name)
    if shown is None:
        closest = hint(name, found, str)
        raise DesignError(f"{_name(path)}: no {kind} {name!r}{closest}")
    return shown


def _read(path: Path, model: type[_Model]) -> _Model:
    name = _name(path)
    try:
        document = strict_yaml(path.read_text(encoding="utf-8"), name)
        return model.model_validate(document)
    except RefusedFile as error:
        raise DesignError(str(error)) from None
    except ValidationError as error:
        raise DesignError(f"{name}: {error}") from None


def _check(found: Component, tokens: Tokens, path: Path) -> None:
    name = _name(path)
    if found.name != path.stem:
        raise DesignError(
            f"{name}: name is {found.name!r}; a component's name is its file's, "
            f"{path.stem!r}"
        )
    for row, buttons in found.action_groups().items():
        for index, button in enumerate(buttons):
            whole = button.style is not None and button.emoji is not None
            if (
                not button.feature
                and not whole
                and button.name not in tokens.keiko.buttons
            ):
                closest = hint(button.name, tokens.keiko.buttons, str)
                raise DesignError(
                    f"{name}: keiko.actions.{row}[{index}] names the button "
                    f"{button.name!r}, which app/design/tokens.yml does not hold"
                    f"{closest}"
                )


def _check_flows(
    flows: Mapping[str, Flow], components: Mapping[str, Component], name: str
) -> None:
    for flow, found in flows.items():
        for index, step in enumerate(found.interface.steps):
            if step.component not in components:
                closest = hint(step.component, components, str)
                raise DesignError(
                    f"{name}: flows.{flow}.interface.steps[{index}] names the "
                    f"component {step.component!r}, which no file of "
                    f"app/design/components declares{closest}"
                )


def _check_styles(
    styles: Styles, components: Mapping[str, Component], name: str
) -> None:
    for index, style in enumerate(styles.docs.fields):
        if style.component not in components:
            closest = hint(style.component, components, str)
            raise DesignError(
                f"{name}: docs.fields[{index}] names the component "
                f"{style.component!r}, which no file of app/design/components "
                f"declares{closest}"
            )


def _name(path: Path) -> str:
    return str(
        path.relative_to(REPOSITORY) if path.is_relative_to(REPOSITORY) else path
    )
