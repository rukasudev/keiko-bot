"""The /setup card: its first page, a page per category, the server settings, what
each of their buttons opens, and the greeting that leads a new server to it."""

import asyncio
from dataclasses import replace
from math import ceil
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import discord

from app import logger
from app.constants import Commands, DiscordLimits, supported_locales
from app.constants import LogTypes as logconstants
from app.constants import ViewConstants as view_constants
from app.core import analytics, design
from app.core.cogs import find_changes, is_feature_on
from app.core.commands import (
    PARENT_GROUPS,
    Command,
    GuildJoined,
    ParentGroup,
    opener,
    setup_features,
)
from app.core.facts import Facts, facts
from app.core.feature_health import feature_problems
from app.core.manager import change_label, parse_history_data
from app.core.servers import (
    interaction_language,
    may_configure,
    save_server_setting,
    server_language,
    server_settings,
)
from app.core.utils import (
    category_lines,
    command_text,
    fill,
    is_guild_admin,
    join_names,
    ml,
    parse_locale,
)
from app.data import data
from app.exceptions import InvalidServerSetting
from app.integrations.google_translate import GoogleTranslate
from app.ui.buttons import (
    GenericButton,
    SupportButton,
    button_look,
    button_style,
)
from app.ui.embed import (
    CardCopy,
    CardMessage,
    NamedCard,
    card_copy,
    card_footer,
    card_head,
    card_header,
    card_media,
    card_row,
    card_row_text,
    component_frame,
    edited_files,
    error_line,
    response_error_embed,
    sent_files,
    takes_files,
)
from app.ui.message_actions import refuse_member
from app.ui.pagination import paged_footer
from app.ui.select import Select

Row = Tuple[Command, str]
Opens = Callable[[discord.Interaction], Awaitable[None]]
Page = Callable[[], Awaitable[discord.ui.LayoutView]]
Ended = Callable[[str], Awaitable[discord.ui.LayoutView]]


def command_facts(**values: Any) -> Facts:
    """The facts this command's code passes its copy, each under its address."""
    return facts("setup", **values)


async def guild_history(guild_id: str) -> List[Dict[str, Any]]:
    """The server's changes, every feature's and its settings', newest first."""
    return await find_changes(guild_id)


def history_fields(
    records: List[Dict[str, Any]], interaction: discord.Interaction, locale: str
) -> Dict[str, str]:
    """The records as history fields, each named by the feature it happened in."""
    return parse_history_data(
        records, interaction, label_for=lambda key: change_label(key, locale)
    )


async def send_history(interaction: discord.Interaction) -> None:
    """The server's recent changes across every feature, privately."""
    from app.ui.records import RecordsBrowser

    locale = await interaction_language(interaction)
    browser = RecordsBrowser(
        fetch=lambda _interaction, _user: guild_history(_guild_id(interaction)),
        to_fields=lambda shown, clicked: history_fields(shown, clicked, locale),
        copy="setup.ui.records.history",
    )
    await browser.send(interaction)


async def permissions_screen(
    guild: Any, guild_id: str, user_id: str, locale: str
) -> discord.ui.LayoutView:
    """Keiko's missing permissions for each configured feature, a /setup page that
    says where it lives above its title, then Voltar to the first page."""
    from app.forms.features import saved_settings

    configured = [
        spec for spec, state in await _states(guild_id) if state == "configured"
    ]
    copy = card_copy(
        "setup.ui.cards.permissions", locale, command_facts(checked=len(configured))
    )
    nerd = design.picture("nerd")
    card = replace(component_frame("setup_dashboard"), thumbnail=nerd)
    card_header(card.container, copy.title, copy.description, nerd, place=copy.place)
    for spec in configured:
        views = await saved_settings(spec.key, guild_id, user_id, locale, guild)
        problems = feature_problems(spec, views, guild, locale)
        ok = ml("setup.ui.cards.permissions.rows.ok.description", locale)
        body = card_row_text(
            "setup.ui.cards.permissions.rows.feature",
            locale,
            command_facts(
                emoji=spec.emoji,
                name=change_label(spec.key, locale),
                problems="\n".join(problems) or ok,
            ),
        )
        card_row(card.container, body)
    _footer(card.container, copy.footer)
    return SetupView(card, _navigation("back", show_first_page, locale))


