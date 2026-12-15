"""The Discord adapter under the offline harness.

The goldens prove the screens; these prove the hostile-environment rules: a
duplicate click does nothing, a stale click gets a notice and the current screen,
two concurrent clicks are serialized, expiry is visible, a replacement survives a
failed delete, and payloads obey Discord.
"""

import asyncio
import logging
import re
import time
from dataclasses import replace
from types import SimpleNamespace

import discord
import pytest

from app.constants import FormConstants, ViewConstants
from app.core.utils import fill, ml
from app.forms.discord.interactions import decode, encode
from app.forms.discord.views import Dispatcher, PendingUpload, modal_of
from app.forms.form.components import (
    ChoiceOption,
    FileInput,
    Input,
    Screen,
    SelectInput,
    TextInputs,
)
from tests.behavioral.flows import welcome as welcome_flow
from tests.behavioral.flows.block_links import seed as seed_block_links
from tests.behavioral.flows.common import seed_document
from tests.behavioral.flows.welcome import ENABLED as WELCOME_ENABLED
from tests.behavioral.harness import locators
from tests.behavioral.harness.driver import FormScenario
from tests.helpers.components import button_labels, card_texts
from tests.mocks.discord import create_guild, create_member

pytestmark = pytest.mark.behavioral

LAYOUT_ITEMS = (
    discord.ui.Container,
    discord.ui.Section,
    discord.ui.TextDisplay,
    discord.ui.ActionRow,
    discord.ui.Button,
    discord.ui.Select,
    discord.ui.ChannelSelect,
    discord.ui.RoleSelect,
    discord.ui.UserSelect,
    discord.ui.MediaGallery,
    discord.ui.Thumbnail,
    discord.ui.Separator,
)


@pytest.fixture
def scenario_of(deps):
    def factory(locale="pt-br", guild=None):
        guild = guild or create_guild()
        user = create_member(guild, id=555, name="Tester")
        return FormScenario(
            guild=guild, user=user, locale=locale, mongo=deps.mongo_client
        )

    return factory


def _button(scenario, target):
    return scenario.current_message, scenario.component(target)


def _bot_events(scenario):
    return [event for event in scenario.outputs if event["actor"] == "bot"]


def _first_answer(events):
    """A defer, or the edit that disables the message clicked while it waits."""
    return any(event["kind"] in ("defer", "edit") for event in events)


def _notices(scenario, key):
    text = ml(f"texts.notices.{key}", locale=scenario.locale_str)
    return [output for output in scenario.outputs if output.get("content") == text]


def _controls(message):
    """The actions a message still offers, as the codec names them."""
    targets = map(locators.codec_target, locators.clickable_items(message))
    return [target for target in targets if target]


def _card_lines(components):
    """Every text a recorded Components V2 message shows, top to bottom."""
    lines = []
    for component in components:
        if component.get("type") == "text":
            lines += (component.get("content") or "").split("\n")
        lines += _card_lines(component.get("children") or [])
    return lines


def _http_error(status, code=None, text="refused"):
    response = SimpleNamespace(status=status, reason=text)
    return discord.HTTPException(
        response, {"code": code, "message": text} if code else text
    )


def test_a_custom_id_stays_within_discords_limit():
    """Discord refuses a whole message whose component has a custom id over 100
    characters: `encode` refuses one, so no suite can draw it, and the longest
    feature with the longest action and argument the forms draw, at a three-digit
    revision, still fits."""
    from app.constants import DiscordLimits
    from app.forms.features import feature_keys

    longest = max(feature_keys(), key=len)
    session_id = f"{longest}-{'f' * 16}"
    for action, arg in (
        ("edit", "default_roles_config/default_roles_bot"),
        ("aside", "preview:notifications$0"),
        ("reopen", longest),
    ):
        assert len(encode(session_id, 999, action, arg)) <= DiscordLimits.CUSTOM_ID

    with pytest.raises(ValueError):
        encode(session_id, 1, "x" * DiscordLimits.CUSTOM_ID)


def test_the_codec_round_trips_and_rejects_foreign_ids():
    custom_id = encode("abc", 7, "section", "2")
    component = decode(custom_id)
    assert (component.session_id, component.revision, component.action) == (
        "abc",
        7,
        "section",
    )
    assert component.arg == "2" and component.target == "section:2"
    assert decode(encode("abc", 1, "cancel")).arg is None
    assert decode("card_done") is None and decode("k:bad") is None


def test_the_list_buttons_become_their_events():
    """P4 and tw-8 (beta.2): a remove picker reports every value chosen, its
    confirmation, the pages, the search and a preview naming one item."""
    from app.forms.discord.interactions import to_event
    from app.forms.form import events as form_events
    from app.forms.form.manager import PageTurned, SearchRequested

    click = SimpleNamespace(id=42)

    def event(action, arg=None, payload=None):
        return to_event(click, decode(encode("s", 3, action, arg)), payload)

    chosen = event("targets", None, ["links$0", "links$2"])
    assert isinstance(chosen, form_events.TargetsChosen)
    assert chosen.values == ("links$0", "links$2")
    assert isinstance(event("remove_items"), form_events.RemovalConfirmed)
    assert event("page", "2") == PageTurned("42", 3, 2)
    assert isinstance(event("search"), SearchRequested)
    preview = event("aside", "preview:notifications$1")
    assert (preview.name, preview.target) == ("preview", "notifications$1")
    assert (event("aside", "help").name, event("aside", "help").target) == ("help", "")


def test_a_button_on_the_card_sets_its_value_as_a_select_drafts_one():
    """N4 (beta.2 round 2): Sim and Não on a card report the value they set for
    their key, the same draft a select of the card reports."""
    from app.forms.discord.interactions import to_event
    from app.forms.form import events as form_events

    click = SimpleNamespace(id=42)
    pressed = to_event(
        click, decode(encode("s", 3, "set", "mention_everyone=true")), None, "card"
    )
    picked = to_event(
        click, decode(encode("s", 3, "draft", "timezone")), ["UTC"], "card"
    )

    assert pressed == form_events.Drafted("42", 3, "card", {"mention_everyone": "true"})
    assert picked == form_events.Drafted("42", 3, "card", {"timezone": ["UTC"]})


def test_a_button_of_one_entry_of_a_section_names_the_section_and_the_entry():
    """Step 52 round 3: the Edit and the red Remove beside one message, and Add past
    the last, report the messages section and which message; the section's own
    button names no entry."""
    from app.forms.discord.interactions import to_event
    from app.forms.form import events as form_events

    click = SimpleNamespace(id=42)

    def event(action, arg):
        return to_event(click, decode(encode("s", 3, action, arg)), None, "card")

    assert event("section", "4$1") == form_events.SectionOpened("42", 3, "card", 4, "1")
    assert event("reset", "4$0") == form_events.SectionReset("42", 3, "card", 4, "0")
    assert event("section", "4$title") == form_events.SectionOpened(
        "42", 3, "card", 4, "title"
    )
    assert event("section", "4") == form_events.SectionOpened("42", 3, "card", 4, None)


def test_a_member_picture_is_read_from_the_server_the_session_runs_in():
    """B3 (beta.2 round 3): the card reads a picked member's picture by id, and
    a member the server does not know has none."""
    from app.forms.discord.callbacks import MemberPictures

    guild = create_guild()
    create_member(guild, id=777, name="Amiga")
    pictures = MemberPictures(guild)

    assert pictures.get("777") == "https://cdn.discordapp.com/avatars/777/fake.png"
    assert pictures.get("888") is None
    assert pictures.get("not-an-id") is None
    assert MemberPictures(None).get("777") is None


def test_the_yes_and_no_of_a_card_are_two_buttons_inside_it():
    from app.forms.discord.views import layout_of
    from app.forms.form.components import (
        Card,
        CardHeader,
        Choice,
        ChoiceOption,
        SectionView,
    )

    yes_no = Choice(
        "card",
        (
            ChoiceOption("Sim", "true", "primary", True),
            ChoiceOption("Não", "false", "secondary"),
        ),
        slot="mention_everyone",
    )
    section = SectionView(0, "mention", "📣 **Mencionar**", ("> Sim",), (), None)
    card = Card("card", CardHeader("T", ""), (replace(section, controls=(yes_no,)),))
    view = layout_of(
        Screen(components=(card,), flavour="components_v2"),
        lambda action, arg=None: f"k:s:1:{action}:{arg}",
        None,
    )

    container = view.children[0]
    buttons = [
        item
        for item in locators.walk_items(container)
        if isinstance(item, discord.ui.Button)
    ]
    assert [(button.label, button.style, button.custom_id) for button in buttons] == [
        ("Sim", discord.ButtonStyle.primary, "k:s:1:set:mention_everyone=true"),
        ("Não", discord.ButtonStyle.secondary, "k:s:1:set:mention_everyone=false"),
    ]


