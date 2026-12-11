"""Keiko's embeds and cards, and the copy blocks each one reads."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import discord
from pydantic import Field, PrivateAttr, model_validator

from app.constants import Style as constants
from app.core import app_emojis, design, i18n, images, markdown
from app.core.commands import Open, Text
from app.core.conditions import Override, Scope, When, evaluate
from app.core.facts import Facts
from app.core.i18n import CopyBlock, CopyError, CopyText, MessageAction
from app.core.utils import fill, parse_locale


class FieldOverride(Override):
    """The value a stacked field draws while a rule holds, in place of its own."""

    value: CopyText | None = Field(
        None,
        description="The value drawn while the rule holds; `$name` marks a fact the "
        "code passes.",
        json_schema_extra={"role": "copy"},
    )


class ResponseField(CopyBlock):
    """One stacked field of a response embed: its title, and its value when the copy
    writes it."""

    title: CopyText = Field(
        description="The field's name, drawn in bold above its value.",
        examples=[{"en-us": "Command", "pt-br": "Comando"}],
        json_schema_extra={"role": "copy"},
    )
    value: CopyText | None = Field(
        None,
        description="A value the copy writes itself, drawn whenever the code gives "
        "none (the how-to field of /support); absent, the code gives the value.",
        json_schema_extra={"role": "copy"},
    )
    empty: CopyText | None = Field(
        None,
        description="The value drawn while the code has none to give (a /report "
        "ticket without attachments); absent, such a field is left out.",
        json_schema_extra={"role": "copy"},
    )
    overrides: tuple[FieldOverride, ...] = Field(
        (),
        description="The value drawn while a rule on the facts holds, the first item "
        "whose rule holds winning (the link check's feature line in each state of "
        "the feature).",
        json_schema_extra={"role": "conditions"},
    )
    lines: Open[CopyText] = Field(
        default_factory=dict,
        description="Line templates the code picks from to compose the value, keyed "
        "by what each says (the reasons of the link check).",
        json_schema_extra={"role": "copy"},
    )


class ResponseAnswers(CopyBlock):
    """The two buttons of a question that asks now or later, in place of Confirm and
    Cancel."""

    now: CopyText = Field(
        description="The blue button that runs it now.",
        examples=[{"en-us": "Yes", "pt-br": "Sim"}],
        json_schema_extra={"role": "copy"},
    )
    later: CopyText = Field(
        description="The grey button that leaves it for later.",
        examples=[{"en-us": "Later", "pt-br": "Depois"}],
        json_schema_extra={"role": "copy"},
    )


class TypedConfirmation(CopyBlock):
    """The words an admin types in a modal before a question that cannot be undone
    goes ahead."""

    title: CopyText = Field(
        description="The modal's title.",
        examples=[
            {"en-us": "Reset the Server's XP", "pt-br": "Zerar o XP do Servidor"}
        ],
        json_schema_extra={"role": "copy"},
    )
    label: CopyText = Field(
        description="The label of the modal's text input, naming the words to type.",
        json_schema_extra={"role": "copy"},
    )
    phrase: CopyText = Field(
        description="The words to type, in each language; what the admin types is "
        "compared with them ignoring case and the spaces around, and other words "
        "leave the question as it was, its buttons still there.",
        examples=[{"en-us": "reset xp", "pt-br": "zerar xp"}],
        json_schema_extra={"role": "copy"},
    )


class ResponseOverride(Override):
    """What a response draws while a rule holds, in place of its own title,
    description or closing note."""

    title: CopyText | None = Field(
        None,
        description="The title drawn while the rule holds; absent keeps the block's.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The description drawn while the rule holds; absent keeps the "
        "block's.",
        json_schema_extra={"role": "copy"},
    )
    info: CopyText | None = Field(
        None,
        description="The closing note of the card drawn while the rule holds; absent "
        "keeps the block's.",
        json_schema_extra={"role": "copy"},
    )
    caption: CopyText | None = Field(
        None,
        description="The text under the card's picture drawn while the rule holds; "
        "absent keeps the block's.",
        json_schema_extra={"role": "copy"},
    )
    answers: ResponseAnswers | None = Field(
        None,
        description="The question's two buttons while the rule holds; absent keeps "
        "the block's.",
        json_schema_extra={"role": "structure"},
    )
    typed: TypedConfirmation | None = Field(
        None,
        description="The words typed before the question's yes goes ahead while the "
        "rule holds; absent keeps the block's.",
        json_schema_extra={"role": "behavior"},
    )


class Response(CopyBlock):
    """One embed Keiko answers with, drawn by `response_embed`: an answer, a
    `ConfirmActionView` question or the confirmation of a panel aside, which `card`
    draws as a Components V2 card through `response_card` instead."""

    title: CopyText = Field(
        description="The embed's title, with one leading emoji; `$name` marks a value "
        "the code fills.",
        examples=[{"en-us": "🏓 Pong!", "pt-br": "🏓 Pong!"}],
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The embed's body; `$name` marks a value the code fills; absent, "
        "the embed has no body (the /report ticket, whose fields say it all).",
        examples=[
            {"en-us": "I answered in $ping ms.", "pt-br": "Respondi em $ping ms."}
        ],
        json_schema_extra={"role": "copy"},
    )
    media: str | None = Field(
        None,
        description="A picture or GIF the answer shows: the embed's picture, sent with "
        "its message, or on a `card` full width right under the title and the body: a "
        "file under `app/assets/`, or the name its locale files share (`intros/x.gif` "
        "for `intros/x.pt-br.gif` and `intros/x.en-us.gif`), the reader's locale "
        "picked and Portuguese when that locale has none; none when left out.",
        examples=["intros/ping_woof.gif"],
        json_schema_extra={"role": "visual"},
    )
    info: CopyText | None = Field(
        None,
        description="The note that closes the card, after a divider and above its "
        "footer; `$name` marks a fact the code passes; absent draws none, and only a "
        "block with `card` writes it.",
        examples=[
            {
                "en-us": "🔎 To see every member, click **See all** below!",
                "pt-br": "🔎 Para ver todos, clique em **Ver todos** abaixo!",
            }
        ],
        json_schema_extra={"role": "copy"},
    )
    tone: Literal["default", "warning", "danger"] = Field(
        "default",
        description="The embed's colour: Keiko's blue, the yellow of a warning, for "
        "a message that tells the admin Keiko changed what they did (a mention taken "
        "out of a text), or the red of a question whose yes cannot be undone, whose "
        "yes is red too.",
        json_schema_extra={"role": "visual"},
    )
    card: bool = Field(
        False,
        description="Asks the question as a Components V2 card like Keiko's other "
        "cards, its title and text beside Keiko's picture and its buttons in a row "
        "below it, instead of an embed (a panel aside's confirmation, the question a "
        "save asks).",
        json_schema_extra={"role": "visual"},
    )
    answers: ResponseAnswers | None = Field(
        None,
        description="The question's two buttons when it asks now or later, a blue "
        "now and a grey later in place of the green Confirm and the red Cancel (the "
        "question a setup's save asks); only a block with `card` writes it.",
        json_schema_extra={"role": "structure"},
    )
    typed: TypedConfirmation | None = Field(
        None,
        description="A modal the question's yes opens, where the admin types the "
        "words before it goes ahead; absent, the yes goes ahead at once; only a block "
        "with `card` writes it.",
        json_schema_extra={"role": "behavior"},
    )
    caption: CopyText | None = Field(
        None,
        description="The text right under the card's picture, or under its body when "
        "it sends none, with no divider between them; `$name` marks a fact the code "
        "passes; absent, or filled to nothing, draws none, and only a block with "
        "`card` writes it.",
        examples=[
            {
                "en-us": "Now you've got the $given_role role!",
                "pt-br": "Agora você recebeu o cargo $given_role!",
            }
        ],
        json_schema_extra={"role": "copy"},
    )
    footer: CopyText | None = Field(
        None,
        description="The closing subtext line: absent draws the standard /report "
        "line, null draws none, a text draws that text, `$name` marking a fact the "
        "code passes, and none when it fills to nothing.",
        json_schema_extra={"role": "copy"},
    )
    empty: CopyText | None = Field(
        None,
        description="The body drawn instead of `description` while there is nothing "
        "to list (the /setup permissions report).",
        json_schema_extra={"role": "copy"},
    )
    overrides: tuple[ResponseOverride, ...] = Field(
        (),
        description="The title or description drawn while a rule on the facts holds, "
        "the first item whose rule holds winning (the link check, once it would block "
        "the message).",
        json_schema_extra={"role": "conditions"},
    )
    lines: Open[CopyText] = Field(
        default_factory=dict,
        description="Line templates the code repeats into the body, keyed by what "
        "each says (one line per category).",
        json_schema_extra={"role": "copy"},
    )
    fields: Open[ResponseField] = Field(
        default_factory=dict,
        description="The stacked fields below the body, drawn in the order written, "
        "keyed by the value the code gives each.",
        json_schema_extra={"role": "structure"},
    )
    actions: tuple[MessageAction, ...] = Field(
        (),
        description="The buttons the message carries that do what its text tells the "
        "reader to do by hand (its footer's `/suporte`), in the order of the design "
        "catalog's `message_actions` row; none when left out.",
        examples=[["support"]],
        json_schema_extra={"role": "behavior"},
    )

    @model_validator(mode="after")
    def _info_closes_a_card(self) -> Response:
        written = [self.info, *(override.info for override in self.overrides)]
        if not self.card and any(note is not None for note in written):
            raise ValueError("`info` closes a card: the block writes `card: true`")
        answered = [self.answers, *(override.answers for override in self.overrides)]
        if not self.card and any(answers is not None for answers in answered):
            raise ValueError("`answers` label a card's buttons: write `card: true`")
        captions = [self.caption, *(override.caption for override in self.overrides)]
        if not self.card and any(caption is not None for caption in captions):
            raise ValueError("`caption` sits under a card's picture: `card: true`")
        typed = [self.typed, *(override.typed for override in self.overrides)]
        if not self.card and any(words is not None for words in typed):
            raise ValueError("`typed` confirms a card's question: `card: true`")
        return self

    _media_files: dict[str, Path] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _media_inside_the_assets(self) -> Response:
        if self.media is not None:
            self._media_files = i18n.media_files(self.media)
        return self

    def media_path(self, locale: str | discord.Locale) -> str:
        """The file of the answer's picture in `locale`, Portuguese's when that locale
        has none, empty when the block declares none."""
        if self.media is None:
            return ""

        return str(i18n.media_in(self._media_files, parse_locale(locale)))


class ErrorOverride(Override):
    """What an error says while a rule holds, in place of its own words."""

    title: CopyText | None = Field(
        None,
        description="The title drawn while the rule holds; absent keeps the error's.",
        json_schema_extra={"role": "copy"},
    )
    message: CopyText | None = Field(
        None,
        description="The message drawn while the rule holds; absent keeps the error's.",
        json_schema_extra={"role": "copy"},
    )


class ErrorBlock(CopyBlock):
    """One error, named by its block: a red embed through `response_error_embed`, or
    the plain line of the forms' `error_message`."""

    title: CopyText = Field(
        description="The error's title, without an emoji: the embed adds 🚨.",
        examples=[{"en-us": "Invalid Date", "pt-br": "Data Inválida"}],
        json_schema_extra={"role": "copy"},
    )
    message: CopyText = Field(
        description="What went wrong and how to recover; `$name` marks a value the "
        "code fills.",
        json_schema_extra={"role": "copy"},
    )
    refusal: Literal["embed", "field"] = Field(
        "embed",
        description="How a form tells the error when it refuses what the admin "
        "did: `embed`, the red embed under 🚨; `field`, the message alone on a plain "
        "line under the screen, with no title, no red and no report line.",
        examples=["field"],
        json_schema_extra={"role": "visual"},
    )
    actions: tuple[MessageAction, ...] = Field(
        (),
        description="The buttons the error carries that do what its message tells the "
        "reader to do by hand (`/reportar`, `/suporte`, Editar on the item a refusal "
        "names), in the order of the design catalog's `message_actions` row; none "
        "when left out.",
        examples=[["report_problem", "support"]],
        json_schema_extra={"role": "behavior"},
    )
    overrides: tuple[ErrorOverride, ...] = Field(
        (),
        description="The title or message drawn while a rule on the facts the code "
        "passes holds, the first item whose rule holds winning (an item already on "
        "the list, once its Editar sits under the line).",
        json_schema_extra={"role": "conditions"},
    )


