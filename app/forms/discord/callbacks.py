"""Where cogs and buttons enter the platform, and where every click comes back.

`open_feature` is what /configurar and every button that opens a feature call: it
asks the feature what is saved, opens a setup or a manage session, and draws the
first screen. `handle` is the single callback of every component the renderer
built: decode, lock, prefetch, decide, run.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

import discord

from app import logger
from app.constants import Commands as commands_constants
from app.constants import DBConfigs, DiscordLimits
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, app_emojis, design, i18n, images, members, metrics
from app.core.app_commands import english_path
from app.core.commands import GLOBAL
from app.core.emoji import ServerEmoji
from app.core.facts import facts, owner_of
from app.core.servers import (
    has_premium,
    interaction_language,
    may_configure,
    server_settings,
)
from app.core.threads import to_thread
from app.core.trace import trace_scope
from app.core.utils import (
    get_command_by_key,
    get_command_display_name,
    is_guild_admin,
    speak,
)
from app.forms.discord import observability
from app.forms.discord.interactions import OPENERS, ComponentId, decode, to_event
from app.forms.discord.transitions import (
    Answering,
    Back,
    EffectFailed,
    Ending,
    Executor,
    Surface,
    closed_payload,
    draw_over,
    draws_only,
    expire_surface,
    hold,
    message_surface,
    release,
    tell_done,
)
from app.forms.discord.views import (
    Dispatcher,
    Ids,
    PendingUpload,
    setup_pictures,
    walk,
)
from app.forms.features import feature_for, feature_keys
from app.forms.features.feature import (
    AsideAction,
    CommitContext,
    DuplicateItem,
    FeatureModule,
    FollowUp,
    JobDone,
    ListChanged,
    OpenContext,
    Opened,
)
from app.forms.form import events, manager
from app.forms.form.actions.action import Context
from app.forms.form.components import Card, Gallery
from app.forms.form.copy import text
from app.forms.form.effects import (
    OpenChild,
    Render,
    ResumeChild,
    ResumeParent,
)
from app.forms.form.form import Decision, decide, setup_step, shown_answers
from app.forms.form.form_state import (
    FormSession,
    InMemorySessionStore,
    Manage,
    Origin,
    Setup,
    Status,
    feature_of,
    new_session,
)
from app.forms.form.form_yaml import registry
from app.forms.form.lookups import Lookup, lookup_for, pictured_lookups
from app.ui.embed import (
    Response,
    card_pictures,
    response_card,
    response_embed,
    response_error_embed,
)
from app.ui.message_actions import refuse_member, said


@dataclass
class Session:
    """Everything the adapter keeps beside a session: feature, document, message."""

    feature: FeatureModule
    opened: Opened
    surface: Surface
    source: str
    command_name: str
    guild: Any
    member: Any
    is_admin: bool = False
    command_label: str = ""
    friction: observability.Friction = field(default_factory=observability.Friction)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    cooldowns: dict[str, float] = field(default_factory=dict)
    previews: asyncio.Task[Mapping[str, str]] | None = None
    draw_previews: asyncio.Event = field(default_factory=asyncio.Event)
    drawn_from: tuple[str, ...] | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)
    ending: Ending | None = None
    back: Back | None = None

    async def ready_previews(
        self, wait: bool, budget: float = view_constants.PREVIEW_WAIT_SECONDS
    ) -> Mapping[str, str]:
        """The previews drawn in the background, waiting for them when `wait`.

        The wait is taken while this session's lock is held, so it is always
        bounded; a drawing that outlasts its budget keeps going for the next
        screen to pick up.
        """
        if self.previews is None:
            return self.opened.previews

        if not self.previews.done() and not wait:
            return {}

        self.draw_previews.set()

        try:
            return dict(await asyncio.wait_for(asyncio.shield(self.previews), budget))
        except (Exception, asyncio.TimeoutError):
            return {}

    def previews_pending(self) -> bool:
        """Whether the previews are still being drawn in the background."""
        return self.previews is not None and not self.previews.done()

    def forget(self) -> None:
        """Stop what still runs for this session."""
        if self.previews is not None and not self.previews.done():
            self.previews.cancel()


Asked = tuple[FollowUp, AsideAction]


@dataclass
class Asking:
    """The questions a setup's save left, asked one at a time over the setup's own
    message before it ends there, and the ones answered yes so far."""

    session: FormSession
    saved: events.Event
    pending: list[Asked]
    said_yes: list[Asked] = field(default_factory=list)
    clicked: discord.Interaction | None = None


class MemberPictures(Mapping[str, str]):
    """Each member's picture by id: the ones found for this screen, else a cache's."""

    def __init__(self, guild: Any, found: Mapping[str, str] | None = None) -> None:
        self.guild = guild
        self.found = dict(found or {})

    def __getitem__(self, member_id: str) -> str:
        if member_id in self.found:
            return self.found[member_id]

        member = members.known(self.guild, member_id)
        if member is None:
            raise KeyError(member_id)
        return str(member.display_avatar.url)

    def __iter__(self) -> Iterator[str]:
        return iter(sorted({*self.found, *members.known_ids(self.guild)}))

    def __len__(self) -> int:
        return sum(1 for _ in self)


def server_emojis(guild: Any) -> tuple[ServerEmoji, ...]:
    """The server's own emojis, each with whether Keiko can use it there."""
    return tuple(
        ServerEmoji(
            str(emoji.id), emoji.name, bool(emoji.animated), bool(emoji.is_usable())
        )
        for emoji in getattr(guild, "emojis", None) or ()
    )


def server_names(guild: Any) -> dict[str, str]:
    """The name of each of the server's roles and text channels, by id."""
    held = [
        *(getattr(guild, "roles", None) or ()),
        *(getattr(guild, "text_channels", None) or ()),
    ]
    return {str(item.id): str(item.name) for item in held}


async def pictures_for(guild: Any, member_ids: Sequence[str]) -> MemberPictures:
    """The pictures of `member_ids`, from the API for a member no cache holds."""
    found = await asyncio.gather(
        *(members.find(guild, member_id) for member_id in member_ids)
    )
    pictures = {
        member_id: str(member.display_avatar.url)
        for member_id, member in zip(member_ids, found)
        if member is not None
    }
    return MemberPictures(guild, pictures)


