"""`decide(definition, session, event, context) -> Decision`: the form engine.

Pure: no I/O, no Discord, no clock of its own. Every guard the hostile
environment needs lives here first: a seen event is a no-op, a click from an
older screen is stale, a closed session answers nothing but a notice.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, TypeVar

import app.core.markdown as markdown
from app.constants import DiscordLimits
from app.core.commands import GLOBAL
from app.core.conditions import Scope, evaluate, explain, leaves
from app.core.facts import facts, filled
from app.forms.form import events
from app.forms.form.actions import (
    Refusal,
    configuration_card,
    modal,
    registry,
)
from app.forms.form.actions.action import (
    Context,
    footer_of,
    in_frame,
    other_items,
    setup_frame,
)
from app.forms.form.components import (
    ChoiceOption,
    OptionSelect,
    Picker,
    Screen,
)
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
from app.forms.form.form_state import (
    AddItem,
    Answer,
    DryRun,
    Edit,
    EditItem,
    FormSession,
    Mode,
    Refused,
    Setup,
    Status,
    new_session,
    raw_value,
)
from app.forms.form.form_yaml import (
    CardStep,
    ContentStep,
    FormDefinition,
    ListStep,
    Step,
    TextStep,
    card_screens_of,
    listed_on_cards,
    owned_keys,
    produced_keys,
)
from app.forms.form.looks import Pressed, button_row
from app.forms.form.responses.responses import (
    document_values,
    items_of,
    to_document,
)
from app.forms.form.responses.styles import format_list
from app.forms.form.responses.summary import (
    configured_steps,
    edit_options,
    item_name,
    kept_items,
    part_targets,
    remove_options,
    unwrap,
    uses_member_picker,
)

FINAL_KIND = {
    "setup": "enabled",
    "pause": "paused",
    "unpause": "unpaused",
    "disable": "disabled",
}


@dataclass(frozen=True)
class RuleTrace:
    """One rule the decision evaluated, and how it went."""

    step_key: str
    explanation: str
    skipped: bool


@dataclass(frozen=True)
class Decision:
    """The session after the event and everything that must happen next."""

    session: FormSession
    effects: tuple[Effect, ...] = ()
    evaluated_rules: tuple[RuleTrace, ...] = ()
    analytics: tuple[tuple[str, Mapping[str, Any]], ...] = ()
    rejected: str | None = None


def steps_for(definition: FormDefinition, mode: Mode) -> tuple[Step, ...]:
    """The steps a session in `mode` walks."""
    composition = definition.composition
    if isinstance(mode, (AddItem, EditItem)):
        return composition.steps if composition else ()

    if isinstance(mode, Edit):
        wanted = set(mode.keys)
        if mode.part is not None:
            return tuple(step for step in definition.steps if step.key in wanted)

        chosen = [
            step
            for step in definition.steps
            if step.key in wanted or _depends_on(step, wanted)
        ]
        return tuple(chosen)
    return definition.steps


def _depends_on(step: Step, keys: set[str]) -> bool:
    rule = step.when if isinstance(step, ContentStep) else None
    return any(leaf.key in keys for leaf in leaves(rule))


def walked_steps(
    definition: FormDefinition, scope: Scope, paged: Collection[str] = ()
) -> tuple[str, ...]:
    """The keys of the steps a setup walks in order now, the intro and the review
    included, a card of `paged` twice since its optionals page follows it: a step
    only the panel shows, a list a card draws and a step whose rule fails now are
    left out."""
    on_cards = listed_on_cards(definition.steps)
    walked = tuple(
        step.key
        for step in definition.steps
        if not isinstance(step, ContentStep)
        or not (
            step.appears_in == "panel"
            or step.key in on_cards
            or not evaluate(step.when, scope)
        )
    )
    return tuple(page for key in walked for page in (key,) * (1 + (key in paged)))


def step_of(
    definition: FormDefinition,
    key: str | None,
    scope: Scope,
    paged: Collection[str] = (),
    optionals: bool = False,
) -> tuple[int, int] | None:
    """Which of the screens a setup walks now the step `key` is on, its optionals
    page when `optionals` and the card is one of `paged`, and how many there are;
    None for a step the setup does not walk."""
    walked = walked_steps(definition, scope, paged)
    if key not in walked:
        return None

    return walked.index(key) + 1 + (optionals and key in paged), len(walked)


class Engine(ABC):
    """A decision under construction: the session as it changes, what must happen."""

    def __init__(
        self,
        definition: FormDefinition,
        session: FormSession,
        event: events.Event,
        context: Context,
    ) -> None:
        self.definition = definition
        self.session = session
        self.event = event
        self.context = replace(
            context, definition=definition, locale=session.origin.locale
        )
        self.effects: list[Effect] = []
        self.rules: list[RuleTrace] = []
        self.analytics: list[tuple[str, Mapping[str, Any]]] = []

    @property
    def locale(self) -> str:
        """The locale of the session."""
        return self.session.origin.locale

    def emit(self, name: str, **props: Any) -> None:
        """Record a product event for the adapter to emit."""
        self.analytics.append((name, props))

    def place(self) -> dict[str, Any]:
        """Where the session stands, for the event that ends it: its step."""
        return {"step_key": self.session.cursor}

    def open_child(
        self,
        mode: Mode,
        answers: Mapping[str, Answer],
        cursor: str | None = None,
    ) -> None:
        """Open a child session under this one and wait for it."""
        child = new_session(
            self.session.definition,
            mode,
            self.session.origin,
            ttl_seconds=self.context.ttl_seconds,
            parent_id=self.session.id,
            answers=answers,
            now=self.context.now,
        )
        self.session = self.session.with_status(Status.AWAITING, awaiting="child")

        if cursor is not None:
            self.session = replace(self.session, cursor=cursor)
        self.effects.append(OpenChild(child))
        first = steps_for(self.definition, mode)
        self.emit(
            "form.entered",
            mode=mode.kind,
            step_key=self.session.cursor,
            first_step_key=first[0].key if first else None,
        )

    def commit(self, kind: str, payload: Mapping[str, Any]) -> None:
        """Ask the feature to write; the session waits for the outcome."""
        self.session = self.session.with_status(Status.COMMITTING)
        self.effects.append(Commit(kind, payload))

    def decided(self) -> Decision:
        """The decision built so far, with the session's bookkeeping done."""
        session = self.session.remember(self.event.event_id)
        if not session.is_closed:
            session = session.touched(self.context.now, self.context.ttl_seconds)
        if any(isinstance(effect, Render) for effect in self.effects):
            session = session.rendered()

        return Decision(
            session,
            self.stamped(tuple(self.effects)),
            tuple(self.rules),
            tuple(self.analytics),
        )

    def stamped(self, effects: tuple[Effect, ...]) -> tuple[Effect, ...]:
        """The effects as they leave the engine: every screen drawn as it is."""
        return effects

    @abstractmethod
    def rerender(self) -> None:
        """Draw what the session shows again, without counting a step view."""

    def redraw(self) -> None:
        """Answer a click on a screen that changed with the current screen only."""
        drawn = len(self.effects)
        self.rerender()
        if len(self.effects) == drawn:
            self.effects.append(Ack())

    @abstractmethod
    def listed(self) -> Mapping[str, Any]:
        """The document the edit and remove pickers list."""

    @abstractmethod
    def seed_for_edit(self) -> dict[str, Answer]:
        """The answers an edit of one step starts from."""

    @abstractmethod
    def item_seed(self, index: int) -> dict[str, Answer]:
        """The answers of the item at `index`, empty when there is none."""

    @abstractmethod
    def member_index(self, user_id: str) -> int | None:
        """Where the item of the member `user_id` sits in the list."""

    @abstractmethod
    def remove_items(self, indexes: Sequence[int]) -> None:
        """Take the items at `indexes` out of the list."""

    @abstractmethod
    def open_found(self, index: int) -> None:
        """Show the item a search found."""

    @abstractmethod
    def edit_finished(self, answers: Mapping[str, Answer]) -> None:
        """An edit of one step came back with its answers."""

    @abstractmethod
    def item_finished(
        self, event: events.ChildFinished, item: Mapping[str, Answer]
    ) -> None:
        """An item came back from its child session."""

    @abstractmethod
    def open_group(self, key: str) -> None:
        """A heading's Edit was pressed."""


