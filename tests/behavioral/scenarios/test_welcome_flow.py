"""Behavioral scenarios: /moderações mensagens boas-vindas, its card and its preview.

Guaranteed: the card draws the banner of the chosen design with the title the
welcome posts, over the picture the admin just sent (or that picture itself), and
draws it again when either changes; it asks for the picture only for a custom
design and refuses a file the banner could not draw without keeping it; the preview
walks every written message as it will arrive, over one banner drawn and uploaded
once, and its Next button never draws the banner again.
"""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import quote

import discord
import pytest

from app.commands.welcome import service as welcome_service
from app.commands.welcome.service import WelcomeSettings, welcome_preview_pages
from app.core.utils import ml
from app.ui.message_preview import MessagePreviewView
from tests.behavioral.flows import welcome
from tests.behavioral.flows.common import UPLOADED_URL, dump_channel
from tests.helpers.templates import spelt
from tests.mocks.discord import create_guild, create_member

pytestmark = pytest.mark.behavioral

SETTINGS = WelcomeSettings(
    title="Chegou gente nova!",
    footer="Divirta-se!",
    design="custom_only",
    custom_image="https://cdn.discordapp.com/attachments/1/2/banner.png",
)


def _pressed():
    interaction = MagicMock()
    interaction.response.edit_message = AsyncMock()
    return interaction


def _gallery(scenario):
    """Every picture the card draws under the frame, its step strip left out."""
    drawn = scenario.current_message.view.children[0].children
    divider = next(
        index
        for index, item in enumerate(drawn)
        if isinstance(item, discord.ui.Separator)
    )
    return [
        shown.media.url
        for item in drawn[divider + 1 :]
        if isinstance(item, discord.ui.MediaGallery)
        for shown in item.items
    ]


def _required_fields():
    return ml("errors.required_fields.message", "pt-br").split("$")[0]


def _member():
    member = create_member(create_guild(), id=555, name="Tester")
    member._user = MagicMock(id=555)
    return member


async def _card_with_its_picture(scenario_factory, design):
    scenario = await welcome.open_card(scenario_factory, "pt-br")
    await scenario.select_option(design, target="welcome_design")
    await scenario.click("customize:image")
    await scenario.submit_file_upload(
        filename="custom-banner.png", content=b"\x89PNG-fake"
    )
    return scenario


async def test_a_blurred_design_draws_the_banner_over_the_sent_picture(
    scenario_factory, deps, monkeypatch
):
    """Lucas: the card showed the picture itself instead of the banner drawn
    over it, which is not what a member receives. The designs that blur a
    background are drawn again with the picture the admin just sent."""
    drawn_over = f"{welcome.PREVIEW_URL}?drawn"

    async def banner(background, *_args, **_kwargs):
        return drawn_over if background == UPLOADED_URL else welcome.PREVIEW_URL

    dump_channel(deps)
    monkeypatch.setattr(welcome_service, "create_banner", banner)
    scenario = await _card_with_its_picture(scenario_factory, "custom_blur")

    shown = _gallery(scenario)
    assert shown[0] == drawn_over, shown
    assert UPLOADED_URL in shown[1:], "the upload section still shows the file itself"
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_card_draws_the_banner_with_the_title_the_welcome_posts(
    scenario_factory, deps, monkeypatch, locale
):
    """Lucas (D268): the banner under the card's design is drawn with the server's
    title, Keiko's default one while a new setup keeps it, and is drawn again
    whenever the title changes, not only when the picture changes."""

    def painted(title):
        return f"{welcome.PREVIEW_URL}?title={quote(title)}"

    async def banner(_background, title, *_args, **_kwargs):
        return painted(title)

    monkeypatch.setattr(welcome_service, "create_banner", banner)
    scenario = await welcome.open_card(scenario_factory, locale)
    default = ml("welcome_messages.ui.announcement.defaults.title", locale)
    assert _gallery(scenario)[0] == painted(default), _gallery(scenario)

    await welcome.open_title(scenario)
    await scenario.submit_modal({welcome.TITLE_FIELD[locale]: "Chegou gente nova"})
    await scenario.click("back")

    assert _gallery(scenario)[0] == painted("Chegou gente nova"), _gallery(scenario)
    await scenario.finish()


