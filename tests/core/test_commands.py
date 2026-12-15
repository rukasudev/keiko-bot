"""The command registry, its dispatch and the cogs it loads, against a fake
`app.commands.COMMANDS`.

The registry reads the list lazily and once, so each test installs its own list as
the `app.commands` module and forgets the cached read before and after (`declare`,
in `tests/core/conftest.py`).
"""

import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import app_commands

from app.core import dispatch, groups, trace
from app.core.app_commands import listed_commands
from app.core.commands import (
    PARENT_GROUPS,
    Command,
    GuildJoined,
    GuildLeft,
    Hooks,
    JoinStage,
    MemberJoined,
    MemberLeft,
    MessageEdited,
    MessageSent,
    ReactionChanged,
    Reminder,
    VoiceChanged,
    WebhookEvent,
    WebhookReply,
    command_for,
    commands,
    job_named,
    member_hooks,
    message_hooks,
    named_jobs,
    prefix_hooks,
    reaction_hooks,
    reminder_handlers,
    schedule_handlers,
    setup_feature,
    setup_features,
    webhook_handlers,
)
from app.core.utils import command_extensions
from app.types.cogs import Cog, Group
from tests.mocks.discord import (
    MockVoiceChannel,
    create_guild,
    create_member,
    member_removed,
    voice_change,
)

pytestmark = pytest.mark.unit


class Stray(Group, name="stray", description="A subgroup for the tests."):
    """A slash subgroup no real command declares."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        super().__init__()


class Videos(Group, name="notices", description="A subgroup two commands share."):
    """The notices subgroup as the videos command declares it."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(name="videos", description="d")
    async def anything(self, interaction: discord.Interaction) -> None:
        """Answer nothing."""


