"""Every call Keiko makes to something it does not run is bounded in time and timed.

17 of the 24 `requests` calls waited for an answer for as long as the server kept the
socket open, and the Mongo clients waited 30 seconds to find a server and forever for
a read. A call that never returns holds its thread, or the whole bot when it runs on
the loop. Guaranteed: every HTTP call goes through `app/integrations/__init__.py`,
waits at most the default connect and read timeouts unless it gives its own, and is
counted in `keiko_dependency_latency_seconds` under one of the dependencies Keiko
names, whether it answered or raised; the Mongo clients give up on a server they
cannot find and on a read that hangs; Mongo, Redis, Discord and the translation's
language detection are timed under their own names. The metric's only label is the
dependency, from a closed list, never an id.
"""

import ast
import asyncio
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import detectlanguage
import discord
import pytest
import redis
import redis.client
import requests
from prometheus_client import REGISTRY
from pymongo import AsyncMongoClient
from pymongo.errors import ServerSelectionTimeoutError

import app as app_module
from app import integrations
from app.bot import DiscordBot, discord_latency
from app.constants import DBConfigs, Dependencies
from app.core import metrics
from app.integrations import loki, r2
from app.integrations.kick import KickClient
from app.integrations.notion import NotionIntegration
from app.integrations.reminders.client import ReminderWebhook
from app.integrations.rooms.client import RoomsClient
from app.integrations.twitch.client import TwitchClient
from app.integrations.youtube.client import YoutubeClient
from app.migrations import runner
from tests.mocks.database import FakeAsyncMongoClient, MockMongoClient
from tests.mocks.r2 import FakeS3

pytestmark = [pytest.mark.unit, pytest.mark.shared_contract("outside_calls")]

REAL_REQUIRE_RECORDED = runner.require_recorded

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
OWN_REQUESTS = {
    "app/integrations/__init__.py": "the shared client itself",
    "app/core/monitoring.py": (
        "the ping to the uptime monitor: not a dependency a feature waits on, its URL "
        "carries the monitor's token, and it keeps HEARTBEAT_TIMEOUT_SECONDS"
    ),
    "app/core/images.py": (
        "a picture streamed with its own bounds on time, size and pixels "
        "(DBConfigs.IMAGE_*), which the shared client does not do"
    ),
}
DEFAULT_TIMEOUT = (
    Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS,
    Dependencies.HTTP_READ_TIMEOUT_SECONDS,
)
REQUEST_FUNCTIONS = {
    "get",
    "post",
    "put",
    "delete",
    "patch",
    "head",
    "options",
    "request",
}
TOKEN_PATHS = ("/oauth2/token", "/oauth/token")


def calls(dependency):
    return (
        REGISTRY.get_sample_value(
            "keiko_dependency_latency_seconds_count", {"dependency": dependency}
        )
        or 0.0
    )


class Answer:
    def __init__(self, body, status=200):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.text = str(body)
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def web(monkeypatch):
    """`requests` answering from memory, every request recorded with its options."""
    sent = []

    def answer(method):
        def send(url, **options):
            sent.append(SimpleNamespace(method=method, url=url, options=options))
            if url.endswith(TOKEN_PATHS):
                return Answer({"access_token": "token", "expires_in": 3600})
            return Answer({"items": [], "data": [], "id": 1}, status=200)

        return send

    for method in ("get", "post", "put", "patch", "delete"):
        monkeypatch.setattr(requests, method, answer(method))
    return sent


@pytest.fixture
def config():
    return SimpleNamespace(
        WEBHOOK_URL="https://keiko.test/v1/webhooks",
        TWITCH_CLIENT_ID="client-id",
        TWITCH_SECRET="secret",
        TWITCH_HMAC_SECRET="hmac",
        KICK_CLIENT_ID="kick-client-id",
        KICK_CLIENT_SECRET="kick-secret",
        ROOMS_URL="https://tela.keiko.test",
        ROOMS_SECRET="rooms-secret",
        YOUTUBE_API_KEY="key",
        YOUTUBE_HUB_SECRET="hub-secret",
        REMINDER_APPLICATION_ID="1",
        REMINDER_API_KEY="api-key",
        REMINDER_AUTH_PASSWORD="password",
        NOTION_TOKEN="token",
        NOTION_DATABASE_ID="database",
        NOTION_ENABLED=True,
        MONGO_URL="mongodb://127.0.0.1:1",
        is_prod=lambda: False,
    )


