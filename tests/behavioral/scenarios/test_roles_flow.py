"""Behavioral scenarios: /moderações cargos automáticos (cargos padrão until PR10), a
card since beta.2, with its roles by time since PR10.

Guaranteed: after Confirmar, outside the setup's steps, the setup's own message
asks, with what it counts and the chosen roles, whether to give them to who is
already in the server; its Sim gives them to the members already there, its Depois
leaves them for whoever joins. A setup with a rung due asks that next on the same
message, about the members already past it, and turns that message into the
activation once both are answered (step 52 round 4). The member roles are the one
setting a setup needs; the bot roles and the time roles are optional.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
import pytest

from app.commands.roles import service
from app.core.calendar import span_label
from app.core.dates import elapsed_label, full_date_label
from app.core.jobs import hand_due_schedules
from app.core.utils import ml
from app.data import data
from tests.behavioral.flows import roles
from tests.behavioral.flows.common import (
    GUILD_ID,
    delete_feature,
    panel_after_the_setup,
    seed_document,
    told_listed_again,
)
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators import moderations
from tests.helpers.components import button_labels, card_texts
from tests.mocks.discord import create_guild, create_member

pytestmark = pytest.mark.behavioral

QUESTION = "default_roles.ui.responses.give_now"
NOW = datetime(2026, 4, 10, 15, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Keiko's roles read the moment the members of these tests are built from:
    Apr 10 2026, noon in the server's zone."""
    monkeypatch.setattr(service, "utc_now", lambda: NOW)


async def _asked(scenario_factory, guild):
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await scenario.click("done")
    return scenario


def _member_role(guild):
    return next(role for role in guild.roles if role.name == "Member")


def _footer_of(message):
    *_texts, footer = card_texts(message.view)
    return footer


async def test_after_confirmar_the_setup_asks_whether_to_give_the_roles_now(
    scenario_factory,
):
    """P10 (step 52): the question that was a step of the setup comes after
    Confirmar, on the setup's own message and outside the steps, with what it counts
    and the chosen roles, closed by the standard report line, never a step's counter;
    since round 2 it reads release/v1's text and asks Sim (blue) or Depois (grey),
    and its Sim gives the roles to the members already in the server."""
    guild = create_guild()
    friend = create_member(guild, id=777, name="Amiga")
    create_member(guild, id=888, name="Robo", bot=True)
    scenario = await _asked(scenario_factory, guild)
    scenario.expect_step("confirm")

    await scenario.confirm()

    question = scenario.current_message
    asked = "\n".join(card_texts(question.view))
    assert copy_text(f"{QUESTION}.title", "pt-br") in asked
    assert f"<@&{_member_role(guild).id}>" in asked
    footer = _footer_of(question)
    assert footer == f"-# {copy_text('vocabulary.fallbacks.footer', 'pt-br')}"
    assert "Passo" not in footer
    *_card, row = question.view.children
    assert [(button.label, button.style) for button in row.children] == [
        (copy_text(f"{QUESTION}.answers.now", "pt-br"), discord.ButtonStyle.primary),
        (
            copy_text(f"{QUESTION}.answers.later", "pt-br"),
            discord.ButtonStyle.secondary,
        ),
    ]
    assert _member_role(guild) not in friend.roles, "nothing is given before the yes"
    await scenario.confirm()
    await scenario.finish()

    assert _member_role(guild) in friend.roles, "the member already there got the role"


async def test_the_question_leaves_out_the_bots_when_they_get_no_role(scenario_factory):
    """Broke as: a setup that gave the bots no role asked "Dar os cargos para quem
    já está no servidor hoje?" with an empty bots block under the members' one
    ("Quantidade: 1", "Cargos a serem atribuídos: Em branco"). Shared behaviour:
    the `give_now` question and the Sincronizar confirmation, both filled by the
    roles' counts (`_roles_of` in `app/commands/roles/service.py`). Consumer that
    exposed it: default_roles (step 52 round 3 critic, N10). Guaranteed: while the
    bots get no role, the question tells only what the members get."""
    guild = create_guild()
    create_member(guild, id=777, name="Amiga")
    create_member(guild, id=888, name="Robo", bot=True)
    scenario = await _asked(scenario_factory, guild)
    await scenario.confirm()

    _title, body, *_rest = card_texts(scenario.current_message.view)
    members = f"<@&{_member_role(guild).id}>"
    members_only = copy_text(
        f"{QUESTION}.overrides.0.description",
        "pt-br",
        members=members,
        members_count=str(sum(not member.bot for member in guild.members)),
    )
    assert body == members_only, body
    await scenario.finish()


def _stored(scenario, guild):
    return scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})


async def test_a_setup_whose_question_is_turned_down_gives_the_roles_only_to_whoever_joins(
    scenario_factory,
):
    guild = create_guild()
    friend = create_member(guild, id=777, name="Amiga")
    scenario = await _asked(scenario_factory, guild)

    await scenario.confirm()
    await scenario.cancel()
    await scenario.finish()

    assert _member_role(guild) not in friend.roles
    assert _stored(scenario, guild)["enabled"] is True


LADDER_QUESTION = "default_roles.ui.responses.ladder_confirm"


def _past_and_new(guild):
    """A member in the server for ten days and one for two."""
    past = create_member(
        guild, id=771, name="Veterana", joined_at=NOW - timedelta(days=10)
    )
    new = create_member(guild, id=772, name="Novata", joined_at=NOW - timedelta(days=2))
    return past, new


async def _set_up_with_a_rung(scenario_factory, guild):
    """A setup with a time role of seven days confirmed, its join roles question
    answered Depois: the time roles question on screen."""
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Member")
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.cancel()
    return scenario


def _asked_how_many(scenario):
    """The text of the time roles question on screen, a card under its title."""
    title, body, *_rest = card_texts(scenario.current_message.view)
    assert title == f"## {copy_text(f'{LADDER_QUESTION}.title', 'pt-br')}"
    return body


def _answers(question):
    """The yes and the later a question's card reads below it."""
    return [
        copy_text(f"{question}.answers.now", "pt-br"),
        copy_text(f"{question}.answers.later", "pt-br"),
    ]


def _told(scenario, title):
    """Every line of the newest card the bot drew under `title`."""
    for drawn in reversed(scenario.drawn):
        lines = []
        stack = list(drawn.components)
        while stack:
            component = stack.pop(0)
            if component.get("type") == discord.ComponentType.text_display.value:
                lines.append(component["content"])
            stack = list(component.get("components", [])) + stack
        if f"### {title}" in lines or f"## {title}" in lines:
            return "\n".join(lines)

    raise AssertionError(f"no card titled {title!r}")


