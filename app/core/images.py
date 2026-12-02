"""The pictures Keiko shows: downloaded over HTTP without freezing the bot or filling its
memory, Keiko's own files kept on Discord's CDN, and the text Keiko draws on them."""

import asyncio
import hashlib
import os
import time
import warnings
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from typing import Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import parse_qs, urlparse

import discord
import requests
from discord.http import Route
from PIL import Image, ImageDraw, ImageFont, ImageText

import app
from app import logger
from app.constants import DBConfigs, DiscordLimits, ViewConstants
from app.constants import LogTypes as logconstants
from app.core.threads import to_thread

_downloads: Dict[str, "asyncio.Task[Image.Image]"] = {}
_shelf: Dict[str, Tuple[str, float]] = {}
_assets: Dict[str, "Asset"] = {}
_failed: Dict[str, float] = {}
_uploading: Dict[str, "asyncio.Future[str]"] = {}


class ImageRefused(ValueError):
    """A download that is not a picture, or a picture too big to hold or decode."""


def refuse_decompression_bombs() -> None:
    """Refuse, process-wide, to open a picture over `IMAGE_MAX_OPEN_PIXELS`."""
    Image.MAX_IMAGE_PIXELS = DBConfigs.IMAGE_MAX_OPEN_PIXELS
    warnings.simplefilter("error", Image.DecompressionBombWarning)


@lru_cache(maxsize=DBConfigs.IMAGE_CACHE_SIZE)
def download_image(url: str) -> Image.Image:
    """The picture at `url`, reduced to what a screen can show, kept among the recent ones."""
    image = Image.open(BytesIO(_download(url)), formats=DBConfigs.IMAGE_FORMATS)
    image.draft(None, DBConfigs.IMAGE_MAX_SIZE)
    width, height = image.size
    if width * height > DBConfigs.IMAGE_MAX_PIXELS:
        raise ImageRefused(f"{width}x{height} is more pixels than a banner decodes")

    image.thumbnail(DBConfigs.IMAGE_MAX_SIZE)
    image.load()
    return image.copy()


def _download(url: str) -> bytes:
    """The body at `url`, refused by its headers or at the byte cap."""
    with requests.get(
        url, timeout=DBConfigs.IMAGE_DOWNLOAD_TIMEOUT_SECONDS, stream=True
    ) as response:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if not content_type.lower().startswith("image/"):
            raise ImageRefused(f"{content_type or 'no content type'} is not a picture")

        declared = int(response.headers.get("Content-Length") or 0)
        if declared > DBConfigs.IMAGE_MAX_BYTES:
            raise ImageRefused(f"{declared} bytes is more than a picture may weigh")

        body = bytearray()
        for chunk in response.iter_content(DBConfigs.IMAGE_DOWNLOAD_CHUNK_BYTES):
            body.extend(chunk)
            if len(body) > DBConfigs.IMAGE_MAX_BYTES:
                raise ImageRefused(f"more than {DBConfigs.IMAGE_MAX_BYTES} bytes")

        return bytes(body)


async def fetch_image(url: str) -> Image.Image:
    """The picture at `url`, downloaded once however many screens ask for it at the same time."""
    running = _downloads.get(url)
    if running is None:
        running = asyncio.ensure_future(_fetch(url))
        _downloads[url] = running
        running.add_done_callback(lambda _finished: _downloads.pop(url, None))

    return await asyncio.shield(running)


async def _fetch(url: str) -> Image.Image:
    try:
        return await to_thread(download_image, url)
    except requests.HTTPError:
        if not is_attachment(url):
            raise
        refreshed = await refresh_attachment_url(url)
        if refreshed == url:
            raise
        return await to_thread(download_image, refreshed)


def is_attachment(url: str) -> bool:
    """Whether `url` is a signed Discord attachment link."""
    parsed = urlparse(url)
    return parsed.hostname in ("cdn.discordapp.com", "media.discordapp.net") and (
        parsed.path.startswith("/attachments/")
    )


async def upload(data: Union[BytesIO, str], filename: Optional[str] = None) -> str:
    """Send a file to the dump channel and return its CDN url."""
    channel = app.bot.get_channel(app.bot.config.ADMIN_DUMP_CHANNEL_ID)
    message = await channel.send(file=discord.File(data, filename=filename))
    return str(message.attachments[0].url)