def said_by_buttons(actions: Sequence[MessageAction]) -> bool:
    """Whether a message's buttons already offer the way out its closing line
    names, Reportar o problema or Suporte, so the message draws no closing line."""
    return any(action in ("report_problem", "support") for action in actions)


def is_field_refusal(error_key: str) -> bool:
    """Whether the error block `error_key` declares that a form tells it on a plain
    line under the screen."""
    return error_block(error_key).refusal == "field"


def error_line(
    error_key: str, locale: str | discord.Locale, *, facts: Facts | None = None
) -> str:
    """The message of an error block alone, as a form tells a field refusal: the
    override its `facts` choose in place and its `$name`s filled from them."""
    named = error_key if "." in error_key else f"errors.{error_key}"
    block, values = i18n.resolved(named, ErrorBlock, facts)
    return fill(block.message.get(parse_locale(locale)), **values)


def error_block(error_key: str) -> ErrorBlock:
    """The error block a command names `<key>.ui.errors.<name>` and a shared one by its
    bare name."""
    named = error_key if "." in error_key else f"errors.{error_key}"
    return i18n.block(named, ErrorBlock)


class AnnouncementDefaults(CopyBlock):
    """Keiko's own announcement, posted where the admin wrote none."""

    title: Text = Field(
        description="The announcement's title, an admin template: `{user}`, "
        "`{server}` and `{date}` are filled like in what the admin writes.",
        examples=[{"en-us": "🎉 Hooray, {user}!", "pt-br": "🎉 Viva, {user}!"}],
        json_schema_extra={"role": "copy"},
    )
    description: Text = Field(
        description="The announcement's body, an admin template like the title; "
        "several bodies separated by `;` are picked at random, one per post.",
        json_schema_extra={"role": "copy"},
    )
    footer: Text | None = Field(
        None,
        description="The announcement's footer, an admin template like the title.",
        json_schema_extra={"role": "copy"},
    )


