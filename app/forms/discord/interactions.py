"""A click becomes an event, and a component carries the id that says which."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.constants import DiscordLimits
from app.forms.form import events as ev
from app.forms.form.manager import (
    Lifecycle,
    LifecycleConfirmed,
    OptionToggled,
    PageTurned,
    SearchRequested,
)

PREFIX = "k"


@dataclass(frozen=True)
class ComponentId:
    """What a custom_id says: which session, seen at which revision, doing what."""

    session_id: str
    revision: int
    action: str
    arg: str | None = None

    @property
    def target(self) -> str:
        """The action with its argument, as the engine names it."""
        return f"{self.action}:{self.arg}" if self.arg is not None else self.action


def encode(
    session_id: str, revision: int, action: str, arg: str | None = None, copy: int = 0
) -> str:
    """The custom_id of a component rendered at `revision`, within Discord's limit;
    `copy` tells apart the same action drawn again on one message."""
    stamp = f"{revision}.{copy}" if copy else str(revision)
    parts = [PREFIX, session_id, stamp, action]
    if arg is not None:
        parts.append(arg)
    custom_id = ":".join(parts)
    if len(custom_id) > DiscordLimits.CUSTOM_ID:
        raise ValueError(f"{custom_id} is longer than {DiscordLimits.CUSTOM_ID}")
    return custom_id


def decode(custom_id: str | None) -> ComponentId | None:
    """The parts of a custom_id, None when it is not one of ours."""
    if not custom_id:
        return None
    parts = custom_id.split(":", 4)
    revision, _, copy = parts[2].partition(".") if len(parts) > 2 else ("", "", "")
    if len(parts) < 4 or parts[0] != PREFIX or not revision.isdigit():
        return None

    if copy and not copy.isdigit():
        return None
    arg = parts[4] if len(parts) == 5 else None
    return ComponentId(parts[1], int(revision), parts[3], arg)


def is_ours(custom_id: str | None) -> bool:
    """True when the custom_id belongs to the form platform."""
    return decode(custom_id) is not None


@dataclass(frozen=True)
class Picked:
    """What a select that offers only the roles Keiko can give reported, split, each
    refused role with why it is refused, and the kept roles that can moderate the
    server named apart."""

    kept: tuple[str, ...]
    refused: tuple[tuple[str, str], ...]
    warned: tuple[str, ...] = ()


LIFECYCLE = ("pause", "unpause", "disable")
REOPEN = "reopen"
OPEN_PANEL = "open_panel"
OPENERS = {REOPEN: "expired_button", OPEN_PANEL: "activation_button"}
OPENED = rf"(?:{REOPEN}|{OPEN_PANEL})"
REOPEN_TEMPLATE = rf"{PREFIX}:[^:]+:\d+(?:\.\d+)?:{OPENED}:[a-z0-9_]+"
LATE_TEMPLATE = rf"{PREFIX}:[^:]+:\d+(?:\.\d+)?:(?!{OPENED}(?::|$))[^:]+(?::.*)?"


def event_id_of(interaction: Any) -> str:
    """The interaction id, the one thing Discord guarantees unique per click."""
    return str(interaction.id)


def to_event(
    interaction: Any,
    component: ComponentId,
    payload: Any = None,
    cursor: str | None = None,
    section: str | None = None,
) -> ev.Event:
    """The event a click, a select or a modal submit means for its session.

    Answers name their step: `confirm`, `done` and `modal` carry it in the id,
    while a chosen value (`pick`, `design`) answers the step on show, `cursor`,
    or the card `section` open in front of it.
    """
    event_id = event_id_of(interaction)
    revision = component.revision
    action, arg = component.action, component.arg
    on_one = _on_one_item(action, arg, event_id, revision)

    if on_one is not None:
        return on_one
    if action in SIMPLE:
        return SIMPLE[action](event_id, revision)
    if action in ("confirm", "modal"):
        return ev.Answered(event_id, revision, arg or "", payload)
    if action == "done":
        return ev.Answered(event_id, revision, arg or "", None)
    if action in ("pick", "design"):
        return ev.Answered(event_id, revision, section or cursor or "", arg)
    if action in ("draft", "set"):
        picked = payload if isinstance(payload, Picked) else Picked((), ())
        reported = list(payload.kept) if isinstance(payload, Picked) else payload
        return ev.Drafted(
            event_id,
            revision,
            cursor or "",
            _drafted(action, arg, reported),
            picked.refused,
            picked.warned,
        )
    if action in SECTIONS:
        index, entry = ev.section_of(arg or "0")
        return SECTIONS[action](event_id, revision, cursor or "", index, entry)

    if action in CHOSEN:
        return CHOSEN[action](event_id, revision, _first(payload))
    if action == "targets":
        return ev.TargetsChosen(event_id, revision, _every(payload))
    return _named(action, arg, event_id, revision)


def _drafted(action: str, arg: str | None, payload: Any) -> dict[str, Any]:
    """What a select reported for its slot, or the one value a button sets."""
    if action == "set":
        slot, _, value = (arg or "").rpartition("=")
        return {slot: value}
    return {arg or "": payload}


def _on_one_item(
    action: str, arg: str | None, event_id: str, revision: int | None
) -> ev.Event | None:
    """What a button beside one item of a screen means, None for anything else."""
    if action == "remove_this":
        return ev.ItemRemovalRequested(event_id, revision, arg or "")
    if action in ("turn_on", "turn_off"):
        key, _, chosen = (arg or "").rpartition("=")
        return OptionToggled(event_id, revision, key, chosen, action == "turn_on")
    if action == "page":
        number = arg or "0"
        return PageTurned(event_id, revision, int(number) if number.isdigit() else 0)
    return None


def _named(
    action: str, arg: str | None, event_id: str, revision: int | None
) -> ev.Event:
    if action == "edit":
        return ev.EditRequested(event_id, revision, arg)
    if action == "lifecycle":
        return Lifecycle(event_id, revision, arg or "")
    if action == "confirm_lifecycle":
        return LifecycleConfirmed(event_id, revision, arg or "")
    name, _, target = (arg or action).partition(":")
    return ev.Aside(event_id, revision, name, target)


def _first(payload: Any) -> str:
    """The one value a select reported."""
    if isinstance(payload, (list, tuple)):
        return str(payload[0]) if payload else ""
    return str(payload or "")


def _every(payload: Any) -> tuple[str, ...]:
    if isinstance(payload, (list, tuple)):
        return tuple(str(value) for value in payload)
    return (str(payload),) if payload else ()


SIMPLE: dict[str, type[ev.Event]] = {
    "back": ev.Back,
    "add": ev.AddRequested,
    "remove": ev.RemoveRequested,
    "picker_back": ev.PickerClosed,
    "remove_items": ev.RemovalConfirmed,
    "search": SearchRequested,
}
SECTIONS = {"section": ev.SectionOpened, "reset": ev.SectionReset}
CHOSEN = {"target": ev.TargetChosen, "member": ev.MemberChosen}
