"""Run a decision's effects against Discord, one message per session.

The executor owns the choreography the review named: a screen of the same
flavour is edited in place, a change of flavour sends the new message before
deleting the old one, a modal is always the first answer to its interaction,
and every final state takes the controls off the message.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

import discord

from app import logger
from app.constants import DiscordLimits
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import images, metrics
from app.core.app_commands import feature_path
from app.core.commands import GLOBAL
from app.core.facts import facts
from app.core.i18n import MessageAction
from app.core.manager import change_label
from app.core.utils import discord_time, get_command_display_name, is_guild_admin
from app.forms.discord import views
from app.forms.features.feature import JobDone
from app.forms.form.components import Screen
from app.forms.form.copy import block_texts, text
from app.forms.form.effects import (
    Ack,
    Announce,
    Commit,
    Effect,
    Finalize,
    Notice,
    OpenChild,
    OpenModal,
    Render,
    ResumeChild,
    ResumeParent,
    ReturnToOpener,
    RunAside,
    ShowError,
    Warn,
)
from app.forms.form.form_state import FormSession
from app.ui.embed import (
    CardMessage,
    base_embed,
    error_line,
    is_field_refusal,
    message_card,
    response_embed,
    response_error_card,
    response_error_embed,
    said_by_buttons,
    standard_footer,
)
from app.ui.message_actions import (
    action_items,
    action_row,
    carrying,
    error_items,
)

EDITS = ("edit", "edit_item")
HANDED_BACK = ("enabled", "disabled")
DRAWS = (Render, OpenModal, Ack, Finalize, ShowError, Warn, Notice, Announce)


@dataclass(frozen=True)
class Hold:
    """The controls a click disabled on its own message while the adapter waits."""

    view: Any = None
    items: tuple[Any, ...] = ()


Answered = tuple[Literal["in_time", "deferred", "failed"], BaseException | None]


class Answering:
    """The one first answer of an interaction, shared by its handler and its clock."""

    def __init__(self, interaction: discord.Interaction) -> None:
        self.interaction = interaction
        self.clock: asyncio.Task[Answered] | None = None
        self.held = Hold()
        self._lock = asyncio.Lock()

    async def first(self, answer: Callable[[], Awaitable[Any]]) -> bool:
        """Give `answer` as the first answer unless one was given; True when it was."""
        async with self._lock:
            # discord.py sets is_done() only once the answer's round trip returns.
            if self.interaction.response.is_done():
                return False
            await answer()
            metrics.record_first_answer(self.interaction)
            return True

    def start_clock(self) -> None:
        """Defer the interaction when nothing answered it before Discord's deadline."""
        self.clock = asyncio.ensure_future(self._defer_if_late())

    async def hand_over(self) -> None:
        """Stop the clock, for a handler that gives the first answer itself."""
        async with self._lock:
            self.stop()

    def stop(self) -> None:
        """Stop the clock."""
        if self.clock is not None:
            self.clock.cancel()

    def outcome(self) -> Answered:
        """How the interaction was answered: in time, deferred by the clock, failed."""
        clock = self.clock
        if (
            clock is not None
            and clock.done()
            and not clock.cancelled()
            and clock.exception() is None
        ):
            return clock.result()
        return "in_time", None

    async def _defer_if_late(self) -> Answered:
        await asyncio.sleep(view_constants.DEFER_AFTER_SECONDS)
        try:
            deferred = await self.first(
                lambda: self.interaction.response.defer(ephemeral=True)
            )
        except discord.HTTPException as error:
            logger.warn(
                f"Could not answer in time: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )
            return "failed", error
        return ("deferred", None) if deferred else ("in_time", None)


@dataclass(frozen=True)
class Closing:
    """The card a session closed on, its button under it, drawn again as the work
    its save asked for ends: what each job did at the end of its sentence, and the
    line of each one that failed above its footer."""

    title: str
    description: str
    footer: str
    opener: Any = None
    done: Callable[[str], str] | None = None
    locale: str = "en-us"
    about: str = ""

    def view(
        self,
        clauses: Sequence[str] = (),
        notes: Sequence[str] = (),
        actions: Sequence[MessageAction] = (),
    ) -> discord.ui.LayoutView:
        """The card, drawn as the design catalog's activation, its sentence ending
        with `clauses`, `notes` above its footer, and its button, then the buttons
        the notes name."""
        described = (
            self.done(" ".join(clauses))
            if clauses and self.done is not None
            else self.description
        )
        footer = "" if said_by_buttons(actions) else self.footer
        card = message_card("activation", self.title, described, footer, notes=notes)
        opener = [] if self.opener is None else [self.opener]
        named = action_items(actions, self.locale, admin=True, about=self.about)
        return CardMessage(card, *action_row([*opener, *named]))


@dataclass
class Surface:
    """The message a session draws on, and how it was sent."""

    message: Any = None
    message_id: int | None = None
    is_layout: bool = False
    view: Any = None
    embed: discord.Embed | None = None
    replace_next: bool = False
    webhook: discord.Webhook | None = None
    touched_at: float | None = None
    files: tuple[images.Asset, ...] = ()
    closing: Closing | None = None
    closing_id: int | None = None
    clauses: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    actions: tuple[MessageAction, ...] = ()


@dataclass
class Outcome:
    """What running one effect reported."""

    effect: str
    succeeded: bool
    duration_ms: int
    error: str | None = None
    reported: bool = False


class EffectFailed(Exception):
    """An effect failure already logged by the run it happened in."""

    def __init__(self, error: Exception) -> None:
        super().__init__(repr(error))
        self.error = error


AsideRunner = Callable[[discord.Interaction, str, FormSession, str], Awaitable[None]]
CommitRunner = Callable[
    [discord.Interaction, str, Mapping[str, Any], FormSession], Awaitable[None]
]
Continue = Callable[[discord.Interaction, FormSession, Any], Awaitable[None]]
Ending = Callable[[str], Awaitable[discord.ui.LayoutView]]
Back = Callable[[], Awaitable[discord.ui.LayoutView]]


@dataclass
class Executor:
    """Runs effects for one interaction, reporting each outcome."""

    interaction: discord.Interaction
    session: FormSession
    surface: Surface
    dispatcher: views.Dispatcher
    locale: str
    key: str
    commit: CommitRunner
    aside: AsideRunner
    continue_with: Continue
    answering: Answering
    ending: Ending | None = None
    back: Back | None = None
    outcomes: list[Outcome] = field(default_factory=list)

    async def run(self, effects: tuple[Effect, ...]) -> None:
        """Execute every effect, a modal first: it must be the interaction's answer."""
        self.surface.webhook = self.interaction.followup
        self.surface.touched_at = time.monotonic()
        ordered = sorted(effects, key=lambda effect: not isinstance(effect, OpenModal))
        for effect in ordered:
            name = type(effect).__name__
            started = time.monotonic()

            try:
                await self._execute(effect)
                self.outcomes.append(Outcome(name, True, _ms(started)))
            except EffectFailed as failed:
                self.outcomes.append(
                    Outcome(name, False, _ms(started), str(failed), reported=True)
                )
                raise
            except Exception as error:
                self.outcomes.append(Outcome(name, False, _ms(started), repr(error)))
                raise

    async def _execute(self, effect: Effect) -> None:
        if isinstance(effect, ReturnToOpener):
            await _bounded(self.return_to_opener())
        elif isinstance(effect, (OpenChild, ResumeParent, ResumeChild)):
            await self.continue_with(self.interaction, self.session, effect)
        elif isinstance(effect, Commit):
            if effect.kind in EDITS and not effect.quiet:
                await _bounded(
                    self.answering.first(
                        lambda: self.response.defer(thinking=True, ephemeral=True)
                    )
                )
            await self.commit(
                self.interaction, effect.kind, effect.payload, self.session
            )
        elif isinstance(effect, RunAside):
            await self.aside(self.interaction, effect.name, self.session, effect.target)
        else:
            await _bounded(self._draw(effect))

    async def _draw(self, effect: Effect) -> None:
        if isinstance(effect, Render):
            await self.render(effect.screen)
        elif isinstance(effect, OpenModal):
            await self.open_modal(effect)
        elif isinstance(effect, Finalize):
            await self.finalize(effect.kind)
        elif isinstance(effect, Ack):
            await self.ack()
        else:
            await self._tell(effect)

    async def _tell(self, effect: Effect) -> None:
        if isinstance(effect, ShowError):
            await self.show_error(effect)
        elif isinstance(effect, Warn):
            await self.warn(effect)
        elif isinstance(effect, Notice):
            await self.notice(effect.key)
        elif isinstance(effect, Announce):
            await self.announce(effect.kind)

    @property
    def response(self) -> Any:
        """The interaction's first answer."""
        return self.interaction.response

    @property
    def followup(self) -> Any:
        """The interaction's webhook, for everything after the first answer."""
        return self.interaction.followup

    def _ids(self) -> views.Ids:
        return views.Ids(self.session.id, self.session.revision, self.session.cursor)

    async def ack(self) -> None:
        """Acknowledge without changing the screen."""
        await self.answering.first(self.response.defer)

    def _on_own_message(self) -> bool:
        message = self.interaction.message
        return message is not None and message.id == self.surface.message_id

    async def _send(self, **payload: Any) -> Any:
        answered: list[Any] = []

        async def send() -> None:
            answered.append(await self.response.send_message(ephemeral=True, **payload))

        if await self.answering.first(send):
            sent = getattr(answered[0], "resource", None)
            return (
                sent if sent is not None else await self.interaction.original_response()
            )

        delete_after = payload.pop("delete_after", None)
        message = await self.followup.send(ephemeral=True, wait=True, **payload)
        if delete_after is not None:
            await message.delete(delay=delete_after)
        return message

    async def _edit(self, **payload: Any) -> None:
        if self._on_own_message() and await self.answering.first(
            lambda: self.response.edit_message(**payload)
        ):
            return
        await self.ack()
        await self.followup.edit_message(self.surface.message_id, **payload)

    async def _delete(self, message_id: int | None) -> None:
        if message_id is None:
            return
        try:
            await self.followup.delete_message(message_id)
        except discord.HTTPException as error:
            logger.warn(
                f"Could not remove the previous message: "
                f"{type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )

    async def _replace(self, **payload: Any) -> None:
        """Send the new screen, then remove the one it replaces."""
        old = self.surface.message_id
        await self.ack()
        message = await self.followup.send(ephemeral=True, wait=True, **payload)
        self._own(message)
        await self._delete(old)

    def _own(self, message: Any) -> None:
        self.surface.message = message
        self.surface.message_id = message.id

    def _payload(
        self, screen: Screen, links: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        if screen.is_layout:
            view = views.layout_of(screen, self._ids(), self.dispatcher, links)
            return {"view": view}

        return {
            "embed": views.embed_of(screen),
            "view": views.view_of(screen, self._ids(), self.dispatcher),
        }

    async def render(self, screen: Screen) -> None:
        """First send, then edit in place, and replace when the flavour changes; the
        frame's pictures are drawn from the links Keiko keeps uploaded, a picture it
        keeps none for is a file of the message, uploaded by a new message and by an
        edit only when the message does not carry it already, an empty list dropping
        the ones the last screen sent."""
        links = _links(screen)
        payload = self._payload(screen, links)
        files = views.attached_files(screen, links) if screen.is_layout else ()
        uploads = [attached.file() for attached in files]
        if self.surface.message_id is None:
            self._own(await self._send(**payload, **_sent(uploads)))
        elif screen.is_layout != self.surface.is_layout or self.surface.replace_next:
            await self._replace(**payload, **_sent(uploads))
        else:
            if files != self.surface.files:
                payload["attachments"] = uploads
            await self._edit(**payload)

        self.surface.view, self.surface.embed = payload["view"], payload.get("embed")
        self.surface.is_layout = screen.is_layout
        self.surface.files = files
        self.surface.replace_next = False

    async def hand_back(self, view: discord.ui.LayoutView) -> None:
        """Give the message back to whoever opened the session, drawn with `view`,
        without the files the setup's screens sent."""
        if self.surface.is_layout and self.surface.message_id is not None:
            dropped: dict[str, Any] = {"attachments": []} if self.surface.files else {}
            await self._edit(view=view, **dropped)
        else:
            await self._replace(view=view)
        self.surface.view, self.surface.embed = None, None
        self.surface.is_layout = True
        self.surface.files = ()

    async def return_to_opener(self) -> None:
        """Draw what the opener's `back` returns on the session's message."""
        assert self.back is not None
        await self.hand_back(await self.back())

    async def open_modal(self, effect: OpenModal) -> None:
        """Open the modal as the interaction's first answer."""
        modal = views.modal_of(
            effect.screen, self._ids(), self.dispatcher, effect.action, effect.arg
        )
        if not await self.answering.first(lambda: self.response.send_modal(modal)):
            raise EffectFailed(
                RuntimeError("a modal cannot follow an answered interaction")
            )

    async def show_error(self, effect: ShowError) -> None:
        """An ephemeral error: a warning card, the plain line of an error block that
        declares a field refusal, or a red embed."""
        payload: dict[str, Any]
        items: list[discord.ui.Item[Any]] = []
        if effect.warning:
            told = facts(GLOBAL, **effect.args)
            card = response_error_card(
                effect.key, self.locale, facts=told, warning=True
            )
            payload = {"view": CardMessage(card)}
        else:
            items = error_items(
                effect.key, self.locale, admin=self._by_admin(), about=self.about()
            )
            told = facts(GLOBAL, **effect.args)
            shown = (
                {"content": error_line(effect.key, self.locale, facts=told)}
                if is_field_refusal(effect.key)
                else {
                    "embed": response_error_embed(effect.key, self.locale, facts=told)
                }
            )
            payload = {**shown, **carrying(items)}
        if effect.delete_after is not None:
            payload["delete_after"] = (
                max(effect.delete_after, view_constants.ACTION_REFUSAL_SECONDS)
                if items
                else effect.delete_after
            )
        await self._send(**payload)

    def about(self) -> str:
        """The command a report from this session's messages names, in English, as
        the report's command select values it."""
        return feature_path(self.interaction.client, self.key)

    def _by_admin(self) -> bool:
        return is_guild_admin(self.interaction.user)

    async def warn(self, effect: Warn) -> None:
        """An ephemeral warning embed, in the colour of its block's tone."""
        values = facts(GLOBAL, **effect.values)
        await self._send(embed=response_embed(effect.block, self.locale, facts=values))

    async def notice(self, key: str) -> None:
        """A short self-deleting note, for a click that changed nothing."""
        await self._send(
            content=text(f"texts.notices.{key}", self.locale),
            delete_after=view_constants.ACTION_NOTICE_SECONDS,
        )

    async def announce(self, kind: str) -> None:
        """A change's own message beside the screen it redrew, dated by the click."""
        interaction = self.interaction
        embed = response_embed(
            f"commands.responses.{kind}",
            self.locale,
            facts=facts(
                GLOBAL,
                command_name=get_command_display_name(
                    interaction.client, self.key, interaction.locale
                ),
                feature=change_label(self.key, self.locale),
                date=discord_time(interaction.created_at),
                user=interaction.user.mention,
            ),
        )
        await self._send(embed=embed, delete_after=view_constants.ACTION_NOTICE_SECONDS)

    async def _strip_controls(self) -> None:
        if self.surface.is_layout and self.surface.view is not None:
            finalized = views.finalized_layout(self.surface.view)
            await self._edit(view=finalized)
        else:
            await self._edit(view=None)
        self.surface.view = None

    def _event_copy(self, kind: str) -> Callable[[str], Mapping[str, str]]:
        interaction = self.interaction
        message = interaction.message
        when = (
            (message.edited_at or message.created_at)
            if message is not None
            else discord.utils.utcnow()
        )
        values = facts(
            GLOBAL,
            command_name=get_command_display_name(
                interaction.client, self.key, interaction.locale
            ),
            feature=change_label(self.key, self.locale),
            date=discord_time(when),
            user=interaction.user.mention,
        )

        def worded(done: str) -> Mapping[str, str]:
            told = {**values, **facts(GLOBAL, jobs_done=done)}
            return block_texts(f"commands.responses.{kind}", told, self.locale)

        return worded

    async def finalize(self, kind: str) -> None:
        """The final state of the session, controls gone."""
        if kind in ("expired", "closed"):
            await self._close_with(kind)
            return
        if kind == "preview":
            await self._strip_controls()
            return
        if kind in ("error", "duplicate"):
            error_key = "item_already_registered" if kind == "duplicate" else "generic"
            card = response_error_card(error_key, self.locale)
            items = error_items(
                error_key, self.locale, admin=self._by_admin(), about=self.about()
            )
            await self._final(CardMessage(card, *action_row(items)))
            return

        worded = self._event_copy(kind)
        copy = worded("")
        label = text("buttons.open_panel.label", self.locale)
        opener = (
            views.panel_button(self.key, self._ids(), label)
            if kind == "enabled" and self.ending is None
            else None
        )
        closing = Closing(
            copy["title"],
            copy["description"],
            standard_footer(self.locale),
            opener,
            lambda done: worded(done)["description"],
            self.locale,
            self.about(),
        )
        if self.ending is not None and kind in HANDED_BACK:
            await self.hand_back(await self.ending(kind))
            told = await self._send(view=closing.view())
            self.surface.closing, self.surface.closing_id = closing, told.id
            return
        await self._final(closing.view())
        self.surface.closing = closing
        self.surface.closing_id = self.surface.message_id

    async def _final(self, view: discord.ui.LayoutView) -> None:
        surface = self.surface
        if surface.message_id is None or not surface.is_layout or surface.replace_next:
            await self._replace(view=view)
        else:
            await self._edit(
                view=view, **({"attachments": []} if surface.files else {})
            )
        surface.is_layout = True
        surface.view, surface.embed = None, None
        surface.files = ()
        surface.replace_next = False

    async def _close_with(self, key: str) -> None:
        reopen = self.key if key == "expired" else None
        payload = closed_payload(self.surface, key, self.locale, reopen, self._ids())
        await self._edit(**payload)
        self.surface.view = None


async def hold(surface: Surface, answering: Answering) -> None:
    """Answer first by disabling the controls of the message clicked, else defer."""
    interaction = answering.interaction
    message = interaction.message
    if message is None or message.id != surface.message_id or surface.view is None:
        await answering.first(interaction.response.defer)
        return
    view = surface.view
    items = views.disable(view)

    if await answering.first(lambda: interaction.response.edit_message(view=view)):
        answering.held = Hold(view, items)
        return
    views.enable(items)


async def tell_done(surface: Surface, interaction: Any, done: JobDone) -> None:
    """Tell what a piece of work the setup's save asked for did on the card the
    session closed on, edited in place: its clause once at the end of the card's
    sentence, its failure on a line of its own; a message of its own when the
    session closed on none."""
    closing = surface.closing
    if closing is None or surface.closing_id is None:
        await interaction.followup.send(
            content=done.failure or done.clause, ephemeral=True
        )
        return

    if done.clause and done.clause not in surface.clauses:
        surface.clauses = (*surface.clauses, done.clause)
    if done.failure:
        surface.notes = (*surface.notes, done.failure)
        surface.actions = tuple(dict.fromkeys((*surface.actions, *done.actions)))
    await interaction.followup.edit_message(
        surface.closing_id,
        view=closing.view(surface.clauses, surface.notes, surface.actions),
    )


async def draw_over(surface: Surface, answering: Answering, view: Any) -> None:
    """Draw `view`, a screen the session does not decide (a question its save left),
    over the session's message, without the files that message carried."""
    interaction = answering.interaction
    message, drawn_on = interaction.message, surface.message_id
    dropped: dict[str, Any] = {"attachments": []} if surface.files else {}
    on_it = message is not None and message.id == drawn_on

    if drawn_on is None:
        await answering.first(interaction.response.defer)
        sent = await interaction.followup.send(view=view, ephemeral=True, wait=True)
        surface.message, surface.message_id = sent, sent.id
    elif not (
        on_it
        and await answering.first(
            lambda: interaction.response.edit_message(view=view, **dropped)
        )
    ):
        await answering.first(interaction.response.defer)
        await interaction.followup.edit_message(drawn_on, view=view, **dropped)
    surface.view, surface.embed = view, None
    surface.is_layout, surface.files = True, ()


async def release(surface: Surface, answering: Answering) -> None:
    """Give the controls back when nothing was drawn over the message they disabled."""
    held = answering.held
    answering.held = Hold()
    if not held.items or surface.view is not held.view or surface.message_id is None:
        return
    views.enable(held.items)
    try:
        await answering.interaction.followup.edit_message(
            surface.message_id, view=held.view
        )
    except discord.HTTPException as error:
        logger.warn(
            f"Could not enable a form message again: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )


def closed_payload(
    surface: Surface,
    key: str,
    locale: str,
    reopen: str | None = None,
    ids: views.Ids | None = None,
) -> dict[str, Any]:
    """The message as it looks once its session closed: its notice and no control
    but the button that opens the feature `reopen` names again."""
    notice = text(f"texts.notices.{key}", locale)
    button = None
    if reopen and ids is not None:
        label = text("buttons.reopen.label", locale)
        button = views.reopen_button(reopen, ids, label)

    if surface.is_layout and surface.view is not None:
        view = views.finalized_layout(surface.view)
        container = cast(Any, view.children[0]) if view.children else None

        if container is not None:
            container.add_item(discord.ui.TextDisplay(notice))
        if button is not None:
            # discord.py unregisters a dynamic item's route when its view times out.
            view.timeout = None
            view.add_item(discord.ui.ActionRow(button))
        return {"view": view}
    embed = surface.embed or base_embed("", "")
    embed.description = f"{embed.description or ''}\n\n{notice}".strip()
    if button is None:
        return {"embed": embed, "view": None}
    view_with_button = discord.ui.View(timeout=None)
    view_with_button.add_item(button)
    return {"embed": embed, "view": view_with_button}


def draws_only(effects: tuple[Effect, ...]) -> bool:
    """Whether running `effects` changes nothing but what the admin is shown."""
    return all(isinstance(effect, DRAWS) for effect in effects)


def _sent(uploads: list[discord.File]) -> dict[str, Any]:
    return {"files": uploads} if uploads else {}


def message_surface(message: Any) -> Surface:
    """What a message draws, read back from Discord for a session no longer held."""
    layout = bool(message.flags.components_v2)
    view = discord.ui.LayoutView.from_message(message, timeout=None) if layout else None
    embed = message.embeds[0] if message.embeds else None
    return Surface(message, message.id, layout, view, embed)


async def expire_surface(
    surface: Surface, locale: str, feature: str = "", ids: views.Ids | None = None
) -> None:
    """Close the message of a session that expired, while Discord still allows it."""
    if surface.message_id is None or surface.view is None:
        return
    age = time.monotonic() - (surface.touched_at or 0.0)
    if surface.webhook is None or age >= DiscordLimits.INTERACTION_TOKEN_SECONDS:
        return
    try:
        payload = closed_payload(surface, "expired", locale, feature, ids)
        await surface.webhook.edit_message(surface.message_id, **payload)
    except discord.HTTPException as error:
        logger.warn(
            f"Could not expire a form message: {type(error).__name__}: {error}",
            log_type=logconstants.COMMAND_WARN_TYPE,
        )
    surface.view = None


def _links(screen: Screen) -> dict[str, str]:
    if not screen.is_layout:
        return {}

    links: dict[str, str] = {}
    for picture in views.framed_pictures(screen):
        link = images.shelved(picture.key)
        if link:
            links[picture.key] = link
        else:
            images.shelve_later(picture)
    return links


async def _bounded(calls: Awaitable[Any]) -> Any:
    return await asyncio.wait_for(calls, view_constants.DISCORD_CALL_SECONDS)


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
