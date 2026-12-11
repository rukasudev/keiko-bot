"""The pictures of XP and levels. The profile: one card 600 pixels wide and as tall as
what it holds, for a member with nothing yet as for one at level 87 whose name, roles
and About me are too long for their lines; the server's initials when it has no
icon, the badge beside the name of a member who joined recently, the place and the
tiles left out when the member hides them, a theme that changes the look. The level
up, the digest and the podium: 720 wide for one member as for many, with or without
an avatar and a server icon, a long name cut to its room; the digest's group photo
of fourteen faces at most and a disc for the rest, its faces smaller and in two rows
the more people, its strip wrapping a long server name and keeping the day in the
reader's language; the podium's open places. Every text at a size a
phone still reads, each picture counted with its painting time, and painting them
never freezes Keiko.

The members of `samples()` and `celebrations()` are also the pictures to look at:
`pytest tests/test_levels_profile.py -k sample --basetemp=<folder>` leaves each PNG
under `<folder>/test_each_sample_*`.
"""

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.commands.levels.profile import (
    Celebrated,
    DigestCard,
    LevelUpCard,
    PodiumCard,
    Portrait,
    ProfileCard,
    ProfileRole,
    ProfileTheme,
    ProfileTile,
    paint_digest,
    paint_level_up,
    paint_podium,
    paint_profile,
)
from app.constants import Commands
from app.core.design import colour
from app.ui import painting
from tests.helpers.loop import MIN_TICKS, ticks_while
from tests.helpers.pictures import opened, pixels

pytestmark = pytest.mark.unit

ASSETS = Path(__file__).resolve().parents[1] / "app" / "assets" / "welcome"
LONG_ABOUT = (
    "Mestre de RPG há doze anos, colecionador de dados raros e fã de trilhas sonoras "
    "épicas. Às sextas narro a campanha de Eldória: chegue cedo, traga café"
)


def tiles(messages, voice, chat, call, joined, account, lit=(True,) * 4):
    """The six tiles a caller fills for a member, in Portuguese."""
    return (
        ProfileTile("messages", messages, "mensagens", bool(lit[0])),
        ProfileTile("voice", voice, "em call", bool(lit[1])),
        ProfileTile("chat_streak", chat, "seguidos no chat", bool(lit[2])),
        ProfileTile("voice_streak", call, "seguidos em call", bool(lit[3])),
        ProfileTile("in_server", joined, "no servidor", True),
        ProfileTile("on_discord", account, "no Discord", True),
    )


def drawn_avatar() -> Image.Image:
    picture = Image.new("RGB", (256, 256), (88, 101, 242))
    draw = ImageDraw.Draw(picture)
    draw.ellipse((48, 40, 208, 200), fill=(254, 231, 92))
    draw.ellipse((92, 96, 112, 116), fill="black")
    draw.ellipse((144, 96, 164, 116), fill="black")
    draw.arc((90, 110, 166, 170), start=20, end=160, fill="black", width=8)
    return picture


def photo_avatar() -> Image.Image:
    picture = Image.open(ASSETS / "custom_blur_preview.jpg").convert("RGB")
    side = min(picture.size)
    return picture.crop((0, 0, side, side)).resize((256, 256))


def samples() -> dict[str, ProfileCard]:
    """A new member with nothing yet, one in the middle who hides their information,
    and one at level 87 with everything."""
    return {
        "new_member": ProfileCard(
            name="Novato",
            avatar=None,
            server_name="Taverna dos Dados Rolados",
            server_icon=None,
            level="0",
            progress="0",
            goal="/ 100 XP",
            xp_in_level=0,
            xp_for_next=100,
            accent=0x4F97F9,
            badge="Membro novo",
            tiles=tiles("0", "0 min", "0 dias", "0 dias", "hoje", "2 meses", (0,) * 4),
        ),
        "mid_member": ProfileCard(
            name="Mariana",
            avatar=drawn_avatar(),
            server_name="Café com Código",
            server_icon=Image.new("RGB", (64, 64), (230, 140, 60)),
            level="12",
            progress="640",
            goal="/ 1.420 XP",
            xp_in_level=640,
            xp_for_next=1420,
            accent=0x4F97F9,
            rank="#7",
            rank_words="no ranking",
            place=7,
            roles=(ProfileRole("Moderação", 0xE74C3C), ProfileRole("Artista", 0)),
            about="Ilustradora nas horas vagas e sempre nas calls de sexta à noite.",
        ),
        "level_87": ProfileCard(
            name="Bartholomew Montgomery-Welles 🎮",
            avatar=photo_avatar(),
            server_name="Taverna dos Dados Rolados",
            server_icon=None,
            level="87",
            progress="31.870",
            goal="/ 42.295 XP",
            xp_in_level=31870,
            xp_for_next=42295,
            accent=0xE91E63,
            rank="#1",
            rank_words="no ranking",
            place=1,
            roles=(
                ProfileRole("Fundador", 0xF1C40F),
                ProfileRole("Mestre de RPG", 0x1ABC9C),
                ProfileRole("Server Booster", 0xF47FFF),
                ProfileRole("Moderação", 0xE74C3C),
            ),
            about=LONG_ABOUT,
            tiles=tiles("48.213", "612 h", "143 dias", "38 dias", "7 anos", "10 anos"),
        ),
    }