async def show_permissions(interaction: discord.Interaction) -> None:
    """Turn the /setup card into its permissions page."""
    locale = await interaction_language(interaction)
    view = await permissions_screen(
        interaction.guild, _guild_id(interaction), str(interaction.user.id), locale
    )
    await interaction.response.edit_message(view=view)


async def open_permissions(interaction: discord.Interaction, _about: str) -> None:
    """The permissions page on a message of its own, opened by the button a message
    carries; its Voltar draws the /setup first page there."""
    locale = await interaction_language(interaction)
    view = await permissions_screen(
        interaction.guild, _guild_id(interaction), str(interaction.user.id), locale
    )
    await interaction.response.send_message(view=view, ephemeral=True)


async def _state(guild_id: str, command_key: str) -> str:
    document = await data().guild_cogs.find_cog_by_guild_id(guild_id, command_key)
    if not document:
        return "pending"
    return "configured" if is_feature_on(document) else "paused"


async def _states(guild_id: str) -> List[Row]:
    features = setup_features()
    read = [_state(guild_id, feature.key) for feature in features]
    return list(zip(features, await asyncio.gather(*read)))


def _categories(states: List[Row]) -> List[Tuple[ParentGroup, List[Row]]]:
    grouped = []
    for category in PARENT_GROUPS:
        members = [
            (feature, state)
            for feature, state in states
            if feature.category == category
        ]
        if members:
            grouped.append((category, members))
    return grouped


def _row_text(feature: Command, state: str, locale: str) -> str:
    return card_row_text(
        "setup.ui.cards.category.rows.feature",
        locale,
        command_facts(
            emoji=feature.emoji,
            name=command_text(feature, "command.setup.label", locale),
            brief=command_text(feature, "command.setup.description", locale),
            state=state,
        ),
    )


def _category_text(category: ParentGroup, members: List[Row], locale: str) -> str:
    facts = command_facts(
        emoji=PARENT_GROUPS[category],
        name=ml(f"texts.categories.{category}", locale),
        brief=ml(f"texts.category_briefs.{category}", locale),
        active=sum(1 for _feature, state in members if state == "configured"),
        total=len(members),
    )
    return card_row_text("setup.ui.cards.dashboard.rows.category", locale, facts)


def _language_label(language: str) -> str:
    return GoogleTranslate.get_language_with_flag(language)


def _timezone_label(zone: str, locale: str) -> str:
    slug = Commands.SERVER_TIMEZONES.get(zone)
    if slug is None:
        return zone

    label: str = ml(f"setup.ui.texts.timezones.{slug}", locale)
    return label


def _settings_text(locale: str) -> str:
    base = "setup.ui.cards.dashboard.rows.settings"
    return f"{ml(f'{base}.title', locale)}\n{ml(f'{base}.description', locale)}"


async def _open_commands(interaction: discord.Interaction) -> None:
    await opener("help")(interaction, "setup_dashboard")


def _guild_id(interaction: discord.Interaction) -> str:
    if interaction.guild is None:
        raise LookupError("the /setup card answers only inside a server")
    return str(interaction.guild.id)


def _card_buttons(locale: str) -> List[discord.ui.Item[Any]]:
    return [
        _below("commands", _open_commands, locale),
        _below("history", send_history, locale),
        _below("permissions", show_permissions, locale),
        SupportButton(locale),
    ]


