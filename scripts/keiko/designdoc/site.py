"""The design site's data, built from the stories of every golden path in both
locales and of every variant of the catalog.

The kit (`docs/design-system/kit.js`) holds every screen and every variant's story
with the payload Discord got, its name in both locales, the copy keys it draws and
the pictures it links, as the site draws them. The play map
(`docs/design-system/play.js`) holds each move a golden path recorded, from the
screen that showed a control, through the control it pressed, to the screens that
followed, which the site's "Jogar" walks. Every picture is linked from the
repository and a step strip is drawn as SVG, so every machine builds the same bytes.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.keiko.designdoc.assets import (
    EMOJI,
    KEIKO,
    PLATFORMS,
    STRIP,
    Assets,
    emoji_in,
    twemoji,
)
from scripts.keiko.designdoc.render import (
    SHOWN_AT,
    Inputs,
    command_names,
    record,
)
from scripts.keiko.designdoc.screens import located
from scripts.keiko.designdoc.source import Plain, Story, locales
from scripts.keiko.designdoc.stories import name
from scripts.keiko.designdoc.writer import Refused

from app.constants import ViewConstants
from app.core import design
from app.core.commands import strict_yaml

TRANSLATIONS = Path(__file__).with_name("translations.pt-br.yml")
TABLED = ("copy", "kinds", "event", "name")
NAMED_BY_COMPONENT = ("panel", "intro")
HEADING = re.compile(r"^#{1,3} (.+)$")
BOLD = re.compile(r"\*\*(.+?)\*\*")
MARKS = re.compile(r"\*\*|__|~~|\|\||`|\\")
MENTION = re.compile(r"<(?:#|@&|@!?)\d+>|<t:\d+(?::\w)?>|<a?:\w+:\d+>")
NAME_LENGTH = 60
CONTROLS = {"click": "button", "select": "select", "submit": "submit"}


class _SiteAssets(Assets):
    """The page's assets, with each step strip drawn as SVG instead of painted."""

    def attachment(self, name: str, digest: str) -> str | None:
        """The key of the file a story attached as `name`."""
        strip = STRIP.fullmatch(name)
        if strip is None:
            return super().attachment(name, digest)

        key = f"s:{name}"
        self.links[key] = strip_svg(int(strip.group(1)), int(strip.group(2)))
        return key


