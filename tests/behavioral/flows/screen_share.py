"""/tela: the rooms service answered from memory, a member in a call setting up a room
and starting it, the invite Keiko posts in the channel, the owner's controls and
settings, a member of a room of picked people asking to watch by direct message, and
the service's signed reports reaching the bot."""

import asyncio
import base64
import json
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import discord

from app.commands.screen_share import service
from app.commands.screen_share.cog import ScreenShare
from app.core.utils import ml, parse_locale
from app.integrations.http import create_api
from app.integrations.rooms import sign
from app.integrations.rooms.client import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    RoomGone,
    RoomsClient,
    RoomsUnavailable,
)
from tests.behavioral.harness.locators import wrapped
from tests.generators.moderations import recorded_server
from tests.mocks.discord import (
    MockChannel,
    MockMember,
    MockVoiceChannel,
    create_guild,
    voice_change,
)

FORM = "screen_share"
URL = "https://tela.keiko.test"
SECRET = "local-dev-only"
CALL_ID = 880
GENERAL = 870


class FakeRooms(RoomsClient):
    """The rooms service in memory: the rooms it holds, each call the bot made, and
    whether it answers at all (`down`)."""

    def __init__(self, url: str = URL, secret: str = SECRET) -> None:
        super().__init__(
            SimpleNamespace(config=SimpleNamespace(ROOMS_URL=url, ROOMS_SECRET=secret))
        )
        self.held: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.passwords: dict[str, str | None] = {}
        self.down = False

    async def create(self, room: str, fields: Mapping[str, Any]) -> Mapping[str, Any]:
        """Hold a new room as the service's `create` would."""
        self._called("create", room, fields)
        written = {key: value for key, value in fields.items() if key != "password"}
        self.held[room] = {
            **written,
            "owner_id": fields["owner"]["id"],
            "people": 0,
            "sharing": False,
            "invitees": fields.get("invitees") or {"users": [], "roles": []},
        }
        self.passwords[room] = fields.get("password")
        return {}

    async def update(self, room: str, fields: Mapping[str, Any]) -> Mapping[str, Any]:
        """Change a held room as the service's `update` would."""
        self._called("update", room, fields)
        held = self._room(room)
        for key, value in fields.items():
            if key == "password":
                self.passwords[room] = value
            elif key == "invite":
                users = held["invitees"]["users"]
                held["invitees"]["users"] = list(dict.fromkeys([*users, value]))
            else:
                held[key] = value
        return self._answer(room)

    async def get(self, room: str) -> Mapping[str, Any]:
        """A held room, its password a yes or no, as the service's `get` answers."""
        self._called("get", room, {})
        self._room(room)
        return self._answer(room)

    async def end(self, room: str, reason: str = "owner") -> Mapping[str, Any]:
        """End a held room as the service's `end` would."""
        self._called("end", room, {"reason": reason})
        self.held.pop(room, None)
        return {}

    def ops(self, name: str) -> list[tuple[str, dict[str, Any]]]:
        """Every call of the op `name` the bot made, oldest first: its room and body."""
        return [(room, body) for op_name, room, body in self.calls if op_name == name]

    def _called(self, name: str, room: str, fields: Mapping[str, Any]) -> None:
        self.calls.append((name, room, dict(fields)))
        if self.down:
            raise RoomsUnavailable("the service is down")

    def _room(self, room: str) -> dict[str, Any]:
        if room not in self.held:
            raise RoomGone(room)
        return self.held[room]

    def _answer(self, room: str) -> dict[str, Any]:
        return {**self.held[room], "password": bool(self.passwords.get(room))}


def rooms_service(deps) -> FakeRooms:
    """The bot talks to a rooms service held in memory."""
    deps.bot.rooms = FakeRooms()
    return deps.bot.rooms


@dataclass
class RoomChannel(MockChannel):
    """The channel /tela runs in, whose messages land on the scenario's screen, where
    members click them; one deleted is no longer found by its id, as on Discord."""

    scenario: Any = None

    async def _handle_send(
        self, content=None, *, embed=None, view=None, delete_after=None, **kwargs
    ):
        if "send_messages" in self.denied:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        message = self.scenario.post(view, embed=embed)
        message.channel = self
        self._sent_messages.append(message)
        return message

    async def _handle_fetch_message(self, message_id):
        for message in self._sent_messages:
            if str(message.id) == str(message_id) and not message.deleted:
                return message
        raise discord.NotFound(
            SimpleNamespace(status=404, reason="Not Found"),
            {"code": 10008, "message": "Unknown Message"},
        )