def _shared(
    button: str, shown: design.ButtonLook, opens: Opens, locale: str, **options: Any
) -> GenericButton:
    return GenericButton(
        ml(f"buttons.{button}.label", locale),
        opens,
        button_style(shown.style),
        emoji=shown.emoji or None,
        **options,
    )


def _navigation(
    button: str, opens: Opens, locale: str, **options: Any
) -> GenericButton:
    shown = design.look("setup_dashboard", "navigation", button)
    return _shared(button, shown, opens, locale, **options)


def _below(button: str, opens: Opens, locale: str) -> GenericButton:
    shown = design.look("setup_dashboard", "below", button)
    return _shared(button, shown, opens, locale)


def _beside(label_key: str, opens: Opens, locale: str) -> GenericButton:
    shown = design.look("setup_dashboard", "beside", "configure")
    return GenericButton(
        ml(label_key, locale),
        opens,
        button_style(shown.style),
        emoji=shown.emoji or None,
    )


def _card(copy: CardCopy, *, lasting: bool = False, pictured: bool = True) -> NamedCard:
    card = component_frame("setup_dashboard")
    picture = design.component_picture("setup_dashboard")
    return card_head(card, copy, picture, lasting=lasting, pictured=pictured)


def _footer(card: discord.ui.Container[Any], line: str) -> None:
    if line:
        card_footer(card, line)


def _ending(
    interaction: discord.Interaction, command_key: str, category: ParentGroup
) -> Ended:
    guild_id = _guild_id(interaction)

    async def ending(change: str) -> discord.ui.LayoutView:
        return await category_page(
            guild_id, category, changed=command_key, change=change
        )

    return ending


def _came_from(
    interaction: discord.Interaction, category: ParentGroup, page: int
) -> Page:
    guild_id = _guild_id(interaction)

    async def back() -> discord.ui.LayoutView:
        return await category_page(guild_id, category, page)

    return back


class SetupFeatureButton(discord.ui.Button[Any]):
    """Opens one feature from a category page: its setup's first screen goes back to
    that page, and a setup saved ends on the page that holds the feature."""

    def __init__(
        self,
        command_key: str,
        block: str,
        locale: str,
        category: ParentGroup,
        page: int,
    ) -> None:
        super().__init__(
            label=ml(f"{block}.label", locale),
            style=button_style(button_look(block).style),
        )
        self.command_key = command_key
        self.category = category
        self.page = page

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open the feature, ending on its category page and going back to this one."""
        from app.forms import run_feature_command

        await run_feature_command(
            interaction,
            self.command_key,
            "setup_dashboard",
            ending=_ending(interaction, self.command_key, self.category),
            back=_came_from(interaction, self.category, self.page),
        )


def _feature_button(
    feature: Command, state: str, locale: str, category: ParentGroup, page: int
) -> SetupFeatureButton:
    block = (
        "setup.ui.buttons.start" if state == "pending" else "setup.ui.buttons.manage"
    )
    return SetupFeatureButton(feature.key, block, locale, category, page)


class SetupView(CardMessage):
    """The /setup card as a view, and the buttons under it."""

    def __init__(self, card: NamedCard, *buttons: discord.ui.Item[Any]) -> None:
        super().__init__(
            card,
            discord.ui.ActionRow(*buttons),
            timeout=view_constants.SHORT_TIMEOUT_SECONDS,
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        _item: discord.ui.Item[Any],
    ) -> None:
        """Log what failed on the card, with the interaction that reached it."""
        logger.error(
            f"SetupView error: {type(error).__name__}: {error}",
            interaction=interaction,
            log_type=logconstants.COMMAND_ERROR_TYPE,
            exc_info=True,
        )


def _feature_label(feature: Command, locale: str) -> str:
    return command_text(feature, "command.setup.label", locale)


async def feature_choices(
    interaction: discord.Interaction, typed: str
) -> List[discord.app_commands.Choice[str]]:
    """The features /setup offers whose name holds what was typed, each by its emoji
    and its name in the server's language, valued by its key."""
    locale = await interaction_language(interaction)
    wanted = typed.strip().casefold()
    choices = [
        discord.app_commands.Choice(
            name=f"{feature.emoji} {_feature_label(feature, locale)}",
            value=feature.key,
        )
        for feature in setup_features()
    ]
    found = [choice for choice in choices if wanted in choice.name.casefold()]
    return found[: DiscordLimits.AUTOCOMPLETE_CHOICES]


