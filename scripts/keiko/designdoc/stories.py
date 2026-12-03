"""The stories of every golden screen and of every variant of the catalog: their
snapshot from a tree, a temporary tree of another commit to take one from, and what
moved between two snapshots."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.commands import REPOSITORY

GOLDENS = "tests/behavioral/golden"
VARIANTS = "tests/behavioral/stories"
ORACLE = (
    "tests/behavioral/conftest.py",
    "tests/behavioral/harness/message_store.py",
    "tests/behavioral/harness/stories.py",
)
FIELDS = ("event", "components", "embeds", "files", "screen", "copy", "names")
READ_OFF_SCREEN = ("component", "kinds", "frame")

Story = Mapping[str, Any]


class SnapshotError(RuntimeError):
    """A golden run that wrote no stories, or a commit git cannot check out."""


@dataclass(frozen=True)
class Run:
    """One golden run: whether every case passed, and its pytest summary line."""

    passed: bool
    summary: str


@dataclass(frozen=True)
class Change:
    """One story that moved: its name, the screen its book names, how it moved and
    where it first differs."""

    story: str
    screen: str | None
    how: str
    where: str = ""


def snapshot(tree: Path, folder: Path, every_locale: bool = False) -> Run:
    """Run the golden paths of `tree`, and its catalog's stories when it has them,
    writing their stories into `folder`; with `every_locale`, every path in both
    locales and no book checked, as the design site shows them."""
    suites = [GOLDENS, *([VARIANTS] if (tree / VARIANTS).is_dir() else [])]
    command = [
        sys.executable,
        "-m",
        "pytest",
        *suites,
        "-q",
        "-p",
        "no:cacheprovider",
        "-m",
        "not slow",
        "--stories",
        str(folder),
        *(["--every-locale"] if every_locale else []),
    ]
    done = subprocess.run(command, cwd=tree, capture_output=True, text=True)
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    summary = lines[-1].strip("= ") if lines else ""

    if done.returncode not in (0, 1) or not any(folder.rglob("*.json")):
        tail = "\n".join([*lines[-20:], *done.stderr.splitlines()[-20:]])
        exit_status = done.returncode
        raise SnapshotError(
            f"the golden run of {tree} wrote no stories (exit {exit_status})\n{tail}"
        )
    return Run(done.returncode == 0, summary)


def read(folder: Path) -> dict[str, Story]:
    """Every story of a snapshot, by its name."""
    stories: dict[str, Story] = {}
    for path in sorted(folder.glob("*/*.json")):
        for story in json.loads(path.read_text(encoding="utf-8")):
            stories[name(story)] = story
    return stories


def name(story: Story) -> str:
    """A story's name: `<form>/<path>.<locale>#<state>` for a golden screen,
    `catalog/<component>.<variant>[.<state>].<locale>` for a variant's."""
    if is_variant(story):
        return f"catalog/{story['story']}.{story['locale']}"
    return f"{story['form']}/{story['path']}.{story['locale']}#{story['state']}"


def is_variant(story: Story) -> bool:
    """True for a story of a catalog variant, False for a golden screen's."""
    return "variant" in story


def changes(base: Mapping[str, Story], head: Mapping[str, Story]) -> list[Change]:
    """Every story `head` adds, drops or draws otherwise than `base`, by name; what
    the harness reads off the screen model is compared only when `base` reads it,
    and a story that only gained its component's name is `named`, not `changed`."""
    fields = FIELDS + (READ_OFF_SCREEN if reads_screens(base) else ())
    moved = []
    for story in sorted(set(base) | set(head)):
        before, after = base.get(story), head.get(story)
        if before is None and after is not None:
            moved.append(Change(story, after.get("screen"), "added"))
        elif after is None and before is not None:
            moved.append(Change(story, before.get("screen"), "removed"))
        elif before is not None and after is not None:
            where = next(
                (
                    difference(before.get(field), after.get(field), field)
                    for field in fields
                    if before.get(field) != after.get(field)
                ),
                None,
            )
            if where is not None:
                how = "named" if newly_named(before, after) else "changed"
                moved.append(Change(story, after.get("screen"), how, where))
    return moved


def newly_named(before: Story, after: Story) -> bool:
    """True when a story draws the same payload, files and copy and only gained the
    name of the component that draws it."""
    return (
        all(before.get(field) == after.get(field) for field in FIELDS)
        and not before.get("component")
        and bool(after.get("component"))
    )


def reads_screens(stories: Mapping[str, Story]) -> bool:
    """True when the tree the stories came from keeps the screen behind a card, so
    the component and the frame of a story were read off it."""
    return any(
        story.get("frame") or story.get("component") for story in stories.values()
    )


def difference(before: Any, after: Any, where: str) -> str:
    """The path of the first place two JSON values differ."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            if before.get(key) != after.get(key):
                return difference(before.get(key), after.get(key), f"{where}.{key}")
    if isinstance(before, list) and isinstance(after, list):
        for index, (old, new) in enumerate(zip(before, after)):
            if old != new:
                return difference(old, new, f"{where}[{index}]")
        if len(before) != len(after):
            return f"{where}[{min(len(before), len(after))}]"
    return where


@contextmanager
def base_tree(ref: str) -> Iterator[tuple[Path, str]]:
    """A temporary git worktree of `ref` outside the repository, removed after, with
    this tree's story writer written in when `ref` writes stories otherwise, so both
    sides of a diff are written alike; yields the tree and where its writer came
    from."""
    parent = Path(tempfile.mkdtemp(prefix="keiko-design-"))
    tree = parent / "base"
    if tree.is_relative_to(REPOSITORY):
        raise SnapshotError(f"{tree} is inside the repository")

    try:
        _git("worktree", "add", "--detach", "--quiet", str(tree), ref)
    except subprocess.CalledProcessError as error:
        shutil.rmtree(parent, ignore_errors=True)
        raise SnapshotError(f"git cannot check out {ref}: {error.stderr}") from None
    try:
        writer = ref if _same_writer(tree) else _overlay(tree)
        yield tree, writer
    finally:
        _git("worktree", "remove", "--force", str(tree))
        shutil.rmtree(parent, ignore_errors=True)


def _same_writer(tree: Path) -> bool:
    return all(
        (tree / path).exists()
        and (tree / path).read_bytes() == (REPOSITORY / path).read_bytes()
        for path in ORACLE
    )


def _overlay(tree: Path) -> str:
    for path in ORACLE:
        (tree / path).write_bytes((REPOSITORY / path).read_bytes())
    return "this tree"


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=REPOSITORY, check=True, capture_output=True, text=True
    )
    return done.stdout