def test_a_call_waits_at_most_the_default_timeouts(web):
    integrations.http_get("twitch", "https://api.twitch.tv/helix/users")

    assert web[0].options["timeout"] == DEFAULT_TIMEOUT


def test_a_call_that_names_its_own_timeout_keeps_it(web):
    integrations.http_post(
        "youtube", "https://pubsubhubbub.appspot.com/subscribe", timeout=3.0
    )

    assert web[0].options["timeout"] == 3.0


def test_every_call_is_timed_under_its_dependency_answered_or_not(web, monkeypatch):
    before = calls("notion")
    integrations.http_post("notion", "https://api.notion.com/v1/pages")

    def unreachable(url, **options):
        raise requests.ConnectTimeout("api.notion.com did not answer")

    monkeypatch.setattr(requests, "post", unreachable)
    with pytest.raises(requests.ConnectTimeout):
        integrations.http_post("notion", "https://api.notion.com/v1/pages")

    assert calls("notion") == before + 2


def test_a_dependency_keiko_does_not_name_is_refused_before_anything_is_sent(web):
    with pytest.raises(ValueError):
        integrations.http_get("google", "https://www.google.com")

    assert web == []


@pytest.mark.parametrize(
    "dependency, call",
    [
        ("twitch", lambda bot: TwitchClient(bot).get_stream_info("gaules")),
        ("youtube", lambda bot: YoutubeClient(bot).get_video_info("video-1")),
        ("reminders", lambda bot: ReminderWebhook(bot).get_reminders()),
        (
            "notion",
            lambda bot: NotionIntegration(bot.config).create_report(
                "t", "d", "c", "1", None
            ),
        ),
        (
            "notion",
            lambda bot: NotionIntegration(bot.config).update_status(
                "0" * 32, "Resolvido"
            ),
        ),
        ("kick", lambda bot: KickClient(bot).channels(["xqcow"])),
        ("rooms", lambda bot: asyncio.run(RoomsClient(bot).get("k7fq2m6xwd3p"))),
    ],
    ids=["twitch", "youtube", "reminders", "notion", "notion-status", "kick", "rooms"],
)
def test_every_integration_sends_through_the_shared_client(
    web, config, dependency, call
):
    before = calls(dependency)

    call(SimpleNamespace(config=config))

    assert web, "the integration reached the web"
    assert all(request.options.get("timeout") for request in web), (
        "every request is bounded"
    )
    assert calls(dependency) == before + len(web)


def test_a_push_to_loki_goes_through_the_shared_client_timed_as_loki(web):
    """Each push is one bounded, timed request, its credentials in the Basic auth and
    never in the address."""
    before = calls("loki")
    stack = loki.Settings(
        "https://logs-prod-000.grafana.example", "123456", "glc-secret"
    )
    entry = loki.Entry(
        labels={"app": "keiko"}, ts=datetime.now(timezone.utc), line="{}"
    )

    assert loki.push(stack, [entry]) == 200

    assert calls("loki") == before + 1
    assert web[0].options["timeout"] == DEFAULT_TIMEOUT
    assert web[0].options["auth"] == ("123456", "glc-secret")
    assert "glc-secret" not in web[0].url


R2_SETTINGS = r2.Settings(
    "https://account.r2.example", "keiko-test", "key-id", "secret-key"
)


def test_every_call_to_r2_is_timed_as_r2(monkeypatch):
    FakeS3.install(monkeypatch)
    bucket = r2.ObjectStore(R2_SETTINGS)
    before = calls("r2")

    bucket.put_bytes("backups/a.zip.age", b"sealed", {})
    bucket.head("backups/a.zip.age")
    bucket.list_keys("backups/")
    bucket.get("backups/a.zip.age")
    bucket.presigned_get("backups/a.zip.age")

    assert calls("r2") == before + 5


def test_the_r2_client_is_its_own_and_bounded_in_time():
    client = r2.s3_client(R2_SETTINGS)

    assert client.meta.endpoint_url == "https://account.r2.example"
    assert client.meta.region_name == "auto"
    assert (
        client.meta.config.connect_timeout == Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS
    )
    assert client.meta.config.read_timeout == Dependencies.HTTP_READ_TIMEOUT_SECONDS


