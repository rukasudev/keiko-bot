# Keiko testing strategy

How Keiko is tested, layer by layer, and how bugs become permanent coverage.
Companion doc: `docs/form-scenario-testing.md` (how to write behavioral
scenarios and golden paths). Architecture reference:
`docs/form-configuration.md`.

## The layers

| Layer | Scope | Where | Runs |
|---|---|---|---|
| 1. Unit | pure logic: formatters, date utils, services | `tests/test_*.py`, `tests/core/test_<module>.py` for `app/core` (never a `*_test.py` beside the code) | every run |
| 2. Platform contracts | the form platform against its own contract: every shipped YAML compiles, the definition schema refuses bad rules, `decide` on one session and one event, the invariants I1 to I9, the boundary lines, the feature modules, the adapter choreography | `tests/forms/` (`form/`, `features/`, `discord/`, `test_invariants.py`, `test_boundary.py`) | every run |
| 3. Behavioral scenarios | full admin flows through the real platform, offline | `tests/behavioral/scenarios/`, `contracts/`, `regressions/` | every run |
| 3b. Golden books | every canonical admin path of every form, one book per command (`golden/<form>.yml`: each screen once, texts by copy key, the panel and the review also in words in both locales) | `tests/behavioral/golden/` (`docs/form-scenario-testing.md`, "Golden books") | every run |
| 3c. Catalog stories | every variant of every component of the design catalog, walked by the real flows to the states it shows, in both locales, or listed as unshown with its reason; the design page draws them | `tests/behavioral/stories/` (`docs/form-scenario-testing.md`, "The catalog's stories: one per variant") | every run (its two-run check is `slow`) |
| 4. Discord adapter fakes | the fake interaction surface itself | `tests/behavioral/harness/` + `tests/behavioral/test_harness.py` | every run |
| 5. Live smoke | what no simulator can represent | manual, private test guild | on demand only |

Where a new test goes, at which layer and in which file, how it drives Keiko and what
it asserts are the rules of `.claude/rules/testing.md`: one guarantee in one layer, a
regression as a function in its command's or component's group file, Keiko reached
only through the harness's public actions and the flows, copy read by key.

Everything through layer 4 is offline, deterministic, needs **no Discord
token and no network**, and runs in `make test`. `make lint` (its file list is the
`lint` target of the Makefile) is part of the gate for any change to a file it checks.

## What is real vs. fake in a behavioral scenario

The behavioral layer is a small project-owned harness (`tests/behavioral/harness/`)
driving the **real** production code through its real entry seam (`open_feature`): no
maintained test framework covers the discord.py surface Keiko uses (Components V2,
`ui.Label`, `ui.FileUpload`).

Real: the form YAML and its compilation, the engine (`decide`, the session
store, the `when` evaluator), every step type and card section, the
renderer and the executor (the screens, modals, cards and transitions an
admin sees), validators and transforms, i18n (`ml()` with the real
shared and per-command copy), the feature modules, the services and the `app/data`
layer, and the persisted document shape.

Fake (at architectural boundaries only): the Discord transport
(`FakeInteraction`/`FakeResponse`/`FakeFollowup` — strict state machines
that raise on out-of-order API use), MongoDB/Redis (the existing mocks in
`tests/mocks/database.py`, with the async layer over `FakeAsyncMongoClient`), the
global `bot` (MagicMock via the existing conftest injection), and the
welcome banner rendering (`create_banner`, `draw_banner` and
`images.upload_asset` are stubbed by an autouse fixture in `tests/conftest.py`,
so no test fetches an image unless it puts the real ones back on purpose).

## Running

```bash
make test                                     # everything (unit + platform + behavioral), the gate
make test-fast                                # forms, scenarios, goldens, harness, contracts; no `slow`
make lint                                     # ruff + mypy --strict on the typed layers
pytest tests/forms -q                         # platform contracts only
pytest tests/behavioral -q                    # behavioral suite only
pytest tests/behavioral/golden -q             # the UX contract
pytest -m "shared_contract" -q                # shared-component contracts
pytest tests/behavioral/regressions -q        # regression scenarios
pytest tests/behavioral -k invalid_day -vv    # one scenario
pytest tests/ -q                              # full suite, no -x
pytest -m mongo -q                            # against a real Mongo in MONGO_TEST_URL (CI's mongo job)
pytest -m rooms -q                            # /tela against a rooms service in ROOMS_TEST_URL (below)
make soak                                     # the memory soak, about 3 minutes
python -m scripts.keiko soak --minutes 600 --report soak.csv   # the same, ten hours
```

`make test-fast` runs during a round, on every small change (about 15 s); `make test`
and `make test-guard` before a PR, and `make test` in CI (about 65 s). The `slow` marker (`pytest.ini`) names a test that waits on
purpose on the real clock or a subprocess (the event loop never blocked, the release
workflow, the soak guard, the heartbeat, the graceful stop): it runs in `make test` only.

Failures always embed the full interaction transcript — no prints needed.
`pytest` runs outside the command sandbox because `requests` reads
certifi's bundle at import.

