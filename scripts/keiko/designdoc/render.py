"""The design page's data: the catalog's foundations, components and flows, every
variant of a component as its story, every golden screen grouped by command, and the
payload of each drawn state, as the JSON the page's template draws; and the same
catalog as text for agents, an index and a text per component."""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from app.core.commands import REPOSITORY, strict_yaml
from scripts.keiko.designdoc.assets import (
    FOLDER,
    KEIKO,
    PLATFORMS,
    Assets,
    emoji_in,
    twemoji,
)
from scripts.keiko.designdoc.source import (
    Catalog,
    Plain,
    Stories,
    Story,
    locales,
    shown,
)
from scripts.keiko.yamldoc.files import Reading, read_file
from scripts.keiko.yamldoc.page import text_file
from scripts.keiko.yamldoc.schema import Model, Schema, read_schema

LANGUAGES = REPOSITORY / "app" / "languages"
VOCABULARY = REPOSITORY / "app" / "forms" / "vocabulary.yml"
GLOBAL = REPOSITORY / "app" / "core" / "global.yml"
COMMANDS = REPOSITORY / "app" / "commands"
SHOWN_AT = 1763155800
STYLES = {"primary": 1, "secondary": 2, "success": 3, "danger": 4}
STYLE_NAMES = {number: name for name, number in STYLES.items()}
PICKED_AT = {
    "step": ("FormFile", "steps"),
    "section": ("CardStep", "sections"),
    "group": ("FormFile", "groups"),
}
SYNTAX = {
    "h2": ("## ", re.compile(r"^## \S")),
    "h3": ("### ", re.compile(r"^### \S")),
    "bold": ("**label**", re.compile(r"^(?:[^\x00-\x7f]\S* )?\*\*[^*]+\*\*")),
    "quote": ("> ", re.compile(r"^> \S")),
    "subtext": ("-# ", re.compile(r"^-# \S")),
    "dash": ("- ", re.compile(r"^- \S")),
    "code_bullets": ("``` • lines ```", re.compile(r"^```[\s\S]*•")),
    "plain": ("plain", re.compile(r"^[A-Za-zÀ-ÿ][^*#>`]{24,}$")),
}
BUILD_ONLY = ("copy", "part", "away")
PICTURED = ("media", "thumbnail", "image", "file")
BLANK = "blank picture:"
FEATURE_BUTTONS = "the feature's own buttons"
TEXT = "design-system.md"
COMPONENT_TEXTS = f"{FOLDER}/components"


@dataclass(frozen=True)
class Inputs:
    """Everything the page is built from."""

    catalog: Catalog
    stories: Stories
    sources: Mapping[str, Path]


def data(inputs: Inputs) -> tuple[Plain, Assets]:
    """The page's data and the files it links."""
    page, assets = _drafted(inputs)
    page["emoji"] = assets.emoji(twemoji(emoji_in(page)))
    page["assets"] = dict(sorted(assets.links.items()))
    return page, assets


def emoji_of(inputs: Inputs) -> set[str]:
    """Every emoji the page built from `inputs` shows."""
    return emoji_in(_drafted(inputs)[0])


def _drafted(inputs: Inputs) -> tuple[Plain, Assets]:
    assets = Assets()
    built = _Build(inputs, assets, assets.file("k:default", KEIKO))
    page = built.page()
    page["gaps"] = _gaps(assets.gaps | built.gaps)
    return page, assets


def _gaps(found: set[str]) -> list[str]:
    """Each gap as a sentence, the pictures drawn blank gathered in one."""
    blank = sorted(gap.removeprefix(BLANK) for gap in found if gap.startswith(BLANK))
    said = sorted(gap for gap in found if not gap.startswith(BLANK))
    if blank:
        said.append(
            f"{len(blank)} pictures Discord loads from a link (a streamer's avatar, a "
            "member's picture, a live's preview) are drawn as grey boxes: "
            + ", ".join(blank)
            + "."
        )
    return said


