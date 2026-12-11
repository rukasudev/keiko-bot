"""The edit tool's texts, looks and orders, on a copy of the repository's copy files,
forms and catalog.

A line of a story is traced to the copy key that writes it, tokens read as
wildcards: a plain text, a text with a value filled in and a title, and a line no
text of Keiko's writes, a member's value or a mention, is said to be none. A text is
written in both locales into the file that writes its key, every other byte of the
file as it was, and checked by the loader that reads the file: a refused value names
its field and writes nothing. Each warning of the standard fires on its own case and
on no text the catalog writes today. A card's sections move in their command's form,
which the form compiler still accepts. The site's "Salvar mudanças" sends its edits as
one batch: each is written in order and the stories are drawn once, and an edit its
file refuses is answered with its reason while the others stay written. Undoing an
edit writes its file back byte for byte, and an undo is refused once the file changed
after it.
"""

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core.commands import REPOSITORY, copy_files, form_files, strict_yaml  # noqa: E402
from app.forms.form.form_yaml import compile_form  # noqa: E402
from scripts.keiko.designdoc import edit, screens, source  # noqa: E402
from scripts.keiko.designdoc.assets import Assets  # noqa: E402
from scripts.keiko.designdoc.render import record  # noqa: E402

pytestmark = pytest.mark.unit

SETUP_CARD = "block_links/setup_happy.pt-br#2"
PANEL = "block_links/manager_disable.pt-br#1"
DIALOG = "block_links/manager_disable.pt-br#2"
FORM = "app/commands/block_links/form.yml"
COPY = "app/commands/block_links/copy.yml"
TITLE = "block_links.form.steps.link_settings.title"
DESCRIPTION = "block_links.form.steps.link_settings.description"


@pytest.fixture
def tool(tmp_path):
    """The tool on a copy of the copy files, the forms, the vocabulary and the
    catalog, drawing this tree's stories."""
    for relative in [
        "app/forms/vocabulary.yml",
        *(
            f"app/languages/{path.name}"
            for path in (REPOSITORY / "app/languages").glob("*.yml")
        ),
        *(path.relative_to(REPOSITORY).as_posix() for path in copy_files().values()),
        *(path.relative_to(REPOSITORY).as_posix() for path in form_files().values()),
    ]:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPOSITORY / relative, target)
    shutil.copytree(source.CATALOG, tmp_path / "design")
    (tmp_path / "docs").mkdir()
    return edit.Editor(
        folder=tmp_path / "design",
        runner=edit.Fixed(source.stories()),
        docs=tmp_path / "docs",
        root=tmp_path,
    )


def _post(tool, path, body):
    answer = edit.reply(tool, "POST", path, json.dumps(body).encode("utf-8"))
    return answer.status, json.loads(answer.data)


def _keys(answer):
    return [key["key"] for key in answer["keys"]]


@pytest.mark.parametrize(
    "story, text, found, key",
    [
        (
            SETUP_CARD,
            "Escolha como eu trato os links do seu servidor.",
            "one",
            DESCRIPTION,
        ),
        (
            SETUP_CARD,
            "-# • Passo 2 de 4 | Use o comando `/reportar` para me contar um bug",
            "one",
            "texts.setup_frame.step",
        ),
        (PANEL, "## 🚫 Bloqueio de Links", "one", "block_links.form.steps.form.title"),
        (SETUP_CARD, "## Configurações Gerais ⚙️", "one", TITLE),
        (
            SETUP_CARD,
            "## 🚫 Configurando Bloqueio de Links",
            "several",
            "texts.setup_frame.title",
        ),
    ],
    ids=["plain", "token", "title", "title-emoji-after", "title-and-its-value"],
)
def test_a_line_of_a_story_is_traced_to_the_key_that_writes_it(
    tool, story, text, found, key
):
    status, answer = _post(
        tool, "/api/text/find", {"story": story, "locale": "pt-br", "text": text}
    )

    assert status == 200
    assert answer["found"] == found
    assert key in _keys(answer)
    if found == "several":
        assert answer["says"]["pt-br"] and answer["says"]["en-us"]


@pytest.mark.parametrize(
    "text", ["> <#100>", "- `meusite.com.br`", "> Nada de links aqui! :p"]
)
def test_a_line_no_text_of_keikos_writes_is_said_to_be_none(tool, text):
    status, answer = _post(
        tool, "/api/text/find", {"story": PANEL, "locale": "pt-br", "text": text}
    )

    assert status == 200
    assert answer["found"] == "none" and answer["keys"] == []
    assert "não é do Keiko" in answer["says"]["pt-br"]


