"""Fixtures for the behavioral suite.

Builds on top of tests/conftest.py (real i18n, early-patched Mongo/Redis,
autouse dependency injection). Adds: repo-root CWD guard (the form YAML
loader resolves relative to CWD), a FormScenario factory, a two-locale
parametrized fixture, the golden transcript recorder/checker and its stories
writer (`--stories DIR`), and the admin log channels as the real handlers fill
them.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.behavioral.flows.birthdays import birthday_command_on  # noqa: F401
from tests.behavioral.harness import golden as golden_module
from tests.behavioral.harness.driver import FormScenario
from tests.behavioral.harness.stories import write_stories
from tests.helpers.logs import discord_logs  # noqa: F401
from tests.helpers.slash_tree import synced_tree
from tests.mocks.discord import create_guild, create_member

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOLDEN_ROOT = Path(__file__).resolve().parent / "golden"


def pytest_addoption(parser):
    parser.addoption(
        "--update-golden",
        action="store_true",
        default=False,
        help="rewrite the golden transcripts from the engine under test",
    )
    parser.addoption(
        "--stories",
        default=None,
        metavar="DIR",
        help="write every golden path's drawn states to DIR as JSON stories",
    )
    parser.addoption(
        "--every-locale",
        action="store_true",
        default=False,
        help="run every golden path in both locales, write its modals as states and "
        "check no book: the stories of the design site",
    )


@pytest.fixture(autouse=True)
def _repo_root_cwd(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)


@pytest.fixture(autouse=True)
def _fresh_runtime():
    """Every test starts with no open form session, like a freshly started bot."""
    from app.forms.discord.callbacks import RUNTIME

    RUNTIME.reset()
    yield
    RUNTIME.reset()


@pytest.fixture
async def app_command_tree():
    """Keiko's app command tree as the bot syncs it, built once per run: what the
    harness's client holds as `tree`."""
    return (await synced_tree()).tree


@pytest.fixture
def scenario_factory(deps, app_command_tree):
    """Build FormScenario instances bound to a fresh mock guild + Mongo, whose client
    holds Keiko's app command tree."""

    def factory(locale: str = "pt-br", guild=None, user=None) -> FormScenario:
        guild = guild or create_guild()
        user = user or create_member(guild, id=555, name="Tester")
        return FormScenario(
            guild=guild,
            user=user,
            locale=locale,
            mongo=deps.mongo_client,
            tree=app_command_tree,
        )

    return factory


@pytest.fixture(params=["pt-br", "en-us"])
def each_locale(request):
    return request.param


class GoldenCheck:
    """Record a flow into its form's book `tests/behavioral/golden/<form>.yml`
    (`--update-golden`), or assert the scenario reproduces it; with `--stories DIR`,
    write the flow's drawn states to DIR first, and with `--every-locale` only
    write them."""

    def __init__(
        self,
        update: bool,
        books: golden_module.BookRecorder,
        stories: Path | None = None,
        every_locale: bool = False,
    ):
        self.update = update
        self.books = books
        self.stories = stories
        self.every_locale = every_locale

    @staticmethod
    def book_path(form: str) -> Path:
        return GOLDEN_ROOT / f"{form}.yml"

    def check_book(
        self,
        scenario: FormScenario,
        trace,
        book,
        name: str,
        locale: str,
        expected_flows,
    ) -> Path:
        path = self.book_path(book.form)
        flow_id = f"{name}.{locale}"
        if self.stories is not None:
            write_stories(
                self.stories,
                scenario,
                path,
                book.form,
                name,
                locale,
                trace,
                modals=self.every_locale,
            )
        if self.every_locale:
            return path

        if self.update:
            records = golden_module.keyed_records(scenario, trace)
            self.books.add(
                book.form, flow_id, locale, records, expected_flows, book.rendered
            )
        else:
            golden_module.assert_book(scenario, trace, path, flow_id, locale)
        return path


@pytest.fixture(scope="session")
def golden_books(request):
    """The flows an `--update-golden` run recorded, each book written at the end."""
    books = golden_module.BookRecorder()
    yield books
    if request.config.getoption("--update-golden", default=False):
        skipped = books.write(GOLDEN_ROOT)
        if skipped:
            raise RuntimeError(
                f"golden books not written for {skipped}: record every flow of a "
                "form in one run (`pytest tests/behavioral/golden --update-golden`)"
            )


@pytest.fixture
def golden(request, golden_books) -> GoldenCheck:
    stories = request.config.getoption("--stories", default=None)
    return GoldenCheck(
        update=request.config.getoption("--update-golden", default=False),
        books=golden_books,
        stories=Path(stories) if stories else None,
        every_locale=request.config.getoption("--every-locale", default=False),
    )


class _Sent:
    """What `channel.send` hands back: an awaitable the handler may close unawaited."""

    def __await__(self):
        yield
        return None

    def close(self):
        return None


class LogChannel:
    """One admin log channel, recording each embed the moment it is posted."""

    def __init__(self):
        self.embeds = []

    def send(self, embed=None, **kwargs):
        self.embeds.append(embed)
        return _Sent()


@pytest.fixture
def log_channels(monkeypatch):
    """The handler pair `LoggerHooks.start` installs, posting into fake channels.

    Each admin channel is its own `LogChannel`, so a test says where a message
    went and not only that one was sent; `traces` holds every trace that closed,
    posted or not.
    """
    from app import logger as logger_module
    from app.core import journey as journey_service
    from app.core import trace as trace_service

    channels = {channel_id: LogChannel() for channel_id in (1, 2, 3, 4)}
    bot = SimpleNamespace(
        loop=None,
        config=SimpleNamespace(
            ADMIN_LOGS_CHANNEL_ID=1,
            ADMIN_LOGS_ERROR_CHANNEL_ID=2,
            ADMIN_LOGS_COMMAND_CALL_ID=3,
            ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID=4,
        ),
        get_channel=channels.get,
    )
    closed = []
    monkeypatch.setattr(trace_service, "_sinks", [])
    monkeypatch.setattr(journey_service, "_PUBLISHER", journey_service._PUBLISHER)
    monkeypatch.setattr(
        journey_service, "_RECOVERY_LISTENER", journey_service._RECOVERY_LISTENER
    )
    trace_service.register_sink(closed.append)
    folding = logger_module.TraceFoldingHandler()
    logger_module.logger.addHandler(folding)
    handler = logger_module.DiscordLogsHandler(bot)

    yield SimpleNamespace(
        logs=channels[1],
        errors=channels[2],
        calls=channels[3],
        actions=channels[4],
        traces=closed,
    )

    logger_module.logger.removeHandler(handler)
    logger_module.logger.removeHandler(folding)


@pytest.fixture
def outside_dev(deps):
    """The subscription hooks run only outside dev."""
    deps.bot.config.is_dev = lambda: False


@pytest.fixture
def stories():
    """Every journey publication: whose, how it reads, and how it ended."""
    from app.core import journey

    published = []
    journey.clear()
    journey.set_publisher(
        lambda story: published.append(
            (
                story.guild_id,
                story.name,
                story.result,
                tuple(line["message"] for line in story.lines),
            )
        )
    )
    journey.install()
    yield published
    journey.clear()
    journey.set_publisher(None)
