"""The manager: the panel over a saved document, its screens and what its buttons do.

It decides on its own, over the sessions the panel opens; the form never
names it. Its Edit, Add and Remove open the form as a child session, and
what the child answers comes back here to be saved.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import app.core.markdown as markdown
from app.constants import Emojis
from app.core.conditions import Scope
from app.core.design import component_picture
from app.core.emoji import leading_emoji, without_leading_emoji
from app.core.facts import filled
from app.forms.form import events as ev
from app.forms.form.actions.action import (
    Context,
    caption,
    feature_name,
    footer_of,
    group_screen_of,
    label,
)
from app.forms.form.actions.configuration_card import pictured_members as on_card
from app.forms.form.actions.configuration_card import setting_heading, setting_select
from app.forms.form.actions.resume import kept
from app.forms.form.components import (
    Button,
    ChoiceOption,
    OptionSelect,
    Panel,
    PanelGroup,
    PanelPart,
    Screen,
)
from app.forms.form.copy import text
from app.forms.form.effects import (
    Ack,
    Announce,
    Commit,
    Finalize,
    Notice,
    Render,
    ReturnToOpener,
    ShowError,
    Warn,
)
from app.forms.form.form import (
    FINAL_KIND,
    Decision,
    Engine,
    confirm_removal,
    delete_screen,
    on_add_requested,
    on_aside,
    on_child_finished,
    on_commit_failed,
    on_edit_requested,
    on_expired,
    on_member_chosen,
    on_member_confirmed,
    on_removal_confirmed,
    on_remove_requested,
    on_saved,
    on_screen_requested,
    on_target_chosen,
    on_targets_chosen,
    open_member_picker,
    settle,
    steps_for,
)
from app.forms.form.form_state import (
    Answer,
    Edit,
    EditItem,
    FormSession,
    Mode,
    Status,
    raw_value,
)
from app.forms.form.form_yaml import (
    CardStep,
    ContentStep,
    FormDefinition,
    IntroStep,
    ListStep,
    Option,
    PanelGroupSpec,
    option_value,
    options_for,
    overridden_text,
    produced_keys,
)
from app.forms.form.looks import Pressed, button_row, one_button
from app.forms.form.profiles import Accounts, Looked, pictured_groups
from app.forms.form.responses.responses import (
    document_answers,
    document_values,
    item_answers,
    items_of,
)
from app.forms.form.responses.summary import (
    PanelRow,
    every_setting_has_a_button,
    group_list,
    item_heading,
    item_lines,
    item_name,
    kept_items,
    led_by_its_list,
    list_adder,
    list_adding,
    listed,
    panel_groups,
    panel_rows,
    placed,
    row_line,
    row_picture,
    row_value,
    step_title,
    titled_items,
    unwrap,
)


@dataclass(frozen=True)
class PanelPage:
    """One page of a list the panel turns through: its title, a line under it, items."""

    title: str
    lines: tuple[str, ...]
    description: str = ""


@dataclass(frozen=True)
class FoundItem:
    """What a feature adds to the screen of an item a search found: its lines."""

    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class Operation:
    """One of the feature's own operations: its name and what it does, which the
    panel's Actions draw beside the button that runs it."""

    title: str
    description: str
    button: Button


@dataclass(frozen=True)
class PanelExtras:
    """What a feature adds to its panel: rows, pages, found items, its views of the
    settings (`extra_buttons`, on the panel's row) and its operations (`actions`,
    the panel's Actions), and its state."""

    rows: Sequence[PanelRow] | None = None
    info: str = ""
    info_title: str = ""
    info_action: Button | None = None
    extra_buttons: Sequence[Button] = ()
    actions: Sequence[Operation] = ()
    enabled: bool = True
    pages: tuple[PanelPage, ...] = ()
    found: Mapping[str, FoundItem] = field(default_factory=dict)


@dataclass(frozen=True)
class OptionToggled(ev.Event):
    """One option of a multiple choice was turned on or off, on the screen."""

    target: str = ""
    value: str = ""
    turned_on: bool = False


@dataclass(frozen=True)
class PageTurned(ev.Event):
    """◀ or ▶ was pressed under the pages of the panel."""

    index: int = 0


@dataclass(frozen=True)
class SearchRequested(ev.Event):
    """The admin asked to find one item of the list by its member."""


@dataclass(frozen=True)
class Lifecycle(ev.Event):
    """Pause, resume or delete the settings was pressed on the panel."""

    action: str = ""


@dataclass(frozen=True)
class LifecycleConfirmed(ev.Event):
    """The delete confirmation's red button was pressed."""

    action: str = ""