def test_the_screen_names_each_buttons_catalog_name_row_and_place(tool):
    status, answer = _post(tool, "/api/screen", {"story": DIALOG, "locale": "pt-br"})

    assert status == 200
    assert answer["component"] == "dialog_delete" and answer["accent"] == "danger"
    assert [
        (button["button"], button["row"], button["index"], button["style"])
        for button in answer["buttons"]
    ] == [
        ("delete_all", "below", 0, "danger"),
        ("pause", "below", 1, "primary"),
        ("back", "below", 2, "secondary"),
    ]


def test_the_screen_of_a_card_step_places_its_sections(tool):
    status, answer = _post(
        tool, "/api/screen", {"story": SETUP_CARD, "locale": "pt-br"}
    )

    drawn = {section["key"]: section["at"] for section in answer["sections"]}
    assert status == 200 and answer["step"] == "link_settings"
    assert drawn["mode"] == "components.0.components.4"
    assert drawn["answer"] == "components.0.components.7.components.0"
    assert drawn["blocked_links"] is None


def _changed_lines(before: str, after: str):
    old, new = before.split("\n"), after.split("\n")
    assert len(old) == len(new)
    return [
        (old_line, new_line)
        for old_line, new_line in zip(old, new)
        if old_line != new_line
    ]


@pytest.mark.parametrize(
    "key, relative, values",
    [
        (TITLE, FORM, {"pt-br": "Ajustes: gerais", "en-us": "General options"}),
        (
            "block_links.command.setup.description",
            COPY,
            {
                "pt-br": "Apago os links que você escolher",
                "en-us": "I delete the links",
            },
        ),
        (
            "buttons.back.label",
            "app/languages/buttons.yml",
            {"pt-br": "Retornar", "en-us": "Return"},
        ),
        (
            "vocabulary.texts.exceptions",
            "app/forms/vocabulary.yml",
            {"pt-br": "Liberados", "en-us": "Allowed"},
        ),
    ],
    ids=["form", "command-copy", "shared-copy", "vocabulary"],
)
def test_a_text_edit_rewrites_only_its_two_lines_in_its_file(
    tool, key, relative, values
):
    path = tool.root / relative
    before = path.read_text(encoding="utf-8")

    status, answer = _post(tool, "/api/text/save", {"key": key, "values": values})

    after = path.read_text(encoding="utf-8")
    assert status == 200, answer
    changed = _changed_lines(before, after)
    assert len(changed) == 2
    assert {line.split(":", 1)[0].strip() for line, _ in changed} == {"en-us", "pt-br"}
    assert screens.located(key, tool.root).values == values
    assert answer["change"]["files"] == [source.shown(path)]
    assert f"+{changed[0][1]}" in answer["diff"]


def test_writing_back_a_texts_own_words_leaves_its_file_byte_for_byte(tool):
    for key in (TITLE, DESCRIPTION, "texts.setup_frame.step", "buttons.back.label"):
        place = screens.located(key, tool.root)
        before = place.path.read_bytes()

        assert screens.written_text(place, place.values).encode("utf-8") == before


def test_a_one_locale_edit_rewrites_one_line_and_warns_of_the_other(tool):
    path = tool.root / FORM
    before = path.read_text(encoding="utf-8")
    values = {"pt-br": "Ajustes Gerais", "en-us": "General Settings"}

    status, answer = _post(tool, "/api/text/save", {"key": TITLE, "values": values})

    assert status == 200
    assert _changed_lines(before, path.read_text(encoding="utf-8")) == [
        ("      pt-br: Configurações Gerais", "      pt-br: Ajustes Gerais")
    ]
    assert [warning["rule"] for warning in answer["warnings"]] == ["unchanged"]
    assert "inglês fica como estava" in answer["warnings"][0]["says"]["pt-br"]


@pytest.mark.parametrize(
    "request_, field",
    [
        (
            {
                "key": "block_links.command.setup.description",
                "values": {"pt-br": "Oi {user}", "en-us": "Hi"},
            },
            "command.setup.description",
        ),
        (
            {
                "key": "block_links.command.setup.description",
                "values": {"pt-br": "Oi $nobody", "en-us": "Hi"},
            },
            "block_links.command.setup.description",
        ),
        ({"key": TITLE, "values": {"pt-br": "Só um"}}, TITLE),
        ({"key": "block_links.nothing.here", "values": {}}, "block_links.nothing.here"),
    ],
    ids=["braces", "undeclared-value", "one-locale-missing", "unknown-key"],
)
def test_a_refused_text_names_its_field_and_writes_nothing(tool, request_, field):
    files = sorted(tool.root.rglob("*.yml"))
    before = {path: path.read_bytes() for path in files}

    status, answer = _post(tool, "/api/text/save", request_)

    assert status == 400
    assert answer["field"] == field
    assert field in answer["says"]["pt-br"] and field in answer["says"]["en-us"]
    assert {path: path.read_bytes() for path in files} == before
    assert tool.changes == []