class Announcement(CopyBlock):
    """What a command posts in a server channel through `announcement_embed`: the
    labels around the content, and Keiko's own content where the admin wrote none."""

    fields: Open[CopyText] = Field(
        default_factory=dict,
        description="The label of each inline field, keyed by the value the code "
        "gives it (a live's game, a video's tags).",
        json_schema_extra={"role": "copy"},
    )
    samples: Open[CopyText] = Field(
        default_factory=dict,
        description="The sample a preview draws while there is no real content yet, "
        "keyed by the part it stands for (title, game, description).",
        json_schema_extra={"role": "copy"},
    )
    defaults: AnnouncementDefaults | None = Field(
        None,
        description="Keiko's own title and description, posted while the admin "
        "wrote none (a celebration).",
        json_schema_extra={"role": "structure"},
    )
    message: Text | None = Field(
        None,
        description="Keiko's own message, posted above the announcement while the "
        "admin keeps the default (a live or a video notice), an admin template filled "
        "like what the admin writes.",
        examples=[
            {
                "en-us": "It's live! {stream_link}",
                "pt-br": "Está ao vivo! {link_da_live}",
            }
        ],
        json_schema_extra={"role": "copy"},
    )


class CardRowOverride(Override):
    """What a card row draws while a rule holds, in place of its own body."""

    description: CopyText | None = Field(
        None,
        description="The body drawn while the rule holds; absent keeps the row's.",
        json_schema_extra={"role": "copy"},
    )


