"""Refuse a rehearsal env file that could reach production; print names, never values.

python3 -m rehearsal.envcheck <rehearsal.env> <rehearsal.conf>                the test bot
python3 -m rehearsal.envcheck <vm-only.env> <rehearsal.conf> --no-secrets  the VM's databases only

It runs on the VM's own Python, 3.9.
"""

from __future__ import annotations

import base64
import os
import stat
import sys
from urllib.parse import urlparse

REQUIRED = (
    "APPLICATION_ENVIRONMENT",
    "DISCORD_BOT_TOKEN",
    "APPLICATION_ID",
    "MONGO_URL",
    "REDIS_URL",
    "RUN_LOCAL_WEBHOOK_API",
    "WEBHOOK_URL",
    "TWITCH_CLIENT_ID",
    "TWITCH_SECRET",
    "TWITCH_HMAC_SECRET",
)
OPTIONAL = (
    "YOUTUBE_API_KEY",
    "YOUTUBE_HUB_SECRET",
    "KICK_CLIENT_ID",
    "KICK_CLIENT_SECRET",
    "REMINDER_APPLICATION_ID",
    "REMINDER_AUTH_PASSWORD",
    "REMINDER_API_KEY",
    "DETECT_LANGUAGE_API_KEY",
    "NOTION_TOKEN",
    "BACKUP_AGE_PUBLIC_KEY",
    "LOKI_URL",
    "LOKI_USER",
    "LOKI_TOKEN",
    "R2_ENDPOINT",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "ROOMS_URL",
    "ROOMS_SECRET",
    "INVITE_URL",
    "SUPPORT_URL",
    "HEARTBEAT_URL",
    "DEBUG",
    "ANALYTICS_ENABLED",
    "DEBUG_LOGS_ENABLED",
    "OPENAI_API_KEY",
)
NO_SECRETS = (
    "APPLICATION_ENVIRONMENT",
    "MONGO_URL",
    "REDIS_URL",
    "RUN_LOCAL_WEBHOOK_API",
)
PRODUCTION_HOSTS = ("mongodb.net", "keikobot.com", "amazonaws.com")