class _Build:
    def __init__(self, inputs: Inputs, assets: Assets, keiko: str) -> None:
        self.catalog = inputs.catalog
        self.items = inputs.stories.golden()
        self.variant_items = inputs.stories.variants()
        self.unshown = inputs.stories.unshown
        self.sources = inputs.sources
        self.assets = assets
        self.keiko = keiko
        self.locales = locales(self.items) or ("pt-br", "en-us")
        self.gaps: set[str] = set()
        self.payloads: list[Plain] = []
        self.seen: dict[str, int] = {}
        self.copy = _Copy()
        self.owned: dict[str, set[str]] = {}
        self.places: dict[tuple[str, str, str, int], tuple[str, int]] = {}
        self.media: dict[str, str] = {}

    def page(self) -> Plain:
        stories = self.stories()
        variants = self.variant_stories()
        self.owned = self.owned_keys(stories)
        components = [
            self.component(name, spec, stories, variants)
            for name, spec in sorted(
                self.catalog.components.items(),
                key=lambda pair: (pair[1]["name"], pair[0]),
            )
        ]
        return {
            "locales": list(self.locales),
            "time": SHOWN_AT,
            "names": self.names(),
            "commands": self.commands(stories),
            "foundations": self.foundations(),
            "components": components,
            "flows": self.flows(stories, components),
            "styles": self.catalog.styles,
            "screens": self.screens(stories),
            "stories": {story["id"]: _public(story) for story in (*stories, *variants)},
            "app_emoji": {
                path.stem: self.assets.file(f"a:{path.stem}", path)
                for path in sorted(PLATFORMS.glob("*.png"))
            },
            "avatar": self.keiko,
            "sources": {key: shown(path) for key, path in sorted(self.sources.items())},
            "payloads": self.payloads,
            "media": dict(sorted(self.media.items())),
        }

    def stories(self) -> list[Plain]:
        groups: dict[tuple[str, str], dict[str, Plain]] = {}
        for story in self.items:
            screen = story.get("screen") or f"{story['path']}#{story['state']}"
            base = screen.split("+", 1)[0]
            states = groups.setdefault((story["form"], base), {})
            state = states.setdefault(
                screen,
                {
                    "screen": screen,
                    "label": screen.split("+", 1)[1] if "+" in screen else "base",
                    "path": story["path"],
                    "component": story.get("component") or "",
                    "kinds": list(story.get("kinds") or ()),
                    "frame": story.get("frame") or "",
                    "copy": sorted(story.get("copy") or ()),
                    "locales": {},
                },
            )
            if story["locale"] not in state["locales"]:
                state["locales"][story["locale"]] = self.message(story)
            index = list(states).index(screen)
            self.places[_place(story)] = (f"{story['form']}/{base}", index)
        return [
            {
                "id": f"{form}/{base}",
                "form": form,
                "screen": base,
                "states": list(states.values()),
            }
            for (form, base), states in sorted(groups.items())
        ]

    def variant_stories(self) -> list[Plain]:
        """Every variant's story, its states in the order they were shot, each with
        the payload it is drawn with in each locale."""
        groups: dict[str, Plain] = {}
        for record in self.variant_items:
            shows = record["variant"]
            name = f"{shows['component']}.{shows['name']}"
            story = groups.setdefault(
                name,
                {
                    "id": name,
                    "form": record["form"],
                    "screen": shows["name"],
                    "component": shows["component"],
                    "variant": shows["name"],
                    "states": {},
                },
            )
            state = story["states"].setdefault(
                record["story"],
                {
                    "screen": record["story"],
                    "label": shows["state"] or shows["name"],
                    "path": record["path"],
                    "component": record.get("component") or "",
                    "kinds": list(record.get("kinds") or ()),
                    "frame": record.get("frame") or "",
                    "copy": sorted(record.get("copy") or ()),
                    "order": int(record["state"]),
                    "part": {},
                    "away": shows.get("away") or "",
                    "locales": {},
                },
            )
            state["locales"].setdefault(record["locale"], self.message(record))
            if shows.get("part"):
                state["part"][record["locale"]] = list(shows["part"])
        out = []
        for name, story in sorted(groups.items()):
            states = sorted(story["states"].values(), key=lambda item: item["order"])
            out.append(
                {
                    **story,
                    "states": [
                        {key: value for key, value in state.items() if key != "order"}
                        for state in states
                    ],
                }
            )
        return out

    def names(self) -> dict[str, dict[str, str]]:
        found: dict[str, dict[str, str]] = {locale: {} for locale in self.locales}
        for story in (*self.items, *self.variant_items):
            found[story["locale"]].update(story.get("names") or {})
        return {locale: dict(sorted(names.items())) for locale, names in found.items()}

    def owned_keys(self, stories: Sequence[Plain]) -> dict[str, set[str]]:
        """The copy keys only one component names, each drawn on fewer than half of
        the screens: the evidence that a screen with no structure shows it."""
        named: dict[str, set[str]] = {}
        for component, spec in self.catalog.components.items():
            for key in _copy_keys(spec):
                if not key.startswith("buttons."):
                    named.setdefault(key, set()).add(component)
        states = [state for story in stories for state in story["states"]]
        owned: dict[str, set[str]] = {}
        for key, components in named.items():
            drawn = sum(1 for state in states if _draws(state["copy"], key))
            if len(components) == 1 and drawn * 2 < len(states):
                owned.setdefault(next(iter(components)), set()).add(key)
        return owned

    def matches(self, name: str, state: Plain) -> bool:
        """Whether the screen of `state` shows the component `name`: by its id, by
        the step or section type a form picks it with, or, for a component no type
        picks alone, by the copy only it draws."""
        if name in (state["component"], state["frame"]) or name in state["kinds"]:
            return True

        steps, sections = _picked_types(self.catalog.components[name])
        if steps or sections:
            return state["component"] in steps or bool(sections & set(state["kinds"]))
        return any(_draws(state["copy"], key) for key in self.owned.get(name, ()))

    def message(self, story: Story) -> int:
        made = record(story, self.catalog.tokens, self.assets, self.gaps)
        own = {
            url: key
            for url, key in made.pop("media").items()
            if self.media.setdefault(url, key) != key
        }
        if own:
            made["media"] = own
        text = json.dumps(made, ensure_ascii=False, sort_keys=True)
        if text not in self.seen:
            self.seen[text] = len(self.payloads)
            self.payloads.append(made)
        return self.seen[text]

    def foundations(self) -> Plain:
        tokens = self.catalog.tokens
        return {
            "colours": [
                {"name": name, "hex": colour["hex"], "use": colour["use"]}
                for name, colour in tokens["colours"].items()
            ],
            "platforms": [
                {"name": name, "hex": colour["hex"], "use": colour["use"]}
                for name, colour in tokens["platforms"].items()
            ],
            "paint": [
                {"name": name, "hex": colour["hex"], "use": colour["use"]}
                for name, colour in tokens["paint"].items()
            ],
            "pictures": self.pictures(tokens["pictures"]),
            "text": self.text_roles(tokens["text"]),
            "markdowns": list(SYNTAX),
            "buttons": self.buttons(tokens["buttons"]),
            "signs": [
                {"name": name, "emoji": sign} for name, sign in tokens["signs"].items()
            ],
            "budgets": [
                {"name": name, "value": value}
                for name, value in tokens["budgets"].items()
            ],
            "rules": [_rule(rule) for rule in tokens["rules"]],
        }

    def pictures(self, pictures: Mapping[str, Plain]) -> list[Plain]:
        out = []
        for name, picture in pictures.items():
            local = name == "default"
            if not local:
                self.gaps.add(
                    f"Keiko's {name} picture has no local file, so the renders draw "
                    "the default corgi in its place."
                )
            out.append(
                {
                    "name": name,
                    "use": picture["use"],
                    "file": picture["url"].split("?")[0].rsplit("/", 1)[-1],
                    "local": local,
                    "asset": self.keiko if local else "",
                }
            )
        return out

    def text_roles(self, roles: Mapping[str, str]) -> list[Plain]:
        """Each text role with its markdown and a sample of it in each locale: the
        first line a golden screen writes in that markdown with the words of a copy
        key the role's parts name, from one screen drawn in both locales when one
        has it; a role whose parts name no key takes the first line in its markdown
        that no other role of that markdown claims."""
        screens = self.screen_lines()
        keys = self.role_keys()
        out = []
        for role, markdown in roles.items():
            syntax, pattern = SYNTAX[markdown]
            others = [
                key
                for other, written in roles.items()
                if other != role and written == markdown
                for key in keys.get(other, ())
            ]
            own = keys.get(role, [])
            samples = self.sampled(screens, pattern, own, others) if own else {}
            if not any(samples.values()):
                samples = self.sampled(screens, pattern, [], others)
            out.append(
                {
                    "role": role,
                    "markdown": markdown,
                    "syntax": syntax,
                    "samples": samples,
                }
            )
        return out

    def sampled(
        self,
        screens: Mapping[tuple[str, str, int], Mapping[str, Sequence[str]]],
        pattern: re.Pattern[str],
        own: Sequence[str],
        others: Sequence[str],
    ) -> dict[str, str]:
        def fits(line: str, locale: str) -> bool:
            if not pattern.search(line):
                return False

            if own:
                return any(self.copy.said(key, locale, line) for key in own)
            return not any(self.copy.said(key, locale, line) for key in others)

        first: dict[str, str] = {}
        for _place, drawn in sorted(screens.items()):
            found = {
                locale: next((line for line in lines if fits(line, locale)), "")
                for locale, lines in drawn.items()
            }
            if all(found.get(locale) for locale in self.locales):
                return {locale: found[locale] for locale in self.locales}

            if not first and found.get(self.locales[0]):
                first = found
        return {locale: first.get(locale, "") for locale in self.locales}

    def role_keys(self) -> dict[str, list[str]]:
        """The copy keys the parts of each text role name, in the catalog's order."""
        keys: dict[str, list[str]] = {}
        for _name, spec in sorted(self.catalog.components.items()):
            for slot in spec["anatomy"]:
                if slot["role"]:
                    named = keys.setdefault(slot["role"], [])
                    named += [key for key in slot["copy_keys"] if key not in named]
        return keys

    def screen_lines(self) -> dict[tuple[str, str, int], dict[str, list[str]]]:
        """The lines of every golden screen, by its form, path and state, in each
        locale it is drawn in."""
        found: dict[tuple[str, str, int], dict[str, list[str]]] = {}
        for story in self.items:
            lines = found.setdefault(
                (story["form"], story["path"], int(story["state"])), {}
            ).setdefault(story["locale"], [])
            for content in _contents(story.get("components") or []):
                lines.extend(_units(content))
        return found

    def buttons(self, looks: Mapping[str, Plain]) -> list[Plain]:
        drawn = self.drawn_buttons()
        overrides: dict[str, list[Plain]] = {}
        for component, spec in sorted(self.catalog.components.items()):
            for row, buttons in spec["rows"].items():
                for button in buttons:
                    if button["style"] is not None or button["emoji"] is not None:
                        overrides.setdefault(button["name"], []).append(
                            {
                                "component": component,
                                "row": row,
                                "style": button["style"]
                                or looks[button["name"]]["style"],
                                "emoji": looks[button["name"]]["emoji"]
                                if button["emoji"] is None
                                else button["emoji"],
                            }
                        )
        return [
            {
                "name": name,
                "label": self.copy.label(name),
                "style": look["style"],
                "emoji": look["emoji"],
                "overrides": overrides.get(name, []),
                "drawn": drawn.get(name, []),
            }
            for name, look in sorted(looks.items())
        ]

    def drawn_buttons(self) -> dict[str, list[Plain]]:
        by_label = {
            (locale, words[locale]): name
            for name in self.catalog.tokens["buttons"]
            if (words := self.copy.label(name))
            for locale in self.locales
        }
        counted: Counter[tuple[str, str, str]] = Counter()
        for story in self.items:
            for button in _buttons(story.get("components") or []):
                name = by_label.get((story["locale"], button.get("label") or ""))
                if name:
                    emoji = (button.get("emoji") or {}).get("name") or ""
                    style = STYLE_NAMES.get(button.get("style", 2), "secondary")
                    counted[(name, style, emoji)] += 1
        found: dict[str, list[Plain]] = {}
        for (name, style, emoji), count in sorted(counted.items()):
            found.setdefault(name, []).append(
                {"style": style, "emoji": emoji, "count": count}
            )
        return found

    def component(
        self,
        name: str,
        spec: Plain,
        stories: Sequence[Plain],
        variants: Sequence[Plain],
    ) -> Plain:
        looks = self.catalog.tokens["buttons"]
        rows = [
            {
                "name": row,
                "buttons": [self.row_button(button, looks) for button in buttons],
            }
            for row, buttons in spec["rows"].items()
        ]
        appears = [
            drawn for story in stories if (drawn := self.shows(name, story)) is not None
        ]
        own = {
            story["variant"]: story for story in variants if story["component"] == name
        }
        return {
            "id": name,
            "name": spec["name"],
            "summary": spec["summary"],
            "use_for": spec["use_for"],
            "picked_by": [
                {**pick, "says": _picked(pick)} for pick in spec["picked_by"]
            ],
            "engine": spec["engine"],
            "drawn_by": list(spec["drawn_by"]),
            "accent": spec["accent"],
            "picture": spec["picture"],
            "anatomy": [dict(slot) for slot in spec["anatomy"]],
            "rows": rows,
            "variants": self.variants(name, spec, own),
            "options": self.options(spec["picked_by"]),
            "examples": self.examples(spec["picked_by"]),
            "copy": [
                {"key": key, "values": self.copy.values(key)}
                for key in _copy_keys(spec)
            ],
            "rules": [_rule(rule) for rule in spec["rules"]],
            "do": list(spec["do"]),
            "dont": list(spec["dont"]),
            "in_code": spec["in_code"],
            "questions": list(spec["questions"]),
            "stories": [
                self.focused(name, own[variant])
                for variant in spec["variants"]
                if variant in own
            ],
            "screens": appears,
            "source": shown(self.sources[f"component:{name}"])
            if f"component:{name}" in self.sources
            else "",
        }

    def row_button(self, button: Plain, looks: Mapping[str, Plain]) -> Plain:
        if button["feature"]:
            return {
                "name": "",
                "label": None,
                "style": "",
                "emoji": "",
                "own": False,
                "feature": True,
                "says": button["says"],
            }

        look = looks.get(button["name"])
        whole = button["style"] is not None and button["emoji"] is not None
        if look is None and not whole:
            self.gaps.add(
                f"A row names the button {button['name']}, which has no look."
            )
        if look is None:
            look = {"style": "secondary", "emoji": ""}
        return {
            "name": button["name"],
            "label": self.copy.label(button["name"]),
            "style": button["style"] or look["style"],
            "emoji": look["emoji"] if button["emoji"] is None else button["emoji"],
            "own": button["style"] is not None or button["emoji"] is not None,
            "feature": button["feature"],
            "says": button["says"],
        }

    def variants(
        self, component: str, spec: Plain, stories: Mapping[str, Plain]
    ) -> list[Plain]:
        models = [model for pick in spec["picked_by"] if (model := _picked_model(pick))]
        return [
            {
                "name": name,
                "says": variant["says"],
                "story": stories[name]["id"] if name in stories else None,
                "unshown": self.unshown.get(f"{component}.{name}", ""),
                "keys": [
                    {"key": key, "says": _key_says(key, models)}
                    for key in variant["keys"]
                ],
                "facts": [
                    {"fact": fact, "says": _fact_says(fact)}
                    for fact in variant["facts"]
                ],
            }
            for name, variant in spec["variants"].items()
        ]

    def options(self, picks: Sequence[Plain]) -> list[Plain]:
        out = []
        for pick in picks:
            model = _picked_model(pick)
            if model is None:
                continue
            out.append(
                {
                    "model": model.name,
                    "key": pick["key"],
                    "reference": text_file(_schema_of(pick)),
                }
            )
        return out

    def examples(self, picks: Sequence[Plain]) -> list[Plain]:
        found: list[Plain] = []
        for pick in picks:
            reading = _forms()
            if pick["type"] and pick["at"] in ("step", "section"):
                kinds = _kinds_name(pick["at"])
                places = [
                    (tag.path, tag.line, tag.snippet)
                    for tag in reading.tags
                    if tag.kinds == kinds and tag.value == pick["type"]
                ]
            else:
                model = _picked_model(pick)
                places = [
                    (use.path, use.line, use.snippet)
                    for use in reading.uses
                    if model and use.model == model.name and use.field == pick["key"]
                ]
            files: set[str] = set()
            for path, line, snippet in sorted(places):
                if path not in files:
                    files.add(path)
                    found.append({"file": path, "line": line, "snippet": snippet})
        return found

    def shows(self, name: str, story: Plain) -> Plain | None:
        """The golden screen `story` and the index of each of its states that shows
        the component `name`, None when none does."""
        states = [
            index
            for index, state in enumerate(story["states"])
            if self.matches(name, state)
        ]
        return {"story": story["id"], "states": states} if states else None

    def focused(self, name: str, story: Plain) -> Plain:
        """A variant's story as its component lists it: every state with what it shows
        of the component, outlined where it is one part of the screen, and the state
        the story opens on, the first that shows the component."""
        states = [
            {"state": index, **self.about(name, state)}
            for index, state in enumerate(story["states"])
        ]
        lead = next((item["state"] for item in states if item["about"] != "away"), 0)
        return {"story": story["id"], "lead": lead, "states": states}

    def about(self, name: str, state: Plain) -> Plain:
        """What `state` shows of the component `name`: the whole screen it draws, the
        frame around the screen, the part its story names (outlined in each locale), a
        message or a modal of its own, or nothing, with the story's reason."""
        if state["component"] == name:
            return {"about": "screen", "focus": {}}

        if state["frame"] == name:
            return {"about": "frame", "focus": {}}

        if not state["component"] and not state["away"]:
            first = self.payloads[next(iter(state["locales"].values()))]["payload"]
            return {"about": "modal" if "modal" in first else "message", "focus": {}}

        if state["part"]:
            focus = {}
            for locale, message in state["locales"].items():
                payload = self.payloads[message]["payload"]
                place = located(state["part"].get(locale) or (), payload)
                if place:
                    focus[locale] = place
            return {"about": "part", "focus": focus}
        return {"about": "away", "focus": {}, "why": state["away"]}

    def flows(
        self, stories: Sequence[Plain], components: Sequence[Plain]
    ) -> list[Plain]:
        """Every flow with each step drawn by the golden screen that meets it in the
        walk that meets most of them, else by the first golden screen that shows its
        component, else by the first story of the component; a step none draws says
        why."""
        states = {story["id"]: story["states"] for story in stories}
        listed = {component["id"]: component for component in components}
        walks: dict[tuple[str, str], list[tuple[str, int]]] = {}
        for story in self.items:
            if story["locale"] == self.locales[0]:
                walks.setdefault((story["form"], story["path"]), []).append(
                    self.places[_place(story)]
                )
        out = []
        for name, flow in self.catalog.flows.items():
            wanted = [step["component"] for step in flow["steps"]]
            found = self.walked(wanted, walks, states)
            steps = []
            for step, place in zip(flow["steps"], found):
                owner = listed.get(step["component"]) or {"stories": [], "variants": []}
                if place is None:
                    place = self.first(step["component"], stories)
                if place is None and owner["stories"]:
                    lead = owner["stories"][0]
                    place = (lead["story"], lead["lead"])
                why = "; ".join(
                    variant["unshown"]
                    for variant in owner["variants"]
                    if variant["unshown"]
                )
                steps.append(
                    {
                        "says": step["says"],
                        "component": step["component"],
                        "story": place[0] if place else None,
                        "state": place[1] if place else None,
                        "why": "" if place else why,
                    }
                )
            out.append(
                {
                    "id": name,
                    "name": flow["name"],
                    "summary": flow["summary"],
                    "steps": steps,
                    "rules": [_rule(rule) for rule in flow["rules"]],
                }
            )
        return out

    def walked(
        self,
        wanted: Sequence[str],
        walks: Mapping[tuple[str, str], Sequence[tuple[str, int]]],
        states: Mapping[str, Sequence[Plain]],
    ) -> list[tuple[str, int] | None]:
        """The golden path that meets the most of `wanted` in order, as the state it
        meets each one at."""
        best: list[tuple[str, int] | None] = [None] * len(wanted)
        top = 0
        for _walk, places in sorted(walks.items()):
            met: list[tuple[str, int] | None] = []
            position = 0
            for component in wanted:
                index = next(
                    (
                        index
                        for index in range(position, len(places))
                        if self.matches(
                            component, states[places[index][0]][places[index][1]]
                        )
                    ),
                    None,
                )
                met.append(places[index] if index is not None else None)
                position = index + 1 if index is not None else position
            count = sum(1 for place in met if place is not None)
            if count > top:
                best, top = met, count
        return best

    def first(self, name: str, stories: Sequence[Plain]) -> tuple[str, int] | None:
        for story in stories:
            for index, state in enumerate(story["states"]):
                if self.matches(name, state):
                    return story["id"], index
        return None

    def screens(self, stories: Sequence[Plain]) -> list[Plain]:
        forms: dict[str, list[str]] = {}
        for story in stories:
            forms.setdefault(story["form"], []).append(story["id"])
        return [{"form": form, "stories": ids} for form, ids in sorted(forms.items())]

    def commands(self, stories: Sequence[Plain]) -> dict[str, Plain]:
        named = _command_names()
        return {
            form: named.get(form, {locale: form for locale in self.locales})
            for form in sorted({story["form"] for story in stories})
        }