Place = tuple[str, str]
"""Where an account was looked up: the server and the form."""


class KeptAccounts:
    """What a feature's lookup found for an account, by server and form, service and
    value, kept a while and `DBConfigs.ACCOUNT_LOOKUP_SIZE` at most, the least
    recently read going first."""

    def __init__(self) -> None:
        self._kept: OrderedDict[
            tuple[Place, str, str], tuple[float, Mapping[str, Any]]
        ] = OrderedDict()
        self._by_place: dict[Place, dict[tuple[Place, str, str], None]] = {}

    def __len__(self) -> int:
        """How many answers are kept."""
        return len(self._kept)

    def get(self, place: Place, service: str, value: str) -> Mapping[str, Any] | None:
        """The answer kept for the value, None once it expired or was never kept."""
        key = (place, service, value.lower())
        held = self._kept.get(key)
        if held is None or held[0] <= time.monotonic():
            return None

        self._kept.move_to_end(key)
        return held[1]

    def kept_for(self, place: Place) -> dict[str, dict[str, Mapping[str, Any]]]:
        """Every answer still kept for the server's form, by value then service."""
        now = time.monotonic()
        found: dict[str, dict[str, Mapping[str, Any]]] = {}
        for key in self._by_place.get(place, {}):
            until, answer = self._kept[key]
            if until > now:
                found.setdefault(key[2], {})[key[1]] = answer
        return found

    def keep(
        self, place: Place, service: str, value: str, answer: Mapping[str, Any]
    ) -> None:
        """Keep the answer for `DBConfigs.ACCOUNT_LOOKUP_SECONDS`, dropping the least
        recently read past the size."""
        key = (place, service, value.lower())
        self._kept[key] = (time.monotonic() + DBConfigs.ACCOUNT_LOOKUP_SECONDS, answer)
        self._kept.move_to_end(key)
        self._by_place.setdefault(place, {})[key] = None
        while len(self._kept) > DBConfigs.ACCOUNT_LOOKUP_SIZE:
            self._forget(next(iter(self._kept)))

    def drop_expired(self, now: float | None = None) -> None:
        """Forget every answer kept past its time."""
        moment = time.monotonic() if now is None else now
        for key in [key for key, (until, _) in self._kept.items() if until <= moment]:
            self._forget(key)

    def clear(self) -> None:
        """Forget every answer."""
        self._kept.clear()
        self._by_place.clear()

    def _forget(self, key: tuple[Place, str, str]) -> None:
        del self._kept[key]
        place = self._by_place[key[0]]
        del place[key]
        if not place:
            del self._by_place[key[0]]


