"""Keiko's text roles: each is written in the markdown `app/design/tokens.yml` gives
it and read back from that same markdown, so a role changed there changes how every
screen writes it and how every reader takes it apart; a field's messages read as
one value or as one block of several."""

import re
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path

import pytest

from app.core import design, markdown
from app.forms.form.responses.summary import valued

pytestmark = pytest.mark.unit

WRITTEN = {
    "h2": "## Canal",
    "h3": "### Canal",
    "bold": "**Canal**",
    "quote": "> Canal",
    "subtext": "-# Canal",
    "dash": "- Canal",
    "code_bullets": "```• Canal```",
    "plain": "Canal",
}
WRITERS: dict[str, Callable[[str], str]] = {
    "title": markdown.title,
    "subtitle": markdown.subtitle,
    "message_title": markdown.message_title,
    "block_heading": markdown.block_heading,
    "label": markdown.label,
    "value": markdown.value,
    "secondary": markdown.secondary,
    "body": markdown.body,
    "list_item": markdown.list_item,
}
ROLES = sorted(design.TextStyles.model_fields)
Swap = Callable[..., None]


@pytest.fixture
def catalog_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Swap]:
    """Read the catalog from a copy of tokens.yml whose named text roles take the
    given markdown, through a cache of its own, so the real catalog stays read."""

    def swap(**kinds: str) -> None:
        tokens = design.TOKENS.read_text(encoding="utf-8")
        for role, kind in kinds.items():
            tokens, count = re.subn(
                rf"^(\s+){role}: \w+$", rf"\g<1>{role}: {kind}", tokens, flags=re.M
            )
            assert count == 1, role
        written = tmp_path / "tokens.yml"
        written.write_text(tokens, encoding="utf-8")
        monkeypatch.setattr(design, "TOKENS", written)
        monkeypatch.setattr(design, "catalog", cache(design.catalog.__wrapped__))

    yield swap
    monkeypatch.undo()


def _kind(role: str) -> str:
    return dict(design.tokens().keiko.text_styles)[role]


def test_every_role_of_the_catalog_has_its_writer():
    assert set(ROLES) == {*WRITERS, "messages"}


@pytest.mark.parametrize("role", sorted(WRITERS))
def test_each_role_is_written_in_the_markdown_tokens_yml_gives_it(role: str):
    assert WRITERS[role]("Canal") == WRITTEN[_kind(role)]


@pytest.mark.parametrize("kind", sorted(WRITTEN))
def test_a_role_changed_in_tokens_yml_is_written_and_read_back_alike(
    catalog_with: Swap, kind: str
):
    catalog_with(**dict.fromkeys(ROLES, kind))

    for role in ROLES:
        written = markdown.written(role, "Canal")
        assert written == WRITTEN[kind], role
        assert markdown.unwritten(role, written) == "Canal", role
        assert markdown.opens(role, written) is (kind != "plain"), role
    assert markdown.unmarked("label", f"🎭 {markdown.label('Canal')}") == "🎭 Canal"


def test_a_value_written_plain_is_read_as_one_line_beside_its_label(
    catalog_with: Swap,
):
    """A reader follows the role: a quoted value sits under its label, the same
    value written plain sits beside it."""
    shown = "#geral"
    quoted = valued("", "Canal", markdown.value(shown))
    catalog_with(value="plain")

    assert markdown.value(shown) == shown
    assert not markdown.spans_lines(markdown.value(shown))
    assert (
        valued("", "Canal", markdown.value(shown))
        == f"{markdown.label('Canal:')} #geral"
    )
    assert quoted == f"{markdown.label('Canal')}\n> #geral"


def test_a_value_marks_every_line_of_a_text_and_a_value_line_only_its_first(
    catalog_with: Swap,
):
    """P7 (step 52): a quoted value of several lines quotes each one, not only the
    first (the reaction roles' content lost its `>` under the title)."""
    catalog_with(value="quote", label="bold")

    assert (
        markdown.value("Título\nClique nos botões") == "> Título\n> Clique nos botões"
    )
    assert markdown.value("um") == "> um"
    assert markdown.value_line("um\ndois") == "> um\ndois"
    assert markdown.labelled_value("Canal", "#geral") == "> **Canal:** #geral"
    assert markdown.unwritten("value", "> um\n> dois") == "um\n> dois"


def test_one_message_reads_as_a_value_and_several_as_one_block_of_bullets(
    catalog_with: Swap,
):
    catalog_with(value="quote", messages="code_bullets")

    assert markdown.messages([]) == ""
    assert markdown.messages(["Bora!\nAo vivo!"]) == "> Bora!\n> Ao vivo!"
    assert markdown.messages(["Bora!", "Ao vivo!\nCorre!"]) == (
        "```• Bora!\n• Ao vivo!\nCorre!```"
    )
    assert markdown.opens("messages", markdown.messages(["Bora!", "Corre!"]))


def test_several_messages_in_a_markdown_of_lines_read_one_per_line(catalog_with: Swap):
    catalog_with(messages="dash")

    assert markdown.messages(["Bora!", "Corre!"]) == "- Bora!\n- Corre!"
    assert markdown.lists(markdown.messages(["Bora!", "Corre!"]))


@pytest.mark.parametrize(
    "shown, spans, listed",
    [
        pytest.param("- um", True, True, id="list-item"),
        pytest.param("1. um", True, True, id="numbered"),
        pytest.param("```• um\n• dois```", True, False, id="messages"),
        pytest.param("> um", True, False, id="value"),
        pytest.param("um\ndois", True, False, id="several-lines"),
        pytest.param("um", False, False, id="one-line"),
    ],
)
def test_a_text_spans_the_lines_under_its_label_when_it_is_a_list_a_value_or_long(
    catalog_with: Swap, shown: str, spans: bool, listed: bool
):
    catalog_with(value="quote", list_item="dash", messages="code_bullets")

    assert markdown.spans_lines(shown) is spans
    assert markdown.lists(shown) is listed


def test_a_numbered_list_counts_from_one():
    assert [markdown.numbered(index, "um") for index in (1, 2)] == ["1. um", "2. um"]
    assert markdown.lists(markdown.numbered(1, "um"))


def test_a_title_and_a_subtitle_are_headings_and_a_block_heading_is_not(
    catalog_with: Swap,
):
    catalog_with(title="h2", subtitle="h2", block_heading="h3")

    assert markdown.is_heading(markdown.title("Cargos"))
    assert markdown.is_heading(markdown.subtitle("Cargos"))
    assert not markdown.is_heading(markdown.block_heading("Cargos"))
    assert not markdown.is_heading("Cargos")
