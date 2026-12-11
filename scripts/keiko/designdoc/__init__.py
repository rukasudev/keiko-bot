"""Keiko's design system tooling: the stories of every golden screen, the full payload
Discord receives for each, what moved against another commit, and the design site
`docs/design-system.html` with its data in `docs/design-system/` (written by
`make docs` with the other pages), its bundle, its Twemoji and its local edit tool.

    python -m scripts.keiko design snapshot DIR      # this tree's stories into DIR
    python -m scripts.keiko design diff REF          # REF's stories against this tree's
    python -m scripts.keiko design bundle OUT.html   # the site in one file
    python -m scripts.keiko design emoji             # fetch the missing Twemoji
    python -m scripts.keiko design serve [--port N]  # the site, saving through its edit API

A story is one message state a golden path draws
(`tests/behavioral/harness/stories.py`), or one state a variant of the catalog is
drawn in (`tests/behavioral/stories/`). `diff` checks REF out in a temporary git
worktree outside the repository, runs the golden paths and the catalog's stories in
both trees, and lists each story that moved (the catalog's only when REF has them);
it exits 0 when none did and 1 otherwise. A story whose payload, files and copy
are the same and that only gained the name of its component is listed apart as
newly named and moves nothing. The goldens cannot see dividers, accents or button
emojis; the stories do.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from app.core.commands import REPOSITORY
from scripts.keiko.designdoc.stories import (
    Run,
    SnapshotError,
    base_tree,
    changes,
    is_variant,
    read,
    snapshot,
)


def main(argv: Sequence[str]) -> int:
    """`python -m scripts.keiko design snapshot DIR | diff REF | bundle OUT | emoji |
    serve`."""
    parser = argparse.ArgumentParser(prog="python -m scripts.keiko design")
    commands = parser.add_subparsers(dest="command", required=True)
    shot = commands.add_parser("snapshot", help="write this tree's stories into DIR")
    shot.add_argument("folder", type=Path, metavar="DIR", help="a new or empty folder")
    compared = commands.add_parser("diff", help="list the stories that moved since REF")
    compared.add_argument("base", metavar="REF", help="a commit, branch or tag")
    bundled = commands.add_parser("bundle", help="write the site as one file")
    bundled.add_argument("out", type=Path, metavar="OUT.html")
    commands.add_parser("emoji", help="fetch the Twemoji the site misses")
    served = commands.add_parser("serve", help="serve the site with its edit mode")
    served.add_argument("--port", type=int, default=8765)
    options = parser.parse_args(list(argv))

    try:
        if options.command == "snapshot":
            return _snapshot(options.folder)

        if options.command == "diff":
            return _diff(options.base)
        return _page(options)
    except SnapshotError as error:
        print(f"design {options.command}: {error}", file=sys.stderr)
        return 2


def _page(options: argparse.Namespace) -> int:
    from scripts.keiko.yamldoc import offline

    offline()
    if options.command == "bundle":
        from scripts.keiko.designdoc.page import bundle

        print(f"wrote {bundle(options.out)}")
        return 0

    if options.command == "emoji":
        from scripts.keiko.designdoc.assets import fetch
        from scripts.keiko.designdoc.page import needed_emoji

        written = fetch(needed_emoji())
        print(
            f"fetched {len(written)} Twemoji"
            + "".join(f"\n  {path}" for path in written)
        )
        return 0

    from scripts.keiko.designdoc.edit import serve

    return serve(options.port)


def _snapshot(folder: Path) -> int:
    if folder.exists() and any(folder.iterdir()):
        raise SnapshotError(f"{folder} is not empty: give a new or empty folder")
    folder.mkdir(parents=True, exist_ok=True)
    run = snapshot(REPOSITORY, folder)
    stories = read(folder)
    paths = len(list(folder.rglob("*.json")))
    print(f"design snapshot: {len(stories)} stories of {paths} paths in {folder}")
    _note("this tree", run)
    return 0


def _diff(ref: str) -> int:
    with tempfile.TemporaryDirectory(prefix="keiko-design-stories-") as scratch:
        base_folder, head_folder = Path(scratch, "base"), Path(scratch, "head")
        with base_tree(ref) as (tree, writer):
            base_run = snapshot(tree, base_folder)
        head_run = snapshot(REPOSITORY, head_folder)
        base, head = read(base_folder), read(head_folder)

    if writer != ref:
        print(
            f"note: {ref} writes its stories otherwise; its harness files from {writer}"
        )
    _note(ref, base_run)
    _note("this tree", head_run)
    if not any(is_variant(story) for story in base.values()):
        print(f"note: {ref} has no catalog stories; the golden stories are compared")
        head = {name: story for name, story in head.items() if not is_variant(story)}
    found = changes(base, head)
    named = [change for change in found if change.how == "named"]
    moved = [change for change in found if change.how != "named"]
    if named:
        print(
            f"design diff {ref}: {len(named)} stories newly named, drawn alike "
            "(their component went from none to a name)"
        )
        for change in named:
            print(f"  named    {change.story} {change.screen or '-'}: {change.where}")
    if not moved:
        print(f"design diff {ref}: OK, all {len(head)} stories drawn alike")
        return 0

    print(f"design diff {ref}: {len(moved)} of {len(set(base) | set(head))} moved")
    for change in moved:
        where = f": {change.where}" if change.where else ""
        print(f"  {change.how:<8} {change.story} {change.screen or '-'}{where}")
    return 1


def _note(side: str, run: Run) -> None:
    if not run.passed:
        print(f"note: the goldens of {side} failed ({run.summary}); stories still kept")
