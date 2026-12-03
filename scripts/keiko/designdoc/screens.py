"""A drawn screen as the design tool edits it: the copy key that wrote a line of a
story, the file and place each key is written at with its words in both locales, the
standard a proposed text keeps to, the file with the text written in and checked by
the loader that reads it, the buttons a screen draws with the catalog's name and row
of each, and the sections of a card step with where each is drawn.

A key is named as the golden books name it (`tests/behavioral/harness/copy_keys.py`):
a shared file's under its stem (`buttons.back.label`), a command's copy under its
key (`block_links.command.setup.label`), a form's under `<key>.form.`
(`block_links.form.steps.link_settings.title`) and the shared vocabulary's under
`vocabulary.`; a list item is named by its `key`, `value` or `name`, else by its
index.
"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from scripts.keiko.designdoc.render import command_folders
from scripts.keiko.designdoc.writer import (
    LayoutError,
    Refused,
    Step,
    reordered,
    replaced,
)

from app.core.commands import REPOSITORY, RefusedFile, strict_yaml
from app.core.emoji import without_leading_emoji
from app.core.tokens import TokenError, pieces, tokens

LOCALES = ("pt-br", "en-us")
LANGUAGES = "app/languages"
VOCABULARY = "app/forms/vocabulary.yml"
NAMED_BY = ("key", "value", "name")
KEY_CHARACTER = re.compile(r"[\w.$-]")
REFERENCE = re.compile(r"^\$\{ref\.([\w-]+)\}$")
VARIABLE = re.compile(r"\$\{[^}]*\}|\$(?!\$)[A-Za-z_]\w*|\{[A-Za-z_][\w-]*\}")
EMOJI = re.compile(
    "(?:[\U0001f1e6-\U0001f1ff]{2}|[#*0-9]\ufe0f?\u20e3"
    "|(?:[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\u2300-\u23ff]\ufe0f?"
    "|[\u2190-\u21ff\u25a0-\u25ff]\ufe0f)"
    "(?:\u200d[\U0001f000-\U0001faff\u2600-\u27bf]\ufe0f?)*)"
)
LEADING_EMOJI = re.compile(rf"^(?:{EMOJI.pattern}\s*)+")
DASH = re.compile("[\u2013\u2014]")
ELLIPSIS = re.compile(r"\.\.\.|\u2026")
LOADING_EXCEPTIONS = ("texts.notices.expired",)
LINE_MARK = re.compile(r"(?m)^[ \t]*(?:#{1,3}|-#|>|[-*]|\d+\.)[ \t]+")
EMPHASIS = re.compile(r"\*\*|__|~~|\|\||`")
FENCED = re.compile(r"```.*?```", re.S)
INLINE_VALUE = re.compile(r"(\*\*[^*\n]+:\*\*) .*$")
SHORTEST = 3
WIDER_SHARE = (3, 4)
TITLED = ("title", "description")
NAMED_FIELD = {10: "content", 2: "label", 4: "label", 18: "label"}
HOLE = "\x00"
STYLES = {1: "primary", 2: "secondary", 3: "success", 4: "danger"}
LOCALE_NAMES = {
    "pt-br": {"pt-br": "português", "en-us": "inglês"},
    "en-us": {"pt-br": "Portuguese", "en-us": "English"},
}
NOT_KEIKOS = {
    "pt-br": "Este texto não é do Keiko: é um valor do servidor ou o que um "
    "membro escreveu.",
    "en-us": "This text is not Keiko's: it is a server value or what a member typed.",
}
SEVERAL = {
    "pt-br": "Mais de um texto do Keiko forma esta linha. Escolha qual editar.",
    "en-us": "More than one of Keiko's texts makes this line. Pick the one to edit.",
}

Json = dict[str, Any]
Check = tuple[str, dict[str, str]]
UNBUDGETED = ("review", "list")
RULE_OF = {"description": "budget", "step_line": "budget", "one_line": "budget"}


@dataclass(frozen=True)
class Place:
    """Where one copy key is written: its file (`relative` from the repository), the
    kind of file and the name its owner loads it under, the path to the text in the
    file, the type of the step or section holding it, and its words in each locale."""

    key: str
    path: Path
    relative: str
    kind: str
    owner: str
    steps: tuple[Step, ...]
    holder: str
    values: Mapping[str, str]

    @property
    def shared(self) -> bool:
        """True for a file of app/languages, read by its own schema."""
        return self.kind == "copy" and self.relative.startswith(f"{LANGUAGES}/")

    def json(self) -> Json:
        """The place as the tool answers it."""
        return {"key": self.key, "file": self.relative, "values": dict(self.values)}


@dataclass(frozen=True)
class Finding:
    """One way a proposed text leaves the standard, said in each locale."""

    rule: str
    locale: str
    says: Mapping[str, str]

    def json(self) -> Json:
        """The finding as the tool answers it."""
        return {"rule": self.rule, "locale": self.locale, "says": dict(self.says)}


def prepared() -> None:
    """Give `app` the stand-in bot the behavioral harness gives it, so the command
    registry the copy loader and the form compiler read imports with no bot."""
    import tests.mocks.database  # noqa: F401


def located(key: str, root: Path = REPOSITORY) -> Place:
    """Where `key` is written under `root`, a text a copy file names with
    `${ref.<name>}` followed to the vocabulary that writes it."""
    head, _, rest = key.partition(".")
    owner, kind = head, "copy"
    folder = command_folders().get(head)
    if head == "vocabulary":
        relative, kind = VOCABULARY, "vocabulary"
    elif (root / LANGUAGES / f"{head}.yml").is_file():
        relative = f"{LANGUAGES}/{head}.yml"
    elif rest.startswith("form.") and folder and (folder / "form.yml").is_file():
        relative, kind, rest = _relative(folder / "form.yml"), "form", rest[5:]
    elif folder and (folder / "copy.yml").is_file():
        relative = _relative(folder / "copy.yml")
    else:
        raise Refused(f"{key}: no copy file, form or vocabulary writes it", key)
    path = root / relative
    document = _document(path, relative)
    steps, node, holder = _walked(document, rest.split(".") if rest else [], key)
    if isinstance(node, str) and (named := REFERENCE.match(node)):
        return located(f"vocabulary.texts.{named.group(1)}", root)

    if not _is_text(node):
        raise Refused(f"{key}: {relative} writes no text in both locales there", key)
    values = {locale: node[locale] for locale in LOCALES}
    return Place(key, path, relative, kind, owner, tuple(steps), holder, values)


def _document(path: Path, relative: str) -> Any:
    return _parsed(path.read_text(encoding="utf-8"), relative)


@cache
def _parsed(text: str, relative: str) -> Any:
    return strict_yaml(text, relative)


def _relative(path: Path) -> str:
    return path.resolve().relative_to(REPOSITORY).as_posix()


def _walked(
    document: Any, parts: Sequence[str], key: str
) -> tuple[list[Step], Any, str]:
    node, steps, holder, index = document, [], "", 0
    while index < len(parts):
        if isinstance(node, dict) and node.get("type"):
            holder = str(node["type"])
        found = _child(node, parts, index)
        if found is None:
            raise Refused(f"{key}: the file has no {parts[index]}", key)
        step, index = found
        steps.append(step)
        node = node[step]
    if isinstance(node, dict) and node.get("type"):
        holder = str(node["type"])
    if not _is_text(node) and isinstance(node, dict) and _is_text(node.get("label")):
        steps.append("label")
        node = node["label"]
    return steps, node, holder


def _child(node: Any, parts: Sequence[str], index: int) -> tuple[Step, int] | None:
    joined = [(".".join(parts[index:end]), end) for end in range(len(parts), index, -1)]
    if isinstance(node, dict):
        return next(((name, end) for name, end in joined if name in node), None)

    if not isinstance(node, list):
        return None

    for name, end in joined:
        at = next((i for i, item in enumerate(node) if _named(item) == name), None)
        if at is not None:
            return at, end
    part = parts[index]
    if part.isdigit() and int(part) < len(node):
        return int(part), index + 1

    if index + 1 == len(parts):
        for at, item in enumerate(node):
            name = _named(item)
            if name.startswith(part) and not KEY_CHARACTER.match(name[len(part) :]):
                return at, index + 1
    return None


def _named(item: Any) -> str:
    for name in NAMED_BY:
        value = item.get(name) if isinstance(item, dict) else None
        if isinstance(value, str) and value:
            return value
    return ""


def _is_text(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and set(node) == set(LOCALES)
        and all(isinstance(node[locale], str) for locale in LOCALES)
    )


def places(
    keys: Sequence[str], root: Path = REPOSITORY
) -> tuple[list[Place], list[str]]:
    """The place of every key of `keys` that writes a text, and the keys none does."""
    found: dict[str, Place] = {}
    missed = []
    for key in keys:
        try:
            place = located(key, root)
        except Refused:
            missed.append(key)
            continue
        found.setdefault(place.key, place)
    return list(found.values()), missed


def written_by(form: str, root: Path = REPOSITORY) -> list[Place]:
    """Every text the command `form` writes in its form and its copy, then every text
    of the shared vocabulary and of the shared copy files."""
    from app.core.commands import copy_files, form_files

    files = []
    if form in form_files():
        files.append((_relative(form_files()[form]), "form", form, f"{form}.form"))
    if form in copy_files():
        files.append((_relative(copy_files()[form]), "copy", form, form))
    files.append((VOCABULARY, "vocabulary", "vocabulary", "vocabulary"))
    for path in sorted((root / LANGUAGES).glob("*.yml")):
        files.append((f"{LANGUAGES}/{path.name}", "copy", path.stem, path.stem))
    found = []
    for relative, kind, owner, prefix in files:
        path = root / relative
        document = _document(path, relative)
        for key, steps, holder, node in _texts_in(document, prefix, [], ""):
            values = {locale: node[locale] for locale in LOCALES}
            found.append(
                Place(key, path, relative, kind, owner, tuple(steps), holder, values)
            )
    return found


def _texts_in(
    node: Any, key: str, steps: list[Step], holder: str
) -> Iterator[tuple[str, list[Step], str, Any]]:
    if _is_text(node):
        yield key, steps, holder, node
    elif isinstance(node, dict):
        holder = str(node["type"]) if node.get("type") else holder
        for name, child in node.items():
            if name != "facts":
                yield from _texts_in(child, f"{key}.{name}", [*steps, name], holder)
    elif isinstance(node, list):
        for index, child in enumerate(node):
            named = _named(child) or str(index)
            yield from _texts_in(child, f"{key}.{named}", [*steps, index], holder)


# provenance ---------------------------------------------------------------


def plain(text: str) -> str:
    """`text` as provenance compares it: Discord's markdown marks left out, its
    escapes read, its spaces one, in lower case."""
    text = text.replace("\u2060", "").replace("\ufe0f", "").replace("\xa0", " ")
    text = EMPHASIS.sub("", LINE_MARK.sub("", text))
    text = re.sub(r"\\(.)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


@cache
def _patterns(words: str) -> tuple[tuple[re.Pattern[str], int, str], ...]:
    variants = [words, *(line for line in words.split("\n") if "\n" in words)]
    found = {}
    for variant in variants:
        for shape in (variant, without_leading_emoji(variant), variant.lstrip("• ")):
            holed = plain(VARIABLE.sub(HOLE, shape))
            literal = holed.replace(HOLE, "")
            if holed in found or not re.search(r"\w", literal):
                continue
            parts = holed.split(HOLE)
            holes = ["(.*?)"] * (len(parts) - 1)
            if holes and not parts[-1]:
                holes[-1] = "(.*)"
            body = re.escape(parts[0]) + "".join(
                hole + re.escape(part) for hole, part in zip(holes, parts[1:])
            )
            if len(re.sub(r"\W", "", literal)) < SHORTEST:
                if holes:
                    continue
                pattern = f"^{body}$"
            else:
                start = r"(?<!\w)" if re.match(r"\w", holed) else ""
                end = r"(?!\w)" if re.search(r"\w$", holed) else ""
                pattern = start + body + end
            found[holed] = (re.compile(pattern), len(literal), max(parts, key=len))
    return tuple(found.values())


@dataclass(frozen=True)
class _Shown:
    size: int
    span: tuple[int, int]
    holes: tuple[tuple[int, int], ...]

    def covers(self, other: _Shown) -> bool:
        inside = self.span[0] <= other.span[0] and other.span[1] <= self.span[1]
        return inside and not any(
            start < other.span[1] and other.span[0] < end for start, end in self.holes
        )


def score(words: str, line: str) -> int:
    """How many characters of `words` the line `line` shows around its values, 0
    when the line does not show `words`."""
    shown = _shown(words, plain(line))
    return shown.size if shown else 0


def _shown(words: str, shown: str) -> _Shown | None:
    best = None
    for pattern, size, longest in _patterns(words):
        if longest not in shown or (best and best.size >= size):
            continue
        found = pattern.search(shown)
        if found:
            holes = tuple(found.span(group) for group in range(1, pattern.groups + 1))
            best = _Shown(size, found.span(), holes)
    return best


def provenance(
    line: str, locale: str, found: Sequence[Place], wider: Sequence[Place] = ()
) -> Json:
    """The keys of `found` whose words in `locale` draw `line`, most of the line
    first, else the keys of `wider` that draw most of it (marked `wider`): one,
    several to pick from, or none when the line is no text of Keiko's."""
    keys = _scored(line, locale, found)
    if not keys and wider:
        found_wider = _scored(line, locale, wider)
        top = found_wider[0]["score"] if found_wider else 0
        keys = [
            {**key, "wider": True}
            for key in found_wider
            if key["score"] * WIDER_SHARE[1] >= top * WIDER_SHARE[0]
            and key["score"] * 2 >= len(plain(line))
        ]
    if not keys:
        return {"found": "none", "keys": [], "says": NOT_KEIKOS}

    if len(keys) == 1:
        return {"found": "one", "keys": keys}
    return {"found": "several", "keys": keys, "says": SEVERAL}


