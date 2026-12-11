"""Contract: a value a lookup found shows its picture, with no hole beside it.

Round 2 of step 52 drew the streamer's picture beside a label and a value: two lines
beside a picture about four lines tall left a hole above the button (the owner's
marks t20, t26, t27: "espaço estranho"). Round 4 (D1, option A) draws it again,
filled: on a step the label, the value, the account's link and a line asking to
check the picture (the owner, round 4: that line, never the account's bio) sit beside
the picture, the button on a row right under them; on a review and a panel a notice's
block sits beside its item's picture, and a step's lone value reads quoted under its
label as the step draws it (the owner's round 6 marks, v40, for a line typed in a
modal of one input) with the link and that line under it, its Edit on a row below.
A platform that gives no picture (Kick, whose channels carry none)
keeps the button beside the value, the account's link under it.

Guaranteed: every pictured step shows four lines or more beside the picture, then its
button; the review and the panel picture each notice and the StreamElements
streamer, the review's lines about what the lookup found beside it; a full panel of pictured notices fits Discord's forty components; Kick's
streamer has no picture, its link under it and its button beside it.
"""

import discord
import pytest

from app.commands.kick.service import LIVES as KICK_LIVES
from app.core.design import picture
from tests.behavioral.flows import kick, stream_elements, twitch, youtube, youtube_live
from tests.behavioral.flows.common import seed_document
from tests.behavioral.harness.copy_keys import copy_text
from tests.helpers.discord_limits import assert_within_limits

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("looked_up_picture")]

LOCALE = "pt-br"
CHECK = f"-# {copy_text('texts.check_picture', LOCALE)}"


def _pictured(view):
    """The sections whose accessory is a looked-up value's picture, not Keiko's."""
    return [
        item
        for item in view.walk_children()
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Thumbnail)
        and item.accessory.media.url != picture("default")
    ]


def _column(section):
    return "\n".join(
        text.content
        for text in section.children
        if isinstance(text, discord.ui.TextDisplay)
    ).split("\n")


def _under(view, section):
    container = view.children[0]
    return container.children[container.children.index(section) + 1]


async def _twitch(scenario_factory, deps):
    scenario = await twitch.open_card(scenario_factory, deps, LOCALE)
    await twitch.submit_streamer(scenario, "gaules")
    return scenario


async def _youtube(scenario_factory, deps):
    scenario = await youtube.open_card(scenario_factory, deps, LOCALE)
    await youtube.submit_youtuber(scenario, "pewdiepie")
    return scenario


async def _youtube_live(scenario_factory, deps):
    scenario = await youtube_live.open_card(scenario_factory, deps, LOCALE)
    await youtube_live.submit_youtuber(scenario, "pewdiepie")
    return scenario


async def _stream_elements(scenario_factory, deps):
    stream_elements.known_streamers(deps)
    scenario = await scenario_factory(locale=LOCALE).start_command(stream_elements.FORM)
    await scenario.confirm()
    await stream_elements.submit_streamer(scenario, "gaules")
    return scenario


@pytest.mark.parametrize(
    "opened",
    [_twitch, _youtube, _youtube_live, _stream_elements],
    ids=lambda case: case.__name__,
)
async def test_a_found_value_shows_four_lines_beside_its_picture_and_its_button_under(
    scenario_factory, deps, opened
):
    scenario = await opened(scenario_factory, deps)

    view = scenario.current_message.view
    [pictured] = _pictured(view)
    column = _column(pictured)
    assert len(column) >= 4, column
    assert column[-2].startswith("-# [") and column[-1] == CHECK, column
    row = _under(view, pictured)
    assert isinstance(row, discord.ui.ActionRow) and len(row.children) == 1
    await scenario.finish()


async def test_an_account_with_a_bio_still_reads_the_line_asking_to_check_the_picture(
    scenario_factory, deps
):
    """Step 52 round 4, the owner: the account's bio beside its picture read as
    noise; the line asking to check the picture says what the picture is for."""
    deps.twitch.add_user("combio", user_id="9", description="Terror e risada todo dia.")
    scenario = await twitch.open_card(scenario_factory, deps, LOCALE)
    await twitch.submit_streamer(scenario, "combio")

    [pictured] = _pictured(scenario.current_message.view)
    column = _column(pictured)
    assert column[-1] == CHECK
    assert not any("Terror" in line for line in column)
    await scenario.finish()


async def test_a_platform_that_gives_no_picture_keeps_the_button_beside_the_value(
    scenario_factory, deps
):
    scenario = await kick.open_card(scenario_factory, deps, LOCALE)
    await kick.submit_streamer(scenario, "xqcow")

    view = scenario.current_message.view
    beside = [
        item
        for item in view.walk_children()
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Button)
        and any("xqcow" in getattr(text, "content", "") for text in item.children)
    ]
    assert _pictured(view) == [] and beside
    [section] = beside
    assert f"]({KICK_LIVES.link('xqcow')})" in _column(section)[-1]
    await scenario.finish()


async def test_each_notice_of_the_review_sits_beside_its_streamer_picture(
    scenario_factory, deps
):
    scenario = await _twitch(scenario_factory, deps)
    await twitch.pick_channel(scenario)
    await scenario.click("done")

    [pictured] = _pictured(scenario.current_message.view)
    assert pictured.accessory.media.url.endswith("/gaules.jpg")
    assert _column(pictured)[0].startswith("### ")
    await scenario.finish()


async def test_a_full_panel_pictures_each_notice_and_fits_discord(
    scenario_factory, deps
):
    twitch.known_streamers(deps)
    names = ("gaules", "cellbit", "shroud")
    items = [twitch.notification("100", name) for name in names]
    seed_document(
        deps,
        twitch.FORM,
        {**twitch.ENABLED, "notifications": {"style": "composition", "values": items}},
    )
    scenario = await scenario_factory(locale=LOCALE).start_command(twitch.FORM)

    view = scenario.current_message.view
    pictures = [section.accessory.media.url for section in _pictured(view)]
    assert [url.rsplit("/", 1)[-1] for url in pictures] == [
        f"{name}.jpg" for name in names
    ]
    assert_within_limits(view, "twitch panel with three pictured notices")
    await scenario.finish()


@pytest.mark.parametrize("place", ["review", "panel"])
async def test_the_stream_elements_streamer_reads_its_value_quoted_beside_its_picture(
    scenario_factory, deps, place
):
    if place == "review":
        scenario = await _stream_elements(scenario_factory, deps)
        await scenario.click("done")
    else:
        stream_elements.known_streamers(deps)
        stream_elements.seed(deps)
        scenario = await scenario_factory(locale=LOCALE).start_command(
            stream_elements.FORM
        )
    view = scenario.current_message.view

    [pictured] = _pictured(view)
    column = _column(pictured)
    assert column[0].startswith("👤 **") and column[0].endswith("**"), column
    assert column[1].startswith("> "), "quoted under its label, as round 6 (v40)"
    assert column[-2].startswith("[") and column[-1].startswith("-# "), column
    row = _under(view, pictured)
    assert isinstance(row, discord.ui.ActionRow)
    await scenario.finish()
