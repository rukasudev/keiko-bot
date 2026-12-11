"""XP and levels as an admin and the members live it: what a setup saves and the
channel the daily digest needs, the call mode Keiko Premium keeps locked, the level
ranges a role by level is picked from, members chatting and leveling up, the
milestones each frequency and destination announces, each level up's card with the
member's picture, the server's message above it, the role by level it gave under
it, no ping and Keiko's reaction (kept out where Keiko can't react), the daily
digest's card with its picture, its mentions and its See leaderboard and See all, a
member who leaves, the panel's reset of the server's XP with its typed words, a
member's profile (at zero for a member Keiko never counted, with the new member
badge, edited only by its owner) and the ranking of all time, of the week or of the
month shown to the channel in the server's language, a card a page at a time with
its podium and the period to pick, the week and the month of the server's own
calendar, what Keiko still held written when it stops, and members in the calls in
both voice modes: alone or with someone, muted, in the AFK call, in a call or with
a role without XP, on a server that favours calls, across the checkpoints, a
restart and a stop; and the operator's previews of the level up, the digest and the
podium from /admin debug, which post the real cards and write nothing."""

import logging
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest
from discord import app_commands

from app.bot import flush_queues
from app.commands.admin.groups.debug import Debug
from app.commands.levels import service
from app.constants import Commands, Emojis, ViewConstants
from app.core.calendar import month_key
from app.core.dates import full_date_label, next_day_start, utc_now
from app.core.design import colour
from app.core.events import Events
from app.core.utils import ml, number_label
from app.data.guild.levels import period_on
from app.data.keiko.schedules import schedule_id
from app.forms import card_default, document_values
from app.forms.form.form_yaml import registry
from app.ui import painting
from tests.behavioral.flows.common import GUILD_ID
from tests.behavioral.flows.levels import (
    ANNOUNCED,
    ENABLED,
    FORM,
    LEVEL_TOTALS,
    NOON,
    ZONE,
    CallClock,
    add_rung,
    announcing,
    asks_for_the_reset,
    asks_profile,
    asks_ranking,
    chatty_server,
    checkpoint_passes,
    clicks_edit_profile,
    drawn_profiles,
    edit_profile_button,
    edits_profile,
    filled_message,
    give_now_button,
    in_calls,
    joins,
    keiko_restarts,
    keiko_stops,
    keiko_writes,
    leaves,
    open_card,
    open_optional,
    pair,
    reset_button,
    reset_phrase,
    resets_the_xp,
    says,
    seed,
    seed_paused,
    seed_rungs,
    the_day_ends,
    today,
)
from tests.behavioral.flows.roles import server_where_keiko_gives_every_role
from tests.behavioral.harness.copy_keys import copy_text
from tests.behavioral.harness.locators import walk_items
from tests.generators.levels import period_xp, seed_member_xp, stored_xp
from tests.generators.moderations import recorded_server
from tests.helpers.components import (
    card_parts,
    card_texts,
    row_custom_ids,
    rows_under_the_card,
)
from tests.helpers.pictures import opened, pixels
from tests.mocks.discord import create_member, member_removed, voice_change

pytestmark = pytest.mark.behavioral


def contents(channel):
    return [message.content for message in channel.get_all_messages()]


def bodies(channel):
    """The text each level up card `channel` received reads above its picture."""
    return [card_texts(message.view)[1] for message in channel.get_all_messages()]


def role_line(role):
    """The line a level up card writes under the picture for the role by level it
    gave."""
    return copy_text(
        "levels.ui.responses.level_up.overrides.0.caption", "pt-br", given_role=role
    )


def on_the_edge(deps, member, level):
    """`member` one XP short of the level after `level`."""
    seed_member_xp(
        deps.mongo_client,
        GUILD_ID,
        str(member.id),
        xp=service.xp_for_level(level + 1) - 1,
        level=level,
    )


def reached_levels(analytics_events):
    return [
        (event["actor"]["id"], event["props"]["level"])
        for event in analytics_events
        if event["type"] == "level.reached"
    ]


async def test_a_setup_saves_the_xp_and_the_announcement_every_server_starts_with(
    scenario_factory,
):
    scenario = await open_card(scenario_factory, "pt-br")
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    scenario.expect_persisted(
        "guild",
        FORM,
        {"guild_id": GUILD_ID},
        {
            "enabled": True,
            "weight": "balanced",
            "voice_mode": "daily",
            "announce_every": "at_once",
            "announce_where": "chat",
        },
    )
    saved = scenario.get_persisted("guild", FORM, {"guild_id": GUILD_ID})
    assert document_values(saved)["levelup_message"] == card_default(
        FORM, "levelup_message", "pt-br"
    )


async def test_announcing_once_a_day_needs_a_channel_and_keeps_the_digest_due(
    scenario_factory,
):
    scenario = await open_card(scenario_factory, "pt-br")
    await scenario.select_option("daily", target="announce_every")
    await scenario.click("done")
    scenario.expect_step("levels_config")

    await scenario.select_option("announcements", target="levelup_channel")
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    entry = scenario.get_persisted(
        "keiko", "schedules", {"_id": schedule_id("levels_digest", GUILD_ID)}
    )
    assert entry is not None
    due = entry["due_at"].replace(tzinfo=entry["due_at"].tzinfo or timezone.utc)
    assert due == next_day_start(ZONE, due - timedelta(seconds=1))


async def test_xp_per_minute_in_a_call_is_premium_and_the_card_keeps_once_a_day(
    scenario_factory,
):
    """The call mode starts on once a day; every minute reads the premium mark
    beside its label, and picking it is refused where it is picked: one line under
    the card says it is part of Keiko Premium, and the card keeps once a day."""
    scenario = await open_card(scenario_factory, "pt-br")
    labels = {
        option.value: option.label
        for option in scenario.component("voice_mode").options
    }
    start = len(scenario.outputs)

    await scenario.select_option("minute", target="voice_mode")

    minute = copy_text(
        "levels.form.steps.levels_config.sections.voice_mode.options.minute.label",
        "pt-br",
    )
    assert labels["minute"] == f"{minute} {ml('texts.premium', 'pt-br')}"
    assert "Premium" not in labels["daily"]
    told = [
        event["content"]
        for event in scenario.outputs[start:]
        if event.get("actor") == "bot" and event.get("content")
    ]
    assert told == [copy_text("errors.premium_option.message", "pt-br", option=minute)]
    assert scenario.card_state["voice_mode"] == "daily"


def footer_of(scenario):
    """The last line of the card or the embed on screen, its footer."""
    message = scenario.current_message
    if message.embeds:
        return message.embeds[0].description.splitlines()[-1]
    return card_texts(message.view)[-1]


async def test_each_screen_of_the_setup_says_which_step_of_four_it_is(
    scenario_factory,
):
    """The intro is step 1 of 4, the essentials step 2, the optional card and every
    screen it opens (a group, the roles by level, a rung of it) step 3 and the
    review step 4, each before the report line; the review's Edit of the essentials
    reads step 2 again, and the panel counts no step."""
    guild = server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(FORM)
    report = "Use o comando `/reportar` para me contar um bug"
    seen = [footer_of(scenario)]
    await scenario.confirm()
    seen.append(footer_of(scenario))
    await scenario.click("done")
    seen.append(footer_of(scenario))
    await scenario.click("customize:no_xp_screen")
    seen.append(footer_of(scenario))
    await scenario.click("back")
    await scenario.click("customize:ladder_screen")
    await scenario.click("add:level_roles")
    seen.append(footer_of(scenario))
    await scenario.select_option("5", target="level")
    await scenario.select_option("Member", target="role")
    await scenario.click("done")
    await scenario.click("back")
    await scenario.click("done")
    seen.append(footer_of(scenario))
    await scenario.click(
        next(
            item
            for item in walk_items(scenario.current_message.view)
            if getattr(item, "label", None) == ml("buttons.edit.label", "pt-br")
        )
    )
    seen.append(footer_of(scenario))

    assert seen == [
        f"-# • Passo {step} de 4 | {report}" for step in (1, 2, 3, 3, 3, 4, 2)
    ]
    await scenario.finish()