@pytest.mark.parametrize(
    "path, request_, field",
    [
        (
            "/api/look",
            {"button": "pause", "scope": "token", "style": "blue"},
            "keiko.buttons.pause.style",
        ),
        (
            "/api/look",
            {
                "button": "pause",
                "scope": "row",
                "component": "dialog_delete",
                "row": "below",
                "style": "blue",
            },
            "keiko.actions.0.items.1.style",
        ),
        (
            "/api/accent",
            {"component": "dialog_delete", "accent": "pink"},
            "keiko.tokens.color",
        ),
        (
            "/api/row",
            {"component": "dialog_delete", "row": "below", "from": 0, "to": 9},
            "rows.below",
        ),
        (
            "/api/sections",
            {"form": "block_links", "step": "nowhere", "from": 0, "to": 1},
            "step",
        ),
    ],
    ids=["token-style", "row-style", "accent", "row-place", "section-step"],
)
def test_a_refused_look_or_order_names_its_field_and_writes_nothing(
    tool, path, request_, field
):
    files = sorted(tool.root.rglob("*.yml"))
    before = {file: file.read_bytes() for file in files}

    status, answer = _post(tool, path, request_)

    assert status == 400
    assert answer["field"] == field
    assert {file: file.read_bytes() for file in files} == before


def _place(key, values):
    return screens.Place(
        key, Path("x.yml"), "x.yml", "form", "x", ("steps", 1, "title"), "card", values
    )


BUDGETS = {"description": 150, "step_line": 100}


@pytest.mark.parametrize(
    "place, words, rule",
    [
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "Ajustes — gerais",
            "dash",
        ),
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "Ajustes – gerais",
            "dash",
        ),
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "Ajustes...",
            "ellipsis",
        ),
        (
            _place(
                "x.form.steps.a.title", {"pt-br": "🔒 Ajustes", "en-us": "🔒 Settings"}
            ),
            "Ajustes",
            "title_emoji",
        ),
        (
            _place(
                "x.form.steps.a.title", {"pt-br": "🔒 Ajustes", "en-us": "🔒 Settings"}
            ),
            "🔒🔒 Ajustes",
            "title_emoji",
        ),
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "⚙️ Ajustes",
            "title_no_emoji",
        ),
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "Ajustes • gerais",
            "bullet",
        ),
        (
            _place(
                "x.form.steps.a.title", {"pt-br": "Ajustes $x", "en-us": "Settings $x"}
            ),
            "Ajustes $x $y",
            "variable",
        ),
        (
            _place("x.form.steps.a.title", {"pt-br": "Ajustes", "en-us": "Settings"}),
            "Ajustes {user}",
            "variable",
        ),
        (
            screens.Place(
                "x.form.steps.form.description",
                Path("x"),
                "x",
                "form",
                "x",
                ("steps", 0, "description"),
                "intro",
                {"pt-br": "a", "en-us": "a"},
            ),
            "a" * 151,
            "budget",
        ),
        (
            screens.Place(
                "x.form.steps.a.description",
                Path("x"),
                "x",
                "form",
                "x",
                ("steps", 1, "description"),
                "card",
                {"pt-br": "a", "en-us": "a"},
            ),
            "a" * 101,
            "budget",
        ),
        (
            screens.Place(
                "x.form.steps.a.description",
                Path("x"),
                "x",
                "form",
                "x",
                ("steps", 1, "description"),
                "card",
                {"pt-br": "a", "en-us": "a"},
            ),
            "uma linha\noutra linha",
            "budget",
        ),
    ],
    ids=[
        "em-dash",
        "en-dash",
        "ellipsis",
        "title-lost-its-emoji",
        "title-two-emoji",
        "title-gained-an-emoji",
        "inline-bullet",
        "new-dollar-variable",
        "new-brace-variable",
        "description-budget",
        "step-line-budget",
        "step-line-two-lines",
    ],
)
def test_each_warning_fires_on_its_case_in_both_languages(place, words, rule):
    found = screens.standard(place, "pt-br", words, BUDGETS)

    assert rule in [warning.rule for warning in found]
    says = next(warning for warning in found if warning.rule == rule).says
    assert says["pt-br"] and says["en-us"] and says["pt-br"] != says["en-us"]
    for sentence in says.values():
        assert "—" not in sentence and "!" not in sentence and "..." not in sentence