class CardRow(CopyBlock):
    """One row of a card: a block of text with its control beside or under it."""

    title: CopyText | None = Field(
        None,
        description="The row's heading, drawn above its body (a setting's name).",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The row's body; `$name` marks a value the code fills ($value, "
        "$prefix).",
        json_schema_extra={"role": "copy"},
    )
    placeholder: CopyText | None = Field(
        None,
        description="The placeholder of the select drawn under the row.",
        json_schema_extra={"role": "copy"},
    )
    when: When | None = Field(
        None,
        description="Draws the row only while the rule on the facts the code passes "
        "holds; absent, the row always shows.",
        examples=[{"key": "global.facts.feature_state", "is": "active"}],
        json_schema_extra={"role": "conditions"},
    )
    overrides: tuple[CardRowOverride, ...] = Field(
        (),
        description="The body drawn while a rule on the facts the code passes holds, "
        "the first item whose rule holds winning.",
        json_schema_extra={"role": "conditions"},
    )


class CardOverride(Override):
    """What a card draws while a rule holds, in place of its own title, intro or
    note."""

    title: CopyText | None = Field(
        None,
        description="The title drawn while the rule holds; absent keeps the card's.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The intro drawn while the rule holds; absent keeps the card's.",
        json_schema_extra={"role": "copy"},
    )
    note: CopyText | None = Field(
        None,
        description="The note drawn while the rule holds; absent keeps the card's.",
        json_schema_extra={"role": "copy"},
    )


class Card(CopyBlock):
    """One Components V2 card a command draws through `card_header`, or `card_head`
    when it shows its `media`, then `card_row` and `card_footer`."""

    place: CopyText | None = Field(
        None,
        description="The subtext line above the title that says where the screen "
        "lives, for a screen a message's button opens away from its home; none when "
        "left out.",
        examples=[
            {
                "en-us": "`${context.commands.setup}` › Permissions",
                "pt-br": "`${context.commands.setup}` › Permissões",
            }
        ],
        json_schema_extra={"role": "copy"},
    )
    title: CopyText = Field(
        description="The card's `## title`, with one emoji.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The intro under the title.",
        json_schema_extra={"role": "copy"},
    )
    note: CopyText | None = Field(
        None,
        description="The subtext line under the intro; `$name` marks a value the code "
        "fills ($page, $pages).",
        json_schema_extra={"role": "copy"},
    )
    media: str | None = Field(
        None,
        description="A picture or GIF the card shows where `media_place` says, sent "
        "with the card's message or drawn from the link Keiko keeps of it: a file "
        "under `app/assets/`, or the name its locale files share (`intros/x.gif` for "
        "`intros/x.pt-br.gif` and `intros/x.en-us.gif`), the reader's locale picked "
        "and Portuguese when that locale has none; none when left out.",
        examples=["intros/help_truques.gif"],
        json_schema_extra={"role": "visual"},
    )
    media_place: Literal["title", "thumbnail", "text"] = Field(
        "title",
        description="Where the card shows its `media`: `title`, full width right under "
        "the title and the intro; `thumbnail`, small beside the title, in place of the "
        "card's own picture; `text`, full width under the card's text, where its "
        "command draws it.",
        examples=["thumbnail"],
        json_schema_extra={"role": "visual"},
    )
    footer: CopyText | None = Field(
        None,
        description="The card's closing subtext line: absent draws the standard "
        "/report line, null draws none, a text draws that text.",
        json_schema_extra={"role": "copy"},
    )
    overrides: tuple[CardOverride, ...] = Field(
        (),
        description="The title, intro or note drawn while a rule on the facts holds, "
        "the first item whose rule holds winning (the dashboard once everything is "
        "configured).",
        json_schema_extra={"role": "conditions"},
    )
    rows: Open[CardRow] = Field(
        default_factory=dict,
        description="The card's rows, keyed by what each row shows.",
        json_schema_extra={"role": "structure"},
    )

    _media_files: dict[str, Path] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _media_inside_the_assets(self) -> Card:
        if self.media is None and "media_place" in self.model_fields_set:
            raise ValueError("`media_place` places the card's `media`: write one")
        if self.media is not None:
            self._media_files = i18n.media_files(self.media)
        return self

    def media_path(self, locale: str | discord.Locale) -> str:
        """The file of the card's picture in `locale`, Portuguese's when that locale
        has none, empty when the card declares none."""
        if self.media is None:
            return ""

        return str(i18n.media_in(self._media_files, parse_locale(locale)))


def standard_footer(locale: str | discord.Locale) -> str:
    """The standard /report line that closes Keiko's embeds and cards, with its
    bullet: the one text every form step also falls back to."""
    return i18n.standard_footer().get(parse_locale(locale))


def with_footer(embed: discord.Embed, footer: str) -> discord.Embed:
    """Close the embed with `footer` as its last subtext line, under its fields when
    it has some, where markdown renders as it never does in an embed footer."""
    if not footer:
        return embed

    line = markdown.secondary(_bulleted(footer))
    if embed.fields:
        embed.add_field(name=constants.BLANK_FIELD_NAME, value=line, inline=False)
    else:
        embed.description = (
            f"{embed.description}\n\n{line}" if embed.description else line
        )
    return embed


def base_embed(
    title: str, description: str, thumbnail: str | None = None, footer: str = ""
) -> discord.Embed:
    """Standard Keiko embed: the brand colour, beside `thumbnail`, Keiko's nerd
    picture when None and no picture when empty, optional bullet footer."""
    embed = discord.Embed(
        title=title,
        description=description,
        color=int(design.colour("brand"), base=16),
    )
    shown = design.picture("nerd") if thumbnail is None else thumbnail
    embed.set_thumbnail(url=shown or None)
    with_footer(embed, footer)
    return embed


