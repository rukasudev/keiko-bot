"""The pictures of XP and levels, in one look: a member's profile, 600 pixels wide and
as tall as what it holds (the avatar ringed in the member's colour with their level
on the ring, their name, the new member tag and their top roles, what they wrote
about themselves, the XP and the place in the ranking over the bar to the next level,
six lines of activity and time, and the server at the foot, the place and the lines
left out when the member hides them); a level up (confetti around the avatar in a
full ring of the member's colour, the level on a tab hanging from the ring, the name
under it and the server above); a day's
digest (a group photo of who leveled up, their faces side by side in their rings
with their level on each, a disc for the rest, confetti in the air above and the
server and the day in a strip at its foot); and a ranking's podium
(the first three, the first crowned in the middle, each with their place, name and
level, under the server and the period). How they look is a theme, every text at a
size a phone still reads."""

from dataclasses import dataclass, field
from typing import Callable, Literal, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from app.constants import Commands as constants
from app.constants import Style
from app.core import design
from app.ui import painting
from app.ui.painting import RGB, Box, Colour, Shapes

TileKind = Literal[
    "messages", "voice", "chat_streak", "voice_streak", "in_server", "on_discord"
]


@dataclass(frozen=True)
class ProfilePalette:
    """The colours of a theme, read from the `paint` colours of tokens.yml: the
    canvas with no avatar behind it, the veil over the avatar and the panel over the
    veil, the texts, lit and unlit, the disc of an open place, the bar's track, the
    dark ink on a bright accent, the disc of a server with no icon, the medals of the
    first three places, a lit and an unlit flame, outside and inside, the confetti of
    a celebration, the jewel of the first place's crown, and the group photo's sky,
    the strip at its foot with its hairline, the disc of the rest and its quiet text,
    and the profile's labels, its context line, its values at zero, its progress
    panel and the rules of its list."""

    canvas: RGB = design.paint("canvas")
    veil: Colour = design.paint_over("veil")
    panel: Colour = design.paint_over("panel")
    text: RGB = design.paint("text")
    muted: RGB = design.paint("muted")
    lit: RGB = design.paint("lit")
    unlit: RGB = design.paint("unlit")
    tile: Colour = design.paint_over("tile")
    track: Colour = design.paint_over("track")
    dark_ink: RGB = design.paint("dark_ink")
    server_disc: RGB = design.paint("server_disc")
    medals: Tuple[RGB, RGB, RGB] = (
        design.paint("medal_gold"),
        design.paint("medal_silver"),
        design.paint("medal_bronze"),
    )
    flame: Tuple[RGB, RGB] = (design.paint("flame_outer"), design.paint("flame_inner"))
    cold_flame: Tuple[RGB, RGB] = (
        design.paint("cold_flame_outer"),
        design.paint("cold_flame_inner"),
    )
    confetti: Tuple[RGB, ...] = (
        design.paint("confetti_pink"),
        design.paint("confetti_blue"),
        design.paint("confetti_yellow"),
        design.paint("confetti_green"),
        design.paint("confetti_purple"),
        design.paint("confetti_orange"),
    )
    jewel: RGB = design.paint("jewel")
    photo_sky: Tuple[RGB, RGB] = (design.paint("sky_top"), design.paint("sky_bottom"))
    photo_strip: Colour = design.paint_over("photo_strip")
    hairline: Colour = design.paint_over("hairline")
    rest_disc: RGB = design.paint("rest_disc")
    quiet: RGB = design.paint("quiet")
    label: RGB = design.paint("label")
    context: RGB = design.paint("context")
    dim: RGB = design.paint("dim")
    faint: Colour = design.paint_over("faint")
    rule: Colour = design.paint_over("rule")


@dataclass(frozen=True)
class ProfileTheme:
    """How the pictures of XP look: the palette, the accent (the member's colour, made
    bright enough to show, when None), the profile's background (the member's avatar
    blurred under a veil, or the palette's plain canvas), how much that avatar is
    blurred, and the font of the headings and of the other texts; the default is the
    look the owner chose."""

    palette: ProfilePalette = field(default_factory=ProfilePalette)
    accent: Optional[RGB] = None
    background: Literal["blurred_avatar", "plain"] = "blurred_avatar"
    blur: float = 24.0
    heading_face: str = Style.FONT
    body_face: str = Style.FONT


@dataclass(frozen=True)
class ProfileRole:
    """A role a profile shows: its name and its colour, 0 for none."""

    name: str
    colour: int


@dataclass(frozen=True)
class ProfileTile:
    """One tile of a profile: what it counts, its amount, the words under it, and
    whether it is lit, its amount above zero."""

    kind: TileKind
    value: str
    label: str
    lit: bool


@dataclass(frozen=True)
class ProfileCard:
    """A member's profile as the picture draws it, every text already in the reader's
    language: the server's name and icon, the member's name, avatar and colour, their
    level, the XP they have in it (`progress`) and the way to the next one (`goal`),
    their place (`rank`, empty to leave it out, the words after it and `place` for
    its medal), their top roles, what they wrote, the tag while they are new (empty
    otherwise), the six lines of activity (None to leave them out) and the theme."""

    name: str
    avatar: Optional[Image.Image]
    server_name: str
    server_icon: Optional[Image.Image]
    level: str
    progress: str
    xp_in_level: int
    xp_for_next: int
    accent: int
    goal: str = ""
    rank: str = ""
    rank_words: str = ""
    place: int = 0
    roles: Tuple[ProfileRole, ...] = ()
    about: str = ""
    badge: str = ""
    tiles: Optional[Tuple[ProfileTile, ...]] = None
    theme: ProfileTheme = field(default_factory=ProfileTheme)


