"""What a Discord message shows, read off its components: the texts of a Components V2
card, top to bottom, with where its picture sits, the rows under the card, the titles
it shows, the labels of the buttons a message carries, the options it draws as
blocks, and the emojis a text draws."""

import re

import discord

from tests.behavioral.harness.locators import block_name, walk_items, wrapped

EMOJI = re.compile(
    "(?:[\U0001f1e6-\U0001f1ff]{2}|[#*0-9]\ufe0f?\u20e3"
    "|(?:[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2300-\u23ff]\ufe0f?"
    "|[\u2190-\u21ff\u25a0-\u25ff]\ufe0f)"
    "(?:\u200d[\U0001f000-\U0001faff\u2600-\u27bf]\ufe0f?)*)"
)
"""One emoji Discord draws as a picture: a flag, a keycap, a pictograph, or an
arrow or a shape (▶️, ↩️) written with its emoji variation."""


def card_texts(view):
    """The texts a Components V2 message shows, top to bottom."""
    return [
        item.content
        for item in walk_items(view)
        if isinstance(item, discord.ui.TextDisplay)
    ]


def card_rows(view):
    """The rows a card holds under its header, each one's text, its subtext lines
    (where the screen lives, its footer) left out."""
    container = next(
        item for item in view.children if isinstance(item, discord.ui.Container)
    )
    return [
        child.content
        for child in container.children
        if isinstance(child, discord.ui.TextDisplay)
        and not child.content.startswith("-# ")
    ]


def shown_titles(message):
    """The titles a message shows: its embeds', the `## ` headings of its card, and
    the `### ` title a message's card opens with."""
    titles = [embed.title or "" for embed in message.embeds or []]
    texts = card_texts(message.view) if message.view is not None else []
    if texts and texts[0].startswith("### "):
        titles.append(texts[0].removeprefix("### ").split("\n", 1)[0])
    titles += [
        text.removeprefix("## ").split("\n", 1)[0]
        for text in texts
        if text.startswith("## ")
    ]
    return titles


def button_labels(message):
    """The label of each button `message` carries, in the order it shows them, a
    button routed by its custom id alone included."""
    return [
        item.label
        for item in map(wrapped, message.registered_items)
        if isinstance(item, discord.ui.Button)
    ]


def option_blocks(message):
    """Each option `message` draws as a block, by the name it opens with, mapped to
    the label and the colour of the button beside it."""
    return {
        block_name(item): (item.label, item.style.name)
        for item in walk_items(message.view)
        if isinstance(item, discord.ui.Button) and block_name(item)
    }


def button_beside(message, wanted):
    """The button beside the row of `message` whose text holds `wanted`, the button a
    routed one wraps included."""
    return next(
        wrapped(item.accessory)
        for item in walk_items(message.view)
        if isinstance(item, discord.ui.Section)
        and isinstance(wrapped(item.accessory), discord.ui.Button)
        and wanted
        in "\n".join(
            child.content
            for child in item.children
            if isinstance(child, discord.ui.TextDisplay)
        )
    )


def card_parts(view):
    """What a Components V2 message's card shows, top to bottom: each text, and
    `picture` where a picture sits."""
    return [
        "picture" if isinstance(item, discord.ui.MediaGallery) else item.content
        for item in walk_items(view)
        if isinstance(item, (discord.ui.TextDisplay, discord.ui.MediaGallery))
    ]


def rows_under_the_card(view):
    """The rows a Components V2 message draws under its card, outside it, each as
    the labels of its buttons or the placeholder of its select, in order."""
    return [
        [_label(item) for item in row.children]
        for row in view.children
        if isinstance(row, discord.ui.ActionRow)
    ]


def _label(item):
    shown = item.item if isinstance(item, discord.ui.DynamicItem) else item
    return getattr(shown, "label", None) or "select"


def row_custom_ids(view):
    """The custom id of each item in the rows under a Components V2 message's card,
    in order."""
    return [
        item.custom_id
        for row in view.children
        if isinstance(row, discord.ui.ActionRow)
        for item in row.children
    ]


LEFT_OUT = {"custom_id", "id"}
DEFAULTS = {
    "disabled": False,
    "spoiler": False,
    "required": True,
    "min_values": 1,
    "max_values": 1,
    "description": None,
    "emoji": None,
    "default": False,
}


def compared(node):
    """A payload with what differs between two draws of the same card left out: the
    custom ids and the fields at Discord's default."""
    if isinstance(node, dict):
        return {
            key: compared(value)
            for key, value in node.items()
            if key not in LEFT_OUT and not (key in DEFAULTS and value == DEFAULTS[key])
        }

    if isinstance(node, list):
        return [compared(value) for value in node]
    return node


def payload(view):
    """The message a card sends, as Discord receives it."""
    return compared({"components": view.to_components(), "flags": 1 << 15})
