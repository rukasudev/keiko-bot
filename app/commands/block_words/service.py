"""Block words: the words Discord's AutoMod blocks in a server, in one keyword rule
Keiko creates, keeps in step with what the admin saved and deletes with the feature."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import discord

from app.constants import DiscordLimits
from app.core.cache import read_cog_data
from app.core.cogs import is_feature_on
from app.core.feature_health import Figure, figure_lines
from app.core.utils import ensure_list, fill, ml
from app.forms import document_values
from app.forms.features.feature import (
    CommitContext,
    CommitResult,
    GenericCogFeature,
    OpenContext,
    Opened,
)
from app.forms.form.form_state import Answer


@dataclass(frozen=True)
class Rule:
    """What the AutoMod rule holds: the words it blocks as the admin typed them, how
    a message's word must match one, the message the member reads (Discord's own when
    empty), the channels and roles it leaves alone, and whether it runs."""

    words: tuple[str, ...]
    match: str
    message: str
    channels: tuple[int, ...]
    roles: tuple[int, ...]
    enabled: bool

    @property
    def keywords(self) -> list[str]:
        """The words as AutoMod reads them, with the wildcards their match asks for:
        none for the exact word, one after it for the words that start with it, one
        on each side for any word that contains it."""
        shape = {"prefix": "{}*", "anywhere": "*{}*"}.get(self.match, "{}")
        return [shape.format(word) for word in self.words]


def rule_of(document: Mapping[str, Any], enabled: bool) -> Rule:
    """The rule the saved settings ask for, running or not as `enabled` says, the exact
    word matched when no match is saved."""
    saved = document_values(document)
    words = str(saved.get("words") or "").split("\n")
    return Rule(
        words=tuple(word for word in words if word),
        match=str(saved.get("match") or "exact"),
        message=str(saved.get("answer") or "").strip(),
        channels=_ids(saved.get("allowed_chats")),
        roles=_ids(saved.get("allowed_roles")),
        enabled=enabled,
    )


def rule_id_of(document: Mapping[str, Any]) -> int | None:
    """The id of the AutoMod rule a saved document keeps, None before it has one."""
    state = document.get("state")
    kept = state.get("rule_id") if isinstance(state, Mapping) else None
    return int(kept) if kept else None


def _ids(value: Any) -> tuple[int, ...]:
    return tuple(int(item) for item in ensure_list(value) if str(item).isdigit())


def can_keep_rules(guild: Any) -> bool:
    """Whether Keiko may create, change and delete AutoMod rules in `guild`."""
    return bool(guild.me.guild_permissions.manage_guild)


async def at_rule_limit(guild: Any) -> bool:
    """Whether `guild` already holds as many keyword rules as Discord allows; False
    when Discord does not tell, so the save says what went wrong instead."""
    try:
        rules = await guild.fetch_automod_rules()
    except discord.HTTPException:
        return False

    keyword = discord.AutoModRuleTriggerType.keyword
    held = sum(1 for rule in rules if rule.trigger.type is keyword)
    return held >= DiscordLimits.AUTOMOD_KEYWORD_RULES


async def create_rule(guild: Any, rule: Rule, context: CommitContext) -> str:
    """Create the AutoMod rule `rule` describes; the id Discord gave it."""
    created = await guild.create_automod_rule(
        event_type=discord.AutoModRuleEventType.message_send,
        reason=_reason(guild, context.user_id, context.locale),
        **_rule_fields(rule, context.locale),
    )
    return str(created.id)


def _reason(guild: Any, user_id: str, locale: str) -> str:
    member = guild.get_member(int(user_id)) if user_id.isdigit() else None
    name = member.display_name if member is not None else user_id
    return fill(ml("block_words.ui.texts.reason", locale), user=name)


def _rule_fields(rule: Rule, locale: str) -> dict[str, Any]:
    action = discord.AutoModRuleAction(custom_message=rule.message or None)
    return {
        "name": ml("block_words.ui.texts.rule_name", locale),
        "trigger": discord.AutoModTrigger(
            type=discord.AutoModRuleTriggerType.keyword,
            keyword_filter=rule.keywords,
        ),
        "actions": [action],
        "enabled": rule.enabled,
        "exempt_channels": [discord.Object(id=channel) for channel in rule.channels],
        "exempt_roles": [discord.Object(id=role) for role in rule.roles],
    }


async def kept_rule(guild: Any, rule_id: int | None) -> Any:
    """The AutoMod rule Keiko keeps under `rule_id`, None once Discord has none."""
    if rule_id is None:
        return None

    try:
        return await guild.fetch_automod_rule(rule_id)
    except discord.NotFound:
        return None


async def update_rule(
    guild: Any, rule_id: int | None, rule: Rule, context: CommitContext
) -> str | None:
    """Make the kept rule hold `rule`, creating it again when Discord no longer has
    it; the new id when it was created, None when it was only edited."""
    found = await kept_rule(guild, rule_id)
    if found is None:
        return await create_rule(guild, rule, context)

    await found.edit(
        reason=_reason(guild, context.user_id, context.locale),
        **_rule_fields(rule, context.locale),
    )
    return None


class BlockWordsFeature(GenericCogFeature):
    """The words of a server, kept as one AutoMod keyword rule: created on the setup,
    edited with the panel, disabled while paused, created again when it went missing,
    and deleted with the feature."""

    def __init__(self) -> None:
        super().__init__("block_words")

    async def open(self, context: OpenContext) -> Opened:
        """The document, or a refusal while Keiko cannot keep AutoMod rules, and a setup
        refused while the server holds Discord's most keyword rules."""
        guild = context.guild
        if guild is not None and not can_keep_rules(guild):
            return Opened(refusal="block_words.ui.errors.no_manage_server")

        opened = await super().open(context)
        if opened.document is None and guild is not None and await at_rule_limit(guild):
            return Opened(refusal="block_words.ui.errors.rule_limit")

        return opened

    async def before_setup(
        self,
        document: dict[str, Any],
        _answers: Mapping[str, Answer],
        context: CommitContext,
    ) -> dict[str, Any]:
        """Create the rule the setup asks for and keep its id."""
        rule_id = await create_rule(context.guild, rule_of(document, True), context)
        return {**document, "state": {"rule_id": rule_id}}

    async def before_edit(
        self,
        changes: dict[str, Any],
        _answers: Mapping[str, Answer],
        context: CommitContext,
    ) -> dict[str, Any]:
        """Make the rule hold the edited settings, keeping the id of a rule created
        again."""
        saved = context.document
        rule = rule_of({**saved, **changes}, is_feature_on(saved))
        created = await update_rule(context.guild, rule_id_of(saved), rule, context)
        return {**changes, "state": {"rule_id": created}} if created else changes

    async def commit_pause(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Disable the rule, then record the feature as off."""
        found = await kept_rule(context.guild, rule_id_of(context.document))
        if found is not None:
            await found.edit(
                enabled=False,
                reason=_reason(context.guild, context.user_id, context.locale),
            )
        return await super().commit_pause(payload, context)

    async def commit_unpause(
        self, payload: Mapping[str, Any], context: CommitContext
    ) -> CommitResult:
        """Enable the rule, created again when it went missing, then record the
        feature as on."""
        rule = rule_of(context.document, True)
        created = await update_rule(
            context.guild, rule_id_of(context.document), rule, context
        )
        if created:
            await self.update_document(
                context.guild_id, {"state": {"rule_id": created}}, context.user_id
            )
        return await super().commit_unpause(payload, context)

    async def after_disable(
        self, document: Mapping[str, Any], context: CommitContext
    ) -> None:
        """Delete the rule the dropped document kept."""
        found = await kept_rule(context.guild, rule_id_of(document))
        if found is not None:
            await found.delete(
                reason=_reason(context.guild, context.user_id, context.locale)
            )

    async def stats_lines(self, guild_id: str, locale: str) -> Sequence[str]:
        """How many words the rule blocks."""
        document = await read_cog_data(guild_id, self.key, True)
        words = rule_of(document, True).words if document else ()
        figures = [Figure("words", "🔤", len(words))] if words else []
        return figure_lines(self.key, figures, locale)


FEATURE = BlockWordsFeature()
