"""Contract: what names a server Keiko left, and what happened long ago, is kept 400
days, and the counts stay.

Shared behaviour: the nightly pass of the `Analytics` cog (`erase_expired_data`,
`app/core/jobs.py`) over `app/core/retention.py`, whose one answer to where a server's
documents live Forget analytics reads too. Consumers: every collection of a schema
file, every command that keeps something outside Mongo (`Hooks.guild_forgotten`), and
`python -m scripts.keiko data totals`.

Guaranteed: once 400 days passed since Keiko left a server, no document of any
collection names it, and the others keep theirs; before that, or once Keiko is back,
nothing goes, a return while the pass runs included; a pass that stops halfway ends on
the next night, one server that fails never holds the others, and a night erases a
bounded number, the longest gone first; a change and a run go 400 days after they
happened, in the v0.9 copies too; how many servers passed, joined and left and how many
features were turned on answer the same before and after, and no server is erased
before it is counted.
"""

import copy
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.commands.admin import service as admin
from app.commands.birthdays import service as birthdays_service
from app.constants import Commands
from app.core import analytics
from app.core.jobs import Analytics
from app.core.servers import join_guild
from app.data import data, wait
from app.data.keiko.schedules import schedule_id
from app.migrations import runner
from scripts.keiko.data.questions import QUESTIONS, Ask, Reader
from tests.generators.birthdays import saved_birthday
from tests.generators.events import event, record_event
from tests.generators.moderations import recorded_server, seed_cog

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("retention")]

GONE, NEIGHBOUR, THIRD = (
    "921659827523057001",
    "921659827523057002",
    "921659827523057003",
)
KEPT_DAYS = 400

NAMES_NO_SERVER = {
    "analytics.keiko": "counts summed over every server",
    "audit.errors": "v0.9's errors, by command",
    "audit.notifications_twitch": "v0.9's last live of a streamer",
    "audit.reminders": "v0.9's reminders, by date or channel",
    "configs.admin": "Keiko's operator server and channels",
    "configs.data": "Keiko's own settings",
    "configs.integrations": "Keiko's integrations",
    "guild.analytics_archives": "the months archived",
    "guild.block_links_totals": "v0.9's counts summed over every server",
    "guild.logs_files": "how far the logs files channel was cleared",
    "keiko.integrations": "Keiko's integrations",
    "keiko.settings": "Keiko's own settings",
    "keiko.subscriptions": "the accounts Keiko follows, by platform",
}
"""The collections a schema file declares that name no server, and what each holds."""
SERVER_IS_THE_ID = {
    "guild.settings",
    "guild.analytics_guild_profile",
    "analytics.lifetime",
}


