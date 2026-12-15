"""/help, what Keiko does, /commands, the commands a member can use, and /invite, how
to take Keiko to another server, for the slash commands and the buttons that open them,
Keiko's own prefix commands, and the reaction to a message that mentions Keiko."""

import contextlib
import random
from collections.abc import Callable, Sequence
from typing import Any

import discord

from app.bot import DiscordBot
from app.constants import Commands
from app.constants import ViewConstants as view_constants
from app.core import analytics, design, i18n
from app.core.app_commands import Listed, listed_commands
from app.core.commands import MessageSent, opener
from app.core.facts import Facts, facts
from app.core.servers import (
    interaction_language,
    may_configure,
    may_moderate,
    server_language,
)
from app.core.utils import category_lines, fill, ml
from app.ui.buttons import (
    BackButton,
    GenericButton,
    InviteButton,
    SupportButton,
    button_style,
    copy_button,
)
from app.ui.embed import (
    CardMessage,
    NamedCard,
    card_copy,
    card_footer,
    card_head,
    card_row,
    card_row_text,
    card_rows_shown,
    component_frame,
    response_embed,
    response_files,
    sent_files,
    takes_files,
)
from app.ui.pagination import PageSelect, PaginationView


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("help", **values)


def command_fields(
    listed: Sequence[Listed], locale: str, *, moderates: bool, configures: bool
) -> dict[str, list[Listed]]:
    """The commands a reader is shown, by the title of the field that lists them: the
    setup's first for whoever configures Keiko, then the slash commands everyone can
    run, the ones about Keiko itself, the moderator's for whoever moderates, and the
    message menus the reader can run last."""
    may = {"everyone": True, "moderators": moderates, "admins": configures}
    shown = [command for command in listed if may[command.audience]]
    slash = [command for command in shown if not command.menu]
    everyone = [command for command in slash if command.audience == "everyone"]
    lines = "help.ui.records.commands.lines"
    fields = {
        ml(f"{lines}.setup", locale): [
            command for command in slash if command.audience == "admins"
        ],
        ml(f"{lines}.general", locale): [
            command for command in everyone if not command.about
        ],
        ml(f"{lines}.about", locale): [
            command for command in everyone if command.about
        ],
        ml(f"{lines}.moderation", locale): [
            command for command in slash if command.audience == "moderators"
        ],
        ml(f"{lines}.menus", locale): [command for command in shown if command.menu],
    }
    return {
        title: sorted(commands, key=lambda command: command.name)
        for title, commands in fields.items()
        if commands
    }


def command_line(command: Listed, locale: str) -> str:
    """A command's line on the list: its slash path, or a menu by its label."""
    line = "message_command" if command.menu else "slash_command"
    return fill(ml(f"help.ui.records.commands.lines.{line}", locale), name=command.name)


def field_text(commands: Sequence[Listed], locale: str) -> str:
    """A field's lines, one per command, under how to reach them when they are
    message menus."""
    lines = [command_line(command, locale) for command in commands]
    if all(command.menu for command in commands):
        lines.insert(0, ml("help.ui.records.commands.lines.menus_path", locale))
    return "\n".join(lines)


