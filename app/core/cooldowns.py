"""Cooldowns kept in the process: whether a key may act again, each key held only
while its window runs and never past a ceiling, and quotas of how many acts a window
takes."""

from __future__ import annotations

import threading
import time
import weakref
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any

_LIVE: weakref.WeakSet[Cooldowns[Any]] = weakref.WeakSet()
_QUOTAS: weakref.WeakSet[Quota] = weakref.WeakSet()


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


class Quota:
    """At most `count` acts in each window of `seconds`, counted across threads: past
    them, the rest of the window takes no more."""

    def __init__(self, count: int, seconds: float) -> None:
        self.count = count
        self._seconds = seconds
        self._window = -1
        self._taken = 0
        self._lock = threading.Lock()
        _QUOTAS.add(self)

    def take(self) -> bool:
        """Whether one more act fits in the window now running."""
        window = int(time.monotonic() // self._seconds)
        with self._lock:
            if window != self._window:
                self._window, self._taken = window, 0
            self._taken += 1
            return self._taken <= self.count

    def clear(self) -> None:
        """Forget what the window now running took, as a fresh process would."""
        with self._lock:
            self._window, self._taken = -1, 0


def held() -> int:
    """How many keys every cooldown of the process holds."""
    return sum(cooldowns.held() for cooldowns in list(_LIVE))


def reset() -> None:
    """Forget what every cooldown and quota of the process holds, as a fresh process
    would."""
    for cooldowns in list(_LIVE):
        cooldowns._held.clear()
    for quota in list(_QUOTAS):
        quota.clear()
