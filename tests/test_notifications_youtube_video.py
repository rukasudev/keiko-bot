"""The admin's YouTube message is printed as typed, apart from its two placeholders.

Reported in the v1 review (3.2): `parse_streamer_message` ran `str.format` over the
template an admin types. A width specifier such as `{youtuber:>999999999}` made the
process allocate gigabytes on a 3.6 GB VPS, and the Preview button made that one click
for any admin of any server; attributes (`{youtuber.__class__}`) and indexes
(`{video_link[0]}`) were evaluated too, and a placeholder it did not know made the real
announcement raise instead of posting.

Found during the PR review: the fix copied the Twitch renderer under the same name, and
both decided whether a link was present ignoring case while replacing only the lowercase
placeholder, so `{VIDEO_LINK}` stopped the link from being added and was never replaced.

Shared behaviour: the renderer behind both the announcement and the Preview, now the one
`fill_placeholders` the Twitch notifier uses too.
Exposed by: any server admin, since anyone can create a server and add Keiko.

Guaranteed: only `{youtuber}` and `{video_link}` are replaced, everything else stays as
typed, the link is added whenever `{video_link}` itself is missing, and a message is never
longer than the template, the two values and that link.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.commands.youtube.service import (
    compose_notification_message,
    create_video_notification_embed,
    parse_streamer_message,
    send_notification_preview,
)
from app.core.design import platform_colour
from app.core.utils import ml
from tests.helpers.templates import spelt

pytestmark = [pytest.mark.unit, pytest.mark.regression]

LINK = "https://www.youtube.com/watch?v=video-1"
WIDTH = "{youtuber:>100000}"


@pytest.mark.parametrize(
    "template",
    [
        WIDTH,
        "{video_link:^100000}",
        "{youtuber.__class__}",
        "{video_link[0]}",
        "{{literal}}",
        "{VIDEO_LINK}",
        "{unknown}",
    ],
    ids=[
        "width",
        "centered-width",
        "attribute",
        "index",
        "doubled-braces",
        "capitalised-placeholder",
        "unknown-placeholder",
    ],
)
def test_anything_but_the_two_placeholders_stays_as_typed(template):
    message = parse_streamer_message(template, "pewdiepie", LINK)

    assert message.startswith(template)
    assert len(message) <= len(template) + len("\n") + len(LINK)


def test_the_two_placeholders_are_still_filled():
    message = parse_streamer_message(
        "{youtuber} posted: {video_link}", "pewdiepie", LINK
    )

    assert message == f"pewdiepie posted: {LINK}"


def test_the_link_is_still_added_when_the_template_has_none():
    assert (
        parse_streamer_message("New video!", "pewdiepie", LINK) == f"New video!\n{LINK}"
    )


def test_a_capitalised_placeholder_is_printed_as_typed_and_the_link_still_added():
    message = parse_streamer_message("{VIDEO_LINK}", "pewdiepie", LINK)

    assert message == f"{{VIDEO_LINK}}\n{LINK}"


def test_the_announcement_of_a_width_specifier_stays_small():
    notice = {"notification_messages": WIDTH}

    message = compose_notification_message(notice, "pewdiepie", "video-1", "en-us")

    assert message == f"{WIDTH}\n{LINK}"


def test_a_notice_that_keeps_the_default_posts_keiko_s_message():
    """Step 52 round 3: Padrão do Keiko posts Keiko's message, in the server's
    language, with the video's link added."""
    notice = {"notification_messages": [WIDTH], "notification_messages_mode": "default"}

    message = compose_notification_message(notice, "pewdiepie", "video-1", "pt-br")

    assert message == f"pewdiepie acabou de postar um novo vídeo!\n{LINK}"


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
def test_keiko_s_default_names_the_link_it_posts(locale):
    """Broke as: the card showed Keiko's video message with no link while the notice
    it posts carries one, the code adding it after the message (step 52 round 4,
    Y-2; the live notices' default names its link).

    Guaranteed: Keiko's default names `{video_link}` where the notice puts it, so the
    card shows what Keiko posts, and the posted message is the one it was (the test
    above)."""
    default = ml("notifications_youtube_video.ui.announcement.message", locale)
    notice = {"notification_messages_mode": "default"}

    message = compose_notification_message(notice, "pewdiepie", "video-1", locale)

    assert spelt("video_link", locale) in default
    assert message.count(LINK) == 1 and message.endswith(f"\n{LINK}")


