"""Everything that can happen to a session, as data the adapter creates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Event:
    """What every event carries: the interaction id and the revision seen."""

    event_id: str
    expected_revision: int | None = None


@dataclass(frozen=True)
class Started(Event):
    """The session was opened."""


@dataclass(frozen=True)
class Answered(Event):
    """The current step was confirmed, with the payload or the draft so far."""

    step_key: str = ""
    payload: Any = None


@dataclass(frozen=True)
class Drafted(Event):
    """Part of the current step changed without confirming it, less the picked roles
    Keiko cannot give, which `refused` names with why (`above`, `managed`,
    `everyone`, or, for a member who is no admin, `keiko_manager` for a Tutor do
    Keiko's role and `powerful` for one that can moderate the server); `warned` names
    the kept roles that can moderate the server."""

    step_key: str = ""
    changes: Mapping[str, Any] = field(default_factory=dict)
    refused: tuple[tuple[str, str], ...] = ()
    warned: tuple[str, ...] = ()


@dataclass(frozen=True)
class SectionOpened(Event):
    """A card section's button was pressed, or the button of one of its entries:
    `entry` names it, a message by its position or a part by its name."""

    step_key: str = ""
    index: int = 0
    entry: str | None = None


def section_of(target: str) -> tuple[int, str | None]:
    """The section index and the entry a target names: `3`, `3$1`, `3$title`, or
    either after `section:`; the entry is None for the section itself."""
    named = target.rpartition(":")[2]
    index, _, entry = named.partition("$")
    number = int(index) if index.isdigit() else 0
    return number, entry or None


@dataclass(frozen=True)
class SectionReset(Event):
    """A card section went back to its default, or lost the entry `entry` names."""

    step_key: str = ""
    index: int = 0
    entry: str | None = None


@dataclass(frozen=True)
class PickerClosed(Event):
    """A card picker was left without choosing."""

    step_key: str = ""


@dataclass(frozen=True)
class Back(Event):
    """The previous step was asked for."""


@dataclass(frozen=True)
class ReviewConfirmed(Event):
    """Confirm on the review screen."""


@dataclass(frozen=True)
class EditRequested(Event):
    """Edit was pressed; `target` is a step key when a section button was used."""

    target: str | None = None


@dataclass(frozen=True)
class AddRequested(Event):
    """Add was pressed on a review or a panel."""


@dataclass(frozen=True)
class RemoveRequested(Event):
    """Remove was pressed under a list, on a review or a panel."""


@dataclass(frozen=True)
class ItemRemovalRequested(Event):
    """Remove was pressed beside one item of a list, or on the item a search found."""

    target: str = ""


@dataclass(frozen=True)
class TargetChosen(Event):
    """An option of the edit or remove picker was chosen."""

    value: str = ""


@dataclass(frozen=True)
class TargetsChosen(Event):
    """Several options of the remove picker were chosen at once."""

    values: tuple[str, ...] = ()


@dataclass(frozen=True)
class RemovalConfirmed(Event):
    """The admin confirmed removing the items the picker chose."""


@dataclass(frozen=True)
class MemberChosen(Event):
    """A member was chosen on the composition member picker."""

    user_id: str = ""


@dataclass(frozen=True)
class ScreenRequested(Event):
    """Show the current screen again (a modal dismissed, a parent clicked)."""


@dataclass(frozen=True)
class ChildFinished(Event):
    """A child session completed and hands its answers back."""

    child_mode: str = ""
    answers: Mapping[str, Any] = field(default_factory=dict)
    index: int | None = None
    cancelled: bool = False


@dataclass(frozen=True)
class Aside(Event):
    """A read-only button was pressed: help, history, preview, a feature extra."""

    name: str = ""
    target: str = ""


@dataclass(frozen=True)
class CommitSucceeded(Event):
    """The feature wrote what the commit asked for."""

    kind: str = ""
    written: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommitFailed(Event):
    """The feature raised before finishing the commit."""

    kind: str = ""
    error: str = ""


@dataclass(frozen=True)
class Expired(Event):
    """The session outlived its deadline, or Keiko stopped while it was open."""

    reason: str = "idle"
