from typing import Any, Dict, List, Optional, TypeVar

import discord

from app.constants import DiscordLimits as limits
from app.core.emoji import drawn_emoji
from app.core.servers import interaction_language

V = TypeVar("V", bound=discord.ui.View, covariant=True)


def _fit(text: Optional[str]) -> Optional[str]:
    if text in (None, ""):
        return None
    text = str(text)
    if len(text) <= limits.SELECT_OPTION_TEXT:
        return text
    return f"{text[:limits.SELECT_OPTION_TEXT - 1]}…"


def select_option(
    label: str,
    value: str,
    description: Optional[str] = None,
    default: bool = False,
) -> discord.SelectOption:
    """A select's option, its label's leading emoji in the option's emoji field, which
    Discord draws as a picture on every system (a flag reads as two letters in a label
    on Windows)."""
    emoji, text = drawn_emoji(str(label or ""))
    return discord.SelectOption(
        label=_fit(text) or "-",
        value=value,
        description=_fit(description),
        emoji=emoji or None,
        default=default,
    )


class Select(discord.ui.Select[V]):
    def __init__(self, placeholder: str, options: Dict[str, str], custom_callback=None, unique=False, custom_id=None):
        self.parsed_options = self.parse_options(options)
        self.custom_callback = custom_callback
        kwargs = {}
        if custom_id:
            kwargs["custom_id"] = custom_id
        super().__init__(
            placeholder=placeholder,
            options=self.parsed_options,
            max_values=unique or len(self.parsed_options),
            **kwargs,
        )

    def parse_options(self, options_dict: Dict[str, Any]) -> List[discord.SelectOption]:
        options = []

        if not options_dict:
            return options

        for key, item in options_dict.items():
            label, description = item, None
            if isinstance(item, dict):
                label, description = item.get("label"), item.get("description")
            option = select_option(label, key, description)
            options.append(option)

        return options

    async def callback(self, interaction: discord.Interaction):
        await interaction_language(interaction)
        self.view.selected_options = self.values
        if self.custom_callback:
            await self.custom_callback(interaction)
        else:
            await self.view.callback(interaction)
