"""The contract a feature implements, and the generic feature behind a plain form."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol, TypeVar

from pydantic import Field

from app import logger
from app.constants import Commands
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, i18n
from app.core.cache import read_cog_data, remove_cog_cache_by_guild
from app.core.cogs import LIFECYCLE_ANALYTICS_EVENTS, is_feature_on
from app.core.commands import Open
from app.core.conditions import Override
from app.core.facts import Facts
from app.core.feature_health import send_feature_stats
from app.core.i18n import CopyBlock, CopyText, MessageAction
from app.core.servers import set_feature_enabled
from app.core.threads import to_thread
from app.core.utils import fill
from app.data import data
from app.exceptions import ErrorContext
from app.forms.form.components import Button
from app.forms.form.copy import normalize_locale, text
from app.forms.form.form_state import Answer
from app.forms.form.form_yaml import FormDefinition, ListStep, registry
from app.forms.form.lookups import Lookup
from app.forms.form.manager import Operation, PanelExtras
from app.forms.form.responses.responses import (
    document_answers,
    item_values,
    items_of,
    to_document,
)
from app.forms.form.responses.summary import (
    ResponseView,
    item_entries,
    kept_items,
    listed,
    responses,
    unwrap,
)
from app.ui.buttons import button_look
from app.ui.message_actions import said


class PanelInfoOverride(Override):
    """What the panel's closing paragraph draws while a rule holds, in place of its own
    title or paragraph."""

    title: CopyText | None = Field(
        None,
        description="The title drawn while the rule holds; absent keeps the block's.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The paragraph drawn while the rule holds; absent keeps the "
        "block's.",
        json_schema_extra={"role": "copy"},
    )


class PanelInfo(CopyBlock):
    """The closing paragraph of a feature's manager panel."""

    title: CopyText | None = Field(
        None,
        description="The paragraph's bold title; absent, the paragraph has none.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The paragraph; `$name` marks a value the code fills ($count).",
        json_schema_extra={"role": "copy"},
    )
    overrides: tuple[PanelInfoOverride, ...] = Field(
        (),
        description="The title or paragraph drawn while a rule on the facts holds, "
        "the first item whose rule holds winning (while the feature cannot tell what "
        "it counts).",
        json_schema_extra={"role": "conditions"},
    )


class PanelAction(CopyBlock):
    """One of the feature's operations on the panel's Actions, beside its button."""

    title: CopyText = Field(
        description="The operation's name, in bold, with no emoji: its button "
        "beside it carries the operation's.",
        examples=[{"en-us": "Sync roles", "pt-br": "Sincronizar cargos"}],
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="What the operation does, in the first person, in one line of "
        "subtext under its name.",
        json_schema_extra={"role": "copy"},
    )


class PanelPages(CopyBlock):
    """The pages a panel turns through over a long list, each a `PanelPage`."""

    title: CopyText = Field(
        description="Each page's title.",
        json_schema_extra={"role": "copy"},
    )
    description: CopyText | None = Field(
        None,
        description="The line under each page's title; none when left out.",
        json_schema_extra={"role": "copy"},
    )
    empty: CopyText = Field(
        description="Drawn while the list has nothing to page.",
        json_schema_extra={"role": "copy"},
    )


class Panel(CopyBlock):
    """What a feature adds to its manager panel through `PanelExtras`; the panel's
    own steps, headings and intro stay in its `form.yml`."""

    info: PanelInfo | None = Field(
        None,
        description="The closing paragraph, which `GenericCogFeature.panel_info` "
        "draws on every panel of the feature.",
        json_schema_extra={"role": "structure"},
    )
    pages: PanelPages | None = Field(
        None,
        description="The pages of a long list (one page per month).",
        json_schema_extra={"role": "structure"},
    )
    rows: Open[CopyText] = Field(
        default_factory=dict,
        description="A `PanelRow` title, keyed by the row; only for a panel whose "
        "document is built by the feature, not read from a step.",
        json_schema_extra={"role": "copy"},
    )
    actions: Open[PanelAction] = Field(
        default_factory=dict,
        description="Each operation of the feature's `panel_asides`, keyed by its "
        "aside: its name and what it does, which the panel's Actions draw beside its "
        "button.",
        json_schema_extra={"role": "copy"},
    )


