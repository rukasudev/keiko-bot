import asyncio
from datetime import datetime

import discord
from discord.ext import commands, tasks

from app import logger
from app.bot import DiscordBot
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants
from app.core import analytics, analytics_reports, dispatch, members, trace
from app.core.cogs import features_on
from app.core.commands import (
    GuildJoined,
    GuildLeft,
    MemberJoined,
    MemberLeft,
    MessageEdited,
    MessageSent,
    ReactionChanged,
    VoiceChanged,
)
from app.core.commands import (
    commands as declared_commands,
)
from app.core.servers import (
    default_prefix,
    guess_server_settings,
    guilds_without_settings,
    join_guild,
    leave_guild,
    server_prefix,
)
from app.core.utils import (
    cogs_manager,
    format_relative_time,
    is_guild_admin,
    lazy_commands,
)
from app.data import data
from app.types.cogs import Cog


class Events(Cog, name="events"):
    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        self.pictures: asyncio.Future[None] | None = None
        super().__init__()

    async def cog_load(self) -> None:
        declared_commands()
        self.sweep_forms.start()

    async def cog_unload(self) -> None:
        self.sweep_forms.cancel()

    @tasks.loop(seconds=ViewConstants.FORM_SWEEP_SECONDS)
    async def sweep_forms(self) -> None:
        """Close the forms nobody finished and forget the ones that ended."""
        from app.forms.discord.callbacks import RUNTIME

        try:
            await RUNTIME.sweep()
        except Exception as error:
            logger.warn(
                f"Form sweep failed: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    @sweep_forms.before_loop
    async def before_sweep_forms(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        await self.bot.wait_until_ready()

        if not self.bot.synced:
            await cogs_manager(self.bot, "load", lazy_commands())
            await self.bot.tree.sync()
            await self.bot.tree.sync(
                guild=discord.Object(self.bot.config.ADMIN_GUILD_ID)
            )
            self.bot.synced = True

        for view in dispatch.persistent_views():
            self.bot.add_view(view)

        self.bot.ready_time = datetime.now()
        self.keep_setup_pictures()

        ready_message = (
            f"\n---------------------------------------------------\n"
            f"🎉 Keiko Initialized Successfully!\n"
            f"⏰ Ready Time: {self.bot.ready_time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"🔁 Synced with Tree: {'Yes' if self.bot.synced else 'No'}\n"
            f"🤖 Bot Name: {self.bot.application.name}\n"
            f"👤 Author: {self.bot.application.owner.name}\n"
            f"🏠 Total Guilds: {len(self.bot.guilds)}\n"
            f"👥 Total Users: {sum(guild.member_count or 0 for guild in self.bot.guilds)}\n"
            f"📌 Prefix: {default_prefix()}\n"
            f"🏷️ Version: {self.bot.config.APP_VERSION}\n"
            f"🎮 Current Activity: {self.bot.activity.name}\n"
            f"🐶 Current Status: {self.bot.status.name}️\n"
            f"---------------------------------------------------"
        )
        logger.info(ready_message, log_type=logconstants.APPLICATION_STARTUP_TYPE)

        async with trace.listener("on_ready", None) as ready:
            await ready.run("record", self._record_offline_joins())

    def keep_setup_pictures(self) -> None:
        """Upload, once per process and in the background, the pictures the setup
        screens draw by link."""
        from app.forms.discord.callbacks import keep_setup_pictures

        if self.pictures is None:
            self.pictures = asyncio.ensure_future(
                trace.run_traced(keep_setup_pictures(), "setup pictures", quiet=True)
            )

    async def _record_offline_joins(self) -> None:
        guilds = {str(guild.id): guild for guild in self.bot.guilds}
        missing = await guilds_without_settings(list(guilds))

        for guild_id in missing:
            guild = guilds[guild_id]
            await join_guild(
                guild.id, str(guild.owner_id), guess_server_settings(guild)
            )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        members.remember(member)
        async with trace.listener(
            "on_member_join", member.guild.id, user_id=member.id
        ) as joined:
            await dispatch.member_joined(
                joined, MemberJoined(str(member.guild.id), str(member.id), member)
            )

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent):
        """Every member who leaves a server, the ones discord.py holds and the others."""
        if payload.user.bot:
            return

        async with trace.listener(
            "on_raw_member_remove", payload.guild_id, user_id=payload.user.id
        ) as left:
            await dispatch.member_left(
                left,
                MemberLeft(str(payload.guild_id), str(payload.user.id), payload.user),
            )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot:
            return

        channel = after.channel or before.channel
        async with trace.listener(
            "on_voice_state_update",
            member.guild.id,
            user_id=member.id,
            channel_id=channel.id if channel is not None else None,
        ) as changed:
            await dispatch.voice_changed(
                changed,
                VoiceChanged(
                    str(member.guild.id), str(member.id), member, before, after
                ),
            )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        guild_id = str(message.guild.id) if message.guild is not None else None
        if guild_id is not None:
            members.remember(message.author)
        sent = MessageSent(
            guild_id,
            str(message.author.id),
            str(message.channel.id),
            message.content or "",
            message,
        )
        async with trace.listener(
            "on_message",
            guild_id,
            user_id=message.author.id,
            channel_id=message.channel.id,
            message_length=len(message.content or ""),
        ) as checked:
            prefix = server_prefix(guild_id) if guild_id is not None else None
            await dispatch.message_sent(checked, sent, prefix)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        guild_id = str(payload.guild_id) if payload.guild_id else None
        async with trace.listener(
            "on_raw_message_edit", payload.guild_id, channel_id=payload.channel_id
        ) as checked:
            await dispatch.message_edited(
                checked,
                MessageEdited(guild_id, str(payload.channel_id), payload, self.bot),
            )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        await self._reacted("on_raw_reaction_add", payload, True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        await self._reacted("on_raw_reaction_remove", payload, False)

    async def _reacted(
        self, flow: str, payload: discord.RawReactionActionEvent, added: bool
    ) -> None:
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        keiko = self.bot.user
        if guild is None or keiko is None or payload.user_id == keiko.id:
            return

        async with trace.listener(
            flow,
            payload.guild_id,
            user_id=payload.user_id,
            channel_id=payload.channel_id,
        ) as checked:
            await dispatch.reaction_changed(
                checked,
                ReactionChanged(
                    str(payload.guild_id),
                    str(payload.channel_id),
                    str(payload.message_id),
                    str(payload.user_id),
                    str(payload.emoji),
                    added,
                    guild,
                    payload.member,
                ),
            )

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        members.remember(interaction.user)
        if interaction.type == discord.InteractionType.modal_submit:
            from app.forms.discord.callbacks import RUNTIME

            custom_id = (interaction.data or {}).get("custom_id")
            await RUNTIME.late(interaction, str(custom_id or ""))
            return None

        if interaction.type != discord.InteractionType.application_command:
            return None

        if not interaction.command:
            return None

        async with trace.listener(
            "on_interaction",
            interaction.guild_id,
            user_id=interaction.user.id,
            channel_id=interaction.channel_id,
        ) as invoked:
            await invoked.run("count", self._count_invocation(interaction))

    async def _count_invocation(self, interaction: discord.Interaction) -> None:
        # Context menus are ContextMenu, not Command, so they carry no `_attr`.
        feature = getattr(interaction.command, "_attr", None)

        analytics.record(
            "command.invoked",
            guild_id=interaction.guild_id,
            cog=feature,
            actor=analytics.actor("user", interaction.user.id),
            props={
                "command": interaction.command.qualified_name,
                "source": analytics.resolve_source(interaction),
                "is_admin": is_guild_admin(interaction.user),
            },
        )

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        async with trace.listener("on_guild_join", guild.id) as joined:
            await joined.run("record", self._record_join(guild))
            await dispatch.guild_joined(joined, GuildJoined(str(guild.id), guild))

    async def _record_join(self, guild: discord.Guild) -> None:
        owner_id = str(guild.owner_id)
        exist, total_servers = await join_guild(
            guild.id, owner_id, guess_server_settings(guild)
        )
        action = "Joined new guild" if not exist else "Joined again"

        total_guilds = len(self.bot.guilds)

        analytics.record(
            "guild.joined",
            guild_id=guild.id,
            props={
                "returning": bool(exist),
                "size_bucket": analytics.bucket_size(guild.member_count),
                "owner_guilds": total_servers,
            },
        )

        logger.info(
            f"{action} by <@{owner_id}>\nInvited by: <@{owner_id}> ({total_servers} server{'s' if total_servers != 1 else ''} total)\nTotal servers: {total_guilds}",
            guild_id=guild.id,
            owner_id=guild.owner_id,
            log_type=logconstants.EVENT_JOIN_GUILD_TYPE,
        )

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        async with trace.listener("on_guild_remove", guild.id) as left:
            await left.run("report", self._report_leaving(guild))
            await left.run("snapshot", self._snapshot_leaving(guild))
            await left.run("leave", leave_guild(guild.id, str(self.bot.user.id)))
            await dispatch.guild_left(left, GuildLeft(str(guild.id), guild))

    async def _report_leaving(self, guild: discord.Guild) -> None:
        server = await data().guild_settings.find_settings(guild.id)
        active_commands = await features_on(str(guild.id))

        duration_info = ""
        created_at = (server or {}).get("joined_at")
        if created_at:
            duration_info = f"\nLeft after {format_relative_time(created_at).replace(' ago', '')} (added_at: {created_at.strftime('%Y-%m-%d %H:%M:%S')})"

        commands_info = (
            f"\nActive commands: {', '.join(active_commands)}"
            if active_commands
            else "\nActive commands: none"
        )

        logger.info(
            f"Left guild by {guild.owner_id}{commands_info}{duration_info}",
            guild_id=guild.id,
            owner_id=guild.owner_id,
            log_type=logconstants.EVENT_LEFT_GUILD_TYPE,
        )

    async def _snapshot_leaving(self, guild: discord.Guild) -> None:
        snapshot = await analytics_reports.guild_snapshot(str(guild.id))
        analytics.record("guild.removed", guild_id=guild.id, props=snapshot)
        await analytics.flush()


async def setup(bot: DiscordBot) -> None:
    await bot.add_cog(Events(bot))