async def test_the_card_shows_the_picture_that_was_just_sent(
    scenario_factory, deps, monkeypatch
):
    """Lucas: after sending a custom image the banner on the card has to change.
    A design drawn over the admin's own picture shows that picture, not the
    example of the design."""
    dump_channel(deps)
    monkeypatch.setattr(
        welcome_service, "create_banner", AsyncMock(return_value=welcome.PREVIEW_URL)
    )
    scenario = await _card_with_its_picture(scenario_factory, "custom_only")

    assert UPLOADED_URL in _gallery(scenario), _gallery(scenario)
    await scenario.finish()


async def test_a_welcome_custom_image_is_required_only_for_custom_designs(
    scenario_factory, deps
):
    """The image section only shows for a custom design, and Done asks for it."""
    dump_channel(deps)
    scenario = await welcome.open_card(scenario_factory, "pt-br")
    await scenario.select_option("custom_only", target="welcome_design")

    await scenario.click("done")
    scenario.expect_error(_required_fields())

    await scenario.click("customize:image")
    await scenario.submit_file_upload(filename="banner.png", content=b"\x89PNG-fake")
    await scenario.click("done")
    scenario.expect_step("confirm")
    await scenario.finish()


@pytest.mark.parametrize(
    "upload",
    [
        {"size": 11 * 1024 * 1024},
        {"width": 5000, "height": 5000},
        {"filename": "page.html", "content_type": "text/html"},
    ],
    ids=["too-heavy", "too-many-pixels", "not-a-picture"],
)
async def test_a_file_the_banner_would_refuse_is_told_and_never_kept(
    scenario_factory, deps, upload
):
    """The welcome banner draws only a PNG, JPG, GIF or WEBP of up to 10 MB and
    4096 x 4096 pixels: any other file is refused on a message of its own, is
    never re-uploaded to the dump channel, and the card stays as it was."""
    dumped = dump_channel(deps)
    scenario = await welcome.open_card(scenario_factory, "pt-br")
    await scenario.select_option("custom_only", target="welcome_design")
    await scenario.click("customize:image")
    before = dict(scenario.card_state)

    await scenario.submit_file_upload(**upload)

    scenario.expect_error(ml("errors.image_not_accepted.title", "pt-br"))
    assert dumped.sent == [], "a refused file never reaches the dump channel"
    assert scenario.card_state == before
    scenario.expect_step("welcome_config")

    await scenario.click("done")
    scenario.expect_error(_required_fields())

    await scenario.click("customize:image")
    await scenario.submit_file_upload(filename="banner.png")
    assert dumped.sent and UPLOADED_URL in scenario.card_state.values()
    await scenario.finish()


async def test_the_preview_walks_through_every_written_message():
    """The preview renders the message as it will arrive, and the button moves
    to the next of the three written examples."""
    pages = await welcome_preview_pages(
        _member(), ["Oi {user}!", "Olha quem chegou", "Chegou mais alguém!"], SETTINGS
    )
    view = MessagePreviewView(pages, "pt-br")

    first = view.page
    await view.next_message.callback(_pressed())
    second = view.page

    assert len(pages) == 3
    assert first.title == SETTINGS.title
    assert "Oi <@!555>" in first.description
    assert "Olha quem chegou" in second.description
    assert first.image.url == SETTINGS.custom_image


async def test_the_next_button_never_redraws_the_banner(monkeypatch):
    """Broke as: Next awaited create_banner before answering the interaction,
    and Discord gives three seconds while the repo's own PREVIEW_WAIT_SECONDS
    records that the render takes eight."""
    pages = await welcome_preview_pages(
        _member(), ["Oi {user}!", "Olha quem chegou"], SETTINGS
    )
    view = MessagePreviewView(pages, "pt-br")
    drawn = []
    monkeypatch.setattr(
        welcome_service, "create_banner", lambda *args, **kwargs: drawn.append(args)
    )

    await view.next_message.callback(_pressed())

    assert drawn == []
    assert view.page is pages[1]