async def test_who_and_where_xp_doesnt_count_opens_on_its_own_screen(
    scenario_factory,
):
    """The optional card shows the roles and the channels with no XP and a
    Configure button, no select; the selects sit on the screen that button opens,
    with Back."""
    scenario = await open_optional(scenario_factory, "pt-br")
    on_card = rows_under_the_card(scenario.current_message.view)

    await scenario.click("customize:no_xp_screen")
    screen = scenario.current_message.view

    assert "select" not in [label for row in on_card for label in row]
    assert scenario.component("no_xp_roles") is not None
    assert scenario.component("no_xp_channels") is not None
    assert rows_under_the_card(screen) == [[ml("buttons.back.label", "pt-br")]]
    await scenario.finish()


async def test_the_remove_beside_a_role_by_level_is_red_on_the_setup(scenario_factory):
    """On the setup's roles by level screen each rung's Remove is red, as on the
    panel."""
    guild = server_where_keiko_gives_every_role()
    scenario = await open_optional(scenario_factory, "pt-br", guild=guild)
    await scenario.click("customize:ladder_screen")
    await scenario.click("add:level_roles")
    await scenario.select_option("5", target="level")
    await scenario.select_option("Member", target="role")
    await scenario.click("done")

    remove = scenario.component(ml("buttons.remove.label", "pt-br"))

    assert remove.style is discord.ButtonStyle.red
    await scenario.finish()


async def test_the_panel_draws_its_reset_inside_its_actions(scenario_factory, deps):
    """The panel has no Actions button: Reset XP sits in its Ações category, its
    name over what it does and its button beside it, which asks the reset's
    question."""
    seed(deps)
    scenario = await scenario_factory(locale="pt-br").start_command(FORM)
    texts = card_texts(scenario.current_message.view)
    rows = rows_under_the_card(scenario.current_message.view)

    await scenario.click("aside:reset")

    operation = "levels.command.panel.actions.reset"
    assert "### " + ml("texts.panel_actions.title", "pt-br") in texts
    assert any(
        ml(f"{operation}.title", "pt-br") in text
        and ml(f"{operation}.description", "pt-br") in text
        for text in texts
    )
    assert ml("texts.panel_actions.title", "pt-br") not in [
        label for row in rows for label in row
    ]
    assert card_texts(scenario.current_message.view)[0] == "## " + copy_text(
        "levels.ui.responses.reset_confirm.title", "pt-br"
    )


async def test_the_review_reads_in_three_blocks_and_previews_the_announcement(
    scenario_factory,
):
    """The review draws the server's profile, the roles by level and who and where
    XP doesn't count, in that order; its Preview shows the admin, privately, the
    card a member gets at the first role by level, with its picture and Keiko's line
    about the role."""
    guild = server_where_keiko_gives_every_role()
    scenario = await open_optional(scenario_factory, "pt-br", guild=guild)
    await add_rung(scenario, 5, "Member")
    await scenario.click("done")
    texts = "\n".join(card_texts(scenario.current_message.view))

    await scenario.click("preview")

    definition = registry.get(FORM)
    card = next(step for step in definition.steps if step.key == "levels_config")
    titles = {key: group.title.get("pt-br") for key, group in definition.groups.items()}
    profile = texts.index(f"### {card.title.get('pt-br')}")
    ladder = texts.index(f"**{titles['ladder']}:**")
    assert profile < ladder < texts.index(f"### {titles['no_xp']}")
    scenario.expect_message(ephemeral=True, files=[Commands.LEVELS_LEVEL_UP_FILENAME])
    preview = card_texts(scenario.live_messages[-1].view)
    assert preview[0] == "## " + copy_text(
        "levels.ui.responses.level_up.title", "pt-br"
    )
    assert role_line("<@&202>") in preview
    await scenario.finish()


async def test_a_role_by_level_is_picked_from_keikos_level_ranges(scenario_factory):
    """A role by level is chosen by its level range on a select, one option per
    range Keiko declares, the lowest level of each range kept as the rung's
    level."""
    guild = server_where_keiko_gives_every_role()
    scenario = await open_optional(scenario_factory, "pt-br", guild=guild)
    await scenario.click("customize:ladder_screen")
    await scenario.click("add:level_roles")

    offered = [int(option.value) for option in scenario.component("level").options]

    assert offered == list(Commands.LEVELS_BRACKETS)
    await scenario.finish()


async def test_a_member_earns_xp_once_a_minute_and_every_message_counts(
    scenario_factory, deps
):
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")
    scenario = scenario_factory(guild=guild)

    for _ in range(3):
        await says(member, guild.text_channels[0])
    await keiko_writes()
    first = stored_xp(deps.mongo_client, GUILD_ID, "771")
    with scenario.later(61):
        await says(member, guild.text_channels[0])
    await keiko_writes()
    second = stored_xp(deps.mongo_client, GUILD_ID, "771")

    assert 15 <= first["xp"] <= 25
    assert first["messages"] == 3
    assert first["chat"] == {
        "days": 1,
        "streak": 1,
        "best": 1,
        "last_day": today().isoformat(),
    }
    assert 30 <= second["xp"] <= 50
    assert second["messages"] == 4


async def test_channels_and_roles_without_xp_count_the_message_and_give_no_xp(deps):
    guild = chatty_server(deps)
    seed(
        deps,
        no_xp_channels={"style": "channel", "values": ["100"]},
        no_xp_roles={"style": "role", "values": ["201"]},
    )
    quiet = create_member(guild, id=771, name="Ana")
    muted = create_member(guild, id=772, name="Bia", roles=["Moderator"])
    heard = create_member(guild, id=773, name="Caio")

    await says(quiet, guild.get_channel(100))
    await says(muted, guild.get_channel(101))
    await says(heard, guild.get_channel(101))
    await keiko_writes()

    earned = {
        user: stored_xp(deps.mongo_client, GUILD_ID, user)
        for user in ("771", "772", "773")
    }
    assert [earned[user]["xp"] for user in ("771", "772")] == [0, 0]
    assert earned["773"]["xp"] >= 15
    assert all(document["messages"] == 1 for document in earned.values())


async def test_a_bot_never_earns_xp(deps):
    guild = chatty_server(deps)
    seed(deps)
    robot = create_member(guild, id=880, name="Robo", bot=True)

    await says(robot, guild.text_channels[0])
    await keiko_writes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "880") is None


@pytest.mark.parametrize(
    ("every", "reached", "announced"),
    [
        *(pytest.param("at_once", level, True, id=f"{level}") for level in ANNOUNCED),
        *(
            pytest.param("at_once", level, False, id=f"{level}")
            for level in (2, 4, 6, 11)
        ),
        pytest.param("daily", 5, False, id="once a day waits for the digest"),
    ],
)
async def test_a_level_up_is_recorded_once_and_only_a_milestone_is_announced(
    deps, analytics_events, every, reached, announced
):
    guild = chatty_server(deps)
    seed(deps, **announcing(every, channel="102" if every == "daily" else None))
    member = create_member(guild, id=771, name="Ana")
    on_the_edge(deps, member, reached - 1)

    await says(member, guild.get_channel(100))
    await keiko_writes()

    stored = stored_xp(deps.mongo_client, GUILD_ID, "771")
    template = ENABLED["levelup_message"]
    expected = filled_message(template, user="<@771>", level=reached)
    assert stored["level"] == reached
    assert reached_levels(analytics_events) == [("771", reached)]
    assert bodies(guild.get_channel(100)) == ([expected] if announced else [])
    assert bodies(guild.get_channel(102)) == []


@pytest.mark.parametrize(("where", "channel"), [("chat", 100), ("channel", 102)])
async def test_each_level_up_of_one_write_gets_its_own_card(deps, where, channel):
    """Two members who level up in the same write each get their card, with their
    own picture, in the channel the server announces in."""
    guild = chatty_server(deps)
    seed(deps, **announcing("at_once", where, "102" if where == "channel" else None))
    first = create_member(guild, id=771, name="Ana")
    second = create_member(guild, id=772, name="Bia")
    for member in (first, second):
        on_the_edge(deps, member, 0)
        await says(member, guild.get_channel(100))
    await keiko_writes()

    sent = guild.get_channel(channel).get_all_messages()
    assert [body.split()[1] for body in bodies(guild.get_channel(channel))] == [
        "<@771>",
        "<@772>",
    ]
    assert [len(message.attachments) for message in sent] == [1, 1]


