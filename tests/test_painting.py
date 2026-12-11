"""The shared painter: Keiko's font found from any working folder, a picture that
covers its canvas edge to edge, a backdrop with or without a picture, a round picture
clear around its circle, smooth shapes, confetti that keeps off what it must not
cover, a badge at least as wide as tall, a glow cut at the canvas's edge, text that
never runs past the width it is given on one line or two, spaced text, and every
picture painted counted under its name with how long it took."""

import pytest
from PIL import Image, ImageDraw

from app.ui import painting

pytestmark = pytest.mark.unit


def test_the_font_is_found_whatever_folder_keiko_runs_from(tmp_path, monkeypatch):
    """Every picture Keiko paints finds its font in Keiko's own files, not in the
    folder it was started from."""
    monkeypatch.chdir(tmp_path)
    painting.font.cache_clear()

    assert painting.font(24).getname() == ("Poppins", "Bold")


@pytest.mark.parametrize("size", [(1200, 300), (300, 1200), (64, 64)])
def test_a_cover_fills_the_whole_canvas_whatever_the_picture_shape(size):
    picture = Image.new("RGB", size, "teal")

    covered = painting.blurred_cover(picture, (900, 300), 12)

    assert covered.size == (900, 300)
    assert covered.getchannel("A").getextrema() == (255, 255)


def test_a_round_picture_is_clear_outside_its_circle_and_solid_inside():
    rounded = painting.round_picture(Image.new("RGB", (256, 256), "gold"), 100)

    assert rounded.size == (100, 100)
    assert rounded.getpixel((2, 2))[3] == 0
    assert rounded.getpixel((50, 50)) == (255, 215, 0, 255)