class Manager(Engine):
    """A manage session's decision: the panel and what each of its buttons does."""

    def __init__(
        self,
        definition: FormDefinition,
        session: FormSession,
        event: ev.Event,
        context: Context,
        panel: PanelExtras,
    ) -> None:
        super().__init__(definition, session, event, context)
        self.panel = panel

    @property
    def document(self) -> Mapping[str, Any]:
        """The saved document the panel shows."""
        return self.context.document

    def rerender(self, saved: str = "") -> None:
        """Draw the panel again, or the screen of its own the admin is on; the panel
        says once that `saved`, the setting it names, was changed."""
        cursor = self.session.cursor or ""
        place, _, arg = cursor.partition(":")
        if place == "group":
            screen = group_screen(
                self.definition, self.document, self.locale, arg, self.panel
            )
            self.effects.append(Render(screen))
            return
        if place == "found" and arg.isdigit() and self.found_screen(int(arg)):
            return
        self.effects.append(Render(self.panel_screen(saved)))

    def panel_screen(self, saved: str = "") -> Screen:
        """The whole panel over the saved document, on the page the admin turned to,
        saying once that `saved` was changed, with a grey Back last when it was drawn
        over the screen that opened it."""
        cursor = self.session.cursor or ""
        place, _, arg = cursor.partition(":")
        page = int(arg) if place == "page" and arg.isdigit() else 0
        intro = self.definition.steps[0]
        own = intro.app_emoji if isinstance(intro, IntroStep) else ""
        screen = panel_screen(
            self.definition,
            self.document,
            self.locale,
            self.panel,
            page,
            self.context.accounts,
            self.context.app_emojis.get(own, ""),
            saved,
        )
        if not self.context.back_to_opener:
            return screen

        back = button_row("panel", "below", {"back": Pressed("back")}, self.locale)
        return replace(screen, buttons=(*screen.buttons, *back))

    def open_child(
        self,
        mode: Mode,
        answers: Mapping[str, Answer],
        cursor: str | None = None,
    ) -> None:
        """Open a child session under the panel, keeping the name of what it edits."""
        super().open_child(mode, answers, cursor)
        named = edited_name(self.definition, mode, self.locale)
        self.session = self.session.with_editing(named)

    def found_screen(self, index: int) -> bool:
        """Draw the item a search found, False when it is no longer saved."""
        composition = self.definition.composition
        items = self.stored_items()
        if composition is None or not 0 <= index < len(items):
            return False

        unique = composition.items.unique_key() or ""
        member = str(unwrap(items[index].get(unique)))
        screen = found_screen(
            self.definition,
            composition,
            items[index],
            index,
            self.locale,
            self.panel.found.get(member),
            self.context.member_pictures.get(member) or "",
        )
        self.effects.append(Render(screen))
        return True

    def open_found(self, index: int) -> None:
        """Show the item the search found, with its own Edit and Remove."""
        self.session = self.session.at(f"found:{index}")
        if not self.found_screen(index):
            self.session = self.session.at(None)
            self.effects.append(Render(self.panel_screen()))

    def in_group_screen(self) -> bool:
        """True while the admin is working inside one heading's own screen."""
        return bool((self.session.cursor or "").startswith("group:"))

    def commit_quietly(self, kind: str, payload: Mapping[str, Any]) -> None:
        """Write, then draw the same screen again instead of closing the session."""
        self.session = self.session.with_status(Status.COMMITTING, awaiting="quiet")
        self.effects.append(Commit(kind, payload, quiet=True))

    def commit_and_return(self, kind: str, payload: Mapping[str, Any]) -> None:
        """Write, then draw the panel again with what is saved now."""
        self.session = self.session.with_status(Status.COMMITTING, awaiting="panel")
        self.effects.append(Commit(kind, payload, quiet=True))

    def save(self, kind: str, payload: Mapping[str, Any]) -> None:
        """Write, quietly while a heading's own screen is open."""
        if self.in_group_screen():
            self.commit_quietly(kind, payload)
            return
        self.commit_and_return(kind, payload)

    def listed(self) -> Mapping[str, Any]:
        """The saved document: the panel's pickers list what is saved."""
        return self.document

    def seed_for_edit(self) -> dict[str, Answer]:
        """The saved settings: an edit from the panel starts from them."""
        return document_answers(self.document)

    def stored_items(self) -> list[dict[str, Any]]:
        """The items stored under the list, as the panel shows them."""
        composition = self.definition.composition
        assert composition is not None
        return items_of(self.document, composition.key)

    def item_seed(self, index: int) -> dict[str, Answer]:
        """The answers of the saved item at `index`."""
        items = self.stored_items()
        return item_answers(items[index]) if 0 <= index < len(items) else {}

    def member_index(self, user_id: str) -> int | None:
        """Where the saved item of the member `user_id` sits."""
        composition = self.definition.composition
        assert composition is not None
        unique = composition.items.unique_key()
        assert unique
        return next(
            (
                position
                for position, item in enumerate(self.stored_items())
                if str(unwrap(item.get(unique))) == user_id
            ),
            None,
        )

    def remove_items(self, indexes: Sequence[int]) -> None:
        """Save the list without the items at `indexes`, or turn off what needs them."""
        composition = self.definition.composition
        assert composition is not None
        items = self.stored_items()
        chosen = [index for index in indexes if 0 <= index < len(items)]
        removed = [items[index] for index in chosen]

        emptied = len(items) - len(chosen) < kept_items(composition)
        if chosen and emptied and composition.remove == "item":
            self.commit("disable", {"items": items})
            return
        left = [item for index, item in enumerate(items) if index not in chosen]
        if self.refused_by_rule({composition.key: tuple(left)}):
            return
        self.save("remove_item", {"indexes": chosen, "items": removed})

    def refused_by_rule(self, changes: Mapping[str, Any]) -> bool:
        """Refuse a change that leaves the form's own rule unmet, True when refused."""
        values = {**document_values(self.document), **changes}
        refusal = kept(self.definition, values, self.locale)
        if refusal is None:
            return False

        self.session = self.session.with_status(Status.ACTIVE)
        if refusal.warning:
            self.effects.append(Warn(refusal.error_key, refusal.args or {}))
        else:
            self.effects.append(ShowError(refusal.error_key, refusal.args or {}))
        self.rerender()
        return True

    def item_index(self, target: str) -> int | None:
        """The position `target` (`key$index`) names among the saved items."""
        _, _, number = target.partition("$")
        if not number.isdigit() or int(number) >= len(self.stored_items()):
            return None
        return int(number)

    def last_item_warning(self, index: int) -> str:
        """What removing the last item says: the item as the panel shows it, and why."""
        composition = self.definition.composition
        assert composition is not None and composition.last_item_warning is not None
        item = titled_items(composition, [self.stored_items()[index]], self.locale)[0]
        heading = item_heading(composition, index, self.locale)
        block = "\n".join((heading, *item_lines(item, self.locale)))

        feature = feature_name(self.definition, self.locale)
        warning = composition.last_item_warning.get(self.locale)
        return filled(warning, {"item": block, "feature": feature})

    def edit_finished(self, answers: Mapping[str, Answer]) -> None:
        """Save the edited settings, unless they leave the form's own rule unmet,
        keeping the names of the ones that changed."""
        if self.refused_by_rule({key: answer.raw for key, answer in answers.items()}):
            return

        named = changed_names(self.definition, self.document, answers, self.locale)
        if named:
            self.session = self.session.with_editing(named)
        self.commit_and_return("edit", {"answers": answers})

    def item_finished(
        self, event: ev.ChildFinished, item: Mapping[str, Answer]
    ) -> None:
        """Save the item, refusing an addition the saved list already holds."""
        composition = self.definition.composition
        assert composition is not None
        unique = composition.items.unique_key()

        if event.child_mode == "add_item" and unique:
            wanted = raw_value(item.get(unique))
            if any(
                composition.items.same_item(wanted, unwrap(existing.get(unique)))
                for existing in self.stored_items()
            ):
                self.refuse_change("item_already_registered")
                return
        kind = "add_item" if event.child_mode == "add_item" else "edit_item"
        self.save(kind, {"answers": item, "index": event.index})

    def refuse_change(self, copy: str) -> None:
        """Tell the admin why nothing was saved, then draw the same screen again."""
        self.session = self.session.with_status(Status.ACTIVE)
        self.effects.append(ShowError(copy))
        self.rerender()

    def open_group(self, key: str) -> None:
        """The screen a heading opens, with the rows it holds."""
        screen = group_screen(
            self.definition, self.document, self.locale, key, self.panel
        )
        self.session = self.session.at(f"group:{key}")
        self.effects.append(Render(screen))