class Runtime:
    """The sessions of this process and what the adapter knows about each."""

    def __init__(self) -> None:
        self.store = InMemorySessionStore()
        self.sessions: dict[str, Session] = {}
        self.answering: dict[int, Answering] = {}
        self.claimed: dict[int, float] = {}
        self.accounts = KeptAccounts()
        self.dispatcher = Dispatcher(self.handle)

    def reset(self) -> None:
        """Forget every session (tests)."""
        for state in self.sessions.values():
            state.forget()
        self.store = InMemorySessionStore()
        self.sessions.clear()
        self.claimed.clear()
        self.accounts.clear()

    async def open_feature(
        self,
        interaction: discord.Interaction,
        key: str,
        source: str | None = None,
        ending: Ending | None = None,
        back: Back | None = None,
    ) -> None:
        """Open `key` as its setup or its manager."""
        locale = await interaction_language(interaction)
        guild = interaction.guild
        member = interaction.user
        guild_id = str(getattr(guild, "id", interaction.guild_id))
        opening = Opening(key, source, ending, back)

        with metrics.counting_discord_requests():
            answering = self._clocked(interaction)
            try:
                await self._open(interaction, opening, locale, guild, member, guild_id)
            finally:
                self._unclocked(answering)

        metrics.record_interaction(*answering.outcome())

    async def _open(
        self,
        interaction: discord.Interaction,
        opening: Opening,
        locale: str,
        guild: Any,
        member: Any,
        guild_id: str,
    ) -> None:
        key = opening.key
        feature = feature_for(key)
        settings = await server_settings(guild_id)
        prefix = str(settings[commands_constants.SERVER_PREFIX_KEY])
        opened = await feature.open(
            OpenContext(
                guild_id, str(interaction.user.id), locale, guild, member, prefix
            )
        )

        if opened.refusal:
            embed = response_error_embed(opened.refusal, locale)
            await _answer_with(self._answering(interaction), embed)
            return

        definition = registry.get(key)
        mode = Manage() if opened.document is not None else Setup()
        back = opening.back
        launched = (opening.ending or back) is not None
        origin = Origin(guild_id, str(interaction.user.id), locale)
        session = new_session(
            (definition.key, definition.version),
            mode,
            origin,
            ttl_seconds=view_constants.LONG_TIMEOUT_SECONDS,
        )
        self.store.create(session)
        analytics.taken_by_session(interaction)
        self.sessions[session.id] = Session(
            feature=feature,
            opened=opened,
            surface=_surface(interaction) if launched else Surface(),
            source=opening.source or analytics.resolve_source(interaction),
            command_name=_command_label(interaction, key),
            guild=guild,
            member=member,
            is_admin=is_guild_admin(member),
            command_label=get_command_display_name(
                interaction.client, key, interaction.locale
            ),
            settings=settings,
            ending=opening.ending,
            back=back,
        )
        state = self.sessions[session.id]

        if opened.pending_previews is not None:
            state.previews = asyncio.ensure_future(
                _drawn_once(state.draw_previews, opened.pending_previews)
            )
        observability.open_journey(
            session,
            english_path(getattr(interaction, "command", None)) or state.command_name,
            state.source,
            state.is_admin,
        )
        try:
            await self._apply(interaction, session, events.Started(str(interaction.id)))
        except EffectFailed as failed:
            raise failed.error from None
        finally:
            state.draw_previews.set()

    async def handle(
        self, interaction: discord.Interaction, custom_id: str, payload: Any
    ) -> None:
        """The callback of every component: decode, lock, decide, run."""
        component = decode(custom_id)
        if component is None:
            return

        if component.action in OPENERS:
            source = OPENERS[component.action]
            await self.reopen(interaction, component.arg or "", source)
            return

        if self._claim(interaction):
            await self._handle_claimed(interaction, component, payload)

    async def late(self, interaction: discord.Interaction, custom_id: str) -> None:
        """A control or modal reached by its custom id alone: the expired message on
        it when its form is over, nothing while a live view still answers it."""
        component = decode(custom_id)
        if component is None or component.action in OPENERS:
            return

        session = self.store.get(component.session_id)
        if self._over(session) and self._claim(interaction):
            await self._expired(interaction, component)

    def _claim(self, interaction: discord.Interaction) -> bool:
        now = time.monotonic()
        while self.claimed:
            older, claimed_at = next(iter(self.claimed.items()))
            if now - claimed_at < DiscordLimits.INTERACTION_TOKEN_SECONDS:
                break
            del self.claimed[older]
        if interaction.id in self.claimed:
            return False

        self.claimed[interaction.id] = now
        return True

    def _over(self, session: FormSession | None) -> bool:
        if session is None or session.status is Status.EXPIRED:
            return True
        return not session.is_closed and self._due(session, _now())

    async def _handle_claimed(
        self, interaction: discord.Interaction, component: ComponentId, payload: Any
    ) -> None:
        session = self.store.get(component.session_id)
        if session is None:
            await self._expired(interaction, component)
            return

        state = self.sessions[session.id]
        speak(interaction, session.origin.locale)
        with metrics.counting_discord_requests():
            answering = self._clocked(interaction)
            try:
                await self._handle_locked(
                    interaction, component, session, payload, state
                )
            except EffectFailed as failed:
                metrics.record_interaction("failed", failed.error)
                return
            except Exception as error:
                metrics.record_interaction("failed", error)
                raise
            finally:
                self._unclocked(answering)

        metrics.record_interaction(*answering.outcome())

    async def reopen(
        self, interaction: discord.Interaction, key: str, source: str = "expired_button"
    ) -> None:
        """Open `key` from the button of its expired message or of its activation,
        for whoever may configure Keiko, counted under `source`."""
        if key not in feature_keys():
            locale = await interaction_language(interaction)
            notice = text("texts.notices.closed", locale)
            await interaction.response.send_message(content=notice, ephemeral=True)
            return

        if not await may_configure(interaction):
            await refuse_member(interaction, key)
            return

        await run_feature_command(interaction, key, source)

    def _clocked(self, interaction: discord.Interaction) -> Answering:
        answering = Answering(interaction)
        answering.start_clock()
        self.answering[interaction.id] = answering
        return answering

    def _unclocked(self, answering: Answering) -> None:
        answering.stop()
        self.answering.pop(answering.interaction.id, None)

    def _answering(self, interaction: discord.Interaction) -> Answering:
        return self.answering.get(interaction.id) or Answering(interaction)

    async def _handle_locked(
        self,
        interaction: discord.Interaction,
        component: ComponentId,
        session: FormSession,
        payload: Any,
        state: Session,
    ) -> None:
        async with state.lock:
            current = self.store.get(session.id) or session
            if not current.is_closed and self._due(current, _now()):
                await self._apply(
                    interaction, current, events.Expired(f"expire:{interaction.id}")
                )
                return

            awaiting = current.awaiting or ""
            section = awaiting if awaiting.startswith("section:") else None
            try:
                if isinstance(payload, PendingUpload):
                    await self._hold(interaction, state)
                    payload = await payload.resolved()
                event = to_event(
                    interaction, component, payload, current.cursor, section
                )
                await self._apply(interaction, current, event, clicked=True)
            finally:
                await release(state.surface, self._answering(interaction))

    async def _expired(
        self, interaction: discord.Interaction, component: ComponentId
    ) -> None:
        locale = await interaction_language(interaction)
        feature = feature_of(component.session_id)
        reopen = feature if feature in feature_keys() else None
        notice = "expired" if reopen else "closed"
        message = interaction.message
        surface = message_surface(message) if message is not None else Surface()
        ids = Ids(component.session_id, component.revision)
        payload = closed_payload(surface, notice, locale, reopen, ids)

        try:
            if message is None:
                await interaction.response.send_message(ephemeral=True, **payload)
            else:
                await interaction.response.edit_message(**payload)
        except discord.HTTPException as error:
            metrics.record_interaction("failed", error)
            logger.warn(
                f"Could not draw an expired form: {type(error).__name__}: {error}",
                log_type=logconstants.COMMAND_WARN_TYPE,
            )
        else:
            metrics.record_interaction("in_time")

    async def _context(
        self,
        session: FormSession,
        lookup: Lookup | None = None,
        event: events.Event | None = None,
        looked: Awaitable[Mapping[str, Mapping[str, Any]]] | None = None,
    ) -> Context:
        state = self.sessions[session.id]
        opened = state.opened
        document = opened.document or {}
        external: Mapping[str, Mapping[str, Any]] = {}
        settings = state.settings
        prefix = str(settings[commands_constants.SERVER_PREFIX_KEY])

        opening = self._looking(session)
        if lookup is not None:
            external = await (looked or self._looked_up(session, lookup))
        parent_values: Mapping[str, Any] = {}
        parent = self.store.get(session.parent_id) if session.parent_id else None
        opened_on = None

        if parent is not None:
            from app.forms.form.responses.responses import document_values

            parent_definition = registry.get(*parent.definition)
            shown = shown_answers(parent_definition, parent, Context(document=document))
            parent_values = {**document_values(document), **_flat(shown)}
            opened_on = setup_step(
                parent_definition, parent, Context(document=document)
            )
        items = _items(session, parent, document)
        context = Context(
            now=_now(),
            ttl_seconds=view_constants.LONG_TIMEOUT_SECONDS,
            document=document,
            parent_values=parent_values,
            items=items,
            external=external,
            server_name=str(getattr(state.guild, "name", "")),
            prefix=prefix,
            server_language=str(settings[commands_constants.SERVER_LANGUAGE_KEY]),
            server_timezone=str(settings[commands_constants.SERVER_TIMEZONE_KEY]),
            command=state.command_label,
            values=opened.values,
            premium=has_premium(session.origin.guild_id),
            previews=await state.ready_previews(False),
            member_pictures=MemberPictures(state.guild),
            app_emojis=app_emojis.every(),
            server_emojis=server_emojis(state.guild),
            names=server_names(state.guild),
            back_to_opener=state.back is not None,
            opened_on=opened_on,
        )
        definition = registry.get(*session.definition)
        pictured = manager.pictured_members(definition, session, context, event)
        answers = [session.values(), *((parent.values(),) if parent else ())]
        wanted = pictured_lookups(definition, answers, document)
        member_pictures, accounts = await asyncio.gather(
            pictures_for(state.guild, pictured),
            self._accounts(state, _place(session), wanted, opening),
        )
        return replace(
            context,
            member_pictures=member_pictures,
            accounts=accounts,
            previews=await state.ready_previews(False),
        )

    def _looking(self, session: FormSession) -> OpenContext:
        state = self.sessions[session.id]
        return OpenContext(
            session.origin.guild_id,
            session.origin.user_id,
            session.origin.locale,
            state.guild,
            state.member,
            prefix=str(state.settings[commands_constants.SERVER_PREFIX_KEY]),
        )

    async def _looked_up(
        self, session: FormSession, lookup: Lookup
    ) -> Mapping[str, Mapping[str, Any]]:
        state = self.sessions[session.id]
        found = await state.feature.prefetch(lookup, self._looking(session))
        self._kept(_place(session), lookup.value, found)
        return found

    async def _accounts(
        self,
        state: Session,
        place: Place,
        lookups: Sequence[Lookup],
        opening: OpenContext,
    ) -> dict[str, Mapping[str, Mapping[str, Any]]]:
        found = self.accounts.kept_for(place)

        async def held_for(lookup: Lookup) -> dict[str, Mapping[str, Any]]:
            held = {
                service: answer
                for service in lookup.services
                if (answer := self.accounts.get(place, service, lookup.value))
                is not None
            }
            missing = tuple(name for name in lookup.services if name not in held)
            if missing:
                fetched = await state.feature.prefetch(
                    Lookup(missing, lookup.value), opening
                )
                held.update(self._kept(place, lookup.value, fetched))
            return held

        answers = await asyncio.gather(*(held_for(lookup) for lookup in lookups))
        for lookup, held in zip(lookups, answers):
            found.setdefault(lookup.value.lower(), {}).update(held)
        return {value: dict(services) for value, services in found.items()}

    def _kept(
        self, place: Place, value: str, fetched: Mapping[str, Mapping[str, Any]]
    ) -> Mapping[str, Mapping[str, Any]]:
        for service, answer in fetched.items():
            if not answer.get("unavailable"):
                self.accounts.keep(place, service, value, answer)
        return fetched

    async def _apply(
        self,
        interaction: discord.Interaction,
        session: FormSession,
        event: events.Event,
        clicked: bool = False,
    ) -> None:
        state = self.sessions[session.id]
        definition = registry.get(*session.definition)

        async with trace_scope(
            f"{state.command_name}:{type(event).__name__}",
            guild_id=session.origin.guild_id,
            user_id=session.origin.user_id,
            feature=session.key,
            source=state.source,
            session_id=session.id if session.parent_id is None else session.parent_id,
            quiet=True,
            is_admin=state.is_admin,
        ):
            lookup = lookup_for(definition, session, event)
            looked = None
            if lookup is not None:
                looked = asyncio.ensure_future(self._looked_up(session, lookup))
                try:
                    await self._hold(interaction, state)
                except BaseException:
                    looked.cancel()
                    raise
            context = await self._context(session, lookup, event, looked)
            decision = self._decide(definition, session, event, context)
            if state.previews_pending() and _draws_previews(decision, definition):
                await self._hold(interaction, state)
                budget = (
                    view_constants.GALLERY_WAIT_SECONDS
                    if _draws_a_gallery(decision)
                    else view_constants.PREVIEW_WAIT_SECONDS
                )
                previews = await state.ready_previews(True, budget)
                context = replace(context, previews=previews, now=_now())
                decision = self._decide(definition, session, event, context)
            decision = await self._redrawn(
                interaction, definition, session, event, context, decision
            )

            observability.log_decision(decision, event, session)

            if decision.session.revision > session.revision:
                self.store.put(decision.session)
            elif decision.session is not session:
                self.store.remember(decision.session)
            observability.emit(
                decision, decision.session, state.source, state.friction, state.is_admin
            )
            if clicked:
                observability.clicked(event, session, definition)
            try:
                await self._run(interaction, decision)
            except EffectFailed:
                if clicked and _never_shown(interaction, decision):
                    self.store.restore(session, decision.session)
                raise

    async def _redrawn(
        self,
        interaction: discord.Interaction,
        definition: Any,
        session: FormSession,
        event: events.Event,
        context: Context,
        decision: Decision,
    ) -> Decision:
        """Draw the designs again when an answer they are drawn from changed since the
        session opened on them."""
        state = self.sessions[session.id]
        keys = definition.drawn_from()
        if not keys:
            return decision

        values = _flat(shown_answers(definition, decision.session, context))
        drawn = tuple(str(values.get(key) or "") for key in keys)
        if state.drawn_from is None:
            state.drawn_from = drawn
        if drawn == state.drawn_from or not _draws_previews(decision, definition):
            return decision

        await self._hold(interaction, state)
        state.drawn_from = drawn
        state.previews = asyncio.ensure_future(
            state.feature.previews_for(values, self._open_context(session))
        )
        previews = await state.ready_previews(True, view_constants.PREVIEW_WAIT_SECONDS)
        return self._decide(
            definition, session, event, replace(context, previews=previews)
        )

    async def _hold(self, interaction: discord.Interaction, state: Session) -> None:
        if not interaction.response.is_done():
            await hold(state.surface, self._answering(interaction))

    def _decide(
        self,
        definition: Any,
        session: FormSession,
        event: events.Event,
        context: Context,
    ) -> Decision:
        """The manager decides a manage session, the form engine every other one."""
        if isinstance(session.mode, Manage):
            panel = self.sessions[session.id].opened.panel
            return manager.decide(definition, session, event, context, panel)
        return decide(definition, session, event, context)

    def _open_context(self, session: FormSession) -> OpenContext:
        """Who is on the other side of this session, for the feature."""
        state = self.sessions[session.id]
        return OpenContext(
            session.origin.guild_id,
            session.origin.user_id,
            session.origin.locale,
            state.guild,
            state.member,
            prefix=str(state.settings[commands_constants.SERVER_PREFIX_KEY]),
        )

    async def _run(self, interaction: discord.Interaction, decision: Decision) -> None:
        session = decision.session
        state = self.sessions[session.id]
        executor = Executor(
            interaction=interaction,
            session=session,
            surface=state.surface,
            dispatcher=self.dispatcher,
            locale=session.origin.locale,
            key=session.key,
            commit=self._commit,
            aside=self._aside,
            continue_with=self._continue,
            answering=self._answering(interaction),
            ending=state.ending,
            back=state.back,
        )

        try:
            await executor.run(decision.effects)
        except EffectFailed:
            raise
        except Exception as error:
            raise EffectFailed(error) from error
        finally:
            observability.log_effects(session, executor.outcomes)
        if session.is_closed and session.parent_id is None:
            self._close(session, decision)

    def _close(self, session: FormSession, decision: Decision) -> None:
        self.sessions[session.id].forget()
        outcomes = {
            Status.CANCELLED: "discarded",
            Status.EXPIRED: "abandoned",
            Status.FAILED: "failure",
        }

        state = self.sessions[session.id]
        if session.status in outcomes:
            observability.close_journey(
                session, outcomes[session.status], state.friction, state.source
            )
        elif session.status is Status.COMPLETED:
            ending = observability.completed_as(decision)
            observability.close_journey(
                session,
                observability.ended_as(session, ending),
                state.friction,
                state.source,
            )

    async def _continue(
        self, interaction: discord.Interaction, session: FormSession, effect: Any
    ) -> None:
        state = self.sessions[session.id]
        if isinstance(effect, OpenChild):
            child = effect.session
            self.store.create(child)
            self.sessions[child.id] = Session(
                feature=state.feature,
                opened=state.opened,
                surface=state.surface,
                source=state.source,
                command_name=state.command_name,
                guild=state.guild,
                member=state.member,
                command_label=state.command_label,
                friction=state.friction,
                lock=state.lock,
                previews=state.previews,
                draw_previews=state.draw_previews,
                drawn_from=state.drawn_from,
                settings=state.settings,
            )
            state.surface.replace_next = (
                isinstance(session.mode, Manage) and state.surface.is_layout
            )
            await self._apply(interaction, child, events.Started(f"child:{child.id}"))

            return

        if isinstance(effect, ResumeChild):
            open_children = [
                child
                for child in self.store.children(session.id)
                if not child.is_closed
            ]
            if open_children:
                child = open_children[-1]
                await self._apply(
                    interaction,
                    child,
                    events.ScreenRequested(f"again:{interaction.id}"),
                )
            return

        assert isinstance(effect, ResumeParent)
        parent = self.store.get(effect.parent_id)
        if parent is None:
            return

        self.sessions[effect.parent_id].surface = state.surface
        event = events.ChildFinished(
            f"resume:{session.id}",
            None,
            effect.child_mode,
            effect.answers,
            effect.index,
            effect.cancelled,
        )
        await self._apply(interaction, parent, event)

    async def _commit(
        self,
        interaction: discord.Interaction,
        kind: str,
        payload: Mapping[str, Any],
        session: FormSession,
    ) -> None:
        """Run the feature's commit and feed its outcome back to the engine."""
        state = self.sessions[session.id]
        outcome_id = f"commit:{session.id}:{session.revision}"
        message = interaction.message
        when = (
            (message.edited_at or message.created_at) if message is not None else _now()
        )
        context = CommitContext(
            guild_id=session.origin.guild_id,
            user_id=session.origin.user_id,
            locale=session.origin.locale,
            document=state.opened.document or {},
            when=when,
            source=state.source,
            session_id=session.id if session.parent_id is None else session.parent_id,
            guild=state.guild,
        )

        try:
            result = await state.feature.commit(kind, payload, context)
        except Exception as error:
            reason = _failure_reason(error, session, kind)
            if reason in ("stale", "duplicate"):
                await self._reopen(session)
            await self._apply(
                interaction,
                session,
                events.CommitFailed(outcome_id, None, kind, reason),
            )
            return

        if result.document is not None:
            state.opened = Opened(document=result.document, panel=state.opened.panel)
        observability.saved_change(session, kind)
        if isinstance(session.mode, Manage):
            await self._reopen(session)
        saved = events.CommitSucceeded(outcome_id, None, kind, result.written)
        asked = _confirmed_asides(state.feature, result.asks)
        if asked and kind == "setup":
            await self._ask_next(interaction, Asking(session, saved, asked))
            return

        await self._apply(interaction, session, saved)
        await self._ask_after(interaction, session, asked)

    async def _ask_after(
        self,
        interaction: discord.Interaction,
        session: FormSession,
        asked: Sequence[Asked],
    ) -> None:
        for follow_up, action in asked:
            await self._ask_before(
                interaction,
                session,
                follow_up.aside,
                action,
                follow_up.question or action.confirm or "",
                follow_up.target,
                values=follow_up.values,
                see_all=follow_up.see_all,
            )

    async def _ask_next(self, interaction: discord.Interaction, asking: Asking) -> None:
        asking.clicked = interaction
        if not asking.pending:
            await self._settle(interaction, asking)
            return

        follow_up, action = asking.pending.pop(0)
        locale = asking.session.origin.locale

        async def yes(answer: discord.Interaction) -> None:
            asking.said_yes.append((follow_up, action))
            await self._ask_next(answer, asking)

        async def later(answer: discord.Interaction) -> None:
            await self._ask_next(answer, asking)

        async def unanswered() -> None:
            asking.pending.clear()
            if asking.clicked is not None:
                await self._ask_next(asking.clicked, asking)

        view = question_card(
            follow_up.question or action.confirm or "",
            locale,
            follow_up.values,
            follow_up.see_all,
            yes,
            later,
            unanswered,
            component="follow_up",
        )
        state = self.sessions[asking.session.id]
        await draw_over(state.surface, self._answering(interaction), view)

    async def _settle(self, interaction: discord.Interaction, asking: Asking) -> None:
        session = asking.session
        state = self.sessions[session.id]
        locale = session.origin.locale
        shown = [
            await self._shown(session, locale, follow_up.target)
            for follow_up, _action in asking.said_yes
        ]
        answering = self._clocked(interaction)

        try:
            async with state.lock:
                current = self.store.get(session.id) or session
                await self._apply(interaction, current, asking.saved)
        except EffectFailed as failed:
            metrics.record_interaction("failed", failed.error)
            return
        finally:
            self._unclocked(answering)

        for (follow_up, action), responses in zip(asking.said_yes, shown):
            if action.job is None:
                await action.handler(interaction, responses)
                continue
            done = await self._done(
                session, follow_up.aside, action, interaction, responses
            )
            await tell_done(state.surface, interaction, done)

    async def _done(
        self,
        session: FormSession,
        name: str,
        action: AsideAction,
        interaction: discord.Interaction,
        responses: Sequence[Mapping[str, Any]],
    ) -> JobDone:
        assert action.job is not None
        try:
            return await action.job(interaction, responses)
        except Exception as error:
            logger.error(
                f"form {session.key} job {name} failed: {error!r}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                context=observability.error_context(session),
                exc_info=True,
            )
            failed = said("texts.job_failed", session.origin.locale)
            return JobDone(failure=failed.text, actions=failed.actions)

    async def _reopen(self, session: FormSession) -> None:
        """Read the feature again, so the next screen shows what is saved now."""
        state = self.sessions[session.id]
        reopened = await self._read_again(session)

        if reopened is not None:
            state.opened = reopened

    async def _read_again(self, session: FormSession) -> Opened | None:
        """What the feature has saved now, None when it cannot be read."""
        state = self.sessions[session.id]
        try:
            reopened = await state.feature.open(self._open_context(session))
        except Exception as error:
            logger.error(
                f"form {session.key} could not read the feature again: {error!r}",
                log_type=logconstants.COMMAND_ERROR_TYPE,
                context=observability.error_context(session),
                exc_info=True,
            )
            return None

        if asyncio.iscoroutine(reopened.pending_previews):
            reopened.pending_previews.close()

        return replace(reopened, previews=state.opened.previews, pending_previews=None)

    async def _aside(
        self,
        interaction: discord.Interaction,
        name: str,
        session: FormSession,
        target: str = "",
    ) -> None:
        """Help, history, or a feature's own side action, over one item if named."""
        state = self.sessions[session.id]
        locale = session.origin.locale
        answering = self._answering(interaction)
        cooled = f"{name}:{target}" if target else name

        if name == "help":
            await self._help(interaction, session)
            return

        if name == "history":
            await answering.hand_over()
            await self._history(interaction, session)
            return

        action = state.feature.asides().get(name)
        if action is None:
            await answering.first(interaction.response.defer)
            return

        if action.cooldown and _cooling(state, cooled, action.cooldown):
            await _answer_with(answering, _cooldown_embed(locale))
            return

        if action.confirm:
            await self._ask_before(
                interaction, session, cooled, action, action.confirm, target
            )
            return

        if action.cooldown:
            _cool(state, cooled)
        if action.defer and not action.own_response:
            await answering.first(interaction.response.defer)
        else:
            await answering.hand_over()
        responses = await self._shown(session, locale, target)
        await action.handler(interaction, responses)

    async def _shown(
        self, session: FormSession, locale: str, target: str = ""
    ) -> list[dict[str, Any]]:
        """What the screen shows, narrowed to the item a `key$index` target names."""
        state = self.sessions[session.id]
        definition = registry.get(*session.definition)
        context = await self._context(session)
        answers: Mapping[str, Any]
        if isinstance(session.mode, Manage) and target:
            answers = state.feature.from_document(state.opened.document or {})
        else:
            answers = shown_answers(definition, session, context)
        _, _, number = target.partition("$")
        index = int(number) if number.isdigit() else None
        return state.feature.responses_for_aside(answers, locale, index)

    async def _ask_before(
        self,
        interaction: discord.Interaction,
        session: FormSession,
        name: str,
        action: AsideAction,
        question: str,
        target: str = "",
        values: Mapping[str, str | bool] | None = None,
        see_all: Callable[[Any], Awaitable[None]] | None = None,
    ) -> None:
        from app.ui.confirm_action import ConfirmActionCard, ConfirmActionView

        state = self.sessions[session.id]
        locale = session.origin.locale
        view: ConfirmActionView | ConfirmActionCard

        async def confirmed(answer: discord.Interaction) -> None:
            if action.cooldown and _cooling(state, name, action.cooldown):
                await view.close(answer, _cooldown_embed(locale))
                return

            if action.cooldown:
                _cool(state, name)
            if isinstance(view, ConfirmActionView):
                await view.close(answer)
            await action.handler(answer, await self._shown(session, locale, target))
            if not answer.response.is_done():
                await view.close(answer)

        if values is None and action.confirm_values:
            values = await action.confirm_values(
                state.opened.document or {}, locale, state.guild
            )
        shown: dict[str, Any]
        if i18n.block(question, Response).card:
            view = question_card(question, locale, values or {}, see_all, confirmed)
            shown = {"view": view}
        else:
            filled = facts(owner_of(question), **(values or {}))
            embed = response_embed(question, locale, image=True, facts=filled)
            more = _see_all_button(see_all, locale, answered=False)
            view = ConfirmActionView(confirmed, locale, more=more)
            shown = {"embed": embed, "view": view}

        if await self._answering(interaction).first(
            lambda: interaction.response.send_message(**shown, ephemeral=True)
        ):
            return

        await interaction.followup.send(**shown, ephemeral=True)

    async def _help(
        self, interaction: discord.Interaction, session: FormSession
    ) -> None:
        from app.core.design import picture

        locale = session.origin.locale
        view = self.sessions[session.id].surface.view
        embed = response_embed(
            "commands.responses.help", locale, thumbnail=picture("nerd")
        )

        for item in walk(view):
            if not isinstance(item, discord.ui.Button) or not item.label:
                continue
            desc = getattr(item, "desc", None)
            component = decode(item.custom_id or "")

            if not desc or (component and component.target == "aside:help"):
                continue
            embed.add_field(
                name=f"{item.emoji} {item.label}" if item.emoji else item.label,
                value=desc,
                inline=False,
            )
        await _answer_with(self._answering(interaction), embed)

    async def _history(
        self, interaction: discord.Interaction, session: FormSession
    ) -> None:
        from app.core.cogs import find_changes
        from app.core.manager import change_label, parse_history_data
        from app.ui.records import RecordsBrowser

        locale = session.origin.locale
        browser = RecordsBrowser(
            fetch=lambda _interaction, _user: find_changes(
                session.origin.guild_id, session.key
            ),
            to_fields=parse_history_data,
            copy="commands.records.history",
            facts=facts(GLOBAL, feature=change_label(session.key, locale)),
            locale=locale,
        )
        await browser.send_card(interaction)

    async def expire_stale(
        self, now: datetime | None = None
    ) -> tuple[FormSession, ...]:
        """Close every session past its deadline, on screen and in the store."""
        expired: list[FormSession] = []
        moment = now or _now()

        for session in self.store.due(moment):
            if not self._due(session, moment):
                continue
            state = self.sessions[session.id]
            root = session.id if session.parent_id is None else session.parent_id

            async with (
                state.lock,
                trace_scope(
                    f"{state.command_name}:Expired",
                    guild_id=session.origin.guild_id,
                    user_id=session.origin.user_id,
                    feature=session.key,
                    source=state.source,
                    session_id=root,
                    quiet=True,
                ),
            ):
                reason = self._stopped_because(session, state)
                event = events.Expired(f"expire:{session.id}", reason=reason)
                definition = registry.get(*session.definition)
                context = await self._context(session)
                decision = self._decide(definition, session, event, context)
                observability.log_decision(decision, event, session)
                self.store.put(decision.session)
                observability.emit(
                    decision,
                    decision.session,
                    state.source,
                    state.friction,
                    state.is_admin,
                )
                await expire_surface(
                    state.surface,
                    session.origin.locale,
                    session.key,
                    Ids(decision.session.id, decision.session.revision),
                )
            if session.parent_id is None:
                ended = observability.ended_as(decision.session, "abandoned")
                observability.close_journey(
                    decision.session, ended, state.friction, state.source
                )
            expired.append(decision.session)
        return tuple(expired)

    async def interrupt(self) -> None:
        """Keiko is stopping: every session still open ends as given up because of the
        restart, on the record, without touching its message."""
        for session in [self.store.get(session_id) for session_id in self.sessions]:
            if session is None or session.is_closed or session.parent_id is not None:
                continue
            state = self.sessions[session.id]
            event = events.Expired(f"restart:{session.id}", reason="restart")
            definition = registry.get(*session.definition)
            decision = self._decide(definition, session, event, Context(now=_now()))
            self.store.put(decision.session)
            observability.emit(
                decision, decision.session, state.source, state.friction, state.is_admin
            )
            ended = observability.ended_as(decision.session, "abandoned")
            observability.close_journey(
                decision.session, ended, state.friction, state.source
            )

    def _stopped_because(self, session: FormSession, state: Session) -> str:
        """Why an expired session stopped: a newer session of the same feature in the
        same server took over, its last step refused what was typed, or nobody
        answered."""
        opened = list(self.sessions)
        later = opened[opened.index(session.id) + 1 :] if session.id in opened else []
        for session_id in later:
            other = self.store.get(session_id)
            if (
                other is not None
                and other.parent_id is None
                and other.key == session.key
                and other.origin.guild_id == session.origin.guild_id
            ):
                return "superseded"

        return "refused" if state.friction.refused_here else "idle"

    def _due(self, session: FormSession, now: datetime) -> bool:
        """Past its deadline, with no open child still inside its own."""
        if session.expires_at > now:
            return False
        return not any(
            not child.is_closed and child.expires_at > now
            for child in self.store.children(session.id)
        )

    async def sweep(self, now: datetime | None = None) -> None:
        """Expire what nobody finished and forget what already ended."""
        moment = now or _now()
        self.accounts.drop_expired()
        await self.expire_stale(moment)
        for session_id in self.store.forget_closed(moment):
            state = self.sessions.pop(session_id, None)
            if state is not None:
                state.forget()