async def test_a_milestone_that_gives_a_role_by_level_says_so_under_the_message(deps):
    """The card of a level up that gave a role by level tells the role right under
    the member's picture; a level up without one has no such line."""
    guild = chatty_server(deps)
    moderator, member_role = guild.get_role(201), guild.get_role(202)
    seed_rungs(deps, (1, "201"), (5, "202"), **announcing("at_once"))
    member = create_member(guild, id=771, name="Ana", roles=["Moderator"])
    on_the_edge(deps, member, 4)

    await says(member, guild.get_channel(100))
    await keiko_writes()

    template = ENABLED["levelup_message"]
    message = filled_message(template, user="<@771>", level=5)
    (sent,) = guild.get_channel(100).get_all_messages()
    assert member_role in member.roles and moderator not in member.roles
    assert card_parts(sent.view) == [
        "## " + copy_text("levels.ui.responses.level_up.title", "pt-br"),
        message,
        "picture",
        role_line("<@&202>"),
        "-# • " + copy_text("levels.ui.responses.level_up.footer", "pt-br"),
    ]


async def test_the_ring_of_a_level_up_takes_the_colour_of_the_role_it_gave(deps):
    """A level up that gave a coloured role by level rings the member in that role's
    colour; one that gave none rings them in Keiko's orange."""
    guild = chatty_server(deps)
    guild.get_role(202).colour = discord.Colour(0x00C853)
    seed_rungs(deps, (5, "202"), **announcing("at_once"))
    ana = create_member(guild, id=771, name="Ana")
    bia = create_member(guild, id=772, name="Bia")
    on_the_edge(deps, ana, 4)
    on_the_edge(deps, bia, 0)

    await says(ana, guild.get_channel(100))
    await says(bia, guild.get_channel(100))
    await keiko_writes()

    given, plain = (
        opened(message.attachments[0].fp.getvalue())
        for message in guild.get_channel(100).get_all_messages()
    )
    green, orange = (0, 200, 83), painting.rgb(int(colour("secondary"), 16))
    assert pixels(given, lambda color: color == green) > 5000
    assert pixels(plain, lambda color: color == orange) > 5000
    assert pixels(plain, lambda color: color == green) == 0


async def test_the_default_message_names_the_member_the_level_and_the_server(
    scenario_factory, deps
):
    """A server that kept Keiko's message reads the member's mention, the level and
    the server's name on the card, every variable filled."""
    guild = chatty_server(deps)
    scenario = await open_card(scenario_factory, "pt-br", guild=guild)
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    saved = scenario.get_persisted("guild", FORM, {"guild_id": GUILD_ID})
    member = create_member(guild, id=771, name="Ana")
    on_the_edge(deps, member, 0)

    await says(member, guild.get_channel(100))
    await keiko_writes()

    template = document_values(saved)["levelup_message"]
    filled = filled_message(template, user="<@771>", level=1, server=guild.name)
    assert bodies(guild.get_channel(100)) == [filled]


async def test_a_level_up_card_pings_nobody_and_keiko_reacts_to_it(deps):
    """The card mentions the member without pinging anyone, carries the member's
    picture, and Keiko reacts to it so the members congratulate them."""
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")
    on_the_edge(deps, member, 0)

    await says(member, guild.get_channel(100))
    await keiko_writes()

    (sent,) = guild.get_channel(100).get_all_messages()
    assert sent.allowed_mentions.to_dict() == discord.AllowedMentions.none().to_dict()
    assert [file.filename for file in sent.attachments] == [
        Commands.LEVELS_LEVEL_UP_FILENAME
    ]
    assert sent.reactions == [Emojis.LEVEL_UP]


async def test_without_add_reactions_the_card_still_goes_out_and_is_logged(
    deps, caplog
):
    """A channel where Keiko can't add reactions still gets the card, without the
    reaction, and the operators read why."""
    guild = chatty_server(deps)
    seed(deps)
    guild.get_channel(100).denied = {"add_reactions"}
    member = create_member(guild, id=771, name="Ana")
    on_the_edge(deps, member, 0)

    with caplog.at_level(logging.WARNING):
        await says(member, guild.get_channel(100))
        await keiko_writes()

    (sent,) = guild.get_channel(100).get_all_messages()
    assert sent.reactions == []
    assert len(bodies(guild.get_channel(100))) == 1
    assert any("no reaction" in record.getMessage() for record in caplog.records)


async def test_a_yes_to_the_question_gives_the_role_to_members_already_past_it(
    scenario_factory, deps
):
    guild = server_where_keiko_gives_every_role()
    veteran = create_member(guild, id=771, name="Veterana")
    newcomer = create_member(guild, id=772, name="Novata")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=2_000, level=6)
    seed_member_xp(deps.mongo_client, GUILD_ID, "772", xp=40, level=0)
    scenario = await open_optional(scenario_factory, "pt-br", guild=guild)
    await add_rung(scenario, 5, "Member")
    await scenario.click("done")
    await scenario.confirm()

    asked = rows_under_the_card(scenario.current_message.view)
    await scenario.click(give_now_button("pt-br"))
    await scenario.finish()

    member_role = guild.get_role(202)
    assert member_role in veteran.roles
    assert member_role not in newcomer.roles
    assert asked == [["Sim", "Depois"]]


async def test_answering_later_gives_the_role_to_nobody_already_past_it(
    scenario_factory, deps
):
    """Later, on the question a rung asks, saves the setup and gives the role only
    to whoever reaches the range from then on."""
    guild = server_where_keiko_gives_every_role()
    veteran = create_member(guild, id=771, name="Veterana")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=2_000, level=6)
    scenario = await open_optional(scenario_factory, "pt-br", guild=guild)
    await add_rung(scenario, 5, "Member")
    await scenario.click("done")
    await scenario.confirm()

    await scenario.click("Depois")
    await scenario.finish()

    assert guild.get_role(202) not in veteran.roles
    assert scenario.get_persisted("guild", FORM, {"guild_id": GUILD_ID})


async def test_a_member_who_leaves_loses_their_xp_and_what_keiko_held(deps):
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    await says(member, guild.text_channels[0])

    await Events(SimpleNamespace()).on_raw_member_remove(member_removed(member))
    await keiko_writes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771") is None


async def test_the_panels_reset_deletes_the_servers_xp_and_nobody_elses(
    scenario_factory, deps
):
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    seed_member_xp(deps.mongo_client, "333", "771", xp=900, level=4)
    await says(member, guild.text_channels[0])
    scenario = await scenario_factory(guild=guild).start_command(FORM)

    await resets_the_xp(scenario, reset_phrase("pt-br"))
    await keiko_writes()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771") is None
    assert stored_xp(deps.mongo_client, "333", "771")["xp"] == 900
    scenario.expect_message(
        title_contains=ml("levels.ui.responses.reset_done.title", "pt-br")
    )


