"""The step strip a numbered setup screen draws under its description, the owner's
numbered design (step 52, round 2): one circle per step on a line, the steps done
checked in Keiko's blue, the current one filled blue with its number, the next ones
outlined grey, the line blue up to the current step and grey after it."""

import re
from io import BytesIO

import pytest
from PIL import Image, ImageColor

from app.constants import ViewConstants
from app.core.design import colour
from app.ui.step_strip import strip_name, strip_png
from tests.helpers.discord_limits import MAX_ATTACHMENT_BYTES, MAX_ATTACHMENTS

pytestmark = pytest.mark.unit

BLUE = ImageColor.getrgb(f"#{colour('brand')}")
MUTED = ImageColor.getrgb(f"#{colour('muted')}")
WHITE = (255, 255, 255)
STRIPS = [(number, count) for count in range(2, 7) for number in range(1, count + 1)]


def _painted(number, count):
    return Image.open(BytesIO(strip_png(number, count))).convert("RGBA")


def _geometry(count):
    """Where each circle's centre, the line's height and a circle's radius fall on
    the picture, from the logical size it is drawn at."""
    scale = ViewConstants.STEP_STRIP_SCALE
    width, height = ViewConstants.STEP_STRIP_SIZE
    radius = 19
    first, last = radius + 5, width - radius - 5
    centres = [
        (first + (last - first) * index / (count - 1)) * scale for index in range(count)
    ]
    return centres, height / 2 * scale, radius * scale


def _near(pixel, colour, tolerance=24):
    return pixel[3] > 230 and all(
        abs(channel - wanted) <= tolerance for channel, wanted in zip(pixel, colour)
    )


def _whites(picture, centre, middle, radius):
    box = (
        int(centre - radius),
        int(middle - radius),
        int(centre + radius),
        int(middle + radius),
    )
    return sum(1 for pixel in picture.crop(box).getdata() if _near(pixel, WHITE, 40))


@pytest.mark.parametrize("number,count", STRIPS)
def test_each_step_reads_done_current_or_next(number, count):
    picture = _painted(number, count)
    centres, middle, radius = _geometry(count)

    for step, centre in enumerate(centres, start=1):
        inside = picture.getpixel((int(centre), int(middle - radius * 0.75)))
        rim = picture.getpixel((int(centre), int(middle - radius + 3)))
        if step <= number:
            assert _near(inside, BLUE), f"step {step} of {count}, on {number}: filled"
            assert _whites(picture, centre, middle, radius) > 40, "a check or a number"
        else:
            assert inside[3] < 20, f"step {step} of {count}, on {number}: outlined"
            assert _near(rim, MUTED), f"step {step} of {count}, on {number}: grey ring"
            assert _whites(picture, centre, middle, radius) == 0, "a grey number"


@pytest.mark.parametrize("number,count", STRIPS)
def test_the_line_is_blue_up_to_the_current_step_and_grey_after_it(number, count):
    picture = _painted(number, count)
    centres, middle, _radius = _geometry(count)

    drawn = [
        picture.getpixel((int((left + right) / 2), int(middle)))
        for left, right in zip(centres, centres[1:])
    ]

    assert [_near(pixel, BLUE) for pixel in drawn] == [
        index + 2 <= number for index in range(count - 1)
    ]
    assert all(_near(pixel, BLUE) or _near(pixel, MUTED) for pixel in drawn)


def test_the_current_step_wears_a_halo_and_a_done_step_a_check_not_a_number():
    picture = _painted(2, 3)
    (done, current, _next), middle, radius = _geometry(3)

    halo = picture.getpixel((int(current), int(middle - radius - 4)))
    beside_done = picture.getpixel((int(done), int(middle - radius - 4)))
    check_corner = picture.getpixel(
        (int(done - 0.12 * 15 * 2), int(middle + 0.32 * 15 * 2))
    )

    assert 20 < halo[3] < 200, "a soft blue ring around the current step"
    assert beside_done[3] < 20, "no ring around a step done"
    assert _near(check_corner, WHITE, 40), "the corner of the check"


def test_the_strip_is_a_transparent_png_at_twice_its_size_and_painted_once():
    width, height = ViewConstants.STEP_STRIP_SIZE
    scale = ViewConstants.STEP_STRIP_SCALE
    picture = Image.open(BytesIO(strip_png(1, 3)))

    assert (picture.format, picture.size) == ("PNG", (width * scale, height * scale))
    assert picture.convert("RGBA").getpixel((0, 0))[3] == 0
    assert (
        picture.convert("RGBA").getpixel((width * scale - 1, height * scale - 1))[3]
        == 0
    )
    assert strip_png(1, 3) is strip_png(1, 3)
    assert strip_png(1, 3) != strip_png(2, 3) != strip_png(2, 4)


def test_every_strip_fits_discord_and_costs_a_few_kilobytes_per_edit():
    """The strip is a file every edit of a setup uploads again: a few kilobytes, far
    below Discord's limit for a file, under a name Discord keeps as it is, and with
    the intro's picture still two of the files a message may carry."""
    for number, count in [*STRIPS, (12, 12)]:
        assert len(strip_png(number, count)) < min(16 * 1024, MAX_ATTACHMENT_BYTES)
        assert re.fullmatch(r"step-\d+-of-\d+\.png", strip_name(number, count))
    assert MAX_ATTACHMENTS >= 2
