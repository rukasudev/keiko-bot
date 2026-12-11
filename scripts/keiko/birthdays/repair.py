"""Repair birthdays that were saved without a reminder, now, from a terminal.

The bot repairs these on its own loop once deployed. This exists for the gap
before that: a birthday due in days cannot wait for a release window.

Dry run is the default and the only mode that needs no argument. Nothing is
created and nothing is written until `--apply` is passed, and the plan printed
by a dry run is exactly what `--apply` then executes.
"""

import argparse
import asyncio
import os
import sys
from typing import Any

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)


def connect_readonly(mongo_url: str) -> None:
    """Just enough wiring to read birthdays. Deliberately not `create_app`.

    `create_app` needs a migrated database and every config document. A command
    whose default mode is "show me what you would do" must only read birthdays.
    """
    import certifi
    from pymongo import AsyncMongoClient

    from app.data import build, install

    install(build(AsyncMongoClient(mongo_url, tls=True, tlsCAFile=certifi.where())))


def mongo_url_from_environment() -> str:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=False)

    url = os.getenv("MONGO_URL_PROD") or os.getenv("MONGO_URL")
    if not url:
        raise SystemExit("Set MONGO_URL_PROD (or MONGO_URL) so the plan can be read.")
    return url


def mongo_host(url: str) -> str:
    """The host only. The URL carries credentials and must never be printed."""
    if not url:
        return "unknown"

    tail = url.split("@")[-1] if "@" in url else url.split("//")[-1]
    return tail.split("/")[0]


REMINDER_SECRETS = (
    "REMINDER_API_KEY",
    "REMINDER_APPLICATION_ID",
    "REMINDER_AUTH_PASSWORD",
    "WEBHOOK_URL",
)


class NoRedis:
    """The Redis the repair does not have: every call fails as an unreachable Redis,
    which the settings cache answers from Mongo, and anything else sees fail loudly."""

    def __getattr__(self, name):
        from redis.exceptions import ConnectionError as RedisConnectionError

        def refuse(*_args, **_kwargs):
            raise RedisConnectionError(
                f"The repair tool does not have Redis, and something called "
                f"redis_client.{name}()."
            )

        return refuse


def load_for_apply(environment: str):
    """The smallest wiring that can create a reminder and store its id.

    Deliberately not `create_app`: that pulls every secret out of SSM, opens
    Redis, builds the Discord client and checks the migrations ledger, none of which
    this needs. It also loads `.env` with `override=True`, so the environment
    asked for on the command line lost to whatever the file said — which once
    pointed this command at the development database while it reported on
    production.
    """
    from types import SimpleNamespace

    import app
    from app.integrations.reminders.client import ReminderWebhook

    url = mongo_url_from_environment()
    host = mongo_host(url)
    if environment.lower() == "prod" and "localhost" in host:
        raise SystemExit(f"Refusing to run: --environment prod resolved to {host}.")

    missing = [name for name in REMINDER_SECRETS if not os.getenv(name)]
    if missing:
        raise SystemExit(
            "Missing "
            + ", ".join(missing)
            + ".\nPull them once with:\n"
            + "\n".join(
                f"  export {name}=$(aws ssm get-parameter --name /keiko/reminder/"
                f"{name.replace('REMINDER_', '').lower()} --with-decryption "
                f"--region sa-east-1 --query Parameter.Value --output text)"
                for name in missing
                if name != "WEBHOOK_URL"
            )
            + (
                "\n  export WEBHOOK_URL=$(aws ssm get-parameter --name /keiko/webhook/url"
                " --region sa-east-1 --query Parameter.Value --output text)"
                if "WEBHOOK_URL" in missing
                else ""
            )
        )

    connect_readonly(url)

    app.redis_client = NoRedis()

    config = SimpleNamespace(
        WEBHOOK_URL=os.getenv("WEBHOOK_URL"),
        REMINDER_APPLICATION_ID=os.getenv("REMINDER_APPLICATION_ID"),
        REMINDER_API_KEY=os.getenv("REMINDER_API_KEY"),
        REMINDER_AUTH_PASSWORD=os.getenv("REMINDER_AUTH_PASSWORD"),
        is_dev=lambda: False,
        is_prod=lambda: environment.lower() == "prod",
    )
    stand_in = SimpleNamespace(config=config)
    stand_in.reminder = ReminderWebhook(stand_in)
    app.bot = stand_in

    print(f"Environment: {environment.lower()}\nDatabase:    {host}\n")


async def plan() -> list[dict[str, Any]]:
    from app.commands.birthdays.service import (
        birthday_config,
        birthday_schedules_missing_reminder,
        count_birthdays_on,
    )
    from app.data import data
    from app.data.keiko import schedules as schedules_data

    entries = []

    for schedule in await birthday_schedules_missing_reminder(limit=500):
        guild_id, mm_dd = schedules_data.schedule_subject(schedule)
        people = await count_birthdays_on(guild_id, mm_dd)
        config = await birthday_config(guild_id) or {}
        server = await data().guild_settings.find_settings(guild_id) or {}
        entries.append(
            {
                "guild_id": guild_id,
                "date": mm_dd,
                "people": people,
                "timezone": server.get("timezone"),
                "notification_time": config.get("notification_time"),
                "configured": bool(config),
            }
        )

    return entries


def describe(entries: list[dict[str, Any]]) -> None:
    if not entries:
        print("Nothing to repair: every birthday points at a reminder.")
        return

    created = len(repairable(entries))
    released = len(entries) - created
    print(f"{created} reminder(s) would be created, {released} schedule(s) released:\n")
    print(f"{'guild':<22} {'date':<7} {'people':>6}  schedule")
    for entry in entries:
        if not entry["configured"]:
            schedule = "NO CONFIG - will be released"
        elif not entry["people"]:
            schedule = "NO MEMBERS - will be released"
        else:
            schedule = f"{entry['timezone']} {entry['notification_time'] or ''}".strip()
        print(
            f"{entry['guild_id']:<22} {entry['date']:<7} {entry['people']:>6}  {schedule}"
        )


def repairable(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The entries the repair creates a reminder for; it releases the others."""
    return [entry for entry in entries if entry["configured"] and entry["people"]]


async def apply_repair() -> int:
    from app.commands.birthdays import service as birthdays_service

    return await birthdays_service.reconcile_missing_reminders(limit=500)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.keiko birthdays repair")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="actually create the reminders (default is a dry run)",
    )
    parser.add_argument(
        "--environment",
        default="prod",
        help="which configuration to load (default: prod)",
    )
    args = parser.parse_args(argv)

    if args.apply:
        load_for_apply(args.environment)
    else:
        connect_readonly(mongo_url_from_environment())

    return asyncio.run(repair(args.apply))


async def repair(apply: bool) -> int:
    """The plan, and with `apply` its repair, on the one loop the client lives on."""
    from app.data import data

    try:
        return await _repair(apply)
    finally:
        await data().close()


async def _repair(apply: bool) -> int:
    entries = await plan()
    describe(entries)

    if not apply:
        print("\nDry run. Re-run with --apply to create these.")
        return 0

    if not entries:
        return 0

    print(f"\nCreating {len(repairable(entries))} reminder(s)...")
    repaired = await apply_repair()
    print(f"Done: {repaired} created.")

    remaining = await plan()
    if remaining:
        print(f"Still pending: {len(remaining)}. Check the log for the API's answer.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