async def test_the_reset_asks_for_its_words_and_anything_else_keeps_the_xp(
    scenario_factory, deps
):
    """The reset question is a red card with a red Reset server button; the words
    typed in its modal must be the ones it asks for, and anything else leaves the
    question as it was, its buttons still there, says nothing and deletes
    nothing."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=900, level=4)
    scenario = await scenario_factory(guild=guild).start_command(FORM)

    await asks_for_the_reset(scenario)
    (card,) = [
        item
        for item in scenario.current_message.view.children
        if isinstance(item, discord.ui.Container)
    ]
    red = scenario.component(reset_button("pt-br"))
    sent = len(scenario.live_messages)
    await resets_the_xp(scenario, "zerar", asked=True)

    assert card.accent_colour == discord.Colour(int(colour("danger"), 16))
    assert red.style is discord.ButtonStyle.red
    assert stored_xp(deps.mongo_client, GUILD_ID, "771")["xp"] == 900
    assert len(scenario.live_messages) == sent
    assert scenario.component(reset_button("pt-br")) is red
    await resets_the_xp(scenario, reset_phrase("pt-br"), asked=True)
    await keiko_writes()
    assert stored_xp(deps.mongo_client, GUILD_ID, "771") is None


async def test_the_digest_at_midnight_lists_who_reached_a_milestone_that_day(deps):
    guild = chatty_server(deps)
    seed(deps, **announcing("daily", channel="102"))
    member, other = pair(guild)
    on_the_edge(deps, member, 4)
    on_the_edge(deps, other, 5)
    seed_member_xp(
        deps.mongo_client,
        GUILD_ID,
        "773",
        xp=900,
        level=4,
        milestone=3,
        leveled_on=today() - timedelta(days=1),
    )
    for talker in (member, other):
        await says(talker, guild.get_channel(100))
    await keiko_writes()

    await the_day_ends()

    (digest,) = guild.get_channel(102).get_all_messages()
    mentioned = card_parts(digest.view)[2]
    assert "<@771>" in mentioned
    assert "<@772>" not in mentioned
    assert "<@773>" not in mentioned
    assert guild.get_channel(100).get_all_messages() == []


def leveled_today(deps, guild, count):
    """`count` members of the server (2000 on) who reached a milestone today, each
    one level below the one before, from level 100."""
    for index in range(count):
        user = 2000 + index
        create_member(guild, id=user, name=f"Membro {index}")
        level = 100 - index
        seed_member_xp(
            deps.mongo_client,
            GUILD_ID,
            str(user),
            xp=service.xp_for_level(level),
            level=level,
            milestone=level,
            leveled_on=today(),
        )


@pytest.mark.parametrize("count", [14, 60])
async def test_the_digest_mentions_up_to_fifty_the_highest_level_first(deps, count):
    """The digest card shows the picture of who leveled up and, under it, mentions
    them, the highest level first, fifty at most and then how many more, pinging
    nobody; See leaderboard sits under the card, outside it, with See all beside it
    only when the mentions leave members out."""
    guild = chatty_server(deps)
    seed(deps, **announcing("daily", channel="102"))
    leveled_today(deps, guild, count)

    await the_day_ends()

    (digest,) = guild.get_channel(102).get_all_messages()
    shown = min(count, Commands.LEVELS_DIGEST_MENTIONS)
    mentions = " ".join(f"<@{2000 + index}>" for index in range(shown))
    labels = [ml("levels.ui.buttons.see_ranking.label", "pt-br")]
    if count > shown:
        more = "levels.ui.texts.digest_more_people.other"
        mentions += " " + copy_text(more, "pt-br", count=count - shown)
        labels.append(ml("buttons.see_all.label", "pt-br"))
    caption = copy_text(
        "levels.ui.responses.digest.caption", "pt-br", mentions=mentions
    )
    assert card_parts(digest.view)[:3] == [
        "## " + copy_text("levels.ui.responses.digest.title", "pt-br"),
        "picture",
        caption,
    ]
    assert [file.filename for file in digest.attachments] == [
        Commands.LEVELS_DIGEST_FILENAME
    ]
    assert digest.allowed_mentions.to_dict() == discord.AllowedMentions.none().to_dict()
    assert rows_under_the_card(digest.view) == [labels]


async def test_see_all_lists_everyone_of_the_day_only_to_whoever_asks(
    scenario_factory, deps
):
    """See all, under a digest that left members out, answers whoever clicks it,
    privately, with everyone who leveled up that day, ten a page, the highest level
    first, even after Keiko restarted."""
    guild = chatty_server(deps)
    seed(deps, **announcing("daily", channel="102"))
    leveled_today(deps, guild, 60)
    await the_day_ends()
    (digest,) = guild.get_channel(102).get_all_messages()
    scenario = scenario_factory(guild=guild)

    await scenario.click_custom_id(row_custom_ids(digest.view)[1])

    shown = scenario.expect_message(ephemeral=True)["embed"]
    [field] = shown["fields"]
    assert field["value"].splitlines() == [
        copy_text(
            "levels.ui.records.leveled.lines.member",
            "pt-br",
            user=f"<@{2000 + index}>",
            level=100 - index,
        )
        for index in range(10)
    ]
    assert shown["footer"].endswith(" 1 / 6")


async def test_see_leaderboard_shows_whoever_clicks_the_ranking_privately(
    scenario_factory, deps
):
    """See leaderboard, under a digest, answers whoever clicks it, privately, with
    the ranking of all time and its podium."""
    guild = chatty_server(deps)
    seed(deps, **announcing("daily", channel="102"))
    leveled_today(deps, guild, 3)
    await the_day_ends()
    (digest,) = guild.get_channel(102).get_all_messages()
    scenario = scenario_factory(guild=guild)

    await scenario.click_custom_id(row_custom_ids(digest.view)[0])

    scenario.expect_message(ephemeral=True, files=[Commands.LEVELS_PODIUM_FILENAME])
    shown = card_texts(scenario.current_message.view)
    assert shown[0] == "## " + copy_text("levels.ui.responses.ranking.title", "pt-br")


def days(count, locale="pt-br"):
    """A number of days as the profile card writes a streak."""
    return copy_text("texts.time_units.days", locale, count=count)


def ranking_line(place, user, xp, counted=None, in_period=False):
    """One line of the ranking, as the pt-br copy writes it: the place, the level of
    the member's `xp`, and, `in_period` (a week or a month), the XP the ranking
    counts, `xp` itself unless `counted`."""
    level = max(level for level, total in {0: 0, **LEVEL_TOTALS}.items() if total <= xp)
    line = "member_in_period" if in_period else "member"
    return copy_text(
        f"levels.ui.responses.ranking.lines.{line}",
        "pt-br",
        position=place,
        user=f"<@{user}>",
        level=level,
        xp=number_label(xp if counted is None else counted, "pt-br"),
    )


def medals_line(*users):
    """The first three of the ranking by their medals, as the pt-br copy writes
    them."""
    lines = "levels.ui.responses.ranking.lines"
    medals = [
        copy_text(f"{lines}.{medal}", "pt-br", user=f"<@{user}>")
        for medal, user in zip(("gold", "silver", "bronze"), users)
    ]
    return copy_text(f"{lines}.podium_separator", "pt-br").join(medals)


def period_words(period):
    """The stretch of time the ranking of `period` counts today, as the pt-br copy
    writes it."""
    texts = "levels.ui.texts.periods"
    day = today()
    if period == "all":
        return copy_text(f"{texts}.all", "pt-br")

    if period == "month":
        month = ml(f"texts.months.{month_key(day.month)}", "pt-br")
        return copy_text(f"{texts}.month", "pt-br", month_name=month, year=day.year)

    first = day - timedelta(days=day.weekday())
    last = first + timedelta(days=6)
    first_month = ml(f"texts.months.{month_key(first.month)}", "pt-br")
    last_month = ml(f"texts.months.{month_key(last.month)}", "pt-br")
    return copy_text(
        f"{texts}.{'week' if first.month == last.month else 'week_across'}",
        "pt-br",
        day=first.day,
        month_name=first_month,
        month_lower=first_month.lower(),
        last_day=last.day,
        last_month_name=last_month,
        last_month_lower=last_month.lower(),
    )


UNRANKED = {"week": 3, "month": 4, "all": 5}
"""The override of the ranking's copy a reader outside it reads, for each period."""
EMPTY = {"week": 0, "month": 1, "all": 2}
"""The override of the ranking's copy an empty ranking reads, for each period."""


def ranking_header(period, ranked=True, **values):
    """The line under the ranking's title, as the reader of `period` reads it."""
    key = "description" if ranked else f"overrides.{UNRANKED[period]}.description"
    return copy_text(
        f"levels.ui.responses.ranking.{key}",
        "pt-br",
        period_label=period_words(period),
        **values,
    )


def ranking_page(scenario):
    """The ranking card on screen, top to bottom, its caption broken into lines."""
    parts = card_parts(scenario.current_message.view)
    return [*parts[:-2], parts[-2].splitlines(), parts[-1]]


def counted_since(day, locale="pt-br"):
    """The closing line of a profile or a ranking that counts from `day`, as the card
    draws it."""
    return "• " + copy_text(
        "levels.ui.texts.counting_since", locale, date=full_date_label(day, locale)
    )


SEEDED_DAY = date(2026, 11, 2)
"""The day the seeded settings count from (`ENABLED`)."""


