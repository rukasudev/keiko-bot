# Keiko form configuration reference

The map of the form engine (`app/forms/`): what a form declaration may say,
how the engine turns it into screens, where each extension point lives, and
what it takes to add a form. Read it before touching a YAML form, a step
type, a feature module or the Discord adapter. Every key a `form.yml` may hold is
in the generated YAML reference (`docs/yaml-reference.html`, and its text twin
`docs/yaml-reference/form-yml.md`, one heading per model); every screen the engine
draws is a component of the design system (`docs/design-system.md`, "Components").
The UX the engine must reproduce is pinned by the golden books
(`docs/form-scenario-testing.md`), and the UX contract is the header of
`docs/ux-changes.md`.

Core principle:

> **Python implements reusable capabilities. YAML combines those capabilities
> to create commands, forms, and interaction flows.**

## 1. Overview

A form is a short, guided session of one admin. Each command with a form keeps it
as the `form.yml` in its folder (`app/commands/<command>/`), beside its `copy.yml`
and, when it needs a feature module of its own, the `FEATURE` at the end of its
`service.py`; the registry finds the files beside the package (`form_file(key)`,
`app/core/commands.py`), and the engine reaches a command only through it. The two
files are the two halves of the document a command made from data will store
(`{copy, form}`), so they share one format and one validator.

The engine splits a session in layers with a fixed dependency direction:
features depend on the engine; the adapter depends on the engine and the
features; the engine depends on nothing internal but itself and the modules
`PLATFORM_READS` of `tests/forms/test_boundary.py` allows: `app/constants.py` and,
in `app/core/`, `calendar.py`, `commands.py` (the registry), `conditions.py` (the
`when` grammar), `design.py` (the design catalog), `emoji.py`, `facts.py` (the
facts and the context), `i18n.py` (the copy loader, through which it reads a
shared block's overrides), `markdown.py` (the text roles) and `tokens.py` (the
token reader).

| Layer | Package | Owns |
|---|---|---|
| What a form declares | `app/forms/form/form_yaml.py`, `app/forms/vocabulary.yml` | the typed schema the YAML is written in, the compiler, the registry and the source of definitions; the shared vocabulary (3.5) |
| The engine | `app/forms/form/` | the frozen session and its store (`form_state.py`), events (`events.py`), effects (`effects.py`), the screen model (`components.py`), the form's `decide` (`form.py`: what each click does) and the manager's (`manager.py`: the panel over a saved document, which opens the form as a child session and which the form never imports) |
| Actions and responses | `app/forms/form/actions/`, `app/forms/form/responses/` | one render and parse pair per step `type`; a response saved, validated, transformed, styled and summarised |
| Features | `app/forms/features/`, and the `FEATURE` at the end of a command's `service.py` | the `FeatureModule` contract, `GenericCogFeature`, `feature_for` and `SubscriptionFeature` (`subscriptions.py`), the base Twitch, YouTube, YouTube Live and Kick share; a command's own module turns answers into its document and back, commits, and adds side actions |
| Discord | `app/forms/discord/` | where sessions open and clicks land (`callbacks.py`), the screen drawn (`views.py`), the message replaced (`transitions.py`), the `custom_id` codec (`interactions.py`), observability (`observability.py`) |

Only the adapter imports `discord`. Nothing in `app/forms/` names a command
key, blocks the event loop, or reaches another feature's document; those
lines are enforced by `tests/forms/test_boundary.py` and, for the key literals,
`tests/test_structure.py`.

### Why the engine is shaped this way