class Lives(Group, name="notices", description="A subgroup two commands share."):
    """The notices subgroup as the lives command declares it."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(name="lives", description="d")
    async def anything_else(self, interaction: discord.Interaction) -> None:
        """Answer nothing."""


class MoreVideos(Group, name="notices", description="A subgroup two commands share."):
    """A third command that takes a leaf name the videos command already has."""

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(name="videos", description="d")
    async def again(self, interaction: discord.Interaction) -> None:
        """Answer nothing."""


class Loose(Cog):
    """A cog whose module has no `setup(bot)`."""


def _recorder(calls: list[str], name: str, answer: Any = None):
    async def hook(_context: Any) -> Any:
        calls.append(name)
        return answer

    return hook


def _failing(calls: list[str], name: str):
    async def hook(_context: Any) -> None:
        calls.append(name)
        raise RuntimeError(f"{name} broke")

    return hook


def _message(content: str, guild_id: Any = "10") -> MessageSent:
    return MessageSent(guild_id, "20", "30", content, message=None)


def test_commands_keep_the_declared_order_and_read_the_list_once(declare):
    declare(Command("first"), Command("second"), Command("third"))

    assert [command.key for command in commands()] == ["first", "second", "third"]
    assert commands() is commands(), "the list is read once and cached"
    assert command_for("second").key == "second"


def test_an_unknown_key_is_refused(declare):
    declare(Command("first"))

    with pytest.raises(KeyError):
        command_for("missing")


def test_a_key_declared_twice_is_refused(declare):
    declare(Command("same"), Command("same"))

    with pytest.raises(ValueError, match="command key 'same'"):
        commands()


def test_no_command_is_keyed_global(declare):
    """`global` owns the facts and the context every command shares, so a command
    under that key would read as the catalog."""
    declare(Command("global"))

    with pytest.raises(ValueError, match="no command is keyed 'global'"):
        commands()


@pytest.mark.parametrize("key", ["buttons", "commands", "errors", "locales", "texts"])
def test_no_command_is_keyed_like_a_shared_copy_file(declare, key):
    """Each file of `app/languages/` loads its copy under its stem, so a command under
    that key would load its own copy beside the shared one and read either."""
    declare(Command(key))

    with pytest.raises(
        ValueError,
        match=f"no command is keyed '{key}': app/languages/{key}.yml loads the shared",
    ):
        commands()


def test_a_reminder_title_owned_by_two_commands_is_refused(declare):
    declare(
        Command("first", reminders={"renewal": lambda _reminder: None}),
        Command("second", reminders={"renewal": lambda _reminder: None}),
    )

    with pytest.raises(ValueError, match="reminder title 'renewal'"):
        commands()
    with pytest.raises(ValueError, match="reminder title 'renewal'"):
        reminder_handlers()


def test_a_schedule_or_reminder_with_no_job_name_is_refused(declare):
    """Every schedule kind and reminder title a command runs is named in its jobs, so
    the log channels never show a job by its key."""

    async def due(_schedules: Any) -> None:
        return None

    declare(Command("owner", schedules={"live": due}, jobs={"other": "Other"}))

    with pytest.raises(ValueError, match=r"owner runs \['live'\] with no name"):
        commands()


def test_a_job_is_named_as_its_command_declares_it_in_the_declared_order(declare):
    async def due(_schedules: Any) -> None:
        return None

    declare(
        Command(
            "lives", emoji="🔴", schedules={"live": due}, jobs={"live": "Live check"}
        ),
        Command("roles", emoji="👩‍🎓", jobs={"resync": "Roles resync"}),
    )

    assert named_jobs() == {
        "live": ("Live check", "🔴"),
        "resync": ("Roles resync", "👩‍🎓"),
    }
    assert job_named("resync") == ("Roles resync", "👩‍🎓")
    assert job_named("unknown") is None


def test_a_webhook_event_owned_by_two_commands_is_refused(declare):
    def reply(_event: WebhookEvent) -> WebhookReply:
        return WebhookReply(200, "ok")

    declare(
        Command("first", webhooks={"service.event": reply}),
        Command("second", webhooks={"service.event": reply}),
    )

    with pytest.raises(ValueError, match="webhook event 'service.event'"):
        webhook_handlers()


def test_a_schedule_kind_owned_by_two_commands_is_refused(declare):
    async def due(_schedules: Any) -> None:
        return None

    declare(
        Command("first", schedules={"live": due}),
        Command("second", schedules={"live": due}),
    )

    with pytest.raises(ValueError, match="schedule kind 'live'"):
        commands()
    with pytest.raises(ValueError, match="schedule kind 'live'"):
        schedule_handlers()


@pytest.mark.parametrize("placement", [{"group": "moderation"}, {"category": "alerts"}])
def test_a_group_or_category_that_is_no_parent_group_is_refused(declare, placement):
    declare(Command("typo", **placement))

    with pytest.raises(ValueError, match="'typo' declares the .* no parent group"):
        commands()


def test_a_setup_row_in_no_category_is_refused(declare):
    declare(Command("homeless", on_setup=True))

    with pytest.raises(
        ValueError, match="'homeless' is offered on /setup in no category"
    ):
        commands()


def test_the_parent_groups_are_the_table_in_its_order():
    parents = (
        groups.Moderations,
        groups.Notifications,
        groups.Community,
        groups.Integrations,
    )

    assert [parent.group_key for parent in parents] == list(PARENT_GROUPS)


async def test_a_subgroup_under_no_parent_group_is_refused(declare):
    declare(Command("orphan", cogs=(Stray,)))
    bot = MagicMock()
    bot.add_cog = AsyncMock()

    with pytest.raises(ValueError, match="'orphan' declares the subgroup Stray"):
        await groups.setup(bot)
    assert bot.add_cog.await_count == 0


@pytest.mark.parametrize("parent", list(PARENT_GROUPS))
async def test_a_subgroup_is_attached_under_its_parent_group(declare, parent):
    """Each parent group, the community included, holds the subgroups declared under
    it, and one that holds nothing is left out, so Discord lists no empty group."""
    declare(Command("placed", cogs=(Stray,), group=parent))
    bot = MagicMock()
    bot.add_cog = AsyncMock()

    await groups.setup(bot)

    added = {
        cog.group_key: cog
        for cog in (call.args[0] for call in bot.add_cog.await_args_list)
    }
    assert list(added) == [parent], "a parent group holding nothing is left out"
    assert [command.name for command in added[parent].app_command.commands] == ["stray"]


async def _parents(bot: MagicMock) -> dict[str, Any]:
    bot.add_cog = AsyncMock()
    await groups.setup(bot)
    return {
        cog.group_key: cog
        for cog in (call.args[0] for call in bot.add_cog.await_args_list)
    }


async def test_two_commands_add_their_leaves_to_one_subgroup_of_their_name(declare):
    """Two commands that declare a subgroup of one name under one parent group share
    it on Discord, each leaf opening the command that declares it."""
    declare(
        Command("videos", cogs=(Videos,), group="notifications"),
        Command("lives", cogs=(Lives,), group="notifications"),
    )
    parents = await _parents(MagicMock())
    notifications = parents["notifications"].app_command
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    tree.add_command(notifications)

    listed = await listed_commands(tree, "en-us")

    assert [subgroup.name for subgroup in notifications.commands] == ["notices"]
    assert {command.english: command.key for command in listed} == {
        "/notifications notices videos": "videos",
        "/notifications notices lives": "lives",
    }


async def test_a_leaf_name_two_commands_declare_in_one_subgroup_is_refused(declare):
    declare(
        Command("videos", cogs=(Videos,), group="notifications"),
        Command("more_videos", cogs=(MoreVideos,), group="notifications"),
    )

    with pytest.raises(app_commands.CommandAlreadyRegistered):
        await _parents(MagicMock())


def test_a_cog_whose_module_has_no_setup_is_refused():
    with pytest.raises(ValueError, match="'loose' declares the cog Loose"):
        command_extensions(Command("loose", cogs=(Loose,)))


def test_setup_lists_only_the_commands_with_a_row_in_the_declared_order(declare):
    declare(
        Command("plain"),
        Command("second", group="moderations", on_setup=True),
        Command("first", group="moderations", on_setup=True),
    )

    assert [command.key for command in setup_features()] == ["second", "first"]


def test_the_setup_feature_of_a_key_is_the_command_setup_offers(declare):
    declare(
        Command("plain"),
        Command("offered", group="moderations", on_setup=True),
    )

    assert setup_feature("offered") is command_for("offered")
    assert setup_feature("plain") is None
    assert setup_feature("missing") is None


def test_the_category_is_the_group_unless_declared(declare):
    declare(
        Command("grouped", group="moderations"),
        Command("placed", group="moderations", category="notifications"),
    )

    assert command_for("grouped").category == "moderations"
    assert command_for("placed").category == "notifications"


def test_answering_the_prefix_is_derived_from_the_prefix_hook(declare):
    declare(
        Command("answers", hooks=Hooks(prefixed_message=_recorder([], "a", True))),
        Command("silent", hooks=Hooks(message_sent=_recorder([], "s"))),
    )

    assert command_for("answers").answers_prefix
    assert not command_for("silent").answers_prefix


def test_member_hooks_run_by_join_stage_then_in_the_declared_order(declare):
    calls: list[str] = []
    declare(
        Command("announces", hooks=Hooks(member_joined=_recorder(calls, "announces"))),
        Command("quiet"),
        Command(
            "changes",
            hooks=Hooks(
                member_joined=_recorder(calls, "changes"),
                join_stage=JoinStage.CHANGES_MEMBER,
            ),
        ),
        Command("later", hooks=Hooks(member_joined=_recorder(calls, "later"))),
    )

    assert [key for key, _hook in member_hooks()] == ["changes", "announces", "later"]


@pytest.mark.parametrize(
    "hook, run, context",
    [
        ("member_joined", dispatch.member_joined, MemberJoined("10", "20", None)),
        ("member_left", dispatch.member_left, MemberLeft("10", "20", None)),
        (
            "voice_changed",
            dispatch.voice_changed,
            VoiceChanged("10", "20", None, None, None),
        ),
    ],
)
async def test_a_failing_hook_never_stops_the_next_one(
    declare, caplog, hook, run, context
):
    calls: list[str] = []
    declare(
        Command("broken", hooks=Hooks(**{hook: _failing(calls, "broken")})),
        Command("next", hooks=Hooks(**{hook: _recorder(calls, "next")})),
    )

    with caplog.at_level(logging.ERROR):
        async with trace.listener(f"on_{hook}", "10", user_id="20") as work:
            await run(work, context)

    assert calls == ["broken", "next"]
    assert any("(broken)" in record.getMessage() for record in caplog.records), (
        "the failure is logged under the part named after the command's key"
    )


async def test_the_first_prefix_hook_that_answers_wins(declare):
    calls: list[str] = []
    declare(
        Command("declines", hooks=Hooks(prefixed_message=_recorder(calls, "d", False))),
        Command("answers", hooks=Hooks(prefixed_message=_recorder(calls, "a", True))),
        Command("never", hooks=Hooks(prefixed_message=_recorder(calls, "n", True))),
        Command("every", hooks=Hooks(message_sent=_recorder(calls, "every"))),
    )

    async def server_prefix() -> str:
        return "k!"

    async with trace.listener("on_message", "10") as work:
        await dispatch.message_sent(work, _message("k!ping"), server_prefix())

    assert calls == ["d", "a", "every"]


async def test_a_failing_prefix_hook_ends_the_prefix_chain(declare):
    calls: list[str] = []
    seen: list[MessageSent] = []

    async def every(context: MessageSent) -> None:
        seen.append(context)

    declare(
        Command("fails", hooks=Hooks(prefixed_message=_failing(calls, "f"))),
        Command("never", hooks=Hooks(prefixed_message=_recorder(calls, "n", True))),
        Command("every", hooks=Hooks(message_sent=every)),
    )

    async def server_prefix() -> str:
        return "k!"

    async with trace.listener("on_message", "10") as work:
        await dispatch.message_sent(work, _message("k!ping"), server_prefix())

    assert calls == ["f"]
    assert [context.prefix_handled for context in seen] == [True]


async def test_a_declined_prefix_leaves_the_message_unhandled(declare):
    seen: list[MessageSent] = []

    async def every(context: MessageSent) -> None:
        seen.append(context)

    declare(
        Command("declines", hooks=Hooks(prefixed_message=_recorder([], "d", False))),
        Command("every", hooks=Hooks(message_sent=every)),
    )

    async def server_prefix() -> str:
        return "k!"

    async with trace.listener("on_message", "10") as work:
        await dispatch.message_sent(work, _message("k!ping"), server_prefix())

    assert [(context.prefix, context.prefix_handled) for context in seen] == [
        ("k!", False)
    ]


async def test_a_message_off_the_prefix_reaches_only_the_message_hooks(declare):
    calls: list[str] = []
    declare(
        Command("answers", hooks=Hooks(prefixed_message=_recorder(calls, "a", True))),
        Command("every", hooks=Hooks(message_sent=_recorder(calls, "every"))),
    )

    async def server_prefix() -> str:
        return "k!"

    async with trace.listener("on_message", "10") as work:
        await dispatch.message_sent(work, _message("hello"), server_prefix())

    assert calls == ["every"]


async def test_a_prefix_that_cannot_be_read_skips_only_the_prefix_hooks(declare):
    calls: list[str] = []
    seen: list[MessageSent] = []

    async def every(context: MessageSent) -> None:
        calls.append("every")
        seen.append(context)

    declare(
        Command("answers", hooks=Hooks(prefixed_message=_recorder(calls, "a", True))),
        Command("every", hooks=Hooks(message_sent=every)),
    )

    async def unreadable() -> str:
        raise RuntimeError("settings unreachable")

    async with trace.listener("on_message", "10") as work:
        await dispatch.message_sent(work, _message("k!ping"), unreadable())

    assert calls == ["every"]
    assert [context.prefix_handled for context in seen] == [True]


async def test_a_direct_message_reaches_only_the_message_hooks(declare):
    seen: list[MessageSent] = []

    async def every(context: MessageSent) -> None:
        seen.append(context)

    declare(
        Command("answers", hooks=Hooks(prefixed_message=_recorder([], "a", True))),
        Command("every", hooks=Hooks(message_sent=every)),
    )

    async with trace.listener("on_message", None) as work:
        await dispatch.message_sent(work, _message("k!ping", guild_id=None))

    assert [context.guild_id for context in seen] == [None]
    assert prefix_hooks() and message_hooks()


async def test_a_reaction_reaches_every_reaction_hook_in_the_declared_order(declare):
    """Step 52 round 9: a member's reaction added to or taken from a server's message
    reaches each command that reads reactions, in the declared order, one failing
    never stopping the next."""
    calls: list[str] = []
    declare(
        Command("first", hooks=Hooks(reaction_changed=_failing(calls, "react-1"))),
        Command("none"),
        Command("second", hooks=Hooks(reaction_changed=_recorder(calls, "react-2"))),
    )
    added = ReactionChanged("10", "30", "40", "50", "1️⃣", True, None, None)

    async with trace.listener("on_raw_reaction_add", "10") as work:
        await dispatch.reaction_changed(work, added)

    assert calls == ["react-1", "react-2"]
    assert [key for key, _hook in reaction_hooks()] == ["first", "second"]


async def test_edit_and_guild_join_and_leave_hooks_run_in_the_declared_order(declare):
    calls: list[str] = []
    declare(
        Command(
            "first",
            hooks=Hooks(
                message_edited=_recorder(calls, "edit-1"),
                guild_joined=_recorder(calls, "join-1"),
                guild_left=_recorder(calls, "gone-1"),
            ),
        ),
        Command(
            "second",
            hooks=Hooks(
                message_edited=_recorder(calls, "edit-2"),
                guild_joined=_recorder(calls, "join-2"),
                guild_left=_recorder(calls, "gone-2"),
            ),
        ),
    )

    async with trace.listener("on_raw_message_edit", "10") as work:
        await dispatch.message_edited(work, MessageEdited("10", "30", None, None))
    async with trace.listener("on_guild_join", "10") as work:
        await dispatch.guild_joined(work, GuildJoined("10", guild=None))
    async with trace.listener("on_guild_remove", "10") as work:
        await dispatch.guild_left(work, GuildLeft("10", guild=None))

    assert calls == ["edit-1", "edit-2", "join-1", "join-2", "gone-1", "gone-2"]


async def test_leave_and_voice_hooks_run_in_the_declared_order(declare):
    calls: list[str] = []
    declare(
        Command(
            "first",
            hooks=Hooks(
                member_left=_recorder(calls, "left-1"),
                voice_changed=_recorder(calls, "voice-1"),
            ),
        ),
        Command("quiet"),
        Command(
            "second",
            hooks=Hooks(
                member_left=_recorder(calls, "left-2"),
                voice_changed=_recorder(calls, "voice-2"),
            ),
        ),
    )

    async with trace.listener("on_raw_member_remove", "10") as work:
        await dispatch.member_left(work, MemberLeft("10", "20", None))
    async with trace.listener("on_voice_state_update", "10") as work:
        await dispatch.voice_changed(work, VoiceChanged("10", "20", None, None, None))

    assert calls == ["left-1", "left-2", "voice-1", "voice-2"]


@pytest.fixture
def heard(declare: Any) -> list[Any]:
    """What a command listening to calls and to members leaving is handed."""
    contexts: list[Any] = []

    async def hear(context: Any) -> None:
        contexts.append(context)

    declare(Command("listens", hooks=Hooks(member_left=hear, voice_changed=hear)))
    return contexts


async def test_a_call_and_a_member_leaving_reach_the_hooks_with_what_changed(heard):
    """Joining a call hands the hooks the state before and after, the call holding
    the member; leaving the server hands them who left, cached or not."""
    from app.core.events import Events

    guild = create_guild()
    call = guild.add_voice_channel(MockVoiceChannel(id=300, name="call"))
    member = create_member(guild, id=111, name="Ana")
    events = Events(SimpleNamespace())

    await events.on_voice_state_update(
        member, *voice_change(member, call, self_mute=True)
    )
    in_the_call = list(call.members)
    await events.on_voice_state_update(member, *voice_change(member, None))
    await events.on_raw_member_remove(member_removed(member))

    joined, out, left = heard
    assert (joined.guild_id, joined.user_id) == (str(guild.id), "111")
    assert joined.before.channel is None and joined.after.channel is call
    assert joined.after.self_mute and in_the_call == [member]
    assert out.before.channel is call and out.after.channel is None
    assert (left.guild_id, left.user_id, left.user) == (str(guild.id), "111", member)


async def test_a_bot_in_a_call_or_leaving_reaches_no_hook(heard):
    from app.core.events import Events

    guild = create_guild()
    call = guild.add_voice_channel(MockVoiceChannel(id=300, name="call"))
    robot = create_member(guild, id=222, name="Robo", bot=True)
    events = Events(SimpleNamespace())

    await events.on_voice_state_update(robot, *voice_change(robot, call))
    await events.on_raw_member_remove(member_removed(robot))

    assert heard == []


@pytest.mark.parametrize(
    "hook, gathered",
    [
        ("persistent_views", dispatch.persistent_views),
        ("dynamic_items", dispatch.dynamic_items),
    ],
)
def test_the_views_and_dynamic_items_of_every_command_are_gathered(
    declare, hook, gathered
):
    declare(
        Command("one", hooks=Hooks(**{hook: lambda: ["item-a", "item-b"]})),
        Command("none"),
        Command("two", hooks=Hooks(**{hook: lambda: ["item-c"]})),
    )

    assert gathered() == ("item-a", "item-b", "item-c")


def test_a_reminder_reaches_the_command_that_owns_its_title(declare):
    """A fired reminder reaches the command owning its title, and its work runs as
    the job of that title, so an error it logs is named as the command names it."""
    handled = []

    def handle(fired: Reminder) -> None:
        running = trace.current_trace()
        handled.append((fired.id, running.job if running else None))

    declare(
        Command("owner", reminders={"renewal": handle}, jobs={"renewal": "Renewal"})
    )

    with trace.trace_scope("reminder", source="webhook") as request:
        assert dispatch.reminder(Reminder("1", "renewal", "notes"))
    assert not dispatch.reminder(Reminder("2", "unknown"))
    assert handled == [("1", "renewal")]
    assert request.job is None, "the request is no job once the reminder is handed"


def test_a_webhook_event_reaches_the_command_that_registered_it(declare):
    def online(event: WebhookEvent) -> WebhookReply:
        return WebhookReply(200, f"{event.name} {event.subject}")

    declare(Command("owner", webhooks={"service.online": online}))

    assert dispatch.webhook(WebhookEvent("service.online", "someone")) == WebhookReply(
        200, "service.online someone"
    )
    assert dispatch.webhook(WebhookEvent("service.offline", "someone")) is None


async def test_due_schedules_reach_the_command_that_owns_their_kind(declare):
    handled: list[Any] = []

    async def due(schedules: Any) -> None:
        handled.append(list(schedules))

    declare(Command("owner", schedules={"live": due}, jobs={"live": "Live check"}))

    assert dispatch.schedule_kinds() == ("live",)
    assert await dispatch.schedules("live", [{"_id": "live:1"}])
    assert not await dispatch.schedules("unknown", [{"_id": "unknown:1"}])
    assert handled == [[{"_id": "live:1"}]]