@pytest.mark.parametrize(("declared", "drawn"), [({}, 25), ({"max": 10}, 10)])
def test_a_roles_select_takes_at_most_the_max_its_form_declares(declared, drawn):
    """A select of a card's selects section takes at most its `max` roles, and
    Discord's 25 when it declares none."""
    from app.forms.discord.views import layout_of
    from app.forms.form.actions.selects import select_picker
    from app.forms.form.components import Card, CardHeader, SectionView
    from app.forms.form.form_yaml import Select

    named = {"en-us": "Roles", "pt-br": "Cargos"}
    select = Select(
        type="assignable_roles", key="roles", label=named, placeholder=named, **declared
    )
    picker = select_picker("card", select, None, "pt-br")
    section = SectionView(0, "roles", "👥 **Cargos**", (), (), None, controls=(picker,))
    card = Card("card", CardHeader("T", ""), (section,))
    view = layout_of(
        Screen(components=(card,), flavour="components_v2"),
        lambda action, arg=None: f"k:s:1:{action}:{arg}",
        None,
    )

    drawn_selects = [
        item
        for item in locators.walk_items(view.children[0])
        if isinstance(item, discord.ui.RoleSelect)
    ]
    assert [item.max_values for item in drawn_selects] == [drawn]


async def test_a_duplicate_click_changes_nothing(scenario_of):
    scenario = await scenario_of().start_command("default_roles")
    message, button = _button(scenario, "continue")
    interaction = scenario.interaction(on_message=message, target=button)
    await scenario.click(button, interaction=interaction)
    after_first = len(_bot_events(scenario))
    await scenario.click(button, interaction=interaction)
    assert len(_bot_events(scenario)) == after_first
    scenario.expect_step("default_roles_config")


async def test_a_stale_click_gets_only_the_current_screen(scenario_of):
    """A notice on top of the redraw raced the late-answer clock and lost with
    40060, dropping the redraw (B5, beta.2)."""
    scenario = await scenario_of().start_command("default_roles")
    message, old_button = _button(scenario, "continue")
    await scenario.confirm()
    screen = (scenario.rendered_summary, _controls(scenario.current_message))
    await scenario.click(old_button, on_message=message)
    assert _notices(scenario, "stale") == []
    scenario.expect_step("default_roles_config")
    assert scenario.outputs[-1]["kind"] in ("edit", "followup_edit")
    redrawn = (scenario.rendered_summary, _controls(scenario.current_message))
    assert redrawn == screen, "the same screen, drawn again"


async def test_two_concurrent_clicks_are_serialized(scenario_of):
    scenario = await scenario_of().start_command("default_roles")
    message, button = _button(scenario, "continue")
    first = scenario.interaction(on_message=message, target=button)
    second = scenario.interaction(on_message=message, target=button)
    await asyncio.gather(
        scenario.click(button, interaction=first),
        scenario.click(button, interaction=second),
    )
    scenario.expect_step("default_roles_config")
    assert _notices(scenario, "stale") == []
    assert scenario.outputs[-1]["kind"] in ("edit", "followup_edit")


async def test_expiry_takes_the_buttons_off_the_panels_red_question(scenario_of, deps):
    """The question the panel's Desativar asks is a red card: once the form expires
    only Abrir de novo is left under it, and the card says it expired."""
    seed_block_links(deps)
    scenario = await scenario_of().start_command("block_links")
    await scenario.click("disable")
    session = scenario.session.id
    question = scenario.current_message
    assert question.flags.components_v2 and not question.embeds
    await scenario.expire()
    message = scenario.current_message
    assert _controls(message) == ["reopen:block_links"]
    expired = ml("texts.notices.expired", locale="pt-br")
    assert expired in card_texts(message.view)
    scenario.expect_status("expired", session)


async def test_expiry_takes_the_buttons_off_a_card(scenario_of):
    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    assert scenario.current_message.flags.components_v2
    await scenario.expire()
    message = scenario.current_message
    assert _controls(message) == ["reopen:block_links"]
    items = list(locators.walk_items(message.view))
    texts = [item.content for item in items if isinstance(item, discord.ui.TextDisplay)]
    assert ml("texts.notices.expired", locale="pt-br") in texts


async def test_a_click_after_expiry_finalizes_the_message_again(scenario_of):
    """Broke as: a setup card that expired after Discord's token for it had died
    kept its buttons, and the next click closed it with an embed, which Discord
    refuses on a Components V2 message (50035), so the card never showed it had
    expired. Shared behaviour: the expiry of a form message (`expire_surface`, then
    `Executor.finalize`). Consumer that exposed it: the intro of every setup, once a
    card. Guaranteed: a click on a card whose form expired leaves only Abrir de
    novo on it."""
    scenario = await scenario_of().start_command("default_roles")
    session = scenario.session.id
    message, button = _button(scenario, "continue")
    with scenario.later(16 * 60):
        await scenario.expire()
    await scenario.click(button, on_message=message)
    assert _controls(scenario.current_message) == ["reopen:default_roles"]
    scenario.expect_status("expired", session)


async def test_a_click_on_a_forgotten_session_draws_the_expired_message(scenario_of):
    scenario = await scenario_of().start_command("default_roles")
    message, button = _button(scenario, "continue")
    scenario.restart()
    await scenario.click(button, on_message=message)
    assert _controls(message) == ["reopen:default_roles"]
    assert ml("texts.notices.expired", locale="pt-br") in card_texts(message.view)


async def test_a_replacement_survives_a_failed_delete(scenario_of):
    scenario = await scenario_of().start_command("block_links")
    scenario.discord_refuses("followup.delete_message", _http_error(404, 10008))
    await scenario.confirm()
    assert scenario.current_message.flags.components_v2
    assert not any(output["kind"] == "delete" for output in scenario.outputs)
    scenario.expect_step("link_settings")


async def test_a_held_card_is_usable_again_when_its_screen_fails_to_draw(
    scenario_of, deps
):
    """Broke as (beta.2 review, K2): a lookup disables the card while it runs,
    and the controls came back only after every effect succeeded; a Render that
    failed after the hold left every button of the card disabled for good.
    Shared: the hold and release of `callbacks.py` and `Executor.render`, which
    now records a screen only once Discord took it. Exposed by the StreamElements
    setup. Guaranteed: a held card is usable again whatever its effects did."""
    from tests.behavioral.flows import stream_elements

    stream_elements.known_streamers(deps)
    scenario = await scenario_of().start_command("stream_elements_commands")
    await scenario.confirm()
    card = scenario.current_message
    await scenario.click("customize:streamer")
    field = scenario.pending_modal_fields()[0]
    scenario.discord_refuses("followup.edit_message", _http_error(500), times=1)
    await scenario.submit_modal({field: "shroud"})

    controls = [
        item
        for item in locators.walk_items(card.view)
        if isinstance(item, (discord.ui.Button, discord.ui.Select))
    ]
    refused = [output for output in scenario.outputs if output["kind"] == "refused"]
    assert refused, "the screen after the lookup failed to draw"
    assert controls and not [item for item in controls if item.disabled], (
        "the card the lookup held stays disabled after its screen failed"
    )
    assert scenario.outputs[-1]["kind"] == "followup_edit"
    assert scenario.current_message is card


async def test_a_layout_payload_carries_only_layout_components(scenario_of):
    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    for item in locators.walk_items(scenario.current_message.view):
        assert isinstance(item, LAYOUT_ITEMS), type(item).__name__


def _pictures_drawn(drawn):
    """The `attachment://` names a drawn message's pictures read."""
    found = re.findall(r"attachment://([\w.-]+)", str(drawn.components))
    return found, all(name in drawn.files for name in found)


async def _same_step_by_select(scenario, deps):
    await scenario.configure()
    await scenario.select_option("allow_all")


async def _same_step_by_lookup(scenario, deps):
    from tests.behavioral.flows import stream_elements

    stream_elements.known_streamers(deps)
    await scenario.configure()
    await scenario.click("customize:streamer")
    await scenario.submit_modal({scenario.pending_modal_fields()[0]: "shroud"})


@pytest.mark.parametrize(
    ("form", "redraw"),
    [
        ("block_links", _same_step_by_select),
        ("stream_elements_commands", _same_step_by_lookup),
    ],
    ids=["select", "lookup"],
)
async def test_a_redraw_of_the_same_step_uploads_nothing_and_keeps_its_strip(
    scenario_of, deps, form, redraw
):
    """The strip of a step is uploaded once, by the edit that first shows the step;
    an edit that draws the same step again (a select, the controls a lookup disables
    and gives back, the step drawn with what was typed) passes no `attachments`, so
    Discord keeps the files the message carries and every `attachment://` picture
    still finds its file."""
    scenario = await scenario_of().start_command(form)
    opened = len(scenario.requests)

    await redraw(scenario, deps)

    configured, *again = scenario.requests[opened:]
    assert configured.uploads and configured.uploads[0].startswith("step-2-of-")
    assert again and [request.uploads for request in again] == [()] * len(again)
    pictures, carried = _pictures_drawn(scenario.drawn[-1])
    assert pictures == [configured.uploads[0]] and carried


async def test_the_first_screen_is_the_message_discord_answered_with(scenario_of):
    """A command's first screen is read from the answer Discord sends back to its
    send, never asked for again with a second request."""
    scenario = await scenario_of().start_command("block_links")

    assert [request.api for request in scenario.requests] == ["response.send_message"]
    await scenario.configure()
    assert len(scenario.live_messages) == 1


