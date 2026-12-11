"""Reaction roles: the menus of roles Keiko posts in their channels, drawn again on
every save and deleted with their menu, each of one kind (the member's own select, or
emoji reactions, each role wearing the emoji the admin chose or its number), and the
change that gives or takes a member's role, answered to the member alone where Discord
lets Keiko answer."""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar

import discord

from app import logger
from app.constants import Commands as constants
from app.constants import DiscordLimits, Emojis
from app.constants import LogTypes as logconstants
from app.core import analytics, images
from app.core.cache import read_cog_data
from app.core.cogs import is_feature_on
from app.core.commands import ReactionChanged
from app.core.emoji import CUSTOM, emoji_key, worn_emojis
from app.core.facts import Facts, facts
from app.core.i18n import state_text
from app.core.locks import KeyedLocks
from app.core.posted import delete_posted, posted_message
from app.core.replies import reply_in_place
from app.core.servers import interaction_language, server_language
from app.core.utils import (
    ensure_list,
    fill_placeholders,
    givable_role_ids,
    kept_messages,
    ml,
    parse_locale,
)
from app.data import data
from app.forms import item_values, items_of
from app.forms.features.feature import CommitContext, CommitResult, GenericCogFeature
from app.forms.form.form_state import Answer
from app.ui.buttons import button_look, button_style
from app.ui.embed import (
    CardMessage,
    card_footer,
    card_header,
    chosen_picture,
    component_frame,
    response_error_embed,
)
from app.ui.message_actions import carrying, error_items


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("reaction_roles", **values)


@dataclass(frozen=True)
class Menu:
    """One saved menu: the id its message is kept under, its channel, its title, text,
    image and footer, whether a member keeps only one of its roles, its roles, the
    message a member who picks a role gets (the admin's own and whether Keiko's, the
    admin's or none is sent), the image beside its title (the server's icon, the one
    the admin uploaded or none), its kind (select or reactions) and the emoji the
    admin chose for each role of a menu of reactions, by role id."""

    id: str
    channel_id: str
    title: str
    text: str
    only_one: bool
    roles: tuple[str, ...]
    image: str = ""
    footer: str = ""
    reply: tuple[str, ...] = ()
    reply_mode: str = "default"
    picture: str = "none"
    side_image: str = ""
    kind: str = "select"
    emojis: Mapping[str, str] = field(default_factory=dict)


def menu_of(item: Mapping[str, Any]) -> Menu:
    """A saved menu item as its message draws it; a message saved with no mode (by a
    release before the mode) is sent as it was saved, none when it was emptied, a menu
    saved with no side image has none, one with no kind or of a kind that left
    (buttons) is a menu of a select, and a role with no emoji wears its number."""
    values = item_values(item)
    state = item.get("state") or {}
    roles = [str(role) for role in ensure_list(values.get("roles"))]
    reply = tuple(str(text) for text in ensure_list(values.get("reply")) if text)
    chosen = values.get("emojis")
    emojis = chosen if isinstance(chosen, Mapping) else {}
    return Menu(
        id=str(state.get("menu_id") or ""),
        channel_id=str(values.get("channel") or ""),
        title=str(values.get("title") or ""),
        text=str(values.get("text") or ""),
        only_one=values.get("mode") == "one",
        roles=tuple(roles[: constants.REACTION_ROLES_ROLES_MAX]),
        image=str(values.get("image") or ""),
        footer=str(values.get("footer") or ""),
        reply=reply,
        reply_mode=str(values.get("reply_mode") or ("custom" if reply else "none")),
        picture=str(values.get("picture") or "none"),
        side_image=str(values.get("side_image") or ""),
        kind="reactions" if values.get("kind") == "reactions" else "select",
        emojis={str(role): str(emoji) for role, emoji in emojis.items() if emoji},
    )


def menus_of(document: Mapping[str, Any]) -> list[Menu]:
    """The menus a saved document holds, in order, at most the ones a server keeps."""
    items = items_of(document, "menus")[: constants.REACTION_ROLES_MENUS_MAX]
    return [menu_of(item) for item in items]


