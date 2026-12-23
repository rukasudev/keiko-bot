"""The operator's `/admin`: one command whose hub opens a server, a person, the
subscriptions, Keiko's presence and log channels, the previews, today's log, the
sync and the restart; its find; the log cards' Inspect, select and Open /admin; and
the two context menus. Every screen draws the payload the maintainer approved
(`approved_admin_screens.json`, compared with every custom id left out)."""

import json
import re
import signal
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

import app as app_package
from app.commands.admin import service as admin
from app.commands.admin import subscriptions
from app.commands.admin.cog import Admin
from app.commands.admin.log import Log
from app.commands.admin.log import setup as log_menus
from app.commands.birthdays.service import birthday_schedule_id
from app.config import AppConfig
from app.constants import LogChannels
from app.core import analytics, log_cards
from app.core.commands import command_for
from app.core.utils import ml
from app.data import data, wait
from app.forms.features import feature_keys
from app.forms.features.subscriptions import subscription_feature
from app.integrations.youtube.hub import youtube_renewal_id
from tests.behavioral.flows.common import ADMIN_ID, seed_history
from tests.generators.events import event
from tests.generators.moderations import recorded_server, seed_cog
from tests.helpers.components import card_texts, compared, payload
from tests.mocks.discord import create_guild, create_member

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]

APPROVED = json.loads(
    Path(__file__).with_name("approved_admin_screens.json").read_text(encoding="utf-8")
)
ADMIN, CORGIS, CLUBE, LUCAS = 4242, 1001, 1003, 771000000000000001
OPERATOR = {
    "admin_guild_id": ADMIN,
    "admin_reports_channel_id": 1300000000000000011,
    "admin_logs_channel_id": 1300000000000000012,
    "admin_logs_command_call_id": 1300000000000000013,
    "admin_logs_error_channel_id": 1300000000000000014,
    "admin_logs_files_channel_id": 1300000000000000015,
    "admin_dump_channel_id": 1300000000000000016,
    "admin_logs_bot_actions_channel_id": 1300000000000000017,
}
BIRTHDAY = "birthday_reminder"
COUNTS = re.compile(r"(\d+) (events?|monthly buckets?|profiles?|traces?)")
RENEWAL = "youtube_notification"
NOW = datetime(2026, 12, 10, 21, 30, tzinfo=timezone.utc)
CHANGED = {
    "hub": (('showing \\"Wagging my tail', 'showing \\"Playing Wagging my tail'),),
    "hub_problem": (
        ('showing \\"Wagging my tail', 'showing \\"Playing Wagging my tail'),
        (
            "120 events dropped in the last hour",
            "120 events dropped since the last restart",
        ),
    ),
    "todays_log": (
        ("attachment://keiko_log.log", "attachment://keiko_logs_2026-12-10.jsonl"),
    ),
}
"""What a screen says apart from its approved render, by screen, each `(approved,
drawn)`: the hub's Keiko line quotes the saved activity with its type, a
"Playing" the decided line of 2026-12-11 left out; analytics count what they
dropped since the process started, not by the hour; today's log is the day's
hourly files joined (C11)."""


def approved(name):
    """The approved payload of the screen `name`, with what it decidedly says now."""
    text = json.dumps(APPROVED[name], ensure_ascii=False)
    for was, now in CHANGED.get(name, ()):
        assert was in text, f"{name} no longer says {was!r}"
        text = text.replace(was, now)
    return json.loads(text)


def modal_payload(modal):
    """A modal as Discord receives it, compared as the cards are."""
    return compared({"modal": modal.to_dict()})


def followed(**overrides):
    """What Keiko follows in the approved renders: four streamers, casimiro followed
    by no server, and three youtubers, mrbeast's second renewal untracked."""
    renewals = subscriptions.ReminderOverview(
        guilds_by_reminder={"1": 2, "3": 1, "4": 0},
        streamers_by_reminder={
            "1": "mrbeast",
            "2": "mrbeast",
            "3": "felipeneto",
            "4": "pewdiepie",
        },
        reminders_count_by_streamers={"mrbeast": 2, "felipeneto": 1, "pewdiepie": 1},
        guilds_by_streamer={"mrbeast": 2, "felipeneto": 1, "pewdiepie": 0},
        untracked=["2"],
    )
    fields = {
        "streamers": {"gaules": 1, "alanzoka": 1, "loud_coringa": 1, "casimiro": 0},
        "renewals": renewals,
        **overrides,
    }
    return subscriptions.Following(**fields)


def followed_on_the_hub():
    """The hub's render: no youtuber left without a server."""
    found = followed()
    renewals = subscriptions.ReminderOverview(
        **{
            **found.renewals.__dict__,
            "guilds_by_reminder": {"1": 2, "3": 1, "4": 1},
            "guilds_by_streamer": {"mrbeast": 2, "felipeneto": 1, "pewdiepie": 1},
        }
    )
    return followed(renewals=renewals)


def health(*problems):
    return admin.Health(
        online_for=log_cards.span(3 * 86400 + 4 * 3600),
        version="v1.0.0 in production",
        latency_ms=83,
        memory_mb=183,
        failed=admin.failed_line(125, 1),
        last_restart="December 6 at 18:48 UTC",
        servers=6,
        problems=problems,
    )