def test_a_smooth_shape_blends_its_edge_into_the_background():
    def disc(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.ellipse((0, 0, 40 * scale, 40 * scale), fill="white")

    alpha = painting.smooth((40, 40), disc).getchannel("A")

    assert alpha.getpixel((20, 20)) == 255 and alpha.getpixel((0, 0)) == 0
    assert any(0 < alpha.getpixel((x, 20)) < 255 for x in range(4))


def test_a_text_that_fits_keeps_the_largest_size():
    chosen, shown = painting.fit_text("Ana", 400, 40, 20)

    assert (chosen.size, shown) == (40, "Ana")


def test_a_longer_text_shrinks_to_fit_before_it_is_cut():
    name = "Bartholomew Montgomery"

    chosen, shown = painting.fit_text(name, painting.font(30).getlength(name), 40, 20)

    assert (chosen.size, shown) == (30, name)


@pytest.mark.parametrize("width", [40, 120, 300])
def test_a_text_too_long_at_the_smallest_size_ends_in_an_ellipsis(width):
    name = "Bartholomew Montgomery-Welles " * 3

    chosen, shown = painting.fit_text(name, width, 30, 20)

    assert chosen.size == 20
    assert shown.endswith("…")
    assert chosen.getlength(shown) <= width


def test_a_character_the_font_cannot_draw_is_left_out_instead_of_a_box():
    """A display name with an emoji or a script the font lacks shows the letters it
    can draw, never an empty box for the others; a name with none shows nothing."""
    assert painting.drawable("Ana 🎮 Clara ✨") == "Ana Clara"
    assert painting.drawable("Nível 87 · ação") == "Nível 87 · ação"
    assert painting.fit_text("🎮✨漢字", 300, 30, 20)[1] == ""


async def test_a_picture_painted_is_counted_under_its_name_with_its_time():
    """An operator reads how many pictures of each kind Keiko painted and how long
    they took, never who they were for."""
    from prometheus_client import REGISTRY

    def sample(name):
        return REGISTRY.get_sample_value(name, {"picture": "sample"}) or 0.0

    before = sample("keiko_pictures_painted_seconds_count")

    painted = await painting.painted("sample", lambda: b"png")

    assert painted == b"png"
    assert sample("keiko_pictures_painted_seconds_count") == before + 1
    assert sample("keiko_pictures_painted_seconds_sum") >= 0


def test_the_smallest_text_reads_at_eleven_pixels_on_a_phone():
    """A phone shows a chat picture 291 pixels wide: a picture 600 wide draws no text
    under 23 pixels, one 291 wide none under 11."""
    assert (painting.smallest_text(600), painting.smallest_text(291)) == (23, 11)


@pytest.mark.parametrize(
    "text, cut",
    [
        ("Ilustradora nas horas vagas e sempre nas calls de sexta.", False),
        ("x" * 150, True),
        ("Oi " * 80, True),
    ],
    ids=["words", "one long word", "more than fits"],
)
def test_a_wrapped_text_never_runs_past_its_width_or_its_lines(text, cut):
    """Every line fits the width, a word longer than a line is broken where the line
    ends, and a text longer than the lines allow ends in an ellipsis."""
    chosen, lines = painting.wrap_text(text, 300, 24, 3)

    assert 1 <= len(lines) <= 3
    assert all(chosen.getlength(line) <= 300 for line in lines)
    assert lines[-1].endswith("…") is cut


def test_a_server_with_no_icon_gets_the_initials_of_its_words():
    """Up to four initials, in the ink colour, on a disc of the fill colour."""
    grey, white = (79, 84, 92), (255, 255, 255)
    disc = painting.initials("Taverna dos Dados Rolados", 64, (grey, white))

    colours = {colour[:3] for _count, colour in disc.getcolors(64 * 64)}
    assert grey in colours and white in colours
    assert disc.getpixel((1, 1))[3] == 0


def test_confetti_never_lands_on_what_it_keeps_out_of():
    """Pieces are scattered over the canvas, none of them on a box it must keep out
    of, the same way for the same seed."""
    kept = (100, 100, 300, 300)

    def sprinkled():
        canvas = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        painting.confetti(canvas, [kept], 80, 7, [(255, 64, 129), (64, 196, 255)])
        return canvas

    first, again = sprinkled(), sprinkled()
    alpha = first.getchannel("A")

    assert alpha.crop(kept).getextrema() == (0, 0)
    assert alpha.getextrema()[1] > 0
    assert first.tobytes() == again.tobytes()


def test_confetti_told_a_lower_opacity_is_fainter():
    def strongest(**told):
        canvas = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
        painting.confetti(canvas, [], 30, 3, [(255, 64, 129)], **told)
        return canvas.getchannel("A").getextrema()[1]

    assert 0 < strongest(alpha=120) < strongest()


def test_a_smooth_round_picture_blends_its_edge():
    """The hard cut is all or nothing at the circle's edge; the smooth one blends."""
    picture = Image.new("RGB", (256, 256), "gold")

    hard = painting.round_picture(picture, 100).getchannel("A")
    soft = painting.round_picture(picture, 100, smooth_edge=True).getchannel("A")

    assert {value for _count, value in hard.getcolors()} == {0, 255}
    assert len(soft.getcolors()) > 2


@pytest.mark.parametrize(
    ("text", "lines", "cut"),
    [
        ("Ana", 1, False),
        ("Beatriz Albuquerque", 2, False),
        ("Bartholomew Montgomery-Welles Junior da Silva", 2, True),
        ("W" * 40, 1, True),
    ],
    ids=["short", "two words", "too long for two lines", "one long word"],
)
def test_a_name_takes_one_line_or_two_and_is_cut_past_them(text, lines, cut):
    """A name keeps one line while it fits, breaks between words onto a second one,
    and past two lines at the smallest size ends in an ellipsis, never past its
    width."""
    fitted = painting.fit_lines(text, 204, 32, 28, one_line_smallest=28)

    assert len(fitted) == lines
    assert all(face.getlength(line) <= 204 for face, line in fitted)
    assert fitted[-1][1].endswith("…") is cut


def test_a_badge_is_at_least_as_wide_as_it_is_tall():
    canvas = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    style = {"height": 50, "pad": 0, "border": 5, "border_colour": (8, 9, 12, 255)}

    one = painting.badge(
        canvas, (100, 100), "1", 30, ((255, 204, 77), (0, 0, 0)), **style
    )
    many = painting.badge(
        canvas, (100, 100), "1234", 30, ((255, 204, 77), (0, 0, 0)), **style
    )

    assert one == (60, 60)
    assert many[0] > many[1] == 60


def test_a_glow_past_the_edge_paints_only_what_falls_on_the_canvas():
    canvas = Image.new("RGBA", (100, 100), (0, 0, 0, 0))

    painting.halo(canvas, (0, 0), 120, (255, 204, 77, 200), 10)

    alpha = canvas.getchannel("A")
    assert canvas.size == (100, 100)
    assert alpha.getpixel((5, 5)) > 0 and alpha.getpixel((95, 95)) == 0


@pytest.mark.parametrize("picture", [None, Image.new("RGB", (64, 64), "teal")])
def test_a_backdrop_covers_its_size_with_or_without_a_picture(picture):
    """Without a picture the backdrop is a gradient of the colour it falls back to;
    either way it covers the whole canvas, solid."""
    canvas = painting.backdrop(
        picture, (720, 300), (79, 151, 249), (150, 235), 14, (14, 16, 20)
    )

    assert canvas.size == (720, 300)
    assert canvas.getchannel("A").getextrema() == (255, 255)
    if picture is None:
        assert canvas.getpixel((10, 10)) != canvas.getpixel((710, 290))


def test_spaced_text_is_wider_the_more_space_between_its_letters():
    face = painting.font(28)

    widths = [
        painting.spaced_width("DESDE SEMPRE", face, spacing) for spacing in (0, 4)
    ]

    assert widths[1] - widths[0] == 4 * (len("DESDE SEMPRE") - 1)


def test_a_ring_badge_grows_from_the_circles_bottom_and_stays_inside_it():
    """The badge fills the bottom of the circle up to its height, leaves the middle
    of the picture alone and never spills past the circle."""
    canvas = Image.new("RGBA", (200, 200), (0, 0, 0, 0))

    painting.ring_badge(
        canvas, (100, 100), 200, (80, 40), "7", 24, ((255, 0, 0), (255, 255, 255))
    )

    alpha = canvas.getchannel("A")
    assert alpha.getpixel((100, 194)) == 255
    assert alpha.getpixel((100, 150)) == 0
    assert alpha.getpixel((150, 194)) == 0
    assert alpha.getpixel((3, 197)) == 0


def test_a_pendant_hangs_below_its_ring_and_leaves_the_inside_alone():
    """The tab starts at the ring's inner edge, hangs past the ring, and covers
    nothing above it inside the ring."""
    canvas = Image.new("RGBA", (200, 280), (0, 0, 0, 0))

    painting.pendant(
        canvas, (100, 100), (180, 10), "7", 24, ((255, 0, 0), (255, 255, 255))
    )

    _body, hang = painting.pendant_size(24, 10)
    alpha = canvas.getchannel("A")
    assert hang > 0
    assert alpha.getpixel((100, 190 + hang // 2)) == 255
    assert alpha.getpixel((100, 150)) == 0
