"""Behavioral scenarios: /moderação bloquear palavras, its AutoMod rule in step with
what the admin saved.

Guaranteed: the setup creates one keyword rule in the server's AutoMod with the words
typed (in lower case, once each), shaped by the match picked on the card (the exact
word, the words that start with it, any word that contains it), the response, the
allowed channels and roles, and keeps its id; a `*` typed in a word is refused in its
modal; an edit from the panel changes that rule, and creates it again when it
was deleted in Discord; pausing disables it and unpausing enables it, creating it
again when it is gone; Desativar deletes it; the setup and the panel open only while
Keiko can manage the server, and the setup only while the server's AutoMod has room
for one more keyword rule; nothing is saved and no rule is created when they cannot.
"""

import pytest

from app.core.utils import ml
from tests.behavioral.flows.block_words import (
    FORM,
    fill_the_automod,
    keiko_cannot_manage_the_server,
    kept_rule,
    open_card,
    rule_in_discord,
    seed,
    seed_paused,
    type_words,
)
from tests.behavioral.flows.common import GUILD_ID, delete_feature

pytestmark = pytest.mark.behavioral

LOCALE = "pt-br"


async def _panel(scenario_factory, deps, seeded=seed, rule=True):
    seeded(deps)
    scenario = scenario_factory(locale=LOCALE)
    if rule:
        await rule_in_discord(scenario)
    return await scenario.start_command(FORM)


async def test_the_setup_creates_the_rule_with_what_the_admin_saved(scenario_factory):
    scenario = await open_card(scenario_factory, LOCALE)
    await type_words(
        scenario, "Nitro grátis, compre seguidores\nSPOILER, nitro grátis", LOCALE
    )
    await scenario.select_option("general", target="allowed_chats")
    await scenario.select_option("Moderator", target="allowed_roles")
    await scenario.click("done")
    await scenario.confirm()

    rule = kept_rule(scenario)
    assert rule is not None and rule.enabled
    assert rule.trigger.keyword_filter == [
        "nitro grátis",
        "compre seguidores",
        "spoiler",
    ]
    assert (
        rule.actions[0].custom_message == "Opa! Essa palavra não é permitida aqui. 🐶"
    )
    assert rule.exempt_channel_ids == {100} and rule.exempt_role_ids == {201}
    assert list(scenario.guild.automod_rules) == [rule.id]


@pytest.mark.parametrize(
    "match,keywords",
    [
        ("prefix", ["spoiler*", "nitro grátis*"]),
        ("anywhere", ["*spoiler*", "*nitro grátis*"]),
    ],
)
async def test_the_match_picked_on_the_card_reaches_automod(
    scenario_factory, match, keywords
):
    scenario = await open_card(scenario_factory, LOCALE)
    await type_words(scenario, "spoiler\nnitro grátis", LOCALE)
    await scenario.select_option(match, target="match")
    await scenario.click("done")
    await scenario.confirm()

    assert kept_rule(scenario).trigger.keyword_filter == keywords


async def test_a_typed_wildcard_is_refused_in_its_modal_and_nothing_is_kept(
    scenario_factory,
):
    scenario = await open_card(scenario_factory, LOCALE)
    await type_words(scenario, "spoiler*", LOCALE)

    scenario.expect_error(ml("block_words.ui.errors.words_wildcard.title", LOCALE))
    assert not scenario.card_state.get("words")


async def test_an_edit_changes_the_kept_rule(scenario_factory, deps):
    scenario = await _panel(scenario_factory, deps)
    await scenario.click("section:rule")
    await type_words(scenario, "spoiler, divulgação", LOCALE)
    await scenario.click("done")

    rule = kept_rule(scenario)
    assert rule.trigger.keyword_filter == ["spoiler", "divulgação"]
    assert rule.enabled and list(scenario.guild.automod_rules) == [rule.id]


async def test_a_rule_deleted_in_discord_is_created_again_on_save(
    scenario_factory, deps
):
    scenario = await _panel(scenario_factory, deps, rule=False)
    await scenario.click("section:rule")
    await type_words(scenario, "spoiler, divulgação", LOCALE)
    await scenario.click("done")

    rule = kept_rule(scenario)
    assert rule is not None and rule.enabled
    assert rule.trigger.keyword_filter == ["spoiler", "divulgação"]
    assert rule.exempt_channel_ids == {100} and rule.exempt_role_ids == {201}


async def test_pausing_disables_the_rule_and_unpausing_enables_it(
    scenario_factory, deps
):
    scenario = await _panel(scenario_factory, deps)
    await scenario.click("pause")
    assert kept_rule(scenario).enabled is False

    await scenario.click("unpause")
    assert kept_rule(scenario).enabled is True
    assert len(scenario.guild.automod_rules) == 1


async def test_unpausing_creates_a_rule_gone_meanwhile_again(scenario_factory, deps):
    scenario = await _panel(scenario_factory, deps, seeded=seed_paused, rule=False)
    await scenario.click("unpause")

    rule = kept_rule(scenario)
    assert rule is not None and rule.enabled
    assert rule.trigger.keyword_filter == [
        "nitro grátis",
        "compre seguidores",
        "spoiler",
    ]


async def test_desativar_deletes_the_rule(scenario_factory, deps):
    scenario = await _panel(scenario_factory, deps)
    await delete_feature(scenario)

    assert scenario.guild.automod_rules == {}
    scenario.expect_not_persisted("guild", FORM, {"guild_id": GUILD_ID})


@pytest.mark.parametrize("saved", [False, True], ids=["setup", "panel"])
async def test_nothing_opens_while_keiko_cannot_manage_the_server(
    scenario_factory, deps, saved
):
    if saved:
        seed(deps)
    scenario = scenario_factory(locale=LOCALE)
    keiko_cannot_manage_the_server(scenario)
    await scenario.start_command(FORM)

    scenario.expect_error(ml("block_words.ui.errors.no_manage_server.title", LOCALE))
    assert scenario.session is None and scenario.guild.automod_rules == {}


async def test_a_full_automod_refuses_the_setup_before_it_starts(scenario_factory):
    scenario = scenario_factory(locale=LOCALE)
    await fill_the_automod(scenario)
    await scenario.start_command(FORM)

    scenario.expect_error(ml("block_words.ui.errors.rule_limit.title", LOCALE))
    scenario.expect_not_persisted("guild", FORM, {"guild_id": GUILD_ID})
    assert len(scenario.guild.automod_rules) == 6