### The memory soak

Two soaks, two places: `make soak` is the in-process soak below;
`scripts/keiko/rehearsal/soak.sh` samples a running container during a release
rehearsal (`docs/releasing.md`, "Rehearse a release").

`make soak` (`tests/behavioral/soak/`) runs Keiko's real code paths in a loop and
fails when the process keeps memory per iteration. One iteration is one golden path in
turn plus a server's day on one of 75 servers (a setup and a panel left open,
messages, a member joining, a slash command, log records, the flushes and the form
sweep). Mongo and Redis are emptied between iterations, so only the process keeps
anything. After `KEIKO_SOAK_WARMUP` iterations (150), tracemalloc checkpoints every
`KEIKO_SOAK_CHECKPOINT` (50) and charges each retained block to the newest line of
`app/` that allocated it; Keiko may keep at most `KEIKO_SOAK_MAX_BYTES` (256) per
iteration, and `KEIKO_SOAK_REPORT` writes the curve as CSV.

The marker `soak` is deselected by `pytest.ini` and skipped under any other
marker expression, so `make test`, the CI and the gate never run it
(`tests/scripts/test_soak_stays_out.py`). What it cannot see: time passing
(structures bounded by a window, such as the 30-minute form sessions, are
emptied by the sweep the soak calls) and discord.py's own caches (members,
messages, the view store), which the fakes never fill; those are counted in
production by `keiko_held_entries` (`docs/releasing.md`, "Operational metrics").

### The safety measurement

`make test-guard` (`scripts/keiko/testguard/`) measures what the suite guards on
throwaway copies of the tree and compares it to `scripts/keiko/testguard/baseline.json`,
so a change to the tests themselves shows what it gave up. It fails (exit 1) when a
test fails or when, against the baseline:

1. **Coverage**: a line covered in the baseline is no longer covered (a second pass
   tells a lost line from an unstable one).
2. **Mutants**: a mutant the baseline killed survives, out of a fixed set of 252
   (seed 67, six operators) over `app/forms`, `app/core`, the command modules other
   than the cog and `app/migrations/data`, each run against the tests whose coverage
   reached it. A mutant the baseline killed and this run did not is run again against
   the whole suite before it counts as lost: a test that reads a value another test
   cached never shows in that value's coverage context.
3. **Past bugs**: an entry of `scripts/keiko/testguard/ledger.yml`, which lists every
   "Broke as" docstring and the test that pins it now, lost its test. Moving or
   merging such a test means pointing its entry at the new home; an entry is never
   deleted. `python -m scripts.keiko testguard ledger` checks the ledger alone, and
   `tests/scripts/test_testguard.py` fails `make test` on an entry whose test is gone.
4. **Change cost**: nothing catches the link validator accepting anything, one of five
   standard changes applied alone to a copy. The validator change must stay caught.
5. **Time**: the whole suite and its 20 slowest files, reported only.

`ARGS="--json out.json"` writes everything, and `ARGS="--save-baseline"` records the
tree as the new baseline once a loss was reviewed and accepted. A kill the baseline
recorded falsely (the test fails with no mutant, reading state another test left)
goes in `scripts/keiko/testguard/accepted.yml` with its reason and the command that
shows it. The baseline is never re-saved to hide a loss.

## Regression workflow (mandatory)

A reported bug follows `.claude/rules/bug-fix-protocol.md`, from the failing test to the
test kept for good; where that test goes is `.claude/rules/testing.md`.

## Shared-component impact map

When one of these changes, run the mapped suites before calling the change done. A
change takes every row it fits: its kind first, then every path it touches (a folder
row covers each file under it). Extend the map when a new shared surface appears.

| Changed | Run |
|---|---|
| Anything an admin can see: a screen, a button order, an embed, a card, a transition | `pytest tests/behavioral/golden -q` |
| Shared code (`app/core`, `app/forms`, `app/ui`, the loaders) | `pytest -m "shared_contract" -q` |
| A `requests`, `pymongo` or `time.sleep` call reached from a coroutine | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| A new outside call (`requests`, a client under `app/integrations/`) | `tests/test_outside_calls.py` |
| A new or changed query in `app/data/`, an index removed from `app/migrations/schema/` | `pytest tests/test_query_plans.py -m mongo -q` |
| A schema or data migration, a new collection or index | `tests/test_migrations.py`, `pytest -m mongo -q` |
| A data migration `app/migrations/data/NNNN_<slug>.py` | `tests/test_migration_<slug>.py`, when it has one |
| A context menu (its registration, callback or decorator) | `tests/behavioral/contracts/test_slash_command_copy.py` |
| A new field or step type in a form YAML | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/test_analytics_reports.py` |
| A token in any YAML text | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/forms/form/test_form_yaml.py` |
| A `docs/*.md` added, renamed or with a new title or first paragraph | `tests/test_docs_index.py` |
| A constant of `app/constants.py` | the row of the file that reads it |