async def test_the_preview_of_a_width_specifier_stays_small(deps, monkeypatch):
    """The Preview button is the path that made it one click."""
    monkeypatch.setattr(deps.youtube, "get_channel_by_handle", lambda _name: None)
    interaction = MagicMock()
    interaction.locale = "en-US"
    interaction.followup.send = AsyncMock()

    await send_notification_preview(
        interaction,
        [
            {"key": "youtuber", "value": "pewdiepie"},
            {"key": "notification_messages", "value": WIDTH},
        ],
    )

    content = interaction.followup.send.await_args.kwargs["content"]
    assert content == f"{WIDTH}\nhttps://www.youtube.com/@pewdiepie"


VIDEO = {
    "title": "New video",
    "description": "What happened today",
    "tags": ["vlog", "dog"],
}


CHANNEL = {"description": "A channel", "thumbnails": {}}


def field_names(embed):
    return [field.name for field in embed.fields]


@pytest.mark.parametrize(
    "locale,names",
    [("en-us", ["Description", "Tags"]), ("pt-br", ["Descrição", "Tags"])],
)
def test_a_video_notice_names_its_fields_in_the_servers_language(locale, names):
    """A live or video notice names its fields in the language of the server it reaches.

    Reported in the v1 review of the loop and runtime PR: once the Twitch status footer came
    from the language files, four field names were still English written in Python: the
    Twitch notice's "Game" and "Streamer", the YouTube notice's "Description" and "Tags".

    Guaranteed: the field names come from the `announcement.fields` of its copy in the
    locale the notice is written in, both locales carry them, and English reads as before.
    """
    embed = create_video_notification_embed("video-1", VIDEO, CHANNEL, locale)

    assert field_names(embed) == names


@pytest.mark.behavioral
@pytest.mark.shared_contract("fan_out")
async def test_a_channel_saved_by_the_old_pause_still_gets_its_video_notice(deps):
    """N1 (round 3) took the per-item pause off: an item a dev panel saved with
    `enabled: false` gets the video notice like any other, the field ignored."""
    from app.commands.youtube.service import VideoAnnouncement, announce_video
    from tests.generators.moderations import recorded_server
    from tests.mocks import create_guild

    first = create_guild(id=5001, channels=["videos"])
    second = create_guild(id=5002, channels=["videos"])
    known = {first.id: first, second.id: second}
    deps.bot.get_guild = lambda guild_id: known.get(int(guild_id))
    for guild_id in known:
        recorded_server(deps.mongo_client, guild_id)

    def follower(guild, enabled):
        item = {
            "youtuber": {"value": "pewdiepie"},
            "channel": {"value": str(guild.text_channels[0].id)},
            "notification_messages": {"value": "{youtuber} posted {video_link}"},
        }
        if enabled is not None:
            item["enabled"] = enabled
        return {"guild_id": str(guild.id), "notifications": {"values": [item]}}

    announcement = VideoAnnouncement(
        video={"id": "video-1", "snippet": {"title": "A new video"}},
        channel={"title": "PewDiePie"},
        youtuber="pewdiepie",
        followers=[follower(first, None), follower(second, False)],
    )

    await announce_video(announcement)

    assert len(first.text_channels[0]._sent_messages) == 1
    assert len(second.text_channels[0]._sent_messages) == 1