@pytest.mark.parametrize("sample", ["new_member", "mid_member", "level_87"])
async def test_each_sample_member_gets_a_picture_of_the_profile_width(sample, tmp_path):
    """Level 0 with no avatar and every count at zero, a member in the middle who
    hides their tiles, and a member at level 87 whose name has an emoji and whose
    roles and About me run long: each one is painted, 600 pixels wide."""
    painted = await paint_profile(samples()[sample])

    (tmp_path / f"{sample}.png").write_bytes(painted)
    assert opened(painted).width == Commands.LEVELS_PROFILE_WIDTH


async def test_every_text_reads_at_eleven_pixels_on_a_phone(monkeypatch):
    """A phone shows the picture 291 pixels wide; no text of the fullest profile is
    drawn smaller than 11 pixels there."""
    drawn = []
    text = ImageDraw.ImageDraw.text

    def recorded(self, position, shown, *args, **kwargs):
        if self.mode == "RGBA" and str(shown).strip():
            drawn.append(kwargs["font"].size)
        return text(self, position, shown, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recorded)
    await paint_profile(samples()["level_87"])

    assert len(drawn) > 15
    assert min(drawn) * 291 / Commands.LEVELS_PROFILE_WIDTH >= 11


async def test_a_member_who_hides_their_information_gets_a_shorter_picture():
    """The six tiles go with the information, and the picture ends under the bar."""
    member = samples()["level_87"]

    shown = opened(await paint_profile(member))
    hidden = opened(await paint_profile(replace(member, tiles=None)))

    assert hidden.height < shown.height - 200


async def test_a_member_who_hides_their_place_has_no_medal_beside_their_xp():
    """The gold of the first place reads beside the XP, gone once the member hides
    their place."""
    member = replace(samples()["level_87"], avatar=None)

    def gold(picture):
        return pixels(
            picture,
            lambda color: color[0] > 230 and 180 < color[1] < 225 and color[2] < 110,
        )

    shown = opened(await paint_profile(member))
    hidden = opened(await paint_profile(replace(member, rank="", place=0)))

    assert gold(shown) > gold(hidden) + 200


@pytest.mark.parametrize(
    "about, lines",
    [("Oi!", 1), (LONG_ABOUT, 3), ("x" * 150, 3)],
    ids=["short", "150 characters", "one long word"],
)
async def test_about_me_takes_as_many_lines_as_it_needs(about, lines):
    """What the member wrote is wrapped over three lines at most and the picture grows
    a line at a time; a word longer than a line is broken where the line ends
    instead of running off the picture."""
    member = replace(samples()["mid_member"], roles=())

    plain = opened(await paint_profile(replace(member, about="")))
    written = opened(await paint_profile(replace(member, about=about)))

    floor = painting.smallest_text(Commands.LEVELS_PROFILE_WIDTH)
    capital = painting.cap_height(painting.font(floor))
    grown = capital + (lines - 1) * round(floor * 1.38) + 20
    assert written.height - plain.height == grown


async def test_a_member_with_no_role_and_no_about_gets_the_bar_under_the_name():
    member = samples()["mid_member"]

    bare = opened(await paint_profile(replace(member, roles=(), about="")))
    full = opened(await paint_profile(member))

    assert bare.height < full.height


async def test_a_server_without_an_icon_shows_its_initials_instead():
    member = samples()["mid_member"]

    def orange(picture):
        return pixels(picture, lambda colour: colour == (230, 140, 60))

    with_icon = opened(await paint_profile(member))
    without = opened(await paint_profile(replace(member, server_icon=None)))

    assert orange(with_icon) > 300
    assert orange(without) == 0