async def test_a_panel_puts_its_buttons_below_the_card(scenario_of, deps):
    seed_block_links(deps)
    scenario = await scenario_of().start_command("block_links")
    view = scenario.current_message.view

    card, *rows = view.children
    assert isinstance(card, discord.ui.Container)
    assert rows and all(isinstance(row, discord.ui.ActionRow) for row in rows)
    inside = list(locators.walk_items(card))
    in_card = [
        locators.codec_target(button)
        for item in inside
        if isinstance(item, discord.ui.ActionRow)
        for button in item.children
    ]
    assert in_card == ["remove:custom_links"], "only the list's Remove sits in the card"
    below = [locators.codec_target(button) for row in rows for button in row.children]
    assert "lifecycle:pause" in below and "aside:help" in below
    assert inside[-1].content.startswith("-# "), "the footer still closes the card"
    kinds = [type(item) for item in card.children]
    assert (discord.ui.Separator, discord.ui.Separator) not in zip(kinds, kinds[1:])


async def test_a_card_keeps_section_buttons_inside_and_its_own_below(scenario_of):
    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    message, back = _button(scenario, "back")

    card, *rows = message.view.children
    assert isinstance(card, discord.ui.Container)
    assert any(isinstance(item, discord.ui.ActionRow) for item in card.children)
    assert any(back in row.children for row in rows)


def test_a_file_input_modal_wraps_the_upload_in_a_label():
    screen = Screen(
        modal_title="Upload", flavour="modal", components=(FileInput("s", "Image"),)
    )
    modal = modal_of(
        screen, lambda action, arg=None: f"k:s:1:{action}", None, "modal", "s"
    )
    (label,) = modal.children
    assert isinstance(label, discord.ui.Label)
    assert isinstance(label.component, discord.ui.FileUpload)


async def test_an_upload_is_checked_with_the_params_its_declaration_gives(
    scenario_of, monkeypatch
):
    """The adapter ran an upload's validator by its name alone, so a validator with
    params saw none there while the engine saw them: a file the adapter misjudged was
    re-uploaded, or dropped with no message (review of PR8)."""
    from app.forms.discord import views
    from app.forms.form.form_yaml import FileUploadSection
    from app.forms.form.responses.validations import VALIDATORS, Validator

    seen, uploads, reported = [], [], []

    def at_most(_value, context):
        seen.append(dict(context.params))
        limit = int(context.params.get("bytes", 10**9))
        return "image_not_accepted" if context.upload.size > limit else None

    async def upload(attachment):
        uploads.append(attachment)
        return "https://cdn.test/kept.png"

    monkeypatch.setitem(
        VALIDATORS, "at_most", Validator("at_most", ("upload",), at_most, ("bytes",))
    )
    monkeypatch.setattr(views, "upload_attachment", upload)
    named = {"en-us": "Image", "pt-br": "Imagem"}
    section = FileUploadSection.model_validate(
        {
            "type": "file_upload",
            "key": "image",
            "emoji": "🖼️",
            "label": named,
            "keys": {"image": "image"},
            "modal": {"title": named},
            "validation": {"name": "at_most", "params": {"bytes": "100"}},
        }
    )
    screen = Screen(
        modal_title="Upload",
        flavour="modal",
        components=(FileInput("card", "Image", check=section.checked_by()),),
    )

    async def handle(_interaction, _custom_id, payload):
        reported.append(payload)

    modal = modal_of(
        screen, lambda action, arg=None: f"k:s:1:{action}", Dispatcher(handle), "m", "s"
    )
    scenario = scenario_of()
    await scenario.interaction().response.send_modal(modal)

    await scenario.submit_file_upload(size=500, width=10, height=10)

    assert seen == [{"bytes": "100"}]
    assert [payload["url"] for payload in reported] == [None]
    assert uploads == [], "a refused file stays put"


async def test_a_text_modal_with_an_image_reports_both_and_the_image_is_optional(
    scenario_of, monkeypatch
):
    """A modal of text inputs that also takes an image draws the image last, not
    required, and reports the typed inputs with the url of the file, if any, the file
    sent again only once the report is resolved."""
    from app.forms.discord import views

    reported = []

    async def upload(_attachment):
        return "https://cdn.test/kept.png"

    async def handle(_interaction, _custom_id, payload):
        pending = isinstance(payload, PendingUpload)
        reported.append(await payload.resolved() if pending else payload)

    monkeypatch.setattr(views, "upload_attachment", upload)
    screen = Screen(
        modal_title="Content",
        flavour="modal",
        components=(
            TextInputs("s", (Input("Title"), Input("Text"))),
            FileInput("s", "Image", required=False),
        ),
    )

    def opened():
        return modal_of(
            screen,
            lambda action, arg=None: f"k:s:1:{action}",
            Dispatcher(handle),
            "m",
            "s",
        )

    modal = opened()
    *_inputs, label = modal.children
    assert isinstance(label.component, discord.ui.FileUpload)
    assert label.component.required is False
    scenario = scenario_of()
    await scenario.interaction().response.send_modal(modal)
    await scenario.submit_modal({"Title": "Hi", "Text": "There"})
    await scenario.interaction().response.send_modal(opened())
    await scenario.submit_modal({"Title": "Hi", "Text": "There", "Image": "a.png"})

    assert [payload["inputs"] for payload in reported] == [["Hi", "There"]] * 2
    assert [payload["url"] for payload in reported] == [
        None,
        "https://cdn.test/kept.png",
    ]


async def test_a_modal_select_is_drawn_under_its_inputs_and_reports_its_choice(
    scenario_of,
):
    """A modal that holds a select of declared options draws it in a Label under the
    text inputs, required and on the saved option, and reports the typed inputs with
    the option chosen, by its key."""
    reported = []

    async def handle(_interaction, _custom_id, payload):
        reported.append(payload)

    options = (
        ChoiceOption("Days", "days"),
        ChoiceOption("Months", "months", selected=True),
    )
    screen = Screen(
        modal_title="Time",
        flavour="modal",
        components=(
            TextInputs("s", (Input("How long", key="amount"),)),
            SelectInput("s", "Unit", "unit", options, "Choose the unit"),
        ),
    )
    modal = modal_of(
        screen, lambda action, arg=None: f"k:s:1:{action}", Dispatcher(handle), "m", "s"
    )
    _amount, label = modal.children
    select = label.component
    assert (label.text, select.required, select.placeholder) == (
        "Unit",
        True,
        "Choose the unit",
    )
    assert [option.default for option in select.options] == [False, True]

    scenario = scenario_of()
    await scenario.interaction().response.send_modal(modal)
    await scenario.submit_modal({"How long": "5", "Unit": "Days"})

    assert reported == [{"inputs": ["5"], "chosen": {"unit": "days"}}]


def test_a_text_modal_carries_only_text_inputs():
    screen = Screen(
        modal_title="Words",
        flavour="modal",
        components=(TextInputs("s", (Input("One"), Input("Two", multiline=True))),),
    )
    modal = modal_of(
        screen, lambda action, arg=None: f"k:s:1:{action}", None, "modal", "s"
    )
    assert all(isinstance(child, discord.ui.TextInput) for child in modal.children)
    assert [child.style for child in modal.children] == [
        discord.TextStyle.short,
        discord.TextStyle.long,
    ]


async def _save_block_links_with_a_failing_commit(scenario_of, monkeypatch):
    from app.commands.block_links import service as block_links

    async def boom(self, kind, payload, context):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(type(block_links.FEATURE), "commit", boom)
    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("done")
    await scenario.confirm()
    return scenario


async def test_a_clean_click_posts_no_message_of_its_own(scenario_of, closed_traces):
    scenario = await scenario_of().start_command("default_roles")
    await scenario.confirm()

    assert closed_traces, "every click still closes a trace"
    assert not [trace for trace in closed_traces if trace.is_noteworthy], (
        "a click must not post to the log channel; the session message tells the story"
    )
    assert any(
        "form default_roles" in line["message"]
        for trace in closed_traces
        for line in trace.lines
    ), "the engine lines still reach the stored log"


async def test_a_failed_commit_posts_no_raw_timeline_and_marks_the_story_failed(
    scenario_of, closed_traces, journeys, monkeypatch
):
    await _save_block_links_with_a_failing_commit(scenario_of, monkeypatch)

    assert not [trace for trace in closed_traces if trace.is_noteworthy], (
        "a failed save is told by the session message and the error channel, "
        "never by a third message of engine lines"
    )
    assert [story.result for story in journeys.values()] == ["failure"]


async def test_a_raising_commit_puts_a_failure_line_on_the_story_not_the_message(
    scenario_of, journeys, monkeypatch
):
    await _save_block_links_with_a_failing_commit(scenario_of, monkeypatch)

    lines = [line["message"] for line in list(journeys.values())[0].lines]
    assert "Failed to save: RuntimeError" in lines
    assert not any("secret detail" in line for line in lines), (
        "an exception message is free text and never reaches an event"
    )
    assert "Intro" in lines, "the steps it went through stay on the story"


async def test_the_session_story_says_whether_the_person_is_an_admin(deps, journeys):
    guild = create_guild()
    user = create_member(guild, id=555, name="Tester")
    user.guild_permissions = SimpleNamespace(administrator=True)
    scenario = FormScenario(
        guild=guild, user=user, locale="pt-br", mongo=deps.mongo_client
    )

    await scenario.start_command("default_roles")
    await scenario.expire()

    assert [story.is_admin for story in journeys.values()] == [True]


