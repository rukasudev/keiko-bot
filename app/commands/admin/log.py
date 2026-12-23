"""The log inspection of the admin server: its context menus, and what the buttons and
selects of the log cards open, for an operator alone."""

import re
from datetime import date

import discord
from discord import app_commands

from app import bot, logger
from app.bot import DiscordBot
from app.commands.admin.service import Screens, server_views, told_card
from app.core import log_cards
from app.data import data
from app.types.cogs import Cog
from app.ui.embed import CardMessage, card_header, component_frame


class Log(Cog):
    """The context menus that inspect a log message and a user."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    async def log_inspection(
        self, interaction: discord.Interaction, message: discord.Message
    ) -> None:
        """Open the server a log card or an old log embed is about, for an operator
        alone."""
        if not await is_operator(interaction):
            await refuse_operator(interaction)
            return

        servers = log_cards.servers_on_card(message.components)
        if len(servers) > 1:
            await refuse_several(interaction, message, len(servers))
            return

        guild_id = servers[0] if servers else logged_server(message)
        if guild_id is None:
            await interaction.response.send_message(
                view=told_card("🔎 This message is about no server", ""),
                ephemeral=True,
            )
            return

        await Screens(bot).open_server(interaction, guild_id, new=True)

    async def user_inspection(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        """Open the People card of `user`, for an operator alone."""
        if not await is_operator(interaction):
            await refuse_operator(interaction)
            return

        await Screens(bot).open_person(interaction, user, new=True)


def logged_server(message: discord.Message) -> str | None:
    """The server an old log embed names in its Guild ID field, else none."""
    if not message.embeds:
        return None

    for field in message.embeds[0].fields:
        if field.name == "Guild ID" and field.value:
            found = re.search(r"\d+", field.value)
            return found.group(0) if found else None
    return None


async def inspect_server(interaction: discord.Interaction, about: str) -> None:
    """Inspect on a log card, or the server picked in its select: that server, for an
    operator alone."""
    if not await is_operator(interaction):
        await refuse_operator(interaction)
        return

    await Screens(bot).open_server(interaction, about.rpartition(":")[2], new=True)


async def server_day(interaction: discord.Interaction, about: str) -> None:
    """The server picked under a day card: its Today and Since the start, named, for
    an operator alone."""
    if not await is_operator(interaction):
        await refuse_operator(interaction)
        return

    day, _, guild_id = about.partition(":")
    name = await server_name(guild_id)
    views = await server_views(guild_id, name, date.fromisoformat(day), "today")
    await views.opened()
    await interaction.response.send_message(view=views, ephemeral=True)


async def turn_day(interaction: discord.Interaction, about: str) -> None:
    """Previous and Next under a day card: the page it asks for, in place, for an
    operator alone."""
    if not await is_operator(interaction):
        await refuse_operator(interaction)
        return

    delivery = logger.delivery()
    if delivery is None:
        raise RuntimeError("a day card turned with no log channel to draw it")

    await interaction.response.defer()
    day, _, page = about.partition(":")
    await delivery.turn_day(
        date.fromisoformat(day),
        int(page),
        lambda view: interaction.edit_original_response(view=view),
    )


async def open_hub(interaction: discord.Interaction, _about: str) -> None:
    """Open /admin on the start card: the hub, for an operator alone."""
    if not await is_operator(interaction):
        await refuse_operator(interaction)
        return

    await Screens(bot).open_hub(interaction, new=True)


async def is_operator(interaction: discord.Interaction) -> bool:
    """Whether the clicker is an Administrator of the admin server, as `/admin`
    requires."""
    permissions = getattr(interaction.user, "guild_permissions", None)
    admin_guild = bot.config.ADMIN_GUILD_ID
    return str(interaction.guild_id) == str(admin_guild) and bool(
        permissions and permissions.administrator
    )


async def refuse_operator(interaction: discord.Interaction) -> None:
    """Tell anyone else, privately, that only an Administrator opens /admin, and
    where."""
    admin = bot.get_guild(bot.config.ADMIN_GUILD_ID)
    where = admin.name if admin else "the admin server"
    card = component_frame("refusal", "danger")
    card_header(
        card.container,
        "🔒 Only an Administrator opens /admin",
        f"Ask someone with Administrator in {where}",
        small=True,
    )
    await interaction.response.send_message(view=CardMessage(card), ephemeral=True)


async def refuse_several(
    interaction: discord.Interaction, message: discord.Message, count: int
) -> None:
    """Log Inspection on a card of several servers: pick one in its select."""
    placeholder = log_cards.select_placeholder(message.components)
    card = component_frame("refusal")
    card_header(
        card.container,
        f"🔎 This card has {count} servers",
        f"Pick one in {placeholder}, below the card",
        small=True,
    )
    await interaction.response.send_message(view=CardMessage(card), ephemeral=True)


async def server_name(guild_id: str) -> str:
    """A server's name, from Discord while Keiko is in it, else as Keiko kept it."""
    guild = bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
    if guild is not None:
        return guild.name

    stored = await data().guild_settings.find_settings(guild_id)
    return str((stored or {}).get("name") or guild_id)


async def setup(bot: DiscordBot) -> None:
    """Register the context menus on the admin server."""
    log = Log(bot)

    context_menu = app_commands.ContextMenu(
        name="Log Inspection",
        callback=log.log_inspection,
        type=discord.AppCommandType.message,
        guild_ids=[bot.config.ADMIN_GUILD_ID],
    )
    context_menu.default_permissions = discord.Permissions(administrator=True)
    bot.tree.add_command(context_menu)

    user_context_menu = app_commands.ContextMenu(
        name="User Inspect",
        callback=log.user_inspection,
        type=discord.AppCommandType.user,
        guild_ids=[bot.config.ADMIN_GUILD_ID],
    )
    user_context_menu.default_permissions = discord.Permissions(administrator=True)
    bot.tree.add_command(user_context_menu)

    await bot.add_cog(log)