def test_nothing_calls_requests_but_the_shared_client_and_its_named_exceptions():
    callers = set()
    for folder, _subfolders, filenames in os.walk(APP):
        for filename in filenames:
            if not filename.endswith(".py") or filename.endswith("_test.py"):
                continue
            path = os.path.join(folder, filename)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            if any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "requests"
                and node.func.attr in REQUEST_FUNCTIONS
                for node in ast.walk(tree)
            ):
                callers.add(os.path.relpath(path, ROOT))

    assert callers == set(OWN_REQUESTS)


def test_the_language_detection_is_bounded_and_timed(monkeypatch):
    from app.integrations.google_translate import GoogleTranslate

    monkeypatch.setattr(detectlanguage, "simple_detect", lambda content: "pt")
    before = calls("translate")

    assert GoogleTranslate.detect("olá") == "pt"
    assert calls("translate") == before + 1
    assert (
        detectlanguage.configuration.timeout
        == Dependencies.LANGUAGE_DETECTION_TIMEOUT_SECONDS
    )


def test_a_translation_google_does_not_answer_is_no_translation_and_names_no_text(
    monkeypatch, caplog
):
    """The URL carries the member's message, and `requests` names it in its errors."""
    from app.integrations.google_translate import GoogleTranslate

    def unreachable(url, **options):
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")

    monkeypatch.setattr(requests, "get", unreachable)

    with caplog.at_level("INFO"):
        translated = GoogleTranslate.google_translate("my secret plans", "en")

    assert translated is None
    assert "secret" not in caplog.text
    assert "ConnectionError" in caplog.text


def test_the_mongo_client_gives_up_on_a_server_and_on_a_read_and_times_commands(config):
    client = app_module.connect_mongo(AsyncMongoClient, config, connect=False)
    options = client.options
    listeners = options.event_listeners

    assert (
        options.server_selection_timeout
        == DBConfigs.MONGO_SERVER_SELECTION_TIMEOUT_SECONDS
    )
    assert (
        options.pool_options.connect_timeout == DBConfigs.MONGO_CONNECT_TIMEOUT_SECONDS
    )
    assert options.pool_options.socket_timeout == DBConfigs.MONGO_SOCKET_TIMEOUT_SECONDS
    assert [type(listener) for listener in listeners] == [app_module.MongoLatency]


def test_a_mongo_command_is_timed_whether_it_succeeded_or_failed():
    timer = app_module.MongoLatency()
    before = calls("mongo")

    timer.succeeded(SimpleNamespace(duration_micros=2500))
    timer.failed(SimpleNamespace(duration_micros=20_000_000))

    assert calls("mongo") == before + 2


def test_a_redis_command_is_timed(monkeypatch):
    monkeypatch.setattr(
        redis.Redis, "execute_command", lambda self, *args, **options: True
    )
    client = app_module.connect_redis("redis://127.0.0.1:1/0")
    before = calls("redis")

    assert client.ping() is True
    assert calls("redis") == before + 1


def test_a_redis_pipeline_is_timed_once_per_round_trip(monkeypatch):
    monkeypatch.setattr(
        redis.client.Pipeline, "execute", lambda self, raise_on_error=True: [1, True]
    )
    client = app_module.connect_redis("redis://127.0.0.1:1/0")
    before = calls("redis")

    pipeline = client.pipeline()
    pipeline.incrby("guild:1:block_links:total", 1)
    pipeline.expire("guild:1:block_links:total", 60)

    assert pipeline.execute() == [1, True]
    assert calls("redis") == before + 1


