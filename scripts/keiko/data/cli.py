"""`python -m scripts.keiko data <question>`, `make data ARGS="<question> ..."`: answer
how servers use Keiko from what it recorded.

The development database (`MONGO_URL`) is read by default. Production is read only
from `MONGO_URL_PROD`, a read-only user, and only with `--maintainer-ok`, which the
maintainer's yes to that one command gives; every query it sends is printed to stderr
before it runs. The answer is short lines for an agent, or `--json`, and its last line
names what was read: `Read: <collections>, <window>, <database>`.
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from typing import Any

from app.data import build
from scripts.keiko.birthdays.repair import REPO_ROOT, mongo_host
from scripts.keiko.data.questions import (
    KEPT,
    QUESTIONS,
    Ask,
    Block,
    Question,
    Reader,
    Refused,
)
from scripts.keiko.logs.cli import parse_since

URLS = {"dev": "MONGO_URL", "prod": "MONGO_URL_PROD"}
"""The environment variable each database is read from; production never falls back."""


def main(argv: Sequence[str], environ: Mapping[str, str] | None = None) -> int:
    """Answer the question `argv` names and print it; 2 when the tool refuses it."""
    args = build_parser().parse_args(list(argv))
    try:
        approve(args.db, args.maintainer_ok)
        ask = ask_of(args)
        url = mongo_url(args.db, environment(environ))
        offline()
        blocks, reader = asyncio.run(
            answer(QUESTIONS[args.question], ask, url, shown=args.db == "prod")
        )
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    database = f"{args.db} ({mongo_host(url)})"
    print(render(args.question, blocks, read_line(reader, ask, database), args.json))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """One subcommand per question, each with the window, the count, the database and
    `--json`, and the options the question reads."""
    parser = argparse.ArgumentParser(prog="python -m scripts.keiko data")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db", choices=tuple(URLS), default="dev", help="dev (default) or prod"
    )
    common.add_argument(
        "--maintainer-ok",
        action="store_true",
        help="the maintainer said yes to this production read",
    )
    common.add_argument("--since", help="24h, 7d, or an ISO date; all by default")
    common.add_argument("--top", type=int, default=10, help="rows, 10 by default")
    common.add_argument("--json", action="store_true")

    questions = parser.add_subparsers(dest="question", required=True)
    for question in QUESTIONS.values():
        _add_question(questions, question, common)
    return parser


def _add_question(
    questions: Any, question: Question, common: argparse.ArgumentParser
) -> None:
    child = questions.add_parser(question.name, help=question.asks, parents=[common])
    for option in question.options:
        if option.switch:
            child.add_argument(option.flag, action="store_true", help=option.help)
        else:
            child.add_argument(option.flag, default=option.default, help=option.help)


def approve(database: str, approved: bool) -> None:
    """Refuse production without the maintainer's OK, before anything is read."""
    if database == "prod" and not approved:
        raise Refused(
            "production is read only after the maintainer's OK: ask him with the "
            "exact command, then run it again with --maintainer-ok"
        )


def mongo_url(database: str, environ: Mapping[str, str]) -> str:
    """The URL of `database`: `MONGO_URL` for dev, for prod only
    `MONGO_URL_PROD` and never a local one."""
    url = environ.get(URLS[database])
    if not url:
        raise Refused(f"set {URLS[database]} to read {database}")

    if database == "prod" and mongo_host(url).split(":")[0] in (
        "localhost",
        "127.0.0.1",
    ):
        raise Refused(f"--db prod resolved to {mongo_host(url)}")
    return url


def environment(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    """`environ`, or the process's environment with the repository's `.env` under it."""
    if environ is not None:
        return environ

    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=False)
    return os.environ


def ask_of(args: argparse.Namespace) -> Ask:
    """How the question was asked, from its arguments."""
    options = vars(args)
    if args.top < 1:
        raise Refused("--top is how many rows: 1 or more")

    return Ask(
        since=since_of(args.since),
        top=args.top,
        kind=options.get("kind"),
        within_days=days_of(options.get("within") or "7d"),
        command=options.get("command"),
        feature=options.get("feature"),
        tried=bool(options.get("tried")),
    )


def since_of(text: str | None) -> datetime | None:
    """The moment `--since` names, read as the log reader reads it, in UTC."""
    if not text:
        return None

    try:
        moment = datetime.fromisoformat(parse_since(text) or "")
    except ValueError:
        raise Refused(f"--since {text!r}: 24h, 7d, or an ISO date") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def days_of(text: str) -> int:
    """The days `--within` names, `7d` or `7`."""
    days = text.removesuffix("d")
    if not days.isdigit() or int(days) < 1:
        raise Refused(f"--within {text!r}: a number of days, 7d")
    return int(days)


def offline() -> None:
    """Give `app` what the bot sets at start, a Redis it never reaches and a bot whose
    settings are all empty, so the registry imports every command without them."""
    import app

    if "redis_client" not in vars(app):
        app.redis_client = None
    if isinstance(vars(app).get("bot"), ModuleType):
        app.bot = SimpleNamespace(config=OfflineSettings())


class OfflineSettings:
    """A bot's settings with every value empty, the operator's server 0."""

    ADMIN_GUILD_ID = 0

    def __getattr__(self, name: str) -> None:
        return None


async def answer(
    question: Question, ask: Ask, url: str, shown: bool = False
) -> tuple[list[Block], Reader]:
    """The answer of `question` from the database at `url`, each query printed to
    stderr first when `shown`, and the reader that knows what was read."""
    store = build(connect(url))
    try:
        reader = await Reader.over(store, _to_stderr if shown else None)
        return await question.answer(reader, ask), reader
    finally:
        await store.close()


def connect(url: str) -> Any:
    """A client of the database at `url`, its moments in UTC, Atlas's certificates
    trusted."""
    from pymongo import AsyncMongoClient

    options: dict[str, Any] = {"tz_aware": True, "serverSelectionTimeoutMS": 10_000}
    if url.startswith("mongodb+srv://"):
        import certifi

        options["tlsCAFile"] = certifi.where()
    return AsyncMongoClient(url, **options)


def _to_stderr(text: str) -> None:
    print(f"Query {text}", file=sys.stderr)


def read_line(reader: Reader, ask: Ask, database: str) -> str:
    """The answer's last line: the collections read, the window and the database."""
    read = ", ".join(
        f"{name} ({KEPT[name]})" if name in KEPT else name for name in reader.read
    )
    window = f"since {ask.since:%Y-%m-%d %H:%M} UTC" if ask.since else "all recorded"
    return f"Read: {read}, {window}, {database}"


def render(name: str, blocks: list[Block], read: str, as_json: bool) -> str:
    """The answer as lines for an agent, or as JSON."""
    if as_json:
        answered = {
            "question": name,
            "blocks": [{"title": block.title, "rows": block.rows} for block in blocks],
            "read": read,
        }
        return json.dumps(answered, default=str, indent=2)

    lines = []
    for block in blocks:
        lines.append(f"{block.title}:")
        lines.extend(f"  {block.line(row)}" for row in block.rows)
        if not block.rows:
            lines.append("  none")
    return "\n".join([*lines, read])
