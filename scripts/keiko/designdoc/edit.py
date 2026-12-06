"""The local edit tool: `python -m scripts.keiko design serve` serves the design site on
127.0.0.1 with its edit mode. It edits what the bot reads (a colour's hex, a
platform's colour, a copy budget, a button's style and emoji, the markdown of a text
role, a component's accent and picture, a row's order and the look of a button in
it), the prose the page and the
text for agents show (a component's summary, use, code note, variants' words, rules,
do and don't, and the foundations' rules), the texts a screen draws (a copy key's
words in both locales, in its copy file, its form or the shared vocabulary) and the
order of a card step's sections in its command's form, and nothing else. An edit is
checked by the model that reads its file (the catalog's, the copy schema, the form
compiler), written in its file's layout, and answered with its warnings, the file's
diff and every story that drew differently, before and after. The site's "Salvar
mudanças" sends its pending edits as one batch (`/api/batch`): each is written in
order and the stories are drawn once, at the end. Each edit of a session can be
undone, which writes its files back byte for byte. The tool writes the files and the
site; it never commits. The bot changes only after a reviewed commit and a published
version. The JSON endpoints are listed in `ENDPOINTS`.
"""

from __future__ import annotations

import copy
import difflib
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError
from scripts.keiko.designdoc import screens, source
from scripts.keiko.designdoc.assets import DOCS, FOLDER, Assets, MissingEmoji
from scripts.keiko.designdoc.page import (
    KIT,
    NOTICE,
    PAGE,
    PLAY,
    Built,
    build,
    inputs,
    served_html,
)
from scripts.keiko.designdoc.render import record
from scripts.keiko.designdoc.stories import (
    SnapshotError,
    base_tree,
    is_variant,
    name,
)
from scripts.keiko.designdoc.writer import Refused, rewritten
from scripts.keiko.yamldoc.schema import read_schema

from app.core.commands import REPOSITORY, strict_yaml

HOST = "127.0.0.1"
SERVED = (
    "docs/",
    "app/assets/intros/",
    "app/assets/platforms/",
    "scripts/keiko/templates/designdoc/",
)
TOKEN_EDITS = (
    ("colours", "*", "hex"),
    ("platforms", "*", "hex"),
    ("paint", "*", "hex"),
    ("budgets", "*"),
    ("buttons", "*", "style"),
    ("buttons", "*", "emoji"),
    ("text", "*"),
    ("rules", "#", "says"),
)
COMPONENT_EDITS = (
    ("accent",),
    ("picture",),
    ("rows", "*", "#", "style"),
    ("rows", "*", "#", "emoji"),
    ("summary",),
    ("use_for",),
    ("in_code",),
    ("variants", "*", "says"),
    ("rules", "#", "says"),
    ("do", "#"),
    ("dont", "#"),
)
MOVES = (("rows", "*"),)

STYLE_NAMES = {
    "primary": {"pt-br": "azul", "en-us": "blue"},
    "secondary": {"pt-br": "cinza", "en-us": "grey"},
    "success": {"pt-br": "verde", "en-us": "green"},
    "danger": {"pt-br": "vermelho", "en-us": "red"},
}
COLOUR_NAMES = {
    "brand": {"pt-br": "azul do Keiko", "en-us": "Keiko blue"},
    "danger": {"pt-br": "vermelho", "en-us": "red"},
    "warning": {"pt-br": "amarelo", "en-us": "yellow"},
    "success": {"pt-br": "verde", "en-us": "green"},
    "muted": {"pt-br": "cinza", "en-us": "grey"},
    "gallery": {"pt-br": "cor da galeria", "en-us": "gallery colour"},
    "": {"pt-br": "a cor do código", "en-us": "the code's colour"},
}
UNCHANGED = {"pt-br": "sem mudança", "en-us": "unchanged"}
ONLY_HERE = {"pt-br": "só neste comando", "en-us": "only in this command"}
EVERY_SCREEN = {"pt-br": "em todas as telas", "en-us": "on every screen"}
ONLY_IN = {"pt-br": "só em {name}", "en-us": "only in {name}"}
FEATURE_PLACE = {
    "pt-br": "os botões da funcionalidade",
    "en-us": "the feature's buttons",
}
NOT_SAVED = {
    "pt-br": "Não salvei. O arquivo recusou o valor em {field}.",
    "en-us": "Not saved. The file refused the value at {field}.",
}
NOT_DRAWN = {
    "pt-br": "Não salvei. A página não desenha esta mudança: {error}",
    "en-us": "Not saved. The page cannot draw this change: {error}",
}
NOT_UNDONE = {
    "pt-br": "Não desfiz. {file} mudou depois desta alteração.",
    "en-us": "Not undone. {file} changed after this change.",
}
TRANSLATIONS = Path(__file__).with_name("translations.pt-br.yml")

Json = dict[str, Any]


class Conflict(Refused):
    """An undo the tool does not apply: a file it would write back changed since."""


class Unbuilt(Refused):
    """An edit written back at once: the stories or the page could not be drawn
    with it."""


