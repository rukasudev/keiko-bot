"""Cooldowns kept in the process: whether a key may act again, each key held only
while its window runs and never past a ceiling."""

from __future__ import annotations

import time
import weakref
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any

_LIVE: weakref.WeakSet[Cooldowns[Any]] = weakref.WeakSet()


class Cooldowns[Key: Hashable]:
    """When each key last acted, kept while its `seconds` run; at `ceiling` keys the
    one that acted longest ago is forgotten, so a key may act early rather than the
    process grow."""

    def __init__(self, seconds: float, ceiling: int) -> None:
        self._seconds = seconds
        self._ceiling = ceiling
        self._held: OrderedDict[Key, float] = OrderedDict()
        _LIVE.add(self)

    def take(self, key: Key) -> bool:
        """Whether `key` may act now, its window starting again when it may."""
        now = time.monotonic()
        last = self._held.get(key)
        if last is not None and now - last < self._seconds:
            return False

        self._held[key] = now
        self._held.move_to_end(key)
        while self._held and (
            len(self._held) > self._ceiling
            or now - next(iter(self._held.values())) >= self._seconds
        ):
            self._held.popitem(last=False)
        return True

    def forget(self, key: Key) -> None:
        """Forget `key`, so it may act at once."""
        self._held.pop(key, None)

    def drop(self, match: Callable[[Key], bool]) -> int:
        """Forget the keys `match` picks, so each may act at once; how many."""
        dropped = [key for key in self._held if match(key)]
        for key in dropped:
            del self._held[key]
        return len(dropped)

    def held(self) -> int:
        """How many keys wait for their window to end."""
        return len(self._held)


def held() -> int:
    """How many keys every cooldown of the process holds."""
    return sum(cooldowns.held() for cooldowns in list(_LIVE))


def reset() -> None:
    """Forget what every cooldown of the process holds, as a fresh process would."""
    for cooldowns in list(_LIVE):
        cooldowns._held.clear()