def record(story: Story, tokens: Plain, assets: Assets, gaps: set[str]) -> Plain:
    """One drawn state as the renderer reads it: the payload Discord got, whether only
    the admin sees it, and the key of each picture it names."""
    event = story.get("event") or {}
    payload: Plain = {}
    if event.get("kind") == "modal":
        payload["modal"] = {
            "title": event.get("title", ""),
            "components": story.get("components") or [],
        }
    else:
        if event.get("content"):
            payload["content"] = event["content"]
        if story.get("embeds"):
            payload["embeds"] = story["embeds"]
        if story.get("components"):
            payload["components"] = story["components"]
    return {
        "payload": payload,
        "ephemeral": bool(event.get("ephemeral")),
        "media": _media(payload, story.get("files") or {}, tokens, assets, gaps),
    }


def _media(
    payload: Plain,
    files: Mapping[str, str],
    tokens: Plain,
    assets: Assets,
    gaps: set[str],
) -> dict[str, str]:
    pictures = {picture["url"] for picture in tokens["pictures"].values()}
    found: dict[str, str] = {}
    for url in sorted(_urls(payload)):
        if url.startswith("attachment://"):
            name = url[len("attachment://") :]
            key = assets.attachment(name, files.get(name, ""))
            if key:
                found[url] = key
        elif url in pictures:
            found[url] = assets.file("k:default", KEIKO)
        else:
            gaps.add(f"{BLANK}{url.split('?')[0]}")
    return found