async def posted_video_notice(deps):
    """The notice of a new video of pewdiepie, posted in the one server that follows
    the channel with the message "{youtuber} posted {video_link}"."""
    from app.commands.youtube.service import VideoAnnouncement, announce_video
    from tests.generators.moderations import recorded_server
    from tests.mocks import create_guild

    guild = create_guild(id=5001, channels=["videos"])
    deps.bot.get_guild = lambda guild_id: guild if int(guild_id) == guild.id else None
    recorded_server(deps.mongo_client, guild.id, language="en-us")
    item = {
        "youtuber": {"value": "pewdiepie"},
        "channel": {"value": str(guild.text_channels[0].id)},
        "notification_messages": {"value": "{youtuber} posted {video_link}"},
    }

    await announce_video(
        VideoAnnouncement(
            video={"id": "video-1", "snippet": {"title": "A new video"}},
            channel={"title": "PewDiePie", "customUrl": "@pewdiepie"},
            youtuber="pewdiepie",
            followers=[
                {"guild_id": str(guild.id), "notifications": {"values": [item]}}
            ],
        )
    )

    [notice] = guild.text_channels[0].get_all_messages()
    return notice


@pytest.mark.behavioral
async def test_a_video_notice_names_its_channel_beside_youtubes_logo_over_a_watch_button(
    deps,
):
    """The video notice is YouTube's red, names the channel above the video's title
    beside YouTube's own logo, sent along as a file, and ends with a link button that
    opens the video."""
    from pathlib import Path

    from app.constants import Style
    from app.core.utils import ml

    notice = await posted_video_notice(deps)

    embed = notice.embeds[0]
    [logo] = notice.attachments
    assert notice.content.startswith("PewDiePie posted"), (
        "the channel as YouTube shows it"
    )
    assert embed.colour.value == int(platform_colour("youtube"), 16)
    assert (embed.author.name, embed.author.url, embed.author.icon_url) == (
        "PewDiePie",
        "https://www.youtube.com/@pewdiepie",
        f"attachment://{logo.filename}",
    )
    assert Path(logo.fp.name) == Style.PLATFORM_LOGOS_ROOT / "youtube.png"
    [button] = notice.view.children
    watch = ml("notifications_youtube_video.ui.buttons.watch.label", "en-us")
    assert (button.label, button.url) == (watch, LINK)


@pytest.mark.behavioral
@pytest.mark.parametrize(("drawn", "invited"), [(0.05, True), (0.5, False)])
async def test_now_and_then_a_video_notice_carries_keikos_invite_beside_its_watch_button(
    deps, monkeypatch, drawn, invited
):
    """About one video notice in ten carries Adicionar o Keiko after the watch button,
    counting YouTube as its place; the others carry the watch button alone."""
    import random

    from app.constants import Commands
    from app.core.utils import invite_url

    monkeypatch.setattr(Commands, "INVITE_NOTICE_CHANCE", 0.1)
    monkeypatch.setattr(random, "random", lambda: drawn)

    notice = await posted_video_notice(deps)

    invite = (ml("buttons.invite.label", "en-us"), invite_url("notice-youtube"))
    shown = [(button.label, button.url) for button in notice.view.children]
    assert shown[0][1] == LINK
    assert shown[1:] == ([invite] if invited else [])


CHANNEL = {"title": "PewDiePie", "customUrl": "@pewdiepie"}


async def test_a_preview_names_the_channel_as_youtube_shows_it(deps, monkeypatch):
    """Broke as: `{youtuber}` filled the channel's handle, "pewdiepie", while the
    screen that explains it says it is the channel's name, "PewDiePie" on YouTube.
    Shared behaviour: the video notice's message and its Preview
    (`parse_streamer_message` over the channel `prepare_video_announcement` and the
    Preview already read). Consumer that exposed it: notifications_youtube_video
    (step 52 round 3 critic, M7). Guaranteed: the Preview fills `{youtuber}` with
    the channel's name as YouTube shows it, the handle only when YouTube shows
    none."""
    channel = {"snippet": CHANNEL, "contentDetails": {}}
    monkeypatch.setattr(deps.youtube, "get_channel_by_handle", lambda _name: channel)
    interaction = MagicMock()
    interaction.locale = "en-US"
    interaction.followup.send = AsyncMock()

    await send_notification_preview(
        interaction,
        [
            {"key": "youtuber", "value": "pewdiepie"},
            {"key": "notification_messages", "value": "{youtuber} posted"},
        ],
    )

    content = interaction.followup.send.await_args.kwargs["content"]
    assert content.startswith("PewDiePie posted")
