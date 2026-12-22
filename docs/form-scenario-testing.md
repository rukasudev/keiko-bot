# Writing form scenarios

How to test a complete Keiko form flow offline with the behavioral harness
(`tests/behavioral/harness/`). Strategy and layer overview:
`docs/testing-strategy.md`. What the harness drives is the form platform
described in `docs/form-configuration.md`.

## Quick start

```python
import pytest

pytestmark = pytest.mark.behavioral

async def test_block_links_happy_path(scenario_factory):
    scenario = await scenario_factory(locale="pt-br").start("block_links")
    await scenario.confirm()                                # intro -> the card
    await scenario.click("done")                            # accept the defaults
    scenario.expect_step("confirm")
    await scenario.confirm()                                # review -> commit
    scenario.expect_persisted("guild", "block_links",
                              {"guild_id": str(scenario.guild.id)},
                              {"enabled": True})
```

On failure, the assertion message carries the full transcript:

```text
[01] USER start "block_links" values=pt-br
[02] BOT  send M1 ephemeral | embed "🚫 Bloqueio de Links" ...
       components: [button "Confirmar" success] [button "Cancelar" danger]
[03] USER click M1 "continue"
[04] BOT  defer
[05] BOT  followup_edit M1 ephemeral | step=permissions ...
```

## The driver (`FormScenario`)

Every scenario enters through the real seam every cog goes through:
`RUNTIME.open_feature(interaction, key)`
(`app/forms/discord/callbacks.py`). The platform decides what
opens from what is saved in the mock Mongo, exactly as in production.

- `await scenario_factory(locale=...).start(command_key)` — nothing saved:
  the setup form.
- `await ....start_manager(command_key, cog_data)` — seeds `cog_data` as the
  guild's document (deep-copied, `guild_id` forced to the scenario's guild,
  `enabled` true unless it says otherwise), then opens the manager panel.
- `await ....start_command(command_key)` — opens the command with whatever
  the scenario seeded before; the platform routes to the setup form or to
  the manager. The golden paths use only this entry point.
- `await ....run_command(command, binding, *args)` — a member runs the app
  command `command` of the cog `binding` as discord.py runs it: the
  interaction carries the command, passes Keiko's tree check, then the
  callback gets `args`, and a callback that returns reaches the completion
  listener (`Events.on_app_command_completion`), as discord.py dispatches it;
  returns the interaction (`/reportar` is reached this way).

Every interaction the scenario mints carries `command`, None outside an app
command as on Discord, and holds Keiko's app command tree as
`interaction.client.tree`, the tree the bot syncs, built offline once per run
(`tests/helpers/slash_tree.py`). `scenario_factory` passes it from the
`app_command_tree` fixture; a scenario built by hand takes
`FormScenario(..., tree=)` (read back as `scenario.tree`); a `MockInteraction`
gets `interaction.client = SimpleNamespace(tree=app_command_tree)`.
A test that needs the bot itself behind every interaction sets
`scenario.client` (the report's tests give it the admin server, its reports
channel and the threads on its tickets). A message the harness posts has a `jump_url` and,
when it answers an interaction, says which one as Discord does (`interaction_metadata`), and
`fake_attachment(filename)` (`tests/behavioral/harness/driver.py`) is a file a
user uploaded, described the way Discord describes one.

User actions (each mints a fresh interaction, like Discord):