def response_embed(
    multilang_key: str,
    locale: str | discord.Locale,
    color: int | discord.Colour | None = None,
    image: bool = False,
    *,
    facts: Facts | None = None,
    fields: Mapping[str, Any] | None = None,
    empty: bool = False,
    thumbnail: str = "",
    inline: bool = False,
    pictured: bool = True,
) -> discord.Embed:
    """The embed of the Response block `multilang_key`: the overrides its `facts`
    choose in place, its `$name`s filled from them, its fields from `fields`, its
    picture from the file `response_files` gives while its message may carry a file
    (`pictured`), closed by the footer its copy decides."""
    copy, values = i18n.resolved(multilang_key, Response, facts)
    language = parse_locale(locale)
    body = _description(copy, empty, multilang_key)
    embed = discord.Embed(
        color=color or _tone_color(copy),
        title=fill(copy.title.get(language), **values),
        description=fill(body.get(language), **values) if body else None,
    )
    _add_fields(embed, copy, fields or {}, language, values, inline, multilang_key)

    if thumbnail or image:
        embed.set_thumbnail(url=thumbnail or design.picture("default"))
    if copy.media and pictured:
        embed.set_image(url=f"attachment://{Path(copy.media_path(language)).name}")
    if not said_by_buttons(copy.actions):
        written = "footer" in copy.model_fields_set
        with_footer(embed, _footer(copy.footer, written, locale))
    return embed


def response_files(
    multilang_key: str, locale: str | discord.Locale, *, pictured: bool = True
) -> tuple[images.Asset, ...]:
    """The files the embed of the Response block `multilang_key` draws its picture
    from, which its message sends: the one of `locale`, none when it declares none
    or its message may carry no file (`pictured`)."""
    path = i18n.block(multilang_key, Response).media_path(locale) if pictured else ""
    return (images.Asset(path, Path(path).name, path),) if path else ()


def _tone_color(copy: Response) -> int:
    tone: design.ColourName = "brand" if copy.tone == "default" else copy.tone
    return int(design.colour(tone), 16)


def response_card(
    multilang_key: str,
    locale: str | discord.Locale,
    image: bool = False,
    *,
    facts: Facts | None = None,
    thumbnail: str = "",
    component: str = "question",
    attachment: discord.File | None = None,
    notes: Sequence[str] = (),
) -> NamedCard:
    """The Components V2 card of the Response block `multilang_key`, drawn as the
    design catalog's `component` (a question unless told otherwise): its title and
    body, beside `thumbnail`, which its screen names as its own, or, when `image`,
    the component's picture, the picture its copy declares (`media`) and the one
    `attachment` carries under them, its caption right under that picture (or under
    the body without one), the `notes` the code filled in one block after a divider,
    its closing note after a divider and the footer its copy decides, with the
    overrides its `facts` choose in place, in the component's accent, a warning's
    yellow or a danger's red; the title is a screen's heading when the block asks a
    question (`card`), and a message's smaller one otherwise; the message sends
    `attachment` and the files of the card it returns with it."""
    copy, values = i18n.resolved(multilang_key, Response, facts)
    language = parse_locale(locale)
    body = copy.description
    tone = copy.tone if copy.tone != "default" else None
    card = component_frame(component, tone)
    frame = card.container
    card_header(
        frame,
        fill(copy.title.get(language), **values),
        fill(body.get(language), **values) if body else "",
        thumbnail or (design.component_picture(component) if image else ""),
        small=not copy.card,
    )
    card = card_media(card, copy.media_path(language))

    if attachment is not None:
        card_image(frame, attachment)
    caption = fill(copy.caption.get(language), **values) if copy.caption else ""
    if caption.strip():
        frame.add_item(discord.ui.TextDisplay(caption))
    if notes:
        card_row(frame, "\n".join(notes))
    if copy.info:
        card_row(frame, fill(copy.info.get(language), **values))
    footer = _footer(copy.footer, "footer" in copy.model_fields_set, locale)
    footer = fill(footer, **values)
    if footer and not said_by_buttons(copy.actions):
        card_footer(frame, _bulleted(footer))
    return replace(card, thumbnail=thumbnail) if thumbnail else card


def card_image(frame: discord.ui.Container[Any], file: discord.File) -> None:
    """The picture `file` carries, full width in the card, read from the file the
    card's message sends (`attachment://<name>`), never uploaded anywhere else."""
    frame.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media=file.uri)))


def announcement_embed(
    title: str | None,
    message: str | None,
    footer: str | None = None,
    image: str | None = None,
    *,
    copy: str = "",
    locale: str | discord.Locale = "en-us",
    fields: Mapping[str, Any] | None = None,
    url: str | None = None,
    colour: int | discord.Colour | None = None,
    thumbnail: str = "",
    author: str = "",
    author_url: str = "",
) -> discord.Embed:
    """What a command posts in a server channel: the account it is about above the
    title, the content, its picture and footer, and inline `fields` labelled by the
    Announcement block `copy`."""
    embed = discord.Embed(
        title=title,
        color=colour or int(design.colour("brand"), base=16),
        description=message,
        url=url,
    )

    if author:
        embed.set_author(name=author, url=author_url or None)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    if footer:
        embed.set_footer(text=f"• {footer}")
    if fields:
        labels = _announcement(copy).fields
        language = parse_locale(locale)
        for name, value in fields.items():
            if name not in labels:
                raise CopyError(f"{copy}.fields writes no {name}")
            if value not in (None, ""):
                embed.add_field(name=labels[name].get(language), value=value)

    embed.set_image(url=image)

    return embed