def edited_name(definition: FormDefinition, mode: Mode, locale: str) -> str:
    """The name the panel gives what `mode` edits, without its emoji: a card's part,
    a step, or an item and its number; empty for anything else."""
    composition = definition.composition
    if isinstance(mode, EditItem) and composition is not None:
        return f"{step_title(composition.steps[0], locale)} #{mode.index + 1}"
    if not isinstance(mode, Edit) or not mode.keys:
        return ""

    step = definition.step(mode.keys[0])
    part = (
        next((one for one in step.sections if one.key == mode.part), None)
        if isinstance(step, CardStep)
        else None
    )
    named = part.label.get(locale) if part is not None else step_title(step, locale)
    return without_leading_emoji(named or feature_name(definition, locale))


def changed_names(
    definition: FormDefinition,
    document: Mapping[str, Any],
    answers: Mapping[str, Answer],
    locale: str,
) -> str:
    """The names the panel gives the settings `answers` changes in `document`,
    without their emoji, in the order the form declares them, joined."""
    before = document_values(document)
    defaults = {
        key: value
        for step in definition.steps
        if isinstance(step, CardStep)
        for key, value in step.defaults.items()
    }
    names: list[str] = []
    for key, named in _setting_names(definition, locale).items():
        answer = answers.get(key)
        kept = before.get(key, defaults.get(key))
        changed = answer is not None and _compared(answer.raw) != _compared(kept)
        if changed and named not in names:
            names.append(named)
    if len(names) < 2:
        return "".join(names)

    return f"{', '.join(names[:-1])}{text('texts.list_and', locale)}{names[-1]}"