def keiko_saved(**overrides):
    fields = {
        "status": "online",
        "kind": 0,
        "description": "Wagging my tail",
        "rotates": True,
        "channels": tuple(
            (key, OPERATOR[key])
            for key in (
                "admin_logs_channel_id",
                "admin_logs_command_call_id",
                "admin_logs_error_channel_id",
                "admin_logs_bot_actions_channel_id",
                "admin_logs_files_channel_id",
                "admin_reports_channel_id",
                "admin_dump_channel_id",
            )
        ),
        **overrides,
    }
    return admin.KeikoShown(**fields)


def hub(*problems):
    return admin.hub_card(
        health(*problems),
        admin.following_line(followed_on_the_hub()),
        admin.keiko_line(keiko_saved()),
        admin.previews_line(admin.previews_shown()),
    )


@pytest.mark.regression
@pytest.mark.parametrize(
    ("description", "rotates", "line"),
    [
        (
            "Frisbee! 🥏",
            True,
            'Idle, showing "Playing Frisbee! 🥏". The status rotates',
        ),
        ("Frisbee!", True, 'Idle, showing "Playing Frisbee!". The status rotates'),
        (
            "Frisbee",
            False,
            'Idle, showing "Playing Frisbee". The status stays as it is',
        ),
    ],
    ids=["emoji", "punctuation", "plain"],
)
def test_the_keiko_row_joins_its_two_sentences_as_its_activity_ends(
    description, rotates, line
):
    """Broke as: an activity that ended in an emoji read "Idle and playing Frisbee!
    🥏 . The status rotates" on the hub, a stray period after the emoji.
    Shared behaviour: none, the hub's Keiko row.
    Exposed by: Keiko's own presence, "Frisbee! 🥏".
    Guaranteed: the activity Keiko shows is quoted, so the next sentence follows its
    closing quote and a period, whatever the activity ends in and whether the status
    rotates or stays."""
    shown = keiko_saved(status="idle", description=description, rotates=rotates)

    assert admin.keiko_line(shown) == line


def corgis():
    """Toca dos Corgis as the approved server card shows it."""
    latest = [
        event(
            "setup.completed",
            cog="block_links",
            props={"duration_ms": 48000},
            ts=datetime(2026, 12, 9, 21, 14, tzinfo=timezone.utc),
        ),
        event(
            "setup.validation_failed",
            cog="block_links",
            props={"step_key": "custom_link"},
            ts=datetime(2026, 12, 9, 21, 13, tzinfo=timezone.utc),
        ),
        event(
            "config.changed",
            cog="welcome_messages",
            ts=datetime(2026, 12, 8, 10, 2, tzinfo=timezone.utc),
        ),
        event(
            "guild.greeting_sent",
            props={"features_offered": 4},
            ts=datetime(2026, 12, 1, 18, 40, tzinfo=timezone.utc),
        ),
        event("guild.joined", ts=datetime(2026, 12, 1, 18, 40, tzinfo=timezone.utc)),
    ]
    return admin.ServerShown(
        guild_id=str(CORGIS),
        name="Toca dos Corgis",
        icon=f"https://cdn.discordapp.com/icons/{CORGIS}/fake.png",
        owner_id=str(LUCAS),
        members=1840,
        left_at=None,
        deliveries=20,
        days=9,
        last_delivery_days=1,
        added_at=datetime(2026, 12, 1, 18, 40, tzinfo=timezone.utc),
        language="Portuguese",
        timezone="America/Sao_Paulo",
        prefix="ks!",
        features=(
            admin.Feature("Welcome Messages", NOW - timedelta(days=3)),
            admin.Feature("Link Blocking", NOW - timedelta(days=7)),
        ),
        features_total=12,
        latest=tuple(admin.event_line(found) for found in latest),
        read_at=NOW,
    )


def lucas(owns_clube=False):
    """lucas as the approved People card shows him."""
    return admin.PersonShown(
        user_id=str(LUCAS),
        name="lucas",
        avatar=f"https://cdn.discordapp.com/avatars/{LUCAS}/fake.png",
        created_at=datetime(2024, 6, 23, tzinfo=timezone.utc),
        servers=(
            admin.PersonServer(
                str(CORGIS), "Toca dos Corgis", True, NOW - timedelta(days=9), 1840, None, 2
            ),
            admin.PersonServer(
                str(CLUBE),
                "Clube do Livro",
                not owns_clube,
                NOW - timedelta(days=27),
                212,
                None,
                0,
            ),
        ),
        read_at=NOW,
    )  # fmt: skip


ERASED = {"events": 10, "months": 1, "profile": 1, "traces": 0}
SCREENS = {
    "hub": hub,
    "hub_problem": lambda: hub(admin.analytics_problem(120)),
    "server": lambda: admin.server_card(corgis()),
    "forget_question": lambda: admin.CardMessage(
        admin.forget_question("Toca dos Corgis", ERASED),
        discord.ui.ActionRow(
            discord.ui.Button(label="Forget", style=discord.ButtonStyle.danger),
            discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary),
        ),
    ),
    "forget_done": lambda: admin.forgotten_card("Toca dos Corgis", ERASED),
    "people": lambda: admin.people_card(lucas()),
    "people_owner": lambda: admin.people_card(lucas(owns_clube=True)),
    "subscriptions": lambda: admin.subscriptions_card(followed()),
    "subscriptions_done": lambda: admin.synced_card(followed()),
    "keiko": lambda: admin.keiko_card(keiko_saved()),
    "keiko_pinned": lambda: admin.keiko_card(keiko_saved(rotates=False)),
    "keiko_channels": lambda: admin.channels_card(keiko_saved()),
    "previews": lambda: admin.previews_card(
        admin.previews_shown(), ("welcome", 771, 100), "Keiko HQ"
    ),
    "todays_log": lambda: admin.todays_log_card(date(2026, 12, 10), 1024, ""),
    "todays_log_big": lambda: admin.todays_log_card(
        date(2026, 12, 10),
        12 * 1024 * 1024,
        "https://dashboard.keikobot.com/explore?day=2026-12-10",
    ),
    "find_refusal": lambda: admin.nothing_found_card("corgi club"),
}


