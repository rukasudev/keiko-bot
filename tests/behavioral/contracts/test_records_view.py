"""Shared contract: the RecordsBrowser primitive.

`RecordsBrowser` (app/ui/records.py) is the generic browse screen for a
command's records: fetch → to_fields → PaginationView, with an optional empty
state and an optional filter-by-member round trip. The blocked-links list and
both history screens (manager, log inspection) consume it; this suite pins the
primitive's own contract so every consumer inherits it.
"""

import discord
import pytest

from app.core.design import picture
from app.core.facts import facts
from app.core.i18n import CopyError
from app.core.utils import fill, ml
from app.ui.embed import base_embed
from app.ui.pagination import PaginationView
from app.ui.records import RecordsBrowser
from tests.helpers.copy import SAMPLE, checked_copy  # noqa: F401

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("manager_form")]

FILTERED = "block_links.ui.records.blocked_list"
LISTS = """\
facts:
  done: {type: boolean, description: Whether every record is reviewed.}
ui:
  records:
    listed:
      title: {en-us: Records, pt-br: Registros}
      description: {en-us: Everything that happened, pt-br: Tudo que aconteceu}
    quiet:
      title: {en-us: Records, pt-br: Registros}
      empty: {en-us: Nothing here yet!, pt-br: Nada por aqui ainda!}
    bare:
      title: {en-us: Anything, pt-br: Qualquer coisa}
    reviewed:
      title: {en-us: Records, pt-br: Registros}
      description: {en-us: Some to review, pt-br: Alguns para revisar}
      overrides:
        - when: {key: lists.facts.done, is: true}
          description: {en-us: Every one reviewed, pt-br: Todos revisados}
    by_kind:
      title: {en-us: Records, pt-br: Registros}
      filter:
        label: {en-us: Filter by kind, pt-br: Filtrar por tipo}
        clear_label: {en-us: See every kind, pt-br: Ver todos os tipos}
        title: {en-us: Pick a kind, pt-br: Escolha um tipo}
        description: {en-us: Only that kind, pt-br: Só esse tipo}
        empty: {en-us: Nothing of that kind, pt-br: Nada desse tipo}
        every: {en-us: All kinds, pt-br: Todos os tipos}
"""


SAVED = "sample.ui.records.saved"


@pytest.fixture
def lists(checked_copy):  # noqa: F811
    checked_copy(LISTS, prefix="lists")


@pytest.fixture
def sample(checked_copy):  # noqa: F811
    checked_copy(SAMPLE)


def _saved(locale, part, **values):
    return fill(ml(f"{SAVED}.{part}", locale), **values)


def _flt(leaf: str, locale: str = "pt-br") -> str:
    return ml(f"{FILTERED}.filter.{leaf}", locale=locale)


def _listed(locale: str = "pt-br") -> str:
    return ml(f"{FILTERED}.title", locale=locale)


def _browser(**overrides) -> RecordsBrowser:
    config = dict(
        fetch=lambda _asked, uid: [
            {"name": f"record-{number}"} for number in range(1, 7)
        ],
        to_fields=lambda records, _asked: {
            record["name"]: "details" for record in records
        },
        copy="lists.ui.records.listed",
    )
    config.update(overrides)
    listed = config["fetch"]

    async def fetch(interaction, user_id):
        return listed(interaction, user_id)

    return RecordsBrowser(**{**config, "fetch": fetch})


def _filtered(listed) -> RecordsBrowser:
    """A browser with the member filter, worded by the blocked links' Records block."""

    async def fetch(interaction, user_id):
        return listed(interaction, user_id)

    return RecordsBrowser(
        fetch=fetch,
        to_fields=lambda records, _asked: {
            record["name"]: "details" for record in records
        },
        copy=FILTERED,
    )


async def test_records_render_paginated_and_ephemeral(lists, scenario_factory):
    scenario = scenario_factory(locale="pt-br")
    await _browser().send(scenario.interaction())

    listing = scenario.expect_message(ephemeral=True, title_contains="Registros")
    fields = (listing.get("embed") or {}).get("fields") or []
    assert [field["name"] for field in fields] == [
        f"record-{number}" for number in range(1, 5)
    ], "sep=4 keeps the first four records on page one"
    assert isinstance(scenario.current_message.view, PaginationView)


async def test_no_records_without_empty_copy_still_sends_the_pagination(
    lists, scenario_factory
):
    """The history screens' shape: a Records block without `empty` sends the
    (empty) pagination, exactly as it did before the extraction."""
    scenario = scenario_factory(locale="pt-br")
    await _browser(fetch=lambda _asked, uid: []).send(scenario.interaction())

    listing = scenario.expect_message(ephemeral=True)
    assert not (listing.get("embed") or {}).get("fields")
    assert isinstance(scenario.current_message.view, PaginationView)


async def test_empty_state_replaces_the_pagination_when_copy_is_provided(
    lists, scenario_factory
):
    scenario = scenario_factory(locale="pt-br")
    await _browser(fetch=lambda _asked, uid: [], copy="lists.ui.records.quiet").send(
        scenario.interaction()
    )

    listing = scenario.expect_message(
        title_contains="Registros", description_contains="Nada por aqui ainda!"
    )
    assert not listing.get("components"), "the empty state carries no pagination"


