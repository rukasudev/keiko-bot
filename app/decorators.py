"""The decorators every slash command of Keiko is built with."""

import functools
from collections.abc import Callable, Coroutine
from typing import Any, Concatenate, ParamSpec, TypeVar

import discord
from discord import app_commands
from discord.app_commands import Command
from discord.ext import commands

from app.core import analytics
from app.core.commands import commands as registered_commands
from app.core.servers import may_configure
from app.core.trace import trace_scope
from app.core.utils import is_guild_admin
from app.ui.message_actions import refuse_member

Params = ParamSpec("Params")
BindingT = TypeVar("BindingT", bound=app_commands.Group | commands.Cog)
Callback = Callable[
    Concatenate[BindingT, discord.Interaction[Any], Params], Coroutine[Any, Any, None]
]


def keiko_command(
    *,
    name: str | app_commands.locale_str = "",
    description: str | app_commands.locale_str = "...",
    nsfw: bool = False,
    auto_locale_strings: bool = True,
    extras: dict[Any, Any] | None = None,
) -> Callable[[Callback[BindingT, Params]], Command[BindingT, Params, None]]:
    """A slash command traced and counted as one attempt, named `name`."""

    def decorator(
        func: Callback[BindingT, Params],
    ) -> Command[BindingT, Params, None]:
        async def wrapper(
            self: BindingT,
            interaction: discord.Interaction[Any],
            /,
            *args: Params.args,
            **kwargs: Params.kwargs,
        ) -> None:
            command_name = (
                interaction.command.qualified_name
                if interaction.command
                else (str(name) or func.__name__)
            )
            async with trace_scope(
                command_name,
                opening=f"`/{command_name}` started",
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                source="slash",
                is_admin=is_guild_admin(interaction.user),
                command=command_name,
            ) as trace:
                feature = getattr(interaction.command, "_attr", None)
                if feature:
                    trace.feature = feature

                async with analytics.counting_attempt(
                    trace, interaction.guild_id, feature
                ):
                    await func(self, interaction, *args, **kwargs)

        functools.update_wrapper(wrapper, func)
        return Command(
            name=name if name != "" else func.__name__,
            description=description,
            callback=wrapper,
            parent=None,
            nsfw=nsfw,
            auto_locale_strings=auto_locale_strings,
            extras=extras or {},
        )

    return decorator


def keiko_admin_only(
    func: Callback[BindingT, Params],
) -> Callback[BindingT, Params]:
    """The command, answered only for whoever may configure Keiko (Administrator,
    Manage Server or a Tutor do Keiko); anyone else is told so, with the invite,
    naming the feature whose command it is."""

    async def wrapper(
        self: BindingT,
        interaction: discord.Interaction[Any],
        /,
        *args: Params.args,
        **kwargs: Params.kwargs,
    ) -> None:
        if not await may_configure(interaction):
            await refuse_member(interaction, _feature_of(self))
            return

        await func(self, interaction, *args, **kwargs)

    functools.update_wrapper(wrapper, func)
    return wrapper


def _feature_of(binding: Any) -> str:
    owner = next(
        (command for command in registered_commands() if type(binding) in command.cogs),
        None,
    )
    return owner.key if owner is not None and owner.on_setup else ""
