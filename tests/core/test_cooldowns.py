"""Cooldowns kept in the process.

Guaranteed: a key acts once per window and again once it ends; keys are apart from
each other; at the ceiling the key that acted longest ago is forgotten, so it may act
early; a key whose window ended is not held; a dropped or forgotten key may act at
once, the others still wait; every cooldown of the process is counted; a quota
takes its count of acts a window and no more until the next window.
"""

from types import SimpleNamespace

import pytest

from app.core import cooldowns
from app.core.cooldowns import Cooldowns, Quota

pytestmark = pytest.mark.unit


@pytest.fixture
def clock(monkeypatch):
    """The cooldowns' clock, moved by hand."""
    now = SimpleNamespace(seconds=1000.0)
    monkeypatch.setattr(
        cooldowns, "time", SimpleNamespace(monotonic=lambda: now.seconds)
    )
    return now


def test_a_key_acts_once_per_window_and_again_once_it_ends(clock):
    waits = Cooldowns(60, ceiling=10)

    first = waits.take(("1", "10"))
    again = waits.take(("1", "10"))
    other = waits.take(("1", "11"))
    clock.seconds += 59.9
    still = waits.take(("1", "10"))
    clock.seconds += 0.1
    later = waits.take(("1", "10"))

    assert (first, again, other, still, later) == (True, False, True, False, True)


def test_at_the_ceiling_the_key_that_acted_longest_ago_is_forgotten(clock):
    waits = Cooldowns(60, ceiling=2)

    for member in ("10", "11", "12"):
        waits.take(("1", member))
        clock.seconds += 1

    assert waits.held() == 2
    assert waits.take(("1", "10")) is True
    assert waits.take(("1", "12")) is False


def test_a_key_whose_window_ended_is_not_held(clock):
    waits = Cooldowns(60, ceiling=10)
    waits.take(("1", "10"))
    clock.seconds += 61

    waits.take(("1", "11"))

    assert waits.held() == 1


def test_a_dropped_key_may_act_at_once(clock):
    waits = Cooldowns(60, ceiling=10)
    for member in ("10", "11"):
        waits.take(("1", member))
    waits.take(("2", "10"))

    dropped = waits.drop(lambda key: key[0] == "1")

    assert dropped == 2
    assert waits.take(("1", "10")) is True
    assert waits.take(("2", "10")) is False


def test_a_forgotten_key_may_act_at_once_and_the_others_still_wait(clock):
    waits = Cooldowns(60, ceiling=10)
    for member in ("10", "11"):
        waits.take(("1", member))

    waits.forget(("1", "10"))
    waits.forget(("1", "99"))

    assert waits.take(("1", "10")) is True
    assert waits.take(("1", "11")) is False


def test_every_cooldown_of_the_process_is_counted(clock):
    one, other = Cooldowns(60, ceiling=10), Cooldowns(60, ceiling=10)
    one.take("a")
    other.take("b")
    other.take("c")

    assert cooldowns.held() >= 3


def test_a_quota_takes_its_count_a_window_and_more_in_the_next(clock):
    quota = Quota(2, 60)

    taken = [quota.take() for _ in range(3)]
    clock.seconds += 60
    later = quota.take()
    cooldowns.reset()
    fresh = [quota.take(), quota.take(), quota.take()]

    assert (taken, later, fresh) == ([True, True, False], True, [True, True, False])