async def test_member_filter_round_trip(scenario_factory):
    """Filter → picker → filtered list → back to all, each on a fresh
    interaction, all inside the primitive."""
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    create_member(guild, id=111, name="Culpado", roles=["Member"])
    create_member(guild, id=222, name="Inocente", roles=["Member"])
    data = [{"name": "spam", "user": "111"}, {"name": "ok", "user": "222"}]

    scenario = scenario_factory(locale="pt-br", guild=guild)
    browser = _filtered(
        lambda _asked, uid: [
            record for record in data if uid is None or record["user"] == uid
        ]
    )
    await browser.send(scenario.interaction())

    await scenario.click(_flt("label"))
    scenario.expect_message(title_contains=_flt("title"))
    await scenario.select_option("Culpado")
    await scenario.confirm()

    filtered = str(scenario.expect_message(title_contains=_listed()).get("embed"))
    assert "spam" in filtered and "ok" not in filtered

    await scenario.click(_flt("clear_label"))
    unfiltered = str(scenario.expect_message(title_contains=_listed()).get("embed"))
    assert "spam" in unfiltered and "ok" in unfiltered


async def test_filtered_empty_resolves_the_filter_copy(scenario_factory):
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    create_member(guild, id=222, name="Inocente", roles=["Member"])

    scenario = scenario_factory(locale="pt-br", guild=guild)
    browser = _filtered(lambda _asked, uid: [] if uid else [{"name": "spam"}])
    await browser.send(scenario.interaction())

    await scenario.click(_flt("label"))
    await scenario.select_option("Inocente")
    await scenario.confirm()

    scenario.expect_message(description_contains=_flt("empty"))


async def test_a_consumer_needs_nothing_command_shaped(lists, scenario_factory):
    """The minimal consumer: a Records block with a title alone and a coroutine
    fetch — no filter, no service in sight."""
    scenario = scenario_factory(locale="pt-br")

    async def fetch(_interaction, _user_id):
        return [{"name": "any"}]

    browser = RecordsBrowser(
        fetch=fetch,
        to_fields=lambda records, _asked: {
            record["name"]: "value" for record in records
        },
        copy="lists.ui.records.bare",
    )
    await browser.send(scenario.interaction())

    scenario.expect_message(title_contains="Qualquer coisa")
    assert isinstance(scenario.current_message.view, PaginationView)


async def test_confirming_with_nobody_chosen_shows_every_record(scenario_factory):
    """Confirm without picking anyone answers the click, showing everyone.

    What broke: the picker's Confirm called back into a filter that returned
    when nothing was selected, so the click was never answered and Discord
    showed "This interaction failed". The shared primitive is RecordsBrowser's
    member filter, consumed by the blocked-links list and both history screens.
    What must stay true: every click on the picker ends in a screen.
    """
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    create_member(guild, id=111, name="Culpado", roles=["Member"])
    data = [{"name": "spam", "user": "111"}, {"name": "ok", "user": "222"}]

    scenario = scenario_factory(locale="pt-br", guild=guild)
    browser = _filtered(
        lambda _asked, uid: [
            record for record in data if uid is None or record["user"] == uid
        ]
    )
    await browser.send(scenario.interaction())

    await scenario.click(_flt("label"))
    await scenario.confirm()

    listing = str(scenario.expect_message(title_contains=_listed()).get("embed"))
    assert "spam" in listing and "ok" in listing


async def test_cancelling_the_picker_returns_to_every_record(scenario_factory):
    """Cancel leaves the picker for the list it was opened from."""
    from tests.mocks.discord import create_guild, create_member

    guild = create_guild()
    create_member(guild, id=111, name="Culpado", roles=["Member"])
    data = [{"name": "spam", "user": "111"}, {"name": "ok", "user": "222"}]

    scenario = scenario_factory(locale="pt-br", guild=guild)
    browser = _filtered(
        lambda _asked, uid: [
            record for record in data if uid is None or record["user"] == uid
        ]
    )
    await browser.send(scenario.interaction())

    await scenario.click(_flt("label"))
    await scenario.click(ml("buttons.cancel.label", locale="pt-br"))

    listing = str(scenario.expect_message(title_contains=_listed()).get("embed"))
    assert "spam" in listing and "ok" in listing


async def test_a_records_block_titles_the_list_and_fills_its_values(
    sample, scenario_factory
):
    scenario = scenario_factory(locale="pt-br")

    async def fetch(_interaction, _user):
        return [{"name": "a"}]

    browser = RecordsBrowser(
        fetch,
        lambda records, _interaction: {record["name"]: "x" for record in records},
        copy=SAVED,
        facts=facts("sample", who="Ana"),
    )
    await scenario.run(browser.send, name="/records")

    listing = scenario.expect_message(
        ephemeral=True, title_contains=_saved("pt-br", "title", who="Ana")
    )
    assert _saved("pt-br", "description", who="Ana") in str(listing.get("embed"))
    assert isinstance(scenario.current_message.view, PaginationView)