def _draws_a_gallery(decision: Decision) -> bool:
    return any(
        isinstance(effect, Render)
        and any(isinstance(item, Gallery) for item in effect.screen.components)
        for effect in decision.effects
    )


def _draws_previews(decision: Decision, definition: Any) -> bool:
    """True when a screen of the decision shows a design drawn in the background.

    The gallery is the previews themselves and waits for them; a card only
    carries the chosen one beside its line, so it waits within a budget.
    """
    if not definition.designs():
        return _draws_a_gallery(decision)
    return any(
        isinstance(effect, Render)
        and any(isinstance(item, (Gallery, Card)) for item in effect.screen.components)
        for effect in decision.effects
    )


def _place(session: FormSession) -> Place:
    return (session.origin.guild_id, session.key)


def _failure_reason(error: Exception, session: FormSession, kind: str) -> str:
    if isinstance(error, DuplicateItem):
        return "duplicate"

    if isinstance(error, ListChanged):
        return "stale"

    logger.error(
        f"form {session.key} commit {kind} failed: {error!r}",
        log_type=logconstants.COMMAND_ERROR_TYPE,
        context=observability.error_context(session, commit=kind),
        exc_info=True,
    )
    return type(error).__name__


def _cooling(state: Session, name: str, seconds: int) -> bool:
    last = state.cooldowns.get(name)
    return last is not None and time.monotonic() - last < seconds


