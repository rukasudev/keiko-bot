"""The leading emoji of a label: told apart from its text, and moved to a
component's emoji field only when it is one picture Discord draws there; and the emoji
an admin types for a value: a character emoji, or one of the server's own that Keiko
can use, worn by one value at most."""

import pytest

from app.core.emoji import ServerEmoji, drawn_emoji, found_emoji, worn_emojis

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("label", "drawn"),
    [
        pytest.param("🇧🇷 Brasil (UTC-3)", ("🇧🇷", "Brasil (UTC-3)"), id="flag"),
        pytest.param("🌐 UTC (UTC+0)", ("🌐", "UTC (UTC+0)"), id="pictograph"),
        pytest.param(
            "✅ Vários cargos", ("✅", "Vários cargos"), id="presented_symbol"
        ),
        pytest.param("⚙️ Ajustes", ("⚙️", "Ajustes"), id="symbol_asking_for_emoji"),
        pytest.param("👩‍💻 Devs", ("👩‍💻", "Devs"), id="joined_sequence"),
        pytest.param("#️⃣ Canais", ("#️⃣", "Canais"), id="keycap"),
    ],
)
def test_a_label_led_by_one_picture_gives_it_to_the_emoji_field(label, drawn):
    assert drawn_emoji(label) == drawn


@pytest.mark.parametrize(
    "label",
    [
        pytest.param("Brasil (UTC-3)", id="no_emoji"),
        pytest.param("→ Próximo", id="arrow_discord_refuses"),
        pytest.param(":flying_disc: Frisbee", id="shortcode"),
        pytest.param("🇧🇷🇺🇸 Dois países", id="two_flags"),
        pytest.param("🌐", id="emoji_alone"),
    ],
)
def test_a_label_led_by_anything_else_keeps_its_text_as_it_is(label):
    assert drawn_emoji(label) == ("", label)


SERVER = (
    ServerEmoji("900000000000000001", "valorant"),
    ServerEmoji("900000000000000002", "so_vip", usable=False),
)


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        pytest.param("🎮", "🎮", id="character_emoji"),
        pytest.param("  ❤️ ", "❤️", id="spaces_around"),
        pytest.param(":valorant:", "<:valorant:900000000000000001>", id="by_its_name"),
        pytest.param("Valorant", "<:valorant:900000000000000001>", id="name_any_case"),
        pytest.param(
            "<:velho:900000000000000001>",
            "<:valorant:900000000000000001>",
            id="pasted_by_its_id",
        ),
    ],
)
def test_an_emoji_the_server_lets_keiko_use_is_kept_as_discord_writes_it(typed, kept):
    assert found_emoji(typed, SERVER).text == kept


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        pytest.param(":valrant:", "not_found", id="no_such_name"),
        pytest.param("abc", "not_found", id="plain_text"),
        pytest.param("🎮🎲", "not_found", id="two_emojis"),
        pytest.param("<:outro:900000000000000009>", "not_found", id="another_servers"),
        pytest.param(":so_vip:", "not_usable", id="held_by_a_role"),
    ],
)
def test_anything_else_is_refused_with_why(typed, problem):
    assert found_emoji(typed, SERVER).problem == problem


def test_each_value_wears_its_own_emoji_or_a_number_no_other_value_wears():
    keycaps = ("1️⃣", "2️⃣", "3️⃣")

    worn = worn_emojis(["a", "b", "c"], {"b": "1️⃣", "c": "🎮"}, keycaps)

    assert worn == {"a": "2️⃣", "b": "1️⃣", "c": "🎮"}
