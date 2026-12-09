"""/limpar: a channel's chat, the admin picking what to clear on the card, counting
it, deleting it and reading the history of cleanups."""

from contextlib import contextmanager
from typing import Iterator, Optional
from unittest.mock import patch

from app.commands.clear_messages import service
from app.commands.clear_messages.cog import ClearMessages
from app.core import analytics, i18n
from app.core.utils import ml
from app.ui.embed import Response
from tests.mocks.discord import MockMember, create_member

FORM = "clear_messages"
FILTERS = "clear_messages.ui.cards.filters.rows"


def chatters(scenario) -> tuple[MockMember, MockMember]:
    """Two members of the scenario's server who chat in its channels: Ana and Bia."""
    return (
        create_member(scenario.guild, id=771, name="Ana"),
        create_member(scenario.guild, id=772, name="Bia"),
    )


def a_bot(scenario) -> MockMember:
    """A bot of the scenario's server that posts in its channels."""
    return create_member(scenario.guild, id=773, name="Mee6", bot=True)


def channel(scenario):
    """The channel the scenario's commands are run in."""
    return scenario.guild.text_channels[0]


async def asks_to_clear(scenario, bot):
    """The scenario's member runs /moderação limpar."""
    await scenario.run_command(ClearMessages.clear, ClearMessages(bot))


async def picks(scenario, filter_name: str, value) -> None:
    """The admin picks `value` on the card's select of `filter_name` (`by`, `window`,
    `period`, `member` or `kind`): `amount` or `period`, a number, a period, a
    member, a kind."""
    placeholder = ml(f"{FILTERS}.{filter_name}.placeholder", scenario.locale)
    await scenario.select_option(value, target=placeholder)


async def picks_period(scenario, period: str) -> None:
    """The admin picks the messages by period, then `period` (`hour`, `day`, `week`,
    `month` or `always`)."""
    await picks(scenario, "by", "period")
    await picks(scenario, "period", period)


@contextmanager
def clock_at(moment) -> Iterator[None]:
    """Keiko's clock reads `moment`, for what runs inside, when /limpar finds where a
    period starts."""
    with patch.object(service, "utc_now", lambda: moment):
        yield


async def types_text(scenario, text: str) -> None:
    """The admin opens the card's text and types `text`, empty to take it out."""
    await scenario.click("clear_messages:text")
    label = ml("clear_messages.ui.texts.text_modal.label", scenario.locale)
    await scenario.submit_modal({label: text})


async def counts(scenario) -> None:
    """The admin clicks Avançar: Keiko counts what the filters pick."""
    await scenario.click("clear_messages:done")


async def deletes(scenario) -> None:
    """The admin says yes to the question, typing its words when it asks them."""
    await scenario.click("card_confirm")
    if scenario.pending_modal is not None:
        await types_words(scenario)


async def types_words(scenario, words: Optional[str] = None) -> None:
    """The admin types the question's words in its modal, its own when None."""
    question = i18n.block("clear_messages.ui.responses.confirm", Response)
    typed = next(item.typed for item in question.overrides if item.typed)
    label = typed.label.get(scenario.locale)
    phrase = typed.phrase.get(scenario.locale)
    await scenario.submit_modal({label: phrase if words is None else words})


async def clears(scenario, bot) -> None:
    """The admin runs /limpar, counts and deletes, the filters left as they open."""
    await asks_to_clear(scenario, bot)
    await counts(scenario)
    await deletes(scenario)


async def recorded() -> None:
    """Keiko's batch of events reaches the database, as its loop writes it every few
    seconds."""
    await analytics.flush()