def takes_files(channel: Any) -> bool:
    """Whether Keiko may attach a file to what it sends in `channel` of a server."""
    me = channel.guild.me if channel.guild is not None else None
    return me is not None and bool(channel.permissions_for(me).attach_files)


def platform_logo(embed: discord.Embed, platform: str) -> discord.File:
    """Draw `platform`'s logo (`<platform>.png` under `Style.PLATFORM_LOGOS_ROOT`)
    beside the name `embed` shows above its title; the logo's file, which the message
    sends along."""
    logo = constants.PLATFORM_LOGOS_ROOT / f"{platform}.png"
    embed.set_author(
        name=embed.author.name,
        url=embed.author.url,
        icon_url=f"attachment://{logo.name}",
    )
    return discord.File(logo, filename=logo.name)


@dataclass(frozen=True)
class PlatformLink:
    """Where an announcement's content airs on a streaming platform: the platform,
    which names the logo beside the account the embed names (`<platform>.png` under
    `Style.PLATFORM_LOGOS_ROOT`) and the application emoji of the link button (the
    bot's own emoji uploaded under that name), the link, the button's label and the
    link buttons drawn after it (`beside`)."""

    platform: str
    url: str
    label: str
    beside: tuple[discord.ui.Item[discord.ui.View], ...] = ()

    def button(self) -> discord.ui.Button[discord.ui.View]:
        """The link button under the announcement, with the platform's application
        emoji once one was uploaded under its name."""
        return discord.ui.Button(
            style=discord.ButtonStyle.link,
            label=self.label,
            url=self.url,
            emoji=app_emojis.named(self.platform),
        )

    def view(self) -> discord.ui.View:
        """The row under the announcement: its link button, then the ones beside it."""
        view: discord.ui.View = discord.ui.View(timeout=None)
        for item in (self.button(), *self.beside):
            view.add_item(item)
        return view

    def logo(self, embed: discord.Embed) -> discord.File:
        """Draw the platform's logo beside the account `embed` names above its title;
        the logo's file, which the message sends along."""
        return platform_logo(embed, self.platform)

    async def post(
        self,
        channel: Any,
        content: str | None,
        embed: discord.Embed,
        mentions: discord.AllowedMentions,
    ) -> discord.Message:
        """Post `content` over `embed` in `channel` with the link buttons under them
        and, where the channel takes files, the logo beside the account."""
        view = self.view()
        attaches = takes_files(channel)
        logo = {"file": self.logo(embed)} if attaches and embed.author.name else {}
        message: discord.Message = await channel.send(
            content=content,
            embed=embed,
            view=view,
            allowed_mentions=mentions,
            **logo,
        )
        return message


def response_error_embed(
    error_key: str,
    locale: str | discord.Locale,
    footer: bool = True,
    *,
    facts: Facts | None = None,
) -> discord.Embed:
    """The red embed of an error block: a command's `<key>.ui.errors.<name>`, or the
    name of a shared one; its `$name`s filled from `facts`."""
    named = error_key if "." in error_key else f"errors.{error_key}"
    block, values = i18n.resolved(named, ErrorBlock, facts)
    language = parse_locale(locale)
    sign = design.tokens().keiko.signs.error

    embed = discord.Embed(
        color=int(design.colour("danger"), base=16),
        title=f"{sign} {fill(block.title.get(language), **values)}",
        description=fill(block.message.get(language), **values),
    )
    if footer and not said_by_buttons(block.actions):
        with_footer(embed, standard_footer(locale))

    return embed


def response_error_card(
    error_key: str,
    locale: str | discord.Locale,
    *,
    facts: Facts | None = None,
    warning: bool = False,
) -> NamedCard:
    """The card of an error block, drawn as the design catalog's `error_card`: the
    same title and message `response_error_embed` draws, closed by the standard
    line, in the component's accent under 🚨, or Keiko's yellow warning under ⚠️
    when `warning`."""
    named = error_key if "." in error_key else f"errors.{error_key}"
    block, values = i18n.resolved(named, ErrorBlock, facts)
    language = parse_locale(locale)
    signs = design.tokens().keiko.signs
    sign = signs.warning if warning else signs.error
    return message_card(
        "error_card",
        f"{sign} {fill(block.title.get(language), **values)}",
        fill(block.message.get(language), **values),
        "" if said_by_buttons(block.actions) else standard_footer(locale),
        "warning" if warning else None,
    )


def message_card(
    component: str,
    title: str,
    description: str,
    footer: str = "",
    tone: design.ColourName | None = None,
    notes: Sequence[str] = (),
) -> NamedCard:
    """A message's card, drawn as the design catalog's `component` in its accent
    unless `tone` names another colour: its title, under the smaller heading every
    message Keiko tells outside a setup and a panel wears, its text, then its `notes`
    in one block under a divider, closed by `footer` when there is one."""
    card = component_frame(component, tone)
    card_header(card.container, title, description, small=True)
    if notes:
        card_row(card.container, "\n".join(notes))
    if footer:
        card_footer(card.container, footer)
    return card


@dataclass(frozen=True)
class CardCopy:
    """The texts of one Card block in one language: its overrides chosen, its `$name`s
    filled, the closing line its footer decides, and the file of its picture and
    where the card shows it."""

    title: str
    description: str
    note: str
    footer: str
    place: str = ""
    media: str = ""
    media_place: str = "title"