def chosen_feature(picked: str, locale: str) -> str:
    """The key of the feature /setup offers that `picked` names, by its key or by its
    name as typed, empty when it names none."""
    wanted = picked.strip().casefold()
    for feature in setup_features():
        label = _feature_label(feature, locale).casefold()
        if wanted in (feature.key, label, f"{feature.emoji} {label}"):
            return feature.key
    return ""


async def open_setup_dashboard(
    interaction: discord.Interaction, source: str, feature: str = ""
) -> None:
    """Send the /setup card privately to whoever may configure Keiko, or open the
    feature `feature` names, its setup or its panel; anyone else is told who may,
    with the invite."""
    locale = await interaction_language(interaction)
    key = chosen_feature(feature, locale) if feature else ""
    if interaction.guild is None or not await may_configure(interaction):
        await refuse_member(interaction, key)
        return

    if key:
        from app.forms import open_feature

        await open_feature(interaction, key, source)
        return

    analytics.record(
        "dashboard.opened",
        guild_id=interaction.guild_id,
        actor=analytics.actor("user", interaction.user.id),
        props={"source": source},
    )
    view = await setup_dashboard(str(interaction.guild.id))
    await interaction.response.send_message(
        view=view, ephemeral=True, **sent_files(view.files)
    )


async def setup_dashboard(guild_id: str) -> SetupView:
    """The /setup first page for this guild in its language: its GIF beside the
    title, its server settings and its categories."""
    states, locale = await asyncio.gather(_states(guild_id), server_language(guild_id))
    pending = any(state == "pending" for _feature, state in states)
    copy = card_copy(
        "setup.ui.cards.dashboard", locale, command_facts(all_configured=not pending)
    )

    card = _card(copy)
    settings = _beside("setup.ui.buttons.start.label", open_settings, locale)
    card_row(card.container, _settings_text(locale), settings)
    for category, members in _categories(states):
        opens = _category_opener(category, 0)
        card_row(
            card.container,
            _category_text(category, members, locale),
            _beside("setup.ui.buttons.open.label", opens, locale),
        )
    _footer(card.container, copy.footer)
    return SetupView(card, *_card_buttons(locale))


async def show_first_page(interaction: discord.Interaction) -> None:
    """Turn the message back into the /setup first page."""
    view = await setup_dashboard(_guild_id(interaction))
    await interaction.response.edit_message(view=view, **edited_files(view.files))


def _category_opener(category: ParentGroup, page: int) -> Opens:
    async def opens(interaction: discord.Interaction) -> None:
        await show_category(interaction, category, page)

    return opens


async def show_category(
    interaction: discord.Interaction, category: ParentGroup, page: int = 0
) -> None:
    """Turn the message into one page of a category, read once it was answered."""
    if not interaction.response.is_done():
        await interaction.response.defer()
    view = await category_page(_guild_id(interaction), category, page)
    await interaction.edit_original_response(view=view)


