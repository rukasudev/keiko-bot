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
"""
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from tests.behavioral.harness.golden import LINE, canonical, flow_lines, load_book, project

STRIPPED = ("custom_id",)
SHOWN = ("kind", "message", "ephemeral", "content", "delete_after")
MENTION = re.compile(r"<(#|@&|@!?)(\d+)>")
KEYED = re.compile(r"⟨([\w.$-]+)")
FRAME = "setup_frame"


def stripped(node: Any) -> Any:
    """`node` without the fields a run writes anew: every `custom_id`."""
    if isinstance(node, dict):
        return {key: stripped(value) for key, value in node.items() if key not in STRIPPED}

    if isinstance(node, list):
        return [stripped(item) for item in node]
    return node


def book_screens(book_path: Path, flow_id: str,
                 outputs: Iterable[Dict[str, Any]]) -> Dict[int, Optional[str]]:
    """The screen the book at `book_path` names for each event of `outputs`, by the
    event's `seq`; None for every event while the book has no such flow."""
    events = list(outputs)
    book = load_book(book_path) if book_path.exists() else {"flows": {}}
    lines = flow_lines(book["flows"].get(flow_id) or [])
    named: Dict[int, Optional[str]] = {}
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


def mention_names(guild: Any, texts: Iterable[str]) -> Dict[str, str]:
    """The name Discord shows for each channel, role and member mention in `texts`,
    as the harness's server knows them; a mention it does not know is left out."""
    channels = {str(item.id): item.name for item in getattr(guild, "text_channels", ())}
    roles = {str(item.id): item.name for item in getattr(guild, "roles", ())}
    members = {
        str(item.id): getattr(item, "display_name", None) or item.name
        for item in getattr(guild, "members", ())
    }
    named: Dict[str, str] = {}
    for text in texts:
        for sign, number in MENTION.findall(text):
            pool, shown = (channels, "#") if sign == "#" else (
                (roles, "@") if sign == "@&" else (members, "@"))
            if number in pool:
                named[f"<{sign}{number}>"] = f"{shown}{pool[number]}"
    return dict(sorted(named.items()))


def copy_keys(keyer: Any, texts: Iterable[str]) -> List[str]:
    """Every copy key the texts draw, read through the trace's keyer."""
    if keyer is None:
        return []
    return sorted({key for text in texts for key in KEYED.findall(keyer(text))})


def drawn_parts(screen: Any) -> Tuple[Optional[str], List[str], Optional[str]]:
    """The component that drew `screen`, its cards' section kinds in order, and the
    frame it sits in; none of them for a screen that names no component."""
    from app.forms.form.components import Card

    component = getattr(screen, "component", None)
    if not component:
        return None, [], None

    kinds = [
        view.kind
        for item in screen.components if isinstance(item, Card)
        for view in item.sections
    ]
    return component, kinds, FRAME if screen.frame is not None else None


def stories_of(scenario: Any, book_path: Path, form: str, path: str,
               locale: str, trace: Any = None) -> List[Dict[str, Any]]:
    """Every message state the path drew, oldest first, as its stories."""
    screens = book_screens(book_path, f"{path}.{locale}", scenario.outputs)
    keyer = trace.keyer() if trace is not None else None
    stories = []
    for state, drawn in enumerate(scenario.drawn, start=1):
        [event] = canonical(project([drawn.event]))
        texts = [*strings(drawn.components), *strings(drawn.embeds),
                 *strings(event.get("content") or "")]
        component, kinds, frame = drawn_parts(drawn.screen)
        stories.append({
            "form": form,
            "path": path,
            "locale": locale,
            "state": state,
            "screen": screens.get(drawn.event["seq"]),
            "event": {field: event[field] for field in SHOWN if field in event},
            "components": stripped(drawn.components),
            "embeds": stripped(drawn.embeds),
            "files": {
                name: hashlib.sha256(data).hexdigest()
                for name, data in sorted(drawn.files.items())
            },
            "component": component,
            "kinds": kinds,
            "frame": frame,
            "copy": copy_keys(keyer, texts),
            "names": mention_names(scenario.guild, texts),
        })
    return stories


def write_stories(folder: Path, scenario: Any, book_path: Path, form: str, path: str,
                  locale: str, trace: Any = None) -> Path:
    """Write the path's stories to `folder/<form>/<path>.<locale>.json`."""
    target = folder / form / f"{path}.{locale}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    stories = stories_of(scenario, book_path, form, path, locale, trace)
    text = json.dumps(stories, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    target.write_text(text, encoding="utf-8")
    return target