A session is a frozen `FormSession` (`app/forms/form/form_state.py`) that only
`decide` replaces. `decide` (`form.py`, and the manager's own in `manager.py`) is
pure: given the definition, the session, an event and a `Context`, it returns a
`Decision` holding the next session, the effects to run (`Render`, `OpenModal`,
`Commit`, `Finalize`...), the rules it read and the analytics to emit. What one
command adds (its document, its commit, its side actions) is its `FeatureModule`, so
the engine never branches on a command. Discord lives only in the adapter,
`app/forms/discord/`, which turns a click into an event and runs the effects. So a
form is tested by calling it with data: compile a definition, hand `decide` a
session and an event, and assert the session and the effects that come back, with
no Discord and no database (`tests/forms/`). What an admin sees is pinned
on top of that by the golden books (`tests/behavioral/golden/`), so a change to the
engine that moves no screen moves no book.

## 2. Load and execution path

1. /configurar's `funcionalidade` option (`app/commands/setup/`) calls
   `open_feature(interaction, key)` (`app/forms/discord/callbacks.py`); a feature
   has no slash command of its own. The `/setup` buttons and every button that
   reopens a feature reach the same function through `run_feature_command`,
   beside it (`app.forms`), each caller passing its source.
2. `Runtime.open_feature` asks the feature module (`feature_for(key)`,
   `app/forms/features/__init__.py`, which reads the `feature` of
   `command_for(key)` in the registry) to `open` the guild: it answers with the
   saved document, or nothing. Nothing saved opens a `Setup` session, which
   the form decides; a document opens a `Manage` session over the manager
   panel, which the manager decides (`Runtime._decide` routes a session by its
   mode, and nothing else does).
3. The definition comes from the definition registry (`registry.get(key)`),
   which compiles the command's `form.yml` once per process through
   `compile_form` (`app/forms/form/form_yaml.py`). A definition that does not
   compile raises `CompileError` naming the form, the step, the field and the
   reason; it never reaches an admin.
4. Every interaction on a form message carries a `custom_id` of the shape
   `k:<session>:<revision>:<action>[:<arg>]` (`interactions.py`; a copy of the
   same action on one message reads `<revision>.<n>`, `views.Ids`). The adapter
   decodes it, takes the session's `asyncio.Lock`, turns the
   interaction into an event (`interactions.to_event`), runs the feature's
   `prefetch` when a submitted modal's validator needs an outside lookup
   (`lookups.lookup_for`), then calls `decide`, or `manager.decide` for a manage
   session, with one `Context` (`app/forms/form/actions/action.py`) the adapter
   and the engine fill.
5. `decide` is pure: it returns a `Decision` with the next session, the
   effects to run in order, the rules it evaluated and the analytics events
   to emit. The adapter stores the session (`put` bumps the revision;
   `remember` records a rejected event without bumping it), emits the
   analytics, logs one line, and the `Executor` runs the effects on Discord.
6. `Commit` hands the feature module the payload of the session (`commit(kind,
   payload, context)`); the outcome comes back to `decide` as `CommitSucceeded`
   or `CommitFailed`. A change saved from the panel closes nothing: the adapter
   reads the feature again (`Runtime._reopen`) and the manager draws the panel over
   what is saved now, on the same message (`Manager.commit_and_return`). Only the
   setup, the panel's Desativar (which asks first, `delete_screen` in `form.py`) and
   a commit that fails end with `Finalize(kind)`, which closes the message with the
   matching `commands.responses.<kind>` copy. Every setup ends with
   `Finalize("enabled")`: the summary becomes the activation card, whose one control
   opens the panel, and no panel is sent by itself
   (`tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`).
   A setup's save that leaves questions (`CommitResult.asks`) asks them first, in
   turn, over the summary's own message (`Runtime._ask_next`), and only once the
   last is answered does the message turn into the activation and each yes run its
   aside's `job` (`Runtime._settle`).
7. The caller of `open_feature(interaction, key, source=None, ending=None)`
   (also `run_feature_command(interaction, command_key, source, ending=)`)
   may hand an `ending` with the open, and the platform never learns who it
   is: no source string, command or screen is named under `app/forms/`
   (`test_the_platform_never_names_the_screen_that_opened_it`). The `Ending`
   (`app/forms/discord/transitions.py`) is called with how the feature ended,
   `enabled` or `disabled`: a setup or a manager opened with one starts on the
   message the click came from, ends by drawing the view the ending returns there,
   and sends its activation or deactivation card on a message of its own
   (`Executor.hand_back`; `tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`).
8. The same caller may hand a `back` (`open_feature(..., back=None)`): the
   setup's first screen then draws a Back that closes the session as a discard,
   and a manager's panel a Back that closes it quietly, each with
   `ReturnToOpener` in place of `Finalize` (`Context.back_to_opener`); a manager
   opened by its own command draws no Back.

## 3. The definition schema

`app/forms/form/form_yaml.py` is the whole vocabulary, and the YAML is
written in it: pydantic models that refuse an unknown field at every level
(`extra="forbid"`), carry both locales for every piece of copy, and are frozen
once built. What an author writes is the model's field name, in `snake_case`,
with no alias layer; a mapping whose keys the author chooses is an `Open[T]` under
its `# open:` line (code-style rule 27). Every field carries a `description` of
what it makes the bot do, so the reference generated from the models
(`docs/yaml-reference/form-yml.md`, a heading per model) is where a key's
behaviour is read; this section says what each model is for and which design
component draws it.

The root of a form.yml is closed (`docs/yaml-reference/form-yml.md`, "FormFile"):
`version` (the definition version a session is pinned to, `1` today), `steps`,
and `groups` (3.4). The form's key is its command's folder, never a field.

### 3.1 Common to every step

- Every step (`StepBase` in `form_yaml.py`, its fields listed under each step's
  heading of the reference): `type`, the discriminator, each type declaring only
  the fields it reads; `key`, the answer key; `title`, `description` and
  `footer`, each both locales or a `${ref.<name>}` (3.5), the description taking
  the tokens of `docs/commands.md`, "The token syntax"; `emoji`.
- Every step between the intro and the review (`ContentStep`): `appears_in`
  (`panel` keeps a step out of the setup), `when` (section 4) and `overrides`,
  texts that replace the step's own while their rule holds (section 4).
- A value format (`ValueFormat`) is one of `channel`, `role`, `user`, `bullet`,
  `code_block`, `numbered`, `code`, `boolean`, `customized`, `month_day`,
  `time_span`, `words` (words kept one per line, read on one line in backticks, the
  first `ViewConstants.WORDS_SHOWN` then how many more). A saved document keeps the
  style spellings released versions wrote in its `{style, values}` envelopes: `code_block` is saved as `code-block`,
  `month_day` as `mm_dd` and `customized` as `boolean-mode` (`stored_style` in
  `app/forms/form/responses/styles.py`), and a list as `composition`. A saved value
  reads in the format the definition declares today, the stored style being the
  fallback.

### 3.2 Step types

| `type` | What it is for | YAML reference | Component |
|---|---|---|---|
| `intro` | the first screen: what the feature does, then Configurar; its `thumbnail` and `description` head every later screen of the setup (3.6), and its `media` is the command's GIF, one per locale under `app/assets/intros/` | `docs/yaml-reference/form-yml.md`, "IntroStep" | `docs/design-system/components/intro.md` |
| `text` | one typed value on a card of one item, its modal checked by a validator, with the picture of the account a lookup found (`image`, `about`) | `docs/yaml-reference/form-yml.md`, "TextStep" | `docs/design-system/components/text.md`, `docs/design-system/components/looked_up_picture.md` |
| `single_choice` | one question answered by a button per option, or a block per option when every option has a `description` | `docs/yaml-reference/form-yml.md`, "SingleChoiceStep" | `docs/design-system/components/single_choice.md` |
| `card` | a Components V2 card of settings whose sections each edit part of the answer (3.3) | `docs/yaml-reference/form-yml.md`, "CardStep" | `docs/design-system/components/card.md`, `docs/design-system/components/optionals_page.md` |
| `list` | a list of items, each built by a child session over `steps` (3.4) | `docs/yaml-reference/form-yml.md`, "ListStep" | `docs/design-system/components/list.md`, `docs/design-system/components/member_picker.md` for a list keyed by members |
| `review` | the last screen: the panel's blocks with their Edits, then Confirm, which saves and turns the summary into the activation card; its `required` is the form's own rule at Confirm, held on the panel too | `docs/yaml-reference/form-yml.md`, "ReviewStep" | `docs/design-system/components/review.md`, `docs/design-system/components/activation.md` |

A card's `required`, `preview`, `default_overrides` and `fields` are read in
`CardRequired`, `CardPreview`, `DefaultsOverride` and `CardField` of the same
reference.

### 3.3 Card section types

A `CardStep` declares `sections`, each with its `type` first, then the fields
every section shares (`SectionBase` in `form_yaml.py`: `key`, `emoji`, `label`,
`description`, `keys`, `image`, `about`, `when`, `appears_in`), listed under each
section's heading of the reference. Every section that picks draws its control on
the card itself; a section typed in a modal keeps the button that opens it.

| `type` | What the admin does | YAML reference | Component |
|---|---|---|---|
| `title_content` | keeps the command's default title and body or types both in a modal | `docs/yaml-reference/form-yml.md`, "TitleContentSection" | `docs/design-system/components/field.md` |
| `file_upload` | keeps the default image or uploads one, checked before it is kept | `docs/yaml-reference/form-yml.md`, "FileUploadSection" | `docs/design-system/components/field.md` |
| `channel_select` | picks one channel on a native select | `docs/yaml-reference/form-yml.md`, "ChannelSelectSection" | `docs/design-system/components/field.md` |
| `user_select` | picks one member on a native member select, the key of a list of members | `docs/yaml-reference/form-yml.md`, "UserSelectSection" | `docs/design-system/components/field.md` |
| `value_select` | picks one of the declared options on a select (Sim / Não for a yes or no) | `docs/yaml-reference/form-yml.md`, "ValueSelectSection" | `docs/design-system/components/field.md` |
| `modal_input` | types one or more texts in a modal, with an optional select and image | `docs/yaml-reference/form-yml.md`, "ModalInputSection" | `docs/design-system/components/field.md` |
| `multi_select` | picks several of the declared options on a select | `docs/yaml-reference/form-yml.md`, "MultiSelectSection" | `docs/design-system/components/field.md` |
| `selects` | picks channels or roles on one or more native selects | `docs/yaml-reference/form-yml.md`, "SelectsSection" | `docs/design-system/components/field.md` |
| `list` | draws a list step of the form on the card, its Add and Remove beside it. Declare it `appears_in: setup` when an edit of the card must not add to the list | `docs/yaml-reference/form-yml.md`, "ListSection" | `docs/design-system/components/list.md` |
| `group` | gathers other sections of the card behind a button, on a screen of their own | `docs/yaml-reference/form-yml.md`, "GroupSection" | `docs/design-system/components/group.md` |
| `design_select` | picks a banner design, its preview drawn under it | `docs/yaml-reference/form-yml.md`, "DesignSection" | `docs/design-system/components/design_gallery.md` |
| `messages` | keeps Keiko's messages, writes the admin's own, or, with `offers_none`, sends none | `docs/yaml-reference/form-yml.md`, "MessagesSection" | `docs/design-system/components/messages.md` |
| `value_texts` | gives each value another section picked a text of its own (an emoji per role) | `docs/yaml-reference/form-yml.md`, "ValueTextsSection" | `docs/design-system/components/value_texts.md` |

What the models do not say and an author needs:

- A card marks a field that can stay empty (not required, no default) in one of two
  ways, never both on one card: `optionals_page: true` when several such fields
  would bury the essentials, or "(opcional)" after the label, the default, when the
  card is short and only a field or two can stay empty (`optional_sections`,
  `marked_optional` and `can_stay_empty` in `form_yaml.py`). An asterisk marks a
  required field only while it is empty.
- Card selections are drafts until Done: the card keeps its values on Back and on a
  failed validation. A refused value is told on an ephemeral message of its own,
  below the card (`ShowError`), never as a line inside it: a section's validator
  answers with the message of the error block it names (`<key>.ui.errors.<name>`,
  or a shared `errors.<name>`) and its modal opens again with what the admin typed;
  the block decides how it is told, a red embed, or, with `refusal: field`, its
  message alone on a plain line that removes itself. A value is refused where it is
  entered (code-style rule 31).
- The compiler refuses a card that would exceed Discord's forty components (section
  7).

