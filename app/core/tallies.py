"""Counts kept in the process and written in bulk: the deltas of several fields each
key gathers, written every few seconds and once more on stop, never held past a
ceiling, and the work each write leaves for after it, run on its own."""

from __future__ import annotations

import asyncio
import time
import weakref
from collections.abc import Awaitable, Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from discord.ext import commands, tasks

from app import logger
from app.constants import Commands as constants
from app.constants import Dependencies
from app.constants import LogTypes as logconstants
from app.core import metrics, trace

_LIVE: weakref.WeakSet[Tallies[Any]] = weakref.WeakSet()


@dataclass(frozen=True)
class Written:
    """What a writer made of one bulk: how many of its keys the store refused and
    why, and the work the write leaves for after it, run on its own so the next
    write never waits on it."""

    lost: int = 0
    reason: str = ""
    after: Callable[[], Awaitable[None]] | None = None


class Tallies[Key: Hashable]:
    """The deltas each key gathered since the last flush, held in the process until a
    flush hands them to `write` in bulks of at most `bulk` keys; at `ceiling` keys the
    held ones are written early, and a new key that comes while a write is under way
    is left out, counted and logged, so the process holds at most three times the
    ceiling. What a write leaves for after it runs on its own, and finishing waits
    for it."""

    def __init__(
        self,
        name: str,
        write: Callable[
            [Sequence[tuple[Key, Mapping[str, int]]]], Awaitable[Written | None]
        ],
        *,
        ceiling: int = constants.TALLIES_CEILING,
        bulk: int = constants.TALLIES_BULK_SIZE,
    ) -> None:
        self.name = name
        self.written = 0
        self.lost = 0
        self.left_out = 0
        self._write = write
        self._ceiling = ceiling
        self._bulk = bulk
        self._held: dict[Key, dict[str, int]] = {}
        self._writing = 0
        self._unreported = 0
        self._early: set[asyncio.Task[None]] = set()
        self._after: set[asyncio.Task[None]] = set()
        _LIVE.add(self)

    def add(self, key: Key, deltas: Mapping[str, int]) -> None:
        """Add `deltas` to what `key` gathered; at the ceiling the held keys are
        written early, and a new key is left out while a write is under way."""
        counts = self._held.get(key)
        if counts is None:
            if len(self._held) >= self._ceiling and not self._written_early():
                self.left_out += 1
                self._unreported += 1
                return

            counts = self._held[key] = {}

        for field, amount in deltas.items():
            counts[field] = counts.get(field, 0) + amount

    def held(self) -> int:
        """How many keys wait for the next flush."""
        return len(self._held)

    def pending(self, key: Key) -> dict[str, int]:
        """A copy of what `key` gathered since the last flush, empty when nothing."""
        return dict(self._held.get(key) or {})

    def forget(self, key: Key) -> None:
        """Forget what `key` gathered, so no flush writes it."""
        self._held.pop(key, None)

    def drop(self, match: Callable[[Key], bool]) -> int:
        """Forget what the keys `match` picks gathered, so no flush writes it; how
        many keys it forgot."""
        dropped = [key for key in self._held if match(key)]
        for key in dropped:
            del self._held[key]
        return len(dropped)

    async def flush(self) -> None:
        """Write every key held now, in bulks; a bulk the writer fails is logged and
        counted as lost, the keys it says the store refused alone when it says so,
        and the next one is still written; what a write leaves for after it starts
        on its own."""
        await self._written(self._take())

    async def finish(self) -> None:
        """Let the early writes under way end, write what is still held, then let
        what the writes left for after them end, each wait
        `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` at most."""
        await _ended(self._early)
        await self.flush()
        await _ended(self._after)

    def _take(self) -> dict[Key, dict[str, int]]:
        taken, self._held = self._held, {}
        return taken

    def _written_early(self) -> bool:
        if self._writing:
            return False

        taken = self._take()
        with trace.outside_any_trace():
            logger.warn(
                f"Tallies {self.name} reached {self._ceiling} keys: written early",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )
            task = asyncio.get_running_loop().create_task(self._written(taken))
        self._early.add(task)
        task.add_done_callback(self._early.discard)
        return True

    async def _written(self, taken: Mapping[Key, Mapping[str, int]]) -> None:
        entries = list(taken.items())
        started = time.perf_counter()
        self._writing += 1
        try:
            for start in range(0, len(entries), self._bulk):
                bulk = entries[start : start + self._bulk]
                try:
                    wrote = await self._write(bulk) or Written()
                except Exception as error:
                    self.lost += len(bulk)
                    self._warn(
                        f"Tallies {self.name} lost a bulk of {len(bulk)} key(s): "
                        f"{type(error).__name__}: {error}"
                    )
                    continue
                self._counted(wrote, len(bulk))
        finally:
            self._writing -= 1
            if entries:
                elapsed = time.perf_counter() - started
                metrics.record_tallies_flush(self.name, len(entries), elapsed)

        if self._unreported and not self._writing:
            left_out, self._unreported = self._unreported, 0
            self._warn(
                f"Tallies {self.name} left out {left_out} update(s) of a new key at "
                f"its ceiling of {self._ceiling} while a write was under way"
            )

    def _counted(self, wrote: Written, size: int) -> None:
        lost = min(max(wrote.lost, 0), size)
        self.written += size - lost
        self.lost += lost
        if lost:
            self._warn(
                f"Tallies {self.name} lost {lost} of a bulk of {size} key(s): "
                f"{wrote.reason}"
            )
        if wrote.after is not None:
            with trace.outside_any_trace():
                task = asyncio.get_running_loop().create_task(self._then(wrote.after))
            self._after.add(task)
            task.add_done_callback(self._after.discard)

    async def _then(self, after: Callable[[], Awaitable[None]]) -> None:
        try:
            await after()
        except Exception as error:
            self._warn(
                f"Tallies {self.name}: what a write left for after it failed: "
                f"{type(error).__name__}: {error}"
            )

    def _warn(self, message: str) -> None:
        with trace.outside_any_trace():
            logger.warn(message, log_type=logconstants.COMMAND_WARN_TYPE)


