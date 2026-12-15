"""Welcome messages: the banner and message a new member gets, and their previews."""

import asyncio
import os
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from io import BytesIO
from typing import Any
from urllib.parse import urlparse

import discord
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app import logger
from app.constants import Commands as constants
from app.constants import FormConstants
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, cache, i18n, images, members
from app.core.commands import MemberJoined
from app.core.design import colour
from app.core.servers import server_language
from app.core.threads import to_thread
from app.core.utils import fill_placeholders, ml, split_messages, values_of
from app.exceptions import ErrorContext
from app.forms import document_values
from app.forms.features.feature import (
    AsideAction,
    GenericCogFeature,
    OpenContext,
    Opened,
)
from app.forms.form.components import Button
from app.forms.form.form_yaml import LOCALES
from app.ui.embed import announcement_embed, takes_files
from app.ui.message_preview import MessagePreviewView


@dataclass(frozen=True)
class WelcomeSettings:
    """The title, footer and design every welcome message of a server shares."""

    title: str
    footer: str
    design: str
    custom_image: str | None


def render_welcome_message(welcome_message: str, member: discord.Member) -> str:
    """A welcome template filled for a member, its mention added without `{user}`."""
    return fill_placeholders(
        welcome_message,
        {
            "server": member.guild.name,
            "member_count": str(member.guild.member_count),
            "user": f"<@!{member._user.id}>",
        },
        required="user",
    )


def parse_welcome_messages(welcome_messages: Any, member: discord.Member) -> str:
    """One of the saved welcome messages, picked at random and filled for `member`."""
    messages = split_messages(welcome_messages) or [""]

    return render_welcome_message(random.choice(messages), member)


def welcome_texts(saved: Mapping[str, Any], locale: str) -> tuple[str, list[str], str]:
    """The title, the messages and the footer a welcome posts: the server's own, or
    Keiko's in `locale` while the server keeps its default."""
    if saved.get("welcome_messages_mode") == "default":
        defaults = "welcome_messages.ui.announcement.defaults"
        return (
            ml(f"{defaults}.title", locale),
            split_messages(ml(f"{defaults}.description", locale)),
            ml(f"{defaults}.footer", locale),
        )

    return (
        str(saved.get("welcome_messages_title") or ""),
        split_messages(saved.get("welcome_messages")),
        str(saved.get("welcome_messages_footer") or ""),
    )


def welcome_settings(
    saved: Mapping[str, Any], title: str, footer: str
) -> WelcomeSettings:
    """The design every welcome of a server shares, with its `title` and `footer`."""
    return WelcomeSettings(
        title=title,
        footer=footer,
        design=saved.get("welcome_design", "server_blur"),
        custom_image=saved.get("welcome_custom_image"),
    )


async def greet(joined: MemberJoined) -> None:
    """Welcome the member who joined."""
    await send_welcome_message(joined.member)


async def preview_welcome(
    interaction: discord.Interaction, member: Any = None, channel: Any = None
) -> Any:
    """Post, for an operator, the server's welcome of `member` (the caller by
    default) in `channel` (the current one by default), Keiko's own while the server
    keeps none, pinging nobody; nothing is written and nothing is counted. Returns
    the message posted."""
    guild: Any = interaction.guild
    where: Any = channel or interaction.channel
    target: Any = member or interaction.user
    cogs = await cache.read_cog_data(guild.id, "welcome_messages")
    saved = dict(document_values(cogs)) if cogs else {}
    if not saved.get("welcome_messages"):
        saved["welcome_messages_mode"] = "default"
    locale = await server_language(str(guild.id))
    title, messages, footer = welcome_texts(saved, locale)
    embed, banner = await create_welcome_message(
        target,
        parse_welcome_messages(messages, target),
        welcome_settings(saved, title, footer),
        attach=takes_files(where),
    )
    files = {"file": banner} if banner is not None else {}
    return await where.send(
        embed=embed, allowed_mentions=discord.AllowedMentions.none(), **files
    )