def ago(days: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


async def night(*guild_ids: str) -> None:
    """One nightly pass of a Keiko that is in `guild_ids` now."""
    guilds = [SimpleNamespace(id=int(guild_id)) for guild_id in guild_ids]
    bot = SimpleNamespace(guilds=guilds)
    await Analytics.erase_expired_data.coro(SimpleNamespace(bot=bot))


def left(deps, guild_id: str, days: float) -> None:
    """A server Keiko knew that removed it `days` ago."""
    recorded_server(deps.mongo_client, guild_id)
    deps.mongo_client.guild.settings.update_one(
        {"_id": guild_id},
        {"$set": {"state.present": False, "state.left_at": ago(days)}},
    )


def in_every_collection(deps, guild_id: str) -> None:
    """A document of the server in each collection the schema files declare, but the
    ones that name no server, and what v0.9 wrote without declaring it."""
    declared = {
        f"{database}.{name}"
        for database, collections in runner.declared_structure().items()
        for name in collections
    }
    for place in sorted({*declared, "events.settings"} - set(NAMES_NO_SERVER)):
        database, name = place.split(".", 1)
        if place == "guild.settings":
            continue

        if place == "keiko.schedules":
            for kind in ("role_ladder", "levels_digest"):
                deps.mongo_client.keiko.schedules.insert_one(
                    {"_id": schedule_id(kind, guild_id), "kind": kind}
                )
            continue
        named = guild_id if place in SERVER_IS_THE_ID else f"{guild_id}:{name}"
        deps.mongo_client[database][name].insert_one(
            {"_id": named, "guild_id": guild_id, "ts": ago(1), "datetime": ago(1)}
        )


def state_of(deps, guild_id: str) -> dict:
    return deps.mongo_client.guild.settings.find_one({"_id": guild_id})["state"]


def naming(deps, guild_id: str) -> list[str]:
    """Each document of the store that names the server anywhere, by its collection."""
    client = deps.mongo_client
    return sorted(
        f"{database}.{name}"
        for database in client.list_database_names()
        for name in client[database].list_collection_names()
        for document in client[database][name].find({})
        if guild_id in str(document)
    )


async def test_no_document_names_a_server_400_days_after_keiko_left(deps):
    for guild_id in (GONE, NEIGHBOUR):
        left(deps, guild_id, KEPT_DAYS + 1 if guild_id == GONE else KEPT_DAYS - 1)
        in_every_collection(deps, guild_id)
    kept = naming(deps, NEIGHBOUR)
    assert len(naming(deps, GONE)) == len(kept) > 30

    await night()

    assert naming(deps, GONE) == []
    assert naming(deps, NEIGHBOUR) == kept, "a server that left a day later keeps all"


@pytest.mark.parametrize(
    ("present", "inside"),
    [
        pytest.param(True, (), id="recorded as back"),
        pytest.param(False, (GONE,), id="back and not recorded yet"),
    ],
)
async def test_a_server_keiko_is_back_in_loses_nothing(deps, present, inside):
    """The leave of before stays on the document of a server that came back."""
    left(deps, GONE, KEPT_DAYS + 100)
    in_every_collection(deps, GONE)
    deps.mongo_client.guild.settings.update_one(
        {"_id": GONE}, {"$set": {"state.present": present}}
    )
    before = naming(deps, GONE)

    await night(*inside)

    assert naming(deps, GONE) == before


async def test_a_server_back_while_the_night_runs_loses_nothing(deps, monkeypatch):
    """Broke as: the servers to erase were read once, so one that added Keiko back
    while the ones before it were erased lost what it had and what it saved since."""
    left(deps, GONE, KEPT_DAYS + 9)
    left(deps, NEIGHBOUR, KEPT_DAYS + 1)
    in_every_collection(deps, NEIGHBOUR)
    databases = data().databases
    delete = databases.delete_guild_rows

    async def back_meanwhile(database, collection, guild_id, field="guild_id"):
        if not state_of(deps, NEIGHBOUR)["present"]:
            await join_guild(int(NEIGHBOUR), "9", {}, "Back again")
            seed_cog(deps.mongo_client, "block_links", {"guild_id": NEIGHBOUR})
            kept.extend(naming(deps, NEIGHBOUR))
        return await delete(database, collection, guild_id, field)

    kept: list[str] = []
    monkeypatch.setattr(databases, "delete_guild_rows", back_meanwhile)

    await night()

    assert naming(deps, GONE) == []
    assert kept
    assert naming(deps, NEIGHBOUR) == kept


async def test_an_erasure_that_stops_halfway_ends_the_next_night(
    deps, monkeypatch, caplog
):
    for guild_id, days in ((GONE, KEPT_DAYS + 9), (THIRD, KEPT_DAYS + 5)):
        left(deps, guild_id, days)
        in_every_collection(deps, guild_id)
    databases = data().databases
    delete, calls = databases.delete_guild_rows, []

    async def failing(database, collection, guild_id, field="guild_id"):
        calls.append(guild_id)
        if calls.count(GONE) == 5 and guild_id == GONE:
            raise ConnectionError("Mongo hung up")

        return await delete(database, collection, guild_id, field)

    monkeypatch.setattr(databases, "delete_guild_rows", failing)

    await night()

    assert "guild.settings" in naming(deps, GONE), "the next night still finds it"
    assert naming(deps, THIRD) == [], "one server that fails never holds the next"
    errors = [each for each in caplog.records if each.levelno == logging.ERROR]
    assert [error.guild_id for error in errors] == [GONE]

    await night()

    assert naming(deps, GONE) == []


async def test_a_night_erases_its_limit_the_longest_gone_first(deps, monkeypatch):
    monkeypatch.setattr(Commands, "RETENTION_SERVERS_PER_NIGHT", 2)
    left(deps, GONE, KEPT_DAYS + 1)
    left(deps, NEIGHBOUR, KEPT_DAYS + 3)
    left(deps, THIRD, KEPT_DAYS + 2)

    await night()

    assert [bool(naming(deps, each)) for each in (NEIGHBOUR, THIRD, GONE)] == [
        False,
        False,
        True,
    ]

    await night()

    assert naming(deps, GONE) == []


async def test_the_reminders_of_a_forgotten_server_leave_the_reminders_api(
    deps, monkeypatch
):
    """A date's reminder goes with the last server that has a birthday on it, also
    when an erasure that stopped had already deleted the members."""
    deleted: list[str] = []
    monkeypatch.setattr(
        birthdays_service.reminders_service, "delete_reminder", deleted.append
    )
    left(deps, GONE, KEPT_DAYS + 1)
    saved_birthday(GONE, "7", "05-12", reminder_id="its own")
    saved_birthday(GONE, "8", "06-01", reminder_id="shared")
    saved_birthday(NEIGHBOUR, "8", "06-01", reminder_id="shared")
    deps.mongo_client.guild.members.delete_many({"guild_id": GONE})

    await night()

    assert deleted == ["its own"]
    assert naming(deps, GONE) == []
    kept = birthdays_service.birthday_schedule_id(NEIGHBOUR, "06-01")
    assert await data().keiko_schedules.find_schedule(kept)


async def test_changes_and_runs_go_400_days_after_they_happened(deps, monkeypatch):
    """A server that still has Keiko keeps its last 400 days, more old rows than one
    delete takes go in one night, and v0.9's audits and errors go with the changes
    they were copied to."""
    monkeypatch.setattr(Commands, "RETENTION_DELETE_BATCH", 2)
    recorded_server(deps.mongo_client, NEIGHBOUR)
    for days in (KEPT_DAYS + 90, KEPT_DAYS + 2, KEPT_DAYS + 1, KEPT_DAYS - 1):
        moment = ago(days)
        change = event("feature.enabled", guild_id=NEIGHBOUR, cog="levels", ts=moment)
        run = event("command.finished", guild_id=NEIGHBOUR, ts=moment)
        await data().events_changes.insert({**change, "_id": days})
        await data().events_commands.insert_many([{**run, "_id": days}])
        for name in ("block_links", "settings"):
            deps.mongo_client.events[name].insert_one(
                {"_id": days, "guild_id": NEIGHBOUR, "datetime": moment}
            )
        deps.mongo_client.audit.errors.insert_one({"_id": days, "created_at": moment})

    await night(NEIGHBOUR)

    left_over = {
        f"{database}.{name}": [
            row["_id"] for row in deps.mongo_client[database][name].find({})
        ]
        for database, name in (
            ("events", "changes"),
            ("events", "commands"),
            ("events", "block_links"),
            ("events", "settings"),
            ("audit", "errors"),
        )
    }
    assert left_over == {place: [KEPT_DAYS - 1] for place in left_over}


async def totals() -> list[list[dict]]:
    """The rows of each block the `totals` question answers."""
    blocks = await QUESTIONS["totals"].answer(await Reader.over(data()), Ask())
    return [copy.deepcopy(block.rows) for block in blocks]


async def test_the_totals_answer_the_same_after_the_erasure(deps):
    """How many servers passed, how many joined and left by month and how many times
    each feature was turned on, from before the erasure to after it."""
    deps.mongo_client.guild.settings.delete_many({})
    for guild_id in (GONE, NEIGHBOUR):
        recorded_server(deps.mongo_client, guild_id)
        seed_cog(deps.mongo_client, "levels", {"guild_id": guild_id, "enabled": True})
        record_event("guild.joined", guild_id=guild_id, returning=False)
        record_event(
            "feature.enabled", guild_id=guild_id, user_id="9", feature="levels"
        )
    record_event("feature.enabled", guild_id=GONE, user_id="9", feature="block_links")
    record_event("guild.removed", guild_id=GONE)
    await analytics.written()
    await analytics.flush()
    left(deps, GONE, KEPT_DAYS + 1)
    for number, change in enumerate(deps.mongo_client.events.changes._data):
        change.update({"_id": number, "ts": ago(KEPT_DAYS + 1)})

    before = await totals()
    await night(NEIGHBOUR)

    assert deps.mongo_client.events.changes.count_documents({}) == 0
    assert naming(deps, GONE) == []
    assert await totals() == before
    servers, months, features = before
    assert servers == [{"servers": 2, "in": 1, "left": 1}]
    assert [(row["joined"], row["left"], row["turned_on"]) for row in months] == [
        (2, 1, 3)
    ]
    assert features == [
        {"feature": "levels", "turned_on": 2},
        {"feature": "block_links", "turned_on": 1},
    ]


async def servers_that_passed() -> int:
    return (await totals())[0][0]["servers"]


async def test_no_server_goes_uncounted(deps, monkeypatch):
    """Broke as: the server went first and its count after it, through the queue that
    may drop an event, so a failed write lost the server from the total for good."""
    deps.mongo_client.guild.settings.delete_many({})
    recorded_server(deps.mongo_client, NEIGHBOUR)
    left(deps, GONE, KEPT_DAYS + 1)
    keiko = data().analytics_keiko
    increment = keiko.increment

    async def failing(*_given):
        raise ConnectionError("Mongo hung up")

    monkeypatch.setattr(keiko, "increment", failing)
    await night(NEIGHBOUR)

    assert await servers_that_passed() == 2
    assert "guild.settings" in naming(deps, GONE), "the next night still finds it"

    monkeypatch.setattr(keiko, "increment", increment)
    monkeypatch.setattr(analytics, "_ENABLED", False)
    await night(NEIGHBOUR)

    assert naming(deps, GONE) == []
    assert await servers_that_passed() == 2


async def test_a_schedule_about_something_of_the_server_goes_with_it(deps):
    """A kind may keep one schedule per thing of a server, its id
    `<kind>:<server>:<thing>`."""
    left(deps, GONE, KEPT_DAYS + 1)
    for subject in ((GONE,), (GONE, "weekly"), (f"{GONE}9", "weekly")):
        deps.mongo_client.keiko.schedules.insert_one(
            {"_id": schedule_id("levels_digest", *subject), "kind": "levels_digest"}
        )

    await night()

    kept = [each["_id"] for each in deps.mongo_client.keiko.schedules.find({})]
    assert kept == [f"levels_digest:{GONE}9:weekly"]


def test_forget_analytics_erases_what_a_server_did_and_keeps_what_it_chose(deps):
    """The retention reaches more of a server than Forget may erase."""
    left(deps, GONE, 1)
    in_every_collection(deps, GONE)

    wait(admin.forget_guild(GONE))

    kept = set(naming(deps, GONE))
    assert {"guild.settings", "guild.cogs", "guild.members", "keiko.schedules"} <= kept
    assert {place.split(".")[0] for place in kept}.isdisjoint(
        {"events", "analytics", "traces"}
    )