async def room_scenario(scenario_factory, deps, locale: str = "pt-br"):
    """Bia, in a call of a server Keiko recorded in `locale`, about to open a room,
    with the bot reaching that server, its members and a rooms service in memory."""
    guild = create_guild()
    owner = Watcher(id=555, name="Bia", guild=guild)
    guild.server_members[owner.id] = owner
    guild.members.append(owner)
    recorded_server(deps.mongo_client, guild.id, language=locale)
    scenario = scenario_factory(locale=locale, guild=guild, user=owner)
    owner.scenario = scenario
    general = RoomChannel(id=GENERAL, name="geral", guild=guild, scenario=scenario)
    guild.add_channel(general)
    guild.text_channels.remove(general)
    guild.text_channels.insert(0, general)
    rooms_service(deps)
    deps.bot.get_guild = lambda guild_id: (
        guild if str(guild_id) == str(guild.id) else None
    )
    deps.bot.get_user = lambda user_id: guild.server_members.get(int(user_id))
    deps.bot.fetch_user = AsyncMock(return_value=None)
    deps.bot.loop = asyncio.get_running_loop()
    in_a_call(scenario)
    return scenario


def member(
    scenario,
    user_id: int,
    name: str,
    roles: tuple[str, ...] = (),
    avatar: str = "",
) -> "Watcher":
    """A member of the scenario's server Keiko may write to, with the roles named and
    the Discord picture whose hash `avatar` gives, when given."""
    guild = scenario.guild
    held = [role for role in guild.roles if role.name in roles]
    joined = Watcher(id=user_id, name=name, guild=guild, roles=held)
    joined.avatar = SimpleNamespace(key=avatar) if avatar else None
    guild.server_members[joined.id] = joined
    guild.members.append(joined)
    return joined


def as_member(scenario_factory, scenario, someone: "Watcher"):
    """The same server seen by `someone`, who clicks what they can see."""
    locale = parse_locale(scenario.locale)
    other = scenario_factory(locale=locale, guild=scenario.guild, user=someone)
    someone.scenario = other
    return other


def in_a_call(scenario, someone: MockMember | None = None) -> MockVoiceChannel:
    """`someone` (the scenario's member) sits in a call of the scenario's server."""
    guild = scenario.guild
    call = next((one for one in guild.voice_channels if one.id == CALL_ID), None)
    if call is None:
        call = MockVoiceChannel(id=CALL_ID, name="Call", guild=guild)
        guild.add_voice_channel(call)
    voice_change(someone or scenario.user, call)
    return call


@contextmanager
def clock_at(moment: datetime) -> Iterator[None]:
    """Keiko's clock reads `moment`, for what runs inside, when /tela counts the
    day's room time and when a room ends."""
    with patch.object(service, "utc_now", lambda: moment):
        yield


ROOMS = ("k7fq2m6xwd3p", "w4b6tq2nya7c", "h3jd5xk2mp9r")
NOON = datetime(2026, 12, 18, 15, tzinfo=timezone.utc)


@contextmanager
def steady() -> Iterator[None]:
    """Keiko's clock at noon in Brasília and the rooms numbered in order, so every
    screen draws the same links and times on every run."""
    numbered = iter(ROOMS)
    with clock_at(NOON), patch.object(service, "room_id", lambda: next(numbered)):
        yield


async def runs_tela(scenario, bot, password: str | None = None):
    """The scenario's member runs /tela, with `password` when given, and reads what
    Keiko answers: the room to set up, a question or a refusal."""
    cog = ScreenShare(bot)
    if password is None:
        return await scenario.run_command(ScreenShare.screen_share, cog)
    return await scenario.run_command(ScreenShare.screen_share, cog, password)


async def starts_the_room(scenario) -> None:
    """The owner taps Iniciar sala on the room they are setting up."""
    await scenario.click("screen_share:start")


async def opens_a_room(scenario, bot, password: str | None = None) -> None:
    """The scenario's member runs /tela, with `password` when given, and starts the
    room as Keiko sets it up."""
    await runs_tela(scenario, bot, password)
    await starts_the_room(scenario)


async def opens_the_settings(scenario) -> None:
    """The owner taps Editar beside the room's settings on the newest of their room's
    cards, set up or started, which draws the settings card over it."""
    for message in reversed(scenario.live_messages):
        for item in message.view.walk_children() if message.view else ():
            found = getattr(item, "custom_id", None) or ""
            if found.startswith(("screen_share:settings:", "ka:room_settings:")):
                await scenario.click(item, on_message=message)
                return
    raise LookupError("no Editar beside the settings on the owner's cards")


async def picks(scenario, setting: str, value: str) -> None:
    """The owner picks `value` in the settings card's select of `setting` (`access`,
    `seats` or `duration`)."""
    rows = "screen_share.ui.cards.settings.rows"
    placeholder = ml(f"{rows}.{setting}.placeholder", scenario.locale)
    await scenario.select_option(value, target=placeholder)


async def types(scenario, setting: str, text: str) -> None:
    """The owner opens the settings card's `setting` (`subject` or `password`) and
    types `text`, empty to take it out."""
    modal = "subject_modal" if setting == "subject" else "password_modal"
    await scenario.click(f"screen_share:{setting}")
    label = ml(f"screen_share.ui.texts.{modal}.label", scenario.locale)
    await scenario.submit_modal({label: text})