class _Copy:
    """The words of copy keys as their files write them, in each locale."""

    def __init__(self) -> None:
        self.cache: dict[str, Any] = {}

    def node(self, key: str) -> Any:
        head, _, rest = key.partition(".")
        if head == "vocabulary":
            document = self.file(VOCABULARY)
        elif (LANGUAGES / f"{head}.yml").exists():
            document = self.file(LANGUAGES / f"{head}.yml")
        elif head in _command_folders():
            document = self.file(_command_folders()[head] / "copy.yml")
        else:
            return None

        for part in rest.split("."):
            if not isinstance(document, dict) or part not in document:
                return None

            document = document[part]
        return document

    def file(self, path: Path) -> Any:
        key = str(path)
        if key not in self.cache:
            self.cache[key] = strict_yaml(path.read_text(encoding="utf-8"), path.name)
        return self.cache[key]

    def values(self, key: str) -> dict[str, str] | None:
        """The words of `key` in each locale, a block's texts one per line."""
        node = self.node(key)
        if node is None:
            return None

        texts = list(_texts(node, ""))
        if not texts:
            return None

        if len(texts) == 1 and not texts[0][0]:
            return dict(texts[0][1])

        locales = sorted({locale for _, words in texts for locale in words})
        return {
            locale: "\n".join(
                f"{name}: {words.get(locale, '')}" for name, words in texts
            )
            for locale in locales
        }

    def words(self, key: str, locale: str) -> list[str]:
        """The literal pieces of `key` in `locale`, its tokens left out."""
        node = self.node(key)
        if node is None:
            return []
        return [
            piece.strip()
            for _, words in _texts(node, "")
            for piece in re.split(r"\$\{[^}]*\}|\$\w+", words.get(locale, ""))
            if piece.strip()
        ]

    def said(self, key: str, locale: str, line: str) -> bool:
        """Whether `line` shows a literal piece of `key` in `locale`, three letters
        or more."""
        return any(piece in line for piece in self.words(key, locale) if len(piece) > 2)

    def label(self, name: str) -> dict[str, str] | None:
        """The label of the button `name` of buttons.yml in each locale."""
        node = self.node(f"buttons.{name}.label")
        return dict(node) if isinstance(node, dict) else None