class Runner(Protocol):
    """Where the stories of a tree come from."""

    def head(self) -> source.Stories:
        """The stories of HEAD."""

    def tree(self) -> source.Stories:
        """The stories of the working tree, as last drawn."""

    def redraw(self) -> source.Stories:
        """The stories of the working tree, drawn again."""


@dataclass
class Golden:
    """The golden paths' stories: HEAD's drawn in a temporary worktree once per
    commit, the working tree's drawn again after each edit."""

    drawn: dict[str, source.Stories] = field(default_factory=dict)

    def head(self) -> source.Stories:
        """The stories of HEAD, drawn once per commit."""
        commit = _git_head()
        if commit not in self.drawn:
            with base_tree("HEAD") as (tree, _writer):
                self.drawn[commit] = source.snapshot_of(tree)
        return self.drawn[commit]

    def tree(self) -> source.Stories:
        """The stories of the working tree, as last drawn."""
        if "tree" not in self.drawn:
            return self.redraw()
        return self.drawn["tree"]

    def redraw(self) -> source.Stories:
        """The stories of the working tree, drawn again."""
        self.drawn["tree"] = source.snapshot_of(REPOSITORY)
        return self.drawn["tree"]


@dataclass(frozen=True)
class Fixed:
    """The same stories for HEAD and the working tree."""

    stories: source.Stories

    def head(self) -> source.Stories:
        """The stories given."""
        return self.stories

    def tree(self) -> source.Stories:
        """The stories given."""
        return self.stories

    def redraw(self) -> source.Stories:
        """The stories given."""
        return self.stories


@dataclass(frozen=True)
class Written:
    """One file an edit wrote: where it is, how the tool names it, and its bytes
    before and after."""

    path: Path
    relative: str
    before: bytes
    after: bytes

    def diff(self) -> str:
        """The file's diff from before the edit to after it."""
        lines = difflib.unified_diff(
            self.before.decode("utf-8").splitlines(keepends=True),
            self.after.decode("utf-8").splitlines(keepends=True),
            f"before:{self.relative}",
            self.relative,
        )
        return "".join(lines)


@dataclass(frozen=True)
class Change:
    """One edit of this session: its number, what it changed in words in each locale,
    the files it wrote, its warnings and the stories it moved."""

    id: int
    kind: str
    says: Mapping[str, str]
    files: tuple[Written, ...]
    warnings: tuple[Json, ...] = ()
    moved: tuple[Json, ...] = ()

    def json(self) -> Json:
        """The change as the tool answers it."""
        return {
            "id": self.id,
            "kind": self.kind,
            "says": dict(self.says),
            "files": [written.relative for written in self.files],
            "diff": "".join(written.diff() for written in self.files),
            "warnings": list(self.warnings),
            "moved": [item["story"] for item in self.moved],
        }