@dataclass(frozen=True)
class OpenContext:
    """Who opens the feature, where, the guild objects the bot holds and its prefix."""

    guild_id: str
    user_id: str
    locale: str
    guild: Any = None
    member: Any = None
    prefix: str = ""


@dataclass(frozen=True)
class Opened:
    """What the feature found when opened: a document to manage, or nothing."""

    document: Mapping[str, Any] | None = None
    panel: PanelExtras = field(default_factory=PanelExtras)
    previews: Mapping[str, str] = field(default_factory=dict)
    pending_previews: Awaitable[Mapping[str, str]] | None = None
    refusal: str | None = None
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CommitContext:
    """Everything a commit may need besides its payload."""

    guild_id: str
    user_id: str
    locale: str
    document: Mapping[str, Any]
    when: datetime
    source: str = "manager"
    session_id: str | None = None
    guild: Any = None


@dataclass(frozen=True)
class FollowUp:
    """A question asked right after a save: one aside's confirmation, or the
    response `question` in its place, with the values its text reads, about the
    item `target` names (`key$index`) when given, and the See all that opens what its
    text cuts short, `see_all` called with the click."""

    aside: str
    values: Mapping[str, str | bool] = field(default_factory=dict)
    target: str = ""
    see_all: Callable[[Any], Awaitable[None]] | None = None
    question: str = ""


@dataclass(frozen=True)
class CommitResult:
    """What a commit wrote, so a failure midway can say what did happen, and the
    questions the save leaves, asked in order below what it drew."""

    written: tuple[str, ...] = ()
    external: tuple[str, ...] = ()
    document: Mapping[str, Any] | None = None
    asks: tuple[FollowUp, ...] = ()


@dataclass(frozen=True)
class JobDone:
    """What a job a setup's yes asked for did: the clause the activation's sentence
    ends with, or the line under it that says it failed and how to try again, with
    the buttons that line names."""

    clause: str = ""
    failure: str = ""
    actions: tuple[MessageAction, ...] = ()


