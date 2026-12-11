"""/limpar's own rule: which messages the filters pick and which kinds the card
offers, when each period starts in the server's time zone, how far Keiko reads, how
the deletes go (young ones 100 at a time, old ones one by one) while the progress is
told at a sane cadence and a long cleanup stops in time, and what the result
tells."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import discord
import pytest

from app.commands.clear_messages.service import (
    Cleared,
    Filters,
    Found,
    Scan,
    breakdown_text,
    delete_batches,
    delete_found,
    messages_text,
    period_start,
    picked,
    read_channel,
)
from app.constants import Commands, ViewConstants
from app.core.utils import ml
from tests.behavioral.harness.copy_keys import copy_text

LOCALE = "pt-br"
NOW = discord.utils.utcnow()


def message(
    number, *, days_ago=0, author=1, bot=False, content="oi", files=(), pinned=False
):
    return SimpleNamespace(
        id=number,
        author=SimpleNamespace(id=author, bot=bot),
        content=content,
        attachments=list(files),
        pinned=pinned,
        created_at=NOW - timedelta(days=days_ago),
    )


class Channel:
    """A channel that hands its messages newest first and records each delete, a gone
    one refused as Discord refuses a single delete."""

    def __init__(self, messages, gone=()):
        self.messages = messages
        self.gone = set(gone)
        self.deletes = []

    async def history(self, *, limit):
        for found in self.messages[:limit]:
            yield found

    async def delete_messages(self, messages, *, reason=None):
        ids = [one.id for one in messages]
        if len(ids) == 1 and ids[0] in self.gone:
            raise discord.NotFound(
                SimpleNamespace(status=404, reason="Not Found"), "Unknown Message"
            )
        self.deletes.append(ids)


def found(number, days_ago=0):
    return Found(number, 1, False, False, False, NOW - timedelta(days=days_ago))


async def quiet(_deleted):
    return None


@pytest.mark.parametrize(
    "filters, shown, expected",
    [
        (Filters(member_id=7), message(1, author=7), True),
        (Filters(member_id=7), message(1, author=8), False),
        (Filters(kind="bots"), message(1, bot=True), True),
        (Filters(kind="bots"), message(1), False),
        (Filters(kind="links"), message(1, content="veja https://a.example"), True),
        (Filters(kind="links"), message(1, content="sem link"), False),
        (Filters(kind="attachments"), message(1, files=["a.png"]), True),
        (Filters(kind="attachments"), message(1), False),
        (Filters(text="PROMO"), message(1, content="uma promo boa"), True),
        (Filters(text="promo"), message(1, content="nada"), False),
    ],
)
def test_the_filters_pick_by_author_kind_and_text(filters, shown, expected):
    assert picked(shown, filters) is expected


def test_a_member_who_is_no_bot_leaves_only_bots_out_of_the_kinds():
    person = SimpleNamespace(id=7, bot=False)
    robot = SimpleNamespace(id=8, bot=True)

    for_a_person = Filters(kind="bots").with_member(person)
    for_a_bot = Filters(kind="bots").with_member(robot)
    for_everyone = for_a_person.with_member(None)

    assert (for_a_person.kind, for_a_person.kinds()) == (
        "any",
        ("any", "links", "attachments"),
    )
    assert (for_a_bot.kind, "bots" in for_a_bot.kinds()) == ("bots", True)
    assert (for_everyone.member_id, "bots" in for_everyone.kinds()) == (None, True)


SAO_PAULO = ZoneInfo("America/Sao_Paulo")


@pytest.mark.parametrize(
    "period, now, start",
    [
        ("hour", datetime(2026, 12, 9, 12, 30), datetime(2026, 12, 9, 11, 30)),
        ("day", datetime(2026, 12, 9, 12, 30), datetime(2026, 12, 8, 12, 30)),
        ("week", datetime(2026, 12, 9, 12, 30), datetime(2026, 12, 7)),
        ("week", datetime(2026, 12, 7, 0, 5), datetime(2026, 12, 7)),
        ("week", datetime(2026, 12, 6, 23, 55), datetime(2026, 11, 30)),
        ("month", datetime(2026, 12, 9, 12, 30), datetime(2026, 12, 1)),
        ("month", datetime(2026, 12, 1, 0, 5), datetime(2026, 12, 1)),
        ("always", datetime(2026, 12, 9, 12, 30), None),
    ],
)
def test_each_period_starts_in_the_servers_time_zone(period, now, start):
    local = now.replace(tzinfo=SAO_PAULO)

    began = period_start(period, local)

    assert began == (start.replace(tzinfo=SAO_PAULO) if start else None)


async def test_a_period_reads_back_to_its_start_and_no_further():
    now = NOW.astimezone(SAO_PAULO)
    week = period_start("week", now)
    inside = now - (now - week) / 2
    channel = Channel(
        [
            message(1),
            message(2, pinned=True),
            SimpleNamespace(**{**vars(message(3)), "created_at": inside}),
            SimpleNamespace(
                **{**vars(message(4)), "created_at": week - timedelta(minutes=1)}
            ),
            message(5),
        ]
    )

    scan = await read_channel(channel, Filters(by="period", period="week"), now)

    assert [one.id for one in scan.found] == [1, 3]
    assert (scan.pinned, scan.capped) == (1, False)


async def test_a_window_reads_that_many_whatever_their_age_and_counts_the_pinned():
    channel = Channel(
        [
            message(1),
            message(2, pinned=True),
            message(3, days_ago=400),
            message(4),
            message(5),
        ]
    )

    scan = await read_channel(channel, Filters(window=4), NOW)

    assert [one.id for one in scan.found] == [1, 3, 4]
    assert (scan.pinned, scan.capped) == (1, False)


async def test_every_message_reads_the_whole_channel_up_to_the_most_a_cleanup_keeps(
    monkeypatch,
):
    monkeypatch.setattr(Commands, "CLEAR_MESSAGES_READ_MAX", 3)
    small = Channel([message(1), message(2, days_ago=900)])
    busy = Channel([message(number) for number in range(1, 6)])

    always = Filters(by="period", period="always")
    whole = await read_channel(small, always, NOW)
    capped = await read_channel(busy, always, NOW)

    assert ([one.id for one in whole.found], whole.capped) == ([1, 2], False)
    assert ([one.id for one in capped.found], capped.capped) == ([1, 2, 3], True)


def test_young_messages_go_100_at_a_time_and_each_old_one_alone():
    young = [found(number) for number in range(150)]
    old = [found(number, days_ago=20) for number in range(150, 153)]

    batches = [len(batch) for batch in delete_batches([*young, *old], lambda: NOW)]

    assert batches == [100, 50, 1, 1, 1]


async def test_the_progress_is_told_at_most_every_few_seconds():
    channel = Channel([])
    told = []
    ticks = iter(range(100))

    async def progress(deleted):
        told.append(deleted)

    cleared = await delete_found(
        channel=channel,
        found=[found(number) for number in range(450)],
        reason="limpeza",
        progress=progress,
        clock=lambda: next(ticks) * ViewConstants.PROGRESS_EDIT_SECONDS / 4,
    )

    assert [len(batch) for batch in channel.deletes] == [100, 100, 100, 100, 50]
    assert (len(cleared.deleted), cleared.stopped) == (450, False)
    assert told == [200, 400]


async def test_a_long_cleanup_stops_after_the_batch_that_ends_its_time():
    channel = Channel([])
    ticks = iter([0, 0, Commands.CLEAR_MESSAGES_SECONDS, 0])

    cleared = await delete_found(
        channel=channel,
        found=[found(number, days_ago=30) for number in range(5)],
        reason="limpeza",
        progress=quiet,
        clock=lambda: next(ticks),
    )

    assert channel.deletes == [[0]]
    assert (len(cleared.deleted), cleared.stopped) == (1, True)


async def test_a_message_already_gone_is_skipped():
    channel = Channel([], gone={2})

    cleared = await delete_found(
        channel=channel,
        found=[found(1, days_ago=30), found(2, days_ago=30), found(3, days_ago=30)],
        reason="limpeza",
        progress=quiet,
    )

    assert [one.id for one in cleared.deleted] == [1, 3]
    assert cleared.failed is None


def test_the_result_leaves_out_what_a_filter_already_says():
    deleted = (
        Found(1, 7, True, True, False, NOW),
        Found(2, 7, True, True, True, NOW),
    )
    cleared = Cleared(deleted)

    by_member = breakdown_text(cleared, Scan(deleted), Filters(member_id=7), LOCALE)
    by_links = breakdown_text(cleared, Scan(deleted), Filters(kind="links"), LOCALE)

    breakdown = "clear_messages.ui.texts.breakdown"
    assert ml(f"{breakdown}.authors", LOCALE) not in by_member
    assert copy_text(f"{breakdown}.bots", LOCALE, count="2") not in by_member
    assert ml(f"{breakdown}.authors", LOCALE) in by_links
    assert copy_text(f"{breakdown}.links", LOCALE, count="2") not in by_links
    assert copy_text(f"{breakdown}.attachments", LOCALE, count="1") in by_links


@pytest.mark.parametrize(
    "count, locale, words",
    [
        (1, "pt-br", "1 mensagem"),
        (1800, "pt-br", "1.800 mensagens"),
        (1, "en-us", "1 message"),
        (0, "en-us", "0 messages"),
    ],
)
def test_a_count_of_messages_reads_one_or_many(count, locale, words):
    assert messages_text(count, locale) == words