def strip_svg(number: int, count: int) -> str:
    """The step strip of step `number` of `count` as an SVG data URI, drawn on the
    geometry `app/ui/step_strip.py` paints it with."""
    width, height = ViewConstants.STEP_STRIP_SIZE
    radius, middle = 19, height / 2
    span = width - 2 * (radius + 5)
    centres = [radius + 5 + span * index / max(count - 1, 1) for index in range(count)]
    blue, muted = f"#{design.colour('brand')}", f"#{design.colour('muted')}"
    parts = []
    for index, (left, right) in enumerate(zip(centres, centres[1:])):
        fill = blue if index + 2 <= number else muted
        parts.append(
            f'<rect x="{left + radius + 9:.1f}" y="{middle - 1.5:.1f}" '
            f'width="{right - left - 2 * radius - 18:.1f}" height="3" rx="1.5" '
            f'fill="{fill}"/>'
        )

    for step, centre in enumerate(centres, start=1):
        parts.append(_step(step, number, centre, middle, radius, blue, muted))
    drawn = "".join(parts)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">{drawn}</svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def _step(
    step: int,
    number: int,
    centre: float,
    middle: float,
    radius: int,
    blue: str,
    muted: str,
) -> str:
    circle = f'cx="{centre:.1f}" cy="{middle:.1f}"'
    label = (
        f'<text x="{centre:.1f}" y="{middle:.1f}" dy="0.35em" text-anchor="middle" '
        'font-family="Poppins, sans-serif" font-weight="700" font-size="20" '
        'fill="{colour}">{step}</text>'
    )
    if step < number:
        size = 15
        points = (
            (centre - 0.42 * size, middle + 0.02 * size),
            (centre - 0.12 * size, middle + 0.32 * size),
            (centre + 0.44 * size, middle - 0.30 * size),
        )
        line = " ".join(f"{left:.1f},{top:.1f}" for left, top in points)
        return (
            f'<circle {circle} r="{radius}" fill="{blue}"/>'
            f'<polyline points="{line}" fill="none" stroke="#ffffff" '
            'stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    if step == number:
        return (
            f'<circle {circle} r="{radius + 4}" fill="{blue}" fill-opacity="0.27"/>'
            f'<circle {circle} r="{radius}" fill="{blue}"/>'
            + label.format(colour="#ffffff", step=step)
        )
    return (
        f'<circle {circle} r="{radius - 1.5}" fill="none" stroke="{muted}" '
        'stroke-width="3"/>' + label.format(colour="#969aa3", step=step)
    )


def kit(given: Inputs, page: Plain) -> Plain:
    """The kit's data: every golden screen in both locales and every variant's story,
    with the payloads, copy, mention names and pictures the site draws them with."""
    return _Kit(given, page).data()


def emoji_of(given: Inputs, page: Plain) -> set[str]:
    """Every emoji the kit built from `given` shows."""
    return emoji_in(_Kit(given, page).data(drawn=False))


class _Kit:
    def __init__(self, given: Inputs, page: Plain) -> None:
        self.given = given
        self.page = page
        self.tokens = given.catalog.tokens
        self.assets = _SiteAssets()
        self.avatar = self.assets.file("k:default", KEIKO)
        self.payloads: list[Plain] = []
        self.seen: dict[str, int] = {}
        self.media: dict[str, str] = {}
        self.gaps: set[str] = set()
        self.tables: dict[str, list[Any]] = {field: [] for field in TABLED}
        self.indexes: dict[str, dict[str, int]] = {field: {} for field in TABLED}
        self.named = _component_names(given)

    def data(self, drawn: bool = True) -> Plain:
        screens = self.screens()
        stories = self.stories()
        keys = {key for item in (*screens, *stories) for key in item["copy"]}
        keys |= {f"buttons.{button}.label" for button in self.tokens["buttons"]}
        commands = self.commands({item["command"] for item in screens})
        keys |= {
            f"{command['key']}.command.setup.{part}"
            for command in commands
            for part in ("label", "description")
        }
        out: Plain = {
            "locales": list(locales(self.given.stories.items) or ("pt-br", "en-us")),
            "time": SHOWN_AT,
            "catalog": {
                "tokens": self.tokens,
                "components": dict(self.given.catalog.components),
                "flows": dict(self.given.catalog.flows),
                "pt": _translations(),
            },
            "commands": commands,
            "copy": copy_values(keys),
            "names": self.page["names"],
            "screens": [self.tabled(item) for item in screens],
            "stories": [self.tabled(item) for item in stories],
            "tables": self.tables,
            "payloads": self.payloads,
            "media": dict(sorted(self.media.items())),
            "app_emoji": {
                path.stem: self.assets.file(f"a:{path.stem}", path)
                for path in sorted(PLATFORMS.glob("*.png"))
            },
            "avatar": self.avatar,
            "gaps": sorted(set(self.page["gaps"]) | self.gaps),
            "unshown": dict(self.given.stories.unshown),
        }
        if not drawn:
            return out

        out["emoji"] = self.assets.emoji(twemoji(emoji_in(out)))
        out["images"] = dict(sorted(self.assets.links.items()))
        out["animated"] = sorted(
            key for key, link in out["images"].items() if link.endswith(".gif")
        )
        return out

    def screens(self) -> list[Plain]:
        """Every golden state as a screen, the screen its book names read in the
        other locale's flow when its own has none, its name drawn from its payload
        in each locale."""
        golden = sorted(self.given.stories.golden(), key=_place)
        twins: dict[tuple[str, str, int], dict[str, Story]] = {}
        for story in golden:
            twins.setdefault(_spot(story), {})[story["locale"]] = story
        names = {spot: self.names(drawn) for spot, drawn in twins.items()}
        out = []
        for story in golden:
            spot = _spot(story)
            screen = _screen(story, twins[spot])
            base, _, label = screen.partition("+")
            index, media = self.message(story)
            item: Plain = {
                "id": name(story),
                "command": story["form"],
                "form": story["form"],
                "locale": story["locale"],
                "path": story["path"],
                "order": int(story["state"]),
                "screen": base,
                "label": label,
                "name": names[spot],
                "payload": index,
                "copy": sorted(story.get("copy") or ()),
                "component": story.get("component") or "",
                "frame": story.get("frame") or "",
                "kinds": list(story.get("kinds") or ()),
                "event": dict(story.get("event") or {}),
            }
            if media:
                item["media"] = media
            out.append(item)
        return out

    def stories(self) -> list[Plain]:
        """Every variant's story state, with what it shows of its component and the
        part it outlines in its locale."""
        about = self.abouts()
        out = []
        for story in sorted(self.given.stories.variants(), key=_place):
            shows = story["variant"]
            what, focus = about.get(story["story"], ("screen", {}))
            index, media = self.message(story)
            item: Plain = {
                "id": name(story),
                "story": story["story"],
                "form": story["form"],
                "locale": story["locale"],
                "component": shows["component"],
                "variant": shows["name"],
                "state": shows.get("state") or "",
                "order": int(story["state"]),
                "about": what,
                "payload": index,
                "copy": sorted(story.get("copy") or ()),
                "screen_component": story.get("component") or "",
                "frame": story.get("frame") or "",
                "kinds": list(story.get("kinds") or ()),
                "event": dict(story.get("event") or {}),
            }
            if focus.get(story["locale"]):
                item["focus"] = focus[story["locale"]]
            if media:
                item["media"] = media
            out.append(item)
        return out

    def abouts(self) -> dict[str, tuple[str, Plain]]:
        """What each variant story's state shows of its component, and the part it
        outlines in each locale, as the page's data found them."""
        found: dict[str, tuple[str, Plain]] = {}
        for component in self.page["components"]:
            for item in component["stories"]:
                states = self.page["stories"][item["story"]]["states"]
                for shown in item["states"]:
                    state = states[shown["state"]]
                    found[state["screen"]] = (shown["about"], shown["focus"])
        return found

    def message(self, story: Story) -> tuple[int, dict[str, str]]:
        made = record(story, self.tokens, self.assets, self.gaps)
        own = {
            url: key
            for url, key in made.pop("media").items()
            if self.media.setdefault(url, key) != key
        }
        text = json.dumps(made, ensure_ascii=False, sort_keys=True)
        if text not in self.seen:
            self.seen[text] = len(self.payloads)
            self.payloads.append(made)
        return self.seen[text], own

    def names(self, drawn: Mapping[str, Story]) -> dict[str, str]:
        """A screen's name in each locale, from what it draws in that locale, the
        other locale's when it is drawn in one only."""
        found = {locale: _named(story, self.named) for locale, story in drawn.items()}
        first = next(iter(found.values()))
        return {locale: found.get(locale) or first for locale in ("pt-br", "en-us")}

    def commands(self, forms: Iterable[str]) -> list[Plain]:
        """Every command /setup offers, in the declared order, then any other form
        with screens, each named by its /setup label."""
        drawn = set(forms)
        named = command_names()
        keys = [*named, *sorted(drawn - set(named))]
        return [
            {
                "key": key,
                "name": named.get(key) or {"pt-br": key, "en-us": key},
                "setup": True,
                "kit": key in drawn,
            }
            for key in keys
        ]

    def tabled(self, item: Plain) -> Plain:
        """`item` with each of its fields many items share written as its index in
        the table of that field."""
        out = dict(item)
        for field in TABLED:
            if field not in out:
                continue

            text = json.dumps(out[field], ensure_ascii=False, sort_keys=True)
            listed = self.indexes[field]
            if text not in listed:
                listed[text] = len(self.tables[field])
                self.tables[field].append(out[field])
            out[field] = listed[text]
        return out


def play(given: Inputs) -> Plain:
    """The play map: for each command and locale, each screen a path shows by its
    key, the key each path starts on, and every move a path recorded."""
    paths: dict[tuple[str, str], dict[str, list[Story]]] = {}
    golden = sorted(given.stories.golden(), key=_place)
    twins: dict[tuple[str, str, int], dict[str, Story]] = {}
    for story in golden:
        twins.setdefault(_spot(story), {})[story["locale"]] = story
        listed = paths.setdefault((story["form"], story["locale"]), {})
        listed.setdefault(story["path"], []).append(story)
    commands: dict[str, dict[str, Plain]] = {}
    for (form, locale), walks in sorted(paths.items()):
        commands.setdefault(form, {})[locale] = _book(walks, twins)
    return {"commands": commands}


def _book(
    walks: Mapping[str, Sequence[Story]],
    twins: Mapping[tuple[str, str, int], Mapping[str, Story]],
) -> Plain:
    screens: dict[str, Plain] = {}
    starts: dict[str, str] = {}
    moves: dict[str, Plain] = {}
    for path, states in sorted(walks.items()):
        keys: dict[int, str] = {}
        for story in states:
            key = _screen(story, twins[_spot(story)])
            reached = story.get("reached") or {}
            if story["event"].get("kind") == "modal" and reached.get("from") in keys:
                key = f"{key}~{keys[reached['from']]}"
            keys[int(story["state"])] = key
            entry = screens.setdefault(key, {"id": name(story), "paths": []})
            if path not in entry["paths"]:
                entry["paths"].append(path)
        starts[path] = keys[int(states[0]["state"])]
        for move in _moves(states, keys):
            identity = json.dumps(move, ensure_ascii=False, sort_keys=True)
            moves.setdefault(identity, {**move, "paths": []})["paths"].append(path)
    return {
        "screens": {key: screens[key] for key in sorted(screens)},
        "starts": starts,
        "moves": list(moves.values()),
    }


def _moves(states: Sequence[Story], keys: Mapping[int, str]) -> list[Plain]:
    """Each action of a walk with the states it landed on: consecutive states one
    action reached are one move."""
    landed: list[tuple[Plain, list[Story]]] = []
    for story in states:
        reached = story.get("reached")
        if not reached:
            continue

        last = landed[-1] if landed else None
        if last and last[0] == reached and last[1][-1]["state"] == story["state"] - 1:
            last[1].append(story)
        else:
            landed.append((reached, [story]))
    out = []
    for reached, stories in landed:
        if reached["from"] not in keys:
            continue

        action: Plain = {"type": reached["by"]}
        for field in ("values", "typed"):
            if reached.get(field):
                action[field] = reached[field]
        control = reached.get("control")
        out.append(
            {
                "from": keys[reached["from"]],
                "control": {"path": control, "kind": CONTROLS[reached["by"]]}
                if control
                else None,
                "action": action,
                "to": [_landing(story, keys) for story in stories],
            }
        )
    return out


def _landing(story: Story, keys: Mapping[int, str]) -> Plain:
    event = story["event"]
    out: Plain = {"key": keys[int(story["state"])], "kind": event.get("kind") or "edit"}
    if event.get("message"):
        out["msg"] = event["message"]
    if event.get("delete_after"):
        out["after"] = event["delete_after"]
    return out


def _spot(story: Story) -> tuple[str, str, int]:
    return (story["form"], story["path"], int(story["state"]))


def _place(story: Story) -> tuple[str, str, str, int]:
    return (story["form"], story["path"], story["locale"], int(story["state"]))


def _screen(story: Story, twins: Mapping[str, Story]) -> str:
    """The screen the book names for a state, its twin's in the other locale when
    its own flow names none, its number when neither does."""
    named = story.get("screen") or next(
        (twin.get("screen") for twin in twins.values() if twin.get("screen")), None
    )
    return str(named or f"state{story['state']}")


def _named(story: Story, components: Mapping[str, Mapping[str, str]]) -> str:
    """A screen's name from what it draws: a modal's title; the panel and the intro
    by their component; under the setup frame, the subtitle or the first label
    under its title; else its first heading, an embed's title, its first line."""
    locale = story["locale"]
    mentions = story.get("names") or {}
    event = story.get("event") or {}
    if event.get("kind") == "modal":
        return _plain(event.get("title") or "", mentions)

    component = story.get("component") or ""
    if component in NAMED_BY_COMPONENT and component in components:
        return components[component][locale]

    lines = [line for text in _contents(story.get("components")) for line in text]
    headings = [found.group(1) for line in lines if (found := HEADING.match(line))]
    if story.get("frame"):
        if len(headings) > 1:
            return _plain(headings[1], mentions)

        label = next(
            (found.group(1) for line in lines[1:] if (found := BOLD.search(line))), ""
        )
        if label:
            return _plain(label, mentions)
    if headings:
        return _plain(headings[0], mentions)

    for embed in story.get("embeds") or ():
        said = embed.get("title") or (embed.get("author") or {}).get("name")
        if said:
            return _plain(said, mentions)
    shown = [line for line in (event.get("content") or "").split("\n") if line.strip()]
    return _plain((lines or shown or [str(story.get("screen") or "")])[0], mentions)


def _contents(node: Any) -> Iterable[list[str]]:
    if isinstance(node, dict):
        if node.get("type") == 10 and isinstance(node.get("content"), str):
            yield [line for line in node["content"].split("\n") if line.strip()]
        for value in node.values():
            yield from _contents(value)
    elif isinstance(node, list):
        for value in node:
            yield from _contents(value)


def _plain(text: str, mentions: Mapping[str, str]) -> str:
    """`text` without markdown, emoji and raw mentions, cut to a name's length."""
    said = MENTION.sub(lambda found: mentions.get(found.group(0), ""), text)
    said = MARKS.sub("", EMOJI.sub("", said)).lstrip("#>-• ")
    said = " ".join(said.split()).strip(" :")
    if len(said) > NAME_LENGTH:
        said = said[: NAME_LENGTH - 1].rstrip() + "…"
    return said


def _component_names(given: Inputs) -> dict[str, dict[str, str]]:
    """Each component's name in each locale: its catalog name in English and the
    page's translation of it."""
    portuguese = _translations()
    return {
        key: {
            "en-us": spec["name"],
            "pt-br": portuguese.get(spec["name"], spec["name"]),
        }
        for key, spec in given.catalog.components.items()
    }


def copy_values(keys: Iterable[str]) -> dict[str, dict[str, str]]:
    """The words of each copy key in each locale, as the file that writes it holds
    them; a key that writes no text is left out."""
    found = {}
    for key in sorted(set(keys)):
        try:
            found[key] = dict(located(key).values)
        except Refused:
            continue
    return found


def _translations() -> dict[str, str]:
    entries = strict_yaml(TRANSLATIONS.read_text(encoding="utf-8"), TRANSLATIONS.name)
    return {
        str(entry["en"]): str(entry["pt"])
        for entry in entries or ()
        if isinstance(entry, dict) and entry.get("en") and entry.get("pt")
    }
