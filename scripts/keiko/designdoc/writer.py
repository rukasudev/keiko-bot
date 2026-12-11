"""A catalog file written in its canonical layout: the keys in the order its schema
gives (the order `tests/test_yaml_layout.py` checks), each block its model gives a
comment line under that line, after a blank line unless it opens its mapping, each
open block under the `# open:` line the file already had, the items of a list of
commented blocks a blank line apart, a list of names (values without a space) inline
when it fits the line, a sentence too long for its line folded (`>-`) at `WIDTH`
columns, and every other scalar as PyYAML writes it.

A copy file or a form is never written again whole: an edit rewrites the scalars it
changes (`replaced`) or moves the lines of one list item (`reordered`), and every
other byte of the file stays as it was."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

import yaml

from scripts.keiko.yamldoc.files import OPEN_COMMENT, read_file
from scripts.keiko.yamldoc.schema import Model, Schema, Shape

INDENT = 2
WIDTH = 88


class LayoutError(ValueError):
    """A document the writer cannot lay out by its schema."""


class Refused(ValueError):
    """An edit the tool does not apply, and why, naming the field."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message)
        self.field = field


Step = str | int


def comments(schema: Schema, text: str, path: str) -> dict[str, str]:
    """The `# open:` line above each open block of the file `text`, by the model and
    field it belongs to (`Component.rows`), and the root's under the empty name."""
    found = {
        f"{note.model}.{note.field}": note.comment
        for note in read_file(schema, text, path).notes
    }
    first = text.split("\n", 1)[0].strip()
    if schema.root.opens() and first.startswith(OPEN_COMMENT):
        found[""] = first
    return found


def written(document: Any, schema: Schema, notes: Mapping[str, str]) -> str:
    """`document` written by `schema`, with the `# open:` lines of `notes`."""
    lines = _Emitter(schema, notes).root(document)
    return "\n".join(lines) + "\n"


def rewritten(text: str, document: Any, schema: Schema, path: str) -> str:
    """`document` written in the layout of the file `path`, which holds `text`."""
    return written(document, schema, comments(schema, text, path))