def _rule(days):
    """A time role's time of `days` days, in the reader's words."""
    return span_label(days, "days", lambda key: ml(key, "pt-br"))


def _buttons_below_the_card(message):
    """The labels of the buttons in the row under a question's card."""
    card, row = message.view.children
    assert isinstance(card, discord.ui.Container)
    assert isinstance(row, discord.ui.ActionRow)
    return [button.label for button in row.children]


SERVER_ZONE = ZoneInfo(moderations.SERVER_SETTINGS["timezone"])


def _member_line(member):
    """A member's line under a role: the mention, the day they joined and their time
    in the server, both in the server's time zone."""
    joined = member.joined_at.astimezone(SERVER_ZONE).date()
    today = NOW.astimezone(SERVER_ZONE).date()
    return copy_text(
        "default_roles.ui.texts.ladder_member",
        "pt-br",
        user=f"<@{member.id}>",
        date=full_date_label(joined, "pt-br"),
        time_in_server=elapsed_label(joined, today, "pt-br"),
    )


def _asked_about(role, days, *members, shown=None):
    """The question as it reads with one block: the role's mention, the time of
    `days` it needs and how many get it, over a line per member, the first `shown`
    and how many more."""
    return _asked_about_each([(role, days, members)], shown)


def _asked_about_each(groups, shown=None):
    """The question as it reads with one block per role of `groups`, in their order."""
    blocks = []
    for role, days, members in groups:
        limit = len(members) if shown is None else shown
        lines = [_member_line(member) for member in members[:limit]]
        if len(members) > limit:
            hidden = len(members) - limit
            lines.append(copy_text("texts.and_more", "pt-br", count=hidden))
        blocks.append(
            copy_text(
                "default_roles.ui.texts.ladder_group",
                "pt-br",
                role=role.id,
                rung_rule=_rule(days),
                count=len(members),
                climbers="\n".join(lines),
            )
        )
    groups_text = "\n\n".join(blocks)
    return copy_text(f"{LADDER_QUESTION}.description", "pt-br", groups=groups_text)


async def test_a_setup_with_a_rung_asks_before_giving_it_to_who_is_already_past_it(
    scenario_factory,
):
    """D10-06: the first time, Keiko counts the members already past a rung and
    gives them its role only on yes; whoever has not reached one is left alone."""
    guild = roles.server_where_keiko_gives_every_role()
    past, new = _past_and_new(guild)
    scenario = await _set_up_with_a_rung(scenario_factory, guild)

    assert _asked_how_many(scenario).startswith(
        _asked_about(_member_role(guild), 7, past)
    )
    await scenario.confirm()
    await scenario.finish()

    assert _member_role(guild) in past.roles
    assert _member_role(guild) not in new.roles


def _role(guild, name):
    return next(role for role in guild.roles if role.name == name)


async def test_a_setup_asks_its_questions_on_its_own_message_then_turns_on_there(
    scenario_factory,
):
    """Step 52 round 4 (B5): one save leaves two questions, and the setup's own
    message asks them one after the other, edited in place, each with Sim (blue)
    and Depois (grey): the join roles first, then the roles by time, each time role
    with its rule; after the last answer that same message reads the activation, and
    only then are the roles of every yes given, its sentence ending, once they are,
    with what each yes did, each said once ("Os cargos foram sincronizados também!",
    then what the roles by time say) and no count of what was given (step 52 round
    5, v33); no panel and no other message follows."""
    guild = roles.server_where_keiko_gives_every_role()
    friend, _new = _past_and_new(guild)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Moderator")
    await roles.finish_card(scenario)
    setup = scenario.current_message

    await scenario.confirm()
    assert scenario.current_message is setup
    assert _told(scenario, copy_text(f"{QUESTION}.title", "pt-br"))
    *_card, row = setup.view.children
    assert [(button.label, button.style) for button in row.children] == [
        (_answers(QUESTION)[0], discord.ButtonStyle.primary),
        (_answers(QUESTION)[1], discord.ButtonStyle.secondary),
    ]
    assert "Passo" not in _footer_of(setup), "no step's counter after the save"

    await scenario.confirm()
    assert scenario.current_message is setup
    moderator = _role(guild, "Moderator")
    assert _asked_how_many(scenario).startswith(_asked_about(moderator, 7, friend))
    assert _buttons_below_the_card(setup) == _answers(LADDER_QUESTION)
    assert _member_role(guild) not in friend.roles, "nothing is given before the end"

    await scenario.confirm()
    await scenario.finish()
    title = copy_text("commands.responses.enabled.title", "pt-br")
    shown = card_texts(setup.view)
    assert shown[0] == f"### {title}"
    synced = copy_text("default_roles.ui.texts.done.synced", "pt-br")
    climbed = copy_text("default_roles.ui.texts.done.climbed", "pt-br")
    assert shown[1].split("\n")[0].endswith(f"! {synced} {climbed} 🚀")
    assert shown[1].count(synced) == shown[1].count(climbed) == 1, "each said once"
    assert len(shown) == 3, "no line per job"
    assert scenario.live_messages == [setup], "one message from the summary to the end"
    assert [_member_role(guild), moderator] == [
        role for role in (_member_role(guild), moderator) if role in friend.roles
    ]


