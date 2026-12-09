"""The app commands a reader of any server is offered, read from the tree the bot syncs:
each slash command to its leaf and each message menu, in the reader's language, marked
for everyone, for whoever moderates or for whoever configures Keiko."""

import discord
import pytest
from discord import app_commands

from app.core.app_commands import listed_commands
from app.core.utils import ml
from tests.helpers.slash_tree import DISCORD_LOCALES, synced_tree

LOCALES = list(DISCORD_LOCALES)


def leaves(tree, locale):
    """The path of every slash command a member can run, in `locale`."""
    paths = tree.paths()
    return {
        typed[locale]
        for name, typed in paths.items()
        if not any(other.startswith(f"{name} ") for other in paths)
    }


def named(listed, name):
    return next(command for command in listed if command.name == name)


@pytest.mark.parametrize("locale", LOCALES)
async def test_every_slash_command_a_member_can_run_is_listed_once(locale):
    tree = await synced_tree()
    slash = [command.name for command in tree.listed[locale] if not command.menu]

    assert sorted(slash) == sorted(leaves(tree, locale))


@pytest.mark.parametrize("locale", LOCALES)
async def test_a_command_is_named_in_the_readers_language_and_in_english(locale):
    listed = (await synced_tree()).listed[locale]

    help_command = named(listed, f"/{ml('help.command.slash.name', locale)}")

    assert help_command.english == f"/{ml('help.command.slash.name', 'en-us')}"
    assert help_command.description == ml("help.command.slash.description", locale)


@pytest.mark.parametrize("locale", LOCALES)
async def test_a_message_menu_is_listed_by_its_label(locale):
    listed = (await synced_tree()).listed[locale]

    menu = named(listed, ml("translate.command.slash.name", locale))

    assert menu.menu is True
    assert menu.english == ml("translate.command.slash.name", "en-us")
    assert menu.audience == "everyone"


async def test_each_command_is_for_whoever_its_extras_or_its_group_say():
    """/configurar and the link check menu are for whoever configures Keiko, as they
    declare; /moderação's commands are for whoever may manage messages, as the
    group's default permission says; every other command is for everyone."""
    listed = (await synced_tree()).listed["en-us"]
    moderation = f"/{ml('texts.groups.moderations', 'en-us')} "
    configures = (
        f"/{ml('setup.command.slash.name', 'en-us')}",
        ml("block_links.command.slash.commands.check.name", "en-us"),
    )

    for command in listed:
        expected = (
            "admins"
            if command.english in configures
            else "moderators"
            if command.english.startswith(moderation)
            else "everyone"
        )
        assert command.audience == expected, command.english


@pytest.mark.parametrize("locale", LOCALES)
async def test_a_command_whose_cog_is_leaves_sits_straight_under_its_group(locale):
    listed = (await synced_tree()).listed[locale]
    group = ml("texts.groups.moderations", locale)

    clear = named(listed, f"/{group} {ml('clear_messages.command.slash.name', locale)}")
    profile = named(
        listed, f"/{ml('levels.command.slash.commands.profile.name', locale)}"
    )

    assert clear.audience == "moderators"
    assert profile.audience == "everyone"


@pytest.mark.parametrize(
    ("permissions", "audience"),
    [
        (discord.Permissions.none(), "admins"),
        (discord.Permissions(manage_guild=True), "admins"),
        (discord.Permissions(manage_messages=True), "moderators"),
        (None, "everyone"),
    ],
)
async def test_a_command_is_for_whoever_its_default_permission_lets_run_it(
    permissions, audience
):
    """A command whose default permission is empty runs only for admins, as Discord
    reads it, like one that asks for Manage Server; one that asks for a moderator's
    permission is for whoever moderates, and one with none set is for everyone."""
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))

    async def callback(interaction: discord.Interaction) -> None:
        """Answer nothing."""

    command = app_commands.Command(name="ping", description="d", callback=callback)
    command.default_permissions = permissions
    tree.add_command(command)

    [listed] = await listed_commands(tree, "en-us")

    assert listed.audience == audience


async def test_a_command_bound_to_one_server_is_never_listed():
    """The admin server's commands (/admin, /config, its inspection menus) are bound
    to that server; a reader anywhere else is never offered them."""
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))

    async def callback(interaction: discord.Interaction) -> None:
        """Answer nothing."""

    tree.add_command(
        app_commands.Command(name="ping", description="d", callback=callback)
    )
    tree.add_command(
        app_commands.Command(name="admin", description="d", callback=callback),
        guild=discord.Object(id=1),
    )

    listed = await listed_commands(tree, "en-us")

    assert [command.english for command in listed] == ["/ping"]