class _Emitter:
    def __init__(self, schema: Schema, notes: Mapping[str, str]) -> None:
        self.schema = schema
        self.notes = notes

    def root(self, document: Any) -> list[str]:
        shape = self.schema.root
        if not isinstance(document, dict):
            raise LayoutError("a catalog file is one mapping")
        lines = self.block(document, shape, 0)
        note = self.notes.get("")
        return [note, *lines] if note and shape.opens() else lines

    def block(self, value: Mapping[str, Any], shape: Shape, indent: int) -> list[str]:
        shape = self.chosen(value, shape)
        if shape.kind == "model":
            return self.mapping(value, self.schema.models[shape.name], indent)

        if shape.kind == "kinds":
            kinds = self.schema.kinds[shape.name]
            member = kinds.member(str(value.get(kinds.key)))
            if member is None:
                raise LayoutError(
                    f"no {kinds.name} is `{kinds.key}: {value.get(kinds.key)}`"
                )
            model = self.schema.models[member.model]
            return self.mapping(value, model, indent, kinds.key)

        child = shape.children[0] if shape.children else Shape("any")
        return [
            line
            for key, item in value.items()
            for line in self.entry(str(key), item, child, indent)
        ]

    def mapping(
        self, value: Mapping[str, Any], model: Model, indent: int, first: str = ""
    ) -> list[str]:
        unknown = [key for key in value if model.field(str(key)) is None]
        if unknown:
            raise LayoutError(f"{model.name} has no key {', '.join(map(str, unknown))}")
        keys = sorted(value, key=lambda name: model.position(str(name), first))
        lines: list[str] = []
        for key in keys:
            field = model.field(str(key))
            assert field is not None
            if field.comment:
                lines += [""] if lines else []
                lines.append(f"{' ' * indent}# {field.comment}")
            note = self.notes.get(f"{model.name}.{key}")
            if note and field.shape.opens():
                lines.append(" " * indent + note)
            lines += self.entry(str(key), value[key], field.shape, indent)
        return lines

    def entry(self, key: str, value: Any, shape: Shape, indent: int) -> list[str]:
        pad = " " * indent
        name = _scalar(key, indent)
        if isinstance(value, dict) and value:
            return [f"{pad}{name}:", *self.block(value, shape, indent + INDENT)]

        inline = _inline(value, len(pad) + len(name) + 2)
        if inline:
            return [f"{pad}{name}: {inline}"]

        if isinstance(value, list) and value:
            return [f"{pad}{name}:", *self.items(value, shape, indent)]

        column = len(pad) + len(name) + 2
        return [f"{pad}{name}: {_text(value, indent, column, indent + INDENT)}"]

    def items(self, values: Sequence[Any], shape: Shape, indent: int) -> list[str]:
        shape = self.chosen(values, shape)
        child = shape.children[0] if shape.children else Shape("any")
        pad = " " * indent
        apart = self.commented(child)
        lines: list[str] = []
        for value in values:
            lines += [""] if apart and lines else []
            if isinstance(value, dict) and value:
                inner = self.block(value, child, indent + INDENT)
            elif isinstance(value, list) and value:
                inner = self.items(value, child, indent + INDENT)
            else:
                text = _text(value, indent + INDENT, len(pad) + 2, indent + INDENT)
                lines.append(f"{pad}- {text}")
                continue
            if inner[0].lstrip().startswith("#"):
                raise LayoutError("a list item cannot open on a comment line")
            lines.append(f"{pad}- {inner[0][indent + INDENT :]}")
            lines += inner[1:]
        return lines

    def commented(self, shape: Shape) -> bool:
        if shape.kind != "model":
            return False
        return any(field.comment for field in self.schema.models[shape.name].fields)

    def chosen(self, value: Any, shape: Shape) -> Shape:
        if shape.kind != "one_of":
            return shape

        wanted = "list" if isinstance(value, list) else None
        for child in shape.children:
            if wanted and child.kind == wanted:
                return child

            if not wanted and child.kind == "model":
                fields = {field.name for field in self.schema.models[child.name].fields}
                if set(value) <= fields:
                    return child
            if not wanted and child.kind in ("open", "kinds"):
                return child
        raise LayoutError(f"no shape of {shape} fits {value!r}")


def _scalar(value: Any, indent: int) -> str:
    if isinstance(value, dict):
        return "{}"

    if isinstance(value, list):
        return "[]"

    dumped = yaml.safe_dump(
        {"k": value}, allow_unicode=True, width=float("inf"), sort_keys=False
    )
    text = dumped[len("k: ") :].rstrip("\n")
    first, *rest = text.split("\n")
    return "\n".join([first, *(" " * indent + line for line in rest)])


def _inline(value: Any, column: int) -> str:
    if not isinstance(value, list) or not value:
        return ""

    if any(isinstance(item, (dict, list)) or " " in str(item) for item in value):
        return ""

    dumped = yaml.safe_dump(
        value, allow_unicode=True, default_flow_style=True, width=float("inf")
    ).rstrip("\n")
    return dumped if column + len(dumped) <= WIDTH else ""


def _text(value: Any, indent: int, column: int, block: int) -> str:
    plain = _scalar(value, indent)
    if not isinstance(value, str) or column + len(plain) <= WIDTH:
        return plain

    return _folded(value, block) or plain


def _folded(value: str, indent: int) -> str:
    if " " not in value or value != value.strip():
        return ""

    if any(mark in value for mark in ("  ", "\n", "\t")):
        return ""

    lines: list[str] = []
    for word in value.split(" "):
        if lines and indent + len(lines[-1]) + 1 + len(word) <= WIDTH:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    pad = " " * indent
    block = ">-\n" + "\n".join(pad + line for line in lines)
    loaded = yaml.safe_load(f"k: {block}\n".replace("\n" + pad, "\n" + "  "))
    return block if loaded == {"k": value} else ""