async def category_page(
    guild_id: str,
    category: ParentGroup,
    page: int = 0,
    changed: Optional[str] = None,
    change: str = "enabled",
) -> discord.ui.LayoutView:
    """One page of a category's features, in the guild's language; after `changed`
    was turned on or off (`change`), the page that holds it, saying so once under
    its description, the feature's row marked as just turned on."""
    states, locale = await asyncio.gather(_states(guild_id), server_language(guild_id))
    turned_on = changed if change == "enabled" else None
    members = [
        (feature, "activated" if feature.key == turned_on else state)
        for feature, state in dict(_categories(states)).get(category, [])
    ]
    size = view_constants.SETUP_PAGE_SIZE
    pages = max(1, ceil(len(members) / size))
    keys = [feature.key for feature, _state in members]
    if changed in keys:
        page = keys.index(changed) // size
    page = min(max(page, 0), pages - 1)
    shown = members[page * size : (page + 1) * size]
    told = (
        (change, change_label(changed, locale))
        if changed is not None and changed in keys
        else None
    )
    return category_view(category, shown, page, pages, locale, told)


def category_view(
    category: ParentGroup,
    rows: List[Row],
    page: int,
    pages: int,
    locale: str,
    told: Optional[Tuple[str, str]] = None,
) -> discord.ui.LayoutView:
    """The page drawn: the category header, its features, the page turns and Voltar;
    `told`, a change and the feature it turned on or off, said under the header."""
    name = ml(f"texts.categories.{category}", locale)
    change, changed = told or ("none", "")
    copy = card_copy(
        "setup.ui.cards.category",
        locale,
        command_facts(
            emoji=PARENT_GROUPS[category], name=name, change=change, feature=changed
        ),
    )

    card = _card(copy)
    for feature, state in rows:
        button = _feature_button(feature, state, locale, category, page)
        card_row(card.container, _row_text(feature, state, locale), button)
    _footer(card.container, paged_footer(copy.footer, page + 1, pages, locale))

    buttons = []
    if pages > 1:
        buttons += [
            _navigation(
                "previous_page",
                _category_opener(category, page - 1),
                locale,
                disabled=page == 0,
            ),
            _navigation(
                "next_page",
                _category_opener(category, page + 1),
                locale,
                disabled=page == pages - 1,
            ),
        ]
    buttons.append(_navigation("back", show_first_page, locale))
    return SetupView(card, *buttons)


async def open_settings(interaction: discord.Interaction) -> None:
    """Turn the message into the server settings screen."""
    view = await settings_screen(
        _guild_id(interaction), picks_managers=is_guild_admin(interaction.user)
    )
    await interaction.response.edit_message(view=view)


def _setting_select(
    key: str,
    placeholder: str,
    options: Dict[str, str],
    read: Callable[[str], Any] = str,
) -> Select[discord.ui.View]:
    select: Select[discord.ui.View]

    async def chosen(interaction: discord.Interaction) -> None:
        await change_setting(interaction, key, read(select.values[0]))

    select = Select(placeholder, options, custom_callback=chosen, unique=1)
    return select


def _managers_select(
    placeholder: str, managers: List[str]
) -> discord.ui.RoleSelect[Any]:
    select: discord.ui.RoleSelect[Any] = discord.ui.RoleSelect(
        placeholder=placeholder,
        min_values=0,
        max_values=DiscordLimits.SELECT_VALUES,
        default_values=[discord.Object(id=int(role)) for role in managers],
    )

    async def chosen(interaction: discord.Interaction) -> None:
        picked = [str(role.id) for role in select.values]
        if str(interaction.guild_id) in picked:
            await refuse_everyone(interaction)
            return

        await change_setting(interaction, Commands.SERVER_MANAGERS_KEY, picked)

    select.callback = chosen  # type: ignore[method-assign]
    return select


async def refuse_everyone(interaction: discord.Interaction) -> None:
    """Keep the Gerentes do Keiko as they were when @everyone is picked among them:
    the settings drawn again, and one line under them saying why."""
    locale = await interaction_language(interaction)
    view = await settings_screen(_guild_id(interaction))
    await interaction.response.edit_message(view=view)
    line = error_line("setup.ui.errors.everyone_manager", locale)
    told = await interaction.followup.send(content=line, ephemeral=True, wait=True)
    await told.delete(delay=view_constants.ACTION_REFUSAL_SECONDS)


