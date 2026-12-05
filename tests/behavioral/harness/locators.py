"""Find components on screen and dispatch clicks through the real code path.

The repo wires component callbacks in four patterns (see
docs/form-configuration.md and the harness self-tests):
1. attribute-shadowed callback (`self.callback = coro` in __init__);
2. subclass with `async def callback(self, interaction)`;
3. `@discord.ui.button` decorator (callback wrapper injects the item);
4. no item callback at all — LayoutViews route clicks through
   `View.interaction_check` reading `interaction.data["custom_id"]`.
"""
import re
from typing import Any, Callable, Iterator, List, Optional

import discord

from app.forms.discord.interactions import decode
from app.core.utils import ml
from tests.behavioral.harness.errors import LocatorError
from tests.behavioral.harness.normalizer import named_custom_id

# Semantic aliases -> (i18n label key | None, explicit custom_ids)
_ALIASES = {
    "continue": ("buttons.confirm.label", ["card_confirm"]),
    "confirm": ("buttons.confirm.label", ["card_confirm"]),
    "configure": (None, []),
    "cancel": ("buttons.cancel.label", ["card_cancel", "cancel_design"]),
    "back": ("buttons.back.label", ["card_back", "picker_back", "back_design"]),
    "done": (None, ["card_done"]),
    "edit": ("buttons.edit.label", []),
    "add": ("buttons.add.label", []),
    "remove": ("buttons.remove.label", []),
    "pause": ("buttons.pause.label", []),
    "unpause": ("buttons.unpause.label", []),
    "disable": ("buttons.disable.label", []),
    "delete_all": ("buttons.delete_all.label", []),
    "help": ("buttons.help.label", []),
    "preview": ("buttons.preview.label", []),
    "history": ("buttons.history.label", []),
}

# Semantic aliases -> the `action[:arg]` targets the new engine's codec gives them
_CODEC_TARGETS = {
    "continue": ("confirm",),
    "confirm": ("confirm",),
    "configure": ("confirm",),
    "cancel": ("cancel",),
    "back": ("back", "picker_back"),
    "done": ("done",),
    "edit": ("edit",),
    "add": ("add",),
    "remove": ("remove",),
    "pause": ("lifecycle:pause",),
    "unpause": ("lifecycle:unpause",),
    "disable": ("lifecycle:disable",),
    "delete_all": ("confirm_lifecycle:disable",),
    "help": ("aside:help",),
    "preview": ("aside:preview",),
    "history": ("aside:history",),
    "remove_items": ("remove_items",),
    "search": ("search",),
}

_SELECT_TYPES = (
    discord.ui.Select, discord.ui.ChannelSelect, discord.ui.RoleSelect,
    discord.ui.UserSelect, discord.ui.MentionableSelect,
)


def walk_items(view: Any) -> Iterator[Any]:
    """Depth-first over classic Views and LayoutView containers/sections."""
    if view is None:
        return
    for item in view.children:
        yield item
        for child in walk_items(item) if hasattr(item, "children") else []:
            yield child
        accessory = getattr(item, "accessory", None)
        if accessory is not None:
            yield accessory


def clickable_items(surface: Any) -> List[Any]:
    """The items a user can actually interact with on `surface`.

    A FakeMessage carries `registered_items`, the snapshot taken when the
    message was sent or edited — the same model as discord.py's ViewStore,
    which maps message -> item at registration time. A bare view (older
    call sites, introspection in tests) is walked live."""
    registered = getattr(surface, "registered_items", None)
    if registered is not None:
        return registered
    return list(walk_items(surface))


def clickable_targets(surface: Any) -> List[str]:
    """Human-readable list of what could be clicked, for error messages."""
    targets = []
    for item in clickable_items(surface):
        if isinstance(item, discord.ui.Button):
            provided = getattr(item, "_provided_custom_id", False)
            custom = named_custom_id(item, item.custom_id) if provided else None
            targets.append(f"button label={item.label!r} custom_id={custom!r}")
        elif isinstance(item, _SELECT_TYPES):
            targets.append(f"{type(item).__name__} placeholder={item.placeholder!r}")
    return targets


