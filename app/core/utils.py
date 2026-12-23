import datetime
import functools
import hashlib
import hmac
from collections.abc import Iterable
from importlib import import_module
from io import BytesIO
from re import finditer, fullmatch
from typing import Any, TypeVar
from urllib.parse import urlencode

import discord
from i18n import t
from pydantic import Field

from app.constants import CogsConstants as cogconstants
from app.constants import Commands as commands_constants
from app.constants import FeaturePermissions, supported_locales
from app.constants import LogTypes as logconstants
from app.core.commands import (
    PARENT_GROUPS,
    Command,
    command_for,
    commands,
    configure_command,
    setup_feature,
    setup_features,
)
from app.core.facts import filled
from app.core.i18n import CopyBlock, CopyText, Plural, block
from app.core.tokens import admin_names, fact_names, plain, templated
from app.exceptions import DestinationNotFound

Value = TypeVar("Value")


def format_relative_time(
    moment: datetime.datetime, now: datetime.datetime | None = None
) -> str:
    """How long before `now` (this instant by default) `moment` was, `3 weeks ago`."""
    now = now or datetime.datetime.now(tz=datetime.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)

    delta = now - moment
    total_seconds = int(delta.total_seconds())

    if total_seconds < 60:
        return f"{total_seconds} seconds ago"

    minutes = total_seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"

    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"

    days = hours // 24
    if days < 7:
        return f"{days} day{'s' if days != 1 else ''} ago"

    weeks = days // 7
    if weeks < 5:
        return f"{weeks} week{'s' if weeks != 1 else ''} ago"

    months = days // 30
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''} ago"

    years = days // 365
    return f"{years} year{'s' if years != 1 else ''} ago"


def discord_time(moment: datetime.datetime) -> str:
    """`<t:unix:f>`: a moment in each reader's own date and time, a naive one as UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return discord.utils.format_dt(moment, "f")


def format_discord_timestamp(created_at: Any) -> str:
    """`<t:unix:R>`: a relative time localized by each reader's client."""
    if not hasattr(created_at, "timestamp"):
        return "-"
    return f"<t:{int(created_at.timestamp())}:R>"


HTTP_LINK_PATTERN = (
    r"http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*(),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+"
)
# Schemeless links need "www." or a path, so "package.json" never matches.
SCHEMELESS_LINK_PATTERN = (
    r"(?<![\w@./-])"
    r"(?:www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?"
    r"|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}/\S+)"
)


def get_message_links(message: str) -> list[str]:
    text = message.lower()
    http_matches = list(finditer(HTTP_LINK_PATTERN, text))
    links = [match.group(0) for match in http_matches]
    http_spans = [match.span() for match in http_matches]

    for match in finditer(SCHEMELESS_LINK_PATTERN, text):
        start = match.start()
        if any(span_start <= start < span_end for span_start, span_end in http_spans):
            continue
        links.append(match.group(0).rstrip(".,;:!?)\"'"))

    return links


def verify_hmac_sha256(
    secret: str, message: str, signature: str, prefix: str = ""
) -> bool:
    """Whether `signature` is the prefixed SHA-256 HMAC of `message` under `secret`."""
    digest = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256)
    expected = prefix + digest.hexdigest()
    return hmac.compare_digest(expected.encode("utf-8"), signature.encode("utf-8"))


def givable_role_ids(guild: discord.Guild) -> set[str]:
    """The ids of the roles Keiko can give: below its own top role, managed by no bot
    or integration, and not @everyone."""
    return {
        str(role.id)
        for role in guild.roles
        if role.name != "@everyone"
        and guild.me.top_role.position > role.position
        and not role.managed
    }


def moderates_the_server(role: discord.Role) -> bool:
    """Whether `role` lets whoever holds it moderate or manage the server: any power
    `FeaturePermissions.MODERATES_THE_SERVER` names."""
    powers = discord.Permissions(
        **dict.fromkeys(FeaturePermissions.MODERATES_THE_SERVER, True)
    )
    return bool(role.permissions.value & powers.value)