@pytest.mark.parametrize("name", sorted(SCREENS))
def test_every_admin_screen_draws_its_approved_payload(name):
    """Each /admin screen draws, from the data of its approved render, the payload
    the maintainer approved, custom ids aside, and writes no middle dot."""
    drawn = payload(SCREENS[name]())

    assert drawn == approved(name)
    assert "·" not in json.dumps(drawn, ensure_ascii=False)


def test_the_questions_draw_their_approved_cards():
    """The red questions of Sync and Restart draw the approved card."""
    from app.ui.embed import CardMessage

    sync = CardMessage(admin.sync_question(followed()))
    restart = CardMessage(admin.restart_question(health()))

    assert (
        payload(sync)["components"][0]
        == approved("subscriptions_question")["components"][0]
    )
    assert (
        payload(restart)["components"][0]
        == approved("restart_question")["components"][0]
    )


def test_the_modals_draw_their_approved_payload():
    screens = admin.Screens(SimpleNamespace())

    assert modal_payload(admin.StatusModal(screens, "online")) == approved(
        "keiko_status"
    )
    assert modal_payload(
        admin.ActivityModal(screens, 0, "Wagging my tail")
    ) == approved("keiko_activity")
    assert modal_payload(admin.FindModal(screens)) == approved("find_modal")


class ReminderList:
    """reminders-api with a fixed list of reminders, recording each delete."""

    def __init__(self, reminders):
        self.reminders = reminders
        self.deleted = []

    def get_reminders(self):
        return {"data": self.reminders}

    def delete_reminder(self, reminder_id):
        self.deleted.append(str(reminder_id))
        return {}


async def booted_config():
    """Keiko's config as a boot reads it from keiko.settings, without the environment."""
    config = AppConfig.__new__(AppConfig)
    await config.load_db_configs(data())
    config.APP_VERSION = "v1.0.0"
    config.is_prod = lambda: True
    return config


def synced_command(name, kind=discord.AppCommandType.chat_input):
    return SimpleNamespace(name=name, type=kind)


@pytest.fixture
def operator(deps):
    """Keiko HQ with lucas, its Administrator, Toca dos Corgis, Keiko's saved presence
    and operator channels, and the bot the operator runs."""
    deps.mongo_client.keiko.settings.insert_one(
        {
            "_id": "keiko",
            "options": {
                "presence": {
                    "status": "online",
                    "activity": 0,
                    "description": "Wagging my tail",
                    "rotates": True,
                },
                "prefix": "ks!",
                "owner_id": None,
                "operator": dict(OPERATOR),
            },
        }
    )
    deps.mongo_client.keiko.integrations.insert_one(
        {"_id": "notion", "options": {"enabled": False}}
    )
    headquarters = create_guild(id=ADMIN, name="Keiko HQ")
    server = create_guild(id=CORGIS, name="Toca dos Corgis")
    person = create_member(headquarters, id=LUCAS, name="lucas")
    person.guild_permissions = discord.Permissions.all()
    headquarters.members.append(person)
    headquarters.server_members[LUCAS] = person
    recorded_server(deps.mongo_client, CORGIS)
    bot = deps.bot
    bot.config = wait(booted_config())
    bot.guilds = [headquarters, server]
    bot.get_guild = {ADMIN: headquarters, CORGIS: server}.get
    bot.get_user = {LUCAS: person}.get
    bot.fetch_user = AsyncMock(return_value=person)
    bot.ready_time = datetime.now() - timedelta(days=3, hours=4)
    bot.latency = 0.083
    bot.activity = None
    bot.change_presence = AsyncMock()
    bot.reminder = ReminderList([])
    bot.twitch = SimpleNamespace(
        get_subscriptions=lambda: {"data": []}, get_user_info_by_id=lambda user: {}
    )
    bot.tree.sync = AsyncMock(
        side_effect=lambda guild=None: (
            [
                synced_command("admin"),
                synced_command("Log Inspection", discord.AppCommandType.message),
                synced_command("User Inspect", discord.AppCommandType.user),
            ]
            if guild
            else [synced_command(f"command{index}") for index in range(13)]
        )
    )
    return SimpleNamespace(bot=bot, admin=headquarters, server=server, lucas=person)


def on_screen(scenario):
    """The texts of the screen the operator sees now."""
    return card_texts(scenario.live_messages[-1].view)


async def opened(scenario_factory, operator, find=None):
    """lucas runs /admin, with `find` when given."""
    scenario = scenario_factory(
        locale="en-us", guild=operator.admin, user=operator.lucas
    )
    found = () if find is None else (find,)
    await scenario.run_command(Admin.admin, Admin(operator.bot), *found)
    return scenario


async def test_the_flows_draw_their_approved_payloads(scenario_factory, operator):
    """The screens a click draws over real data: the status saved, a preview posted,
    the commands synced."""
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Sync commands")
    synced = payload(scenario.live_messages[-1].view)

    await scenario.click("Back")
    await scenario.click("Edit")
    await scenario.click("edit:status")
    await scenario.submit_modal({"Status": "idle"})
    saved = payload(scenario.live_messages[-1].view)

    assert synced == approved("sync_done")
    assert saved == approved("keiko_saved")