async def test_a_profile_alone_is_the_members_own_answered_only_to_them(
    scenario_factory, deps
):
    """/perfil alone answers only the member who ran it: their card titled by their
    name with the picture, a note that names their own mention to show it to
    everyone, the day Keiko counts from, and Edit profile under it."""
    guild = chatty_server(deps)
    seed(deps)
    scenario = scenario_factory(guild=guild)

    await asks_profile(scenario, deps.bot)

    scenario.expect_message(
        kind="send",
        ephemeral=True,
        components_v2=True,
        files=[Commands.LEVELS_PROFILE_FILENAME],
    )
    shown = card_texts(scenario.current_message.view)
    assert shown[0] == "## " + copy_text(
        "levels.ui.responses.profile.title", "pt-br", member_name="Tester"
    )
    assert (
        copy_text(
            "levels.ui.responses.profile.overrides.0.info",
            "pt-br",
            profile_command="/"
            + ml("levels.command.slash.commands.profile.name", "pt-br"),
            user="<@555>",
        )
        in shown
    )
    assert shown[-1] == "-# " + counted_since(SEEDED_DAY)
    assert edit_profile_button(scenario.current_message) is not None


@pytest.mark.parametrize("whose", ["their own", "another member's"])
async def test_a_profile_naming_a_member_is_for_the_whole_channel_with_no_edit(
    scenario_factory, deps, whose
):
    """/perfil @membro, the reader's own name included, answers the whole channel
    with the card and the day Keiko counts from, and nothing to edit."""
    guild = chatty_server(deps)
    seed(deps)
    scenario = scenario_factory(guild=guild)
    named = (
        scenario.user
        if whose == "their own"
        else create_member(guild, id=772, name="Bia")
    )

    await asks_profile(scenario, deps.bot, named)

    scenario.expect_message(
        kind="send",
        ephemeral=False,
        components_v2=True,
        files=[Commands.LEVELS_PROFILE_FILENAME],
    )
    shown = card_texts(scenario.current_message.view)
    assert shown[0] == "## " + copy_text(
        "levels.ui.responses.profile.title", "pt-br", member_name=named.display_name
    )
    assert shown[1:] == ["-# " + counted_since(SEEDED_DAY)]
    assert edit_profile_button(scenario.current_message) is None


async def test_a_profile_draws_the_xp_keiko_still_holds_and_the_members_place(
    scenario_factory, deps, monkeypatch
):
    """What the member earned since Keiko last wrote is drawn already, the total in
    the bar and a streak that grew today alike, with their place, their top roles
    and their time in the server and on Discord."""
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(
        guild,
        id=771,
        name="Ana",
        roles=["Member", "Moderator"],
        joined_at=utc_now() - timedelta(days=800),
    )
    yesterday = (today() - timedelta(days=1)).isoformat()
    seed_member_xp(
        deps.mongo_client,
        GUILD_ID,
        "771",
        xp=1_200,
        level=5,
        messages=40,
        chat={"days": 4, "streak": 4, "best": 4, "last_day": yesterday},
    )
    seed_member_xp(deps.mongo_client, GUILD_ID, "772", xp=5_000)
    drawn = drawn_profiles(monkeypatch)
    scenario = scenario_factory(guild=guild, user=member)
    await says(member, guild.text_channels[0])

    await asks_profile(scenario, deps.bot)
    await keiko_writes()

    (card,) = drawn
    xp = stored_xp(deps.mongo_client, GUILD_ID, "771")["xp"]
    held = {tile.kind: tile for tile in card.tiles}
    assert card.progress == copy_text(
        "levels.ui.texts.profile.progress", "pt-br", xp_in_level=xp - LEVEL_TOTALS[5]
    )
    assert card.goal == copy_text(
        "levels.ui.texts.profile.goal",
        "pt-br",
        xp_for_next=number_label(LEVEL_TOTALS[6] - LEVEL_TOTALS[5], "pt-br"),
    )
    assert (card.rank, card.place) == ("#2", 2)
    assert [role.name for role in card.roles] == ["Moderator", "Member"]
    assert (held["messages"].value, held["chat_streak"].value) == ("41", days(5))
    years = copy_text("texts.time_units.years", "pt-br", count=2)
    assert held["in_server"].value == years


async def test_a_member_keiko_never_counted_gets_their_profile_at_zero(
    scenario_factory, deps, monkeypatch
):
    """No empty text: a member with no XP gets the same card and picture as anyone,
    every number at zero, the whole first level to go and no place yet."""
    guild = chatty_server(deps)
    seed(deps)
    drawn = drawn_profiles(monkeypatch)
    scenario = scenario_factory(guild=guild)

    await asks_profile(scenario, deps.bot)

    (card,) = drawn
    assert (card.level, card.rank) == ("0", "")
    assert card.progress == copy_text(
        "levels.ui.texts.profile.progress", "pt-br", xp_in_level="0"
    )
    assert card.goal == copy_text(
        "levels.ui.texts.profile.goal",
        "pt-br",
        xp_for_next=number_label(LEVEL_TOTALS[1], "pt-br"),
    )
    assert not any(tile.lit for tile in card.tiles[:4])


async def test_a_member_who_joined_recently_wears_the_new_member_badge(
    scenario_factory, deps, monkeypatch
):
    """A member who joined the server fewer than 20 days ago gets the new member
    badge beside their name, at zero XP or not; one who joined 20 days ago or
    earlier does not."""
    guild = chatty_server(deps)
    seed(deps)
    newest = Commands.LEVELS_NEW_MEMBER_DAYS - 1
    newcomer = create_member(
        guild, id=772, name="Bia", joined_at=utc_now() - timedelta(days=newest)
    )
    veteran = create_member(
        guild,
        id=773,
        name="Caio",
        joined_at=utc_now() - timedelta(days=Commands.LEVELS_NEW_MEMBER_DAYS),
    )
    seed_member_xp(deps.mongo_client, GUILD_ID, "772", xp=400, level=2)
    drawn = drawn_profiles(monkeypatch)
    scenario = scenario_factory(guild=guild)

    await asks_profile(scenario, deps.bot, newcomer)
    with scenario.later(ViewConstants.ACTION_COOLDOWN_SECONDS):
        await asks_profile(scenario, deps.bot, veteran)

    assert [card.badge for card in drawn] == [
        ml("levels.ui.texts.profile.new_member", "pt-br"),
        "",
    ]


@pytest.mark.parametrize("after_restart", [False, True], ids=["now", "after a restart"])
async def test_edit_profile_opens_with_what_the_member_chose_before(
    scenario_factory, deps, after_restart
):
    """Edit profile opens the modal with About me and a yes or no for the
    information and for the place in the ranking, each as the member left it, also
    after Keiko restarted."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(
        deps.mongo_client, GUILD_ID, "555", xp=400, about="Oi!", show_rank=False
    )
    scenario = scenario_factory(guild=guild)
    await asks_profile(scenario, deps.bot)
    if after_restart:
        scenario.restart()

    await clicks_edit_profile(scenario, after_restart=after_restart)

    about, info, rank = scenario.pending_modal_inputs()
    assert scenario.pending_modal_fields() == [
        ml(f"levels.ui.texts.profile_modal.{name}_label", "pt-br")
        for name in ("about", "info", "rank")
    ]
    assert about.default == "Oi!"
    assert [option.value for option in info.options if option.default] == ["yes"]
    assert [option.value for option in rank.options if option.default] == ["no"]


@pytest.mark.parametrize(
    "typed, info, rank",
    [
        pytest.param("  Adoro desenhar!  ", None, None, id="about written"),
        pytest.param("", None, None, id="about cleared"),
        pytest.param(None, False, None, id="information hidden"),
        pytest.param(None, None, False, id="place hidden"),
        pytest.param(None, False, False, id="both hidden"),
    ],
)
async def test_the_member_edits_their_profile_and_their_card_is_drawn_again(
    scenario_factory, deps, monkeypatch, typed, info, rank
):
    """What the member saves is kept for them in the server, their XP untouched, and
    their own card is drawn again in place with it: About me written or cleared, the
    six tiles gone with the information, the place gone with the ranking."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=400, level=2, about="Oi!")
    seed_member_xp(deps.mongo_client, GUILD_ID, "772", xp=900)
    drawn = drawn_profiles(monkeypatch)
    scenario = scenario_factory(guild=guild)
    await asks_profile(scenario, deps.bot)
    profile = scenario.current_message

    await clicks_edit_profile(scenario)
    await edits_profile(scenario, about=typed, info=info, rank=rank)

    stored = stored_xp(deps.mongo_client, GUILD_ID, "555")
    kept = "Oi!" if typed is None else (typed.strip() or None)
    before, after = drawn
    assert stored["xp"] == 400
    assert (stored.get("about"), stored["show_info"], stored["show_rank"]) == (
        kept,
        info is not False,
        rank is not False,
    )
    assert (before.about, after.about) == ("Oi!", kept or "")
    assert (after.tiles is None, after.rank) == (
        info is False,
        "" if rank is False else "#2",
    )
    scenario.expect_message(ephemeral=True, files=[Commands.LEVELS_PROFILE_FILENAME])
    assert scenario.current_message is profile
    shorter = opened(scenario.attachment(Commands.LEVELS_PROFILE_FILENAME)).height
    assert (shorter < 600) is (info is False)