class HelpSelect(PageSelect):
    """The commands of the page on screen, each opening its description."""

    def __init__(self, placeholder: str, data: dict[str, list[Listed]]) -> None:
        self.data = data
        super().__init__(
            placeholder=placeholder,
            options={},
            custom_callback=self.after_callback,
        )

    def follow(self, keys: Sequence[str]) -> None:
        """Offer the commands of the page whose titles are `keys`, one at a time."""
        self.options = self.parse_options({name: name for name in self._commands(keys)})
        self.max_values = 1

    def _commands(self, keys: Sequence[str]) -> dict[str, Listed]:
        return {command.name: command for item in keys for command in self.data[item]}

    async def after_callback(self, interaction: discord.Interaction) -> None:
        """Describe the chosen command, with a way back to the list."""
        view = self.view
        if view is None or interaction.message is None:
            return

        embed = interaction.message.embeds[0]
        locale = await interaction_language(interaction)

        detail = view.describe(
            ml("help.ui.records.commands.detail.title", locale),
            ml("help.ui.records.commands.detail.description", locale),
        )

        command = self._commands(view.get_current_page_data())[self.values[0]]

        detail.add_field(
            name=fill(
                ml("help.ui.records.commands.lines.picked", locale), name=command.name
            ),
            value=command.description or field_text([command], locale),
            inline=False,
        )

        new_view = discord.ui.View(timeout=view_constants.LONG_TIMEOUT_SECONDS)
        new_view.add_item(BackButton(embed=embed, view=view, locale=locale))
        await interaction.response.edit_message(embed=detail, view=new_view)


async def send_commands(
    interaction: discord.Interaction[DiscordBot], source: str | None = None
) -> None:
    """Answer privately the paged list of the commands the reader can use in the
    server, with its command select, one field a page and two for whoever configures
    Keiko, who also gets the Configurar button beside the page turns."""
    analytics.record(
        "help.list_opened",
        guild_id=interaction.guild_id,
        actor=analytics.actor("user", interaction.user.id),
        props={"source": source or analytics.resolve_source(interaction)},
    )
    locale = await interaction_language(interaction)
    configures = await may_configure(interaction)
    copy = i18n.resolved_texts(
        "help.ui.records.commands", command_facts(configures=configures), locale
    )
    listed = await listed_commands(interaction.client.tree, locale)
    fields = command_fields(
        listed,
        locale,
        moderates=await may_moderate(interaction),
        configures=configures,
    )
    view = PaginationView(
        interaction,
        copy["title"],
        copy["description"],
        {title: field_text(commands, locale) for title, commands in fields.items()},
        sep=(
            view_constants.HELP_PAGE_SIZE
            if configures
            else view_constants.MEMBER_HELP_PAGE_SIZE
        ),
        locale=locale,
    )
    view.add_select(HelpSelect(copy["placeholder"], fields), first=True)
    if configures:
        view.add_item(_setup_button(locale, "commands_button"))
    await view.send(ephemeral=True)


def _setup_button(locale: str, source: str) -> GenericButton:
    async def open_dashboard(interaction: discord.Interaction) -> None:
        await opener("setup")(interaction, source)

    return copy_button("setup.ui.buttons.dashboard", open_dashboard, locale)


def help_card(locale: str, *, configures: bool) -> NamedCard:
    """What Keiko does with its GIF under it, a short line per category, then how to
    start for whoever configures Keiko or where the commands and the support are for
    a member."""
    key = "help.ui.cards.help"
    told = command_facts(configures=configures, categories=category_lines(locale))
    copy = card_copy(key, locale, told)
    card = card_head(component_frame("help"), copy, design.component_picture("help"))
    for row in card_rows_shown(key, told):
        card_row(card.container, card_row_text(f"{key}.rows.{row}", locale, told))
    if copy.footer:
        card_footer(card.container, copy.footer)
    return card


async def send_help(
    interaction: discord.Interaction[DiscordBot], source: str | None = None
) -> None:
    """Answer privately what Keiko does, with Configurar for whoever configures Keiko,
    then the command list, the support server and the invite under it."""
    analytics.record(
        "help.opened",
        guild_id=interaction.guild_id,
        actor=analytics.actor("user", interaction.user.id),
        props={"source": source or analytics.resolve_source(interaction)},
    )
    locale = await interaction_language(interaction)
    configures = await may_configure(interaction)

    async def open_commands(clicked: discord.Interaction[DiscordBot]) -> None:
        await send_commands(clicked, "help_button")

    shown = design.look("help", "below", "commands")
    commands = GenericButton(
        ml("buttons.commands.label", locale),
        open_commands,
        button_style(shown.style),
        emoji=shown.emoji or None,
    )
    setup = [_setup_button(locale, "help_button")] if configures else []
    buttons = discord.ui.ActionRow(
        *setup, commands, SupportButton(locale), InviteButton(locale, "help")
    )
    view = CardMessage(help_card(locale, configures=configures), buttons)
    await interaction.response.send_message(
        view=view, ephemeral=True, **sent_files(view.files)
    )