async def test_an_updated_channel_is_the_one_keiko_uses_now_and_after_a_restart(
    scenario_factory, operator, deps
):
    """A channel picked on the operator channels is the one Keiko uses now and after
    a restart, recorded as a change of Keiko naming no server.

    Reported in the database PR 1 inventory: `/admin configs update` saved the id as
    text and set a lower-case attribute nobody reads, so the running Keiko kept
    logging to the old channel until a restart. Database PR 2: a change to Keiko's
    own settings wrote nothing anyone could read back.

    Guaranteed: an updated operator id is a number in the running config at once and
    in the saved settings a restart reads, and the change is one
    `keiko.settings_changed` naming no server, with the operator as its actor.
    """
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Edit")
    await scenario.click("edit:channels")
    await scenario.select_option("general", target="channel:admin_logs_channel_id")
    await analytics.written()

    general = operator.admin.text_channels[0].id
    assert operator.bot.config.ADMIN_LOGS_CHANNEL_ID == general
    restarted = await booted_config()
    assert restarted.ADMIN_LOGS_CHANNEL_ID == general
    [change] = deps.mongo_client.events.changes.find({"type": "keiko.settings_changed"})
    assert change["guild_id"] is None
    assert change["props"] == {
        "group": "operator",
        "changed_keys": ["admin_logs_channel_id"],
    }


async def test_a_presence_change_is_recorded_as_a_change_of_keiko(
    scenario_factory, operator, deps
):
    """The status picked shows at once and is saved, recorded as a change of Keiko
    naming no server; the activity written pins the status until it rotates again."""
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Edit")
    await scenario.click("edit:status")
    await scenario.submit_modal({"Status": "idle"})
    await scenario.click("Back")
    await scenario.click("edit:activity")
    await scenario.submit_modal({"Type": "Watching", "Text": "the lives"})
    await analytics.written()

    saved = (await data().keiko_settings.find_keiko_settings())["presence"]
    assert saved["status"] == "idle"
    assert (saved["activity"], saved["description"], saved["rotates"]) == (
        3,
        "the lives",
        False,
    )
    assert on_screen(scenario)[1] == "Keiko is watching the lives now"
    changes = list(
        deps.mongo_client.events.changes.find({"type": "keiko.settings_changed"})
    )
    assert [change["guild_id"] for change in changes] == [None, None]
    assert changes[0]["props"] == {"group": "presence", "changed_keys": ["status"]}


async def test_pin_and_rotate_again_switch_the_rotation(scenario_factory, operator):
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Edit")
    await scenario.click("Pin this one")

    assert (
        "🔁 **Rotation**\n-# Off. This status stays until you rotate again"
        in on_screen(scenario)
    )
    await scenario.click("Rotate again")
    saved = (await data().keiko_settings.find_keiko_settings())["presence"]
    assert saved["rotates"] is True


@pytest.fixture
def api(deps, operator, monkeypatch):
    """reminders-api with two birthday reminders of one date in two servers and three
    YouTube renewals, two of them for the same youtuber; one server follows mrbeast;
    Twitch follows gaules, whom one server announces, and alanzoka, whom none does."""
    reminders = ReminderList(
        [
            {"id": 1, "title": BIRTHDAY, "notes": "05-12"},
            {"id": 2, "title": BIRTHDAY, "notes": "05-12"},
            {"id": 3, "title": RENEWAL, "notes": "pewdiepie"},
            {"id": 4, "title": RENEWAL, "notes": "mrbeast"},
            {"id": 5, "title": RENEWAL, "notes": "mrbeast"},
        ]
    )
    operator.bot.reminder = reminders
    operator.bot.twitch = SimpleNamespace(
        get_subscriptions=lambda: {
            "data": [
                {"condition": {"broadcaster_user_id": "1"}},
                {"condition": {"broadcaster_user_id": "2"}},
            ]
        },
        get_user_info_by_id=lambda user_id: {
            "login": {"1": "gaules", "2": "alanzoka"}[user_id]
        },
    )
    monkeypatch.setattr(app_package, "bot", operator.bot)
    for guild_id, reminder_id in (("1001", "1"), ("1002", "2")):
        wait(
            data().keiko_schedules.upsert_schedule(
                birthday_schedule_id(guild_id, "05-12"), "birthday", reminder_id
            )
        )
    for youtuber, reminder_id in (("pewdiepie", "3"), ("mrbeast", "4")):
        wait(
            data().keiko_schedules.upsert_schedule(
                youtube_renewal_id(youtuber), "youtube_renewal", reminder_id
            )
        )
    seed_cog(
        deps.mongo_client,
        "notifications_youtube_video",
        {
            "guild_id": "1001",
            "enabled": True,
            "notifications": {"values": [{"youtuber": {"value": "mrbeast"}}]},
        },
    )
    seed_cog(
        deps.mongo_client,
        "notifications_twitch",
        {
            "guild_id": "1001",
            "enabled": True,
            "notifications": {"values": [{"streamer": {"value": "gaules"}}]},
        },
    )
    seed_cog(
        deps.mongo_client,
        "notifications_twitch",
        {
            "guild_id": "1002",
            "enabled": False,
            "notifications": {"values": [{"streamer": {"value": "alanzoka"}}]},
        },
    )
    return reminders