async def test_an_about_me_past_its_limit_is_refused_privately_and_nothing_is_kept(
    scenario_factory, deps
):
    """Discord holds About me to 150 characters; a longer text that reaches Keiko
    anyway is refused privately and what the member had stays."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=400, level=2, about="Oi!")
    scenario = scenario_factory(guild=guild)
    await asks_profile(scenario, deps.bot)

    await clicks_edit_profile(scenario)
    about = scenario.pending_modal_inputs()[0]
    await edits_profile(
        scenario, about="x" * (Commands.LEVELS_ABOUT_MAX + 1), info=False
    )

    assert about.max_length == Commands.LEVELS_ABOUT_MAX
    stored = stored_xp(deps.mongo_client, GUILD_ID, "555")
    assert (stored["about"], stored.get("show_info")) == ("Oi!", None)
    scenario.expect_message(
        kind="send",
        ephemeral=True,
        title_contains=ml("levels.ui.errors.about_too_long.title", "pt-br"),
        description_contains=copy_text(
            "levels.ui.errors.about_too_long.message", "pt-br"
        ),
    )


async def test_the_profile_and_the_ranking_count_from_the_day_xp_was_set_up(
    scenario_factory, deps
):
    """Both close with the day the admin turned XP and Levels on, in the server's
    calendar and language."""
    guild = chatty_server(deps)
    scenario = await open_card(scenario_factory, "pt-br", guild=guild)
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()

    await asks_profile(scenario, deps.bot)
    profile = card_texts(scenario.current_message.view)[-1]
    with scenario.later(ViewConstants.ACTION_COOLDOWN_SECONDS):
        await asks_ranking(scenario, deps.bot)
    ranking = card_texts(scenario.current_message.view)[-1]

    assert profile == "-# " + counted_since(today())
    assert ranking == "-# " + counted_since(today())


async def test_after_a_reset_the_profile_and_the_ranking_count_from_that_day(
    scenario_factory, deps
):
    """The reset starts the count again: the day the profile and the ranking close
    with moves from the setup's day to the reset's."""
    guild = chatty_server(deps)
    seed(deps)
    for user, xp in (("771", 900), ("555", 400)):
        seed_member_xp(deps.mongo_client, GUILD_ID, user, xp=xp)
    reader = scenario_factory(guild=guild)
    await asks_ranking(reader, deps.bot)
    before = card_texts(reader.current_message.view)[-1]

    admin = await scenario_factory(guild=guild).start_command(FORM)
    await resets_the_xp(admin, reset_phrase("pt-br"))
    with reader.later(ViewConstants.ACTION_COOLDOWN_SECONDS):
        await asks_profile(reader, deps.bot)
    profile = card_texts(reader.current_message.view)[-1]

    assert before == "-# " + counted_since(SEEDED_DAY)
    assert profile == "-# " + counted_since(today())


@pytest.mark.parametrize(
    "asks", [asks_profile, asks_ranking], ids=["profile", "ranking"]
)
@pytest.mark.parametrize("saved", [None, seed_paused], ids=["never set up", "paused"])
async def test_while_xp_is_off_the_profile_and_the_ranking_apologize_privately(
    scenario_factory, deps, asks, saved
):
    guild = chatty_server(deps)
    if saved is not None:
        saved(deps)
    scenario = scenario_factory(guild=guild)

    await asks(scenario, deps.bot)

    scenario.expect_message(
        kind="send",
        ephemeral=True,
        title_contains=ml("levels.ui.errors.disabled.title", "pt-br"),
        description_contains=copy_text("levels.ui.errors.disabled.message", "pt-br"),
    )


@pytest.mark.parametrize(
    "asks", [asks_profile, asks_ranking], ids=["profile", "ranking"]
)
@pytest.mark.parametrize("server", ["pt-br", "en-us"])
async def test_the_profile_and_the_ranking_speak_the_servers_language(
    scenario_factory, deps, asks, server
):
    """Both answers are for the whole channel, so they speak the language the server
    saved, whatever the Discord of the member who asked."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=400, level=2)
    other = {"pt-br": "en-us", "en-us": "pt-br"}[server]
    scenario = scenario_factory(guild=guild, locale=other)
    recorded_server(deps.mongo_client, guild.id, language=server)

    await asks(scenario, deps.bot)

    title = card_texts(scenario.current_message.view)[0]
    if asks is asks_ranking:
        assert title == "## " + copy_text("levels.ui.responses.ranking.title", server)
        return

    assert title == "## " + copy_text(
        "levels.ui.responses.profile.title", server, member_name="Tester"
    )


async def test_a_bot_has_no_profile_and_the_member_is_told_privately(
    scenario_factory, deps
):
    guild = chatty_server(deps)
    seed(deps)
    scenario = scenario_factory(guild=guild)
    robot = create_member(guild, id=880, name="Robo", bot=True)

    await asks_profile(scenario, deps.bot, robot)

    scenario.expect_message(
        kind="send",
        ephemeral=True,
        title_contains=ml("levels.ui.errors.bot_profile.title", "pt-br"),
    )


async def test_asking_for_a_profile_again_too_soon_is_answered_privately(
    scenario_factory, deps
):
    """Painting a profile costs Keiko's time, so a member waits a few seconds
    between two profiles; the wait is told only to them."""
    guild = chatty_server(deps)
    seed(deps)
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=400, level=2)
    scenario = scenario_factory(guild=guild)

    await asks_profile(scenario, deps.bot)
    await asks_profile(scenario, deps.bot)
    cooling = scenario.expect_message(ephemeral=True)
    with scenario.later(ViewConstants.ACTION_COOLDOWN_SECONDS):
        await asks_profile(scenario, deps.bot)

    assert cooling["embed"]["title"] == ml("commands.responses.cooldown.title", "pt-br")
    scenario.expect_message(ephemeral=True, files=[Commands.LEVELS_PROFILE_FILENAME])


@pytest.mark.parametrize("period", ["all", "week", "month"])
async def test_the_ranking_shows_the_podium_then_ten_members_a_page(
    scenario_factory, deps, period
):
    """The first page draws the podium picture, the medals of the first three and
    the members from the fourth to the tenth; the second has no picture and lists
    the eleventh to the twentieth; both under the period picked and the reader's
    place, with the period to pick and the arrows under the card, outside it. A line
    of all time reads the level; of a week or a month, the XP gained in it first
    and the level after it."""
    guild = chatty_server(deps)
    seed(deps)
    key = period_on(period, today()).key if period != "all" else ""

    def earned(xp):
        return {period: period_xp(key, xp)} if key else {}

    for index in range(23):
        xp = 2_000 - 100 * index
        seed_member_xp(
            deps.mongo_client, GUILD_ID, str(1000 + index), xp=xp, **earned(xp)
        )
    seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=950, **earned(950))
    scenario = scenario_factory(guild=guild)

    await asks_ranking(scenario, deps.bot)
    if period != "all":
        await scenario.select_option(period)
    scenario.expect_message(ephemeral=False, files=[Commands.LEVELS_PODIUM_FILENAME])
    first = ranking_page(scenario)
    rows = rows_under_the_card(scenario.current_message.view)
    await scenario.click(copy_text("buttons.next_page.label", "pt-br"))
    scenario.expect_message(files=[])
    second = ranking_page(scenario)

    title = "## " + copy_text("levels.ui.responses.ranking.title", "pt-br")
    header = ranking_header(period, position=12)
    assert first[:3] == [title, header, "picture"]
    in_period = period != "all"
    assert first[3] == [
        medals_line(1000, 1001, 1002),
        *(
            ranking_line(
                place, 1000 + place - 1, 2_000 - 100 * (place - 1), in_period=in_period
            )
            for place in range(4, 11)
        ),
    ]
    assert second[:2] == [title, header]
    assert second[2][:2] == [
        ranking_line(11, 1010, 1_000, in_period=in_period),
        ranking_line(12, 555, 950, in_period=in_period),
    ]
    assert len(second[2]) == 10
    pages = copy_text(
        "texts.page_footer", "pt-br", page_number=2, page_count=3, closing=""
    )
    assert pages.strip() in second[3]
    turns = [
        copy_text(f"buttons.{name}.label", "pt-br")
        for name in ("previous_page", "next_page")
    ]
    assert rows == [["select"], turns]