def _scored(line: str, locale: str, found: Sequence[Place]) -> list[Json]:
    shown = plain(line)
    scored = sorted(
        (
            (drawn, place)
            for place in found
            if place.values.get(locale)
            and (drawn := _shown(place.values[locale], shown))
        ),
        key=lambda pair: (-pair[0].size, pair[1].key),
    )
    kept: list[tuple[_Shown, Place]] = []
    for drawn, place in scored:
        if place.key in {other.key for _, other in kept}:
            continue
        if not any(other.covers(drawn) for other, _ in kept):
            kept.append((drawn, place))
    return [{**place.json(), "score": drawn.size} for drawn, place in kept]


# the standard -------------------------------------------------------------


def standard(
    place: Place,
    locale: str,
    words: str,
    budgets: Mapping[str, int],
    screen: Sequence[str] = (),
) -> list[Finding]:
    """Every way `words`, the text of `place` in `locale`, leaves the standard: its
    budget (its values counted as their fallback or name), a dash, three dots
    outside a loading state, a title's leading emoji, an emoji it adds that the
    screen drawing `screen` (every emoji it draws) would then draw twice, a `•`
    inside a line, and a value its text did not read."""
    found: list[Finding] = []
    original = place.values[locale]
    checks: tuple[Check | None, ...] = (
        _budget(place, words, budgets),
        ("dash", {}) if DASH.search(words) else None,
        ("ellipsis", {}) if _loose_dots(place, words) else None,
        _title(place, words, original),
        ("bullet", {}) if _inline_bullet(words) else None,
    )
    for check in checks:
        if check:
            rule, fills = check
            says = filled(SAID[rule], locale=_locale(locale), **fills)
            found.append(Finding(RULE_OF.get(rule, rule), locale, says))
    found += _repeated(locale, words, original, screen)
    found += [
        Finding(
            "variable",
            locale,
            filled(SAID["variable"], name=name, locale=_locale(locale)),
        )
        for name in sorted(
            set(VARIABLE.findall(words)) - set(VARIABLE.findall(original))
        )
    ]
    return found