async def test_the_sync_asks_first_then_removes_only_what_no_server_follows(
    scenario_factory, operator, api, monkeypatch
):
    """The subscriptions' Sync asks first, naming each subscription it removes, then
    removes only those.

    Reported in the database plan (F6): the reminder sync read every reminder on the
    reminders API as a YouTube renewal, its notes as a youtuber. A birthday
    reminder's notes are its date, which no server follows as a youtuber, so the sync
    deleted it; and two servers celebrating on one date carry the same notes, so the
    duplicates removal deleted one of them. Either way a server's birthdays on that
    date stopped being celebrated, with nothing in the log.

    Guaranteed: the screen lists only YouTube renewals and counts only the servers
    announcing while on; nothing goes before the question is answered; the Sync
    deletes the renewal no server follows with its schedule, the duplicate Keiko does
    not track, never a birthday, and stops following only the streamers no server
    announces.
    """
    unsubscribed = []

    async def unsubscribe(_interaction, notification):
        unsubscribed.append(notification["streamer"]["value"])

    monkeypatch.setattr(
        command_for("notifications_twitch").feature, "unsubscribe", unsubscribe
    )
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Review")

    shown = "\n".join(on_screen(scenario))
    assert "▶️ **mrbeast**\n-# 1 server" in shown
    assert "> ⚠️ pewdiepie is followed by no server" in shown
    assert "> ⚠️ mrbeast has 2 reminders and 1 is a duplicate" in shown
    assert "🟣 **gaules**\n-# 1 server" in shown
    assert "> ⚠️ alanzoka is followed by no server" in shown
    assert "05-12" not in shown

    await scenario.click("Sync")
    assert on_screen(scenario)[0] == "## 🔄 Remove 3 subscriptions nobody needs?"
    assert api.deleted == [] and unsubscribed == []

    await scenario.click("Remove 3")

    assert sorted(api.deleted) == ["3", "5"], "the birthdays of 05-12 stay scheduled"
    assert unsubscribed == ["alanzoka"]
    assert (
        await data().keiko_schedules.find_schedule("youtube_renewal:pewdiepie") is None
    )
    birthday = await data().keiko_schedules.find_schedule("birthday:1001:05-12")
    assert birthday["reminder_id"] == "1"
    assert on_screen(scenario)[0] == "### ✅ Subscriptions synced"


async def test_cancel_on_the_sync_removes_nothing(scenario_factory, operator, api):
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Review")
    await scenario.click("Sync")
    await scenario.click("Cancel")

    assert api.deleted == []
    assert on_screen(scenario)[0] == "## 📡 Subscriptions"


def test_only_a_command_that_keeps_subscriptions_has_a_subscription_feature():
    """Found in the design review: admin kept copies of YouTube's rules (its storage
    path, its renewal title and schedule kind, its count) to get around the ban on
    importing another command, and reached Twitch's feature by key with an
    `isinstance`. Admin now reads both through their `SubscriptionFeature`, and both
    lists still count only the servers that announce while on, a paused server left
    out."""
    for key in ("notifications_twitch", "notifications_youtube_video"):
        assert subscription_feature(key) is command_for(key).feature

    with pytest.raises(KeyError):
        subscription_feature("welcome_messages")


async def opened_from_the_hub(scenario, text):
    """Find on the hub, `text` typed."""
    await scenario.click("find:servers")
    await scenario.submit_modal({"Name or ID": text})


async def test_the_server_card_holds_one_history_button_however_often_it_opens(
    scenario_factory, operator
):
    """The server card offers one History button, however often the operator opens it.

    Broke as: every turn to the guild page added another History button, so paging back
    and forth stacked them under the inspection, and the 25th turn would have overflowed
    the view.

    Shared behaviour: the server card of `/admin` (`app/commands/admin/service.py`),
    opened from find, from People, from Inspect and from Log Inspection.
    Exposed by: typing the log inspection service under mypy strict.

    Guaranteed: the card holds one History button each time it is drawn.
    """
    scenario = await opened(scenario_factory, operator, f"server:{CORGIS}")
    for _turn in range(3):
        await scenario.click("Back")
        await opened_from_the_hub(scenario, str(CORGIS))

    labels = [
        item.label
        for item in scenario.live_messages[-1].view.walk_children()
        if isinstance(item, discord.ui.Button)
    ]
    assert labels.count("History") == 1, labels


async def test_a_feature_that_is_on_is_dated_from_its_latest_enable(
    scenario_factory, operator, deps
):
    """The server card dates a feature that is on from the last time it came on.

    Broke as: `_find_last_enabled_event` walked the events newest first, the order
    `find_cog_events_by_guild` reads them in, and kept the last match, so a feature
    paused and unpaused yesterday read as on "since" its first setup months ago.

    Shared behaviour: the features of the server card (app/commands/admin/service.py),
    over the per-feature event history every lifecycle commit writes.

    Guaranteed: the line of a feature that is on names its newest enable or unpause,
    whatever older events the history holds.
    """
    now = datetime.now(timezone.utc)
    deps.mongo_client.events.changes.insert_many(
        [
            event(event_type, guild_id=str(CORGIS), cog="block_links", ts=moment)
            for event_type, moment in (
                ("feature.enabled", now - timedelta(days=90)),
                ("feature.paused", now - timedelta(days=2)),
                ("feature.unpaused", now - timedelta(days=1)),
                ("config.changed", now - timedelta(hours=1)),
            )
        ]
    )
    seed_cog(
        deps.mongo_client, "block_links", {"guild_id": str(CORGIS), "enabled": True}
    )

    scenario = await opened(scenario_factory, operator, str(CORGIS))

    assert "✅ **Link Blocking**\n-# On for 1 day" in on_screen(scenario), (
        "the card dated Link Blocking from its first setup, not its latest unpause"
    )


