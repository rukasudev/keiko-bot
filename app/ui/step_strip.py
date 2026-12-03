"""The step strip a numbered setup screen draws under its description: one circle per
step on a line, the steps done checked, the current one filled with its number and
the next ones outlined."""

from __future__ import annotations

from functools import cache
from io import BytesIO

from PIL import Image, ImageColor, ImageDraw, ImageFont

from app.constants import FormConstants
from app.constants import ViewConstants as view_constants
from app.core import design


def strip_name(number: int, count: int) -> str:
    """The file name the strip of step `number` of `count` is attached as."""
    return f"step-{number}-of-{count}.png"


@cache
def strip_png(number: int, count: int) -> bytes:
    """The strip of step `number` of `count`, a transparent PNG at `STEP_STRIP_SCALE`
    times `STEP_STRIP_SIZE`, painted larger and scaled down so every edge is smooth,
    once per process."""
    width, height = view_constants.STEP_STRIP_SIZE
    zoom = view_constants.STEP_STRIP_SCALE * 4
    painted = Image.new("RGBA", (width * zoom, height * zoom))
    halo = Image.new("RGBA", painted.size)
    pen = ImageDraw.Draw(painted)
    radius, middle = 19, height / 2
    span = width - 2 * (radius + 5)
    centres = [radius + 5 + span * index / max(count - 1, 1) for index in range(count)]
    blue = ImageColor.getrgb(f"#{design.colour('brand')}")
    muted = ImageColor.getrgb(f"#{design.colour('muted')}")

    for index, (left, right) in enumerate(zip(centres, centres[1:])):
        line = (left + radius + 9, middle - 1.5, right - radius - 9, middle + 1.5)
        reached = index + 2 <= number
        pen.rounded_rectangle(
            _zoomed(line, zoom), radius=1.5 * zoom, fill=blue if reached else muted
        )

    font = ImageFont.truetype(
        str(FormConstants.ASSETS_ROOT / "fonts" / "Poppins-Bold.ttf"), 20 * zoom
    )
    for step, centre in enumerate(centres, start=1):
        circle = (centre - radius, middle - radius, centre + radius, middle + radius)
        if step < number:
            pen.ellipse(_zoomed(circle, zoom), fill=blue)
            _check(pen, centre, middle, zoom)
        elif step == number:
            ringed = (circle[0] - 4, circle[1] - 4, circle[2] + 4, circle[3] + 4)
            ImageDraw.Draw(halo).ellipse(_zoomed(ringed, zoom), fill=(*blue[:3], 70))
            pen.ellipse(_zoomed(circle, zoom), fill=blue)
            _number(pen, str(step), (centre * zoom, middle * zoom), font, (255,) * 3)
        else:
            pen.ellipse(_zoomed(circle, zoom), outline=muted, width=3 * zoom)
            _number(
                pen, str(step), (centre * zoom, middle * zoom), font, (150, 154, 163)
            )

    shown = Image.alpha_composite(halo, painted).resize(
        (
            width * view_constants.STEP_STRIP_SCALE,
            height * view_constants.STEP_STRIP_SCALE,
        ),
        Image.Resampling.LANCZOS,
    )
    written = BytesIO()
    shown.quantize(64, method=Image.Quantize.FASTOCTREE).save(
        written, "PNG", optimize=True
    )
    return written.getvalue()


def _zoomed(
    box: tuple[float, float, float, float], zoom: int
) -> tuple[float, float, float, float]:
    left, top, right, bottom = box
    return (left * zoom, top * zoom, right * zoom, bottom * zoom)


def _check(pen: ImageDraw.ImageDraw, centre: float, middle: float, zoom: int) -> None:
    size = 15
    points = [
        (centre - 0.42 * size, middle + 0.02 * size),
        (centre - 0.12 * size, middle + 0.32 * size),
        (centre + 0.44 * size, middle - 0.30 * size),
    ]
    pen.line(
        [(left * zoom, top * zoom) for left, top in points],
        fill=(255, 255, 255),
        width=int(3.6 * zoom),
        joint="curve",
    )

    for left, top in (points[0], points[-1]):
        cap = (left - 1.8, top - 1.8, left + 1.8, top + 1.8)
        pen.ellipse(_zoomed(cap, zoom), fill=(255, 255, 255))


def _number(
    pen: ImageDraw.ImageDraw,
    label: str,
    centre: tuple[float, float],
    font: ImageFont.FreeTypeFont,
    colour: tuple[int, ...],
) -> None:
    left, top, right, bottom = pen.textbbox((0, 0), label, font=font)
    across = centre[0] - (right - left) / 2 - left
    down = centre[1] - (bottom - top) / 2 - top
    pen.text((across, down), label, font=font, fill=colour)