async def test_an_expiry_after_the_interaction_token_died_leaves_discord_alone(
    scenario_of, journeys
):
    """Found running the local bot: every sweep expiry failed with
    `401 Invalid Webhook Token`. Discord honours an interaction token for fifteen
    minutes and a session expires later than that, so the edit could never land;
    the next click on the message closes it instead."""
    scenario = await scenario_of().start_command("default_roles")
    before = len(_bot_events(scenario))

    with scenario.later(16 * 60):
        await scenario.sweep()

    assert len(_bot_events(scenario)) == before, (
        "no edit is attempted with a dead token"
    )
    assert [story.result for story in journeys.values()] == ["abandoned"]


async def test_an_expiry_inside_the_token_window_edits_through_the_latest_click(
    scenario_of,
):
    scenario = await scenario_of().start_command("default_roles")
    await scenario.confirm()

    await scenario.sweep()

    assert scenario.outputs[-1]["kind"] == "followup_edit", (
        "the newest click's webhook is the one Discord still honours"
    )


async def test_a_parent_waiting_on_a_live_child_is_not_expired(scenario_of):
    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    await scenario.click("done")
    await scenario.click("customize:exceptions")
    parent = scenario.session.id
    await scenario.click("customize:own_links")
    await scenario.click("customize:link")
    field = scenario.pending_modal_fields()[0]
    with scenario.later(600):
        await scenario.submit_modal({field: "not a link at all"})

    await scenario.expiry_loop_pass()

    scenario.expect_status("awaiting", parent)


async def test_a_click_that_opens_the_gallery_is_answered_before_the_previews_wait(
    scenario_of, deps, monkeypatch
):
    drawn = welcome_flow.slow_previews(monkeypatch)
    monkeypatch.setattr(ViewConstants, "PREVIEW_WAIT_SECONDS", 0.05)
    seed_document(deps, "welcome_messages", WELCOME_ENABLED)
    scenario = await asyncio.wait_for(
        scenario_of().start_command("welcome_messages"), timeout=2
    )
    before = len(scenario.outputs)

    click = asyncio.create_task(scenario.click("section:welcome_config/design"))
    for _ in range(50):
        if click.done() or _first_answer(scenario.outputs[before:]):
            break
        await asyncio.sleep(0.01)
    answered_while_drawing = (
        _first_answer(scenario.outputs[before:]) and not drawn.is_set()
    )
    drawn.set()
    await click

    assert answered_while_drawing, (
        "Discord gives a click three seconds; waiting for the previews before "
        "answering lost the interaction (10062) on the local bot"
    )
    galleries = [
        item
        for item in locators.walk_items(scenario.current_message.view)
        if isinstance(item, discord.ui.MediaGallery)
    ]
    assert len(galleries) == 3


@pytest.mark.parametrize("saved", [False, True], ids=["setup", "panel"])
async def test_the_first_screen_goes_out_before_the_previews_start_drawing(
    scenario_of, deps, monkeypatch, saved
):
    """Opening a command with design previews sends its first screen before any
    banner is drawn or uploaded, so the open never shares the uplink with them, even
    while that screen is still on its way to Discord; the previews are drawn right
    after, for the screens that show them."""
    from app.commands.welcome import service as welcome

    started_after = []
    scenario = scenario_of()
    scenario.latency = 0.02

    async def previews(
        member, designs, title="WELCOME", background=None, *, locale="pt-br"
    ):
        started_after.append(len(scenario.drawn))
        return {design: f"https://cdn.example.com/{design}.png" for design in designs}

    monkeypatch.setattr(welcome, "generate_design_previews", previews)
    if saved:
        seed_document(deps, "welcome_messages", WELCOME_ENABLED)

    await scenario.start_command("welcome_messages")
    await scenario.finish()

    assert started_after == [1]


async def test_a_card_never_waits_longer_than_the_preview_budget(
    scenario_of, monkeypatch
):
    """The card carries the banner of the chosen design, so it waits for the
    drawing, but only within a budget: previews that never arrive cost no
    screen, and the screens that show no design never wait at all."""
    welcome_flow.slow_previews(monkeypatch)
    monkeypatch.setattr(ViewConstants, "PREVIEW_WAIT_SECONDS", 0.05)
    scenario = await scenario_of().start_command("welcome_messages")

    await asyncio.wait_for(scenario.confirm(), timeout=1)
    await asyncio.wait_for(
        scenario.select_option("general", target="welcome_messages_channel"),
        timeout=1,
    )

    scenario.expect_step("welcome_config")


async def test_deleting_from_a_card_panel_replaces_it_with_the_final_message(
    scenario_of, deps
):
    """Broke as: followup.send(view=None) raised TypeError once a lifecycle change
    saved and its final embed replaced the panel's card. The final message is a
    card now, with no control on it, drawn over the panel's own message (step 52
    round 4: a card over a card is one edit, not a send and a delete)."""
    seed_document(deps, "welcome_messages", WELCOME_ENABLED)
    scenario = await scenario_of().start_command("welcome_messages")
    panel = scenario.current_message
    assert panel.flags.components_v2

    await scenario.click("disable")
    await scenario.click("delete_all")

    final = panel
    title = ml("commands.responses.disabled.title", locale="pt-br")
    assert not panel.deleted
    assert final.flags.components_v2 and not final.embeds
    assert card_texts(final.view)[0].startswith(f"### {title}")
    assert _controls(final) == []


async def test_a_finalize_that_fails_inside_a_commit_is_reported_once(
    scenario_of, deps, caplog
):
    """Broke as: one failed finalize logged Finalize failed, a false Commit failed and
    discord.py's Ignoring exception, three error messages for one failure."""
    seed_document(deps, "welcome_messages", WELCOME_ENABLED)
    scenario = await scenario_of().start_command("welcome_messages")
    await scenario.click("disable")
    scenario.discord_refuses(
        "response.edit_message", RuntimeError("drawing failed"), times=1
    )

    raised = False
    with caplog.at_level(logging.ERROR):
        try:
            await scenario.click("delete_all")
        except RuntimeError:
            raised = True

    failures = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.ERROR and " failed" in record.getMessage()
    ]
    assert not raised, "a logged effect failure must not reach discord.py"
    assert len(failures) == 1, failures
    assert "effect Finalize failed" in failures[0]


async def test_a_command_that_answers_in_time_never_says_it_is_thinking(
    scenario_of, deps
):
    """Lucas: a deferral on every command makes everyone read "thinking" for
    work that took no time. Nothing is deferred while the answer is on time."""
    seed_document(deps, "welcome_messages", WELCOME_ENABLED)

    scenario = await scenario_of().start_command("welcome_messages")

    kinds = [event["kind"] for event in scenario.outputs]
    assert "defer" not in kinds, kinds
    assert scenario.current_message is not None


async def test_a_command_that_runs_late_is_answered_before_the_clock_runs_out(
    scenario_of, deps, monkeypatch
):
    """Broke as: on a slow link the command answered nothing and the log filled
    with "Unknown interaction" (10062). Discord gives three seconds, and the
    panel was only sent after reading the document, so every slow read lost the
    whole interaction."""
    from app.forms.features.feature import GenericCogFeature

    seed_document(deps, "welcome_messages", WELCOME_ENABLED)
    monkeypatch.setattr(ViewConstants, "DEFER_AFTER_SECONDS", 0.01)
    reading = GenericCogFeature.open

    async def slow(self, context):
        await asyncio.sleep(0.05)
        return await reading(self, context)

    monkeypatch.setattr(GenericCogFeature, "open", slow)

    scenario = await scenario_of().start_command("welcome_messages")

    kinds = [event["kind"] for event in scenario.outputs]
    answering = ("send_message", "followup_send")
    sent = [index for index, kind in enumerate(kinds) if kind in answering]
    assert "defer" in kinds, kinds
    assert kinds.index("defer") < min(sent), kinds
    assert scenario.current_message is not None, "the panel still arrives"


def _interactions(outcome, code=""):
    from prometheus_client import REGISTRY

    labels = {"outcome": outcome, "code": code}
    return REGISTRY.get_sample_value("keiko_interactions_total", labels) or 0.0


async def test_each_first_answer_is_timed_once(scenario_of):
    """The slash command and the click are each timed once, when their first answer
    came back from Discord."""
    from prometheus_client import REGISTRY

    def timed():
        name = "keiko_interaction_first_answer_age_seconds_count"
        return REGISTRY.get_sample_value(name, {"kind": "other"}) or 0.0

    before = timed()
    scenario = await scenario_of().start_command("block_links")
    await scenario.configure()

    assert timed() == before + 2


async def test_a_command_answered_in_time_is_counted_in_time(scenario_of):
    before = _interactions("in_time")

    await scenario_of().start_command("default_roles")

    assert _interactions("in_time") == before + 1


async def test_a_command_the_clock_had_to_defer_is_counted_deferred(
    scenario_of, monkeypatch
):
    from app.forms.features.feature import GenericCogFeature

    monkeypatch.setattr(ViewConstants, "DEFER_AFTER_SECONDS", 0.01)
    reading = GenericCogFeature.open

    async def slow(self, context):
        await asyncio.sleep(0.05)
        return await reading(self, context)

    monkeypatch.setattr(GenericCogFeature, "open", slow)
    deferred, in_time = _interactions("deferred"), _interactions("in_time")

    await scenario_of().start_command("default_roles")

    assert _interactions("deferred") == deferred + 1
    assert _interactions("in_time") == in_time, "one interaction, one outcome"