def _texts(node: Any, prefix: str) -> Iterator[tuple[str, dict[str, str]]]:
    if (
        isinstance(node, dict)
        and node
        and all(re.fullmatch(r"[a-z]{2}-[a-z]{2}", str(key)) for key in node)
    ):
        yield prefix, {str(key): str(value) for key, value in node.items()}
        return

    if isinstance(node, dict):
        for key, value in node.items():
            yield from _texts(value, f"{prefix}.{key}" if prefix else str(key))


@cache
def _command_folders() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for init in sorted(COMMANDS.glob("*/__init__.py")):
        tree = ast.parse(init.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Command":
                for keyword in node.keywords:
                    if keyword.arg == "key" and isinstance(keyword.value, ast.Constant):
                        found[str(keyword.value.value)] = init.parent
    return found


def command_folders() -> dict[str, Path]:
    """The folder of every command, by the key its `COMMAND` declares."""
    return dict(_command_folders())


def command_names() -> dict[str, dict[str, str]]:
    """The /setup label of every command that has one, by its key, in the order
    `app/commands/__init__.py` lists the commands."""
    tree = ast.parse((COMMANDS / "__init__.py").read_text(encoding="utf-8"))
    listed = [
        element.value.id
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign | ast.Assign)
        and isinstance(node.value, ast.Tuple)
        for element in node.value.elts
        if isinstance(element, ast.Attribute) and isinstance(element.value, ast.Name)
    ]
    keys = {folder.name: key for key, folder in _command_folders().items()}
    named = _command_names()
    order = [keys[folder] for folder in listed if keys.get(folder) in named]
    return {key: named[key] for key in [*order, *sorted(set(named) - set(order))]}