async def send_welcome_message(member: discord.Member) -> None:
    """Welcome a member who just joined in the channel the server chose."""
    cogs = await cache.read_cog_data(member.guild.id, "welcome_messages")

    if cogs is None:
        return

    saved = document_values(cogs)
    channel_id = saved.get("welcome_messages_channel")
    keeps_default = saved.get("welcome_messages_mode") == "default"
    locale = await server_language(str(member.guild.id)) if keeps_default else ""
    title, welcome_messages, footer = welcome_texts(saved, locale)

    if not channel_id or not welcome_messages:
        return

    channel = member.guild.get_channel(int(channel_id))
    if channel is None or isinstance(
        channel, (discord.ForumChannel, discord.CategoryChannel)
    ):
        return

    settings = welcome_settings(saved, title, footer)
    welcome_message = parse_welcome_messages(welcome_messages, member)

    context = ErrorContext.from_member(
        flow="welcome_message",
        member=member,
        design=settings.design,
        custom_image=settings.custom_image[:100] if settings.custom_image else None,
    )

    drew_plain = False

    def plain_background() -> None:
        nonlocal drew_plain
        drew_plain = True

    attaches = takes_files(channel)
    linked = not attaches and not _custom_image_shown(settings)
    mentions = discord.AllowedMentions(everyone=False, roles=False, users=[member])
    try:
        embed_message, banner = await create_welcome_message(
            member,
            welcome_message,
            settings,
            on_plain_background=plain_background,
            attach=attaches,
        )
        if banner is None:
            await channel.send(embed=embed_message, allowed_mentions=mentions)
        else:
            await channel.send(
                embed=embed_message, file=banner, allowed_mentions=mentions
            )

        if drew_plain:
            outcome = "plain_background"
        else:
            outcome = "no_attach_files" if linked else "ok"
        analytics.record_value(member.guild.id, "welcome_messages", outcome=outcome)
    except discord.Forbidden as error:
        analytics.record_permission_failure(member.guild.id, "welcome_messages", error)
        raise
    except Exception as error:
        logger.error(
            f"Failed to send welcome message: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
            context=context,
            exc_info=True,
        )
        raise


async def generate_design_previews(
    member: discord.Member,
    designs: Sequence[str],
    title: str,
    background: str | None = None,
    *,
    locale: str = FormConstants.MEDIA_FALLBACK_LOCALE,
) -> dict[str, str]:
    """One preview url per design, drawn with `title` over `background` when sent,
    the custom image design's example in `locale`."""
    server_icon = str(member.guild.icon.url) if member.guild.icon else None

    def banner(background_url: str | None) -> Awaitable[str]:
        return create_banner(background_url, title, member)

    async def as_sent() -> str | None:
        return background

    generators: dict[str, Callable[[], Awaitable[str | None]]] = {
        "server_blur": lambda: banner(server_icon),
        "custom_blur": lambda: banner(
            background or "app/assets/welcome/custom_blur_preview.jpg"
        ),
        "custom_only": (
            as_sent
            if background
            else lambda: images.upload_asset(_custom_only_example(locale))
        ),
    }

    async def preview(key: str) -> tuple[str, str | None]:
        try:
            return key, await generators[key]()
        except Exception as error:
            logger.warn(f"Failed to generate preview for {key}: {error}")
            return key, None

    keys = [design for design in designs if design in generators]
    results = await asyncio.gather(*(preview(key) for key in keys))
    return {key: url for key, url in results if url}


async def create_welcome_message(
    member: discord.Member,
    message: str,
    settings: WelcomeSettings,
    on_plain_background: Callable[[], None] | None = None,
    attach: bool = True,
) -> tuple[discord.Embed, discord.File | None]:
    """The embed a member receives, its banner attached, or linked when not `attach`."""
    title, footer = settings.title, settings.footer
    custom_image = _custom_image_shown(settings)
    if custom_image:
        return _custom_image_embed(member, title, message, footer, custom_image), None

    background = _banner_background(member, settings)
    if not attach:
        link = await create_banner(background, title, member, on_plain_background)
        return announcement_embed(title, message, footer, link), None

    banner = await draw_banner(background, title, member, on_plain_background)
    attachment = f"attachment://{constants.WELCOME_BANNER_FILENAME}"
    return (
        announcement_embed(title, message, footer, attachment),
        discord.File(banner, filename=constants.WELCOME_BANNER_FILENAME),
    )


async def welcome_preview_pages(
    member: discord.Member, messages: list[str], settings: WelcomeSettings
) -> list[discord.Embed]:
    """One embed per written message, all over one banner drawn before any click."""
    title, footer = settings.title, settings.footer
    texts = [render_welcome_message(message, member) for message in (messages or [""])]

    custom_image = _custom_image_shown(settings)
    if custom_image:
        return [
            _custom_image_embed(member, title, text, footer, custom_image)
            for text in texts
        ]

    background = _banner_background(member, settings)
    banner = await create_banner(background, title, member)
    return [announcement_embed(title, text, footer, banner) for text in texts]


def _custom_image_shown(settings: WelcomeSettings) -> str | None:
    return settings.custom_image if settings.design == "custom_only" else None


def _custom_image_embed(
    member: discord.Member, title: str, message: str, footer: str, custom_image: str
) -> discord.Embed:
    embed = announcement_embed(title, message, footer, custom_image)
    embed.set_thumbnail(url=member.display_avatar.url)
    return embed