async def test_each_feature_reads_how_long_it_has_been_on_or_paused(
    scenario_factory, operator, deps
):
    """Each feature the server keeps reads how long it has been on, counted from the
    last time it was turned on, a feature turned off and on again from its newest
    turn-on; with no such record, from the oldest date Keiko knows of it; "On" when
    none is known; a paused one, listed after the ones on, how long it has been
    paused, and the heading counts only the ones on."""
    now = datetime.now(timezone.utc)
    lifecycle = {
        "block_links": (("feature.enabled", timedelta(weeks=2)),),
        "welcome_messages": (
            ("feature.enabled", timedelta(days=90)),
            ("feature.disabled", timedelta(days=10)),
            ("feature.enabled", timedelta(days=3)),
        ),
        "default_roles": (("config.changed", timedelta(days=40)),),
        "notifications_twitch": (
            ("feature.enabled", timedelta(days=30)),
            ("feature.paused", timedelta(days=2)),
        ),
    }
    deps.mongo_client.events.changes.insert_many(
        [
            event(kind, guild_id=str(CORGIS), cog=cog, ts=now - ago)
            for cog, changes in lifecycle.items()
            for kind, ago in changes
        ]
    )
    for cog in ("block_links", "welcome_messages", "reminders_birthday"):
        seed_cog(deps.mongo_client, cog, {"guild_id": str(CORGIS), "enabled": True})
    seed_cog(
        deps.mongo_client,
        "default_roles",
        {
            "guild_id": str(CORGIS),
            "enabled": True,
            "created_at": now - timedelta(days=45),
        },
    )
    seed_cog(
        deps.mongo_client,
        "notifications_twitch",
        {"guild_id": str(CORGIS), "enabled": False},
    )

    scenario = await opened(scenario_factory, operator, str(CORGIS))
    shown = "\n".join(on_screen(scenario))

    def line(emoji, cog, said):
        return f"{emoji} **{log_cards.feature_name(cog)}**\n-# {said}"

    assert line("✅", "block_links", "On for 2 weeks") in shown
    assert line("✅", "welcome_messages", "On for 3 days") in shown
    assert line("✅", "default_roles", "On for 1 month") in shown
    assert line("✅", "reminders_birthday", "On") + "\n" in shown + "\n"
    assert line("⏸️", "notifications_twitch", "Paused for 2 days") in shown
    assert shown.index("Paused for") > shown.index("On for 2 weeks")
    assert f"Features (4 of {len(feature_keys())} on)" in shown


async def test_since_the_start_turns_a_long_story_one_page_at_a_time(
    scenario_factory, operator, deps
):
    """Full timeline opens Since the start on its oldest page, from Keiko joining,
    for a story longer than a page of changes and runs; Newer and Older turn it in
    place and Today shows the server's day, the view on show blue and turned off."""
    joined = NOW - timedelta(days=40)
    lucas_changed = {"kind": "user", "id": str(LUCAS)}
    deps.mongo_client.events.changes.insert_many(
        [
            event(
                "config.changed",
                guild_id=str(CORGIS),
                cog="block_links",
                ts=joined - timedelta(days=1),
            ),
            event("guild.joined", guild_id=str(CORGIS), ts=joined),
            *(
                event(
                    "config.changed",
                    guild_id=str(CORGIS),
                    cog="block_links",
                    actor=lucas_changed,
                    ts=joined + timedelta(days=day),
                )
                for day in range(1, 25)
            ),
        ]
    )
    runs = [
        event(
            "command.finished",
            guild_id=str(CORGIS),
            actor=lucas_changed,
            props={"kind": "slash", "command": "/help", "outcome": outcome},
            ts=joined + timedelta(days=24, hours=hour),
        )
        for hour, outcome in ((1, "ran"), (2, "saved"))
    ]
    deps.mongo_client.events.commands.insert_many(runs)
    scenario = await opened(scenario_factory, operator, f"server:{CORGIS}")

    await scenario.click("Full timeline")
    oldest = "\n".join(on_screen(scenario))
    shown = {
        item.label: (item.style, item.disabled)
        for item in scenario.live_messages[-1].view.walk_children()
        if isinstance(item, discord.ui.Button)
    }
    await scenario.click("Newer")
    newest = "\n".join(on_screen(scenario))
    await scenario.click("Older")
    again = "\n".join(on_screen(scenario))
    await scenario.click("Today")
    today = on_screen(scenario)

    came = log_cards.change_line({"type": "guild.joined"})
    assert came in oldest and came not in newest
    assert oldest.count("Link Blocking changed") == LogChannels.SINCE_START_PAGE - 1
    assert newest.count("Link Blocking changed") == 5
    told = [log_cards.today_line(log_cards.run_of(run)) for run in runs]
    assert told[0] in newest and told[1] not in newest, "a saved run is a change"
    assert again == oldest
    assert shown["Since the start"] == (discord.ButtonStyle.primary, True)
    assert shown["Today"] == (discord.ButtonStyle.secondary, False)
    assert shown["Older"][1] and not shown["Newer"][1]
    assert today[1].startswith("Commands on ")


