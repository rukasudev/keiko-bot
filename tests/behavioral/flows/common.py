"""What every form's flow shares: the fixed server, seeding a saved configuration and
its history, opening a command over it (from one admin or two at once), the two
ways out of a setup (Back to its intro, or the message left alone) and an item
removed from its panel."""

import copy
import datetime
import inspect
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from app.core.cogs import LIFECYCLE_ANALYTICS_EVENTS
from app.data import data, wait
from tests.behavioral.harness.copy_keys import copy_text
from tests.generators.moderations import seed_cog
from tests.mocks.discord import create_guild, create_member

GUILD_ID = "123456789"
ADMIN_ID = "555"
FIXED_EVENT_TIME = datetime.datetime(2026, 1, 1, 9, 30, 0, tzinfo=datetime.timezone.utc)
UPLOADED_URL = "https://cdn.discordapp.com/attachments/999/1/custom-banner.png"
KEPT_DEFAULT = {"value": "default", "title": "Mensagens de Notificação", "hidden": True}


def seed_document(deps, form: str, document: dict[str, Any]) -> None:
    """Save `document` as the server's `form`, as a deep copy: the engine edits
    nested lists in place, and a shared seed would carry one test's edits into
    the next."""
    seed_cog(deps.mongo_client, form, copy.deepcopy(document))


def dump_channel(deps) -> SimpleNamespace:
    """The channel an uploaded image is re-sent to: it answers `UPLOADED_URL` and
    keeps what each send carried in `sent`."""
    sent = []

    async def send(*args, **kwargs):
        sent.append(kwargs)
        return SimpleNamespace(attachments=[SimpleNamespace(url=UPLOADED_URL)])

    channel = SimpleNamespace(send=send, sent=sent)
    deps.bot.get_channel = lambda _channel_id: channel
    return channel


def seed_history(deps, form: str, *events: str) -> None:
    """Changes the history screen lists, one an hour from a fixed clock."""
    for index, event in enumerate(events):
        wait(
            data().events_changes.insert(
                {
                    "ts": FIXED_EVENT_TIME + datetime.timedelta(hours=index),
                    "type": LIFECYCLE_ANALYTICS_EVENTS[event],
                    "guild_id": GUILD_ID,
                    "cog": form,
                    "actor": {"kind": "user", "id": ADMIN_ID},
                    "trace_id": None,
                    "session_id": None,
                    "props": {"source": "manager"},
                    "v": 1,
                }
            )
        )


async def open_manager(
    scenario_factory, deps, locale: str, form: str, seed: Callable[[Any], Any]
):
    """Run `seed(deps)` (sync or async), then open `form` as its command does."""
    seeded = seed(deps)
    if inspect.isawaitable(seeded):
        await seeded
    return await scenario_factory(locale=locale).start_command(form)


async def panel_after_the_setup(scenario) -> None:
    """The setup confirmed and its work done, the admin opens the command's panel,
    as the activation's Abrir painel do comando does: on a message of its own (no
    panel follows a setup by itself since step 52 round 4)."""
    await scenario.finish()
    await scenario.start_command(scenario.command_key)


async def back_to_intro(scenario) -> None:
    """Back on the setup's first step, to its intro, then Configurar again: the step
    shows again with what was drafted on it forgotten."""
    await scenario.go_back()
    await scenario.configure()


async def abandon(scenario) -> None:
    """The setup has no Cancelar: the admin closes its message and walks away, and
    its deadline passes."""
    await scenario.leave()


async def two_panels(scenario_factory, form: str, locale: str):
    """Two admins of the same server, Tester (555) and Helper (556), each with
    `form`'s panel open."""
    guild = create_guild()
    first_admin = create_member(guild, id=555, name="Tester")
    second_admin = create_member(guild, id=556, name="Helper")
    first = await scenario_factory(
        locale=locale, guild=guild, user=first_admin
    ).start_command(form)
    second = await scenario_factory(
        locale=locale, guild=guild, user=second_admin
    ).start_command(form)
    return first, second


async def remove_item(scenario, target: str) -> None:
    """Remove on the panel's item `target` (`<list>$<index>`), confirmed."""
    await scenario.click(f"remove_this:{target}")
    await scenario.click("remove_items")


async def delete_feature(scenario) -> None:
    """Delete on the panel, confirmed: the feature and what it saved are gone."""
    await scenario.click("disable")
    await scenario.click("delete_all")


async def write_message(scenario, mode_key: str, *texts: str) -> None:
    """The messages turned to the admin's own on the card's select, their screen
    opened, `texts` typed one modal each from the first message on (each past the
    last adds one), and the card shown again."""
    await scenario.select_option("custom", target=mode_key)
    await scenario.click("customize:messages")
    for entry, text in enumerate(texts):
        await scenario.click(f"customize:messages${entry}")
        first = scenario.pending_modal_fields()[0]
        await scenario.submit_modal({first: text})
    await scenario.click("back")


def told_listed_again(scenario, field: str, locale: str, member: bool = False) -> bool:
    """Whether the line refusing a value the list already holds was told, pointing at
    the field whose copy key is `field`, in the words for a member when `member`."""
    block = "errors.item_already_listed"
    message = f"{block}.overrides.0.message" if member else f"{block}.message"
    told = copy_text(message, locale, field=copy_text(field, locale))
    return any(event.get("content") == told for event in scenario.outputs)
