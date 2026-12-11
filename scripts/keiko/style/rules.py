"""The layout rules of the code standards, each read from a file's source."""

import ast
import fnmatch
import io
import os
import re
import tokenize
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

AREAS = ("app", "scripts", "tests")
MODULE_AREAS = ("app/", "scripts/")
FROZEN = (
    "app/migrations/schema/000[1-9]_*.py",
    "app/migrations/data/000[1-9]_*.py",
    "app/migrations/data/001[0-8]_*.py",
)
WORDS = frozenset(
    {
        "id",
        "up",
        "no",
        "me",
        "x",
        "y",
        "by",
        "do",
        "ts",
        "ui",
        "xp",
        "tz",
        "ex",
        "nx",
        "ml",
    }
)
SECTION_MARKER = re.compile(r"#\s*(?:[-=]{3,}|.*\s[-=]{3,}\s*$)")
DIRECTIVE = re.compile(r"#\s*(?:noqa\b|type:|isort:|fmt:|pragma\b)")
BINDINGS = {
    ast.arg: "arg",
    ast.ExceptHandler: "name",
    ast.alias: "asname",
    ast.FunctionDef: "name",
    ast.AsyncFunctionDef: "name",
    ast.ClassDef: "name",
    ast.MatchAs: "name",
    ast.MatchStar: "name",
    ast.MatchMapping: "rest",
}
BLOCK_HOLDERS = (ast.ExceptHandler, ast.match_case)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)


@dataclass(frozen=True)
class Misplaced:
    """A top-level definition out of order, and the definition it must sit beside."""

    name: str
    anchor: str
    position: int = field(default=-1, compare=False)
    anchor_position: int = field(default=-1, compare=False)


def python_files(root: str, *areas: str) -> Iterator[str]:
    """Every Python file of the areas, relative to the root, the frozen files left out."""
    for area in areas:
        if os.path.isfile(os.path.join(root, area)):
            yield area
            continue

        for folder, subfolders, filenames in os.walk(os.path.join(root, area)):
            subfolders[:] = sorted(name for name in subfolders if name != "__pycache__")
            for filename in sorted(filenames):
                full = os.path.join(folder, filename)
                path = os.path.relpath(full, root).replace(os.sep, "/")
                if filename.endswith(".py") and not is_frozen(path):
                    yield path


def is_frozen(path: str) -> bool:
    """Whether a path is a migration already applied, whose bytes the runner pins."""
    return any(fnmatch.fnmatch(path, pattern) for pattern in FROZEN)


def is_test_module(path: str) -> bool:
    """Whether a path is a test module that pytest collects."""
    return path.startswith("tests/") and os.path.basename(path).startswith("test_")


def is_module(path: str) -> bool:
    """Whether a path is a module of the app or of the tooling."""
    return path.startswith(MODULE_AREAS)


def blocks(node: ast.AST) -> Iterator[list[ast.stmt]]:
    """The blocks of statements a node holds, an `except`'s and a `case`'s included."""
    for _field, value in ast.iter_fields(node):
        if not isinstance(value, list) or not value:
            continue

        if isinstance(value[0], ast.stmt):
            yield value
        for item in value:
            if isinstance(item, BLOCK_HOLDERS):
                yield item.body


def returns(statement: ast.stmt) -> bool:
    """Whether a block of a compound statement ends in a `return`, an `elif` included."""
    if isinstance(statement, DEFINITIONS):
        return False

    for block in blocks(statement):
        last = block[-1]
        if isinstance(last, ast.Return):
            return True

        elif_returns = isinstance(statement, ast.If) and block is statement.orelse
        if elif_returns and isinstance(last, ast.If) and returns(last):
            return True

    return False


def tight_returns(source: str) -> list[int]:
    """The lines where a block that returns is followed by more code with no blank line."""
    lines = source.splitlines()
    found = []
    for node in ast.walk(ast.parse(source)):
        for block in blocks(node):
            for statement, following in zip(block, block[1:]):
                if not returns(statement) or isinstance(following, ast.Return):
                    continue

                decorators = getattr(following, "decorator_list", [])
                start = min([following.lineno, *(item.lineno for item in decorators)])
                between = lines[statement.end_lineno : start - 1]
                if all(line.strip() for line in between):
                    found.append(statement.end_lineno)
    return sorted(found)


def full_line_comments(source: str) -> dict[int, str]:
    """Every comment that stands alone on its line, by line number."""
    lines = source.splitlines()
    found = {}
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue

        row, column = token.start
        if not lines[row - 1][:column].strip():
            found[row] = token.string
    return found


def section_markers(source: str) -> list[int]:
    """The lines of every section marker, a title written between two of them included."""
    comments = full_line_comments(source)
    markers = sorted(
        row for row, text in comments.items() if SECTION_MARKER.match(text)
    )
    found = set(markers)
    for start, end in zip(markers, markers[1:]):
        between = range(start + 1, end)
        if all(row in comments for row in between):
            found.update(between)
    return sorted(found)


def comment_blocks(source: str) -> list[int]:
    """The first line of every run of two or more comment lines; directives are no prose."""
    rows = [
        row
        for row, text in full_line_comments(source).items()
        if not DIRECTIVE.match(text) and not (row == 1 and text.startswith("#!"))
    ]
    runs: list[list[int]] = []
    for row in rows:
        if runs and runs[-1][-1] == row - 1:
            runs[-1].append(row)
        else:
            runs.append([row])
    return [run[0] for run in runs if len(run) > 1]