async def test_a_records_block_draws_in_the_language_it_is_given(
    sample, scenario_factory
):
    scenario = scenario_factory(locale="en-us")

    async def fetch(_interaction, _user):
        return [{"name": "a"}]

    browser = RecordsBrowser(
        fetch,
        lambda records, _i: {record["name"]: "x" for record in records},
        copy=SAVED,
        facts=facts("sample", who="Ana"),
        locale="pt-br",
    )
    await scenario.run(browser.send, name="/records")

    scenario.expect_message(title_contains=_saved("pt-br", "title", who="Ana"))


async def test_a_records_block_no_copy_writes_is_refused(scenario_factory):
    scenario = scenario_factory(locale="en-us")
    browser = RecordsBrowser(None, None, copy="report.ui.records.tickets")

    with pytest.raises(CopyError, match="no copy file writes it"):
        await scenario.run(browser.send, name="/records")


@pytest.mark.parametrize(
    "done, intro",
    [(False, "Alguns para revisar"), (True, "Todos revisados")],
    ids=["default", "override"],
)
async def test_a_records_block_draws_the_description_its_facts_choose(
    lists, scenario_factory, done, intro
):
    scenario = scenario_factory(locale="pt-br")
    browser = _browser(
        copy="lists.ui.records.reviewed", facts=facts("lists", done=done)
    )

    await browser.send(scenario.interaction())

    listing = scenario.expect_message(ephemeral=True, title_contains="Registros")
    assert listing["embed"]["description"] == intro


def _by_kind(leaf: str) -> str:
    return ml(f"lists.ui.records.by_kind.filter.{leaf}", locale="pt-br")


def _listed_names(scenario) -> list:
    listing = scenario.expect_message(title_contains="Registros")
    return [field["name"] for field in listing["embed"]["fields"]]


async def _pick(scenario, label: str) -> None:
    await scenario.click(_by_kind("label"))
    [select] = [
        item
        for item in scenario.current_message.view.children
        if isinstance(item, discord.ui.Select)
    ]
    await scenario.select_option(
        next(option.value for option in select.options if option.label == label)
    )
    await scenario.confirm()


async def test_a_filter_by_option_picks_one_of_them_or_all(lists, scenario_factory):
    """The filter by option (PR10 round 3, the roles by time's filter by role): a
    browser handed `options` filters on a select of their labels led by its `every`
    label, the option picked is what `fetch` reads, and `every` or the clear button
    brings every record back."""
    data = [{"name": "spam", "kind": "a"}, {"name": "ok", "kind": "b"}]

    async def fetch(_interaction, chosen):
        return [record for record in data if chosen in (None, record["kind"])]

    browser = RecordsBrowser(
        fetch=fetch,
        to_fields=lambda records, _asked: {row["name"]: "details" for row in records},
        copy="lists.ui.records.by_kind",
        options={"a": "Alpha", "b": "Beta"},
    )
    scenario = scenario_factory(locale="pt-br")
    await browser.send(scenario.interaction())

    await scenario.click(_by_kind("label"))
    [select] = [
        item
        for item in scenario.current_message.view.children
        if isinstance(item, discord.ui.Select)
    ]
    assert [option.label for option in select.options] == [
        _by_kind("every"),
        "Alpha",
        "Beta",
    ]
    await scenario.click(ml("buttons.cancel.label", locale="pt-br"))
    await _pick(scenario, "Beta")
    assert _listed_names(scenario) == ["ok"]
    await scenario.click(_by_kind("clear_label"))
    assert _listed_names(scenario) == ["spam", "ok"]
    await _pick(scenario, _by_kind("every"))
    assert _listed_names(scenario) == ["spam", "ok"]


class _Replied:
    """A chat message the list replies to, keeping the embed of the reply."""

    async def reply(self, **sent):
        self.embed = sent["embed"]


async def _paged(thumbnail):
    view = PaginationView(
        None, "T", "d", {"a": "b"}, thumbnail=thumbnail, locale="pt-br"
    )
    return view.create_embed(["a"])


async def _replied(thumbnail):
    message = _Replied()
    await _browser().reply(message, {"a": "b"}, "pt-br", thumbnail)
    return message.embed


async def _embedded(thumbnail):
    return base_embed("T", "d", thumbnail)


@pytest.mark.parametrize("drawn", [_paged, _replied, _embedded])
@pytest.mark.parametrize(
    "thumbnail, beside",
    [
        pytest.param(None, "nerd", id="told-nothing"),
        pytest.param("", None, id="told-none"),
        pytest.param("https://face.png", "https://face.png", id="told-one"),
    ],
)
async def test_a_list_sits_beside_keikos_nerd_picture_unless_told_otherwise(
    lists, drawn, thumbnail, beside
):
    """A paged list, the list a prefix command answers with and the standard embed
    sit beside Keiko's nerd picture when told no picture, beside none when told an
    empty one, and beside the one they are told otherwise."""
    embed = await drawn(thumbnail)

    expected = picture("nerd") if beside == "nerd" else beside
    assert embed.thumbnail.url == expected