def test_an_emoji_the_edit_adds_that_the_screen_draws_already_is_warned(tool):
    request_ = {
        "key": TITLE,
        "story": SETUP_CARD,
        "values": {"pt-br": "🚦 Configurações Gerais", "en-us": "🚦 General Settings"},
    }

    status, answer = _post(tool, "/api/text/check", request_)

    assert status == 200
    rules = {(warning["rule"], warning["locale"]) for warning in answer["warnings"]}
    assert ("emoji_twice", "pt-br") in rules
    assert (
        "🚦"
        in next(
            warning
            for warning in answer["warnings"]
            if warning["rule"] == "emoji_twice"
        )["says"]["pt-br"]
    )
    assert "+      pt-br: 🚦 Configurações Gerais" in answer["diff"]
    assert tool.changes == []


def test_no_warning_fires_on_a_text_the_catalog_writes_today():
    budgets = source.catalog().tokens["budgets"]
    texts = {
        place.key: place
        for form in sorted(set(form_files()) | set(copy_files()))
        for place in screens.written_by(form)
    }
    fired = [
        (key, locale, warning.rule)
        for key, place in sorted(texts.items())
        for locale in screens.LOCALES
        for warning in screens.standard(place, locale, place.values[locale], budgets)
    ]

    assert len(texts) > 500
    assert fired == []


def test_no_warning_fires_on_a_text_a_setup_or_a_panel_screen_draws_today():
    tokens = source.catalog().tokens
    budgets = tokens["budgets"]
    fired = []
    for story in source.stories().golden():
        if not story["path"].startswith(("setup_", "manager_")):
            continue
        payload = record(story, tokens, Assets(), set())["payload"]
        emoji = screens.drawn_emoji(payload.get("components") or [])
        found, _missed = screens.places(list(story["copy"]))
        for place in found:
            words = place.values[story["locale"]]
            fired += [
                (edit.name(story), place.key, warning.rule)
                for warning in screens.standard(
                    place, story["locale"], words, budgets, emoji
                )
            ]

    assert fired == []


def test_a_section_moves_in_its_commands_form_and_the_compiler_accepts_it(tool):
    path = tool.root / FORM
    before = path.read_text(encoding="utf-8")

    status, answer = _post(
        tool,
        "/api/sections",
        {"form": "block_links", "step": "link_settings", "from": "answer", "to": 0},
    )

    after = path.read_text(encoding="utf-8")
    raw = strict_yaml(after, FORM)
    card = next(step for step in raw["steps"] if step.get("key") == "link_settings")
    keys = [section["key"] for section in card["sections"]]
    assert status == 200
    assert keys[:3] == ["answer", "mode", "blocked_links"]
    assert compile_form("block_links", raw).step("link_settings")
    assert sorted(before.split("\n")) == sorted(after.split("\n"))
    assert "só neste comando" in answer["change"]["says"]["pt-br"]
    assert answer["change"]["says"]["pt-br"].startswith(
        "Minha resposta ao bloquear, Modo"
    )


def test_a_button_look_for_one_place_and_for_every_screen(tool):
    status_row, row = _post(
        tool,
        "/api/look",
        {
            "button": "pause",
            "scope": "row",
            "component": "dialog_delete",
            "row": "below",
            "style": "danger",
        },
    )
    status_token, token = _post(
        tool,
        "/api/look",
        {"button": "pause", "scope": "token", "style": "primary", "emoji": "▶️"},
    )

    spec = source.catalog(tool.folder)
    assert status_row == 200 and status_token == 200
    assert spec.components["dialog_delete"]["rows"]["below"][1]["style"] == "danger"
    assert spec.tokens["buttons"]["pause"] == {
        **spec.tokens["buttons"]["pause"],
        "style": "primary",
        "emoji": "▶️",
    }
    assert (
        row["change"]["says"]["pt-br"]
        == "Pausar: azul → vermelho, só em Diálogo de Desativar"
    )
    assert token["change"]["says"]["en-us"].endswith("on every screen")