class Form(Engine):
    """A form session's decision: navigation, steps, cards and the review's lists."""

    def __init__(
        self,
        definition: FormDefinition,
        session: FormSession,
        event: events.Event,
        context: Context,
    ) -> None:
        super().__init__(definition, session, event, context)
        self.steps = steps_for(definition, session.mode)
        self.context = replace(self.context, steps=self.steps)

    def stamped(self, effects: tuple[Effect, ...]) -> tuple[Effect, ...]:
        """The effects with every screen they draw inside the setup's frame, the one
        place a form's screens get their title, picture, description and counter."""
        if not any(isinstance(effect, Render) for effect in effects):
            return effects

        frame = setup_frame(
            self.definition, self.session, self.step_context(), self.counter()
        )
        if frame is None:
            return effects

        return tuple(
            Render(in_frame(effect.screen, frame, self.locale))
            if isinstance(effect, Render)
            else effect
            for effect in effects
        )

    def counter(self) -> tuple[int, int] | None:
        """Which step of how many the screen is on while the feature has nothing
        saved: the step on show, or the one its parent setup is on; None once saved,
        since the panel's edits count no step."""
        if self.context.document:
            return None

        context = self.step_context()
        paged = [
            step.key
            for step in self.definition.steps
            if isinstance(step, CardStep)
            and configuration_card.has_optionals(step, self.session, context)
        ]
        shown = step_of(
            self.definition,
            self.session.cursor,
            self.scope(),
            paged,
            self.session.on_optionals,
        )
        return shown or self.context.opened_on

    def place(self) -> dict[str, Any]:
        """Where the session stands: its step, the step's index among the steps it
        walks and how many those are."""
        cursor = self.session.cursor
        index = self.index(cursor)
        return {
            "step_key": cursor,
            "step_index": index if index >= 0 else None,
            "steps_total": len(self.steps),
        }

    def scope(self) -> Scope:
        """The values rules see: the document, then the answers, then the parent."""
        values = {**document_values(self.context.document), **self.session.values()}
        parent = (
            Scope(self.context.parent_values) if self.context.parent_values else None
        )
        composition = self.definition.composition
        count = None

        if composition is not None and composition.key in values:
            stored = values[composition.key]
            count = len(stored) if isinstance(stored, (list, tuple)) else None
        return Scope(values, parent=parent, items_count=count)

    def step_context(self, can_go_back: bool = False) -> Context:
        """What a step reads while it renders or parses."""
        mode = self.session.mode
        return replace(
            self.context,
            scope=self.scope(),
            can_go_back=can_go_back,
            item_index=mode.index if isinstance(mode, EditItem) else None,
        )

    def screen_context(self, key: str | None) -> Context:
        """What the step at `key` reads while its screen is drawn."""
        last = self.next_key(self.index(key)) is None
        return replace(
            self.step_context(self.can_go_back(key)),
            done_saves=bool(self.context.document) and last,
        )

    def step(self, key: str | None) -> Step | None:
        """The step called `key` among the steps in play."""
        if key is None:
            return None
        return next((step for step in self.steps if step.key == key), None)

    def index(self, key: str | None) -> int:
        """The position of `key` among the steps in play, -1 when absent."""
        return next(
            (index for index, step in enumerate(self.steps) if step.key == key), -1
        )

    def allowed(self, step: Step) -> bool:
        """True when the step's rule holds now, recording the evaluation."""
        if not isinstance(step, ContentStep):
            return True

        on_the_panel = step.appears_in == "panel"
        if on_the_panel and isinstance(self.session.mode, (Setup, DryRun)):
            return False

        if step.key in listed_on_cards(self.definition.steps):
            return False

        scope = self.scope()
        outcome = evaluate(step.when, scope)
        if step.when is not None:
            self.rules.append(
                RuleTrace(step.key, explain(step.when, scope), not outcome)
            )
        return outcome

    def next_key(self, after: int) -> str | None:
        """The first allowed step after position `after`."""
        for index in range(after + 1, len(self.steps)):
            if self.allowed(self.steps[index]):
                return self.steps[index].key
        return None

    def previous_key(self, before: int) -> str | None:
        """The step Back lands on from position `before`, the intro included; None
        on the first step of the steps in play."""
        for index in range(before - 1, -1, -1):
            if self.allowed(self.steps[index]):
                return self.steps[index].key

        return None

    def can_go_back(self, key: str | None) -> bool:
        """True when Back has somewhere to go from `key`: an earlier step, the
        session this one was opened from, or whoever opened the setup."""
        if self.previous_key(self.index(key)) is not None:
            return True

        return self.session.parent_id is not None or self.returns_to_opener(key)

    def returns_to_opener(self, key: str | None) -> bool:
        """True when Back on `key` gives the message back to whoever opened it."""
        return self.context.back_to_opener and key == self.next_key(-1)

    def show(self, key: str) -> None:
        """Render the step at `key` on the current message."""
        step = self.step(key)
        assert step is not None
        if isinstance(step, ListStep):
            self.open_child(AddItem(), answers={}, cursor=key)
            return

        if step.type == "review":
            self.ensure_composition_answer()
        screen = registry()[step.type].render(
            step, self.session, self.screen_context(key)
        )
        self.session = self.session.moved_to(key)
        self.effects.append(Render(screen))
        self.emit(
            "setup.step_viewed",
            step_key=key,
            step_action=_recorded_action(step),
            step_index=self.index(key),
            steps_total=len(self.steps),
        )

    def refuse(self, refusal: Refusal, step: Step, redraw: bool = False) -> None:
        """Answer a refused payload: the screen again, then the error on its own."""
        if refusal.missing:
            self.emit(
                "setup.required_missing",
                card_key=step.key,
                missing_count=len(refusal.missing),
                missing_keys=list(refusal.missing),
            )
        else:
            recorded = _recorded_error(refusal.error_key)
            self.emit(
                "setup.validation_failed",
                step_key=step.key,
                validation=recorded,
                error_key=recorded,
                tried=_tried(refusal),
            )

        if refusal.target:
            refused = Refused(
                refusal.target,
                refusal.error_key,
                refusal.args or {},
                refusal.inputs,
                refusal.missing,
            )
            self.session = self.session.with_refused(refused)
        if refusal.target or redraw:
            self.rerender()
        self.effects.append(
            ShowError(
                refusal.error_key,
                refusal.args or {},
                delete_after=refusal.delete_after,
                warning=refusal.warning,
            )
        )

    def complete(self) -> None:
        """The last step was answered: hand over to the parent, or commit."""
        mode = self.session.mode
        parent_id = self.session.parent_id
        answers = self.edited_answers()
        if parent_id is not None:
            self.session = self.session.with_status(Status.COMPLETED)
            index = mode.index if isinstance(mode, EditItem) else None
            self.effects.append(ResumeParent(parent_id, mode.kind, answers, index))
            return

        self.commit(mode.kind, {"answers": answers})

    def edited_answers(self) -> Mapping[str, Answer]:
        """Every answer, or only the edited steps' answers in an edit session."""
        mode = self.session.mode
        if not isinstance(mode, Edit):
            return self.session.answers

        edited = {
            key
            for step in self.steps
            if step.key in mode.keys
            for key in produced_keys(step)
        }
        return {
            key: answer for key, answer in self.session.answers.items() if key in edited
        }

    def advance(self, from_index: int) -> None:
        """Show the next allowed step, or complete when there is none."""
        nxt = self.next_key(from_index)
        if nxt is None:
            self.complete()
            return

        self.show(nxt)

    def review_key(self) -> str | None:
        """The key of the review step, when the steps in play have one."""
        for step in self.steps:
            if step.type == "review":
                return step.key
        return None

    def rerender(self) -> None:
        """Draw the current step again, without counting a step view."""
        key = self.session.cursor
        step = self.step(key)
        if step is None or isinstance(step, ListStep):
            return

        context = self.screen_context(key)
        screen = registry()[step.type].render(step, self.session, context)
        self.effects.append(Render(screen))

    def ensure_composition_answer(self) -> None:
        """A setup that walks its list always lists it, even with no item yet."""
        composition = self.definition.composition
        if composition is None or composition.appears_in == "panel":
            return

        if composition.key not in self.session.answers:
            self.session = self.session.with_answer(composition.key, Answer(()))

    def composition_items(self) -> tuple[Mapping[str, Answer], ...]:
        """The items answered under the composition, possibly none."""
        composition = self.definition.composition
        if composition is None:
            return ()

        answer = self.session.answers.get(composition.key)
        return tuple(answer.raw) if answer and answer.raw else ()

    def set_items(self, items: Sequence[Mapping[str, Answer]]) -> None:
        """Replace the composition items."""
        composition = self.definition.composition
        assert composition is not None
        self.session = self.session.with_answer(composition.key, Answer(tuple(items)))

    def merge_item(
        self, item: Mapping[str, Answer], index: int | None
    ) -> tuple[Mapping[str, Answer], ...]:
        """The items with `item` upserted by its unique key or at `index`."""
        composition = self.definition.composition
        assert composition is not None
        items = list(self.composition_items())
        unique = composition.items.unique_key()
        same = None

        if unique:
            wanted = raw_value(item.get(unique))
            same = next(
                (
                    position
                    for position, existing in enumerate(items)
                    if composition.items.same_item(
                        wanted, raw_value(existing.get(unique))
                    )
                    and position != index
                ),
                None,
            )
        target = same if same is not None else index
        if target is None or not 0 <= target < len(items):
            items.append(item)
        else:
            items[target] = item
            if same is not None and index is not None and index != same:
                del items[index]
        return tuple(items)

    def listed(self) -> Mapping[str, Any]:
        """The answers as the document they would save, for the review's pickers."""
        return to_document(self.steps, self.session.answers, self.locale)

    def seed_for_edit(self) -> dict[str, Answer]:
        """The answers so far: an edit from the review starts from them."""
        return dict(self.session.answers)

    def item_seed(self, index: int) -> dict[str, Answer]:
        """The answers of the item at `index` of the list answered so far."""
        answered = self.composition_items()
        return dict(answered[index]) if 0 <= index < len(answered) else {}

    def member_index(self, user_id: str) -> int | None:
        """Where the answered item of the member `user_id` sits."""
        composition = self.definition.composition
        assert composition is not None
        unique = composition.items.unique_key()
        assert unique
        return next(
            (
                position
                for position, item in enumerate(self.composition_items())
                if raw_value(item.get(unique)) == user_id
            ),
            None,
        )

    def remove_items(self, indexes: Sequence[int]) -> None:
        """Take the items out of the answers and show the same step again."""
        removed = set(indexes)
        remaining = [
            item
            for position, item in enumerate(self.composition_items())
            if position not in removed
        ]
        self.set_items(remaining)
        self.session = self.session.with_status(Status.ACTIVE)
        self.show(self.session.cursor or "")

    def open_found(self, _index: int) -> None:
        """A search belongs to a saved list: a setup never offers it."""
        self.redraw()

    def edit_finished(self, answers: Mapping[str, Answer]) -> None:
        """The edited answers replace the old ones, and the review shows again."""
        self.session = self.session.with_answers(answers)
        self.show(self.review_key() or self.session.cursor or "")

    def item_finished(
        self, event: events.ChildFinished, item: Mapping[str, Answer]
    ) -> None:
        """The item joins the list; the form moves on, or shows its card or review."""
        self.set_items(self.merge_item(item, event.index))
        cursor = self.session.cursor
        step = self.step(cursor)

        if isinstance(step, ListStep) and event.child_mode == "add_item":
            self.advance(self.index(cursor))
            return

        if isinstance(step, CardStep):
            self.rerender()
            return

        self.show(self.review_key() or cursor or "")

    def open_group(self, key: str) -> None:
        """A heading's Edit on the review: the setup back on the card group shown that
        draws what the heading lists, on its own screen and page, walking on from
        that card."""
        scope = self.scope()
        for card, holder in card_screens_of(self.steps, key):
            if evaluate(holder.when, scope):
                optional = configuration_card.optionals_of(card, self.step_context())
                session = self.session.moved_to(card.key).paging(holder.key in optional)
                self.session = session.opening(holder.key)
                self.rerender()
                return

        self.redraw()