async def test_a_click_discord_refuses_is_counted_failed_with_its_code(scenario_of):
    scenario = await scenario_of().start_command("default_roles")
    message = scenario.current_message
    button = scenario.component("continue")
    unknown = discord.NotFound(
        SimpleNamespace(status=404, reason="Not Found"),
        {"code": 10062, "message": "Unknown interaction"},
    )
    scenario.discord_refuses("response.edit_message", unknown)
    scenario.discord_refuses("response.defer", unknown)
    failed, in_time = _interactions("failed", "10062"), _interactions("in_time")

    await scenario.click(button, on_message=message)

    assert _interactions("failed", "10062") == failed + 1
    assert _interactions("in_time") == in_time, "one interaction, one outcome"


async def test_a_click_that_raises_is_counted_failed_and_still_raises(
    scenario_of, deps, monkeypatch
):
    from app.forms.features import subscriptions

    async def broken(self, *args):
        raise RuntimeError("the Twitch lookup is gone")

    monkeypatch.setattr(subscriptions.SubscriptionFeature, "prefetch", broken)
    scenario = await scenario_of().start_command("notifications_twitch")
    await scenario.confirm()
    await scenario.select_option("general", target="channel")
    await scenario.click("customize:streamer")
    field = scenario.pending_modal_fields()[0]
    failed, in_time = _interactions("failed"), _interactions("in_time")

    with pytest.raises(RuntimeError):
        await scenario.submit_modal({field: "gaules"})

    assert _interactions("failed") == failed + 1
    assert _interactions("in_time") == in_time, "one interaction, one outcome"


async def test_a_feature_a_button_opens_that_raises_is_counted_failed(
    scenario_of, monkeypatch
):
    """The /setup and greeting buttons open a feature with no command error handler."""
    from app.forms import run_feature_command
    from app.forms.features.feature import GenericCogFeature

    async def broken(self, context):
        raise RuntimeError("the saved document cannot be read")

    monkeypatch.setattr(GenericCogFeature, "open", broken)
    scenario = scenario_of()
    failed = _interactions("failed")

    with pytest.raises(RuntimeError):
        await run_feature_command(
            scenario.interaction(), "default_roles", "setup_dashboard"
        )

    assert _interactions("failed") == failed + 1


async def test_an_aside_that_asks_first_spends_its_cooldown_only_when_confirmed(
    scenario_of, deps, monkeypatch
):
    """Broke as: Sync wrote roles to every member on one click, without a word.

    The question also says how many members and bots are about to get a role,
    counting only the ones who do not have it yet (Lucas, 2026-09-16)."""
    from unittest.mock import AsyncMock

    from app.commands.roles import service as default_roles_feature
    from tests.behavioral.flows.roles import ENABLED as ROLES_ENABLED
    from tests.mocks.discord import create_member

    sync = AsyncMock()
    monkeypatch.setattr(default_roles_feature, "set_on_default_roles_sync", sync)
    seed_document(deps, "default_roles", ROLES_ENABLED)
    guild = create_guild(roles=["Admin", "Moderator", "Member"])
    create_member(guild, id=12, name="Bea", roles=["Member"])
    create_member(guild, id=13, name="Robo", bot=True)
    scenario = await scenario_of(guild=guild).start_command("default_roles")
    panel = scenario.current_message
    sync_label = ml("default_roles.ui.buttons.sync.label", "pt-br")
    question = "default_roles.ui.responses.sync_confirm"

    await scenario.click(sync_label, on_message=panel)
    ask = scenario.current_message
    assert ask is not panel
    title, described, *_rest = card_texts(ask.view)
    assert title == f"## {ml(f'{question}.title', 'pt-br')}"
    assert described.startswith(
        fill(
            ml(f"{question}.description", "pt-br"),
            members_count="1",
            members="<@&202>",
            bots_count="1",
            bots="<@&201>",
        )
    ), described
    await scenario.cancel()
    assert sync.await_count == 0

    await scenario.click(sync_label, on_message=panel)
    assert scenario.current_message is not ask, "a cancelled question spent nothing"
    await scenario.confirm()
    assert sync.await_count == 1

    await scenario.click(sync_label, on_message=panel)
    cooling = ml("commands.responses.cooldown.title", "pt-br")
    assert scenario.outputs[-1]["embed"]["title"] == cooling
    assert sync.await_count == 1, "a confirmed sync spent its cooldown"


@pytest.mark.parametrize("card", [True, False], ids=["card", "embed"])
async def test_an_aside_asks_on_a_card_only_when_its_copy_says_so(
    scenario_of, deps, monkeypatch, card
):
    """The owner's mark (PR10 round 6): a question whose copy asks for a card, the
    Sincronizar of auto roles, is a Components V2 card under its title with its yes
    and its no in a row below it, Sim in blue and Não in grey as its `answers` name
    them (step 52 round 5, v37), and the no takes the card away (step 52 round 4,
    B6); a question whose copy does not stays an embed with Confirm and Cancel under
    it, and Cancel leaves its words without them. Both wait the short timeout for
    an answer."""
    from unittest.mock import AsyncMock

    from app.commands.roles import service as default_roles_feature
    from tests.behavioral.flows.roles import ENABLED as ROLES_ENABLED

    question = "default_roles.ui.responses." + ("sync_confirm" if card else "synced")
    feature = default_roles_feature.FEATURE
    asides = feature.asides()
    asked = replace(asides["sync"], confirm=question)
    monkeypatch.setattr(
        type(feature), "asides", lambda _self: {**asides, "sync": asked}
    )
    monkeypatch.setattr(default_roles_feature, "set_on_default_roles_sync", AsyncMock())
    seed_document(deps, "default_roles", ROLES_ENABLED)
    scenario = await scenario_of().start_command("default_roles")

    await scenario.click(ml("default_roles.ui.buttons.sync.label", "pt-br"))

    ask = scenario.current_message
    title = ml(f"{question}.title", "pt-br")
    labels = [ml("buttons.confirm.label", "pt-br"), ml("buttons.cancel.label", "pt-br")]
    assert ask.view.timeout == ViewConstants.SHORT_TIMEOUT_SECONDS
    if card:
        frame, row = ask.view.children
        assert isinstance(frame, discord.ui.Container) and not ask.embeds
        assert card_texts(ask.view)[0] == f"## {title}"
        answers = [ml(f"{question}.answers.{key}", "pt-br") for key in ("now", "later")]
        assert [(button.label, button.style) for button in row.children] == [
            (answers[0], discord.ButtonStyle.primary),
            (answers[1], discord.ButtonStyle.secondary),
        ]
    else:
        assert ask.embeds[0].title == title
        assert button_labels(ask) == labels

    await scenario.cancel()

    if card:
        assert ask.deleted, "a card question is taken away"
        return

    assert ask.embeds[0].title == title
    assert button_labels(ask) == [], "the question keeps its words, not its buttons"


async def test_a_modal_that_needs_a_lookup_is_answered_before_the_lookup_runs(
    scenario_of, deps, monkeypatch
):
    """Discord gives a modal three seconds; a slow Twitch lookup ran before any
    answer."""
    from app.forms.features import subscriptions

    released = asyncio.Event()
    original = subscriptions.SubscriptionFeature.prefetch

    async def slow(self, *args):
        await released.wait()
        return await original(self, *args)

    monkeypatch.setattr(subscriptions.SubscriptionFeature, "prefetch", slow)
    deps.twitch.add_user("gaules", user_id="111")
    scenario = await scenario_of().start_command("notifications_twitch")
    await scenario.confirm()
    await scenario.select_option("general", target="channel")
    await scenario.click("customize:streamer")
    before = len(scenario.outputs)
    field = scenario.pending_modal_fields()[0]
    submit = asyncio.ensure_future(scenario.submit_modal({field: "gaules"}))

    for _ in range(50):
        if submit.done() or _first_answer(scenario.outputs[before:]):
            break
        await asyncio.sleep(0.01)
    answered_while_looking_up = (
        _first_answer(scenario.outputs[before:]) and not released.is_set()
    )
    released.set()
    await submit

    assert answered_while_looking_up


async def test_a_typed_name_is_looked_up_while_its_first_answer_is_on_the_way(
    scenario_of, deps, monkeypatch
):
    """The lookup of a name a modal submitted starts at once, beside the first
    answer that holds the card, instead of after it came back from Discord."""
    from app.forms.features import subscriptions

    started = asyncio.Event()
    original = subscriptions.SubscriptionFeature.prefetch

    async def watched(self, *args):
        started.set()
        return await original(self, *args)

    monkeypatch.setattr(subscriptions.SubscriptionFeature, "prefetch", watched)
    deps.twitch.add_user("gaules", user_id="111")
    scenario = await scenario_of().start_command("notifications_twitch")
    await scenario.confirm()
    await scenario.select_option("general", target="channel")
    await scenario.click("customize:streamer")
    field = scenario.pending_modal_fields()[0]
    scenario.latency = 0.3
    submit = asyncio.ensure_future(scenario.submit_modal({field: "gaules"}))

    looked_up_meanwhile = await asyncio.wait_for(started.wait(), 0.2)
    await submit

    assert looked_up_meanwhile
    scenario.expect_step("notification")