async def test_a_drawn_design_previews_every_message_over_one_banner(monkeypatch):
    """The preview keeps the dump channel: its Next button edits the message,
    and an attached banner would have to travel again on every edit. Every
    page is the same banner, so it is drawn and uploaded once."""
    banner = AsyncMock(return_value=welcome.PREVIEW_URL)
    monkeypatch.setattr(welcome_service, "create_banner", banner)

    pages = await welcome_preview_pages(
        _member(),
        ["Oi {user}!", "Olha quem chegou", "Chegou mais alguém!"],
        replace(SETTINGS, design="server_blur"),
    )

    assert [page.image.url for page in pages] == [welcome.PREVIEW_URL] * 3
    assert banner.await_count == 1
    assert pages[0].title == SETTINGS.title


async def test_the_panel_edits_the_messages_on_the_card_and_saves_them_on_confirm(
    scenario_factory, deps
):
    """Step 52 round 3: a welcome keeps Keiko's texts until the admin picks their
    own; the messages' Edit on the panel opens the card (their select lives there),
    Personalizado opens their own screen, starting from Keiko's texts, a title typed
    in its modal stays a draft while the screen is open, and Confirm saves it with
    the custom mode."""
    from tests.behavioral.flows.common import open_manager

    def seed(deps):
        welcome.seed_document(deps, welcome.FORM, welcome.ENABLED)

    with welcome.banner_stub():
        scenario = await open_manager(
            scenario_factory, deps, "pt-br", welcome.FORM, seed
        )
        await scenario.click("section:welcome_config/messages")
        await welcome.open_title(scenario)
        await scenario.submit_modal({welcome.TITLE_FIELD["pt-br"]: "Oi, {user}!"})
        stored = scenario.get_persisted(
            "guild", welcome.FORM, {"guild_id": welcome.GUILD_ID}
        )
        assert stored["welcome_messages_title"] == "Um novo membro chegou! 🎉"
        await scenario.click("back")
        await scenario.click("done")

    saved = scenario.get_persisted(
        "guild", welcome.FORM, {"guild_id": welcome.GUILD_ID}
    )
    assert saved["welcome_messages_title"] == "Oi, {user}!"
    assert saved["welcome_messages_mode"] == "custom"
    assert saved["welcome_messages"]["values"] == [
        "Boas-vindas ao {servidor}, {usuario}!",
        "Olha quem chegou! {usuario}",
        "{usuario} acabou de chegar!",
    ], "Personalizado starts from Keiko's messages"
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_each_welcome_text_opens_a_modal_titled_for_it_that_says_what_it_fills(
    scenario_factory, locale
):
    """Broke as: the title's and the footer's modals were both titled "Mensagem de
    Boas-Vindas" like a message's, the title typed in a paragraph box, the title and
    the footer said nothing of the variables a member's welcome fills, and a
    message's line named {server} and {member_count} with no meaning. Shared
    behaviour: the modal a `messages` section's part opens (`_message_modal` in
    `configuration_card.py`). Consumer that exposed it: welcome_messages (step 52
    round 3 critic, M11 and N12). Guaranteed: the title, a message and the footer
    each open a modal titled for what it edits, the title types one line, and each
    field's line under its label says which variables it fills and what each one
    is."""
    with welcome.banner_stub():
        scenario = await welcome.open_card(scenario_factory, locale)
        await welcome.open_title(scenario)
        titled = scenario.pending_modal.title
        [title] = scenario.pending_modal.children
        scenario.dismiss_modal()
        await scenario.click("customize:messages$0")
        message_titled = scenario.pending_modal.title
        [message] = scenario.pending_modal.children
        scenario.dismiss_modal()
        await scenario.click("customize:messages$footer")
        footer_titled = scenario.pending_modal.title
        [footer] = scenario.pending_modal.children
        await scenario.finish()

    assert len({titled, message_titled, footer_titled}) == 3
    assert title.component.style == discord.TextStyle.short
    variables = [spelt(name, locale) for name in ("user", "server", "member_count")]
    assert all(f"{name}:" in message.description for name in variables)
    user = spelt("user", locale)
    assert user in title.description and user in footer.description