@pytest.fixture
def boot(monkeypatch):
    """`create_app` with every client faked, and the process's globals put back after."""
    import app.data as data_module

    for name in ("redis_client", "bot"):
        monkeypatch.setattr(
            app_module, name, getattr(app_module, name, None), raising=False
        )
    monkeypatch.setattr(app_module, "_CONFIG", None)
    monkeypatch.setattr(data_module, "_INSTALLED", data_module._INSTALLED)
    monkeypatch.setattr(
        app_module, "connect_redis", lambda url: SimpleNamespace(ping=lambda: True)
    )
    monkeypatch.setattr(app_module, "DiscordBot", lambda config: "the bot")
    monkeypatch.setattr("app.migrations.runner.require_recorded", lambda recorded: None)
    monkeypatch.setattr("app.core.analytics.configure", lambda config: None)

    def start(answers):
        """Boot against a Mongo that answers each ping with the next of `answers`."""
        pings = []

        async def ping(command):
            pings.append(command)
            answer = answers[min(len(pings), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(app_module, "AsyncMongoClient", PingingClient.factory(ping))

        async def loaded(store):
            start.loaded.append(True)

        config = SimpleNamespace(
            MONGO_URL="mongodb://mongo:27017",
            REDIS_URL="redis://redis:6379/0",
            is_prod=lambda: False,
            load_db_configs=loaded,
        )
        return app_module.create_app(config), pings

    start.loaded = []
    return start


class PingingClient(FakeAsyncMongoClient):
    """The async client over an empty store, its `guild` database answering pings."""

    def __init__(self, ping):
        super().__init__(MockMongoClient())
        self._ping = ping

    @classmethod
    def factory(cls, ping):
        return lambda *args, **options: cls(ping)

    def __getitem__(self, name):
        database = super().__getitem__(name)
        if name == "guild":
            database.command = self._ping
        return database


def test_the_boot_waits_for_a_mongo_that_answers_a_moment_later(boot):
    """A deploy that starts while Mongo elects a primary used to wait 30 s, not fail at 5."""
    not_yet = ServerSelectionTimeoutError("no server is up yet")

    bot, pings = boot([not_yet, not_yet, {"ok": 1.0}])

    assert bot == "the bot"
    assert len(pings) == 3


def test_the_boot_stops_before_the_configs_when_a_migration_is_pending(
    boot, monkeypatch, caplog
):
    """A deploy that skipped the migrations must not start on a database it predates."""
    monkeypatch.setattr(runner, "require_recorded", REAL_REQUIRE_RECORDED)

    with pytest.raises(runner.MigrationsPending, match="make migrate"):
        boot([{"ok": 1.0}])

    assert "schema/0001_baseline" in caplog.text
    assert "data/0001_bot_defaults" in caplog.text
    assert boot.loaded == [], "the configs are read only from a migrated database"


def test_the_boot_gives_up_on_a_mongo_that_never_answers(boot, monkeypatch):
    monkeypatch.setattr(DBConfigs, "MONGO_BOOT_WAIT_SECONDS", 0.0)

    with pytest.raises(ServerSelectionTimeoutError):
        boot([ServerSelectionTimeoutError("no server at all")])


async def test_a_discord_request_is_timed_answered_or_not():
    trace = discord_latency()
    trace.freeze()
    before = calls("discord")

    for ending in (trace.on_request_end, trace.on_request_exception):
        request = trace.trace_config_ctx()
        await trace.on_request_start.send(None, request, None)
        await ending.send(None, request, None)

    assert calls("discord") == before + 2


async def test_a_discord_request_is_counted_for_the_interaction_that_sent_it():
    from yarl import URL

    from app.core import metrics

    trace = discord_latency()
    trace.freeze()
    sent = SimpleNamespace(
        method="POST", url=URL("https://discord.com/api/v10/interactions/1/t/callback")
    )

    with metrics.counting_discord_requests() as counted:
        await trace.on_request_start.send(None, trace.trace_config_ctx(), sent)

    assert counted == {"callback": 1}


def test_the_bot_hands_discord_py_the_request_timer(config):
    bot = DiscordBot(
        SimpleNamespace(
            **vars(config),
            PREFIX="ke!",
            APPLICATION_ID=1,
            OWNER_ID=2,
            STATUS=discord.Status.online,
            ACTIVITY=discord.ActivityType.playing,
            DESCRIPTION="Keiko",
        )
    )

    assert bot.http.http_trace is not None
    assert bot.http.http_trace.on_request_start and bot.http.http_trace.on_request_end


def test_the_latency_label_is_the_dependency_from_a_closed_list():
    assert metrics.DEPENDENCY_LATENCY._labelnames == ("dependency",)
    assert set(Dependencies.NAMES) >= {
        "mongo",
        "redis",
        "discord",
        "twitch",
        "youtube",
        "reminders",
        "notion",
        "translate",
        "kick",
        "loki",
        "r2",
    }
    with pytest.raises(ValueError):
        metrics.record_dependency_latency("guild:1234", 0.1)


TWITCH_SECRET = "twitch-client-secret-0042"


KICK_SECRET = "kick-client-secret-0042"


YOUTUBE_KEY = "AIza-youtube-key-0042"


HUB_SECRET = "youtube-hub-secret-0042"


REMINDERS_KEY = "reminders-api-key-0042"


REMINDERS_PASSWORD = "reminders-password-0042"


NOTION_TOKEN = "notion-token-0042"


SECRETS = (
    TWITCH_SECRET,
    KICK_SECRET,
    YOUTUBE_KEY,
    HUB_SECRET,
    REMINDERS_KEY,
    REMINDERS_PASSWORD,
    NOTION_TOKEN,
)


class Web:
    """Every request an integration sends, answered from the URL it asks for."""

    def __init__(self):
        self.sent = []

    def answer(self, method, url, **options):
        self.sent.append(SimpleNamespace(method=method, url=url, options=options))
        if url.endswith(TOKEN_PATHS):
            return Answer({"access_token": "token", "expires_in": 3600})

        if "api.kick.com" in url:
            return Answer({"data": [{"subscription_id": "kick-sub-1"}]})

        if "googleapis" in url:
            return Answer({"items": [{"id": "UC-channel", "snippet": {}}]})

        if "notion" in url:
            return Answer({"url": "https://notion.so/ticket"})

        if "reminders-api" in url:
            return Answer({"id": 7001})
        return Answer({"data": []}, status=202)

    def requested_urls(self):
        """Each URL as `requests` builds it, query parameters included."""
        built = []
        for request in self.sent:
            prepared = requests.Request(
                request.method, request.url, params=request.options.get("params")
            ).prepare()
            built.append(prepared.url)
        return built


@pytest.fixture
def recording_web(monkeypatch):
    sent = Web()
    for method in ("get", "post", "put", "patch", "delete"):
        monkeypatch.setattr(
            requests,
            method,
            lambda url, _method=method.upper(), **options: sent.answer(
                _method, url, **options
            ),
        )
    return sent


@pytest.fixture
def secrets_config():
    return SimpleNamespace(
        WEBHOOK_URL="https://keiko.test/v1/webhooks",
        TWITCH_CLIENT_ID="twitch-client-id",
        TWITCH_SECRET=TWITCH_SECRET,
        TWITCH_HMAC_SECRET="twitch-hmac",
        KICK_CLIENT_ID="kick-client-id",
        KICK_CLIENT_SECRET=KICK_SECRET,
        YOUTUBE_API_KEY=YOUTUBE_KEY,
        YOUTUBE_HUB_SECRET=HUB_SECRET,
        REMINDER_APPLICATION_ID="1",
        REMINDER_API_KEY=REMINDERS_KEY,
        REMINDER_AUTH_PASSWORD=REMINDERS_PASSWORD,
        NOTION_TOKEN=NOTION_TOKEN,
        NOTION_DATABASE_ID="notion-database",
        NOTION_ENABLED=True,
    )


@pytest.mark.behavioral
@pytest.mark.regression
def test_the_twitch_secret_travels_in_the_body_of_the_token_request(
    recording_web, secrets_config
):
    """A secret Keiko holds never travels in the URL of a request it sends.

    Reported in the v1 review: the Twitch client asked for its token with the client
    secret in the query string (`/oauth2/token?client_id=...&client_secret=...`), and
    the YouTube Data API key travelled as `?key=...` on every lookup. A URL is what
    `requests` names in every exception it raises, what `urllib3` writes at DEBUG and
    what a proxy keeps in its access log, so either secret could reach the logs, the
    error channel or someone else's disk.

    Shared behaviour: every integration under `app/integrations/`, which now send
    through `app/integrations/__init__.py`. Exposed by: reading the clients.

    Guaranteed: the Twitch secret is sent in the body of the token request, the YouTube
    key in the `X-Goog-Api-Key` header, and no secret the configuration holds (the
    Twitch secret, the Kick client secret, the YouTube key and hub secret, the
    reminders-api key and password, the Notion token) appears in any URL an
    integration requests.
    """
    TwitchClient(SimpleNamespace(config=secrets_config)).authenticate()

    token_request = recording_web.sent[0]
    assert TWITCH_SECRET not in recording_web.requested_urls()[0]
    assert token_request.method == "POST"
    assert token_request.options["data"]["client_secret"] == TWITCH_SECRET


@pytest.mark.behavioral
@pytest.mark.regression
@pytest.mark.parametrize("status", [429, 503])
def test_a_twitch_error_answer_is_raised_never_read_as_no_such_user(
    web, config, monkeypatch, status
):
    """Broke as (PR #72 architecture review): Twitch's users lookup read the `data` of
    whatever Twitch answered, so an error answer, which carries none, came back as a
    login with no account, and a setup told the admin the streamer does not exist.

    Shared behaviour: `TwitchClient.get_user_info`, under the Twitch account lookup
    every command that looks a streamer up reads (`app/integrations/twitch/accounts.py`).
    Exposed by: stream_elements_commands and notifications_twitch.

    Guaranteed: an error answer raises, naming its status and never the token, and an
    answer without the user is still None.
    """
    twitch = TwitchClient(SimpleNamespace(config=config))
    monkeypatch.setattr(
        requests,
        "get",
        lambda url, **options: Answer(
            {"error": "Unavailable", "status": status}, status
        ),
    )

    with pytest.raises(requests.HTTPError) as raised:
        twitch.get_user_info("gaules")

    assert str(status) in str(raised.value) and "token" not in str(raised.value)

    monkeypatch.setattr(requests, "get", lambda url, **options: Answer({"data": []}))

    assert twitch.get_user_info("nobody") is None


@pytest.mark.behavioral
@pytest.mark.regression
def test_the_youtube_key_travels_in_a_header(recording_web, secrets_config):
    YoutubeClient(SimpleNamespace(config=secrets_config)).get_channel_info("UC-channel")

    lookup = recording_web.sent[0]
    assert YOUTUBE_KEY not in recording_web.requested_urls()[0]
    assert lookup.options["headers"]["X-Goog-Api-Key"] == YOUTUBE_KEY


@pytest.mark.behavioral
@pytest.mark.regression
def test_no_secret_reaches_a_url_any_integration_requests(
    recording_web, secrets_config
):
    bot = SimpleNamespace(config=secrets_config)
    twitch = TwitchClient(bot)
    youtube = YoutubeClient(bot)
    reminders = ReminderWebhook(bot)
    kick = KickClient(bot)

    twitch.get_user_info("gaules")
    twitch.subscribe_to_stream_online_event("123")
    twitch.unsubscribe_from_stream_event({"id": "sub-1"})
    youtube.get_channel_id_from_username("pewdiepie")
    youtube.get_video_info("video-1")
    youtube.subscribe_to_new_video_event("UC-channel")
    reminders.create_reminder({"title": "birthday_reminder", "date_tz": "2026-05-12"})
    reminders.update_reminder("7001", "2026-05-12", time_tz="08:00")
    reminders.delete_reminder("7001")
    NotionIntegration(secrets_config).create_report(
        "title", "description", "command", "1", None
    )
    NotionIntegration(secrets_config).update_status("0" * 32, "Resolvido")
    kick.channels(["xqcow"])
    kick.subscribe_live_status(676)
    kick.delete_subscription("kick-sub-1")

    urls = recording_web.requested_urls()
    assert len(urls) == 16, "each token request comes first, then every call above"
    leaked = [(secret, url) for url in urls for secret in SECRETS if secret in url]
    assert leaked == []


def test_the_youtube_preview_asks_for_the_channel_and_its_latest_upload_only(
    recording_web, secrets_config
):
    """yt-3: the preview shows the latest upload's picture for two quota units,
    the channel with its uploads playlist and that playlist's newest item, and
    never the hundred-unit search."""
    youtube = YoutubeClient(SimpleNamespace(config=secrets_config))

    youtube.get_channel_by_handle("pewdiepie")
    youtube.get_latest_upload("UU-channel")

    first, second = recording_web.requested_urls()
    assert "/channels?" in first and "part=snippet%2CcontentDetails" in first
    assert "forHandle=pewdiepie" in first
    assert "/playlistItems?" in second and "playlistId=UU-channel" in second
    assert "maxResults=1" in second
    assert not any("/search" in url for url in recording_web.requested_urls())
