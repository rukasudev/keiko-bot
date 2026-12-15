"""traces.runs: the units of work that failed or took too long, one per run."""

from collections.abc import Mapping, Sequence
from typing import Any

from app.data.collection import Repository


class Runs(Repository):
    """The runs kept for debugging."""

    async def insert_runs(self, runs: Sequence[Mapping[str, Any]]) -> Any:
        """Keep every run under an id of its own; its trace id is a field."""
        if not runs:
            return None
        return await self._collection.insert_many(
            [dict(run) for run in runs], ordered=False
        )
