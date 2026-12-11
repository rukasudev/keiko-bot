"""Shared-component contract: the manager view must keep working for every
command that consumes it.

`send_command_manager_message` (app/core/servers.py) + the summary
renderers in app/core/utils.py are shared infrastructure: a change made
for ONE command has historically broken the saved-configuration display of
the OTHERS. Each consumer below uses
its real production YAML and a cog document in the real persisted shape
(the same shape the behavioral scenarios verified end-to-end).

What broke: while developing the birthday-reminder flow, shared summary
rendering (then `parse_settings_with_database_values` in app/core/utils.py,
today `panel_rows`) was changed and stopped resolving titles for keys nested
inside `multi_select.selects[]`. The new consumer (birthday) worked, so its
tests passed, while /moderations default roles silently lost its saved
configuration in the manager panel, found only by running the command in
Discord. Guaranteed: a command whose values live in nested multi_select keys
keeps showing every saved value with its localized label and mention
(`test_manager_form_renders_existing_configuration`), and consumers opened
side by side in one process each render their own saved values
(`test_one_command_config_does_not_leak_into_another`).
"""

import pytest

from app.core.utils import ml

pytestmark = [pytest.mark.behavioral, pytest.mark.shared_contract("manager_form")]

GUILD_ID = "123456789"

# Documents in the REAL persisted shape produced by Form._parse_responses_to_cog
# (flat values or {style, values} envelopes; compositions as {style, values[]}).
CONSUMERS = [
    pytest.param(
        "default_roles",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "default_roles": {"style": "role", "values": "201"},
            "default_roles_bot": {"style": "role", "values": ["202"]},
        },
        ["Cargos para membros", "<@&201>", "Cargos para bots", "<@&202>"],
        id="default_roles-nested-multi-select",
    ),
    pytest.param(
        "block_links",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "mode": "block_all",
            "allowed_chats": {"style": "channel", "values": "100"},
            "allowed_roles": {"style": "role", "values": "201"},
            "allowed_links": {
                "style": "bullet",
                "values": ["youtube.com", "twitch.tv"],
            },
            "custom_links": {
                "style": "composition",
                "values": [
                    {
                        "link": {"value": "meusite.com.br", "title": "Link ou Site"},
                        "match_type": {
                            "value": "🌐 Todos os links desse site",
                            "_raw_value": "domain",
                            "title": "Como Devo Considerar?",
                        },
                    },
                ],
            },
            "answer": "Nada de links aqui! :p",
        },
        [
            "Bloquear todos",
            "<#100>",
            "<@&201>",
            "youtube.com",
            "meusite.com.br",
            "Nada de links aqui! :p",
        ],
        id="block_links-card-first-shape",
    ),
    pytest.param(
        "notifications_twitch",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "notifications": {
                "style": "composition",
                "values": [
                    {
                        "channel": {"value": "100", "style": "channel"},
                        "streamer": {"value": "gaules"},
                    }
                ],
            },
        },
        ["<#100>", "gaules"],
        id="notifications_twitch-composition",
    ),
    pytest.param(
        "reaction_roles",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "menus": {
                "style": "composition",
                "values": [
                    {
                        "channel": {"value": "100", "style": "channel"},
                        "title": {"value": "🏷️ Escolha seus cargos"},
                        "roles": {"value": ["201"], "style": "role"},
                        "state": {"menu_id": "0123456789abcdef0123456789abcdef"},
                    }
                ],
            },
        },
        ["<#100>", "Escolha seus cargos", "<@&201>"],
        id="reaction_roles-composition-with-item-state",
    ),
]


@pytest.mark.parametrize("command_key,cog_data,expected_values", CONSUMERS)
async def test_manager_form_renders_existing_configuration(
    command_key, cog_data, expected_values, scenario_factory
):
    scenario = await scenario_factory(locale="pt-br").start_manager(
        command_key, cog_data
    )
    scenario.expect_message(kind="send", ephemeral=True)
    scenario.expect_configuration_values(*expected_values)

    for button_key in ("edit", "pause", "disable", "help"):
        scenario.expect_component(
            label_or_action=ml(f"buttons.{button_key}.label", locale="pt-br")
        )


async def test_manager_form_renders_birthday_via_real_settings_provider(
    scenario_factory, deps
):
    """Birthday is the one consumer with a custom settings_provider; seed the
    DB through the real data layer and build cog_data with the real provider
    input function."""
    from app.commands.birthdays.service import (
        birthday_manager_cog_data,
        save_birthday_config,
    )
    from tests.generators.birthdays import saved_birthday

    await save_birthday_config(
        GUILD_ID,
        "100",
        False,
        notification_time="08:00",
    )
    saved_birthday(GUILD_ID, "555", "05-12")

    cog_data = await birthday_manager_cog_data(GUILD_ID)
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "reminders_birthday", cog_data
    )
    scenario.expect_message(kind="send", ephemeral=True)
    scenario.expect_configuration_values("<@555>", "12 de maio")
    await scenario.click("edit:group:settings")
    scenario.expect_configuration_values("<#100>", "08:00")


async def test_manager_form_renders_legacy_block_links_through_normalize(
    scenario_factory,
):
    """Legacy (pre-redesign) block_links documents reach the manager through
    normalize_block_links_config — the real read seam in the service."""
    from app.commands.block_links.service import normalize_block_links_config

    legacy = {
        "guild_id": GUILD_ID,
        "enabled": True,
        "allowed_chats": {"style": "channel", "values": "100"},
        "allowed_links": ["Youtube", "Spotify"],
        "answer": "Nada de links aqui! :p",
    }
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "block_links", normalize_block_links_config(legacy)
    )
    scenario.expect_message(kind="send", ephemeral=True)
    scenario.expect_configuration_values(
        "Bloquear todos",  # defaulted mode, localized label
        "youtube.com",
        "spotify.com",  # labels translated to domains
        "<#100>",
        "Nada de links aqui! :p",
    )


async def test_manager_form_supports_empty_configuration(scenario_factory):
    scenario = await scenario_factory(locale="pt-br").start_manager(
        "block_links", {"guild_id": GUILD_ID, "enabled": True}
    )
    scenario.expect_message(kind="send", ephemeral=True)


async def test_one_command_config_does_not_leak_into_another(scenario_factory):
    roles_scenario = await scenario_factory(locale="pt-br").start_manager(
        "default_roles",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "default_roles": {"style": "role", "values": "201"},
        },
    )
    twitch_scenario = await scenario_factory(locale="pt-br").start_manager(
        "notifications_twitch",
        {
            "guild_id": GUILD_ID,
            "enabled": True,
            "notifications": {
                "style": "composition",
                "values": [{"streamer": {"value": "gaules"}}],
            },
        },
    )

    roles_summary = roles_scenario.rendered_summary
    twitch_summary = twitch_scenario.rendered_summary
    assert "<@&201>" in roles_summary and "gaules" not in roles_summary
    assert "gaules" in twitch_summary and "<@&201>" not in twitch_summary