### 3.4 Lists and panel groups

- A `ListStep` declares `items` (`ItemsSpec`: `max`, `min`, `unique`, `name`,
  `label`) and `steps`, the sub-form each item runs as a child session; the
  document keeps the list under the step's `key`. `unique.key` is the item key two
  items may not share and what an admin knows an item by; a list keyed by a member
  (its `unique.key` picked on a `user_select`, `picks_a_member` in `form_yaml.py`)
  asks for members on a member select (`docs/design-system/components/member_picker.md`).
  A child session sees its parent's answers through the `parent.` scope (section 4).
- `edit`, `remove`, `search`, `counter` and `last_item_warning` decide how the list
  reads and is edited on the panel and the review
  (`docs/yaml-reference/form-yml.md`, "ListStep"); `list_adder`, `list_bullets`,
  `list_remover` and `item_heading` in `responses/summary.py` draw it, the same on
  the card, the panel and the review (`docs/design-system/components/list.md`).
- A list's `unique.key` already listed is refused as it is entered on the card that
  adds the item (`_refused_as_listed` and `_typed_as_listed` in `form.py`,
  `errors.item_already_listed`); `Manager.item_finished` keeps a backstop for a
  race at save
  (`tests/behavioral/contracts/test_a_value_is_refused_where_it_is_entered.py`).
