"""Normalize Discord objects into stable, user-visible dicts.

Rules:
- never snapshot raw Discord objects;
- auto-generated custom_ids (random per construction) are excluded — only
  ids explicitly provided by production code appear as "action";
- session-coded ids (`k:<session>:<revision>:<action>`, the new engine's
  codec) are excluded the same way: they change on every render by design;
- an id a view makes its own (`<name>:<view id>`) appears as its `<name>`;
- timestamps are dropped; URLs reduced to their basename;
- the word joiner that keeps a heading's hyphenated word whole is dropped, as
  invisible as an id.
"""

import os
from typing import Any

import discord

from app.constants import Style


def _basename(url: str | None) -> str | None:
    if not url:
        return None
    return os.path.basename(url.split("?")[0])


def normalize_embed(embed: discord.Embed | None) -> dict[str, Any] | None:
    if embed is None:
        return None
    return {
        "title": embed.title,
        "description": embed.description,
        "fields": [
            {"name": field.name, "value": field.value, "inline": field.inline}
            for field in embed.fields
        ],
        "footer": embed.footer.text if embed.footer else None,
        "color": embed.colour.value if embed.colour else None,
        "thumbnail": _basename(embed.thumbnail.url if embed.thumbnail else None),
        "image": _basename(embed.image.url if embed.image else None),
    }


SESSION_ID_PREFIX = "k:"


def is_session_coded(custom_id: str | None) -> bool:
    return bool(custom_id) and custom_id.startswith(SESSION_ID_PREFIX)


def named_custom_id(item: Any, custom_id: str | None) -> str | None:
    """`custom_id` without the `:<view id>` the view of `item` ends it with to make
    it its own, a part as random as a generated id."""
    view = getattr(item, "view", None)
    if custom_id is None or view is None:
        return custom_id

    return custom_id.removesuffix(f":{view.id}")


def _provided_custom_id(item: Any) -> str | None:
    if not getattr(item, "_provided_custom_id", False):
        return None

    if is_session_coded(item.custom_id):
        return None

    return named_custom_id(item, item.custom_id)


_SELECT_KINDS = (
    (discord.ui.ChannelSelect, "channel_select"),
    (discord.ui.RoleSelect, "role_select"),
    (discord.ui.UserSelect, "user_select"),
    (discord.ui.MentionableSelect, "mentionable_select"),
    (discord.ui.Select, "select"),
)


def _select_kind(item: Any) -> str:
    """What the admin sees: the native select kind, whatever subclass drew it."""
    for base, kind in _SELECT_KINDS:
        if isinstance(item, base):
            return kind
    return type(item).__name__.lower()


def _normalize_select(item: Any) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "type": _select_kind(item),
        "placeholder": item.placeholder,
        "action": _provided_custom_id(item),
        "min": int(item.min_values),
        "max": int(item.max_values),
        "disabled": item.disabled,
    }
    if isinstance(item, discord.ui.Select):
        normalized["options"] = [
            {"label": option.label, "value": option.value, "default": option.default}
            for option in item.options
        ]
    return normalized


def normalize_item(item: Any) -> dict[str, Any] | None:  # noqa: C901
    if isinstance(item, discord.ui.DynamicItem):
        return normalize_item(item.item)  # drawn as the component it wraps

    if isinstance(item, discord.ui.Button):
        return {
            "type": "button",
            "label": item.label,
            "action": _provided_custom_id(item),
            "style": item.style.name,
            "disabled": item.disabled,
        }

    if isinstance(
        item,
        (
            discord.ui.Select,
            discord.ui.ChannelSelect,
            discord.ui.RoleSelect,
            discord.ui.UserSelect,
            discord.ui.MentionableSelect,
        ),
    ):
        return _normalize_select(item)

    if isinstance(item, discord.ui.TextDisplay):
        return {"type": "text", "content": item.content.replace(Style.WORD_JOINER, "")}

    if isinstance(item, discord.ui.MediaGallery):
        return {
            "type": "media",
            "media": [_basename(entry.media.url) for entry in item.items],
        }

    if isinstance(item, discord.ui.Separator):
        return None  # purely visual

    if isinstance(item, discord.ui.Thumbnail):
        return {
            "type": "thumbnail",
            "media": _basename(getattr(item.media, "url", None)),
        }

    children = getattr(item, "children", None)
    if children is not None:
        normalized_children = [
            drawn for drawn in (normalize_item(child) for child in children) if drawn
        ]
        accessory = getattr(item, "accessory", None)
        if accessory is not None:
            accessory_normalized = normalize_item(accessory)
            if accessory_normalized:
                normalized_children.append(accessory_normalized)
        return {"type": type(item).__name__.lower(), "children": normalized_children}
    return {"type": type(item).__name__.lower()}


def normalize_components(view: Any) -> list[dict[str, Any]]:
    if view is None:
        return []
    return [
        drawn for drawn in (normalize_item(item) for item in view.children) if drawn
    ]


def normalize_modal(modal: discord.ui.Modal) -> dict[str, Any]:
    fields = []
    for child in modal.children:
        inner = child
        # discord.ui.Label wraps the actual input component
        if hasattr(child, "component"):
            inner = child.component
        if isinstance(inner, discord.ui.TextInput):
            fields.append(
                {
                    "label": getattr(child, "text", None) or inner.label,
                    "required": inner.required,
                    "style": inner.style.name,
                    "max_length": inner.max_length,
                    "default": inner.default or "",
                }
            )
        elif isinstance(inner, discord.ui.TextDisplay):
            fields.append({"type": "textdisplay", "content": inner.content})
        else:
            fields.append({"type": type(inner).__name__.lower()})
    return {"title": modal.title, "fields": fields}