def _recorded_error(error_key: str) -> str:
    return error_key.rpartition(".")[2].replace("_", "-")


def _tried(refusal: Refusal) -> str | None:
    typed = (refusal.args or {}).get("typed")
    return typed or next((value for value in refusal.inputs if value), None)


def _recorded_action(step: Step) -> str:
    return "composition" if step.type == "list" else step.type


def picker_base(definition: FormDefinition, locale: str) -> Screen:
    """The card a picker of the review or of the panel starts from: the feature's
    title and intro beside Keiko's picture, and its footer."""
    first = definition.steps[0]
    return _card(
        first.title.get(locale),
        first.description.get(locale) if first.description else "",
        first.footer.get(locale) if first.footer else "",
        "picker",
    )


def picker_screen(
    base: Screen,
    placeholder: str,
    options: tuple[ChoiceOption, ...],
    most: int,
    locale: str,
    action: str = "target",
) -> Screen:
    """The card `base` with one select over `options`, up to `most` of them, and a
    way back."""
    select = OptionSelect(
        "",
        placeholder,
        options,
        1,
        min(max(most, 1), max(len(options), 1)),
        action=action,
    )
    return replace(
        base,
        components=(select,),
        buttons=button_row("picker", "below", {"back": Pressed("picker_back")}, locale),
    )