@dataclass
class Editor:
    """The catalog in `folder`, the copy files and forms under `root`, its stories from
    `runner`, the docs it rebuilds in `docs`, and this session's edits."""

    folder: Path = source.CATALOG
    runner: Runner = field(default_factory=Golden)
    docs: Path = DOCS
    memory: dict[str, bytes] = field(default_factory=dict)
    root: Path = REPOSITORY
    changes: list[Change] = field(default_factory=list)
    count: int = 0
    deferred: bool = False
    built: Built | None = None

    def page(self) -> str:
        """The site with its edit mode, built from the working tree."""
        return served_html(self.current())

    def current(self) -> Built:
        """The site built from the working tree's stories as last drawn."""
        if self.built is None:
            self.built = build(inputs(self.folder, self.runner.tree()))
        return self.built

    def apply(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Apply one edit of a catalog file; the status and the answer the page reads,
        the stories that moved taken against HEAD."""
        try:
            path = self.file(str(request.get("file", "")))
            after = self.catalog_text(path, [request])
        except Refused as error:
            return _refused(error)

        relative = source.shown(path)
        before = path.read_text(encoding="utf-8")
        steps = ".".join(str(step) for step in request.get("path") or ())
        says = {locale: f"{relative}: {steps}" for locale in screens.LOCALES}
        try:
            change, drawn, _moved = self.write("catalog", says, {path: after})
        except Refused as error:
            return _refused(error)

        if self.deferred:
            return HTTPStatus.OK, {
                "file": relative,
                "diff": _diff(relative, before, after),
                "changed": [],
                "assets": {},
                "notice": NOTICE,
                "change": change.json(),
            }

        moved = changed(self.runner.head(), drawn, self.tokens())
        self.memory.update(moved.assets.written)
        return HTTPStatus.OK, {
            "file": relative,
            "diff": _diff(relative, before, after),
            "changed": moved.items,
            "assets": moved.assets.links,
            "notice": NOTICE,
            "change": change.json(),
        }

    def file(self, key: str) -> Path:
        """The catalog file the page names `key` (`tokens`, `component:<id>`)."""
        if key == "tokens":
            return self.folder / "tokens.yml"

        kind, _, name = key.partition(":")
        path = self.folder / "components" / f"{name}.yml"
        if kind == "component" and name and path.is_file():
            return path

        raise Refused(f"{key or 'nothing'} is no file of the catalog the page edits")

    def catalog_text(self, path: Path, requests: Sequence[Mapping[str, Any]]) -> str:
        """The catalog file at `path` with every edit of `requests` applied, checked
        by its model and written in its canonical layout."""
        document = source.read(path)
        for request in requests:
            document = edited(document, path, request)
        try:
            source.validated(path, document)
        except ValidationError as error:
            raise _refusal(path, error) from None
        relative = source.shown(path)
        schema = read_schema(source.model_of(path))
        return rewritten(path.read_text(encoding="utf-8"), document, schema, relative)

    def tokens(self) -> Json:
        """The catalog's tokens as plain data."""
        return source.catalog(self.folder).tokens

    def component(self, name: str) -> Json:
        """The catalog's component `name` as plain data."""
        found = source.catalog(self.folder).components.get(name)
        if found is None:
            raise Refused(
                f"{name or 'nothing'} is no component of the catalog", "component"
            )
        return found

    def write(
        self,
        kind: str,
        says: Mapping[str, str],
        texts: Mapping[Path, str],
        warnings: Sequence[Json] = (),
    ) -> tuple[Change, source.Stories, Moved]:
        """Write `texts` into their files, draw the stories again, rebuild the page
        and keep the edit in this session; the change, the stories drawn and what
        moved since the last drawing."""
        before = self.runner.tree()
        files = tuple(
            Written(path, source.shown(path), path.read_bytes(), text.encode("utf-8"))
            for path, text in texts.items()
        )
        for written in files:
            written.path.write_bytes(written.after)
        if self.deferred:
            self.count += 1
            change = Change(self.count, kind, says, files, tuple(warnings))
            self.changes.append(change)
            return change, before, Moved([], Assets())

        try:
            drawn = self.redrawn()
        except (MissingEmoji, SnapshotError) as error:
            for written in files:
                written.path.write_bytes(written.before)
            self.redrawn()
            raise Unbuilt(
                str(error), "emoji" if isinstance(error, MissingEmoji) else ""
            ) from None
        moved = changed(before, drawn, self.tokens())
        self.memory.update(moved.assets.written)
        self.count += 1
        change = Change(
            self.count, kind, says, files, tuple(warnings), tuple(moved.items)
        )
        self.changes.append(change)
        return change, drawn, moved

    def rebuild(self, drawn: source.Stories) -> None:
        """Write the site, its texts for agents and its data into `docs`."""
        built = build(inputs(self.folder, drawn))
        self.built = built
        for written, content in {
            PAGE: built.html,
            **built.texts,
            **built.files,
        }.items():
            target = self.docs / written
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")

    def redrawn(self) -> source.Stories:
        """The working tree's stories drawn again, with the page rebuilt from them."""
        drawn = self.runner.redraw()
        self.rebuild(drawn)
        return drawn

    def answer(
        self,
        kind: str,
        says: Mapping[str, str],
        texts: Mapping[Path, str],
        warnings: Sequence[Json] = (),
    ) -> tuple[int, Json]:
        """Write an edit and answer it: the change, its warnings, its diff and the
        stories it moved, before and after, with the files their records link."""
        try:
            change, _drawn, moved = self.write(kind, says, texts, warnings)
        except Refused as error:
            return _refused(error)
        return HTTPStatus.OK, {
            "change": change.json(),
            "warnings": list(warnings),
            "diff": change.json()["diff"],
            "changed": moved.items,
            "assets": moved.assets.links,
            "notice": NOTICE,
        }

    # texts ---------------------------------------------------------------

    def find(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """The copy keys that draw a line of a story in a locale."""
        try:
            locale = _locale(request)
            text = str(request.get("text") or "")
            keys, form = self.story_keys(request)
            found, _missed = screens.places(keys, self.root)
            wider = screens.written_by(form, self.root) if form else []
        except Refused as error:
            return _refused(error)
        return HTTPStatus.OK, screens.provenance(text, locale, found, wider)

    def read_texts(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """The words of each copy key asked, in both locales, and the keys no file
        writes."""
        keys = [str(key) for key in request.get("keys") or ()]
        found, missed = screens.places(keys, self.root)
        return HTTPStatus.OK, {
            "texts": [place.json() for place in found],
            "missed": missed,
        }

    def check_text(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """A proposed text checked without writing it: its warnings and the diff its
        file would take."""
        try:
            place, proposed, warnings, after = self.text_edit(request)
        except Refused as error:
            return _refused(error)

        before = place.path.read_text(encoding="utf-8")
        written = Written(place.path, place.relative, before.encode(), after.encode())
        return HTTPStatus.OK, {
            "key": place.key,
            "file": place.relative,
            "values": dict(proposed),
            "warnings": warnings,
            "diff": written.diff(),
        }

    def save_text(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Write a text in both locales into the file that writes its key."""
        try:
            place, proposed, warnings, after = self.text_edit(request)
        except Refused as error:
            return _refused(error)

        says = {
            locale: f"{place.values[locale]} → {proposed[locale]}"
            if proposed[locale] != place.values[locale]
            else f"{place.values[locale]} ({UNCHANGED[locale]})"
            for locale in screens.LOCALES
        }
        return self.answer("text", says, {place.path: after}, warnings)

    def text_edit(
        self, request: Mapping[str, Any]
    ) -> tuple[screens.Place, Mapping[str, str], list[Json], str]:
        """The place of the key asked, the proposed words, their warnings and the
        file with them written in, refused when the file's loader refuses it."""
        place = screens.located(str(request.get("key") or ""), self.root)
        given = request.get("values")
        proposed = {
            locale: given.get(locale) if isinstance(given, dict) else None
            for locale in screens.LOCALES
        }
        after = screens.written_text(place, proposed)
        screen = self.screen_emoji(request) if request.get("story") else None
        warnings = screens.warnings(place, proposed, self.tokens()["budgets"], screen)
        return place, proposed, [warning.json() for warning in warnings], after

    # screens -------------------------------------------------------------

    def story(self, request: Mapping[str, Any], locale: str) -> source.Story:
        """The drawn story a request names: by its name (`<form>/<path>.<locale>#<n>`,
        `catalog/<story>.<locale>`), or by the page's story id with its `state`."""
        wanted = str(request.get("story") or "")
        items = self.runner.tree().items
        named = {name(story): story for story in items}
        if wanted in named:
            return named[wanted]

        state = request.get("state") or 0
        found = _page_states(items, wanted)
        if not found:
            raise Refused(f"no story is named {wanted or 'nothing'}", "story")
        if not isinstance(state, int) or not 0 <= state < len(found):
            raise Refused(f"{wanted} has no state {state}", "state")
        drawn = found[state]
        if locale in drawn:
            return drawn[locale]

        if not drawn:
            raise Refused(f"{wanted} draws nothing", "story")
        return next(iter(drawn.values()))

    def drawn_in(self, request: Mapping[str, Any]) -> dict[str, source.Story]:
        """The story a request names in each locale it is drawn in."""
        out = {}
        first = self.story(request, _locale(request, required=False))
        for locale in screens.LOCALES:
            try:
                story = self.story(
                    {**request, "story": _sibling(first, locale)}, locale
                )
            except Refused:
                continue
            if story.get("locale") == locale:
                out[locale] = story
        out.setdefault(str(first["locale"]), first)
        return out

    def story_keys(self, request: Mapping[str, Any]) -> tuple[list[str], str]:
        """The copy keys a request gives, else the ones its story draws, and the
        story's form."""
        given = request.get("copy_keys")
        if isinstance(given, list):
            return [str(key) for key in given], str(request.get("form") or "")

        story = self.story(request, _locale(request))
        return list(story.get("copy") or ()), str(story.get("form") or "")

    def screen_emoji(self, request: Mapping[str, Any]) -> dict[str, list[str]]:
        """Every emoji the story a request names draws, in each locale."""
        return {
            locale: screens.drawn_emoji(self.payload(story).get("components") or [])
            for locale, story in self.drawn_in(request).items()
        }

    def payload(self, story: source.Story) -> Json:
        """The payload Discord got for a drawn story."""
        made: Json = record(story, self.tokens(), Assets(), set())["payload"]
        return made

    def screen(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """What a story lets the tool edit: each line of text with the keys that
        draw it, each button with its catalog name and row, the sections of its card
        step and its component's accent."""
        try:
            story = self.story(request, _locale(request))
        except Refused as error:
            return _refused(error)

        locale = str(story["locale"])
        payload = self.payload(story)
        found, _missed = screens.places(list(story.get("copy") or ()), self.root)
        form = str(story.get("form") or "")
        wider = screens.written_by(form, self.root) if form else []
        component = str(story.get("component") or "")
        spec = source.catalog(self.folder).components.get(component) or {}
        texts = [
            {**line, **screens.provenance(line["text"], locale, found, wider)}
            for line in screens.lines(payload)
        ]
        step = screens.step_of(form, str(story.get("screen") or ""), self.root)
        vocabulary = self.vocabulary()
        return HTTPStatus.OK, {
            "story": name(story),
            "form": form,
            "locale": story["locale"],
            "component": component,
            "accent": spec.get("accent"),
            "texts": texts,
            "buttons": screens.buttons(
                payload, str(story["locale"]), self.labels(), spec.get("rows") or {}
            ),
            "step": step[3].get("key") if step else None,
            "sections": screens.sections(step[3], payload, locale, vocabulary)
            if step
            else [],
        }

    def labels(self) -> dict[str, dict[str, str]]:
        """The label of each button of app/languages/buttons.yml in each locale."""
        path = self.root / screens.LANGUAGES / "buttons.yml"
        document = strict_yaml(path.read_text(encoding="utf-8"), path.name)
        return {
            name: dict(spec["label"])
            for name, spec in document.items()
            if isinstance(spec, dict) and isinstance(spec.get("label"), dict)
        }

    def vocabulary(self) -> dict[str, dict[str, str]]:
        """The texts of the shared vocabulary, by the name `${ref.<name>}` gives."""
        path = self.root / screens.VOCABULARY
        document = strict_yaml(path.read_text(encoding="utf-8"), path.name)
        return {
            name: dict(text) for name, text in (document.get("texts") or {}).items()
        }

    # looks ---------------------------------------------------------------

    def look(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """A button's colour or emoji: for every screen (`scope: token`, its look in
        tokens.yml) or in one row of one component only (`scope: row`)."""
        try:
            button = str(request.get("button") or "")
            scope = request.get("scope")
            edits = [key for key in ("style", "emoji") if key in request]
            if scope not in ("token", "row") or not edits:
                raise Refused("a look names its scope and a style or an emoji", "scope")
            looks = self.tokens()["buttons"]
            if button not in looks:
                raise Refused(
                    f"{button or 'nothing'} is no button of tokens.yml", "button"
                )
            if scope == "token":
                path = self.file("tokens")
                at: list[Any] = ["buttons", button]
                before = dict(looks[button])
                where = EVERY_SCREEN
            else:
                component = str(request.get("component") or "")
                spec = self.component(component)
                row = str(request.get("row") or "")
                index = _row_index(spec, row, button, request.get("index"))
                path = self.file(f"component:{component}")
                at = ["rows", row, index]
                own = spec["rows"][row][index]
                before = _effective(own, looks[button])
                where = screens.filled(ONLY_IN, name=self.component_name(component))
            requests = [
                {"op": "unset", "path": [*at, key]}
                if scope == "row" and request[key] is None
                else {"op": "set", "path": [*at, key], "value": request[key]}
                for key in edits
            ]
            after_text = self.catalog_text(path, requests)
        except Refused as error:
            return _refused(error)

        after = dict(before)
        for key in edits:
            after[key] = (
                request[key] if request[key] is not None else looks[button][key]
            )
        says = _look_says(self.labels().get(button, {}), before, after, where)
        return self.answer("look", says, {path: after_text})

    def row(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Move one button of a component's row to another place in it."""
        try:
            component = str(request.get("component") or "")
            spec = self.component(component)
            row = str(request.get("row") or "")
            path = self.file(f"component:{component}")
            move = {
                "op": "move",
                "path": ["rows", row],
                "from": request.get("from"),
                "to": request.get("to"),
            }
            after = self.catalog_text(path, [move])
            listed = list(spec["rows"].get(row) or ())
            listed.insert(int(move["to"]), listed.pop(int(move["from"])))
        except Refused as error:
            return _refused(error)

        labels = self.labels()
        named = self.component_name(component)
        says = {
            locale: f"{named[locale]}: "
            + ", ".join(
                FEATURE_PLACE[locale]
                if button.get("feature")
                else labels.get(button["name"], {}).get(locale, button["name"])
                for button in listed
            )
            for locale in screens.LOCALES
        }
        return self.answer("row", says, {path: after})

    def accent(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """A component's accent: a colour of the catalog, or none for the code's."""
        try:
            component = str(request.get("component") or "")
            spec = self.component(component)
            value = request.get("accent")
            path = self.file(f"component:{component}")
            after = self.catalog_text(
                path, [{"op": "set", "path": ["accent"], "value": value}]
            )
        except Refused as error:
            return _refused(error)

        named = self.component_name(component)
        old = COLOUR_NAMES.get(spec.get("accent") or "", {})
        new = COLOUR_NAMES.get(value or "", {})
        says = {
            locale: f"{named[locale]}: {old.get(locale, spec.get('accent'))} → "
            f"{new.get(locale, value)}"
            for locale in screens.LOCALES
        }
        return self.answer("accent", says, {path: after})

    def sections(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Move one section of a card step to another place in its command's form."""
        try:
            form = str(request.get("form") or "")
            step = str(request.get("step") or "")
            moved = request.get("from")
            to = request.get("to")
            if not isinstance(moved, (int, str)) or not isinstance(to, int):
                raise Refused("a move names the section and its new place", "from")
            path, _relative, after, listed = screens.moved_sections(
                form, step, moved, to, self.root
            )
        except Refused as error:
            return _refused(error)

        vocabulary = self.vocabulary()
        says = {
            locale: ", ".join(
                screens.label_of(section, vocabulary).get(locale)
                or str(section.get("key"))
                for section in listed
            )
            + f", {ONLY_HERE[locale]}"
            for locale in screens.LOCALES
        }
        return self.answer("sections", says, {path: after})

    def component_name(self, component: str) -> dict[str, str]:
        """A component's name in each locale, its catalog name in English and the
        page's translation of it in Portuguese when there is one."""
        english = str(self.component(component).get("name") or component)
        return {"pt-br": _translated(english), "en-us": english}

    def batch(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Apply every edit `request` lists, in order, each through its endpoint, and
        draw the stories once at the end: the answer of each edit, the changes
        written and how many stories moved; every file written back when the
        stories cannot be drawn with them."""
        edits = request.get("edits")
        if not isinstance(edits, list) or not edits:
            return _refused(Refused("a batch lists its edits", "edits"))

        before = self.runner.tree()
        first = len(self.changes)
        results = []
        self.deferred = True
        try:
            for item in edits:
                results.append(self.batched(item))
        finally:
            self.deferred = False
        written = self.changes[first:]
        if not written:
            return HTTPStatus.OK, {"results": results, "changes": [], "moved": 0}

        try:
            drawn = self.redrawn()
        except (MissingEmoji, SnapshotError) as error:
            for change in reversed(written):
                for file in change.files:
                    file.path.write_bytes(file.before)
            del self.changes[first:]
            self.redrawn()
            return _refused(Unbuilt(str(error), "emoji"))

        moved = changed(before, drawn, self.tokens())
        self.memory.update(moved.assets.written)
        return HTTPStatus.OK, {
            "results": results,
            "changes": [change.json() for change in written],
            "moved": len(moved.items),
            "notice": NOTICE,
        }

    def batched(self, item: Any) -> Json:
        """One edit of a batch through its endpoint: its status and its answer."""
        endpoint = (
            BATCHED.get(str(item.get("endpoint"))) if isinstance(item, dict) else None
        )
        if endpoint is None:
            status, answer = _refused(
                Refused(
                    "a batch edits through /api/edit, "
                    "/api/text/save, /api/look, /api/row, "
                    "/api/accent or /api/sections",
                    "endpoint",
                )
            )
        else:
            body = item.get("body")
            status, answer = endpoint(self, body if isinstance(body, dict) else {})
        return {"status": int(status), "answer": answer}

    # the session ---------------------------------------------------------

    def listed(self) -> tuple[int, Json]:
        """This session's edits, oldest first."""
        return HTTPStatus.OK, {"changes": [change.json() for change in self.changes]}

    def undo(self, request: Mapping[str, Any]) -> tuple[int, Json]:
        """Write back the files of one edit of this session (the last one when none is
        named), byte for byte, refused when a file changed since it."""
        wanted = request.get("id")
        found = [
            change for change in self.changes if wanted is None or change.id == wanted
        ]
        if not found:
            return _refused(Refused(f"no change {wanted} in this session", "id"))

        change = found[-1]
        try:
            moved = self.undone(change)
        except Refused as error:
            return _refused(error)
        return HTTPStatus.OK, {
            "undone": change.json(),
            "changed": moved.items,
            "changes": [kept.json() for kept in self.changes],
        }

    def discard(self) -> tuple[int, Json]:
        """Undo every edit of this session, newest first, stopping at the first one
        whose files changed since."""
        undone = []
        for change in reversed(list(self.changes)):
            try:
                self.undone(change)
            except Refused as error:
                status, answer = _refused(error)
                return status, {**answer, "undone": undone}

            undone.append(change.id)
        return HTTPStatus.OK, {"undone": undone, "changes": []}

    def undone(self, change: Change) -> Moved:
        """Write `change`'s files back and draw the stories again; what moved."""
        for written in change.files:
            if written.path.read_bytes() != written.after:
                raise Conflict(
                    f"{written.relative} changed after change {change.id}",
                    written.relative,
                )
        before = self.runner.tree()
        for written in change.files:
            written.path.write_bytes(written.before)
        self.changes.remove(change)
        drawn = self.redrawn()
        moved = changed(before, drawn, self.tokens())
        self.memory.update(moved.assets.written)
        return moved


def _locale(request: Mapping[str, Any], required: bool = True) -> str:
    locale = str(request.get("locale") or "")
    if locale in screens.LOCALES:
        return locale

    if required:
        raise Refused(
            f"{locale or 'no locale'} is no locale of {screens.LOCALES}", "locale"
        )
    return screens.LOCALES[0]


def _sibling(story: source.Story, locale: str) -> str:
    if is_variant(story):
        return f"catalog/{story['story']}.{locale}"
    return f"{story['form']}/{story['path']}.{locale}#{story['state']}"


def _page_states(
    items: Sequence[source.Story], wanted: str
) -> list[dict[str, source.Story]]:
    """The states of the page's story `wanted`, each drawn in its locales, in the
    order the page lists them."""
    golden: dict[str, dict[str, source.Story]] = {}
    variant: dict[str, tuple[int, dict[str, source.Story]]] = {}
    for story in items:
        if is_variant(story):
            shows = story["variant"]
            if f"{shows['component']}.{shows['name']}" == wanted:
                order, drawn = variant.setdefault(
                    story["story"], (int(story["state"]), {})
                )
                drawn.setdefault(story["locale"], story)
            continue
        screen = story.get("screen") or f"{story['path']}#{story['state']}"
        if f"{story['form']}/{screen.split('+', 1)[0]}" == wanted:
            golden.setdefault(screen, {}).setdefault(story["locale"], story)
    if golden:
        return list(golden.values())
    return [drawn for _order, drawn in sorted(variant.values(), key=lambda x: x[0])]


def _row_index(spec: Mapping[str, Any], row: str, button: str, index: Any) -> int:
    listed = (spec.get("rows") or {}).get(row)
    if listed is None:
        raise Refused(f"the component has no row {row or 'named'}", "row")
    names = [item.get("name") for item in listed]
    if isinstance(index, int) and 0 <= index < len(listed) and names[index] == button:
        return index

    if button not in names:
        raise Refused(f"the row {row} has no button {button}", "button")
    return names.index(button)


def _effective(own: Mapping[str, Any], token: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: own.get(key) if own.get(key) is not None else token[key]
        for key in ("style", "emoji")
    }


def _look_says(
    label: Mapping[str, str],
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    where: Mapping[str, str],
) -> dict[str, str]:
    out = {}
    for locale in screens.LOCALES:
        parts = []
        if before["style"] != after["style"]:
            old = STYLE_NAMES.get(before["style"], {}).get(locale, before["style"])
            new = STYLE_NAMES.get(after["style"], {}).get(locale, after["style"])
            parts.append(f"{old} → {new}")
        if before["emoji"] != after["emoji"]:
            parts.append(f"emoji {before['emoji'] or '-'} → {after['emoji'] or '-'}")
        said = ", ".join(parts) or {"pt-br": "igual", "en-us": "the same"}[locale]
        out[locale] = f"{label.get(locale, '')}: {said}, {where[locale]}"
    return out


def _translated(english: str) -> str:
    if not TRANSLATIONS.is_file():
        return english

    entries = strict_yaml(TRANSLATIONS.read_text(encoding="utf-8"), TRANSLATIONS.name)
    for entry in entries or ():
        if isinstance(entry, dict) and entry.get("en") == english and entry.get("pt"):
            return str(entry["pt"])
    return english


def _refused(error: Refused) -> tuple[int, Json]:
    status = HTTPStatus.BAD_REQUEST
    if isinstance(error, Conflict):
        status, says = HTTPStatus.CONFLICT, screens.filled(NOT_UNDONE, file=error.field)
    elif isinstance(error, Unbuilt):
        says = screens.filled(NOT_DRAWN, error=str(error).split("\n", 1)[0])
    else:
        says = screens.filled(NOT_SAVED, field=error.field or "-")
    return status, {"error": str(error), "field": error.field, "says": says}


def _git_head() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPOSITORY, capture_output=True, text=True
    )
    return done.stdout.strip()


def edited(document: Any, path: Path, request: Mapping[str, Any]) -> Any:
    """`document` with the edit of `request` applied, refused when it reaches a place
    the page does not edit; the request names the place in the page's words, and
    `source.catalog_path` finds it in the file."""
    steps = list(request.get("path") or ())
    operation = request.get("op", "set")
    allowed = TOKEN_EDITS if path.name == "tokens.yml" else COMPONENT_EDITS
    where = ".".join(str(step) for step in steps)
    shapes = MOVES if operation == "move" else allowed
    if operation not in ("set", "unset", "move") or not any(
        _fits(steps, shape) for shape in shapes
    ):
        raise Refused(
            f"{path.name}: the page does not edit {where or 'the file'}", where
        )
    result = copy.deepcopy(document)
    file = "tokens" if path.name == "tokens.yml" else "component"
    steps, written = source.catalog_path(result, file, steps)
    parent = _walk(result, steps[:-1], where)
    last = steps[-1]
    if operation == "move":
        rows = _walk(result, steps, where)
        moved = _index(rows, request.get("from"), where)
        target = _index(rows, request.get("to"), where)
        rows.insert(target, rows.pop(moved))
    elif operation == "unset":
        if isinstance(parent, dict):
            parent.pop(last, None)
    else:
        if isinstance(parent, list):
            parent[_index(parent, last, where)] = written(request.get("value"))
        else:
            parent[last] = written(request.get("value"))
    return result


def _fits(steps: Sequence[Any], shape: Sequence[str]) -> bool:
    if len(steps) != len(shape):
        return False

    for step, part in zip(steps, shape):
        if part == "#" and not isinstance(step, int):
            return False

        if part not in ("*", "#") and step != part:
            return False

        if part == "*" and not isinstance(step, str):
            return False
    return True


def _walk(document: Any, steps: Sequence[Any], where: str) -> Any:
    node = document
    for step in steps:
        if isinstance(node, list) and isinstance(step, int) and 0 <= step < len(node):
            node = node[step]
        elif isinstance(node, dict) and step in node:
            node = node[step]
        else:
            raise Refused(f"{where}: the file has no {step}", where)
    return node


def _index(items: Any, value: Any, where: str) -> int:
    if not isinstance(items, list) or not isinstance(value, int):
        raise Refused(f"{where}: a move names two places in a list", where)
    if not 0 <= value < len(items):
        raise Refused(f"{where}: there is no place {value}", where)
    return value


def _refusal(path: Path, error: ValidationError) -> Refused:
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"])
    return Refused(f"{path.name}: {field}: {first['msg']}", field)


def _diff(relative: str, before: str, after: str) -> str:
    head = _head_text(relative)
    old = before if head is None else head
    lines = difflib.unified_diff(
        old.splitlines(keepends=True),
        after.splitlines(keepends=True),
        f"HEAD:{relative}" if head is not None else f"before:{relative}",
        relative,
    )
    return "".join(lines)


def _head_text(relative: str) -> str | None:
    done = subprocess.run(
        ["git", "show", f"HEAD:{relative}"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
    )
    return done.stdout if done.returncode == 0 else None


@dataclass(frozen=True)
class Moved:
    """The stories that drew differently, each with its record before and after, and
    the files those records link."""

    items: list[Json]
    assets: Assets


FIELDS = ("event", "components", "embeds", "files", "component", "kinds")


def changed(
    before: source.Stories, after: source.Stories, tokens: Mapping[str, Any]
) -> Moved:
    """Every story of `before` or `after` that is not drawn alike in both."""
    assets = Assets()
    gaps: set[str] = set()
    old = {name(story): story for story in before.items}
    new = {name(story): story for story in after.items}
    items = []
    for named in sorted(set(old) | set(new)):
        was, now = old.get(named), new.get(named)
        if (
            was is not None
            and now is not None
            and all(was.get(key) == now.get(key) for key in FIELDS)
        ):
            continue
        shown = now or was
        assert shown is not None
        items.append(
            {
                "story": named,
                "form": shown["form"],
                "screen": shown.get("screen"),
                "locale": shown["locale"],
                "before": record(was, dict(tokens), assets, gaps) if was else None,
                "after": record(now, dict(tokens), assets, gaps) if now else None,
            }
        )
    return Moved(items, assets)


def served(path: str) -> Path | None:
    """The repository file a GET of `path` reads, None outside what the tool serves."""
    relative = path.split("?", 1)[0].lstrip("/")
    if not any(relative.startswith(prefix) for prefix in SERVED):
        return None

    target = (REPOSITORY / relative).resolve()
    if REPOSITORY not in target.parents or not target.is_file():
        return None
    return target


@dataclass(frozen=True)
class Reply:
    """What the tool answers one request with."""

    status: int
    data: bytes
    kind: str = "text/plain"
    location: str = ""


Endpoint = Callable[[Editor, Mapping[str, Any]], tuple[int, Json]]
BATCHED: Mapping[str, Endpoint] = {
    "/api/edit": Editor.apply,
    "/api/text/save": Editor.save_text,
    "/api/look": Editor.look,
    "/api/row": Editor.row,
    "/api/accent": Editor.accent,
    "/api/sections": Editor.sections,
}
"""The edits a batch may hold, by their endpoint."""
ENDPOINTS: Mapping[str, Endpoint] = {
    "/api/edit": Editor.apply,
    "/api/text/find": Editor.find,
    "/api/text/read": Editor.read_texts,
    "/api/text/check": Editor.check_text,
    "/api/text/save": Editor.save_text,
    "/api/screen": Editor.screen,
    "/api/look": Editor.look,
    "/api/row": Editor.row,
    "/api/accent": Editor.accent,
    "/api/sections": Editor.sections,
    "/api/batch": Editor.batch,
    "/api/undo": Editor.undo,
    "/api/discard": lambda tool, _request: tool.discard(),
}
"""Every POST the tool answers, by its path: a JSON object in, a JSON object out."""


def reply(tool: Editor, method: str, path: str, body: bytes = b"") -> Reply:
    """The answer to `method` on `path`: the site with its edit mode, its data as
    the working tree draws it, a file it links, this session's edits, or the result
    of an endpoint."""
    bare = path.split("?", 1)[0]
    if method == "POST":
        endpoint = ENDPOINTS.get(bare)
        if endpoint is None:
            return Reply(HTTPStatus.NOT_FOUND, b"not served")

        try:
            request = json.loads(body or b"{}")
        except json.JSONDecodeError:
            request = {}
        status, answer = endpoint(tool, request if isinstance(request, dict) else {})
        return _json(status, answer)

    if bare == "/api/changes":
        return _json(*tool.listed())

    if bare in ("/", "/index.html"):
        return Reply(HTTPStatus.FOUND, b"", location=f"/docs/{PAGE}")

    if bare == f"/docs/{PAGE}":
        return Reply(HTTPStatus.OK, tool.page().encode("utf-8"), "text/html")

    if bare in (f"/docs/{KIT}", f"/docs/{PLAY}"):
        script = tool.current().files[bare.removeprefix("/docs/")]
        return Reply(HTTPStatus.OK, script.encode("utf-8"), "text/javascript")

    name = bare.lstrip("/").removeprefix("docs/")
    if name.startswith(f"{FOLDER}/") and name in tool.memory:
        return Reply(HTTPStatus.OK, tool.memory[name], "image/png")

    found = served(bare)
    if found is None:
        return Reply(HTTPStatus.NOT_FOUND, b"not served")
    return Reply(HTTPStatus.OK, found.read_bytes(), _kind(found))


def _json(status: int, answer: Json) -> Reply:
    data = json.dumps(answer, ensure_ascii=False).encode("utf-8")
    return Reply(status, data, "application/json")


def serve(port: int, editor: Editor | None = None) -> int:
    """Serve the page with its edit mode on 127.0.0.1 until interrupted."""
    screens.prepared()
    tool = editor or Editor()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send(reply(tool, "GET", self.path))

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            self.send(reply(tool, "POST", self.path, self.rfile.read(length)))

        def send(self, answer: Reply) -> None:
            self.send_response(answer.status)
            if answer.location:
                self.send_header("Location", answer.location)
            self.send_header("Content-Type", answer.kind)
            self.send_header("Content-Length", str(len(answer.data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(answer.data)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ARG002
            return

    server = ThreadingHTTPServer((HOST, port), Handler)
    print("design serve: drawing the stories of the working tree first", flush=True)
    tool.runner.tree()
    print(f"design serve: http://{HOST}:{port}/docs/{PAGE} (Ctrl+C stops it)")
    print(NOTICE, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _kind(path: Path) -> str:
    return {
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".gif": "image/gif",
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
    }.get(path.suffix, "application/octet-stream")
