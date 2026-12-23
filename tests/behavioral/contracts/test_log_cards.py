"""The cards of the admin log channels, drawn from plain data.

Each card draws the payload Lucas approved (`approved_log_cards.json`, the renders of
the log channels, compared with every custom id left out): the day's commands, a flow
in the day's thread, an error, the start, the daily report, the night's files, a
server joined or left, and a server's Today and Since the start. A card names a
server by its ID alone and carries what inspects it; the same kind of event always
wears the same emoji; no card writes the middle dot.
"""

import json
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import discord
import pytest

from app.constants import LogChannels, Observability
from app.core import analytics, log_cards
from app.core.commands import commands, message_action
from app.core.log_cards import Block, ErrorSeen, Run, Section, StoredFile
from app.core.utils import ml
from tests.helpers.components import card_texts, compared, payload
from tests.helpers.logs import day_card, flow_card

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("logging")]

APPROVED = json.loads(
    Path(__file__).with_name("approved_log_cards.json").read_text(encoding="utf-8")
)
RUKASU, DEV = "313482787149840394", "921659827523051530"
LUCAS, ANA, BIA = "771000000000000001", "771", "772"
GRAFANA = "https://dashboard.keikobot.com/explore"


def moment(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def run(name, outcome, when, **fields):
    fields.setdefault("guild_id", DEV)
    fields.setdefault("user_id", RUKASU)
    return Run(name=name, outcome=outcome, started_at=moment(when), **fields)


def stopped(name, when, step, place, total, reason="idle", **fields):
    """A form left at its step number `place`, counted from 1 as people read it."""
    return run(
        name,
        "given_up",
        when,
        feature=True,
        reason=reason,
        step=step,
        step_index=place - 1,
        steps_total=total,
        **fields,
    )


def day_of(day, runs):
    return day_card(*runs, day=day, grafana=f"{GRAFANA}?day={day}")


def flow_of(*runs, lines=()):
    first, *later = runs
    return flow_card(replace(first, lines=tuple(lines)), *later)


def day_of_december_2():
    return day_of(
        date(2026, 12, 2),
        [
            run("Birthday Reminders", "saved", "2026-12-02T03:29:30", feature=True),
            run("Welcome Messages", "saved", "2026-12-02T04:05", feature=True),
            run("Link Blocking", "turned_off", "2026-12-02T04:24:30", feature=True),
            stopped("Birthday Reminders", "2026-12-02T03:29", "Intro", 1, 4),
            stopped("Welcome Messages", "2026-12-02T03:31:30", "Review", 3, 3),
            stopped("Reaction Roles", "2026-12-02T04:20", "Menus", 2, 3),
            stopped(
                "Link Blocking",
                "2026-12-02T04:24:40",
                "Allowed custom links",
                3,
                4,
                reason="restart",
            ),
            run("/setup", "ran", "2026-12-02T03:31"),
        ],
    )


def day_of_two_servers():
    return day_of(
        date(2026, 12, 9),
        [
            run("Link Blocking", "saved", "2026-12-09T21:14", feature=True,
                user_id=LUCAS, guild_id="1001"),
            stopped("Birthday Reminders", "2026-12-09T18:20", "Settings", 2, 4,
                    user_id=ANA, guild_id="1003"),
            stopped("Link Blocking", "2026-12-09T21:02", "Allowed custom links", 3, 4,
                    user_id=LUCAS, guild_id="1001"),
            run("/help", "ran", "2026-12-09T10:05", user_id=BIA, guild_id="1001"),
            run("/ranking", "ran", "2026-12-09T10:06", user_id=BIA, guild_id="1001"),
            run("/profile", "ran", "2026-12-09T18:15", user_id=ANA, guild_id="1003"),
        ],
    )  # fmt: skip


def busy_runs():
    runs = [
        run("Word Blocking", "saved", "2026-12-08T02:51", feature=True),
        run("Word Blocking", "given_up", "2026-12-08T02:52", feature=True,
            reason="closed_no_change"),
        stopped("Welcome Messages", "2026-12-08T21:49", "Intro", 1, 3,
                reason="went_back"),
        stopped("Reaction Roles", "2026-12-08T21:49:30", "Intro", 1, 3,
                reason="went_back"),
    ]  # fmt: skip
    times = ["02:52:30", "04:03", "05:15", "05:36", "05:39"]
    times += [f"{hour:02d}:00" for hour in range(6, 19)]
    runs += [run("/clear", "ran", f"2026-12-08T{clock}") for clock in times]
    return runs


def busy_day(page):
    """A page of a day that ran more commands than one page lists."""
    day = date(2026, 12, 8)
    return day_card(*busy_runs(), day=day, grafana=f"{GRAFANA}?day={day}", page=page)


EDIT, END = "Pressed Edit the settings", "Pressed End room"


def day_of_flows():
    """Seventeen actions of three uses of a command, one that failed at a button."""
    room = {"flow_id": snowflake("2026-12-09T18:39"), "guild_id": "1001"}
    other = {"flow_id": snowflake("2026-12-09T20:10"), "guild_id": "1003"}
    runs = [run("/sharescreen", "ran", "2026-12-09T18:39", **room)]
    runs += [
        run("Join button", "ran", f"2026-12-09T18:{minute}", user_id=ANA, **room)
        for minute in range(40, 53)
    ]
    runs += [
        run("/ranking", "ran", "2026-12-09T20:10", user_id=BIA, **other),
        run("See profile button", "failed", "2026-12-09T20:12", user_id=ANA,
            error_type="NotFound", **other),
        run("/ranking", "ran", "2026-12-09T21:00", guild_id="1004"),
    ]  # fmt: skip
    return day_of(date(2026, 12, 9), runs)


def flow_of_two_people():
    room = {"flow_id": snowflake("2026-12-09T18:39"), "guild_id": "1001"}
    return flow_of(
        run("/sharescreen", "ran", "2026-12-09T18:39", **room),
        run("Edit", "ran", "2026-12-09T18:40", started_with=EDIT, **room),
        run("Join", "ran", "2026-12-09T18:41", user_id=ANA,
            started_with="Pressed Join", **room),
        run("End", "stopped", "2026-12-09T18:44", user_id=ANA, started_with=END, **room),
        run("End", "ran", "2026-12-09T18:52", started_with=END, **room),
    )  # fmt: skip


def snowflake(when):
    return str(discord.utils.time_snowflake(moment(when)))


def timed(*lines):
    return [(moment(f"2026-12-02T{clock}"), text) for clock, text in lines]


FRAMES = (
    "app/forms/discord/transitions.py:291 in _send",
    "  if await self.answering.first(",
    "app/forms/discord/transitions.py:93 in first",
    "  await answer()",
    "discord/interactions.py:1085 in send_message",
    "NotFound: 404 Not Found (error code: 10062)",
)
FANOUT_FRAMES = (
    "app/commands/birthdays/celebration.py:174 in celebrate_in_guild",
    "  message = await channel.send(",
    "discord/abc.py:1706 in send",
    "  data = await state.http.send_message(channel.id, params=params)",
    "discord/http.py:778 in request",
    "HTTPException: 400 Bad Request (error code: 50035): Invalid Form Body",
)
STARTED = {
    "ready_at": moment("2026-12-01T04:23"),
    "bot_name": "Keiko Canary",
    "version": "dev",
    "author": "catarse",
    "servers": 2,
    "users": 18,
    "synced": True,
    "presence": "Online, playing Frisbee! 🥏",
    "prefix": "ke!",
    "seconds_to_ready": 6,
    "grafana": f"{GRAFANA}?since=2026-12-01T04:22",
}
THREAD = "https://discord.com/channels/0/0/0"
BUCKET = "https://keiko-prod.r2.cloudflarestorage.com"


def daily_report(prod):
    if prod:
        lead = Block("▶️", "YouTube renewed: 15", ("5 lives and 10 videos",))
        platforms = (
            Block("🟣", "Twitch total: 42 (-2 / +2)",
                  problems=("cellbit: Twitch revoked it (authorization_revoked)",)),
            Block("🎬", "YouTube videos total: 31 (+1)"),
            Block("🔴", "YouTube lives total: 12 (-1)",
                  problems=("pewdiepie: the hub answered 503, trying again at 14:00",)),
            Block("🟩", "Kick total: 4 (no change)"),
        )  # fmt: skip
        servers = Block(
            "🏠",
            "1 server joined and 1 left",
            ("One joined, added by @Ana", "One left after 12 days"),
        )
        jobs = Block(
            "⏰",
            "14 jobs ran, none failed",
            ("Roles by time in 3 servers, 9 YouTube live checks, 1 XP digest",),
        )
        backup = Block(
            "💾",
            "Backup stored in R2",
            ("44 collections and 2,847 documents",),
            link=(
                "Download",
                f"{BUCKET}/backups/2026/12/keiko_backup_2026-12-02.zip.age",
            ),
        )
    else:
        lead = Block("▶️", "YouTube renewed: 0", ("Renewals are off in dev",))
        platforms = (
            Block("🟣", "Twitch total: 0 (no change)"),
            Block("🎬", "YouTube videos total: 0 (no change)"),
            Block("🔴", "YouTube lives total: 0 (no change)"),
            Block("🟩", "Kick total: 0 (no change)",
                  problems=("Kick is off: no client id or secret",)),
        )  # fmt: skip
        servers = Block("🏠", "No server joined or left")
        jobs = Block("⏰", "No job ran", ("Nothing was due",))
        backup = Block(
            "💾",
            "Backup not stored",
            problems=(
                "The age key /keiko/backup/age_public_key is missing",
                "R2 not configured, so the files go to <#1300000000000000015>",
            ),
            whole_bold=True,
        )
    commands = Block(
        "📋",
        "8 commands ran",
        ("2 saved, 1 turned off, 4 given up",),
        link=("Open the thread", THREAD),
    )
    return log_cards.daily_report_card(
        log_cards.DailyReport(
            day=date(2026, 12, 2),
            version="Keiko v1.0.0" if prod else "Keiko Canary dev",
            warning=not prod,
            grafana=f"{GRAFANA}?day=2026-12-02",
            sections=(
                Section(None, (lead,)),
                Section("Subscriptions", platforms),
                Section("The rest of the day", (servers, commands, jobs, backup)),
            ),
        )
    )


def files(stored):
    if stored:
        night = (
            StoredFile("💾", "Backup of December 9",
                       ("44 collections and 2,847 documents",
                        "Sealed with age and kept 30 days"),
                       link=("Download", f"{BUCKET}/backups/2026/12/keiko_backup_2026-12-09.zip.age")),
            StoredFile("🗂️", "Logs of December 8",
                       ("185 records in 24 hourly files",
                        "Kept 90 days and searchable for 14"),
                       link=("Open in Grafana", f"{GRAFANA}?day=2026-12-08")),
            StoredFile("🗃️", "Events of November",
                       ("685 events sealed with age", "Kept for good and posted on the 1st"),
                       link=("Download", f"{BUCKET}/events/keiko_events_2026-11.jsonl.gz.age")),
        )  # fmt: skip
        return log_cards.files_card(
            log_cards.NightFiles(date(2026, 12, 9), night, bucket="keiko-prod")
        )

    night = (
        StoredFile("💾", "Backup of December 9",
                   ("44 collections and 2,847 documents", "Sealed with age"),
                   attachment="keiko_backup_2026-12-09.zip.age"),
        StoredFile("🗂️", "Logs of December 8", ("185 records",),
                   attachment="keiko_logs_2026-12-08.jsonl.gz"),
        StoredFile("🗃️", "Events of November", ("685 events sealed with age",),
                   attachment="keiko_events_2026-11.jsonl.gz.age"),
    )  # fmt: skip
    return log_cards.files_card(log_cards.NightFiles(date(2026, 12, 9), night))


def change(**fields):
    return log_cards.ServerChange(**fields)


def server_today():
    runs = [
        stopped("Birthday Reminders", "2026-12-02T03:29", "Intro", 1, 4),
        run("Birthday Reminders", "saved", "2026-12-02T03:29:30", feature=True),
        run("/setup", "ran", "2026-12-02T03:31"),
        stopped("Welcome Messages", "2026-12-02T03:31:30", "Review", 3, 3),
        run("Welcome Messages", "saved", "2026-12-02T04:05", feature=True),
        stopped("Reaction Roles", "2026-12-02T04:20", "Menus", 2, 3),
        run("Link Blocking", "turned_off", "2026-12-02T04:24:30", feature=True),
        run("Link Blocking", "given_up", "2026-12-02T04:24:40", feature=True,
            reason="restart"),
    ]  # fmt: skip
    return log_cards.server_day("Dev server", date(2026, 12, 2), runs)


def since_start():
    lines = (
        ("2026-07-26T18:59", "➡️ Keiko joined"),
        ("2026-07-26T18:59", f"✅ Auto Roles turned on by <@{RUKASU}>"),
        ("2026-08-03T23:48", f"✅ Link Blocking turned on by <@{RUKASU}>"),
        ("2026-08-03T23:49", f"🔧 Link Blocking changed by <@{RUKASU}>"),
        ("2026-08-03T23:56", f"🔧 Link Blocking changed by <@{RUKASU}>"),
        ("2026-08-04T00:55", f"🔧 Link Blocking changed 3 times by <@{RUKASU}>"),
        ("2026-08-09T18:10", f"➕ Link added to Link Blocking by <@{RUKASU}>"),
    )
    timeline = log_cards.Timeline(
        "Dev server",
        date(2026, 7, 26),
        tuple((moment(when), text) for when, text in lines),
    )
    return log_cards.server_since_start(timeline)


CARDS = {
    "day": day_of_december_2,
    "day_several": day_of_two_servers,
    "day_first_page": lambda: busy_day(1),
    "day_last_page": lambda: busy_day(2),
    "day_flows": day_of_flows,
    "flow": flow_of_two_people,
    "run_saved": lambda: flow_of(
        run("Birthday Reminders", "saved", "2026-12-02T03:29", feature=True),
        lines=timed(
            ("03:29", "Opened with /moderations birthdays reminders"),
            ("03:29", "Intro"),
            ("03:31", "Settings"),
            ("03:31", "Review"),
            ("03:31", "Saved"),
        ),
    ),
    "run_gave_up": lambda: flow_of(
        stopped("Welcome Messages", "2026-12-02T03:31", "Review", 3, 3),
        lines=timed(
            ("03:31", "Opened from /setup"),
            ("03:32", "Intro"),
            ("03:32", "Settings"),
            ("03:32", "Review"),
            ("04:02", log_cards.ENDINGS["idle"]),
        ),
    ),
    "run_turned_off": lambda: flow_of(
        run("Link Blocking", "turned_off", "2026-12-02T04:24", feature=True),
        lines=timed(
            ("04:24", "Opened the panel with /moderations block links"),
            ("04:24", "Turned off"),
        ),
    ),
    "run_help": lambda: flow_of(
        run("/help", "ran", "2026-12-08T21:48"),
        lines=[(moment("2026-12-08T21:48"), "Opened the help")],
    ),
    "error": lambda: log_cards.error_card(
        ErrorSeen(
            error="NotFound: Unknown interaction",
            first_at=moment("2026-11-26T12:00"),
            last_at=moment("2026-11-26T12:01"),
            count=2,
            subject="/notifications kick lives",
            emoji="📡",
            user_id=RUKASU,
            guild_ids=(DEV,),
            trace_id="526cff",
            status="404 Not Found",
            code=10062,
            frames=FRAMES,
            grafana=f"{GRAFANA}?trace_id=526cff",
        ),
    ),
    "error_fanout": lambda: log_cards.error_card(
        ErrorSeen(
            error="HTTPException: Invalid Form Body",
            first_at=moment("2026-12-09T09:00"),
            last_at=moment("2026-12-09T09:01"),
            count=3,
            subject="Birthday notices",
            emoji="🎂",
            guild_ids=("1001", "1003", "1004"),
            trace_id="c3a91f",
            job=True,
            status="400 Bad Request",
            code=50035,
            frames=FANOUT_FRAMES,
            grafana=f"{GRAFANA}?trace_id=c3a91f",
        ),
    ),
    "startup": lambda: log_cards.startup_card(log_cards.Startup(**STARTED)),
    "startup_reconnected": lambda: log_cards.startup_card(
        log_cards.Startup(
            **STARTED, reconnected_at=moment("2026-12-01T05:03"), offline_seconds=120
        )
    ),
    "daily_report": lambda: daily_report(prod=True),
    "daily_report_no_r2": lambda: daily_report(prod=False),
    "files": lambda: files(stored=True),
    "files_no_r2": lambda: files(stored=False),
    "joined": lambda: log_cards.joined_card(
        change(
            guild_id="1001",
            owner_id="42",
            happened_at=moment("2026-12-01T18:40"),
            servers=6,
            members=1840,
            inviter_id=ANA,
            greeted=True,
            offered=4,
        ),
    ),
    "left": lambda: log_cards.left_card(
        change(
            guild_id="1003",
            owner_id=LUCAS,
            happened_at=moment("2026-12-10T09:12"),
            servers=5,
            members=212,
            days=21,
        ),
    ),
}
INSPECTING = {"server_today": server_today, "server_since_start": since_start}


@pytest.mark.parametrize("name", sorted(CARDS))
def test_each_card_draws_the_payload_lucas_approved(name):
    assert payload(CARDS[name]()) == APPROVED[name]


@pytest.mark.parametrize("name", sorted(INSPECTING))
def test_a_servers_views_draw_the_card_lucas_approved(name):
    drawn = INSPECTING[name]().container.to_component_dict()

    assert compared(drawn) == APPROVED[name]["container"]


def every_text(view):
    return "\n".join(card_texts(view))


def test_the_same_kind_of_event_always_carries_the_same_emoji():
    """Broke as: a form session rendered under a different icon than a plain
    command, so the channel could not be scanned by shape."""
    session = run("Link Blocking", "ran", "2026-12-02T03:00", feature=True)
    plain = run("/help", "ran", "2026-12-02T03:00")
    titles = {every_text(flow_of(one)).split(" ", 2)[1] for one in (session, plain)}
    assert titles == {"▶️"}

    for outcome, (emoji, _title, _tone) in log_cards.RUN_TITLES.items():
        ended = run("/x", outcome, "2026-12-02T03:00")
        assert every_text(flow_of(ended)).startswith(f"### {emoji} ")
        assert log_cards.today_line(ended).startswith(f"{emoji} "), outcome


def test_no_card_writes_the_middle_dot():
    for name, draw in {**CARDS, **INSPECTING}.items():
        drawn = draw()
        view = drawn if isinstance(drawn, discord.ui.LayoutView) else None
        text = json.dumps(
            view.to_components() if view else drawn.container.to_component_dict(),
            ensure_ascii=False,
        )
        assert "·" not in text, name


ABOUT_ONE_SERVER = ("run_saved", "run_help", "error", "joined", "left", "flow")


def test_a_card_about_a_server_says_its_id_once():
    """A server's name is private to its owner: the log channels say the ID alone, once,
    and its Inspect button opens the rest for the operator who presses it."""
    for name in ABOUT_ONE_SERVER:
        text = every_text(CARDS[name]())
        [guild_id] = [found for found in (DEV, "1001", "1003") if f"`{found}`" in text]
        assert text.count(guild_id) == 1, name


def test_an_error_in_several_servers_lists_their_ids():
    lines = every_text(CARDS["error_fanout"]()).split("\n")

    assert "-# In `1001`, `1003` and `1004`" in lines


def test_a_select_of_servers_offers_them_by_id():
    """The value is the ID too, which Inspect and the server's day open by."""
    for name in ("day_flows", "error_fanout"):
        [select] = [
            child
            for child in CARDS[name]().walk_children()
            if str(getattr(child, "custom_id", "")).startswith("ks:")
        ]
        offered = {option.value: option.label for option in select.item.options}
        assert offered == {guild_id: guild_id for guild_id in offered}, name


def test_the_day_card_lists_a_flow_once_with_its_actions():
    lines = every_text(CARDS["day_flows"]()).split("\n")

    assert "3 commands ran in 3 servers" in lines
    failed = lines.index("❌ **Commands with errors (1)**")
    assert lines[failed + 1 : failed + 4] == [
        "`1003`",
        f"/ranking by <@{BIA}> at 20:10, 2 actions",
        "-# Failed with NotFound at See profile button",
    ]
    others = lines.index("▶️ **Other commands (2)**")
    assert lines[others + 1 : others + 6] == [
        "`1001`",
        f"/sharescreen by <@{RUKASU}> at 18:39, 14 actions",
        "",
        "`1004`",
        f"/ranking by <@{RUKASU}> at 21:00",
    ]


def test_the_day_card_lists_the_commands_of_a_server_together():
    """Within a group a server's ID is said once, over its flows in the order they
    ran, the servers in the order they began with a blank line between them; what ran
    in none comes first."""
    ran = [
        run("/help", "ran", "2026-12-02T10:00", guild_id="1001"),
        run("/ranking", "ran", "2026-12-02T10:05", guild_id="1003"),
        run("/profile", "ran", "2026-12-02T10:10", guild_id="1001"),
        run("/ping", "ran", "2026-12-02T10:15", guild_id=None),
    ]

    [group] = card_texts(day_of(date(2026, 12, 2), ran))[3:]

    assert group.split("\n") == [
        "▶️ **Other commands (4)**",
        f"/ping by <@{RUKASU}> at 10:15",
        "",
        "`1001`",
        f"/help by <@{RUKASU}> at 10:00",
        f"/profile by <@{RUKASU}> at 10:10",
        "",
        "`1003`",
        f"/ranking by <@{RUKASU}> at 10:05",
    ]


def test_a_command_run_outside_a_server_stands_apart_from_a_server():
    ran = [
        run("/help", "ran", "2026-12-02T10:00", guild_id="1001"),
        run("/ping", "ran", "2026-12-02T10:15", guild_id=None),
    ]

    [group] = card_texts(day_of(date(2026, 12, 2), ran))[3:]

    assert group.split("\n")[1:] == [
        f"/ping by <@{RUKASU}> at 10:15",
        "",
        "`1001`",
        f"/help by <@{RUKASU}> at 10:00",
    ]


def turns(view):
    """Previous and Next under a day card: the page each asks for, None when off."""
    return {
        child.item.label: None if child.item.disabled else child.custom_id
        for child in view.walk_children()
        if "_day_page:" in str(getattr(child, "custom_id", ""))
    }


def test_the_pages_of_a_day_list_every_command_and_every_server():
    """Broke as: a group listed five commands and the rest was `And N more in the
    thread`, so on a busy day some servers were on no line. Each command is on one
    page, once, under its server, a group that goes on over a page titled again.
    Shared behaviour: `log_cards.day_card`, the card of the commands channel.
    Exposed by: a day of eleven commands in five servers.
    Guaranteed: turning the pages of a day shows every command it ran and every server
    it ran in."""
    day, servers = date(2026, 12, 2), [str(1001 + index) for index in range(8)]
    ran = [
        run("/help", "ran", f"2026-12-02T{10 + index // 60}:{index % 60:02d}",
            guild_id=servers[index % len(servers)])
        for index in range(40)
    ]  # fmt: skip

    pages = [every_text(day_card(*ran, day=day, page=page)) for page in (1, 2, 3)]

    lines = "\n".join(pages).split("\n")
    assert sorted(line for line in lines if line.startswith("/help")) == sorted(
        f"/help by <@{RUKASU}> at {log_cards.clock(one.started_at)}" for one in ran
    )
    assert {line.strip("`") for line in lines if line.startswith("`")} == set(servers)
    for number, page in enumerate(pages, start=1):
        assert f"-# Page {number} of 3, times in UTC" in page
        assert "▶️ **Other commands (40)**" in page
        assert "more in the thread" not in page


def test_a_page_of_long_lines_lists_fewer_commands_to_fit_one_message():
    """Discord takes 4,000 characters a card: failures with long names and reasons
    share a page with fewer others, and none is left out."""
    day = date(2026, 12, 2)
    ran = [
        run("Allowed custom links " * 5, "failed", f"2026-12-02T10:{index:02d}",
            guild_id=str(10**17 + index), feature=True, error_type="E" * 60,
            step="Birthday List " * 5, step_index=3, steps_total=4)
        for index in range(30)
    ]  # fmt: skip

    first = card_texts(day_card(*ran, day=day))
    pages = int(first[2].split(" of ")[1].split(",")[0])
    drawn = [
        "\n".join(card_texts(day_card(*ran, day=day, page=page))[3:])
        for page in range(1, pages + 1)
    ]

    assert pages > 2, "fifteen of these lines do not fit one message"
    assert max(map(len, drawn)) <= LogChannels.DAY_CARD_TEXT
    listed = "\n".join(drawn)
    assert all(listed.count(f"`{one.guild_id}`") == 1 for one in ran)


def test_previous_and_next_turn_the_day_card_where_there_is_a_page():
    middle = [run("/help", "ran", f"2026-12-02T10:{index:02d}") for index in range(40)]
    day = date(2026, 12, 2)

    assert turns(busy_day(1)) == {
        "Previous": None,
        "Next": "ka:next_day_page:2026-12-08:2",
    }
    assert turns(busy_day(2)) == {
        "Previous": "ka:previous_day_page:2026-12-08:1",
        "Next": None,
    }
    assert turns(day_card(*middle, day=day, page=2)) == {
        "Previous": "ka:previous_day_page:2026-12-02:1",
        "Next": "ka:next_day_page:2026-12-02:3",
    }
    assert turns(CARDS["day"]()) == {}
    past_the_end = every_text(day_card(*middle, day=day, page=9))
    assert "Page 3 of 3" in past_the_end, "a page that is gone shows the last one"


def custom_ids(view):
    return [
        child.custom_id
        for child in view.walk_children()
        if getattr(child, "custom_id", None) and not getattr(child, "url", None)
    ]


def test_a_card_about_servers_carries_their_ids_to_inspect():
    """A card about one server carries Inspect for it; a card about several, a
    select of their IDs; each answered by the command that owns its action."""
    for name in ("run_saved", "run_help", "error", "joined", "left"):
        assert custom_ids(CARDS[name]())[-1].startswith("ka:inspect_server:"), name
    assert custom_ids(CARDS["run_saved"]()) == [f"ka:inspect_server:{DEV}"]

    fanout = CARDS["error_fanout"]()
    assert custom_ids(fanout) == ["ks:inspect_server:"]
    assert log_cards.servers_on_card(fanout.to_components()) == ("1001", "1003", "1004")

    several = CARDS["day_several"]()
    assert custom_ids(several) == ["ks:server_day:2026-12-09"]
    assert log_cards.servers_on_card(several.to_components()) == ("1001", "1003")
    assert log_cards.servers_on_card(CARDS["left"]().to_components()) == ("1003",)


def test_the_error_card_names_its_run_and_grafana_opens_it(monkeypatch):
    monkeypatch.setattr(Observability, "GRAFANA_URL", "https://grafana.example")
    monkeypatch.setattr(Observability, "GRAFANA_LOGS_DATASOURCE", "loki-uid")
    link = log_cards.grafana_explore(
        ' | trace_id="526cff"',
        moment("2026-11-26T11:55"),
        moment("2026-11-26T12:06"),
        "prod",
    )

    panes = json.loads(unquote(link).split("panes=", 1)[1])

    assert "trace_id `526cff`" in every_text(CARDS["error"]())
    assert link.startswith("https://grafana.example/explore?")
    assert panes["logs"]["queries"][0]["expr"] == (
        '{app="keiko", env="prod"} | trace_id="526cff"'
    )


def test_a_grafana_button_is_hidden_until_grafana_is_configured(monkeypatch):
    monkeypatch.setattr(Observability, "GRAFANA_URL", "")

    assert (
        log_cards.grafana_explore("", moment("2026-12-02"), moment("2026-12-03"), "dev")
        == ""
    )


def test_the_groups_keep_their_order_and_time_order_inside_each():
    texts = [text.split("\n") for text in card_texts(day_of_two_servers())[3:]]

    assert [lines[0] for lines in texts] == [
        "✅ **New commands saved (1)**",
        "⌛ **Commands given up (2)**",
        "▶️ **Other commands (3)**",
    ]
    given_up = [line[-8:] for line in texts[1] if " at " in line and "-#" not in line]
    assert given_up == ["at 18:20", "at 21:02"]


def test_a_member_keiko_refused_reads_as_denied_under_other_commands():
    """A run Keiko refused to a member who may not configure it is no command given
    up: its card says it was denied to a member, why once under its title and
    "Denied" as its one timed line; the day card lists it with the other commands,
    denied to whom and when, with no line under it; a server's day and story say
    it the same way."""
    denied = run("Link Blocking", "stopped", "2026-12-02T04:10", feature=True)

    card = card_texts(flow_of(denied))
    [group] = card_texts(day_of(date(2026, 12, 2), [denied]))[3:]

    assert card[0] == "### ⌛ Link Blocking denied to a member"
    assert "\n".join(card).count("-# The member may not configure Keiko") == 1
    assert card[-1] == "`04:10` Denied"
    assert group.split("\n") == [
        "▶️ **Other commands (1)**",
        f"`{DEV}`",
        f"Link Blocking denied to <@{RUKASU}> at 04:10",
    ]
    assert log_cards.today_line(denied) == f"⌛ Link Blocking denied to <@{RUKASU}>"


def test_a_run_that_stopped_says_where_as_step_i_of_n():
    lines = {
        reason: log_cards.stop_line(
            stopped("Welcome Messages", "2026-12-02T03:31", "Review", 3, 3, reason)
        )
        for reason in ("idle", "restart", "went_back")
    }

    assert lines == {
        "idle": "Stopped at Review, step 3 of 3",
        "restart": "Stopped at Review, step 3 of 3, when Keiko restarted",
        "went_back": "Went back at Review, step 3 of 3",
    }


def test_a_step_is_named_as_the_run_card_names_it():
    assert log_cards.step_name("reminders_birthday", "form") == "Intro"
    assert log_cards.step_name("reminders_birthday", "confirm") == "Review"
    assert log_cards.step_name("reminders_birthday", "birthday_config") == "Settings"
    assert log_cards.step_name("welcome_messages", "welcome_config") == "Settings"
    assert log_cards.step_name("block_links", "custom_links") == "Allowed custom links"


def stored_change(event_type, when, cog=None, by=RUKASU, **props):
    """One document of `events.changes`, as the server's timeline reads it."""
    return {
        "type": event_type,
        "ts": moment(when),
        "cog": cog,
        "actor": {"kind": "user", "id": by} if by else {"kind": "bot", "id": None},
        "props": props,
    }


def test_every_change_a_servers_timeline_shows_is_told_from_its_event():
    """Each kind of change a server's Since the start can show is told in its own
    words, its feature by name and an item by what its list calls one, Keiko's own
    joining and leaving without who added it, and a change the catalog adds without
    its words fails here, never reads as a generic one. A run is told only when it
    changed nothing, since the change it made is told already."""
    changes = [
        stored_change("guild.joined", "2026-07-26T18:59"),
        stored_change("feature.enabled", "2026-07-26T18:59:10", "default_roles"),
        stored_change("config.changed", "2026-08-03T23:49", "block_links"),
        stored_change("feature.item_added", "2026-08-09T18:10", "block_links"),
        stored_change(
            "feature.item_removed", "2026-08-09T18:12", "block_links", item_count=2
        ),
        stored_change("feature.item_added", "2026-08-09T18:14", "default_roles"),
        stored_change("feature.paused", "2026-08-10T09:00", "block_links"),
        stored_change("feature.unpaused", "2026-08-10T09:30", "block_links"),
        stored_change("feature.disabled", "2026-08-11T12:00", "block_links"),
        stored_change("guild.removed", "2026-08-12T08:00", by=None),
    ]

    runs = [
        run("Auto Roles", "saved", "2026-07-26T18:59:05", feature=True),
        stopped("Link Blocking", "2026-08-03T23:40", "Intro", 1, 4),
        run("Link Blocking", "turned_off", "2026-08-11T12:00", feature=True),
    ]

    told = [text for _moment, text in log_cards.story_of(changes, runs)]

    assert told == [
        "➡️ Keiko joined",
        f"✅ Auto Roles turned on by <@{RUKASU}>",
        "⌛ Link Blocking given up at Intro, step 1 of 4",
        f"🔧 Link Blocking changed by <@{RUKASU}>",
        f"➕ Link added to Link Blocking by <@{RUKASU}>",
        f"➖ 2 Links removed from Link Blocking by <@{RUKASU}>",
        f"➕ Role by time added to Auto Roles by <@{RUKASU}>",
        f"⏸️ Link Blocking paused by <@{RUKASU}>",
        f"▶️ Link Blocking resumed by <@{RUKASU}>",
        f"🛑 Link Blocking turned off by <@{RUKASU}>",
        "🚪 Keiko left",
    ]
    server_changes = {
        name
        for name, declared in analytics.events_catalog().items()
        if declared.collection == "changes" and declared.scope == "server"
    }
    assert set(log_cards.CHANGE_LINES) == server_changes


def test_a_message_actions_run_is_named_by_the_control_it_started_from():
    """A run a button or a select on a message started reads as that control in
    English, its button's label or the control its command names, on the run card
    and the day card alike, never as the action's key; its card opens with the
    button pressed, or the line its command gives a control that is no button."""
    named, opened = {}, {}
    for command in commands():
        for action in command.actions:
            ended = {"props": {"kind": "action", "action": action, "outcome": "ran"}}
            ran = log_cards.run_of(ended)
            named[action] = ran.name
            opened[action] = card_texts(flow_of(ran))[-1]

    assert all(action not in name for action, name in named.items()), named
    assert named["inspect_server"] == f"{message_action('inspect_server').label} button"
    assert (
        named["report_problem"]
        == f"{ml('buttons.report_problem.label', 'en-us')} button"
    )
    assert named["server_day"] == message_action("server_day").control
    assert opened["inspect_server"].endswith(
        f"Pressed {message_action('inspect_server').label}"
    )
    assert opened["report_problem"].endswith(
        f"Pressed {ml('buttons.report_problem.label', 'en-us')}"
    )
    assert opened["server_day"].endswith(message_action("server_day").run_line)


def test_two_errors_that_differ_only_by_their_numbers_and_ids_are_one_signature():
    first = log_cards.error_signature(
        "NotFound", 10062, "form_block_links", "session block_links-5e6ee412 failed 3"
    )
    again = log_cards.error_signature(
        "NotFound", 10062, "form_block_links", "session block_links-0a1b2c3d failed 9"
    )
    other = log_cards.error_signature("NotFound", 10008, "form_block_links", "failed")

    assert first == again
    assert first != other
