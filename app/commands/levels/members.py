"""What a member reads of XP and levels in a server: /profile, a member's card with
the picture of their standing, the XP Keiko still holds added, the reader's own only
to them and with the button that edits it, any member's for the whole channel;
/ranking, the server's members by XP of all time, of the week or of the month, a
card a page at a time with the podium of the first three on its first page, the
reader's own place and the period to pick under it; both closing with since when
Keiko counts, each member answered once every few seconds at most; and the daily
digest of who leveled up, a card with their picture and mentions and the buttons to
the ranking and to everyone."""

import asyncio
import math
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any

import discord
from discord import app_commands

from app import bot, logger
from app.bot import DiscordBot
from app.commands.levels.profile import (
    Celebrated,
    DigestCard,
    PodiumCard,
    Portrait,
    ProfileCard,
    ProfileRole,
    ProfileTile,
    paint_digest,
    paint_podium,
    paint_profile,
)
from app.commands.levels.service import (
    LevelUp,
    arm_digest,
    aware,
    command_facts,
    counting_since,
    gathered,
    gathered_of,
    level_of,
    local_day,
    member_or_none,
    picture,
    portrait_of,
    post_level_up,
    settings_of,
    xp_for_level,
    xp_to_next,
)
from app.constants import Commands as constants
from app.constants import DiscordLimits
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, cache, trace
from app.core.calendar import month_key, span_label
from app.core.cooldowns import Cooldowns
from app.core.dates import (
    duration_label,
    elapsed_label,
    format_mm_dd_label,
    full_date_label,
    utc_now,
)
from app.core.design import colour
from app.core.servers import interaction_language, server_language, server_zone
from app.core.trace import settle
from app.core.utils import fill, ml, number_label
from app.data import data
from app.data.guild.levels import (
    Period,
    ProfileChoices,
    period_on,
    profile_choices,
    scored,
)
from app.data.keiko.schedules import schedule_subject
from app.decorators import keiko_command
from app.forms import card_default
from app.translator import locale_str
from app.types.cogs import Cog
from app.ui.buttons import button_look, button_style
from app.ui.embed import (
    CardMessage,
    response_card,
    response_embed,
    response_error_embed,
)
from app.ui.pagination import CardPage, CardPages, Pages, paged_footer
from app.ui.records import RecordsBrowser

_asked: Cooldowns[tuple[str, str]] = Cooldowns(
    view_constants.ACTION_COOLDOWN_SECONDS, constants.LEVELS_COOLDOWNS_CEILING
)


@dataclass(frozen=True)
class Standing:
    """A member's standing in a server with what Keiko still holds of it: their XP,
    the level it reaches and the way to the next one, their messages and time in
    calls, each streak, their place in the ranking, 0 until their first write, and
    what they chose for their profile."""

    xp: int
    level: int
    xp_in_level: int
    xp_for_next: int
    messages: int
    voice_seconds: int
    chat_streak: int
    voice_streak: int
    rank: int
    profile: ProfileChoices


async def standing_of(guild_id: str, user_id: str) -> Standing:
    """A member's standing in a server, fresh: what Keiko still holds for them is
    added to what is written, every number at zero while Keiko counted nothing of
    them."""
    member = (guild_id, user_id)
    today = await local_day(guild_id, utc_now())
    held = gathered().pending(member)
    gain = gathered_of(member, held, today).gain if held else None
    document = await data().guild_levels.find_level(guild_id, user_id, today, gain)
    rank = await data().guild_levels.rank_of(guild_id, user_id) if document else None

    stored = document or {}
    xp = int(stored.get("xp") or 0)
    level = level_of(xp)
    return Standing(
        xp=xp,
        level=level,
        xp_in_level=xp - xp_for_level(level),
        xp_for_next=xp_to_next(level),
        messages=int(stored.get("messages") or 0),
        voice_seconds=int(stored.get("voice_seconds") or 0),
        chat_streak=_streak(stored, "chat"),
        voice_streak=_streak(stored, "voice"),
        rank=rank or 0,
        profile=profile_choices(document),
    )


def _streak(document: Mapping[str, Any], activity: str) -> int:
    days = document.get(activity)
    return int(days.get("streak") or 0) if isinstance(days, Mapping) else 0


def is_new_member(member: Any) -> bool:
    """Whether `member` joined the server fewer than `LEVELS_NEW_MEMBER_DAYS` days
    ago."""
    joined: datetime | None = getattr(member, "joined_at", None)
    if joined is None:
        return False
    return utc_now() - joined < timedelta(days=constants.LEVELS_NEW_MEMBER_DAYS)