- An item's bookkeeping keys are never a line or an answer of the item, the way a
  document's are not.
- A heading several steps share is declared once in the root `groups`
  (`docs/yaml-reference/form-yml.md`, "PanelGroupSpec"), and a card, a list or a
  card field joins it with `group: <id>`; the compiler refuses an id the root does
  not declare, a group no step names, and a `group` inside a list's items. `opens`
  says where its rows are edited (inline, on a screen of their own behind one Edit,
  or from a button on the panel's last row) and `collapsed` draws a list of the
  group as one line beside the group's Edit (`docs/design-system/components/group.md`).
- On the panel every visible step is a block with an Edit beside what it opens
  (`panel_rows` and `panel_groups` in `responses/summary.py`, which the review draws
  too), a card's keys in the order the card draws them (`CardStep.drawn_keys`). A
  list's row wears the emoji of the card section that draws the list while that
  section is shown, and an item drawn block by block is headed by its first step's
  title and its number (`item_heading`). How each value reads is `docs/design-system/components/review.md` and
  `docs/design-system/components/panel.md`, and a looked-up account's picture
  `docs/design-system/components/looked_up_picture.md` (`app/forms/form/profiles.py`).
- A feature adds to the panel through `PanelExtras` (section 6), each of its
  `rows` naming the `key` of the step whose block it joins.

### 3.5 The shared vocabulary: fallbacks and refs

`app/forms/vocabulary.yml` is the copy every form shares, each text in both
locales, read once into a `Vocabulary` (`shared_vocabulary()` in
`form_yaml.py`). A step writes only what differs from it:

- `fallbacks` is what a step reads in place of a field it leaves out (named
  apart from a card's `defaults`, which seed its state). A step without
  `footer`, at any depth, reads `fallbacks.footer`, the bug-report line;
  `footer: null` keeps a step without one. A review without `description` reads
  `fallbacks.review_description`, the sentence that names the command it turns
  on. A card or the review among the form's own steps, without `title`, reads the
  intro's title; a list's item card writes its own, and the compiler refuses one
  that does not.
- `texts` are the texts a form names with `${ref.<name>}` wherever a text in
  both locales is allowed (a title, a label, a modal field's label, an option,
  a card's default): `label: ${ref.channel}`, a field written only as the token
  taking the text in both locales. The compiler refuses a name the vocabulary
  does not hold, naming the closest one.

Both are written out before the models validate anything (`written_out(key,
raw)`, which `compile_form` validates), and a reader outside the engine walks the
compiled definition from the registry. A text that three fields of the forms
would write out belongs in `texts` or in a default
(`test_no_text_is_written_out_three_times_across_the_forms`).

No `copy.yml`, no `form.yml` and not the vocabulary use YAML anchors or aliases
(`&name`, `*name`, `<<:`): a database document cannot hold them, and the defaults
and the refs solve repetition the same way in a file and in a document
(`test_no_command_and_not_the_shared_vocabulary_writes_a_yaml_anchor_or_alias`;
`strict_yaml` refuses one at load too, and a key written twice, in either file).

### 3.6 The setup frame

Every screen a form session draws (a setup, its children, and a child the panel
opens) is a Components V2 card inside one frame, stamped in one place:
`Form.stamped` (`form.py`) puts each screen of a decision `in_frame`
(`actions/action.py`), a modal staying a modal. Nothing a form declares draws it:
the frame reads the intro's title, emoji, description and `thumbnail`
(`setup_frame` builds the `Frame`, `components.py`), the review heads it with its
own title, and while the feature has nothing saved the footer counts the step and
the step strip draws it (`texts.setup_frame.step`, `strip_png` in
`app/ui/step_strip.py`). How it reads is `docs/design-system/components/setup_frame.md`.

The buttons below a setup screen come from `setup_buttons` and `card_buttons`
(`actions/action.py`), never a Cancel: a blue Configurar on the intro, a blue
Avançar on a step, a green Confirmar on the last screen and on a step that saves,
a grey Pré-visualizar first when declared, each followed by a grey Voltar when
there is somewhere to go back to. A screen's own buttons sit below the card; a
button that belongs to one part of the card stays inside.

## 4. The `when` grammar

One grammar serves `when` on a step and on a card section, the `when` of each
of the `overrides` of a step, a group or a card's `required` and defaults, and
the `when` of each of the `overrides` of a copy block (`docs/commands.md`,
"Overrides and facts"). Of a list of overrides the first whose rule holds wins
and replaces only the texts it writes (`winner` in `app/core/conditions.py`,
`overridden_text` in `form_yaml.py`). The grammar and its evaluator live in
`app/core/conditions.py`, pure, so the form engine and the copy primitives read
the same one; the compiler checks every rule of a form before the form exists, and
the copy loader every rule of a copy file. In a form a key reads the form's own
answers, as below; in a copy file a key is a fact's address,
`<owner>.facts.<name>`.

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
| Card section types | `SECTION_KINDS` in `app/forms/form/actions/configuration_card.py`, one `SectionKind` per YAML `type`: `press` (what its button opens; none for a section drawn only as its controls), `change`, `preview` (its lines), `reset`, `custom`, `controls` (what it draws on the card), `portrait` (its picture is a person's, drawn small), `seed` (the state it starts from), `screen` (the screen of its own entries), `entry` (the modal one entry opens) and `buttons` (drawn under its lines in place of its Edit); what a section declares is asked of its model (the methods of `SectionBase` in `form_yaml.py`), never of its class | the thirteen types of 3.3 |
| Validators | `VALIDATORS` in `app/forms/form/responses/validations.py`; each declares `needs` (`answers`, `items`, `external:<service>`, `upload`, `server_emojis`) so the adapter prefetches before `decide`, the `facts` its error reads, the `params` its declaration must give (`validation: {name, params}`, an `Extension`; the compiler refuses any other set of params, and `upload` anywhere but a `file_upload`) and what it `keeps` in place of what was typed | `registered_and_found` (a name the saved items repeat or the lookup does not find), `registered_found_and_counted` (the same, and a lookup that reads zero), `link_or_domain`, `date` (a day its `month` does not have), `time_span` (an `amount` and `unit` outside `FormConstants.TIME_SPAN_AMOUNT_MIN` to `TIME_SPAN_AMOUNT_MAX`, or longer than `TIME_SPAN_YEARS_MAX` years), `image` (a PNG, JPEG, GIF or WEBP within `DBConfigs.IMAGE_MAX_BYTES` and `IMAGE_MAX_PIXELS`), `emoji` (one the server lacks or Keiko cannot use; it keeps a server's emoji as `<:name:id>`), `word_list` (a `*` typed in a word, answered `<error>_wildcard`, since how a word matches is a choice of its own; no word, more than `DiscordLimits.AUTOMOD_KEYWORDS` words or one longer than `AUTOMOD_WORD_LENGTH`, Discord's limits for an AutoMod keyword rule less the two wildcards a match may add, answered `<error>_refused`; `error` names the command's error blocks) |
| Transforms | `TRANSFORMS` in `app/forms/form/responses/transforms.py`; a `Transform` names its `part_keys`, `value_key`, `style`, `serialize` and `hydrate`; `transform: {name}` takes no `params` | `mm_dd_date_parts`, `normalize_link` |
| Normalizers | `NORMALIZERS` in `app/forms/form/responses/transforms.py`, one `Normalizer(apply, announce)` each, named by `normalize: {name}`, with no `params`; an `announce` sends `commands.responses.<announce>` once whenever it changed what the admin typed | `handle`, `lowercase`, `without_group_mentions` (a group or role mention goes on save), `word_list` (words typed apart by commas or lines kept one per line, trimmed, in lower case, once each), `calendar_span` and `emoji`, the last two read by a `unique.normalize` |
| Formatters | `STYLES` and `format_value` in `app/forms/form/responses/styles.py`; `stored_style` maps a declared `format` to the style it reads and is saved in | the formats of 3.1 |
| Copy tokens | the one syntax of `app/core/tokens.py` (`docs/commands.md`, "The token syntax"), given values by `apply_tokens` (`app/forms/form/actions/action.py`): an answer through `TOKEN_FORMATTERS` and the value formats (`responses/styles.py`), a `${plural...}` by `count_of` (`app/core/conditions.py`), and a `${context.<name>}` declared in the `context:` of `app/core/global.yml`, `commands` and `groups` written in before the form compiles (`with_context`, `app/core/facts.py`) and the rest filled in `Runtime._context` from `Opened.values` and the server's settings | `host` and the formats, `plural`; context `commands.<key>`, `groups.<group>`, `server_name`, `prefix`, `server_language`, `server_timezone`, `command` and the feature's own values (`members_count`, `bots_count`) |
| Copy resolution | `text(key, locale)` and `normalize_locale` in `app/forms/form/copy.py` | reads the copy `ml` reads (`app/core/i18n.py`): the shared files of `app/languages/` and each command's `copy.yml`; a form names an error of its command by its full block, `error: <key>.ui.errors.<name>`, and `error_message` reads its `message` |
| Definitions | `DefinitionSource` (`load`, `list`) in `app/forms/form/form_yaml.py` | `DiskSource` over each command's `form.yml`, found by `form_file(key)` (`app/core/commands.py`) and read whole through `strict_yaml` |
| Shared vocabulary | `shared_vocabulary()` in `app/forms/form/form_yaml.py`, over `app/forms/vocabulary.yml` (3.5) | `fallbacks` (`footer`, `review_description`) and the `texts` a `${ref.<name>}` names |
| Features | the `feature` of each `Command` (`app/core/commands.py`); `feature_for(key)` in `app/forms/features/__init__.py` asks the registry for it | the `FEATURE` of eleven command folders: `birthdays`, `block_links`, `block_words`, `kick`, `reaction_roles`, `roles`, `stream_elements`, `twitch`, `welcome`, `youtube` and `youtube_live`; a command with a form and no `feature` gets `GenericCogFeature`, and a key no command declares is refused |

An extension may: register a step type, a pure validator with its `needs`,
a transform, a formatter, a card section type; provide a `FeatureModule`.
An extension may not: change the session, call Discord, read another
feature's document, or receive a command key. A validator returns the
error key or `None`; the step turns it into a `Refusal` that names its
`target` (the step key, or `section:<n>` of a card), the `inputs` typed and,
for a card confirmed incomplete, the `missing` keys. `Form.refuse` draws the
screen that asked again and answers with the error block's message
(`error_message`, `app/forms/form/copy.py`) on an ephemeral message of its own
(`ShowError`), the modal reopening with what was typed. `setup.required_missing` is
emitted only for missing fields, every other refusal emits
`setup.validation_failed`, whose `error_key` is the error's bare name in kebab-case
(`youtuber-not-found`), the spelling released versions recorded
(`_recorded_error` in `form.py`; `docs/analytics.md`).

## 6. Feature modules

`FeatureModule` (`app/forms/features/feature.py`) is what a feature
contributes, and nothing more:

| Member | Role |
|---|---|
| `key` | the form key |
| `open(context) -> Opened` | the saved document and its `PanelExtras` (`rows`, `pages`, `found`, `info`, `actions`...), its previews, or an empty `Opened` for setup; `refusal` names an error key when the feature cannot open; `values` are the `${context.<name>}` values its copy reads |
| `prefetch(lookup, context)` | the external data a submitted modal asks for (`lookup.services`, the `external:<service>` needs of its validator, for `lookup.value`, the typed value); the adapter holds the card while it runs |
| `pictures()` | the files of the repository its screens draw by link, uploaded once when the bot is ready (none by default) |
| `to_document(answers, locale)` / `from_document(document)` | answers to the persisted document and back, any schema version |
| `commit(kind, payload, context) -> CommitResult` | writes what `kind` asks (`setup`, `edit`, `toggle`, `edit_item`, `add_item`, `remove_item`, `pause`, `unpause`, `disable`), records the audit event, and reports `written` and `external` so a failure midway can say what happened, and `asks`, the `FollowUp(aside, values)` questions the adapter asks right after the save (section 2) |
| `asides()` | read-only side actions by button action name (`AsideAction(handler, defer, own_response, cooldown, confirm)`), one of them for one item of the list (`aside:<name>:<key>$<index>`); `GenericCogFeature` gives every feature `stats`, and a feature that adds its own merges `super().asides()` |
| `responses_for_preview(answers, locale)` | the answers in the shape the preview functions read |
| `responses_for_aside(answers, locale, index)` | the same rows with the list replaced by the item at `index`, from the answers on a form and from the saved document on the panel |

A question an aside asks is drawn as its response block says: an embed with
`ConfirmActionView`, or, with `card: true`, a card whose yes draws its answer over
the question and whose Cancel takes it away (`app/ui/confirm_action.py`,
`docs/design-system/components/question.md`).

The list and choice commits apply each change to the settings as they are saved
when the admin confirms (`saved_document`, `saved_list`, read through the
feature's `normalized`): `toggle` sets one option to the state its button asked
for (`turned_on`), so the same click from two screens gives the same choice, and
the item commits find the edited or removed items by the content the panel showed
(a removal names `indexes` and the `items` they held, and takes every one of them
or none, never leaving a `required` list empty), refuse a `unique.key` value
already listed (`DuplicateItem`), keep on an edited item the `state` Keiko keeps
about it (an item's bookkeeping, never an answer: the reaction roles menu's id),
and write only while nobody changed the value meanwhile
(`data().guild_cogs.update_cog_if_unchanged`); otherwise `ListChanged` saves
nothing. A refusal drops the cached document, the adapter reads the feature again
(`Runtime._reopen`) and the manager answers with the screen redrawn, or, once the
feature is gone, `Finalize("closed")`; it emits no event, and only a commit that
fails the session emits `feature.commit_failed`.

What a change needs outside runs before the write (`before_item_added`,
`before_item_replaced`) and is let go when the write fails (`save_or_let_go`);
what it leaves outside runs after it (`after_item_replaced`, `after_item_removed`,
`after_disable`), best-effort and logged when it fails (`best_effort`); what may
take long (default roles giving the saved roles to every member already in the
server) starts after the commit through `in_background`, best-effort too, and the
commit never waits for it, so the answer to the click stays in time.

A feature never sees the session, never renders, and never reaches another
feature's document. `GenericCogFeature` (`app/forms/features/feature.py`)
covers the common case: one `guild.cogs` document per guild and feature
(`_id` `{guild}:{cog}`), lifecycle through `insert_cog_event`. End the
command's `service.py` with a `FEATURE` of its own only when that is not enough:
birthdays write members; twitch, youtube, youtube_live and kick subscribe through
the shared `SubscriptionFeature` of `app/forms/features/subscriptions.py`; welcome
renders banners; block_links normalizes a document older than its card;
reaction_roles keeps its menus posted; roles gives roles and asks before it
syncs; stream_elements fetches a streamer's commands and fills its panel's info;
block_words keeps one AutoMod keyword rule in step with its document (created on
the setup, edited, disabled while paused, created again when Discord lost it,
deleted with the feature), adds to each word the wildcards its saved match asks for,
and refuses to open while Keiko cannot manage the server.

Documents keep the persisted shape `{style, values}` per key that every
reader outside the forms depends on, with the style spellings released versions
wrote (3.1); `app/forms/form/responses/responses.py` is the one place that shape
is built and read. A runtime reader reads it through the read model there:
`document_values` for the settings and `list_values` (each item through
`item_values`) for a list give machine values, the `_raw_value` beside a label and
never the label; saved items keep their labels in `value`, because v0.9.0 shows
and matches them.

## 7. The Discord adapter

- **Codec and stale clicks.** Every component id says which session, seen
  at which revision, doing what. A duplicate `event_id` is applied once; a
  click from an older revision gets the current screen drawn again and no
  notice (`Engine.redraw`). A session id names its feature
  (`<feature>-<16 hex>`, `form_state.feature_of`).
- **Late clicks.** No view outlives its session or a restart, so a later click
  reaches the bot by its custom id alone (`views.LateComponent`, a `DynamicItem`;
  `Runtime.late` for a modal) and, once the session is gone, edits its own message
  to the expiry with one **Abrir de novo** (`views.ReopenButton`), which opens the
  feature the way its slash command does. That view has no timeout, since a view
  that times out unregisters every dynamic route it holds; each route claims a
  click first (`Runtime._claim`), so a click is applied once.
- **Language.** `KeikoTree.interaction_check` (`app/bot.py`) makes
  `interaction_language` (`app/core/servers.py`) every app command's locale. A
  session opens in the server's saved language, kept by `Origin.locale`, and every
  click on it speaks that language (`speak`).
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
- **Held while loading.** While the adapter waits on a lookup, a preview or a
  file, the first answer disables the message's controls (`transitions.hold`)
  until the next screen replaces it or they come back (`release`). Every call to
  Discord is bounded by `ViewConstants.DISCORD_CALL_SECONDS` (`_bounded`), and a
  click none of whose answers reached Discord puts the session back
  (`InMemorySessionStore.restore`).
- **Pictures.** Every picture a setup screen draws is uploaded once when the bot
  is ready and kept by link (`keep_setup_pictures` in `callbacks.py`,
  `app/core/images.py`); one with no link yet goes as a file of the message. The
  tests keep the shelf empty and never upload in the background
  (`tests/conftest.py`), so a screen carries its files; a test that keeps the
  pictures first (`keep_setup_pictures`) walks the warm path. A command with design
  previews (welcome) draws them only once its first screen went out
  (`Session.draw_previews`), so the open's send never waits on two banner uploads.
- **Effects.** `Render` edits the message in place, or sends the new screen
  and then deletes the old one when the flavour changes (a Components V2 card
  and an embed cannot share a message) or when a child opens from the panel.
  `OpenModal` opens the modal; `ShowError`, `Notice`, `Announce` and `Warn` are
  ephemeral follow-ups beside the screen; `OpenChild`, `ResumeChild` and
  `ResumeParent` move between a parent and its child session; `Commit`,
  `Finalize`, `ReturnToOpener` and `RunAside` are section 2's and section 6's;
  `Ack` changes nothing. A setup has no Cancelar: one left alone ends as
  `setup.abandoned`.
- **Limits.** The compiler refuses a card that would exceed Discord's forty
  components (`CV2_MAX_COMPONENTS`, `card_components`). Only what can show
  together is counted together: each page of a setup (essentials, optionals) and
  the whole card of an edit, under each combination of the declared values the
  sections' rules read (`FormConstants.CARD_BRANCHES_MAX` at most, every section
  counted beyond it), so block links' blocked links and its exceptions, never
  shown in one mode, never add up.
  `test_every_card_with_its_controls_at_its_largest_fits_discord` holds it. The test
  doubles refuse what Discord refuses (`refuse_modals_over_limits`,
  `refuse_duplicate_custom_ids` in `tests/mocks/discord.py`).
- **Expiry.** `Runtime.sweep` runs every `ViewConstants.FORM_SWEEP_SECONDS`; a
  session idle for `ViewConstants.LONG_TIMEOUT_SECONDS` with no child in use
  reaches `decide` as `Expired`. A closed, expired, discarded or previewed card
  keeps its texts and pictures and loses every control but an expired one's
  Abrir de novo (`views.finalized_layout`).
- **Layout.** `card_frame`, `card_header`, `card_row` and `card_footer`
  (`app/ui/embed.py`) draw every Components V2 card, the form's and `/setup`'s,
  and every screen names the design component that draws it (`Screen.component`).
- **Observability.** `observability.emit` is the only place a form's
  product events are emitted, from `Decision.analytics` (see
  `docs/analytics.md`); `log_decision` writes one line per decision and
  `log_effects` one per effect; `error_context` carries the session id,
  revision and definition version. Form event traces are quiet: the journey is
  the only log message a session posts.

## 8. Adding a form

A form belongs to a command, and the command's folder holds all of it
(`docs/commands.md`). `make command name=<x> form=yes` writes the folder with
a form that compiles; then:

0. **The declaration**, `COMMAND = Command(...)` in
   `app/commands/<x>/__init__.py`, listed in `COMMANDS`
   (`app/commands/__init__.py`): the key, the cogs, `feature` (its module,
   or `None` for the generic one), the slash command's group, its /setup row
   (`on_setup`) and emoji, the permissions it needs and whether it assigns
   roles. Every list of features is read from these declarations through the
   registry, so it cannot drift.
1. **The definition**, `app/commands/<x>/form.yml`: `steps:` composed from
   3.2, opening with `type: intro` and closing with `type: review`, every
   string in both locales, in schema order; what the defaults give is left to them,
   and a text the vocabulary holds is named with `${ref.<name>}` (3.5). Its copy
   follows `.claude/skills/keiko-writing-style/SKILL.md`, and its screens are
   picked from the design system (`docs/design-system.md`, "Flows").
   `pytest tests/forms/form -q` compiles every form on disk.
2. **The declaration**, `app/commands/<x>/__init__.py`: `on_setup=True`, its
   `emoji` and its `category`, so /configurar lists it on its category page and
   offers it in its `funcionalidade` option; a feature writes no cog to open its
   form (a cog only for its own loops or member commands).
3. **The copy**, `app/commands/<x>/copy.yml` beside it, every text in `en-us` and
   `pt-br` under a key relative to the command, each in the block of the
   primitive that draws it (`docs/commands.md`), a filled value written `$name`;
   an error a shared validator answers with is named by its block in the form
   (`error: <key>.ui.errors.<name>`), or goes to `app/languages/errors.yml` when
   several commands share it. Reuse `buttons.*` labels and `commands.responses.*`
   state messages before adding keys.

Persistence is generic (`GenericCogFeature`, `feature=None`) unless the
feature needs more; then the folder's `service.py` ends with a `FEATURE` that
fulfils section 6, and the declaration names it. A behavioral scenario in
`tests/behavioral/scenarios/` and a golden book in `tests/behavioral/golden/` pin
what the admin sees (`docs/form-scenario-testing.md`).

## 9. Decision order for a change

Pick the first option that fits, in the order of
`.claude/rules/implementation-planning.md`, "Decision order".

## 10. Enforcement

The tests that hold the platform's rules:

- `tests/forms/test_boundary.py`: `discord` only under the adapter; the engine
  imports nothing internal but itself and `PLATFORM_READS` (section 1); the form
  never imports the manager; no `command_key`, no blocking call, no reflection
  outside the adapter, no card section dispatched by its class; the code-style
  rules the platform holds (13, 19, 20, 30); no look outside the design catalog;
  and no shared layer redefines a public name the `responses` package owns.
- `tests/test_structure.py`: `app/forms/` imports no command and `discord` only in
  its adapter, and the engine, the adapter and the shared feature modules name no
  command key.
- `tests/test_commands.py`: every declared form compiles and is the one in its
  command's folder, every feature module is the `FEATURE` at the end of its
  command's `service.py` and the `feature` its command declares, and no folder
  holds a feature module of its own.
- `tests/forms/test_invariants.py`: the invariants I1 to I9 (one session one id
  and a strictly increasing revision; only `decide` changes a session; a closed
  session rejects change; the same event id applies once; an older expected
  revision is rejected; render is a pure function; a feature never receives the
  session; an invalid definition never compiles; every session names its
  definition version; the locale is normalized once).
- `tests/forms/form`, `tests/forms/actions`, `tests/forms/features`,
  `tests/forms/discord`: the compiler, `decide`, the rules, the session, the step
  types, the feature modules and the adapter choreography;
  `tests/forms/form/test_form_yaml.py` also refuses a YAML anchor or alias and a
  text written out three times across the forms (3.5).
- `tests/test_yaml_reference.py` and `tests/test_yaml_layout.py`: every field of
  `form_yaml.py` has a description, a role and a current Portuguese, and every
  `form.yml` is written in schema order.
- `tests/behavioral/contracts/`: what every form keeps (a value refused where it
  is entered, every screen made of catalog components).
- `pytest tests/behavioral/golden -q`: the golden books pin what an admin sees;
  a diff that changes what an admin sees needs a row in `docs/ux-changes.md`
  before re-recording, and one that moved only because the tests changed needs
  none.
- `make lint` (its file list is the `lint` target of the Makefile) runs `ruff` and
  `mypy --strict`; the style rules are `.claude/rules/code-style.md`, rules 13
  onwards.