def with_menu_id(item: Mapping[str, Any]) -> dict[str, Any]:
    """The menu item with a new id, the subject its message is kept under."""
    return {**item, "state": {"menu_id": uuid.uuid4().hex}}


Listed = list[tuple[int, str, Any]]
"""A menu's roles still in the server: each one's place in the menu, id and role."""


def listed_roles(menu: Menu, guild: Any) -> Listed:
    """The menu's roles still in the server, each with its place in the menu."""
    return [
        (index, role_id, role)
        for index, role_id in enumerate(menu.roles)
        if (role := guild.get_role(int(role_id))) is not None
    ]


class MenuKind:
    """How a member picks a menu's roles: the lines its posted card adds under its
    text, the controls under the card, and what Keiko does once it is posted; one
    member's changes on a server run one at a time, whatever the kind."""

    changes: ClassVar[KeyedLocks] = KeyedLocks()

    def legend(self, _menu: Menu, _guild: Any, _listed: Listed, _locale: str) -> str:
        """The lines the posted card adds under the menu's text, none by default."""
        return ""

    def rows(self, _menu: Menu, _locale: str) -> list[discord.ui.ActionRow[Any]]:
        """The controls under the posted card, none by default."""
        return []

    async def posted(self, _menu: Menu, _message: Any, _guild: Any) -> None:
        """What Keiko does once the menu's message is posted or drawn again."""


def kind_of(menu: Menu) -> MenuKind:
    """The kind the menu was saved with; a select for any other."""
    return ReactionsKind() if menu.kind == "reactions" else SelectKind()


class SelectKind(MenuKind):
    """One button on the menu opens the member's own select of its roles, theirs
    already picked (one at most on a menu of only one); closing it gives and takes
    the difference and says what they hold now, on that same private message."""

    def rows(self, menu: Menu, locale: str) -> list[discord.ui.ActionRow[Any]]:
        """The one button that opens the member's select."""
        label = ml("reaction_roles.ui.buttons.pick_roles.label", locale)
        return [discord.ui.ActionRow(PickRolesButton(menu.id, label))]

    @staticmethod
    async def opened(interaction: discord.Interaction[Any], menu_id: str) -> None:
        """The member's select sent, or drawn again where their earlier click left
        it, on the roles they hold now."""
        guild = interaction.guild
        if guild is None:
            return

        await interaction.response.defer()
        document, menu = await _saved(guild.id, menu_id)
        refused = menu_refusal(document, menu, guild)
        if refused is not None or menu is None:
            await refuse(interaction, refused or "reaction_roles.ui.errors.menu_gone")
            return

        member = await guild.fetch_member(interaction.user.id)
        held = {str(owned.id) for owned in member.roles}
        locale = await interaction_language(interaction)
        text = ml("reaction_roles.ui.texts.picker.open", locale)
        await reply_in_place(
            interaction, text, menu.id, picker(menu, guild, held, locale)
        )

    @staticmethod
    async def saved(
        interaction: discord.Interaction[Any], menu_id: str, values: Sequence[str]
    ) -> None:
        """The roles the member picked given and the ones they left taken, and the
        select drawn again with what they hold now."""
        guild = interaction.guild
        if guild is None:
            return

        await interaction.response.defer()
        document, menu = await _saved(guild.id, menu_id)
        refused = menu_refusal(document, menu, guild)
        if refused is not None or menu is None:
            await refuse(interaction, refused or "reaction_roles.ui.errors.menu_gone")
            return

        wanted = {value for value in values if value in menu.roles}
        try:
            async with MenuKind.changes.hold((guild.id, interaction.user.id)):
                member = await guild.fetch_member(interaction.user.id)
                before = {str(owned.id) for owned in member.roles}
                changed = (before & set(menu.roles)) ^ wanted
                refused = next(
                    (
                        why
                        for role_id in changed
                        if (why := refusal(document, menu, guild, role_id))
                    ),
                    None,
                )
                if refused is not None:
                    await refuse(interaction, refused)
                    return

                after = await picked(member, guild, menu, before, wanted)
        except discord.Forbidden as error:
            analytics.record_permission_failure(guild.id, "reaction_roles", error)
            await refuse(interaction, "reaction_roles.ui.errors.role_above")
            return

        locale = await interaction_language(interaction)
        await interaction.edit_original_response(
            content=picked_text(menu, member, before, after, guild, locale),
            view=picker(menu, guild, after, locale),
            allowed_mentions=discord.AllowedMentions.none(),
        )


