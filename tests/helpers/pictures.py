"""A picture Keiko painted, opened to look at: its pixels by colour."""

from collections.abc import Callable
from io import BytesIO

from PIL import Image

Colour = tuple[int, int, int]


def opened(painted: bytes) -> Image.Image:
    """The PNG `painted`, in RGB."""
    picture = Image.open(BytesIO(painted))
    assert picture.format == "PNG"
    return picture.convert("RGB")


def pixels(picture: Image.Image, matches: Callable[[Colour], bool]) -> int:
    """How many pixels of `picture` have a colour `matches` accepts."""
    return sum(
        count
        for count, color in picture.getcolors(picture.width * picture.height)
        if matches(color)
    )
