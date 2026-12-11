"""Deterministic in-memory model of the bot's (ephemeral) messages.

Message ids come from a monotonic counter and are exposed in normalized
output as stable aliases (M1, M2, ...) so two identical runs produce
identical output.
"""

import copy
import datetime
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, NamedTuple

import discord
from discord.components import _component_factory

from tests.behavioral.harness import normalizer
from tests.mocks.discord import refuse_duplicate_custom_ids

FIXED_MESSAGE_TIME = datetime.datetime(
    2026, 1, 1, 12, 0, 0, tzinfo=datetime.timezone.utc
)

# Mirrors discord.utils.MISSING: on edits, "not passed" keeps the field and an
# explicit None REMOVES it (view=None strips the components, embed=None the
# embeds) — exactly what the real API does.
MISSING = object()


def is_missing(value) -> bool:
    """Not passed, whether the caller used our sentinel or discord's own."""
    return value is MISSING or value is discord.utils.MISSING


def reject_embed_on_layout_message(message: "FakeMessage", embed, content) -> None:
    """Discord refuses content and embeds on a Components V2 message, and the
    flag is fixed at send time: the edit fails with 50035 and nothing changes."""
    if not message.flags.components_v2:
        return

    if content is None and (is_missing(embed) or embed is None):
        return

    raise discord.HTTPException(
        SimpleNamespace(status=400, reason="Bad Request"),
        {
            "code": 50035,
            "message": "Invalid Form Body",
            "errors": {
                "embeds": {
                    "_errors": [
                        {
                            "code": "BASE_TYPE_BAD_CONTENT",
                            "message": "Cannot use content or embeds with IS_COMPONENTS_V2 flag",
                        }
                    ]
                },
            },
        },
    )


class FakeAttachment(NamedTuple):
    """One file a message carries, as Discord keeps it: its name and its bytes."""

    filename: str
    data: bytes


def uploaded(item) -> FakeAttachment:
    """What Discord keeps of one entry of `files` or `attachments`: a `discord.File`
    read whole, or an attachment the message already carried, kept as it is."""
    if isinstance(item, FakeAttachment):
        return item

    item.reset()
    data = item.fp.read()
    item.close()
    return FakeAttachment(item.filename, data)


def _attachment_names(node) -> list[str]:
    """Every `attachment://<name>` a component payload draws a picture from."""
    if isinstance(node, dict):
        found = []
        for value in node.values():
            found += _attachment_names(value)
        return found

    if isinstance(node, list):
        return [name for item in node for name in _attachment_names(item)]

    if isinstance(node, str) and node.startswith("attachment://"):
        return [node.removeprefix("attachment://")]

    return []


def refuse_pictures_without_their_file(view, attachments) -> None:
    """A picture drawn from `attachment://<name>` shows the file of that name the
    message carries, kept or uploaded with the same request; Discord has nothing to
    show otherwise, and the fake refuses the message so a test sees the screen that
    lost its file."""
    if view is None or not hasattr(view, "to_components"):
        return

    carried = {attachment.filename for attachment in attachments}
    missing = sorted(set(_attachment_names(view.to_components())) - carried)
    if missing:
        raise discord.HTTPException(
            SimpleNamespace(status=400, reason="Bad Request"),
            {
                "code": 50035,
                "message": "Invalid Form Body",
                "errors": {
                    "components": {
                        "_errors": [
                            {
                                "code": "UNFURLED_MEDIA_ITEM_ATTACHMENT_NOT_FOUND",
                                "message": f"No attachment named {', '.join(missing)}",
                            }
                        ]
                    },
                },
            },
        )


def _walk_view_items(view) -> list[Any]:
    """Depth-first over a view's items, containers and section accessories
    included. Local copy of locators.walk_items to keep this module a leaf."""
    items: list[Any] = []

    def walk(node) -> None:
        for item in getattr(node, "children", None) or []:
            items.append(item)
            walk(item)
            accessory = getattr(item, "accessory", None)
            if accessory is not None:
                items.append(accessory)

    if view is not None:
        walk(view)
    return items


def _answered_by_the_bot(item: Any) -> bool:
    """A button or a select whose click reaches the bot as the screen's own; a link
    opens a page, a button a message carries beside a screen (its message actions:
    Reportar o problema, Permissões) leaves that screen in front,
    and a card's text, divider or picture takes no click."""
    if _beside_a_screen(item):
        return False
    return item.is_dispatchable()