def test_undo_writes_each_file_back_byte_for_byte(tool):
    files = sorted(tool.root.rglob("*.yml"))
    before = {path: path.read_bytes() for path in files}
    edits = [
        (
            "/api/text/save",
            {"key": TITLE, "values": {"pt-br": "Ajustes", "en-us": "Options"}},
        ),
        ("/api/look", {"button": "pause", "scope": "token", "style": "danger"}),
        ("/api/accent", {"component": "dialog_delete", "accent": "brand"}),
        (
            "/api/row",
            {"component": "dialog_delete", "row": "below", "from": 0, "to": 2},
        ),
        (
            "/api/sections",
            {"form": "block_links", "step": "link_settings", "from": 2, "to": 0},
        ),
    ]
    for path, body in edits:
        assert _post(tool, path, body)[0] == 200

    listed = json.loads(edit.reply(tool, "GET", "/api/changes").data)["changes"]
    status, first = _post(tool, "/api/undo", {"id": listed[1]["id"]})
    status_all, rest = _post(tool, "/api/discard", {})

    assert [change["kind"] for change in listed] == [
        "text",
        "look",
        "accent",
        "row",
        "sections",
    ]
    assert status == 200 and first["undone"]["kind"] == "look"
    assert status_all == 200 and rest["undone"] == [5, 4, 3, 1]
    assert {path: path.read_bytes() for path in files} == before
    assert tool.changes == []


def test_an_edit_the_page_cannot_draw_is_written_back_and_refused(tool):
    path = tool.folder / "tokens.yml"
    before = path.read_bytes()

    status, answer = _post(
        tool, "/api/look", {"button": "pause", "scope": "token", "emoji": "⏯️"}
    )

    assert status == 400 and answer["field"] == "emoji"
    assert "design emoji" in answer["says"]["en-us"]
    assert path.read_bytes() == before
    assert tool.changes == []


def test_an_undo_is_refused_once_its_file_changed_after_it(tool):
    path = tool.root / FORM
    assert (
        _post(
            tool,
            "/api/text/save",
            {"key": TITLE, "values": {"pt-br": "A", "en-us": "B"}},
        )[0]
        == 200
    )
    assert (
        _post(
            tool,
            "/api/text/save",
            {"key": DESCRIPTION, "values": {"pt-br": "C", "en-us": "D"}},
        )[0]
        == 200
    )
    second = path.read_bytes()

    status, answer = _post(tool, "/api/undo", {"id": 1})

    assert status == 409
    assert answer["field"] == source.shown(path)
    assert path.read_bytes() == second
    assert [change.id for change in tool.changes] == [1, 2]


def test_a_batch_writes_each_edit_in_order_and_draws_the_stories_once(
    tool, monkeypatch
):
    drawn = []
    rebuild = tool.rebuild
    monkeypatch.setattr(
        tool, "rebuild", lambda found: drawn.append(1) or rebuild(found)
    )
    form = tool.root / FORM
    tokens = tool.folder / "tokens.yml"
    before = {form: form.read_bytes(), tokens: tokens.read_bytes()}

    status, answer = _post(
        tool,
        "/api/batch",
        {
            "edits": [
                {
                    "endpoint": "/api/text/save",
                    "body": {
                        "key": TITLE,
                        "values": {"pt-br": "Ajustes", "en-us": "Options"},
                    },
                },
                {
                    "endpoint": "/api/look",
                    "body": {"button": "pause", "scope": "token", "style": "danger"},
                },
            ]
        },
    )

    assert status == 200, answer
    assert [result["status"] for result in answer["results"]] == [200, 200]
    assert [change["kind"] for change in answer["changes"]] == ["text", "look"]
    assert drawn == [1]
    assert "pt-br: Ajustes" in form.read_text(encoding="utf-8")
    assert source.catalog(tool.folder).tokens["buttons"]["pause"]["style"] == "danger"

    assert _post(tool, "/api/discard", {})[0] == 200
    assert {path: path.read_bytes() for path in before} == before


def test_an_edit_a_batch_cannot_write_says_why_and_the_others_stay_written(tool):
    form = tool.root / FORM

    status, answer = _post(
        tool,
        "/api/batch",
        {
            "edits": [
                {
                    "endpoint": "/api/text/save",
                    "body": {
                        "key": TITLE,
                        "values": {"pt-br": "Ajustes", "en-us": "Options"},
                    },
                },
                {
                    "endpoint": "/api/accent",
                    "body": {"component": "nowhere", "accent": "brand"},
                },
                {"endpoint": "/api/undo", "body": {}},
            ]
        },
    )

    assert status == 200
    assert [result["status"] for result in answer["results"]] == [200, 400, 400]
    assert answer["results"][1]["answer"]["field"] == "component"
    assert answer["results"][2]["answer"]["field"] == "endpoint"
    assert [change["kind"] for change in answer["changes"]] == ["text"]
    assert "pt-br: Ajustes" in form.read_text(encoding="utf-8")