def _resolve_alias(target: str, locale) -> tuple:
    """Return (labels, custom_ids, codec targets) a target may match."""
    labels, custom_ids = [target], [target]
    parts = target.split(":", 1)
    if parts[0] == "design" and len(parts) == 2:
        return [], [f"design_{parts[1]}"], [target]
    if parts[0] == "option" and len(parts) == 2:
        return [parts[1]], [], []
    alias = _ALIASES.get(target.lower())
    if alias:
        label_key, ids = alias
        if label_key:
            label = ml(label_key, locale=str(locale))
            if label:
                labels.append(label)
        custom_ids.extend(ids)
    codecs = list(_CODEC_TARGETS.get(target.lower(), ()))
    if ":" in target and target not in codecs:
        # A target that names an action and its argument matches the component
        # carrying it, without an alias for every one of them.
        codecs.append(target)
    return labels, custom_ids, codecs


def codec_target(item: Any) -> Optional[str]:
    """`action[:arg]` of a component the new engine drew, else None."""
    component = decode(getattr(item, "custom_id", None) or "")
    return component.target if component else None


def codec_matches(item: Any, targets) -> bool:
    """An `action` alone matches whatever argument the component carries."""
    component = decode(getattr(item, "custom_id", None) or "")
    if component is None:
        return False
    return component.target in targets or component.action in targets


SectionKey = Callable[[Any], Optional[str]]

# A card section is named by its key, never by its position on the card.
SECTION_TARGETS = {"customize": "section", "reset": "reset"}


def section_target(target: str) -> Optional[tuple]:
    """(codec action, section key) of a card-section target, else None."""
    kind, _, key = target.partition(":")
    if kind in SECTION_TARGETS and key:
        return SECTION_TARGETS[kind], key
    return None


def _find_section_button(surface: Any, action: str, key: str,
                         section_key: SectionKey) -> discord.ui.Button:
    sections = []
    for item in clickable_items(surface):
        component = decode(getattr(item, "custom_id", None) or "")
        if not isinstance(item, discord.ui.Button) or component is None:
            continue
        if component.action != action:
            continue
        found = section_key(item)
        sections.append(found)
        if found == key:
            return item
    raise LocatorError(
        f"no card section {key!r} on screen (sections with a {action!r} button: "
        f"{sections}).\nOn screen: {clickable_targets(surface)}"
    )


def find_button(surface: Any, target: str, locale,
                section_key: Optional[SectionKey] = None) -> discord.ui.Button:
    """The button `target` names on `surface`.

    `customize:<key>` / `reset:<key>` name a card section by its key, which
    `section_key` reads off a section button (the driver passes it)."""
    items = clickable_items(surface)

    section = section_target(target)
    if section is not None:
        if section_key is None:
            raise LocatorError(f"{target!r} names a card section: click it through "
                               "the scenario, which knows the card on screen")
        return _find_section_button(surface, *section, section_key)

    if target.startswith("section:"):
        # The manager panel gives every section its own edit button, all with
        # the same label — the step it opens is what tells them apart.
        step_key = target.split(":", 1)[1]
        for item in items:
            if getattr(item, "step_key", None) == step_key:
                return item
        raise LocatorError(
            f"no section button opens step {step_key!r}.\n"
            f"On screen: {clickable_targets(surface)}"
        )

    labels, custom_ids, codec_targets = _resolve_alias(target, locale)
    lowered = [label.lower() for label in labels]

    for item in items:
        if not isinstance(item, discord.ui.Button):
            continue
        if not getattr(item, "_provided_custom_id", False):
            continue
        if named_custom_id(item, item.custom_id) in custom_ids:
            return item
    for item in items:
        if isinstance(item, discord.ui.Button) and codec_matches(item, codec_targets):
            return item
    for item in items:
        if not isinstance(item, discord.ui.Button):
            continue
        if (item.label or "").lower() in lowered:
            return item
    if target.startswith("option:"):
        for item in items:
            if isinstance(item, discord.ui.Button) and block_name(item).lower() in lowered:
                return item
    raise LocatorError(
        f"no button matches target {target!r} "
        f"(tried labels={labels}, custom_ids={custom_ids}).\n"
        f"On screen: {clickable_targets(surface)}"
    )