def warnings(
    place: Place,
    proposed: Mapping[str, str],
    budgets: Mapping[str, int],
    screen: Mapping[str, Sequence[str]] | None = None,
) -> list[Finding]:
    """Every warning a proposed text of `place` raises in each locale it changes, and
    the locale it leaves as it was when it changes only one."""
    changed = [locale for locale in LOCALES if proposed[locale] != place.values[locale]]
    found = [
        finding
        for locale in changed
        for finding in standard(
            place, locale, proposed[locale], budgets, (screen or {}).get(locale, ())
        )
    ]
    if len(changed) == 1:
        [kept] = [locale for locale in LOCALES if locale not in changed]
        found.append(
            Finding(
                "unchanged",
                kept,
                filled(
                    SAID["unchanged"],
                    locale=_locale(changed[0]),
                    other=_locale(kept),
                ),
            )
        )
    return found


def _budget(place: Place, words: str, budgets: Mapping[str, int]) -> Check | None:
    if place.kind != "form" or len(place.steps) < 3 or place.steps[-1] != "description":
        return None

    if place.steps[-3] != "steps" or place.holder in UNBUDGETED:
        return None

    name = "description" if place.holder == "intro" else "step_line"
    limit = budgets.get(name, 0)
    if name == "step_line" and "\n" in words:
        return "one_line", {}

    size = _measured(words)
    if limit and size > limit:
        return name, {"size": str(size), "limit": str(limit)}
    return None