@pytest.mark.parametrize("period", [None, "week", "month"])
async def test_an_empty_ranking_invites_the_channel_to_chat(
    scenario_factory, deps, period
):
    """Nobody has XP in the server, or nobody earned any in the week or the month
    under way: no podium, and an invitation to chat."""
    guild = chatty_server(deps)
    seed(deps)
    if period is not None:
        before = period_on(period, today() - timedelta(days=40)).key
        seed_member_xp(
            deps.mongo_client,
            GUILD_ID,
            "771",
            xp=300,
            **{period: period_xp(before, 300)},
        )
    scenario = scenario_factory(guild=guild)

    await asks_ranking(scenario, deps.bot, period)

    scenario.expect_message(kind="send", ephemeral=False, files=[])
    empty = f"levels.ui.responses.ranking.overrides.{EMPTY[period or 'all']}.caption"
    assert ranking_page(scenario)[2] == [copy_text(empty, "pt-br")]


@pytest.mark.parametrize("period", ["week", "month"])
async def test_the_ranking_of_the_week_or_the_month_lists_who_earned_xp_in_it(
    scenario_factory, deps, period
):
    """/ranking of the week or the month puts on its podium only the members who
    earned XP in the one under way in the server, by that XP, and the reader's
    place in it."""
    guild = chatty_server(deps)
    seed(deps)
    current = period_on(period, today()).key
    before = period_on(period, today() - timedelta(days=40)).key
    for user, xp, key, earned in (
        ("771", 1_200, current, 120),
        ("772", 1_284, current, 300),
        ("555", 900, current, 80),
        ("773", 1_600, before, 700),
    ):
        seed_member_xp(
            deps.mongo_client,
            GUILD_ID,
            user,
            xp=xp,
            **{period: period_xp(key, earned)},
        )
    scenario = scenario_factory(guild=guild)

    await asks_ranking(scenario, deps.bot, period)

    shown = ranking_page(scenario)
    assert shown[1] == ranking_header(period, position=3)
    assert shown[3] == [medals_line(772, 771, 555)]


@pytest.mark.parametrize("period", ["week", "month", "all"])
async def test_a_reader_outside_the_ranking_is_told_how_to_join_it(
    scenario_factory, deps, period
):
    """A reader with no XP, or none in the week or the month under way, reads how to
    get into the ranking they asked for, above the members already in it."""
    guild = chatty_server(deps)
    seed(deps)
    earned = {}
    if period != "all":
        earned = {period: period_xp(period_on(period, today()).key, 120)}
        seed_member_xp(deps.mongo_client, GUILD_ID, "555", xp=900)
    seed_member_xp(deps.mongo_client, GUILD_ID, "771", xp=300, **earned)
    scenario = scenario_factory(guild=guild)

    await asks_ranking(scenario, deps.bot, period)

    shown = ranking_page(scenario)
    assert shown[1] == ranking_header(period, ranked=False)
    assert shown[3] == [medals_line(771)]


async def test_what_members_gathered_is_written_when_keiko_stops(deps):
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")

    await says(member, guild.text_channels[0])
    await flush_queues()

    assert stored_xp(deps.mongo_client, GUILD_ID, "771")["messages"] == 1


@pytest.mark.parametrize(
    ("late", "day", "week", "month"),
    [
        pytest.param(
            datetime(2026, 11, 24, 2, 30, tzinfo=timezone.utc),
            "2026-11-23",
            "2026-W48",
            "2026-11",
            id="a Tuesday in UTC",
        ),
        pytest.param(
            datetime(2026, 6, 1, 1, 0, tzinfo=timezone.utc),
            "2026-05-31",
            "2026-W22",
            "2026-05",
            id="a new week and month in UTC",
        ),
    ],
)
async def test_a_day_a_week_and_a_month_are_the_servers_own_not_utcs(
    deps, late, day, week, month
):
    """A message sent late in the server's evening counts on the server's own day,
    and its XP in the server's own week and month."""
    guild = chatty_server(deps)
    seed(deps)
    member = create_member(guild, id=771, name="Ana")

    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(service, "utc_now", lambda: late)
        await says(member, guild.text_channels[0])
        await keiko_writes()

    stored = stored_xp(deps.mongo_client, GUILD_ID, "771")
    assert stored["chat"]["last_day"] == day
    assert (stored["week"]["key"], stored["month"]["key"]) == (week, month)
    assert stored["week"]["xp"] == stored["month"]["xp"] == stored["xp"] > 0


BOTH_MODES = pytest.mark.parametrize("mode", ["daily", "minute"])


@BOTH_MODES
async def test_a_member_alone_in_a_call_earns_nothing_until_someone_joins(
    deps, monkeypatch, mode
):
    """Alone, or with a bot only, a call gives no XP, no time and no day; from the
    moment someone joins, both count: the day and the 50 XP of the day at once, or 5
    XP a minute, and every second together."""
    guild = chatty_server(deps)
    seed(deps, voice_mode=mode)
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    robot = create_member(guild, id=880, name="Robo", bot=True)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(robot, lounge)
    clock.minutes_later(10)
    await checkpoint_passes()
    alone = in_calls(deps, "771")
    await joins(bia, lounge)
    clock.minutes_later(10)
    await checkpoint_passes()

    assert alone == (0, 0, 0)
    assert in_calls(deps, "771") == in_calls(deps, "772") == (50, 600, 1)
    assert stored_xp(deps.mongo_client, GUILD_ID, "880") is None


async def test_a_muted_or_deafened_member_earns_no_xp_and_their_time_still_counts(
    deps, monkeypatch
):
    """By the minute, muting or deafening oneself, or being muted or deafened by the
    server, stops the XP and never the time; the other member still earns."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(bia, lounge, self_mute=True)
    clock.minutes_later(5)
    await joins(bia, lounge)
    clock.minutes_later(5)
    await joins(ana, lounge, deaf=True)
    clock.minutes_later(5)
    await checkpoint_passes()

    assert in_calls(deps, "771") == (50, 900, 1)
    assert in_calls(deps, "772") == (50, 900, 1)


@BOTH_MODES
async def test_the_afk_call_never_counts(deps, monkeypatch, mode):
    guild = chatty_server(deps)
    seed(deps, voice_mode=mode)
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    afk = guild.get_channel(309)

    await joins(ana, afk)
    await joins(bia, afk)
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771") == in_calls(deps, "772") == (0, 0, 0)


@pytest.mark.parametrize(
    "goes_to", [None, 301], ids=["leaves", "moves to another call"]
)
async def test_a_member_who_goes_away_leaves_the_other_alone(
    deps, monkeypatch, goes_to
):
    """Whoever goes away is credited at once, and the one left behind stops earning
    from that moment, alone in the call."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(5)
    await joins(bia, guild.get_channel(goes_to) if goes_to else None)
    await keiko_writes()
    gone = in_calls(deps, "772")
    clock.minutes_later(5)
    await checkpoint_passes()

    assert gone == (25, 300, 1)
    assert in_calls(deps, "771") == in_calls(deps, "772") == (25, 300, 1)


async def test_an_open_call_is_credited_at_each_checkpoint_and_a_minute_begun_waits(
    deps, monkeypatch
):
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(7.5)
    await checkpoint_passes()
    first = in_calls(deps, "771")
    clock.minutes_later(2.5)
    await checkpoint_passes()

    assert first == (35, 450, 1)
    assert in_calls(deps, "771") == (50, 600, 1)


