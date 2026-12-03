# Keiko form configuration reference

The map of the form engine (`app/forms/`): what a form declaration may say,
how the engine turns it into screens, where each extension point lives, and
what it takes to add a form. Read it before touching a YAML form, a step
type, a feature module or the Discord adapter. The contract it documents is
`docs/form-platform-architecture-review.md` (Part II prevails); the UX the
engine must reproduce is pinned by the golden transcripts
(`docs/form-scenario-testing.md`).

Core principle, unchanged:

> **Python implements reusable capabilities. YAML combines those capabilities
> to create commands, forms, and interaction flows.**

## 1. Overview

A form is a short, guided session of one admin. The forms themselves live
with their commands: each command with a form keeps it as the `form.yml` in its
folder (`app/commands/<command>/`), beside its copy in `copy.yml`, with its `FEATURE`
at the end of its `service.py` when it needs a feature module of its own, declared
in its `Command` (`app/core/commands.py`); the registry finds the `form.yml` beside
the package (`form_file(key)`), and the engine reaches both only through it. The two
files are the two halves of the document a command made from data will store
(`{copy, form}`), so the two share one format and one validator.
The engine splits a session in layers with a fixed dependency direction
(features depend on the engine; the adapter depends on the engine and the
features; the engine depends on nothing internal but itself, `app/constants.py`,
the pure calendar `app/core/calendar.py`, the pure registry `app/core/commands.py`,
the `when` grammar and its evaluator `app/core/conditions.py`, the leading emoji of
a label `app/core/emoji.py`, the facts and the context `app/core/facts.py`, the
design catalog `app/core/design.py` and its text roles `app/core/markdown.py`, and
the copy loader `app/core/i18n.py`, through which it
reads a shared block's overrides (`block_texts` in `app/forms/form/copy.py`; the
removal question)):

| Layer | Package | Owns |
|---|---|---|
| What a form declares | `app/forms/form/form_yaml.py`, `app/forms/vocabulary.yml` | the typed schema the YAML is written in, the compiler, the registry and the source of definitions; the shared vocabulary every form reads its fallbacks and its `${ref.<name>}` texts from (3.5) |
| The engine | `app/forms/form/` | the frozen session and its store (`form_state.py`), events (`events.py`), effects (`effects.py`), the screen model (`components.py`), the form: navigation and what each click does in a form, decided by `decide` (`form.py`), and the manager: the panel over a saved document, decided by its own `decide` (`manager.py`), which opens the form as a child session and which the form never imports |
| Actions and responses | `app/forms/form/actions/`, `app/forms/form/responses/` | one render and parse pair per step `type`; a response saved, validated, transformed, styled and summarised |
| Features | `app/forms/features/`, and the `FEATURE` at the end of a command's `service.py` | the `FeatureModule` contract, `GenericCogFeature`, `feature_for` and the subscription base Twitch and YouTube share; a command's own module turns answers into its document and back, commits, and adds side actions |
| Discord | `app/forms/discord/` | where sessions open and every click lands (`callbacks.py`), the description turned into Discord (`views.py`), the message replaced (`transitions.py`), click to event and the `custom_id` codec (`interactions.py`), observability (`observability.py`) |

Only the adapter imports `discord`. Nothing in `app/forms/` names a command
key, blocks the event loop, or reaches another feature's document; those
lines are enforced by `tests/forms/test_boundary.py` and, for the key literals,
`tests/test_structure.py`.

## 2. Load and execution path

1. A command's slash command (`app/commands/<command>/cog.py`) calls
   `open_feature(interaction, key)`
   (`app/forms/discord/callbacks.py`). The `/setup` buttons reach
   the same function through `run_feature_command`, beside it
   (`app.forms`), each caller passing its source.
2. `Runtime.open_feature` asks the feature module (`feature_for(key)`,
   `app/forms/features/__init__.py`, which reads the `feature` of
   `command_for(key)` in the registry) to `open` the guild: it answers with the
   saved document, or nothing. Nothing saved opens a `Setup` session, which
   the form engine decides; a document opens a `Manage` session over the
   manager panel, which the manager decides (`Runtime._decide` routes a
   session by its mode, and nothing else does).
3. The definition comes from the definition registry (`registry.get(key)`),
   which compiles the command's `app/commands/<command>/form.yml` once per
   process through
   `compile_form` (`app/forms/form/form_yaml.py`). A definition that
   does not compile raises `CompileError` naming the form, the step, the
   field and the reason; it never reaches an admin.
4. Every interaction on a form message carries a `custom_id` of the shape
   `k:<session>:<revision>:<action>[:<arg>]` (`interactions.py`); the same action
   drawn twice on one message (a review or a panel where several headings each Edit
   the same card) reads `<revision>.<n>` on its copies, since Discord refuses a
   message that repeats a custom id (`views.Ids`; the test doubles refuse it too,
   `refuse_duplicate_custom_ids` in `tests/mocks/discord.py`). The adapter decodes
   it, takes the session's `asyncio.Lock`, turns the interaction into an
   event (`interactions.to_event`), and when a submitted modal's validator
   declares an `external:<service>` need (`lookups.lookup_for`, for a text step
   or a card section; `lookups.py` stands apart from `validations.py` because it
   reads the steps from `form.py` and `form_yaml.py`, and both import
   `validations`) defers the interaction and runs the feature's `prefetch`,
   then calls `decide(definition, session, event, context)`, or
   `manager.decide(definition, session, event, context, panel)` for a manage
   session. `Context` (`app/forms/form/actions/action.py`) is the one
   context of both: the adapter fills what it prefetched, the engine fills the
   definition, the steps in play, the locale and the scope.
5. `decide` is pure: it returns a `Decision` with the next session, the
   effects to run in order, the rules it evaluated and the analytics events
   to emit. The adapter stores the session (`put` bumps the revision;
   `remember` records a rejected event without bumping it), emits the
   analytics, logs one line, and the `Executor` runs the effects on Discord.
6. `Commit` hands the feature module the payload of the session (`commit(kind,
   payload, context)`); the outcome comes back to `decide` as
   `CommitSucceeded` or `CommitFailed`, and `Finalize(kind)` closes the
   message with the matching `commands.responses.<kind>` copy. A
   change saved from the manager panel (an item added, edited or removed, a
   card or a step edited) closes nothing: the adapter reads the feature again
   (`Runtime._reopen`) and the manager draws the panel over what is saved now,
   on the message the admin was using (`Manager.commit_and_return`); the page
   turned to is kept, the screen of an item a search found goes back to the
   panel, and a heading's own screen the admin came from is drawn again. The
   panel drawn right after an edit (`edit`, `edit_item`) says once, under its
   description, which settings changed (`texts.panel_saved`, `$setting`): the
   names `changed_names` finds by comparing what was saved with the stored
   document, else the name of what the edit opened (`edited_name`, kept on
   `FormSession.editing`); the next drawing drops it.
   Pause and Unpause save the same way, in one click with no question: the
   panel is drawn again with the feature's new state (its title's "(Pausado)",
   its Despausar), and `Announce(kind)` sends `commands.responses.paused` or
   `unpaused` beside it on an ephemeral message that removes itself after
   `ViewConstants.ACTION_NOTICE_SECONDS`. The panel's grey Desativar, beside
   Pause, asks first on a red question, on every panel the same
   (`delete_screen` in `form.py`: the command by name, that everything set up
   is deleted, that turning it on again starts from scratch and, while the
   feature is on, the pause it could take instead; Desativar e apagar,
   `confirm_lifecycle:disable`, red, then, while the feature is on, Pausar,
   `lifecycle:pause`, which pauses it and draws the panel again as the panel's
   own Pausar does, then Voltar, which draws the panel again;
   `test_every_panels_disable_question_offers_the_pause_while_it_is_on`). Only
   the setup, that delete and a commit that fails end with `Finalize`, whose
   card is drawn over the screen it ends, an edit of that message when the
   screen is a card (every screen of a setup and of a panel), a new message
   sent before the old one goes only when the flavour changes
   (`Executor._final`). Every setup ends with `Finalize("enabled")`: the
   summary becomes the activation card, whose one control is
   a grey "Abrir painel do comando" (`buttons.open_panel`, `views.panel_button`,
   the route of the expired message's Abrir de novo, so it opens the command's
   panel after a restart too, counted under the source `activation_button`),
   and nothing follows it: no panel is sent by itself (step 52 round 4, an
   automatic panel read like one more step), the button is the way to it
   (`tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`);
   a setup opened with an `ending` (item 7) sends its activation card with no
   control, since the screen the ending draws already opens the panel (step 52
   round 8). A setup's save that leaves questions (`CommitResult.asks`) asks them first,
   one after the other, over the summary's own message (`Runtime._ask_next`,
   `transitions.draw_over`), each a card with its yes in blue and its later in
   grey (its Response block's `answers`); the session stays committing
   meanwhile, and once the last one is answered (or waited past
   `ViewConstants.SHORT_TIMEOUT_SECONDS`, a later for it and the ones after it)
   the adapter applies the save's `CommitSucceeded` there (`Runtime._settle`):
   that message turns into the activation, and only then does each yes run its
   aside's `job` (`AsideAction.job`, the same work as its panel handler, which
   returns a `JobDone`: the clause saying what it did, or the line saying it
   failed and how to try again), in the order asked, edited in place with its
   button as each job ends (`transitions.tell_done`, the card's `Closing` drawn
   again): the activation's sentence ends with the clauses, each said once ("...
   a pedido de @bia! Os cargos foram sincronizados também! 🚀", the override of
   `commands.responses.enabled` on `global.facts.jobs_done`; step 52 round 5,
   v33), and a failure is a line of its own above the footer; a job that raises
   is logged and told with `texts.job_failed`, and an aside with no job runs its
   handler, which tells on a message of its own. One message, from the summary to
   the end (`test_the_questions_a_setup_leaves_are_asked_in_turn_on_its_own_message`).
7. The caller of `open_feature(interaction, key, source=None, ending=None)`
   (also `run_feature_command(interaction, command_key, source, ending=)`)
   may hand an `ending` with the open, and the platform never learns who it
   is: no source string, command or screen is named under `app/forms/`
   (`test_the_platform_never_names_the_screen_that_opened_it`).
   `ending: Ending` (`Callable[[str], Awaitable[discord.ui.LayoutView]]`,
   `app/forms/discord/transitions.py`) is kept on the adapter `Session` and
   called with how the feature ended, `enabled` or `disabled`.
   A setup opened with one starts on the message the click came from (its
   `Surface` is that message, so the first screen edits it or replaces it
   when the flavour changes), and once saved its `Finalize("enabled")` draws
   the view `ending("enabled")` returns on the setup's message
   (`Executor.hand_back`) and sends the activation card on an ephemeral
   message of its own, where each job's clause is told (`Surface.closing_id`,
   `tell_done`). A manager opened with one draws its panel over the message
   the click came from too (step 52 round 8: `/configurar`'s Gerenciar keeps
   one message), and its Desativar e apagar does the same with
   `ending("disabled")` and the deactivation card (step 52 round 7). Every
   event, the story and the audit record are the ones a session without an
   ending writes. `/configurar` passes one from its feature buttons, to end on
   the category page the feature was opened from, saying once that it was
   turned on or off
   (`tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`). Pause,
   unpause and disable run only from the panel.
8. The same caller may hand a `back` (`open_feature(..., back=None)`, also
   `run_feature_command(..., back=)`), a `Back` (`Callable[[], Awaitable[...]]`), kept on the
   adapter `Session` beside the ending. A setup or a manager opened with one
   also starts on the message the click came from, and the
   adapter tells the engine so (`Context.back_to_opener`); the engine then
   draws the first screen of the setup (`Form.returns_to_opener`: the first
   allowed step) with its grey Back, and that Back, which has no previous
   step to land on, closes the session as a discard (`_back_to_opener`):
   `setup.discarded`, `Status.CANCELLED`, the discarded story, no keep or
   discard question, and `ReturnToOpener` in place of `Finalize("discarded")`,
   which the `Executor` runs by drawing the view `back` returns on the
   setup's message (`Executor.return_to_opener`, through `hand_back`). Every
   later screen keeps its own Back, and no screen of a setup or of a child
   session has a Cancel (3.6).
   A manager opened with one ends its panel's row with a grey Back
   (`Manager.panel_screen`, after Ajuda: a view's own actions come before Back,
   and the panel has no Cancel), which closes the session quietly
   (`Status.CANCELLED`, or `COMPLETED` once it saved a change, the story ending
   as its last saved change or discarded) with the same `ReturnToOpener`; the
   panel's own screens keep their Voltar to the panel, and a manager opened by
   its own command draws no Back (step 52 round 8).
   `/configurar` passes one from its feature buttons, back to the category
   page and the page number the admin came from
   (`tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`).

## 3. The definition schema

`app/forms/form/form_yaml.py` is the whole vocabulary, and the YAML is
written in it: pydantic models that refuse an unknown field at every level
(`extra="forbid"`), carry both locales for every piece of copy, and are frozen
once built. What an author writes is the model's field name, in `snake_case`:
there is no alias layer, no legacy spelling and no node rebuilt from the keys
it knows. The compiler writes out the shared texts and fallbacks (3.5) and
validates the result, so the names below are both the YAML and the model.
Every field carries a `description` (what it makes the bot do), and a field
only one form writes says which case it serves; a field lives only on the
step types and section types that read it. A mapping whose keys the author
chooses (a card's `defaults`, a preview's `tokens`, `lookup_answers`, a
validator's `params`, a fill's `tokens`, the root `groups`, the vocabulary's
`texts`) is typed `Open[T]` (`app/core/commands.py`), `T` being what each
child must be; in a file it comes after the closed fields of its block,
preceded by one `# open: <keys> -> <child>` line, the text the field declares
in its schema (`json_schema_extra["open"]`). Every key of a `form.yml` and of the
vocabulary, with its type, default, description and an example from the real
files, is in the generated reference `docs/yaml-reference.html` (`make docs`
after a change; code-style rule 27).

The root of a form.yml is closed: `version` (the definition version a
session is pinned to, `1` today), `steps`, and `groups` (3.4). The form's
key is its command's folder, never a field.

### 3.1 Common to every step