def _measured(words: str) -> int:
    try:
        found = pieces(words)
    except TokenError:
        return len(words)
    return sum(
        len(piece) if isinstance(piece, str) else len(piece.fallback or piece.name)
        for piece in found
    )


def _loose_dots(place: Place, words: str) -> bool:
    if not ELLIPSIS.search(words) or place.key in LOADING_EXCEPTIONS:
        return False
    return not any(part.endswith("ing") for part in place.key.split("."))


def _title(place: Place, words: str, original: str) -> Check | None:
    if place.key.rsplit(".", 1)[-1] != "title" or words == original:
        return None

    had = _leading(original)
    has = _leading(words)
    if had and has != 1:
        return "title_emoji", {}

    if not had and has:
        return "title_no_emoji", {}
    return None


def _leading(words: str) -> int:
    found = LEADING_EMOJI.match(words.lstrip("#> -").lstrip())
    return len(EMOJI.findall(found.group(0))) if found else 0


def _inline_bullet(words: str) -> bool:
    return "•" in words.removeprefix("-# ").lstrip().removeprefix("•")


def _repeated(
    locale: str, words: str, original: str, screen: Sequence[str]
) -> list[Finding]:
    before, after = Counter(_emoji_of(original)), Counter(_emoji_of(words))
    drawn = Counter(_bare(emoji) for emoji in screen) - before + after
    shown = {_bare(emoji): emoji for emoji in reversed(EMOJI.findall(words))}
    return [
        Finding(
            "emoji_twice",
            locale,
            filled(SAID["emoji_twice"], emoji=emoji, locale=_locale(locale)),
        )
        for bare, emoji in shown.items()
        if drawn[bare] > 1 and after[bare] > before[bare]
    ]


