"""`make fix` rewrites every file of the tree, so the fixer itself is tested here.

It must change only blank lines, comment lines and the order of top-level definitions,
never what a module does; a second run must change nothing; a definition whose move
would change what a name means at import stays where it is and is reported; and the
migrations the runner already applied are never read.
"""

import ast
import os
import sys
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from scripts.keiko.style import fix  # noqa: E402

pytestmark = pytest.mark.unit


def _top_level(source):
    return [
        node.name
        for node in ast.parse(source).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]


def _fixed_twice(source, path):
    once = fix.fix_source(source, path)
    assert fix.fix_source(once, path) == once
    return once


def test_a_block_that_returns_gets_its_blank_line_and_markers_go():
    source = textwrap.dedent(
        """\
        # ---------------------------------------------------------------- reads
        def pick(value):
            if not value:
                return None
            # the rest -----
            doubled = value * 2
            return doubled
        """
    )
    fixed = _fixed_twice(source, "app/core/sample.py")

    assert fixed == textwrap.dedent(
        """\
        def pick(value):
            if not value:
                return None

            doubled = value * 2
            return doubled
        """
    )
    assert ast.dump(ast.parse(fixed)) == ast.dump(ast.parse(source))


def test_a_test_module_reads_its_helpers_before_the_first_test_using_them():
    source = textwrap.dedent(
        """\
        import pytest


        def test_doubles(server):
            assert _double(server) == 2


        def test_doubles_again():
            assert _double(1) == 2


        @pytest.fixture
        def server():
            return 1


        # Doubles what it is given.
        def _double(value):
            return value * 2
        """
    )
    fixed = _fixed_twice(source, "tests/test_sample.py")

    assert _top_level(fixed) == [
        "server",
        "_double",
        "test_doubles",
        "test_doubles_again",
    ]
    assert "# Doubles what it is given.\ndef _double" in fixed
    assert sorted(map(ast.dump, ast.parse(fixed).body)) == sorted(
        map(ast.dump, ast.parse(source).body)
    )


def test_a_module_reads_its_private_helpers_below_their_first_caller():
    source = textwrap.dedent(
        """\
        def _decorate(function):
            return function


        def _total(values):
            return sum(_doubled(value) for value in values)


        def _doubled(value):
            return value * 2


        @_decorate
        def report(values):
            return _total(values)
        """
    )
    fixed = _fixed_twice(source, "scripts/keiko/sample.py")

    assert _top_level(fixed) == ["_decorate", "report", "_total", "_doubled"]


def test_a_definition_whose_default_is_bound_on_the_way_stays_and_is_reported():
    source = textwrap.dedent(
        """\
        def test_counts():
            assert _limited() == 3


        LIMIT = 3


        def _limited(limit=LIMIT):
            return limit
        """
    )
    report = fix.Report()
    fixed = fix.fix_source(source, "tests/test_sample.py", report)

    assert _top_level(fixed) == ["test_counts", "_limited"]
    assert report.left == ["tests/test_sample.py: _limited"]


def test_the_applied_migrations_are_never_rewritten(tmp_path):
    tight = "def up(db):\n    if db:\n        return 1\n    db.drop()\n"
    folder = tmp_path / "app" / "migrations" / "schema"
    folder.mkdir(parents=True)
    (folder / "0001_baseline.py").write_text(tight)
    (folder / "0010_command_runs.py").write_text(tight)

    report = fix.fix_tree(str(tmp_path), ["app"])

    assert (folder / "0001_baseline.py").read_text() == tight
    assert (folder / "0010_command_runs.py").read_text() != tight
    assert report.files == 1