async def test_more_xp_in_the_level_fills_more_of_the_bar():
    """The bar to the next level fills in proportion to the XP the member has in it,
    empty at none and full, never past full, once the level is reached."""
    accent = (0, 200, 83)
    base = replace(
        samples()["mid_member"], accent=0x00C853, avatar=None, xp_for_next=1000
    )

    filled = [
        pixels(
            opened(await paint_profile(replace(base, xp_in_level=xp))),
            lambda color: color == accent,
        )
        for xp in (0, 250, 500, 1000, 1500)
    ]

    assert filled[0] < filled[1] < filled[2] < filled[3] == filled[4]


async def test_a_running_streak_lights_its_flame_and_a_broken_one_stays_grey():
    def warm(color):
        red, green, blue = color
        return red >= 230 and 100 <= green <= 230 and blue <= 90

    member = samples()["new_member"]
    lit = tiles("0", "0 min", "3 dias", "0 dias", "hoje", "2 meses", (0, 0, 1, 0))

    unlit = opened(await paint_profile(member))
    burning = opened(await paint_profile(replace(member, tiles=lit)))

    assert pixels(unlit, warm) == 0
    assert pixels(burning, warm) > 0


async def test_a_new_member_wears_a_quiet_tag_under_their_name():
    """The tag sits with the roles, its words in the member's colour on a faint tint
    of it, never a pill filled with it, and only while they are new to the
    server."""
    accent = (0, 200, 83)
    member = replace(samples()["new_member"], accent=0x00C853, badge="")

    def coloured(picture):
        return pixels(picture, lambda colour: colour == accent)

    plain = opened(await paint_profile(member))
    tagged = opened(await paint_profile(replace(member, badge="Membro novo")))

    assert 300 < coloured(tagged) - coloured(plain) < 2000


async def test_a_theme_changes_the_look_without_another_painter():
    """A theme is a value: a fixed accent on a plain background paints the same card
    in its own colours."""
    gold = (255, 196, 0)
    theme = ProfileTheme(accent=gold, background="plain")
    member = samples()["mid_member"]

    plain = opened(await paint_profile(member))
    themed = opened(await paint_profile(replace(member, theme=theme)))

    assert pixels(plain, lambda color: color == gold) == 0
    assert pixels(themed, lambda color: color == gold) > 2000


async def test_painting_profiles_never_freezes_keiko():
    """The drawing runs on a thread: the event loop keeps answering everyone else
    while profiles are painted one after another."""
    member = samples()["level_87"]

    async def several():
        for _ in range(6):
            await paint_profile(member)

    assert await ticks_while(several()) >= MIN_TICKS


LONG_NAME = "Bartholomew Montgomery-Welles da Silva 🎮"
SERVER = "Taverna dos Dados Rolados"
LONG_SERVER = "Taverna dos Dados Rolados e Amigos do RPG"


def crowd(count, avatar=True, words="Nível {}"):
    """`count` members a digest or a podium shows, the first with a long name, each
    a level below the one before, written as `words`."""
    return tuple(
        Celebrated(
            Portrait(
                LONG_NAME if index == 0 else f"Membro {index}",
                drawn_avatar() if avatar else None,
                0xE91E63 if index % 2 else 0x4F97F9,
            ),
            words.format(50 - index),
        )
        for index in range(count)
    )


def digest_of(count, icon=None, server=SERVER, day="23 de novembro", avatar=True):
    """The digest of a day `count` members leveled up on: fourteen faces at most,
    thirteen and the rest on a disc past fourteen."""
    faces = crowd(min(count, 14), avatar, "{}")
    shown = faces if count <= 14 else faces[:13]
    more = f"+{count - len(shown)}" if count > len(shown) else ""
    return DigestCard(server, icon, day, " · ", shown, more)


def celebrations():
    """The level up, the digest and the podium, for one member and for many, with
    and without pictures."""
    icon = Image.new("RGB", (64, 64), (230, 140, 60))
    return {
        "level_up": LevelUpCard(
            Portrait(LONG_NAME, photo_avatar(), 0xE91E63), "50", SERVER, icon
        ),
        "level_up_bare": LevelUpCard(
            Portrait("Novato", None, 0x4F97F9), "1", SERVER, None
        ),
        "digest_one": digest_of(1, icon),
        "digest_two": digest_of(2, icon),
        "digest_six": digest_of(6, avatar=False),
        "digest_fourteen": digest_of(14, icon),
        "digest_sixty": digest_of(60, server=LONG_SERVER),
        "digest_english": digest_of(14, icon, day="November 23"),
        "podium_one": PodiumCard(
            SERVER,
            None,
            "Semana de 30 de novembro a 6 de dezembro de 2026",
            crowd(1, False),
            "vago",
            "30 nov a 6 dez 2026",
        ),
        "podium_three": PodiumCard(SERVER, icon, "Desde sempre", crowd(3), "vago"),
    }