def _compared(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(sorted(str(item) for item in value))
    return () if value is None or value == "" else (str(value),)


def _setting_names(definition: FormDefinition, locale: str) -> dict[str, str]:
    names: dict[str, str] = {}
    for step in definition.steps:
        if isinstance(step, CardStep):
            for field in step.fields:
                if not field.hidden:
                    named = step.label_of(field).get(locale)
                    names.setdefault(field.key, without_leading_emoji(named))
        elif isinstance(step, ContentStep) and not isinstance(step, ListStep):
            names.setdefault(step.key, without_leading_emoji(step_title(step, locale)))
    return names


def panel_screen(
    definition: FormDefinition,
    document: Mapping[str, Any],
    locale: str,
    panel: PanelExtras,
    page: int = 0,
    accounts: Accounts | None = None,
    emoji: str = "",
    saved: str = "",
) -> Screen:
    """The whole manager panel, each looked-up value with the picture `accounts`
    found for it, titled with the application `emoji` once one was uploaded, saying
    once that `saved`, the setting it names, was just changed."""
    first = definition.steps[0]
    named = first.title.get(locale)
    named = f"{emoji} {without_leading_emoji(named)}" if emoji else named
    paused = f" ({text('texts.paused_suffix', locale)})" if not panel.enabled else ""
    title = f"{named}{paused}"
    rows = (
        placed(panel.rows, definition, locale)
        if panel.rows is not None
        else panel_rows(definition, document, locale)
    )
    shown = [row for row in rows if not row.group_footer]
    empty = _empty_lists(definition, document)
    groups = panel_groups(shown, named, locale, empty, managed=True)
    looked = Looked({}, accounts or {}, locale)
    groups = pictured_groups(groups, definition, document, looked)
    grouped, beside = _beside(definition, rows, groups)
    grouped = _titled_settings(grouped, panel, locale)
    pages = _pages(definition, document, panel.pages, page, locale)
    footer = _footer(definition, document, rows, locale, empty, beside, bool(pages))
    reached = [
        _reached_by(definition, button)
        for group in (*footer, *grouped)
        for button in (*group.actions, *((group.button,) if group.button else ()))
    ]
    sections_cover = every_setting_has_a_button(
        definition, document, (*grouped, *pages), locale, rows, reached
    )
    described = (
        first.panel.description
        if isinstance(first, IntroStep) and first.panel
        else first.description
    )
    intro = described.get(locale) if described else ""
    if saved:
        told = filled(text("texts.panel_saved", locale), {"setting": saved})
        intro = f"{intro}\n\n{told}" if intro else told
    shown_panel = Panel(
        title=title,
        intro=intro,
        groups=(*grouped, *pages, *footer, *_operations(panel, locale)),
        info=panel.info,
        info_title=panel.info_title,
        info_action=panel.info_action,
        thumbnail=component_picture("panel"),
        edit_label=label("edit", locale),
        remove_label=label("remove_item", locale),
    )
    inline = _draws_its_list(definition, (*grouped, *pages, *footer))

    buttons = panel_buttons(definition, document, locale, panel, sections_cover, inline)
    return Screen(
        components=(shown_panel,),
        buttons=_without_its_emoji(buttons, leading_emoji(named)),
        flavour="components_v2",
        layout_footer=first.footer.get(locale) if first.footer else "",
        component="panel",
    )


def _without_its_emoji(buttons: Sequence[Button], emoji: str) -> tuple[Button, ...]:
    return tuple(
        replace(button, emoji=None) if emoji and button.emoji == emoji else button
        for button in buttons
    )


def _reached_by(definition: FormDefinition, button: Button) -> str:
    if button.action == "search" and definition.composition is not None:
        return definition.composition.key
    return button.action.partition(":")[2]


def _empty_lists(
    definition: FormDefinition, document: Mapping[str, Any]
) -> frozenset[str]:
    composition = definition.composition
    if composition is None or items_of(document, composition.key):
        return frozenset()
    return frozenset({composition.key})


def _draws_its_list(definition: FormDefinition, groups: Sequence[PanelGroup]) -> bool:
    composition = definition.composition
    if composition is None:
        return False
    screened = definition.groups.get(composition.group or "")
    if screened is not None and screened.collapsed:
        return True
    add = f"add:{composition.key}"
    actions = [part.button for group in groups for part in group.parts]
    actions += [button.action for group in groups for button in group.actions]
    actions += [
        button.action
        for group in groups
        for part in group.parts
        for button in part.actions
    ]
    return add in actions


def _beside(
    definition: FormDefinition,
    rows: Sequence[PanelRow],
    groups: Sequence[PanelGroup],
) -> tuple[tuple[PanelGroup, ...], frozenset[str]]:
    drawn = list(groups)
    moved: set[str] = set()
    for key, spec in definition.groups.items():
        target = spec.button.beside if spec.button else None
        footer = next((row for row in rows if row.group == key), None)
        if target is None or footer is None or not footer.group_footer:
            continue
        keys = {row.key for row in rows if row.group == target}
        index = next(
            (place for place, group in enumerate(drawn) if keys & set(group.keys)),
            None,
        )
        if index is None:
            continue
        button = Button(
            footer.group_footer, f"edit:group:{key}", emoji=footer.group_icon
        )
        drawn[index] = replace(drawn[index], button=button)
        moved.add(key)
    return tuple(drawn), frozenset(moved)


def _pages(
    definition: FormDefinition,
    document: Mapping[str, Any],
    pages: Sequence[PanelPage],
    page: int,
    locale: str,
) -> tuple[PanelGroup, ...]:
    if not pages:
        return ()
    index = min(max(page, 0), len(pages) - 1)
    shown = pages[index]
    heading = markdown.block_heading(shown.title)
    head = (heading, shown.description) if shown.description else (heading,)
    composition = definition.composition
    actions: tuple[Button, ...] = ()

    if len(pages) > 1:
        last = len(pages) - 1
        before, after = f"page:{max(index - 1, 0)}", f"page:{min(index + 1, last)}"
        pressed = {
            "previous_page": Pressed(before, disabled=index == 0),
            "next_page": Pressed(after, disabled=index == last),
        }
        actions = button_row("list", "pages", pressed, locale)
    if composition is None:
        return (PanelGroup(None, heading, (*head, *shown.lines), actions=actions),)

    if composition.search is not None:
        body = (*head, *shown.lines)
        keys = (composition.key,)
        return (PanelGroup(None, heading, body, actions=actions, keys=keys),)

    count = len(items_of(document, composition.key))
    add = list_adder(composition, count, f"add:{composition.key}", locale)
    part = PanelPart(composition.key, head, add, shown.lines, actions)
    return (PanelGroup(None, heading, (), (part,), keys=(composition.key,)),)


def _footer(
    definition: FormDefinition,
    document: Mapping[str, Any],
    rows: Sequence[PanelRow],
    locale: str,
    empty: frozenset[str],
    beside: frozenset[str] = frozenset(),
    paged: bool = False,
) -> tuple[PanelGroup, ...]:
    pressed: dict[str, Pressed] = {}
    composition = definition.composition
    searched = composition is not None and composition.search is not None
    if composition is not None and searched and composition.key not in empty:
        pressed["search"] = Pressed("search", description=caption("search", locale))
    if composition is not None and searched and paged:
        count = len(items_of(document, composition.key))
        adding = list_adding(composition, count, f"add:{composition.key}", locale)
        pressed["add"] = adding
    buttons = list(button_row("panel", "under_blocks", pressed, locale))
    entries: dict[str, Button] = {}
    for row in rows:
        if row.group in beside:
            continue
        if row.group_footer and row.group and row.group not in entries:
            entries[row.group] = Button(
                row.group_footer, f"edit:group:{row.group}", emoji=row.group_icon
            )
    buttons += entries.values()
    if not buttons:
        return ()
    return (PanelGroup(None, "", (), actions=tuple(buttons)),)


def _titled_settings(
    groups: Sequence[PanelGroup], panel: PanelExtras, locale: str
) -> tuple[PanelGroup, ...]:
    if not panel.actions or not groups or groups[0].heading:
        return tuple(groups)

    heading = markdown.block_heading(text("texts.panel_actions.settings", locale))
    first = groups[0]
    titled = replace(first, heading=heading, lines=(heading, *first.lines))
    return (titled, *groups[1:])


def _operations(panel: PanelExtras, locale: str) -> tuple[PanelGroup, ...]:
    if not panel.actions:
        return ()

    heading = markdown.block_heading(text("texts.panel_actions.title", locale))
    parts = tuple(
        PanelPart(
            operation.button.action,
            (
                markdown.label(operation.title),
                markdown.secondary(operation.description),
            ),
            operation.button,
        )
        for operation in panel.actions
    )
    return (PanelGroup(None, heading, (heading,), parts),)


def panel_buttons(
    definition: FormDefinition,
    document: Mapping[str, Any],
    locale: str,
    panel: PanelExtras,
    sections_cover: bool,
    inline: bool = False,
) -> tuple[Button, ...]:
    """Every manager button in the order the panel shows them, the views of the
    settings the feature adds first."""
    pressed: dict[str, Pressed] = {}

    if not sections_cover:
        pressed["edit"] = _pressed("edit", "edit", locale)
    if panel.enabled:
        pressed["pause"] = _pressed("pause", "lifecycle:pause", locale)
    else:
        pressed["unpause"] = _pressed("unpause", "lifecycle:unpause", locale)
    pressed["disable"] = _pressed("disable", "lifecycle:disable", locale)
    composition = definition.composition

    if composition is not None and not inline:
        count = len(items_of(document, composition.key))
        if count < composition.items.max:
            pressed["add"] = _pressed("add", "add", locale)
        if count > kept_items(composition) and composition.search is None:
            pressed["remove"] = _pressed("remove", "remove", locale)
    pressed["history"] = _pressed("history", "aside:history", locale)
    pressed["stats"] = _pressed("stats", "aside:stats", locale)
    pressed["help"] = _pressed("help", "aside:help", locale)

    return button_row("panel", "below", pressed, locale, panel.extra_buttons)


def _pressed(key: str, action: str, locale: str) -> Pressed:
    return Pressed(action, description=caption(key, locale))


def group_screen(
    definition: FormDefinition,
    document: Mapping[str, Any],
    locale: str,
    key: str,
    panel: PanelExtras | None = None,
) -> Screen:
    """One heading's settings on a screen of their own, with their own buttons; a
    collapsed heading's settings first, each picked among its options on its select,
    then its list."""
    built = panel.rows if panel is not None else None
    rows = [
        replace(row, group_screen=False)
        for row in (
            placed(built, definition, locale)
            if built is not None
            else panel_rows(definition, document, locale)
        )
        if row.group == key
    ]
    title = next((row.group_title for row in rows if row.group_title), key)
    icon = next((row.group_icon for row in rows if row.group_icon), "")
    rows = led_by_its_list(rows, title)
    collapsed = any(row.group_collapsed for row in rows)
    if collapsed:
        rows = sorted(rows, key=lambda row: row.composition is not None)
    values = {name: unwrap(value) for name, value in document.items()}
    blocks: list[PanelGroup] = []
    shared: dict[str, int] = {}
    for row in rows:
        select = _setting_select(definition, row, locale) if collapsed else None
        if select is not None:
            line = setting_heading(row.title)
            blocks.append(PanelGroup(None, "", (line,), select=select, joined=True))
            continue
        owner = _opened_with(definition, row)
        if owner is None:
            blocks += _group_blocks(definition, row, locale, title)
            continue
        if owner in shared:
            block = blocks[shared[owner]]
            part = block.parts[0]
            line = _group_line(row, locale)
            media = part.media or row_picture(row)
            grown = replace(part, lines=(*part.lines, line), media=media)
            blocks[shared[owner]] = replace(block, parts=(grown,))
            continue
        shared[owner] = len(blocks)
        part = PanelPart(owner, (_group_line(row, locale),), media=row_picture(row))
        blocks.append(PanelGroup(None, "", (), (part,)))
    return group_screen_of(
        f"{icon} {title}".strip(),
        _group_intro(definition, key, locale, Scope(values)),
        blocks,
        locale,
        footer_of(definition.steps[0], locale),
    )


def _setting_select(
    definition: FormDefinition, row: PanelRow, locale: str
) -> OptionSelect | None:
    return next(
        (
            setting_select(step, section, unwrap(row.value), locale)
            for step in definition.steps
            if isinstance(step, CardStep)
            for section in step.sections
            if section.keys.value == row.key and section.picks_one_option()
        ),
        None,
    )


def _opened_with(definition: FormDefinition, row: PanelRow) -> str | None:
    if row.style == "composition" or _toggled(definition, row.key):
        return None
    if row.target:
        return None if row.edit_label else row.target

    return next(
        (step.key for step in definition.steps if row.key in produced_keys(step)), None
    )


def _toggled(definition: FormDefinition, key: str) -> bool:
    return any(
        section.holds_several() and section.keys.value == key
        for step in definition.steps
        if isinstance(step, CardStep)
        for section in step.sections
    )


def _group_line(row: PanelRow, locale: str) -> str:
    return row_line(row, *row_value(row, locale))


def _group_intro(
    definition: FormDefinition, key: str, locale: str, scope: Scope
) -> str:
    """What this heading is for, in the words the mode in force asks for."""
    group: PanelGroupSpec | None = definition.groups.get(key)
    intro = group.screen_description() if group is not None else None
    if group is None or intro is None:
        return ""
    return overridden_text(intro, group.overrides, "description", scope).get(locale)


def _group_blocks(
    definition: FormDefinition, row: PanelRow, locale: str, title: str = ""
) -> list[PanelGroup]:
    if row.style == "composition" and row.composition is not None:
        return group_list(row, locale, title, row.group_collapsed)

    icon = "" if row.group_plain else row.icon or Emojis.FRISBEE_EMOJI
    options = options_for(definition.steps, row.key)
    if options and _toggled(definition, row.key):
        chosen = [str(found) for found in listed(unwrap(row.value))]
        choices = tuple(
            ChoiceOption(
                option.label.get(locale),
                str(option.value),
                selected=str(option.value) in chosen,
            )
            for option in options
        )
        heading = f"{icon} {markdown.label(f'{row.title}:')}".strip()
        return [
            PanelGroup(None, "", (heading,), choices=choices, choice_target=row.key)
        ]

    line = row_line(row, *row_value(row, locale))
    target = row.target or row.key
    editing = Pressed(f"edit:{target}", row.edit_label)
    edit = one_button("panel", "block", "edit", editing)
    beside = None if row.edit_label is None else edit
    part = PanelPart(target, (line,), beside, media=row_picture(row))
    return [PanelGroup(None, "", (), (part,))]


def found_screen(
    definition: FormDefinition,
    composition: ListStep,
    item: Mapping[str, Any],
    index: int,
    locale: str,
    extra: FoundItem | None = None,
    picture: str = "",
) -> Screen:
    """The item a search found under a bare title, its lines, picture, Edit, Remove."""
    target = f"{composition.key}${index}"
    named = composition.items.unique_key()
    titled = {
        key: entry
        for key, entry in titled_items(composition, [item], locale)[0].items()
        if key != named
    }
    name = item_name(composition, item, index, locale, styled=True)
    found = composition.search.title() if composition.search is not None else None
    title = (
        filled(found.get(locale), {"item": name})
        if found
        else f"{composition.emoji or ''} {name}".strip()
    )
    extra = extra or FoundItem()
    block = PanelGroup(
        None,
        title,
        (*item_lines(titled, locale), *extra.lines),
        actions=button_row(
            "member_picker",
            "found",
            {
                "edit": Pressed(f"edit:{target}"),
                "remove": Pressed(f"remove_this:{target}"),
            },
            locale,
        ),
        keys=(target,),
        thumbnail=picture,
    )
    first = definition.steps[0]
    shown = Panel(title=title, intro="", groups=(block,))
    back = {"back": Pressed("picker_back")}
    return Screen(
        components=(shown,),
        buttons=button_row("member_picker", "found_below", back, locale),
        flavour="components_v2",
        layout_footer=first.footer.get(locale) if first.footer else "",
        component="member_picker",
    )


def _on_started(manager: Manager) -> None:
    manager.session = manager.session.at(None)
    manager.effects.append(Render(manager.panel_screen()))
    manager.emit("feature.manager_opened", enabled=manager.panel.enabled)


def _on_drafted(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, ev.Drafted)
    options = {key: options_for(manager.definition.steps, key) for key in event.changes}
    if manager.in_group_screen() and options and all(options.values()):
        _save_picked(manager, options, event.changes)
        return

    answers = {key: Answer(value) for key, value in event.changes.items()}
    manager.session = manager.session.with_answers(answers)
    manager.effects.append(Ack())


def _save_picked(
    manager: Manager,
    options: Mapping[str, tuple[Option, ...] | None],
    changes: Mapping[str, Any],
) -> None:
    chosen = {
        key: option_value(options[key] or (), listed(picked)[0] if picked else None)
        for key, picked in changes.items()
    }
    if manager.refused_by_rule(chosen):
        return

    answers = {key: Answer(value) for key, value in chosen.items()}
    manager.save("edit", {"answers": answers})


def _on_picker_closed(manager: Manager) -> None:
    cursor = manager.session.cursor or ""
    on_own_screen = cursor.startswith(("group:", "found:"))
    if on_own_screen and manager.session.status is not Status.AWAITING:
        manager.session = manager.session.at(None)
        manager.effects.append(Render(manager.panel_screen()))
        return
    manager.session = manager.session.with_status(Status.ACTIVE)
    manager.rerender()


def _on_back(manager: Manager) -> None:
    if not manager.context.back_to_opener:
        manager.redraw()
        return

    ended = Status.COMPLETED if manager.session.changes_saved else Status.CANCELLED
    manager.session = manager.session.with_status(ended)
    manager.effects.append(ReturnToOpener())


def _on_item_removal_requested(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, ev.ItemRemovalRequested)
    composition = manager.definition.composition
    index = manager.item_index(event.target)

    if composition is None or index is None:
        manager.redraw()
        return
    each = composition.remove == "item"
    only = each and len(manager.stored_items()) <= kept_items(composition)
    confirm_removal(manager, (index,), manager.last_item_warning(index) if only else "")


def _on_page_turned(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, PageTurned)
    manager.session = manager.session.at(f"page:{max(event.index, 0)}")
    manager.effects.append(Render(manager.panel_screen()))


def _on_search_requested(manager: Manager) -> None:
    composition = manager.definition.composition
    if composition is None or composition.search is None:
        manager.redraw()
        return
    open_member_picker(manager, "find")


def _on_option_toggled(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, OptionToggled)
    manager.commit_quietly(
        "toggle",
        {"key": event.target, "value": event.value, "turned_on": event.turned_on},
    )


def _on_lifecycle(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, Lifecycle)
    if event.action in ("pause", "unpause"):
        manager.commit_and_return(event.action, {})
        return
    if event.action != "disable":
        manager.redraw()
        return
    state = "active" if manager.panel.enabled else "paused"
    footer = footer_of(manager.definition.steps[0], manager.locale)
    named = feature_name(manager.definition, manager.locale)
    screen = delete_screen(manager.locale, named, state, footer)
    manager.session = manager.session.with_status(Status.AWAITING, awaiting="disable")
    manager.effects.append(Render(screen))


def _on_lifecycle_confirmed(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, LifecycleConfirmed)
    if manager.session.awaiting != "disable" or event.action != "disable":
        manager.redraw()
        return
    manager.commit("disable", {})


def _on_commit_succeeded(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, ev.CommitSucceeded)
    if manager.session.awaiting in ("quiet", "panel"):
        edited = manager.session.editing if event.kind in ("edit", "edit_item") else ""
        manager.session = manager.session.with_status(Status.ACTIVE)
        manager.session = manager.session.with_change_saved()
        if (manager.session.cursor or "").startswith("found:"):
            manager.session = manager.session.at(None)
        manager.rerender(edited)
        if event.kind in ("pause", "unpause"):
            manager.effects.append(Announce(FINAL_KIND[event.kind]))
        return
    on_saved(manager, event.kind)


def _on_commit_failed(manager: Manager) -> None:
    event = manager.event
    assert isinstance(event, ev.CommitFailed)
    refused = event.error in ("stale", "duplicate")

    if refused and not manager.document:
        ended = Status.COMPLETED if manager.session.changes_saved else Status.CANCELLED
        manager.session = manager.session.with_status(ended)
        manager.effects.append(Finalize("closed"))
    elif event.error == "stale":
        manager.session = manager.session.with_status(Status.ACTIVE)
        manager.effects.append(Notice("stale"))
        manager.rerender()
    elif event.error == "duplicate" or manager.session.awaiting == "quiet":
        copy = "item_already_registered" if refused else "generic"
        manager.refuse_change(copy)
    else:
        on_commit_failed(manager)


HANDLERS: dict[type[ev.Event], Callable[[Manager], None]] = {
    ev.Started: _on_started,
    ev.Answered: on_member_confirmed,
    ev.Drafted: _on_drafted,
    ev.PickerClosed: _on_picker_closed,
    ev.Back: _on_back,
    ev.EditRequested: on_edit_requested,
    ev.AddRequested: on_add_requested,
    ev.RemoveRequested: on_remove_requested,
    ev.ItemRemovalRequested: _on_item_removal_requested,
    OptionToggled: _on_option_toggled,
    ev.TargetChosen: on_target_chosen,
    ev.TargetsChosen: on_targets_chosen,
    ev.RemovalConfirmed: on_removal_confirmed,
    ev.MemberChosen: on_member_chosen,
    ev.ChildFinished: on_child_finished,
    ev.ScreenRequested: on_screen_requested,
    PageTurned: _on_page_turned,
    SearchRequested: _on_search_requested,
    Lifecycle: _on_lifecycle,
    LifecycleConfirmed: _on_lifecycle_confirmed,
    ev.Aside: on_aside,
    ev.CommitSucceeded: _on_commit_succeeded,
    ev.CommitFailed: _on_commit_failed,
    ev.Expired: on_expired,
}


def decide(
    definition: FormDefinition,
    session: FormSession,
    event: ev.Event,
    context: Context | None = None,
    panel: PanelExtras | None = None,
) -> Decision:
    """The manage session after `event`, and what must happen next."""
    manager = Manager(
        definition, session, event, context or Context(), panel or PanelExtras()
    )
    return settle(manager, HANDLERS)


def pictured_members(
    definition: FormDefinition,
    session: FormSession,
    context: Context,
    event: ev.Event | None = None,
) -> tuple[str, ...]:
    """The members the session's next screen may picture: its cards', the item its
    search found, and a member just chosen."""
    pictured = [
        member
        for step in steps_for(definition, session.mode)
        if isinstance(step, CardStep)
        for member in on_card(step, session, context)
    ]
    place, _, index = (session.cursor or "").partition(":")
    composition = definition.composition
    if place == "found" and index.isdigit() and composition is not None:
        items = items_of(context.document, composition.key)
        if int(index) < len(items):
            unique = composition.items.unique_key() or ""
            pictured.append(str(unwrap(items[int(index)].get(unique))))
    if isinstance(event, ev.MemberChosen) and event.user_id:
        pictured.append(event.user_id)
    return tuple(dict.fromkeys(member for member in pictured if member.isdigit()))