async def only_who_bia_picks(scenario, *picked: MockMember) -> None:
    """The owner makes the room one only `picked` members enter, and saves it."""
    await opens_the_settings(scenario)
    await picks(scenario, "access", "invite")
    choose = ml("screen_share.ui.texts.choose.members", scenario.locale)
    await scenario.select_option([someone.name for someone in picked], target=choose)
    await scenario.click("screen_share:confirm")


def seats_line(message, seats: int) -> bool:
    """Whether the owner's card says the room has `seats` seats."""
    shown = ml("screen_share.ui.texts.seats.limited", "pt-br").replace(
        "$count", str(seats)
    )
    return any(shown in text for text in _card_texts(message))


def _card_texts(message) -> list[str]:
    return [
        item.content
        for item in message.view.walk_children()
        if isinstance(getattr(item, "content", None), str)
    ]


def invites(scenario) -> list:
    """Every room's invite Keiko posted in the channel, oldest first."""
    return scenario.guild.text_channels[0].get_all_messages()


def invite(scenario):
    """The invite of the latest room, as Keiko posted it in the channel."""
    return invites(scenario)[-1]


def room_of(message) -> str:
    """The id of the room a message's routed buttons are about."""
    return routed_id(message, "room_").split(":")[2]


def routed_id(message, action: str) -> str:
    """The custom id of the routed button `action` (or the first whose action starts
    so) a message carries."""
    for item in message.view.walk_children():
        found = getattr(item, "custom_id", None) or ""
        if found.startswith(f"ka:{action}"):
            return found
    raise LookupError(f"{action} is on no button of the message")


def link_of(message, label: str) -> str:
    """The address of the link button `label` a message carries."""
    for item in message.view.walk_children():
        if getattr(item, "label", None) == label and getattr(item, "url", None):
            return item.url
    raise LookupError(f"{label} is no link of the message")


def claims_of(link: str) -> dict:
    """The claims a personal link (`#t=`) or a Discord sign-in (`#discord=`) carries
    in its fragment."""
    body = link.split("#", 1)[1].split("=", 1)[1].split(".", 1)[0]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def owner_card(scenario):
    """The started room's controls on the owner's screen, the newest."""
    return next(
        message
        for message in reversed(scenario.live_messages)
        if message.view is not None
        and any(
            (getattr(item, "custom_id", None) or "").startswith("ka:room_settings:")
            for item in message.view.walk_children()
        )
    )


async def on_the_controls(scenario, button: str) -> None:
    """The owner taps `button` (`history`, `end`, `copy`...) on the newest of their
    private messages that carries it."""
    label = ml(f"screen_share.ui.buttons.{button}.label", scenario.locale)
    carrying = next(
        message
        for message in reversed(scenario.live_messages)
        if message.view is not None
        and any(
            getattr(wrapped(item), "label", None) == label
            for item in message.view.walk_children()
        )
    )
    await scenario.click(label, on_message=carrying)


def report(room: str, event: str, **fields: Any) -> dict[str, Any]:
    """A report of the rooms service about `room`, the card it posted named."""
    return {"event": event, "room": room, "at": int(time.time()), **fields}


def deliver(body: Mapping[str, Any], secret: str = SECRET, skew: int = 0):
    """Post a report to the bot's route signed as the rooms service signs it."""
    raw = json.dumps(body, separators=(",", ":")).encode()
    stamp = str(int(time.time()) + skew)
    headers = {TIMESTAMP_HEADER: stamp, SIGNATURE_HEADER: sign(secret, stamp, raw)}
    return (
        create_api("dev")
        .test_client()
        .post(
            "/v1/webhooks/rooms",
            data=raw,
            headers=headers,
            content_type="application/json",
        )
    )


def live_snapshot(deps, room: str, people: int) -> dict[str, Any]:
    """What the service reports of `room` once its screen is shared to `people`."""
    held = deps.bot.rooms.held[room]
    return {
        "people": people,
        "sharing": True,
        "expires_at": held["expires_at"],
        "password": bool(deps.bot.rooms.passwords.get(room)),
        "access": held["access"],
        "seats": held["seats"],
        "subject": held.get("subject"),
    }


async def reported(room: str, event: str, **fields: Any) -> None:
    """The rooms service reports `event` about `room`, and the bot handles it."""
    from tests.helpers.youtube import settle

    moment = int(service.utc_now().timestamp())
    answered = deliver(report(room, event, **{"at": moment, **fields}))
    assert answered.status_code == 200
    await settle()


class Watcher(MockMember):
    """A member Keiko writes to by direct message: each message a card on the
    scenario's screen they may click, or a refusal while their messages are closed."""

    def __post_init__(self):
        super().__post_init__()
        self.inbox: list[Any] = []
        self.dms_open = True
        self.scenario: Any = None
        self.avatar: Any = None

    async def send(self, content=None, *, embed=None, view=None, **kwargs):
        """A direct message Keiko sends them."""
        if not self.dms_open:
            raise discord.Forbidden(
                type("Response", (), {"status": 403, "reason": "Forbidden"})(),
                {"code": 50007, "message": "Cannot send messages to this user"},
            )
        self.inbox.append(self.scenario.post(view, embed=embed))