PAINTERS = {"level_up": paint_level_up, "digest": paint_digest, "podium": paint_podium}


def painter_of(sample):
    return PAINTERS[
        sample.split("_")[0] if not sample.startswith("level_up") else "level_up"
    ]


def drawn_texts(monkeypatch):
    """Every text a picture draws from now on, with its font."""
    drawn = []
    text = ImageDraw.ImageDraw.text

    def recorded(self, position, shown, *args, **kwargs):
        if self.mode == "RGBA" and str(shown).strip():
            drawn.append((str(shown), kwargs["font"]))
        return text(self, position, shown, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recorded)
    return drawn


@pytest.mark.parametrize("sample", list(celebrations()))
async def test_each_sample_celebration_is_a_picture_720_wide(sample, tmp_path):
    """A level up with and without an avatar or a server icon, a digest of one,
    eight and a thousand members and a podium of one and of three: each painted,
    720 pixels wide."""
    painted = await painter_of(sample)(celebrations()[sample])

    (tmp_path / f"{sample}.png").write_bytes(painted)
    assert opened(painted).width == Commands.LEVELS_PICTURE_WIDTH


@pytest.mark.parametrize("sample", list(celebrations()))
async def test_every_text_of_a_celebration_reads_at_eleven_pixels_on_a_phone(
    sample, monkeypatch
):
    """A phone shows the picture 291 pixels wide; no text of a level up, a digest or
    a podium is drawn smaller than 11 pixels there, nor wider than the picture."""
    drawn = drawn_texts(monkeypatch)

    await painter_of(sample)(celebrations()[sample])

    sizes = [font.size for _text, font in drawn]
    widths = [font.getlength(text) for text, font in drawn]
    assert drawn
    assert min(sizes) * 291 / Commands.LEVELS_PICTURE_WIDTH >= 11
    assert max(widths) <= Commands.LEVELS_PICTURE_WIDTH - 56


async def test_a_long_name_is_cut_to_the_room_of_the_level_up(monkeypatch):
    """The level up's name shrinks to fit its line, and past the smallest size reads
    cut with an ellipsis, never running off the picture."""
    drawn = drawn_texts(monkeypatch)
    card = celebrations()["level_up"]

    await paint_level_up(replace(card, member=replace(card.member, name="W" * 32)))

    name = next(text for text, _font in drawn if text.startswith("WWW"))
    assert name.endswith("…")


async def test_the_level_up_ring_is_keikos_orange_or_the_given_roles_colour():
    """The full ring around the avatar and the level on it read in Keiko's orange,
    whatever the member's colour, and in the colour of the role the level gave when
    it gave one."""
    orange = painting.rgb(int(colour("secondary"), 16))
    green = (0, 200, 83)
    card = celebrations()["level_up_bare"]

    plain = opened(await paint_level_up(card))
    member_green = opened(
        await paint_level_up(
            replace(card, member=replace(card.member, accent=0x00C853))
        )
    )
    role_green = opened(await paint_level_up(replace(card, ring=0x00C853)))

    assert pixels(plain, lambda color: color == orange) > 5000
    assert pixels(member_green, lambda color: color == green) == 0
    assert pixels(member_green, lambda color: color == orange) > 5000
    assert pixels(role_green, lambda color: color == green) > 5000


async def test_a_dark_roles_ring_is_lightened_to_show_on_the_picture():
    """A role too dark to show on the picture rings the avatar in a lighter shade of
    its colour, never in the dark colour itself."""
    navy = (10, 20, 60)
    card = replace(celebrations()["level_up_bare"], ring=0x0A143C)

    painted = opened(await paint_level_up(card))

    assert pixels(painted, lambda color: color == navy) == 0
    assert pixels(painted, lambda color: color == painting.visible(navy)) > 5000


async def test_a_digest_shows_fourteen_faces_then_the_rest_on_a_disc(monkeypatch):
    """Up to fourteen people each have their face and their level; past fourteen,
    thirteen faces and a disc that says how many more."""
    drawn = drawn_texts(monkeypatch)

    await paint_digest(digest_of(14))
    fourteen = [text for text, _font in drawn]
    drawn.clear()
    await paint_digest(digest_of(60))
    sixty = [text for text, _font in drawn]

    assert [str(50 - index) for index in range(14)] == fourteen[:14]
    assert not any(text.startswith("+") for text in fourteen)
    assert "+47" in sixty and [str(50 - index) for index in range(13)] == [
        text for text in sixty if text.isdigit()
    ]


async def test_more_people_make_smaller_faces_then_a_second_row():
    """One person gets the largest face; up to seven share one row of smaller faces;
    more than seven take a second row."""
    one, six, fourteen = [
        opened(await paint_digest(digest_of(count))) for count in (1, 6, 14)
    ]

    assert six.height < one.height < fourteen.height