@dataclass(frozen=True)
class _Layout:
    floor: int
    name: painting.Lines
    name_top: float
    tags: Tuple[Tuple[str, str, RGB, float], ...]
    tags_top: float
    about: Tuple[str, ...]
    about_top: float
    panel_top: float
    sheet_top: float
    server_top: float
    height: int


async def paint_profile(card: ProfileCard) -> bytes:
    """The PNG of `card`, painted on a thread so the event loop keeps running, and
    counted with how long it took."""
    return await painting.painted("profile", lambda: _paint(card))


def _paint(card: ProfileCard) -> bytes:
    layout = _layout(card)
    accent = card.theme.accent or painting.visible(painting.rgb(card.accent))
    canvas = _background(card, (constants.LEVELS_PROFILE_WIDTH, layout.height))
    _avatar(canvas, card, accent, layout)
    painting.draw_lines(
        canvas, (300, layout.name_top), layout.name, card.theme.palette.text, "c", 1.1
    )
    _tags(canvas, card, accent, layout)
    _about(canvas, card, layout)
    _progress(canvas, card, accent, layout)
    if card.tiles is not None:
        _sheet(canvas, card, card.tiles, layout)
    _server_foot(canvas, card, layout)
    return painting.png(canvas)


def _layout(card: ProfileCard) -> _Layout:
    theme = card.theme
    floor = painting.smallest_text(constants.LEVELS_PROFILE_WIDTH)
    label = painting.font(floor, theme.body_face)
    top: float = 40 + 150 + 22
    name = painting.fit_lines(card.name, 520, 44, 34, theme.heading_face, 38)
    name_top = top
    top += painting.lines_height(name, 1.1) + 24

    tags = _measured_tags(card, label)
    tags_top = top
    if tags:
        top += max(painting.cap_height(label), round(floor * 1.45) * 0.8) + 22

    about: Tuple[str, ...] = ()
    if card.about:
        _font, about = painting.wrap_text(
            card.about,
            520,
            floor,
            constants.LEVELS_PROFILE_ABOUT_LINES,
            theme.body_face,
        )
    about_top = top
    if about:
        top += painting.cap_height(label) + (len(about) - 1) * round(floor * 1.38) + 28
    else:
        top += 8

    panel_top = top
    top += 20 + painting.cap_height(painting.font(30, theme.heading_face)) + 26 + 20
    sheet_top = top + 26
    if card.tiles is not None:
        top = sheet_top + len(card.tiles) * 48
    server_top = top + 22
    return _Layout(
        floor=floor,
        name=name,
        name_top=name_top,
        tags=tags,
        tags_top=tags_top,
        about=about,
        about_top=about_top,
        panel_top=panel_top,
        sheet_top=sheet_top,
        server_top=server_top,
        height=int(server_top + painting.cap_height(label) + 34),
    )


def _measured_tags(
    card: ProfileCard, label: ImageFont.FreeTypeFont
) -> Tuple[Tuple[str, str, RGB, float], ...]:
    palette, face = card.theme.palette, card.theme.body_face
    size = int(label.size)
    accent = card.theme.accent or painting.visible(painting.rgb(card.accent))
    wanted: list[Tuple[str, str, RGB]] = []
    if card.badge:
        wanted.append(("tag", card.badge, accent))
    for role in card.roles[: constants.LEVELS_PROFILE_ROLES]:
        dot = painting.rgb(role.colour) if role.colour else palette.unlit
        wanted.append(("role", role.name, dot))

    kept: list[Tuple[str, str, RGB, float]] = []
    total = 0.0
    for kind, word, colour in wanted:
        shown = painting.fit_text(word, 240, size, size, face)[1]
        if not shown:
            continue
        width = label.getlength(shown) + (24 if kind == "tag" else 18)
        if total + width + (22 if kept else 0) > 520:
            break
        total += width + (22 if kept else 0)
        kept.append((kind, shown, colour, width))
    return tuple(kept)


def _background(card: ProfileCard, size: Tuple[int, int]) -> Image.Image:
    palette = card.theme.palette
    if card.avatar is None or card.theme.background == "plain":
        canvas = Image.new("RGBA", size, (*palette.canvas, 255))
    else:
        canvas = painting.blurred_cover(card.avatar, size, card.theme.blur)
    width, height = size
    veil = Image.new("RGBA", size, palette.veil)
    ImageDraw.Draw(veil).rounded_rectangle(
        (14, 14, width - 14, height - 14), radius=30, fill=palette.panel
    )
    return Image.alpha_composite(canvas, veil)