async def show_profile(interaction: discord.Interaction, member: Any = None) -> None:
    """Answer with a profile card: the reader's own, only to them and with the button
    that edits it, when no member is given, and any member's, the reader's included,
    for the whole channel when one is, at zero for a member Keiko never counted; or
    say privately why there is none: XP is off in the server, the member is a bot, or
    the reader asked again too soon."""
    guild_id = str(interaction.guild_id)
    locale = str(interaction.locale)
    config = await cache.remembered_cog_data(guild_id, "levels")
    if not config:
        error = response_error_embed("levels.ui.errors.disabled", locale)
        await _refuse(interaction, error, "xp is off")
        return

    whose = member or interaction.user
    if whose.bot:
        error = response_error_embed("levels.ui.errors.bot_profile", locale)
        await _refuse(interaction, error, "a bot")
        return

    if not await _in_turn(interaction, guild_id, locale):
        return

    own = member is None
    await interaction.response.defer(thinking=True, ephemeral=own)
    view, file = await profile_answer(whose, interaction.guild, config, locale, own=own)
    settle("shown")
    await interaction.followup.send(
        view=view,
        file=file,
        ephemeral=own,
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def profile_answer(
    member: Any, guild: Any, config: Mapping[str, Any], locale: str, *, own: bool
) -> tuple[CardMessage, discord.File]:
    """The profile card of `member` in `locale` with its picture and the file the
    picture is sent in, since when Keiko counts the server's XP under it, and, on
    the reader's `own` profile, a note on how to show it to everyone and the Edit
    profile button."""
    guild_id = str(guild.id)
    standing = await standing_of(guild_id, str(member.id))
    picture = await _painted(member, guild, standing, locale)
    file = discord.File(BytesIO(picture), filename=constants.LEVELS_PROFILE_FILENAME)
    card = response_card(
        "levels.ui.responses.profile",
        locale,
        facts=command_facts(
            member_name=discord.utils.escape_markdown(member.display_name),
            own_profile=own,
            user=member.mention,
            profile_command=_profile_command(locale),
            counting_since=await counting_since(guild_id, config, locale),
        ),
        attachment=file,
        component="profile_card",
    )
    if not own:
        return CardMessage(card), file

    label = ml("levels.ui.buttons.edit_profile.label", locale)
    return CardMessage(card, discord.ui.ActionRow(ProfileEditButton(label))), file


def _profile_command(locale: str) -> str:
    return "/" + ml("levels.command.slash.commands.profile.name", locale)


async def _painted(member: Any, guild: Any, standing: Standing, locale: str) -> bytes:
    guild_id = str(guild.id)
    chosen = standing.profile
    avatar, icon = await asyncio.gather(
        picture(member.display_avatar, constants.LEVELS_PROFILE_AVATAR_SIZE),
        picture(guild.icon, constants.LEVELS_PROFILE_ICON_SIZE),
    )
    rank = ""
    if standing.rank and chosen.show_rank:
        position = number_label(standing.rank, locale)
        rank = fill(ml("levels.ui.texts.profile.rank", locale), position=position)
    card = ProfileCard(
        name=member.display_name,
        avatar=avatar,
        server_name=guild.name,
        server_icon=icon,
        level=number_label(standing.level, locale),
        progress=fill(
            ml("levels.ui.texts.profile.progress", locale),
            xp_in_level=number_label(standing.xp_in_level, locale),
        ),
        xp_in_level=standing.xp_in_level,
        xp_for_next=standing.xp_for_next,
        accent=member.colour.value or int(colour("brand"), 16),
        goal=fill(
            ml("levels.ui.texts.profile.goal", locale),
            xp_for_next=number_label(standing.xp_for_next, locale),
        ),
        rank=rank,
        rank_words=ml("levels.ui.texts.profile.rank_words", locale) if rank else "",
        place=standing.rank,
        roles=_top_roles(member),
        about=chosen.about,
        badge=ml("levels.ui.texts.profile.new_member", locale)
        if is_new_member(member)
        else "",
        tiles=await _tiles(member, guild_id, standing, locale)
        if chosen.show_info
        else None,
    )
    return await paint_profile(card)


def _top_roles(member: Any) -> tuple[ProfileRole, ...]:
    roles = sorted(
        (role for role in member.roles if not role.is_default() and not role.managed),
        key=lambda role: role.position,
        reverse=True,
    )
    return tuple(
        ProfileRole(role.name, role.colour.value)
        for role in roles[: constants.LEVELS_PROFILE_ROLES]
    )


async def _tiles(
    member: Any, guild_id: str, standing: Standing, locale: str
) -> tuple[ProfileTile, ...]:
    def text(name: str) -> str:
        return ml(f"levels.ui.texts.profile.{name}", locale)

    def days(amount: int) -> str:
        return span_label(amount, "days", lambda key: ml(key, locale))

    today = await local_day(guild_id, utc_now())
    joined = member.joined_at or utc_now()
    return (
        ProfileTile(
            "messages",
            number_label(standing.messages, locale),
            _counted("profile_messages", standing.messages, locale),
            standing.messages > 0,
        ),
        ProfileTile(
            "voice",
            duration_label(standing.voice_seconds, locale),
            text("voice"),
            standing.voice_seconds > 0,
        ),
        ProfileTile(
            "chat_streak",
            days(standing.chat_streak),
            _counted("profile_chat_streak", standing.chat_streak, locale),
            standing.chat_streak > 0,
        ),
        ProfileTile(
            "voice_streak",
            days(standing.voice_streak),
            _counted("profile_voice_streak", standing.voice_streak, locale),
            standing.voice_streak > 0,
        ),
        ProfileTile(
            "in_server",
            await _time_since(guild_id, joined, today, locale),
            text("in_server"),
            True,
        ),
        ProfileTile(
            "on_discord",
            await _time_since(guild_id, member.created_at, today, locale),
            text("on_discord"),
            True,
        ),
    )


async def _time_since(guild_id: str, moment: datetime, today: date, locale: str) -> str:
    day = await local_day(guild_id, moment)
    if day >= today:
        return ml("levels.ui.texts.profile.today", locale)
    return elapsed_label(day, today, locale, parts=1)


def _counted(table: str, count: int, locale: str) -> str:
    form = "one" if count == 1 else "other"
    return ml(f"levels.ui.texts.{table}.{form}", locale)


def level_label(level: int, locale: str) -> str:
    """A level in words, as the pictures of XP draw it: `Nível 12`."""
    return fill(ml("levels.ui.texts.profile.level", locale), level=level)


class ProfileEditButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]],
    template=r"levels:profile:edit",
):
    """The Edit profile button under a member's own profile, which keeps working
    after a restart and edits the profile of whoever clicks it, the only one who
    sees it."""

    def __init__(self, label: str = "") -> None:
        super().__init__(
            discord.ui.Button(
                label=label[: DiscordLimits.BUTTON_LABEL] or None,
                emoji=button_look("levels.ui.buttons.edit_profile").emoji or None,
                style=button_style(button_look("levels.ui.buttons.edit_profile").style),
                custom_id="levels:profile:edit",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction[Any],
        _item: discord.ui.Item[Any],
        _match: re.Match[str],
    ) -> "ProfileEditButton":
        """The button rebuilt from its custom id, on a profile no view holds."""
        return cls()

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        """Open the modal the member edits their profile in."""
        try:
            await open_profile_edit(interaction)
        except Exception as error:
            await _answer_failure(interaction, error, "ProfileEditButton")


def member_buttons() -> tuple[type[discord.ui.DynamicItem[Any]], ...]:
    """The buttons under the profile and the digest, routed by their custom id
    alone."""
    return (ProfileEditButton, SeeRankingButton, SeeEveryoneButton)


async def open_profile_edit(interaction: discord.Interaction) -> None:
    """Open the modal the member who clicked edits their profile in, holding what
    they chose before, or say privately that XP is off in the server."""
    guild_id = str(interaction.guild_id)
    locale = await interaction_language(interaction)
    if not await cache.remembered_cog_data(guild_id, "levels"):
        error = response_error_embed("levels.ui.errors.disabled", locale)
        await _refuse(interaction, error, "xp is off")
        return

    member = (guild_id, str(interaction.user.id))
    stored = await data().guild_levels.find_levels([member])
    chosen = profile_choices(stored[0] if stored else None)
    settle("editing")
    await interaction.response.send_modal(ProfileModal(chosen, locale))


class ProfileModal(discord.ui.Modal):
    """The modal a member edits their profile in: what they want to say about
    themselves, empty to clear it, and whether the profile shows their information
    and their place in the ranking, a yes or no on a select each."""

    def __init__(self, chosen: ProfileChoices, locale: str) -> None:
        super().__init__(
            title=_modal_text("title", locale)[: DiscordLimits.MODAL_TITLE],
            timeout=view_constants.LONG_TIMEOUT_SECONDS,
        )
        self.about: discord.ui.TextInput[Any] = discord.ui.TextInput(
            style=discord.TextStyle.long,
            required=False,
            max_length=constants.LEVELS_ABOUT_MAX,
            default=chosen.about or None,
            placeholder=_modal_text("about_placeholder", locale),
        )
        self.info = _yes_or_no("info", chosen.show_info, locale)
        self.rank = _yes_or_no("rank", chosen.show_rank, locale)
        for name, component in (
            ("about", self.about),
            ("info", self.info),
            ("rank", self.rank),
        ):
            self.add_item(
                discord.ui.Label(
                    text=_modal_text(f"{name}_label", locale)[
                        : DiscordLimits.MODAL_INPUT_LABEL
                    ],
                    description=_modal_text(f"{name}_description", locale)[
                        : DiscordLimits.MODAL_INPUT_DESCRIPTION
                    ],
                    component=component,
                )
            )

    async def on_submit(self, interaction: discord.Interaction[Any]) -> None:
        """Save what the member chose and draw their profile again with it."""
        chosen = ProfileChoices(
            about=self.about.value,
            show_info=_said_yes(self.info),
            show_rank=_said_yes(self.rank),
        )
        await save_profile_edit(interaction, chosen)

    async def on_error(  # type: ignore[override]
        self, interaction: discord.Interaction[Any], error: Exception, /
    ) -> None:
        """Log what failed on the edit and answer the member with the error."""
        await _answer_failure(interaction, error, "ProfileModal")


def _yes_or_no(name: str, shown: bool, locale: str) -> discord.ui.Select[Any]:
    return discord.ui.Select(
        custom_id=f"levels:profile:{name}",
        options=[
            discord.SelectOption(
                label=ml(f"texts.boolean.{answer}", locale),
                value=answer,
                default=(answer == "yes") is shown,
            )
            for answer in ("yes", "no")
        ],
        required=True,
    )


def _said_yes(select: discord.ui.Select[Any]) -> bool:
    picked = select.values or [
        option.value for option in select.options if option.default
    ]
    return picked[:1] != ["no"]


def _modal_text(name: str, locale: str) -> str:
    text = ml(f"levels.ui.texts.profile_modal.{name}", locale)
    return fill(text, about_max=constants.LEVELS_ABOUT_MAX)


async def save_profile_edit(
    interaction: discord.Interaction, chosen: ProfileChoices
) -> None:
    """Keep what the member who submitted the modal chose for their profile, what
    they wrote forgotten when they left it empty, and draw their own profile again
    where it is; text longer than `LEVELS_ABOUT_MAX` is refused privately and nothing
    is kept."""
    guild_id = str(interaction.guild_id)
    locale = await interaction_language(interaction)
    written = replace(chosen, about=chosen.about.strip())
    if len(written.about) > constants.LEVELS_ABOUT_MAX:
        error = response_error_embed("levels.ui.errors.about_too_long", locale)
        await _refuse(interaction, error, "about too long")
        return

    await interaction.response.defer()
    member = str(interaction.user.id)
    await data().guild_levels.save_profile(guild_id, member, written, utc_now())
    config = await cache.remembered_cog_data(guild_id, "levels") or {}
    view, file = await profile_answer(
        interaction.user, interaction.guild, config, locale, own=True
    )
    settle("edited")
    await interaction.edit_original_response(
        view=view, attachments=[file], allowed_mentions=discord.AllowedMentions.none()
    )


async def _answer_failure(
    interaction: discord.Interaction[Any], error: Exception, where: str
) -> None:
    logger.error(
        f"{where} error: {type(error).__name__}: {error}",
        interaction=interaction,
        log_type=logconstants.COMMAND_ERROR_TYPE,
        exc_info=error,
    )
    embed = response_error_embed("generic", str(interaction.locale))
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.HTTPException as answer_error:
        logger.warn(
            "Could not tell a member their profile failed: "
            f"{type(answer_error).__name__}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


@dataclass(frozen=True)
class Ranked:
    """One member of a ranking: their place, who they are, their level and the XP
    the ranking counts."""

    place: int
    user_id: str
    level: int
    xp: int


async def ranking_of(guild_id: str, period: Period | None) -> list[Ranked]:
    """The first `LEVELS_RANKING_MAX` members of a server by their whole XP, or by the
    XP of `period`, in order, each with its place."""
    documents = await data().guild_levels.find_ranking(
        guild_id, constants.LEVELS_RANKING_MAX, period=period
    )
    return [
        Ranked(
            place=place,
            user_id=str(document["user_id"]),
            level=level_of(scored(document)),
            xp=scored(document, period),
        )
        for place, document in enumerate(documents, start=1)
    ]


async def show_ranking(
    interaction: discord.Interaction, period_name: str, private: bool = False
) -> None:
    """Answer with the server's ranking of `period_name` (`week`, `month` or `all`)
    for the whole channel, or only to the reader when `private`, the reader's own
    place in it; or say privately why there is none: XP is off in the server, or
    the reader asked again too soon."""
    guild_id = str(interaction.guild_id)
    locale = str(interaction.locale)
    config = await cache.remembered_cog_data(guild_id, "levels")
    if not config:
        error = response_error_embed("levels.ui.errors.disabled", locale)
        await _refuse(interaction, error, "xp is off")
        return

    if not await _in_turn(interaction, guild_id, locale):
        return

    await interaction.response.defer(thinking=True, ephemeral=private)
    reader = str(interaction.user.id)
    view, files = await ranking_answer(
        interaction.guild, reader, period_name, config, locale
    )
    settle("shown")
    await interaction.followup.send(
        view=view,
        files=list(files),
        ephemeral=private,
        allowed_mentions=discord.AllowedMentions.none(),
    )


def period_label(name: str, today: date, locale: str) -> str:
    """The stretch of time `name` (`week`, `month` or `all`) counts on the server's
    local day `today`, in words: the week from its Monday to its Sunday, the month
    and its year, or all time."""
    texts = "levels.ui.texts.periods"
    if name not in ("week", "month"):
        return ml(f"{texts}.all", locale)

    if name == "month":
        return fill(
            ml(f"{texts}.month", locale),
            month_name=_month(today, locale),
            year=today.year,
        )

    first = today - timedelta(days=today.weekday())
    last = first + timedelta(days=6)
    return fill(
        ml(f"{texts}.{'week' if first.month == last.month else 'week_across'}", locale),
        day=first.day,
        month_name=_month(first, locale),
        month_lower=_month(first, locale).lower(),
        last_day=last.day,
        last_month_name=_month(last, locale),
        last_month_lower=_month(last, locale).lower(),
    )


def _month(day: date, locale: str) -> str:
    return ml(f"texts.months.{month_key(day.month)}", locale)


def podium_period(name: str, today: date, locale: str) -> tuple[str, str]:
    """The stretch of time `name` (`week`, `month` or `all`) counts on the server's
    local day `today`, as the podium picture writes it with its year, and a shorter
    way that keeps the days and the year for when that does not fit."""
    texts = "levels.ui.texts.podium_periods"
    if name not in ("week", "month"):
        whole = ml(f"{texts}.all", locale)
        return whole, whole

    if name == "month":
        whole = fill(
            ml(f"{texts}.month", locale),
            month_name=_month(today, locale),
            year=today.year,
        )
        return whole, whole

    first = today - timedelta(days=today.weekday())
    last = first + timedelta(days=6)
    key = "week" if first.month == last.month else "week_across"
    values = {
        "day": first.day,
        "month_name": _month(first, locale),
        "month_lower": _month(first, locale).lower(),
        "month_short": _month(first, locale)[:3].lower(),
        "last_day": last.day,
        "last_month_name": _month(last, locale),
        "last_month_lower": _month(last, locale).lower(),
        "last_month_short": _month(last, locale)[:3].lower(),
        "year": last.year,
    }
    return (
        fill(ml(f"{texts}.{key}", locale), **values),
        fill(ml(f"{texts}.{key}_short", locale), **values),
    )


@dataclass(frozen=True)
class Board:
    """One ranking as the pages of a card: what draws each page, and how many there
    are."""

    draw: Callable[[int], Awaitable[CardPage]]
    pages: int


async def ranking_board(
    guild: Any, reader: str, period_name: str, locale: str, since: str
) -> Board:
    """The ranking of `period_name` as pages of ten members: the first with the podium
    of the first three, their medals and the members from the fourth place, the
    others without the podium; each under the place of the member `reader` and
    closing with `since`, the line that says since when Keiko counts, and the
    page."""
    guild_id = str(guild.id)
    period = await _period_named(guild_id, period_name)
    ranked = await ranking_of(guild_id, period)
    position = await data().guild_levels.rank_of(guild_id, reader, period)
    today = await local_day(guild_id, utc_now())
    return board_of(guild, (ranked, position), period_name, today, (locale, since))


async def _period_named(guild_id: str, name: str) -> Period | None:
    today = await local_day(guild_id, utc_now())
    if name == "week":
        return period_on("week", today)

    if name == "month":
        return period_on("month", today)
    return None


def board_of(
    guild: Any,
    standings: tuple[Sequence[Ranked], int | None],
    period_name: str,
    today: date,
    words: tuple[str, str],
) -> Board:
    """The pages of a ranking of `period_name` on the server's local day `today` from
    the members it lists, in order, and the place of the member who reads it (None
    when they have none), in a language, closing with since when Keiko counts."""
    ranked, position = standings
    locale, since = words
    in_period = period_name in ("week", "month")
    label = period_label(period_name, today, locale)
    per_page = view_constants.COMPOSITION_PREVIEW_LIMIT
    pages = max(1, math.ceil(len(ranked) / per_page))
    podium = constants.LEVELS_RANKING_PODIUM
    painted: list[bytes] = []

    async def draw(page: int) -> CardPage:
        files: list[discord.File] = []
        if page == 1 and ranked:
            if not painted:
                top = ranked[:podium]
                period_words = podium_period(period_name, today, locale)
                painted.append(
                    await _painted_podium(guild, top, period_words, locale, in_period)
                )
            files.append(
                discord.File(
                    BytesIO(painted[0]), filename=constants.LEVELS_PODIUM_FILENAME
                )
            )

        start = (page - 1) * per_page
        listed = ranked[start + (podium if page == 1 else 0) : start + per_page]
        lines = [podium_line(ranked[:podium], locale)] if files else []
        lines += [ranking_line(entry, locale, in_period=in_period) for entry in listed]
        card = response_card(
            "levels.ui.responses.ranking",
            locale,
            facts=command_facts(
                period=period_name,
                period_label=label,
                ranked=position is not None,
                position=number_label(position, locale) if position else "",
                ranking_empty=not ranked,
                ranking_lines="\n".join(lines),
                page_footer=paged_footer(since, page, pages, locale),
            ),
            attachment=files[0] if files else None,
            component="ranking",
        )
        return card, files

    return Board(draw, pages)


async def ranking_answer(
    guild: Any, reader: str, period_name: str, config: Mapping[str, Any], locale: str
) -> tuple[CardPages, Sequence[discord.File]]:
    """The ranking of `period_name` as a card a page at a time, under the place of
    the member `reader`, the period to pick and the arrows below it, and the files
    its first page sends."""
    guild_id = str(guild.id)
    since = await counting_since(guild_id, config, locale)
    board = await ranking_board(guild, reader, period_name, locale, since)
    today = await local_day(guild_id, utc_now())
    select = period_select(period_name, today, locale)
    view = CardPages(
        board.draw, board.pages, (discord.ui.ActionRow(select),), locale=locale
    )

    async def picked(interaction: discord.Interaction) -> None:
        chosen = select.values[0]
        for option in select.options:
            option.default = option.value == chosen

        async def pages_of() -> Pages:
            again = await ranking_board(guild, reader, chosen, locale, since)
            return again.draw, again.pages

        await view.start_over(interaction, pages_of)

    select.callback = picked  # type: ignore[method-assign]
    return view, await view.opened()


def period_select(period_name: str, today: date, locale: str) -> discord.ui.Select[Any]:
    """The select of the three periods a ranking counts, `period_name` picked, each
    in words on the server's local day `today`."""
    return discord.ui.Select(
        options=[
            discord.SelectOption(
                label=period_label(name, today, locale)[
                    : DiscordLimits.SELECT_OPTION_TEXT
                ],
                value=name,
                emoji="📅",
                default=name == period_name,
            )
            for name in ("week", "month", "all")
        ]
    )


async def _painted_podium(
    guild: Any,
    top: Sequence[Ranked],
    period: tuple[str, str],
    locale: str,
    in_period: bool,
) -> bytes:
    async def placed(entry: Ranked) -> Celebrated:
        member = await member_or_none(guild, entry.user_id)
        portrait = (
            await portrait_of(member)
            if member is not None
            else Portrait("", None, int(colour("brand"), 16))
        )
        if not in_period:
            return Celebrated(portrait, level_label(entry.level, locale))

        texts = "levels.ui.texts"
        gained = fill(
            ml(f"{texts}.podium_xp", locale), xp=number_label(entry.xp, locale)
        )
        level = fill(ml(f"{texts}.podium_level", locale), level=entry.level)
        return Celebrated(portrait, gained, level)

    places, icon = await asyncio.gather(
        asyncio.gather(*(placed(entry) for entry in top)),
        picture(guild.icon, constants.LEVELS_PROFILE_ICON_SIZE),
    )
    return await paint_podium(
        PodiumCard(
            server_name=guild.name,
            server_icon=icon,
            period=period[0],
            places=tuple(places),
            open_place=ml("levels.ui.texts.podium_open", locale),
            period_short=period[1],
        )
    )


def podium_line(top: Sequence[Ranked], locale: str) -> str:
    """The first three of a ranking by their medals, in one line."""
    lines = "levels.ui.responses.ranking.lines"
    medals = [
        fill(ml(f"{lines}.{medal}", locale), user=f"<@{entry.user_id}>")
        for medal, entry in zip(("gold", "silver", "bronze"), top)
    ]
    return ml(f"{lines}.podium_separator", locale).join(medals)


def ranking_line(entry: Ranked, locale: str, in_period: bool = False) -> str:
    """One member's line of the ranking: their place, their mention and their level,
    or, `in_period` (a week or a month), the XP they gained in it first and their
    level after it."""
    line = "member_in_period" if in_period else "member"
    return fill(
        ml(f"levels.ui.responses.ranking.lines.{line}", locale),
        position=number_label(entry.place, locale),
        user=f"<@{entry.user_id}>",
        level=entry.level,
        xp=number_label(entry.xp, locale),
    )


async def send_due_digests(due: Sequence[Mapping[str, Any]]) -> None:
    """Send the digest of every server whose day ended, each on its own, a few
    servers at a time."""
    now = utc_now()
    await trace.fan_out(
        "levels_digest",
        [(schedule_subject(dict(entry))[0], send_digest(entry, now)) for entry in due],
        at_once=constants.LEVELS_SERVERS_AT_ONCE,
    )


async def send_digest(entry: Mapping[str, Any], now: datetime) -> None:
    """One server's digest: due again at its next midnight, then the card of who
    reached a milestone on the day that ended, in the channel it chose, its mentions
    pinging nobody."""
    guild_id = schedule_subject(dict(entry))[0]
    zone = await server_zone(guild_id)
    day = aware(entry["due_at"]).astimezone(zone).date() - timedelta(days=1)
    config = await arm_digest(guild_id, now, keep_due=False)
    guild = bot.get_guild(int(guild_id)) if config else None
    if config is None or guild is None:
        return

    settings = settings_of(config)
    channel = (
        guild.get_channel(int(settings.channel_id)) if settings.channel_id else None
    )
    if channel is None or isinstance(
        channel, (discord.ForumChannel, discord.CategoryChannel)
    ):
        return

    total = await data().guild_levels.count_leveled_on(guild_id, day)
    if not total:
        return

    leveled = await data().guild_levels.find_leveled_on(
        guild_id, day, constants.LEVELS_DIGEST_MENTIONS
    )
    locale = await server_language(guild_id)
    try:
        await post_digest(channel, guild, (leveled, total), day, locale)
    except discord.Forbidden as error:
        analytics.record_permission_failure(guild.id, "levels", error)
        return

    for _member in leveled:
        analytics.record_value(guild.id, "levels")
    logger.info(
        f"Levels digest of guild {guild_id}: {total} member(s) on {day}",
        log_type=logconstants.COMMAND_INFO_TYPE,
    )


async def post_digest(
    channel: Any,
    guild: Any,
    counted: tuple[Sequence[Mapping[str, Any]], int],
    day: date,
    locale: str,
) -> Any:
    """Post in `channel` the digest card of `guild` for `day` in `locale` (the members
    it mentions and how many leveled up in all), its mentions pinging nobody; the
    message sent, Discord's refusal to send raised."""
    leveled, total = counted
    view, file = await digest_message(guild, leveled, total, day, locale)
    return await channel.send(
        view=view, file=file, allowed_mentions=discord.AllowedMentions.none()
    )


async def digest_message(
    guild: Any,
    leveled: Sequence[Mapping[str, Any]],
    total: int,
    day: date,
    locale: str,
) -> tuple[CardMessage, discord.File]:
    """The digest card of the `total` members of `guild` who leveled up on `day`, in
    `locale`: the picture of the first of them, the mentions of `leveled`, the
    highest level first, and how many more under it, then the buttons to the
    ranking and, when the mentions leave some out, to everyone; with the file the
    picture is sent in."""
    painted = await _painted_digest(guild, leveled, total, day, locale)
    file = discord.File(BytesIO(painted), filename=constants.LEVELS_DIGEST_FILENAME)
    mentions = [f"<@{document['user_id']}>" for document in leveled]
    left_out = total - len(leveled)
    if left_out > 0:
        more = _counted("digest_more_people", left_out, locale)
        mentions.append(fill(more, count=number_label(left_out, locale)))
    card = response_card(
        "levels.ui.responses.digest",
        locale,
        facts=command_facts(mentions=" ".join(mentions)),
        attachment=file,
        component="level_up",
    )
    buttons: list[discord.ui.Item[Any]] = [
        SeeRankingButton(ml("levels.ui.buttons.see_ranking.label", locale))
    ]
    if left_out > 0:
        buttons.append(SeeEveryoneButton(day, ml("buttons.see_all.label", locale)))
    return CardMessage(card, discord.ui.ActionRow(*buttons)), file


async def _painted_digest(
    guild: Any,
    leveled: Sequence[Mapping[str, Any]],
    total: int,
    day: date,
    locale: str,
) -> bytes:
    faces = constants.LEVELS_DIGEST_FACES
    shown = list(leveled[:faces] if total <= faces else leveled[: faces - 1])

    async def celebrated(document: Mapping[str, Any]) -> Celebrated | None:
        member = await member_or_none(guild, document["user_id"])
        if member is None:
            return None

        level = number_label(int(document.get("level") or 0), locale)
        return Celebrated(await portrait_of(member), level)

    found, icon = await asyncio.gather(
        asyncio.gather(*(celebrated(document) for document in shown)),
        picture(guild.icon, constants.LEVELS_PROFILE_ICON_SIZE),
    )
    more = ""
    if total > len(shown):
        count = number_label(total - len(shown), locale)
        more = fill(ml("levels.ui.texts.digest_more_short", locale), count=count)
    return await paint_digest(
        DigestCard(
            server_name=guild.name,
            server_icon=icon,
            day=format_mm_dd_label(f"{day.month:02d}-{day.day:02d}", locale),
            joiner=ml("levels.ui.texts.digest_joiner", locale),
            members=tuple(face for face in found if face),
            more=more,
        )
    )


class SeeRankingButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]],
    template=r"levels:ranking",
):
    """The See leaderboard button under a day's digest, which keeps working after a
    restart and shows whoever clicks it the server's ranking of all time, only to
    them."""

    def __init__(self, label: str = "") -> None:
        super().__init__(
            discord.ui.Button(
                label=label[: DiscordLimits.BUTTON_LABEL] or None,
                emoji=button_look("levels.ui.buttons.see_ranking").emoji or None,
                style=button_style(button_look("levels.ui.buttons.see_ranking").style),
                custom_id="levels:ranking",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction[Any],
        _item: discord.ui.Item[Any],
        _match: re.Match[str],
    ) -> "SeeRankingButton":
        """The button rebuilt from its custom id, on a digest no view holds."""
        return cls()

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        """Show the ranking of all time to whoever clicked."""
        try:
            await show_ranking(interaction, "all", private=True)
        except Exception as error:
            await _answer_failure(interaction, error, "SeeRankingButton")


class SeeEveryoneButton(
    discord.ui.DynamicItem[discord.ui.Button[Any]],
    template=r"levels:leveled:(?P<day>\d{4}-\d{2}-\d{2})",
):
    """The See all button under a digest whose mentions leave members out, which
    keeps working after a restart and shows whoever clicks it, only to them,
    everyone who leveled up on the digest's day."""

    def __init__(self, day: date, label: str = "") -> None:
        self.day = day
        super().__init__(
            discord.ui.Button(
                label=label[: DiscordLimits.BUTTON_LABEL] or None,
                emoji=button_look("buttons.see_all").emoji or None,
                style=button_style(button_look("buttons.see_all").style),
                custom_id=f"levels:leveled:{day.isoformat()}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        _interaction: discord.Interaction[Any],
        _item: discord.ui.Item[Any],
        match: re.Match[str],
    ) -> "SeeEveryoneButton":
        """The button rebuilt from its custom id, the day it lists in it."""
        return cls(date.fromisoformat(match["day"]))

    async def callback(self, interaction: discord.Interaction[Any]) -> None:
        """Show everyone who leveled up on the digest's day to whoever clicked."""
        try:
            await show_leveled(interaction, self.day)
        except Exception as error:
            await _answer_failure(interaction, error, "SeeEveryoneButton")


async def show_leveled(interaction: discord.Interaction, day: date) -> None:
    """Show whoever asked, only to them, everyone who leveled up on `day` in the
    server and still has it as their last milestone, the highest level first, ten
    a page; or say privately that XP is off in the server."""
    guild_id = str(interaction.guild_id)
    locale = str(interaction.locale)
    if not await cache.remembered_cog_data(guild_id, "levels"):
        error = response_error_embed("levels.ui.errors.disabled", locale)
        await _refuse(interaction, error, "xp is off")
        return

    leveled = await data().guild_levels.find_leveled_on(
        guild_id, day, constants.LEVELS_DIGEST_EVERYONE_MAX
    )

    async def fetch(
        _interaction: discord.Interaction, _chosen: str | None
    ) -> list[Any]:
        return list(leveled)

    def to_fields(
        documents: list[Any], speaking_to: discord.Interaction
    ) -> dict[str, str]:
        speaking = str(speaking_to.locale)
        template = ml("levels.ui.records.leveled.lines.member", speaking)
        lines = [
            fill(
                template,
                user=f"<@{document['user_id']}>",
                level=int(document.get("level") or 0),
            )
            for document in documents
        ]
        per_page = view_constants.COMPOSITION_PREVIEW_LIMIT
        starts = range(0, len(lines), per_page)
        return {
            str(page): "\n".join(lines[start : start + per_page])
            for page, start in enumerate(starts, start=1)
        }

    settle("shown")
    browser = RecordsBrowser(
        fetch,
        to_fields,
        sep=view_constants.GROUPED_RECORDS_PAGE_SIZE,
        copy="levels.ui.records.leveled",
        facts=command_facts(
            count=number_label(len(leveled), locale),
            date=full_date_label(day, locale),
        ),
        named=False,
    )
    await browser.send(interaction)


async def _in_turn(
    interaction: discord.Interaction, guild_id: str, locale: str
) -> bool:
    if _asked.take((guild_id, str(interaction.user.id))):
        return True

    notice = response_embed("commands.responses.cooldown", locale)
    await _refuse(interaction, notice, "asked again too soon")
    return False


async def _refuse(
    interaction: discord.Interaction, embed: discord.Embed, reason: str
) -> None:
    settle("refused")
    logger.info(
        f"Levels answer refused: {reason}", log_type=logconstants.COMMAND_INFO_TYPE
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


def _period_choices() -> list[app_commands.Choice[str]]:
    return [
        app_commands.Choice(
            name=locale_str(
                value,
                type=f"params.period.choices.{value}",
                namespace="levels.command.slash",
            ),
            value=value,
        )
        for value in ("week", "month", "all")
    ]


@app_commands.guild_only()
class LevelsMembers(Cog):
    """The cog of /profile and /ranking, which every member of a server may run."""

    def __init__(self, bot: DiscordBot) -> None:
        self.bot = bot
        super().__init__()

    @keiko_command(
        name=locale_str(
            "profile",
            type="name",
            namespace="levels.command.slash.commands.profile",
        ),
        description=locale_str(
            "desc",
            type="description",
            namespace="levels.command.slash.commands.profile",
        ),
    )
    @app_commands.rename(
        member=locale_str(
            "member", type="params.member.name", namespace="levels.command.slash"
        )
    )
    @app_commands.describe(
        member=locale_str(
            "member-desc",
            type="params.member.description",
            namespace="levels.command.slash",
        )
    )
    async def profile(
        self, interaction: discord.Interaction, member: discord.Member | None = None
    ) -> None:
        """Show the reader's own profile only to them, or a member's to everyone."""
        await show_profile(interaction, member)

    @keiko_command(
        name=locale_str(
            "ranking",
            type="name",
            namespace="levels.command.slash.commands.ranking",
        ),
        description=locale_str(
            "desc",
            type="description",
            namespace="levels.command.slash.commands.ranking",
        ),
    )
    @app_commands.rename(
        period=locale_str(
            "period", type="params.period.name", namespace="levels.command.slash"
        )
    )
    @app_commands.describe(
        period=locale_str(
            "period-desc",
            type="params.period.description",
            namespace="levels.command.slash",
        )
    )
    @app_commands.choices(period=_period_choices())
    async def ranking(
        self,
        interaction: discord.Interaction,
        period: app_commands.Choice[str] | None = None,
    ) -> None:
        """Show the server's members by XP, of all time unless the reader picks the
        week or the month, with the reader's own place."""
        await show_ranking(interaction, period.value if period else "all")


async def setup(bot: DiscordBot) -> None:
    """Add the cog of /profile and /ranking."""
    await bot.add_cog(LevelsMembers(bot))


async def preview_level_up(
    interaction: discord.Interaction,
    member: Any = None,
    channel: Any = None,
    level: int = 5,
    role: Any = None,
) -> Any:
    """Post, for an operator, the level up card of `member` (the caller by default)
    at `level` in `channel` (the current one by default), with the server's own
    message, Keiko's default when XP is not set up, in the server's language, and
    the line of `role` without giving it; nothing is written. Returns the message
    posted."""
    guild: Any = interaction.guild
    where: Any = channel or interaction.channel
    target = member or interaction.user
    guild_id = str(guild.id)
    locale = await server_language(guild_id)
    config = await data().guild_cogs.find_cog_by_guild_id(guild_id, "levels")
    saved = settings_of(config).message if config else ""
    template = saved or str(card_default("levels", "levelup_message", locale) or "")
    level_up = LevelUp(str(target.id), level, str(role.id) if role else None)
    return await post_level_up(where, (target, guild), level_up, template, locale)


async def preview_digest(
    interaction: discord.Interaction,
    member: Any = None,
    channel: Any = None,
    people: int = 14,
) -> Any:
    """Post, for an operator, the digest card of yesterday in `channel` (the current
    one by default) as if `people` members of the server leveled up at made-up levels
    from the highest down, `member` first when given, then the humans and cycling
    when it has fewer; nothing is read from or written to anyone's XP. Returns the
    message posted."""
    guild: Any = interaction.guild
    where: Any = channel or interaction.channel
    guild_id = str(guild.id)
    found = _humans_first(guild, people, member or interaction.user, member)
    leveled = [
        {"user_id": str(member.id), "level": max(1, 60 - index)}
        for index, member in enumerate(found)
    ]
    day = await local_day(guild_id, utc_now()) - timedelta(days=1)
    locale = await server_language(guild_id)
    shown = leveled[: constants.LEVELS_DIGEST_MENTIONS]
    return await post_digest(where, guild, (shown, len(leveled)), day, locale)


def _humans_first(
    guild: Any, count: int, fallback: Any, first: Any = None
) -> list[Any]:
    found = sorted(guild.members, key=lambda member: bool(member.bot)) or [fallback]
    if first is not None:
        found = [first, *(member for member in found if member.id != first.id)]
    return [found[index % len(found)] for index in range(count)]


async def preview_podium(
    interaction: discord.Interaction,
    member: Any = None,
    channel: Any = None,
    period: str = "week",
    people: int = 10,
) -> Any:
    """Post, for an operator, in `channel` (the current one by default) the first
    page of the ranking of `period` as if `people` members of the server, `member`
    first when given, cycling, had made-up XP from the highest down, its period
    select and arrows shown but off; nothing is read from or written to anyone's
    XP. Returns the message posted."""
    guild: Any = interaction.guild
    where: Any = channel or interaction.channel
    guild_id = str(guild.id)
    found = _humans_first(guild, people, member or interaction.user, member)
    ranked = [
        Ranked(
            place=index + 1,
            user_id=str(member.id),
            level=max(1, 44 - 3 * index),
            xp=max(1, 3420 - 271 * index),
        )
        for index, member in enumerate(found)
    ]
    reader = str(interaction.user.id)
    position = next((entry.place for entry in ranked if entry.user_id == reader), None)
    locale = await server_language(guild_id)
    config = await cache.remembered_cog_data(guild_id, "levels") or {}
    since = await counting_since(guild_id, config, locale)
    today = await local_day(guild_id, utc_now())
    board = board_of(guild, (ranked, position), period, today, (locale, since))
    select = period_select(period, today, locale)
    view = CardPages(
        board.draw, board.pages, (discord.ui.ActionRow(select),), locale=locale
    )
    files = await view.opened()
    for item in view.walk_children():
        if isinstance(item, (discord.ui.Button, discord.ui.Select)):
            item.disabled = True
    return await where.send(
        view=view, files=list(files), allowed_mentions=discord.AllowedMentions.none()
    )