@cache
def _command_names() -> dict[str, dict[str, str]]:
    found = {}
    for key, folder in _command_folders().items():
        copy = folder / "copy.yml"
        if not copy.exists():
            continue
        document = strict_yaml(copy.read_text(encoding="utf-8"), copy.name)
        label = ((document.get("command") or {}).get("setup") or {}).get("label")
        if isinstance(label, dict):
            found[key] = {str(locale): str(text) for locale, text in label.items()}
    return found


def _schema_of(pick: Mapping[str, Any]) -> str:
    return "copy.yml" if pick["at"] == "response" else "form.yml"


def _kinds_name(address: str) -> str:
    owner, field_name = PICKED_AT[address]
    schema = _schema("form.yml")
    field = schema.models[owner].field(field_name)
    assert field is not None
    target = schema.target(field.shape)
    assert target is not None
    return target.name


@cache
def _schema(kind: str) -> Schema:
    if kind == "copy.yml":
        from app.core.copy_schema import CommandCopy

        return read_schema(CommandCopy)

    from app.forms.form.form_yaml import FormFile

    return read_schema(FormFile)


def _picked_model(pick: Mapping[str, Any]) -> Model | None:
    schema = _schema(_schema_of(pick))
    if pick["at"] == "response":
        return schema.models.get("Response")

    if pick["at"] == "group":
        return schema.models.get("PanelGroupSpec")

    kinds = schema.kinds.get(_kinds_name(pick["at"]))
    member = kinds.member(pick["type"]) if kinds else None
    return schema.models[member.model] if member else None


def _picked(pick: Mapping[str, Any]) -> str:
    address = pick["at"]
    if pick["type"]:
        where = {"step": "a form's `steps`", "section": "a card's `sections`"}.get(
            address, address
        )
        return f"`type: {pick['type']}` in {where}"

    where = {
        "group": "a root group",
        "response": "a Response block of a copy file",
    }.get(address, address)
    return f"`{pick['key']}` on {where}"


def _key_says(key: str, models: Sequence[Model]) -> str:
    for model in [*models, *(_schema("form.yml").models.values())]:
        field = model.field(key)
        if field is not None and field.description:
            return f"{model.name}.{key}: {field.description}"
    return ""


def _fact_says(fact: str) -> str:
    return _facts().get(fact, "")


@cache
def _facts() -> dict[str, str]:
    document = strict_yaml(GLOBAL.read_text(encoding="utf-8"), GLOBAL.name)
    return {
        f"global.facts.{name}": str(spec.get("description", ""))
        for name, spec in (document.get("facts") or {}).items()
    }


@cache
def _forms() -> Reading:
    reading = Reading()
    schema = _schema("form.yml")
    for path in sorted(COMMANDS.glob("*/form.yml")):
        relative = path.relative_to(REPOSITORY).as_posix()
        reading.extend(read_file(schema, path.read_text(encoding="utf-8"), relative))
    return reading


def _copy_keys(spec: Plain) -> list[str]:
    keys = list(spec["copy_keys"])
    for slot in spec["anatomy"]:
        keys += [key for key in slot["copy_keys"] if key not in keys]
    return keys


def _picked_types(spec: Plain) -> tuple[set[str], set[str]]:
    """The step types and the section types that alone pick a component."""
    steps = {pick["type"] for pick in spec["picked_by"] if pick["at"] == "step"}
    sections = {pick["type"] for pick in spec["picked_by"] if pick["at"] == "section"}
    keyed = {pick["type"] for pick in spec["picked_by"] if pick["key"]}
    return steps - keyed - {""}, sections - keyed - {""}


def _draws(drawn: Sequence[str], key: str) -> bool:
    return any(item == key or item.startswith(f"{key}.") for item in drawn)


def _place(story: Story) -> tuple[str, str, str, int]:
    return (story["form"], story["path"], story["locale"], int(story["state"]))


def _public(story: Plain) -> Plain:
    """A page story without what only the build reads."""
    return {
        **story,
        "states": [
            {key: value for key, value in state.items() if key not in BUILD_ONLY}
            for state in story["states"]
        ],
    }


def _rule(rule: Plain) -> Plain:
    return {"says": rule["says"], "pinned_by": list(rule["pinned_by"])}


def _urls(node: Any, found: set[str] | None = None, parent: str = "") -> set[str]:
    """The link of every picture and file of a payload: a link a button or a title
    opens is no picture."""
    found = set() if found is None else found
    if isinstance(node, dict):
        for key, value in node.items():
            pictured = key == "url" and parent in PICTURED
            linked = pictured or key in ("icon_url", "proxy_url")
            if isinstance(value, str) and linked:
                found.add(value)
            else:
                _urls(value, found, key)
    elif isinstance(node, list):
        for value in node:
            _urls(value, found, parent)
    return found