def why_not_givable(role: discord.Role) -> str:
    """Why Keiko cannot give a role `givable_role_ids` leaves out: `everyone`,
    `managed` by a bot or an integration, or `above` its own top role."""
    if role.name == "@everyone":
        return "everyone"
    return "managed" if role.managed else "above"


def ensure_list(value: Any) -> list:
    """Coerce a persisted envelope value to a list. Single selections are
    stored as bare scalars, which breaks membership checks downstream."""
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def whole_number(value: Any) -> int | None:
    """A stored or typed whole number as one; None for anything else, a yes or no
    included."""
    if isinstance(value, bool) or value is None:
        return None

    if isinstance(value, int):
        return value

    text = str(value).strip()
    return int(text) if fullmatch(r"[+-]?\d+", text) else None


def check_two_lists_intersection(x: list, y: list) -> bool:
    return bool(set(x).intersection(y))


@functools.lru_cache(maxsize=64)
def step_titles(command_key: str, locale: str = "en-us") -> dict[str, str]:
    """Every step key of a form mapped to the title a human reads.

    Goes into what a step owns: a composition runs its own sub-steps and a card
    owns fields and sections, and those keys are the ones that show up in
    reports as `custom_link` — meaningless to anyone who has not read the YAML.
    Read from the compiled form, so a label left to its default reads as the
    label it defaults to. Cached because a form's copy cannot change at runtime.
    """
    from app.forms.form.form_yaml import CardStep

    titles: dict[str, str] = {}
    for step, _owner in walked_steps(command_key):
        titles.setdefault(step.key, step.title.get(locale))
        if isinstance(step, CardStep):
            for field in step.fields:
                titles.setdefault(field.key, step.label_of(field).get(locale))
            for section in step.sections:
                titles.setdefault(section.key, section.label.get(locale))
    return titles


def walked_steps(command_key: str) -> list[tuple[Any, Any]]:
    """Every step of a form in the order it runs, each with the list step that runs
    it, None for a step of the form itself."""
    from app.forms.form.form_yaml import ListStep, registry

    found: list[tuple[Any, Any]] = []

    def walk(steps: Iterable[Any], owner: Any) -> None:
        for step in steps:
            found.append((step, owner))
            if isinstance(step, ListStep):
                walk(step.steps, step)

    walk(registry.get(command_key).steps, None)
    return found


def describe_step(command_key: str, step_key: str, locale: str = "en-us") -> str:
    """The step's human title, falling back to its key when it has none."""
    if not step_key:
        return "—"
    return step_titles(command_key, locale).get(step_key, step_key)


def describe_default(row: dict[str, Any]) -> str:
    """The note that every guild runs a setting's declared default, or nothing."""
    if row.get("filled") or not row.get("default"):
        return ""
    return f", all on the default `{row['default']}`"


async def get_translated_qualified_name(
    bot, command: discord.app_commands.commands.Command, locale: str
) -> str:
    name = await bot.tree.translator.translate(command._locale_name, locale, None)

    if command.parent is None:
        return name

    parent_name = await bot.tree.translator.translate(
        command.parent._locale_name, locale, None
    )
    names = [name, parent_name]

    if command.parent.parent is not None:
        grandparent_name = await bot.tree.translator.translate(
            command.parent.parent._locale_name, locale, None
        )
        names.append(grandparent_name)

    return " ".join(reversed(names))


def parse_locale(locale: str | discord.Locale) -> str:
    locale_str = str(locale).lower()
    lowered_supported = [locale_name.lower() for locale_name in supported_locales]
    if locale_str in lowered_supported:
        return locale_str

    lang_prefix = locale_str.split("-")[0]
    for supported in lowered_supported:
        if supported.startswith(lang_prefix):
            return supported
    return "en-us"


def destination(guild_id: Any, channel_id: Any) -> tuple[Any, Any]:
    """The server and the channel a delivery goes to, or DestinationNotFound for either."""
    from app import bot

    guild = bot.get_guild(int(guild_id))
    if guild is None:
        raise DestinationNotFound(f"guild {guild_id} not found")

    channel = guild.get_channel(int(channel_id or 0))
    if channel is None:
        raise DestinationNotFound(f"channel {channel_id} of guild {guild_id} not found")
    return guild, channel