def _card(title: str, description: str, footer: str, component: str) -> Screen:
    return Screen(
        title=title,
        description=description,
        flavour="components_v2",
        layout_footer=footer,
        component=component,
    )


def member_picker_screen(
    definition: FormDefinition,
    question: str,
    locale: str,
    several: bool = False,
    at_once: bool = False,
) -> Screen:
    """The member select of a list keyed by member, asking the shared response
    `question`; `at_once` answers on the pick."""
    composition = definition.composition
    assert composition is not None
    unique = composition.items.unique_key()
    assert unique
    step = next(step for step in composition.steps if unique in produced_keys(step))
    copy = f"commands.responses.{question}"
    pressed = {"back": Pressed("picker_back")}
    if not at_once:
        pressed["confirm"] = Pressed("confirm")
    screen = _card(
        text(f"{copy}.title", locale),
        text(f"{copy}.description", locale),
        step.footer.get(locale) if step.footer else "",
        "member_picker",
    )
    return replace(
        screen,
        components=(
            Picker(
                "",
                "user",
                text("texts.placeholders.user", locale),
                max_values=DiscordLimits.SELECT_VALUES if several else 1,
                slot="member",
                action="member" if at_once else "draft",
                required=at_once,
            ),
        ),
        buttons=button_row(
            "member_picker", "find" if at_once else "pick", pressed, locale
        ),
    )


def removal_screen(
    locale: str, names: Sequence[str], warning: str = "", footer: str = ""
) -> Screen:
    """The red card that removes the chosen items of a list, or goes back, closed by
    `footer`; a `warning` asks to wait first. Its title carries the bin, so its
    Remover carries none."""
    removing = "last" if warning else "many" if len(names) > 1 else "one"
    copy = block_texts(
        "commands.responses.remove",
        facts(
            GLOBAL,
            removing=removing,
            items="\n".join(markdown.list_item(name) for name in names),
            warning=warning,
        ),
        locale,
    )
    return replace(
        _card(copy["title"], copy["description"], footer, "dialog_remove"),
        buttons=button_row(
            "dialog_remove",
            "below",
            {"remove": Pressed("remove_items"), "back": Pressed("picker_back")},
            locale,
        ),
    )


def delete_screen(locale: str, feature: str, state: str, footer: str = "") -> Screen:
    """The red card that disables `feature` and deletes its settings, pauses it
    instead while it is on (in blue), or goes back, naming what is lost, closed by
    `footer`."""
    copy = block_texts(
        "commands.responses.delete",
        facts(GLOBAL, feature=feature, feature_state=state),
        locale,
    )
    pressed = {
        "delete_all": Pressed("confirm_lifecycle:disable"),
        "back": Pressed("picker_back"),
    }
    if state == "active":
        pressed["pause"] = Pressed("lifecycle:pause")
    return replace(
        _card(copy["title"], copy["description"], footer, "dialog_delete"),
        buttons=button_row("dialog_delete", "below", pressed, locale),
    )


def on_screen_requested(engine: Engine) -> None:
    """Show the current screen again: a modal was dismissed, a parent clicked."""
    engine.rerender()


def on_edit_requested(engine: Engine) -> None:
    """Edit: open a heading, a part, an item or a step, or ask which one."""
    event = engine.event
    assert isinstance(event, events.EditRequested)
    target = event.target or ""
    composition = engine.definition.composition
    items_target = composition is not None and target == composition.key

    if target.startswith("group:"):
        engine.open_group(target.split(":", 1)[1])
        return

    if "/" in target:
        _open_part_edit(engine, target)
        return

    if "$" in target:
        _open_item(engine, int(target.split("$", 1)[1]))
        return

    if target and not items_target:
        engine.open_child(Edit((target,)), engine.seed_for_edit())
        return

    if items_target and uses_member_picker(composition):
        open_member_picker(engine, "edit")
        return

    options = edit_options(engine.definition, engine.listed(), engine.locale)
    if items_target:
        options = tuple(
            option for option in options if option.value.startswith(f"{target}$")
        )
    _pick(engine, options, "edit", 1 if composition is not None else 25)


def _open_part_edit(engine: Engine, target: str) -> None:
    step_key, part = target.split("/", 1)
    step = next(
        (
            candidate
            for candidate in engine.definition.steps
            if candidate.key == step_key
        ),
        None,
    )
    declared = set(part_targets(engine.definition.steps).values())
    if isinstance(step, CardStep) and target in declared:
        engine.open_child(Edit((step_key,), part=part), engine.seed_for_edit())
        return

    engine.redraw()


def _open_item(engine: Engine, index: int) -> None:
    seed = engine.item_seed(index)
    if not seed:
        engine.redraw()
        return

    engine.open_child(EditItem(index), seed)


def open_member_picker(engine: Engine, awaiting: str) -> None:
    """Ask for a member of the list: to edit, to remove (several) or to find."""
    question = {"remove": "remove_member", "find": "search_member"}.get(
        awaiting, "edit_member"
    )
    engine.session = engine.session.with_status(
        Status.AWAITING, awaiting=f"member:{awaiting}"
    )
    screen = member_picker_screen(
        engine.definition,
        question,
        engine.locale,
        several=awaiting == "remove",
        at_once=awaiting == "find",
    )
    engine.effects.append(Render(screen))


def _pick(
    engine: Engine,
    options: tuple[ChoiceOption, ...],
    awaiting: str,
    most: int,
    select: str = "target",
) -> None:
    if not options or most < 1:
        engine.redraw()
        return

    base = picker_base(engine.definition, engine.locale)
    placeholder = text(f"texts.placeholders.{awaiting}", engine.locale)
    engine.session = engine.session.with_status(Status.AWAITING, awaiting=awaiting)
    engine.effects.append(
        Render(picker_screen(base, placeholder, options, most, engine.locale, select))
    )


def confirm_removal(engine: Engine, indexes: Sequence[int], warning: str = "") -> None:
    """Name the chosen items and ask before they go, or show the `warning` instead."""
    chosen = tuple(dict.fromkeys(indexes))
    names = _names(engine, chosen)
    engine.session = engine.session.with_chosen(chosen)
    footer = footer_of(engine.definition.steps[0], engine.locale)
    screen = removal_screen(engine.locale, names, warning, footer)
    engine.effects.append(Render(screen))


def _names(engine: Engine, indexes: Sequence[int]) -> list[str]:
    composition = engine.definition.composition
    assert composition is not None
    items = items_of(engine.listed(), composition.key)
    return [
        item_name(composition, items[index], index, engine.locale, styled=True)
        for index in indexes
        if 0 <= index < len(items)
    ]


def on_add_requested(engine: Engine) -> None:
    """Add: open the form again, empty, for one more item."""
    engine.open_child(AddItem(), {})