def _contents(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        if node.get("type") == 10 and isinstance(node.get("content"), str):
            yield node["content"]
        for value in node.values():
            yield from _contents(value)
    elif isinstance(node, list):
        for value in node:
            yield from _contents(value)


def _units(content: str) -> Iterator[str]:
    """The lines of a text, a code block kept whole."""
    block: list[str] = []
    for line in content.split("\n"):
        if block:
            block.append(line)
            if line.rstrip().endswith("```"):
                yield "\n".join(block)
                block = []
        elif line.startswith("```") and not (
            len(line) > 3 and line.rstrip().endswith("```")
        ):
            block = [line]
        else:
            yield line
    if block:
        yield "\n".join(block)


def _buttons(node: Any) -> Iterator[Plain]:
    if isinstance(node, dict):
        if node.get("type") == 2:
            yield node
        for value in node.values():
            yield from _buttons(value)
    elif isinstance(node, list):
        for value in node:
            yield from _buttons(value)


def located(needles: Sequence[str], payload: Plain) -> list[int] | None:
    """Where the texts `needles` sit in `payload`: its container and the first and
    last child of the shortest run of its blocks that shows every one, or else the
    one component outside a container that shows them (a row of buttons)."""
    items = payload.get("components") or []
    if not needles:
        return None

    for index, item in enumerate(items):
        if item.get("type") != 17:
            continue
        children = item.get("components") or []
        blocks = _blocks(children)
        texts = ["\n".join(_said(children[start : end + 1])) for start, end in blocks]
        found = [
            next(
                (position for position, text in enumerate(texts) if needle in text),
                None,
            )
            for needle in needles
        ]
        if None not in found:
            numbers = [position for position in found if position is not None]
            start, end = blocks[min(numbers)][0], blocks[max(numbers)][1]
            return [index, *_trimmed(children, start, end)]
    for index, item in enumerate(items):
        said = "\n".join(_said([item]))
        if item.get("type") != 17 and all(needle in said for needle in needles):
            return [index]
    return None


def _trimmed(children: Sequence[Plain], start: int, end: int) -> tuple[int, int]:
    """The run without a leading subtitle, when the run holds more than it."""
    first = children[start]
    content = first.get("content") if first.get("type") == 10 else None
    if end > start and isinstance(content, str) and content.startswith("## "):
        return start + 1, end
    return start, end


def _blocks(children: Sequence[Plain]) -> list[tuple[int, int]]:
    """The runs of a container's children between its separators, first and last
    index of each."""
    blocks: list[tuple[int, int]] = []
    start = 0
    for index, child in enumerate([*children, {"type": 14}]):
        if child.get("type") == 14:
            if index > start:
                blocks.append((start, index - 1))
            start = index + 1
    return blocks


def _said(children: Iterable[Plain]) -> Iterator[str]:
    """Every text a part of a card shows: its texts, its buttons' labels, its selects'
    placeholders and options."""
    for child in children:
        yield from _contents(child)
        for button in _buttons(child):
            if button.get("label"):
                yield button["label"]
        for select in _selects(child):
            if select.get("placeholder"):
                yield select["placeholder"]
            for option in select.get("options") or ():
                yield option.get("label") or ""


def _selects(node: Any) -> Iterator[Plain]:
    if isinstance(node, dict):
        if node.get("type") in (3, 5, 6, 7, 8):
            yield node
        for value in node.values():
            yield from _selects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _selects(value)


def markdown(page: Plain) -> dict[str, str]:
    """The catalog as text for agents, by its path in `docs/`: an index of the
    foundations, a line per component, the field and screen catalog and every flow,
    and a text per component with its rules, options, variants, rows, do and don't,
    how a form picks it and the code that draws it."""
    texts = {TEXT: _md_index(page)}
    texts |= {
        component_text(component["id"]): _joined(_md_component(component))
        for component in page["components"]
    }
    return texts


def component_text(name: str) -> str:
    """The path in `docs/` of the text for agents of the component `name`."""
    return f"{COMPONENT_TEXTS}/{name}.md"


def _md_index(page: Plain) -> str:
    out = [
        "# Keiko design system (generated)",
        "",
        "Generated by `make docs` from the design catalog; do not edit it by hand. "
        "This index holds the foundations, one line per component, the field and "
        "screen catalog and the flows. Each component has a text of its own, "
        f"`docs/{COMPONENT_TEXTS}/<id>.md`, named on its line: how a form picks it, "
        "its variants and the keys or facts that select them, its button rows, its "
        "rules with the tests that pin them, what to do and what not to do, and the "
        "code that draws it. Read this index, then the text of each component the "
        "screen uses; the keys of the model that picks a component are in the YAML "
        "reference text its own text names.",
        "",
        "## Foundations",
        "",
        *_md_foundations(page["foundations"]),
        "## Components",
        "",
        *(_md_index_line(component) for component in page["components"]),
        "",
    ]
    if page.get("styles"):
        out += _md_styles(page["styles"])
    if page["flows"]:
        out += ["## Flows", ""]
        for flow in page["flows"]:
            out += [f"### {flow['name']} (`{flow['id']}`)", "", flow["summary"], ""]
            out += [
                f"{number}. `{step['component']}`: {step['says']}"
                for number, step in enumerate(flow["steps"], start=1)
            ]
            out.append("")
            if flow["rules"]:
                out += ["Rules:", "", *_md_rules(flow["rules"]), ""]
    return _joined(out)


def _md_index_line(component: Plain) -> str:
    said = [
        f"- {component['name']} (`{component['id']}`).",
        f"Use for: {component['use_for']}",
    ]
    if component["picked_by"]:
        said.append(f"{_md_picked(component)}.")
    elif component["engine"]:
        said.append(f"Drawn unasked: {component['engine']}")
    said.append(f"Its text: `docs/{component_text(component['id'])}`.")
    return " ".join(said)


def _md_picked(component: Plain) -> str:
    return "Pick it in YAML: " + "; ".join(
        pick["says"] for pick in component["picked_by"]
    )


def _joined(out: Sequence[str]) -> str:
    return "\n".join(out).rstrip("\n") + "\n"


def _md_styles(styles: Plain) -> list[str]:
    out = ["## Field and screen catalog", "", styles["summary"], ""]
    out += [
        "### Field kinds",
        "",
        "| Data | Component | Step | Review and panel | Why this style | Proven by "
        "| Use it in a new command when |",
        "|---|---|---|---|---|---|---|",
    ]
    out += [
        f"| {style['data']} | `{style['component']}` | {style['step']} | "
        f"{style['review']} | {style['why']} | {style['proven_by']} | "
        f"{style['use_when']} |"
        for style in styles["fields"]
    ]
    out += ["", f"Colons. {styles['colons']}", "", "### Review patterns", ""]
    out += ["| Pattern | What it draws | Why | Commands |", "|---|---|---|---|"]
    out += [
        f"| {pattern['name']} | {pattern['draws']} | {pattern['why']} | "
        f"{', '.join(pattern['commands'])} |"
        for pattern in styles["reviews"]
    ]
    out += ["", styles["panel"], ""]
    if styles["by_design"]:
        out += ["### Screens that differ by design", ""]
        out += [f"- {item}" for item in styles["by_design"]] + [""]
    if styles["drifts"]:
        out += [
            "### Known drifts",
            "",
            "Where the code draws a screen differently from the styles above "
            "today, each left as it is until it is fixed:",
            "",
        ]
        out += [f"- {item}" for item in styles["drifts"]] + [""]
    return out


def _md_foundations(foundations: Plain) -> list[str]:
    out = ["### Colours", "", "| Name | Hex | Use |", "|---|---|---|"]
    out += [
        f"| `{colour['name']}` | `#{colour['hex']}` | {colour['use']} |"
        for colour in foundations["colours"]
    ]
    out += [
        "",
        "### Platform colours",
        "",
        "A live notice wears the colour of the platform it is about.",
        "",
        "| Platform | Hex | Use |",
        "|---|---|---|",
    ]
    out += [
        f"| `{platform['name']}` | `#{platform['hex']}` | {platform['use']} |"
        for platform in foundations["platforms"]
    ]
    out += [
        "",
        "### Picture colours",
        "",
        "The profile, the ranking, the level up and the day's digest are painted in "
        "these colours; eight hex digits lay a colour over what is under it.",
        "",
        "| Name | Hex | Use |",
        "|---|---|---|",
    ]
    out += [
        f"| `{paint['name']}` | `#{paint['hex']}` | {paint['use']} |"
        for paint in foundations["paint"]
    ]
    out += ["", "### Pictures", "", "| Name | File | Use |", "|---|---|---|"]
    out += [
        f"| `{picture['name']}` | `{picture['file']}` | {picture['use']} |"
        for picture in foundations["pictures"]
    ]
    out += ["", "### Text roles", "", "| Role | Markdown |", "|---|---|"]
    out += [
        f"| `{role['role']}` | `{role['syntax']}` |" for role in foundations["text"]
    ]
    out += [
        "",
        "### Buttons",
        "",
        "| Button | Style | Emoji | Label (pt-br) |",
        "|---|---|---|---|",
    ]
    for button in foundations["buttons"]:
        label = (button["label"] or {}).get("pt-br", "")
        emoji = button["emoji"] or "none"
        out.append(f"| `{button['name']}` | {button['style']} | {emoji} | {label} |")
    out += ["", "### Signs and budgets", ""]
    out += [f"- `{sign['name']}`: {sign['emoji']}" for sign in foundations["signs"]]
    out += [
        f"- `{budget['name']}`: {budget['value']} characters"
        for budget in foundations["budgets"]
    ]
    out += ["", "### Rules", ""]
    out += _md_rules(foundations["rules"])
    return [*out, ""]


def _md_rules(rules: Sequence[Plain]) -> list[str]:
    out = []
    for rule in rules:
        pinned = ", ".join(f"`{test}`" for test in rule["pinned_by"])
        out.append(f"- {rule['says']}" + (f" Pinned by {pinned}." if pinned else ""))
    return out


def _md_component(component: Plain) -> list[str]:
    source = f"`{component['source']}`" if component["source"] else "the catalog"
    out = [
        f"# {component['name']} (`{component['id']}`)",
        "",
        f"Generated by `make docs` from {source}; do not edit it by hand. The "
        "foundations, every other component, the field and screen catalog and the "
        f"flows are in `docs/{TEXT}`.",
        "",
        component["summary"],
        "",
        f"- Use for: {component['use_for']}",
    ]
    if component["picked_by"]:
        out.append(f"- {_md_picked(component)}")
    if component["engine"]:
        out.append(f"- Drawn unasked: {component['engine']}")
    out.append(
        f"- Accent: `{component['accent'] or 'the code picks'}`"
        + (f", picture `{component['picture']}`" if component["picture"] else "")
    )
    out.append("")
    return out + _md_parts(component)


def _md_parts(component: Plain) -> list[str]:
    out = [*_md_variants(component["variants"]), *_md_rows(component["rows"])]
    out += [_md_options(option) for option in component["options"]]
    out += [""] if component["options"] else []
    for title, items in (
        ("Rules:", _md_rules(component["rules"])),
        ("Do:", [f"- {item}" for item in component["do"]]),
        ("Don't:", [f"- {item}" for item in component["dont"]]),
    ):
        out += [title, "", *items, ""] if items else []
    out += [f"In code: {component['in_code']}", ""]
    drawn = [f"- `{item}`" for item in component["drawn_by"]]
    out += ["Drawn by:", "", *drawn, ""] if drawn else []
    questions = [f"- {item}" for item in component["questions"]]
    return out + (["Questions for the owner:", "", *questions, ""] if questions else [])


def _md_variants(variants: Sequence[Plain]) -> list[str]:
    if not variants:
        return []

    out = ["Variants:", ""]
    for variant in variants:
        picks = [f"`{key['key']}`" for key in variant["keys"]]
        picks += [f"`{fact['fact']}`" for fact in variant["facts"]]
        picked = f" Picked by {', '.join(picks)}." if picks else ""
        unshown = (
            f" No story shows it: {variant['unshown']}." if variant["unshown"] else ""
        )
        out.append(f"- `{variant['name']}`: {variant['says']}{picked}{unshown}")
    return [*out, ""]


def _md_rows(rows: Sequence[Plain]) -> list[str]:
    if not rows:
        return []

    out = ["Rows:", ""]
    for row in rows:
        buttons = ", ".join(_md_button(button) for button in row["buttons"])
        out.append(f"- `{row['name']}`: {buttons}")
    return [*out, ""]


def _md_options(option: Plain) -> str:
    keys = f"the key `{option['key']}`" if option["key"] else "the keys"
    return (
        f"Options: {keys} of `{option['model']}`, in "
        f'`docs/{option["reference"]}`, "{option["model"]}".'
    )


def _md_button(button: Plain) -> str:
    if button["feature"]:
        return f"the place of {FEATURE_BUTTONS}"

    label = (button["label"] or {}).get("pt-br", button["name"])
    look = button["style"] + (f" {button['emoji']}" if button["emoji"] else "")
    return f"`{button['name']}` ({label}, {look})"