async def test_the_saved_accounts_a_panel_pictures_are_looked_up_together(
    scenario_of, deps, monkeypatch
):
    """A panel that pictures several saved streamers asks for all of them at once,
    so it waits for the slowest lookup instead of their sum."""
    from app.forms.features import subscriptions
    from tests.behavioral.flows import twitch

    original = subscriptions.SubscriptionFeature.prefetch
    running, most = [0], [0]

    async def counted(self, *args):
        running[0] += 1
        most[0] = max(most[0], running[0])
        await asyncio.sleep(0.01)
        try:
            return await original(self, *args)
        finally:
            running[0] -= 1

    monkeypatch.setattr(subscriptions.SubscriptionFeature, "prefetch", counted)
    twitch.seed(deps)
    scenario = scenario_of()
    scenario.restart()

    await scenario.start_command(twitch.FORM)

    assert most[0] == len(twitch.ENABLED["notifications"]["values"])


def test_the_accounts_a_lookup_found_stay_bounded_and_go_once_expired():
    """The accounts a lookup found are kept for the screens drawn again, per server
    and form, never more than `DBConfigs.ACCOUNT_LOOKUP_SIZE` at once, the least
    recently read going first, and the sweep forgets those past their time."""
    from app.constants import DBConfigs
    from app.forms.discord.callbacks import KeptAccounts

    kept = KeptAccounts()
    here, elsewhere = ("1", "notifications_twitch"), ("2", "notifications_twitch")
    size = DBConfigs.ACCOUNT_LOOKUP_SIZE
    kept.keep(here, "twitch", "first", {"id": "0"})
    for number in range(1, size):
        kept.keep(elsewhere, "twitch", f"user{number}", {"id": number})
    assert kept.get(here, "twitch", "FIRST") == {"id": "0"}

    kept.keep(here, "twitch", "newest", {"id": "new"})

    assert len(kept) == size
    assert kept.get(elsewhere, "twitch", "user1") is None
    assert kept.kept_for(here) == {
        "first": {"twitch": {"id": "0"}},
        "newest": {"twitch": {"id": "new"}},
    }
    kept.drop_expired(now=time.monotonic() + DBConfigs.ACCOUNT_LOOKUP_SECONDS + 1)
    assert len(kept) == 0
    assert kept.kept_for(here) == {}


def test_a_panel_part_has_its_own_edit_beside_its_lines():
    from app.forms.discord.views import layout_of
    from app.forms.form.components import Panel, PanelGroup, PanelPart

    group = PanelGroup(
        "card",
        "",
        (),
        parts=(
            PanelPart("card/channel", ("📺 **Canal:** <#1>",)),
            PanelPart("card/messages", ("💬 **Mensagens:** A",)),
        ),
    )
    panel = Panel(title="T", intro="i", groups=(group,), edit_label="Editar")
    view = layout_of(
        Screen(components=(panel,), flavour="components_v2"),
        lambda action, arg=None: f"k:s:1:{action}:{arg}",
        None,
    )

    sections = [
        item
        for item in locators.walk_items(view)
        if isinstance(item, discord.ui.Section)
        and isinstance(item.accessory, discord.ui.Button)
    ]
    assert [section.accessory.custom_id for section in sections] == [
        "k:s:1:edit:card/channel",
        "k:s:1:edit:card/messages",
    ]


def _accent_and_picture(screen):
    from app.forms.discord.views import layout_of

    view = layout_of(screen, lambda action, arg=None: f"k:s:1:{action}", None)
    container = view.children[0]
    head = container.children[0]
    shown = head.accessory.media.url if isinstance(head, discord.ui.Section) else ""
    return container.accent_colour.value, shown


def test_a_screen_wears_the_accent_and_the_picture_of_its_component():
    """The adapter reads the accent of the component a screen names, and its picture
    beside a title no frame holds, so app/design/components decides both; a colour
    or a picture the screen gives itself still wins."""
    from app.core.design import colour, component, picture

    spec = component("dialog_delete")
    asked = Screen(
        title="T", description="d", flavour="components_v2", component="dialog_delete"
    )

    assert _accent_and_picture(asked) == (
        int(colour(spec.keiko.tokens.color), 16),
        picture(spec.keiko.tokens.image),
    )
    own = replace(asked, color=colour("warning"), thumbnail=picture("nerd"))
    assert _accent_and_picture(own) == (int(colour("warning"), 16), picture("nerd"))


def test_a_card_drawn_outside_the_engine_names_its_component_and_wears_its_looks():
    """A card a copy primitive draws names the component of app/design it is drawn
    as, on the screen its message keeps, so the stories and the contracts see it,
    and takes that component's accent and picture; a warning stays yellow."""
    from app.core.design import colour, component_accent, component_picture
    from app.ui.embed import (
        CardMessage,
        message_card,
        response_card,
        response_error_card,
    )

    def drawn(named):
        message = CardMessage(named)
        container = message.children[0]
        head = container.children[0]
        shown = head.accessory.media.url if isinstance(head, discord.ui.Section) else ""
        return message.screen.component, container.accent_colour.value, shown

    refusal = "default_roles.ui.responses.syncing"
    cards = {
        "question": response_card(
            "default_roles.ui.responses.syncing", "pt-br", image=True
        ),
        "refusal": response_card(refusal, "pt-br", image=True, component="refusal"),
        "error_card": response_error_card("generic", "pt-br"),
        "activation": message_card("activation", "T", "d"),
    }
    for name, named in cards.items():
        accent = int(component_accent(name) or colour("brand"), 16)
        assert drawn(named) == (name, accent, component_picture(name)), name
    warned = drawn(response_error_card("generic", "pt-br", warning=True))
    assert warned[:2] == ("error_card", int(colour("warning"), 16))


def test_a_section_description_joins_its_heading_and_adds_no_component():
    """P2 (beta.2): a section explains itself under its heading, in the same text,
    and its lines follow in that text too (round 4 C)."""
    from app.forms.discord.views import layout_of
    from app.forms.form.components import (
        Button,
        Card,
        CardHeader,
        SectionView,
    )

    def drawn(description):
        section = SectionView(
            0, "messages", "💬 **Mensagens**", ("> oi",), (Button("Editar", "x"),)
        )
        card = Card(
            "card", CardHeader("T", "d"), (replace(section, description=description),)
        )
        return layout_of(
            Screen(components=(card,), flavour="components_v2"),
            lambda action, arg=None: f"k:s:1:{action}:{arg}",
            None,
        )

    described, plain = drawn("Você pode usar `{user}`"), drawn("")

    texts = [
        item.content
        for item in locators.walk_items(described)
        if isinstance(item, discord.ui.TextDisplay)
    ]
    assert "💬 **Mensagens**\nVocê pode usar `{user}`\n> oi" in texts, texts
    assert len(list(locators.walk_items(described))) == len(
        list(locators.walk_items(plain))
    )


def test_options_with_descriptions_are_blocks_with_their_own_button():
    """bl-5 (beta.2): a picker whose options explain themselves draws each one as
    its name and explanation with the Choose button beside it; plain options
    stay a grid of buttons."""
    from app.forms.discord.views import layout_of
    from app.forms.form.components import Choice, ChoiceOption

    def drawn(choice):
        return layout_of(
            Screen(title="Como?", components=(choice,), flavour="components_v2"),
            lambda action, arg=None: f"k:s:1:{action}:{arg}",
            None,
        )

    options = (
        ChoiceOption("🔗 Alguns", "0", "success", False, "Só os que você escolher."),
        ChoiceOption("🚫 Todos", "1", "danger", True, "Todos os links."),
    )
    blocks = drawn(Choice("card", options, button_label="Escolher"))
    grid = drawn(Choice("card", options))

    container = blocks.children[0]
    sections = [
        item for item in container.children if isinstance(item, discord.ui.Section)
    ]
    assert isinstance(container.children[1], discord.ui.Separator)
    assert [section.children[0].content for section in sections] == [
        "🔗 **Alguns**\nSó os que você escolher.",
        "🚫 **Todos**\nTodos os links.",
    ]
    assert [section.accessory.custom_id for section in sections] == [
        "k:s:1:pick:0",
        "k:s:1:pick:1",
    ]
    assert [section.accessory.style for section in sections] == [
        discord.ButtonStyle.success,
        discord.ButtonStyle.primary,
    ]
    rows = [
        item
        for item in grid.children[0].children
        if isinstance(item, discord.ui.ActionRow)
    ]
    assert [button.label for row in rows for button in row.children] == [
        "🔗 Alguns",
        "🚫 Todos",
    ]


DONE_CLAUSE = "Tudo pronto também!"


def _asked_after_the_setup(monkeypatch, feature, ran):
    """`feature`'s setup save leaves three questions, each confirming an aside whose
    job records its name in `ran`: the first two say the same thing is done, the
    third one fails."""
    from app.forms.features.feature import AsideAction, FollowUp, JobDone

    question = "default_roles.ui.responses.give_now"
    values = {
        "members": "<@&202>",
        "bots": "",
        "members_count": "1",
        "bots_count": "0",
        "gives_bots": False,
    }
    asides = feature.asides()

    def aside(name):
        async def handler(_interaction, _responses):
            ran.append(name)

        async def job(_interaction, _responses):
            ran.append(name)
            if name == "third":
                raise RuntimeError("the job broke")
            return JobDone(clause=DONE_CLAUSE)

        return AsideAction(handler, confirm=question, job=job)

    names = ("first", "second", "third")
    monkeypatch.setattr(
        type(feature),
        "asides",
        lambda _self: {**asides, **{name: aside(name) for name in names}},
    )
    saved = type(feature).commit

    async def commit(self, kind, payload, context):
        result = await saved(self, kind, payload, context)
        asks = tuple(FollowUp(name, values) for name in names)
        return replace(result, asks=asks) if kind == "setup" else result

    monkeypatch.setattr(type(feature), "commit", commit)
    return question


