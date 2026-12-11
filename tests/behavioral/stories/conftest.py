"""The writer of the catalog's stories: with `--stories DIR` (the option the golden
run takes), each story's states into `DIR/catalog/<component>.<variant>.<locale>.json`
and the unshown variants into `DIR/unshown.json`, every key sorted, so two runs of
one commit write the same bytes."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

CATALOG = "catalog"
UNSHOWN_FILE = "unshown.json"


class StoryWriter:
    """Where the catalog's stories go, nowhere when the run writes none."""

    def __init__(self, folder: Path | None):
        self.folder = folder

    def write(
        self, name: str, locale: str, records: list[dict[str, Any]]
    ) -> Path | None:
        """Write the story `name`'s states drawn in `locale`."""
        if self.folder is None:
            return None
        return _dump(self.folder / CATALOG / f"{name}.{locale}.json", records)

    def unshown(self, reasons: Mapping[str, str]) -> Path | None:
        """Write every variant no story shows, with its reason."""
        if self.folder is None:
            return None
        return _dump(self.folder / UNSHOWN_FILE, dict(reasons))


def _dump(target: Path, value: Any) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    target.write_text(text, encoding="utf-8")
    return target


@pytest.fixture
def story_writer(request) -> StoryWriter:
    folder = request.config.getoption("--stories", default=None)
    return StoryWriter(Path(folder) if folder else None)
