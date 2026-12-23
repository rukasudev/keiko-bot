"""/tela's contract with the rooms service, checked offline.

Guaranteed: a personal link and a Discord sign-in are signed exactly as the shared
vectors say, and a request or report is signed as they say, a changed byte, another secret or a clock
more than five minutes away refused; the free and Premium plans send the limits the
shared vectors hold; a room id is 12 characters of [a-z2-7]; every
call to the service is one signed POST to its admin API through the shared client,
a room the service no longer holds answered as gone, a refusal or a silence as the
service unavailable, and nothing sent while it is not configured; the report route
refuses an unsigned or stale report and one that is not a report, asks again later
while the bot has no secret, ignores an unknown event, hands a signed report to the
command once, each change at its own moment, and again after the command failed;
the day's room time counts each room from its opening to its end, within the day."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import integrations
from app.commands import COMMANDS
from app.commands.screen_share import COMMAND
from app.commands.screen_share.service import room_plan, room_seconds
from app.constants import Commands
from app.core import dispatch
from app.core.commands import WebhookReply
from app.core.utils import ml
from app.integrations.rooms import RoomClaims, mint, mint_login, room_id, sign, signed
from app.integrations.rooms.client import RoomGone, RoomsClient, RoomsUnavailable
from tests.behavioral.flows.screen_share import SECRET, deliver, report

pytestmark = pytest.mark.unit

ROOMS = Path(__file__).resolve().parents[1] / "rooms"
VECTORS = ROOMS / "test" / "vectors"
NOW = datetime(2026, 12, 18, 15, tzinfo=timezone.utc)


def test_the_command_is_in_the_list():
    assert COMMAND in COMMANDS


@pytest.mark.parametrize(
    "vector", json.loads((VECTORS / "token.json").read_text())["tokens"]
)
def test_a_personal_link_is_signed_as_the_shared_vectors_say(vector):
    claims = vector["claims"]
    minted = RoomClaims(
        room=claims["room"],
        role=claims["role"],
        user_id=claims["sub"],
        name=claims["name"],
        issued_at=claims["iat"],
        expires_at=claims["exp"],
    )

    assert mint(SECRET, minted) == vector["token"]


@pytest.mark.parametrize(
    "vector", json.loads((VECTORS / "token.json").read_text())["logins"]
)
def test_a_discord_sign_in_is_signed_as_the_shared_vectors_say(vector):
    claims = vector["claims"]
    minted = RoomClaims(
        room=claims["room"],
        role="guest",
        user_id=claims["sub"],
        name=claims["name"],
        issued_at=claims["exp"] - 3600,
        expires_at=claims["exp"],
        avatar=claims["av"] or "",
    )

    assert mint_login(SECRET, minted) == vector["token"]


@pytest.mark.parametrize(
    "vector", json.loads((VECTORS / "signature.json").read_text())["signed"]
)
def test_a_signature_is_checked_as_the_shared_vectors_say(vector):
    body, stamp = vector["body"].encode(), vector["timestamp"]
    now = int(stamp)

    assert sign(SECRET, stamp, body) == vector["signature"]
    assert signed(SECRET, stamp, body, vector["signature"], now, 300)
    assert not signed(SECRET, stamp, body + b" ", vector["signature"], now, 300)
    assert not signed("another", stamp, body, vector["signature"], now, 300)
    assert not signed(SECRET, stamp, body, vector["signature"], now + 301, 300)


@pytest.mark.parametrize("premium", [False, True])
def test_a_plan_sends_the_limits_of_the_shared_vectors(premium):
    plan = room_plan(premium)
    limits = json.loads((VECTORS / "limits.json").read_text())[plan.name]

    assert {
        "viewers": plan.viewers,
        "quality": plan.quality,
        "hours": plan.hours,
    } == limits


def test_a_room_id_is_twelve_characters_of_the_contracts_alphabet():
    drawn = {room_id() for _draw in range(200)}

    assert len(drawn) == 200
    assert all(
        len(room) == 12 and set(room) <= set("abcdefghijklmnopqrstuvwxyz234567")
        for room in drawn
    )


class Answer:
    def __init__(self, status: int, body: dict | None = None):
        self.status_code = status
        self.text = json.dumps(body or {})
        self._body = body or {}

    def json(self):
        return self._body


class Service:
    """The rooms service's admin API as the shared client reaches it."""

    def __init__(self, *answers: Answer):
        self.answers = list(answers)
        self.sent: list[SimpleNamespace] = []

    def post(self, url, **options):
        self.sent.append(SimpleNamespace(url=url, **options))
        return self.answers.pop(0) if self.answers else Answer(200, {})


def client(url: str = "https://tela.test", secret: str = SECRET) -> RoomsClient:
    return RoomsClient(
        SimpleNamespace(config=SimpleNamespace(ROOMS_URL=url, ROOMS_SECRET=secret))
    )


async def test_every_call_is_one_signed_post_to_the_admin_api(monkeypatch):
    service = Service(Answer(201), Answer(200, {"owner_id": "1"}), Answer(200))
    monkeypatch.setattr(integrations, "requests", service)

    await client().create("k7fq2m6xwd3p", {"g": "1"})
    held = await client().get("k7fq2m6xwd3p")
    await client().end("k7fq2m6xwd3p", "replaced")

    assert held == {"owner_id": "1"}
    assert [request.url for request in service.sent] == [
        "https://tela.test/api/admin"
    ] * 3
    bodies = [json.loads(request.data) for request in service.sent]
    assert [body["op"] for body in bodies] == ["create", "get", "end"]
    assert bodies[2]["reason"] == "replaced"
    for request in service.sent:
        stamp = request.headers["Keiko-Rooms-Timestamp"]
        assert request.headers["Keiko-Rooms-Signature"] == sign(
            SECRET, stamp, request.data
        )
        assert request.timeout