async def test_the_questions_a_setup_leaves_are_asked_in_turn_on_its_own_message(
    scenario_of, deps, monkeypatch
):
    """Step 52 round 4, the standard after Confirmar for every command: the questions
    a setup's save leaves are asked one after the other over the setup's own
    message, each with its yes (blue) and its later (grey); after the last answer
    that same message reads the activation, and only then does each yes run its
    job, in the order asked, the activation's sentence ending with what the jobs
    did, said once however many said it (step 52 round 5, v33), and the line of a
    job that failed under it; nothing else is sent."""
    from app.forms.features import feature_for
    from tests.behavioral.flows import stream_elements

    ran = []
    question = _asked_after_the_setup(
        monkeypatch, feature_for("stream_elements_commands"), ran
    )
    deps.twitch.add_user("gaules", user_id="111")
    scenario = await scenario_of().start_command("stream_elements_commands")
    await scenario.confirm()
    await stream_elements.choose_streamer(scenario, "gaules")
    setup = scenario.current_message

    await scenario.confirm()
    now, later = (ml(f"{question}.answers.{key}", "pt-br") for key in ("now", "later"))
    *_card, row = setup.view.children
    assert [(item.label, item.style) for item in row.children] == [
        (now, discord.ButtonStyle.primary),
        (later, discord.ButtonStyle.secondary),
    ]
    assert scenario.current_message is setup
    await scenario.confirm()
    await scenario.confirm()
    assert scenario.current_message is setup and ran == [], "nothing runs yet"
    await scenario.confirm()

    enabled = ml("commands.responses.enabled.title", "pt-br")
    shown = card_texts(setup.view)
    assert shown[0] == f"### {enabled}"
    sentence = shown[1].split("\n")[0]
    assert sentence.endswith(f"! {DONE_CLAUSE} 🚀") and sentence.count(DONE_CLAUSE) == 1
    assert ml("texts.job_failed.text", "pt-br") in shown
    assert button_labels(setup)[-1] == ml("buttons.report_problem.label", "pt-br"), (
        "the failed job's line points to /reportar, so the card carries its button"
    )
    assert scenario.live_messages == [setup], "no panel and no other message"
    assert ran == ["first", "second", "third"]


async def test_a_setup_question_nobody_answers_ends_the_setup_with_no_yes(
    scenario_of, deps, monkeypatch
):
    """Step 52 round 4: a question after Confirmar that waits past its time counts as
    a later for it and the ones after it, and the setup's message still turns into
    the activation, with no line added."""
    from app.forms.features import feature_for
    from tests.behavioral.flows import stream_elements

    ran = []
    _asked_after_the_setup(monkeypatch, feature_for("stream_elements_commands"), ran)
    deps.twitch.add_user("gaules", user_id="111")
    scenario = await scenario_of().start_command("stream_elements_commands")
    await scenario.confirm()
    await stream_elements.choose_streamer(scenario, "gaules")
    setup = scenario.current_message
    await scenario.confirm()

    await setup.view.on_timeout()

    enabled = ml("commands.responses.enabled.title", "pt-br")
    assert card_texts(setup.view)[0] == f"### {enabled}"
    assert scenario.live_messages == [setup], "no panel follows it"
    assert ran == []


async def test_a_card_question_of_the_panel_answers_over_itself(
    scenario_of, deps, monkeypatch
):
    """Step 52 round 4, the standard for every panel question (the Ações): its yes
    draws what the action answers over the question's own message, and its Cancel
    takes the message away; nothing else is sent."""
    from app.commands.roles import service as default_roles_feature
    from app.ui.confirm_action import answer_with
    from app.ui.embed import response_card
    from tests.behavioral.flows.roles import ENABLED as ROLES_ENABLED

    done = "default_roles.ui.responses.syncing"

    async def sync(interaction):
        await answer_with(interaction, response_card(done, "pt-br"))

    monkeypatch.setattr(default_roles_feature, "set_on_default_roles_sync", sync)
    seed_document(deps, "default_roles", ROLES_ENABLED)
    scenario = await scenario_of().start_command("default_roles")
    panel = scenario.current_message
    label = ml("default_roles.ui.buttons.sync.label", "pt-br")

    await scenario.click(label, on_message=panel)
    question = scenario.current_message
    await scenario.confirm()

    assert scenario.live_messages == [panel, question]
    title = ml(f"{done}.title", "pt-br")
    assert card_texts(question.view)[0].startswith(f"### {title}")
    assert button_labels(question) == []


async def test_confirming_a_card_review_replaces_it_with_the_enabled_message(
    scenario_of, deps
):
    """Broke as: the enabled embed was edited onto the Components V2 review, which
    Discord refuses. Nothing follows it since step 52 round 4: its button opens the
    panel."""
    from tests.behavioral.flows import stream_elements

    deps.twitch.add_user("gaules", user_id="111")
    scenario = await scenario_of().start_command("stream_elements_commands")
    await scenario.confirm()
    await stream_elements.choose_streamer(scenario, "gaules")
    review = scenario.current_message
    assert review.flags.components_v2

    await scenario.confirm()

    title = ml("commands.responses.enabled.title", locale="pt-br")
    [activation] = [
        event
        for event in scenario.outputs
        if f"### {title}" in _card_lines(event.get("components") or [])
    ]
    assert activation["kind"] == "edit", "a card over a card is edited in place"
    assert activation["message"] == scenario.alias(review)
    assert activation.get("components_v2") and not activation.get("embed")
    assert scenario.live_messages == [review], "no panel follows it"


async def test_the_design_picker_opened_from_the_welcome_panel_shows_previews(
    scenario_of, deps, monkeypatch
):
    """Broke as: previews were drawn only for a setup, so the gallery an edit
    opened from the panel had no pictures."""
    welcome_flow.slow_previews(monkeypatch).set()
    seed_document(deps, "welcome_messages", WELCOME_ENABLED)
    scenario = await scenario_of().start_command("welcome_messages")

    await scenario.click("section:welcome_config/design")

    galleries = [
        item
        for item in locators.walk_items(scenario.current_message.view)
        if isinstance(item, discord.ui.MediaGallery)
    ]
    assert len(galleries) == 3


def test_a_card_section_with_controls_draws_them_inside_the_card():
    """bd-1: a section drawn with its select on the card keeps it inside the
    card's frame, in a row of its own, where its button would have been."""
    from app.forms.discord.views import layout_of
    from app.forms.form.components import (
        Card,
        CardHeader,
        ChoiceOption,
        OptionSelect,
        SectionView,
    )

    times = OptionSelect(
        "card",
        "Escolher horário",
        (ChoiceOption("08:00", "08:00", selected=True), ChoiceOption("10:00", "10:00")),
        slot="notification_time",
    )
    section = SectionView(2, "notification_time", "🕒 **Horário**", ("> 08:00",), ())
    card = Card("card", CardHeader("Card", ""), (replace(section, controls=(times,)),))
    screen = Screen(components=(card,), flavour="components_v2")

    view = layout_of(screen, lambda action, arg=None: f"k:s:1:{action}:{arg}", None)

    container = view.children[0]
    [row] = [
        item for item in container.children if isinstance(item, discord.ui.ActionRow)
    ]
    [select] = row.children
    assert isinstance(select, discord.ui.Select)
    assert select.custom_id == "k:s:1:draft:notification_time"
    assert [option.default for option in select.options] == [True, False]


def test_one_screen_never_gives_the_same_custom_id_twice():
    """The same action drawn again on one screen gets a copy of its id that decodes
    to the same session, revision and target, since Discord refuses a message that
    repeats a custom id; a new screen starts over."""
    from app.forms.discord.views import Ids

    ids = Ids("roles-0123456789abcdef", 9, "confirm")

    drawn = [ids("edit", "roles_config") for _ in range(3)]
    again = Ids("roles-0123456789abcdef", 9)("edit", "roles_config")

    assert len(set(drawn)) == 3
    assert {decode(one).target for one in drawn} == {"edit:roles_config"}
    assert {decode(one).revision for one in drawn} == {9}
    first = encode("roles-0123456789abcdef", 9, "edit", "roles_config")
    assert again == drawn[0] == first
    assert decode("k:roles-0123456789abcdef:9.x:edit") is None


def _two_headings_editing_one_part():
    """Block links with its exempt channels and roles under headings of their own,
    so both headings draw an Edit of the same part of its card."""
    import copy

    from app.forms.form.form_yaml import DiskSource, compile_form

    raw = copy.deepcopy(DiskSource().load("block_links"))
    for key, title in (("chats", "Canais"), ("roles", "Cargos")):
        raw["groups"][key] = {"title": {"en-us": key.title(), "pt-br": title}}
    for field in raw["steps"][1]["fields"]:
        if field["key"] in ("allowed_chats", "allowed_roles"):
            field["group"] = field["key"].removeprefix("allowed_")
    return compile_form("block_links", raw)