def is_guild_admin(user: Any, managers: Iterable[str] = ()) -> bool:
    """Whether the member may configure Keiko: Administrator, Manage Server, or one of
    the roles `managers` names, the server's Tutores do Keiko."""
    permissions = getattr(user, "guild_permissions", None)
    if permissions and (permissions.administrator or permissions.manage_guild):
        return True

    return holds_a_role(user, managers)


def holds_a_role(user: Any, roles: Iterable[str]) -> bool:
    """Whether the member holds one of the roles whose ids `roles` lists."""
    wanted = {str(role) for role in roles}
    held = {str(role.id) for role in getattr(user, "roles", None) or ()}
    return bool(wanted & held)


def invite_url(source: str) -> str:
    """The link that adds Keiko to a server, counting the place it was shown in."""
    return f"{commands_constants.INVITE_URL}?{urlencode({'source': source})}"


async def find_user(client: Any, user_id: int) -> discord.User | None:
    """The user from the client's cache, else from Discord's API, or None when Discord
    names no such user or does not answer."""
    cached = client.get_user(user_id)
    if cached is not None:
        return cached

    try:
        return await client.fetch_user(user_id)
    except discord.HTTPException:
        return None


async def send_dm(
    user: Any, embed: discord.Embed | None = None, *, view: Any = None
) -> bool:
    """Send `embed` to `user` by DM, with `view` under it, or a card's `view` alone:
    False when there is no user or Discord refuses it, as when their DMs are closed."""
    if user is None:
        return False

    sent: dict[str, Any] = {} if embed is None else {"embed": embed}
    if view is not None:
        sent["view"] = view
    try:
        await user.send(**sent)
    except discord.HTTPException:
        return False
    return True


async def postable_file(attachment: Any, channel: Any) -> discord.File | None:
    """A file someone uploaded, as one Keiko can post on `channel`: None over the
    channel's upload cap, or when Discord does not hand its bytes."""
    if attachment is None or attachment.size > channel.guild.filesize_limit:
        return None

    try:
        content = await attachment.read()
    except discord.HTTPException:
        return None
    return discord.File(BytesIO(content), filename=attachment.filename)


def parse_valid_locale(locale: discord.Locale) -> discord.Locale:
    locale_value = str(getattr(locale, "value", locale)).lower()
    if locale_value == discord.Locale.brazil_portuguese.value.lower():
        return discord.Locale.brazil_portuguese
    return discord.Locale.american_english


def speak(interaction: Any, language: str) -> str:
    """Make `language` what every later read of the interaction's locale answers in."""
    interaction.locale = parse_valid_locale(language)
    return language


def ml(key: str, locale: str | discord.Locale) -> str:
    try:
        return t(key, locale=parse_locale(locale), default=t(key, locale="en-us"))
    except Exception:
        return t(key, locale="en-us")


class SetupRow(CopyBlock):
    """A command's row on /setup and on the greeting, read through `command_text`."""

    label: CopyText = Field(
        description="The feature's one name: its /setup row, its line on the first "
        "message, its buttons and its History.",
        examples=[{"en-us": "Link Blocker", "pt-br": "Bloqueio de Links"}],
        json_schema_extra={"role": "copy"},
    )
    description: CopyText = Field(
        description="The row's one-line pitch, drawn under the name.",
        json_schema_extra={"role": "copy"},
    )


def command_text(command: Command, path: str, locale: str | discord.Locale) -> str:
    """The text a command writes under `path` of its own copy, as `ml` resolves it."""
    return ml(f"{command.key}.{path}", locale)


def category_lines(locale: str) -> str:
    """One short line per category /setup offers features in, its emoji, its name and
    a few of its features in plain words, in the declared order, then the utility
    line."""
    offered = {feature.category for feature in setup_features()}
    lines = [
        fill(
            ml("texts.category_line", locale),
            emoji=emoji,
            name=ml(f"texts.categories.{category}", locale),
            features=ml(f"texts.category_highlights.{category}", locale),
        )
        for category, emoji in PARENT_GROUPS.items()
        if category in offered
    ]
    return "\n".join([*lines, ml("texts.utility_line", locale)])


