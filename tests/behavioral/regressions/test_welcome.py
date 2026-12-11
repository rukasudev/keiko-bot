"""Welcome messages (`welcome_messages`): the design gallery shows light examples and
downloads nothing from outside Discord, and a banner is drawn, sent and counted correctly
whatever fails."""

import asyncio
import os
import socket
import threading
import time
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlparse

import discord
import pytest
import requests
from PIL import Image, ImageDraw, ImageFont

from app.commands.welcome import service as welcome_messages
from app.constants import Commands, DBConfigs
from app.core import images
from app.core.design import colour
from app.core.utils import ml
from app.ui.embed import standard_footer
from tests.helpers.components import card_texts
from tests.mocks import create_member
from tests.mocks.web import DISCORD_HOSTS, FakeWeb, png

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]

REAL_CREATE_BANNER = welcome_messages.create_banner
REAL_DRAW_BANNER = welcome_messages.draw_banner
REAL_UPLOAD_ASSET = images.upload_asset
UPLOADED_URL = "https://cdn.discordapp.com/attachments/999/1/uploaded.png"
DESIGNS = ["server_blur", "custom_blur", "custom_only"]
DISCORD_EMBED_LIMIT_BYTES = 8 * 1024 * 1024
EXPIRED = "https://cdn.discordapp.com/attachments/1/2/background.png?ex=69d5b0af&is=69d45f2f&hm=abc&"
REFRESHED = "https://cdn.discordapp.com/attachments/1/2/background.png?ex=7fffffff&is=7ffe0000&hm=def&"
GRAY_BACKGROUND = "https://cdn.discordapp.com/attachments/1/2/gray.png"


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(requests, "get", fake.get)
    return fake


@pytest.fixture
def real_banners(monkeypatch):
    monkeypatch.setattr(welcome_messages, "create_banner", REAL_CREATE_BANNER)
    monkeypatch.setattr(welcome_messages, "draw_banner", REAL_DRAW_BANNER)
    monkeypatch.setattr(images, "upload_asset", REAL_UPLOAD_ASSET)


@pytest.fixture
def dump_channel(bot):
    channel = bot.get_channel.return_value
    channel.send = AsyncMock(
        return_value=SimpleNamespace(attachments=[SimpleNamespace(url=UPLOADED_URL)])
    )
    return channel


def _newcomer(guild, member_id):
    member = create_member(guild, id=member_id, name="NewUser")
    member._user = MagicMock()
    member._user.id = member_id
    return member


def _attached_banner(channel):
    """The banner file the last welcome carried, checked to be the one its embed shows."""
    banner = channel._send.await_args.kwargs.get("file")
    assert banner is not None, "the welcome carried no banner"
    assert channel.get_last_embed().image.url == f"attachment://{banner.filename}"
    assert (
        Image.open(BytesIO(banner.fp.getvalue())).size == Commands.WELCOME_BANNER_SIZE
    )
    return banner


def _recorded_outcomes(monkeypatch):
    """The outcome of every delivery `analytics.record_value` is told about."""
    from app.core import analytics

    recorded = []
    monkeypatch.setattr(
        analytics,
        "record_value",
        lambda guild_id, feature, outcome="ok": recorded.append(outcome),
    )
    return recorded


def _welcome(channel, design, custom_image=None):
    config = {
        "welcome_messages_channel": {"values": str(channel.id)},
        "welcome_messages": {"values": "Welcome {user}!"},
        "welcome_messages_title": "Welcome!",
        "welcome_messages_footer": "Enjoy!",
        "welcome_design": design,
    }
    if custom_image:
        config["welcome_custom_image"] = custom_image
    return config