def on_remove_requested(engine: Engine) -> None:
    """Remove: ask which items of the list go."""
    composition = engine.definition.composition

    if _removable(engine) < 1:
        engine.redraw()
        return

    if uses_member_picker(composition):
        open_member_picker(engine, "remove")
        return

    options = remove_options(engine.definition, engine.listed(), engine.locale)
    _pick(engine, options, "remove", _removable(engine), "targets")


def _removable(engine: Engine) -> int:
    composition = engine.definition.composition
    if composition is None:
        return 0

    count = len(items_of(engine.listed(), composition.key))
    return count - kept_items(composition)


def on_target_chosen(engine: Engine) -> None:
    """A picker answered: act on the item or the step it names."""
    event = engine.event
    assert isinstance(event, events.TargetChosen)
    awaiting = engine.session.awaiting or ""
    composition = engine.definition.composition
    value = event.value

    if (
        composition is not None
        and value == composition.key
        and uses_member_picker(composition)
    ):
        open_member_picker(engine, awaiting)
        return

    if "$" in value:
        index = int(value.split("$", 1)[1])
        if awaiting == "remove":
            confirm_removal(engine, (index,))
        else:
            engine.open_child(EditItem(index), engine.item_seed(index))
        return

    engine.open_child(Edit(tuple(value.split(","))), engine.seed_for_edit())


def on_targets_chosen(engine: Engine) -> None:
    """The remove picker answered: name the chosen items and ask before they go."""
    event = engine.event
    assert isinstance(event, events.TargetsChosen)
    offered = {
        option.value
        for option in remove_options(engine.definition, engine.listed(), engine.locale)
    }
    chosen = tuple(dict.fromkeys(event.values))

    if engine.session.awaiting != "remove" or not chosen:
        engine.redraw()
        return

    if not set(chosen) <= offered or len(chosen) > _removable(engine):
        engine.session = engine.session.with_status(Status.ACTIVE)
        engine.effects.append(Notice("stale"))
        engine.rerender()
        return

    confirm_removal(engine, [int(value.split("$", 1)[1]) for value in chosen])


def on_removal_confirmed(engine: Engine) -> None:
    """Remove on the confirmation: the chosen items go, all of them at once."""
    if engine.session.awaiting != "remove_items" or not engine.session.chosen:
        engine.redraw()
        return

    engine.remove_items(engine.session.chosen)


def on_member_confirmed(engine: Engine) -> None:
    """Confirm on the member picker: act on the member drafted there."""
    awaiting = engine.session.awaiting or ""
    if not awaiting.startswith("member:"):
        engine.redraw()
        return

    drafted = engine.session.answers.get("member")
    chosen = list(drafted.raw) if drafted and isinstance(drafted.raw, list) else []
    if not chosen:
        engine.effects.append(ShowError("selection_required", delete_after=5))
        return

    if awaiting.endswith("remove"):
        _choose_members(engine, [str(user_id) for user_id in chosen])
        return

    _choose_member(engine, str(chosen[0]))


def on_member_chosen(engine: Engine) -> None:
    """A member picker answered: edit, remove or show that member's item."""
    event = engine.event
    assert isinstance(event, events.MemberChosen)
    if (engine.session.awaiting or "").endswith("remove"):
        _choose_members(engine, [event.user_id])
        return

    _choose_member(engine, event.user_id)


def _choose_member(engine: Engine, user_id: str) -> None:
    awaiting = engine.session.awaiting or ""
    index = engine.member_index(user_id)

    if index is None:
        _not_found(engine)
        return

    if awaiting.endswith("find"):
        engine.open_found(index)
        return

    engine.open_child(EditItem(index), engine.item_seed(index))


def _not_found(engine: Engine) -> None:
    engine.effects.append(ShowError("member_not_found", delete_after=None))


def _choose_members(engine: Engine, user_ids: Sequence[str]) -> None:
    found = [engine.member_index(user_id) for user_id in user_ids]
    indexes = [index for index in found if index is not None]
    if not indexes:
        _not_found(engine)
        return

    if len(indexes) > _removable(engine):
        engine.session = engine.session.with_status(Status.ACTIVE)
        engine.effects.append(Notice("stale"))
        engine.rerender()
        return

    confirm_removal(engine, indexes)


def on_child_finished(engine: Engine) -> None:
    """A child form ended: fold what it answered back into this session."""
    event = engine.event
    assert isinstance(event, events.ChildFinished)
    engine.session = engine.session.with_status(Status.ACTIVE)

    if event.cancelled:
        engine.rerender()
        return

    answers = {
        key: answer
        for key, answer in event.answers.items()
        if isinstance(answer, Answer)
    }

    if event.child_mode == "edit":
        engine.edit_finished(answers)
        return

    engine.item_finished(event, answers)


def on_aside(engine: Engine) -> None:
    """A read-only button: help, history, preview or a feature's own."""
    event = engine.event
    assert isinstance(event, events.Aside)
    engine.effects.append(RunAside(event.name, event.target))


def on_saved(engine: Engine, kind: str) -> None:
    """The feature wrote what `kind` asked: the session completes and says so."""
    engine.session = engine.session.with_status(Status.COMPLETED)
    engine.effects.append(Finalize(FINAL_KIND.get(kind, kind)))


def on_commit_failed(engine: Engine) -> None:
    """The feature raised: the session fails and the admin reads why."""
    event = engine.event
    assert isinstance(event, events.CommitFailed)
    engine.session = engine.session.with_status(Status.FAILED)
    kind = "duplicate" if event.error == "duplicate" else "error"
    engine.effects.append(Finalize(kind))
    engine.emit(
        "feature.commit_failed",
        commit_kind=event.kind,
        error_type=event.error,
        step_key=engine.session.cursor,
    )


def on_expired(engine: Engine) -> None:
    """Nobody clicked before the deadline, or Keiko stopped: abandoned with the cause,
    or completed once it saved."""
    event = engine.event
    assert isinstance(event, events.Expired)
    if engine.session.changes_saved:
        engine.session = engine.session.with_status(Status.COMPLETED)
    else:
        engine.emit("setup.abandoned", **engine.place(), reason=event.reason)
        engine.session = engine.session.with_status(Status.EXPIRED)
    engine.effects.append(Finalize("expired"))


def _on_started(form: Form) -> None:
    session = form.session
    if session.parent_id is None and session.mode.kind == "setup":
        form.emit("feature.setup_opened")
    if isinstance(session.mode, Edit) and session.mode.part is not None:
        _open_part(form, session.mode)
        return

    form.advance(-1)


def _open_part(form: Form, mode: Edit) -> None:
    step = form.step(mode.keys[0])
    if step is None:
        form.advance(-1)
        return

    form.session = form.session.moved_to(step.key)
    if isinstance(step, CardStep):
        index = next(
            (
                position
                for position, section in enumerate(step.sections)
                if section.key == mode.part
            ),
            None,
        )
        if index is None or configuration_card.opens_screen(step.sections[index]):
            form.rerender()
            return

        _open_section(form, step, index)
        return

    form.rerender()