def get_command_by_key(bot, key: str) -> discord.app_commands.Command:
    for command in bot.app_commands:
        if hasattr(command, "_attr") and command._attr == key:
            return command

    return None


def get_command_display_name(bot: Any, key: str, locale: str | discord.Locale) -> str:
    command = get_command_by_key(bot, key)
    valid_locale = parse_valid_locale(locale)
    valid_locale_value = getattr(valid_locale, "value", str(valid_locale))
    if command:
        extras = getattr(command, "extras", {}) or {}
        locale_extras = extras.get(valid_locale_value, {}) or {}
        command_name = locale_extras.get("locale_qualified_name")
        if command_name:
            return command_name

    if setup_feature(key) is not None:
        return command_text(
            configure_command(), "command.slash.name", valid_locale_value
        )

    return str(key).replace("_", " ")


def stored_value(entry: dict[str, Any]) -> Any:
    """The value a saved entry holds, machine-readable when it kept both."""
    return entry.get("_raw_value", entry.get("value"))


def fill(text: str, **values: Any) -> str:
    """Replace every `$name` (or `${name}`) in a localized line with the value given
    for it, each name read whole and in one pass, so a value put in is never read
    again; a line that writes a given name as `{name}` is refused."""
    written, reads = plain(text), fact_names(text)
    braced = [name for name in values if f"{{{name}}}" in written and name not in reads]
    if braced:
        raise ValueError(
            f"{text!r} writes {{{braced[0]}}}: copy names a value as ${braced[0]}"
        )
    return filled(text, values)


def inside_quote(text: str) -> str:
    """`text` as the value of a copy that writes it after `> `: each later line opens
    with `> ` too, so all of it stays inside the quote."""
    return "\n> ".join(text.splitlines())


def quoted_lines(text: str) -> str:
    """The lines of `text` inside a quote, without their `> `."""
    return "\n".join(
        line.removeprefix("> ") for line in text.splitlines() if line.startswith("> ")
    )