def test_a_panel_whose_headings_edit_one_part_draws_and_each_edit_opens_it():
    """Broke as: the XP setup never reached its review and the panel never drew,
    Discord refusing both with 50035 "Component custom id cannot be duplicated":
    three headings that each open the same card drew three Edit buttons of one
    action, and the adapter gave all three the same custom id. Shared behaviour: the
    custom ids of every form screen (`views.Ids`). Consumer that exposed it: XP and
    Levels. Guaranteed: a message never repeats a custom id, and every copy of a
    button still opens what it says."""
    from app.forms.discord.interactions import to_event
    from app.forms.discord.views import Ids, layout_of
    from app.forms.form import events as form_events
    from app.forms.form.actions.action import Context
    from app.forms.form.form_state import Manage, new_session
    from app.forms.form.manager import PanelExtras
    from tests.behavioral.flows.block_links import ENABLED
    from tests.forms.replay import NOW, ORIGIN, decided, evt, screen
    from tests.mocks.discord import refuse_duplicate_custom_ids

    definition = _two_headings_editing_one_part()
    session = new_session(
        (definition.key, definition.version), Manage(), ORIGIN, ttl_seconds=60, now=NOW
    )
    started = decided(
        definition,
        session,
        evt(form_events.Started),
        Context(document=ENABLED),
        PanelExtras(),
    )
    view = layout_of(screen(started), Ids(session.id, 1), Dispatcher(None))

    refuse_duplicate_custom_ids(view)
    edits = [
        to_event(SimpleNamespace(id=index), decode(item.custom_id))
        for index, item in enumerate(view.walk_children())
        if isinstance(item, discord.ui.Button) and "exempt" in (item.custom_id or "")
    ]
    assert len(edits) == 2
    assert {edit.target for edit in edits} == {"link_settings/exempt"}
    assert all(isinstance(edit, form_events.EditRequested) for edit in edits)


async def test_the_card_a_setup_opens_for_its_list_counts_the_lists_step(scenario_of):
    """The setup walks Twitch's list by opening its item's card as a child session;
    the card's footer reads the step the setup is on, the list's, of the same
    total."""
    from app.forms.form.actions.action import footer_of
    from app.forms.form.form_yaml import registry
    from tests.behavioral.harness.copy_keys import copy_text

    scenario = await scenario_of().start_command("notifications_twitch")
    await scenario.confirm()
    item_card = registry.get("notifications_twitch").composition.steps[0]

    counted = copy_text(
        "texts.setup_frame.step",
        "pt-br",
        step_number=2,
        step_count=3,
        closing=footer_of(item_card, "pt-br").removeprefix("• "),
    )
    scenario.expect_mode("add_item")
    assert card_texts(scenario.current_message.view)[-1] == f"-# {counted}"


def test_a_step_reported_done_but_never_shown_carries_no_time_on_it(analytics_events):
    """The time on a step counts from when the step was shown: a step reported done
    that was never reported shown carries no `ms_on_step`, never a made-up number,
    and the step that was shown keeps its own."""
    from app.forms.discord.observability import Friction, emit
    from app.forms.form.form import Decision
    from app.forms.form.form_state import Setup, new_session
    from app.forms.form.form_yaml import registry
    from tests.forms.replay import NOW, ORIGIN

    definition = registry.get("block_links")
    session = new_session(
        (definition.key, definition.version), Setup(), ORIGIN, ttl_seconds=60, now=NOW
    )
    step = {"step_action": "select", "step_index": 1}
    friction = Friction()
    shown = (("setup.step_viewed", {"step_key": "link_settings", **step}),)
    done = (
        ("setup.step_completed", {"step_key": "link_settings", "step_action": "done"}),
        ("setup.step_completed", {"step_key": "never_shown", "step_action": "done"}),
    )

    emit(Decision(session, analytics=shown), session, "slash", friction)
    emit(Decision(session, analytics=done), session, "slash", friction)

    completed = {
        event["props"]["step_key"]: event["props"]
        for event in analytics_events
        if event["type"] == "setup.step_completed"
    }
    assert "ms_on_step" in completed["link_settings"]
    assert "ms_on_step" not in completed["never_shown"]


async def test_a_dry_run_ends_on_its_screen_without_a_control(scenario_of):
    """A dry run (the preview of a definition) never commits: its Confirmar ends the
    session with `Finalize("preview")`, which keeps every text and picture of the
    screen on the message and takes every button off it."""
    from app.forms.discord.transitions import Answering, Executor, Surface

    scenario = await scenario_of().start_command("block_links")
    await scenario.confirm()
    message = scenario.current_message
    texts = card_texts(message.view)
    assert button_labels(message)

    interaction = scenario.interaction(on_message=message)
    executor = Executor(
        interaction=interaction,
        session=None,
        surface=Surface(message, message.id, True, message.view),
        dispatcher=Dispatcher(None),
        locale="pt-br",
        key="block_links",
        commit=None,
        aside=None,
        continue_with=None,
        answering=Answering(interaction),
    )
    await executor.finalize("preview")

    assert card_texts(scenario.current_message.view) == texts
    assert button_labels(scenario.current_message) == []
    await scenario.finish()


def _recording_executor():
    """An executor over a fake interaction that keeps every payload it answers with."""
    from unittest.mock import AsyncMock

    from app.forms.discord.transitions import Answering, Executor, Surface

    calls = []

    class Response:
        done = False

        def is_done(self):
            return self.done

        async def send_message(self, **payload):
            calls.append(("send", payload))
            self.done = True
            return SimpleNamespace(resource=message)

        async def edit_message(self, **payload):
            calls.append(("edit", payload))
            self.done = True

    message = SimpleNamespace(id=1)
    interaction = SimpleNamespace(response=Response(), message=message, followup=None)
    surface = Surface()
    executor = Executor(
        interaction,
        SimpleNamespace(id="s", revision=1, cursor="form"),
        surface,
        Dispatcher(None),
        "pt-br",
        "fixture",
        AsyncMock(),
        AsyncMock(),
        AsyncMock(),
        Answering(interaction),
    )

    def click():
        interaction.response = Response()

    return executor, calls, click


def _uploads(calls):
    """Each answer's kind and the files it uploads, None for an edit that keeps the
    message's files."""
    shown = []
    for kind, payload in calls:
        files = payload.get("files" if kind == "send" else "attachments")
        names = None if files is None else [file.filename for file in files]
        shown.append((kind, names))
    return shown


def _intro_picture():
    return str(FormConstants.ASSETS_ROOT / "welcome" / "custom_blur_preview.jpg")


async def test_a_picture_keiko_keeps_no_link_for_is_a_file_uploaded_once():
    """A frame's picture Keiko keeps no link for (the strip, the intro's picture) is a
    file of the message: uploaded with it, again only by an edit that draws another
    one, an edit that draws the files the message carries passing no `attachments`,
    so Discord keeps them, and the first edit that draws none drops them; each one
    is handed to the shelf, to be drawn by link next time."""
    from app.core import images
    from app.forms.form.components import Frame, Screen
    from app.ui.step_strip import strip_name

    executor, calls, click = _recording_executor()
    frame = Frame("🧪 Fixture", "intro", "", (1, 3))
    intro = Screen(flavour="components_v2", frame=frame, media=_intro_picture())

    await executor.render(intro)
    for drawn in (
        intro,
        Screen(flavour="components_v2", frame=replace(frame, counter=(2, 3))),
        Screen(flavour="components_v2", frame=None),
    ):
        click()
        await executor.render(drawn)

    assert _uploads(calls) == [
        ("send", [strip_name(1, 3), "custom_blur_preview.jpg"]),
        ("edit", None),
        ("edit", [strip_name(2, 3)]),
        ("edit", []),
    ]
    handed = {call.args[0].filename for call in images.shelve_later.call_args_list}
    assert handed == {strip_name(1, 3), strip_name(2, 3), "custom_blur_preview.jpg"}
    assert executor.surface.files == ()


@pytest.mark.parametrize("form", ["block_links", "welcome_messages"])
async def test_once_the_setup_pictures_are_kept_no_setup_screen_sends_a_file(
    scenario_of, monkeypatch, form
):
    """Once the pictures the setup screens draw are uploaded (at startup, in the
    background), every setup screen draws its strip and its intro's picture from
    their links: no request of the walk uploads a file, and each strip drawn is the
    one of the step the screen counts."""
    from app.core import images
    from app.forms.discord.callbacks import keep_setup_pictures

    async def uploaded(assets):
        return [f"https://cdn.example.com/kept/{asset.filename}" for asset in assets]

    monkeypatch.setattr(images, "upload_files", uploaded)
    assert await keep_setup_pictures() > 0
    scenario = await scenario_of().start_command(form)
    await scenario.configure()
    await scenario.go_back()
    await scenario.configure()

    assert [request.uploads for request in scenario.requests] == [()] * len(
        scenario.requests
    )
    strips = []
    for drawn in scenario.drawn:
        pictures = re.findall(r"'url': '([^']+)'", str(drawn.components))
        assert not [url for url in pictures if url.startswith("attachment://")]
        strips += [url.rsplit("/", 1)[1] for url in pictures if "/kept/step-" in url]
        assert drawn.files == {}
    steps = [strip.split("-")[1] for strip in strips]
    shown = [
        step for index, step in enumerate(steps) if steps[index - 1 : index] != [step]
    ]
    assert shown == ["1", "2", "1", "2"]
