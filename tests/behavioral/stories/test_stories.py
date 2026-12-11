"""The design system page shows every variant of every component as the bot really
draws it: each story walks the real flows to its variant in both locales and shoots
the states it ends on, every variant of the catalog is a story or is listed as
unshown with its reason, and two runs of the stories write the same payloads, custom
ids left out, so the page shows the same screens on every build."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.behavioral.harness.copy_keys import CopyTrace
from tests.behavioral.stories import (
    AWAY,
    LOCALES,
    PARTS,
    UNSHOWN,
    Walk,
    all_stories,
    variants,
)

pytestmark = pytest.mark.behavioral

ROOT = Path(__file__).resolve().parents[3]
STORIES = all_stories()

CASES = [
    pytest.param(story, locale, id=f"{story.id}.{locale}")
    for story in STORIES
    for locale in LOCALES
]


@pytest.mark.parametrize("story,locale", CASES)
async def test_a_story_draws_its_variant(
    story, locale, scenario_factory, deps, monkeypatch, story_writer
):
    trace = CopyTrace().install(monkeypatch)
    walk = Walk(story, scenario_factory, deps, locale, monkeypatch)
    await story.run(walk)
    records = walk.records(trace)

    assert records, f"{story.id} shot nothing"
    assert len({record["story"] for record in records}) == len(records)
    assert all(
        record["components"] or record["embeds"] or record["event"].get("content")
        for record in records
    )
    story_writer.write(story.id, locale, records)


def test_every_part_and_every_away_names_a_story_or_one_of_its_states():
    stories = {story.id for story in STORIES}

    for key in (*PARTS, *AWAY):
        assert key in stories or key.rsplit(".", 1)[0] in stories, (
            f"{key} names no story and no state of one"
        )
    for key, words in PARTS.items():
        assert set(words) == set(LOCALES), key
        assert all(words[locale] for locale in LOCALES), key
    assert set(PARTS) & set(AWAY) == set()


def test_every_variant_is_a_story_or_unshown_with_its_reason(story_writer):
    shown = [story.id for story in STORIES]

    assert sorted({name for name in shown if shown.count(name) > 1}) == []
    assert sorted(set(shown) - set(variants())) == []
    assert sorted(set(UNSHOWN) - set(variants())) == []
    assert sorted(set(shown) & set(UNSHOWN)) == []
    assert sorted(set(variants()) - set(shown) - set(UNSHOWN)) == []
    assert all(reason.strip() for reason in UNSHOWN.values())
    story_writer.unshown(UNSHOWN)


@pytest.mark.slow
def test_two_runs_of_the_stories_write_the_same_payloads(tmp_path):
    runs = []
    for run in ("first", "second"):
        folder = tmp_path / run
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/behavioral/stories",
                "-q",
                "-p",
                "no:cacheprovider",
                "-m",
                "not slow",
                "--stories",
                str(folder),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": run == "first" and "1" or "2"},
        )
        assert done.returncode == 0, done.stdout[-2000:]
        runs.append(
            {
                path.relative_to(folder): path.read_bytes()
                for path in sorted(folder.rglob("*.json"))
            }
        )

    first, second = runs
    assert len(first) == len(STORIES) * len(LOCALES) + 1
    assert sorted(first) == sorted(second)
    assert sorted(name for name in first if first[name] != second[name]) == []
    assert not any(b'"custom_id"' in data for data in first.values())
