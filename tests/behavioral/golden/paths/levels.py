"""XP and levels: the server's profile on one card, its selects on it (what earns
more XP, with the call mode Premium keeps locked, and the level up announcement),
then its optionals page (the roles by level with a card per rung and its level
range, and who and where XP doesn't count on its own screen), the question a rung
asks, the panel's reset of the server's XP in its Ações with the words typed right
and wrong, and what a member sees: their own profile, only to them, a member's
profile for the whole channel, the profile at zero of someone Keiko never counted,
editing their own profile, and the ranking of all time and of the week.
"""

from datetime import timedelta

from app.core.dates import utc_now
from app.data.guild.levels import period_on
from tests.behavioral.flows.common import abandon, back_to_intro, open_manager
from tests.behavioral.flows.levels import (
    FORM,
    RANKED_AT,
    ZONE,
    add_rung,
    asks_profile,
    asks_ranking,
    clicks_edit_profile,
    edits_profile,
    open_card,
    open_optional,
    ranked_at,
    reset_phrase,
    resets_the_xp,
    seed,
    seed_paused,
)
from tests.behavioral.flows.roles import server_where_keiko_gives_every_role
from tests.behavioral.golden.paths import golden_book, golden_path
from tests.behavioral.golden.paths.common import register_lifecycle
from tests.generators.levels import period_xp, seed_member_xp
from tests.mocks.discord import create_member

golden_book(FORM, rendered=("form.panel", "review"))


@golden_path(FORM, "setup_happy", locales=("pt-br", "en-us"))
async def setup_happy(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("chat", target="weight")
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_per_minute_is_premium", locales=("pt-br", "en-us"))
async def setup_per_minute_is_premium(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("minute", target="voice_mode")
    return scenario


@golden_path(FORM, "setup_announces_once_a_day", locales=("pt-br", "en-us"))
async def setup_announces_once_a_day(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("daily", target="announce_every")
    await scenario.select_option("announcements", target="levelup_channel")
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_with_a_rung", locales=("pt-br", "en-us"))
async def setup_with_a_rung(scenario_factory, deps, locale):
    guild = server_where_keiko_gives_every_role()
    create_member(guild, id=771, name="Veterana")
    seed_member_xp(deps.mongo_client, str(guild.id), "771", xp=2_000, level=5)
    scenario = await open_optional(scenario_factory, locale, guild=guild)
    await add_rung(scenario, 5, "Member")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


@golden_path(FORM, "setup_back_to_intro")
async def setup_back_to_intro(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("voice", target="weight")
    await back_to_intro(scenario)
    return scenario


@golden_path(FORM, "setup_abandoned")
async def setup_abandoned(scenario_factory, deps, locale):
    scenario = await open_card(scenario_factory, locale)
    await scenario.select_option("voice", target="weight")
    await abandon(scenario)
    return scenario


@golden_path(FORM, "manager_edit_one_step")
async def manager_edit_one_step(scenario_factory, deps, locale):
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await scenario.click("edit:levels_config")
    await scenario.select_option("voice", target="weight")
    await scenario.click("done")
    return scenario


@golden_path(FORM, "manager_add_rung")
async def manager_add_rung(scenario_factory, deps, locale):
    scenario = await open_manager(scenario_factory, deps, locale, FORM, seed)
    await add_rung(scenario, 20, "Moderator", where="panel")
    return scenario


@golden_path(FORM, "manager_reset", locales=("pt-br", "en-us"))
async def manager_reset(scenario_factory, deps, locale):
    def seeded(deps_):
        seed(deps_)
        seed_member_xp(deps_.mongo_client, "123456789", "771", xp=400, level=2)

    scenario = await open_manager(scenario_factory, deps, locale, FORM, seeded)
    await resets_the_xp(scenario, reset_phrase(locale).upper())
    return scenario


@golden_path(FORM, "manager_reset_typed_wrong", locales=("pt-br", "en-us"))
async def manager_reset_typed_wrong(scenario_factory, deps, locale):
    def seeded(deps_):
        seed(deps_)
        seed_member_xp(deps_.mongo_client, "123456789", "771", xp=400, level=2)

    scenario = await open_manager(scenario_factory, deps, locale, FORM, seeded)
    await resets_the_xp(scenario, "zerar")
    return scenario


@golden_path(FORM, "member_profile", locales=("pt-br", "en-us"))
async def member_profile(scenario_factory, deps, locale):
    seed(deps)
    seed_member_xp(
        deps.mongo_client,
        "123456789",
        "555",
        xp=1_284,
        level=5,
        messages=2_310,
        voice_seconds=4 * 3600 + 32 * 60,
        chat={"days": 31, "streak": 4, "best": 9, "last_day": "2026-01-01"},
        voice={"days": 12, "streak": 1, "best": 1, "last_day": "2026-01-01"},
    )
    scenario = scenario_factory(locale=locale)
    await asks_profile(scenario, deps.bot)
    return scenario


@golden_path(FORM, "member_profile_named", locales=("pt-br", "en-us"))
async def member_profile_named(scenario_factory, deps, locale):
    seed(deps)
    guild = server_where_keiko_gives_every_role()
    named = create_member(guild, id=772, name="Bia")
    seed_member_xp(deps.mongo_client, "123456789", "772", xp=1_284, level=5)
    scenario = scenario_factory(locale=locale, guild=guild)
    await asks_profile(scenario, deps.bot, named)
    return scenario


@golden_path(FORM, "member_profile_new")
async def member_profile_new(scenario_factory, deps, locale):
    seed(deps)
    guild = server_where_keiko_gives_every_role()
    joined = utc_now() - timedelta(days=3)
    newcomer = create_member(guild, id=555, name="Tester", joined_at=joined)
    scenario = scenario_factory(locale=locale, guild=guild, user=newcomer)
    await asks_profile(scenario, deps.bot)
    return scenario


@golden_path(FORM, "member_profile_edit", locales=("pt-br", "en-us"))
async def member_profile_edit(scenario_factory, deps, locale):
    seed(deps)
    seed_member_xp(deps.mongo_client, "123456789", "555", xp=1_284, level=5)
    scenario = scenario_factory(locale=locale)
    await asks_profile(scenario, deps.bot)
    await clicks_edit_profile(scenario)
    await edits_profile(scenario, "Adoro desenhar!", info=False, locale=locale)
    return scenario


@golden_path(FORM, "member_ranking", locales=("pt-br", "en-us"))
async def member_ranking(scenario_factory, deps, locale):
    seed(deps)
    for user, xp in (("771", 4_675), ("772", 1_284), ("555", 900), ("773", 40)):
        seed_member_xp(deps.mongo_client, "123456789", user, xp=xp)
    scenario = scenario_factory(locale=locale)
    with ranked_at():
        await asks_ranking(scenario, deps.bot)
    return scenario


@golden_path(FORM, "member_ranking_week", locales=("pt-br", "en-us"))
async def member_ranking_week(scenario_factory, deps, locale):
    seed(deps)
    week = period_on("week", RANKED_AT.astimezone(ZONE).date()).key
    for user, xp, earned in (("771", 4_675, 120), ("772", 1_284, 300), ("773", 40, 40)):
        seed_member_xp(
            deps.mongo_client, "123456789", user, xp=xp, week=period_xp(week, earned)
        )
    seed_member_xp(deps.mongo_client, "123456789", "555", xp=900)
    scenario = scenario_factory(locale=locale)
    with ranked_at():
        await asks_ranking(scenario, deps.bot, "week")
    return scenario


register_lifecycle(FORM, seed_enabled=seed, seed_paused=seed_paused)