def _avatar(
    canvas: Image.Image, card: ProfileCard, accent: RGB, layout: _Layout
) -> None:
    palette, face = card.theme.palette, card.theme.heading_face
    diameter, stroke, (x, y) = 136, 7, (300, 115)
    under = diameter + 2
    picture = (
        _default_avatar(under, accent, palette)
        if card.avatar is None
        else painting.round_picture(card.avatar, under)
    )
    canvas.alpha_composite(picture, dest=(x - under // 2, y - under // 2))
    outer = diameter + 2 * stroke
    painting.ring(canvas, (x, y), outer, stroke, accent)
    painting.ring_badge(
        canvas,
        (x, y),
        outer,
        (round(diameter * 0.4), stroke + diameter // 6),
        card.level,
        layout.floor,
        (accent, painting.ink_on(accent, palette.dark_ink, palette.text, 160)),
        face,
    )


def _default_avatar(
    diameter: int, accent: RGB, palette: ProfilePalette, smooth_edge: bool = False
) -> Image.Image:
    shade = tuple(
        int(channel * 0.45 + base * 0.55)
        for channel, base in zip(accent, palette.canvas)
    )

    def silhouette(draw: ImageDraw.ImageDraw, scale: int) -> None:
        side = diameter * scale
        draw.rectangle((0, 0, side, side), fill=shade)
        draw.ellipse(
            (side * 0.34, side * 0.2, side * 0.66, side * 0.52), fill=palette.lit
        )
        draw.ellipse(
            (side * 0.17, side * 0.58, side * 0.83, side * 1.2), fill=palette.lit
        )

    return painting.round_picture(
        painting.smooth((diameter, diameter), silhouette), diameter, smooth_edge
    )


def _tags(canvas: Image.Image, card: ProfileCard, accent: RGB, layout: _Layout) -> None:
    if not layout.tags:
        return
    palette = card.theme.palette
    label = painting.font(layout.floor, card.theme.body_face)
    capital = painting.cap_height(label)
    tag_height = round(layout.floor * 1.45)
    total = sum(width for *_rest, width in layout.tags) + 22 * (len(layout.tags) - 1)
    left = 300 - total / 2
    baseline = layout.tags_top + capital
    draw = ImageDraw.Draw(canvas)
    for kind, word, colour, width in layout.tags:
        if kind == "tag":
            upper = baseline - capital / 2 - tag_height / 2
            painting.rounded_box(
                canvas,
                (int(left), int(upper), int(left + width), int(upper + tag_height)),
                tag_height // 2,
                (*accent, 40),
            )
            draw.text((left + 12, baseline), word, font=label, fill=colour, anchor="ls")
        else:
            middle = baseline - capital / 2
            draw.ellipse((left, middle - 5, left + 10, middle + 5), fill=colour)
            draw.text(
                (left + 18, baseline), word, font=label, fill=palette.label, anchor="ls"
            )
        left += width + 22


def _about(canvas: Image.Image, card: ProfileCard, layout: _Layout) -> None:
    if not layout.about:
        return
    label = painting.font(layout.floor, card.theme.body_face)
    painting.centered_lines(
        canvas,
        layout.about,
        (300, round(layout.about_top + painting.cap_height(label))),
        round(layout.floor * 1.38),
        label,
        card.theme.palette.label,
    )


def _progress(
    canvas: Image.Image, card: ProfileCard, accent: RGB, layout: _Layout
) -> None:
    theme, palette = card.theme, card.theme.palette
    value = painting.font(30, theme.heading_face)
    label = painting.font(layout.floor, theme.body_face)
    top = layout.panel_top
    height = 20 + painting.cap_height(value) + 26 + 20
    painting.rounded_box(
        canvas, (28, int(top), 572, int(top + height)), 20, palette.faint
    )

    baseline = top + 20 + painting.cap_height(value)
    draw = ImageDraw.Draw(canvas)
    draw.text((40, baseline), card.progress, font=value, fill=palette.text, anchor="ls")
    goal_left = 40 + value.getlength(card.progress) + 8
    draw.text(
        (goal_left, baseline), card.goal, font=label, fill=palette.label, anchor="ls"
    )
    if card.rank:
        words = painting.drawable(card.rank_words, theme.body_face)
        draw.text((560, baseline), words, font=label, fill=palette.label, anchor="rs")
        rank_right = 560 - label.getlength(words) - 8
        draw.text(
            (rank_right, baseline),
            card.rank,
            font=value,
            fill=_medal(card),
            anchor="rs",
        )
    share = card.xp_in_level / card.xp_for_next if card.xp_for_next > 0 else 0.0
    painting.bar(
        canvas, (40, int(baseline + 14), 520, 12), share, accent, palette.track
    )


def _medal(card: ProfileCard) -> RGB:
    medals = card.theme.palette.medals
    if 1 <= card.place <= len(medals):
        return medals[card.place - 1]
    return card.theme.palette.text


def _sheet(
    canvas: Image.Image,
    card: ProfileCard,
    tiles: Tuple[ProfileTile, ...],
    layout: _Layout,
) -> None:
    theme, palette = card.theme, card.theme.palette
    label = painting.font(layout.floor, theme.body_face)
    value = painting.font(28, theme.heading_face)
    draw = ImageDraw.Draw(canvas)
    for index, shown in enumerate(tiles):
        top = layout.sheet_top + index * 48
        middle = top + 24
        ink = palette.label if shown.lit else palette.dim
        painting.icon(canvas, _icon_of(shown, ink, palette), 22, (40, int(middle - 11)))
        draw.text(
            (74, middle + painting.cap_height(label) / 2),
            shown.label,
            font=label,
            fill=palette.label,
            anchor="ls",
        )
        draw.text(
            (560, middle + painting.cap_height(value) / 2),
            shown.value,
            font=value,
            fill=palette.text if shown.lit else palette.dim,
            anchor="rs",
        )
        if index < len(tiles) - 1:
            painting.rounded_box(
                canvas, (40, int(top + 47), 560, int(top + 48)), 0, palette.rule
            )


def _server_foot(canvas: Image.Image, card: ProfileCard, layout: _Layout) -> None:
    theme, palette = card.theme, card.theme.palette
    icon = 26
    name_font, name = painting.fit_text(
        card.server_name, 520 - icon - 10, layout.floor, layout.floor, theme.body_face
    )
    width = icon + 10 + name_font.getlength(name)
    left = 300 - width / 2
    capital = painting.cap_height(name_font)
    disc = (
        painting.initials(
            card.server_name,
            icon,
            (palette.server_disc, palette.text),
            theme.heading_face,
        )
        if card.server_icon is None
        else painting.round_picture(card.server_icon, icon)
    )
    canvas.alpha_composite(
        disc, dest=(int(left), int(layout.server_top + capital / 2 - icon / 2))
    )
    ImageDraw.Draw(canvas).text(
        (left + icon + 10, layout.server_top + capital),
        name,
        font=name_font,
        fill=palette.context,
        anchor="ls",
    )


def _icon_of(shown: ProfileTile, ink: RGB, palette: ProfilePalette) -> Shapes:
    if shown.kind in ("chat_streak", "voice_streak"):
        return _flame(palette.flame if shown.lit else palette.cold_flame)
    drawings: dict[TileKind, Callable[[RGB], Shapes]] = {
        "messages": _bubble,
        "voice": _microphone,
        "in_server": _calendar,
        "on_discord": _hourglass,
    }
    return drawings[shown.kind](ink)


def _bubble(ink: RGB) -> Shapes:
    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.rounded_rectangle(
            (2 * scale, 3 * scale, 24 * scale, 19 * scale), radius=6 * scale, fill=ink
        )
        draw.polygon(
            [
                (7 * scale, 18 * scale),
                (7 * scale, 25 * scale),
                (14 * scale, 18 * scale),
            ],
            fill=ink,
        )

    return paint


def _microphone(ink: RGB) -> Shapes:
    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        stroke = 2 * scale
        draw.rounded_rectangle(
            (9 * scale, 1 * scale, 17 * scale, 15 * scale), radius=4 * scale, fill=ink
        )
        draw.arc(
            (5 * scale, 6 * scale, 21 * scale, 20 * scale),
            start=0,
            end=180,
            fill=ink,
            width=stroke,
        )
        draw.line(
            (13 * scale, 20 * scale, 13 * scale, 24 * scale), fill=ink, width=stroke
        )
        draw.line(
            (8 * scale, 24 * scale, 18 * scale, 24 * scale), fill=ink, width=stroke
        )

    return paint


def _flame(colours: Tuple[RGB, RGB]) -> Shapes:
    outer, inner = colours

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        side = 26 * scale
        draw.polygon(_flame_outline(side, 1.0), fill=outer)
        draw.polygon(_flame_outline(side, 0.5), fill=inner)

    return paint


def _flame_outline(side: int, size: float) -> list[Tuple[float, float]]:
    shape = [
        (0.5, 0.02),
        (0.62, 0.16),
        (0.74, 0.32),
        (0.82, 0.5),
        (0.84, 0.66),
        (0.79, 0.82),
        (0.68, 0.93),
        (0.5, 0.98),
        (0.32, 0.93),
        (0.21, 0.82),
        (0.16, 0.66),
        (0.2, 0.5),
        (0.3, 0.38),
        (0.36, 0.48),
        (0.42, 0.28),
    ]
    base = 0.98
    return [
        (side * (0.5 + (x - 0.5) * size), side * (base - (base - y) * size))
        for x, y in shape
    ]


def _calendar(ink: RGB) -> Shapes:
    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        stroke = 2 * scale
        draw.rounded_rectangle(
            (3 * scale, 5 * scale, 23 * scale, 24 * scale),
            radius=3 * scale,
            outline=ink,
            width=stroke,
        )
        draw.rectangle((3 * scale, 5 * scale, 23 * scale, 11 * scale), fill=ink)
        draw.line((8 * scale, 2 * scale, 8 * scale, 7 * scale), fill=ink, width=stroke)
        draw.line(
            (18 * scale, 2 * scale, 18 * scale, 7 * scale), fill=ink, width=stroke
        )
        for middle in (8, 13, 18):
            draw.rectangle(
                (
                    (middle - 1.5) * scale,
                    15 * scale,
                    (middle + 1.5) * scale,
                    18 * scale,
                ),
                fill=ink,
            )

    return paint


def _hourglass(ink: RGB) -> Shapes:
    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        stroke = 2 * scale
        draw.line((5 * scale, 3 * scale, 21 * scale, 3 * scale), fill=ink, width=stroke)
        draw.line(
            (5 * scale, 23 * scale, 21 * scale, 23 * scale), fill=ink, width=stroke
        )
        draw.polygon(
            [(7 * scale, 4 * scale), (19 * scale, 4 * scale), (13 * scale, 13 * scale)],
            fill=ink,
        )
        draw.polygon(
            [
                (13 * scale, 13 * scale),
                (7 * scale, 22 * scale),
                (19 * scale, 22 * scale),
            ],
            outline=ink,
            width=stroke,
        )

    return paint


@dataclass(frozen=True)
class Portrait:
    """A member as a picture draws them: the name they go by, their avatar (None for
    none) and their colour, 0 for none."""

    name: str
    avatar: Optional[Image.Image]
    accent: int


@dataclass(frozen=True)
class LevelUpCard:
    """A level up as its picture draws it, every text already in the reader's
    language: the member, the level they reached, the server's name and icon, the
    colour of the ring around them, and the theme."""

    member: Portrait
    level: str
    server_name: str
    server_icon: Optional[Image.Image]
    ring: int = int(design.colour("secondary"), 16)
    theme: ProfileTheme = field(default_factory=ProfileTheme)


@dataclass(frozen=True)
class Celebrated:
    """A member a digest or a podium shows, with the words under their name (their
    level, or the XP they gained in a period) and a quieter note under those (their
    level beside the XP of a period), empty for none."""

    member: Portrait
    figure: str
    note: str = ""


@dataclass(frozen=True)
class DigestCard:
    """A day's digest as its picture draws it, every text already in the reader's
    language: the server's name and icon, the day, the words that join them on the
    strip at the foot, the members the photo shows with their level, the highest
    first, the words of the members it has no room for (`+47`, empty when everyone
    shows), and the theme."""

    server_name: str
    server_icon: Optional[Image.Image]
    day: str
    joiner: str
    members: Tuple[Celebrated, ...]
    more: str = ""
    theme: ProfileTheme = field(default_factory=ProfileTheme)


@dataclass(frozen=True)
class PodiumCard:
    """A ranking's first three as its picture draws them, every text already in the
    reader's language: the server's name and icon, the period in words and in a
    shorter way for when those don't fit, the first places in order (an open place
    for each one missing, with its word), and the theme."""

    server_name: str
    server_icon: Optional[Image.Image]
    period: str
    places: Tuple[Celebrated, ...]
    open_place: str
    period_short: str = ""
    theme: ProfileTheme = field(default_factory=ProfileTheme)


async def paint_level_up(card: LevelUpCard) -> bytes:
    """The PNG of a level up, painted on a thread so the event loop keeps running, and
    counted with how long it took."""
    return await painting.painted("levelup", lambda: _paint_level_up(card))


async def paint_digest(card: DigestCard) -> bytes:
    """The PNG of a day's digest, painted on a thread so the event loop keeps running,
    and counted with how long it took."""
    return await painting.painted("digest", lambda: _paint_digest(card))


async def paint_podium(card: PodiumCard) -> bytes:
    """The PNG of a ranking's podium, painted on a thread so the event loop keeps
    running, and counted with how long it took."""
    return await painting.painted("podium", lambda: _paint_podium(card))


def _accent_of(member: Portrait, theme: ProfileTheme) -> RGB:
    return theme.accent or painting.visible(painting.rgb(member.accent))


def _face(
    member: Portrait,
    diameter: int,
    accent: RGB,
    theme: ProfileTheme,
    smooth_edge: bool = False,
) -> Image.Image:
    if member.avatar is None:
        return _default_avatar(diameter, accent, theme.palette, smooth_edge)
    return painting.round_picture(member.avatar, diameter, smooth_edge)


def _portrait(
    canvas: Image.Image,
    member: Portrait,
    center: Tuple[float, float],
    diameter: int,
    theme: ProfileTheme,
    ring: Tuple[RGB, int],
) -> None:
    accent = _accent_of(member, theme)
    colour, width = ring
    x, y = center
    under = diameter + (2 if width else 0)
    picture = _face(member, under, accent, theme)
    canvas.alpha_composite(picture, dest=(int(x - under / 2), int(y - under / 2)))
    if width:
        painting.ring(canvas, (int(x), int(y)), diameter + 2 * width, width, colour)


def _server_disc(
    name: str, icon: Optional[Image.Image], diameter: int, theme: ProfileTheme
) -> Image.Image:
    if icon is not None:
        return painting.round_picture(icon, diameter)
    palette = theme.palette
    return painting.initials(
        name, diameter, (palette.server_disc, palette.text), theme.heading_face
    )


def _server_line(
    canvas: Image.Image,
    center_x: float,
    top: float,
    server: Tuple[str, Optional[Image.Image]],
    theme: ProfileTheme,
) -> None:
    name, icon = server
    side, gap = constants.LEVELS_PICTURE_SERVER_ICON, 12
    left, _top, _right, _bottom = _server_box(name, center_x, top, theme)
    name_font, shown = _server_name(name, theme)
    canvas.alpha_composite(
        _server_disc(name, icon, side, theme), dest=(int(left), int(top))
    )
    ImageDraw.Draw(canvas).text(
        (left + side + gap, top + side / 2 + painting.cap_height(name_font) / 2),
        shown,
        font=name_font,
        fill=theme.palette.muted,
        anchor="ls",
    )


def _server_name(name: str, theme: ProfileTheme) -> Tuple[ImageFont.FreeTypeFont, str]:
    floor = painting.smallest_text(constants.LEVELS_PICTURE_WIDTH)
    room = constants.LEVELS_PICTURE_WIDTH - 56 - constants.LEVELS_PICTURE_SERVER_ICON
    return painting.fit_text(name, room - 12, floor, floor, theme.body_face)


def _server_box(name: str, center_x: float, top: float, theme: ProfileTheme) -> Box:
    side = constants.LEVELS_PICTURE_SERVER_ICON
    name_font, shown = _server_name(name, theme)
    width = side + 12 + name_font.getlength(shown)
    return (center_x - width / 2, top, center_x + width / 2, top + side)


def _paint_level_up(card: LevelUpCard) -> bytes:
    theme, palette = card.theme, card.theme.palette
    width = constants.LEVELS_PICTURE_WIDTH
    floor = painting.smallest_text(width)
    accent = _accent_of(card.member, theme)
    ring = painting.visible(painting.rgb(card.ring))
    outer, stroke = 280, 14
    diameter = outer - 2 * stroke
    center_x = width / 2
    ring_top = 22 + constants.LEVELS_PICTURE_SERVER_ICON + 22
    center_y = ring_top + outer / 2
    name_font, name = painting.fit_text(
        card.member.name, width - 120, 40, floor, theme.heading_face
    )
    level_size = floor + 2
    _body, hang = painting.pendant_size(level_size, stroke, theme.heading_face)
    name_base = center_y + outer / 2 + 22 + hang + painting.cap_height(name_font)
    height = int(name_base + 32)

    canvas = painting.backdrop(
        card.member.avatar,
        (width, height),
        accent,
        (150, 235),
        14,
        palette.veil[:3],
    )
    name_width = name_font.getlength(name)
    keep_out: list[Box] = [
        _server_box(card.server_name, center_x, 22, theme),
        (center_x - outer / 2, ring_top, center_x + outer / 2, ring_top + outer + hang),
        (
            center_x - name_width / 2,
            name_base - painting.cap_height(name_font),
            center_x + name_width / 2,
            name_base + 8,
        ),
    ]
    seed = sum(map(ord, card.level)) * 7 + len(card.member.name)
    painting.confetti(canvas, keep_out, 64, seed, (*palette.confetti, accent, accent))

    _server_line(canvas, center_x, 22, (card.server_name, card.server_icon), theme)
    painting.halo(canvas, (center_x, center_y), outer, (*ring, 110), 14, stroke + 8)
    center = (center_x, center_y)
    _portrait(canvas, card.member, center, diameter, theme, (ring, stroke))
    painting.pendant(
        canvas,
        center,
        (outer, stroke),
        card.level,
        level_size,
        (ring, painting.ink_on(ring, palette.dark_ink, palette.text, 160)),
        theme.heading_face,
    )
    ImageDraw.Draw(canvas).text(
        (center_x, name_base), name, font=name_font, fill=palette.text, anchor="ms"
    )
    return painting.png(canvas)


def _paint_digest(card: DigestCard) -> bytes:
    theme, palette = card.theme, card.theme.palette
    width = constants.LEVELS_PICTURE_WIDTH
    floor = painting.smallest_text(width)
    cells = len(card.members) + (1 if card.more else 0)
    diameter = _photo_diameter(cells)
    pill_size, pill_height, pill_room = (
        (floor + 6, 52, 5) if diameter >= 150 else (floor, 40, 4)
    )
    ring = max(4, round(diameter * 0.04))
    outer = diameter + 2 * ring
    step = outer + 40 if cells <= 5 else round(outer * 0.83)
    pill_drop = outer / 2 - ring / 2
    under = pill_drop + pill_height / 2 + pill_room
    row_pitch = outer / 2 + under + 24
    rows = _photo_rows(cells, 7)
    sky = 72
    body = painting.font(floor, theme.body_face)
    room = width - 64 - constants.LEVELS_PICTURE_SERVER_ICON - 12
    footer = _photo_footer(card, body, room)
    line_pitch = round(floor * 1.3)
    footer_height = 22 + painting.cap_height(body) + (len(footer) - 1) * line_pitch
    photo_height = int(sky + outer / 2 + (len(rows) - 1) * row_pitch + under + 36)
    height = photo_height + footer_height + 24

    canvas = painting.gradient((width, height), *palette.photo_sky)
    places = [
        (width / 2 - (count - 1) * step / 2 + index * step, top)
        for row, count in enumerate(rows)
        for top in (sky + outer / 2 + row * row_pitch,)
        for index in range(count)
    ]
    painting.confetti(
        canvas,
        [(0, sky - 6, width, height)],
        16 if cells > 2 else 12,
        cells * 3 + 1,
        _confetti_of(card),
        margin=4,
        alpha=235,
    )

    for index in range(cells - 1, -1, -1):
        if index < len(card.members):
            face = card.members[index].member
            _ringed_face(canvas, face, places[index], diameter, theme)
            continue
        _rest_disc(canvas, card, places[index], outer)
    for index, shown in enumerate(card.members):
        accent = _accent_of(shown.member, theme)
        center_x, center_y = places[index]
        painting.badge(
            canvas,
            (center_x, center_y + pill_drop),
            shown.figure,
            pill_size,
            (accent, painting.ink_on(accent, palette.dark_ink, palette.text, 160)),
            height=pill_height,
            pad=12,
            border=0,
            border_colour=(*accent, 255),
            face=theme.heading_face,
        )

    _photo_strip(canvas, card, footer, photo_height)
    return painting.png(canvas)


def _photo_diameter(cells: int) -> int:
    if cells == 1:
        return 184
    if cells <= 3:
        return 152
    if cells <= 5:
        return 120
    return 112 if cells <= 7 else 100


def _photo_rows(cells: int, widest: int) -> list[int]:
    if cells <= widest:
        return [cells]
    rows = -(-cells // widest)
    base, extra = divmod(cells, rows)
    return [base + 1 if index < extra else base for index in range(rows)]


def _confetti_of(card: DigestCard) -> Tuple[RGB, ...]:
    colours: list[RGB] = []
    for shown in card.members:
        accent = _accent_of(shown.member, card.theme)
        if accent not in colours:
            colours.append(accent)
    return tuple(colours[:6]) or (painting.rgb(int(design.colour("brand"), 16)),)


def _ringed_face(
    canvas: Image.Image,
    member: Portrait,
    center: Tuple[float, float],
    diameter: int,
    theme: ProfileTheme,
) -> None:
    accent = _accent_of(member, theme)
    outer = diameter + 2 * max(4, round(diameter * 0.04))
    x, y = center
    painting.rounded_box(
        canvas,
        (
            round(x - outer / 2),
            round(y - outer / 2),
            round(x + outer / 2),
            round(y + outer / 2),
        ),
        outer // 2,
        accent,
    )
    picture = _face(member, diameter, accent, theme, smooth_edge=True)
    painting.paste(canvas, picture, (round(x - diameter / 2), round(y - diameter / 2)))


def _rest_disc(
    canvas: Image.Image, card: DigestCard, center: Tuple[float, float], outer: int
) -> None:
    theme, palette = card.theme, card.theme.palette
    x, y = center
    painting.rounded_box(
        canvas,
        (
            round(x - outer / 2),
            round(y - outer / 2),
            round(x + outer / 2),
            round(y + outer / 2),
        ),
        outer // 2,
        palette.rest_disc,
    )
    painting.ring(canvas, (round(x), round(y)), outer, 2, palette.hairline)
    floor = painting.smallest_text(constants.LEVELS_PICTURE_WIDTH)
    face, more = painting.fit_text(
        card.more, outer - 12, floor + 6, floor, theme.heading_face
    )
    rise = face.getbbox(more or "0", anchor="ls")[1]
    ImageDraw.Draw(canvas).text(
        (x, y - rise / 2), more, font=face, fill=palette.text, anchor="ms"
    )


def _photo_footer(
    card: DigestCard, face: ImageFont.FreeTypeFont, room: float
) -> Tuple[str, ...]:
    words = card.theme.body_face
    name = painting.drawable(card.server_name, words)
    day = painting.drawable(card.day, words)
    whole = f"{name}{card.joiner}{day}"
    if face.getlength(whole) <= room:
        return (whole,)
    _font, wrapped = painting.wrap_text(name, room, int(face.size), 2, words)
    tail = f"{wrapped[-1]}{card.joiner}{day}"
    if face.getlength(tail) <= room:
        return (*wrapped[:-1], tail)
    return (*wrapped, day)


def _photo_strip(
    canvas: Image.Image, card: DigestCard, lines: Tuple[str, ...], top: int
) -> None:
    theme, palette = card.theme, card.theme.palette
    width, height = canvas.size
    painting.rounded_box(canvas, (0, top, width, height), 0, palette.photo_strip)
    painting.rounded_box(canvas, (0, top, width, top + 2), 0, palette.hairline)

    floor = painting.smallest_text(width)
    face = painting.font(floor, theme.body_face)
    capital = painting.cap_height(face)
    icon = constants.LEVELS_PICTURE_SERVER_ICON
    block = max(face.getlength(line) for line in lines)
    left = width / 2 - (icon + 12 + block) / 2
    first = top + 22
    disc = _server_disc(card.server_name, card.server_icon, icon, theme)
    painting.paste(canvas, disc, (int(left), int(first + capital / 2 - icon / 2)))
    draw = ImageDraw.Draw(canvas)
    for index, line in enumerate(lines):
        draw.text(
            (left + icon + 12, first + capital + index * round(floor * 1.3)),
            line,
            font=face,
            fill=palette.quiet,
            anchor="ls",
        )


def _paint_podium(card: PodiumCard) -> bytes:
    theme, palette = card.theme, card.theme.palette
    width = constants.LEVELS_PICTURE_WIDTH
    floor = painting.smallest_text(width)
    column = 214
    centers = {2: width / 2 - 226, 1: width / 2, 3: width / 2 + 226}
    sizes = {1: 172, 2: 124, 3: 124}
    drops = {1: 0, 2: 64, 3: 64}
    bases = {1: 64, 2: 40, 3: 24}
    names = {
        place: painting.fit_lines(
            shown.member.name, column - 10, 32, floor, theme.heading_face, floor
        )
        for place, shown in enumerate(card.places[:3], start=1)
    }
    name_height = max(
        (painting.lines_height(lines) for lines in names.values()), default=0
    )
    heading = painting.font(floor, theme.heading_face)
    chip = round(floor * 1.5) + 2 * round(floor * 0.28)
    period_base = 22 + chip + 14 + painting.cap_height(heading)
    stage_top = period_base + 30 + 52
    notes = any(shown.note for shown in card.places)
    note_height = 12 + painting.cap_height(heading) if notes else 0
    height = int(
        stage_top + sizes[1] + 30 + name_height + 16 + 46 + note_height + bases[1] + 6
    )

    winner = card.places[0].member if card.places else None
    fallback = (
        _accent_of(winner, theme)
        if winner is not None
        else painting.rgb(int(design.colour("brand"), 16))
    )
    canvas = painting.backdrop(
        winner.avatar if winner is not None else None,
        (width, height),
        fallback,
        (140, 235),
        18,
        palette.veil[:3],
    )
    painting.vignette(canvas, 150, palette.veil[:3])
    icon_top = 22 + (chip - constants.LEVELS_PICTURE_SERVER_ICON) / 2
    _server_line(
        canvas, width / 2, icon_top, (card.server_name, card.server_icon), theme
    )
    _period(canvas, card, (width / 2, period_base))

    for place in (2, 1, 3):
        _stand(canvas, card, place, (centers[place], height), (column, bases[place]))
        top = stage_top + drops[place]
        diameter = sizes[place]
        center = (centers[place], top + diameter / 2)
        if place > len(card.places):
            _open_place(canvas, card, center, diameter)
            continue
        shown = card.places[place - 1]
        medal = palette.medals[place - 1]
        if place == 1:
            painting.halo(canvas, center, 240, (*medal, 90), 30)
            painting.icon(
                canvas,
                _crown(medal, palette.jewel),
                56,
                (int(center[0] - 28), int(top - 60)),
            )
        ring = 7 if place == 1 else 5
        _portrait(canvas, shown.member, center, diameter + 6, theme, (medal, ring))
        painting.badge(
            canvas,
            (center[0], top + diameter - 4),
            str(place),
            floor + 2,
            (medal, palette.dark_ink),
            height=50 if place == 1 else 44,
            pad=0,
            border=5,
            border_colour=(*palette.panel[:3], 255),
            face=theme.heading_face,
        )
        name_top = top + diameter + 34
        painting.draw_lines(
            canvas, (center[0], name_top), names[place], palette.text, "c"
        )
        _level_pill(
            canvas,
            shown,
            (center[0], name_top + painting.lines_height(names[place]) + 16),
            theme,
        )
    return painting.png(canvas)


def _period(
    canvas: Image.Image, card: PodiumCard, baseline: Tuple[float, float]
) -> None:
    theme = card.theme
    floor = painting.smallest_text(constants.LEVELS_PICTURE_WIDTH)
    room = constants.LEVELS_PICTURE_WIDTH - 56
    face = painting.font(floor, theme.heading_face)
    gold = theme.palette.medals[0]
    for words in (card.period, card.period_short):
        label = painting.drawable(words, theme.heading_face).upper()
        for spacing in (4, 3, 2, 1, 0):
            if label and painting.spaced_width(label, face, spacing) <= room:
                painting.spaced_text(canvas, baseline, label, face, gold, spacing)
                return
    shortest = (card.period_short or card.period).upper()
    cut_font, cut = painting.fit_text(shortest, room, floor, floor, theme.heading_face)
    painting.spaced_text(canvas, baseline, cut, cut_font, gold, 0)


def _stand(
    canvas: Image.Image,
    card: PodiumCard,
    place: int,
    bottom: Tuple[float, float],
    size: Tuple[int, int],
) -> None:
    medal = card.theme.palette.medals[place - 1]
    center_x, height = bottom
    width, tall = size

    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.rounded_rectangle(
            (0, 0, width * scale - 1, (tall + 20) * scale),
            radius=12 * scale,
            fill=(*medal, 70),
        )
        draw.rounded_rectangle(
            (0, 0, width * scale - 1, 6 * scale), radius=3 * scale, fill=(*medal, 255)
        )

    canvas.alpha_composite(
        painting.smooth((width, tall), paint),
        dest=(int(center_x - width / 2), int(height - tall)),
    )


def _open_place(
    canvas: Image.Image,
    card: PodiumCard,
    center: Tuple[float, float],
    diameter: int,
) -> None:
    palette, theme = card.theme.palette, card.theme
    x, y = center
    painting.rounded_box(
        canvas,
        (
            int(x - diameter / 2),
            int(y - diameter / 2),
            int(x + diameter / 2),
            int(y + diameter / 2),
        ),
        diameter // 2,
        palette.tile,
    )
    floor = painting.smallest_text(constants.LEVELS_PICTURE_WIDTH)
    face, word = painting.fit_text(
        card.open_place, diameter - 12, floor, floor, theme.body_face
    )
    ImageDraw.Draw(canvas).text(
        (x, y + painting.cap_height(face) / 2),
        word,
        font=face,
        fill=palette.muted,
        anchor="ms",
    )


def _level_pill(
    canvas: Image.Image,
    shown: Celebrated,
    corner: Tuple[float, float],
    theme: ProfileTheme,
) -> None:
    floor = painting.smallest_text(constants.LEVELS_PICTURE_WIDTH)
    center_x, top = corner
    accent = _accent_of(shown.member, theme)
    largest = floor + 4 if shown.note else floor
    face, text = painting.fit_text(shown.figure, 178, largest, floor, theme.body_face)
    width = face.getlength(text) + 28
    painting.rounded_box(
        canvas,
        (int(center_x - width / 2), int(top), int(center_x + width / 2), int(top + 44)),
        22,
        (*accent, 80),
    )
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (center_x, top + 22 + painting.cap_height(face) / 2),
        text,
        font=face,
        fill=painting.visible(accent, 160),
        anchor="ms",
    )
    if not shown.note:
        return

    note_font, note = painting.fit_text(shown.note, 206, floor, floor, theme.body_face)
    draw.text(
        (center_x, top + 44 + 12 + painting.cap_height(note_font)),
        note,
        font=note_font,
        fill=theme.palette.muted,
        anchor="ms",
    )


def _crown(gold: RGB, jewel: RGB) -> Shapes:
    def paint(draw: ImageDraw.ImageDraw, scale: int) -> None:
        draw.polygon(
            [
                (2 * scale, 20 * scale),
                (3 * scale, 7 * scale),
                (8.5 * scale, 13 * scale),
                (13 * scale, 4 * scale),
                (17.5 * scale, 13 * scale),
                (23 * scale, 7 * scale),
                (24 * scale, 20 * scale),
            ],
            fill=gold,
        )
        draw.rounded_rectangle(
            (2 * scale, 19 * scale, 24 * scale, 24 * scale), radius=scale, fill=gold
        )
        for x, y in ((3, 6), (13, 3), (23, 6)):
            draw.ellipse(
                ((x - 2) * scale, (y - 2) * scale, (x + 2) * scale, (y + 2) * scale),
                fill=gold,
            )
        draw.ellipse((11 * scale, 14.5 * scale, 15 * scale, 18.5 * scale), fill=jewel)

    return paint