def card_copy(
    key: str, locale: str | discord.Locale, facts: Facts | None = None
) -> CardCopy:
    """The texts of the Card block `key`, with the overrides `facts` choose and its
    `$name`s filled from them, and the file of its picture in `locale`."""
    card, values = i18n.resolved(key, Card, facts)
    language = parse_locale(locale)
    note = fill(card.note.get(language), **values) if card.note else ""
    return CardCopy(
        title=fill(card.title.get(language), **values),
        description=fill(card.description.get(language), **values),
        note=note,
        footer=card_footer_text(card, locale),
        place=card.place.get(language) if card.place else "",
        media=card.media_path(language),
        media_place=card.media_place,
    )


def card_row_text(key: str, locale: str | discord.Locale, facts: Facts) -> str:
    """The body of the CardRow block `key`, with the override `facts` choose and its
    `$name`s filled from them."""
    row, values = i18n.resolved(key, CardRow, facts)
    return fill(row.description.get(parse_locale(locale)), **values)


def card_rows_shown(key: str, facts: Facts) -> tuple[str, ...]:
    """The rows of the Card block `key` whose `when` holds for `facts`, in the order
    its copy writes them."""
    card = i18n.block(key, Card)
    scope = Scope(dict(facts))
    return tuple(name for name, row in card.rows.items() if evaluate(row.when, scope))


def card_frame(accent: discord.Colour | None = None) -> discord.ui.Container[Any]:
    """The frame of a card, in the house colour unless told otherwise."""
    return discord.ui.Container(accent_colour=accent or _colour("brand"))


@dataclass(frozen=True)
class CardScreen:
    """The screen behind a card drawn outside the form engine, read like a form's:
    the design catalog's component that draws it, in no setup frame, holding no part
    of a form, the six hex digits of the colour it is drawn in when it is not its
    component's accent (`color`), and the picture beside its title when it is not
    its component's (`thumbnail`)."""

    component: str
    frame: None = None
    components: tuple[()] = ()
    color: str | None = None
    thumbnail: str = ""


@dataclass(frozen=True)
class NamedCard:
    """A card drawn outside the form engine, the design catalog's component it is
    drawn as, the colour it is drawn in when not that component's accent, the
    picture beside its title when not that component's, and the files its message
    carries for the pictures it draws from them."""

    container: discord.ui.Container[Any]
    component: str
    color: str | None = None
    thumbnail: str = ""
    files: tuple[images.Asset, ...] = ()

    def screen(self) -> CardScreen:
        """The screen its message keeps, naming its component, its colour and its
        picture."""
        return CardScreen(self.component, color=self.color, thumbnail=self.thumbnail)


def component_frame(component: str, tone: design.ColourName | None = None) -> NamedCard:
    """The frame of a card drawn as the design catalog's `component`, in that
    component's accent unless `tone` names another colour."""
    color = design.colour(tone) if tone else None
    shown = color or design.component_accent(component)
    accent = discord.Colour(int(shown, 16)) if shown else None
    return NamedCard(card_frame(accent), component, color)


class CardMessage(discord.ui.LayoutView):
    """A Components V2 message of one card drawn outside the form engine and the
    rows under it, keeping the screen that names the card's component, as the form
    engine's `Drawing` does, and the files the message carries for its card."""

    def __init__(
        self,
        card: NamedCard,
        *rows: discord.ui.Item[Any],
        timeout: float | None = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.screen = card.screen()
        self.files = card.files
        self.add_item(card.container)
        for row in rows:
            self.add_item(row)


def picture_link(
    media: str, *, lasting: bool = False
) -> tuple[str, tuple[images.Asset, ...]]:
    """Where a card draws the picture at `media` from, and the files its message
    carries for it: the link Keiko keeps of it, or the file itself while Keiko keeps
    none and always on a message that stays in a channel (`lasting`), which outlives
    any link."""
    asset = images.Asset(media, Path(media).name, media)
    link = "" if lasting else images.shelved(asset.key)
    if link:
        return link, ()

    if not lasting:
        images.shelve_later(asset)
    return f"attachment://{asset.filename}", (asset,)


def card_media(
    card: NamedCard, media: str, *, lasting: bool = False, pictured: bool = True
) -> NamedCard:
    """`card` with the picture at `media` full width under what it holds, from where
    `picture_link` says, its file kept for the message; `card` as it is when `media`
    is empty or its message may carry no file (`pictured`)."""
    if not media or not pictured:
        return card

    drawn, files = picture_link(media, lasting=lasting)
    card.container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(drawn)))
    return replace(card, files=(*card.files, *files))


def card_head(
    card: NamedCard,
    copy: CardCopy,
    picture: str,
    *,
    lasting: bool = False,
    pictured: bool = True,
) -> NamedCard:
    """`card` with the head its copy writes: the title and the intro beside
    `picture`, or beside the copy's `media` when it places it on the `thumbnail`,
    and that `media` full width under them when it places it on the `title`, while
    its message may carry a file (`pictured`); one placed under the `text` is left
    for the command to draw."""
    if pictured and copy.media and copy.media_place == "thumbnail":
        picture, files = picture_link(copy.media, lasting=lasting)
        card = replace(card, thumbnail=picture, files=(*card.files, *files))
    card_header(card.container, copy.title, copy.description, picture)
    media = copy.media if copy.media_place == "title" else ""
    return card_media(card, media, lasting=lasting, pictured=pictured)