def _cool(state: Session, name: str) -> None:
    state.cooldowns[name] = time.monotonic()


def _cooldown_embed(locale: str) -> discord.Embed:
    return response_embed("commands.responses.cooldown", locale)


def _confirmed_asides(feature: FeatureModule, asks: Sequence[FollowUp]) -> list[Asked]:
    asides = feature.asides()
    return [
        (asked, asides[asked.aside])
        for asked in asks
        if asked.aside in asides and asides[asked.aside].confirm
    ]


def _see_all_button(
    see_all: Callable[[Any], Awaitable[None]] | None, locale: str, answered: bool
) -> tuple[discord.ui.Item[Any], ...]:
    from app.ui.buttons import GenericButton, button_style

    if see_all is None:
        return ()

    label = text("buttons.see_all.label", locale)
    shown = design.look("question", "answered" if answered else "confirmed", "see_all")
    style = button_style(shown.style)
    return (GenericButton(label, see_all, style, emoji=shown.emoji or None),)


def question_card(
    question: str,
    locale: str,
    values: Mapping[str, str | int | bool],
    see_all: Callable[[Any], Awaitable[None]] | None,
    on_confirm: Callable[[discord.Interaction], Awaitable[None]],
    on_cancel: Callable[[discord.Interaction], Awaitable[None]] | None = None,
    on_timeout: Callable[[], Awaitable[None]] | None = None,
    component: str = "question",
    back: Callable[[discord.Interaction], Awaitable[None]] | None = None,
) -> Any:
    """The card of the Response block `question`, drawn as the design catalog's
    `component` (a question unless told otherwise), its text reading `values`, with
    its yes, Ver todos when `see_all` shows the whole list, Voltar when `back` draws
    the screen it was asked from, and its later in one row below it, in the look of
    the question's row for its answers."""
    from app.ui.buttons import GenericButton, button_style
    from app.ui.confirm_action import ConfirmActionCard, Typed

    filled = facts(owner_of(question), **values)
    asking, _values = i18n.resolved(question, Response, filled)
    card = response_card(
        question, locale, image=True, facts=filled, component=component
    )
    answers = (
        (asking.answers.now.get(locale), asking.answers.later.get(locale))
        if asking.answers is not None
        else None
    )
    more = _see_all_button(see_all, locale, answered=answers is not None)
    if back is not None:
        if asking.tone == "danger":
            shown = design.look("question", "dangerous", "back")
        elif answers is not None:
            shown = design.look("question", "answered", "back")
        else:
            shown = design.look("question", "confirmed", "back")
        label = text("buttons.back.label", locale)
        more = (*more, GenericButton(label, back, button_style(shown.style)))
    words = asking.typed
    typed = (
        Typed(
            words.title.get(locale), words.label.get(locale), words.phrase.get(locale)
        )
        if words is not None
        else None
    )
    return ConfirmActionCard(
        card,
        on_confirm,
        locale,
        more=more,
        answers=answers,
        on_cancel=on_cancel,
        on_timeout=on_timeout,
        danger=asking.tone == "danger",
        typed=typed,
    )