def join_names(names: list[str], locale: str) -> str:
    """The names as one phrase in `locale`: "A, B e C", "A, B and C"."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])}{ml('texts.list_and', locale)}{names[-1]}"


def number_label(number: float, locale: str) -> str:
    """A number with the thousands and decimal marks of `locale`: "1,500", "1.500",
    "1.5", "1,5"."""
    whole = isinstance(number, int) or float(number).is_integer()
    grouped = f"{int(number):,}" if whole else f"{number:,}"
    if parse_locale(locale) != "pt-br":
        return grouped
    return grouped.translate(str.maketrans({",": ".", ".": ","}))


def plural_text(key: str, count: int, locale: str) -> str:
    """The Plural block `key` read for `count` in `locale`, its `$count` written with
    the thousands mark of `locale`: "1 mensagem", "1.800 mensagens"."""
    words = block(key, Plural).for_count(count).get(parse_locale(locale))
    return fill(words, count=number_label(count, locale))


def at_least(count: int, locale: str) -> str:
    """A count Keiko stopped at, read as a floor: "5,000+", "5 mil+"."""
    return fill(
        ml("texts.count_at_least", locale),
        count=f"{count:,}",
        thousands=f"{count // 1000:,}".replace(",", "."),
    )


def rounded_count(count: int, locale: str) -> str:
    """A count as a person says it, the thousands rounded down from a thousand on:
    "840", "98 mil", "98k"."""
    if count < 1000:
        return number_label(count, locale)

    thousands = number_label(count // 1000, locale)
    return fill(ml("texts.count_in_thousands", locale), thousands=thousands)


def fill_placeholders(
    template: str, values: dict[str, str], required: str | None = None
) -> str:
    """Fill each `{name}` of a user's template in one pass, adding `{required}` if
    missing under each of its names."""
    if required and not any(
        f"{{{name}}}" in template for name in admin_names(required)
    ):
        template += f"\n{{{required}}}"
    return templated(template, values)


def format_traceback_message(traceback: str) -> str:
    if traceback == "NoneType: None\n":
        return None

    kept = traceback
    if len(kept.split("\n")) > 15:
        kept = "\n".join(kept.split("\n")[-15:])
        tb_formatted = kept
        if len(tb_formatted) > 3000:
            tb_formatted = "...\n" + tb_formatted[-3000:]
        return tb_formatted
    return kept


def command_extensions(command: Command) -> list[str]:
    """The modules of a command's cogs that load as extensions: every cog that is no
    slash subgroup, in the declared order; a module without `setup(bot)` is refused."""
    found: list[str] = []
    for cog in command.cogs:
        module = cog.__module__
        if issubclass(cog, discord.app_commands.Group) or module in found:
            continue
        if not callable(getattr(import_module(module), "setup", None)):
            raise ValueError(
                f"{command.key!r} declares the cog {cog.__name__}, whose module {module} "
                "has no `async def setup(bot)` to add it"
            )
        found.append(module)
    return found


def extension_paths(name: str) -> list[str]:
    """The modules of the cog extension `name`: a module, a core cog or a command."""
    if name.startswith("app."):
        return [name]

    if name in cogconstants.CORE_COGS:
        return [f"app.core.{name}"]
    return command_extensions(command_for(name))


def extension_names() -> list[str]:
    """The names `extension_paths` turns into modules: the core cogs, then the key of
    every command with a cog that loads as an extension, in the declared order."""
    keys = [command.key for command in commands() if command_extensions(command)]
    return [*cogconstants.CORE_COGS, *keys]


def startup_extensions() -> list[str]:
    """The core cogs, then the extensions of every command that is not lazy, in the
    declared order."""
    found = [f"app.core.{name}" for name in cogconstants.CORE_COGS]
    for command in commands():
        if not command.lazy:
            found.extend(
                module for module in command_extensions(command) if module not in found
            )
    return found


def lazy_commands() -> list[str]:
    """The keys of the commands whose cogs load once Keiko is ready."""
    return [command.key for command in commands() if command.lazy]


async def cogs_manager(bot, mode: str, cogs: list[str], sync: bool = False) -> None:
    from app import logger

    for cog in cogs:
        for extension in extension_paths(cog):
            if mode == "unload":
                await bot.unload_extension(extension)

            elif mode == "load":
                await bot.load_extension(extension)

            elif mode == "reload":
                await bot.reload_extension(extension)
            else:
                raise ValueError("Invalid mode.")

    cogs_list = ", ".join(cogs)
    logger.info(f"Cogs {cogs_list} {mode}ed.", log_type=logconstants.COMMAND_INFO_TYPE)

    if sync:
        await bot.tree.sync()


def format_datetime_output(datetime) -> str:
    days, seconds = datetime.days, datetime.seconds
    hours = (seconds // 3600) % 24
    minutes = (seconds % 3600) // 60
    seconds = seconds % 60

    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds or not parts:
        parts.append(f"{seconds}s")

    return " ".join(parts)


def split_messages(stored: Any) -> list[str]:
    """The messages a saved value holds, as a list or `;`-joined, blanks left out."""
    entries = (
        stored if isinstance(stored, (list, tuple)) else str(stored or "").split(";")
    )
    return [str(entry).lstrip() for entry in entries if str(entry).strip()]


def kept_messages(stored: Any, mode: Any, default: str) -> list[str]:
    """The messages a sender picks from: none while the saved `mode` chose none,
    Keiko's `default` while it keeps it or nothing is saved, the saved messages
    otherwise."""
    if mode == "none":
        return []

    written = split_messages(stored)
    return [default] if mode == "default" or not written else written


def values_of(
    responses: list[dict[str, Any]], keys: Iterable[str] | None = None
) -> dict[str, Any]:
    """A preview's answers as `{key: machine value}`, envelopes unwrapped.

    The shape belongs to the platform's `responses_for_preview`, so every
    sender reads it the same way instead of spelling the unwrap again.
    """
    wanted = set(keys) if keys is not None else None
    return {
        item["key"]: stored_value(item)
        for item in responses
        if item.get("key") and (wanted is None or item["key"] in wanted)
    }