def _banner_background(member: discord.Member, settings: WelcomeSettings) -> str | None:
    if settings.design == "custom_blur" and settings.custom_image:
        return settings.custom_image
    return str(member.guild.icon.url) if member.guild.icon else None


async def send_welcome_message_preview(
    interaction: discord.Interaction, response: list[dict[str, Any]]
) -> None:
    """The welcome message previewed for the admin, from the answers or the save."""
    guild = interaction.guild
    if guild is None:
        return

    welcome_data = values_of(
        response,
        (
            "welcome_messages_title",
            "welcome_messages",
            "welcome_messages_footer",
            "welcome_messages_mode",
            "welcome_design",
            "welcome_custom_image",
        ),
    )

    if not welcome_data:
        cogs = await cache.read_cog_data(guild.id, "welcome_messages")
        if not cogs:
            return

        welcome_data = document_values(cogs)

    title, messages, footer = welcome_texts(welcome_data, str(interaction.locale))
    if not title or not messages:
        return

    member: discord.Member | None = (
        interaction.user
        if isinstance(interaction.user, discord.Member)
        else await members.find(guild, interaction.user.id)
    )
    if not member:
        return

    settings = welcome_settings(welcome_data, title, footer)
    pages = await welcome_preview_pages(member, messages, settings)
    await MessagePreviewView(pages, interaction.locale).send(interaction)


def _custom_only_example(locale: str) -> str:
    """The GIF showing the custom image design, in `locale`."""
    return str(i18n.in_locale(constants.WELCOME_CUSTOM_ONLY_PREVIEW, locale))


async def draw_banner(
    background_url: str | None,
    title: str,
    member: discord.Member,
    on_plain_background: Callable[[], None] | None = None,
) -> BytesIO:
    """`title` over `background_url`, around the picture and name of `member`."""
    background_img, overlay_image = await asyncio.gather(
        _background(background_url, on_plain_background),
        images.fetch_image(
            member.display_avatar.with_size(constants.WELCOME_AVATAR_SIZE).url
        ),
    )

    return await to_thread(
        _paint_banner,
        background_img,
        overlay_image,
        title.upper(),
        member.name,
        member.guild.name,
    )


