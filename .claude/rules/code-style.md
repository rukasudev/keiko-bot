# Code style rules

Patterns established through PR review. Every one of these was pointed out by the
maintainer on real code; do not reintroduce them. Each rule says what to do, shows the
wrong and the right form where one exists, and names the test that holds it. The
mechanism behind a rule (how copy, facts and tokens are read) lives in
`docs/commands.md`, at the section the rule names. Each rule ends with what holds
it: a test or `make lint`, or the review (`keiko-architecture-review`, step Code
standards). `make fix` applies the rules that need no judgement (13, 20, 30, 32, 33
and 34) over `app`, `scripts` and `tests`; the migrations already applied (schema
0001-0009 and data 0001-0018) are outside every layout rule, since the runner hashes
their bytes (rule 9).

## 1. No narrative comments in code

Do not write comments that explain design rationale, history ("this used to break
because..."), or anything the code already says. Multi-line comment blocks are never
acceptable. Design rationale belongs in `docs/`, the commit message, or the PR
description — not in the source.

```python
# WRONG
# Never clear_items() here: the ViewStore reads `item.view` live, so
# clearing a view whose message is still on screen kills every button
# the user can see. The transition below replaces the message.
parent_view = self.view

# RIGHT
parent_view = self.view
```

The rare fact that is essential and impossible to express in code may keep ONE short
line. Short docstrings on public modules/classes/functions are fine; docstrings never
appear mid-function.

Held by: `test_no_comment_block_longer_than_one_line` (`tests/test_structure.py`,
the whole tree); a one-line narrative comment: review.

## 2. Magic values become constants in `app/constants.py`, looks become tokens

Never define module-level constants in `app/ui/` or a command's folder. A shared or
tunable value (a Discord limit, a window in seconds, the blank name of a field that
carries only its value) goes to the matching class in `app/constants.py`
(`DiscordLimits`, `Commands`, `Style`...: `Style.BLANK_FIELD_NAME`). A look is a
token of the design catalog instead: a colour, a picture of Keiko, a button's look,
a text role and a copy budget live in `app/design/tokens.yml`, read through
`app/core/design.py` (`colour("danger")`, `picture("nerd")`,
`platform_colour("kick")`, `markdown_of("label")`; the copy budgets by the tests,
`tokens().interface.limits`), never as a hex, a URL or an emoji literal in the code.

A button's look is its component's row (`button_row`, `one_button`, `look()`; a
command's own button writes its `style` and `emoji` beside its label in its copy.yml),
and every card names the component that draws it (`Screen.component`,
`component_frame`). How a screen is picked from the catalog: CLAUDE.md, "Building a
screen from the design system".

`tests/forms/test_boundary.py` refuses in `app/forms`, `app/ui`, `app/commands`
and the log channels' cards (`app/core/log_cards.py`) a colour written in code and a
style or an emoji written in a button's own call, and anywhere in `app/` the address
of a picture of Keiko. Two lists keep looks in code, and both only shrink:
`KEPT_LOOKS` (the page arrows) and `KEPT_OPERATOR_LOOKS` (the team's own screens on
the admin server); the old log embeds' looks (`LogTypes`) sit outside the scan.

Held by: `tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`
and `tests/forms/test_boundary.py` (`test_a_button_reads_its_look_from_the_design_catalog`,
`test_no_colour_is_written_outside_the_design_catalog`).

## 3. No hyper-specific constant explosions

A constant exists for a genuinely shared or tunable value — not to rename every domain
literal. Closed vocabularies (enum values stored in documents, i18n key suffixes like
`"block_all"`, `"role-exempt"`) are used as literals where they occur. A command's key
is a literal in its own `COMMAND = Command(key=...)`, and shared code receives it as a
parameter: no key constant in `app/constants.py`. Field-name `*_KEY` constants follow
the pre-existing project pattern and are fine.

Held by: `test_the_generic_layers_never_name_a_command` (its `KEY_CONSTANTS`,
`tests/test_structure.py`); the rest: review.

## 4. No module-level "constants" in a command's modules

i18n namespaces and similar strings live inline in the helper that uses them, not as
module-level names in `app/commands/<command>/service.py` or its cog.

Held by: review (`keiko-architecture-review`, step Code standards).

## 5. `app/data/` is one repository class per collection, reached through `data()`

Each collection has one small class, built by `app.data.build` at startup; its methods
are the collection's generic operations, all `async`, awaited through the registry:
`await data().guild_cogs.find_cogs_by_guild(guild_id)`. No module-level client, no
`DATABASE`/`COLLECTION` constants, no `_collection()` helper, no alternative database
names. A method returns the document the app reads and takes what the app writes; the
stored shape (`options`, `state`) stays inside the file. A thread job that cannot be a
coroutine waits on a method through the client's loop (`wait(...)`, `iterate(...)`);
nothing outside `app/migrations` and the scripts imports the sync pymongo client.

Held by: `test_the_data_layer_imports_only_itself_and_the_constants`
(`tests/test_structure.py`) and `tests/test_query_plans.py`; the rest: review.

## 6. Data-layer files are named after their collection

`app/data/<database>/<collection>.py` holds the repository of that one collection
(`Cogs` in `app/data/guild/cogs.py` for `guild.cogs`, reached as `data().guild_cogs`),
whichever command asks. A query that only one command sends keeps its paths in that
command's `service.py`, and calls a generic method of the collection's repository
(`data().guild_cogs.find_cogs_by_option`). The repositories of one database's
collections that share their reads inherit them from one base in the database's
package (`EventCollection` in `app/data/events/__init__.py`). `logs.py` holds
`guild.logs_files`; `guild.logs` is no longer written and keeps no repository.

Held by: `test_the_data_layer_imports_only_itself_and_the_constants`
(`tests/test_structure.py`) and `tests/test_query_plans.py`; the rest: review.

## 7. `app/ui/` is generic infrastructure only

Files in `app/ui/` must be generic and reusable across commands. A screen that belongs
to one command lives in that command's `service.py` and composes the generic views
(`PaginationView`, `RecordsBrowser`...).

Held by: review (`keiko-architecture-review`, step Code standards).

## 8. Redis key constants carry a `REDIS_` prefix

When a Redis key template lives in `app/constants.py`, its NAME starts with `REDIS_`
(or `CACHE_`), and the key starts with the prefix of its role
(`docs/data-model.md`): `cache:` for a copy of a document, as
`DBConfigs.CACHE_COG_KEY` (`cache:cog:{guild_id}:{cog}`). The `guild:{guild_id}:...`
keys of before are retired: `python -m app.migrations redis-cleanup` unlinks them.

Held by: review (`keiko-architecture-review`, step Code standards).

## 9. Database changes are versioned in `app/migrations`

A change to the database's structure (a collection, an index) is a file in
`app/migrations/schema/`; a change to its data is a file in `app/migrations/data/`.
Each folder is numbered on its own (`0001_slug.py`, no gap), and every pending schema
file runs before every pending data file. A release only adds; dropping what the old
version reads comes in the next release. A data file writes inside one
`with begin(run) as transaction:` block. The release deploy runs them
(`docs/migrations.md`). No one-off script outside them, no index created at boot.

Stored configuration is explicit: when a document's shape changes, a data file moves
the existing documents to the new shape, and a normalization at read time stays only
as a safety net, never as the permanent state. Reason: what the bot applies is what the
database shows.

An applied file is never edited, reformatting included: the runner refuses to start
on a database whose ledger holds another sha256 for it. `make fix` and every layout
rule leave the applied files alone (`FROZEN` in `scripts/keiko/style/rules.py` and
`extend-exclude` in `pyproject.toml`, so no ruff run reads them); a file added later
follows every rule.

Held by: `tests/test_migrations.py`, the CI `mongo` job and
`test_no_applied_migration_changed` (`tests/test_structure.py`, each applied file's
sha256).

## 10. Reusable orchestration becomes a generic view

Rule 7 says where a command's screen lives; this rule says what must be extracted
from it. When a screen's structure could serve another command — fetch records →
format → paginate/filter, an interaction round trip, an embed skeleton — the
orchestration becomes (or extends) a generic primitive (`RecordsBrowser`,
`PaginationView`, `ReportBrowser` in `app/ui/`; `base_embed` and the card frame in
`app/ui/embed.py`), and the command's service keeps only the fetch, the formatter, and
the copy. The smell: near-identical screen functions accumulating across
`app/commands/*/service.py`.

Held by: review (`keiko-architecture-review`, step Code standards).

## 11. A command's service holds only its domain logic

A helper with no command-specific content (URL parsing, timestamp formatting,
envelope unwrapping) does not live in a command's folder — it goes to the generic
home: `app/core/utils.py`, a focused module like `app/core/dates.py`, or
`app/ui/embed.py` for embeds. What is left in `service.py` may be wholly specific to
its command (rule 22). Absolute red flag: a shared layer (a validator, a transform,
the form engine, a core module) importing from a command's folder — that inversion
means the helper is in the wrong module (rule 24).

Held by: `test_the_shared_layers_never_import_a_command` (`tests/test_structure.py`).

## 12. View/UI tunables are global

Timeouts, cooldowns, notice lifetimes, and preview limits live in `ViewConstants`
(`app/constants.py`), and every view/modal reads them from there — never a literal,
never a command-prefixed constant. Domain numerics (a retention TTL, a per-message
cap) keep the command's prefix in `Commands`. What a screen looks like is no tunable of
`ViewConstants`: it is a token of `app/design/tokens.yml` (rule 2). Refines rules
2-3: a UI tunable is always "genuinely shared".

Held by: review (`keiko-architecture-review`, step Code standards).

## 13. The typed layers are typed, linted and silent

`make lint` runs `ruff` (format plus `E`, `F`, `I`, `D1xx` on public names, `C901`,
`ARG`, `RET`) at 88 columns, with two blank lines between top-level definitions, and
`ruff check --select F401,F821` over all of `app/`; `mypy --strict` checks the files
listed in `pyproject.toml`. Which modules it covers is the `lint` target of the
Makefile, never a list in a doc; a module typed once joins both lists.

Over the whole tree (`app`, `scripts`, `tests`), `make lint` also runs
`ruff format --check` and `ruff check --select I,UP006,UP007,UP035,UP045,F401,C901`:
one format, imports in order (`tests/conftest.py` keeps one `# isort: split`, since
the mocks must load before the app), one annotation style (rule 34), no unused import
(`make fix` deletes one, and a package re-exports only what its `__all__` lists), and
complexity at most 10 everywhere. A function above 10 today carries `# noqa: C901` on its `def` and
is listed in `KEPT_COMPLEX` (`tests/test_structure.py`), a list that only shrinks:
it leaves the list the day it is simplified, and a new function is never added to
it. `make fix` writes the format, the imports and the annotations.

Held by: `make lint` and `test_the_complex_functions_only_shrink`
(`tests/test_structure.py`).

## 14. One-sentence docstrings, public names only

Every public module, class and function `make lint` checks carries a docstring of one
sentence that says what it is or does. Private helpers carry none. A docstring never
narrates history, alternatives or rationale.

Held by: `make lint` (`D1`); the one sentence and the narration: review.

## 15. No reflection in the form engine

`hasattr`, `getattr`, `isinstance` ladders on duck types and `__getattr__` proxies do
not appear in `app/forms/form/` or `app/forms/features/`. The only exception is the
Discord adapter (`app/forms/discord/`) reading `discord.py` objects, where the
library's own surface is the boundary. `tests/forms/test_boundary.py` refuses
`hasattr(` and `getattr(` anywhere in `app/forms/` outside the adapter.

Held by: `test_no_reflection_outside_the_adapter` (`tests/forms/test_boundary.py`).

## 16. Typed boundaries

Nothing public in `app/forms/` accepts or returns `Dict[str, Any]` as its contract:
definitions are pydantic models, sessions and effects are frozen dataclasses, and a
command exchanges `Answer` mappings and documents through the `FeatureModule`
protocol. `Mapping[str, Any]` is allowed only where the value is a persisted document
by definition. The registry's contexts (`MemberJoined`, `MessageSent`...) are frozen
dataclasses too, with the Discord objects typed `Any`.

Held by: `mypy --strict` in `make lint`; the rest: review.

## 17. The form engine never names a command

No `command_key ==` branch, no command key literal, no import of `app.commands`
anywhere under `app/forms/`. The engine finds a command's form and `FeatureModule`
through the registry (`command_for(key)`); a behaviour that one command needs is a
registered extension or a member of its `FeatureModule`. `tests/test_structure.py`
refuses the key literal, `tests/forms/test_boundary.py` the `command_key` name and
`tests/test_structure.py` the import. Rule 22 extends this to every shared layer.

Held by: the structure and boundary tests this rule names.

## 18. Nothing in `app/forms/` blocks the loop

No `requests`, `pymongo`, `time.sleep` or other synchronous I/O under `app/forms/`.
Feature modules await the async data layer (`data()`, `app/data/`) or hand legacy
synchronous calls to `app.core.threads.to_thread`, never `asyncio.to_thread`, whose
threads the loop keeps for its own host name lookups and TLS handshakes.

Held by: `test_nothing_in_the_platform_blocks_the_event_loop`
(`tests/forms/test_boundary.py`) and
`tests/behavioral/regressions/test_event_loop_is_never_blocked.py`.

## 19. A name says what it holds

No one or two letter names, in a comprehension or anywhere else: `for index, option
in enumerate(section.options)`, not `for i, o in ...`. A field is named after what it
reports (`Outcome.succeeded`, never `Outcome.ok`). Real words of two letters that are
the name of the thing are fine, and they are the closed list `WORDS` of
`scripts/keiko/style/rules.py`: `id`, `up` (a migration's function), `no`, `me`, `x`
and `y`, and the names a YAML key, a stored field or a library gives already (`by`,
`do`, `ui`, `ts`, `xp`, datetime's `tz`, redis's `ex` and `nx`). `ml` stays: it is
the copy lookup (`ml(key, locale)`) nearly every module calls, so its short name is the
project's own word for it. The check reads every name a file binds: a variable, a
parameter, an `except ... as`, an import alias, a function, a class and a `match`
capture. A parameter or method renamed takes every keyword call and every caller with
it; a fixture renamed takes every test that asks for it.

A file, folder, class or function is named after the YAML key or the existing name of
the same role (`action:`, `validation:`, `transform:`, `style:`, `Form`, `Manager`,
`show_<action>`), so it is found from the YAML and the vocabulary the project already
uses; a new name only where no such parallel exists, and the PR says so. Reason: a name
nobody can trace back to the YAML is jargon.

Held by: `test_a_name_says_what_it_holds` (`tests/test_structure.py`, the whole tree);
the name of a file, class or function: review.

## 20. A blank line between the blocks of a function

A function that does two things separates them with a blank line: the setup from the
branch that reads it, the loop from what follows it. Section markers (`# --- opening`,
`# stories -----`) never appear: if a file needs headings to be read, it holds two
contexts and should be two files. `make fix` deletes a marker, and the title written
between two of them.

Held by: `test_no_section_markers` (`tests/test_structure.py`, the whole tree); the
blank lines between blocks: review.

## 21. Functions tell a story, and files hold one context

A function reads as its named steps, each handling a real part of the data; a tiny
helper called from one place folds into the step that uses it, unless its name states
a rule the call site would not say (`_truthy`, `_same_text`, `_declared_order`). A
large file is fine when everything in it is one context: split a file by context,
never by size.

A new file (a cog, a service, a data module, a test file) is created only for a
context that has no home yet: first find the existing one (the cog that already holds
the listener or the loop, the command's service, the collection's data module, the
test file of the feature or the contract), and the PR names the file considered and
why it did not fit. Coordination between parallel branches never justifies a file:
the second branch edits the shared file and resolves it in the rebase. An abstraction
passes only while it stays testable by calling it with plain data, with no Discord and
no hidden state, and a reorganization asked as "only organizational" moves files and
imports, never a function's body. Reason: fragmentation into many small files and
one-use helpers, not file size, is what makes the code hard to follow.

Held by: review (`keiko-architecture-review`, step Code standards).

## 22. Shared layers never name a command

A module named after a collection or a capability serves every command the same way:
everything in `app/core/`, `app/forms/`, `app/ui/` and `app/integrations/`, and
`app/data/<database>/<collection>.py`. It takes the command's key, the field or the
kind as a parameter, and it holds no function, constant, literal, branch or import
that belongs to one command. An integration is named after its service (Twitch,
YouTube), never after the command that uses it.

Each command's rule lives in that command's folder, so it is found in one place:

- `app/commands/<command>/service.py`: its domain rules, the paths of its fields, its
  defaults and its screens, and, at its end, `FEATURE`, its `FeatureModule`: what its
  form saves and how it plugs into the form engine. A service may be wholly specific
  to its command.
- `app/commands/<command>/copy.yml` and `form.yml`: its copy, its /setup row
  included, and its form (rule 25).
- `app/commands/<command>/__init__.py`: what the shared layers need to know about it,
  in its `Command` (rule 26).

A shared step that one command needs is a parameter, a field or a hook of its
`Command`, or a member of its `FeatureModule` that the shared code calls, never an
`if` on its key.

```python
# WRONG: app/data/guild/members.py
class Members(Repository):
    async def find_birthdays_on(self, guild_id, mm_dd):
        return await self._collection.find(
            {"guild_id": guild_id, "options.birthday.date": mm_dd}
        ).to_list()

# RIGHT: app/data/guild/members.py takes the key
class Members(Repository):
    async def find_members_by_option(self, guild_id, cog, filters):
        ...

# and app/commands/birthdays/service.py holds the birthday's rule
async def birthdays_on(guild_id, mm_dd):
    return await data().guild_members.find_members_by_option(
        guild_id, "reminders_birthday", {"date": mm_dd}
    )
```

Before adding a function to a shared module, ask whether another command would call
it the same way. If not, it goes to the command's folder, and the shared module gains
a parameter. `tests/test_structure.py` scans the layers its `GENERIC_LAYERS` lists and
refuses there a command key, a constant that holds one, a feature word or an import of
a command's module; its list of exceptions is empty.

Held by: the structure tests this rule names.

## 23. A command folder never imports another command

`app/commands/<command>/` imports the shared layers (`app/core`, `app/forms`, `app/ui`,
`app/integrations`, `app/data`) and the package root modules, never
`app.commands.<other>`. What two commands share moves to a shared layer, as the
subscription base of Twitch and YouTube in `app/forms/features/subscriptions.py`.
Reason: a command is read, changed and deleted as one folder. `tests/test_structure.py`
refuses the import.

Held by: `test_a_command_imports_the_shared_layers_and_never_another_command`
(`tests/test_structure.py`).

## 24. Shared layers reach a command only through the registry

`app/core/commands.py` is the one module that reads `app.commands.COMMANDS`, inside a
function; every other shared module asks it (`commands()`, `command_for(key)`,
`setup_feature(key)`, `opener(key)`, the hook and handler lists) and never imports
`app.commands`. Discord events, reminders and webhooks reach a command through
`app/core/dispatch.py` (`docs/commands.md`, "Hooks"). Reason: the shared code stays the
same when a command is added or removed. `tests/test_structure.py` refuses the
import.

Held by: `test_the_shared_layers_never_import_a_command` (`tests/test_structure.py`).

## 25. A command's copy and form live in its folder's `copy.yml` and `form.yml`

`app/commands/<command>/copy.yml` holds the strings the command shows, and
`app/commands/<command>/form.yml` its form, only when the command has one; the
registry finds both beside the package, and no other YAML lives in the folder. Every
text is a `{en-us: ..., pt-br: ...}` node under a snake_case key relative to the
command, and a `copy.yml` is a `CommandCopy` of three groups in this order: `facts`,
`command` (the fixed places the shared screens fill) and `ui` (one block per
primitive). A value the code fills is written `$name`, a declared fact; the loader
refuses a `{name}` in copy, since braces belong to the templates an admin writes. A
form names an error of its command by its block (`error:
notifications_twitch.ui.errors.preview_needs_streamer`), never by a `.message` leaf.
`app/languages/<namespace>.yml` keeps only the shared copy. The row a command has on
/setup is its own copy too, under the fixed places the shared layers read through
`command_text(command, path, locale)` (`command.setup.label`,
`command.setup.description`, `command.stats.title`, `command.stats.delivered.one`,
`command.stats.delivered.other`; `tests/test_commands.py`; a feature writes no
`command.slash` name, /configurar opens it); a shared layer never builds a key from a
command's old key path. A form writes only what differs from the engine's defaults
and names a shared text with `${ref.<name>}`; no YAML anchor or alias anywhere, in
either file.

Each block, the primitive that reads it and the address it takes:
`docs/commands.md`, "The copy schema and the primitives that read it" and "Copy and
forms". Reason: a command's copy and form are changed with its code and deleted with
its folder, and the two files are the two halves of the document a command made from
data will store (`{copy, form}`).

Held by: `tests/core/test_i18n.py` (a text missing a locale, a key defined twice, an
anchor, a file its schema refuses), `tests/forms/form/test_form_yaml.py` (a
`form.yml`) and `tests/test_commands.py` (every `ml("...")` literal of a command's
folder resolves in both locales).

## 26. A command is declared once

Everything a shared layer needs to know about a command (key, cogs, feature module,
hooks, reminders, webhook events, parent group, /setup row, permissions...) is a field
of its `COMMAND = Command(...)`; its copy and form are its folder's files (rule 25),
never a field. `COMMANDS` in
`app/commands/__init__.py` lists the folders in load and dispatch order. The parent
groups are one table, `PARENT_GROUPS` (`app/core/commands.py`), and the registry
refuses a `group` or `category` outside it. No parallel list of commands, keys or setup
rows in `app/constants.py` or anywhere else. Reason: lists kept apart drift apart.
`tests/test_commands.py` refuses a command that is not whole (`docs/commands.md`,
"What the tests tell you").

Held by: `tests/test_commands.py`.

## 27. Every YAML type is its own schema, and its reference is generated

Every kind of YAML Keiko reads (`form.yml`, `vocabulary.yml`, `copy.yml`, each file of
`app/languages/`, `global.yml`, `catalog.yml`, the design catalog's `tokens.yml`,
`components/<id>.yml`, `flows.yml` and `styles.yml` under `app/design/`) has one
pydantic root model registered in `YAML_TYPES` (`app/core/commands.py`), and the YAML
is that model: `extra="forbid"` at every level, no alias layer, `type` as the
discriminator of step and section types, and each field only on the types that read
it. A text that changes with the state is a block's `overrides`, a list of `{when,
<the fields it replaces>}` whose first holding item wins (copy and forms alike;
`Override` in `app/core/conditions.py` is the base of every item), never an open map
of states the code picks by name. Every field carries a `Field(description=...)` of
one sentence saying what it makes the bot do, with an `examples=` where the value is
not obvious, and its role, `json_schema_extra={"role": ...}`; its English has a
Portuguese in `scripts/keiko/yamldoc/translations.yml`. A mapping whose keys the
author chooses is an `Open[T]` (`app/core/commands.py`), never a plain `dict` or
`Mapping[str, Any]`, and a file writes it under one comment line `# open: <what the
keys are> -> <what each child is>`.

`docs/yaml-reference.html` and its text twins `docs/yaml-reference/<type>.md` are
generated from the schemas by `make docs`, run after changing a schema or a YAML file.
The roles, the key order and the open blocks: `docs/commands.md`, "The YAML
reference". `tests/test_yaml_reference.py` fails on a stale page, a field without a
description or a role, and a text without a current Portuguese, and
`tests/test_yaml_layout.py` on a file out of order or an open block without its line;
their `UNDESCRIBED`, `UNTRANSLATED` and `EXCEPTIONS` lists are empty and only shrink.
Reason: an author reads one page to know every key a file may hold, and a key the bot
never reads cannot be written.

Held by: `tests/test_yaml_reference.py` and `tests/test_yaml_layout.py`.

## 28. A value a rule or a text reads is a declared fact

A fact is addressed `<owner>.facts.<name>`, the owner a command's key or `global`. A
command declares its own in the `facts:` of its `copy.yml`; `app/core/global.yml`
declares the facts more than one command reads and the context Keiko already holds
(`${context.commands.<key>}`, `${context.groups.<group>}`). A fact starts in its
command and moves to `global` when a second command needs it. The code passes facts,
never a state or a variant name: through its command's `command_facts(**values)` (the
first function of its `service.py`, `facts("<key>", **values)`), or `facts(GLOBAL,
...)` in a shared layer. A slash command or a parent group a text names is its context
entry, never typed in.

How a fact is declared and how `overrides` pick a text: `docs/commands.md`, "Overrides
and facts". Reason: one place to look for every name a text reads, and typos caught
before they ship.

Held by: `tests/core/test_i18n.py` (at load), `i18n.resolved` (at render) and
`tests/test_facts.py` (in the code).

## 29. A text writes a value as a token of one syntax

Every Keiko text, in every YAML file, writes a value it does not hold one way: `$name`
or `${name}` for a fact, `${answer.<key>}`, `${plural.<key>|<one>|<many>}`,
`${context.<name>}` and `${ref.<name>}` for the other kinds, which are closed; `$$`
for a dollar; and `{name}` only for the variables of a template an admin writes. One
reader, `app/core/tokens.py` (pure, the standard library only), reads them all, and
each pass reads a text once: the loader writes in the shared texts and the command and
group names, `fill` and `filled` the facts, `apply_tokens` the answers and the rest of
the context, never by hand (`str.replace("$...")`, a regular expression of its own).
What an admin typed and what StreamElements sends never go through the reader.

```yaml
# WRONG: the name read as the longest fact it starts with, a typo that loads
en-us: "Use `$prefixping` or `{context:commands.setup}`, $counts more"

# RIGHT
en-us: "Use `${prefix}ping` or `${context.commands.setup}`, $count more"
```

The table of tokens, when each is read and what the loader and the compiler refuse:
`docs/commands.md`, "The token syntax". Reason: one syntax to learn, every typo
caught before it ships, and no value ever read twice.

Held by: `tests/core/test_tokens.py`, `tests/core/test_i18n.py`,
`tests/forms/form/test_form_yaml.py` and `tests/test_admin_templates.py`.

## 30. A blank line after a block that returns

When a block ends in a `return` and more code follows it at the level the block
returns to, a blank line separates them, so the early exit reads as a step of its
own. A `return` that ends its function needs nothing after it, and an `elif`, `else`,
`except` or `finally` that continues the same statement follows it directly. Refines
rule 20. `make fix` writes the blank line.

```python
# WRONG
if not member:
    return None
roles = member.roles

# RIGHT
if not member:
    return None

roles = member.roles
```

Held by: `test_a_block_that_returns_is_followed_by_a_blank_line`
(`tests/test_structure.py`, the whole tree).

## 31. A value is refused where it is entered

A value Keiko will refuse is refused on the screen where the admin enters it, at the
moment it is entered: the card stays, the field goes back to empty (a select) or to
what was typed (a modal, which opens again on it), nothing else is lost, and the
refusal is told once under the screen (its line, `refusal: field`, or its embed).
Never after Confirmar, never on another screen. A value that depends on two fields (a
date's month and day, a time span's amount and unit) is checked when the last of
them is entered, on that same card. A modal's `validation:` checks what is typed; an
item a list already holds is refused as its `unique.key` is entered on the card that
adds it (`_refused_as_listed` and `_typed_as_listed` in `app/forms/form/form.py`),
whatever section or step owns the key. The one exception is a backstop at save for a
race (two admins adding the same item, a document changed meanwhile), which tells the
same kind of refusal (`Manager.item_finished`, a `CommitFailed` of kind `duplicate`).

Held by: `tests/behavioral/contracts/test_a_value_is_refused_where_it_is_entered.py`,
over every list with a unique key.

## 32. A test module reads top-down, each test below what it uses

In a test file, a helper, a fake or a fixture is defined above the first test that
uses it, a fixture counting as used where a test names it as a parameter, and a
`Test*` class counting as the tests it holds. A test file
reads as a list: what the tests share, then the tests. `make fix` moves a definition
up to just before its first test, unless a name its decorator, default or base reads
is bound on the way, which it reports for a person to move.

Held by: `test_a_test_reads_after_the_helpers_it_uses` (`tests/test_structure.py`).

## 33. A module reads from its callers down to their helpers

In `app/` and `scripts/`, a private helper (a top-level function whose name starts
with one `_`) sits below the first definition that calls it, so a module reads from
its entry points down to their steps, as rule 21 reads a function. The order differs
from rule 32 on purpose: pytest lists a file's tests with what they use above them,
while a module is read from the function another module calls. A helper Python runs
when the module is imported (a decorator, a default value, an annotation the module
evaluates, a statement of the module or of a class body) stays above, and helpers that
call each other in a cycle count only their callers outside it. `make fix` moves each
helper to just below its first caller.

```python
# WRONG
def _total(values):
    return sum(values)


def report(values):
    return _total(values)


# RIGHT
def report(values):
    return _total(values)


def _total(values):
    return sum(values)
```

Held by: `test_a_module_reads_from_its_callers_down_to_their_helpers`
(`tests/test_structure.py`).

## 34. One annotation style

An annotation uses the syntax of Python 3.12: `X | None`, `A | B`, `list[...]`,
`dict[...]`, `tuple[...]`, `type[...]`, and `Callable`, `Iterator`, `Mapping` and
the like from `collections.abc`; never `Optional`, `Union`, `List`, `Dict`, `Tuple` or
their `typing` twins. A type alias is written the same way (`Mode = Setup | Edit`).
`make fix` rewrites what ruff can; an unused `typing` name in an `__init__.py` goes by
hand, since ruff keeps an import a package might re-export.

Held by: the `UP006`, `UP007`, `UP035` and `UP045` run of `make lint`.
