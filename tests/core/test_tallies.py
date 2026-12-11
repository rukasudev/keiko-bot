"""Counts kept in the process and written in bulk.

Guaranteed: what a key gathers between two flushes is written once, its fields
summed, and reads as a copy of what is held until the flush takes it; a flush writes
at most a bulk of keys per call; a bulk that fails is counted and logged and the
next is still written; a bulk the writer wrote in part loses only the keys the
writer says the store refused, counted and logged; what a write leaves for after it
runs on its own, the next flush never waiting on it, a failure of it logged, and
finishing waits for it; at the ceiling the held keys are written early and nothing
is lost, and a new key that comes while that write is under way is left out,
counted and logged once; finishing lets an early write end, then writes what is
still held (the stop itself is the graceful stop contract's); what a dropped or
forgotten key gathered is never written; each write is measured by its keys and its
time.
"""

import asyncio
import logging

import pytest

from app.core import tallies
from app.core.tallies import Tallies, Written

pytestmark = pytest.mark.unit


class Store:
    """A writer that keeps each bulk it was handed, slow or failing when asked."""

    def __init__(self, failing=(), seconds=0.0):
        self.bulks = []
        self.failing = set(failing)
        self.seconds = seconds
        self.writing = asyncio.Event()

    async def write(self, bulk):
        self.writing.set()
        if self.seconds:
            await asyncio.sleep(self.seconds)
        if len(self.bulks) in self.failing:
            self.bulks.append(None)
            raise RuntimeError("Mongo hung up")
        self.bulks.append(list(bulk))

    def written(self):
        return dict(entry for bulk in self.bulks if bulk for entry in bulk)


def _warnings(caplog, name):
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and f"Tallies {name}" in record.getMessage()
    ]


async def test_what_a_key_gathers_is_written_once_with_its_fields_summed():
    store = Store()
    counts = Tallies("sums", store.write)

    counts.add(("1", "10"), {"messages": 1, "xp": 20})
    counts.add(("1", "10"), {"messages": 1, "xp": 15})
    counts.add(("1", "11"), {"minutes": 5})
    await counts.flush()
    await counts.flush()

    assert store.written() == {
        ("1", "10"): {"messages": 2, "xp": 35},
        ("1", "11"): {"minutes": 5},
    }
    assert len(store.bulks) == 1, "a flush with nothing held writes nothing"
    assert counts.held() == 0 and counts.written == 2


async def test_what_a_key_still_holds_reads_as_a_copy_until_its_flush():
    store = Store()
    counts = Tallies("pending", store.write)
    counts.add(("1", "10"), {"messages": 1, "xp": 20})
    counts.add(("1", "10"), {"messages": 1})

    held = counts.pending(("1", "10"))
    held["xp"] = 999
    again = counts.pending(("1", "10"))
    await counts.flush()

    assert again == {"messages": 2, "xp": 20}
    assert counts.pending(("1", "10")) == {}
    assert counts.pending(("1", "11")) == {}
    assert store.written() == {("1", "10"): {"messages": 2, "xp": 20}}


async def test_a_flush_writes_at_most_a_bulk_of_keys_per_call():
    store = Store()
    counts = Tallies("bulks", store.write, bulk=100)

    for member in range(250):
        counts.add(("1", str(member)), {"messages": 1})
    await counts.flush()

    assert [len(bulk) for bulk in store.bulks] == [100, 100, 50]


async def test_a_bulk_that_fails_is_counted_and_logged_and_the_next_is_written(
    caplog,
):
    store = Store(failing={0})
    counts = Tallies("failing", store.write, bulk=2)

    for member in range(5):
        counts.add(("1", str(member)), {"messages": 1})
    with caplog.at_level(logging.WARNING):
        await counts.flush()

    assert [None if bulk is None else len(bulk) for bulk in store.bulks] == [
        None,
        2,
        1,
    ]
    assert (counts.lost, counts.written) == (2, 3)
    assert _warnings(caplog, "failing") == [
        "Tallies failing lost a bulk of 2 key(s): RuntimeError: Mongo hung up"
    ]


async def test_a_bulk_written_in_part_loses_only_the_keys_the_store_refused(caplog):
    async def write(bulk):
        return Written(lost=1, reason="the second document holds no number")

    counts = Tallies("partly", write, bulk=3)
    for member in range(3):
        counts.add(("1", str(member)), {"messages": 1})
    with caplog.at_level(logging.WARNING):
        await counts.flush()

    assert (counts.lost, counts.written) == (1, 2)
    assert _warnings(caplog, "partly") == [
        "Tallies partly lost 1 of a bulk of 3 key(s): the second document holds "
        "no number"
    ]