def _on_answered(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.Answered)
    if event.step_key.startswith("section:"):
        _on_section_changed(form)
        return

    if (form.session.awaiting or "").startswith("member:"):
        on_member_confirmed(form)
        return

    step = form.step(form.session.cursor)
    if step is None or step.key != event.step_key:
        form.redraw()
        return

    if step.type == "review":
        _on_review_confirmed(form)
        return

    context = form.step_context()
    parsed = registry()[step.type].parse(step, event.payload, form.session, context)

    if isinstance(parsed, Refusal):
        form.refuse(parsed, step)
        return

    if _opens_optionals(form, step):
        _show_optionals(form, step)
        return

    if isinstance(step, TextStep) and event.payload is not None:
        listed = _typed_as_listed(form, step, parsed, event.payload)
        if listed is not None:
            form.refuse(listed, step)
            return

        form.session = form.session.with_answers(parsed)
        form.rerender()
        form.effects.extend(Announce(kind) for kind in modal.told(step, event.payload))
        return

    form.session = form.session.with_answers(parsed)
    form.emit(
        "setup.step_completed", step_key=step.key, step_action=_recorded_action(step)
    )
    form.advance(form.index(step.key))


def _opens_optionals(form: Form, step: Step | None) -> bool:
    if not isinstance(step, CardStep) or form.session.on_optionals:
        return False

    return configuration_card.has_optionals(step, form.session, form.step_context())


def _show_optionals(form: Form, step: Step) -> None:
    form.session = form.session.moved_to(step.key).paging(True)
    form.rerender()
    form.emit(
        "setup.step_viewed",
        step_key=step.key,
        step_action="optionals",
        step_index=form.index(step.key),
    )


def _on_aside(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.Aside)
    step = form.step(form.session.cursor)
    if event.name == "preview" and not event.target and isinstance(step, CardStep):
        refusal = configuration_card.preview_refusal(
            step, form.session, form.step_context()
        )
        if refusal is not None:
            form.effects.append(ShowError(refusal.error_key, warning=True))
            return
    on_aside(form)


def _on_drafted(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.Drafted)
    step = form.step(form.session.cursor)
    if step is None or step.key != event.step_key:
        form.redraw()
        return

    if isinstance(step, CardStep):
        refused = _roles_refused(event.refused, form.locale)
        if refused is not None and not any(event.changes.values()):
            form.session = form.session.renewed()
            _draw_again(form, step)
            _warn_of_refused_roles(form, step, refused)
            return

        _draft_card(form, step, event)

        if refused is not None:
            _warn_of_refused_roles(form, step, refused)
        return

    answers = {key: Answer(value) for key, value in event.changes.items()}
    form.session = form.session.with_answers(answers)

    if step.type == "single_choice":
        form.rerender()
        return

    form.effects.append(Ack())


def _roles_refused(refused: tuple[tuple[str, str], ...], locale: str) -> Warn | None:
    if not refused:
        return None

    block = "commands.responses.roles_not_assignable"
    lines = [
        filled(text(f"{block}.lines.{why}", locale), {"role": role})
        for role, why in refused
    ]
    warning = (
        lines[0]
        if len(lines) == 1
        else "\n".join(markdown.list_item(line) for line in lines)
    )
    above = any(why == "above" for _role, why in refused)
    admins = all(why in ("keiko_manager", "powerful") for _role, why in refused)
    return Warn(block, {"warning": warning, "above_keiko": above, "admin_only": admins})


def _warn_of_refused_roles(form: Form, step: CardStep, warning: Warn) -> None:
    recorded = _recorded_error(warning.block)
    form.emit(
        "setup.validation_failed",
        step_key=step.key,
        validation=recorded,
        error_key=recorded,
    )
    form.effects.append(warning)


def _draw_again(form: Form, step: CardStep) -> None:
    awaiting = form.session.awaiting or ""
    if awaiting.startswith("section:"):
        _open_section(form, step, int(awaiting.split(":", 1)[1]))
        return

    form.rerender()


def _draft_card(form: Form, step: CardStep, event: events.Drafted) -> None:
    context = form.step_context()
    changes = configuration_card.apply_drafts(
        step, event.changes, form.session, context
    )

    if isinstance(changes, Refusal):
        form.refuse(changes, step)
        return

    if _refused_as_listed(form, step, changes):
        return

    if _refused_as_premium(form, step, changes):
        return

    answer = configuration_card.draft(step, changes, form.session, context)
    form.session = form.session.with_answer(step.key, answer)
    picking = _picking_several(form, step)

    if picking is not None:
        _open_section(form, step, picking)
    else:
        _close_the_picker(form)
        _redraw_or_finish(form, step)
    _warn_of_powerful_roles(form, step, event)


def _redraw_or_finish(form: Form, step: Step) -> None:
    if _is_part_edit(form):
        _finish_part(form, step)
        return

    form.rerender()


def _is_part_edit(form: Form) -> bool:
    mode = form.session.mode
    if not isinstance(mode, Edit) or mode.part is None:
        return False

    step = form.step(mode.keys[0])
    if not isinstance(step, CardStep):
        return True

    return not any(
        section.key == mode.part and configuration_card.opens_screen(section)
        for section in step.sections
    )


def _finish_part(form: Form, step: Step) -> None:
    context = form.step_context()
    parsed = registry()[step.type].parse(step, None, form.session, context)
    form.session = form.session.with_status(Status.ACTIVE)
    if isinstance(parsed, Refusal):
        form.refuse(parsed, step, redraw=True)
        return

    form.session = form.session.with_answers(parsed)
    form.complete()


def _refused_as_listed(form: Form, step: CardStep, changes: Mapping[str, Any]) -> bool:
    """Refuse, on the card that adds or edits an item, a value of the list's unique
    key another item already holds, as it is picked: the card drawn again with that
    field empty and everything else kept, the refusal told under it once."""
    unique = _unique_key(form)
    if unique is None or unique not in changes:
        return False

    if not _held(form, unique, _one_value(changes[unique])):
        return False

    owner = next(one for one in step.sections if unique in owned_keys(one))
    kept = {**changes, unique: None}
    answer = configuration_card.draft(step, kept, form.session, form.step_context())
    form.session = form.session.with_answer(step.key, answer)
    _close_the_picker(form)
    args = {
        "field": owner.label.get(form.locale) if owner.label else "",
        "listing": "member" if owner.picks_members() else "item",
    }
    form.refuse(Refusal("item_already_listed", args), step, redraw=True)
    return True


def _refused_as_premium(form: Form, step: CardStep, changes: Mapping[str, Any]) -> bool:
    """Refuse, where it is picked, a choice the server cannot have yet: the card drawn
    again with that select back on the value it had and everything else kept, the
    reason told beside it once."""
    context = form.step_context()
    locked = configuration_card.locked_picks(step, changes, context)
    if not locked:
        return False

    kept = {key: value for key, value in changes.items() if key not in locked}
    answer = configuration_card.draft(step, kept, form.session, context)
    form.session = form.session.with_answer(step.key, answer).renewed()
    _close_the_picker(form)
    option = next(iter(locked.values()))
    form.refuse(Refusal("premium_option", {"option": option}), step, redraw=True)
    return True