def main(argv: list[str]) -> int:
    """Check the env file named first against the conf named second; 1 on a refusal."""
    env_path, conf_path = argv[1], argv[2]
    no_secrets = "--no-secrets" in argv[3:]
    if not os.path.exists(env_path):
        print(f"fail envcheck: {env_path} does not exist (fill rehearsal.env.example)")
        return 1

    env, problems = read_pairs(env_path)
    conf = read_pairs(conf_path)[0] if os.path.exists(conf_path) else {}
    if os.stat(env_path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        problems.append(f"{env_path} must be readable by root only (chmod 600)")
    problems += check(env, conf, no_secrets)
    for problem in problems:
        print(f"fail envcheck: {problem}")
    if problems:
        return 1

    print(f"ok envcheck: {summary(env, conf, no_secrets)}")
    return 0


def read_pairs(path: str) -> tuple[dict[str, str], list[str]]:
    """The KEY=VALUE lines of a docker env file, and what docker would read wrong."""
    pairs: dict[str, str] = {}
    problems: list[str] = []
    with open(path, encoding="utf-8") as handle:
        for number, raw in enumerate(handle, 1):
            line = raw.rstrip("\n")
            if line.strip() and not line.lstrip().startswith("#"):
                problems += line_problems(number, line, pairs)
    return pairs, problems


def line_problems(number: int, line: str, pairs: dict[str, str]) -> list[str]:
    """What docker would read differently from what one line means; keeps its pair."""
    if line.startswith("export ") or "=" not in line:
        return [f"line {number}: not a KEY=VALUE line docker reads"]

    key, value = line.split("=", 1)
    problems = []
    if key in pairs:
        problems.append(f"line {number}: {key} is set twice")
    if value != value.strip():
        problems.append(f"line {number}: {key} has spaces around its value")
    if value[:1] and value[:1] in "\"'":
        problems.append(f"line {number}: {key} is quoted; docker keeps the quotes")
    if " #" in value:
        problems.append(f"line {number}: {key} carries a comment; docker keeps it")
    pairs[key] = value
    return problems


def check(env: dict[str, str], conf: dict[str, str], no_secrets: bool) -> list[str]:
    """Every reason the env file could reach production or start the wrong bot."""
    required = NO_SECRETS if no_secrets else REQUIRED
    problems = [f"{key} is missing or empty" for key in required if not env.get(key)]
    problems += key_problems(env, no_secrets)
    problems += value_problems(env)
    if no_secrets:
        return problems

    return problems + token_problems(env, conf)


def key_problems(env: dict[str, str], no_secrets: bool) -> list[str]:
    """A key that reaches production, one the bot never reads, or a secret where none
    belongs."""
    allowed = NO_SECRETS if no_secrets else (*REQUIRED, *OPTIONAL)
    problems = []
    for key in env:
        if key.startswith("AWS_") or "PROD" in key:
            problems.append(
                f"{key} must not be in the rehearsal: it reaches production"
            )
        elif key not in allowed:
            problems.append(f"{key} has no place in this env file")
    return problems


def value_problems(env: dict[str, str]) -> list[str]:
    """A value that would read SSM, ping production or leave the VM's databases."""
    problems = []
    if env.get("APPLICATION_ENVIRONMENT") != "dev":
        problems.append("APPLICATION_ENVIRONMENT must be dev (prod reads SSM)")
    if env.get("RUN_LOCAL_WEBHOOK_API", "").lower() != "true":
        problems.append("RUN_LOCAL_WEBHOOK_API must be true, as in production")
    if env.get("HEARTBEAT_URL"):
        problems.append(
            "HEARTBEAT_URL must be empty: it would ping production's monitor"
        )
    if env.get("R2_BUCKET") == "keiko-prod":
        problems.append("R2_BUCKET must not be keiko-prod")
    if not points_at(env.get("MONGO_URL", ""), "mongodb", "rehearsal-mongo"):
        problems.append(
            "MONGO_URL must be mongodb://rehearsal-mongo:27017/?replicaSet=rs0"
        )
    if not points_at(env.get("REDIS_URL", ""), "redis", "rehearsal-redis"):
        problems.append("REDIS_URL must be redis://rehearsal-redis:6379/0")
    return problems + [
        f"{key} names a production host"
        for key, value in env.items()
        if any(host in value for host in PRODUCTION_HOSTS)
    ]


def points_at(url: str, scheme: str, host: str) -> bool:
    """Whether a URL has the scheme and the host of a VM database."""
    parsed = urlparse(url)
    return parsed.scheme == scheme and parsed.hostname == host


def token_problems(env: dict[str, str], conf: dict[str, str]) -> list[str]:
    """A token that is production Keiko's, or another app's than APPLICATION_ID."""
    bot_id = bot_id_of(env.get("DISCORD_BOT_TOKEN", ""))
    production_id = conf.get("PROD_BOT_ID", "")
    if not production_id.isdigit():
        return ["PROD_BOT_ID (rehearsal.conf) must hold production Keiko's id"]

    if bot_id is None:
        return ["DISCORD_BOT_TOKEN is not a bot token"]

    if bot_id == production_id:
        return ["DISCORD_BOT_TOKEN is production Keiko's token"]

    if bot_id != env.get("APPLICATION_ID"):
        return ["DISCORD_BOT_TOKEN belongs to an app other than APPLICATION_ID"]

    return []


def bot_id_of(token: str) -> str | None:
    """The bot user id a Discord bot token starts with, read without calling Discord."""
    head = token.split(".", 1)[0]
    try:
        decoded = base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None

    return decoded if decoded.isdigit() else None


def summary(env: dict[str, str], conf: dict[str, str], no_secrets: bool) -> str:
    """What the passing file holds, in names only."""
    filled = sum(1 for value in env.values() if value)
    if no_secrets:
        return f"{filled} keys filled, the VM's Mongo and Redis only, no secret"

    empty = ", ".join(sorted(key for key, value in env.items() if not value)) or "none"
    bot_id = bot_id_of(env["DISCORD_BOT_TOKEN"])
    return (
        f"{filled} keys filled, bot id {bot_id} is not production's "
        f"{conf['PROD_BOT_ID']}; empty: {empty}"
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv))
