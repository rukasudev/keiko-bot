"""Apply the code standards that need no judgement, proving each file's syntax unmoved."""

import ast
import os
from collections.abc import Callable
from dataclasses import dataclass, field

from scripts.keiko.style import rules

BLANK = "\n"


@dataclass
class Report:
    """What a run of the fixer changed, and what it left for a person to move."""

    files: int = 0
    blank_lines: int = 0
    markers: int = 0
    moved: int = 0
    left: list[str] = field(default_factory=list)


class TreeMoved(Exception):
    """A rewrite changed what a file does, so nothing of it is written."""


def fix_tree(root: str, areas: list[str]) -> Report:
    """Apply every automatic rule to the Python files of the areas, frozen files aside."""
    report = Report()
    for path in rules.python_files(root, *areas):
        full = os.path.join(root, path)
        with open(full, encoding="utf-8") as handle:
            source = handle.read()
        fixed = fix_source(source, path, report)
        if fixed != source:
            report.files += 1
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(fixed)
    return report


def fix_source(source: str, path: str, report: Report | None = None) -> str:
    """The source with code-style rules 20, 30, 32 and 33 applied, its tree proven unmoved."""
    report = report or Report()
    markers = rules.section_markers(source)
    lines = source.splitlines(keepends=True)
    unmarked = "".join(line for row, line in enumerate(lines, 1) if row not in markers)
    tight = rules.tight_returns(unmarked)
    spaced = _with_blank_lines(unmarked, tight)
    _prove_same_tree(source, spaced, path)
    report.markers += len(markers)
    report.blank_lines += len(tight)
    if rules.is_test_module(path):
        return _reordered(spaced, path, report, rules.helpers_below_tests, False)

    if rules.is_module(path):
        return _reordered(spaced, path, report, rules.helpers_above_callers, True)
    return spaced


def _with_blank_lines(source: str, rows: list[int]) -> str:
    lines = source.splitlines(keepends=True)
    for row in sorted(rows, reverse=True):
        lines.insert(row, BLANK)
    return "".join(lines)


def _prove_same_tree(before: str, after: str, path: str) -> None:
    if ast.dump(ast.parse(before)) != ast.dump(ast.parse(after)):
        raise TreeMoved(f"{path}: the syntax tree moved")


def _reordered(
    source: str,
    path: str,
    report: Report,
    misplaced: Callable[[str], list[rules.Misplaced]],
    after: bool,
) -> str:
    skipped: set[str] = set()
    current = source
    for _round in range(len(ast.parse(source).body) * 4 + 1):
        pending = [item for item in misplaced(current) if item.name not in skipped]
        if not pending:
            _prove_same_definitions(source, current, path)
            return current

        moved = _moved(current, pending[0], after)
        if moved is None:
            skipped.add(pending[0].name)
            report.left.append(f"{path}: {pending[0].name}")
        else:
            current = moved
            report.moved += 1
    raise TreeMoved(f"{path}: the definitions never settled")


def _prove_same_definitions(before: str, after: str, path: str) -> None:
    old, new = ast.parse(before).body, ast.parse(after).body
    same_set = sorted(map(ast.dump, old)) == sorted(map(ast.dump, new))
    statements = [
        ast.dump(node) for node in old if not isinstance(node, rules.DEFINITIONS)
    ]
    kept = [ast.dump(node) for node in new if not isinstance(node, rules.DEFINITIONS)]
    if not same_set or statements != kept:
        raise TreeMoved(f"{path}: moving a definition changed the module")


def _moved(source: str, item: rules.Misplaced, after: bool) -> str | None:
    body = ast.parse(source).body
    origin, target = item.position, item.anchor_position
    if not _safe(body, origin, target):
        return None

    lines = [
        line if line.endswith(BLANK) else line + BLANK
        for line in source.splitlines(keepends=True)
    ]
    start, end = _span(body[origin], lines)
    anchor_start, anchor_end = _span(body[target], lines)
    block = lines[start:end]
    rest = lines[:start] + lines[end:]
    place = anchor_end if after else anchor_start
    if place >= end:
        place -= end - start
    inserted = [BLANK, BLANK, *block] if after else [*block, BLANK, BLANK]
    return "".join(rest[:place] + inserted + rest[place:])


def _safe(body: list[ast.stmt], origin: int, target: int) -> bool:
    crossed = body[origin + 1 : target + 1] if origin < target else body[target:origin]
    bound = {name for node in crossed for name in _bound(node)}
    node = body[origin]
    annotated = rules.evaluates_annotations(body)
    read = rules.loads(rules.definition_time(node, annotated))
    return not bound & (read | {node.name})


def _bound(node: ast.stmt) -> set[str]:
    if isinstance(node, rules.DEFINITIONS):
        return {node.name}

    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(alias.asname or alias.name).split(".")[0] for alias in node.names}
    return {
        found.id
        for found in ast.walk(node)
        if isinstance(found, ast.Name) and isinstance(found.ctx, ast.Store)
    }


def _span(node: ast.stmt, lines: list[str]) -> tuple[int, int]:
    start = (
        min(
            [
                node.lineno,
                *(item.lineno for item in getattr(node, "decorator_list", [])),
            ]
        )
        - 1
    )
    while start > 0 and lines[start - 1].startswith("#"):
        start -= 1
    end = node.end_lineno or node.lineno
    index = end
    while index < len(lines) and (
        not lines[index].strip() or lines[index][:1].isspace()
    ):
        if lines[index].strip():
            end = index + 1
        index += 1
    return start, end