async def test_since_the_start_dates_a_server_that_came_back_from_its_first_day(
    scenario_factory, operator, deps
):
    """Broke as: the story began on the oldest join still kept, so once the first one
    was erased, 400 days on, a server that had left and come back read as new and the
    changes it made before the return were hidden.

    Shared behavior affected: `_story_pages` over `events.changes`, which keeps 400
    days. Guaranteed: the card says the day the server was first recorded and shows
    every change kept."""
    first_day = NOW - timedelta(days=500)
    deps.mongo_client.guild.settings.update_one(
        {"_id": str(CORGIS)}, {"$set": {"created_at": first_day}}
    )
    deps.mongo_client.events.changes.insert_many(
        [
            event(
                "config.changed",
                guild_id=str(CORGIS),
                cog="block_links",
                ts=NOW - timedelta(days=200),
            ),
            event("guild.joined", guild_id=str(CORGIS), ts=NOW - timedelta(days=100)),
        ]
    )
    scenario = await opened(scenario_factory, operator, f"server:{CORGIS}")

    await scenario.click("Full timeline")

    shown = "\n".join(on_screen(scenario))
    assert f"Since Keiko joined on {log_cards.day_name(first_day.date())}" in shown
    assert "Link Blocking changed" in shown


async def history_of(scenario_factory, operator):
    """What the operator reads on the History of Toca dos Corgis."""
    scenario = await opened(scenario_factory, operator, f"server:{CORGIS}")
    await scenario.click("History")
    view = scenario.live_messages[-1].view
    return "\n".join(f"{field.name}\n{field.value}" for field in view.embed.fields)


async def test_the_server_history_names_a_change_by_its_feature(
    scenario_factory, operator, deps
):
    """Every list of a server's changes names a change by its feature.

    What broke: the History of the admin log inspection, which lists every change of
    a server, named each one by its feature's storage key ("➕ Item adicionado em
    **block_links** por <@555>"), while /setup's History named the same change by the
    feature's name. An admin and an operator read the same record two ways, and the
    key is no name anyone sees in Discord.

    Shared behavior affected: `parse_history_data` and the label it gives a change
    (app/core/manager.py), read by the server card of /admin and /setup's History,
    whose half is pinned in tests/behavioral/contracts/test_setup_dashboard.py.

    Must remain guaranteed: both lists name a change by the name /setup gives its
    feature, one emoji per line (the change's own), the server settings by the title
    of /setup's settings card, and neither shows the key; the operator's reads in
    English as the server's timeline does, with no middle dot.
    """
    operator.bot.get_guild = {ADMIN: operator.admin, CORGIS: operator.server}.get
    seed_history(deps, "block_links", "added")
    deps.mongo_client.events.changes.update_many(
        {}, {"$set": {"guild_id": str(CORGIS)}}
    )

    shown = await history_of(scenario_factory, operator)

    feature = ml("block_links.command.setup.label", locale="en-us")
    assert f"➕ Link added to {feature}" in shown
    assert f"By <@{ADMIN_ID}> on <t:" in shown
    assert "block_links" not in shown and "·" not in shown


async def test_forget_asks_first_and_erases_what_it_counted(
    scenario_factory, operator, deps
):
    """Forget analytics asks first, with what it would erase, and erases exactly
    that, the server's settings left as they are."""
    analytics.record_value(str(CORGIS), "welcome_messages")
    await analytics.written()
    await analytics.flush()
    deps.mongo_client.traces.runs.insert_one(
        {"trace_id": "abc", "guild_id": str(CORGIS)}
    )
    scenario = await opened(scenario_factory, operator, str(CORGIS))

    await scenario.click("Forget analytics")
    asked = on_screen(scenario)
    assert deps.mongo_client.traces.runs.count_documents({}) == 1, "nothing goes yet"
    await scenario.click("Forget")

    told = on_screen(scenario)
    assert asked[0] == "## 🗑️ Forget the analytics of Toca dos Corgis?"
    counted = [found for found in COUNTS.findall(asked[1]) if found[0] != "0"]
    assert counted and COUNTS.findall(told[1]) == counted
    assert deps.mongo_client.traces.runs.count_documents({}) == 0
    assert deps.mongo_client.guild.settings.find_one({"_id": str(CORGIS)})


@pytest.mark.parametrize(
    "typed,title",
    [
        pytest.param(str(CORGIS), "## 🏠 Toca dos Corgis", id="a server by its id"),
        pytest.param("corgis", "## 🏠 Toca dos Corgis", id="a server by its name"),
        pytest.param(str(LUCAS), "## 👤 lucas", id="a person by its id"),
        pytest.param("nobody here", "### 🔎 Nothing found for nobody here", id="none"),
    ],
)
async def test_find_opens_a_server_or_a_person_and_refuses_the_rest(
    scenario_factory, operator, typed, title
):
    scenario = await opened(scenario_factory, operator, typed)

    assert on_screen(scenario)[0] == title
    assert scenario.live_messages[-1] is not None


async def test_find_offers_the_servers_and_the_people_it_knows(operator):
    offered = await admin.find_choices(operator.bot, "o")

    assert ("🏠 Toca dos Corgis", f"server:{CORGIS}") in offered
    assert all(value.split(":")[0] in ("server", "user") for _name, value in offered)


async def test_the_hub_shows_a_pipeline_problem_only_when_a_counter_says_so(
    scenario_factory, operator, monkeypatch
):
    scenario = await opened(scenario_factory, operator)
    assert not any(text.startswith("> ⚠️ Analytics") for text in on_screen(scenario))

    monkeypatch.setattr(analytics, "stats", lambda: {"dropped": 3})
    scenario = await opened(scenario_factory, operator)

    assert admin.analytics_problem(3) in "\n".join(on_screen(scenario))


