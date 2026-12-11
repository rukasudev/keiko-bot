"""Welcome messages: the saved document, the banner renderer faked, and the card's
steps (the channel, the title and footer)."""

import asyncio
from unittest.mock import AsyncMock, patch

from tests.behavioral.flows.common import (  # noqa: F401
    GUILD_ID,
    UPLOADED_URL,
    dump_channel,
    seed_document,
)

FORM = "welcome_messages"
PREVIEW_URL = "https://cdn.example.com/previews/welcome-preview.png"

ENABLED = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "welcome_messages_channel": {"style": "channel", "values": "101"},
    "welcome_design": "server_blur",
    "welcome_messages_title": "Um novo membro chegou! 🎉",
    "welcome_messages": {
        "style": "code-block",
        "values": ["{user} bem-vindo ao {server}!", "Olha quem chegou! {user}"],
    },
    "welcome_messages_footer": "Divirta-se!",
    "welcome_messages_mode": "default",
}
PAUSED = {**ENABLED, "enabled": False}

TITLE_FIELD = {"pt-br": "Título", "en-us": "Title"}
FOOTER_FIELD = {"pt-br": "Rodapé", "en-us": "Footer"}


def slow_previews(monkeypatch):
    """The design previews drawn only once the returned event is set, as a slow
    renderer draws them."""
    drawn = asyncio.Event()

    async def previews(
        member, designs, title="WELCOME", background=None, *, locale="pt-br"
    ):
        await drawn.wait()
        return {
            design: f"https://cdn.discordapp.com/attachments/1/2/{design}.png"
            for design in designs
        }

    from app.commands.welcome import service as welcome

    monkeypatch.setattr(welcome, "generate_design_previews", previews)
    return drawn


def banner_stub():
    """The banner renderer answering a fixed preview URL, as a context manager."""
    return patch(
        "app.commands.welcome.service.create_banner",
        new=AsyncMock(return_value=PREVIEW_URL),
    )


async def open_card(scenario_factory, locale):
    """The setup opened, its intro confirmed and the welcome channel picked."""
    scenario = await scenario_factory(locale=locale).start_command(FORM)
    await scenario.confirm()
    await scenario.select_option("welcome", target="welcome_messages_channel")
    return scenario


async def open_title(scenario):
    """The welcome's own texts picked, their screen opened and the title's modal."""
    await scenario.select_option("custom", target="welcome_messages_mode")
    await scenario.click("customize:messages")
    await scenario.click("customize:messages$title")


async def submit_messages(scenario, locale):
    """The welcome's own texts picked, its title and footer typed, each in its own
    modal, and the card shown again."""
    await open_title(scenario)
    await scenario.submit_modal({TITLE_FIELD[locale]: "Bem-vindo, {user}!"})
    await scenario.click("customize:messages$footer")
    await scenario.submit_modal({FOOTER_FIELD[locale]: "Leia as regras :)"})
    await scenario.click("back")


def seed(deps):
    """The enabled document saved."""
    seed_document(deps, FORM, ENABLED)


def seed_paused(deps):
    """The paused document saved."""
    seed_document(deps, FORM, PAUSED)