def _emoji_of(words: str) -> list[str]:
    return [_bare(found) for found in EMOJI.findall(words)]


def _bare(emoji: str) -> str:
    return emoji.replace("\ufe0f", "")


def drawn_emoji(components: Sequence[Any]) -> list[str]:
    """Every emoji a screen draws itself, as the standard card counts them: in its
    texts but the values (a quoted line, a value beside its label, a code block),
    on its buttons (a button repeated with its label once) and in the option a
    select shows."""
    drawn: list[str] = []
    buttons: set[tuple[str, str]] = set()
    for part in _parts(components):
        if part.get("type") == 10:
            for line in FENCED.sub("", part.get("content") or "").split("\n"):
                if not line.startswith(">"):
                    drawn += _emoji_of(INLINE_VALUE.sub(r"\1", line))
        elif part.get("type") == 2:
            emoji = (part.get("emoji") or {}).get("name") or ""
            if emoji and (part.get("label"), emoji) not in buttons:
                buttons.add((part.get("label") or "", emoji))
                drawn += _emoji_of(emoji)
        for option in part.get("options") or ():
            if option.get("default"):
                drawn += _emoji_of(option.get("label") or "")
                drawn += _emoji_of((option.get("emoji") or {}).get("name") or "")
    return drawn


def _parts(node: Any) -> Iterator[Mapping[str, Any]]:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _parts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _parts(value)


def _locale(locale: str) -> Mapping[str, str]:
    return {said: LOCALE_NAMES[said][locale] for said in LOCALES}


def filled(says: Mapping[str, str], **fills: str | Mapping[str, str]) -> dict[str, str]:
    """`says`, one sentence per locale, with each of `fills` written in: a word, or
    a word per locale."""
    out = {}
    for said, sentence in says.items():
        values = {
            name: value if isinstance(value, str) else value[said]
            for name, value in fills.items()
        }
        out[said] = sentence.format(**values)
    return out