def menu_emojis(menu: Menu, guild: Any) -> dict[str, str]:
    """The emoji each role of a menu of reactions wears, by role id: the one the admin
    chose, while the server still has it and Keiko can use it, else the number of its
    place in the menu (1️⃣ to 🔟); never one emoji on two roles."""
    chosen = {
        role_id: emoji
        for role_id, emoji in menu.emojis.items()
        if _wearable(emoji, guild)
    }
    return worn_emojis(menu.roles, chosen, Emojis.KEYCAPS)


def _wearable(emoji: str, guild: Any) -> bool:
    custom = CUSTOM.match(emoji)
    if custom is None:
        return True

    found = guild.get_emoji(int(custom.group(3)))
    return found is not None and bool(found.is_usable())


def role_of(menu: Menu, emoji: str, guild: Any) -> str | None:
    """The role of the menu whose emoji a reaction wears, a server's emoji told by
    its id, None for any other emoji."""
    reacted = emoji_key(emoji)
    return next(
        (
            role_id
            for role_id, worn in menu_emojis(menu, guild).items()
            if emoji_key(worn) == reacted
        ),
        None,
    )


class ReactionsKind(MenuKind):
    """One emoji per role under the menu, its legend on the card: a member's
    reaction gives the role of its emoji and taking it back takes the role, and on a
    menu of only one Keiko takes back the member's other reactions there, which
    needs Manage Messages in the channel."""

    def legend(self, menu: Menu, guild: Any, listed: Listed, locale: str) -> str:
        """Each role's emoji beside it, then how to take and drop one."""
        worn = menu_emojis(menu, guild)
        lines = [f"{worn[role_id]} {role.mention}" for _index, role_id, role in listed]
        how = ml("reaction_roles.ui.texts.reactions", locale)
        return "\n".join([*lines, f"-# {how}"])

    async def posted(self, menu: Menu, message: Any, guild: Any) -> None:
        """Keiko's own reaction on every role's emoji; an emoji no role wears any more
        (its role left the menu, or the admin chose another) leaves the menu, every
        member's reaction on it too where Keiko may take them, and a member keeps the
        role they hold."""
        worn = menu_emojis(menu, guild)
        wanted = [worn[role_id] for _index, role_id, _role in listed_roles(menu, guild)]
        kept = {emoji_key(emoji) for emoji in wanted}
        mine = [str(reaction.emoji) for reaction in message.reactions if reaction.me]
        held = {emoji_key(emoji) for emoji in mine}
        try:
            for emoji in mine:
                if emoji_key(emoji) not in kept:
                    await _left(message, emoji, guild)
            for emoji in wanted:
                if emoji_key(emoji) not in held:
                    await message.add_reaction(discord.PartialEmoji.from_str(emoji))
        except discord.Forbidden as error:
            analytics.record_permission_failure(guild.id, "reaction_roles", error)
            _warn(f"Could not react on the role menu {menu.id} of guild {guild.id}")


async def _left(message: Any, emoji: str, guild: Any) -> None:
    try:
        await message.clear_reaction(emoji)
    except discord.Forbidden:
        await message.remove_reaction(emoji, guild.me)


