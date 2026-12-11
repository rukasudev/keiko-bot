"""`python -m scripts.keiko style`: apply or measure the layout rules of the code standards.

`style fix app scripts tests` writes the blank line after a block that returns, drops
the section markers, moves a test module's helpers above the first test that uses them
and a module's private helpers below their first caller, and proves every file's syntax
unmoved. `style measure` counts what each rule still finds. The frozen migrations are
never read.
"""

import os
import sys

from scripts.keiko.style import fix, rules

ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)


def main(argv: list[str]) -> int:
    """Run `fix` or `measure` over the areas given, every area by default."""
    command, areas = (argv[0], argv[1:]) if argv else ("measure", [])
    areas = areas or list(rules.AREAS)
    if command == "fix":
        report = fix.fix_tree(ROOT, areas)
        print(
            f"{report.files} files: {report.blank_lines} blank lines,"
            f" {report.markers} marker lines, {report.moved} definitions moved;"
            " every syntax tree unmoved"
        )
        for left in report.left:
            print(f"  left in place, a name it reads is bound on the way: {left}")
        return 0

    if command == "measure":
        for rule, count in measure(ROOT, areas).items():
            print(f"{rule}: {count}")
        return 0

    print(f"unknown command: {command}; use fix or measure", file=sys.stderr)
    return 2


def measure(root: str, areas: list[str]) -> dict[str, int]:
    """How many places each code-style rule the tool reads still finds in the areas."""
    checks = (
        ("rule 1, comment blocks", rules.comment_blocks, None),
        ("rule 19, short names", rules.short_names, None),
        ("rule 20, section markers", rules.section_markers, None),
        ("rule 30, blank line after a return", rules.tight_returns, None),
        (
            "rule 32, helpers below a test",
            rules.helpers_below_tests,
            rules.is_test_module,
        ),
        (
            "rule 33, helpers above a caller",
            rules.helpers_above_callers,
            rules.is_module,
        ),
    )
    counts = dict.fromkeys((label for label, _rule, _scope in checks), 0)
    for path in rules.python_files(root, *areas):
        with open(os.path.join(root, path), encoding="utf-8") as handle:
            source = handle.read()
        for label, rule, scope in checks:
            if scope is None or scope(path):
                counts[label] += len(rule(source))
    return counts