async def test_a_call_gives_the_xp_of_the_day_once_a_day(deps, monkeypatch):
    guild = chatty_server(deps)
    seed(deps, voice_mode="daily")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    for _ in range(2):
        await joins(ana, lounge)
        await joins(bia, lounge)
        await leaves(bia)
        await leaves(ana)
    await keiko_writes()
    today = in_calls(deps, "771")
    clock.minutes_later(24 * 60)
    await joins(ana, lounge)
    await joins(bia, lounge)
    await checkpoint_passes()

    assert today == (50, 0, 1)
    assert in_calls(deps, "771")[::2] == (100, 2)


@BOTH_MODES
async def test_calls_and_roles_without_xp_count_the_time_and_the_day_only(
    deps, monkeypatch, mode
):
    guild = chatty_server(deps)
    seed(
        deps,
        voice_mode=mode,
        no_xp_channels={"style": "channel", "values": ["301"]},
        no_xp_roles={"style": "role", "values": ["201"]},
    )
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    caio = create_member(guild, id=773, name="Caio")
    duda = create_member(guild, id=774, name="Duda", roles=["Moderator"])

    for member, channel in ((ana, 301), (bia, 301), (caio, 300), (duda, 300)):
        await joins(member, guild.get_channel(channel))
    clock.minutes_later(10)
    await checkpoint_passes()

    for user in ("771", "772", "774"):
        assert in_calls(deps, user) == (0, 600, 1)
    assert in_calls(deps, "773") == (50, 600, 1)


@BOTH_MODES
async def test_a_server_that_favours_calls_gives_them_one_and_a_half_times_the_xp(
    deps, monkeypatch, mode
):
    guild = chatty_server(deps)
    seed(deps, voice_mode=mode, weight="voice")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771")[0] == in_calls(deps, "772")[0] == 75


async def test_after_a_restart_keiko_follows_who_was_already_in_a_call(
    deps, monkeypatch
):
    """The voice states the server arrives with tell who is in a call: a member
    Discord's cache does not hold is looked up and counts as the person they are,
    a bot does not, so a member with only a bot beside them stays alone."""
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana = create_member(guild, id=771, name="Ana")
    bia = create_member(guild, id=772, name="Bia", cached=False)
    caio = create_member(guild, id=773, name="Caio")
    robot = create_member(guild, id=880, name="Robo", bot=True)
    lounge, games = guild.get_channel(300), guild.get_channel(301)
    for member, channel in (
        (ana, lounge),
        (bia, lounge),
        (caio, games),
        (robot, games),
    ):
        voice_change(member, channel)

    await keiko_restarts()
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771") == in_calls(deps, "772") == (50, 600, 1)
    assert in_calls(deps, "773") == (0, 0, 0)


async def test_a_restart_never_gives_the_xp_of_the_day_twice(deps, monkeypatch):
    guild = chatty_server(deps)
    seed(deps, voice_mode="daily")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)
    await joins(ana, lounge)
    await joins(bia, lounge)
    await keiko_stops()

    await keiko_restarts()
    clock.minutes_later(10)
    await checkpoint_passes()

    assert in_calls(deps, "771") == (50, 600, 1)


async def test_the_time_in_a_call_is_written_when_keiko_stops(deps, monkeypatch):
    guild = chatty_server(deps)
    seed(deps, voice_mode="minute")
    clock = CallClock(monkeypatch, NOON)
    ana, bia = pair(guild)
    lounge = guild.get_channel(300)

    await joins(ana, lounge)
    await joins(bia, lounge)
    clock.minutes_later(3)
    await keiko_stops()

    assert in_calls(deps, "771") == in_calls(deps, "772") == (15, 180, 1)


async def test_the_calls_can_be_kept_without_xp_too(scenario_factory):
    scenario = await open_optional(scenario_factory, "pt-br")

    await scenario.click("customize:no_xp_screen")
    offered = scenario.component("no_xp_channels").channel_types

    assert discord.ChannelType.voice in offered
    assert discord.ChannelType.text in offered
    await scenario.finish()


def nothing_written(deps, analytics_events):
    """No member's XP, level or day stored, and nothing counted as delivered."""
    assert deps.mongo_client.guild.levels.count_documents({}) == 0
    assert not [
        event for event in analytics_events if event["type"].startswith("value")
    ]


async def test_the_operators_level_up_preview_posts_the_real_card_and_writes_nothing(
    scenario_factory, deps, analytics_events
):
    """/admin debug test-level-up posts the level up card of a server that never set
    XP up, with Keiko's own message in the server's language, the line of the role
    it names without giving it, the picture and the reaction, pinging nobody, and
    tells the operator privately; no XP, level or role is written."""
    guild = chatty_server(deps)
    member = create_member(guild, id=771, name="Ana")
    member_role = guild.get_role(202)
    scenario = scenario_factory(guild=guild)

    await scenario.run_command(
        Debug.test_level_up, Debug(deps.bot), member, 12, member_role, None
    )

    (sent,) = guild.get_channel(100).get_all_messages()
    template = card_default("levels", "levelup_message", "pt-br")
    body = filled_message(template, user="<@771>", level=12, server=guild.name)
    assert card_parts(sent.view) == [
        "## " + copy_text("levels.ui.responses.level_up.title", "pt-br"),
        body,
        "picture",
        role_line("<@&202>"),
        "-# • " + copy_text("levels.ui.responses.level_up.footer", "pt-br"),
    ]
    assert sent.reactions == [Emojis.LEVEL_UP]
    assert sent.allowed_mentions.to_dict() == discord.AllowedMentions.none().to_dict()
    assert member_role not in member.roles
    scenario.expect_message(ephemeral=True, content_contains=":white_check_mark:")
    nothing_written(deps, analytics_events)


async def test_the_operators_digest_preview_posts_the_real_card_and_writes_nothing(
    scenario_factory, deps, analytics_events
):
    """/admin debug test-digest posts the digest card of yesterday as if sixty
    members of the server leveled up, humans first and cycling: the group photo,
    fifty mentions and how many more, See leaderboard and See all, pinging nobody;
    nothing is written."""
    guild = chatty_server(deps)
    pair(guild)
    scenario = scenario_factory(guild=guild)

    await scenario.run_command(Debug.test_digest, Debug(deps.bot), 60, None)

    (digest,) = guild.get_channel(100).get_all_messages()
    humans = sorted(guild.members, key=lambda member: bool(member.bot))
    shown = Commands.LEVELS_DIGEST_MENTIONS
    mentions = " ".join(
        f"<@{humans[index % len(humans)].id}>" for index in range(shown)
    )
    mentions += " " + copy_text(
        "levels.ui.texts.digest_more_people.other", "pt-br", count=60 - shown
    )
    assert card_parts(digest.view)[1:3] == [
        "picture",
        copy_text("levels.ui.responses.digest.caption", "pt-br", mentions=mentions),
    ]
    assert rows_under_the_card(digest.view) == [
        [
            ml("levels.ui.buttons.see_ranking.label", "pt-br"),
            ml("buttons.see_all.label", "pt-br"),
        ]
    ]
    assert digest.allowed_mentions.to_dict() == discord.AllowedMentions.none().to_dict()
    nothing_written(deps, analytics_events)


@pytest.mark.parametrize("period", ["week", "month", "all"])
async def test_the_operators_podium_preview_posts_the_rankings_first_page(
    scenario_factory, deps, analytics_events, period
):
    """/admin debug test-podium posts in the channel the ranking's first page with
    its podium picture and its period, the period to pick and the arrows shown but
    off; nothing is read from or written to anyone's XP."""
    guild = chatty_server(deps)
    pair(guild)
    scenario = scenario_factory(guild=guild)
    picked = app_commands.Choice(name=period, value=period)

    await scenario.run_command(Debug.test_podium, Debug(deps.bot), picked, 10)

    (page,) = guild.get_channel(100).get_all_messages()
    parts = card_parts(page.view)
    assert parts[0] == "## " + copy_text("levels.ui.responses.ranking.title", "pt-br")
    assert period_words(period) in parts[1] and parts[2] == "picture"
    assert [file.filename for file in page.attachments] == [
        Commands.LEVELS_PODIUM_FILENAME
    ]
    controls = [
        item
        for row in page.view.children
        if isinstance(row, discord.ui.ActionRow)
        for item in row.children
    ]
    assert controls and all(item.disabled for item in controls)
    nothing_written(deps, analytics_events)