async def reaction_changed(context: ReactionChanged) -> None:
    """A member's reaction on a posted menu of reactions gives the role of its emoji
    and taking it back takes the role; on a menu of only one the member's reactions
    on the roles it swapped are taken back. Any other reaction, and one on a paused
    menu or a role Keiko cannot give, changes nothing."""
    guild = context.guild
    document = await read_cog_data(context.guild_id, "reaction_roles", True)
    menu = await _reacted_on(document or {}, context)
    role_id = role_of(menu, context.emoji, guild) if menu is not None else None
    if menu is None or role_id is None:
        return

    if refusal(document, menu, guild, role_id) is not None:
        return

    try:
        async with MenuKind.changes.hold((guild.id, int(context.user_id))):
            member = await guild.fetch_member(int(context.user_id))
            before = {str(owned.id) for owned in member.roles}
            if member.bot or context.added == (role_id in before):
                return

            after = await toggled(member, guild, menu, role_id)
    except discord.Forbidden as error:
        analytics.record_permission_failure(guild.id, "reaction_roles", error)
        return

    if context.added and menu.only_one:
        await _take_back_reactions(menu, guild, context, member, before - after)


async def _reacted_on(
    document: Mapping[str, Any], context: ReactionChanged
) -> Menu | None:
    for menu in menus_of(document):
        if menu.kind != "reactions" or menu.channel_id != context.channel_id:
            continue
        if role_of(menu, context.emoji, context.guild) is None:
            continue
        saved = await data().guild_messages.find_message(
            context.guild_id, context.channel_id, "reaction_roles", menu.id
        )
        if saved and str(saved.get("message_id")) == context.message_id:
            return menu
    return None


async def _take_back_reactions(
    menu: Menu, guild: Any, context: ReactionChanged, member: Any, taken: set[str]
) -> None:
    worn = menu_emojis(menu, guild)
    emojis = [worn[role] for role in menu.roles if role in taken]
    channel = guild.get_channel(int(context.channel_id))
    message = await posted_message("reaction_roles", guild, channel, menu.id)
    if message is None:
        return

    try:
        for emoji in emojis:
            await message.remove_reaction(emoji, member)
    except discord.Forbidden as error:
        analytics.record_permission_failure(guild.id, "reaction_roles", error)
        _warn(f"No Manage Messages to take reactions back on the role menu {menu.id}")


def _warn(text: str) -> None:
    logger.warn(text, log_type=logconstants.COMMAND_WARN_TYPE)


async def answer_failure(
    interaction: discord.Interaction[Any], error: Exception
) -> None:
    """Log what failed on a menu or a member's select and answer the member with the
    generic error."""
    logger.error(
        f"Reaction roles control error: {type(error).__name__}: {error}",
        interaction=interaction,
        log_type=logconstants.COMMAND_ERROR_TYPE,
        exc_info=error,
    )
    locale = parse_locale(interaction.locale)
    embed = response_error_embed("generic", locale)
    shown = carrying(error_items("generic", locale, admin=False))
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True, **shown)
        else:
            await interaction.response.send_message(
                embed=embed, ephemeral=True, **shown
            )
    except discord.HTTPException as answer_error:
        _warn(
            f"Could not tell a member a role menu failed: {type(answer_error).__name__}"
        )


class PickRolesButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]],
    template=r"reactionpick:(?P<menu>[0-9a-f]{8,32})",
):
    """The one button of a posted menu of a select, which opens the member's own and
    keeps working after a restart."""

    def __init__(self, menu_id: str, label: str = "") -> None:
        self.menu_id = menu_id
        super().__init__(
            discord.ui.Button(
                label=label[: DiscordLimits.BUTTON_LABEL] or None,
                style=button_style(
                    button_look("reaction_roles.ui.buttons.pick_roles").style
                ),
                custom_id=f"reactionpick:{menu_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction[Any],
        _item: discord.ui.Item[Any],
        match: re.Match[str],
    ) -> "PickRolesButton":
        """The button rebuilt from its custom id, on a menu no view holds."""
        return cls(match["menu"])

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        """Open the member's select of the menu's roles."""
        try:
            await SelectKind.opened(interaction, self.menu_id)
        except Exception as error:
            await answer_failure(interaction, error)


class PickedRoles(
    discord.ui.DynamicItem[discord.ui.Select[Any]],
    template=r"reactionpicked:(?P<menu>[0-9a-f]{8,32})",
):
    """A member's private select of a menu's roles, which keeps working after a
    restart: what it holds when closed is what the member keeps."""

    def __init__(
        self,
        menu_id: str,
        options: Sequence[discord.SelectOption] = (),
        most: int = 1,
        placeholder: str = "",
    ) -> None:
        self.menu_id = menu_id
        super().__init__(
            discord.ui.Select(
                custom_id=f"reactionpicked:{menu_id}",
                options=list(options),
                min_values=0,
                max_values=max(most, 1),
                placeholder=placeholder or None,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction[Any],
        _item: discord.ui.Item[Any],
        match: re.Match[str],
    ) -> "PickedRoles":
        """The select rebuilt from its custom id, on a message no view holds."""
        return cls(match["menu"])

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        """Give and take the roles the member picked and left."""
        data: Any = interaction.data or {}
        values = [str(value) for value in data.get("values", [])]
        try:
            await SelectKind.saved(interaction, self.menu_id, values)
        except Exception as error:
            await answer_failure(interaction, error)


def reaction_role_buttons() -> tuple[type[discord.ui.DynamicItem[Any]], ...]:
    """The items reaction roles routes by their custom id alone."""
    return (PickRolesButton, PickedRoles)


async def side_picture(menu: Menu, guild: Any) -> str:
    """The image beside the menu's title: the server's icon, the one the admin
    uploaded, from a link Discord still serves, or none."""
    custom = ""
    if menu.picture == "custom" and menu.side_image:
        custom = await images.fresh_attachment_url(menu.side_image)
    return chosen_picture(menu.picture, guild, custom)


async def menu_view(menu: Menu, guild: Any) -> discord.ui.LayoutView:
    """The menu as a card holding its title beside its side image, its text, the
    line saying a member keeps one role in a menu of only one, what its kind adds
    under it (the reactions' legend), its image from a link Discord still serves and
    its footer, with its kind's controls under the card."""
    kind = kind_of(menu)
    listed = listed_roles(menu, guild)
    locale = await server_language(str(guild.id))
    note = ml("reaction_roles.ui.texts.only_one", locale) if menu.only_one else ""
    picture = await side_picture(menu, guild)
    named = replace(component_frame("role_menu"), thumbnail=picture)
    frame = named.container
    card_header(frame, menu.title, menu.text, picture, note)
    legend = kind.legend(menu, guild, listed, locale)
    if legend:
        frame.add_item(discord.ui.TextDisplay(legend))
    if menu.image:
        image = await images.fresh_attachment_url(menu.image)
        frame.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media=image)))
    if menu.footer:
        card_footer(frame, menu.footer)

    return CardMessage(named, *kind.rows(menu, locale))