async def job_done(
    work: Awaitable[object] | None,
    texts: str,
    clause: str,
    failure: str,
    locale: str,
) -> JobDone:
    """Run a setup's job and tell it: its clause `clause` of the copy block `texts`,
    or its failure line `failure` there, with the buttons it names, when there is no
    work to run or the work raised."""
    line = said(f"{texts}.{failure}", locale)
    failed = JobDone(failure=line.text, actions=line.actions)
    if work is None:
        return failed

    try:
        await work
    except Exception as error:
        logger.error(
            f"Failed the job {texts}.{clause}: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )
        return failed

    return JobDone(clause=text(f"{texts}.{clause}", locale))


AsideHandler = Callable[[Any, Sequence[Mapping[str, Any]]], Awaitable[None]]
AsideJob = Callable[[Any, Sequence[Mapping[str, Any]]], Awaitable[JobDone]]


Result = TypeVar("Result")


ConfirmValues = Callable[
    [Mapping[str, Any], str, Any], Awaitable[Mapping[str, str | bool]]
]


@dataclass(frozen=True)
class AsideAction:
    """A read-only side action of the panel or the review, and the `job` it runs
    when a setup's question is answered yes, which says what it did."""

    handler: AsideHandler
    defer: bool = False
    own_response: bool = False
    cooldown: int | None = None
    confirm: str | None = None
    confirm_values: ConfirmValues | None = None
    job: AsideJob | None = None


class FeatureModule(Protocol):
    """The contract every feature module fulfils."""

    key: str

    async def open(self, context: OpenContext) -> Opened:
        """The saved document and panel extras, or an empty `Opened` for setup."""

    async def prefetch(
        self, lookup: Lookup, context: OpenContext
    ) -> Mapping[str, Mapping[str, Any]]:
        """The external data the `lookup` of a submitted modal asks for."""

    async def previews_for(
        self, values: Mapping[str, Any], context: OpenContext
    ) -> Mapping[str, str]:
        """The design previews drawn again for the answers on the screen."""

    def pictures(self) -> tuple[str, ...]:
        """The files of this repository its screens draw by link, uploaded once at
        startup."""

    def to_document(self, answers: Mapping[str, Answer], locale: str) -> dict[str, Any]:
        """The document the answers persist as."""

    def from_document(self, document: Mapping[str, Any]) -> dict[str, Answer]:
        """The answers a saved document seeds, any schema version."""

    async def commit(
        self, kind: str, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Write what `kind` asks for and report what was written."""

    def asides(self) -> Mapping[str, AsideAction]:
        """The side actions this feature adds, by button action name."""

    def responses_for_preview(
        self, answers: Mapping[str, Answer], locale: str
    ) -> list[dict[str, Any]]:
        """The answers as the legacy preview functions read them."""

    def responses_for_aside(
        self, answers: Mapping[str, Answer], locale: str, index: int | None = None
    ) -> list[dict[str, Any]]:
        """The answers a side action reads, one item of a list at a time."""

    async def saved_views(self, context: OpenContext) -> tuple[ResponseView, ...]:
        """What the guild has saved, as the lines a screen would list it."""

    async def config_states(self) -> Sequence[Mapping[str, Any]]:
        """Every guild's saved configuration, keyed as the form names it."""


EVENT_KEY = {
    "setup": Commands.ENABLED_KEY,
    "edit": Commands.EDITED_KEY,
    "toggle": Commands.EDITED_KEY,
    "edit_item": Commands.EDITED_KEY,
    "add_item": Commands.ADDED_KEY,
    "remove_item": Commands.REMOVED_KEY,
    "pause": Commands.PAUSED_KEY,
    "unpause": Commands.UNPAUSED_KEY,
    "disable": Commands.DISABLED_KEY,
}


class GenericCogFeature:
    """Persistence every feature shares: the cog document and its changes."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.running: set[asyncio.Task[object]] = set()

    @property
    def definition(self) -> FormDefinition:
        """The compiled definition of this feature's form."""
        return registry.get(self.key)

    async def config_states(self) -> Sequence[Mapping[str, Any]]:
        """Every guild's cog document, which the form's keys already name."""
        return await data().guild_cogs.find_all_cogs(self.key)

    async def saved_views(self, context: OpenContext) -> tuple[ResponseView, ...]:
        """What the guild has saved, read without opening a session or its previews."""
        opened = await self.open(context)
        if asyncio.iscoroutine(opened.pending_previews):
            opened.pending_previews.close()

        answers = self.from_document(opened.document or {})
        return responses(self.definition.steps, answers, context.locale)

    async def open(self, context: OpenContext) -> Opened:
        """The saved document, read through the cache like the cogs do."""
        document = await read_cog_data(context.guild_id, self.key, True)
        if not document:
            return Opened()

        enabled = is_feature_on(document)
        return Opened(
            document=document,
            panel=PanelExtras(
                info=self.panel_info(context),
                info_title=self.panel_info_title(context),
                extra_buttons=self.extra_buttons(context),
                actions=self.panel_actions(context),
                enabled=enabled,
            ),
        )

    panel_asides: ClassVar[tuple[str, ...]] = ()
    """The operations the panel's Actions draw, each an aside; the button's copy and
    its emoji are `ui.buttons.<aside>` of the feature's copy, its name and what it
    does `command.panel.actions.<aside>`."""

    fills_panel_info: ClassVar[bool] = False
    """Whether the feature draws `command.panel.info` itself, with the facts it reads;
    the generic panel then leaves the paragraph to it."""

    def panel_info(self, context: OpenContext) -> str:
        """The closing paragraph of the panel: `command.panel.info` of the feature's
        copy, empty while the copy writes none or the feature fills it."""
        return "" if self.fills_panel_info else self.panel_info_copy(context.locale)[1]

    def panel_info_title(self, context: OpenContext) -> str:
        """The title of the closing paragraph, from the same `command.panel.info`."""
        return "" if self.fills_panel_info else self.panel_info_copy(context.locale)[0]

    def extra_buttons(self, context: OpenContext) -> tuple[Any, ...]:
        """The views of the settings the panel's row draws after History, such as a
        preview of what they post; none by default."""
        return ()

    def panel_actions(self, context: OpenContext) -> tuple[Operation, ...]:
        """One operation per aside of `panel_asides`, for the panel's Actions."""
        locale = context.locale
        return tuple(
            Operation(
                text(f"{self.key}.command.panel.actions.{aside}.title", locale),
                text(f"{self.key}.command.panel.actions.{aside}.description", locale),
                self.panel_button(aside, locale),
            )
            for aside in self.panel_asides
        )

    def panel_button(self, aside: str, locale: str, copy: str = "") -> Button:
        """The panel button that runs `aside`, its label, caption and look read from
        `ui.buttons.<aside>` of the feature's copy, or from the ButtonCopy block
        `copy`."""
        block = copy or f"{self.key}.ui.buttons.{aside}"
        shown = button_look(block)
        return Button(
            text(f"{block}.label", locale),
            f"aside:{aside}",
            shown.style,
            shown.emoji or None,
            description=text(f"{block}.description", locale),
        )

    def panel_info_copy(
        self, locale: str, facts: Facts | None = None
    ) -> tuple[str, str]:
        """The title and description of `command.panel.info` in the feature's copy,
        with the overrides `facts` choose and its `$name`s filled; empty without one."""
        panel = i18n.block(f"{self.key}.command.panel", Panel, required=False)
        if panel is None or panel.info is None:
            return "", ""

        info, values = i18n.resolved(f"{self.key}.command.panel.info", PanelInfo, facts)
        language = normalize_locale(locale)
        heading = fill(info.title.get(language), **values) if info.title else ""
        return heading, fill(info.description.get(language), **values)

    async def prefetch(
        self, lookup: Lookup, context: OpenContext
    ) -> Mapping[str, Mapping[str, Any]]:
        """Nothing to look up by default."""
        return {}

    async def previews_for(
        self, values: Mapping[str, Any], context: OpenContext
    ) -> Mapping[str, str]:
        """Nothing to draw again by default."""
        return {}

    def pictures(self) -> tuple[str, ...]:
        """No file of its own by default."""
        return ()

    def to_document(self, answers: Mapping[str, Answer], locale: str) -> dict[str, Any]:
        """The document the answers persist as."""
        return to_document(self.definition.steps, answers, locale)

    def from_document(self, document: Mapping[str, Any]) -> dict[str, Answer]:
        """The answers a saved document seeds."""
        return document_answers(self.normalized(document))

    def normalized(self, document: Mapping[str, Any]) -> dict[str, Any]:
        """The saved document as the feature reads it; as stored by default."""
        return dict(document)

    def responses_for_preview(
        self, answers: Mapping[str, Answer], locale: str
    ) -> list[dict[str, Any]]:
        """The answers as the legacy preview functions read them.

        A card that is still open holds everything as one draft under its own
        key, so the draft is expanded first; an item of a composition is read
        against the item's own steps.
        """
        views = responses(self.definition.steps, _unpacked(answers), locale)
        composition = self.definition.composition
        if not views and composition is not None:
            views = responses(composition.steps, _unpacked(answers), locale)
        return [{"key": view.key, **view.as_item_entry()} for view in views]

    def responses_for_aside(
        self, answers: Mapping[str, Answer], locale: str, index: int | None = None
    ) -> list[dict[str, Any]]:
        """The same rows, with a listed composition replaced by the item at `index`."""
        composition = self.definition.composition
        item = _item_at(answers, composition.key, index or 0) if composition else None
        if composition is None or item is None:
            return self.responses_for_preview(answers, locale)

        kept = [
            row
            for row in self.responses_for_preview(answers, locale)
            if row.get("key") != composition.key
        ]
        return [*kept, *self.responses_for_preview(_unpacked(item), locale)]

    def asides(self) -> Mapping[str, AsideAction]:
        """The statistics every panel opens, with its last days."""

        async def stats(interaction: Any, _responses: Any) -> None:
            guild_id = str(interaction.guild_id)
            locale = normalize_locale(interaction.locale)
            context = OpenContext(
                guild_id, str(interaction.user.id), locale, interaction.guild, None
            )
            lines = await self.stats_lines(guild_id, locale)
            views = await self.saved_views(context)
            await send_feature_stats(interaction, self.key, lines, views)

        return {
            "stats": AsideAction(
                stats, defer=True, cooldown=view_constants.ACTION_COOLDOWN_SECONDS
            )
        }

    async def stats_lines(self, guild_id: str, locale: str) -> Sequence[str]:
        """The feature's own figures on its statistics, none by default."""
        return ()

    def item_document(self, item: Mapping[str, Answer], locale: str) -> dict[str, Any]:
        """One composition item as the document stores it."""
        composition = self.definition.composition
        return item_entries(composition.steps, item, locale) if composition else {}

    async def commit(
        self, kind: str, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Write what `kind` asks for and record the change it made."""
        handlers = {
            "setup": self.commit_setup,
            "edit": self.commit_edit,
            "toggle": self.commit_toggle,
            "edit_item": self.commit_edit_item,
            "add_item": self.commit_add_item,
            "remove_item": self.commit_remove_item,
            "pause": self.commit_pause,
            "unpause": self.commit_unpause,
            "disable": self.commit_disable,
        }
        try:
            result = await handlers[kind](payload, context)
        except (ListChanged, DuplicateItem):
            await to_thread(remove_cog_cache_by_guild, context.guild_id, self.key)
            raise

        analytics.record(
            LIFECYCLE_ANALYTICS_EVENTS[EVENT_KEY[kind]],
            guild_id=context.guild_id,
            cog=self.key,
            actor=analytics.actor("user", context.user_id),
            props={"source": context.source, **self.event_props(kind, payload)},
            session_id=context.session_id,
        )
        await analytics.written()
        return result

    def event_props(self, kind: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Extra properties of the audit event: what an edit changed, what went."""
        if kind == "remove_item":
            return {"item_count": len(removed_indexes(payload))}

        if kind == "toggle":
            keys = [str(payload["key"])]
        elif kind == "edit":
            keys = sorted(payload.get("answers", {}))
        else:
            return {}
        return {"changed_keys": keys, "changed_count": len(keys)}

    async def write_document(
        self,
        guild_id: str,
        document: Mapping[str, Any],
        updated_by: str | None = None,
    ) -> None:
        """Replace the guild's document, then drop its cache."""
        saved = {**document, "guild_id": str(guild_id)}
        await data().guild_cogs.insert_cog_by_guild_id(self.key, saved, updated_by)
        await to_thread(remove_cog_cache_by_guild, guild_id, self.key)

    async def update_document(
        self,
        guild_id: str,
        changes: Mapping[str, Any],
        updated_by: str | None = None,
    ) -> None:
        """Merge `changes` into the guild's document, then drop its cache."""
        payload = {**changes, "guild_id": str(guild_id)}
        await data().guild_cogs.update_cog_by_guild(
            guild_id, self.key, payload, updated_by
        )
        await to_thread(remove_cog_cache_by_guild, guild_id, self.key)

    async def commit_setup(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Store the whole document and record the feature as on."""
        document = self.to_document(payload["answers"], context.locale)
        document = await self.before_setup(document, payload["answers"], context)
        await self.write_document(context.guild_id, document, context.user_id)
        await set_feature_enabled(context.guild_id, self.key, True, context.user_id)
        return CommitResult((self.key,), document=document)

    async def before_setup(
        self,
        document: dict[str, Any],
        answers: Mapping[str, Answer],
        context: CommitContext,
    ) -> dict[str, Any]:
        """A hook for features that add to the document before it is stored."""
        return document

    async def before_edit(
        self,
        changes: dict[str, Any],
        answers: Mapping[str, Answer],
        context: CommitContext,
    ) -> dict[str, Any]:
        """A hook for features that add to an edit before it is merged."""
        return changes

    async def commit_edit(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Merge the edited answers into the document, while it is still saved."""
        await self.saved_document(context)
        changes = self.to_document(payload["answers"], context.locale)
        changes.pop("enabled", None)
        changes.pop("schema_version", None)
        changes = await self.before_edit(changes, payload["answers"], context)
        await self.update_document(context.guild_id, changes, context.user_id)
        return CommitResult((self.key,), document={**context.document, **changes})

    async def commit_toggle(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Turn one option on or off as the screen asked, in the choice saved now."""
        key, option = str(payload["key"]), str(payload["value"])
        document = await self.saved_document(context)
        chosen = [
            str(value) for value in listed(unwrap(self.normalized(document).get(key)))
        ]
        if not payload["turned_on"]:
            toggled = [value for value in chosen if value != option]
        else:
            toggled = chosen if option in chosen else [*chosen, option]

        stored = self.to_document({key: Answer(toggled)}, context.locale)[key]
        written = await self.save_value(context, key, document.get(key), stored)
        return CommitResult((self.key,), document=written)

    @property
    def composition(self) -> ListStep:
        """The list step of this feature's form."""
        composition = self.definition.composition
        assert composition is not None
        return composition

    async def commit_add_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Append the item to the list as it is saved now."""
        added = self.item_document(payload["answers"], context.locale)
        saved, items = await self.saved_list(context)
        if len(items) >= self.composition.items.max:
            raise ListChanged(self.key)
        self.refuse_duplicate(items, added)

        await self.before_item_added(added, context)
        document = await self.save_or_let_go(context, saved, [*items, added], added)
        return CommitResult((self.key,), document=document)

    async def commit_edit_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Replace the edited item, while it is saved as the admin's panel showed it,
        keeping the `state` Keiko keeps about it."""
        edited = self.shown_item(context, payload.get("index"))
        replacement = self.item_document(payload["answers"], context.locale)
        state = self.edited_state(edited, replacement)
        if state is not None:
            replacement["state"] = state
        saved, items = await self.saved_list(context)
        position = _position(items, edited)
        self.refuse_duplicate([*items[:position], *items[position + 1 :]], replacement)
        items[position] = replacement

        await self.before_item_replaced(edited, replacement, context)
        document = await self.save_or_let_go(context, saved, items, replacement)
        await self.best_effort(
            self.after_item_replaced(edited, replacement, context), context
        )
        return CommitResult((self.key,), document=document)

    def edited_state(
        self, old: Mapping[str, Any], new: Mapping[str, Any]
    ) -> Mapping[str, Any] | None:
        """The `state` an edited item keeps: the one Keiko kept about the old item."""
        state = old.get("state")
        return state if isinstance(state, Mapping) else None

    async def commit_remove_item(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Drop the items the admin chose, all of them while saved as shown, or none."""
        removed = [
            self.shown_item(context, index) for index in removed_indexes(payload)
        ]
        saved, items = await self.saved_list(context)
        positions = {_position(items, item) for item in removed}
        remaining = [
            item for position, item in enumerate(items) if position not in positions
        ]
        if len(positions) != len(removed) or len(remaining) < kept_items(
            self.composition
        ):
            raise ListChanged(self.key)

        document = await self.save_items(context, saved, remaining)
        for item in removed:
            await self.best_effort(self.after_item_removed(item, context), context)
        return CommitResult((self.key,), document=document)

    def shown_item(self, context: CommitContext, index: Any) -> dict[str, Any]:
        """The item at `index` of the list the admin's panel showed."""
        shown = items_of(context.document, self.composition.key)
        position = -1 if index is None else int(index)
        if not 0 <= position < len(shown):
            raise ListChanged(self.key)
        return shown[position]

    async def saved_document(self, context: CommitContext) -> dict[str, Any]:
        """The document as it is saved now; a feature disabled meanwhile has none."""
        document = await data().guild_cogs.find_cog_by_guild_id(
            context.guild_id, self.key
        )
        if document is None:
            raise ListChanged(self.key)
        return dict(document)

    async def saved_list(
        self, context: CommitContext
    ) -> tuple[Any, list[dict[str, Any]]]:
        """The list as it is saved now: its stored value and its items."""
        key = self.composition.key
        document = await self.saved_document(context)
        return document.get(key), items_of(self.normalized(document), key)

    def refuse_duplicate(
        self, items: Sequence[Mapping[str, Any]], item: Mapping[str, Any]
    ) -> None:
        """Refuse an item whose unique value one of `items` already holds."""
        spec = self.composition.items
        unique = spec.unique_key()
        if not unique:
            return

        wanted = item_values(item).get(unique)
        if any(
            spec.same_item(wanted, item_values(other).get(unique)) for other in items
        ):
            raise DuplicateItem(str(wanted))

    async def save_or_let_go(
        self,
        context: CommitContext,
        saved: Any,
        items: list[dict[str, Any]],
        taken: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Store the list; when it cannot be, let go of what `taken` took outside."""
        try:
            return await self.save_items(context, saved, items)
        except Exception:
            await self.best_effort(self.after_item_removed(taken, context), context)
            raise

    async def save_items(
        self, context: CommitContext, saved: Any, items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Store the list if it is still saved as it was read."""
        stored = {"style": "composition", "values": items}
        return await self.save_value(context, self.composition.key, saved, stored)

    async def save_value(
        self, context: CommitContext, key: str, saved: Any, value: Any
    ) -> dict[str, Any]:
        """Store `value` under `key` while it is saved as read, then drop the cache."""
        written = await data().guild_cogs.update_cog_if_unchanged(
            context.guild_id, self.key, key, saved, value, context.user_id
        )
        if not written:
            raise ListChanged(self.key)

        await to_thread(remove_cog_cache_by_guild, context.guild_id, self.key)
        return {**context.document, key: value}

    async def best_effort(
        self, effect: Awaitable[Result], context: CommitContext
    ) -> Result | None:
        """Run an effect outside the document and hand back what it gave, logging a
        failure instead of raising, None then."""
        try:
            return await effect
        except Exception as error:
            logger.error(
                f"{self.key}: an effect outside the document failed: {error!r}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                context=ErrorContext(
                    flow=f"form_{self.key}",
                    guild_id=context.guild_id,
                    user_id=context.user_id,
                    extra={"session_id": context.session_id},
                ),
                exc_info=True,
            )
            return None

    def in_background(self, effect: Awaitable[object], context: CommitContext) -> None:
        """Start an effect outside the document after a commit, without waiting."""
        task = asyncio.ensure_future(self.best_effort(effect, context))
        self.running.add(task)
        task.add_done_callback(self.running.discard)

    async def commit_pause(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Record the feature as off, keeping its document, while it is still saved."""
        await self.saved_document(context)
        await set_feature_enabled(context.guild_id, self.key, False, context.user_id)
        return CommitResult((self.key,))

    async def commit_unpause(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Record the feature as on again, while its document is still saved."""
        await self.saved_document(context)
        await set_feature_enabled(context.guild_id, self.key, True, context.user_id)
        return CommitResult((self.key,))

    async def commit_disable(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Drop the document while it lists the `items` named, then record it off."""
        shown = payload.get("items")
        if shown is not None:
            _saved, items = await self.saved_list(context)
            if items != list(shown):
                raise ListChanged(self.key)

        dropped = await data().guild_cogs.delete_cog_by_guild_id(
            context.guild_id, self.key
        )
        await to_thread(remove_cog_cache_by_guild, context.guild_id, self.key)
        await self.best_effort(self.after_disable(dropped or {}, context), context)
        return CommitResult((self.key,))

    async def before_item_added(
        self, item: Mapping[str, Any], context: CommitContext
    ) -> None:
        """What a new item needs outside before it is saved; nothing by default."""

    async def before_item_replaced(
        self, old: Mapping[str, Any], new: Mapping[str, Any], context: CommitContext
    ) -> None:
        """What an edited item needs outside before it is saved; nothing by default."""

    async def after_item_replaced(
        self, old: Mapping[str, Any], new: Mapping[str, Any], context: CommitContext
    ) -> None:
        """What the version an edit replaced leaves outside; nothing by default."""

    async def after_item_removed(
        self, item: Mapping[str, Any], context: CommitContext
    ) -> None:
        """What a removed item leaves outside; nothing by default."""

    async def after_disable(
        self, document: Mapping[str, Any], context: CommitContext
    ) -> None:
        """What the dropped document leaves outside; nothing by default."""


def removed_indexes(payload: Mapping[str, Any]) -> list[int]:
    """The positions a removal takes, in the list the admin's screen showed."""
    return [int(index) for index in payload["indexes"]]


class DuplicateItem(Exception):
    """The item to add is already on the list."""


class ListChanged(Exception):
    """The settings are no longer saved as the admin's panel showed them."""


def _position(items: Sequence[Mapping[str, Any]], item: Mapping[str, Any]) -> int:
    for position, saved in enumerate(items):
        if saved == item:
            return position
    raise ListChanged(str(item))


def _unpacked(answers: Mapping[str, Answer]) -> dict[str, Answer]:
    found: dict[str, Answer] = {}
    for key, answer in answers.items():
        if answer.parts:
            found.update({part: Answer(value) for part, value in answer.parts.items()})
            continue
        found[key] = answer
    return found


def _item_at(
    answers: Mapping[str, Answer], key: str, index: int
) -> dict[str, Answer] | None:
    answer = answers.get(key)
    items = list(answer.raw or ()) if answer else []
    if not 0 <= index < len(items) or not isinstance(items[index], Mapping):
        return None
    return {
        name: value if isinstance(value, Answer) else Answer(value)
        for name, value in items[index].items()
    }