def _beside_a_screen(item: Any) -> bool:
    """A message action, a routed button a message carries, read by name so the
    design diff can run this harness over an older tree."""
    return type(item).__name__ == "MessageActionButton"


class Request(NamedTuple):
    """One call the bot made to Discord: its API, as `discord_refuses` names it, and
    the names of the files it uploaded."""

    api: str
    uploads: tuple[str, ...] = ()


def uploads_of(files=(), attachments=MISSING) -> tuple[str, ...]:
    """The names of the files a call uploads: every entry of `files`, and the
    `discord.File` entries of `attachments` (an attachment kept is not uploaded)."""
    items = list(files or ()) + ([] if is_missing(attachments) else list(attachments))
    return tuple(item.filename for item in items if isinstance(item, discord.File))


class Drawn(NamedTuple):
    """One message state the bot sent or edited: its event of `events`, its
    components as the payload Discord received, copied at that moment, the files
    the message carried then, by name, the `Screen` a Components V2 card was drawn
    from (None for any other view), and its embeds as the payload Discord received."""

    event: dict[str, Any]
    components: list[dict[str, Any]]
    files: dict[str, bytes] = {}
    screen: Any = None
    embeds: list[dict[str, Any]] = []


class FakeMessage:
    def __init__(
        self,
        store: "MessageStore",
        message_id: int,
        embeds,
        view,
        ephemeral: bool,
        files=(),
    ):
        self.store = store
        self.id = message_id
        self.embeds = list(embeds or [])
        self.view = view
        self.ephemeral = ephemeral
        # The files it carries: sent with it, then kept or replaced by each edit.
        self.attachments: list[FakeAttachment] = [uploaded(item) for item in files]
        self.deleted = False
        # Its plain text, and the interaction token a followup was sent with.
        self.content: str | None = None
        self.sent_with: str | None = None
        # The admin closed it (Discord's "Dismiss message"): the bot was told nothing.
        self.dismissed = False
        # Fixed, deterministic timestamp: real Discord messages always carry
        # created_at, and engine code strftime()s it. Never wall-clock.
        self.created_at = FIXED_MESSAGE_TIME
        self.edited_at = None
        self.channel = SimpleNamespace(id=999, send=self._channel_send)
        self.flags = SimpleNamespace(
            components_v2=isinstance(view, discord.ui.LayoutView), ephemeral=ephemeral
        )
        # What the user can actually click: the items as they were when the
        # message was sent, exactly like discord.py's ViewStore, which maps
        # message -> item at send/edit time and reads `item.view` live at
        # dispatch. Mutating a view later does NOT change the message.
        self.registered_items = _walk_view_items(view)
        # Its reactions, in the order first added: who added each emoji, and the bot's own.
        self._reactions: dict[str, dict[str, Any]] = {}

    @property
    def reactions(self) -> list[Any]:
        """Its reactions as `discord.Message.reactions` lists them: each emoji, how
        many added it, whether the bot did (`me`), and the members who did."""
        return [
            SimpleNamespace(
                emoji=emoji,
                count=len(added["users"]) + added["me"],
                me=added["me"],
                user_ids=list(added["users"]),
            )
            for emoji, added in self._reactions.items()
            if added["me"] or added["users"]
        ]

    def reacted(self, emoji: str, user_id: int) -> None:
        """A member added `emoji` (the scenario's `react`)."""
        added = self._reactions.setdefault(emoji, {"me": False, "users": []})
        if user_id not in added["users"]:
            added["users"].append(user_id)

    def unreacted(self, emoji: str, user_id: int) -> None:
        """A member took their `emoji` back (the scenario's `unreact`)."""
        added = self._reactions.get(emoji, {"users": []})
        if user_id in added["users"]:
            added["users"].remove(user_id)

    async def add_reaction(self, emoji) -> None:
        """The bot adds `emoji` to the message, once."""
        self.store.requested("message.add_reaction")
        self.store.refused("message.add_reaction")
        if "add_reactions" in getattr(self.channel, "denied", set()):
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        self._reactions.setdefault(str(emoji), {"me": False, "users": []})["me"] = True
        self.store.record("reaction_add", message=self.id, target=str(emoji))

    async def remove_reaction(self, emoji, member) -> None:
        """The bot takes `emoji` from `member`, or its own: taking a member's needs
        Manage Messages in the channel (403 without it, as on Discord), and Discord
        then reports the removal as a raw event the scenario delivers."""
        self.store.requested("message.remove_reaction")
        self.store.refused("message.remove_reaction")
        added = self._reactions.get(str(emoji), {"me": False, "users": []})
        if member is getattr(getattr(self.channel, "guild", None), "me", None):
            added["me"] = False
            self.store.record("reaction_remove", message=self.id, target=str(emoji))
            return

        if "manage_messages" in getattr(self.channel, "denied", set()):
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        if member.id not in added["users"]:
            return

        added["users"].remove(member.id)
        self.store.record(
            "reaction_remove", message=self.id, target=str(emoji), values=str(member.id)
        )
        self.store.taken_reactions.append((self, str(emoji), member))

    async def clear_reaction(self, emoji) -> None:
        """The bot takes every reaction of `emoji` off the message, its own and the
        members', which needs Manage Messages in the channel (403 without it, as on
        Discord); Discord reports it as one cleared emoji, no member's removal."""
        self.store.requested("message.clear_reaction")
        self.store.refused("message.clear_reaction")
        if "manage_messages" in getattr(self.channel, "denied", set()):
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"code": 50013, "message": "Missing Permissions"},
            )
        self._reactions.pop(str(emoji), None)
        self.store.record("reaction_clear", message=self.id, target=str(emoji))

    @property
    def jump_url(self) -> str:
        """The message's link, as `discord.Message.jump_url` writes it for a
        message whose server the fake does not know."""
        return f"https://discord.com/channels/@me/{self.channel.id}/{self.id}"

    @property
    def components(self) -> list[Any]:
        """The message's components as Discord sends them back, read-only like
        `discord.Message.components`: what `View.from_message` rebuilds a view from."""
        if self.view is None:
            return []

        built = (_component_factory(data) for data in self.view.to_components())
        return [component for component in built if component is not None]

    async def edit(
        self,
        *,
        content=None,
        embed=MISSING,
        view=MISSING,
        attachments=MISSING,
        **kwargs,
    ):
        """The bot editing its own message outside any interaction (a timeout)."""
        if self.deleted:
            raise discord.NotFound(
                SimpleNamespace(status=404),
                {"code": 10008, "message": "Unknown Message"},
            )
        self.apply_edit(
            embed=embed, view=view, content=content, attachments=attachments
        )
        self.store.record(
            "edit",
            message=self.id,
            embeds=self.embeds,
            view=self.view,
            ephemeral=self.ephemeral,
        )
        return self

    async def delete(self, *, delay=None):
        """What `WebhookMessage.delete` does: now, or after `delay` seconds.

        The clock never moves offline, so a later deletion is recorded on the
        event that sent the message, as `delete_after` is for an answer.
        """
        if delay is None:
            self.deleted = True
            self.store.record("delete", message=self.id)
            return

        alias = self.store.alias(self.id)
        sent = next(
            event
            for event in reversed(self.store.events)
            if event.get("message") == alias
            and event["kind"] in ("send", "followup_send")
        )
        sent["delete_after"] = delay

    async def _channel_send(self, *args, **kwargs):
        self.store.record(
            "channel_send",
            content=kwargs.get("content") or (args[0] if args else None),
            embeds=[kwargs["embed"]] if kwargs.get("embed") else None,
        )

    def apply_edit(
        self, embed=MISSING, view=MISSING, content=None, attachments=MISSING
    ) -> None:
        """An edit as Discord applies it: what is not passed stays, `attachments`
        replaces every file the message carries, and a view that draws a picture
        from a file the message would not carry is refused, changing nothing."""
        reject_embed_on_layout_message(self, embed, content)
        if not is_missing(view):
            refuse_duplicate_custom_ids(view)
        carried = (
            self.attachments
            if is_missing(attachments)
            else [uploaded(item) for item in attachments]
        )
        refuse_pictures_without_their_file(
            self.view if is_missing(view) else view, carried
        )
        self.attachments = carried
        if content is not None:
            self.content = content
        if not is_missing(embed):
            self.embeds = [embed] if embed is not None else []
        if not is_missing(view):
            self.view = view
            self.flags.components_v2 = isinstance(view, discord.ui.LayoutView)
            # An edit that carries a view re-registers it — and view=None
            # strips the components — like the ViewStore and the real API.
            self.registered_items = _walk_view_items(view)