BLOCK_NAME = re.compile(r"(?:(?P<emoji>\S+) )?\*\*(?P<name>[^*]+)\*\*")


def block_name(button: Any) -> str:
    """The name a block option opens with (`<emoji> **<name>**`, its emoji back in
    front), the button beside it its Choose; empty for a button in no such block."""
    section = getattr(button, "parent", None)
    if not isinstance(section, discord.ui.Section):
        return ""
    first = next(
        (child.content for child in section.children
         if isinstance(child, discord.ui.TextDisplay)),
        "",
    ).split("\n", 1)[0]
    found = BLOCK_NAME.fullmatch(first)
    if found is None:
        return ""
    return " ".join(part for part in found.group("emoji", "name") if part)


def wrapped(item: Any) -> Any:
    """The button or select a dynamic item routed by its custom id wraps, else the item."""
    return item.item if isinstance(item, discord.ui.DynamicItem) else item


def find_select(surface: Any, target: Optional[str]) -> Any:
    """The select `target` names on `surface` (its YAML key, custom id or
    placeholder), or the one select on it; a select Keiko routes by its custom id
    alone is returned as its dynamic item."""
    view = getattr(surface, "view", None) if hasattr(surface, "registered_items") else surface
    selects = [
        item for item in clickable_items(surface) if isinstance(wrapped(item), _SELECT_TYPES)
    ]
    if not selects:
        raise LocatorError(f"no select on screen. On screen: {clickable_targets(surface)}")
    if target is None:
        if len(selects) == 1:
            return selects[0]
        raise LocatorError(
            f"{len(selects)} selects on screen, pass target= "
            f"(placeholders: {[wrapped(s).placeholder for s in selects]})"
        )
    named = getattr(view, "selects", None)      # MultiSelectView: YAML key -> select
    if isinstance(named, dict) and target in named:
        return named[target]
    for select in selects:
        shown = wrapped(select)
        provided = getattr(shown, "_provided_custom_id", False)
        if provided and named_custom_id(shown, shown.custom_id) == target:
            return select
        if codec_target(shown) == f"draft:{target}":
            return select
        if (shown.placeholder or "").lower() == target.lower():
            return select
    raise LocatorError(
        f"no select matches target {target!r} "
        f"(placeholders: {[wrapped(s).placeholder for s in selects]})"
    )


def _has_custom_callback(item: Any) -> bool:
    if "callback" in item.__dict__:            # pattern 1 (shadowed) and 3 (decorator wrapper)
        return True
    return type(item).callback is not discord.ui.Item.callback   # pattern 2 (subclass)


def _view_of(view_or_item: Any) -> Any:
    return getattr(view_or_item, "view", None) or view_or_item


async def dispatch_click(view: Any, button: discord.ui.Button, interaction) -> None:
    """Route the click the way discord.py's ViewStore would.

    The liveness check mirrors `ViewStore.dispatch_view`: the store maps
    message -> item at send/edit time but reads `item.view` at dispatch time,
    so an item whose view was cleared without editing the message is found
    and then silently discarded. Discord shows the user "This interaction
    failed"; here it fails the scenario with the real warning text."""
    if button.view is None:
        raise LocatorError(
            f"View interaction referencing unknown view for item {button!r}. "
            "Discarding — discord.py drops this click: the message still "
            "shows the button, but its view was cleared or replaced without "
            "editing the message, so every click on it dies silently."
        )
    if _has_custom_callback(button):
        await button.callback(interaction)
        return
    owner = button.view or view
    check = type(owner).interaction_check
    base_checks = (discord.ui.View.interaction_check,
                   getattr(discord.ui.LayoutView, "interaction_check",
                           discord.ui.View.interaction_check))
    if check not in base_checks:
        await owner.interaction_check(interaction)
        return
    raise LocatorError(
        f"button {button.label!r} has no callback and its view "
        f"{type(owner).__name__} has no interaction_check router"
    )