def short_names(source: str) -> list[str]:
    """The one- and two-letter names a file binds, the real words of WORDS aside."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        for name in _bound_names(node):
            if len(name) <= 2 and name not in WORDS and not name.startswith("_"):
                found.add(name)
    return sorted(found)


def _bound_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id] if isinstance(node.ctx, ast.Store) else []

    field_name = BINDINGS.get(type(node))
    bound = getattr(node, field_name) if field_name else None
    return [bound] if bound else []


def helpers_above_callers(source: str) -> list[Misplaced]:
    """The private helpers of a module defined above the first definition calling them."""
    body = ast.parse(source).body
    reads = {
        index: _globals_read(node)
        for index, node in enumerate(body)
        if isinstance(node, DEFINITIONS)
    }
    helpers = {
        name: index
        for name, index in unique_definitions(body).items()
        if _is_helper(name) and isinstance(body[index], FUNCTIONS)
    }
    named = {index: name for name, index in helpers.items()}
    callers = {
        name: {
            position
            for position, read in reads.items()
            if position != index and name in read
        }
        for name, index in helpers.items()
    }
    cycles = _cycles(
        {
            name: {named[position] for position in found if position in named}
            for name, found in callers.items()
        }
    )
    annotated = evaluates_annotations(body)
    pinned = loads(
        node for statement in body for node in definition_time(statement, annotated)
    )
    found = []
    for name in sorted(set(helpers) - pinned, key=helpers.__getitem__):
        counted = [
            position
            for position in callers[name]
            if named.get(position) not in cycles[name]
        ]
        first = min(counted, default=-1)
        if helpers[name] < first:
            found.append(Misplaced(name, body[first].name, helpers[name], first))
    return found


def helpers_below_tests(source: str) -> list[Misplaced]:
    """The helpers and fixtures of a test module defined below the first test using them,
    a `Test*` class counting as a test."""
    body = ast.parse(source).body
    tests = {
        index: _globals_read(node) | _parameters(node)
        for index, node in enumerate(body)
        if _is_test(node)
    }
    found = []
    for name, index in unique_definitions(body).items():
        if index in tests:
            continue

        used_as = {name, _fixture_name(body[index]) or name}
        users = [position for position, read in tests.items() if used_as & read]
        if users and users[0] < index:
            found.append(Misplaced(name, body[users[0]].name, index, users[0]))
    return found


def unique_definitions(body: list[ast.stmt]) -> dict[str, int]:
    """The index of every top-level definition whose name is defined once."""
    names = [node.name for node in body if isinstance(node, DEFINITIONS)]
    return {
        node.name: index
        for index, node in enumerate(body)
        if isinstance(node, DEFINITIONS) and names.count(node.name) == 1
    }


def definition_time(node: ast.stmt, annotated: bool = True) -> list[ast.AST]:
    """The parts of a top-level statement Python runs when the module is imported."""
    if isinstance(node, FUNCTIONS):
        arguments = node.args
        every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        every += [extra for extra in (arguments.vararg, arguments.kwarg) if extra]
        annotations = [arg.annotation for arg in every if arg.annotation]
        annotations += [node.returns] if node.returns else []
        defaults = [*arguments.defaults, *filter(None, arguments.kw_defaults)]
        return [*node.decorator_list, *defaults, *(annotations if annotated else [])]

    if isinstance(node, ast.ClassDef):
        found = [*node.decorator_list, *node.bases, *node.keywords]
        for statement in node.body:
            found += definition_time(statement, annotated)
        return found

    return [node]


def evaluates_annotations(body: list[ast.stmt]) -> bool:
    """Whether a module runs its annotations, having no `from __future__ import annotations`."""
    return not any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in body
    )


def loads(nodes: Iterable[ast.AST]) -> set[str]:
    """Every name the nodes read."""
    return {
        node.id
        for root in nodes
        for node in ast.walk(root)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }


def _is_helper(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _globals_read(node: ast.stmt) -> set[str]:
    parts = _call_time(node)
    inner = [found for part in parts for found in ast.walk(part)]
    shadowed = {
        found.id
        for found in inner
        if isinstance(found, ast.Name) and isinstance(found.ctx, ast.Store)
    }
    shadowed |= {found.name for found in inner if isinstance(found, DEFINITIONS)}
    return loads(parts) - shadowed


def _call_time(node: ast.stmt) -> list[ast.AST]:
    if isinstance(node, FUNCTIONS):
        return list(node.body)

    if isinstance(node, ast.ClassDef):
        return [
            part
            for statement in node.body
            if isinstance(statement, DEFINITIONS)
            for part in _call_time(statement)
        ]
    return []


def _cycles(calls: dict[str, set[str]]) -> dict[str, set[str]]:
    reach = {name: _reachable(name, calls) for name in calls}
    return {
        name: {other for other in reach[name] if name in reach[other]} for name in calls
    }


def _reachable(start: str, calls: dict[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    pending = list(calls[start])
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            pending.extend(calls[name])
    return seen


def _is_test(node: ast.stmt) -> bool:
    if isinstance(node, ast.ClassDef):
        return node.name.startswith("Test")

    return isinstance(node, FUNCTIONS) and node.name.startswith("test_")


def _parameters(node: ast.stmt) -> set[str]:
    if isinstance(node, ast.ClassDef):
        return {name for method in node.body for name in _parameters(method)}

    if not isinstance(node, FUNCTIONS):
        return set()

    arguments = node.args
    every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    return {arg.arg for arg in every}


def _fixture_name(node: ast.stmt) -> str | None:
    if not isinstance(node, FUNCTIONS):
        return None

    for decorator in node.decorator_list:
        if "fixture" not in ast.unparse(decorator):
            continue

        named = [
            keyword.value.value
            for keyword in getattr(decorator, "keywords", [])
            if keyword.arg == "name" and isinstance(keyword.value, ast.Constant)
        ]
        return named[0] if named else node.name
    return None