SAID = {
    "description": {
        "pt-br": "O texto em {locale} tem {size} caracteres, acima dos {limit} de "
        "uma descrição.",
        "en-us": "The {locale} text has {size} characters, over the {limit} a "
        "description keeps to.",
    },
    "step_line": {
        "pt-br": "O texto em {locale} tem {size} caracteres, acima dos {limit} da "
        "linha de um passo.",
        "en-us": "The {locale} text has {size} characters, over the {limit} a step "
        "line keeps to.",
    },
    "one_line": {
        "pt-br": "O texto em {locale} tem mais de uma linha, e a linha de um passo é "
        "uma só.",
        "en-us": "The {locale} text runs over one line, and a step line keeps to one.",
    },
    "dash": {
        "pt-br": "O texto em {locale} tem um travessão ou uma meia-risca. Use vírgula "
        "ou ponto.",
        "en-us": "The {locale} text has an em or en dash. Use a comma or a period.",
    },
    "ellipsis": {
        "pt-br": "Reticências no texto em {locale} só cabem num estado em andamento "
        "(carregando, sincronizando).",
        "en-us": "Three dots in the {locale} text belong to an in-progress state only "
        "(loading, syncing).",
    },
    "title_emoji": {
        "pt-br": "O título em {locale} precisa começar com exatamente um emoji.",
        "en-us": "The {locale} title needs to start with exactly one emoji.",
    },
    "title_no_emoji": {
        "pt-br": "O título em {locale} não leva emoji no começo: a tela já põe um. "
        "Tire o emoji.",
        "en-us": "The {locale} title takes no emoji at the start: the screen adds one. "
        "Remove the emoji.",
    },
    "emoji_twice": {
        "pt-br": "O {emoji} do texto em {locale} já aparece nesta tela.",
        "en-us": "The {emoji} of the {locale} text already shows on this screen.",
    },
    "bullet": {
        "pt-br": "O texto em {locale} usa • no meio da linha. O • só abre um rodapé.",
        "en-us": "The {locale} text has • inside a line. A • opens a footer only.",
    },
    "variable": {
        "pt-br": "{name} é novo no texto em {locale}, e o bot só preenche os valores "
        "deste lugar.",
        "en-us": "{name} is new in the {locale} text, and the bot fills only the "
        "values of this place.",
    },
    "unchanged": {
        "pt-br": "Você mudou só o texto em {locale}. O texto em {other} fica como "
        "estava.",
        "en-us": "You changed the {locale} text only. The {other} text stays as it "
        "was.",
    },
}


# writing ------------------------------------------------------------------


def written_text(place: Place, proposed: Mapping[str, str]) -> str:
    """The file of `place` with its text in both locales written as `proposed`, every
    other byte as it was, refused when a locale is missing or the loader that reads
    the file refuses it."""
    missing = [
        locale for locale in LOCALES if not isinstance(proposed.get(locale), str)
    ]
    if missing:
        raise Refused(f"{place.key}: no {' or '.join(missing)} text given", place.key)
    before = place.path.read_text(encoding="utf-8")
    try:
        after = replaced(
            before, place.steps, {locale: proposed[locale] for locale in LOCALES}
        )
    except LayoutError as error:
        raise Refused(f"{place.relative}: {error}", place.key) from None
    checked(place, after)
    return after


def checked(place: Place, text: str) -> None:
    """Refuse `text` for the file of `place` when the loader that reads that file
    refuses it: the copy schema and its tokens for a copy file, the vocabulary's
    reader for the vocabulary, the form compiler for a form."""
    from app.forms.form.form_yaml import CompileError, compile_form, vocabulary_from

    field = place.key
    try:
        if place.kind == "form":
            compile_form(place.owner, strict_yaml(text, place.relative))
        elif place.kind == "vocabulary":
            with tempfile.TemporaryDirectory(prefix="keiko-vocabulary-") as folder:
                candidate = Path(folder, "vocabulary.yml")
                candidate.write_text(text, encoding="utf-8")
                vocabulary_from(candidate)
        else:
            _copy_checked(place, text)
    except Refused:
        raise
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or field
        raise Refused(f"{place.relative}: {where}: {first['msg']}", where) from None
    except (CompileError, RefusedFile, TokenError, ValueError) as error:
        where = str(getattr(error, "field", "") or getattr(error, "where", "") or field)
        raise Refused(f"{place.relative}: {error}", where) from None