def _role_mentions(roles: List[str], locale: str) -> str:
    mentions = [f"<@&{role}>" for role in roles]
    return join_names(mentions, locale) if mentions else ml("texts.empty_value", locale)


async def settings_screen(
    guild_id: str, picks_managers: bool = True
) -> discord.ui.LayoutView:
    """The server settings in the server's language, one row per value with what
    changes it, the Gerentes do Keiko with their select only for an admin
    (`picks_managers`), then Voltar."""
    base = "setup.ui.cards.settings"
    settings = await server_settings(guild_id)
    locale = settings[Commands.SERVER_LANGUAGE_KEY]
    languages = {value.lower(): _language_label(value) for value in supported_locales}
    zones = {
        value: _timezone_label(value, locale) for value in Commands.SERVER_TIMEZONES
    }
    prefixes = {value: value for value in Commands.SERVER_PREFIXES}

    copy = card_copy("setup.ui.cards.settings", locale)
    card = _card(copy)
    language, zone, prefix = (settings[key] for key in Commands.SERVER_SETTING_KEYS)
    rows = (
        (
            Commands.SERVER_LANGUAGE_KEY,
            "language",
            _language_label(language),
            languages,
        ),
        (
            Commands.SERVER_TIMEZONE_KEY,
            "timezone",
            _timezone_label(zone, locale),
            zones,
        ),
        (Commands.SERVER_PREFIX_KEY, "prefix", f"`{prefix}`", prefixes),
    )
    for key, name, shown, options in rows:
        row = f"{base}.rows.{name}"
        body = fill(ml(f"{row}.description", locale), value=shown, prefix=prefix)
        card_row(card.container, body)
        placeholder = ml(f"{row}.placeholder", locale)
        select = _setting_select(key, placeholder, options)
        card.container.add_item(discord.ui.ActionRow(select))

    managers = settings[Commands.SERVER_MANAGERS_KEY]
    row = f"{base}.rows.managers"
    told = command_facts(
        value=_role_mentions(managers, locale), picks_managers=picks_managers
    )
    card_row(card.container, card_row_text(row, locale, told))
    if picks_managers:
        placeholder = ml(f"{row}.placeholder", locale)
        picker = _managers_select(placeholder, managers)
        card.container.add_item(discord.ui.ActionRow(picker))

    answer = "yes" if settings[Commands.SERVER_INVITE_KEY] else "no"
    row = f"{base}.rows.invite"
    body = fill(
        ml(f"{row}.description", locale), value=ml(f"texts.boolean.{answer}", locale)
    )
    card_row(card.container, body)
    answers = {value: ml(f"texts.boolean.{value}", locale) for value in ("yes", "no")}
    invite = _setting_select(
        Commands.SERVER_INVITE_KEY,
        ml(f"{row}.placeholder", locale),
        answers,
        read=lambda value: value == "yes",
    )
    card.container.add_item(discord.ui.ActionRow(invite))
    _footer(card.container, copy.footer)
    return SetupView(card, _navigation("back", show_first_page, locale))


async def change_setting(
    interaction: discord.Interaction, key: str, value: Any
) -> None:
    """Save one server setting whoever may configure Keiko picked, the Gerentes do
    Keiko only an admin, then draw the settings screen again."""
    locale = await interaction_language(interaction)
    admin = is_guild_admin(interaction.user)
    managers = key == Commands.SERVER_MANAGERS_KEY
    allowed = admin if managers else await may_configure(interaction)
    if interaction.guild is None or not allowed:
        await refuse_member(interaction)
        return

    guild_id = str(interaction.guild.id)
    await interaction.response.defer()
    try:
        await save_server_setting(guild_id, key, value)
    except InvalidServerSetting as refused:
        embed = response_error_embed(f"setup.ui.errors.refused_{refused.key}", locale)
        await interaction.followup.send(embed=embed, ephemeral=True)
        return

    analytics.record(
        "config.changed",
        guild_id=guild_id,
        cog=Commands.SERVER_SETTINGS_KEY,
        actor=analytics.actor("user", interaction.user.id),
        props={"source": "setup_dashboard", "changed_keys": [key], "changed_count": 1},
    )
    await analytics.written()
    view = await settings_screen(guild_id, picks_managers=admin)
    await interaction.edit_original_response(view=view)