def scalar(value: str) -> str:
    """`value` as a copy file writes a text: plain when PyYAML writes it plain on one
    line, else double-quoted with its line breaks as `\\n`."""
    plain = _scalar(value, 0)
    if "\n" not in plain and not plain.startswith(("'", '"')):
        return plain
    return json.dumps(value, ensure_ascii=False)


def replaced(text: str, steps: Sequence[Step], values: Mapping[str, str]) -> str:
    """`text` with the scalar of each key of `values` in the mapping at `steps` written
    anew, every other byte as it was; a value that does not change keeps its bytes."""
    node = _node(yaml.compose(text), steps)
    if not isinstance(node, yaml.MappingNode):
        raise LayoutError(f"{_where(steps)} is no mapping")
    found = {key.value: value for key, value in node.value}
    missing = [key for key in values if not isinstance(found.get(key), yaml.ScalarNode)]
    if missing:
        raise LayoutError(f"{_where(steps)} has no text {', '.join(sorted(missing))}")
    changed = [found[key] for key in values if found[key].value != values[key]]
    out = text
    for value in sorted(changed, key=lambda node: -node.start_mark.index):
        start, end = value.start_mark.index, value.end_mark.index
        old = out[start:end]
        kept = old[len(old.rstrip("\n")) :]
        words = values[next(key for key in values if found[key] is value)]
        out = out[:start] + scalar(words) + kept + out[end:]
    expected = copy.deepcopy(yaml.safe_load(text))
    _at(expected, steps).update(values)
    if yaml.safe_load(out) != expected:
        raise LayoutError(f"{_where(steps)}: the text could not be written in place")
    return out


def reordered(text: str, steps: Sequence[Step], moved: int, target: int) -> str:
    """`text` with item `moved` of the block list at `steps` moved to place `to`, each
    item's lines kept as they were and the blank lines between items left in place."""
    node = _node(yaml.compose(text), steps)
    if not isinstance(node, yaml.SequenceNode) or node.flow_style:
        raise LayoutError(f"{_where(steps)} is no block list")
    items = node.value
    if not (0 <= moved < len(items) and 0 <= target < len(items)):
        raise LayoutError(f"{_where(steps)} has no place {moved} or {target}")
    lines = text.splitlines(keepends=True)
    starts = [item.start_mark.line for item in items]
    last = node.end_mark
    stop = (
        last.line
        if not lines[last.line : last.line + 1]
        or not lines[last.line][: last.column].strip()
        else last.line + 1
    )
    bounds = [*starts, stop]
    chunks, gaps = [], []
    for index in range(len(items)):
        chunk = lines[bounds[index] : bounds[index + 1]]
        body = len(chunk)
        while body > 1 and not chunk[body - 1].strip():
            body -= 1
        chunks.append(chunk[:body])
        gaps.append(chunk[body:])
    order = list(range(len(items)))
    order.insert(target, order.pop(moved))
    middle = [
        line for place, item in enumerate(order) for line in chunks[item] + gaps[place]
    ]
    out = "".join(lines[: starts[0]] + middle + lines[stop:])
    expected = copy.deepcopy(yaml.safe_load(text))
    listed = _at(expected, steps)
    listed.insert(target, listed.pop(moved))
    if yaml.safe_load(out) != expected:
        raise LayoutError(f"{_where(steps)}: the list could not be moved in place")
    return out


def _node(root: yaml.Node | None, steps: Sequence[Step]) -> yaml.Node:
    node = root
    for step in steps:
        if isinstance(node, yaml.MappingNode):
            node = next((value for key, value in node.value if key.value == step), None)
        elif isinstance(node, yaml.SequenceNode) and isinstance(step, int):
            node = node.value[step] if 0 <= step < len(node.value) else None
        else:
            node = None
        if node is None:
            raise LayoutError(f"{_where(steps)}: the file has no {step}")
    if node is None:
        raise LayoutError("the file is empty")
    return node


def _at(document: Any, steps: Sequence[Step]) -> Any:
    node = document
    for step in steps:
        node = node[step]
    return node


def _where(steps: Sequence[Step]) -> str:
    return ".".join(str(step) for step in steps) or "the file"