async def _ended(tasks: Iterable[asyncio.Task[None]]) -> None:
    loop = asyncio.get_running_loop()
    running = {task for task in tasks if not task.done() and task.get_loop() is loop}
    if running:
        await asyncio.wait(running, timeout=Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS)


class TalliesFlush(commands.Cog):
    """The loop that writes `tallies` every `seconds` once Keiko is ready, and once
    more as the cog unloads, after the write under way ended."""

    def __init__(
        self,
        bot: Any,
        tallies: Tallies[Any],
        seconds: float = constants.TALLIES_FLUSH_SECONDS,
    ) -> None:
        self.bot = bot
        self.tallies = tallies
        self.flush_tallies: tasks.Loop[Any] = tasks.loop(seconds=seconds)(self._flush)
        self.flush_tallies.before_loop(self._ready)

    async def cog_load(self) -> None:
        """Start the loop."""
        self.flush_tallies.start()

    async def cog_unload(self) -> None:
        """Let a write under way end, then write what is still held."""
        running = self.flush_tallies.get_task()
        self.flush_tallies.stop()
        if running is not None and not running.done():
            await asyncio.wait(
                {running}, timeout=Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS
            )
        self.flush_tallies.cancel()
        await self.tallies.finish()

    async def _flush(self) -> None:
        await self.tallies.flush()

    async def _ready(self) -> None:
        await self.bot.wait_until_ready()


def held() -> int:
    """How many keys every tally of the process holds."""
    return sum(tallies.held() for tallies in list(_LIVE))


async def flush_every() -> None:
    """Write what every tally of the process holds, and let what each write leaves
    for after it end."""
    for tallies in list(_LIVE):
        await tallies.finish()


def reset() -> None:
    """Forget what every tally of the process holds, as a fresh process would."""
    for tallies in list(_LIVE):
        tallies._take()