| Changed path | Test files |
|---|---|
| `.github/workflows/ci.yml`, `.github/workflows/release.yml` | `tests/test_release_workflow.py` |
| `Dockerfile` | `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/test_release_workflow.py`, `tests/test_welcome_messages.py` |
| `__main__.py` | `tests/behavioral/contracts/test_graceful_stop.py` |
| `app/__init__.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/test_outside_calls.py` |
| `app/analytics/catalog.yml` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/test_analytics_storage.py` |
| `app/assets/intros/` | `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/forms/form/test_frame.py` |
| `app/assets/welcome/` | `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/test_welcome_messages.py` |
| `app/bot.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_graceful_stop.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_members_on_demand.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_mentions.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/core/test_commands.py`, `tests/scripts/test_birthday_repair.py`, `tests/test_bot_intents.py`, `tests/test_outside_calls.py` |
| `app/commands/__init__.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/core/test_commands.py`, `tests/forms/features/test_features.py`, `tests/test_commands.py`, `tests/test_structure.py` |
| `app/commands/admin/digest.py` | `tests/test_admin_digest.py` |
| `app/commands/admin/service.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/forms/features/`, `tests/test_admin_analytics.py` |
| `app/commands/birthdays/celebration.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/test_dates.py` |
| `app/commands/birthdays/cog.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/regressions/test_birthdays.py` |
| `app/commands/birthdays/service.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/core/test_tokens.py`, `tests/forms/features/`, `tests/test_admin_analytics.py`, `tests/test_admin_templates.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/commands/block_links/cog.py`, `app/commands/block_links/service.py` | `tests/behavioral/contracts/test_config_cache.py`, `tests/behavioral/regressions/test_block_links.py` |
| `app/commands/help/` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_help.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/test_harness.py`, `tests/core/test_app_commands.py`, `tests/test_help.py` |
| `app/commands/help/service.py` | `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_stream_elements.py` |
| `app/commands/kick/cog.py`, `app/commands/kick/service.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_kick_flow.py`, `tests/test_notifications_kick.py` |
| `app/commands/reaction_roles/service.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/test_notifications_twitch.py`, `tests/test_reaction_roles.py` |
| `app/commands/report/` | `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_report.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/test_outside_calls.py`, `tests/test_report.py` |
| `app/commands/setup/cog.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_setup.py`, `tests/behavioral/scenarios/test_setup_flow.py`, `tests/behavioral/stories/`, `tests/core/test_utils.py` |
| `app/commands/setup/service.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_admin.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_setup.py`, `tests/behavioral/scenarios/test_setup_flow.py`, `tests/behavioral/stories/`, `tests/core/test_manager.py`, `tests/core/test_utils.py` |
| `app/commands/stream_elements/service.py` | `tests/behavioral/regressions/test_stream_elements.py`, `tests/forms/features/test_features.py` |
| `app/commands/support/cog.py` | `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/regressions/test_ui.py` |
| `app/commands/translate/cog.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| `app/commands/welcome/service.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/core/test_tokens.py`, `tests/core/test_utils.py`, `tests/forms/form/test_form.py`, `tests/test_admin_templates.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/commands/youtube/service.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_application_emojis.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_mentions.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_ui.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/core/test_tokens.py`, `tests/core/test_utils.py`, `tests/forms/form/test_form.py`, `tests/test_admin_templates.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_kick.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_live.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/commands/youtube_live/service.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_notifications_youtube_live.py` |
| `app/commands/*/__init__.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/core/test_commands.py`, `tests/forms/features/test_features.py`, `tests/test_commands.py`, `tests/test_structure.py` |
| `app/commands/*/copy.yml` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_language.py`, `tests/core/test_i18n.py`, `tests/forms/`, `tests/test_commands.py`, `tests/test_facts.py`, `tests/test_yaml_layout.py`, `tests/test_yaml_reference.py` |
| `app/commands/*/form.yml` | `tests/behavioral/golden/`, `tests/forms/form/`, `tests/test_commands.py` |
| `app/commands/*/service.py` | `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/forms/features/` |
| `app/config.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_heartbeat.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/test_analytics_storage.py`, `tests/test_config.py` |
| `app/core/analytics.py` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/contracts/test_journey.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/test_analytics_reports.py`, `tests/test_analytics_storage.py` |
| `app/core/analytics_reports.py` | `tests/behavioral/contracts/test_journey.py`, `tests/test_analytics_reports.py` |
| `app/core/analytics_writer.py` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/test_analytics_storage.py` |
| `app/core/app_commands.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_help.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/test_harness.py`, `tests/core/test_app_commands.py`, `tests/test_help.py` |
| `app/core/app_emojis.py` | `tests/behavioral/contracts/test_application_emojis.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_ui.py`, `tests/test_notifications_kick.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_live.py`, `tests/test_notifications_youtube_video.py` |
| `app/core/cache.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_config_cache.py`, `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_report.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/core/test_cache.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_frame.py`, `tests/scripts/test_birthday_repair.py`, `tests/test_analytics_storage.py`, `tests/test_step_strip.py` |
| `app/core/cogs.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/forms/features/`, `tests/test_admin_analytics.py`, `tests/test_analytics_reports.py` |
| `app/core/commands.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_message_actions.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_setup.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_block_links_flow.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/behavioral/scenarios/test_setup_flow.py`, `tests/behavioral/stories/`, `tests/core/test_commands.py`, `tests/core/test_i18n.py`, `tests/core/test_utils.py`, `tests/forms/features/test_features.py`, `tests/test_commands.py`, `tests/test_structure.py`, `tests/test_yaml_layout.py`, `tests/test_yaml_reference.py` |
| `app/core/conditions.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/golden/`, `tests/core/test_i18n.py`, `tests/forms/`, `tests/test_facts.py`, `tests/test_yaml_reference.py` |
| `app/core/dates.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/forms/features/test_features.py`, `tests/test_dates.py` |
| `app/core/debug_logs.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/test_analytics_storage.py`, `tests/test_config.py` |
| `app/core/design.py` | `tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`, `tests/behavioral/stories/`, `tests/core/test_design.py`, `tests/forms/test_boundary.py`, `tests/scripts/test_design_page.py` |
| `app/core/retention.py` (with `places`, where a server's documents live, read by Forget analytics too) | `tests/core/test_retention.py`, `tests/test_query_plans.py`, `tests/test_admin_analytics.py`, `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_graceful_stop.py`, `tests/scripts/test_data_questions.py` |
| `app/core/dispatch.py` (with the `member_left`, `voice_changed` and `guild_left` hooks) | `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/core/test_commands.py` |
| `app/core/emoji.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/forms/form/test_form_yaml.py` |
| `app/core/errors.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/test_metrics.py` |
| `app/core/events.py` | `tests/behavioral/contracts/test_form_expiry_sweep.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/forms/discord/`, `tests/forms/features/`, `tests/forms/form/test_form.py`, `tests/test_admin_analytics.py`, `tests/test_notifications_twitch.py` |
| `app/core/facts.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/golden/`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/forms/`, `tests/test_admin_templates.py`, `tests/test_facts.py`, `tests/test_yaml_reference.py` |
| `app/core/feature_health.py` | `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_admin.py`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/scenarios/test_block_links_flow.py`, `tests/core/test_manager.py` |
| `app/core/global.yml` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/golden/`, `tests/core/test_i18n.py`, `tests/forms/`, `tests/test_facts.py`, `tests/test_yaml_reference.py` |
| `app/core/groups.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/core/test_commands.py`, `tests/forms/features/test_features.py`, `tests/test_commands.py`, `tests/test_structure.py` |
| `app/core/i18n.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_language.py`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/forms/`, `tests/test_admin_templates.py`, `tests/test_commands.py`, `tests/test_facts.py`, `tests/test_yaml_layout.py`, `tests/test_yaml_reference.py` |
| `app/core/images.py` | `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_frame.py`, `tests/test_step_strip.py`, `tests/test_welcome_messages.py` |
| `app/core/ladder.py` (the ladder of roles roles by time and roles by level read) | `tests/core/test_ladder.py`, `tests/behavioral/scenarios/test_roles_flow.py`, `tests/test_default_roles.py`, `tests/behavioral/scenarios/test_levels_flow.py`, `tests/behavioral/golden` (`default_roles`, `levels`) |
| `app/core/tallies.py`, `app/core/cooldowns.py`, `app/data/guild/levels.py` | `tests/core/test_tallies.py`, `tests/core/test_cooldowns.py`, `tests/test_levels.py`, `tests/behavioral/contracts/test_graceful_stop.py`, `-m mongo` (`tests/test_query_plans.py`) |
| `app/ui/painting.py` | `tests/test_painting.py`, `tests/test_levels_profile.py` |
| a value select option's `premium`, a channels select's `calls`, the `:option` token format (`form_yaml.py`, `configuration_card.py`, `form.py`, `summary.py`) | `tests/forms`, `tests/behavioral/contracts/test_a_value_is_refused_where_it_is_entered.py`, `tests/behavioral/scenarios/test_levels_flow.py`, `tests/behavioral/golden` |
| a question's `tone: danger` and `typed` (`app/ui/embed.py`, `app/ui/confirm_action.py`, `question_card` in `app/forms/discord/callbacks.py`) | `tests/behavioral/contracts/test_copy_primitives.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/behavioral/scenarios/test_levels_flow.py`, `tests/behavioral/scenarios/test_roles_flow.py` |
| `app/core/jobs.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_graceful_stop.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_admin_digest.py`, `tests/test_notifications_youtube_live.py` |
| `app/core/journey.py` | `tests/behavioral/contracts/test_journey.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/test_analytics_reports.py` |
| `app/core/lives.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_application_emojis.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_mentions.py`, `tests/behavioral/regressions/test_ui.py`, `tests/behavioral/scenarios/test_kick_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/core/test_tokens.py`, `tests/core/test_utils.py`, `tests/forms/form/test_form.py`, `tests/test_admin_templates.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_kick.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_live.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/core/log_cards.py` | `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_message_actions.py`, `tests/behavioral/regressions/test_logging.py`, `tests/test_admin_digest.py` |
| `app/core/logs_archive.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| `app/core/manager.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_admin.py`, `tests/core/test_manager.py` |
| `app/core/members.py` | `tests/behavioral/contracts/test_members_on_demand.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_logging.py`, `tests/test_bot_intents.py` |
| `app/core/mentions.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_mentions.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/core/test_mentions.py`, `tests/test_migration_notice_mentions.py` |
| `app/core/metrics.py` | `tests/behavioral/contracts/test_heartbeat.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/test_config.py`, `tests/test_metrics.py`, `tests/test_outside_calls.py` |
| `app/core/monitoring.py` | `tests/behavioral/contracts/test_heartbeat.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/test_config.py`, `tests/test_metrics.py` |
| `app/core/posted.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/test_notifications_twitch.py`, `tests/test_reaction_roles.py` |
| `app/core/replies.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/test_reaction_roles.py` |
| `app/core/servers.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/forms/features/`, `tests/scripts/test_birthday_repair.py`, `tests/test_admin_analytics.py` |
| `app/core/threads.py` | `tests/behavioral/contracts/test_graceful_stop.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/forms/test_boundary.py`, `tests/test_admin_analytics.py` |
| `app/core/tokens.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/forms/actions/test_tokens.py`, `tests/forms/form/test_form_yaml.py`, `tests/test_admin_templates.py`, `tests/test_facts.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/core/trace.py` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/contracts/test_config_cache.py`, `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/test_analytics_storage.py`, `tests/test_notifications_twitch.py` |
| `app/core/utils.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_members_on_demand.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_admin.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_mentions.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_setup.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_setup_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/behavioral/stories/`, `tests/core/test_i18n.py`, `tests/core/test_manager.py`, `tests/core/test_tokens.py`, `tests/core/test_utils.py`, `tests/forms/actions/test_tokens.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py`, `tests/scripts/test_birthday_repair.py`, `tests/test_admin_templates.py`, `tests/test_facts.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/data/` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/scenarios/`, `tests/forms/test_boundary.py`, `tests/test_admin_analytics.py`, `tests/test_query_plans.py` |
| `app/data/__init__.py` | `tests/behavioral/contracts/test_graceful_stop.py`, `tests/behavioral/regressions/test_cache_and_data.py` |
| `app/data/analytics/` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/test_analytics_storage.py` |
| `app/data/analytics/counts.py` | `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/scenarios/test_block_links_flow.py` |
| `app/data/analytics/lifetime.py`, `app/data/events/__init__.py`, `app/data/guild/analytics_archives.py` | `tests/behavioral/contracts/test_debug_logs.py` |
| `app/data/guild/cogs.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/features/`, `tests/forms/form/test_manager.py`, `tests/test_admin_analytics.py` |
| `app/data/guild/members.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/test_dates.py` |
| `app/data/guild/messages.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_notifications_youtube_live.py` |
| `app/data/guild/rooms.py`, `app/migrations/schema/0014_guild_rooms.py` | `tests/behavioral/scenarios/test_screen_share_flow.py`, `tests/behavioral/golden/`, `-m mongo` (`tests/test_query_plans.py`, `tests/test_migrations.py`) |
| `app/data/guild/settings.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/scripts/test_birthday_repair.py` |
| `app/data/keiko/schedules.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_dates.py`, `tests/test_notifications_youtube_live.py` |
| `app/data/logs.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| `app/data/traces/` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/test_analytics_storage.py` |
| `app/data/util.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| `app/decorators.py` | `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py` |
| `app/design/components/setup_dashboard.yml` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_setup.py`, `tests/behavioral/scenarios/test_setup_flow.py`, `tests/behavioral/stories/`, `tests/core/test_utils.py` |
| `app/design/components/*.yml`, `app/design/tokens.yml` | `tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`, `tests/behavioral/stories/`, `tests/core/test_design.py`, `tests/forms/test_boundary.py`, `tests/scripts/test_design_page.py` |
| `app/exceptions.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py` |
| `app/forms/discord/` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_panel.py`, `tests/forms/discord/` |
| `app/forms/discord/callbacks.py` | `tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`, `tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`, `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/contracts/test_form_expiry_sweep.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/regressions/test_ui.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_roles_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/`, `tests/test_default_roles.py`, `tests/test_metrics.py`, `tests/test_step_strip.py` |
| `app/forms/discord/observability.py` | `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/contracts/test_journey.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/scenarios/test_analytics_funnel_flow.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/forms/discord/test_discord_adapter.py` |
| `app/forms/discord/transitions.py` | `tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`, `tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`, `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/behavioral/test_harness.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_frame.py`, `tests/forms/form/test_manager.py`, `tests/forms/test_boundary.py` |
| `app/forms/discord/views.py` | `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/behavioral/scenarios/test_birthdays_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form_yaml.py`, `tests/forms/form/test_frame.py`, `tests/forms/form/test_validations.py`, `tests/test_step_strip.py` |
| `app/forms/features/` | `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/forms/features/` |
| `app/forms/features/__init__.py` | `tests/behavioral/regressions/test_analytics.py`, `tests/test_analytics_reports.py` |
| `app/forms/features/feature.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_config_cache.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_ui.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_block_links_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/scenarios/test_roles_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/features/`, `tests/forms/form/test_manager.py`, `tests/test_admin_analytics.py`, `tests/test_default_roles.py`, `tests/test_notifications_twitch.py`, `tests/test_reaction_roles.py` |
| `app/forms/features/subscriptions.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/features/test_features.py`, `tests/forms/form/test_lookups.py`, `tests/forms/form/test_manager.py`, `tests/test_outside_calls.py` |
| `app/forms/form/` | `tests/behavioral/`, `tests/forms/` |
| `app/forms/form/actions/` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/forms/` |
| `app/forms/form/actions/action.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/forms/`, `tests/test_admin_templates.py`, `tests/test_facts.py` |
| `app/forms/form/actions/configuration_card.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/behavioral/scenarios/test_birthdays_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/core/test_utils.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py`, `tests/forms/form/test_validations.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/forms/form/actions/resume.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_manager.py` |
| `app/forms/form/components.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/scenarios/test_birthdays_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/behavioral/stories/`, `tests/behavioral/test_harness.py`, `tests/core/test_design.py`, `tests/core/test_emoji.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py`, `tests/forms/form/test_manager.py`, `tests/forms/form/test_validations.py`, `tests/forms/test_boundary.py`, `tests/scripts/test_design_page.py` |
| `app/forms/form/effects.py` | `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py` |
| `app/forms/form/events.py` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/core/test_utils.py`, `tests/forms/form/test_form.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_welcome_messages.py` |
| `app/forms/form/form.py` | `tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py`, `tests/behavioral/contracts/test_a_value_is_refused_where_it_is_entered.py`, `tests/behavioral/contracts/test_analytics_catalog.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_welcome.py`, `tests/behavioral/scenarios/test_analytics_funnel_flow.py`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/forms/` |
| `app/forms/form/form_state.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_form_expiry_sweep.py`, `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_journey_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/forms/discord/`, `tests/forms/form/test_form.py`, `tests/forms/form/test_manager.py` |
| `app/forms/form/form_yaml.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/contracts/test_every_list_add_is_grey.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_birthdays_flow.py`, `tests/behavioral/scenarios/test_card_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/core/test_i18n.py`, `tests/core/test_tokens.py`, `tests/core/test_utils.py`, `tests/forms/`, `tests/test_admin_templates.py`, `tests/test_facts.py`, `tests/test_migration_notice_messages_mode.py`, `tests/test_migration_welcome_messages_mode.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_video.py`, `tests/test_outside_calls.py`, `tests/test_welcome_messages.py`, `tests/test_yaml_reference.py` |
| `app/forms/form/looks.py` | `tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py`, `tests/behavioral/stories/`, `tests/core/test_design.py`, `tests/forms/test_boundary.py`, `tests/scripts/test_design_page.py` |
| `app/forms/form/lookups.py` | `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/features/test_features.py`, `tests/forms/form/test_lookups.py`, `tests/test_outside_calls.py` |
| `app/forms/form/manager.py` | `tests/behavioral/contracts/test_a_value_is_refused_where_it_is_entered.py`, `tests/behavioral/contracts/test_every_panel_opens_its_statistics.py`, `tests/behavioral/contracts/test_manager_form_consumers.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_block_links.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_block_links_flow.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/` |
| `app/forms/form/responses/summary.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py`, `tests/forms/form/test_manager.py` |
| `app/forms/form/responses/transforms.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/forms/form/test_form_yaml.py` |
| `app/forms/form/responses/validations.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/scenarios/test_birthdays_flow.py`, `tests/behavioral/scenarios/test_reaction_roles_flow.py`, `tests/behavioral/scenarios/test_welcome_flow.py`, `tests/behavioral/test_harness.py`, `tests/core/test_emoji.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form_yaml.py`, `tests/forms/form/test_validations.py` |
| `app/forms/vocabulary.yml` | `tests/behavioral/golden/`, `tests/forms/form/`, `tests/test_commands.py` |
| `app/integrations/` | `tests/test_outside_calls.py` |
| `app/integrations/__init__.py` | `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_report.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/test_outside_calls.py`, `tests/test_report.py` |
| `app/integrations/google_translate.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py` |
| `app/integrations/http.py` | `tests/behavioral/contracts/test_config_cache.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/test_notifications_kick.py`, `tests/test_screen_share.py` |
| `app/integrations/kick/client.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_kick_flow.py`, `tests/test_notifications_kick.py` |
| `app/integrations/rooms/` | `tests/test_screen_share.py`, `tests/behavioral/scenarios/test_screen_share_flow.py`, `tests/test_outside_calls.py`, the service's own vectors (`rooms/test/vectors/`), `-m rooms` against `make rooms` (`rooms/.dev.vars` reporting to `http://localhost:5055/v1/webhooks`; `ROOMS_TEST_URL=http://localhost:8787 WEBHOOK_API_PORT=5055`) |
| `app/integrations/notion.py` | `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_logging.py`, `tests/behavioral/regressions/test_report.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/test_outside_calls.py`, `tests/test_report.py` |
| `app/integrations/reminders/client.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/test_dates.py` |
| `app/integrations/reminders/schedule.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/regressions/test_reminder_webhook.py` |
| `app/integrations/reminders/webhook.py` | `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/test_dates.py` |
| `app/integrations/twitch/accounts.py`, `app/integrations/twitch/client.py` | `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/features/test_features.py`, `tests/forms/form/test_lookups.py`, `tests/test_outside_calls.py` |
| `app/integrations/youtube/client.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_notifications_youtube_live.py` |
| `app/integrations/youtube/hub.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_reminders_api_contract.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_youtube_live_flow.py`, `tests/test_dates.py`, `tests/test_notifications_youtube_live.py` |
| `app/integrations/youtube/webhook.py` | `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_reminder_webhook.py`, `tests/behavioral/regressions/test_youtube.py` |
| `app/languages/texts.yml` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_slash_command_copy.py` |
| `app/languages/*.yml` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_copy_primitives.py`, `tests/behavioral/contracts/test_slash_command_copy.py`, `tests/behavioral/regressions/test_language.py`, `tests/core/test_i18n.py`, `tests/test_commands.py`, `tests/test_yaml_layout.py`, `tests/test_yaml_reference.py` |
| `app/logger.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/contracts/test_heartbeat.py`, `tests/behavioral/contracts/test_journey.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_logging.py`, `tests/test_analytics_storage.py`, `tests/test_config.py` |
| `app/migrations/` | `tests/behavioral/regressions/test_one_record_of_whether_a_feature_is_on.py`, `tests/test_migrations.py`, `tests/test_outside_calls.py` |
| `app/migrations/schema/` | `tests/test_query_plans.py` |
| `app/migrations/schema/0001_baseline.py` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/behavioral/regressions/test_reminder_webhook.py` |
| `app/translator.py` | `tests/behavioral/contracts/test_a_text_names_only_registered_commands.py`, `tests/behavioral/contracts/test_slash_command_copy.py` |
| `app/ui/buttons.py` | `tests/behavioral/` |
| `app/ui/confirm_action.py` | `tests/behavioral/contracts/test_components_v2_limits.py`, `tests/behavioral/contracts/test_logger_trace.py`, `tests/behavioral/contracts/test_log_cards.py`, `tests/behavioral/regressions/test_birthdays.py`, `tests/behavioral/regressions/test_ui.py`, `tests/behavioral/scenarios/test_roles_flow.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/test_default_roles.py` |
| `app/ui/control_card.py` | `tests/behavioral/golden/`, `tests/behavioral/scenarios/test_screen_share_flow.py`, `tests/behavioral/regressions/test_screen_share.py`, `tests/behavioral/scenarios/test_clear_messages_flow.py` |
| `app/ui/embed.py` | `tests/behavioral/`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_form.py`, `tests/forms/form/test_form_yaml.py`, `tests/test_default_roles.py`, `tests/test_notifications_kick.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_live.py`, `tests/test_notifications_youtube_video.py` |
| `app/ui/message_actions.py` | `tests/behavioral/contracts/test_message_actions.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/behavioral/scenarios/test_setup_flow.py` |
| `app/ui/message_preview.py` | `tests/behavioral/contracts/test_application_emojis.py`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_event_loop_is_never_blocked.py`, `tests/behavioral/regressions/test_ui.py`, `tests/test_notifications_kick.py`, `tests/test_notifications_twitch.py`, `tests/test_notifications_youtube_live.py`, `tests/test_notifications_youtube_video.py` |
| `app/ui/pagination.py`, `app/ui/records.py` | `tests/behavioral/contracts/test_records_view.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/scenarios/test_block_links_flow.py` |
| `app/ui/report_browser.py` | `tests/behavioral/contracts/test_report_browser.py` |
| `app/ui/step_strip.py` | `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_frame.py`, `tests/test_step_strip.py` |
| `docs/grafana/` | `tests/test_metrics.py` |
| `docs/ux-changes.md` | `tests/behavioral/golden/test_golden_transcripts.py` |
| `pyproject.toml` | `tests/test_release_workflow.py` |
| `requirements.txt` | `tests/behavioral/contracts/test_debug_logs.py`, `tests/test_release_workflow.py` |
| `scripts/keiko/birthdays/repair.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/scripts/test_birthday_repair.py` |
| `scripts/keiko/logs/` | `tests/scripts/` |
| `scripts/keiko/yamldoc/` | `tests/test_docs_index.py`, `tests/test_yaml_layout.py`, `tests/test_yaml_reference.py` |
| `tests/behavioral/harness/` | `tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`, `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_card.py`, `tests/behavioral/regressions/test_help.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/test_harness.py`, `tests/core/test_app_commands.py`, `tests/test_help.py`, `tests/test_reaction_roles.py` |
| `tests/behavioral/harness/message_store.py` | `tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_cache_and_data.py`, `tests/behavioral/regressions/test_runtime.py`, `tests/forms/discord/test_discord_adapter.py`, `tests/forms/form/test_frame.py`, `tests/test_step_strip.py` |
| `tests/generators/moderations.py` | `tests/behavioral/contracts/test_birthday_reminders.py`, `tests/behavioral/contracts/test_server_settings.py`, `tests/behavioral/contracts/test_server_timezone.py`, `tests/behavioral/golden/`, `tests/behavioral/regressions/test_every_message_in_a_server_speaks_its_language.py`, `tests/behavioral/regressions/test_language.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/scripts/test_birthday_repair.py` |
| `tests/mocks/database.py` | `tests/behavioral/golden/`, `tests/behavioral/regressions/test_a_save_is_never_undone_by_the_cache.py`, `tests/behavioral/regressions/test_analytics.py`, `tests/behavioral/regressions/test_panel.py`, `tests/behavioral/regressions/test_report.py`, `tests/behavioral/regressions/test_youtube.py`, `tests/behavioral/scenarios/test_panel_flow.py`, `tests/behavioral/scenarios/test_report_flow.py`, `tests/behavioral/scenarios/test_twitch_flow.py`, `tests/core/test_cache.py`, `tests/forms/form/test_manager.py`, `tests/test_analytics_storage.py` |
| `tests/mocks/discord.py` | `tests/behavioral/contracts/test_setup_dashboard.py`, `tests/behavioral/regressions/test_help.py`, `tests/behavioral/regressions/test_stream_elements.py`, `tests/behavioral/test_harness.py`, `tests/core/test_app_commands.py`, `tests/test_help.py` |

## Risk-based coverage priorities

- **High**: `decide` and the session store, the compiler and the `when`
  grammar, the manager panel and its child sessions, the adapter's stale
  click and expiry handling, localization resolution, persistence through
  the feature modules, the persisted document shape.
- **Medium**: validators/transforms, edit/back/cancel navigation, command
  families sharing a configuration shape.
- **Low**: isolated visual details and copy that does not affect behavior
  (the goldens already pin them).

Do not chase exhaustive coverage; add scenarios where bugs and risk
appear. When a new command adopts the manager with a meaningfully new
configuration shape, add it to the parametrized consumer contract
(`tests/behavioral/contracts/test_manager_form_consumers.py`) and record
its golden paths.

## Feature completion criteria

A feature that touches shared infrastructure is complete only when: its
own scenarios pass; representative existing consumers still pass
(`pytest -m "shared_contract"`); the golden books pass, or what they show
changed for an admin and has its row in `docs/ux-changes.md`; relevant localization
scenarios pass; and existing saved configuration still loads and displays. A change to
a file that `make lint` (its file list is the `lint` target of the Makefile) checks
also needs it green, and a change to the tree passes `tests/test_structure.py` and
`tests/test_commands.py`. The final report must include
the `## Regression protection` section defined in
`.claude/rules/bug-fix-protocol.md`.

## Known limitations (what still needs a real Discord guild)

Covered offline (behavioral suite): the full manager lifecycle through
its real buttons (pause and resume in one click, the delete with its red question,
add/edit/remove item through the real child session and the item picker),
the edit flow from the panel, the file-upload logic (fake attachment, real
re-upload path, recorded dump channel), Twitch subscribe/unsubscribe
orchestration against the recording API mock (`is_dev` gate opened per
scenario), session expiry (the clock passes every deadline and the message
loses its buttons once), duplicate and stale clicks, two clicks racing on
one session, and Discord's Components V2 hard limits (≤40 components,
≤4000 chars of text) checked against the real cards.

Irreducibly manual / live-only: drift of the real Discord API and of
the discord.py releases (the fakes encode our model of Discord — a scheduled
live smoke in a dedicated test guild is the only detector); real
permission/intent enforcement and the 3-second acknowledge window; the
actual CDN file hosting; the real Twitch/YouTube EventSub contract; and
the visual judgment of how Components V2 render in Discord's client.
The CDN half of `app/core/images.py` also calls an endpoint discord.py does not wrap
(`POST /attachments/refresh-urls`, to re-sign a link Keiko already uploaded), and
`tests/behavioral/regressions/test_welcome.py` fakes its response, so a discord.py bump
or an API change shows up there first.
Note that fully automated end-to-end clicking against real Discord is not
merely hard — bots cannot click buttons and automating a user account
violates Discord's ToS, so offline click simulation is the correct
mechanism, not a workaround. Keep the live smoke small, on a **dedicated
test guild and application** (never production credentials), and never in
the default suite.
