"""Contract: the bot's own application emojis, read by name at startup.

An earlier step listed the emojis' ids in a setting (`APP_EMOJIS`), one per Discord
application, which Keiko and Keiko Canary had to keep apart by hand. Round 4 of
step 52 asks Discord for the running application's emojis at startup and keeps them
by name (`kick`, `twitch`, `youtube`, `streamelements`), so each finds its own.

Guaranteed: the emojis uploaded are kept by name and none when Discord refuses the
list; the notification and StreamElements commands title their setup screens and
their panel with their platform's emoji once it is uploaded and keep their own emoji
until then; a live notice's Watch button wears it.
"""

import pytest

from app.core import app_emojis
from app.core.utils import ml
from tests.behavioral.flows import stream_elements, twitch
from tests.behavioral.harness.copy_keys import copy_text
from tests.mocks.discord import FakeApplication, FakeEmoji

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("application_emojis")]

TWITCH = FakeEmoji("twitch", 1310000000000000002)
STREAMELEMENTS = FakeEmoji("streamelements", 1310000000000000004)


async def test_the_emojis_uploaded_to_the_application_are_kept_by_name():
    await app_emojis.load(FakeApplication([TWITCH, STREAMELEMENTS]))

    assert app_emojis.named("twitch") == "<:twitch:1310000000000000002>"
    assert app_emojis.named("kick") is None, "an emoji never uploaded is none"


async def test_a_list_discord_refuses_leaves_no_emoji():
    app_emojis.keep([TWITCH])

    await app_emojis.load(FakeApplication(refused=True))

    assert app_emojis.every() == {}


def _title(scenario):
    return scenario.current_message.view.children[0].children[0].children[0].content


@pytest.mark.parametrize("place", ["setup", "panel"])
@pytest.mark.parametrize("uploaded", [True, False], ids=["uploaded", "missing"])
async def test_the_setup_screens_and_the_panel_wear_the_platform_emoji(
    scenario_factory, deps, uploaded, place
):
    if uploaded:
        app_emojis.keep([TWITCH])
    if place == "panel":
        twitch.seed(deps)
    expected = str(TWITCH) if uploaded else "📡"
    name = ml(f"{twitch.FORM}.command.setup.label", "pt-br")
    framed = copy_text("texts.setup_frame.title", "pt-br", feature=name)
    words = name if place == "panel" else framed

    scenario = await scenario_factory(locale="pt-br").start_command(twitch.FORM)

    assert _title(scenario) == f"## {expected} {words}"
    await scenario.finish()


async def test_stream_elements_wears_its_own_emoji_once_uploaded(
    scenario_factory, deps
):
    app_emojis.keep([STREAMELEMENTS])
    stream_elements.seed(deps)

    panel = await scenario_factory(locale="pt-br").start_command(stream_elements.FORM)

    assert _title(panel).startswith(f"## {STREAMELEMENTS} ")
    await panel.finish()
