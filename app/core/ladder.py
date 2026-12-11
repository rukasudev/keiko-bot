"""A ladder of roles a command saves as a list: each rung a threshold and the role it
gives, and each member keeping the role of the highest rung reached, the others taken,
or every role reached on a ladder that stacks; the question a change asks about the
members already past a rung, and its See all."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from itertools import groupby
from typing import Any

import discord

from app import logger
from app.constants import DiscordLimits
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics
from app.core.calendar import calendar_span, span_days, span_end, span_parts
from app.core.facts import facts, owner_of
from app.core.utils import (
    ensure_list,
    fill,
    givable_role_ids,
    join_names,
    ml,
    whole_number,
)
from app.forms import item_values, items_of
from app.forms.features.feature import FollowUp
from app.ui.embed import response_card
from app.ui.records import RecordsBrowser


class Measure(Enum):
    """What a ladder's thresholds count: a time in the server, stored as a span such as
    `P5M`, or a number the command keeps, such as a level."""

    TIME = "time"
    NUMBER = "number"


@dataclass(frozen=True)
class Rung:
    """One rung: its threshold as stored, the role it gives, and since when a member
    who reaches it counts, None for any member."""

    threshold: str
    role: str
    since: datetime | None = None


@dataclass(frozen=True)
class Climb:
    """The ladder roles one member gets and loses."""

    give: tuple[discord.Role, ...]
    take: tuple[discord.Role, ...]


@dataclass(frozen=True)
class LadderPlan:
    """The rungs of one climb, the roles Keiko can give, the ones it skips, and
    whether a member keeps every role reached or only the highest."""

    rungs: tuple[Rung, ...]
    roles: Mapping[str, discord.Role]
    skipped: tuple[str, ...]
    stacks: bool = False


@dataclass(frozen=True)
class Ladder:
    """Where a command saves its ladder: the answer key of its list, the item keys of
    a rung's threshold and role, and what the threshold measures."""

    key: str
    threshold: str
    measure: Measure
    role: str = "role"

    def threshold_of(self, item: Mapping[str, Any]) -> str | None:
        """The threshold a saved item holds, None when it holds none of the measure."""
        value = item_values(item).get(self.threshold)
        if self.measure is Measure.TIME:
            return str(value) if span_parts(value) else None

        number = whole_number(value)
        return None if number is None else str(number)

    def same(self, threshold: str | None, other: str | None) -> bool:
        """Whether two thresholds are one rung's: a span read alike (4 weeks and 28
        days), or one number."""
        if threshold is None or other is None:
            return threshold is other

        if self.measure is Measure.TIME:
            return calendar_span(threshold) == calendar_span(other)
        return whole_number(threshold) == whole_number(other)

    def order(self, threshold: str | None) -> float:
        """Where a threshold sits on the ladder, the lowest first."""
        if self.measure is Measure.TIME:
            return span_days(threshold)

        number = whole_number(threshold)
        return float(number) if number is not None else float("inf")

    def items(self, config: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        """The saved items of the ladder's list."""
        return items_of(config or {}, self.key)

    def rungs(self, config: Mapping[str, Any] | None) -> tuple[Rung, ...]:
        """The saved rungs, the lowest threshold first."""
        rungs = []
        for item in self.items(config):
            threshold = self.threshold_of(item)
            roles = ensure_list(item_values(item).get(self.role))
            if threshold is None or not roles:
                continue
            since = (item.get("state") or {}).get("since")
            started = _aware(since) if isinstance(since, datetime) else None
            rungs.append(Rung(threshold, str(roles[0]), started))
        return tuple(sorted(rungs, key=lambda rung: self.order(rung.threshold)))

    def lowest_first(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The items, the lowest threshold first."""
        return sorted(items, key=lambda item: self.order(self.threshold_of(item)))

    def started_over(
        self, config: Mapping[str, Any], threshold: str | None
    ) -> list[dict[str, Any]]:
        """The saved items with the start of the rung of `threshold` cleared, every
        rung's when None, so each member past it counts."""
        return [
            {**item, "state": {**(item.get("state") or {}), "since": None}}
            if threshold is None or self.same(self.threshold_of(item), threshold)
            else item
            for item in self.items(config)
        ]

    def holding(
        self, config: Mapping[str, Any], items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """`config` with its ladder holding `items`."""
        return {**config, self.key: list_answer(items)}

    def plan(
        self, config: Mapping[str, Any] | None, guild: Any, stacks: bool = False
    ) -> LadderPlan:
        """The climb of the saved rungs in `guild`: the roles Keiko can give, the ones
        it skips, and whether the ladder stacks."""
        rungs = self.rungs(config)
        givable = givable_role_ids(guild)
        roles = {str(role.id): role for role in guild.roles if str(role.id) in givable}
        skipped = tuple(
            dict.fromkeys(rung.role for rung in rungs if rung.role not in roles)
        )
        return LadderPlan(rungs, roles, skipped, stacks)


@dataclass(frozen=True)
class LadderCopy:
    """Where a ladder's question reads its copy: the Response block it draws as a card,
    the text of one role's block of members, and the Records list of every member."""

    question: str
    group: str
    records: str


def list_answer(items: list[dict[str, Any]]) -> dict[str, Any]:
    """A list answer holding `items`, as a form saves one."""
    return {"style": "composition", "values": items}


def reached_on(rung: Rung, joined: date) -> date:
    """The day a member who joined on `joined` completes the span of a time rung."""
    amount, unit = span_parts(rung.threshold) or (0, "days")
    return span_end(joined, amount, unit)


def reached_with(rung: Rung, count: int) -> bool:
    """Whether `count` reaches the number of a number rung."""
    needed = whole_number(rung.threshold)
    return needed is not None and count >= needed


def climb_of(
    held: Collection[str],
    reached: Sequence[Rung],
    plan: LadderPlan,
    counts: Callable[[Rung], bool],
) -> Climb | None:
    """What one member's climb changes: the role of the highest rung `reached` that
    they hold or that `counts` for them, given, and every other ladder role they hold,
    taken, or, on a ladder that stacks, every such role given and none taken; None for
    no change, and for a member whose highest rung reached gives a role Keiko cannot
    give."""
    earned = [
        rung
        for rung in reached
        if rung.role in plan.roles and (rung.role in held or counts(rung))
    ]
    if plan.stacks:
        missing = dict.fromkeys(rung.role for rung in earned if rung.role not in held)
        given = tuple(plan.roles[role] for role in missing)
        return Climb(given, ()) if given else None

    if not reached or reached[-1].role not in plan.roles or not earned:
        return None

    top = earned[-1].role
    give = () if top in held else (plan.roles[top],)
    others = {rung.role for rung in plan.rungs} - {top}
    take = tuple(
        plan.roles[role] for role in sorted(others & set(held)) if role in plan.roles
    )
    return Climb(give, take) if give or take else None


async def climbed(member: Any, climb: Climb, key: str) -> bool:
    """Give `member` the roles of their climb and take the others; False when Discord
    refused that member, and the refusal recorded for the command `key` and raised
    when Keiko may not give roles."""
    guild_id = member.guild.id
    try:
        if climb.give:
            await member.add_roles(*climb.give)
        if climb.take:
            await member.remove_roles(*climb.take)
    except discord.Forbidden as error:
        analytics.record_permission_failure(guild_id, key, error)
        raise
    except discord.HTTPException as error:
        logger.warn(
            f"Role ladder of guild {guild_id} left member {member.id} as it was: "
            f"{type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
        return False

    analytics.record_value(guild_id, key)
    return True


def climbers_question[Record](
    found: Mapping[str, Sequence[Record]] | None,
    line: Callable[[Record], str],
    guild: Any,
    copy: LadderCopy,
    locale: str,
    *,
    aside: str,
    target: str = "",
    uncounted: str = "",
    rules: Mapping[str, str] | None = None,
) -> FollowUp | None:
    """The question the aside `aside` asks about the members a yes gives a ladder role,
    by role, each drawn by `line` under the role's `rules` when given, with its See all
    when the card leaves some out; `uncounted` as its blocks when they were too many
    to count, and none when nobody is past a rung."""
    if found is not None and not found:
        return None

    if found is None:
        uncut: dict[str, str | bool] = {
            "groups": uncounted,
            "roles_left_out": "",
            "members_left_out": False,
        }
        return FollowUp(aside, uncut, target)

    asked = climber_groups(found, line, copy, locale, rules or {})
    if not asked["roles_left_out"] and not asked["members_left_out"]:
        return FollowUp(aside, asked, target)

    browser = climbers_browser(found, line, guild, copy, locale, rules or {})
    return FollowUp(aside, asked, target, browser.send)


def climber_groups[Record](
    found: Mapping[str, Sequence[Record]],
    line: Callable[[Record], str],
    copy: LadderCopy,
    locale: str,
    rules: Mapping[str, str],
) -> dict[str, str | bool]:
    """The question's facts: its blocks, one for each of the first
    `ViewConstants.QUESTION_GROUPS_SHOWN` roles a yes gives, each its mention, its
    rule and count over a line per member, as many as fit the question's card and
    `QUESTION_GROUP_ITEMS_SHOWN` at most, and how many more; the roles it leaves out,
    named; and whether a block left anyone out."""
    limit = view_constants.QUESTION_GROUP_ITEMS_SHOWN
    shown_roles = dict(list(found.items())[: view_constants.QUESTION_GROUPS_SHOWN])
    left_out = join_names(
        [f"<@&{role}>" for role in found if role not in shown_roles], locale
    )
    lines = {
        role: [line(climber) for climber in climbers[:limit]]
        for role, climbers in shown_roles.items()
    }
    asked = response_card(
        copy.question,
        locale,
        image=True,
        facts=facts(
            owner_of(copy.question),
            groups="",
            roles_left_out=left_out,
            members_left_out=True,
        ),
    )
    budget = DiscordLimits.LAYOUT_TEXT - asked.container.content_length()

    def written(shown: int) -> str:
        blocks = []
        for role, climbers in shown_roles.items():
            hidden = len(climbers) - shown
            more = (
                [fill(ml("texts.and_more", locale), count=hidden)] if hidden > 0 else []
            )
            first = [*lines[role][:shown], *more]
            rule = rules.get(role, "")
            blocks.append(_block(copy, role, rule, len(climbers), first, locale))
        return "\n\n".join(blocks)

    shown = next(
        (count for count in range(limit, 0, -1) if len(written(count)) <= budget), 0
    )
    return {
        "groups": written(shown),
        "roles_left_out": left_out,
        "members_left_out": any(
            len(climbers) > shown for climbers in shown_roles.values()
        ),
    }


def climbers_browser[Record](
    found: Mapping[str, Sequence[Record]],
    line: Callable[[Record], str],
    guild: Any,
    copy: LadderCopy,
    locale: str,
    rules: Mapping[str, str],
) -> RecordsBrowser:
    """The browser of every member the question counted, filtered by role: ten a page
    at most, fewer when they would not fit its field, under the role a yes gives them
    and its rule."""
    records = [
        (role, climber) for role, climbers in found.items() for climber in climbers
    ]

    async def fetch(
        _interaction: discord.Interaction, chosen: str | None
    ) -> list[tuple[str, Record]]:
        return [record for record in records if chosen in (None, record[0])]

    def to_fields(
        shown: list[tuple[str, Record]], _interaction: discord.Interaction
    ) -> dict[str, str]:
        drawn = [(role, line(climber)) for role, climber in shown]
        return _pages(drawn, copy, locale, rules)

    options = {}
    for role in found:
        given = guild.get_role(int(role))
        options[role] = given.name if given is not None else role

    return RecordsBrowser(
        fetch,
        to_fields,
        sep=view_constants.GROUPED_RECORDS_PAGE_SIZE,
        copy=copy.records,
        locale=locale,
        options=options,
        named=False,
    )


def _pages(
    lines: Sequence[tuple[str, str]],
    copy: LadderCopy,
    locale: str,
    rules: Mapping[str, str],
) -> dict[str, str]:
    limit = view_constants.COMPOSITION_PREVIEW_LIMIT
    counts = Counter(role for role, _ in lines)
    pages = []
    start = 0

    while start < len(lines):
        end = min(start + limit, len(lines))
        page = _page(lines[start:end], counts, copy, locale, rules)
        while end - start > 1 and len(page) > DiscordLimits.EMBED_FIELD_VALUE:
            end -= 1
            page = _page(lines[start:end], counts, copy, locale, rules)
        pages.append(page)
        start = end
    return {str(number): page for number, page in enumerate(pages, start=1)}


def _page(
    lines: Sequence[tuple[str, str]],
    counts: Mapping[str, int],
    copy: LadderCopy,
    locale: str,
    rules: Mapping[str, str],
) -> str:
    return "\n\n".join(
        _block(
            copy,
            role,
            rules.get(role, ""),
            counts[role],
            [line for _, line in grouped],
            locale,
        )
        for role, grouped in groupby(lines, key=lambda line: line[0])
    )


def _block(
    copy: LadderCopy,
    role: str,
    rule: str,
    count: int,
    lines: Sequence[str],
    locale: str,
) -> str:
    return fill(
        ml(copy.group, locale),
        role=role,
        rung_rule=rule,
        count=count,
        climbers="\n".join(lines),
    )


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