@dataclass(frozen=True)
class Asset:
    """A picture Keiko draws the same way every time, uploaded once and drawn from
    its link: the key it is kept under, its file name, and its bytes or its path."""

    key: str
    filename: str
    source: Union[bytes, str]

    def file(self) -> discord.File:
        """A fresh upload of it, since discord.py consumes a file once it is sent."""
        if isinstance(self.source, bytes):
            return discord.File(BytesIO(self.source), filename=self.filename)

        return discord.File(self.source, filename=self.filename)

    def size(self) -> int:
        """How many bytes its upload carries."""
        if isinstance(self.source, bytes):
            return len(self.source)

        return os.path.getsize(self.source)

    def digest(self) -> str:
        """The digest of its content, the name its link is kept under across
        restarts, so a picture painted or drawn again goes up again."""
        if isinstance(self.source, bytes):
            return hashlib.sha256(self.source).hexdigest()

        with open(self.source, "rb") as content:
            return hashlib.sha256(content.read()).hexdigest()


async def upload_files(assets: Sequence[Asset]) -> List[str]:
    """Send `assets` to the dump channel in one message and return their CDN urls, in
    the order Discord keeps them, the order they were sent."""
    channel = app.bot.get_channel(app.bot.config.ADMIN_DUMP_CHANNEL_ID)
    message = await channel.send(files=[asset.file() for asset in assets])
    return [str(attachment.url) for attachment in message.attachments]


async def upload_asset(path: str) -> str:
    """The CDN url of a file from `app/assets`, uploaded once and re-signed after that."""
    return await shelve(Asset(path, os.path.basename(path), path))


async def shelve(asset: Asset) -> str:
    """The link `asset` is drawn from, uploaded once however many screens ask for it at
    the same time and signed again before Discord's link dies; a caller that stops
    waiting leaves the upload running for the next one."""
    _assets[asset.key] = asset
    url, expires_at = _shelf.get(asset.key, ("", 0.0))
    if url and expires_at - time.time() > _resign_before():
        return url

    running = _uploading.get(asset.key)
    if running is None:
        running = asyncio.ensure_future(_signed(asset))
        _uploading[asset.key] = running
        running.add_done_callback(lambda _done: _uploading.pop(asset.key, None))
    return await asyncio.shield(running)


def shelved(key: str) -> str:
    """The link Keiko uploaded `key` to, while it outlives a message drawn with it now,
    else empty; it never waits, and a link close to its end is signed again in the
    background."""
    url, expires_at = _shelf.get(key, ("", 0.0))
    left = expires_at - time.time()
    asset = _assets.get(key)
    if asset is not None and left <= _resign_before():
        shelve_later(asset)
    return url if left > ViewConstants.LONG_TIMEOUT_SECONDS else ""