async def test_a_long_server_name_wraps_on_the_strip_and_keeps_its_day(monkeypatch):
    """The strip at the foot reads the server and the day on one line when they fit;
    a long name wraps onto a second line, never cut, and the day stays whole."""
    drawn = drawn_texts(monkeypatch)

    await paint_digest(digest_of(3, server=LONG_SERVER))

    footer = [text for text, _font in drawn if not text.isdigit()]
    assert " ".join(footer).replace(" · ", " ") == f"{LONG_SERVER} 23 de novembro"
    assert len(footer) == 2 and not any(text.endswith("…") for text in footer)


async def test_the_strip_reads_the_day_in_the_readers_language(monkeypatch):
    drawn = drawn_texts(monkeypatch)

    await paint_digest(digest_of(2, server="Café com Código", day="November 23"))

    assert "Café com Código · November 23" in [text for text, _font in drawn]


@pytest.mark.parametrize(
    ("period", "short", "shown"),
    [
        ("Semana de 23 a 29 de novembro de 2026", "23 a 29 nov 2026", 0),
        ("Semana de 30 de novembro a 6 de dezembro de 2026", "30 nov a 6 dez 2026", 1),
    ],
    ids=["fits", "too long"],
)
async def test_the_podium_writes_its_period_whole_or_its_shorter_way(
    monkeypatch, period, short, shown
):
    """The period with its year reads over the podium in capitals while it fits the
    picture at the size a phone reads; past that, its shorter way that keeps the
    days and the year."""
    drawn = drawn_texts(monkeypatch)
    card = replace(celebrations()["podium_three"], period=period, period_short=short)

    await paint_podium(card)

    letters = "".join(text for text, _font in drawn if len(text) == 1)
    assert (period, short)[shown].upper().replace(" ", "") in letters


async def test_a_podium_of_one_member_leaves_the_other_places_open(monkeypatch):
    drawn = drawn_texts(monkeypatch)

    await paint_podium(celebrations()["podium_one"])
    one = [text for text, _font in drawn]
    drawn.clear()
    await paint_podium(celebrations()["podium_three"])
    three = [text for text, _font in drawn]

    assert one.count("vago") == 2
    assert "vago" not in three


async def test_a_podium_of_a_period_reads_the_xp_first_and_the_level_under_it(
    monkeypatch,
):
    """On the podium of a week or a month each place reads the XP gained in it, with
    their level in a quieter line under it, and the picture grows by that line; all
    time reads only the level."""
    drawn = drawn_texts(monkeypatch)
    card = celebrations()["podium_three"]
    period = replace(
        card,
        places=tuple(
            replace(shown, figure=f"+{index}.420 XP", note=f"nv {44 - index}")
            for index, shown in enumerate(card.places, start=1)
        ),
    )

    level_only = opened(await paint_podium(card))
    drawn.clear()
    with_xp = opened(await paint_podium(period))

    texts = [text for text, _font in drawn]
    sizes = {text: font.size for text, font in drawn}
    assert "+1.420 XP" in texts and "nv 43" in texts
    assert sizes["+1.420 XP"] > sizes["nv 43"]
    assert with_xp.height > level_only.height


async def test_the_podium_crowns_its_first_place_in_gold():
    gold = (255, 204, 77)

    def golden(picture):
        return pixels(picture, lambda color: color == gold)

    assert golden(opened(await paint_podium(celebrations()["podium_three"]))) > 500


@pytest.mark.parametrize("sample", ["level_up", "digest_sixty", "podium_three"])
async def test_each_celebration_painted_is_counted_with_its_time(sample):
    """An operator reads how many level ups, digests and podiums Keiko painted and
    how long they took."""
    from prometheus_client import REGISTRY

    name = {"level": "levelup", "digest": "digest", "podium": "podium"}[
        sample.split("_")[0]
    ]

    def counted():
        found = REGISTRY.get_sample_value(
            "keiko_pictures_painted_seconds_count", {"picture": name}
        )
        return found or 0.0

    before = counted()
    await painter_of(sample)(celebrations()[sample])

    assert counted() == before + 1


async def test_painting_celebrations_never_freezes_keiko():
    """The drawing runs on a thread: the event loop keeps answering everyone else
    while level ups, digests and podiums are painted one after another."""
    samples_now = celebrations()

    async def several():
        for _ in range(2):
            for sample, card in samples_now.items():
                await painter_of(sample)(card)

    assert await ticks_while(several()) >= MIN_TICKS