def _items(
    session: FormSession, parent: FormSession | None, document: Mapping[str, Any]
) -> tuple[Mapping[str, Any], ...]:
    """The composition's items: saved ones on the manager, answered ones in a setup."""
    from app.forms.form.responses.responses import list_values

    definition = registry.get(*session.definition)
    composition = definition.composition

    if composition is None:
        return ()

    root = parent or session
    if isinstance(root.mode, Manage):
        return tuple(list_values(document, composition.key))

    answered = root.answers.get(composition.key)
    if answered is None or not answered.raw:
        return ()
    return tuple(
        {key: value.raw for key, value in item.items()} for item in answered.raw
    )


@dataclass(frozen=True)
class Opening:
    """What a caller asked of an open: the feature, its source, its ending, its back."""

    key: str
    source: str | None = None
    ending: Ending | None = None
    back: Back | None = None


def _surface(interaction: discord.Interaction) -> Surface:
    """The message the click came from, as the surface a session draws over."""
    message = interaction.message
    if message is None:
        return Surface()
    return Surface(
        message=message,
        message_id=message.id,
        is_layout=bool(message.flags.components_v2),
    )


def _command_label(interaction: Any, key: str) -> str:
    command = getattr(interaction, "command", None)
    return str(getattr(command, "qualified_name", None) or key)