def _white_pixels(picture):
    """Where `picture` is pure white, as (x, y) points."""
    rgb = picture.convert("RGB")
    data = rgb.tobytes()
    return {
        (index // 3 % rgb.width, index // 3 // rgb.width)
        for index in range(0, len(data), 3)
        if data[index : index + 3] == b"\xff\xff\xff"
    }


def _paints_an_empty_box(banner, font):
    """Whether `banner` holds the white box `font` paints for a character it lacks."""
    missing = DBConfigs.IMAGE_UNMAPPED_CHARACTER
    box = Image.new("L", font.getbbox(missing)[2:])
    ImageDraw.Draw(box).text((0, 0), missing, font=font, fill=255)
    outline = sorted(_white_pixels(box))
    first_x, first_y = outline[0]
    white = _white_pixels(banner)
    return any(
        all(
            (x + offset_x - first_x, y + offset_y - first_y) in white
            for offset_x, offset_y in outline
        )
        for x, y in white
    )


def _holds_colour(banner):
    """Whether any pixel of `banner` is coloured rather than a grey."""
    return banner.convert("RGB").convert("HSV").getchannel("S").getextrema()[1] > 64


@contextmanager
def silent_server():
    """A host that accepts the connection and never says a word."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    accepted = []

    def serve():
        while True:
            try:
                accepted.append(listener.accept()[0])
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()
    try:
        yield listener.getsockname()[1]
    finally:
        listener.close()
        for connection in accepted:
            connection.close()


async def test_the_custom_image_example_is_a_light_file_discord_serves_itself(
    deps, guild, dump_channel, real_banners, web
):
    """The gallery's examples are light files Discord serves itself.

    What broke (found on the local bot and in production data, 2026-09-14):

    - the "custom image only" example was a 28.3 MB, 273-frame gif on i.ibb.co that
      Discord fetched for every admin who opened the gallery: slow, and at times
      "image not found";
    - the "custom with blur" example downloaded a 1 MB gif from the same host (about
      5 s) to use its first frame, and the previews were drawn one after the other;
    - a server without an icon took its background from i.sstatic.net, which
      answers 403 to every client, so the banner could not be drawn;
    - a custom background is saved as a Discord attachment link, which stops
      downloading 24 hours after it was signed, so `custom_blur` banners failed;
    - every member's banner was posted to the dump channel first, to get a URL to
      embed, so that one channel's rate limit capped the welcomes of every server
      at once (roadmap #39).

    Shared behaviour: `draw_banner`, `create_banner`, `generate_design_previews`,
    image downloads and dump channel uploads. Consumers: the welcome setup gallery,
    the welcome preview and every member joining a server with welcome messages.
    Guaranteed: the gallery shows every example without downloading from outside
    Discord, and a member always gets a banner, attached to the welcome itself.
    """
    member = _newcomer(guild, 7001)

    first = await welcome_messages.generate_design_previews(member, DESIGNS, "Welcome")
    second = await welcome_messages.generate_design_previews(member, DESIGNS, "Welcome")

    assert urlparse(first["custom_only"]).hostname in DISCORD_HOSTS
    assert second["custom_only"] == first["custom_only"]
    for locale in ("pt-br", "en-us"):
        example = f"app/assets/welcome/custom_only_preview.{locale}.gif"
        assert os.path.getsize(example) < DISCORD_EMBED_LIMIT_BYTES
    gif_uploads = [
        call
        for call in dump_channel.send.await_args_list
        if str(getattr(call.kwargs.get("file"), "filename", "")).endswith(".gif")
    ]
    assert len(gif_uploads) <= 1, "the example is uploaded once and reused"


async def test_the_gallery_downloads_nothing_from_outside_discord(
    deps, guild, dump_channel, real_banners, web
):
    member = _newcomer(guild, 7002)

    previews = await welcome_messages.generate_design_previews(
        member, DESIGNS, "Welcome"
    )

    outside = [
        url for url in web.requested if urlparse(url).hostname not in DISCORD_HOSTS
    ]
    assert outside == []
    assert set(previews) == {"server_blur", "custom_blur", "custom_only"}


async def test_the_previews_are_drawn_at_the_same_time(
    deps, guild, dump_channel, monkeypatch, web
):
    running = 0
    peak = 0

    async def slow_banner(*args, **kwargs):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return UPLOADED_URL

    monkeypatch.setattr(welcome_messages, "create_banner", slow_banner)

    await welcome_messages.generate_design_previews(
        _newcomer(guild, 7003), DESIGNS, "Welcome"
    )

    assert peak == 2, "the server and blur banners wait for each other"


async def test_a_server_without_an_icon_still_gets_a_banner(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, monkeypatch
):
    monkeypatch.setattr(type(guild), "icon", property(lambda self: None))
    mock_cache.return_value = _welcome(channel, "server_blur")

    await welcome_messages.send_welcome_message(_newcomer(guild, 7004))

    channel.assert_message_sent()
    assert _attached_banner(channel).filename == Commands.WELCOME_BANNER_FILENAME


async def test_an_expired_custom_background_is_refreshed_before_drawing(
    deps, guild, bot, channel, dump_channel, real_banners, web, mock_cache
):
    web.answers[EXPIRED] = 404
    bot.http.request = AsyncMock(
        return_value={"refreshed_urls": [{"original": EXPIRED, "refreshed": REFRESHED}]}
    )
    mock_cache.return_value = _welcome(channel, "custom_blur", EXPIRED)

    await welcome_messages.send_welcome_message(_newcomer(guild, 7005))

    channel.assert_message_sent()
    assert REFRESHED in web.requested


async def test_a_background_that_cannot_be_downloaded_still_gets_a_banner(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache
):
    mock_cache.return_value = _welcome(
        channel, "custom_blur", "https://example.com/gone.png"
    )

    await welcome_messages.send_welcome_message(_newcomer(guild, 7006))

    channel.assert_message_sent()
    assert _attached_banner(channel).filename == Commands.WELCOME_BANNER_FILENAME


async def test_a_banner_drawn_plain_says_so_where_it_can_be_counted(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, monkeypatch
):
    """A server whose design stopped being drawn must not read as a healthy one.

    The member still gets a welcome, so the only place the degradation can show
    is the value it records: a warning inside a listener never reaches a channel.
    """
    from app.core import analytics

    recorded = []
    monkeypatch.setattr(
        analytics,
        "record_value",
        lambda guild_id, feature, outcome="ok": recorded.append(outcome),
    )
    mock_cache.return_value = _welcome(
        channel, "custom_blur", "https://example.com/gone.png"
    )

    await welcome_messages.send_welcome_message(_newcomer(guild, 7007))

    channel.assert_message_sent()
    assert recorded == ["plain_background"], "the delivery says it was degraded"


async def test_a_welcome_carries_its_banner_as_an_attachment(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache
):
    mock_cache.return_value = _welcome(channel, "server_blur")

    await welcome_messages.send_welcome_message(_newcomer(guild, 7008))

    banner = channel._send.await_args.kwargs.get("file")
    assert banner is not None, "the banner went through the dump channel"
    assert _attached_banner(channel).filename == Commands.WELCOME_BANNER_FILENAME
    assert dump_channel.send.await_count == 0, "a member join posts nothing there"


async def test_a_channel_that_refuses_files_still_gets_the_banner_by_link(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, monkeypatch
):
    """Broke as: once the banner travelled as an attachment, a welcome channel that
    denies Keiko Attach Files answered 403 on every join, where it used to show the
    banner from the dump channel. That channel keeps the link, and the delivery
    says so where it can be counted."""
    recorded = _recorded_outcomes(monkeypatch)
    channel.denied.add("attach_files")
    mock_cache.return_value = _welcome(channel, "server_blur")

    await welcome_messages.send_welcome_message(_newcomer(guild, 7009))

    assert channel._send.await_args.kwargs.get("file") is None
    assert channel.get_last_embed().image.url == UPLOADED_URL
    assert recorded == ["no_attach_files"]


async def test_a_custom_image_welcome_is_never_counted_as_a_linked_banner(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, monkeypatch
):
    """Broke as: a "custom image only" welcome in a channel that refuses files was
    counted as `no_attach_files`, though that design draws no banner and attaches
    nothing: it shows the admin's own picture by its link either way."""
    recorded = _recorded_outcomes(monkeypatch)
    channel.denied.add("attach_files")
    mock_cache.return_value = _welcome(channel, "custom_only", REFRESHED)

    await welcome_messages.send_welcome_message(_newcomer(guild, 7010))

    assert recorded == ["ok"]


async def test_a_plain_background_is_counted_before_a_banner_sent_by_link(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, monkeypatch
):
    """Broke as: a banner drawn plain in a channel that refuses files was counted
    only as `no_attach_files`, hiding the design that stopped being drawn."""
    recorded = _recorded_outcomes(monkeypatch)
    channel.denied.add("attach_files")
    mock_cache.return_value = _welcome(
        channel, "custom_blur", "https://example.com/gone.png"
    )

    await welcome_messages.send_welcome_message(_newcomer(guild, 7011))

    assert recorded == ["plain_background"]


async def test_a_refused_background_says_why_in_the_log(
    deps, guild, channel, dump_channel, real_banners, web, mock_cache, caplog
):
    """Broke as: a background refused by the image bounds logged only
    `ImageRefused`, so the log never said whether it was the type, the size or
    the pixels."""
    page = "https://cdn.discordapp.com/attachments/1/2/not-a-picture.png"
    web.serve(page, b"<html>gone</html>", content_type="text/html")
    mock_cache.return_value = _welcome(channel, "custom_blur", page)

    await welcome_messages.send_welcome_message(_newcomer(guild, 7012))

    assert "text/html is not a picture" in caplog.text


def test_a_download_from_a_host_that_never_answers_gives_up(monkeypatch):
    from app.constants import DBConfigs
    from app.core import images

    monkeypatch.setattr(DBConfigs, "IMAGE_DOWNLOAD_TIMEOUT_SECONDS", 0.2)
    with silent_server() as port:
        started = time.monotonic()
        with pytest.raises(requests.RequestException):
            images.download_image(f"http://127.0.0.1:{port}/avatar.png")
        assert time.monotonic() - started < 2


def test_the_downloaded_image_cache_is_bounded(monkeypatch, web):
    from app.constants import DBConfigs
    from app.core import images

    for index in range(DBConfigs.IMAGE_CACHE_SIZE + 5):
        images.download_image(f"https://cdn.discordapp.com/avatars/{index}/bounded.png")

    assert images.download_image.cache_info().currsize <= DBConfigs.IMAGE_CACHE_SIZE


@pytest.mark.parametrize("locale", ["en-us", "pt-br"])
async def test_a_banner_drawn_before_the_title_is_written_reads_the_welcome_copy(
    deps, guild, dump_channel, real_banners, web, monkeypatch, locale
):
    """Broke as: the design gallery an admin sees before writing a title drew
    "WELCOME", a word written in `app/commands/welcome/service.py`, so no copy
    file held it and no locale could word it. Shared behaviour: the banner
    drawing (`generate_design_previews`, `create_banner`, `draw_banner`).
    Consumer that exposed it: the welcome setup gallery
    (`WelcomeMessagesFeature.previews_for`). Guaranteed: a banner drawn without
    the admin's title paints Keiko's default title, `ui.announcement.defaults.title`
    of the welcome copy (the title the card shows, D268), in the admin's language,
    as the copy words it.
    """
    import i18n as python_i18n

    from app.core import i18n
    from app.forms.features.feature import OpenContext

    key = "welcome_messages.ui.announcement.defaults.title"
    written = i18n.keys(locale).get(key)
    painted = []
    paint = welcome_messages._paint_banner

    def recorded(background, overlay, title, username, server):
        painted.append(title)
        return paint(background, overlay, title, username, server)

    monkeypatch.setattr(welcome_messages, "_paint_banner", recorded)
    python_i18n.add_translation(key, "Oi, gente", locale=locale)
    member = _newcomer(guild, 7013)
    try:
        await welcome_messages.FEATURE.previews_for(
            {}, OpenContext(str(guild.id), str(member.id), locale, guild, member)
        )
    finally:
        if written is None:
            python_i18n.translations.container.get(locale, {}).pop(key, None)
        else:
            python_i18n.add_translation(key, written, locale=locale)

    assert painted and set(painted) == {"OI, GENTE"}
    assert isinstance(written, str) and written, f"the welcome copy writes no {key}"


@pytest.mark.parametrize("locale", ["en-us", "pt-br"])
@pytest.mark.parametrize("emoji_font", ["installed", "missing"])
async def test_an_emoji_on_a_banner_is_drawn_in_colour_never_as_an_empty_box(
    deps,
    guild,
    channel,
    dump_channel,
    real_banners,
    web,
    mock_cache,
    monkeypatch,
    locale,
    emoji_font,
):
    """Broke as: the banner drew its title with Poppins, which holds no emoji, so
    every server on Keiko's default title ("Um novo membro chegou! 🎉") got an
    empty box where the 🎉 should be, and so did any emoji an admin typed.
    Shared behaviour: the text drawn on a picture (`emoji_text` in
    `app/core/images.py`). Consumer that exposed it: every member joining a
    server with welcome messages. Guaranteed: a character the banner's font
    cannot draw is drawn in colour by an emoji font when the machine has one,
    and left out when it has none, never painted as the font's empty box.
    """
    if emoji_font == "missing":
        monkeypatch.setattr(DBConfigs, "IMAGE_EMOJI_FONTS", ())
    installed = any(os.path.exists(path) for path, _size in DBConfigs.IMAGE_EMOJI_FONTS)
    title = ml("welcome_messages.ui.announcement.defaults.title", locale)
    member = _newcomer(guild, 7014)
    web.serve(GRAY_BACKGROUND, png(color="gray"))
    avatar = member.display_avatar.with_size(Commands.WELCOME_AVATAR_SIZE).url
    web.serve(avatar, png(color="gray"))
    mock_cache.return_value = {
        **_welcome(channel, "custom_blur", GRAY_BACKGROUND),
        "welcome_messages_title": title,
    }

    await welcome_messages.send_welcome_message(member)

    banner = Image.open(BytesIO(_attached_banner(channel).fp.getvalue()))
    font = ImageFont.truetype(
        Commands.WELCOME_BANNER_FONT, Commands.WELCOME_BANNER_FONT_SIZE
    )
    assert not _paints_an_empty_box(banner, font), "a character drawn as a box"
    assert _holds_colour(banner) == installed, "the emoji in colour iff a font has it"


@pytest.mark.parametrize("design", ["custom_blur", "custom_only"])
async def test_the_step_preview_waits_for_the_picture_its_design_is_drawn_from(
    scenario_factory, deps, monkeypatch, design
):
    """Broke as: the owner's mark (step 52 round 5, v12): on the setup's step,
    Pré-visualizar with a custom banner design and no picture sent yet previewed
    the server's icon banner, a design the admin had not chosen. Shared behaviour:
    the card's Preview aside and the `required` keys of its `preview`
    (`preview_refusal`). Consumer that exposed it: welcome_messages. Guaranteed:
    while a custom design waits for its picture, Pré-visualizar draws nothing and
    tells the admin to send the custom image first; once it is sent, the preview
    is drawn from that picture, as the chosen design draws it."""
    from tests.behavioral.flows import common, welcome

    backgrounds = []

    async def banner(background, *_args, **_kwargs):
        backgrounds.append(background)
        return f"{welcome.PREVIEW_URL}?over={background}"

    common.dump_channel(deps)
    monkeypatch.setattr(welcome_messages, "create_banner", banner)
    scenario = await welcome.open_card(scenario_factory, "pt-br")
    await scenario.select_option(design, target="welcome_design")

    seen, drawn = len(scenario.outputs), len(backgrounds)
    await scenario.click("preview")
    told = [
        event
        for event in scenario.outputs[seen:]
        if event["actor"] == "bot" and event["kind"] != "defer"
    ]
    needs = ml("welcome_messages.ui.errors.preview_needs_image.message", "pt-br")
    assert [event.get("components_v2") for event in told] == [True]
    assert needs in card_texts(scenario.live_messages[-1].view)
    assert len(backgrounds) == drawn, "no banner drawn"

    await scenario.click("customize:image")
    await scenario.submit_file_upload(
        filename="custom-banner.png", content=b"\x89PNG-fake"
    )
    await scenario.click("preview")
    (preview,) = scenario.live_messages[-1].embeds[:1]
    assert common.UPLOADED_URL in preview.image.url
    await scenario.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_preview_that_waits_for_a_picture_answers_on_a_warning_card(
    scenario_factory, deps, locale
):
    """Broke as: the owner's mark (step 52 round 6, n04): Pré-visualizar with a
    custom banner design and no picture sent yet answered in a plain sentence, the
    one refusal of the setup that was not a card. Shared behaviour: the refusal of a
    card's Preview (`preview_refusal`, the form's `Aside` handler, `ShowError` as the
    adapter draws it). Consumer that exposed it: welcome_messages; the notices'
    cards refuse the same way. Guaranteed: the refusal is Keiko's warning card, alone
    on a message of its own: the yellow accent, the error's title under ⚠️, its
    message, a divider, then the report line; the card on screen stays as it was."""
    from tests.behavioral.flows import common, welcome

    common.dump_channel(deps)
    scenario = await welcome.open_card(scenario_factory, locale)
    await scenario.select_option("custom_only", target="welcome_design")
    card, seen = scenario.current_message, len(scenario.outputs)

    await scenario.click("preview")

    told = [
        event
        for event in scenario.outputs[seen:]
        if event["actor"] == "bot" and event["kind"] != "defer"
    ]
    assert len(told) == 1, scenario.transcript
    assert told[0].get("components_v2") and "content" not in told[0], told
    (frame,) = scenario.live_messages[-1].view.children
    assert isinstance(frame, discord.ui.Container)
    assert frame.accent_colour == discord.Colour(int(colour("warning"), 16))
    *body, divider, footer = frame.children
    error = "welcome_messages.ui.errors.preview_needs_image"
    assert [item.content for item in body] == [
        f"### ⚠️ {ml(f'{error}.title', locale)}",
        ml(f"{error}.message", locale),
    ]
    assert isinstance(divider, discord.ui.Separator)
    assert footer.content == f"-# {standard_footer(locale)}"
    assert scenario.current_message is card, "the card stays as it was"