| Method | Notes |
|---|---|
| `click(target)` | see locator semantics below |
| `select_option(values, target=None)` | names/ids resolve against the mock guild; `target` optional when one select is on screen; a select Keiko routes by its custom id alone (a `DynamicItem` wrapping it, a member's own select of a role menu) is found by its placeholder and closed with the values in the interaction's data, routed through the dynamic items as Discord delivers it |
| `submit_modal({label: value}, *, modal=None)` | matches the modal's input labels (exact, then contains); a field inside a `Label` is matched by the Label's text, a select takes an option's label or value, a file upload takes a filename and gets `fake_attachment(filename)`; `modal=` sends a modal opened earlier that a later one replaced as pending; the submit carries the message whose button opened the modal, as Discord sends it, whatever the bot posted since (a modal a command opened carries the message on screen); what `on_submit` raises reaches the modal's own `on_error`, as discord.py routes it, and a modal with discord.py's default `on_error` raises it in the test |
| `dismiss_modal()` | the user closes the modal without submitting — Discord tells the bot nothing, the message that opened it stays on screen |
| `submit_file_upload(filename=, content=, size=, width=, height=, content_type=)` | submits a pending upload modal with a fake attachment (async `read()` runs for real), described the way Discord describes one: a small 800 x 400 PNG by default, any of the four overridden to send a file a validator refuses |
| `pending_modal_fields()` | labels of the pending modal's inputs, selects and uploads included (useful to build the dict for `submit_modal`) |
| `pending_modal_inputs()` | the pending modal's inputs in order, selects and uploads included, to read what the admin is offered (a `max_length`, a default, the options) |
| `dismiss(message=None)` | the admin closes an ephemeral message (Discord's "Dismiss message"), the current one by default: it leaves the screen and the bot is told nothing, so its next edit of that message gets Discord's 404 (10008, `discord.NotFound`) |
| `confirm()` / `cancel()` / `go_back()` | aliases for the generic buttons |
| `configure()` | the intro's one button, Configurar: the setup's first step |
| `leave()` | the admin walks away from a setup, the only way out of one (no setup screen has a Cancelar): the message is dismissed and the session's deadline passes with nobody clicking, so nothing is saved and the setup ends abandoned |
| `click(target, on_message=, when=, interaction=)` | `target` is a locator target or a component from `component()`; `on_message` clicks a message other than the current one, `when` dates the click (`interaction.created_at`), `interaction` delivers one built by `interaction()` (the same click twice, two clicks racing) |
| `component(target, on_message=None)` | the button or select a target names, as the admin sees it now; clicking it later presses that very component even after the message was drawn again (a stale click) |
| `interaction(on_message=None, target=None, when=None)` | the interaction Discord would send, not sent: a slash command's with nothing given, a click on `target` of `on_message` otherwise; hand it to `click(..., interaction=)` or to an entry point the scenario does not open (`open_setup_dashboard`, `run_feature_command`, a records browser) |
| `expire()` | the clock passes every open session's deadline with nobody clicking (`Runtime.expire_stale`) |
| `sweep()` | the expiry loop runs once past every deadline: what nobody finished expires, what ended is forgotten (`Runtime.sweep`) |
| `restart()` | the bot restarts: every session is forgotten and no view survives |
| `stop()` | Keiko stops the way a deploy stops it: its close path (`RUNTIME.interrupt`) records every open form as stopped by the restart, then `restart()` |
| `click_after_restart(target, on_message=, interaction=)` | a click that lands when no view holds its message (after `restart()`, or once the view timed out), routed as discord.py routes it: through the dynamic items the bot registers (`registered_items()`, the forms' and every command's `dynamic_items`), rebuilt from the message; returns the interaction |
| `submit_modal_after_restart()` | the pending modal submitted once its form is gone: it reaches `Events.on_interaction`, as on Discord; returns the interaction |
| `pick_custom_id(custom_id, value, on_message=None)` | a pick of `value` in a select Discord delivers by its custom id alone to a bot that holds no view for it (a log card's routed select drawn before a restart), routed through the dynamic items with the value in the interaction's data; returns the interaction |
| `click_custom_id(custom_id, on_message=None)` | a click Discord delivers by its custom id alone to a bot that holds no view for it (a control drawn before a restart, or before a release removed its feature), routed through the dynamic items; `on_message=None` when there is no message to edit; returns the interaction |
| `react(message, emoji, member=None)` / `unreact(...)` | `member` (the scenario's user by default) adds or takes back a reaction on a message, delivered as Discord tells Keiko: a raw event through the shared listener (`Events.on_raw_reaction_add` / `_remove`, the member on an added one only), then every reaction Keiko took from a member meanwhile, as Discord reports that removal; a message keeps its `reactions` (each `emoji`, `count`, `me` for Keiko's own and the members' `user_ids`), Keiko adds its own with `add_reaction` and takes one with `remove_reaction`, refused with 403 when the channel denies `add_reactions` or, for a member's, `manage_messages` |
| `expiry_loop_pass()` | one pass of the bot's expiry loop (`Events.sweep_forms`) a session's lifetime from now: what nobody touched since expires, what ended is forgotten, a failing pass is logged and never raised; like `sweep()`, the latest click's token is taken as alive |
| `with later(seconds):` | the clock reads `seconds` later for what runs inside: a session's deadline, a member's cooldown between two messages that earn XP (`app/core/cooldowns.py`), the fifteen minutes Discord honours an interaction token, a cooldown, the expiry loop's pass |
| `discord_refuses(api, error=None, times=None)` | Discord answers the next `times` calls of `api` (every one when None) with `error` (a 500 by default) instead of doing them: `response.send_message`, `response.defer`, `response.edit_message`, `response.send_modal`, `followup.send`, `followup.edit_message`, `followup.delete_message`, `edit_original_response`, `delete_original_response`; each refusal is a `refused` event |
| `interaction().token` | every interaction carries its own Discord token (`token`, `application_id`), and its followups post with it: a followup webhook given an earlier interaction's token edits only what that interaction sent, any other message answering Discord's 10008, as a member's reply kept and edited in place by a later click needs (`app/core/replies.py`); a message keeps its `content`, which a `followup_edit` event records |
| `interaction().permissions` / `app_permissions` | what the member who acted, and Keiko, may do in the interaction's channel, as Discord resolves them: the member's own `guild_permissions` when the test gave some, every one otherwise (the admin the harness plays); Keiko's is the channel's `permissions_for(guild.me)`, every one but the channel's `denied` |
| `scenario.guild` and its channels | the server Discord holds: its AutoMod (`create_automod_rule`, `fetch_automod_rule`, `fetch_automod_rules`, each rule's `edit` and `delete`, refused with 403 without Manage Server and with 30035 past six keyword rules; `automod_rules` and `automod_log` read what Keiko left there), and each channel's chat (`chat(author, count, days_ago=, pinned=, content=, attachments=, when=)` posts members' messages, sent `days_ago` days ago or at the moment `when`, saying `content` and carrying a file of each name in `attachments`, `history(limit=)` reads them newest first, `delete_messages` deletes them, given as messages or by id (`discord.Object`), refused past 100 as discord.py refuses them and with 403 without Manage Messages: one alone on its own, whatever its age, 404 when it is gone, several as Discord's bulk delete, which skips the gone ones and refuses with 400 one older than 14 days; `bulk_deleted` reads what went, one list of ids per delete) |
| `scenario.latency = seconds` | every first answer minted afterwards takes that long to reach Discord, and `is_done()` turns true only when it arrives; a second first answer sent meanwhile gets 40060 (`discord.HTTPException`), as on Discord; pair it with a short `ViewConstants.DEFER_AFTER_SECONDS` to race the late-answer clock |
| `finish()` | lets any task the flow scheduled settle, the work a feature started in the background (`in_background`, after a save or a yes) included, for a few seconds at most; call at the end of card/design flows, and before asserting on what that work did (yielding to the loop a few times is not enough: the work waits on threads) |
| `open_from(card, source=, ending=, back=)` | every later command opens from a button on `card`, a caller's screen (a /setup row): the card is sent first (`scenario.launcher`), then the feature opens with the `source`, `ending` and `back` that caller passes |
| `run(entry, *args, name=)` | reaches Keiko through an entry point the scenario does not open itself (`open_setup_dashboard`, a greeting's handler): `entry(interaction, *args)` with a fresh interaction of the admin |
| `post(view, embed=None, files=())` | the bot posts `view` outside any command (the greeting on joining a server), carrying `files` (`discord.File`s, as `channel.send` takes them; a picture drawn from `attachment://<name>` without its file is refused); returns the message, which is now on screen to click |

Assertions (all raise with the transcript attached):
`expect_step(key)`, `expect_mode(kind, key=None)` (the session on screen runs
as `"setup"`, `"manage"`, `"edit"`, `"add_item"`..., of the feature `key` when
given), `expect_status(status, session=None)` (the session whose id
was read from `scenario.session.id`, or the one on screen, stands as `status`:
`"cancelled"`, `"awaiting"`...), `expect_message(kind=, title_contains=,
description_contains=, content_contains=, ephemeral=, components_v2=,
has_component=, files=)` (`files`: the names of the files the message of that event carries now, `[]` for none; the title is the embed's, or a Components V2 card's first `## `
heading: on a setup screen, the frame's "Configurando ..."), `expect_component(label_or_action=, disabled=)`,
`expect_error(text)`, `expect_warning(text)` (the last warning embed sent, in the
warning colour, holds `text`), `expect_modal(title_contains=, field_labels=)`,
`expect_configuration_values(*values)` (manager summary),
`expect_persisted(db, collection, filter, subset)` /
`expect_not_persisted(...)` / `get_persisted(...)`; `scenario.attachment(name, on_message=None)`
reads back the bytes of the file `name` the current message (or `on_message`) carries, the
picture a member opens on it.

Introspection: `scenario.outputs` (normalized events), `scenario.transcript`,
`scenario.current_message` (the newest live message showing a component the bot
answers: a notice whose only buttons are links, such as a live notice's preview of
one message, opens a page and leaves the focus where it was, and so does a message
whose only buttons are its message actions, such as an error's Reportar o problema,
beside the screen; its `attachments`, the
files it carries now), `scenario.db`, `scenario.drawn` (every message state
the bot sent or edited, oldest first, a `Drawn(event, components, files, screen,
embeds)` each: its event of `outputs`, its components as the payload Discord
received, copied at that moment, with the custom ids and separators `outputs` leaves
out, the files the message carried then, by name, the `Screen` a Components V2 card
was drawn from (`views.Drawing` keeps it; None for any other view), and its embeds as
the payload Discord received (`embed.to_dict()`); what a contract
on Discord's own limits, a screen's exact layout or the picture of its step strip
reads), and three views of the
engine's state, read from the session store through the ids on screen:

- `scenario.session` — the `FormSession` in front of the admin: the one
  behind the current message, or the child it opened when that child shows
  a modal;
- `scenario.answers` — the raw answers of that session, by key;
- `scenario.rendered_summary`: every text the admin reads on the current screen (an
  embed's description and fields, or a Components V2 card's text displays), the text
  `expect_configuration_values` reads;
- `scenario.card_state` — the state the card on screen is drawn from,
  defaults included (empty when the current step is not a card);
- `scenario.sessions` — every session the runtime still holds, open or ended;
- `scenario.held_sessions` — the id of every session the bot keeps anything
  for, in the engine's store or in what the adapter holds beside it (a session
  one half forgot and the other kept leaks);
- `scenario.pending_modal` — the modal waiting for a submit, or None;
- `scenario.requests` — every call the bot made to Discord, oldest first, refused
  ones included, a `Request(api, uploads)` each: the API as `discord_refuses`
  names it (`original_response` too) and the names of the files it uploaded (an
  edit that keeps the message's files uploads none); a send answers with its
  message as the callback's `resource`, as discord.py 2.7 does;
- `scenario.live_messages` — every message still on screen, oldest first, and
  `scenario.alias(message)` — the name (`M1`, `M2`...) `outputs` gives it;
- `await scenario.fill_tokens(text)` — `text` with its `${...}` tokens filled
  as the form on screen fills its own copy (its answers, the server's name,
  prefix, language and time zone).

Assert on state through those, never by reaching into the store, `RUNTIME` or
discord.py yourself. What a test cannot say with the public actions and reads is
a new action of the driver, added in the same change.

## Flows: the steps tests share (`tests/behavioral/flows/`)

One module per command folder of `app/commands/` with a flow of its own
(`birthdays`, `block_links`, `kick`, `reaction_roles`, `report`, `roles`,
`stream_elements`, `twitch`, `welcome`, `youtube`, `youtube_live`) plus `common`: the
command's saved documents (`FORM`, `ENABLED`, `PAUSED`), its seeds (`seed`,
`seed_paused`, `seed_config`) and one function per intention that takes more
than a click (`open_card`, `pick_channel`, `submit_streamer`, `type_day`,
`two_panels`, `remove_item`). The golden drivers and every test import these
public names; `module_of(form)` gives the module of a form key. A helper two
test files need that is not a command's flow lives in `tests/helpers/` (the
loop ticks, the Components V2 limits, the activation records, the log
channels with their threads and a channel that refuses edits as Discord does past
its limit (30046, `refusing_edits`), a card's texts and a message's button
labels); a test module never imports another one.

## Locator semantics — what `click("...")` accepts

Resolution order: explicit `custom_id` → localized button label
(case-insensitive) → semantic alias. Every component the platform draws
carries a `k:<session>:<revision>:<action>[:<arg>]` id, and aliases resolve
to the `action[:arg]` part, so a target is locale-independent. An id a view
makes its own (`card_confirm:<view id>`, so two copies of the view never share
a click) is matched by the name before its view's id:

| Target | Resolves to |
|---|---|
| `continue` / `confirm` | the green confirm button (`confirm`) |
| `configure` | the intro's Configurar (`confirm`), never a card section's Configurar |
| `cancel` | `cancel` |
| `back` | `back`, `picker_back` |
| `done` | the card's Done (`done`) |
| `edit` / `add` / `remove` | the manager panel's Edit, Add, Remove |
| `pause` / `unpause` / `disable` | `lifecycle:<action>` |
| `help` / `preview` / `history` | `aside:<action>` |
| `customize:<section key>` / `reset:<section key>` | the button that opens or resets the card section with that key (`customize:exceptions`, `customize:streamer`); a refused modal step drawn as a one-field card is keyed by its step (`customize:link`). Never a position |
| `option:<label>` | an options-grid button by label, or the Choose beside the block option whose bold name is `<label>` (a single choice whose options each explain themselves) |
| `design:<value>` | the design gallery entry whose `value` is `<value>` |
| `section:<step_key>` | the manager panel section that edits `<step_key>` (they all share the "Edit" label) |

A button routed by its custom id alone (a message's Reportar o problema or
Permissões, the activation's Abrir painel do comando) is found by its label like any
other, and the click runs its own callback.

Unknown targets raise `LocatorError` listing everything clickable on
screen. For multi-selects, `select_option(..., target=...)` also accepts
the YAML select key (e.g. `allowed_chats`).

## Message lifecycle is modeled like discord.py's ViewStore

What a message shows is the snapshot taken when it was sent or edited
(`FakeMessage.registered_items`), not a view object's current children.
Five real behaviors fall out of that model:

- a click on a component whose message was replaced fails the scenario
  with the real `View interaction referencing unknown view for item ...`
  warning — the silent dead-button bug this catches offline
  (`tests/behavioral/regressions/test_panel.py`);
- on edits, an explicit `view=None` / `embed=None` REMOVES that field
  (`MISSING` semantics), while not passing it keeps what was there;
- a message sent as a Components V2 container refuses `content` and
  `embed` on edit with the real `50035` (`discord.HTTPException`), and
  keeps what it showed — the flag is fixed at send time, so the executor's
  send-then-delete replacement is exercised here exactly as on Discord;
- a followup send answers None, the message sent all the same, unless it is
  called with `wait=True`, as discord.py's `Webhook.send` does, so code that
  reads the message it sent (its id, its `delete`) fails offline as on Discord
  when it did not wait for it;
- a message carries the files it was sent with (`files`, `file`) as its
  `attachments` (`FakeAttachment(filename, data)`), kept by an edit that does not
  pass `attachments` and all replaced by one that does; a send or an edit whose
  view draws a picture from `attachment://<name>` the message would not carry is
  refused with `50035` and changes nothing, so a setup screen that loses the file
  of its step strip fails the scenario that drew it.

A modal is checked the same way when it is sent: one whose `Label` wraps a text
input that still carries a label of its own is refused with the real `50035`
("Cannot set label on a TextInput in a Label component", `refuse_labelled_inputs`
in `tests/mocks/discord.py`) and never opens, so the scenario finds no pending
modal.

Dispatch calls the clicked component's own `callback`, the way discord.py's
`ViewStore` does; every component the renderer draws routes that callback
to `Runtime.handle` with its `custom_id`, so the harness and production
share one path and the fakes never call an engine method directly.

## Configuration cards (Components V2)

Cards are LayoutViews; the transition to/from them is send + delete, which
the transcript shows as `followup_send` with `CV2` followed by `delete`.
Typical interaction:

```python
await scenario.click("customize:exceptions")                 # the section's own screen
await scenario.select_option("general", target="allowed_chats")
await scenario.go_back()                                     # back on the card
await scenario.click("customize:own_links")                  # the list's Add: its modal
await scenario.submit_modal({"Link ou site": "spam.com"})
await scenario.click("done")               # validates the card's `required` and advances
```

A failed validation (e.g. the `date` validator) answers with an error message of
its own below the card; assert it with `expect_error(...)`, which reads the
last error message sent, and retry by clicking the section again: its modal
opens with what was typed. A refused modal step becomes a one-field card with
what was typed; its Edit is `customize:<step key>`. Selections on a card are drafts
until Done, so `scenario.card_state` shows them right after the pick.

## Normalized output

One event per Discord API call (never coalesced), shape:

```python
{"seq": 6, "actor": "bot", "kind": "send|edit|defer|modal|followup_send|"
 "followup_edit|delete|edit_original|delete_original|channel_send",
 "message": "M3", "ephemeral": True, "step": "birthday_config",
 "embed": {"title", "description", "fields", "footer", "color", ...},
 "components": [...], "modal": {...}, "components_v2": True}
```

Unstable data never appears: message ids become `M1, M2, ...` aliases,
session-coded custom_ids are omitted, an id a view makes its own keeps only
its name, timestamps are dropped, URLs reduced to basenames. Two identical
runs produce identical `outputs` (enforced by `test_harness.py`). Assert on
the normalized dicts, with the `expect_*` helpers, or against a golden book
(below).

## Golden books

`tests/behavioral/golden/` pins what an admin sees on every canonical path
of every form, in one file per command: `tests/behavioral/golden/<form>.yml`.
The paths are the drivers registered with `@golden_path(form, name, locales)` in
`tests/behavioral/golden/paths/<form>.py`; the same module declares the book
with `golden_book(FORM, rendered=(<panel>, <review>))`. The books are the UX
contract of the platform (the header of `docs/ux-changes.md`): a change to what an
admin sees must be listed first in `docs/ux-changes.md`; a book that moves only
because the tests changed takes no row.

### What a book holds

- `screens`: every distinct screen once, by a name the recorder derives from the
  copy it opens with (`form.panel`, `link_settings`, `exceptions`); a screen close
  to another of its family is stored as `from: <base>` plus `changes` (`set`,
  `add`, `drop` at a path), always computed by the recorder, never written by
  hand, and named after the action that first showed it (`form.panel+pause`).
- `flows`: each path as `<name>.<locale>`, a list of steps, the user's action
  then one line per answer of the bot: `send M1 form.panel`, `delete M1`,
  `send M2 paused (delete_after 5)`.
- Every text is written as the copy key that wrote it, `⟨buttons.edit.label⟩`,
  or with the values the code filled in,
  `⟨commands.responses.paused.description: date=«<t:…:f>»; user=«<@555>»⟩`.
  `tests/behavioral/harness/copy_keys.py` watches the `i18n` reads, `Text.get`
  and the three fills (the token pass, an admin's `{name}` template through
  `tokens.templated`, a `string.Template`) while the path runs. A fill is
  written with every value the code passed, so both locales key alike; a value
  the code lowercased reads as its key, `⟨texts.months.may (lowercase)⟩`; a
  number the code wrote beside a copy word stays beside its key,
  `• ⟨texts.page⟩ 1 / 1`; the whitespace around a copy is layout. Markdown,
  emoji and the admin's own values stay as rendered. A reworded copy moves no
  book.
- The two screens named in `rendered`, the panel and the review (`form.panel`
  and `form.review`; StreamElements calls them `commands.panel` and
  `commands.confirm`), also keep their words in every locale a flow shows them
  in: on the base screen, or, for a locale that never shows the base (en-us
  reaches the panel only at the end of its setup), on the screen of that family
  it shows most. A fill that broke or a bad translation on the main screens
  fails in both languages; `test_every_form_keeps_the_words_of_its_panel_and_its_review`
  refuses a form that names fewer.
- One copy still reads as rendered words, since no seam the trace watches
  splits it: the welcome messages' default, one `;`-joined text the card
  draws as bullets.
- Component ids, `custom_id` and the harness's `step` field never enter a book
  (`INVISIBLE_FIELDS`): they are invisible to the user and the
  `k:<session>:<revision>:<action>` codec changes them on every render. Silent
  defers are dropped, transport is folded (`followup_edit` is an `edit`) and
  component defaults are filled in before recording or comparing, so a book
  describes what the admin sees, not how the adapter got there.

### Re-recording

- `pytest tests/behavioral/golden -q` replays every flow against its book.
- A change that moves screens re-records once, at the end of the change:
  `pytest tests/behavioral/golden --update-golden`. A book is written only when
  every flow of its form ran in that session, so never narrow the run with `-k`
  (the run fails naming the forms it could not write).
- Then read `git diff tests/behavioral/golden/` and confirm only the intended
  text or layout moved: a reworded copy moves only the words kept on the panel
  and the review, once per locale; a new button moves its screen once, plus the
  `changes` of the variants whose paths it shifts.

### Stories: the full payload of every golden screen

A book cannot see dividers, card accents, button emojis or select option
descriptions; a story can. `pytest tests/behavioral/golden --stories DIR` writes,
beside the usual check, every message state each flow draws to
`DIR/<form>/<path>.<locale>.json`: its components with every `custom_id` stripped,
its embeds, the name and SHA-256 of each file it carried, the screen the book names
for it, its form, path, locale and state number, the component and section kinds of
its `Screen` (`Screen.component`, the design catalog's component that drew it, and
`SectionView.kind` of each section of its cards; none of them, and no frame, for a
tree whose screen model names no component), the frame it sits in, every copy key it
draws and the
name Discord shows for each channel, role and member it mentions, as the harness's
server knows them. Keys are sorted, so two runs of one commit write the same bytes
(`test_stories_write_every_state_a_golden_path_draws_alike_on_every_run`). Each
state the admin reached by a click, a pick or a modal's submit says how in
`reached`: the action, the state that showed the control, the control's place in
that state's payload, the options picked or the fields typed. `--every-locale` runs
every path in both locales, writes each modal the flow opened as a state of its own
(its title and its components as Discord received them) and checks no book
(`test_a_paths_stories_hold_its_modals_and_the_control_that_reached_each_screen`):
the design site (`make docs`, `python -m scripts.keiko design serve`) takes its
stories that way, so every screen is drawn in Portuguese and in English, and "Jogar"
walks the moves `reached` records. Without it the states are the messages alone, so
a snapshot of an older tree is written as that tree writes it.

- `python -m scripts.keiko design snapshot DIR` writes this tree's stories, the
  golden screens' and the catalog's, into a new or empty DIR.
- `python -m scripts.keiko design diff REF` checks REF out in a temporary git
  worktree outside the repository, takes a snapshot of both trees and lists each story
  that moved (`changed`, `added`, `removed`, with the first JSON path that differs);
  it exits 0 when nothing moved and 1 otherwise. A REF whose story writer differs
  from this tree's gets this tree's harness files, so both sides are written alike;
  the component, kinds and frame are compared only when REF keeps the screen behind
  a card, and the catalog's stories only when REF has them. A story whose payload,
  files and copy are the same and whose component went from none to a name is
  listed apart as newly named and moves nothing. A refactor that must change
  nothing an admin sees ends with this at zero changes, besides the books.

### The catalog's stories: one per variant

The design page shows every variant of every component of `app/design/components/`
as a story, like a Storybook's: `tests/behavioral/stories/` walks the real flows to
each variant in both locales and shoots the states it ends on, each named
`<component>.<variant>[.<state>]`. A story is either a walk, registered with
`@walk(component, variant, form)` in `setup.py`, `panel.py` or `posted.py` (the
module of its component's area), or a golden screen it points at by its book name,
`golden(component, variant, form, path, screen)`, which runs the golden path as the
goldens do and shoots the first state the path's pt-br flow names `screen` (in
en-us too: the same walk). A walk drives the harness's public actions and shoots
with:

| Walk | Shoots |
|---|---|
| `walk.shoot(scenario, state, message=None)` | the newest state `scenario` drew, of `message` when given |
| `walk.shoot_screen(scenario, path, state, screen)` | the first state the book names `screen` on `path`'s pt-br flow |
| `walk.shoot_modal(scenario, state)` | the modal open now, which no drawn state holds |
| `walk.shoot_said(scenario, state)` | the newest plain line sent, with no card and no embed |

A variant no flow can reach is in `UNSHOWN` of `tests/behavioral/stories/__init__.py`
with its reason, and nowhere else (`test_every_variant_is_a_story_or_unshown_with_its_reason`).
A state drawn on a screen another component draws names the part it is about in
`PARTS`, by the words that part shows in each locale (a field's label, a list's title
and items), and the page outlines the run of the card that shows them; a state that
does not show the component at all (the panel a dialog opens from) says why in
`AWAY`. The page test pins it: every state outlines a part with its words, or is the
screen, the frame, the message or the modal of its component, or says why
(`test_every_variant_story_outlines_its_part_or_says_why_it_shows_more`).
`pytest tests/behavioral/stories --stories DIR` writes each story to
`DIR/catalog/<component>.<variant>.<locale>.json` (its states in the order shot, each
a story as above plus its `story` name and the `variant` it shows: component, variant,
state, the variant's `says`, its `part` words in that locale and why it is `away`)
and `DIR/unshown.json`; two runs write the same bytes
(`test_two_runs_of_the_stories_write_the_same_payloads`, `slow`). The catalog
contract (`tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`)
walks the stories too, so a component a story draws in both locales leaves its
`UNSHOWN`.

### Reading a failure

A flow that differs fails with `flow differs from book <path>` and, in order:

1. the flow's lines as a unified diff, book against run: a changed screen keeps
   its line with a `?` (`send M2 form.review?`), and an answer the book does not
   have, or one the run lost, is a lone `+` or `-` line (`+delete M1`);
2. for up to two screens, `screen '<name>' differs` and the JSON diff of the
   expected screen (its base plus its changes) against the run: a key, a style
   or a layout moved;
3. or `screen '<name>' renders other words` and the diff of its words, when the
   keys are the same but the words are not: a fill that broke or a translation
   that changed;
4. the run's transcript.

Adding a path: write the driver with `@golden_path(form, name, locales)` in the
form's module (a new form also calls `golden_book` with its panel and review),
run `pytest tests/behavioral/golden --update-golden` once, read the flow and the
screens it added, and commit the book with the driver. Seed documents through
`seed_document` in `tests/behavioral/flows/common.py`; it deep-copies, so one
path can never leak its edits into the next.

## Regression scenarios

A regression scenario follows `.claude/rules/bug-fix-protocol.md`, and its module carries
`@pytest.mark.regression` plus the relevant `@pytest.mark.shared_contract("<component>")`.

## Shared-component consumer contracts

`tests/behavioral/contracts/test_manager_form_consumers.py` parametrizes
the manager panel over representative real commands with documents in the
**real persisted shape** (the same shape the end-to-end scenarios assert
after the commit). When a new command adopts the manager with a
meaningfully new configuration shape, add one `pytest.param` — do not
write a command-specific test file.

## Extending the harness

- New component type on screen → teach `normalizer.normalize_item` and, if
  clickable, `locators` (keep both version-specific).
- A `DynamicItem` (a button Keiko routes by its custom id alone) is recorded as the
  component it wraps, its label and colour kept, and a click on it is named by its
  label in the transcript and the books.
- New semantic click target → add to `_ALIASES` and `_CODEC_TARGETS` in
  `locators.py`.
- New Discord API call → add to `FakeResponse`/`FakeFollowup` with the same
  strictness (precondition + `HarnessProtocolError` on misuse) and record
  a normalized event.
- Keep the harness generic: no `if command_key == ...` in harness code.

## Troubleshooting

- `HarnessProtocolError` — the adapter (or your scenario) used the
  interaction API out of order; this mirrors a real Discord constraint,
  so suspect a real bug before suspecting the harness.
- `LocatorError` — the target is not on screen; the error lists what is.
  Remember card transitions send and delete messages.
- Stray warnings about tasks — call `await scenario.finish()` at the end
  (the welcome previews render in the background).
- YAML edits not picked up — the registry compiles each form once per
  process; that is production behavior, not a harness bug.
- The runtime is reset between tests by an autouse fixture
  (`RUNTIME.reset()`), so a session from one test never survives into the
  next.