async def _answer_with(answering: Answering, embed: discord.Embed) -> None:
    """Send `embed` as the answer, or as a followup when one was deferred."""
    interaction = answering.interaction
    if await answering.first(
        lambda: interaction.response.send_message(embed=embed, ephemeral=True)
    ):
        return

    await interaction.followup.send(embed=embed, ephemeral=True)


async def _drawn_once(
    allowed: asyncio.Event, drawing: Awaitable[Mapping[str, str]]
) -> Mapping[str, str]:
    try:
        await allowed.wait()
    except asyncio.CancelledError:
        if asyncio.iscoroutine(drawing):
            drawing.close()
        raise
    return await drawing


def _never_shown(interaction: discord.Interaction, decision: Decision) -> bool:
    return not interaction.response.is_done() and draws_only(decision.effects)


def _flat(answers: Mapping[str, Any]) -> dict[str, Any]:
    """Every answer as a value, a card's draft expanded into its own keys."""
    values: dict[str, Any] = {}
    for key, answer in answers.items():
        if answer.parts:
            values.update(answer.parts)
            continue
        values[key] = answer.raw
    return values


def _now() -> datetime:
    return datetime.now(timezone.utc)


RUNTIME = Runtime()


async def open_feature(
    interaction: discord.Interaction,
    key: str,
    source: str | None = None,
    ending: Ending | None = None,
    back: Back | None = None,
) -> None:
    """Open the feature `key` for the interaction, on the process runtime."""
    await RUNTIME.open_feature(interaction, key, source, ending, back)