def _paint_banner(
    background_img: Image.Image,
    overlay_image: Image.Image,
    welcome_message: str,
    username: str,
    server_name: str,
) -> BytesIO:
    banner_width, banner_height = constants.WELCOME_BANNER_SIZE

    aspect_ratio_banner = banner_width / banner_height
    aspect_ratio_image = background_img.width / background_img.height

    if aspect_ratio_image > aspect_ratio_banner:
        new_height = banner_height
        new_width = int(banner_height * aspect_ratio_image)
    else:
        new_width = banner_width
        new_height = int(banner_width / aspect_ratio_image)

    background_img = background_img.resize(
        (new_width, new_height), Image.Resampling.LANCZOS
    )

    left = (new_width - banner_width) / 2
    top = (new_height - banner_height) / 2
    right = (new_width + banner_width) / 2
    bottom = (new_height + banner_height) / 2
    background_img = background_img.crop((left, top, right, bottom)).convert("RGBA")

    blurred_background = background_img.filter(ImageFilter.GaussianBlur(5))
    overlay = Image.new("RGBA", (banner_width, banner_height), (255, 255, 255, 0))

    draw = ImageDraw.Draw(overlay)
    circle_diameter = min(banner_width, banner_height) // 2
    circle_radius = circle_diameter // 2
    circle_center = (banner_width // 2, banner_height // 2)
    circle_bbox = [
        (circle_center[0] - circle_radius, circle_center[1] - circle_radius),
        (circle_center[0] + circle_radius, circle_center[1] + circle_radius),
    ]
    draw.ellipse(circle_bbox, fill="white")

    overlay_image = overlay_image.resize(
        (circle_diameter, circle_diameter), Image.Resampling.LANCZOS
    )

    mask = Image.new("L", (circle_diameter, circle_diameter), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.ellipse((0, 0, circle_diameter, circle_diameter), fill=255)

    overlay_image = overlay_image.convert("RGBA")
    overlay_image.putalpha(mask)

    overlay.paste(
        overlay_image,
        (circle_center[0] - circle_radius, circle_center[1] - circle_radius),
        overlay_image,
    )
    draw.ellipse(circle_bbox, outline="black", width=5)

    font_size = constants.WELCOME_BANNER_FONT_SIZE
    font_path = constants.WELCOME_BANNER_FONT
    font = ImageFont.truetype(font_path, font_size)

    title = images.emoji_text(welcome_message, font)
    welcome_message_bbox = title.box
    welcome_message_width = welcome_message_bbox[2] - welcome_message_bbox[0]
    welcome_message_height = welcome_message_bbox[3] - welcome_message_bbox[1]
    welcome_message_x = (banner_width - welcome_message_width) // 2
    welcome_message_y = circle_center[1] - circle_radius - welcome_message_height - 20

    title.draw(
        overlay,
        (welcome_message_x, welcome_message_y),
        fill="white",
        stroke_fill="black",
        stroke_width=1,
    )

    name = images.emoji_text(username, font)
    username_bbox = name.box
    username_width = username_bbox[2] - username_bbox[0]
    username_x = (banner_width - username_width) // 2
    username_y = circle_center[1] + circle_radius + 10

    name.draw(
        overlay,
        (username_x, username_y),
        fill="white",
        stroke_fill="black",
        stroke_width=1,
    )

    server_name_font_size = font_size - 2
    server_name_font = ImageFont.truetype(font_path, server_name_font_size)

    server = images.emoji_text(server_name, server_name_font)
    server_name_bbox = server.box
    server_name_width = server_name_bbox[2] - server_name_bbox[0]
    server_name_x = (banner_width - server_name_width) // 2
    server_name_y = 10

    server.draw(
        overlay,
        (server_name_x, server_name_y),
        fill="white",
        stroke_fill="black",
        stroke_width=1,
    )

    combined = Image.alpha_composite(blurred_background.convert("RGBA"), overlay)

    img_bytes = BytesIO()
    combined.save(img_bytes, format="PNG")
    img_bytes.seek(0)

    return img_bytes


async def _background(
    source: str | None, on_plain: Callable[[], None] | None = None
) -> Image.Image:
    if source is None:
        return _plain_background()

    try:
        if urlparse(source).scheme in ("http", "https"):
            return await images.fetch_image(source)
        return await to_thread(_open_asset, _asset_path(source))
    except Exception as error:
        logger.warn(
            "Welcome banner background unavailable, drawing a plain one: "
            f"{type(error).__name__}: {error}"
        )
        if on_plain is not None:
            on_plain()
        return _plain_background()


def _asset_path(name: str) -> str:
    """A file of this repository, found from the package rather than the cwd."""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(os.path.dirname(here)))
    return os.path.join(root, name)


def _plain_background() -> Image.Image:
    return Image.new("RGB", constants.WELCOME_BANNER_SIZE, f"#{colour('brand')}")


def _open_asset(path: str) -> Image.Image:
    image = Image.open(path)
    image.load()
    return image


async def create_banner(
    background_url: str | None,
    title: str,
    member: discord.Member,
    on_plain_background: Callable[[], None] | None = None,
) -> str:
    """The banner uploaded to the dump channel, for a screen that shows it by url."""
    banner = await draw_banner(background_url, title, member, on_plain_background)
    return await images.upload(banner, constants.WELCOME_BANNER_FILENAME)


class WelcomeMessagesFeature(GenericCogFeature):
    """A personalized banner and message for every new member."""

    def __init__(self) -> None:
        super().__init__("welcome_messages")

    async def open(self, context: OpenContext) -> Opened:
        """The document with the preview button, or the previews for a setup."""
        opened = await super().open(context)
        if opened.document is not None:
            saved = document_values(opened.document)
            return replace(opened, pending_previews=self.previews_for(saved, context))
        return Opened(pending_previews=self.previews_for({}, context))

    async def previews_for(
        self, values: Mapping[str, Any], context: OpenContext
    ) -> Mapping[str, str]:
        """One banner per design, drawn with the title the welcome posts (Keiko's
        default until one is written), over the picture sent when there is one."""
        designs = [design.value for design in self.definition.designs()]
        if not designs or context.member is None:
            return {}

        title, _messages, _footer = welcome_texts(values, context.locale)
        default = ml("welcome_messages.ui.announcement.defaults.title", context.locale)
        try:
            drawn = await generate_design_previews(
                context.member,
                designs,
                title or default,
                str(values.get("welcome_custom_image") or "") or None,
                locale=context.locale,
            )
            return dict(drawn)
        except Exception:
            return {}

    def pictures(self) -> tuple[str, ...]:
        """The example of the custom image design in every language, which the
        gallery draws by link."""
        return tuple(_custom_only_example(locale) for locale in LOCALES)

    def extra_buttons(self, context: OpenContext) -> tuple[Button, ...]:
        """The preview button, worded by the shared Preview button."""
        return (self.panel_button("preview", context.locale, copy="buttons.preview"),)

    def asides(self) -> Mapping[str, AsideAction]:
        """The statistics, and the welcome message previewed for the admin themself."""

        async def preview(interaction: Any, responses: Any) -> None:
            await send_welcome_message_preview(interaction, list(responses))

        return {
            **super().asides(),
            "preview": AsideAction(
                preview, defer=True, cooldown=view_constants.ACTION_COOLDOWN_SECONDS
            ),
        }


FEATURE = WelcomeMessagesFeature()