| Field | Meaning |
|---|---|
| `type` | the step type (3.2), the discriminator of the step: each type declares only the fields it reads |
| `key` | the answer key this step produces |
| `title`, `description`, `footer` | copy in `en-us` and `pt-br`, or a `${ref.<name>}` of the shared vocabulary (3.5); a step without `footer` reads the bug-report line and `footer: null` draws none, and a review without `title` or `description` and a top-level card without `title` read theirs from the fallbacks (3.5); `description` accepts `${answer.<key>:<format>\|<fallback>}` tokens (the format and the fallback each optional) resolved from the answers of an earlier step or of the step itself (inside a card section, from the card's own draft first; the compiler refuses a key no such step produces, the way it refuses a `when` on one, and a format it does not know), where the format is `host` or any value format of this section, by its `snake_case` name (`${answer.default_roles:role\|Empty}` reads `<@&1>, <@&2>`, `${answer.date:month_day}` reads `May 12`), `${plural.<key>\|<one>\|<many>}` tokens, which read the second text only while the answer holds more than one value and the first otherwise, none included, counted from the card's own draft first like `${answer...}` (`${plural.default_roles\|Role to give these members\|Roles to give these members}`), and `${context.<name>}` tokens, each an entry the `context:` of `app/core/global.yml` declares (the compiler refuses any other, naming the form, the step, the text and the closest entry): `${context.commands.<key>}` (a command's slash command, `/setup` or `/configurar`) and `${context.groups.<group>}` (a parent group's, `/moderations`) are written in at load, in each locale, and the adapter fills the rest: `server_name`, `prefix` (the server's chat prefix), `server_language` (`pt-br` or `en-us`), `server_timezone` (an IANA zone), all three read once per opened feature from the server's `settings`, `command` (the feature's slash command in the server's language, without the `/`) and every value the feature's `open` returned in `Opened.values` (`members_count`, `bots_count` for default roles); trailing whitespace is dropped, so a YAML block text adds no blank line |
| `emoji` | the step's emoji: it leads the step's title, and on summaries and the manager panel each line the step owns (a card section's or a select's `emoji` wins for its keys, the frisbee stands in when nothing is declared); on a card it also leads the header's title and the card's group |

Every step between the intro and the review (`ContentStep`: text,
single_choice, card, list) also declares:

| Field | Meaning |
|---|---|
| `appears_in` | `everywhere` (the default) or `panel`: `panel` keeps the step out of the setup (and its dry run): the setup walks past it, its intro does not list it, and its review neither lists it nor offers Add for it; the step stays in the definition, so the panel lists and edits it and the saved document keeps its key (the birthday list is filled from the panel after saving); `setup` is refused at compile, since the panel edits every step |
| `when` | the step is shown only while the rule holds (section 4) |
| `overrides` | texts that replace the step's own while their rule holds, each `{when, title, description}` writing one or both (an item that writes neither is refused); the first item whose rule holds wins and replaces only the texts it writes, the step's own stay for the rest (`overridden_text` in `form_yaml.py`, over `winner` in `app/core/conditions.py`), the same rule a copy block's `overrides` follow. A description is chosen before the step is answered, so the compiler checks the rule of an item that writes one, and of every item before it, against the answers before the step; an item after the last one that writes a description is checked against the answers saved so far (this step's included): the title on the step's screen, its panel and review rows, the heading of a group it does not share, and the edit and remove pickers ("#1") follow the item in force |

A value format (a text or single-choice step's `format`, a card field's, a
modal_input section's, a preview token's `format`) is one of `channel`,
`role`, `user`, `bullet`, `code_block`, `numbered`, `code`, `boolean`,
`customized`, `month_day`, `time_span` (a stored span such as `P5M` read as
"5 meses" or "1 week", `stored_span_label` in `app/core/calendar.py`); several
values read as Markdown bullets (`- item`,
`` - `item` `` for `code`, `1. item` for `numbered`), except `code_block`, the
format of message texts (the Twitch, YouTube and welcome messages), which reads
several values as `• ` lines inside one code block and one value quoted, every line
of it, as a message to the member reads (step 52 round 6, v40); a list reads in the
`composition` style its type gives it. A saved document keeps the style
spellings released versions wrote in its `{style, values}` envelopes:
`code_block` is saved as `code-block`, `month_day` as `mm_dd` and `customized`
as `boolean-mode` (`stored_style` in `app/forms/form/responses/styles.py`), and
a list as `composition`. A saved value reads in the format the definition
declares for its key (a card field, a select, an item's step), the style stored
beside it being the fallback, so a document saved under an older style reads as
the form says today.

### 3.2 Step types

| `type` | Model | What it renders |
|---|---|---|
| `intro` | `IntroStep` | the first screen: the setup frame alone (3.6), its title and `description` saying what the feature does, then Confirm; `media` is a picture or GIF of the feature at work drawn under the description and the step strip and sent as one of the message's files (3.6): a file under `app/assets/`, or the name its locale files share (`intros/<command>.gif` for `intros/<command>.pt-br.gif` and `intros/<command>.en-us.gif`), the session's locale drawn and the Portuguese file when that locale has none (`IntroStep.media_path`, resolved when the form compiles, refused when a locale has no file); every intro shows its command's GIF, one per locale, under `app/assets/intros/` (drawn offline from the prints renderer's chat scenes; the generators stay outside the repo, code-style rule 9); `thumbnail` (`default`, `nerd` or `cake`, the `pictures` of `app/design/tokens.yml`; `default` when left out) is the picture beside the title of every setup screen; `panel: {description}` is the manager panel's intro, written as what the feature is doing (falls back to `description`) |
| `text` | `TextStep` | a card of one item whose button opens a modal with one text input, always required (its `description` under the item's label, or, with `subtitle: true`, its title and description as the screen's subtitle; `label`, the title when left out, `placeholder`, `max_length`, `normalize: {name}`: a registered input normalizer such as `handle`, no spaces around, no leading @, lower case, or `lowercase`; `validation`, `transform`, `format`); `lookup_answers` keeps named values of the lookup its modal ran (`answer_key: service.field`) as hidden answers a later description reads with `${answer.answer_key\|fallback}`, never listed and never saved; `image` names one of them that holds the picture of this step's value (the StreamElements streamer's avatar) and `about: {link}` the one of its page: the step, the review and the panel draw the picture beside the value, the page's link and a line asking to check the picture (never the account's bio), the button on a row under them ("A looked-up value's picture"); the compiler refuses a key the step does not look up |
| `single_choice` | `SingleChoiceStep` | one button per `options` entry (`label`, `value`, `style` (the button's colour), `description`), or, when every option declares a `description`, one block per option, its label in bold over its sentence with a Choose beside it (`Choice.button_label`, block links' "Qual o alcance da regra?", step 52 round 8), the chosen option's reading Chosen, blue (`Choice.chosen_label`, `buttons.chosen`, `block_labels` in `actions/action.py`; round 13), the others Choose in their `style`, grey by default; `required` refuses Confirm with nothing chosen; a press answers the option's value, typed as the option declares it; summaries show the chosen option's label unless the step declares a `format` |
| `card` | `CardStep` | a Components V2 card whose sections each edit part of the answer (3.3) |
| `list` | `ListStep` | a list of items, each built by a child session over `steps` (3.4) |
| `review` | `ReviewStep` | the last screen: a card with the manager panel's blocks, each with its Edit (returning to the review), and Preview, Confirm and Back below; it heads the setup frame with `## ✅ Tudo certo?` (`texts.setup_frame.review_title`) over its `description`, the summary that names the feature it turns on in bold (`fallbacks.review_description`, `$feature`), and draws no subtitle; its `title` is the intro's (the feature's emoji and name, the heading no block repeats), both optional and filled by the defaults of 3.5, so a review writes its description only to say something else (StreamElements explains its prefix); a list the card draws carries its own Add, Remove and per-item Preview (3.4), so Add and Remove stay below only for a list the card does not draw, and Preview below only while no item previews itself; `preview: true` adds the Preview aside; Confirm, once the setup is saved (and the questions its save leaves are answered, 2), turns the summary into the activation card, "🎉 Funcionalidade ativada com sucesso!", which stays in the chat as the record of the activation, its one control a grey "Abrir painel do comando" unless an opener's `ending` took the setup back; no panel is sent by itself (`tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`); `lines` (each `emoji`, `label`, `answer`) adds one block of lines read from answers the document never keeps, such as a lookup's counts (StreamElements' "Comandos carregados", "Alguns deles", "Versão do Keiko"), drawn after the settings, a divider apart from the step they were looked up for, and skipped while their value is empty; `info` (both locales, tokens resolved like `description`), which `overrides` (each `{when, info}`, its rule over the form's answers, the first that holds winning) replaces while a setting makes it untrue (the birthdays' note names `/aniversário` only while self sign-up is open), is a note that closes the card, drawn after every block and right above the footer, as loose text with no heading: the panel's closing paragraph (`Panel.info`, the one default roles fills with the roles it can no longer assign), for what the admin should read last, after the settings (the birthdays: where the list is filled once the setup is saved); the card's own picture is always Keiko's, and a text step's picture (`image`) is drawn beside its value, its page's link and the line asking to check the picture, its Edit on a row under them; `required: {all, any}` is the card's own rule read across the form's steps when Confirm is pressed (`parse` in `app/forms/form/actions/resume.py`, over `unfilled` of the card): while a key of `all` is empty, or every key of `any`, Confirm saves nothing and answers with the card's own refusals, `required_fields` naming the labels or `fill_one_field`, on a message of its own, and the review stays; a key of a step or a card section its rule hides, or of a step only the panel shows, never counts, and the compiler refuses a key no earlier step produces; it is checked at the setup's review, and the manager holds it on the panel too: an Edit, or a Remove of list items, that would leave it unmet saves nothing, draws the panel again and answers on a message of its own, the warning embed `commands.responses.keep_one_field` ("⚠️ Deixei como estava", the labels of `any`, a `Refusal` with `warning` drawn as `Warn`) or the error `required_fields` (`kept` in `resume.py`, `Manager.refused_by_rule`; no form declares one today: a setting a setup needs is its card's `required`, as auto roles' member roles are, `tests/behavioral/scenarios/test_roles_flow.py`) |

Native pick steps, file and design steps of their own are gone: a card's
`channel_select`, `user_select`, `selects`, `file_upload` and `design_select`
sections (3.3) are where those picks live.

### 3.3 Cards

A `CardStep` declares `sections`, each with its `type` first (the
discriminator: each type declares only the fields it reads), `key`, `emoji`,
`label`, `description` (a few lines drawn under the section's heading, in the
same text as the heading and the section's lines, with `${answer...}` and
`${context...}` resolved: what the admin needs while editing that part, such as
the variables a messages section accepts), `keys` (the state keys the section
owns: `value`, `mode`, `title`, `description`, `image`), `image` (a state key or
a `lookup_answers` key of the card that holds the picture of the section's value,
such as the streamer's avatar; the compiler refuses a key the card never holds),
`about: {link}` (the key of the account's page, drawn beside the picture over a line
asking to check it: see "A looked-up value's picture" below; the compiler
refuses `about` without `image`), a `when` rule, and `appears_in`: `everywhere` (the
default), `setup` for a section drawn only while the feature has nothing saved
(the setup and the edits from its review), never on the manager's edits, or
`panel` for one drawn only once something is saved. Then by type:
`button: {label}`, the button that opens a `title_content`, `file_upload`,
`modal_input` or `group` section (Edit when left out);
`screen: {title, description}`, the title and the intro of the section's own
screen, for every type that has one (`channel_select`, `multi_select`, `selects`,
`group`; its label and no intro when left out), drawn on that screen whatever the
type; `placeholder`, the hint of the select a `value_select`, `multi_select` or
`design_select` section draws on the card (a `multi_select`'s screen title, or the
label, when left out). A section's value format is its type's (a channel, a member, a yes or
no, a bulleted list); a `modal_input` declares a `format` of its own, and a
`multi_select` may read its values in code (`format: code`), and the review and the panel read its values by their options' names (YouTube, not `youtube.com`; `PanelRow.names`).

`required: {all, any, overrides}` names the state keys Done insists on: every key
of `all`, and at least one key of `any` (refused with the `fill_one_field` error),
a list a section of the card draws by the list's key; each item of `overrides`
(`{when, all, any}`, its rule over the card's state) replaces `all` and `any`
while its rule holds, the first that holds winning (block links requires its
blocked links only in "Bloquear alguns"); `defaults` seeds the state (the compiler
refuses a key the card does not hold); `default_overrides` (each `{when, defaults}`,
its rule over the card's state) makes a default follow that state: the first item whose
rule holds seeds its defaults in place of the card's own, and a change that makes
another default win replaces a key still holding the default it had, never a value the
admin wrote (`default_of` and `following_defaults` of `CardStep`, `initial_state` and
`draft` in `configuration_card.py`; the compiler refuses a rule on a key the card does
not hold and a key with no default of the card's own to replace; Cargos por Reação's
menu text per kind, step 52 round 10, `test_the_menus_default_text_follows_its_kind_and_a_written_one_stays`); `subtitle: true` draws the card's `title`
followed by its `emoji`, over its `description`, as its subtitle inside the setup
frame (3.6), whose picture is the intro's `thumbnail`: only for a card that is one
group among several (block links' general settings); a card that is one single
configuration declares none and writes no `description`, its items right under the
frame; `optionals_page: true` puts the sections that can stay empty on a page of
their own after Next (3.6), and a card without it keeps every section on itself;
`fields` declares how summaries show each persisted key (its
`label` and `format` are the ones of the section, select or input that owns the
key when left out, and a field no section owns, such as the date a transform
writes, writes its own `label` and an `emoji` to lead its line), and `transform`
names a registered transform. A card among the form's own steps may leave its
`title` out and read the intro's (3.5); a card inside a list writes its own.
`preview` puts a grey Preview button first under the card, before Next (or the
green Confirm of an edit that saves) and Back, on a setup's step as on release/v1
(the notices and the welcome card), as it leads the review's buttons: `preview: true` on a card whose
preview waits for nothing and fills no token, and the object
`{required, error, tokens}` only when it waits on keys or fills tokens
(`preview: {}` is refused). Its `required`, the same
`{all, any}` as the card's own, names the state keys the preview is drawn from:
while one key of `all` is empty, or every key of `any` (a hidden one never
counts), Preview draws nothing and answers with its `error` block
(`<key>.ui.errors.<name>`) on a message of its own, Keiko's yellow warning card:
the block's title under ⚠️, its message, a divider and the report line
(`ShowError` with `warning`, `response_error_card(warning=True)`; step 52 round 6),
and the card stays as it was; the Twitch and YouTube
cards require the streamer and the youtuber
(`tests/behavioral/regressions/test_card.py`).
The compiler refuses a `required` without an `error`, an `error` without a
`required`, and a key the card does not hold. Its `tokens` declares the
`{name}` placeholders of the card's previews (`{answer, format}`, or
`{context: server_name}`), read from the card's own draft first; an answer the
card's `transform` derives (the birthday's `date`, from its month and day) is
read as the transform will save it from the draft, so the preview shows it
before Done and follows a new month at once
(`tests/behavioral/regressions/test_birthdays.py`). A list item's
Preview (`aside:preview:<key>$<index>`) runs over an item Done already
accepted, so it never asks.
Done reads Avançar / Next while another screen follows it (the setup and its
summary, an edit from the summary) and Confirmar / Confirm when it saves a
saved feature with nothing after it (an edit or an item from the panel); the
form tells the card through `Context.done_saves`.
Every section that picks draws its control on the card itself, under its
lines, in place of a button that would open a screen of its own (the section
kind's `controls`): a channel select, a member select, a select of the declared
options (each option's `description` under its label), a select of several
options, the native selects of a `selects` section, a select of the designs,
and a select of Sim / Não for a yes or no (a `value_select` of two options;
Discord's radio group only lives inside a modal). A section's picture is
drawn under its lines, or under its select when the section draws no lines (a
banner, an uploaded image); a picked member's picture (a section kind that declares
`portrait`) is not drawn on a step: small beside a short label it left a hole above
the button or the select under it (the owner's round 2 marks of step 52, t20 and
t26). A looked-up value's picture is drawn filled, as "A looked-up value's picture"
below says. A section
whose modal types one value (`inputs()` of one: the streamer, the youtuber, the
response when blocking, the time role's time, the birthday's day) draws its one
button beside its lines (`SectionView.beside`), in the slot the picture took; every
other section keeps its buttons under its lines. A field that can stay empty
(`can_stay_empty` in `form_yaml.py`) reads "(opcional)" after its label
(`texts.setup_frame.optional_mark`, `marked_optional`) on a card with no optionals
page, and so does its line on the review (`marked_optional_keys`, `PanelRow.mark`,
outside the bold: `🤖 **Cargos para bots** (opcional): @Bots`; step 52 round 5),
never on the panel; a card with one gathers such fields on that page instead.

**What can stay empty, and what cannot.** A setup marks a field that can stay empty
(not required, no default) in one of two ways, never both on one card:

- an optionals screen, opted in per card with `optionals_page: true`: the essentials
  screen keeps every required field and every field with a default, and the screen
  after Next gathers the ones that can stay empty under "Configurações Opcionais 🔘",
  each with a grey Configurar. Use it when a card has several such fields that would
  bury the essentials (Bloqueio de Links today, XP later);
- "(opcional)" after the label, the default of a card without that screen, with no
  YAML to write. Use it when the card is short and only a field or two can stay
  empty. Today only Cargos Automáticos shows it (its bots' roles and its roles by
  time).

Independent of both, an asterisk marks a required field only while it is empty
(`_required_mark`, `texts.setup_frame.required_mark`, `📺 **Canal de Texto \***`), on
either kind of card; it goes away once the field holds a value, and a field required
under a condition (`required: {when}`) carries it only while the condition holds. Next
refuses an empty required field on its own step. A pick on the card
is a `Drafted` change of that section's key, the way a select reports it (only a
`single_choice` step's buttons report `set:<key>=<value>`); the card is drawn
again with the new draft. A section typed in a modal (`title_content`, `file_upload`,
`modal_input`) keeps the button that opens it, a `list` keeps its Add and
Remove, and a `group` keeps the button that opens its screen. The screen a section's button opened (`press`) stays only for an
`edit: field` part edit, which opens that one section from the panel or the
review: the channel select, the role selects, the design gallery with every
banner drawn, each on the value saved (`test_a_part_edit_picker_opens_on_the_saved_value`).
A section with no `press` (`value_select`, `user_select`) has no screen of its own: its
part edit draws the card again, its select on the value saved, and the pick saves
(`_open_section` draws the card when the press brings neither a screen nor a change;
`test_a_part_edit_of_a_select_drawn_on_the_card_opens_the_card_on_the_saved_value`).

| `type` | Section model | What the admin does |
|---|---|---|
| `title_content` | `TitleContentSection` | keeps the default title and body or types both in the `modal` (`labels: {title, description}` names its two inputs, and its `normalize: {name}` runs over both as they are saved); `default` names the copy block they are read from, the `title` and `description` the command posts while nobody customized them (`reminders_birthday.ui.announcement.defaults`), so the card, its modal and what the members get say one text |
| `file_upload` | `FileUploadSection` | keeps the default image or uploads one; without a `mode` in its `keys` it only holds the uploaded image, and counts as set once it has one; `validation: {name: image}` checks the file Discord describes (its size, its pixels and its type, against the banner's own bounds in `DBConfigs`) before anything downloads it: a file it refuses is never re-uploaded to the dump channel, the card stays as it was and `errors.image_not_accepted` is told on a message of its own (the welcome banner and the birthday member's picture; `tests/behavioral/scenarios/test_birthdays_flow.py` and `tests/behavioral/scenarios/test_welcome_flow.py`) |
| `channel_select` | `ChannelSelectSection` | picks one channel on a native select drawn on the card |
| `user_select` | `UserSelectSection` | picks one member on a native member select drawn on the card, the member quoted under its label like any value (`> @marina`, or the empty value; step 52 round 4, BW-3); `avatar: true` marks the picked member as pictured, their picture read from the server the session runs in (`Context.member_pictures`, which the adapter fills from the guild's members), though a step draws no person's picture since step 52 round 3; a list whose `unique.key` is such a section's is keyed by a member (the birthday's member) |
| `value_select` | `ValueSelectSection` | picks one of the declared `options` on a select drawn on the card (its `placeholder`), keeping the option's declared value (a number stays a number); each of its `dependents` (`{key, validation}`) clears that key when its validator rejects it with the new value (a day the new month does not have) |
| `modal_input` | `ModalInputSection` | types in the `modal`, among its `inputs`: an input with a `key` writes that key, inputs without one are joined with `;` into the section's `keys.value` (the shape services split, through `split_messages` in `app/core/utils.py`, which reads a saved list the same way); each input may `normalize: {name}` and write a `description`, the line under its label in the modal (`discord.ui.Label`); the modal's `select` (`{key, label, placeholder, options}`, from 1 to `DiscordLimits.SELECT_OPTIONS` options, the compiler refusing more) adds a select of declared options above the inputs, drawn by the adapter as a `discord.ui.Select` inside a `discord.ui.Label`, required, on the saved option when the modal opens (and on the chosen one when a refused submit opens it again), its option's value written to its own `key` (the submit reports it as `chosen: {key: value}`; the time role's unit, chosen first and on weeks until another is saved, the card's `defaults`, and the number typed under it); a section whose `keys.value` is the card's `transform` value (`time_span`: `amount` and `unit` into `time`) keeps that value in step with what the modal wrote (`_derived` in `configuration_card.py`), so its line reads the time as soon as the modal closes; the modal's `upload` (`{validation}`, a validator of uploads the compiler requires) adds an optional image under the inputs, its url written to the section's `keys.image` and a submit with no file keeping the saved one (`Imagem/GIF (opcional)`, `texts.file_upload_optional`; reaction roles' message content, its title, text and picture in one modal), and the card says it under the typed lines, `> **Imagem/GIF:** anexada` (`texts.file_upload`, `texts.file_attached`), never as a picture beside them, which would leave a hole above the button; a list item's review and panel read the texts a modal of several inputs types under the label of its first input the card lists, as the card draws them, each text quoted by its input's label in the modal's order (`typed_lines` in `summary.py`: "**Conteúdo do menu**" over `> **Título:** 🎮 Jogos` and `> **Descrição:** Escolha seus jogos!`; step 52 round 5, the label of the value since the round 5 marks, v49), and the other settings a card `group` holds beside that modal read inside the same block, under its texts, as the group draws them on the card (`_held_beside` in `summary.py`: Cargos por Reação's `> **Imagem lateral do menu:** Foto do servidor`, step 52 round 10, t02), their own lines gone; the modal reopens with the saved values; the modal's `validation` runs on submit with the other items, the card's state with what the modal wrote, and any lookup its validator needs (the birthday's day: `date` refuses 31 in February, and a day typed before any month passes when some month has it; the time role's time: `time_span` refuses a number outside `FormConstants.TIME_SPAN_AMOUNT_MIN` to `TIME_SPAN_AMOUNT_MAX` and a time longer than `TIME_SPAN_YEARS_MAX` years, with `errors.invalid_time_span`, whose `$span_amount_min`, `$span_amount_max` and `$span_years_max` the validator's `facts` fill from those constants) |
| `design_select` | `DesignSection` | picks one of the declared `options` (each a design: `value`, `label`, `description`) on a select drawn on the card (each design's description under its name), the chosen design's preview drawn under its line, over the answer `background` names and with the answers `paints` names painted on it (the welcome's title: Keiko's default until the admin writes one, D268); the adapter keeps the values those answers held when the session opened (the feature's opening previews are drawn from them) and draws the previews again on a screen that shows them once one of them changed (`FormDefinition.drawn_from`, `Runtime._redrawn`), and the compiler refuses a `paints` key the card does not own; the gallery of every design, with the feature's previews, opens only for a part edit |
| `multi_select` | `MultiSelectSection` | picks several of the declared `options` on a select drawn on the card, which can be emptied; `format: code` reads each picked value in code, like a link the admin typed, `bullet` (the default) as it is; the card quotes the values picked by their options' labels on one line (`> YouTube, Twitch`, `_values_preview`), and the review and the panel list the values saved, one bullet each, in the style it saves (the block links popular websites, "- `youtube.com`", step 52 round 5) |
| `selects` | `SelectsSection` | picks channels or roles on one or more native `selects` (the model refuses none; each a `Select`: `type` in `channels`, `roles`, `assignable_roles` (the roles Keiko can assign: of the roles picked, the card keeps the ones Keiko can give, below its top role, not managed and not @everyone, as `givable_role_ids` in `app/core/utils.py` reads them by id, a pick of only roles it cannot give changes nothing and draws the screen it came from again at a new revision (`FormSession.renewed`), so every custom id on it is new and Discord drops the refused role from the select instead of keeping it shown as picked, and Avançar finds the role still missing (`test_every_role_select_drops_a_role_keiko_cannot_give`, every `assignable_roles` select of every form), and `commands.responses.roles_not_assignable` names every refused role on a warning embed of its own, one `- ` line each by why the adapter refused it (`why_not_givable` in `app/core/utils.py`: its `lines.above`, `lines.managed` or `lines.everyone`), closed, when a role sits above Keiko's, by how to drag Keiko's role above it (its override on `global.facts.above_keiko`) (the `Warn` effect, `tone: warning`); the role select the adapter draws splits the pick, `RolePicker` with `Picker.available_only`, and the card decides, `_on_drafted` in `form.py` over `Drafted.refused`; `tests/behavioral/regressions/test_card.py`), `key`, `emoji`, `label`, `placeholder`, `max` (the most values the select takes at once, drawn as Discord's `max_values` through `Picker.max_values`; 25, Discord's limit, when left out, and the compiler refuses one above 25 or below 1); `powerful_roles_warning` (only on `assignable_roles`, the compiler refuses it elsewhere: a picked role that can moderate the server, any of `FeaturePermissions.MODERATES_THE_SERVER` in `app/constants.py` (Administrator, Manage Server, Manage Roles, Ban Members), is kept, and this text, with `$roles` naming them, is told on a warning embed of its own beside the card, under the title of `commands.responses.powerful_roles`; the role select reports them as `Picked.warned`, the card tells them through the `Warn` effect; reaction roles' menu roles declare it, `tests/behavioral/scenarios/test_reaction_roles_flow.py`); a channel reads as a channel and a role as a role), every select on one screen; the section owns each select's `key` (no `keys` needed), its lines are one `**label:** value` per select, quoted and with no emoji, since the section's heading carries the block's one (the value alone when it holds one), and every select is drawn on the card under them; a select nothing was picked on holds an empty list, and one id is stored as itself, several as a list; on the screen of an `edit: field` part edit the first pick saves; a select whose key is not in the card's `required.all` takes no value, so an optional select can be emptied again |
| `list` | `ListSection` | draws a list of the form on the card (`list` names the list step): its heading is the list's own title (with its `overrides`), its items the bullets of their names, with "Adicionar" (off once full) and the list's "🗑️ Remover" beside them (3.4); Add opens the list step's `AddItem` child and the card shows again when it finishes, its draft kept; the setup never walks a list a card draws (`listed_on_cards(steps)` in `form_yaml.py`, the one derivation the setup walk and the intro both read; the compiler refuses a `list` naming no list step), Back to the card keeps its items, and the list's child reads the card's draft through `parent.` (the card's state, defaults included); the review and the panel keep drawing the list as their own block. Declare it `appears_in: setup` when an edit of the card must not add to the list |
| `group` | `GroupSection` | names other sections of the same card in `sections`; on the card it draws its heading, its `description`, one line per section it holds that the state shows (`> **label:** value`, quoted and with no emoji, since the group's heading carries the block's one; one per select of a `selects` section, a `list` by its title and its items' names, "Em branco" when empty, a modal of several inputs each of its texts by its input's label as the card draws them (`typed_lines`), and a section that draws only a picture `anexada` (`texts.file_attached`); `_held_lines` in `configuration_card.py`; Cargos por Reação's "Conteúdo do menu" holds its text and its "Imagem lateral do menu", step 52 round 9) and its `button` as a button; the button opens a screen of its own on the same message, in place of the card, headed by its `screen.title` (the section's `emoji` before it) over its `screen.description`, or the `description` when none is declared, with those sections drawn exactly as on the card (their selects, buttons and lists) and one Back (`picker_back`) below, no Done and no Cancel; every pick there is a draft of the card, saved only by the card's Done, and the screen stays after a pick, after an item added from a list it holds and after a removal (`FormSession.opened_group`, which `opening` sets and `at` keeps only on the same step), and Back draws the card again with the new lines; `collapsed: true` draws the group on the card as only one line per section it holds (`emoji **label:** value`, a `list` by its title over one bullet per item, its name, or the empty value) beside its button, with no heading and no description (auto roles: "⏳ **Cargos por tempo no servidor:**" over "- <@&id>: mais de 5 meses", one per time role, and **Configurar**, `tests/behavioral/scenarios/test_roles_flow.py`), and its button opens the panel's screen of a collapsed group in place of those sections (3.4); a visible group takes its sections off the card, so a section held only by groups their rules hide is drawn on the card itself (block links: `exceptions` holds the channels and roles, the popular websites and the custom links in "Bloquear todos", `channel_exceptions` only the channels and roles in "Bloquear alguns", where the blocked links stay on the card); the compiler refuses a key that names no section of the card and a group inside a group; a group owns no state key, so the review and the panel list what its sections hold as before, under the card's block, unless the group names one of the root `groups` in its `group`: then, while the group is shown, every key of the sections it holds and the list a `list` section of it draws are rows of that heading on the review and the panel (`held_in_groups` in `form_yaml.py`, read by `groups` in `summary.py`), in the card's order, so the summaries group what the card groups and cannot drift from it; a root group that `opens: screen` reads on the panel as its heading and its lines beside one Edit (`edit:group:<id>`), which opens the group's own screen; on the review it reads its rows one by one, each with its own Edit or Add, as round 3 drew block links' Exceções (step 52 round 5), unless it is `collapsed` (below, 3.4) (block links' two Exceções groups name `exceptions`: in "Bloquear todos" the channels, the roles, the popular websites and the custom links, in "Bloquear alguns" only the channels and the roles, the blocked links being a block of their own; `test_a_panel_lists_the_settings_a_card_group_holds_under_that_group`); a field's own `group` still wins |
| `messages` | `MessagesSection` | keeps Keiko's message or the admin's own, `max` of them, one picked at random per post (the notices' messages, the welcome's): `keys.value` holds the messages (a list) and `keys.mode` `default` or `custom`; `default` names the copy text Keiko posts while the mode keeps it (several separated by `;`), and the section seeds the messages from it as written, its variables in braces like a message the admin types (`tests/behavioral/regressions/test_card.py`); on the card its lines are the messages Keiko posts (the default while kept), several as their code block, one bullet each, and one, Keiko's or the admin's, quoted with no bullet, as a message to the member reads (step 52 round 6, v40), under a select of the mode (`texts.badges.default` / `custom`, and `none` when the section declares `offers_none: true`: Keiko sends no message, the card draws none and no button, its keys keep no message, the review and the panel read `texts.badges.none`, "Nenhuma", beside the label, `_sent_none` in `summary.py`, and `kept_messages` in `app/core/utils.py` gives the sender none), and, while custom, its `button` (Editar mensagens), which opens the section's own screen, headed by the section's label, the name the card gives the messages (`screen: {description}`, where the variables a message takes are explained; no form writes a `screen.title` of its own): its heading and description with **Adicionar** beside them, then, under a divider (`PanelGroup.apart`), each message numbered with its Edit and, while more than one is left, a red Remove, and Back to the card, the screen staying open through each change (`FormSession.opened_group`); Edit and Add open a modal of the one `modal.input` (`section:<index>$<n>`, `SectionOpened.entry`, a new message past the last), Remove drops one (`reset:<index>$<n>`, `SectionReset.entry`); `title` and `footer` (each a `MessagePart`: a `key`, its `default` copy text, the input fields, a `description` saying which variables it fills, and the `modal` whose `title` names that text, "Título de boas-vindas", never the message's) add the texts every message shares, each its own block with its Edit on that screen (`section:<index>$title`), the title above the messages and the footer under them, the messages then under the name the review gives them (the label of their field, `_messages_name`) with Add beside it, and the rows of the review and the panel read title, messages, footer (`written_keys`); picking the other mode starts the messages and the parts from Keiko's again; a part edit of the section from the panel (`edit: field`) draws the whole card, saved by Confirm; the review and the panel show the messages as the card does, several as a code block under their label and one quoted under its bare label, the mode a hidden field (`tests/behavioral/scenarios/test_welcome_flow.py`, `tests/forms/form/test_form.py`); a section of `max: 1` with no `title` or `footer` holds one message (`one_entry`), which reads quoted like any typed text on the card, the review and the panel (the `quote` style, never a code block), its button (Edit when left out) opening that message's modal at once, with no screen of its own (reaction roles' message to the member, Padrão do Keiko / Personalizado / Nenhuma; `test_a_menus_message_is_keiko_s_the_admins_or_none_on_the_standard_select`) |
| `value_texts` | `ValueTextsSection` | gives each value the `values_of` key holds (a select of the card, read in its format) a text of its own, kept under `keys.value` as `{value: text}` with only the values that have one: the card draws one quoted line per value after the text it wears (`worn_lines` in `summary.py`, which the review and the panel read too, in the `quote` style: the bare bold label over one quoted line per value, the next setting's line outside the quote, and only while the section is shown), and its `button` under them (`SectionKind.buttons`, `_texts_buttons`) opens one modal with an input per value (`_texts_modal`): each label leads with the value's text now and names the value with `$picked` in plain text (a role as `@Valorant`, from `Context.names`; a server's emoji as `:valorant:`, `plain_emoji`), cut with an ellipsis to `DiscordLimits.MODAL_INPUT_LABEL` counted as Discord counts (UTF-16), each opening on that text; a card of more values than `DiscordLimits.MODAL_INPUTS` gets a button per modal, labelled with `texts.setup_frame.value_places` (`$first`, `$last`), the first `section:<index>`, the next `section:<index>$<page>` (`SectionKind.entry`), and a refused submit opens either again on what was typed (`open_entry` reads the refusal of its entry as `open_section` does); the modal's `note` is a text display on top, filled with `$server_emoji` (the usable server emoji of the shortest name, from `Context.server_emojis`) and drawn only while every fact it names is known, moved into the first input's description when the modal is full; `blank: keycap` gives a value with no text the number of its place (1️⃣ to 🔟), never one a value already wears (`worn_emojis` in `app/core/emoji.py`), and a typed text equal to that number keeps the blank; on submit each text goes through the input's `normalize`, then the modal's `validation`, whose `kept` value (a validator's `keeps`) is saved: `emoji` keeps a character emoji as typed and a server's emoji, typed `:name:`, `name` or `<:name:id>`, as `<:name:id>` (`found_emoji`), refusing one the server lacks (`<error>_not_found`) or Keiko cannot use (`<error>_not_usable`); `unique: {error, normalize}` refuses a text another value wears, its blank included (`normalize: {name: emoji}` compares a server's emoji by its id); a refusal saves nothing and is told on Keiko's warning card (`Refusal.warning`, `ShowError(warning=True)`), `$typed` and `$picked` naming the text and the value; empty keeps the blank (Cargos por Reação's **✨ Emoji de cada cargo**, step 52 round 11) |

A hidden section (`when` false) does not count as required, and its keys are no
line of the panel or the review: a card's rows through `section_gates`, a list item's
through `titled_items`, each over the answers of its own card (the roles a Twitch or
YouTube notice mentions are listed only while its `mention` is `roles`). Card
selections are drafts until Done: the card keeps its values on Back and on
a failed validation. A refused value is told on an ephemeral message of its
own, below the card (`ShowError`), never as a line inside it, so a phone shows
it without scrolling up: a section's validator answers with the message of the
error block it names (`<key>.ui.errors.<name>`, or a shared `errors.<name>`) and its
modal opens again with what the admin typed; the block decides how it is told, a
red embed, or, with `refusal: field`, its message alone on a plain line that
removes itself (the required fields, an item the list already holds);
Done with required fields empty answers with the "I still need" sentence. What
was typed stays until the next change of the session (`FormSession.refused`).
A modal holds at most five components: its inputs, its select, its image and a text
display (a `value_texts` modal's `note`), Discord's limit, which discord.py holds too; a
label holds 45 characters and its description 100, which discord.py lets through and the
test doubles refuse as Discord does (`refuse_modals_over_limits` in `tests/mocks/discord.py`).

`edit: field` on a card (the default, `edit: card`, opens the whole card) gives
each of its lines its own Edit on the
panel and the review: the click opens only that section (`Edit.part`), saves the edit as soon as a value is chosen (from the
manager) or returns to the review (in the setup), cancels on Back, and shows
the whole card when the choice leaves it incomplete. It is refused inside a
list.

### 3.4 Lists

A `ListStep` declares `items` and `steps`, the sub-form each item runs
as a child session; the document keeps the list under the step's `key`.
`items` holds `max`, `min` (`1` for a list the feature needs: 3.4's Remove
below) and `unique`: its `key` is the item key two items may not share, which
is also what an admin knows an item by (`item_name` in `summary.py` reads it,
and an item with no such value reads as its title and number), and
`immutable: true` keeps the item an
item is by: in an edit of a saved item, the card section that owns `unique.key`
draws its value as a line (its picture kept) with no select or button, and a
change that still reaches it is ignored, while an addition keeps the select
(the birthday's member; Twitch and YouTube leave it off, so an edit may rename
a streamer or a channel and move its subscription). The compiler refuses a
`unique.key` that no item step produces. `items.name` (both locales) is what an
item reads as where mentions show (the panel's and the review's bullets, the
card's list line, each item of a collapsed group's screen, the removal's
confirmation), written from the item's own answers with `${answer.<key>}` (and its
`:<format>`) and `${plural.<key>|...}`, each read from the item's machine value: the
roles by time of default roles read "<@&id>: mais de 5 meses", a real role mention,
from `${answer.role:role}: mais de ${answer.time:time_span}`, the words the question
after Confirmar names each rule in; a select of items (Remove, Edit) keeps the `unique.key`
value, since a select draws no mention, in the words of its style when the style
reads as words (`WORDED` in `styles.py`: `month_day`, `time_span`, so a time role
reads "5 meses" there, never `P5M`), and the compiler refuses a token naming a
key no item step produces. `unique.normalize` (a registered normalizer) compares
the key's values through it, so two values it reads alike are one item: the
setup merges them, and the panel refuses the second as `item_already_registered`
(`same_item` of `ItemsSpec`, the one comparison `merge_item`, the manager's
`item_finished` and the feature's `refuse_duplicate` make); the roles by time
declare `calendar_span`, so 4 weeks is 28 days and 1 year is 12 months, while 1
month and 30 days, which end on different days, may both stay. A child session
sees its parent's answers through the `parent.` scope (section 4).

A list is drawn inside the card, on the panel and on the review alike
(`list_adder`, `list_bullets` and `list_remover` in `summary.py`, which the card's
`list` section and the panel's `list_head` both use): its title with a grey
"Adicionar" beside it (off once the list holds `items.max`), its items as
bullets of their names, and
"🗑️ Remover" under them while the list holds more than it must keep (one item
for a list with `items.min: 1`, none otherwise). The bottom Add and Remove only stay for
a list the card does not draw. Remove opens a select of the items' names that
takes several at once (up to what the list may lose), a confirmation names
them (`removal_screen`; the chosen positions wait in `FormSession.chosen`),
and Remove there takes them all in one commit. A list keyed by a member
(`unique.key` is picked on a card's `user_select` section, `picks_a_member` in
`form_yaml.py`) asks with a member
select instead, which also takes several. A value Keiko refuses is refused where it
is entered (code-style rule 31): on the card that adds an item (`AddItem`), the value
of the list's `unique.key` the list already holds is refused as it is entered,
whatever owns the key: a card section's select or modal (`_refused_as_listed`, after
`apply_drafts` or `apply_change`; the field goes back to empty, everything else drawn
stays) or a `text` step's modal (`_typed_as_listed`; the modal opens again on what was
typed). It is told once on a plain line, `errors.item_already_listed` (`refusal:
field`), which names the field to pick another one in (`$field`, the section's label
or the step's title) and says "membro" when the field picks a member
(`global.facts.listing`). The list it compares against is the one the card adds to:
the saved items on a panel, the items answered so far in a setup (`Context.items`),
where `merge_item` no longer meets a duplicate. A notice's validator
(`registered_and_found`) refuses a streamer or a youtuber in its modal the same way,
pointing at the card's own button. `Manager.item_finished` keeps a backstop for a race
at save, told with `errors.item_already_registered` on the screen drawn again.

`edit: item` (the default, `edit: list`, opens the whole list) draws one block
per item with Edit, and Preview beside
it when the item's card declares a `preview` (the aside runs over that one
item, `aside:preview:<key>$<index>`), between the list's title and its
Remove; the compiler refuses it on a list that may hold more than
`ViewConstants.EDIT_BY_ITEM_MAX` items. `search` on a list keyed by a
member (`search: {}`, or `search: {screen: {title}}`) puts "🔎 Pesquisar" on the panel's
last row: it asks for a member on a
select that answers as soon as one is picked (no Confirm), and is left out
while the list holds no item, the way Edit is over an empty list; it shows that
member's item on a screen of its own: the search's `screen.title` (`$item` the item's
name, "🎉 Configurações de aniversário de <@777>"; the list's emoji and the name
when none is declared, and a `screen.description` is refused) with no picture beside it, a separator, the item's lines without the one of its
name, which the title already says, then Edit, Remove and Back (Remove
asks on the confirmation of the per-item Remove below, `remove_this`, and its
Back returns to the member); a feature
adds to that screen through `PanelExtras.found`, a `FoundItem(lines)` per
item keyed by its `unique.key` value: the lines drawn under the item's own (the
birthday messages); the member's picture is drawn small beside them, read like
every member picture from `Context.member_pictures` (the adapter's
`MemberPictures`, the server's own member cache), never by the feature. Such
a list keeps no Remove below the panel. The compiler refuses `search` on any
other list.

`remove: item` on the list (the default, `remove: list`, keeps the list's own
Remove picker), drawn only on the manager panel (the setup's
review keeps Edit, Preview and the list's own Remove) and refused by the
compiler without `edit: item`, puts a red "🗑️ Remover" beside each item
(`remove_this:<key>$<index>`, `ItemRemovalRequested`) and drops the list's
Remove picker: the confirmation names the item (`confirm_removal`, the
removal screen of the picker). On the only item of a list with `items.min: 1` it asks
to wait first ("⚠️ Ei, espere! Leia abaixo primeiro", the item of `commands.responses.remove` whose rule is `global.facts.removing` `is: last`)
and reads the list's `last_item_warning`, its `$item` replaced by the
item's block as the panel draws it (`item_heading` and its lines) and its
`$feature` by the intro's title without its emoji; the compiler refuses a
list with `items.min: 1`, `remove: item` and no `last_item_warning`. `$item`,
`$feature`, `$count` and `$max` are facts of `app/core/global.yml`, filled in one
pass by `filled` (`app/core/facts.py`), and the compiler refuses a `$name` of a
form text that the global catalog does not declare (`$itme is no fact of
app/core/global.yml; did you mean $item?`). Confirming that
one runs `disable` naming the `items` the panel showed, which drops nothing
when the saved list differs. `counter` on a list (a text with
`$count` and `$max`) is what the list's title line reads after its title on
the panel and on the review, in place of the empty value,
"👥 **Notificações:** 2 de 3" (`${ref.counter}`, no noun, so it agrees with any list): the items it holds of its `max`;
a list with no item keeps reading the empty value ("Em branco"), never "0 de 25"
(the block links custom links, "📌 **Links personalizados permitidos:** 2 de 25"). An item's bookkeeping keys (`enabled` among them, which a per-item
pause in dev once wrote) are never a line or an answer of the item, the way a
document's are not.

On the manager panel every visible step is a block with an Edit beside what it
opens (`panel_rows` and `panel_groups` in `app/forms/form/responses/summary.py`,
which the review draws too): a card lists its fields, a list its items, and
any other step its own answer. A card's keys read in the order the card draws
them, whatever the order of its `fields` or of the saved document
(`CardStep.drawn_keys`: each section's keys, the value a `transform` derives right
after the first of its parts, then a field no section owns; `produced_keys` reads
it, and so do a list item's entries, `titled_items`), and the rows a feature builds
(`PanelExtras.rows`) are put in that same order (`placed`;
`test_every_card_reads_on_the_panel_in_the_order_it_draws_its_settings`). A list's
row wears the emoji of the card section that draws the list while that section is
shown (block links' blocked links 🔒 in "Bloquear alguns", its allowed custom links
📌 in "Bloquear todos"), and each item of a list drawn block by block is headed by
the name of one item, its first step's title, and its number (`item_heading`:
"### Notificação #1", never the list's plural).
A block of one line shows no heading, and a block titled like the panel shows
none either. A value of one line sits beside its label, `<emoji> **<label>:**
value`, and a value that spans lines under it (`spans_lines`): a list keeps its
bullets under `**<label>:**`, several message texts their code block, one message
a quote (a value written in the `code_block` format always opens one or the other,
so a message item lands under its label by its format alone), any other text of
several lines a quote under the bare bold label (`valued` and `row_line` in
`summary.py`); a line the admin types in a modal of one input of one line and
nothing else, with no format of its own (a `text` step, such a `modal_input`, a
messages section's title and footer: the streamer, the youtuber, the response when
blocking links, the welcome's title and footer), reads quoted under its bare bold
label as the card draws it, `<emoji> **<label>**` over `> value` (`one_line_keys`
in `form_yaml.py`, read as `PanelRow.quoted` and an item entry's `quoted`; step 52
round 6, v40), on the panel, the review, a
group's screen and a found item alike, and a value never starts with an emoji (the
option's emoji is the select's, not the value's); a list item's block, one of
several alike, draws its lines with no emoji at all, the heading being the only
place for one (`item_lines`); a group that declares `plain_lines: true` draws its
rows with no emoji too, so its heading's own emoji leads the block (the birthday
summary under "📋 Resumo"). A settings block of one (block links' "Configurações
Gerais" and "Exceções", the birthday review's "Configurações") keeps an emoji on
each line, under its heading or not: the rule of no emoji under a heading holds
only for blocks that repeat (step 52 round 5, the owner's calibration). A block's person's picture (`PanelGroup.thumbnail`: the
item a search found, a text step's `image` on the review) is drawn small beside its
lines only where no button takes that slot (`_group_row` in `views.py`), and not at
all beside an Edit.

**A looked-up value's picture** (`app/forms/form/profiles.py`, round 4 of step 52,
D1). A section or a text step that declares `image` and `about` draws the account a
lookup found as the owner picked it (option A): on its step the picture beside four
lines at least, the label, the value, the account's page as a `-#` link and
`texts.check_picture` as `-#` subtext ("Confira pela foto se é este mesmo", the owner
in round 4: never the account's bio, which read as noise beside the picture), the
button on a row right under them; on
the review and the panel each list item's block beside its value's picture
(`PanelGroup.thumbnail`, the whole block in one section, with no divider between two
pictured blocks so three fit Discord's forty components), and a text step's lone row
as a part (`PanelPart.thumbnail`, `PanelPart.about`) that reads its value quoted
under its label, then the link and that line, the review's lookup lines beside it, its Edit on a
row under them (`pictured_groups`). While the picture is unknown (Kick, whose
`/channels` answer carries no picture, only its `/users` one would, a call the lookup
does not make; a lookup that failed) the plain layout stays, the button beside the
value, and the account's page as a `-#` link under it when the lookup found one
(`unpictured_page`). Why four
lines: in the owner's screenshots of Discord the picture stands about 4.4 lines tall
and the header's title and two lines leave half a line under Keiko's picture; two
lines beside it left the hole of round 2 (t20, t26, t27), so a pictured column holds
at least the header's height (`tests/behavioral/contracts/test_a_looked_up_value_shows_its_picture.py`).
The picture and the link come from the answers the lookup kept while the setup holds
them, else from the account the adapter found for the value: before each screen,
`pictured_lookups` (`lookups.py`) names every value the form pictures and the adapter
asks the feature's `prefetch` for it (`Runtime._accounts`, kept in `KeptAccounts`
`DBConfigs.ACCOUNT_LOOKUP_SECONDS` per server, form, service and value, at most
`DBConfigs.ACCOUNT_LOOKUP_SIZE` at once, the sweep forgetting the expired ones), into
`Context.accounts`; nothing is stored in the document.
The feature's own operations (`PanelExtras.actions`, one `Operation(title,
description, button)` per aside of its `panel_asides`, the name and line read from
`command.panel.actions.<aside>` of its copy, the button and its emoji from
`ui.buttons.<aside>`) are the panel's last category, `###
Ações` (`texts.panel_actions.title`), one row each: its bold name over what it does
in `-#` subtext, with its button beside, the operation's emoji drawn once, on the
button (`_operations` in `manager.py`); there is no Ações button. The settings above
read as its sibling: when their first block has no heading of its own, it is headed
`### Configurações` (`texts.panel_actions.settings`, `_titled_settings`), in the same
style, with no emoji; a first block that has one keeps it (Bloqueio de Links'
"Configurações Gerais"). A feature that builds its own rows (`PanelExtras.rows`) names each
row's `key`; a keyed row joins the block of the step that produces that key,
and the global Edit only stays while some row names no step. Rows about a list
saved with no item keep no Edit, since there is nothing it could open. A
setting that holds several values (a multi-select) reads as its bullets under
its title, with its Edit beside the title. The panel's intro is the intro
step's `panel.description`.

A heading several steps share is declared once, in the root `groups`
(group id -> `title`, `emoji`, `screen: {description}` (the intro of the
group's own screen, which the group's `title` titles, so a `screen.title` is
refused), `overrides` (each `{when, title, description}`, replacing `title` and
`screen.description` while its rule holds, the first that holds winning), `opens`, `button`, `order`), and a
card, a list or a card field joins it with `group: <id>` (the compiler refuses
an id the root does not declare, a group no step names, and a `group` inside a
list's items, whose rows are no panel rows). `opens: inline`, the default,
lists the group's rows on the panel; `opens: screen` is for a heading whose rows
open on a screen of their own behind one Edit, where a
multi-select's options turn on and off as buttons, a list draws one block per
item (`item_groups` in `summary.py`, the panel's own, with no heading per item
and the first `ViewConstants.GROUP_ITEMS_SHOWN` items), and the rows that open
the same step share one Edit.
`collapsed: true`, only with `opens: screen` (the model refuses it otherwise), draws a list of the group on the panel and on the review as its title over the bullets of its items' names (`items.name`), the words the card lists them in, or the empty value, beside the group's one Edit (`_list_line` in `summary.py`; on the review that Edit moves the setup back to the card and opens the card's own screen of the group, `Form.open_group` and `card_screens_of` in `form_yaml.py`, the setup walking on from that card), its Add, its items and its Remove only on the group's screen, which draws every item (it is their only way in), each by its name, and, under a screen title the list's own title repeats (with no count of its own), the group's other settings first, then, under a divider, the list's subtitle with its count in brackets and Add beside it on the right, `**Cargos (1 de 5)**` (`items.label`, what the items are called together, else the list's title, and its `counter`: `list_subtitle` in `summary.py`), then the items (`item_groups`), and while it is empty the same subtitle, `**Cargos (0 de 5)**`, with Add beside it, over the empty value on a line of its own right under it with no divider, where the first item will read (`PanelGroup.joined`; step 52 round 6, n01: Add beside "Em branco" moved when the first item came; the round 5 marks, n01 and v29, moved the count from the screen's title to that subtitle), and the panel's last row keeps no Add or Remove for it (`_draws_its_list` and `_group_blocks` in `manager.py`; the roles by time of auto roles; a card's `group` screen likewise drops the heading of a section that repeats its title); since every item is on that screen, each item block ends with its own Edit and red Remove (`remove_this`), as a panel list with `remove: item` does, while the list holds more than its `items.min` (`group_list` in `summary.py`, `item_groups(removes_each=...)`), and the list's own Remove picker goes. A collapsed card `group` screen is that same screen: the setup draws its own title and intro over the panel's blocks and Back (`group_screen_of` in `actions/action.py`, `_collapsed_blocks` in `configuration_card.py`), so a list it holds reads its subtitle beside Add (`add:<list>`) over each item with its Edit (`edit:<list>$<index>`) and red Remove; any other section it holds comes before the list: a section that keeps one of its declared options (`picks_one_option`: a `value_select`) reads its label in bold over its own select, the select its card draws, on the value saved (`setting_heading` and `setting_select` in `configuration_card.py`, `PanelGroup.select`, drawn by the adapter as a select under the lines; auto roles' "Acumular cargos por tempo", Sim or Não with each option's sentence under it, the round 5 marks, n01), whose pick drafts the card on the setup and is saved at once on the panel, the screen staying open (`_save_picked` in `manager.py`, the declared value through `option_value` in `form_yaml.py`), one Voltar from the card (`_close_the_picker` in `form.py`), and any other is the line the panel reads its field in (`_row_line`, `**label:** value` in the field's format) beside an Edit that opens that section, whose pick draws the group's screen again; Add and Edit come back to that screen, and Remove asks, then takes the item out of the setup's answers, nothing saved yet, refused while the list holds no more than its `items.min` (the form's `ItemRemovalRequested`); the compiler counts the panel's blocks, each item at the list's `items.max` (`group_components`). The review draws a collapsed group's list as the panel does; every other group's list stays inline on it. A group whose own list repeats its title draws no `###` heading on the review and the panel: that list's line leads the block and carries the title, the group's other settings under it (`led_by_its_list` in `summary.py`), and on the card the collapsed group reads its first section's label and value, every other section it holds as a quoted `> **label:** value` under them (`_collapsed_lines`).
`opens: button` with `button: {label}` takes such a heading off the panel and
opens it from a button of that label on the panel's last row, always on a
screen of its own; the compiler refuses a `button` without `opens: button` and
the other way round. A feature may also hand the
panel `PanelExtras.pages`, each a `PanelPage(title, lines, description)`: the
panel draws the first one under its blocks, its title with the description
under it and, when the form has a list, the list's "Adicionar" beside the
title (off once full), so the panel's bottom row keeps no Add; a page with no
lines still shows its title, its description and its Add (the birthday list
with no birthday). It turns through them with ◀ and ▶ (`page:<n>`), keeping the
page on a redraw.

### 3.5 The shared vocabulary: fallbacks and refs

`app/forms/vocabulary.yml` is the copy every form shares, each text in both
locales, read once into a `Vocabulary` (`shared_vocabulary()` in
`form_yaml.py`; `compile_form(key, raw, vocabulary)` takes another one, for a
test). A step writes only what differs from it:

- `fallbacks` is what a step reads in place of a field it leaves out (named
  apart from a card's `defaults`, which seed its state). A step without
  `footer`, at any depth (a list's item steps too), reads `fallbacks.footer`,
  the bug-report line; `footer: null` keeps a step without one (the
  StreamElements streamer step, the only one today). A review without
  `description` reads `fallbacks.review_description`, the sentence that names
  the command it turns on. A card or the review among the form's own steps,
  without `title`, reads the intro's title (every review, and the welcome
  messages card), so the schema leaves those fields optional; a list's item
  card writes its own, and the compiler refuses one that does not. A step that
  writes the field keeps what it wrote.
- `texts` are the texts a form names with `${ref.<name>}` wherever a text in
  both locales is allowed (a title, a label, a modal field's label, an option,
  a card's default): `label: ${ref.channel}`, a field written only as the token
  taking the text in both locales, and a token inside a longer text the text of
  that locale. A ref name is `snake_case` like every key. The compiler refuses a
  name the vocabulary does not hold, naming the form, the step, the field and
  the closest name (`welcome_messages.welcome_config: sections[0].label:
  ${ref.chanel} is no text of app/forms/vocabulary.yml; did you mean
  ${ref.channel}?`), and the old `{ref: name}` node with its new spelling.

Both are written out before the models validate anything: `written_out(key,
raw)` is the raw document with every ref replaced by its text and every
fallback in place, which `compile_form` validates, so the schema of 3.1 to 3.4
stays the one an author reads. The readers outside the engine that walk a form
(`step_titles` in `app/core/utils.py`, under the journey and the admin reports,
and `configurable_fields` in `app/core/analytics_reports.py`) read the compiled
definition from the registry, so a label left to its owner reads as the label
it defaults to. The vocabulary is read through `strict_yaml`, as strictly as a
form. A text that three fields of the forms would write out belongs in
`texts` or in a default; one written twice may stay
(`test_no_text_is_written_out_three_times_across_the_forms`).

No `copy.yml`, no `form.yml` and not the vocabulary use YAML anchors or aliases
(`&name`, `*name`, `<<:`): a database document cannot hold them, and the defaults
and the refs solve repetition the same way in a file and in a document
(`test_no_command_and_not_the_shared_vocabulary_writes_a_yaml_anchor_or_alias`;
`strict_yaml` refuses one at load too, and a key written twice, in either file).

### 3.6 The setup frame

Every screen a form session draws (a setup, its children, and a child the panel
opens) is a Components V2 card inside one frame, stamped in one place:
`Form.stamped` (`form.py`) runs over every `Render` of a decision, the stale
redraw included, and puts each screen `in_frame` (`actions/action.py`); a modal
stays a modal. Nothing a form declares draws it, and no step kind repeats it.

- `Frame(title, description, thumbnail, counter)` (`components.py`) is built by
  `setup_frame(definition, session, context, counter)` from the intro: the
  title's leading emoji (`leading_emoji` in `summary.py`, or the intro's
  `emoji`) before `texts.setup_frame.title` (`Configurando $feature`, the title
  without its emoji), the intro's `description` with its tokens filled, and
  `picture(intro.thumbnail)` (`app/core/design.py`). An edit the panel opened (the feature
  has a saved document) is titled instead for what it edits, by the name the
  panel gives it: an item's heading (`Notificação #1`), the list's item card's
  title for an addition, a part's label (`Canal`) or the step's title, over
  `texts.setup_frame.editing` ("Editando pelo painel de **$feature**.", `_edited`
  in `action.py`, step 52 round 4, X-2). `in_frame` sets `Screen.frame`, makes
  the screen `components_v2` and moves its footer to `layout_footer`, counted.
  A screen that `heads_frame` (the review) puts its own `title` and
  `description` in the frame's place: `## ✅ Tudo certo?`
  (`texts.setup_frame.review_title`) over `fallbacks.review_description`, the
  sentence that names the feature it turns on in bold (`$feature`, filled by
  `resume.render`), beside the same picture.
- The renderer (`views.layout_of`, `_frame`) draws `## <frame title>` and the
  description beside the thumbnail (`card_header`; every `## ` heading of the card
  joins a hyphen inside a word to the word after it with a word joiner,
  `whole_words` in `app/ui/embed.py`, so "Boas-Vindas" wraps whole), then the pictures the screen
  draws (`views.framed_pictures`), each a `MediaGallery`: the step strip of the
  step the footer counts, and the intro's picture when it declares `media` (a file
  under `app/assets/`, the session's locale's when the intro names a base,
  `IntroStep.media_path(locale)`: `Screen.media`), each drawn from its link when
  Keiko keeps one (`images.shelved`), else from the message's file
  `attachment://<name>` (`views.attached_files`, below); the first step draws no
  intro picture, and Voltar draws it again; a divider, then the subtitle when there is one: `## <Screen.title>` over
  `Screen.description`, or, when the screen writes neither, its `Card`'s header
  or its `Panel`'s title and intro, whose own header is then left out; then the
  body as before (each card section its `<emoji> **<label>**`, its `> value`, its
  control, a divider, under a subtitle too) and the footer. A framed screen's `color` is its accent
  (the red questions).
- A step draws a subtitle only when it declares one (`subtitle: true` on a card
  or a text step; a single choice's is its question): it writes its emoji after
  its text, `heading(title, emoji)`, and `heading_of(step, locale, scope)` for a
  step (`Perfil do servidor 👤`); a card's subtitle is its header's (`_header` in
  `configuration_card.py`, empty without `subtitle`). A text step without one
  reads its `description` under its item's label. A step draws no member's
  picture (a member's `avatar`); a looked-up value's picture is drawn beside four
  lines with the button under them (`SectionView.thumbnail`, `SectionView.about`),
  and while it is unknown a section that types one value draws its button beside its
  lines (`SectionView.beside`, `_card_section` in `views.py`).
- The counter is `• Passo N de M | <footer>` (`texts.setup_frame.step`,
  `counted_footer`), written only while the feature has nothing saved
  (`Form.counter`): M counts `walked_steps(definition, scope)`, the intro and
  the review included and, now, every step a setup walks (a step only the panel
  shows, a list a card draws and a step whose `when` fails are left out), and N is `step_of(definition, cursor, scope)`. A child of a setup
  (an item's card, an edit from the review) reads its own step when it is one,
  else its parent's, which the adapter passes as `Context.opened_on`
  (`setup_step`, in `Runtime._context`). A child of the panel draws the frame
  with no counter, and a screen with no footer counts no step (`in_frame` drops
  the frame's counter).
- The step strip is the counter drawn, the owner's numbered design: right under
  the description of every screen whose frame counts its step, one circle per
  step on a line, the steps done checked in Keiko's blue
  (the `brand` colour), the current one filled blue with its number inside
  a soft halo, the next ones outlined grey (the `muted` colour), the line blue up
  to the current step and grey after it. `strip_png(number, count)`
  (`app/ui/step_strip.py`) paints it with PIL and Poppins Bold
  (`app/assets/fonts/`), at `ViewConstants.STEP_STRIP_SCALE` times
  `STEP_STRIP_SIZE` (1440 x 96 for 720 x 48, crisp on a desktop's card, about 480
  wide, and on a phone's), painted four times larger and scaled down, a
  transparent PNG of 64 colours of about 5 KB, once per step and count per
  process (`functools.cache`, about 15 ms the first time), attached as
  `step-<N>-of-<M>.png` (`strip_name`). It is painted rather than shipped as
  files: one painter is the design, any count draws without a new asset, and the
  cache makes it as cheap as a file after its first draw. A panel, its screens and
  a screen with no footer draw none.
- Every picture a setup screen draws is uploaded once, when the bot is ready, in
  the background (`Events.keep_setup_pictures` runs `keep_setup_pictures` of
  `callbacks.py` under a quiet trace of its own): every form's intro `media` in
  both locales, the strip of each step of each count a form's steps can reach
  (`views.setup_pictures`: its steps plus one per card, for an optionals page) and
  every file a feature's screens draw by link (`FeatureModule.pictures`, welcome's
  custom image example), ten to a message of the dump channel
  (`images.shelve_all`, `DiscordLimits.FILES_PER_MESSAGE`, `UPLOAD_BYTES`). Each
  link is also kept in Redis by the digest of the picture's content
  (`Asset.digest`, `DBConfigs.CACHE_PICTURE_KEY`, written through
  `cache.keep_links` for as long as it stays good to draw, read back by
  `cache.kept_links`), so a restart draws the same links and uploads none
  (`shelve_all` and `shelve` read them before uploading), and a picture painted
  again goes up under a new link: Discord resolves a link the first time a
  message draws it, after the card, so a link it already resolved shows with the
  card (step 52 round 8). The
  shelf keeps each link until Discord's signature (`ex=`) runs out: a link with
  less than an hour left is signed again in the background
  (`refresh_attachment_url`, else uploaded again), and one that would die while a
  session's message still shows it (`ViewConstants.LONG_TIMEOUT_SECONDS`) is not
  drawn. A picture the shelf has no link for (the startup upload not done yet, or
  failed) is sent as a file of the message and uploaded in the background for the
  next screen (`images.shelve_later`, tried again a session's lifetime after a
  failure), so no screen ever waits on an upload and, once the startup upload is
  done, no setup screen sends a file. The tests keep the shelf empty and never
  upload in the background (`tests/conftest.py`), so a screen carries its files;
  a test that keeps the pictures first (`keep_setup_pictures`) walks the warm
  path.
- The files a screen draws while the shelf keeps no link for them are attachments
  of the session's one message, uploaded once each: the
  first send carries them (`files`), and an edit passes `attachments` only when
  the screen draws other files than the ones the message carries
  (`Surface.files`), which replaces them all, so the strip of the previous step
  goes and nothing piles up. An edit that draws the same files (a select or a
  click on the same step, the controls held while loading and given back, the
  preview's and the expiry's last state) passes no `attachments`: Discord keeps
  the message's files when an edit leaves the field out (discord.py 2.7 sends
  `attachments` only when it is given, `handle_message_parameters`), and the
  view's `attachment://<name>` pictures read the file of that name the message
  keeps. An edit to a screen that draws none sends `attachments=[]` and a hand
  back to the opener drops them. A message read back after a restart
  (`message_surface`) draws Discord's own links and sends none. A step's strip
  costs one upload of about 5 KB, with the edit that first shows the step.
- The first send of a session reads its message from Discord's answer to the send
  (discord.py 2.7 asks with `with_response`, so `send_message` returns the message
  as its `resource`); `original_response()`, one more request, is only the
  fallback when the answer carries none.
- Every effect's calls to Discord are bounded by
  `ViewConstants.DISCORD_CALL_SECONDS` (`_bounded` in `transitions.py`: the
  drawing effects, the hand back to the opener and the defer before an edit's
  save; a commit, an aside and a child run their own effects, each bounded): a
  request Discord never answers ends as a failed effect instead of holding the
  session's lock for aiohttp's five minutes. When none of a click's answers
  reached Discord (10062, a refusal, a timeout) and its decision only drew
  (`draws_only`), the runtime puts the session back where it was
  (`InMemorySessionStore.restore`), so the admin's next click on the screen they
  still see is applied instead of refused as out of date.
- A command with design previews (welcome) draws them only once its first screen
  went out (`Session.draw_previews`, set after the open's first `_apply`, or by
  the first screen that waits for them), so the open's send never shares the
  uplink with two banner uploads; a screen reads them as they stand once its
  other lookups ran, so one drawn after they arrived never waits for them.
- The lookup a submitted modal asks for (a streamer's or a channel's name) starts
  at once, beside the first answer that holds the card (`_looked_up`, started
  before `hold`), and a screen's other lookups run together: the members it
  pictures (`pictures_for`) and the saved accounts it shows (`_accounts`, one
  lookup per value, all at once), so a panel with several streamers waits for the
  slowest one, not their sum.
- A required field reads `<emoji> **<label>** \*` while it is empty
  (`texts.setup_frame.required_mark`, through `unfilled` of the card's
  `required` for its state, an override's when its rule holds, so a hidden
  section and a filled one carry none).
- A setup card that declares `optionals_page: true` (block links) draws its
  essentials, then, on Next, its optionals page (the same card,
  `FormSession.on_optionals`) when a section that can stay empty is shown now:
  `optional_sections` in `form_yaml.py` derives it from `required`, `defaults`
  and the sections that keep a default of their own (none for a card without
  the flag), `placement` names each card's pages; the page reads `texts.setup_frame.optionals_title`
  and `optionals_description`, each item its value and a Configurar, and Back
  returns to the essentials. A saved feature's edit draws the whole card.
- The buttons below a setup screen follow `actions/action.py`, never a Cancel:
  `setup_buttons(place, locale, *, back, preview=False)` draws the setup frame's
  row of its place (`intro`, `step`, `last` or `saves`): the intro's blue
  Configurar (`buttons.configure`, answering the intro), a step's blue Avançar, a
  green Confirmar on the `last` screen and on a step that `saves`, Pré-visualizar
  before it when declared (grey, first), each followed by a grey Voltar when there
  is somewhere to go back to;
  `card_buttons(context, previewed, back)` draws a step's: a card's grey
  Pré-visualizar when it declares a `preview`, then a blue Avançar
  (`buttons.done`), or a green Confirmar when the step saves; each followed by a
  grey Voltar when there is somewhere to go back to. Buttons inside the card stay the sections' own.
- Shared copy, both locales, in `app/languages/texts.yml` under `setup_frame`:
  `title`, `step`, `required_mark`, `optionals_title` ("Configurações Opcionais
  🔘"), `optionals_description` and `review_title` ("✅ Tudo certo?"); the
  facts `$feature`, `$step_number`,
  `$step_count` and `$closing` are global (`app/core/global.yml`).

## 4. The `when` grammar

One grammar serves `when` on a step and on a card section, the `when` of each
of the `overrides` of a step or a group, and the `when` of each of the
`overrides` of a copy block (`docs/commands.md`, "Overrides and facts"). Of a list
of overrides the first whose rule holds wins and replaces only the texts it
writes, the default text otherwise (`winner` in `app/core/conditions.py`,
`overridden_text` in `form_yaml.py`), for a step's title and description and a
group's alike. The grammar and its evaluator live in `app/core/conditions.py`,
pure (no Discord, nothing of the app), so the form engine and the copy
primitives of `app/ui` read the same one; the compiler checks every rule of a
form before the form exists, and the copy loader every rule of a copy file. In a
form a key reads the form's own answers, as below; in a copy file a key is a
fact's address, `<owner>.facts.<name>`.

A leaf tests one key with exactly one operator (the compiler refuses a leaf
with none or with two): `is`, `in`, `not_in`, `matches` (a regular expression),
`present` (`false` for an empty value), `count: {min, max}`. Combinators:
`all`, `any`, `not`.
Scopes: a bare `key` is an answer of this session (on a card section, a key
of the card's state or a list one of its sections draws, `with_lists`);
`parent.key` is an
answer of the session that opened this one (repeatable); `item.key` is a
value of the item being edited; `items.count` is how many items the
list holds.

```yaml
when:
  all:
    - key: mode
      is: block_all
    - key: allowed_links
      present: true
```

The compiler refuses a rule whose key is not produced earlier in the same
or an outer scope (an outer answer is always written `parent.key`), a value
of `is`/`in`/`not_in` that is not among the
declared options of that key, and a card section that names an unknown
state key. Booleans compare by their lower-cased spelling, so `is: true`
matches an answer stored as `True` or `"true"`.

## 5. Extension points and registries

Everything a definition may name by string is registered in one place;
nothing is looked up by reflection.

| Capability | Registry | Entries today |
|---|---|---|
| Step types | `registry()` in `app/forms/form/actions/__init__.py`, one `Kind(render, parse)` per name | the six types of 3.2 |
| Card section types | `SECTION_KINDS` in `app/forms/form/actions/configuration_card.py`, one `SectionKind(press, change, preview, reset, custom, controls)` per YAML `type` (`controls` are the selects or buttons the section draws on the card; `seed` the state it starts from, also after a change empties it; `screen` the screen of its own entries, which stays open through their changes; `entry` the modal one entry opens; a kind without them draws the button whose `press` opens its modal, a kind without a `press` is drawn only as its card controls, and one without a `reset` draws no whole-section Reset); what a section declares (`choices`, `holds_several`, `adds_to`, `opened_modal`, `inputs`, `checked_by`, `uploads`, `validators`, `offered_designs`, `drawn_over`, `looked_up`, `picks`, `controls_drawn`, `pictured`, `picks_members`, `holds`, `value_style`, `pressed_label`, `select_placeholder`, `own_screen_title`, `own_screen_description`) is asked of the section model, never by `isinstance` | the thirteen types of 3.3 |
| Validators | `VALIDATORS` in `app/forms/form/responses/validations.py`; each declares `needs` (`answers`, `items`, `external:<service>`, where `{param}` is filled from the declaration, and `upload`, the size, pixels and type of a file a `file_upload` section's modal sent, `ValidationContext.upload`; the compiler refuses a validator that needs `upload` anywhere else, and one that does not on a `file_upload`) so the adapter prefetches before `decide`, the `facts` its error reads (passed with the refusal and filled into the error embed, as the global facts of `app/core/global.yml`), and the `params` its declaration must give: `validation: {name, params}`, an `Extension` like every reference to a validator, a transform or a normalizer, the params reaching the check in `ValidationContext.params` (the compiler refuses a declaration that does not give exactly the params the validator takes) | `registered_and_found` (`item` the saved items a name must not repeat, `service` the lookup that must find it, `id` the field of the lookup that proves it, `error` the prefix of the two errors: `<error>_already_registered` and `<error>_not_found` when it names a block of a command's copy (`<key>.ui.errors.<noun>`, the YouTube channel), `<error>-already-registered` and `<error>-not-found` when it names a shared error of `errors.yml` (the Twitch and the StreamElements streamer)), `registered_found_and_counted` (the same check and params, plus `count`, the `service.field` of a lookup that must not read zero, and `empty`, the error a zero reads: a StreamElements streamer with no active command, `stream_elements_commands.ui.errors.no_commands`; a lookup that did not answer refuses nothing), `link_or_domain`, `date` (`month` the answer key of the month the day is checked against), `image` (a PNG, JPEG, GIF or WEBP within `DBConfigs.IMAGE_MAX_BYTES` and `IMAGE_MAX_PIXELS`, the bounds the banner draws within), `emoji` (needs `server_emojis`, the server's own emojis with whether Keiko can use each, `ValidationContext.server_emojis` from `Context.server_emojis`, which the adapter fills from the guild's cache; `error` the prefix of `<error>_not_found` and `<error>_not_usable`; it `keeps` the emoji typed: a character emoji as typed, a server's as `<:name:id>`; a validator's `keeps` is the value a passed check saves in place of what was typed, the typed value when it declares none) |
| Transforms | `TRANSFORMS` in `app/forms/form/responses/transforms.py`; a `Transform` names its `part_keys` (each read from and seeded into the answer key of its own name), `value_key`, `style`, `serialize` and `hydrate`; `transform: {name}`, which takes no `params` (the compiler refuses any) | `mm_dd_date_parts`, `normalize_link` |
| Normalizers | `NORMALIZERS` in `app/forms/form/responses/transforms.py`, one `Normalizer(apply, announce)` each, named by `normalize: {name}` on a text step, a modal input or a `title_content` modal, which takes no `params` either; a normalizer that declares an `announce` sends `commands.responses.<announce>` once, as `Announce` does, whenever it changed what the admin typed (`told`, run by `_on_section_changed` and `_on_answered` in `form.py`) | `handle`, `lowercase`, `without_group_mentions` (an @everyone, @here or role mention typed in a notice or birthday message goes on save, a member's stays, and `commands.responses.mention_removed`, "📣 Tirei a menção do texto!", says to use 📣 Mencionar), `calendar_span` and `emoji` (what tells one emoji from another, `emoji_key`: a server's emoji by its id, a character emoji without its variation selector), the last two read by a `unique.normalize` |
| Formatters | `STYLES` and `format_value` in `app/forms/form/responses/styles.py`; `stored_style` maps a declared `format` to the style it reads and is saved in | the formats of 3.1 |
| Copy tokens | every token is read by the one syntax of `app/core/tokens.py` (`docs/commands.md`, "The token syntax") in one pass, and `apply_tokens` (`app/forms/form/actions/action.py`) gives each its value: an answer through `TOKEN_FORMATTERS` (`app/forms/form/responses/styles.py`, the compiler's `TOKEN_FORMATS` with the value formats), then every value format (read through `stored_style`); a `${plural...}` picks one of its two texts by `count_of` (`app/core/conditions.py`, the count the `when` grammar's `count` leaf reads); the `${context.<name>}` values are declared in the `context:` of `app/core/global.yml` (`compile_form` refuses an undeclared one): the families known at load (`commands`, `groups`) are written in by `with_context` (`app/core/facts.py`) before the form compiles, and the rest are fields of `Context` and its `values`, filled in `Runtime._context` (`callbacks.py`) from `Opened.values` and from the server's settings `Runtime._open` read (`server_settings`, `app/core/servers.py`) | `host` and the formats, `plural`; context `commands.<key>`, `groups.<group>`, `server_name`, `prefix`, `server_language`, `server_timezone`, `command` and the feature's own values (`members_count`, `bots_count`) |
| Copy resolution | `text(key, locale)` and `normalize_locale` in `app/forms/form/copy.py` | reads the copy `ml` reads (`app/core/i18n.py`): the shared files of `app/languages/` and each command's `copy.yml`, under its key; a form names an error of its command by its full block, `error: <key>.ui.errors.<name>`, and `error_message` reads its `message` (a key that names a text and not a block is read as it is); the copy blocks and the primitives that read them are in `docs/commands.md` |
| Definitions | `DefinitionSource` (`load`, `list`) in `app/forms/form/form_yaml.py` | `DiskSource` over each command's `form.yml`, found by `form_file(key)` (`app/core/commands.py`) and read whole through `strict_yaml` |
| Shared vocabulary | `shared_vocabulary()` in `app/forms/form/form_yaml.py`, over `app/forms/vocabulary.yml` (3.5) | `fallbacks` (`footer`, `review_description`) and the `texts` a `${ref.<name>}` names |
| Features | the `feature` of each `Command` (`app/core/commands.py`); `feature_for(key)` in `app/forms/features/__init__.py` asks the registry for it | the seven feature modules of the command folders; a command with a form and no `feature` gets `GenericCogFeature`, and a key no command declares is refused |

An extension may: register a step type, a pure validator with its `needs`,
a transform, a formatter, a card section type; provide a `FeatureModule`.
An extension may not: change the session, call Discord, read another
feature's document, or receive a command key. A validator returns the
error key or `None`; the step turns it into a `Refusal` that names its
`target` (the step key, or `section:<n>` of a card), the `inputs` typed and,
for a card confirmed incomplete, the `missing` keys. `Form.refuse` draws the
screen that asked again and then answers with the message of the error block
(`error_message`, `app/forms/form/copy.py`) in the admin's locale on an ephemeral message of its own (`ShowError`), the last
thing the admin sees: a card section's modal reopens with what was typed, and
a modal step (Discord takes no second modal after a modal submit) becomes a
card whose modal reopens with what was typed (`render` in
`app/forms/form/actions/modal.py`). A refusal without a target (a picker
confirmed empty) only sends the message.
`setup.required_missing` is emitted only for missing fields, every other
refusal emits `setup.validation_failed`, whose `error_key` is the error's bare
name in kebab-case, without its copy path (`youtuber-not-found` for the block
`notifications_youtube_video.ui.errors.youtuber_not_found`), the spelling released
versions recorded (`_recorded_error` in `form.py`; `docs/analytics.md`), so a copy
that names the error in snake_case keeps its series.

## 6. Feature modules

`FeatureModule` (`app/forms/features/feature.py`) is what a feature
contributes, and nothing more:

| Member | Role |
|---|---|
| `key` | the form key |
| `open(context) -> Opened` | the saved document and its `PanelExtras` (`rows`, `pages`, `found`, `info`, `info_title`, `info_action` (one button drawn beside the info block, inside the card, such as StreamElements' command list), `extra_buttons` (the panel's row of buttons, before Pausar: the welcome's Pré-visualizar is its first button, step 52 round 5), `actions` (the panel's Ações category, 3.4), `enabled`; `GenericCogFeature` fills `info` and `info_title` from `panel.info` of its copy, unless the feature declares `fills_panel_info` because its `panel.info` reads facts only it can pass (default roles, StreamElements), and `actions` from its `panel_asides`, one `Operation` per aside, its button read from `ui.buttons.<aside>` and its name and line from `command.panel.actions.<aside>`), `previews` or `pending_previews`, or an empty `Opened` for setup; `refusal` names an error key when the feature cannot open; `values` are the `${context.<name>}` tokens its copy reads (default roles: the server's members and bots) |
| `prefetch(lookup, context)` | the external data a submitted modal asks for: `lookup.services` are the `external:<service>` needs of its validator (a text step's or a card section's modal) and `lookup.value` is the typed value after its `normalize`; the adapter starts it at once and holds the card while it runs |
| `pictures()` | the files of the repository its screens draw by link, uploaded once when the bot is ready (`keep_setup_pictures`; none by default; welcome: the custom image example of its gallery) |
| `to_document(answers, locale)` / `from_document(document)` | answers to the persisted document and back, any schema version |
| `commit(kind, payload, context) -> CommitResult` | writes what `kind` asks (`setup`, `edit`, `toggle`, `edit_item`, `add_item`, `remove_item`, `pause`, `unpause`, `disable`), records the audit event, and reports `written` and `external` so a failure midway can say what happened, and `asks`, a `FollowUp(aside, values)` the adapter asks right after the save, below what a panel's save drew, or, after a setup's, in turn over the setup's own message before it turns into the activation (2. above): the confirmation of that aside, its text filled with `values` (default roles' first rung: "⏳ Dar os cargos por tempo agora?" with how many members are already past one, the aside giving them on Confirm), and, when its `see_all` is given, a grey "🔎 Ver todos" (`buttons.see_all`) before Cancel that calls it with the click, to open what the text cuts short apart from the question (the roles by time: every member the question counted, in a `RecordsBrowser` filtered by role). Every question an aside asks first, on a click or after a panel's save, is drawn as its Response block says: an embed with `ConfirmActionView` below it, or, when the block writes `card: true`, a Components V2 card (`response_card`: the title and text beside Keiko's picture, the block's `info` after a divider, then the footer); a setup's save asks its questions in turn over the setup's own message instead (2. above). A card question is the standard of every panel question, the Ações ones first (Sincronizar): its yes runs the aside, which draws what it answers over the question's own message (`answer_with` in `app/ui/confirm_action.py`: while the click is unanswered it edits the message clicked, and the card it returns draws the outcome in the same place; once the click was answered, a message of its own), and its Cancel takes the question's message away (`take_away`), so nothing else is sent (`test_a_card_question_of_the_panel_answers_over_itself`) with `ConfirmActionCard`'s Confirm, See all and Cancel in one row below it, answered once; an embed question answered or cancelled stays without its buttons, a card question gives way to what its yes draws or goes with its Cancel, and both wait `ViewConstants.SHORT_TIMEOUT_SECONDS` (default roles' questions, Sincronizar, the join roles and the roles by time, are cards, each time role named with its rule, `<@&role>: mais de 30 dias`; the roles by time names its first `ViewConstants.QUESTION_GROUPS_SHOWN` roles, `QUESTION_GROUP_ITEMS_SHOWN` members each, and its `info` overrides name the roles left out or point to See all, the button showing exactly with that line; `tests/forms/discord/test_discord_adapter.py`, `tests/behavioral/scenarios/test_roles_flow.py`). The list and choice commits apply each change to the settings as they are saved when the admin confirms (`saved_document`, `saved_list`, read through the feature's `normalized`): `toggle` sets one option to the state its button asked for (`turned_on`), so the same click from two screens gives the same choice, and the item commits find the edited or removed items by the content the panel showed (a removal names `indexes` and the `items` they held, and takes every one of them or none, never leaving a `required` list empty), refuse a `unique.key` value already listed (`DuplicateItem`), keep on an edited item the `state` Keiko keeps about it (an item's bookkeeping, never an answer: the reaction roles menu's id), and write only while nobody changed the value meanwhile (`data().guild_cogs.update_cog_if_unchanged`); otherwise `ListChanged` saves nothing. `pause`, `unpause` and `edit` first check that the document is still saved (`saved_document`). A refusal drops the cached document, the adapter reads the feature again (`Runtime._reopen`, which keeps the document it had and logs the error when that read fails) and the manager answers: the out-of-date notice and the screen redrawn from the saved list, the duplicate copy once over the screen drawn again, or, once the feature is gone, `Finalize("closed")`, which takes the rows of buttons off the message and writes the closed notice inside it. A refusal keeps the session open (a duplicate included), or closes it after another panel's Disable, and emits no event: only a commit that fails the session emits `feature.commit_failed`. What a change needs outside runs before the write (`before_item_added`, `before_item_replaced`) and is let go when the write fails (`save_or_let_go`); what it leaves outside runs after it (`after_item_replaced`, `after_item_removed`, `after_disable`), best-effort and logged when it fails (`best_effort`); what may take long (default roles giving the saved roles to every member already in the server) starts after the commit through `in_background`, best-effort too, and the commit never waits for it, so the answer to the click stays in time. `CommitContext.guild` is the guild the session runs in. Disable deletes the document and lets go of what it listed before it records the flag; a `disable` that names `items` (the removal of a list's only item) first checks the list is saved as them |
| `asides()` | read-only side actions by button action name (`AsideAction(handler, defer, own_response, cooldown, confirm)`); a button may name one item of the list (`aside:<name>:<key>$<index>`), and that item cools down on its own; `GenericCogFeature` gives every feature `stats`, the statistics the panel's "📊 Estatísticas" opens (`send_feature_stats`, `app/core/feature_health.py`: the feature's `stats_lines`, none by default, then its last 7 days), and a feature that adds its own merges `super().asides()` |
| `responses_for_preview(answers, locale)` | the answers in the shape the preview functions read |
| `responses_for_aside(answers, locale, index)` | the same rows with the list replaced by the item at `index` (the first when none is named), from the answers on a form and from the saved document on the panel |

A feature never sees the session, never renders, and never reaches another
feature's document. `GenericCogFeature` (`app/forms/features/feature.py`)
covers the common case: one `guild.cogs` document per guild and feature
(`_id` `{guild}:{cog}`), lifecycle through `insert_cog_event`. End the
command's `service.py` with a `FEATURE` of its own only when persistence is not that
(birthdays write members, twitch and youtube subscribe through the shared
`SubscriptionFeature` of `app/forms/features/subscriptions.py`, welcome
messages render banners).

Documents keep the persisted shape `{style, values}` per key that every
reader outside the forms depends on, with the style spellings released versions
wrote (`code-block`, `mm_dd`, `boolean-mode`, `composition`: 3.1);
`app/forms/form/responses/responses.py` is the one place that shape is built
and read. A runtime reader reads it through
the read model there: `document_values` for the settings and `list_values`
(each item through `item_values`) for a list give machine values, the
`_raw_value` beside a label and never the label; saved items keep their
labels in `value`, because v0.9.0 shows and matches them.

## 7. The Discord adapter

- **Codec and stale clicks.** Every component id says which session, seen
  at which revision, doing what. A duplicate `event_id` is applied once; a
  click from an older revision gets the current screen drawn again and no
  notice (`Engine.redraw`). A session id names its feature
  (`<feature>-<16 hex>`, `form_state.feature_of`), so a custom id says which
  form it belongs to even once no session holds it.
- **Late clicks.** A form's view lives as long as its session
  (`ViewConstants.LONG_TIMEOUT_SECONDS`) and none outlives a restart, so a click
  that lands later reaches the bot by its custom id alone: `views.LateComponent`,
  a `DynamicItem` over every codec id but the reopen one, wraps the button or
  the select discord.py finds on the message, and a modal submitted with no live
  modal reaches `Runtime.late` from the shared `on_interaction` listener
  (`app/core/events.py`). When the session is gone, expired or past its deadline,
  the click edits its own message, with its own interaction, to what the expiry
  draws: the texts and pictures kept, every control gone, the expired line and
  one button, **Abrir de novo** / **Open again** (`views.ReopenButton`, coded
  `k:<session>:<revision>:reopen:<feature>`), rebuilt from the message itself
  (`transitions.message_surface`). That view has no timeout: it holds only the
  reopen item, which discord.py keeps no copy of, and a view that times out makes
  discord.py unregister the route of every dynamic item it holds, for every
  message. While the session is alive the late route
  does nothing and the live view answers. discord.py hands a click to both
  routes when a live view still holds it, so each claims the click first
  (`Runtime._claim`, kept for `DiscordLimits.INTERACTION_TOKEN_SECONDS`) and
  the second leaves it. The reopen button opens the feature for an admin the
  way its slash command does (its panel when configured, else its setup; source
  `expired_button`). The sweep is unchanged. Both items are registered once in
  `setup_hook` (`views.routed_items`); pinned by
  `tests/behavioral/regressions/test_card.py`
  and `tests/behavioral/scenarios/test_card_flow.py`.
- **Language.** Every app command, slash or context menu, passes
  `KeikoTree.interaction_check` (`app/bot.py`) before it runs, which makes
  `interaction_language` (`app/core/servers.py`) the interaction's
  locale and keeps the reader's own in `reader_locale` (the translation reads
  it); components that are not a session call `interaction_language` in their
  own callback. A server with no saved settings (`ServerSettingsMissing`, the
  seconds between Keiko joining and saving its guess) is answered in the
  person's own language, the only fallback. A session opens in the language
  its opening interaction was given: the server's
  saved one, whatever the admin's Discord says, and `Origin.locale` keeps it.
  Every click on the session speaks it (`speak`, before anything reads
  `interaction.locale`), so a side action, an error and a confirmation answer
  in the language the screen is drawn in; a click on an unknown session asks
  `interaction_language` itself.
- **One lock per session, one first answer per interaction.** Two clicks on
  the same session run one after the other. Every first answer of an
  interaction (a defer, an edit, a message, a modal) goes through its
  `Answering` (`transitions.py`), whose lock the late-answer clock shares:
  discord.py reports an interaction answered only once the round trip
  returns, so the clock never sends a second first answer (40060). A modal is
  always the first answer of its interaction; an aside that answers by itself
  (`own_response`, the history) stops the clock first, and one that waits on an
  outside service answers before it asks (StreamElements' Comandos defers, then
  sends the list as a followup: `RecordsBrowser.send` and `PaginationView.send`
  follow up a deferred click).
- **Held while loading.** Where the adapter knowingly waits before it can
  draw (a lookup a modal needs, the previews a screen shows, a design drawn
  again, a file a modal took), the first answer disables every control of the
  message the click came from (`transitions.hold`); the next screen replaces it,
  and when nothing is drawn over it the controls come back (`release`). A click
  from another message is deferred. A modal that carries an accepted file reports
  it still unsent (`views.PendingUpload`): the runtime holds the card first, then
  sends the file to the dump channel for its permanent url, since a large picture
  or GIF takes longer than the three seconds a modal gets
  (`test_a_modal_with_an_image_is_answered_before_the_image_is_kept`).
- **Select options.** Every option of a select drawn from a text (the card's
  selects, a modal's select, and outside the forms `/setup`'s settings and a
  records list's filter) is built by `select_option` (`app/ui/select.py`), which
  moves the label's leading emoji into the option's emoji field when it is one
  emoji Discord takes there (`drawn_emoji`, `app/core/emoji.py`; a button's
  `:name:` is an application emoji, `application_emoji` in `views.py`): Discord draws
  that field as a picture on every system, where Windows draws a flag written in
  the label as its two letters (the time zones).
- **Effects.** `Render` edits the message in place, or sends the new screen
  and then deletes the old one when the flavour changes (a Components V2 card
  and an embed cannot share a message) or when a child opens from the
  manager panel, uploading with either the files the screen draws (3.6). `OpenModal` opens the modal; `ShowError` (a picker
  confirmed empty, a commit that failed), `Notice` (a short note, gone after
  `ViewConstants.ACTION_NOTICE_SECONDS`) and `Announce` (Keiko's embed of
  `commands.responses.<kind>` beside the screen, gone after the same time: a
  pause, an unpause, a typed mention taken out) and `Warn` (what Keiko kept or left
  out, on a warning embed of its own) are ephemeral follow-ups; a setup has no
  Cancelar, so no discard is ever confirmed: Voltar on the intro of a setup opened
  from /configurar gives it back to the page it came from (`ReturnToOpener`), and
  a setup left alone ends as `setup.abandoned`; `OpenChild`, `ResumeChild` and
  `ResumeParent` move between a parent and its child session; `Commit`
  calls the feature; `Finalize(kind)` closes the message with
  `commands.responses.<kind>`, and, for a session opened with an `ending`, a
  `Finalize` that turns the feature on or off draws the ending's view on its
  message and sends its card on a message of its own; `ReturnToOpener` closes a setup opened
  with a `back` from its first screen, drawing the back's view on its message; `RunAside` runs a help, history,
  preview or feature aside; `Ack` acknowledges and changes nothing.
- **Limits.** The compiler refuses a card that would exceed Discord's forty
  components (`CV2_MAX_COMPONENTS`), counted by `card_components`: the frame
  (the header, the step strip, the divider and the footer), each section's one text (its heading,
  its description and its lines, joined) and divider, its controls with their rows
  (`controls_drawn`: a select and its row, each select of a
  `selects` section, Edit and Reset for a section that keeps a default), one
  more for a picture (`pictured`), and the buttons below with their rows
  (Preview when declared, Back only on a card some step other than the intro
  comes before, `cards_with_back`). Only what can show together is counted
  together: each page of a setup (essentials, optionals) and the whole card of an
  edit, under each combination of the declared values the sections' rules read
  (`FormConstants.CARD_BRANCHES_MAX` at most, every section counted beyond it), so
  block links' blocked links and its exceptions, never shown in one mode, never
  add up. A `group` counts as what it draws on the card, its text and its button;
  the sections it holds count on the card only under the values where its rule
  hides it, since only then are they drawn there, and its own screen is counted
  apart (`group_components`: the frame with its strip and subtitle, its sections
  and Back; step 52 round 9, when Cargos por Reação's menu, 35 components drawn,
  was counted 47). Each is measured
  drawn inside the setup frame with its step strip: the largest card today is the
  birthday member's card at 36; block links with twenty-five links and every
  exception picked takes 19 in "Bloquear todos" and 24 in "Bloquear alguns", its
  exceptions screen 26 and 17, and auto roles' screen of five time roles 36
  (`test_every_card_with_its_controls_at_its_largest_fits_discord`,
  `test_the_block_links_card_and_its_exceptions_screen_fit_in_each_mode`,
  `test_the_auto_roles_card_ladder_screen_with_a_full_ladder_fits_its_estimate`). The renderer
  truncates select option text at `DiscordLimits.SELECT_OPTION_TEXT`.
- **Expiry.** The shared listeners (`app/core/events.py`) run `Runtime.sweep` every
  `ViewConstants.FORM_SWEEP_SECONDS`. A session is due when it sat idle for
  `ViewConstants.LONG_TIMEOUT_SECONDS` since its last accepted event and no
  child of it is still in use; it reaches `decide` as `Expired` and its journey
  closes. The message loses its buttons only while the latest interaction token
  is valid (`DiscordLimits.INTERACTION_TOKEN_SECONDS`); after that, the next
  click on the message draws the expiry (late clicks, above). Closed sessions past their deadline are
  forgotten. A closed, expired, discarded or previewed card keeps its texts
  and pictures and loses every control (but an expired one's Abrir de novo),
  the Edit or Add beside a heading included (`views.finalized_layout`: a section whose accessory is a button
  becomes its texts, a thumbnail stays;
  `tests/behavioral/regressions/test_panel.py`).
- **Layout.** `card_frame`, `card_header`, `card_row` and `card_footer`
  (`app/ui/embed.py`) hold the Components V2 frame, header, rows and footer
  (a form screen inside the setup frame of 3.6 draws its head through them too);
  the renderer (`app/forms/discord/views.py`) and the `/setup` card
  (`app/commands/setup/service.py`) both draw through them. A screen's own buttons sit below the card, outside its frame;
  a button that belongs to one part of the card (a section, a group's Edit, a
  design, a picker's options) stays inside.
- **Observability.** `observability.emit` is the only place a form's
  product events are emitted, from `Decision.analytics` (see
  `docs/analytics.md`); `log_decision` writes one line per decision and
  `log_effects` one per effect; `error_context` carries the session id,
  revision and definition version; the journey message follows the session.
  Form event traces are quiet: the journey is the only log message a session
  posts.

## 8. Adding a form

A form belongs to a command, and the command's folder holds all of it
(`docs/commands.md`). `make command name=<x> form=yes` writes the folder with
a form that compiles; then:

0. **The declaration**, `COMMAND = Command(...)` in
   `app/commands/<x>/__init__.py`, listed in `COMMANDS`
   (`app/commands/__init__.py`): the key, the cogs, `feature` (its module,
   or `None` for the generic one), the slash command's group, its /setup row
   (`on_setup`) and emoji, the
   permissions it needs and whether it assigns roles. Every list of
   features (/setup, the greeting, `feature_keys`, the feature health line)
   is read from these declarations through the registry, so it cannot drift.
   No field names its files: the copy and the form are the folder's
   `copy.yml` and `form.yml`. `tests/test_commands.py` refuses a command whose
   form does not compile, a YAML in the folder other than `copy.yml` and
   `form.yml`, or copy missing in a locale.
1. **The definition**, `app/commands/<x>/form.yml`: `steps:` composed from
   3.2, opening with `type: intro` and closing with `type: review`, every
   string in both locales, in schema order with each open block after the
   closed ones under its `# open:` line; the standard footer, the review's title and
   description and a card's title equal to the intro's are left to the defaults,
   and a text the vocabulary holds is named with `${ref.<name>}` (3.5).
   Its copy follows the setup screen standard of
   `.claude/skills/keiko-writing-style/SKILL.md`: the intro's `description`
   says directly what the command does (about 150 characters), a step declares
   a `subtitle` (its `title` and one-line `description`, about 100) only when it
   is one group among several, and a field that can stay empty goes to the
   optionals screen on a card that asks for one (`optionals_page`), or reads
   "(opcional)" after its label on a card that does not (3.3).
   `pytest tests/forms/form -q` compiles every form
   on disk; a bad rule or a missing locale fails there.
2. **The cog**, `app/commands/<x>/cog.py`: the slash command's body calls
   `open_feature(interaction, key)` (through the service's `manager`, the
   convention every feature follows), in a subgroup whose `namespace` is the
   command's `<key>.command.slash` block, under the group the declaration names.
3. **The copy**, `app/commands/<x>/copy.yml` beside it, every text in `en-us` and
   `pt-br` under a key relative to the command (its `slash` name and
   description, its /setup row under `setup` and `stats`, and every string
   only it shows), each in the block of the primitive that draws it
   (`docs/commands.md`), snake_case, a filled value written `$name`; an error a
   shared validator answers with is named by its block in the form
   (`error: <key>.ui.errors.<name>`), or goes to `app/languages/errors.yml` when
   several commands share it. Reuse `buttons.*` labels and `commands.responses.*`
   state messages before adding keys.

Persistence is generic (`GenericCogFeature`, `feature=None`) unless the
feature needs more; then the folder's `service.py` ends with a `FEATURE` that
fulfils section 6, and the declaration names it. A behavioral scenario in
`tests/behavioral/scenarios/` and a golden path in
`tests/behavioral/golden/paths/` pin what the admin sees
(`docs/form-scenario-testing.md`).

## 9. Decision order for a change

1. **YAML only**: compose the step types, sections, rules, validators,
   transforms and formats above.
2. **Reuse a capability**: a step type, validator or feature module already
   supports it, possibly with one more declared field.
3. **A new reusable primitive**: a step type, validator, transform, formatter or
   section type in its registry, generic by construction (no command key,
   no Discord, no session).
4. **An architecture exception**, declared and justified in the plan, never
   silent. The platform has none today; a command key in `app/forms/` is
   refused by `tests/test_structure.py`, and `command_key` by the boundary
   test.

## 10. Enforcement

- `tests/forms/test_boundary.py`: `discord` only under the adapter; the
  engine imports nothing internal but itself, `app/constants.py`,
  `app/core/calendar.py` and `app/core/commands.py` (which imports the forms
  only for its types); no `command_key`, no blocking call, no reflection
  outside the adapter, no comment longer than one line; and nothing in
  `app/core`, `app/commands`, `app/ui` or `app/integrations` redefines a
  public name the `responses` package owns (names only, not bodies).
- `tests/test_structure.py`: `app/forms/` imports no command and `discord`
  only in its adapter; `tests/test_structure.py`: the engine, the
  adapter and the shared feature modules name no command key; `tests/test_commands.py`:
  every declared form compiles and is the one in its command's folder;
  `tests/forms/features/test_features.py`: no folder holds a `feature.py`, and the
  `FEATURE` of a service is the `feature` its command declares.
- `tests/forms/test_invariants.py`: I1 to I9 of the review (one session one
  id and a strictly increasing revision; only `decide` changes a session; a
  closed session rejects change; the same event id applies once; an older
  expected revision is rejected; render is a pure function; a feature never
  receives the session; an invalid definition never compiles; every session
  names its definition version; the locale is normalized once).
- `tests/forms/form`, `tests/forms/actions`, `tests/forms/features`,
  `tests/forms/discord`: the compiler, `decide`, the rules, the session, the
  step types, the feature modules and the adapter choreography;
  `tests/forms/form/test_form_yaml.py` also refuses a YAML anchor or alias in
  a form or in the shared vocabulary and a text written out three times
  across the forms (3.5).
- `make lint`: `ruff` and `mypy --strict` over `app/forms/`, `app/data/`, the
  whole of `app/commands/`, the registry, dispatch, groups, copy loader and copy
  schema of `app/core/`, and the pagination, embeds, records browser and step
  strip of `app/ui/`, `ruff` also over `app/migrations/`, `tests/forms/` and
  `tests/core/`, plus `ruff check --select F401,F821` over the whole of `app/`
  (unused imports and undefined names), which is the only static check that
  reaches the rest of `app/core/`, `app/ui/` and `app/integrations/`; the
  style rules are `.claude/rules/code-style.md`, rules 13 onwards.
- `pytest tests/behavioral/golden -q`: the goldens are the UX contract; a
  diff that changes what an admin sees needs a row in `docs/ux-changes.md` before
  re-recording; one that moved only because the tests changed needs none.