def _typed_as_listed(
    form: Form, step: TextStep, parsed: Mapping[str, Answer], payload: Any
) -> Refusal | None:
    """The refusal of a typed value of the list's unique key another item already
    holds, while adding or editing one: its modal opens again on what was typed."""
    unique = _unique_key(form)
    answer = parsed.get(unique) if unique is not None else None
    if unique is None or not _held(form, unique, _one_value(raw_value(answer))):
        return None

    typed = payload.get("inputs") if isinstance(payload, Mapping) else [payload]
    args = {
        "field": step.title.get(form.locale) if step.title else "",
        "listing": "item",
    }
    inputs = tuple(str(value) for value in typed or ())
    return Refusal("item_already_listed", args, target=step.key, inputs=inputs)


def _unique_key(form: Form) -> str | None:
    composition = form.definition.composition
    return composition.items.unique_key() if composition else None


def _held(form: Form, unique: str, wanted: str) -> bool:
    """Whether another item of the list the card adds or edits one of already holds
    `wanted`, compared as the list compares two items."""
    composition = form.definition.composition
    building = isinstance(form.session.mode, (AddItem, EditItem))
    if composition is None or not wanted or not building:
        return False

    others = other_items(form.session, form.context.items)
    held = [unwrap(item.get(unique)) for item in others]
    return any(composition.items.same_item(wanted, one) for one in held)


def _one_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else ""
    return str(value or "")


def _close_the_picker(form: Form) -> None:
    awaiting = form.session.awaiting or ""
    if awaiting.startswith("section:") and not _is_part_edit(form):
        form.session = form.session.with_status(Status.ACTIVE)


def _warn_of_powerful_roles(form: Form, step: CardStep, event: events.Drafted) -> None:
    warning = next(
        (
            select.powerful_roles_warning
            for section in step.sections
            for select in section.picks()
            if select.key in event.changes and select.powerful_roles_warning
        ),
        None,
    )
    if warning is None or not event.warned:
        return

    roles = format_list(event.warned, "role")
    told = filled(warning.get(form.locale), {"roles": roles})
    form.effects.append(Warn("commands.responses.powerful_roles", {"warning": told}))


def _picking_several(form: Form, step: CardStep) -> int | None:
    awaiting = form.session.awaiting or ""
    if _is_part_edit(form) or not awaiting.startswith("section:"):
        return None

    index = int(awaiting.split(":", 1)[1])
    if 0 <= index < len(step.sections) and len(step.sections[index].picks()) > 1:
        return index
    return None


def _on_section_opened(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.SectionOpened)
    step = form.step(form.session.cursor)
    if isinstance(step, TextStep) and step.key == event.step_key:
        screen = modal.modal_screen(step, form.session, form.step_context())
        form.effects.append(OpenModal(screen, "modal", step.key))
        return

    if not isinstance(step, CardStep) or step.key != event.step_key:
        form.redraw()
        return

    if event.entry is not None:
        _open_entry(form, step, event.index, event.entry)
        return

    _open_section(form, step, event.index)


def _open_entry(form: Form, step: CardStep, index: int, entry: str) -> None:
    screen = configuration_card.open_entry(
        step, index, entry, form.session, form.step_context()
    )
    if screen is None:
        form.redraw()
        return

    form.effects.append(OpenModal(screen, "modal", f"section:{index}${entry}"))


def _open_section(form: Form, step: CardStep, index: int) -> None:
    section = step.sections[index]
    if section.adds_to():
        form.open_child(AddItem(), {})
        return

    if configuration_card.opens_screen(section):
        form.session = form.session.opening(section.key)
        form.rerender()
        return

    screen, changes = configuration_card.open_section(
        step, index, form.session, form.step_context()
    )
    if screen is None and not changes:
        form.rerender()
        return

    if changes is not None:
        answer = configuration_card.draft(
            step, changes, form.session, form.step_context()
        )
        form.session = form.session.with_answer(step.key, answer)
        _redraw_or_finish(form, step)

        return

    assert screen is not None
    if screen.flavour == "modal":
        form.effects.append(OpenModal(screen, "modal", f"section:{index}"))
    else:
        form.session = form.session.with_status(
            Status.ACTIVE, awaiting=f"section:{index}"
        )
        form.effects.append(Render(screen))


def _on_section_changed(form: Form) -> None:
    """A picker or modal of a card section reported a value."""
    event = form.event
    assert isinstance(event, events.Answered)
    step = form.step(form.session.cursor)
    if not isinstance(step, CardStep):
        form.redraw()
        return

    index, entry = events.section_of(str(event.step_key))
    payload = event.payload
    if entry is not None:
        typed = payload.get("inputs") if isinstance(payload, Mapping) else payload
        payload = {"inputs": typed, "entry": entry}
    changes = configuration_card.apply_change(
        step, index, payload, form.session, form.step_context()
    )

    if isinstance(changes, Refusal):
        form.refuse(changes, step)
        return

    if _refused_as_listed(form, step, changes):
        return

    if _refused_as_premium(form, step, changes):
        return

    answer = configuration_card.draft(step, changes, form.session, form.step_context())
    form.session = form.session.with_answer(step.key, answer).with_status(Status.ACTIVE)
    _redraw_or_finish(form, step)
    told = configuration_card.told(step, index, event.payload)
    form.effects.extend(Announce(kind) for kind in told)


def _on_section_reset(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.SectionReset)
    step = form.step(form.session.cursor)
    if not isinstance(step, CardStep):
        form.redraw()
        return

    context = form.step_context()
    changes = configuration_card.reset_section(
        step, event.index, form.session, context, event.entry
    )
    if isinstance(changes, Refusal):
        form.refuse(changes, step)
        return

    answer = configuration_card.draft(step, changes, form.session, context)
    form.session = form.session.with_answer(step.key, answer)
    form.rerender()


def _on_picker_closed(form: Form) -> None:
    parent_id = form.session.parent_id
    if _is_part_edit(form) and parent_id is not None:
        form.session = form.session.with_status(Status.CANCELLED)
        form.effects.append(ResumeParent(parent_id, "edit", {}, cancelled=True))
        return

    if form.session.awaiting is None and form.session.opened_group:
        form.session = form.session.opening(None)
    else:
        form.session = form.session.with_status(Status.ACTIVE)
    form.rerender()


def _on_back(form: Form) -> None:
    if form.session.on_optionals:
        form.session = form.session.paging(False)
        form.emit("setup.step_back", step_key=form.session.cursor)
        form.rerender()
        return

    current = form.index(form.session.cursor)
    previous = form.previous_key(current)

    if previous is None and form.returns_to_opener(form.session.cursor):
        _back_to_opener(form)
        return

    if previous is None and form.session.parent_id is not None:
        _back_to_parent(form, form.session.parent_id)
        return

    if previous is None:
        form.effects.append(Ack())
        return

    target = form.index(previous)
    forgotten: list[str] = []
    kept = listed_on_cards(form.definition.steps)

    for step in form.steps[target + 1 : current + 1]:
        if step.key not in kept:
            forgotten.extend(produced_keys(step))
    form.session = form.session.without(tuple(forgotten))
    form.emit("setup.step_back", step_key=form.session.cursor)
    _show_again(form, previous)


def _show_again(form: Form, key: str) -> None:
    landing = form.step(key)
    items = form.composition_items()
    if isinstance(landing, ListStep) and items:
        last = len(items) - 1
        form.open_child(EditItem(last), form.item_seed(last), cursor=key)
        return

    if _opens_optionals(form, landing):
        assert landing is not None
        _show_optionals(form, landing)
        return

    form.show(key)