def _copy_checked(place: Place, text: str) -> None:
    from app.core.copy_schema import validated
    from app.core.facts import finished_texts, global_catalog, with_context
    from app.forms.form.form_yaml import shared_vocabulary

    document = strict_yaml(text, place.relative)
    loaded = with_context(document, place.relative, shared_vocabulary().texts)
    validated(finished_texts(loaded), place.owner, place.shared)
    own = [] if place.shared else list(document.get("facts") or {})
    names = [*own, *global_catalog().facts]
    words = loaded
    for step in place.steps:
        words = words[step]
    for locale in LOCALES:
        for token in tokens(words[locale]):
            if token.kind != "fact":
                problem = f"{token.written}: a copy text reads no {token.kind} here"
            elif token.name not in names:
                problem = f"{token.written} is no fact of {place.owner} or global"
            else:
                continue
            raise Refused(f"{place.relative}: {place.key}: {problem}", place.key)


# screens ------------------------------------------------------------------


def lines(payload: Mapping[str, Any]) -> list[Json]:
    """Every line of text a payload draws, with the JSON path of the field that
    holds it and its number there: the message's and each text's lines (a code block
    kept whole), a modal's title, each embed's title and description, each button's
    label and each select's placeholder."""
    fields = [("content", payload.get("content"))]
    fields.append(("modal.title", (payload.get("modal") or {}).get("title")))
    for path, part in _paths(payload, ""):
        name = NAMED_FIELD.get(part.get("type"), "placeholder")
        fields.append((f"{path}.{name}", part.get(name)))
    for index, embed in enumerate(payload.get("embeds") or ()):
        fields += [(f"embeds.{index}.{name}", embed.get(name)) for name in TITLED]
    return [
        {"path": path, "line": number, "text": line}
        for path, text in fields
        if isinstance(text, str)
        for number, line in enumerate(_units(text))
        if line.strip()
    ]


