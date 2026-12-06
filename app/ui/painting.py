"""The drawing pieces Keiko's pictures share: its fonts, a picture blurred to cover a
canvas, a backdrop under a veil, a vignette, a picture cut to a circle, smooth
shapes, rounded boxes, pills, badges, rings, halos, bars, tiles, icons and confetti,
text fitted to a width, to one or two lines, wrapped over lines or spaced out, the
smallest text a phone still reads, and the thread a picture is painted on, timed."""

import math
import random
import time
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from app.constants import Style
from app.constants import ViewConstants as view_constants
from app.core import metrics
from app.core.threads import to_thread

RGB = Tuple[int, int, int]
Colour = Tuple[int, ...]
Shapes = Callable[[ImageDraw.ImageDraw, int], None]
Box = Tuple[float, float, float, float]
Lines = Tuple[Tuple[ImageFont.FreeTypeFont, str], ...]


async def painted(picture: str, paint: Callable[[], bytes]) -> bytes:
    """What `paint` draws, on a thread so the event loop keeps running, counted under
    the name `picture` with how long the drawing took."""
    return await to_thread(_timed, picture, paint)


def _timed(picture: str, paint: Callable[[], bytes]) -> bytes:
    started = time.perf_counter()
    drawn = paint()
    metrics.record_painted(picture, time.perf_counter() - started)
    return drawn


@lru_cache(maxsize=64)
def font(size: int, face: str = Style.FONT) -> ImageFont.FreeTypeFont:
    """The font file `face` of the package's assets, Keiko's own by default, at
    `size` pixels, opened once per face and size."""
    assets = Path(__file__).resolve().parents[1] / "assets"
    return ImageFont.truetype(str(assets / "fonts" / face), size)


def smallest_text(width: int) -> int:
    """The smallest text, in pixels, a picture `width` pixels wide may draw so that a
    phone, which shows it `PICTURE_PHONE_WIDTH` pixels wide, still shows it at
    `PICTURE_SMALLEST_TEXT` pixels."""
    phone = view_constants.PICTURE_PHONE_WIDTH
    return math.ceil(view_constants.PICTURE_SMALLEST_TEXT * width / phone)


def png(canvas: Image.Image) -> bytes:
    """`canvas` as the bytes of an RGB PNG."""
    buffer = BytesIO()
    canvas.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()


def rgb(value: int) -> RGB:
    """The red, green and blue of a colour written as one number."""
    return (value >> 16) & 255, (value >> 8) & 255, value & 255


def brightness(colour: RGB) -> float:
    """How bright `colour` looks, from 0 to 255."""
    red, green, blue = colour
    return 0.299 * red + 0.587 * green + 0.114 * blue


def visible(colour: RGB, floor: float = 96) -> RGB:
    """`colour` as it is when it is at least `floor` bright, lightened towards white
    so it shows on a dark picture otherwise."""
    if brightness(colour) >= floor:
        return colour
    red, green, blue = (int(channel + (255 - channel) * 0.45) for channel in colour)
    return red, green, blue


def ink_on(colour: RGB, dark: RGB, light: RGB, threshold: float = 135) -> RGB:
    """The text colour that reads on `colour`: `dark` on one brighter than
    `threshold`, `light` on a darker one."""
    return dark if brightness(colour) > threshold else light


def cover(picture: Image.Image, size: Tuple[int, int]) -> Image.Image:
    """`picture` scaled to fill `size` and cropped around its center, in RGBA."""
    width, height = size
    aspect_ratio_canvas = width / height
    aspect_ratio_picture = picture.width / picture.height

    if aspect_ratio_picture > aspect_ratio_canvas:
        new_height = height
        new_width = int(height * aspect_ratio_picture)
    else:
        new_width = width
        new_height = int(width / aspect_ratio_picture)

    scaled = picture.resize((new_width, new_height), Image.Resampling.LANCZOS)
    left = (new_width - width) / 2
    top = (new_height - height) / 2
    right = (new_width + width) / 2
    bottom = (new_height + height) / 2
    cropped = scaled.crop((left, top, right, bottom)).convert("RGBA")
    return cropped if cropped.size == size else cropped.resize(size)