class MessageStore:
    def __init__(self):
        self._next_id = 1000
        self.messages: dict[int, FakeMessage] = {}
        self.aliases: dict[int, str] = {}
        self.events: list[dict[str, Any]] = []
        # Every message state the bot drew, with the payload Discord received.
        self.drawn: list[Drawn] = []
        # Every modal the bot opened, with its components as Discord received them.
        self.drawn_modals: list[Drawn] = []
        self.pending_modal: discord.ui.Modal | None = None
        # The message each modal was opened from: its submit carries that message.
        self.modal_messages: dict[int, FakeMessage | None] = {}
        # Set by the driver so every event snapshots the current form step.
        self.step_provider: Callable[[], str | None] = lambda: None
        # What Discord refuses next, by API name: the error and how many more times.
        self.refusals: dict[str, list[Any]] = {}
        # Every call the bot made to Discord, refused ones included, oldest first.
        self.requests: list[Request] = []
        # The reactions the bot took from members, whose removal Discord reports next.
        self.taken_reactions: list[Any] = []

    def requested(self, api: str, uploads: tuple[str, ...] = ()) -> None:
        """Keep one call the bot made to Discord, before Discord answers it."""
        self.requests.append(Request(api, uploads))

    def refuse(self, api: str, error: Exception, times: int | None) -> None:
        """Answer the next `times` calls of `api` (every one when None) with `error`."""
        self.refusals[api] = [error, times]

    def refused(self, api: str) -> None:
        """Raise what Discord answers `api` with, when a refusal is armed for it."""
        armed = self.refusals.get(api)
        if armed is None:
            return

        error, times = armed
        if times is not None:
            armed[1] = times - 1
            if armed[1] <= 0:
                del self.refusals[api]
        self.record("refused", target=api, values=type(error).__name__)
        raise error

    def alias(self, message_id: int | None) -> str | None:
        if message_id is None:
            return None

        if message_id not in self.aliases:
            self.aliases[message_id] = f"M{len(self.aliases) + 1}"
        return self.aliases[message_id]

    def create(self, embeds, view, ephemeral: bool, files=()) -> FakeMessage:
        refuse_duplicate_custom_ids(view)
        uploads = [uploaded(item) for item in files]
        refuse_pictures_without_their_file(view, uploads)
        self._next_id += 1
        message = FakeMessage(self, self._next_id, embeds, view, ephemeral, uploads)
        self.messages[message.id] = message
        self.alias(message.id)
        return message

    def record(
        self,
        kind: str,
        *,
        actor: str = "bot",
        message: int | None = None,
        content: str | None = None,
        embeds=None,
        view=None,
        modal=None,
        ephemeral: bool | None = None,
        delete_after=None,
        **extra,
    ) -> dict[str, Any]:
        """Record one normalized event. Snapshots are taken NOW because
        embeds/views mutate on later edits."""
        event: dict[str, Any] = {
            "seq": len(self.events) + 1,
            "actor": actor,
            "kind": kind,
            "message": self.alias(message),
            "step": self.step_provider(),
        }
        if ephemeral is not None:
            event["ephemeral"] = ephemeral
        if content is not None:
            event["content"] = content
        if delete_after is not None:
            event["delete_after"] = delete_after
        if embeds:
            event["embed"] = normalizer.normalize_embed(embeds[0])
        if view is not None:
            event["components"] = normalizer.normalize_components(view)
            event["components_v2"] = isinstance(view, discord.ui.LayoutView)
        if modal is not None:
            event["modal"] = normalizer.normalize_modal(modal)
        event.update(extra)
        self.events.append(event)
        if modal is not None:
            sent = modal.to_dict()
            self.drawn_modals.append(Drawn(event, copy.deepcopy(sent["components"])))
        if view is not None or embeds:
            payload = view.to_components() if view is not None else []
            shown = self.messages.get(message)
            files = {
                attachment.filename: attachment.data
                for attachment in (shown.attachments if shown is not None else ())
            }
            sent = [copy.deepcopy(embed.to_dict()) for embed in embeds or ()]
            screen = getattr(view, "screen", None)
            self.drawn.append(Drawn(event, copy.deepcopy(payload), files, screen, sent))
        return event

    @property
    def current(self) -> FakeMessage | None:
        """The message the user would act on next: the newest live message
        that shows components the bot answers (plain notices, e.g. delete_after
        errors, a card with nothing to click, and a notice whose only buttons are
        links, which open a page, do not steal focus from the actionable view). "Shows" is judged by what was
        registered at send/edit time, not by the view's current children: a
        view mutated after sending still displays its old buttons on Discord."""
        live = [m for m in self.messages.values() if not m.deleted]
        with_view = [
            m
            for m in live
            if any(_answered_by_the_bot(item) for item in m.registered_items)
        ]
        if with_view:
            return with_view[-1]
        return live[-1] if live else None
