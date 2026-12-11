"""Reaction roles: the saved menus, the server whose channels show what Keiko posts in
them on the screen, the card's steps (the channel, the kind, the roles, the emoji of
each role, the mode), and a member's select and reactions on a posted menu."""

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import discord

from app.commands.reaction_roles.service import PickRolesButton
from app.constants import Emojis
from app.core.utils import ml
from tests.behavioral.flows.common import GUILD_ID, seed_document
from tests.mocks.discord import MockChannel, MockEmoji, MockRole, create_guild

FORM = "reaction_roles"

GAMES_MENU = "0123456789abcdef0123456789abcdef"
COLOURS_MENU = "fedcba9876543210fedcba9876543210"
ROLES = {"Gamer": 210, "Artista": 211, "Leitor": 212, "Azul": 213, "Verde": 214}
CHANNELS = {"cargos": 103, "cores": 104}


REPLY = "Parabéns, {user}! Você recebeu o cargo {role}! 🐶"


PICTURES = {"server": "Foto do servidor", "custom": "Personalizada", "none": "Nenhuma"}
KINDS = {"select": "Menu de seleção", "reactions": "Reações"}
SELECT_TEXT = "Clique em **Escolher meus cargos** para pegar ou largar um cargo!"


def menu(
    menu_id: str,
    channel: int,
    roles: list,
    mode: str = "several",
    title: str = "🏷️ Escolha seus cargos",
    text: str = SELECT_TEXT,
    footer: str | None = None,
    image: str | None = None,
    reply: str | None = REPLY,
    reply_mode: str = "default",
    picture: str | None = "none",
    kind: str | None = "select",
    side_image: str | None = None,
) -> dict:
    """One menu as the card saves it: `roles` (ids) in `channel`, in `mode`, its menu
    content one line under its title, the text, footer and image kept hidden beside
    it, the image beside its title (`server`, `custom` with `side_image`, or `none`),
    its kind (`select` or `reactions`), each None for a menu saved with no such
    choice, and its message to a member who picks a role, Keiko's, the admin's own
    or none (`reply_mode`)."""
    content = "Conteúdo do menu"
    message = "Mensagem para o membro"
    pictured = (
        {}
        if picture is None
        else {
            "picture": {
                "value": PICTURES[picture],
                "title": "Imagem lateral do menu",
                "_raw_value": picture,
            }
        }
    )
    if side_image:
        pictured["side_image"] = {
            "value": side_image,
            "title": "Imagem/GIF personalizada",
            "hidden": True,
        }
    kinded = (
        {}
        if kind is None
        else {
            "kind": {
                "value": KINDS[kind],
                "title": "Tipo do menu",
                "_raw_value": kind,
            }
        }
    )
    return {
        **pictured,
        **kinded,
        "channel": {"value": str(channel), "title": "Canal", "style": "channel"},
        "text": {"value": text, "title": content, "hidden": True},
        "image": {"value": image, "title": content, "hidden": True},
        "title": {"value": title, "title": content},
        "footer": {"value": footer, "title": "Rodapé", "hidden": True},
        "mode": {
            "value": "Vários cargos" if mode == "several" else "Só um",
            "title": "Modo",
            "_raw_value": mode,
        },
        "roles": {
            "value": [str(role) for role in roles],
            "title": "Cargos",
            "style": "role",
        },
        "reply": {
            "value": [reply] if reply else [],
            "title": message,
            "style": "quote",
        },
        "reply_mode": {"value": reply_mode, "title": message, "hidden": True},
        "state": {"menu_id": menu_id},
    }


ENABLED = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "menus": {
        "style": "composition",
        "values": [
            menu(GAMES_MENU, CHANNELS["cargos"], [ROLES["Gamer"], ROLES["Artista"]]),
            menu(
                COLOURS_MENU,
                CHANNELS["cores"],
                [ROLES["Azul"], ROLES["Verde"]],
                mode="one",
                title="🎨 Escolha sua cor",
                text="Uma cor por membro!",
            ),
        ],
    },
}
PAUSED = {**ENABLED, "enabled": False}


@dataclass
class MenuChannel(MockChannel):
    """A text channel whose messages land on the scenario's screen, where members
    click them; one deleted is no longer found by its id, as on Discord."""

    scenario: Any = None

    async def _handle_send(
        self, content=None, *, embed=None, view=None, delete_after=None, **kwargs
    ):
        if "send_messages" in self.denied:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        message = self.scenario.post(view, embed=embed)
        message.channel = self
        self._sent_messages.append(message)
        return message

    async def _handle_fetch_message(self, message_id):
        for message in self._sent_messages:
            if str(message.id) == str(message_id) and not message.deleted:
                return message
        raise discord.NotFound(
            SimpleNamespace(status=404, reason="Not Found"),
            {"code": 10008, "message": "Unknown Message"},
        )