def sent_files(files: Sequence[images.Asset]) -> dict[str, Any]:
    """The keywords of a send whose message carries `files`, a fresh upload of each;
    none when it carries none."""
    return {"files": [asset.file() for asset in files]} if files else {}


def edited_files(files: Sequence[images.Asset]) -> dict[str, Any]:
    """The keywords of an edit whose message must carry `files` in place of the ones
    it carried; none when it needs none, which keeps what it carried."""
    return {"attachments": [asset.file() for asset in files]} if files else {}


def card_pictures() -> tuple[images.Asset, ...]:
    """Every picture a Card block or a Response block drawn as a card (`card`)
    declares, in each locale, to be kept uploaded before a card asks for it."""
    cards = [block for block in i18n.blocks(Response) if block.card]
    blocks: list[Card | Response] = [*i18n.blocks(Card), *cards]
    paths = {
        block.media_path(locale)
        for block in blocks
        for locale in i18n.locales()
        if block.media is not None
    }
    return tuple(images.Asset(path, Path(path).name, path) for path in sorted(paths))


def _colour(name: design.ColourName) -> discord.Colour:
    return discord.Colour(int(design.colour(name), 16))


def whole_words(heading: str) -> str:
    """`heading` with each hyphen inside a word joined to the word after it, so
    Discord breaks the line before a hyphenated word, never after its hyphen."""
    return re.sub(r"(?<=\w)-(?=\w)", f"-{constants.WORD_JOINER}", heading)


def card_header(
    frame: discord.ui.Container[Any],
    title: str,
    intro: str = "",
    thumbnail: str = "",
    note: str = "",
    *,
    small: bool = False,
    place: str = "",
) -> None:
    """The title block, its intro and a secondary note, with a picture beside it: a
    screen's title, or a message's smaller title when `small`, under the secondary
    line that says where the screen lives when it has a `place`."""
    if place:
        frame.add_item(discord.ui.TextDisplay(markdown.secondary(place)))
    shown = whole_words(title)
    lines = [markdown.message_title(shown) if small else markdown.title(shown)]
    if intro:
        lines.append(markdown.body(intro))
    if note:
        lines.append(markdown.secondary(note))
    if thumbnail:
        frame.add_item(
            discord.ui.Section(*lines, accessory=discord.ui.Thumbnail(thumbnail))
        )
        return

    for line in lines:
        frame.add_item(discord.ui.TextDisplay(line))


def chosen_picture(choice: str, guild: Any, custom: str = "") -> str:
    """The picture a message Keiko posts wears beside its title, as the admin chose
    it: the server's icon for `server` (none while the server has no icon), the
    `custom` image they uploaded for `custom`, and none for anything else."""
    if choice == "server" and guild.icon is not None:
        return str(guild.icon.url)

    return custom if choice == "custom" else ""


def card_row(
    frame: discord.ui.Container[Any],
    body: str,
    accessory: discord.ui.Button[Any] | discord.ui.Thumbnail[Any] | None = None,
    separated: bool = True,
) -> None:
    """One block of text with its button or its picture beside it, under a separator
    by default, never a second one right under another."""
    last = frame.children[-1] if frame.children else None
    if separated and not isinstance(last, discord.ui.Separator):
        frame.add_item(discord.ui.Separator())
    if accessory is None:
        frame.add_item(discord.ui.TextDisplay(body))
        return

    frame.add_item(discord.ui.Section(body, accessory=accessory))


def card_footer(frame: discord.ui.Container[Any], text: str) -> None:
    """A separator and the secondary line that closes a card."""
    if not frame.children or not isinstance(frame.children[-1], discord.ui.Separator):
        frame.add_item(discord.ui.Separator())
    frame.add_item(discord.ui.TextDisplay(markdown.secondary(text)))


def card_footer_text(card: Card, locale: str | discord.Locale) -> str:
    """The closing line a Card block decides, with its bullet: its own, the standard
    one, or none."""
    footer = _footer(card.footer, "footer" in card.model_fields_set, locale)
    return _bulleted(footer) if footer else ""


def _bulleted(line: str) -> str:
    return line if line.lstrip().startswith("•") else f"• {line}"


def _description(copy: Response, empty: bool, key: str) -> Text | None:
    if empty:
        if copy.empty is None:
            raise CopyError(f"{key} writes no empty")
        return copy.empty
    return copy.description


def _add_fields(
    embed: discord.Embed,
    copy: Response,
    given: Mapping[str, Any],
    language: str,
    filled: Mapping[str, Any],
    inline: bool,
    key: str,
) -> None:
    unknown = sorted(set(given) - set(copy.fields))
    if unknown:
        raise CopyError(f"{key}.fields writes no {', '.join(unknown)}")
    for name, field in copy.fields.items():
        value = given.get(name)
        if value not in (None, ""):
            shown = str(value)
        else:
            written = field.value if field.value is not None else field.empty
            if written is None:
                continue
            shown = fill(written.get(language), **filled)
        embed.add_field(name=field.title.get(language), value=shown, inline=inline)


def _footer(footer: Text | None, written: bool, locale: str | discord.Locale) -> str:
    if not written:
        return standard_footer(locale)
    return footer.get(parse_locale(locale)) if footer else ""


def _announcement(copy: str) -> Announcement:
    if not copy:
        raise CopyError("announcement fields need the Announcement block of a copy")
    return i18n.block(copy, Announcement)
