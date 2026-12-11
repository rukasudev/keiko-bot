"""Stories: every message state a golden path draws, as the payload Discord received.

A story is one drawn state of one flow: its components with the custom ids
stripped (the one field two runs of one commit write differently), its embeds, the
names and digests of the files it carried, the component and the section kinds of
the screen behind it, the frame it sits in, the copy keys it draws, the name Discord
shows for each mention it holds, its form, its path, the screen its form's book
names for it and its locale. `pytest tests/behavioral/golden --stories DIR` writes
each flow's stories to `DIR/<form>/<path>.<locale>.json`, every key sorted, so two
runs of one commit write the same bytes; `python -m scripts.keiko design diff`
compares them.

The component is the one the screen names (`Screen.component`), the section kinds
are its cards' sections' (`SectionView.kind`) in the order they are drawn, and the
frame is the setup frame when the screen sits in one. A tree whose screen model
names no component (one older than it) records none of the three, so a diff against
it compares what was drawn.

Asked for its modals (the design site's run, `--every-locale`), a modal the path
opened is a state of its own, in the order it was opened, with its title and its
components as Discord received them; otherwise the states are the messages alone, as
an older tree writes them. A state the admin reached by a
click, a pick or a modal's submit says how (`reached`): the action, the state that
showed the control and, when the harness noted where it pressed, the control's place
in that state's payload (`components.0.components.3`, `modal.submit`), with the
options picked or the fields typed. The design site plays the paths with it.
"""

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from tests.behavioral.harness.golden import (
    LINE,
    canonical,
    flow_lines,
    load_book,
    project,
)

STRIPPED = ("custom_id",)
SHOWN = ("kind", "message", "ephemeral", "content", "delete_after")
ACTED = ("click", "select", "modal_submit")
LOCALES = ("pt-br", "en-us")
SUBMIT = "modal.submit"
MENTION = re.compile(r"<(#|@&|@!?)(\d+)>")
KEYED = re.compile(r"⟨([\w.$-]+)")
FRAME = "setup_frame"


def stripped(node: Any) -> Any:
    """`node` without the fields a run writes anew: every `custom_id`."""
    if isinstance(node, dict):
        return {
            key: stripped(value) for key, value in node.items() if key not in STRIPPED
        }

    if isinstance(node, list):
        return [stripped(item) for item in node]
    return node


def book_screens(
    book_path: Path,
    flow_id: str,
    outputs: Iterable[dict[str, Any]],
    twins: Iterable[str] = (),
) -> dict[int, str | None]:
    """The screen the book at `book_path` names for each event of `outputs`, by the
    event's `seq`, read in the flow of a twin locale (`twins`) when the book has no
    `flow_id`; None for every event while the book has none of them."""
    events = list(outputs)
    book = load_book(book_path) if book_path.exists() else {"flows": {}}
    flows = book["flows"]
    named_in = next((flow for flow in (flow_id, *twins) if flows.get(flow)), flow_id)
    lines = flow_lines(flows.get(named_in) or [])
    named: dict[int, str | None] = {}
    line = 0
    for event in events:
        if not canonical(project([event])):
            continue
        match = LINE.match(lines[line]) if line < len(lines) else None
        named[event["seq"]] = match.group("screen") if match else None
        line += 1
    return named


def strings(node: Any) -> Iterable[str]:
    """Every string of a JSON value, however deep."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)


def mention_names(guild: Any, texts: Iterable[str]) -> dict[str, str]:
    """The name Discord shows for each channel, role and member mention in `texts`,
    as the harness's server knows them; a mention it does not know is left out."""
    channels = {str(item.id): item.name for item in getattr(guild, "text_channels", ())}
    roles = {str(item.id): item.name for item in getattr(guild, "roles", ())}
    members = {
        str(item.id): getattr(item, "display_name", None) or item.name
        for item in getattr(guild, "members", ())
    }
    named: dict[str, str] = {}
    for text in texts:
        for sign, number in MENTION.findall(text):
            pool, shown = (
                (channels, "#")
                if sign == "#"
                else ((roles, "@") if sign == "@&" else (members, "@"))
            )
            if number in pool:
                named[f"<{sign}{number}>"] = f"{shown}{pool[number]}"
    return dict(sorted(named.items()))


def copy_keys(keyer: Any, texts: Iterable[str]) -> list[str]:
    """Every copy key the texts draw, read through the trace's keyer."""
    if keyer is None:
        return []
    return sorted({key for text in texts for key in KEYED.findall(keyer(text))})


def drawn_parts(screen: Any) -> tuple[str | None, list[str], str | None]:
    """The component that drew `screen`, its cards' section kinds in order, and the
    frame it sits in; none of them for a screen that names no component."""
    from app.forms.form.components import Card

    component = getattr(screen, "component", None)
    if not component:
        return None, [], None

    kinds = [
        view.kind
        for item in screen.components
        if isinstance(item, Card)
        for view in item.sections
    ]
    return component, kinds, FRAME if screen.frame is not None else None