def shelve_later(asset: Asset) -> None:
    """Shelve `asset` in the background, unless its upload runs already or failed
    less than a session's lifetime ago."""
    _assets[asset.key] = asset
    failed = _failed.get(asset.key)
    if asset.key in _uploading or (
        failed is not None
        and time.monotonic() - failed < ViewConstants.LONG_TIMEOUT_SECONDS
    ):
        return

    def noted(task: "asyncio.Future[str]") -> None:
        error = None if task.cancelled() else task.exception()
        if task.cancelled() or error is not None:
            _failed[asset.key] = time.monotonic()
            logger.warn(
                f"Shelving the picture {asset.key} failed: {error!r}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    asyncio.ensure_future(shelve(asset)).add_done_callback(noted)


async def shelve_all(assets: Sequence[Asset]) -> int:
    """Upload every asset not shelved yet, as few messages as Discord allows (ten
    files and `DiscordLimits.UPLOAD_BYTES` each), drawing first the links an earlier
    process kept for the same content; how many it uploaded."""
    for asset in assets:
        _assets[asset.key] = asset
    await _recalled(assets)
    now = time.time()
    missing = [
        asset
        for asset in assets
        if _shelf.get(asset.key, ("", 0.0))[1] - now <= _resign_before()
        and asset.key not in _uploading
    ]
    for batch in _batches(missing):
        await _shelve_batch(batch)
    return len(missing)


async def _shelve_batch(batch: Sequence[Asset]) -> None:
    loop = asyncio.get_running_loop()
    waiting = {asset.key: loop.create_future() for asset in batch}
    _uploading.update(waiting)
    try:
        for asset, url in zip(batch, await upload_files(batch)):
            _keep(asset.key, url)
            waiting[asset.key].set_result(url)
    except BaseException as error:
        for future in waiting.values():
            if future.done():
                continue

            if isinstance(error, Exception):
                future.set_exception(error)
                future.exception()
            else:
                future.cancel()
        raise
    finally:
        for key in waiting:
            _uploading.pop(key, None)
    await _remember(batch)


def forget_shelved() -> None:
    """Forget every link the shelf keeps (tests)."""
    _shelf.clear()
    _assets.clear()
    _failed.clear()


def _batches(assets: Sequence[Asset]) -> List[List[Asset]]:
    batches: List[List[Asset]] = []
    for asset in assets:
        last = batches[-1] if batches else None
        if (
            last is None
            or len(last) >= DiscordLimits.FILES_PER_MESSAGE
            or sum(item.size() for item in (*last, asset)) > DiscordLimits.UPLOAD_BYTES
        ):
            batches.append([asset])
        else:
            last.append(asset)
    return batches


async def _signed(asset: Asset) -> str:
    await _recalled([asset])
    url, expires_at = _shelf.get(asset.key, ("", 0.0))
    if url and expires_at - time.time() > _resign_before():
        return url

    if url:
        refreshed = await refresh_attachment_url(url)
        if refreshed != url:
            return await _kept(asset, refreshed)

    [url] = await upload_files([asset])
    return await _kept(asset, url)


async def _kept(asset: Asset, url: str) -> str:
    _keep(asset.key, url)
    await _remember([asset])
    return url


async def _recalled(assets: Sequence[Asset]) -> None:
    unknown = [asset for asset in assets if asset.key not in _shelf]
    if not unknown:
        return

    for asset, url in zip(unknown, await to_thread(_kept_links, unknown)):
        if url:
            _keep(asset.key, url)


def _kept_links(assets: Sequence[Asset]) -> List[Optional[str]]:
    from app.core import cache

    return cache.kept_links([asset.digest() for asset in assets])


async def _remember(assets: Sequence[Asset]) -> None:
    shelved = {asset.key: _shelf[asset.key] for asset in assets if asset.key in _shelf}
    await to_thread(_keep_links, assets, shelved)


def _keep_links(assets: Sequence[Asset], shelved: Dict[str, Tuple[str, float]]) -> None:
    from app.core import cache

    now = time.time()
    links = []
    for asset in assets:
        if asset.key not in shelved:
            continue

        url, expires_at = shelved[asset.key]
        links.append((asset.digest(), url, int(expires_at - now - _resign_before())))
    cache.keep_links(links)


def _keep(key: str, url: str) -> str:
    expiry = parse_qs(urlparse(url).query).get("ex", [""])[0]
    try:
        expires_at = float(int(expiry, 16))
    except ValueError:
        expires_at = time.time() + DiscordLimits.ATTACHMENT_URL_SECONDS
    _shelf[key] = (url, expires_at)
    _failed.pop(key, None)
    return url


def _resign_before() -> float:
    lifetime = DiscordLimits.ATTACHMENT_URL_SECONDS
    return float(lifetime - DiscordLimits.ATTACHMENT_URL_REFRESH_SECONDS)


async def fresh_attachment_url(url: str) -> str:
    """The link as Discord still serves it: a signed attachment link past its `ex=`
    time signed again, any other link as it is."""
    expiry = parse_qs(urlparse(url).query).get("ex", [""])[0]
    try:
        expired = is_attachment(url) and int(expiry, 16) <= time.time()
    except ValueError:
        return url

    return await refresh_attachment_url(url) if expired else url


async def refresh_attachment_url(url: str) -> str:
    """A freshly signed copy of an attachment link, or the link itself when refused."""
    try:
        data = await app.bot.http.request(
            Route("POST", "/attachments/refresh-urls"),
            json={"attachment_urls": [url]},
        )
        return str(data["refreshed_urls"][0]["refreshed"])
    except (discord.HTTPException, KeyError, IndexError, TypeError) as error:
        logger.warn(
            f"Could not refresh an attachment link: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
        )
        return url


Box = Tuple[float, float, float, float]


@dataclass(frozen=True)
class EmojiText:
    """A text laid out in its font, its emoji drawn by a colour emoji font."""

    font: ImageFont.FreeTypeFont
    words: Tuple[Tuple[Tuple[int, int], str], ...]
    emoji: Tuple[Tuple[Tuple[int, int], Image.Image], ...]
    box: Box

    def draw(
        self,
        image: Image.Image,
        xy: Tuple[float, float],
        fill: str,
        stroke_fill: str,
        stroke_width: int,
    ) -> None:
        """Paint the text on the RGBA `image` with its origin at `xy`."""
        draw = ImageDraw.Draw(image)
        origin_left, origin_top = xy
        for (left, top), words in self.words:
            draw.text(
                (origin_left + left, origin_top + top),
                words,
                font=self.font,
                fill=fill,
                stroke_fill=stroke_fill,
                stroke_width=stroke_width,
            )

        for (left, top), picture in self.emoji:
            layer = Image.new("RGBA", image.size)
            layer.paste(picture, (round(origin_left + left), round(origin_top + top)))
            image.alpha_composite(layer)


@dataclass(frozen=True)
class _Drawer:
    font: ImageFont.FreeTypeFont
    missing: Tuple[object, ...]

    def draws(self, char: str) -> bool:
        return _glyph(self.font, char) != self.missing


def emoji_text(text: str, font: ImageFont.FreeTypeFont) -> EmojiText:
    """`text` in `font`, what `font` lacks drawn by an emoji font or left out."""
    drawers = [_drawer(font)]
    if any(not drawers[0].draws(char) for char in text if char != "\n"):
        drawers += [_drawer(emoji) for emoji in _emoji_fonts()]
    lines = [_runs(line, drawers) for line in text.split("\n")]

    if all(run_font is font for line in lines for _run, run_font in line):
        plain = "\n".join("".join(run for run, _run_font in line) for line in lines)
        box = ImageText.Text(plain, font, "RGBA").get_bbox()
        return EmojiText(font, (((0, 0), plain),), (), box)

    return _laid_out(lines, font)


def _glyph(font: ImageFont.FreeTypeFont, char: str) -> Tuple[object, ...]:
    return (font.getbbox(char), font.getlength(char), bytes(font.getmask(char)))


def _drawer(font: ImageFont.FreeTypeFont) -> _Drawer:
    return _Drawer(font, _glyph(font, DBConfigs.IMAGE_UNMAPPED_CHARACTER))


def _emoji_fonts() -> List[ImageFont.FreeTypeFont]:
    fonts = []
    for path, size in DBConfigs.IMAGE_EMOJI_FONTS:
        try:
            fonts.append(ImageFont.truetype(path, size))
        except OSError:
            continue
    return fonts


def _runs(
    line: str, drawers: Sequence[_Drawer]
) -> List[Tuple[str, ImageFont.FreeTypeFont]]:
    runs: List[Tuple[str, ImageFont.FreeTypeFont]] = []
    for char in line:
        font = next((drawer.font for drawer in drawers if drawer.draws(char)), None)
        if font is None:
            continue
        if runs and runs[-1][1] is font:
            runs[-1] = (runs[-1][0] + char, font)
        else:
            runs.append((char, font))
    return runs


def _laid_out(
    lines: Sequence[Sequence[Tuple[str, ImageFont.FreeTypeFont]]],
    font: ImageFont.FreeTypeFont,
) -> EmojiText:
    ascent, descent = font.getmetrics()
    words: List[Tuple[Tuple[int, int], str]] = []
    emoji: List[Tuple[Tuple[int, int], Image.Image]] = []
    boxes: List[Box] = []
    for index, line in enumerate(lines):
        top = index * (ascent + descent)
        cursor = 0
        for run, run_font in line:
            if run_font is font:
                left, upper, right, lower = font.getbbox(run)
                words.append(((cursor, top), run))
                boxes.append((cursor + left, top + upper, cursor + right, top + lower))
                cursor += round(font.getlength(run))
                continue

            picture = _emoji_picture(run, run_font, font.size)
            if picture is None:
                continue
            middle = top + (ascent + descent - picture.height) // 2
            emoji.append(((cursor, middle), picture))
            boxes.append(
                (cursor, middle, cursor + picture.width, middle + picture.height)
            )
            cursor += picture.width

    union = (
        min((edges[0] for edges in boxes), default=0),
        min((edges[1] for edges in boxes), default=0),
        max((edges[2] for edges in boxes), default=0),
        max((edges[3] for edges in boxes), default=0),
    )
    return EmojiText(font, tuple(words), tuple(emoji), union)


def _emoji_picture(
    run: str, font: ImageFont.FreeTypeFont, size: float
) -> Optional[Image.Image]:
    left, top, right, bottom = (round(edge) for edge in font.getbbox(run, "RGBA"))
    if right <= left or bottom <= top:
        return None

    drawn = Image.new("RGBA", (right - left, bottom - top))
    ImageDraw.Draw(drawn).text((-left, -top), run, font=font, embedded_color=True)
    scale = size / font.size
    return drawn.resize(
        (max(1, round(drawn.width * scale)), max(1, round(drawn.height * scale))),
        Image.Resampling.LANCZOS,
    )