def menu_server():
    """The mock server with the menus' roles, all below Keiko's."""
    guild = create_guild()
    for name, role_id in ROLES.items():
        guild.roles.append(MockRole(id=role_id, name=name, position=2, guild=guild))
    return guild


def menu_scenario(scenario_factory, locale: str = "pt-br", guild=None):
    """A scenario on the menus' server, whose menu channels post on its screen."""
    guild = guild or menu_server()
    scenario = scenario_factory(locale=locale, guild=guild)
    for name, channel_id in CHANNELS.items():
        guild.add_channel(MenuChannel(id=channel_id, name=name, scenario=scenario))
    return scenario


def channel(scenario, name: str = "cargos") -> MenuChannel:
    """The menu channel `name` of the scenario's server."""
    return scenario.guild.get_channel(CHANNELS[name])


def posted(scenario, name: str = "cargos") -> list:
    """The menus Keiko posted in the channel `name` that are still there."""
    return [
        message
        for message in channel(scenario, name).get_all_messages()
        if not message.deleted
    ]


async def open_card(scenario_factory, deps, locale, guild=None):
    """The setup opened and its intro confirmed: a menu's card on screen."""
    scenario = await menu_scenario(scenario_factory, locale, guild).start_command(FORM)
    await scenario.confirm()
    return scenario


async def set_up_menu(
    scenario_factory,
    deps,
    locale="pt-br",
    roles=("Gamer", "Artista"),
    only_one=False,
    guild=None,
    channel_name="cargos",
    kind=None,
    emojis=None,
):
    """The setup walked with one menu of `roles` in `channel_name`, of `kind` when
    given (a select, the default, otherwise), each role of `emojis` given that emoji
    in Escolher emojis, saved: the menu posted there and the activation on screen,
    its panel one `panel_after_the_setup` away (`general` keeps what it posts off
    the screen, as a channel the admin is not looking at)."""
    scenario = await open_card(scenario_factory, deps, locale, guild)
    await pick_channel(scenario, channel_name)
    if kind:
        await pick_kind(scenario, kind)
    await pick_roles(scenario, *roles)
    if emojis:
        await choose_emojis(scenario, emojis)
    if only_one:
        await pick_only_one(scenario)
    await scenario.click("done")
    await scenario.confirm()
    return scenario


async def add_menu(scenario, channel_name="cores", roles=("Azul", "Verde")):
    """Add on the panel, a menu of `roles` in `channel_name` saved."""
    await scenario.click("add", on_message=admin_screen(scenario))
    await pick_channel(scenario, channel_name)
    await pick_roles(scenario, *roles)
    await scenario.click("done")


async def pick_channel(scenario, name: str = "cargos"):
    """The menu's channel picked on the card."""
    await scenario.select_option(name, target="channel")


async def pick_roles(scenario, *names: str):
    """The menu's roles picked on the card."""
    await scenario.select_option(list(names or ("Gamer", "Artista")), target="roles")


async def pick_only_one(scenario):
    """The menu's mode set to only one role."""
    await scenario.select_option("one", target="mode")


async def pick_kind(scenario, kind: str):
    """The menu's kind picked on the card: `select` or `reactions`."""
    await scenario.select_option(kind, target="kind")


def server_emoji(
    scenario, name: str, emoji_id: int = 900000000000000001, usable: bool = True
) -> str:
    """One of the server's own emojis, `name`, added to the scenario's server, one
    Keiko cannot use unless `usable`. Returns the text a message writes it as."""
    emoji = MockEmoji(id=emoji_id, name=name, usable=usable)
    scenario.guild.emojis.append(emoji)
    return str(emoji)


def more_roles(guild, *names: str) -> list:
    """Roles `names` added to `guild` below Keiko's, after the menus' own. Returns
    their ids."""
    added = []
    for name in names:
        role = MockRole(id=300 + len(guild.roles), name=name, position=2, guild=guild)
        guild.roles.append(role)
        added.append(role.id)
    return added


async def choose_emojis(scenario, typed: dict, page: int = 0):
    """Escolher emojis on a menu of reactions' card (its button of the roles `page`
    holds), each role of `typed`, by name, given that text in its field."""
    await scenario.click("customize:emojis" + (f"${page}" if page else ""))
    await scenario.submit_modal({f"@{role}": text for role, text in typed.items()})


async def pick_picture(scenario, picture: str, upload: str = ""):
    """The image beside the menu's title picked on the menu content's screen (the
    server's icon `server`, `custom` with the file `upload` names, or `none`), then
    back to the card."""
    await scenario.click("customize:content")
    await scenario.select_option(picture, target="picture")
    if upload:
        await scenario.click("customize:side_image")
        await scenario.submit_file_upload(filename=upload)
    await scenario.go_back()