def _paths(node: Any, path: str) -> Iterator[tuple[str, Mapping[str, Any]]]:
    if isinstance(node, dict):
        if "type" in node:
            yield path, node
        for key, value in node.items():
            if key != "embeds" or path:
                yield from _paths(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _paths(value, f"{path}.{index}")


def _units(content: str) -> list[str]:
    out: list[str] = []
    block: list[str] = []
    for line in content.split("\n"):
        if block:
            block.append(line)
            if line.rstrip().endswith("```"):
                out.append("\n".join(block))
                block = []
        elif line.startswith("```") and not (
            len(line) > 3 and line.rstrip().endswith("```")
        ):
            block = [line]
        else:
            out.append(line)
    if block:
        out.append("\n".join(block))
    return out


def buttons(
    payload: Mapping[str, Any],
    locale: str,
    labels: Mapping[str, Mapping[str, str]],
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
) -> list[Json]:
    """Every button a payload draws: its path, label, style and emoji, the button of
    app/languages/buttons.yml whose label it wears (`labels`, by name) and the row of
    the screen's component (`rows`) that places it, with its index there."""
    named = {words[locale]: name for name, words in labels.items() if words.get(locale)}
    found = []
    for path, part in _paths(payload, ""):
        if part.get("type") != 2:
            continue
        name = named.get(part.get("label") or "", "")
        row, index = _row_of(name, path, payload, rows, named)
        found.append(
            {
                "path": path,
                "label": part.get("label") or "",
                "style": STYLES.get(int(part.get("style") or 2), "secondary"),
                "emoji": (part.get("emoji") or {}).get("name") or "",
                "button": name,
                "row": row,
                "index": index,
            }
        )
    return found


def _row_of(
    name: str,
    path: str,
    payload: Mapping[str, Any],
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
    named: Mapping[str, str],
) -> tuple[str, int | None]:
    if not name:
        return "", None

    siblings = _at(payload, path.rsplit(".", 1)[0]) if "." in path else None
    beside = {
        named.get(item.get("label") or "", "")
        for item in (siblings if isinstance(siblings, list) else ())
        if isinstance(item, dict) and item.get("type") == 2
    } - {""}
    holding = [
        (row, [button.get("name") for button in listed])
        for row, listed in rows.items()
        if any(button.get("name") == name for button in listed)
    ]
    holding.sort(key=lambda pair: -len(beside & set(pair[1])))
    if not holding:
        return "", None

    row, names = holding[0]
    return row, names.index(name)


def _at(node: Any, path: str) -> Any:
    for part in path.split("."):
        if isinstance(node, list) and part.isdigit():
            node = node[int(part)]
        elif isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def step_of(
    form: str, screen: str, root: Path = REPOSITORY
) -> tuple[Path, str, list[Step], Any] | None:
    """The form file of `form`, its path from the repository, and the path to and
    the mapping of the step a screen named `screen` draws, None when it draws none."""
    from app.core.commands import form_files

    if form not in form_files():
        return None

    relative = _relative(form_files()[form])
    path = root / relative
    document = _document(path, relative)
    wanted = screen.split("+", 1)[0].split("#", 1)[0]
    for steps, step in _steps(document.get("steps") or [], ["steps"]):
        if step.get("key") == wanted:
            return path, relative, steps, step
    return None


def _steps(listed: Sequence[Any], at: list[Step]) -> Iterator[tuple[list[Step], Any]]:
    for index, step in enumerate(listed):
        if isinstance(step, dict):
            yield [*at, index], step
            yield from _steps(step.get("steps") or [], [*at, index, "steps"])


def sections(
    step: Mapping[str, Any],
    payload: Mapping[str, Any],
    locale: str,
    vocabulary: Mapping[str, Mapping[str, str]],
) -> list[Json]:
    """Every section of a card step in the order its form writes them: its key,
    type, emoji and label in both locales, and the JSON path of the part of the
    payload that draws its label, None when the screen does not draw it."""
    drawn = [
        (item["path"].removesuffix(".content"), item["text"])
        for item in lines(payload)
        if item["path"].endswith(".content")
    ]
    out = []
    for section in step.get("sections") or ():
        words = label_of(section, vocabulary)
        at = None
        if words.get(locale):
            heading = f"{section.get('emoji') or ''} {words[locale]}".strip()
            at = next((path for path, text in drawn if score(heading, text)), None)
        out.append(
            {
                "key": section.get("key") or "",
                "type": section.get("type") or "",
                "emoji": section.get("emoji") or "",
                "label": words,
                "at": at,
            }
        )
    return out


def label_of(
    section: Mapping[str, Any], vocabulary: Mapping[str, Mapping[str, str]]
) -> dict[str, str]:
    """The label of a section of a form in each locale, a `${ref.<name>}` read in the
    vocabulary; empty when it writes none."""
    label = section.get("label")
    if isinstance(label, str) and (named := REFERENCE.match(label)):
        label = vocabulary.get(named.group(1))
    return dict(label) if _is_text(label) else {}


def moved_sections(
    form: str, step: str, moved: int | str, to: int, root: Path = REPOSITORY
) -> tuple[Path, str, str, list[Any]]:
    """The form file of `form` with the section `moved` (its key or its place) of the
    step `step` moved to place `to`, checked by the form compiler: its path, its
    path from the repository, its new text, and the sections in their new order."""
    from app.forms.form.form_yaml import CompileError, compile_form

    found = step_of(form, step, root)
    if found is None or found[3].get("key") != step:
        raise Refused(f"{form}: its form has no step {step}", "step")
    path, relative, steps, holder = found
    listed = list(holder.get("sections") or ())
    keys = [str(section.get("key") or "") for section in listed]
    start = keys.index(moved) if isinstance(moved, str) and moved in keys else moved
    if not isinstance(start, int) or not 0 <= start < len(listed):
        raise Refused(f"{relative}: the step {step} has no section {moved}", "from")
    if not isinstance(to, int) or not 0 <= to < len(listed):
        raise Refused(f"{relative}: the step {step} has no place {to}", "to")
    before = path.read_text(encoding="utf-8")
    try:
        after = reordered(before, [*steps, "sections"], start, to)
    except LayoutError as error:
        raise Refused(f"{relative}: {error}", "sections") from None
    try:
        compile_form(form, strict_yaml(after, relative))
    except CompileError as error:
        raise Refused(f"{relative}: {error}", error.field or "sections") from None
    listed.insert(to, listed.pop(start))
    return path, relative, after, listed
