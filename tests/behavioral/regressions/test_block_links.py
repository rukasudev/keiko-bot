"""Block links (`block_links`): the panel over legacy documents, the
redesign's form steps, the Stats from 90 days of activity, the answer to a blocked link
and the "Check Link Blocking" message command."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest

from app.commands.block_links import service as block_links
from app.core import analytics, cache
from app.core.utils import ml
from tests.generators.events import insert_blocked_link
from tests.generators.moderations import seed_cog
from tests.helpers.loop import (
    MIN_TICKS,
    blocking,
    slow,
    ticks_while,
)
from tests.mocks import create_message

pytestmark = [pytest.mark.behavioral, pytest.mark.regression]

GUILD_ID = "123456789"


@pytest.mark.shared_contract("manager_form")
async def test_manager_add_works_on_documents_without_the_composition_envelope(
    scenario_factory, deps
):
    """What broke (caught before release by the consumer contract): when
    block_links joined COMPOSITION_COMMANDS_LIST, Manager.handle_add_item_button
    did a raw `cogs[composition_key]["values"]` lookup that raised KeyError
    for every legacy/empty document, so the manager panel crashed on open.

    Guaranteed behavior: the manager renders (with the Add button) for any
    composition command whose document lacks the composition envelope."""
    from app.commands.block_links.service import normalize_block_links_config

    legacy = {
        "guild_id": GUILD_ID,
        "enabled": True,
        "allowed_links": ["Youtube"],
        "answer": "x",
    }
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "block_links", normalize_block_links_config(legacy)
    )
    scenario.expect_message(kind="send", ephemeral=True)
    scenario.expect_component(label_or_action=ml("buttons.add.label", locale="pt-br"))

    raw_without_envelope = {"guild_id": "2", "enabled": True}
    bare = await scenario_factory(locale="pt-br").start_manager(
        "block_links", raw_without_envelope
    )
    bare.expect_message(kind="send", ephemeral=True)


@pytest.mark.shared_contract("form_engine")
def test_options_label_mapping_keeps_boolean_gates_untouched():
    """What broke: nothing — this pins the boundary of the label<->raw
    mapping added for styled options steps. Gate steps with `style: boolean`
    (birthday register_now and block_links add_custom when it was written)
    must keep persisting raw True/False, or their conditions and boolean
    rendering would break.

    Since beta.2 the birthday gate is gone (bd-3), so the contract runs on a
    fixture form with the same hidden gate before a list.

    Guaranteed behavior: a boolean-styled gate answer stays raw, the list it
    gates is skipped, and the review never lists the gate."""
    from app.forms.form import events
    from app.forms.form.form import decide
    from app.forms.form.form_state import Origin, Setup, new_session
    from app.forms.form.responses.responses import to_document
    from tests.forms.form.gate_fixtures import gated_list

    definition = gated_list()
    session = new_session(
        (definition.key, definition.version),
        Setup(),
        Origin(GUILD_ID, "555", "pt-br"),
        ttl_seconds=60,
    )
    opened = decide(definition, session, events.Started("e1"))
    gate = decide(definition, opened.session, events.Answered("e2", None, "form"))
    later = decide(
        definition, gate.session, events.Answered("e3", None, "add_now", "False")
    )

    answer = later.session.raw("add_now")
    assert answer in (False, "False"), f"boolean gate must persist raw, got {answer!r}"
    assert later.session.cursor == "confirm", "the gated list is skipped"
    document = to_document(definition.steps, later.session.answers, "pt-br")
    assert document["add_now"] == {"style": "boolean", "values": False}


@pytest.mark.shared_contract("form_engine")
async def test_failed_validation_in_first_composition_step_does_not_skip_it(
    scenario_factory,
):
    """What broke (found by the behavioral suite during the redesign): when
    the FIRST step of a composition failed validation, the on-screen buttons
    still belonged to the OUTER form; clicking them saved an EMPTY
    composition and skipped ahead, abandoning the sub-form and the user's
    retry path. Shared fix in Form._handle_after_step (composition guard).

    Guaranteed behavior: after a failed entry the retry re-opens the entry
    modal, with what was typed, instead of skipping the composition. Since
    beta.2 (tw-10) the retry is the Edit of the card that shows the refusal."""
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()
    await scenario.click("done")  # the optionals page
    await scenario.click("customize:exceptions")  # Configurar the exceptions
    await scenario.click("customize:own_links")  # the list's Add (bl-7)
    await scenario.click("customize:link")  # the link card's Editar
    await scenario.submit_modal({"Link ou site": "não é link"})

    scenario.expect_step("link")
    await scenario.click("customize:link")  # retry from the refusal
    scenario.expect_modal(title_contains="Link ou site")
    defaults = [field.default for field in scenario.pending_modal.children]
    assert defaults == ["não é link"], defaults
    await scenario.finish()


@pytest.mark.shared_contract("manager_form")
async def test_edit_dropdown_names_a_composition_entry_by_its_configuration_title():
    """What broke (reported from a live Discord test): the Editar dropdown of
    block_links listed a saved link as the option label, formatted through the
    `code` style. Discord never renders markdown inside a select, so the user
    saw literal backticks (`` `twitch.tv/jway` ``) where a configuration name
    belonged.

    Shared behavior affected: the edit picker options
    (app/forms/form/actions/manage.py, edit_options), consumed by every command with
    a composition (block_links today, twitch/youtube/birthday through the
    same screen).

    Guaranteed behavior: the option label is the configuration title with its
    position, the stored value identifies the entry in the option description,
    and no markdown leaks into either."""
    from app.forms.form.form_yaml import registry
    from app.forms.form.responses.summary import edit_options

    cogs = {
        "enabled": True,
        "mode": "block_all",
        "custom_links": {
            "style": "composition",
            "values": [
                {
                    "link": {
                        "value": "twitch.tv/jway",
                        "title": "Link ou Site",
                        "style": "code",
                    },
                    "match_type": {
                        "value": "🌐 Todos os links desse site",
                        "_raw_value": "domain",
                    },
                }
            ],
        },
    }

    options = edit_options(registry.get("block_links"), cogs, "pt-br")
    entry = next(
        option for option in options if option.value.startswith("custom_links$")
    )

    assert "`" not in entry.label, (
        f"markdown must never reach a select option label, got {entry.label!r}"
    )
    assert entry.label == "Links personalizados permitidos #1", (
        f"the label must name the configuration, got {entry.label!r}"
    )
    assert entry.description == "twitch.tv/jway", (
        "the stored value must still identify the entry, in the description"
    )


@pytest.mark.shared_contract("form_engine")
async def test_two_changes_in_a_row_on_the_same_screen_both_save(
    scenario_factory, deps
):
    """What broke (reported from a live Discord test, 2026-09-16): on the
    Exceptions screen the first popular website turned on, and every click
    after it did nothing at all — the screen then refused even Voltar.

    The adapter reported every commit back to the engine as the event
    `commit:<session id>`, and the engine drops an event it has already seen.
    Until a commit closed the session, an id per session was unique enough; a
    screen that stays open commits many times, so the second outcome was
    dropped as a duplicate and the session stayed COMMITTING, which rejects
    every later click as busy.

    Shared behavior affected: Runtime._commit (app/forms/discord/
    entrypoints.py), the single path that feeds a commit's outcome back into
    the engine for every command.

    Guaranteed behavior: consecutive changes on a screen that keeps itself
    each save, and the screen goes on answering afterwards."""
    from tests.behavioral.flows.block_links import ENABLED
    from tests.behavioral.flows.common import GUILD_ID, seed_document
    from tests.behavioral.harness.locators import clickable_items, codec_target

    seed_document(deps, "block_links", ENABLED)
    scenario = await scenario_factory(locale="pt-br").start_command("block_links")
    await scenario.click("edit:group:exceptions")

    await scenario.click("turn_on:allowed_links=spotify.com")
    await scenario.click("turn_on:allowed_links=twitter.com")

    saved = scenario.get_persisted("guild", "block_links", {"guild_id": GUILD_ID})
    assert saved["allowed_links"]["values"] == [
        "youtube.com",
        "twitch.tv",
        "spotify.com",
        "twitter.com",
    ], "every click on the screen must save, not only the first"

    await scenario.click("back")
    busy = ml("texts.notices.busy", locale="pt-br")
    said_busy = [
        event
        for event in scenario.outputs
        if busy and busy in (event.get("content") or "")
    ]
    assert not said_busy, "a screen that saved must not answer the next click busy"
    targets = [codec_target(item) for item in clickable_items(scenario.current_message)]
    assert not [
        target
        for target in targets
        if (target or "").startswith(("turn_on:", "turn_off:"))
    ], "Voltar must leave the screen and draw the panel"
    await scenario.finish()


@pytest.mark.shared_contract("form_engine")
async def test_a_change_that_keeps_its_screen_never_says_it_is_thinking(
    scenario_factory, deps
):
    """What broke (same live test): every popular website clicked left an
    ephemeral "Keiko is thinking..." message stuck on screen forever.

    The executor defers with the thinking state before an `edit` commit,
    because the edit of a step ends in a final message that answers it. A
    change that keeps its screen writes under the same kind and answers by
    editing the message instead, so nothing ever resolved the thinking state.

    Shared behavior affected: Executor._execute (app/forms/discord/
    executor.py), which runs the Commit effect of every command.

    Guaranteed behavior: a quiet commit answers its click without ever
    showing the thinking state."""
    from tests.behavioral.flows.block_links import ENABLED
    from tests.behavioral.flows.common import seed_document

    seed_document(deps, "block_links", ENABLED)
    scenario = await scenario_factory(locale="pt-br").start_command("block_links")
    await scenario.click("edit:group:exceptions")

    await scenario.click("turn_on:allowed_links=spotify.com")

    thinking = [
        event
        for event in scenario.outputs
        if event["kind"] == "defer" and event.get("thinking")
    ]
    assert not thinking, (
        f"a click that redraws its own screen must not say it is thinking: {thinking}"
    )
    await scenario.finish()


COG = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "mode": "block_all",
    "allowed_roles": {"values": []},
    "allowed_chats": {"values": []},
    "allowed_links": {"style": "bullet", "values": ["youtube.com"]},
    "custom_links": {"style": "composition", "values": []},
    "answer": "Nada de links por aqui!",
}


def _bm(key, locale="pt-br"):
    return ml(f"block_links.{key}", locale=locale)


def keyspace_walks(deps, monkeypatch):
    """Every SCAN or KEYS the Redis client receives, still answered."""
    walks = []
    for method in ("scan_iter", "keys"):
        original = getattr(deps.redis_client, method)

        def walk(*args, _original=original, _method=method, **kwargs):
            walks.append((_method, args))
            return _original(*args, **kwargs)

        monkeypatch.setattr(deps.redis_client, method, walk)
    return walks


def seed_record(user_id="111", host="spam-site.com"):
    insert_blocked_link(
        {
            "guild_id": GUILD_ID,
            "user_id": user_id,
            "channel_id": "100",
            "message_id": "500",
            "link": f"https://{host}/promo",
            "host": host,
            "mode": "block_all",
            "reason": "blocked-no-rule",
            "rule": None,
            "match": None,
            "deleted": True,
        }
    )


async def stats_description(scenario_factory):
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "block_links", dict(COG)
    )
    await scenario.click(ml("buttons.stats.label", locale="pt-br"))
    stats = scenario.expect_message(
        title_contains=ml("block_links.command.stats.title", locale="pt-br")
    )
    await scenario.finish()
    return (stats.get("embed") or {}).get("description") or ""


async def leave(guild_id):
    """Keiko is removed from a server: the gateway event `Events.on_guild_remove` handles."""
    from app.core.events import Events

    await Events(
        SimpleNamespace(user=SimpleNamespace(id=99), guilds=[])
    ).on_guild_remove(SimpleNamespace(id=int(guild_id), owner=None, owner_id=313))


@pytest.mark.shared_contract("config_cache")
async def test_the_stats_total_is_the_servers_lifetime_and_redis_holds_no_count(
    deps, mock_cache, channel, member, monkeypatch, scenario_factory
):
    """Broke as: every blocked link was counted three times by block links itself, in a
    Redis hash per server (`guild:{g}:block_links:counters`, kept 400 days), in the loose
    keys of v0.9.0 the Stats still read, and in `guild.block_links_totals`; the Stats
    summed the hash and the loose keys, and leaving a server deleted them by name.

    Shared behaviour: the analytics writer, the only writer of a number (`analytics.*`),
    and the Stats aside of block links. Consumer that exposed it: block links (database
    PR 2, "No feature increments a counter").

    Guaranteed: a blocked link writes no counter of its own, in Redis or Mongo; the
    Stats' all-time total is the server's lifetime count the analytics writer keeps, one more for
    the link just blocked; the top sites
    and the top member come from the records of the last 90 days; nothing walks the
    keyspace."""
    deps.mongo_client.analytics.lifetime.insert_one(
        {"_id": GUILD_ID, "features": {"block_links": {"value_count": 6}}}
    )
    seed_record(user_id="222", host="old.com")
    mock_cache.return_value = dict(COG)
    await block_links.check_message(
        GUILD_ID, create_message(channel, member, "https://spam-site.com")
    )
    await analytics.flush()
    walks = keyspace_walks(deps, monkeypatch)

    description = await stats_description(scenario_factory)

    assert walks == [], f"the Stats walked the keyspace: {walks}"
    assert deps.redis_client.keys(f"guild:{GUILD_ID}:block_links:*") == []
    assert "block_links_totals" not in deps.mongo_client.guild.list_collection_names()
    assert f"**{_bm('command.stats.figures.total')}:** 7" in description
    assert "`spam-site.com` (1)" in description and "`old.com` (1)" in description


@pytest.mark.shared_contract("config_cache")
async def test_the_sites_and_the_member_come_from_the_last_90_days_of_blocks(
    deps, scenario_factory
):
    """Database PR 2 (D5): a blocked link is a `link.blocked` activity kept 90 days,
    and the Stats count its sites and members from those, in Mongo, never by reading
    every block of the server. Guaranteed: a block older than the window names no
    site and no member, and the newest ones are counted by site and by member."""
    old = datetime.now(timezone.utc) - timedelta(days=120)
    insert_blocked_link(
        {
            "guild_id": GUILD_ID,
            "user_id": "999",
            "host": "ancient.com",
            "deleted": True,
            "created_at": old,
        }
    )
    for user_id in ("111", "111", "222"):
        seed_record(user_id=user_id, host="spam-site.com")

    description = await stats_description(scenario_factory)

    assert "ancient.com" not in description and "<@999>" not in description
    assert "`spam-site.com` (3)" in description
    assert "<@111> (2)" in description
    assert f"**{_bm('command.stats.figures.recent')}:** 3" in description


@pytest.mark.shared_contract("config_cache")
async def test_forgetting_a_servers_settings_never_walks_the_keyspace(
    deps, monkeypatch
):
    """The settings cache forgets its own keys, by name."""
    seed_cog(deps.mongo_client, "block_links", dict(COG))
    await cache.read_cog_data(GUILD_ID, "block_links")
    walks = keyspace_walks(deps, monkeypatch)

    cache.remove_all_cache_by_guild(GUILD_ID)

    assert walks == [], f"leaving a server walked the keyspace: {walks}"
    assert deps.redis_client.get(f"cache:cog:{GUILD_ID}:block_links") is None


@pytest.mark.shared_contract("config_cache")
async def test_recording_a_blocked_link_never_freezes_the_bot(
    deps, mock_cache, channel, member, monkeypatch
):
    """Every blocked message in every server writes its record."""
    mock_cache.return_value = dict(COG)
    monkeypatch.setattr("app.core.analytics.record", blocking())
    message = create_message(channel, member, "https://spam-site.com")

    ticks = await ticks_while(block_links.check_message(GUILD_ID, message))

    assert ticks >= MIN_TICKS, (
        f"the loop only came back {ticks} times while the record was written"
    )


@pytest.mark.shared_contract("config_cache")
async def test_the_stats_never_freeze_the_bot(deps, monkeypatch):
    monkeypatch.setattr(deps.data.events_activity, "count_by_field", slow([]))
    sent = []

    async def send(**kwargs):
        sent.append(kwargs)

    from app.forms.features import feature_for
    from tests.mocks.discord import create_guild

    guild = create_guild(id=int(GUILD_ID))
    interaction = SimpleNamespace(
        guild=guild,
        guild_id=int(GUILD_ID),
        user=SimpleNamespace(id=555),
        locale="pt-BR",
        followup=SimpleNamespace(send=send),
    )
    stats = feature_for("block_links").asides()["stats"]

    ticks = await ticks_while(stats.handler(interaction, []))

    assert ticks >= MIN_TICKS
    assert sent and _bm("command.stats.empty") in sent[0]["embed"].description


PINGING_COG = {
    "guild_id": GUILD_ID,
    "enabled": True,
    "mode": "block_all",
    "allowed_roles": {"values": []},
    "allowed_chats": {"values": []},
    "allowed_links": {"style": "bullet", "values": ["youtube.com"]},
    "custom_links": {"style": "composition", "values": []},
    "answer": "{user}, nada de links por aqui! @everyone @here <@&999> <@4242>",
}


async def test_the_answer_pings_only_the_member_it_names(mock_cache, channel, member):
    """The block links answer pings the member it names and nobody the admin typed.

    Broke as: the answer was sent with discord.py's default mentions, and then with
    `AllowedMentions.all()`, so an `@everyone`, an `@here` or a role an admin wrote
    into it pinged the whole server, or the role, on every blocked link (found by the
    review of PR8, the last `.all()` left); before that, its placeholder was filled by
    its own `str.replace` instead of the filler every notifier shares; and when Keiko
    could not delete a message, the error context carried the member's links
    themselves, query strings and tokens included, to the error channel and
    `guild.logs`.

    Shared behaviour: `block_links.check_message` (every message of every server with
    block links on), `fill_placeholders` and the error context of a failed delete.
    Consumer that exposed it: block_links (the review of v1 round 1, I4, I5 and S6,
    and the review of PR8).

    Guaranteed: the answer names the member through `{user}` and pings only that
    member, never an @everyone, an @here, a role or another member the admin wrote,
    and its text stays as the admin wrote it; the error context of a failed delete
    names the blocked websites and how many links there were, never a link.
    """
    mock_cache.return_value = dict(PINGING_COG)
    message = create_message(channel, member, "https://spam-site.com")

    await block_links.check_message(GUILD_ID, message)

    sent = channel._send.await_args.kwargs
    assert sent["content"] == (
        f"{member.mention}, nada de links por aqui! @everyone @here <@&999> <@4242>"
    )
    mentions = sent["allowed_mentions"]
    assert (mentions.everyone, mentions.roles, mentions.replied_user) == (
        False,
        False,
        False,
    )
    assert [user.id for user in mentions.users] == [member.id]


async def test_a_failed_delete_names_the_websites_never_the_links(
    mock_cache, channel, member, monkeypatch
):
    mock_cache.return_value = dict(PINGING_COG)
    message = create_message(
        channel,
        member,
        "https://spam-site.com/convite?token=s3cr3t https://spam-site.com/b https://x.io/c",
    )
    message._delete.side_effect = discord.Forbidden(
        type("Response", (), {"status": 403, "reason": "Forbidden"})(),
        {"code": 50013, "message": "Missing Permissions"},
    )
    logged = []
    monkeypatch.setattr(
        block_links.logger, "error", lambda *args, **kwargs: logged.append(kwargs)
    )

    with pytest.raises(discord.Forbidden):
        await block_links.check_message(GUILD_ID, message)

    extra = logged[0]["context"].extra
    assert extra["blocked_hosts"] == ["spam-site.com", "x.io"]
    assert extra["blocked_count"] == 3
    copied = {
        key: value
        for key, value in extra.items()
        if key != "message_preview" and "s3cr3t" in str(value)
    }
    assert copied == {}, f"the error context copied a member's link: {copied}"


@pytest.mark.parametrize("locale", ["en-US", "pt-BR"])
async def test_the_link_check_closes_with_the_report_line_where_markdown_renders(
    mock_cache, guild, channel, member, locale
):
    """Broke as: the "Check Link Blocking" answer put the /report line in the
    embed footer through `set_footer`, which renders no markdown, so the admin
    read "Use the `/report` command" with its backticks showing; moved into the
    body, the line then drew under the title, above the three fields. Shared
    behaviour: the standard closing line of a response embed (`response_embed`
    and `with_footer` in app/ui/embed.py). Consumer that exposed it: the link
    check context menu (`send_link_check_message`). Guaranteed: the check has no
    body, and closes with the standard line as subtext in a last field under its
    three fields, never in the embed footer, in both locales.
    """
    from app.ui.embed import standard_footer
    from tests.mocks.discord import MockInteraction

    mock_cache.return_value = dict(COG)
    interaction = MockInteraction(
        user=member, guild=guild, channel=channel, locale=locale
    )
    message = create_message(channel, member, "olha https://spam.com")

    await block_links.send_link_check_message(interaction, message)

    embed = interaction.get_last_response()["embed"]
    line = standard_footer(locale.lower()).removeprefix("• ")
    assert "`/report" in line
    assert embed.footer.text is None, "an embed footer shows backticks raw"
    assert embed.description is None, "nothing between the title and the fields"
    *steps, closing = embed.fields
    assert len(steps) == 3
    assert (closing.name, closing.value) == ("\u200b", f"-# • {line}")
    assert not closing.inline


def _block(components, heading):
    """The texts and the button labels of the block `heading` opens, up to the next
    heading or the footer, read off a drawn card."""
    card = next(part for part in components if part["type"] == "container")
    texts, labels, inside = [], [], False
    for part in card["children"]:
        children = part.get("children") or [part]
        shown = [child["content"] for child in children if child["type"] == "text"]
        first = shown[0] if shown else ""
        if inside and first.startswith(("### ", "-# ")):
            break
        inside = inside or first.startswith(heading)
        if inside:
            texts += shown
            labels += [
                child["label"] for child in children if child["type"] == "button"
            ]
    return "\n".join(texts), labels


def _setup_lines(view):
    """The lines a setup screen draws under its subtitle, its footer left out."""
    from tests.helpers.components import card_texts

    texts = card_texts(view)
    subtitle = [index for index, text in enumerate(texts) if text.startswith("## ")][1]
    return [
        line
        for text in texts[subtitle + 1 :]
        for line in text.split("\n")
        if not line.startswith("-# ")
    ]


def _settings_lines(components, locale):
    """The lines a drawn review or panel shows under its settings' headings
    (Configurações Gerais and Exceções), the headings left out."""
    from tests.behavioral.harness.copy_keys import copy_text

    wanted = {
        f"### {copy_text('block_links.form.steps.link_settings.title', locale)}",
        f"### {copy_text('vocabulary.texts.exceptions', locale)}",
    }
    card = next(part for part in components if part["type"] == "container")
    lines, heading = [], ""
    for part in card["children"]:
        for child in part.get("children") or [part]:
            if child["type"] != "text":
                continue
            for line in child["content"].split("\n"):
                if line.startswith(("### ", "-# ")):
                    heading = line
                elif heading in wanted and line.strip():
                    lines.append(line)
    return lines


def _listed_under(lines, label):
    """The lines right under the line that names `label`, up to the next label."""
    start = next(index for index, line in enumerate(lines) if f"**{label}" in line)
    listed = []
    for line in lines[start + 1 :]:
        if "**" in line:
            break
        listed.append(line)
    return listed


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_review_draws_each_exception_beside_its_own_button(
    scenario_factory, locale
):
    """Broke as: round 4 of step 52 drew Exceções on the review as one block of plain
    lines beside a single Editar, each website by its name, and the owner marked the
    review and the panel worse than round 3's ("antes estava muito melhor").
    Shared behaviour: a root group that opens a screen of its own, drawn by the
    summaries (`summary.panel_groups`) on the review (`resume.render`) and on the
    panel, and a multi select's values on both (`summary.row_value`). Consumer that
    exposed it: block_links (step 52 round 5, v105 and v106). Guaranteed: under the
    review's Exceções the channels and roles sit beside their Editar, the popular
    websites beside an Adicionar, each its address in code (`youtube.com`), and the
    custom links beside theirs, every line led by its emoji, as round 3 drew them;
    the panel draws the same lines under Exceções beside one Editar, whose screen
    lights the websites saved."""
    from tests.behavioral.flows import block_links as flow
    from tests.behavioral.harness.copy_keys import copy_text
    from tests.helpers.components import EMOJI

    heading = f"### {copy_text('vocabulary.texts.exceptions', locale)}"
    edit, add = ml("buttons.edit.label", locale), ml("buttons.add.label", locale)
    scenario = await flow.open_optionals(scenario_factory, locale)
    await scenario.click(flow.EXCEPTIONS)
    await scenario.select_option(["youtube.com", "twitch.tv"], target="allowed_links")
    await scenario.click("back")
    await scenario.click("done")
    scenario.expect_step("confirm")

    drawn = scenario.expect_message(components_v2=True)["components"]
    reviewed, buttons = _block(drawn, heading)
    assert buttons == [edit, add, add], buttons
    assert "- `youtube.com`" in reviewed and "- `twitch.tv`" in reviewed, reviewed
    labelled = [line for line in reviewed.split("\n") if "**" in line]
    assert labelled and all(EMOJI.match(line) for line in labelled), labelled
    await scenario.confirm()
    document = scenario.get_persisted("guild", flow.FORM, {"guild_id": GUILD_ID})
    await scenario.finish()

    panel = await scenario_factory(locale=locale).start_manager(flow.FORM, document)
    shown, beside = _block(
        panel.expect_message(components_v2=True)["components"], heading
    )
    assert beside[0] == edit and "- `youtube.com`" in shown, (shown, beside)
    await panel.click("edit:group:exceptions")
    lit = [
        item.label
        for item in panel.current_message.view.walk_children()
        if isinstance(item, discord.ui.Button)
        and item.style is discord.ButtonStyle.success
    ]
    assert lit == ["YouTube", "Twitch"], "the websites saved are on, by their names"
    await panel.finish()


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_a_block_of_settings_keeps_an_emoji_on_each_line_under_its_heading(
    scenario_factory, locale
):
    """Broke as: round 4 of step 52 took the emoji off every line under a heading, on
    the setup under its subtitles, the review and the panel ("**Modo de bloqueio:**
    Bloquear todos"), and the owner asked them back: the rule of no emoji under a
    heading holds only for blocks that repeat (each menu, each notice, each list
    item). Shared behaviour: a card drawn under a subtitle (`configuration_card`,
    the card's own, a group's screen, the optionals page) and a block of the review
    and the panel under its heading (`summary.panel_groups`). Consumer that exposed
    it: block_links and the birthday review (step 52 round 5, the calibration).
    Guaranteed: every label of a settings block reads with its emoji in front, on
    every setup screen, the review and the panel."""
    from tests.behavioral.flows import block_links as flow
    from tests.helpers.components import EMOJI

    scenario = await flow.open_card(scenario_factory, locale)
    shown = {"general settings": _setup_lines(scenario.current_message.view)}
    await scenario.click("done")
    shown["optionals page"] = _setup_lines(scenario.current_message.view)
    await scenario.click(flow.EXCEPTIONS)
    await scenario.select_option(["youtube.com"], target="allowed_links")
    shown["exceptions"] = _setup_lines(scenario.current_message.view)
    await scenario.click("back")
    await scenario.click("done")
    scenario.expect_step("confirm")
    shown["review"] = _settings_lines(
        scenario.expect_message(components_v2=True)["components"], locale
    )
    await scenario.confirm()
    document = scenario.get_persisted("guild", flow.FORM, {"guild_id": GUILD_ID})
    await scenario.finish()
    panel = await scenario_factory(locale=locale).start_manager(flow.FORM, document)
    shown["panel"] = _settings_lines(
        panel.expect_message(components_v2=True)["components"], locale
    )
    await panel.finish()

    bare = {
        screen: [line for line in lines if line.startswith("**")]
        for screen, lines in shown.items()
    }
    assert all(any(EMOJI.match(line) for line in lines) for lines in shown.values())
    assert bare == {screen: [] for screen in shown}, bare


@pytest.mark.parametrize("locale", ["pt-br", "en-us"])
async def test_the_popular_websites_read_by_name_on_the_setup_and_by_address_after(
    scenario_factory, locale
):
    """Broke as: round 4 of step 52 listed the popular websites as plain bullets by
    their names ("- YouTube") on the setup, the review and the panel, and the owner
    asked the screens of round 3 back. Shared behaviour: a multi select's value on its
    setup screen (`configuration_card`) and in the summaries (`summary.row_value`),
    in the format it declares and the style it saves (data/0015). Consumer that
    exposed it: block_links (step 52 round 5, v103 to v106). Guaranteed: the
    exceptions' screen quotes the websites picked by name on one line ("> YouTube,
    Twitch"), and the review and the panel list each one by its address in code
    ("- `youtube.com`")."""
    from tests.behavioral.flows import block_links as flow
    from tests.behavioral.harness.copy_keys import copy_text

    sections = "block_links.form.steps.link_settings.sections"
    label = copy_text(f"{sections}.allowed_links.label", locale)
    sites = ("youtube.com", "twitch.tv")
    names = [
        copy_text(f"{sections}.allowed_links.options.{site}.label", locale)
        for site in sites
    ]
    scenario = await flow.open_optionals(scenario_factory, locale)
    await scenario.click(flow.EXCEPTIONS)
    await scenario.select_option(list(sites), target="allowed_links")
    on_setup = _listed_under(_setup_lines(scenario.current_message.view), label)
    await scenario.click("back")
    await scenario.click("done")
    scenario.expect_step("confirm")
    reviewed = _listed_under(
        _settings_lines(
            scenario.expect_message(components_v2=True)["components"], locale
        ),
        label,
    )
    await scenario.confirm()
    document = scenario.get_persisted("guild", flow.FORM, {"guild_id": GUILD_ID})
    await scenario.finish()
    panel = await scenario_factory(locale=locale).start_manager(flow.FORM, document)
    on_panel = _listed_under(
        _settings_lines(panel.expect_message(components_v2=True)["components"], locale),
        label,
    )
    await panel.finish()

    addresses = [f"- `{site}`" for site in sites]
    assert on_setup[0] == f"> {', '.join(names)}", on_setup
    assert (reviewed, on_panel) == (addresses, addresses)