async def test_restart_asks_and_confirming_stops_keiko_as_a_deploy_does(
    scenario_factory, operator, monkeypatch
):
    raised = []
    monkeypatch.setattr(signal, "raise_signal", raised.append)
    scenario = await opened(scenario_factory, operator)

    await scenario.click("Restart")
    assert raised == [], "Restart asks first"
    await scenario.click("Restart")

    assert raised == [signal.SIGTERM]


async def test_previews_post_in_the_chosen_channel_and_save_nothing(
    scenario_factory, operator, deps, analytics_events
):
    """Previews posts the welcome and the level up in the channel picked, for the
    member picked, and saves nothing."""
    operator.server.members.append(operator.lucas)
    scenario = await opened(scenario_factory, operator)
    await scenario.click("Post")
    await scenario.select_option("announcements", target="preview:channel")
    await scenario.click("Post")

    posted = operator.admin.get_channel(102).get_all_messages()
    assert len(posted) == 1
    texts = on_screen(scenario)
    assert texts[0] == "### 🧪 Posted the welcome"
    assert texts[1] == f"For <@{LUCAS}> in <#102>"
    assert deps.mongo_client.guild.levels.count_documents({}) == 0
    assert not [
        found for found in analytics_events if found["type"].startswith("value")
    ]


async def test_inspect_and_open_admin_open_their_screens_for_an_operator(
    scenario_factory, operator
):
    """Inspect on a log card and Open /admin on the start card open the server card
    and the hub for an operator, after a restart too."""
    scenario = scenario_factory(
        locale="en-us", guild=operator.admin, user=operator.lucas
    )

    await scenario.click_custom_id(f"ka:inspect_server:{CORGIS}")
    assert on_screen(scenario)[0] == "## 🏠 Toca dos Corgis"
    await scenario.click_custom_id("ka:open_hub:")
    assert on_screen(scenario)[0] == "## 🛠️ Keiko admin"


async def test_the_refusals_draw_their_approved_payloads(scenario_factory, operator):
    scenario = scenario_factory(
        locale="en-us", guild=operator.admin, user=operator.lucas
    )
    operator.lucas.guild_permissions = discord.Permissions.none()
    await scenario.click_custom_id("ka:open_hub:")
    refused = payload(scenario.live_messages[-1].view)

    several = [
        log_cards.Run("/help", "ran", datetime.now(timezone.utc), guild, "313")
        for guild in ("1001", "1003")
    ]
    day = log_cards.day_card(datetime.now(timezone.utc).date(), several)
    posted = SimpleNamespace(components=day.to_components(), embeds=[])
    operator.lucas.guild_permissions = discord.Permissions.all()
    await Log(operator.bot).log_inspection(scenario.interaction(), posted)

    assert refused == approved("admin_refusal")
    assert payload(scenario.live_messages[-1].view) == approved("inspection_refusal")


async def registered_menus(operator):
    """The context menus the admin command registers on the admin server, by name."""
    registered = []
    keiko = SimpleNamespace(
        config=operator.bot.config,
        tree=SimpleNamespace(add_command=registered.append),
        add_cog=AsyncMock(),
    )
    await log_menus(keiko)
    return {menu.name: menu for menu in registered}


@pytest.mark.regression
@pytest.mark.parametrize("name", ["Log Inspection", "User Inspect"])
async def test_the_two_menus_open_nothing_for_anyone_who_is_not_an_operator(
    scenario_factory, operator, name
):
    """Broke as: Log Inspection and User Inspect opened the server card and People
    for anyone on the admin server, and their Back went to the hub, with Restart,
    Sync commands, Edit channels and Forget analytics, no Administrator asked.
    Shared behaviour: the two context menus of the admin command.
    Exposed by: the architecture review of the merged logs and admin branch.
    Guaranteed: Discord offers both menus to Administrators alone, and anyone else
    who reaches one gets the refusal /admin gives, privately, and no server's
    name."""
    menu = (await registered_menus(operator))[name]
    scenario = scenario_factory(
        locale="en-us", guild=operator.admin, user=operator.lucas
    )
    operator.lucas.guild_permissions = discord.Permissions.none()
    run = log_cards.Run("/help", "ran", datetime.now(timezone.utc), str(CORGIS), "313")
    card = log_cards.run_card(run)
    posted = SimpleNamespace(components=card.to_components(), embeds=[])

    await menu.callback(
        scenario.interaction(), operator.lucas if name == "User Inspect" else posted
    )

    refused = payload(scenario.live_messages[-1].view)
    assert card_texts(scenario.live_messages[-1].view)[0] == (
        "### 🔒 Only an Administrator opens /admin"
    )
    assert refused == approved("admin_refusal")
    assert "Toca dos Corgis" not in json.dumps(refused, ensure_ascii=False)
    assert menu.default_permissions == discord.Permissions(administrator=True)
    assert scenario.outputs[-1]["ephemeral"] is True


async def test_user_inspect_opens_people(scenario_factory, operator):
    deps_settings = data().guild_settings
    await deps_settings.record_join(
        CORGIS, str(LUCAS), {}, "Toca dos Corgis", str(LUCAS)
    )
    scenario = scenario_factory(
        locale="en-us", guild=operator.admin, user=operator.lucas
    )

    await Log(operator.bot).user_inspection(scenario.interaction(), operator.lucas)

    texts = on_screen(scenario)
    assert texts[0] == "## 👤 lucas"
    assert texts[1] == "Added Keiko to 1 server"