async def keep_setup_pictures() -> int:
    """Upload once every picture a setup screen draws, every file a feature's screens
    draw by link and every picture a card's copy declares, so no screen has to send
    one; how many it uploaded."""
    files = sorted(
        {path for key in feature_keys() for path in feature_for(key).pictures()}
    )
    owned = [images.Asset(path, os.path.basename(path), path) for path in files]
    painted = await to_thread(setup_pictures)
    return await images.shelve_all([*painted, *owned, *card_pictures()])


async def run_feature_command(
    interaction: discord.Interaction,
    command_key: str,
    source: str,
    ending: Ending | None = None,
    back: Back | None = None,
) -> None:
    """Open a feature from a button under its own trace, recording its source."""
    analytics.mark_source(interaction, source)
    command = get_command_by_key(interaction.client, command_key)
    command_name = command.qualified_name if command else command_key

    async with trace_scope(
        command_name,
        opening=f"`/{command_name}` started",
        guild_id=interaction.guild_id,
        user_id=interaction.user.id,
        source=source,
        feature=command_key,
        is_admin=is_guild_admin(interaction.user),
        command=command_name,
    ):
        analytics.record("command.invoked", props={"command": command_name})

        try:
            await open_feature(
                interaction, command_key, source, ending=ending, back=back
            )
        except Exception as error:
            metrics.record_interaction("failed", error)
            raise
