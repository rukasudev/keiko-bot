"""The app commands Keiko offers in every server, as a reader sees them: each slash
command to its leaf and each message menu, with who it is for and whether it is about
Keiko itself."""

from dataclasses import dataclass
from typing import Any, Literal

import discord
from discord import app_commands

from app.core.commands import Command, commands, configure_command
from app.core.utils import command_text, parse_valid_locale

ENGLISH = discord.Locale.american_english

Audience = Literal["everyone", "moderators", "admins"]


@dataclass(frozen=True)
class Listed:
    """One app command a reader can run: its name in the reader's language and in
    English, its caption, the key of the command a subgroup's leaf opens (the one whose
    cog declares the leaf, in a subgroup it may share), whether it is a message menu,
    who it is for (everyone, whoever moderates, or whoever configures Keiko), and
    whether it is about Keiko itself."""

    name: str
    english: str
    description: str
    key: str | None
    menu: bool
    audience: Audience = "everyone"
    about: bool = False


async def listed_commands(
    tree: app_commands.CommandTree, locale: Any
) -> tuple[Listed, ...]:
    """Every global app command of `tree` in `locale`: the slash commands to their
    leaves, then the message menus, in the order the tree holds them."""
    reader = parse_valid_locale(locale)
    slash = [
        _slash(command, reader)
        for root in tree.get_commands(type=discord.AppCommandType.chat_input)
        for command in _leaves(root)
    ]
    menus = [
        await _menu(menu, tree, reader)
        for menu in tree.get_commands(type=discord.AppCommandType.message)
        if isinstance(menu, app_commands.ContextMenu)
    ]
    return (*slash, *menus)


def run_of(command: Any) -> tuple[str, str]:
    """The kind of run an app command makes and the name it is recorded by: `slash`
    with its English path, or `context_menu` with the menu's name."""
    if isinstance(command, app_commands.ContextMenu):
        return "context_menu", str(command.name)
    return "slash", english_path(command) or str(getattr(command, "qualified_name", ""))


def english_path(command: Any) -> str:
    """The English name a reader's report names the app command `command` by, as the
    report's command select values it; empty when there is no command."""
    if isinstance(command, app_commands.Command):
        path = command.qualified_name
        return f"/{_extra(command, ENGLISH, 'locale_qualified_name', path)}"

    return ""


def configure_path() -> str:
    """The English name of the slash command every feature is set up through, as the
    report's command select values it."""
    return f"/{command_text(configure_command(), 'command.slash.name', 'en-us')}"


def _leaves(root: Any) -> list[app_commands.Command[Any, ..., Any]]:
    if isinstance(root, app_commands.Group):
        return [
            command
            for command in root.walk_commands()
            if isinstance(command, app_commands.Command)
        ]
    return [root] if isinstance(root, app_commands.Command) else []


def _slash(
    command: app_commands.Command[Any, ..., Any], reader: discord.Locale
) -> Listed:
    path = command.qualified_name
    return Listed(
        name=f"/{_extra(command, reader, 'locale_qualified_name', path)}",
        english=f"/{_extra(command, ENGLISH, 'locale_qualified_name', path)}",
        description=_extra(
            command, reader, "locale_qualified_desc", command.description
        ),
        key=_declared_by(command),
        menu=False,
        audience=_audience(command, command.parent, command.root_parent),
        about=_about_keiko(command),
    )


def _declared_by(command: app_commands.Command[Any, ..., Any]) -> str | None:
    owner = _owner(command) if command.parent is not None else None
    return owner.key if owner is not None else None


def _owner(command: app_commands.Command[Any, ..., Any]) -> Command | None:
    cog = type(command.binding)
    return next((declared for declared in commands() if cog in declared.cogs), None)


def _about_keiko(command: app_commands.Command[Any, ..., Any]) -> bool:
    owner = _owner(command)
    return owner is not None and owner.about_keiko


def _extra(
    command: app_commands.Command[Any, ..., Any],
    locale: discord.Locale,
    name: str,
    default: str,
) -> str:
    translated = (command.extras.get(locale.value) or {}).get(name)
    return str(translated) if translated else default


def _audience(*nodes: Any) -> Audience:
    for node in nodes:
        declared = (getattr(node, "extras", None) or {}).get("audience")
        if declared in ("moderators", "admins"):
            return declared  # type: ignore[no-any-return]
    for node in nodes:
        permissions = getattr(node, "default_permissions", None)
        if permissions is None:
            continue
        if (
            permissions.value == 0
            or permissions.administrator
            or permissions.manage_guild
        ):
            return "admins"
        return "moderators"
    return "everyone"


async def _menu(
    menu: app_commands.ContextMenu,
    tree: app_commands.CommandTree,
    reader: discord.Locale,
) -> Listed:
    translator = tree.translator
    payload = await menu.get_translated_payload(tree, translator) if translator else {}
    names = payload.get("name_localizations") or {}
    return Listed(
        name=names.get(reader.value, menu.name),
        english=names.get(ENGLISH.value, menu.name),
        description="",
        key=None,
        menu=True,
        audience=_audience(menu),
    )