@pytest.mark.parametrize(
    "status, refusal",
    [(404, RoomGone), (422, RoomsUnavailable), (500, RoomsUnavailable)],
)
async def test_a_room_the_service_refuses_is_told_by_its_kind(
    monkeypatch, status, refusal
):
    monkeypatch.setattr(integrations, "requests", Service(Answer(status)))

    with pytest.raises(refusal):
        await client().get("k7fq2m6xwd3p")


async def test_without_settings_nothing_is_sent(monkeypatch):
    service = Service()
    monkeypatch.setattr(integrations, "requests", service)

    with pytest.raises(RoomsUnavailable):
        await client(url="", secret="").create("k7fq2m6xwd3p", {})

    assert service.sent == []


@pytest.fixture
def route(deps, monkeypatch):
    """The real route, the bot holding the rooms secret, the dispatch kept."""
    handed = []
    replies = []
    deps.bot.rooms = client()

    def kept(event):
        handed.append(event)
        reply = replies.pop(0) if replies else None
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(dispatch, "webhook", kept)
    return SimpleNamespace(handed=handed, replies=replies, deps=deps)


@pytest.mark.parametrize("place, locale", enumerate(("pt-br", "en-us")))
@pytest.mark.parametrize(
    "text, buttons",
    [
        ("settings.access.invite.text", ["buttons.edit.label"]),
        (
            "invite.text",
            [
                "screen_share.ui.buttons.enter.label",
                "screen_share.ui.buttons.ask.label",
            ],
        ),
    ],
)
def test_the_room_page_names_the_buttons_keiko_draws(place, locale, text, buttons):
    """Broke as (rooms round 20, the review): the room's page sent the owner to
    Configurar and a visitor to Pedir para assistir on the room's message, and that
    message held neither: the owner's button is Editar, and Pedir para assistir comes
    in the answer to Entrar.
    Guaranteed: a button the page names on Discord is one Keiko draws, by its name."""
    strings = (ROOMS / "src" / "page" / "strings.ts").read_text(encoding="utf-8")
    said = re.findall(rf'^  "{re.escape(text)}": "(.*)",$', strings, re.MULTILINE)

    named = [said[place].find(ml(button, locale)) for button in buttons]
    assert -1 not in named and named == sorted(named), said[place]


def test_a_signed_report_reaches_the_command_by_its_event(route):
    answered = deliver(report("k7fq2m6xwd3p", "room.updated", people=2))

    assert answered.status_code == 200
    assert [(event.name, event.subject) for event in route.handed] == [
        ("rooms.room.updated", "k7fq2m6xwd3p")
    ]


@pytest.mark.parametrize(
    "secret, skew", [("another", 0), (SECRET, Commands.ROOMS_REPORT_SKEW_SECONDS + 1)]
)
def test_an_unsigned_or_stale_report_is_refused(route, secret, skew):
    answered = deliver(report("k7fq2m6xwd3p", "room.updated"), secret=secret, skew=skew)

    assert answered.status_code == 403
    assert route.handed == []


def test_a_body_that_is_no_report_is_refused(route):
    assert deliver({"room": "k7fq2m6xwd3p"}).status_code == 400
    assert route.handed == []


def test_without_a_secret_the_service_is_asked_to_send_again(route):
    route.deps.bot.rooms = client(secret="")

    assert deliver(report("k7fq2m6xwd3p", "room.updated")).status_code == 503
    assert route.handed == []


@pytest.mark.parametrize("event", ["room.renamed", "room.knock"])
def test_an_unknown_event_is_taken_and_handed_to_nobody(route, event):
    assert deliver(report("k7fq2m6xwd3p", event)).status_code == 200
    assert route.handed == []


def test_a_report_delivered_twice_is_handled_once_and_each_change_on_its_own(route):
    first = report("k7fq2m6xwd3p", "room.updated", people=1)
    later = {**first, "at": first["at"] + 1, "people": 2}

    deliver(first)
    deliver(first)
    deliver(later)

    assert [event.payload["people"] for event in route.handed] == [1, 2]


def test_a_report_the_command_failed_on_is_handled_again(route):
    route.replies.append(WebhookReply(500, "failed"))
    sent = report("k7fq2m6xwd3p", "room.ended", reason="expired")

    deliver(sent)
    deliver(sent)

    assert len(route.handed) == 2


def test_the_days_room_time_counts_each_room_within_the_day():
    day = NOW - timedelta(hours=12)
    rooms = [
        {"opened_at": day - timedelta(hours=1), "ended_at": day + timedelta(hours=1)},
        {"opened_at": NOW - timedelta(hours=2), "expires_at": NOW + timedelta(hours=4)},
        {"opened_at": NOW - timedelta(hours=5), "ended_at": NOW - timedelta(hours=4)},
    ]

    assert room_seconds(rooms=rooms, since=day, now=NOW) == (1 + 2 + 1) * 3600