async def test_sync_answers_on_its_own_question(scenario_factory, deps):
    """Step 52 round 4 (B6): the panel's Sincronizar asks on a message of its own;
    Cancelar takes that message away, and Confirmar turns it into the sync, saying
    it is giving the roles and then how many, with no other message."""
    guild = roles.server_where_keiko_gives_every_role()
    friend = create_member(guild, id=777, name="Amiga")
    roles.seed(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    panel = scenario.current_message
    sync = ml("default_roles.ui.buttons.sync.label", "pt-br")

    await scenario.click(sync, on_message=panel)
    question = scenario.current_message
    await scenario.cancel()

    assert question.deleted
    assert scenario.live_messages == [panel]
    await scenario.click(sync, on_message=panel)
    question = scenario.current_message
    await scenario.confirm()
    await scenario.finish()

    assert scenario.live_messages == [panel, question]
    synced = ml("default_roles.ui.responses.synced.title", "pt-br")
    assert card_texts(question.view)[0] == f"### {synced}"
    assert _told(scenario, ml("default_roles.ui.responses.syncing.title", "pt-br"))
    assert _member_role(guild) in friend.roles


async def test_a_rung_question_answered_no_gives_nothing_now_or_on_the_next_pass(
    scenario_factory, deps
):
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    past, _new = _past_and_new(guild)
    scenario = await _set_up_with_a_rung(scenario_factory, guild)

    await scenario.cancel()
    due = roles.daily_pass(scenario, guild)["due_at"]
    await hand_due_schedules(due)

    assert _member_role(guild) not in past.roles
    await scenario.finish()


async def test_the_first_rung_added_on_the_panel_asks_the_same_question(
    scenario_factory, deps
):
    guild = roles.server_where_keiko_gives_every_role()
    past, _new = _past_and_new(guild)
    roles.seed(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await roles.add_rung(scenario, 7, "Moderator", where="panel")

    moderator = next(role for role in guild.roles if role.name == "Moderator")
    assert _asked_how_many(scenario).startswith(_asked_about(moderator, 7, past))
    await scenario.confirm()
    await scenario.finish()
    assert moderator in past.roles


def _member_roles_needed(locale="pt-br"):
    label = copy_text("vocabulary.texts.roles_for_members", locale)
    return copy_text("errors.required_fields.message", locale, fields=f"**{label}**")


@pytest.mark.parametrize("chosen", ["nothing", "a rung", "bot roles"])
async def test_the_setup_asks_for_the_member_roles_whatever_else_is_chosen(
    scenario_factory, chosen
):
    """The member roles are the one setting a setup needs, the bot roles and the
    time roles are optional: without the member roles Next names them and the card
    stays, and once they are picked, whatever else the card holds, the setup
    saves."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await scenario.click("done")

    scenario.expect_error(_member_roles_needed())
    scenario.expect_step("default_roles_config")
    await roles.choose_member_roles(scenario)
    if chosen == "a rung":
        await roles.add_rung(scenario, 30, "Moderator")
    if chosen == "bot roles":
        await scenario.select_option("Moderator", target="default_roles_bot")
    await roles.finish_card(scenario)
    await scenario.confirm()

    assert _stored(scenario, guild)["enabled"] is True
    await scenario.finish()


@pytest.mark.parametrize(
    "seed",
    [roles.seed_bot_roles_only, roles.seed_ladder_only],
    ids=["bot roles", "time roles"],
)
async def test_a_setup_saved_without_member_roles_asks_for_them_on_an_edit(
    scenario_factory, deps, seed
):
    """A setup saved before the member roles were required, with only bot roles or
    only time roles, still opens its panel; an Edit of the bot roles draws the card
    with the member roles, names them and saves nothing until they are picked, and
    the pick saves both."""
    guild = roles.server_where_keiko_gives_every_role()
    seed(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    before = _stored(scenario, guild)

    await scenario.click("section:default_roles_config/default_roles_bot")
    await scenario.select_option("Moderator", target="default_roles_bot")

    scenario.expect_error(_member_roles_needed())
    assert _stored(scenario, guild) == before
    await scenario.select_option("Member", target="default_roles")
    saved = _stored(scenario, guild)
    assert saved["default_roles"]["values"] == str(_member_role(guild).id)
    assert saved["default_roles_bot"]["values"] == str(_role(guild, "Moderator").id)
    await scenario.finish()


def _stored_times(scenario, guild):
    stored = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
    return [item["time"]["value"] for item in stored["role_ladder"]["values"]]


async def test_the_last_time_role_comes_off_a_setup_that_has_nothing_else(
    scenario_factory, deps
):
    """The time roles are optional: the only one of a setup saved with nothing else
    comes off like any other item, where the old one-of-three rule refused it."""
    guild = roles.server_where_keiko_gives_every_role()
    roles.seed_ladder_only(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("edit:group:ladder")
    await scenario.click("remove_this:role_ladder$0")
    await scenario.click("remove_items")

    assert _stored_times(scenario, guild) == []
    await scenario.finish()


async def test_the_daily_pass_is_kept_only_while_the_ladder_runs(
    scenario_factory, deps
):
    """Unpausing arms the pass for the next midnight; pausing and deleting drop it."""
    guild = roles.server_where_keiko_gives_every_role()
    roles.seed_ladder_only(deps, enabled=False)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("unpause")
    armed = roles.daily_pass(scenario, guild)
    await scenario.click("pause")
    paused = roles.daily_pass(scenario, guild)
    await scenario.click("unpause")
    await delete_feature(scenario)

    assert armed is not None and paused is None
    assert roles.daily_pass(scenario, guild) is None
    await scenario.finish()


async def test_an_edit_of_the_join_roles_keeps_the_rungs(scenario_factory, deps):
    guild = roles.server_where_keiko_gives_every_role()
    roles.seed_ladder_only(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("section:default_roles_config/default_roles")
    await scenario.select_option(["Member"], target="default_roles")

    stored = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
    assert stored["role_ladder"] == roles.LADDER_ONLY["role_ladder"]
    await scenario.finish()


@pytest.mark.parametrize("answer", ["yes", "no"])
async def test_a_rung_added_later_asks_about_who_is_already_past_it(
    scenario_factory, deps, answer
):
    """Each rung asks on its own: a 365 days rung added on Apr 10 to a ladder whose 30
    days rung was answered no on Jan 1 counts both members already past a year, Ana
    (365 days on Mar 6) and Bruno (in November), and treats them alike.

    Broke as: one start, written when the first rung asked, stood for every rung, so a
    rung added later asked nothing and the next pass gave its role to whoever reached
    it after that first start (Ana) and never to whoever reached it before (Bruno).
    Shared behaviour: the question a save leaves (`FollowUp`), now about one item of
    a list. Consumer that exposed it: auto roles' roles by time. Guaranteed: a rung
    added on the panel asks with the members already past it; yes gives it to all of
    them now, no to none of them, now or on a later pass.
    """
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    await moderations.default_roles(
        deps.mongo_client,
        GUILD_ID,
        user_roles=[],
        rungs=[(30, "202")],
        ladder_since=NOW - timedelta(days=99),
    )
    ana = create_member(guild, id=781, name="Ana", joined_at=NOW - timedelta(days=400))
    bruno = create_member(
        guild, id=782, name="Bruno", joined_at=NOW - timedelta(days=515)
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await roles.add_rung(scenario, 365, "Moderator", where="panel")

    asked = _asked_about(_role(guild, "Moderator"), 365, ana, bruno)
    assert _asked_how_many(scenario).startswith(asked)
    if answer == "yes":
        await scenario.confirm()
    else:
        await scenario.cancel()
        await hand_due_schedules(roles.daily_pass(scenario, guild)["due_at"])
    await scenario.finish()

    moderator = _role(guild, "Moderator")
    given = [moderator in member.roles for member in (ana, bruno)]
    assert given == ([True, True] if answer == "yes" else [False, False])


async def test_a_save_just_after_midnight_keeps_the_pass_of_the_day(
    scenario_factory, deps
):
    """Broke as: every save moved the daily pass to the next midnight, so a save in the
    seconds between midnight and the loop's next tick put off that day's pass to the
    day after. Shared behaviour: none, auto roles' own schedule. Consumer that exposed
    it: auto roles' panel. Guaranteed: a save keeps a pass already due, and the loop
    runs it on its next tick.
    """
    guild = roles.server_where_keiko_gives_every_role()
    roles.seed_ladder_only(deps)
    due = NOW - timedelta(seconds=10)
    await data().keiko_schedules.upsert_schedule(
        f"role_ladder:{guild.id}", "role_ladder", None, due_at=due
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("section:default_roles_config/default_roles")
    await scenario.select_option(["Member"], target="default_roles")

    kept = roles.daily_pass(scenario, guild)["due_at"]
    kept = kept if kept.tzinfo else kept.replace(tzinfo=timezone.utc)
    assert abs(kept - due) < timedelta(seconds=1)
    await scenario.finish()


@pytest.mark.parametrize("trouble", ["write_fails", "paused"])
async def test_the_yes_says_it_is_giving_and_then_how_it_went(
    scenario_factory, deps, trouble
):
    """Broke as: the yes gave every role inside the click, with no word until it ended,
    a failed write of the rung's start left "Dando os cargos..." on screen for good,
    and a feature paused before the yes answered the Sync's error. Shared behaviour:
    `in_background` of the feature module, which logs a failure through the form's
    context. Consumer that exposed it: auto roles' roles by time. Guaranteed: the yes
    answers that the roles are on their way, then the generic error when the start
    cannot be written, and a paused feature answers its own roles by time error.
    Walked on the panel's question since step 52 round 4: after a setup the yes
    tells its line on the activation instead (the test after this one).
    """
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    _past_and_new(guild)
    roles.seed(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await roles.add_rung(scenario, 7, "Moderator", where="panel")
    if trouble == "paused":
        saved = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
        seed_document(deps, roles.FORM, {**saved, "enabled": False})
    else:

        async def refused(*_args, **_kwargs):
            raise RuntimeError("the database is down")

        for write in (
            "set_cog_state",
            "update_cog_if_unchanged",
            "update_cog_by_guild",
        ):
            setattr(data().guild_cogs, write, refused)

    await scenario.confirm()
    await scenario.finish()

    if trouble == "paused":
        error = "default_roles.ui.errors.ladder_deactivated"
        told = _told(scenario, f"🚨 {ml(f'{error}.title', 'pt-br')}")
        assert ml(f"{error}.message", "pt-br") in told
    else:
        giving = ml("default_roles.ui.responses.ladder_giving.title", "pt-br")
        assert _told(scenario, giving)
        assert _told(scenario, f"🚨 {ml('errors.generic.title', 'pt-br')}")


@pytest.mark.parametrize("trouble", ["write_fails", "paused"])
async def test_a_yes_after_the_setup_that_fails_says_so_on_the_activation(
    scenario_factory, deps, trouble
):
    """Step 52 round 4: when the roles by time a yes after the setup asked for cannot
    be given (the start cannot be written, or the feature was paused meanwhile),
    the activation gains the line that says so and how to try again, and no other
    message is sent."""
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    _past_and_new(guild)
    scenario = await _set_up_with_a_rung(scenario_factory, guild)
    setup = scenario.current_message
    if trouble == "paused":
        saved = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
        seed_document(deps, roles.FORM, {**saved, "enabled": False})
    else:

        async def refused(*_args, **_kwargs):
            raise RuntimeError("the database is down")

        for write in ("update_cog_if_unchanged", "update_cog_by_guild"):
            setattr(data().guild_cogs, write, refused)

    await scenario.confirm()
    await scenario.finish()

    failed = copy_text("default_roles.ui.texts.done.ladder_failed.text", "pt-br")
    assert failed in card_texts(setup.view)
    assert scenario.live_messages == [setup]


def _ladder_item(value):
    label = copy_text("default_roles.form.steps.role_ladder.title", "pt-br")
    optional = ml("texts.setup_frame.optional_mark", "pt-br")
    return f"⏳ **{label}**{optional}\n{value}"


def _ladder_list(guild, amount, unit="days"):
    """The time roles' title, and the one time role of `amount` `unit` for the member
    role as the question after Confirmar words its rule."""
    label = copy_text("default_roles.form.steps.role_ladder.title", "pt-br")
    rule = span_label(amount, unit, lambda key: ml(key, "pt-br"))
    line = copy_text(
        "default_roles.ui.texts.ladder_rule",
        "pt-br",
        role=_member_role(guild).id,
        rule=rule,
    )
    return label, line


async def test_the_card_keeps_the_ladder_on_a_screen_of_its_own(scenario_factory):
    """The owner's marks (PR10 rounds 1 and 2, step 52): the card's optionals page
    shows the roles by time as one item beside Configurar, the empty value or each
    time role on a line of its own, its role's mention then its time; Configurar
    opens a screen with the list, and Back returns to the page with what was
    configured."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    empty = ml("texts.empty_value", "pt-br")
    assert _ladder_item(f"> {empty}") in scenario.rendered_summary

    await scenario.click("customize:ladder_screen")
    await scenario.click("add:role_ladder")
    await roles.submit_time(scenario, 5, "months")
    await scenario.select_option("Member", target="role")
    await scenario.click("done")
    scenario.expect_component(label_or_action="edit:role_ladder$0")

    await scenario.click("back")
    _label, line = _ladder_list(guild, 5, "months")
    card = scenario.rendered_summary
    assert _ladder_item(line) in card
    scenario.expect_component(
        label_or_action=copy_text("vocabulary.texts.configure", "pt-br")
    )
    await scenario.finish()


async def test_the_time_roles_read_the_same_list_on_the_card_the_review_and_the_panel(
    scenario_factory, deps
):
    """Broke as: one time role read three ways (step 52 round 4, R-1 and R-8): the
    card listed "@Veterano → 30 dias" beside Configurar, the review "1 de 5" beside
    Adicionar with the list under it and a red Remover alone under that, and the
    panel "1 de 5" beside Editar with no list at all.

    Shared behaviour: a list a collapsed group holds, on the review and the panel
    (`_laid_out` in `summary.py`, the review's `render`, the setup's `open_group`).
    Exposed by: the critic's read of roles-card, roles-review and roles-panel.

    Guaranteed: the card, the review and the panel list each time role in the words
    the question after Confirmar uses, "@Veterano: mais de 30 dias", under the list's
    title, and the time roles' own screen names each one the same; the review and
    the panel draw one Editar beside the list, which opens that screen, and neither
    offers Adicionar or Remover beside it; the review marks it "(opcional)" as the
    card does, the panel does not (step 52 round 5).
    """
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 30, "Member")
    label, line = _ladder_list(guild, 30)

    assert _ladder_item(line) in scenario.rendered_summary
    await roles.finish_card(scenario)
    optional = ml("texts.setup_frame.optional_mark", "pt-br")
    assert f"⏳ **{label}**{optional}:\n{line}" in scenario.rendered_summary
    for hidden in ("add:role_ladder", "remove:role_ladder"):
        with pytest.raises(Exception):
            scenario.expect_component(label_or_action=hidden)

    await scenario.click("edit:group:ladder")
    scenario.expect_component(label_or_action="add:role_ladder")
    scenario.expect_component(label_or_action="edit:role_ladder$0")
    assert line.removeprefix("- ") in card_texts(scenario.current_message.view)
    await scenario.click("back")
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.cancel()
    await scenario.finish()

    panel = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    assert f"⏳ **{label}:**\n{line}" in panel.rendered_summary
    panel.expect_component(label_or_action="edit:group:ladder")
    await panel.finish()


async def test_the_panel_keeps_the_ladder_on_a_screen_of_its_own(
    scenario_factory, deps
):
    """The panel lists the roles by time under their title, beside the Edit that
    opens their screen, where Add, each item's Edit and Remove are; the panel's last
    row keeps no Add or Remove of its own."""
    guild = roles.server_where_keiko_gives_every_role()
    roles.seed_ladder_only(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    panel = scenario.rendered_summary
    label, line = _ladder_list(guild, 7)
    assert f"⏳ **{label}:**\n{line}" in panel
    assert "**Cargo:**" not in panel
    for hidden in ("add:role_ladder", "remove:role_ladder", "add", "remove"):
        with pytest.raises(Exception):
            scenario.expect_component(label_or_action=hidden)

    await scenario.click("edit:group:ladder")
    scenario.expect_component(label_or_action="add:role_ladder")
    scenario.expect_component(label_or_action="edit:role_ladder$0")
    assert "<@&202>" in scenario.rendered_summary
    await scenario.finish()


async def test_the_question_names_the_first_members_and_the_success_only_counts(
    scenario_factory, deps
):
    """The owner's marks (PR10 rounds 1, 2 and 6): the question groups the members by
    the role a yes gives them, the role's mention and count over a line per member,
    when they joined and their time in the server, the first
    `ViewConstants.QUESTION_GROUP_ITEMS_SHOWN` and "e mais N"; the activation after
    giving names none of them (step 52 round 5, v33: no count either)."""
    from app.constants import ViewConstants

    limit = ViewConstants.QUESTION_GROUP_ITEMS_SHOWN
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    veterans = [
        create_member(
            guild,
            id=800 + number,
            name=f"V{number}",
            joined_at=NOW - timedelta(days=10),
        )
        for number in range(limit + 2)
    ]
    scenario = await _set_up_with_a_rung(scenario_factory, guild)

    asked = _asked_about(_member_role(guild), 7, *veterans, shown=limit)
    assert _asked_how_many(scenario).startswith(asked)
    joined = (NOW - timedelta(days=10)).astimezone(SERVER_ZONE).strftime("%d/%m/%Y")
    block = _asked_how_many(scenario).split("\n\n")[1].split("\n")
    assert block[:2] == [
        f"<@&{_member_role(guild).id}>: mais de 7 dias ({limit + 2})",
        f"- <@800> (entrou em {joined}): 10 dias",
    ]
    assert block[-1] == "e mais 2"
    await scenario.confirm()
    await scenario.finish()

    told = "\n".join(card_texts(scenario.current_message.view))
    assert copy_text("default_roles.ui.texts.done.climbed", "pt-br") in told
    assert "<@8" not in told, "the success never names the members"


async def test_a_yes_to_the_roles_by_time_alone_says_they_were_given(
    scenario_factory, deps
):
    """Broke as: with Depois on the join roles question and Sim on the roles by time,
    the activation ended "Os cargos foram sincronizados também!", a sync that never
    ran, since both jobs told the same clause. Shared behaviour: the clause each
    job after Confirmar tells (`JobDone`). Guaranteed: the activation says the roles
    by time were given, and never that the roles were synced."""
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    _past_and_new(guild)
    scenario = await _set_up_with_a_rung(scenario_factory, guild)

    await scenario.confirm()
    await scenario.finish()

    told = "\n".join(card_texts(scenario.current_message.view))
    assert copy_text("default_roles.ui.texts.done.climbed", "pt-br") in told
    assert copy_text("default_roles.ui.texts.done.synced", "pt-br") not in told


def _veterans(guild, count, days, first_id):
    """`count` members in the server for `days` days, their ids from `first_id`."""
    joined = NOW - timedelta(days=days)
    return [
        create_member(
            guild, id=first_id + number, name=f"V{first_id + number}", joined_at=joined
        )
        for number in range(count)
    ]


@pytest.mark.parametrize(
    ("time_roles", "members", "cut_line"),
    [(5, 7, 0), (2, 7, 1), (2, 3, None)],
    ids=["roles left out", "members left out", "everything shown"],
)
async def test_the_question_is_a_card_of_three_roles_of_five_members(
    scenario_factory, deps, time_roles, members, cut_line
):
    """The owner's mark (PR10 round 6, s20): the time roles question is a card that
    shows the first three roles, shortest time first, and five members of each, "e
    mais N" under a role it cuts; after a divider, one 🔎 line names every role it
    leaves out, or, when it only cut members, points to See all for every member, and
    nothing is written when it cut nothing. Below the card, 🔎 Ver todos sits between
    Confirmar and Cancelar exactly while that line shows."""
    from app.constants import ViewConstants
    from app.core.utils import join_names

    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    names = [f"Time role {index}" for index in range(time_roles)]
    added = roles.add_roles(guild, names, first_id=300)
    climbers = [
        _veterans(guild, members, 10 * index + 15, 1000 + 100 * index)
        for index in range(time_roles)
    ]
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    for index, role in enumerate(added):
        await roles.add_rung(scenario, 10 * index + 10, role.name)
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.cancel()

    shown = ViewConstants.QUESTION_GROUPS_SHOWN
    days = [10 * index + 10 for index in range(time_roles)]
    groups = list(zip(added, days, climbers))[:shown]
    each = ViewConstants.QUESTION_GROUP_ITEMS_SHOWN
    assert _asked_how_many(scenario) == _asked_about_each(groups, shown=each)
    left_out = join_names([f"<@&{role.id}>" for role in added[shown:]], "pt-br")
    lines = (
        []
        if cut_line is None
        else [
            copy_text(
                f"{LADDER_QUESTION}.overrides.{cut_line}.info",
                "pt-br",
                roles_left_out=left_out,
            )
        ]
    )
    _title, _body, *closing, _footer = card_texts(scenario.current_message.view)
    assert closing == lines
    see_all = [ml("buttons.see_all.label", "pt-br")] if lines else []
    now, later = _answers(LADDER_QUESTION)
    assert _buttons_below_the_card(scenario.current_message) == [
        now,
        *see_all,
        later,
    ]
    await scenario.finish()


def _page(scenario):
    [field] = scenario.expect_message(ephemeral=True)["embed"]["fields"]
    return field["value"]


def _grouped(role, days, members, count):
    return copy_text(
        "default_roles.ui.texts.ladder_group",
        "pt-br",
        role=role.id,
        rung_rule=_rule(days),
        count=count,
        climbers="\n".join(_member_line(member) for member in members),
    )


def _option(scenario, label):
    [select] = [
        item
        for item in scenario.current_message.view.children
        if isinstance(item, discord.ui.Select)
    ]
    return next(option.value for option in select.options if option.label == label)


async def test_see_all_lists_every_member_the_question_counted_by_page_and_role(
    scenario_factory, deps
):
    """The owner's mark (PR10 round 3, s20 and s23): See all opens, apart from the
    question, every member it counted under the role a yes gives them, ten a page,
    and filters by role. The list is the one the question counted, kept with it: a
    member who joins after it was asked is not on it, and the question still waits
    for its answer."""
    from app.constants import ViewConstants

    limit = ViewConstants.COMPOSITION_PREVIEW_LIMIT
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    members = _veterans(guild, limit + 2, 10, 800)
    moderators = _veterans(guild, 3, 40, 900)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Member")
    await roles.add_rung(scenario, 30, "Moderator")
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.cancel()
    question = scenario.current_message
    _veterans(guild, 1, 10, 990)

    await scenario.click(ml("buttons.see_all.label", "pt-br"))
    member, moderator = _member_role(guild), _role(guild, "Moderator")
    title = copy_text("default_roles.ui.records.climbers.title", "pt-br")
    scenario.expect_message(ephemeral=True, title_contains=title)
    assert _page(scenario) == _grouped(member, 7, members[:limit], limit + 2)
    await scenario.click(">")
    assert _page(scenario) == "\n\n".join(
        (
            _grouped(member, 7, members[limit:], limit + 2),
            _grouped(moderator, 30, moderators, 3),
        )
    )

    await scenario.click(
        copy_text("default_roles.ui.records.climbers.filter.label", "pt-br")
    )
    await scenario.select_option(_option(scenario, moderator.name))
    await scenario.confirm()
    assert _page(scenario) == _grouped(moderator, 30, moderators, 3)
    assert _answers(LADDER_QUESTION)[0] in _buttons_below_the_card(question)
    await scenario.finish()


async def test_the_ladder_screen_shows_every_time_role_under_one_title(
    scenario_factory, deps
):
    """Round 2 of PR10: the panel's ladder screen drew only the first three time roles
    and named its list twice, under the screen's title and again on the list's head.
    A collapsed group's screen is the only way to its items, so it draws every one,
    each with its Edit, and its list reads only its count under the screen's title."""
    guild = roles.server_where_keiko_gives_every_role()
    rungs = [moderations.ladder_rung(days, "202") for days in (1, 3, 7, 14, 30)]
    seed_document(
        deps,
        roles.FORM,
        {
            **roles.LADDER_ONLY,
            "role_ladder": {"style": "composition", "values": rungs},
        },
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("edit:group:ladder")

    for index in range(5):
        scenario.expect_component(label_or_action=f"edit:role_ladder${index}")
    title = copy_text("default_roles.form.steps.role_ladder.title", "pt-br")
    assert scenario.rendered_summary.count(title) == 1
    assert ml("texts.and_more", "pt-br").split("$")[0] not in scenario.rendered_summary
    await scenario.finish()


async def test_the_card_ladder_screen_names_its_list_once(scenario_factory):
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)

    title = copy_text("default_roles.form.steps.role_ladder.title", "pt-br")
    await scenario.click("customize:ladder_screen")
    assert scenario.rendered_summary.count(title) == 1
    await scenario.click("back")
    await roles.add_rung(scenario, 30, "Member")

    await scenario.click("customize:ladder_screen")
    assert scenario.rendered_summary.count(title) == 1
    scenario.expect_component(label_or_action="edit:role_ladder$0")
    await scenario.finish()


async def test_the_panel_ladder_screen_removes_each_time_role_on_its_own(
    scenario_factory, deps
):
    """The owner's mark (PR10 round 3, s19): the panel's ladder screen drew an Edit
    beside each time role and one Remove under them all, a picker, where every other
    list of a panel ends each item with its own Edit and red Remove. A collapsed
    group's screen draws its list the way a panel list does: each time role its own
    red Remove, which asks and takes that one alone, the screen staying."""
    guild = roles.server_where_keiko_gives_every_role()
    rungs = [moderations.ladder_rung(days, "202") for days in (1, 3, 7)]
    seed_document(
        deps,
        roles.FORM,
        {
            **roles.LADDER_ONLY,
            "role_ladder": {"style": "composition", "values": rungs},
        },
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.click("edit:group:ladder")

    for index in range(3):
        removal = scenario.component(f"remove_this:role_ladder${index}")
        assert removal.style == discord.ButtonStyle.danger
    with pytest.raises(Exception):
        scenario.expect_component(label_or_action="remove:role_ladder")
    await scenario.click("remove_this:role_ladder$1")
    await scenario.click("remove_items")

    assert _stored_times(scenario, guild) == ["P1D", "P7D"]
    scenario.expect_component(label_or_action="remove_this:role_ladder$1")
    with pytest.raises(Exception):
        scenario.expect_component(label_or_action="remove_this:role_ladder$2")
    await scenario.finish()


async def test_the_card_ladder_screen_removes_one_time_role_from_the_setup(
    scenario_factory,
):
    """The owner's mark (PR10 round 4, s19): the setup's ladder screen drew its time
    roles its own way, one Remove under them all, where the panel's ends each one with
    its Edit and Remove. The setup draws the panel's screen, its Remove red as the
    panel's (grey there until step 52): the middle time role's Remove asks and takes
    it alone out of the setup, nothing saved yet, the screen staying with the other
    two, and the setup saves those two."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    for days, role in ((7, "Member"), (30, "Moderator"), (90, "Member")):
        await roles.add_rung(scenario, days, role)
    await scenario.click("customize:ladder_screen")

    assert (
        scenario.component("remove_this:role_ladder$1").style
        == discord.ButtonStyle.danger
    )
    await scenario.click("remove_this:role_ladder$1")
    await scenario.click("remove_items")

    assert (
        scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)}) is None
    )
    scenario.expect_component(label_or_action="remove_this:role_ladder$1")
    with pytest.raises(Exception):
        scenario.expect_component(label_or_action="remove_this:role_ladder$2")
    await scenario.click("back")
    await roles.finish_card(scenario)
    await scenario.confirm()
    assert _stored_times(scenario, guild) == ["P7D", "P90D"]
    await scenario.finish()


async def test_the_card_ladder_screen_edits_a_time_role_in_place(scenario_factory):
    """An item's Edit on the setup's ladder screen comes back to that screen with the
    time role changed."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Member")
    await scenario.click("customize:ladder_screen")

    await scenario.click("edit:role_ladder$0")
    await roles.submit_time(scenario, 2, "months")
    await scenario.click("done")

    assert "2 meses" in scenario.rendered_summary
    scenario.expect_component(label_or_action="edit:role_ladder$0")
    await scenario.finish()


async def _open_a_new_time_role(scenario_factory, guild):
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await scenario.click("customize:ladder_screen")
    await scenario.click("add:role_ladder")
    return scenario


async def test_a_new_time_role_asks_the_unit_first_and_starts_on_weeks(
    scenario_factory,
):
    """Step 52 round 4 (B2): "Escolher o tempo" opens on the unit, above the number,
    already on weeks for a time role that has none yet, so a number typed alone
    reads as weeks."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await _open_a_new_time_role(scenario_factory, guild)

    await scenario.click("customize:time")
    chosen, number = scenario.pending_modal_inputs()

    assert [option.value for option in chosen.options if option.default] == ["weeks"]
    assert number.default is None
    await scenario.submit_modal({scenario.pending_modal_fields()[1]: "3"})
    assert "📅 **Tempo no servidor**\n> 3 semanas\n" in scenario.rendered_summary
    await scenario.finish()


@pytest.mark.parametrize(
    ("amount", "unit"),
    [
        ("0", "days"),
        ("1000", "days"),
        ("11", "years"),
        ("522", "weeks"),
        ("três", "months"),
    ],
)
async def test_a_time_out_of_its_bounds_is_refused_and_typed_again(
    scenario_factory, amount, unit
):
    """The owner's choice (PR10 round 2): a time role's time is a number and a unit
    typed in one modal, the number from `FormConstants.TIME_SPAN_AMOUNT_MIN` to
    `TIME_SPAN_AMOUNT_MAX` and the whole no longer than `TIME_SPAN_YEARS_MAX` years. A
    time out of those bounds saves nothing, is told with its error, which names those
    bounds, and the modal opens again with what was typed and the unit chosen."""
    from app.constants import FormConstants

    guild = roles.server_where_keiko_gives_every_role()
    scenario = await _open_a_new_time_role(scenario_factory, guild)

    await roles.submit_time(scenario, amount, unit)

    scenario.expect_error(
        copy_text(
            "errors.invalid_time_span.message",
            "pt-br",
            span_amount_min=FormConstants.TIME_SPAN_AMOUNT_MIN,
            span_amount_max=FormConstants.TIME_SPAN_AMOUNT_MAX,
            span_years_max=FormConstants.TIME_SPAN_YEARS_MAX,
        )
    )
    assert ml("texts.empty_value", "pt-br") in scenario.rendered_summary
    await scenario.click("customize:time")
    chosen, number = scenario.pending_modal_inputs()
    assert number.default == amount
    assert [option.value for option in chosen.options if option.default] == [unit]
    await scenario.finish()


@pytest.mark.parametrize(
    ("amount", "unit", "shown"),
    [
        ("999", "days", "999 dias"),
        ("521", "weeks", "521 semanas"),
        ("120", "months", "120 meses"),
        ("10", "years", "10 anos"),
        ("1", "months", "1 mês"),
    ],
)
async def test_a_time_within_its_bounds_reads_as_typed_on_the_card(
    scenario_factory, amount, unit, shown
):
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await _open_a_new_time_role(scenario_factory, guild)

    await roles.submit_time(scenario, amount, unit)

    assert f"📅 **Tempo no servidor**\n> {shown}\n" in scenario.rendered_summary
    await scenario.finish()


async def test_an_edited_time_role_opens_its_modal_on_the_saved_time(
    scenario_factory, deps
):
    guild = roles.server_where_keiko_gives_every_role()
    seed_document(
        deps,
        roles.FORM,
        {
            **roles.LADDER_ONLY,
            "role_ladder": {
                "style": "composition",
                "values": [moderations.ladder_rung("P5M", "202")],
            },
        },
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await scenario.click("edit:group:ladder")
    await scenario.click("edit:role_ladder$0")
    assert "5 meses" in scenario.rendered_summary
    await scenario.click("customize:time")

    chosen, number = scenario.pending_modal_inputs()
    assert number.default == "5"
    assert [option.value for option in chosen.options if option.default] == ["months"]
    await scenario.finish()


@pytest.mark.parametrize(
    ("saved", "added", "refused"),
    [
        pytest.param("P28D", (4, "weeks"), True, id="4 weeks over 28 days"),
        pytest.param("P12M", (1, "years"), True, id="1 year over 12 months"),
        pytest.param("P30D", (1, "months"), False, id="1 month beside 30 days"),
    ],
)
async def test_two_time_roles_never_share_a_calendar_span(
    scenario_factory, deps, saved, added, refused
):
    """Unique per calendar span: 4 weeks is 28 days and 1 year is 12 months on every
    calendar, so the second is the same time role and is refused as its time is
    typed (code-style rule 31); 1 month and 30 days end on different days, so both
    may stay."""
    guild = roles.server_where_keiko_gives_every_role()
    seed_document(
        deps,
        roles.FORM,
        {
            **roles.LADDER_ONLY,
            "role_ladder": {
                "style": "composition",
                "values": [moderations.ladder_rung(saved, "202")],
            },
        },
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await roles.add_rung(scenario, added, "Moderator", where="panel")

    times = _stored_times(scenario, guild)
    if refused:
        time = "default_roles.form.steps.role_ladder.steps.rung.sections.time.label"
        assert told_listed_again(scenario, time, "pt-br")
        assert times == [saved]
    else:
        assert len(times) == 2
    await scenario.finish()


async def test_time_roles_are_kept_shortest_first(scenario_factory, deps):
    """The list reads in the order a member climbs it: a time role added after a
    longer one is stored, and drawn, before it."""
    guild = roles.server_where_keiko_gives_every_role()
    seed_document(
        deps,
        roles.FORM,
        {
            **roles.LADDER_ONLY,
            "role_ladder": {
                "style": "composition",
                "values": [moderations.ladder_rung("P1Y", "202")],
            },
        },
    )
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )

    await roles.add_rung(scenario, (2, "weeks"), "Moderator", where="panel")
    if scenario.current_message.embeds:
        await scenario.cancel()

    assert _stored_times(scenario, guild) == ["P2W", "P1Y"]
    await scenario.finish()


async def test_the_slash_command_opens_the_auto_roles_setup(scenario_factory, deps):
    """`/configurar funcionalidade:Cargos Automáticos` opens the same first screen of
    the Cargos Automáticos setup that `/configurar`'s button opens."""
    from app.commands.setup.service import open_setup_dashboard

    by_command = scenario_factory(locale="pt-br")
    by_command.user.guild_permissions = discord.Permissions(administrator=True)
    await by_command.run(open_setup_dashboard, "slash", roles.FORM, name="/configurar")
    by_setup = await scenario_factory(locale="pt-br").start_command(roles.FORM)

    assert by_command.rendered_summary == by_setup.rendered_summary
    by_command.expect_message(
        title_contains=copy_text("default_roles.command.setup.label", "pt-br")
    )


@pytest.mark.parametrize(("picked", "saved"), [(None, False), ("True", True)])
async def test_the_ladder_screen_asks_whether_the_time_roles_stack(
    scenario_factory, picked, saved
):
    """The owner's mark (step 52 round 5, v29): each member kept only the highest
    time role, with no way to keep the ones reached before. Guaranteed: the time
    roles' screen offers "Acumular cargos por tempo" on its own select (the round 5
    marks, n01) once a time role is on the list (round 7), Não until the admin picks
    Sim, the review reads the choice under the time roles, and the setup saves it."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.add_rung(scenario, 7, "Member")
    await scenario.click(roles.LADDER_SCREENS["setup"])
    assert scenario.card_state.get("role_ladder_accumulate") is False
    if picked:
        await scenario.select_option(picked, target="role_ladder_accumulate")
    await scenario.click("back")

    await roles.finish_card(scenario)
    label = copy_text(
        "default_roles.form.steps.default_roles_config.sections.ladder_accumulate.label",
        "pt-br",
    )
    worded = ml(f"texts.boolean.{'yes' if saved else 'no'}", "pt-br")
    assert f"**{label}:** {worded}" in scenario.rendered_summary
    await scenario.confirm()
    await scenario.finish()

    found = scenario.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
    assert found["role_ladder_accumulate"]["values"] is saved


async def test_the_stacking_choice_picked_on_the_panel_is_saved_at_once(
    scenario_factory,
):
    """The round 5 marks (n01): the time roles' screen draws "Acumular cargos por
    tempo" as a select of its own, on the panel as on the setup. Guaranteed: a pick
    there on the panel is saved at once, the time roles' screen stays open with the
    new choice on its select, and the panel reads it."""
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)
    await roles.finish_card(scenario)
    await scenario.confirm()
    await scenario.finish()
    panel = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await roles.add_rung(panel, 7, "Member", where="panel")

    await panel.select_option("True", target="role_ladder_accumulate")

    found = panel.get_persisted("guild", roles.FORM, {"guild_id": str(guild.id)})
    assert found["role_ladder_accumulate"]["values"] is True
    panel.expect_component(label_or_action="add:role_ladder")
    await panel.click("back")
    label = copy_text(
        "default_roles.form.steps.default_roles_config.sections.ladder_accumulate.label",
        "pt-br",
    )
    assert f"**{label}:** {ml('texts.boolean.yes', 'pt-br')}" in panel.rendered_summary
    await panel.finish()


async def test_the_stacking_choice_reads_only_once_a_time_role_is_on_the_list(
    scenario_factory,
):
    """Lucas (step 52 round 7): with no time role, the card, the review and the panel
    read only "Em branco" under the time roles; once one is on the list, the stacking
    choice reads under it, quoted on the review and the panel as the card quotes it."""
    label = copy_text(
        "default_roles.form.steps.default_roles_config.sections.ladder_accumulate.label",
        "pt-br",
    )
    quoted = f"> **{label}:** {ml('texts.boolean.no', 'pt-br')}"
    guild = roles.server_where_keiko_gives_every_role()
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await scenario.confirm()
    await roles.choose_member_roles(scenario)

    assert label not in scenario.rendered_summary, "the card"
    await roles.finish_card(scenario)
    assert label not in scenario.rendered_summary, "the review"
    await scenario.click("back")

    await roles.add_rung(scenario, 7, "Member")
    assert quoted in scenario.rendered_summary, "the card"
    await roles.finish_card(scenario)
    assert quoted in scenario.rendered_summary, "the review"
    await scenario.confirm()
    await panel_after_the_setup(scenario)
    assert quoted in scenario.rendered_summary, "the panel"
    await scenario.finish()


async def test_the_generic_error_the_ladder_question_turns_into_offers_the_report(
    scenario_factory, deps
):
    """Step 60 (Lucas, 2026-12-03): the generic error the panel's roles by time
    question turns into, when the roles cannot be given, carries Reportar o problema
    and the Suporte link like every other generic error, the question's message
    drawn again with its row under the card."""
    guild = roles.server_where_keiko_gives_every_role()
    deps.bot.get_guild = lambda guild_id: guild
    _past_and_new(guild)
    roles.seed(deps)
    scenario = await scenario_factory(locale="pt-br", guild=guild).start_command(
        roles.FORM
    )
    await roles.add_rung(scenario, 7, "Moderator", where="panel")

    async def refused(*_args, **_kwargs):
        raise RuntimeError("the database is down")

    for write in ("set_cog_state", "update_cog_if_unchanged", "update_cog_by_guild"):
        setattr(data().guild_cogs, write, refused)
    await scenario.confirm()
    await scenario.finish()

    error = f"### 🚨 {ml('errors.generic.title', 'pt-br')}"
    [told] = [
        message
        for message in scenario.live_messages
        if message.view is not None and error in card_texts(message.view)
    ]
    assert button_labels(told) == [
        ml("buttons.report_problem.label", "pt-br"),
        ml("buttons.support.label", "pt-br"),
    ]