async def type_message(
    scenario, title: str, text: str, image: str = "", footer: str = ""
):
    """The menu's text typed on the menu content's screen: its title and text and,
    when given, its footer and the picture `image` names uploaded in the same modal,
    then back to the card."""
    await scenario.click("customize:content")
    await scenario.click("customize:message")
    title_label, text_label, footer_label, image_label = scenario.pending_modal_fields()
    typed = {title_label: title, text_label: text, footer_label: footer}
    if image:
        typed[image_label] = image
    await scenario.submit_modal(typed)
    await scenario.go_back()


async def pick_reply(scenario, mode: str):
    """The menu's message to the user picked on its select: Keiko's (`default`), the
    admin's own (`custom`) or none."""
    await scenario.select_option(mode, target="reply_mode")


async def open_panel(scenario_factory, deps, locale, seed_with=None, guild=None):
    """The menus saved (`seed_with` the document, ENABLED by default), then the panel
    opened on the menus' server."""
    seed_document(deps, FORM, seed_with or ENABLED)
    return await menu_scenario(scenario_factory, locale, guild).start_command(FORM)


def admin_screen(scenario):
    """The admin's own screen, the panel or a card, past the menus Keiko posted and
    the members' private answers since."""
    return [
        message
        for message in scenario.live_messages
        if message.ephemeral
        and any(
            not isinstance(item, discord.ui.DynamicItem)
            for item in message.registered_items
        )
    ][-1]


async def edit_menu(scenario, index: int = 0):
    """Edit on the panel's menu at `index`: its card on screen."""
    await scenario.click(f"section:menus${index}", on_message=admin_screen(scenario))


async def open_menu(scenario, menu_id: str):
    """The scenario's user clicks Escolher meus cargos of the saved menu `menu_id`,
    as Discord delivers a click on a posted menu: by its custom id alone. Returns the
    interaction."""
    return await scenario.click_custom_id(PickRolesButton(menu_id).custom_id)


def buttons(message) -> list:
    """The buttons under a posted menu, as the member sees them."""
    return [
        item.item
        for item in message.registered_items
        if isinstance(item, discord.ui.DynamicItem)
        and isinstance(item.item, discord.ui.Button)
    ]


def menu_id(scenario, index: int = 0) -> str:
    """The id the saved menu at `index` keeps its posted message under."""
    saved = scenario.get_persisted("guild", FORM, {})["menus"]["values"]
    return saved[index]["state"]["menu_id"]


def error_title(name: str, locale: str = "pt-br") -> str:
    """The title of a refusal as the member reads it."""
    return f"🚨 {ml(f'reaction_roles.ui.errors.{name}.title', locale)}"


def seed(deps):
    """The enabled menus saved."""
    seed_document(deps, FORM, ENABLED)


def seed_paused(deps):
    """The paused menus saved."""
    seed_document(deps, FORM, PAUSED)


def answers(scenario) -> list:
    """The private answers the member reads now, oldest first: their select of a
    menu, with its text."""
    return [
        message
        for message in scenario.live_messages
        if message.ephemeral and message.content
    ]


async def open_picker(scenario, message, member: Any | None = None):
    """`member` (the scenario's user by default) clicks the one button of a menu of
    a select, as Discord routes it to a message no view holds: their own select on
    screen. Returns the interaction."""
    [button] = [
        item
        for item in message.registered_items
        if isinstance(item, discord.ui.DynamicItem)
    ]
    click = scenario.interaction(on_message=message, target=button)
    if member is not None:
        click.user = member
    return await scenario.click_after_restart(
        button, on_message=message, interaction=click
    )


async def pick_my_roles(scenario, *names: str):
    """The member keeps `names` (none to drop every one) on their own select of a
    menu, and closes it."""
    await scenario.select_option([str(ROLES[name]) for name in names])


def picked_on(message) -> list:
    """The roles a member's own select shows picked, by name."""
    names = {str(role_id): name for name, role_id in ROLES.items()}
    [select] = [
        item.item
        for item in message.registered_items
        if isinstance(item, discord.ui.DynamicItem)
    ]
    return [names[option.value] for option in select.options if option.default]


def keycap(role: str, roles=("Gamer", "Artista")) -> str:
    """The emoji a role wears on a menu of reactions of `roles`, in their order."""
    return Emojis.KEYCAPS[list(roles).index(role)]


async def react_role(
    scenario, message, role: str, member: Any | None = None, roles=("Gamer", "Artista")
):
    """`member` (the scenario's user by default) reacts with the role's emoji on a
    menu of reactions of `roles`."""
    await scenario.react(message, keycap(role, roles), member=member)


async def unreact_role(
    scenario, message, role: str, member: Any | None = None, roles=("Gamer", "Artista")
):
    """`member` (the scenario's user by default) takes back their reaction with the
    role's emoji on a menu of reactions of `roles`."""
    await scenario.unreact(message, keycap(role, roles), member=member)


def reacted(message) -> dict:
    """Who reacted with each emoji on a menu: `keiko` for Keiko's own, then the ids
    of the members, by emoji."""
    return {
        reaction.emoji: (["keiko"] if reaction.me else []) + reaction.user_ids
        for reaction in message.reactions
    }
