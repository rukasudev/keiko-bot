"""What every form's setup records and ends with: the setups to walk, the
activation card, a feature's row on its /setup category page, a scenario on a server
of a given id, and the events, story and audit record a setup leaves, compared without
what varies between runs."""

import pytest

from app.commands.setup.service import command_facts
from app.core.commands import setup_feature
from app.core.utils import command_text, ml
from app.ui.embed import card_row_text
from tests.behavioral.golden.paths import all_paths
from tests.mocks.discord import create_guild

# Every form's happy setup, in each locale it is recorded in.
SETUPS = [
    pytest.param(path, locale, id=f"{path.form}.{locale}")
    for path in all_paths()
    if path.name == "setup_happy"
    for locale in path.locales
]

VOLATILE = ("duration_ms", "duration_bucket", "ms_on_step")


def setup_row_text(command_key, locale, state="pending"):
    """The row /setup's category page draws for `command_key` in `state`, as the copy
    writes it: its name, then its state and what it does as subtext."""
    spec = setup_feature(command_key)
    facts = command_facts(
        emoji=spec.emoji,
        name=command_text(spec, "command.setup.label", locale),
        brief=command_text(spec, "command.setup.description", locale),
        state=state,
    )
    return card_row_text("setup.ui.cards.category.rows.feature", locale, facts)


def card_lines(components):
    """Every line of text a recorded Components V2 message shows, top to bottom."""
    lines = []
    for component in components:
        if component.get("type") == "text":
            lines += (component.get("content") or "").split("\n")
        lines += card_lines(component.get("children") or [])
    return lines


def activation_cards(scenario, locale):
    """The activation cards the scenario showed, in `locale`."""
    title = f"### {ml('commands.responses.enabled.title', locale=locale)}"
    return [
        event
        for event in scenario.outputs
        if event.get("components_v2")
        and title in card_lines(event.get("components") or [])
    ]


def in_guild(scenario_factory, guild_id):
    """A scenario factory whose server has the id `guild_id`."""

    def factory(locale="pt-br", guild=None, user=None):
        guild = guild or create_guild()
        guild.id = guild_id
        return scenario_factory(locale=locale, guild=guild, user=user)

    return factory


def _without_source(props):
    return {key: value for key, value in props.items() if key != "source"}


def records(guild_id, form, analytics_events, stories, deps):
    """The events, the story and the audit record `form`'s setup left on the server,
    each without where the setup was opened from (the events' source, the story's
    first line)."""
    events = [
        (
            event["type"],
            event["props"].get("source"),
            {
                key: value
                for key, value in event["props"].items()
                if key not in VOLATILE and key != "source"
            },
        )
        for event in analytics_events
        if event["guild_id"] == guild_id
    ]
    told = [
        (story[1], story[2], story[3][1:]) for story in stories if story[0] == guild_id
    ]
    audit = [
        {
            key: _without_source(value) if key == "props" else value
            for key, value in record.items()
            if key not in ("ts", "guild_id", "trace_id", "session_id")
        }
        for record in deps.mongo_client.events.changes.find(
            {"guild_id": guild_id, "cog": form}, {"_id": False}
        )
    ]
    return events, told, audit
