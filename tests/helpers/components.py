"""What a Discord message shows, read off its components: the texts of a Components V2
card, top to bottom, the titles it shows, the labels of the buttons a message
carries, the options it draws as blocks, and the emojis a text draws."""

import re

import discord

from tests.behavioral.harness.locators import block_name, walk_items, wrapped


EMOJI = re.compile(
    "(?:[\U0001F1E6-\U0001F1FF]{2}|[#*0-9]\uFE0F?\u20E3"
    "|(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF]\uFE0F?"
    "|[\u2190-\u21FF\u25A0-\u25FF]\uFE0F)"
    "(?:\u200D[\U0001F000-\U0001FAFF\u2600-\u27BF]\uFE0F?)*)"
)
"""One emoji Discord draws as a picture: a flag, a keycap, a pictograph, or an
arrow or a shape (▶️, ↩️) written with its emoji variation."""


def card_texts(view):
    """The texts a Components V2 message shows, top to bottom."""
    return [
        item.content for item in walk_items(view) if isinstance(item, discord.ui.TextDisplay)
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
        if isinstance(child, discord.ui.TextDisplay) and not child.content.startswith("-# ")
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
    """The button beside the row of `message` whose text holds `wanted`."""
    return next(
        item.accessory
        for item in walk_items(message.view)
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Button)
        and wanted in "\n".join(
            child.content
            for child in item.children
            if isinstance(child, discord.ui.TextDisplay)
        )
    )