class SetupButton(discord.ui.Button[Any]):
    """One feature's button of the greetings sent before beta.2, still answered."""

    def __init__(
        self, command_key: str, label: str, emoji: str, custom_id: str
    ) -> None:
        self.command_key = command_key
        super().__init__(label=label, emoji=emoji, custom_id=custom_id)

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open the feature for whoever may configure Keiko, or say who may."""
        if not await may_configure(interaction):
            await refuse_member(interaction, self.command_key)
            return

        from app.forms import run_feature_command

        await run_feature_command(interaction, self.command_key, "greeting_button")


class DashboardButton(discord.ui.Button[Any]):
    """The greeting's button that opens the /setup card."""

    def __init__(self, label: str, locale: str) -> None:
        self.locale = locale
        shown = button_look("setup.ui.buttons.dashboard")
        super().__init__(
            label=label,
            emoji=shown.emoji or None,
            style=button_style(shown.style),
            custom_id="greetings:setup:dashboard",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open the /setup card from the greeting."""
        await interaction_language(interaction)
        await open_setup_dashboard(interaction, "greeting_button")


class CommandsButton(discord.ui.Button[Any]):
    """Opens the command list, like the Help button of /setup."""

    def __init__(self, label: str) -> None:
        shown = design.look("setup_dashboard", "below", "commands")
        super().__init__(
            label=label,
            emoji=shown.emoji or None,
            style=button_style(shown.style),
            custom_id="greetings:commands",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        """Open the command list from the greeting, in the server's language."""
        await opener("help")(interaction, "greeting_button")


def _build_setup_buttons(locale: str) -> List[SetupButton]:
    buttons = []
    for feature in setup_features():
        label = command_text(feature, "command.setup.label", locale)
        custom_id = f"greetings:setup:{feature.key}"
        buttons.append(
            SetupButton(
                command_key=feature.key,
                label=label,
                emoji=feature.emoji,
                custom_id=custom_id,
            )
        )
    return buttons


def _build_language_select(locale: str, callback: Opens) -> Select[discord.ui.View]:
    options = {}
    for language in supported_locales:
        options[language] = GoogleTranslate().get_language_with_flag(language)

    placeholder = GoogleTranslate().get_language_with_flag(locale)
    return Select(
        placeholder,
        options,
        custom_callback=callback,
        unique=1,
        custom_id="greetings:language_select",
    )


def greeting_card(locale: str, *, pictured: bool = True) -> NamedCard:
    """The greeting a server gets when Keiko joins, in `locale`: Keiko beside his
    hello, what he can do in a short line per category, the GIF under them while the
    message may carry it (`pictured`), and one closing line."""
    rows = "setup.ui.cards.greeting.rows"
    told = command_facts(categories=category_lines(locale))
    copy = card_copy("setup.ui.cards.greeting", locale, told)

    card = _card(copy, lasting=True, pictured=pictured)
    card_row(card.container, card_row_text(f"{rows}.tricks", locale, told))
    card = card_media(card, copy.media, lasting=True, pictured=pictured)
    closing = card_row_text(f"{rows}.closing", locale, told)
    card_row(card.container, closing, separated=False)
    return card


def _greeting_channel(guild: discord.Guild) -> Optional[discord.TextChannel]:
    channels = [guild.system_channel, *guild.text_channels]
    for channel in channels:
        if channel is not None and channel.permissions_for(guild.me).send_messages:
            return channel
    return None


def _greeting_failed(interaction: discord.Interaction, error: Exception) -> None:
    logger.error(
        f"GreetingsView error: {type(error).__name__}: {error}",
        interaction=interaction,
        log_type=logconstants.COMMAND_ERROR_TYPE,
        exc_info=True,
    )


class GreetingsView(discord.ui.LayoutView):
    """The greeting a new server gets: Keiko's card, then the /setup card, the
    commands and the support server, and the files its message carries for the
    card, its GIF left out where the message may carry no file (`pictured`)."""

    def __init__(self, locale: str = "en-us", *, pictured: bool = True) -> None:
        super().__init__(timeout=None)
        self.locale = locale
        self._build(locale, pictured)

    def _build(self, locale: str, pictured: bool = True) -> None:
        card = greeting_card(locale, pictured=pictured)
        self.screen = card.screen()
        self.files = card.files
        self.add_item(card.container)

        dashboard_label = ml("setup.ui.buttons.dashboard.label", locale)
        self.add_item(
            discord.ui.ActionRow(
                DashboardButton(label=dashboard_label, locale=locale),
                CommandsButton(ml("buttons.commands.label", locale)),
                SupportButton(locale),
            )
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        _item: discord.ui.Item[Any],
    ) -> None:
        """Log what failed on the greeting, with the interaction that reached it."""
        _greeting_failed(interaction, error)

    async def send(self, guild: discord.Guild) -> Optional[discord.Message]:
        """Greet `guild` in its language, in its system channel when Keiko may write
        there, otherwise on the first channel he may, with its GIF where he may
        attach a file."""
        locale = await server_language(str(guild.id))
        self.locale = locale

        channel = _greeting_channel(guild)
        if channel is None:
            self._emit_greeting_sent(guild, channel_found=False)
            return None

        self.clear_items()
        self._build(locale, pictured=takes_files(channel))
        sent = await channel.send(view=self, **sent_files(self.files))
        self._emit_greeting_sent(guild, channel_found=True)
        return sent

    def _emit_greeting_sent(self, guild: discord.Guild, channel_found: bool) -> None:
        analytics.record(
            "guild.greeting_sent",
            guild_id=guild.id,
            props={
                "features_offered": len(setup_features()),
                "channel_found": channel_found,
            },
        )


class LegacyGreetingButtons(discord.ui.View):
    """The controls of greetings sent before today's: the feature buttons of
    beta.2's and the language select every greeting carried, registered, never
    sent."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.selected_options: List[str] = []
        for button in _build_setup_buttons("en-us"):
            self.add_item(button)
        self.add_item(_build_language_select("en-us", self.language_callback))

    async def language_callback(self, interaction: discord.Interaction) -> None:
        """Turn an old greeting into today's card in the language picked, an embed
        greeting included, with its GIF where Keiko may attach a file, leaving this
        view to answer every other greeting; when Discord refuses that edit, the
        clicker gets the card privately, without its GIF."""
        selected = parse_locale(self.selected_options[0])
        pictured = interaction.app_permissions.attach_files
        card = GreetingsView(selected, pictured=pictured)
        try:
            await interaction.response.edit_message(
                embed=None, view=card, **edited_files(card.files)
            )
        except discord.HTTPException:
            private = GreetingsView(selected, pictured=False)
            await interaction.response.send_message(view=private, ephemeral=True)

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        _item: discord.ui.Item[Any],
    ) -> None:
        """Log what failed on an old greeting, with the interaction that reached it."""
        _greeting_failed(interaction, error)


async def greet_server(joined: GuildJoined) -> None:
    """Greet the server that added Keiko, leading it to /setup."""
    await GreetingsView().send(joined.guild)


def greeting_views() -> List[discord.ui.View | discord.ui.LayoutView]:
    """Every persistent view a greeting message may still carry a button of."""
    return [GreetingsView(), LegacyGreetingButtons()]