def invite_card(locale: str, *, pictured: bool = True) -> NamedCard:
    """How to take Keiko to another server, a few things he does and the badge GIF
    under them, the file carried by the message since it stays in its channel."""
    copy = card_copy("help.ui.cards.invite", locale)
    frame = component_frame("invite")
    picture = design.component_picture("invite")
    return card_head(frame, copy, picture, lasting=True, pictured=pictured)


async def send_invite(interaction: discord.Interaction[DiscordBot]) -> None:
    """Answer, in the channel, how to take Keiko to another server, with the invite
    link counting this place, its GIF where Keiko may attach files."""
    locale = await interaction_language(interaction)
    pictured = interaction.app_permissions.attach_files
    link = discord.ui.ActionRow(InviteButton(locale, "invite"))
    view = CardMessage(invite_card(locale, pictured=pictured), link)
    await interaction.response.send_message(view=view, **sent_files(view.files))


def ping_message(
    bot: DiscordBot, locale: str | discord.Locale, *, pictured: bool = True
) -> dict[str, Any]:
    """What the /ping answer sends: Pong and Keiko's gateway latency in ms, with its
    GIF while the message may carry its file (`pictured`)."""
    key = "help.ui.responses.ping"
    told = command_facts(ping=round(bot.latency * 1000))
    embed = response_embed(key, locale, facts=told, pictured=pictured)
    return {
        "embed": embed,
        **sent_files(response_files(key, locale, pictured=pictured)),
    }


async def answer_prefix_command(
    bot: DiscordBot, guild_id: str, message: discord.Message, prefix: str
) -> bool:
    """Answer one of Keiko's own prefix commands in the server's language, its
    picture only where Keiko may attach a file, True when the message was one."""
    answer = _own_command(message.content, prefix)
    if answer is None:
        return False

    locale = await server_language(guild_id)
    pictured = message.guild is None or takes_files(message.channel)
    await message.reply(**answer(bot, locale, pictured=pictured))
    return True


def _own_command(content: str, prefix: str) -> Callable[..., dict[str, Any]] | None:
    answers = {"ping": ping_message}
    return answers.get(content[len(prefix) :].split(" ")[0])


async def answer_own_prefix(sent: MessageSent) -> bool:
    """Answer a message on the server's prefix that calls one of Keiko's own
    commands, True when it was one."""
    from app import bot

    if sent.guild_id is None:
        return False
    return await answer_prefix_command(bot, sent.guild_id, sent.message, sent.prefix)


async def react_to_mention(sent: MessageSent) -> None:
    """Put Keiko's reaction on a message in a server whose text mentions Keiko or
    Keiko's own role and, once in `Commands.MENTION_WOOF_CHANCE`, a bark in reply; a
    channel where Keiko may not react gets nothing."""
    from app import bot

    message = sent.message
    if sent.guild_id is None or bot.user is None:
        return

    role = message.guild.self_role
    if bot.user.id not in message.raw_mentions and (
        role is None or role.id not in message.raw_role_mentions
    ):
        return

    try:
        await message.add_reaction(Commands.MENTION_REACTION)
    except discord.HTTPException:
        return

    if random.random() < Commands.MENTION_WOOF_CHANCE:
        await _bark(message, sent.guild_id)


async def _bark(message: discord.Message, guild_id: str) -> None:
    bark = random.choice(("once", "twice"))
    text = ml(f"help.ui.texts.woof.{bark}", await server_language(guild_id))
    with contextlib.suppress(discord.HTTPException):
        await message.reply(text, mention_author=False)