def place_of(node: Any, custom_id: str | None, path: str = "") -> str | None:
    """The dotted path of the component whose custom id is `custom_id` in `node`."""
    if custom_id is None:
        return None

    if isinstance(node, dict):
        if node.get("custom_id") == custom_id:
            return path

        for key, value in node.items():
            found = place_of(value, custom_id, f"{path}.{key}" if path else key)
            if found:
                return found
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found = place_of(
                value, custom_id, f"{path}.{index}" if path else str(index)
            )
            if found:
                return found
    return None


def picked_labels(control: Any, values: Iterable[Any]) -> list[str]:
    """The labels of the options `values` names on the select `control`, a value
    no option holds kept as it is."""
    options = control.get("options") if isinstance(control, dict) else None
    labels = {option.get("value"): option.get("label") for option in options or ()}
    return [str(labels.get(value) or value) for value in values]


def node_at(payload: Any, place: str) -> Any:
    """The node at the dotted `place` of `payload`."""
    node = payload
    for step in place.split("."):
        node = node[int(step)] if isinstance(node, list) else node.get(step)
    return node


def reached_by(
    outputs: Iterable[dict[str, Any]], drawn: list[Any]
) -> dict[int, dict[str, Any]]:
    """How each drawn state (numbered from 1) was reached: the click, pick or
    submit before it, the state that showed the control and the control's place."""
    state_of = {item.event["seq"]: number for number, item in enumerate(drawn, start=1)}
    shown: dict[str | None, int] = {}
    modal = 0
    action: dict[str, Any] | None = None
    reached: dict[int, dict[str, Any]] = {}
    for event in outputs:
        number = state_of.get(event["seq"])
        if number is not None:
            if action is not None:
                reached[number] = action
            if event.get("kind") == "modal":
                modal = number
            else:
                shown[event.get("message")] = number
            continue

        if event.get("actor") != "user":
            continue

        action = None
        if event.get("kind") == "modal_submit" and modal:
            action = {
                "by": "submit",
                "from": modal,
                "control": SUBMIT,
                "typed": dict(event.get("fields") or {}),
            }
        elif event.get("kind") in ACTED and event.get("message") in shown:
            origin = shown[event["message"]]
            place = event.get("control")
            action = {"by": event["kind"], "from": origin, "control": place}
            if event["kind"] == "select":
                payload = {"components": drawn[origin - 1].components}
                control = node_at(payload, place) if place else None
                action["values"] = picked_labels(control, event.get("values") or ())
    return reached


def stories_of(
    scenario: Any,
    book_path: Path,
    form: str,
    path: str,
    locale: str,
    trace: Any = None,
    modals: bool = False,
) -> list[dict[str, Any]]:
    """Every message state the path drew, and with `modals` every modal it opened,
    oldest first, as its stories."""
    twins = [f"{path}.{other}" for other in LOCALES if other != locale]
    screens = book_screens(book_path, f"{path}.{locale}", scenario.outputs, twins)
    keyer = trace.keyer() if trace is not None else None
    opened = scenario.store.drawn_modals if modals else []
    drawn = sorted([*scenario.drawn, *opened], key=lambda item: item.event["seq"])
    reached = reached_by(scenario.outputs, drawn)
    stories = []
    for state, item in enumerate(drawn, start=1):
        [event] = canonical(project([item.event]))
        texts = [
            *strings(item.components),
            *strings(item.embeds),
            *strings(event.get("content") or ""),
        ]
        component, kinds, frame = drawn_parts(item.screen)
        shown = {field: event[field] for field in SHOWN if field in event}
        if event.get("kind") == "modal":
            shown["title"] = event["modal"]["title"]
            texts.append(shown["title"])
        story = {
            "form": form,
            "path": path,
            "locale": locale,
            "state": state,
            "screen": screens.get(item.event["seq"]),
            "event": shown,
            "components": stripped(item.components),
            "embeds": stripped(item.embeds),
            "files": {
                name: hashlib.sha256(data).hexdigest()
                for name, data in sorted(item.files.items())
            },
            "component": component,
            "kinds": kinds,
            "frame": frame,
            "copy": copy_keys(keyer, texts),
            "names": mention_names(scenario.guild, texts),
        }
        if state in reached:
            story["reached"] = reached[state]
        stories.append(story)
    return stories


def write_stories(
    folder: Path,
    scenario: Any,
    book_path: Path,
    form: str,
    path: str,
    locale: str,
    trace: Any = None,
    modals: bool = False,
) -> Path:
    """Write the path's stories, with its modals when asked, to
    `folder/<form>/<path>.<locale>.json`."""
    target = folder / form / f"{path}.{locale}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    stories = stories_of(scenario, book_path, form, path, locale, trace, modals)
    text = json.dumps(stories, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    target.write_text(text, encoding="utf-8")
    return target
