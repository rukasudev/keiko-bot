"""Block words: its saved document, the words typed in its modal, and a server whose
AutoMod or whose Keiko the setup cannot use."""

import discord

from tests.behavioral.flows.common import GUILD_ID, seed_document

FORM = "block_words"

ENABLED = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "words": "nitro grátis\ncompre seguidores\nspoiler",
    "match": "exact",
    "answer": "Opa! Essa palavra não é permitida aqui. 🐶",
    "allowed_chats": {"style": "channel", "values": "100"},
    "allowed_roles": {"style": "role", "values": "201"},
    "state": {"rule_id": "7000"},
}
PAUSED = {**ENABLED, "enabled": False}

WORDS = "customize:words"
WORDS_FIELD = {"pt-br": "As palavras que eu bloqueio", "en-us": "The words I block"}


async def open_card(scenario_factory, locale):
    """The setup opened and its intro confirmed: the card on screen."""
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    return scenario


async def type_words(scenario, words, locale="pt-br"):
    """`words` typed in the words' modal, opened from the card first when none is
    pending, and submitted: the card shows them, or tells why not."""
    if scenario.pending_modal is None:
        await scenario.click(WORDS)
    await scenario.submit_modal({WORDS_FIELD[locale]: words})


def keiko_cannot_manage_the_server(scenario):
    """Keiko's role lost Manage Server in the scenario's server."""
    granted = discord.Permissions.all()
    granted.manage_guild = False
    scenario.guild.me.guild_permissions = granted


async def fill_the_automod(scenario):
    """The server's AutoMod already holds every keyword rule Discord allows, none of
    them Keiko's."""
    for number in range(6):
        await scenario.guild.create_automod_rule(
            name=f"Regra {number + 1}",
            event_type=discord.AutoModRuleEventType.message_send,
            trigger=discord.AutoModTrigger(keyword_filter=["spam"]),
            actions=[discord.AutoModRuleAction()],
        )


async def rule_in_discord(scenario):
    """The AutoMod rule the enabled document keeps, as Discord holds it after that
    document's setup."""
    return await scenario.guild.create_automod_rule(
        name="Keiko: Bloqueio de Palavras",
        event_type=discord.AutoModRuleEventType.message_send,
        trigger=discord.AutoModTrigger(
            keyword_filter=["nitro grátis", "compre seguidores", "spoiler"]
        ),
        actions=[discord.AutoModRuleAction(custom_message=ENABLED["answer"])],
        enabled=True,
    )


def kept_rule(scenario):
    """The AutoMod rule Keiko keeps for the server, by the id its document holds."""
    document = scenario.get_persisted(
        "guild", FORM, {"guild_id": str(scenario.guild.id)}
    )
    return scenario.guild.automod_rules.get(int(document["state"]["rule_id"]))


def seed(deps):
    """The enabled document saved."""
    seed_document(deps, FORM, ENABLED)


def seed_paused(deps):
    """The paused document saved."""
    seed_document(deps, FORM, PAUSED)