async def test_what_a_write_leaves_for_after_it_never_holds_the_next_flush(caplog):
    released, done = asyncio.Event(), []

    async def celebrate():
        await released.wait()
        done.append("celebrated")

    async def failing():
        raise RuntimeError("Discord hung up")

    leaves = iter([celebrate, failing])

    async def write(bulk):
        return Written(after=next(leaves))

    counts = Tallies("after", write)
    counts.add(("1", "1"), {"messages": 1})
    await asyncio.wait_for(counts.flush(), timeout=1)
    counts.add(("1", "2"), {"messages": 1})
    await asyncio.wait_for(counts.flush(), timeout=1)
    waiting = list(done)
    released.set()
    with caplog.at_level(logging.WARNING):
        await counts.finish()

    assert waiting == [] and done == ["celebrated"]
    assert counts.written == 2
    assert _warnings(caplog, "after") == [
        "Tallies after: what a write left for after it failed: RuntimeError: "
        "Discord hung up"
    ]


async def test_at_the_ceiling_the_held_keys_are_written_early_and_none_is_lost(
    caplog,
):
    store = Store()
    counts = Tallies("ceiling", store.write, ceiling=3)

    with caplog.at_level(logging.WARNING):
        for member in range(4):
            counts.add(("1", str(member)), {"messages": 1})
        await counts.finish()

    assert sorted(store.written()) == [("1", str(member)) for member in range(4)]
    assert counts.left_out == 0 and counts.held() == 0
    assert _warnings(caplog, "ceiling") == [
        "Tallies ceiling reached 3 keys: written early"
    ]


async def test_a_new_key_at_the_ceiling_while_a_write_runs_is_left_out_and_logged(
    caplog,
):
    store = Store(seconds=0.05)
    counts = Tallies("full", store.write, ceiling=2)

    with caplog.at_level(logging.WARNING):
        for member in range(3):
            counts.add(("1", str(member)), {"messages": 1})
        await store.writing.wait()
        counts.add(("1", "3"), {"messages": 1})
        counts.add(("1", "4"), {"messages": 1})
        counts.add(("1", "5"), {"messages": 1})
        counts.add(("1", "3"), {"messages": 1})
        await counts.finish()

    assert store.written() == {
        ("1", "0"): {"messages": 1},
        ("1", "1"): {"messages": 1},
        ("1", "2"): {"messages": 1},
        ("1", "3"): {"messages": 2},
    }
    assert counts.left_out == 2
    assert _warnings(caplog, "full")[-1] == (
        "Tallies full left out 2 update(s) of a new key at its ceiling of 2 while a "
        "write was under way"
    )


async def test_every_tally_of_the_process_is_counted_and_written():
    first, second = Store(), Store()
    one = Tallies("one", first.write)
    other = Tallies("other", second.write)
    one.add(("1", "1"), {"messages": 1})
    other.add(("2", "2"), {"messages": 1})
    other.add(("2", "3"), {"messages": 1})

    assert tallies.held() >= 3
    await tallies.flush_every()

    assert (one.held(), other.held()) == (0, 0)
    assert first.written() and len(second.written()) == 2


async def test_what_a_dropped_key_gathered_is_never_written():
    store = Store()
    counts = Tallies("dropped", store.write)
    for member in ("10", "11", "12"):
        counts.add(("1", member), {"messages": 1})
    counts.add(("2", "10"), {"messages": 1})

    dropped = counts.drop(lambda key: key[0] == "1" and key[1] != "12")
    await counts.flush()

    assert dropped == 2
    assert sorted(store.written()) == [("1", "12"), ("2", "10")]


async def test_what_a_forgotten_key_gathered_is_never_written():
    store = Store()
    counts = Tallies("forgotten", store.write)
    counts.add(("1", "10"), {"messages": 1})
    counts.add(("1", "11"), {"messages": 1})

    counts.forget(("1", "10"))
    counts.forget(("1", "99"))
    await counts.flush()

    assert sorted(store.written()) == [("1", "11")]


def _sample(name, **labels):
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_each_write_is_measured_by_its_keys_and_its_time():
    store = Store()
    counts = Tallies("measured", store.write, bulk=2)
    before = _sample("keiko_tallies_flush_keys_count", tally="measured")
    keys = _sample("keiko_tallies_flush_keys_sum", tally="measured")

    for member in range(3):
        counts.add(("1", str(member)), {"messages": 1})
    await counts.flush()
    await counts.flush()

    assert _sample("keiko_tallies_flush_keys_count", tally="measured") == before + 1
    assert _sample("keiko_tallies_flush_keys_sum", tally="measured") == keys + 3
    assert _sample("keiko_tallies_flush_seconds_count", tally="measured") == before + 1