def blurred_cover(
    picture: Image.Image, size: Tuple[int, int], radius: float
) -> Image.Image:
    """`picture` covering `size`, blurred by `radius` pixels."""
    return cover(picture, size).filter(ImageFilter.GaussianBlur(radius))


def backdrop(
    picture: Optional[Image.Image],
    size: Tuple[int, int],
    fallback: RGB,
    veil: Tuple[int, int],
    blur: float,
    shade: Colour,
) -> Image.Image:
    """A picture's background of `size`: `picture` blurred by `blur` pixels to cover
    it, or a diagonal gradient of `fallback` when there is none, under a veil of
    `shade` that darkens from the first alpha of `veil` at the top to the second at
    the bottom, lighter over the gradient."""
    width, height = size
    top, bottom = veil
    if picture is None:
        light = tuple(int(channel * 0.62 + 24) for channel in fallback)
        dark = tuple(int(channel * 0.30 + 12) for channel in fallback)
        canvas = gradient(size, light, dark, -35)
        top = max(0, top - 70)
    else:
        small = (max(1, width // 4), max(1, height // 4))
        softened = cover(picture.convert("RGB"), small).filter(
            ImageFilter.GaussianBlur(blur / 4)
        )
        canvas = softened.resize(size, Image.Resampling.BICUBIC).convert("RGBA")

    column = Image.new("RGBA", (1, height))
    for row in range(height):
        share = row / max(height - 1, 1)
        eased = share * share * (3 - 2 * share)
        column.putpixel((0, row), (*shade, int(top + (bottom - top) * eased)))
    canvas.alpha_composite(column.resize(size))
    return canvas


def gradient(
    size: Tuple[int, int], start: Colour, end: Colour, angle: float = 0.0
) -> Image.Image:
    """A canvas of `size` going from `start` to `end`, top to bottom, or turned by
    `angle` degrees, in RGBA."""
    small = Image.new("RGB", (32, 32))
    across, down = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    for row in range(32):
        for column in range(32):
            share = ((column - 15.5) * across + (row - 15.5) * down) / 31 + 0.5
            share = min(max(share, 0.0), 1.0)
            small.putpixel(
                (column, row),
                tuple(
                    int(first + (last - first) * share)
                    for first, last in zip(start, end)
                ),
            )
    return small.resize(size, Image.Resampling.BICUBIC).convert("RGBA")


def vignette(canvas: Image.Image, strength: int, shade: Colour) -> None:
    """Darken the edges of `canvas` towards `shade`, reaching `strength` of alpha in
    its corners and leaving its middle clear."""
    layer = Image.new("RGBA", canvas.size, (*shade, 255))
    layer.putalpha(
        _vignette_mask(strength).resize(canvas.size, Image.Resampling.BICUBIC)
    )
    canvas.alpha_composite(layer)


@lru_cache(maxsize=8)
def _vignette_mask(strength: int) -> Image.Image:
    small = Image.new("L", (64, 64), 0)
    for row in range(64):
        for column in range(64):
            distance = math.hypot((column - 31.5) / 32, (row - 31.5) / 32)
            reach = min(1.0, max(0.0, (distance - 0.55) / 0.6))
            small.putpixel((column, row), int(reach * strength))
    return small


def round_picture(
    picture: Image.Image, diameter: int, smooth_edge: bool = False
) -> Image.Image:
    """`picture` scaled to `diameter` and cut to a circle, transparent around it, its
    edge blended when `smooth_edge`."""
    scaled = picture.resize((diameter, diameter), Image.Resampling.LANCZOS)
    scale = 4 if smooth_edge else 1
    side = diameter * scale
    mask = Image.new("L", (side, side), 0)
    end = side - 1 if smooth_edge else side
    ImageDraw.Draw(mask).ellipse((0, 0, end, end), fill=255)
    if smooth_edge:
        mask = mask.resize((diameter, diameter), Image.Resampling.LANCZOS)
    rounded = scaled.convert("RGBA")
    rounded.putalpha(mask)
    return rounded


def smooth(size: Tuple[int, int], paint: Shapes) -> Image.Image:
    """A transparent picture of `size` with the shapes `paint` draws at the scale it
    is handed, four times the size, scaled down so their edges come out smooth."""
    scale = 4
    width, height = size
    large = Image.new("RGBA", (width * scale, height * scale))
    paint(ImageDraw.Draw(large), scale)
    return large.resize(size, Image.Resampling.LANCZOS)


def rounded_box(
    canvas: Image.Image, box: Tuple[int, int, int, int], radius: int, fill: Colour
) -> None:
    """A smooth box with rounded corners from the top left to the bottom right of
    `box`, its `fill` blended over `canvas`, see-through where it has alpha."""
    left, top, right, bottom = box
    width, height = right - left, bottom - top

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.rounded_rectangle(
            (0, 0, width * scale - 1, height * scale - 1),
            radius=radius * scale,
            fill=fill,
        )

    canvas.alpha_composite(smooth((width, height), paint), dest=(left, top))


def pill_size(
    text: str, size: int, pad: int, dot: bool = False, face: str = Style.FONT
) -> Tuple[int, int]:
    """How wide and tall a pill of `text` at `size` pixels is, with `pad` pixels on
    each side and a dot before the text when `dot`."""
    dot_width = _dot(size) + 10 if dot else 0
    text_width = round(font(size, face).getlength(drawable(text, face)))
    return pad + dot_width + text_width + pad, round(size * 1.45)


def pill(
    canvas: Image.Image,
    corner: Tuple[int, int],
    text: str,
    size: int,
    colours: Tuple[Colour, RGB],
    *,
    pad: int,
    dot: Optional[RGB] = None,
    face: str = Style.FONT,
) -> Tuple[int, int]:
    """A rounded pill with its top left at `corner`, filled with the first of
    `colours`, and `text` at `size` pixels in the second, after a dot of the colour
    `dot` when given; its width and height."""
    fill, ink = colours
    width, height = pill_size(text, size, pad, dot is not None, face)
    left, top = corner
    rounded_box(canvas, (left, top, left + width, top + height), height // 2, fill)
    draw = ImageDraw.Draw(canvas)
    text_left = left + pad
    if dot is not None:
        side = _dot(size)
        middle = top + height / 2
        draw.ellipse(
            (text_left, middle - side / 2, text_left + side, middle + side / 2),
            fill=dot,
        )
        text_left += side + 10
    draw.text(
        (text_left, top + height / 2 + 1),
        drawable(text, face),
        font=font(size, face),
        fill=ink,
        anchor="lm",
    )
    return width, height


def _dot(size: int) -> int:
    return int(size * 0.55)


def ring(
    canvas: Image.Image,
    center: Tuple[int, int],
    diameter: int,
    width: int,
    colour: Colour,
) -> None:
    """A smooth ring `width` pixels thick and `diameter` pixels across its outer
    edge, centred on `center`."""
    outer = diameter + 8

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.ellipse(
            (4 * scale, 4 * scale, (outer - 4) * scale, (outer - 4) * scale),
            outline=colour,
            width=width * scale,
        )

    x, y = center
    canvas.alpha_composite(
        smooth((outer, outer), paint), dest=(x - outer // 2, y - outer // 2)
    )


def halo(
    canvas: Image.Image,
    center: Tuple[float, float],
    diameter: int,
    colour: Colour,
    blur: float,
    width: int = 0,
) -> None:
    """A soft glow of `colour` centred on `center`: a disc `diameter` pixels across,
    or a ring of that outer size `width` pixels thick when `width` is given, blurred
    by `blur` pixels, the part past the canvas left out."""
    pad = int(blur * 3)
    side = diameter + 2 * pad
    layer = Image.new("RGBA", (side, side))
    bounds = (pad, pad, pad + diameter, pad + diameter)
    if width:
        ImageDraw.Draw(layer).ellipse(bounds, outline=colour, width=width)
    else:
        ImageDraw.Draw(layer).ellipse(bounds, fill=colour)
    x, y = center
    paste(
        canvas,
        layer.filter(ImageFilter.GaussianBlur(blur)),
        (int(x - side / 2), int(y - side / 2)),
    )


def paste(canvas: Image.Image, layer: Image.Image, corner: Tuple[int, int]) -> None:
    """`layer` blended over `canvas` with its top left at `corner`, the part outside
    the canvas left out."""
    left, top = corner
    crop = (max(0, -left), max(0, -top), layer.width, layer.height)
    shown = layer.crop(crop)
    right = min(shown.width, canvas.width - max(left, 0))
    bottom = min(shown.height, canvas.height - max(top, 0))
    if right <= 0 or bottom <= 0:
        return
    canvas.alpha_composite(
        shown.crop((0, 0, right, bottom)), dest=(max(left, 0), max(top, 0))
    )


def ring_badge(
    canvas: Image.Image,
    center: Tuple[float, float],
    diameter: int,
    dome: Tuple[int, int],
    text: str,
    size: int,
    colours: Tuple[Colour, Colour],
    face: str = Style.FONT,
) -> None:
    """A badge growing from the bottom of the circle `diameter` pixels across centred
    on `center` into it: a half ellipse as wide and as tall as `dome`, its flat side
    on the circle's bottom and its round side up, cut by the circle so it merges with
    a ring of its colour, filled with the first of `colours`, and `text` at `size`
    pixels in the second centred on it."""
    fill, ink = colours
    width, height = dome
    scale = 4
    side, reach, half = diameter * scale, height * scale, width * scale / 2
    circle = Image.new("L", (side, side), 0)
    ImageDraw.Draw(circle).ellipse((0, 0, side - 1, side - 1), fill=255)
    shape = Image.new("L", (side, side), 0)
    ImageDraw.Draw(shape).ellipse(
        (side / 2 - half, side - reach, side / 2 + half, side + reach), fill=255
    )
    mask = ImageChops.multiply(circle, shape).resize(
        (diameter, diameter), Image.Resampling.LANCZOS
    )
    layer = Image.new("RGBA", (diameter, diameter), (*fill[:3], 255))
    layer.putalpha(mask)
    x, y = center
    paste(canvas, layer, (round(x - diameter / 2), round(y - diameter / 2)))

    letters = font(size, face)
    shown = drawable(text, face)
    rise = letters.getbbox(shown or "0", anchor="ls")[1]
    middle = y + diameter / 2 - height / 2
    ImageDraw.Draw(canvas).text(
        (x, middle - rise / 2), shown, font=letters, fill=ink, anchor="ms"
    )


def pendant_size(size: int, stroke: int, face: str = Style.FONT) -> Tuple[int, int]:
    """How tall a pendant with its text at `size` pixels is, from the ring's inner
    edge down, and how far it hangs past a ring `stroke` pixels thick."""
    capital = cap_height(font(size, face))
    body = capital + 2 * round(capital * 0.5)
    return body, body - stroke


def pendant(
    canvas: Image.Image,
    center: Tuple[float, float],
    ring: Tuple[int, int],
    text: str,
    size: int,
    colours: Tuple[Colour, Colour],
    face: str = Style.FONT,
) -> None:
    """A tab hanging from the bottom of a ring (its outer diameter and its stroke)
    centred on `center`, in the ring's colour and merged with it, its corners where
    they meet the ring rounded in, covering nothing inside the ring but the ring's
    own edge; filled with the first of `colours`, `text` at `size` pixels in the
    second centred on it."""
    fill, ink = colours
    outer, stroke = ring
    body, hang = pendant_size(size, stroke, face)
    capital = cap_height(font(size, face))
    letters = font(size, face)
    shown = drawable(text, face)
    tab = max(
        0.3 * (outer - 2 * stroke),
        letters.getlength(shown or "0") + 2 * round(capital * 0.8),
    )

    scale, margin = 4, 8
    width, height = outer + 2 * margin, outer + 2 * margin + hang + 4
    middle_x, middle_y = (outer / 2 + margin) * scale, (outer / 2 + margin) * scale
    top = middle_y + (outer / 2 - stroke) * scale
    shape = Image.new("L", (width * scale, height * scale), 0)
    ImageDraw.Draw(shape).rounded_rectangle(
        (
            middle_x - tab * scale / 2,
            top,
            middle_x + tab * scale / 2,
            top + body * scale,
        ),
        radius=min(tab, body) * scale / 2,
        fill=255,
    )
    hoop = Image.new("L", shape.size, 0)
    rim = (outer / 2) * scale, (outer / 2 - stroke) * scale
    draw = ImageDraw.Draw(hoop)
    draw.ellipse(
        (middle_x - rim[0], middle_y - rim[0], middle_x + rim[0], middle_y + rim[0]),
        fill=255,
    )
    draw.ellipse(
        (middle_x - rim[1], middle_y - rim[1], middle_x + rim[1], middle_y + rim[1]),
        fill=0,
    )
    joined = ImageChops.lighter(shape, hoop)
    filleted = joined.filter(ImageFilter.GaussianBlur(3 * scale)).point(
        lambda value: 255 if value >= 118 else 0
    )
    mask = ImageChops.lighter(filleted, joined).resize(
        (width, height), Image.Resampling.LANCZOS
    )
    layer = Image.new("RGBA", (width, height), (*fill[:3], 255))
    layer.putalpha(mask)
    x, y = center
    left, upper = round(x - outer / 2 - margin), round(y - outer / 2 - margin)
    paste(canvas, layer, (left, upper))

    rise = letters.getbbox(shown or "0", anchor="ls")[1]
    tab_middle = upper + (top + body * scale / 2) / scale
    ImageDraw.Draw(canvas).text(
        (x, tab_middle - rise / 2), shown, font=letters, fill=ink, anchor="ms"
    )


def badge(
    canvas: Image.Image,
    center: Tuple[float, float],
    text: str,
    size: int,
    colours: Tuple[Colour, Colour],
    *,
    height: int,
    pad: int,
    border: int,
    border_colour: Colour,
    face: str = Style.FONT,
) -> Tuple[int, int]:
    """A pill `height` pixels tall and at least as wide, centred on `center`, filled
    with the first of `colours` inside a ring `border` pixels wide of
    `border_colour`, `text` at `size` pixels centred on it in the second: a number
    sitting on the edge of an avatar; its width and height with the ring."""
    fill, ink = colours
    shown = drawable(text, face)
    letters = font(size, face)
    width = max(height, round(letters.getlength(shown)) + 2 * pad)
    total = (width + 2 * border, height + 2 * border)

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.rounded_rectangle(
            (0, 0, total[0] * scale - 1, total[1] * scale - 1),
            radius=total[1] * scale / 2,
            fill=border_colour,
        )
        draw.rounded_rectangle(
            (
                border * scale,
                border * scale,
                (total[0] - border) * scale - 1,
                (total[1] - border) * scale - 1,
            ),
            radius=height * scale / 2,
            fill=fill,
        )

    x, y = center
    corner = (int(x - total[0] / 2), int(y - total[1] / 2))
    canvas.alpha_composite(smooth(total, paint), dest=corner)
    rise = letters.getbbox(shown, anchor="ls")[1] if shown else 0
    ImageDraw.Draw(canvas).text(
        (x, y - rise / 2), shown, font=letters, fill=ink, anchor="ms"
    )
    return total


def bar(
    canvas: Image.Image,
    box: Tuple[int, int, int, int],
    share: float,
    fill: Colour,
    track: Colour,
) -> None:
    """A rounded bar at `box` (left, top, width, height): its `track`, filled with
    `fill` over `share` of its width, never past full and never less than one round
    end once above zero."""
    left, top, width, height = box
    filled = 0 if share <= 0 else max(height, round(min(share, 1.0) * width))

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        radius = height * scale // 2
        draw.rounded_rectangle(
            (0, 0, width * scale - 1, height * scale - 1), radius=radius, fill=track
        )
        if filled:
            draw.rounded_rectangle(
                (0, 0, filled * scale - 1, height * scale - 1),
                radius=radius,
                fill=fill,
            )

    canvas.alpha_composite(smooth((width, height), paint), dest=(left, top))


def icon(
    canvas: Image.Image, paint: Shapes, size: int, corner: Tuple[int, int]
) -> None:
    """The icon `paint` draws on a grid 26 units wide, at `size` pixels with its top
    left at `corner`."""
    scale = max(1, round(size * 4 / 26))
    large = Image.new("RGBA", (26 * scale, 26 * scale))
    paint(ImageDraw.Draw(large), scale)
    canvas.alpha_composite(
        large.resize((size, size), Image.Resampling.LANCZOS), dest=corner
    )


def confetti(
    canvas: Image.Image,
    keep_out: Sequence[Box],
    count: int,
    seed: int,
    colours: Sequence[Colour],
    margin: int = 8,
    alpha: int = 225,
) -> None:
    """Up to `count` pieces of confetti in `colours`, strips, dots and arcs, `alpha`
    opaque, scattered over `canvas` the same way for the same `seed`, none on a box
    of `keep_out` (left, top, right, bottom) or within `margin` pixels of one."""
    width, height = canvas.size
    scatter = random.Random(seed)
    scale = 3
    large = Image.new("RGBA", (width * scale, height * scale))
    draw = ImageDraw.Draw(large)
    boxes = [
        (left - margin, top - margin, right + margin, bottom + margin)
        for left, top, right, bottom in keep_out
    ]

    placed, tries = 0, 0
    while placed < count and tries < count * 40:
        tries += 1
        x, y = scatter.uniform(6, width - 6), scatter.uniform(6, height - 6)
        side = scatter.uniform(7, 15)
        if not _clear_of(x, y, side * 0.6, boxes):
            continue
        placed += 1
        colour = (*scatter.choice(colours)[:3], alpha)
        angle = scatter.uniform(0, math.pi)
        shape = (side * scale, angle, scatter.random(), 3 * scale)
        _piece(draw, (x * scale, y * scale), shape, colour)
    canvas.alpha_composite(large.resize((width, height), Image.Resampling.LANCZOS))


def _clear_of(x: float, y: float, reach: float, boxes: Sequence[Box]) -> bool:
    return all(
        x + reach < left or x - reach > right or y + reach < top or y - reach > bottom
        for left, top, right, bottom in boxes
    )


def _piece(
    draw: ImageDraw.ImageDraw,
    center: Tuple[float, float],
    shape: Tuple[float, float, float, int],
    colour: Colour,
) -> None:
    x, y = center
    side, angle, kind, stroke = shape
    if kind < 0.5:
        half_width, half_height = side / 2, side * 0.21
        corners = [
            (-half_width, -half_height),
            (half_width, -half_height),
            (half_width, half_height),
            (-half_width, half_height),
        ]
        draw.polygon(
            [
                (
                    x + across * math.cos(angle) - down * math.sin(angle),
                    y + across * math.sin(angle) + down * math.cos(angle),
                )
                for across, down in corners
            ],
            fill=colour,
        )
    elif kind < 0.78:
        radius = side * 0.3
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)
    else:
        radius = side * 0.55
        draw.arc(
            (x - radius, y - radius, x + radius, y + radius),
            start=math.degrees(angle),
            end=math.degrees(angle) + 110,
            fill=colour,
            width=stroke,
        )


def tile(
    canvas: Image.Image,
    box: Tuple[int, int, int, int],
    paint: Shapes,
    words: Tuple[str, str],
    *,
    size: int,
    fill: Colour,
    inks: Tuple[RGB, RGB],
    faces: Tuple[str, str] = (Style.FONT, Style.FONT),
) -> None:
    """A rounded tile of `fill` in `box` (left, top, width, height): the icon `paint`
    and the first of `words` on its first line, the second under them, each in its
    one of `inks` and `faces`, the second at `size` pixels and the first up to five
    more."""
    left, top, width, height = box
    value, label = words
    value_ink, label_ink = inks
    value_face, label_face = faces
    rounded_box(canvas, (left, top, left + width, top + height), 16, fill)
    side = int(size * 1.2)
    icon(canvas, paint, side, (left + 14, top + 10))
    draw = ImageDraw.Draw(canvas)
    value_font, shown = fit_text(value, width - side - 34, size + 5, size, value_face)
    draw.text(
        (left + 24 + side, top + 10 + side * 0.82),
        shown,
        font=value_font,
        fill=value_ink,
        anchor="ls",
    )
    label_font, written = fit_text(label, width - 28, size, size, label_face)
    draw.text(
        (left + 14, top + height - 14),
        written,
        font=label_font,
        fill=label_ink,
        anchor="ls",
    )


def initials(
    name: str, diameter: int, colours: Tuple[RGB, RGB], face: str = Style.FONT
) -> Image.Image:
    """A disc of the first of `colours` with the first letter of each word of
    `name`, four at most, in the second: what stands in for a picture a server or a
    member does not have."""
    fill, ink = colours
    letters = "".join(word[0] for word in drawable(name, face).split())[:4]

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.ellipse((0, 0, diameter * scale - 1, diameter * scale - 1), fill=fill)

    disc = smooth((diameter, diameter), paint)
    letters_font, shown = fit_text(
        letters, diameter * 0.78, int(diameter * 0.42), 6, face
    )
    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).text(
        (diameter / 2, diameter / 2 + 1),
        shown,
        font=letters_font,
        fill=255,
        anchor="mm",
    )
    disc.paste(Image.new("RGBA", disc.size, (*ink, 255)), mask=mask)
    return disc


def drawable(text: str, face: str = Style.FONT) -> str:
    """`text` without the characters the font `face` has no glyph for, its spaces
    collapsed."""
    return " ".join("".join(char for char in text if _has_glyph(char, face)).split())


def fit_text(
    text: str, width: float, largest: int, smallest: int, face: str = Style.FONT
) -> Tuple[ImageFont.FreeTypeFont, str]:
    """The drawable part of `text` in the largest size from `largest` down to
    `smallest` that fits in `width` pixels, cut with an ellipsis at `smallest`."""
    shown = drawable(text, face)
    size = largest
    while size > smallest and font(size, face).getlength(shown) > width:
        size -= 1

    chosen = font(size, face)
    if chosen.getlength(shown) <= width:
        return chosen, shown
    return chosen, _cut(shown, chosen, width)


def wrap_text(
    text: str, width: float, size: int, lines: int, face: str = Style.FONT
) -> Tuple[ImageFont.FreeTypeFont, Tuple[str, ...]]:
    """The drawable part of `text` at `size` pixels, broken between words into
    `lines` lines at most of `width` pixels at most, a word too long for a line
    broken where the line ends, and the last line cut with an ellipsis when the rest
    does not fit."""
    chosen = font(size, face)
    wrapped: list[str] = []
    current = ""
    for word in _pieces(drawable(text, face), chosen, width):
        trial = f"{current} {word}".strip()
        if chosen.getlength(trial) <= width:
            current = trial
            continue
        wrapped.append(current)
        current = word
    if current:
        wrapped.append(current)
    if len(wrapped) <= lines:
        return chosen, tuple(wrapped)
    kept = wrapped[:lines]
    kept[-1] = _cut(f"{kept[-1]} {wrapped[lines]}", chosen, width)
    return chosen, tuple(kept)


def fit_lines(
    text: str,
    width: float,
    largest: int,
    smallest: int,
    face: str = Style.FONT,
    one_line_smallest: Optional[int] = None,
) -> Lines:
    """The drawable part of `text` on one line, at the largest size from `largest`
    down to `one_line_smallest` that fits `width`; else on two lines broken between
    words, at the largest size down to `smallest` that fits; else two lines at
    `smallest`, the second cut with an ellipsis, or one cut line for a single word:
    each line with its font."""
    shown = drawable(text, face)
    for size in range(largest, (one_line_smallest or smallest) - 1, -1):
        if font(size, face).getlength(shown) <= width:
            return ((font(size, face), shown),)

    words = shown.split()
    for size in range(largest, smallest - 1, -1):
        chosen = font(size, face)
        lines = _by_words(words, chosen, width)
        if len(lines) <= 2 and all(chosen.getlength(line) <= width for line in lines):
            return tuple((chosen, line) for line in lines)

    chosen = font(smallest, face)
    first = _by_words(words, chosen, width)[0]
    if len(words) > 1 and chosen.getlength(first) <= width:
        rest = shown[len(first) :].strip()
        return ((chosen, first), fit_text(rest, width, smallest, smallest, face))
    return (fit_text(shown, width, smallest, smallest, face),)


def _by_words(
    words: Sequence[str], face: ImageFont.FreeTypeFont, width: float
) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if current and face.getlength(trial) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    return [*lines, current] if current or not lines else lines


def cap_height(face: ImageFont.FreeTypeFont) -> int:
    """How far a capital letter of `face` stands above its baseline, in pixels."""
    return int(round(-face.getbbox("H", anchor="ls")[1]))


def lines_height(lines: Lines, leading: float = 1.12) -> int:
    """How tall `lines` stand, from the top of the first one's capitals to the last
    one's baseline, each baseline `leading` times its size under the one above."""
    first = cap_height(lines[0][0]) if lines else 0
    return first + sum(round(face.size * leading) for face, _line in lines[1:])


def draw_lines(
    canvas: Image.Image,
    corner: Tuple[float, float],
    lines: Lines,
    ink: Colour,
    align: str = "l",
    leading: float = 1.12,
) -> None:
    """Draw `lines` in `ink` from `corner`, its y the top of the first one's
    capitals, each aligned on its x to the left, the centre or the right (`l`, `c`,
    `r`), each baseline `leading` times its size under the one above."""
    x, top = corner
    draw = ImageDraw.Draw(canvas)
    anchor = {"l": "ls", "c": "ms", "r": "rs"}[align]
    baseline = top + (cap_height(lines[0][0]) if lines else 0)
    for index, (face, line) in enumerate(lines):
        if index:
            baseline += round(face.size * leading)
        draw.text((x, baseline), line, font=face, fill=ink, anchor=anchor)


def spaced_width(text: str, face: ImageFont.FreeTypeFont, spacing: float) -> float:
    """How wide `text` stands in `face` with `spacing` pixels between its letters."""
    widths = [face.getlength(char) for char in text]
    return sum(widths) + spacing * max(len(text) - 1, 0)


def spaced_text(
    canvas: Image.Image,
    baseline: Tuple[float, float],
    text: str,
    face: ImageFont.FreeTypeFont,
    ink: Colour,
    spacing: float,
) -> None:
    """Draw `text` in `face` and `ink` with `spacing` pixels between its letters,
    centred on the x of `baseline` and standing on its y."""
    x, y = baseline
    left = x - spaced_width(text, face, spacing) / 2
    draw = ImageDraw.Draw(canvas)
    for char in text:
        draw.text((left, y), char, font=face, fill=ink, anchor="ls")
        left += face.getlength(char) + spacing


def centered_lines(
    canvas: Image.Image,
    lines: Sequence[str],
    center: Tuple[int, int],
    line_height: int,
    face: ImageFont.FreeTypeFont,
    ink: RGB,
) -> None:
    """Draw `lines` in `face` and `ink`, each centred on the x of `center`, the first
    one's baseline at its y and each next one `line_height` pixels below."""
    x, baseline = center
    draw = ImageDraw.Draw(canvas)
    for index, line in enumerate(lines):
        draw.text(
            (x, baseline + index * line_height),
            line,
            font=face,
            fill=ink,
            anchor="ms",
        )


def _pieces(text: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    pieces: list[str] = []
    for word in text.split():
        rest = word
        while len(rest) > 1 and face.getlength(rest) > width:
            cut = len(rest) - 1
            while cut > 1 and face.getlength(rest[:cut]) > width:
                cut -= 1
            pieces.append(rest[:cut])
            rest = rest[cut:]
        pieces.append(rest)
    return pieces


def _cut(text: str, face: ImageFont.FreeTypeFont, width: float) -> str:
    shown = text
    while shown and face.getlength(f"{shown.rstrip()}…") > width:
        shown = shown[:-1]
    return f"{shown.rstrip()}…" if shown else ""


@lru_cache(maxsize=4096)
def _has_glyph(char: str, face: str) -> bool:
    return char.isspace() or _glyph(char, face) != _glyph("￿", face)


@lru_cache(maxsize=4096)
def _glyph(char: str, face: str) -> Tuple[Tuple[float, ...], bytes]:
    probe = font(32, face)
    left, top, right, bottom = probe.getbbox(char)
    canvas = Image.new("L", (max(int(right - left), 1), max(int(bottom - top), 1)))
    ImageDraw.Draw(canvas).text((-left, -top), char, font=probe, fill=255)
    return (left, top, right, bottom, probe.getlength(char)), canvas.tobytes()