def _back_to_parent(form: Form, parent_id: str) -> None:
    mode = form.session.mode
    index = mode.index if isinstance(mode, EditItem) else None
    form.session = form.session.with_status(Status.CANCELLED)
    form.effects.append(ResumeParent(parent_id, mode.kind, {}, index, cancelled=True))


def _back_to_opener(form: Form) -> None:
    form.session = form.session.with_status(Status.CANCELLED)
    form.emit("setup.discarded", **form.place(), reason="went_back")
    form.effects.append(ReturnToOpener())


def _on_item_removal_requested(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.ItemRemovalRequested)
    _, _, number = event.target.partition("$")
    answered = len(form.composition_items())

    if not number.isdigit() or int(number) >= answered or _removable(form) < 1:
        form.redraw()
        return

    confirm_removal(form, (int(number),))


def _on_child_finished(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.ChildFinished)
    if event.cancelled and isinstance(form.step(form.session.cursor), ListStep):
        form.session = form.session.with_status(Status.ACTIVE)
        _on_back(form)
        return

    on_child_finished(form)


def _on_review_confirmed(form: Form) -> None:
    review = form.definition.steps[-1]
    checked = registry()[review.type].parse(
        review, None, form.session, form.step_context()
    )

    if isinstance(checked, Refusal):
        form.refuse(checked, review)
        return

    if form.session.mode.kind == "dry_run":
        form.session = form.session.with_status(Status.COMPLETED)
        form.effects.append(Finalize("preview"))
        return

    form.commit("setup", {"answers": form.session.answers})


def _on_commit_succeeded(form: Form) -> None:
    event = form.event
    assert isinstance(event, events.CommitSucceeded)
    on_saved(form, event.kind)
    if event.kind == "setup":
        form.emit(
            "setup.completed",
            **form.place(),
            configured_steps=configured_steps(form.steps, form.session.answers),
            **_item_count(form),
        )


def _item_count(form: Form) -> dict[str, int]:
    composition = form.definition.composition
    answer = form.session.answers.get(composition.key) if composition else None
    if answer is None or not isinstance(answer.raw, (list, tuple)):
        return {}
    return {"item_count": len(answer.raw)}


HANDLERS: dict[type[events.Event], Callable[[Form], None]] = {
    events.Started: _on_started,
    events.Answered: _on_answered,
    events.Drafted: _on_drafted,
    events.SectionOpened: _on_section_opened,
    events.SectionReset: _on_section_reset,
    events.PickerClosed: _on_picker_closed,
    events.Back: _on_back,
    events.ReviewConfirmed: _on_review_confirmed,
    events.EditRequested: on_edit_requested,
    events.AddRequested: on_add_requested,
    events.RemoveRequested: on_remove_requested,
    events.ItemRemovalRequested: _on_item_removal_requested,
    events.TargetChosen: on_target_chosen,
    events.TargetsChosen: on_targets_chosen,
    events.RemovalConfirmed: on_removal_confirmed,
    events.MemberChosen: on_member_chosen,
    events.ChildFinished: _on_child_finished,
    events.ScreenRequested: on_screen_requested,
    events.Aside: _on_aside,
    events.CommitSucceeded: _on_commit_succeeded,
    events.CommitFailed: on_commit_failed,
    events.Expired: on_expired,
}

INTERNAL: tuple[type[events.Event], ...] = (
    events.ChildFinished,
    events.CommitSucceeded,
    events.CommitFailed,
    events.Expired,
)
ALWAYS_ALLOWED: tuple[type[events.Event], ...] = (events.Aside, events.Expired)

EngineType = TypeVar("EngineType", bound=Engine)


def settle(
    engine: EngineType,
    handlers: Mapping[type[events.Event], Callable[[EngineType], None]],
) -> Decision:
    """Guard, handle and close one decision: what every session shares."""
    session, event, context = engine.session, engine.event, engine.context
    rejected = _rejection(session, event)

    if rejected is not None:
        return _rejected(engine, rejected)

    if session.awaiting == "child" and isinstance(
        event, (events.Answered, events.Drafted)
    ):
        resumed = session.remember(event.event_id).touched(
            context.now, context.ttl_seconds
        )

        return Decision(resumed, (ResumeChild(),))

    handler = handlers.get(type(event))

    if handler is None:
        return Decision(session, (Notice("stale"),), rejected="unknown")

    handler(engine)
    return engine.decided()


def _rejected(engine: Engine, reason: str) -> Decision:
    """A duplicate does nothing; a stale click gets the current screen again."""
    session = engine.session
    if reason == "duplicate":
        return Decision(session, (), rejected=reason)

    if reason == "closed" and _ran_out(session):
        return Decision(session, (Finalize("expired"),), rejected=reason)

    if reason != "stale" or session.awaiting == "child":
        return Decision(session, (Notice(reason),), rejected=reason)

    engine.redraw()
    drew = any(not isinstance(effect, Ack) for effect in engine.effects)
    after = session.rendered() if drew else session
    return Decision(after, engine.stamped(tuple(engine.effects)), rejected=reason)


def _ran_out(session: FormSession) -> bool:
    if session.status is Status.EXPIRED:
        return True
    return session.status is Status.COMPLETED and session.changes_saved > 0


def _rejection(session: FormSession, event: events.Event) -> str | None:
    if session.has_seen(event.event_id):
        return "duplicate"

    if session.is_closed and not isinstance(event, ALWAYS_ALLOWED):
        return "closed"

    if isinstance(event, INTERNAL):
        return None

    stale = (
        event.expected_revision is not None
        and event.expected_revision < session.screen_revision
    )
    if stale and not isinstance(event, ALWAYS_ALLOWED):
        return "stale"

    if session.status is Status.COMMITTING and not isinstance(event, ALWAYS_ALLOWED):
        return "busy"
    return None


def shown_answers(
    definition: FormDefinition,
    session: FormSession,
    context: Context | None = None,
) -> Mapping[str, Answer]:
    """The answers as the screen shows them right now.

    While a card is open its answers live as one draft under the card's key,
    and until the first change there is no draft at all: what the admin reads
    on the screen is the card's initial state, defaults included.
    """
    shown = events.ScreenRequested("shown")
    form = Form(definition, session, shown, context or Context())
    answers = dict(session.answers)
    steps = form.steps or definition.steps
    for step in steps:
        if isinstance(step, CardStep):
            state = configuration_card.state_of(step, session, form.step_context())
            answers[step.key] = Answer(None, state)
    return answers


def setup_step(
    definition: FormDefinition,
    session: FormSession,
    context: Context | None = None,
) -> tuple[int, int] | None:
    """Which step of how many a setup's screen is on, the counter its children's
    screens read; None once the feature is saved."""
    counted = events.ScreenRequested("counted")
    return Form(definition, session, counted, context or Context()).counter()


def decide(
    definition: FormDefinition,
    session: FormSession,
    event: events.Event,
    context: Context | None = None,
) -> Decision:
    """The form session after `event`, the effects to run, the rules evaluated."""
    return settle(Form(definition, session, event, context or Context()), HANDLERS)