async def post_menu(menu: Menu, guild: Any) -> None:
    """Draw the menu's message again where it still is, or post it in its channel and
    keep it; then what its kind does once it is posted."""
    channel = guild.get_channel(int(menu.channel_id)) if menu.channel_id else None
    if channel is None:
        logger.warn(
            f"The role menu {menu.id} of guild {guild.id} has no channel to post in",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return

    view = await menu_view(menu, guild)
    message = await posted_message("reaction_roles", guild, channel, menu.id)
    if message is not None:
        await message.edit(view=view)
        await _shown(menu, guild, channel, message)
        return

    try:
        sent = await channel.send(
            view=view, allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.Forbidden as error:
        analytics.record_permission_failure(guild.id, "reaction_roles", error)
        raise
    await _shown(menu, guild, channel, sent)


async def _shown(menu: Menu, guild: Any, channel: Any, message: Any) -> None:
    await data().guild_messages.save_message(
        guild.id, channel.id, "reaction_roles", menu.id, message.id
    )
    await kind_of(menu).posted(menu, message, guild)


async def delete_menu(menu: Menu, guild: Any) -> None:
    """Delete the menu's message from its channel, and forget it."""
    await delete_posted("reaction_roles", guild, menu.channel_id, menu.id)


async def _saved(
    guild_id: Any, menu_id: str
) -> tuple[Mapping[str, Any] | None, Menu | None]:
    document = await read_cog_data(guild_id, "reaction_roles", True)
    menu = next(
        (saved for saved in menus_of(document or {}) if saved.id == menu_id), None
    )
    return document, menu


def picker(menu: Menu, guild: Any, held: set[str], locale: str) -> Any:
    """A member's private select of the menu's roles still in the server, the ones
    `held` names picked (only the first on a menu of only one); no select while the
    menu has no role left."""
    listed = listed_roles(menu, guild)
    if not listed:
        return discord.utils.MISSING

    chosen = [role_id for _index, role_id, _role in listed if role_id in held]
    if menu.only_one:
        chosen = chosen[:1]
    options = [
        discord.SelectOption(
            label=role.name[: DiscordLimits.SELECT_OPTION_TEXT],
            value=role_id,
            default=role_id in chosen,
        )
        for _index, role_id, role in listed
    ]
    view = discord.ui.View(timeout=None)
    placeholder = ml("reaction_roles.ui.texts.picker.placeholder", locale)
    most = 1 if menu.only_one else len(options)
    view.add_item(PickedRoles(menu.id, options, most, placeholder))
    return view


async def picked(
    member: Any, guild: Any, menu: Menu, before: set[str], wanted: set[str]
) -> set[str]:
    """Take the menu's roles the member holds and no longer wants and give the ones
    they want and do not hold; the ids of the roles they hold after."""
    taken = (before & set(menu.roles)) - wanted
    given = wanted - before
    if taken:
        await member.remove_roles(*(guild.get_role(int(role)) for role in taken))
    if given:
        await member.add_roles(*(guild.get_role(int(role)) for role in given))
    for _role in given:
        analytics.record_value(guild.id, "reaction_roles")
    return (before - taken) | given


def picked_text(
    menu: Menu, member: Any, before: set[str], after: set[str], guild: Any, locale: str
) -> str:
    """What a member reads once their select is saved: the menu's message when it
    gave roles, its `{role}` naming every role given, then the menu's roles they hold
    now."""
    lines = []
    given = _mentions(guild, [role for role in menu.roles if role in after - before])
    default = ml("reaction_roles.ui.announcement.message", locale)
    kept = kept_messages(menu.reply, menu.reply_mode, default)
    if given and kept and kept[0].strip():
        roles = ", ".join(given)
        lines.append(
            fill_placeholders(kept[0], {"user": member.mention, "role": roles})
        )
    lines.append(held_line(menu, after, guild, locale))
    return "\n".join(lines)


def held_line(menu: Menu, held: set[str], guild: Any, locale: str) -> str:
    """The line naming the menu's roles a member holds now, or saying none is left."""
    holding = _mentions(guild, [role for role in menu.roles if role in held])
    return state_text(
        "reaction_roles.ui.texts.reply",
        locale,
        command_facts(holds=bool(holding), roles=", ".join(holding)),
    )


def _mentions(guild: Any, role_ids: Iterable[str]) -> list[str]:
    return [
        role.mention
        for role_id in role_ids
        if (role := guild.get_role(int(role_id))) is not None
    ]


def menu_refusal(
    document: Mapping[str, Any] | None, menu: Menu | None, guild: Any
) -> str | None:
    """The error a change on a saved menu is refused with whatever its role: the
    feature paused, or Keiko without Manage Roles; None while it may run."""
    if menu is None:
        return None

    if not is_feature_on(document):
        return "reaction_roles.ui.errors.paused"

    if not guild.me.guild_permissions.manage_roles:
        return "reaction_roles.ui.errors.no_permission"
    return None


def refusal(
    document: Mapping[str, Any] | None, menu: Menu, guild: Any, role_id: str
) -> str | None:
    """The error a change of the role of a saved menu is refused with, None while
    Keiko can give and take it."""
    if not is_feature_on(document):
        return "reaction_roles.ui.errors.paused"

    if role_id not in menu.roles or guild.get_role(int(role_id)) is None:
        return "reaction_roles.ui.errors.role_gone"

    if not guild.me.guild_permissions.manage_roles:
        return "reaction_roles.ui.errors.no_permission"

    if role_id not in givable_role_ids(guild):
        return "reaction_roles.ui.errors.role_above"
    return None


async def toggled(member: Any, guild: Any, menu: Menu, role_id: str) -> set[str]:
    """Take the role from a member who holds it, else give it, taking the menu's other
    roles first in a menu of only one; the ids of the roles the member holds after."""
    role = guild.get_role(int(role_id))
    held = {str(owned.id) for owned in member.roles}
    if role_id in held:
        await member.remove_roles(role)
        return held - {role_id}

    givable = givable_role_ids(guild)
    taken = set(menu.roles) & givable if menu.only_one else set()
    others = [owned for owned in member.roles if str(owned.id) in taken]
    if others:
        await member.remove_roles(*others)
    await member.add_roles(role)
    analytics.record_value(guild.id, "reaction_roles")
    return (held - {str(other.id) for other in others}) | {role_id}


async def refuse(interaction: discord.Interaction[Any], error: str) -> None:
    """Answer the member privately with the error a click was refused with."""
    locale = await interaction_language(interaction)
    embed = response_error_embed(error, locale)
    await interaction.followup.send(embed=embed, ephemeral=True)


class ReactionRolesFeature(GenericCogFeature):
    """Role menus kept posted in their channels: posted on a save, drawn again on an
    edit (posted anew when it moved or changed kind), deleted with their menu and
    with the feature."""

    def __init__(self) -> None:
        super().__init__("reaction_roles")

    def item_document(self, item: Mapping[str, Answer], locale: str) -> dict[str, Any]:
        """A menu as the document stores it, with a new id its message is kept under."""
        return with_menu_id(super().item_document(item, locale))

    async def before_setup(
        self,
        document: dict[str, Any],
        _answers: Mapping[str, Answer],
        _context: CommitContext,
    ) -> dict[str, Any]:
        """Every menu of a fresh setup gets the id its message is kept under."""
        key = self.composition.key
        menus = [with_menu_id(item) for item in items_of(document, key)]
        return {**document, key: {"style": "composition", "values": menus}}

    async def commit_setup(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Save the menus, then post each one in its channel."""
        result = await super().commit_setup(payload, context)
        await self.post(menus_of(result.document or {}), context)
        return result

    async def commit_add_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Save the new menu, then post it in its channel."""
        result = await super().commit_add_item(payload, context)
        await self.post(menus_of(result.document or {})[-1:], context)
        return result

    async def after_item_replaced(
        self, old: Mapping[str, Any], new: Mapping[str, Any], context: CommitContext
    ) -> None:
        """Draw the edited menu's message again, posting it anew when it moved to
        another channel or changed kind."""
        if context.guild is None:
            return

        before, after = menu_of(old), menu_of(new)
        if (before.channel_id, before.kind) != (after.channel_id, after.kind):
            await delete_menu(before, context.guild)
        await post_menu(after, context.guild)

    async def after_item_removed(
        self, item: Mapping[str, Any], context: CommitContext
    ) -> None:
        """Delete the removed menu's message."""
        if context.guild is not None:
            await delete_menu(menu_of(item), context.guild)

    async def after_disable(
        self, document: Mapping[str, Any], context: CommitContext
    ) -> None:
        """Delete the message of every menu the dropped document held."""
        if context.guild is None:
            return

        for menu in menus_of(document):
            await self.best_effort(delete_menu(menu, context.guild), context)

    async def post(self, menus: Iterable[Menu], context: CommitContext) -> None:
        """Post each menu in its channel, one failure never stopping the next."""
        if context.guild is None:
            return

        for menu in menus:
            await self.best_effort(post_menu(menu, context.guild), context)


FEATURE = ReactionRolesFeature()
