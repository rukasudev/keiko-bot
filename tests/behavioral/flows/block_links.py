"""Block links: its saved document, its card's sections by key, and opening the card."""

from tests.behavioral.flows.common import GUILD_ID, seed_document

FORM = "block_links"

ENABLED = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "mode": "block_all",
    "allowed_chats": {"style": "channel", "values": "100"},
    "allowed_roles": {"style": "role", "values": "201"},
    "allowed_links": {"style": "bullet", "values": ["youtube.com", "twitch.tv"]},
    "custom_links": {
        "style": "composition",
        "values": [
            {
                "link": {
                    "value": "meusite.com.br",
                    "title": "Link ou Site",
                    "style": "code",
                },
                "match_type": {
                    "value": "🌐 Todos os links desse site",
                    "_raw_value": "domain",
                    "title": "Como Devo Considerar?",
                },
            },
            {
                "link": {
                    "value": "docs.example.org",
                    "title": "Link ou Site",
                    "style": "code",
                }
            },
        ],
    },
    "answer": "Nada de links aqui! :p",
}
PAUSED = {**ENABLED, "enabled": False}

LINK_FIELD = {"pt-br": "Link ou site", "en-us": "Link or website"}
ANSWER_FIELD = {"pt-br": "O que eu digo", "en-us": "What I say"}
DOMAIN_OPTION = {
    "pt-br": "option:🌐 Todos os links desse site",
    "en-us": "option:🌐 Every link from this website",
}

EXCEPTIONS = "customize:exceptions"
CHANNEL_EXCEPTIONS = "customize:channel_exceptions"
CUSTOM_LINKS = "customize:own_links"


async def open_card(scenario_factory, locale):
    """The setup opened and its intro confirmed: the card on screen."""
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    return scenario


async def open_optionals(scenario_factory, locale):
    """The setup opened, its intro confirmed and the card's essentials left as they
    are: its optionals page on screen, where the exceptions wait."""
    scenario = await open_card(scenario_factory, locale)
    await scenario.click("done")
    return scenario


async def type_link(scenario, link, locale="pt-br"):
    """`link` typed in the link's modal, opened from the link's card first when none
    is pending, and submitted: the card shows it, or tells why not."""
    if scenario.pending_modal is None:
        await scenario.click("customize:link")
    await scenario.submit_modal({LINK_FIELD[locale]: link})


async def add_link(scenario, link, locale="pt-br", reach=None):
    """`link` typed on the link's card, accepted, then Next: the question of how far
    the rule goes, or the card the link was added from; with `reach` (an `option:`
    target) the question is answered too, then Next."""
    await type_link(scenario, link, locale)
    await scenario.click("done")
    if reach is not None:
        await scenario.click(reach)
        await scenario.click("done")


def seed(deps):
    """The enabled document saved."""
    seed_document(deps, FORM, ENABLED)


def seed_paused(deps):
    """The paused document saved."""
    seed_document(deps, FORM, PAUSED)
