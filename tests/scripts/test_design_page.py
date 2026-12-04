"""`docs/design-system.html` is Keiko's design site, built by `make docs` from the
design catalog, the story of every variant and the stories of every golden path in
both locales, so its build is tested here.

The site is the same bytes on every build, its page and its data keep under their
size limits, and `make docs --check` refuses a stale one and a file no build writes,
which `make docs` removes. The catalog's text for agents is an index that names a text
per component file of the catalog; each text carries its component's rules, picks,
rows, do and don't and the code that draws it, and points at the YAML reference text
for the keys of the model that picks it instead of listing them. Every golden screen is
drawn in both locales and named in both, a modal a path opens is a screen of its
own, each move "Jogar" plays leaves a screen through a control that screen draws,
and the site links only files of the repository and the step strips it draws as
SVG, so a Mac and CI write the same site. The catalog files are written by the edit
tool in the layout the layout check keeps, so writing back what a file says gives
the file byte for byte: a sentence too long for its line folded at 88 columns, a
short list of names on one line, both read back as written; and the editor starts
from the catalog's own words. The editor writes what the bot reads and the prose, and nothing else; an edit the
catalog's model refuses never reaches a file, and its refusal names the field. The
kit draws a screen from the payload Discord got and never fetches nor stores
anything. Every variant is listed under its component, as its story drawn in both
locales or with the reason none shows it. A story about one part of a screen
outlines that part, a story about more says why, and a story opens on a state that
shows its component. A story that only gained its component's name is not moved.
The place a row keeps for a feature's own buttons is drawn as that place, never as a
button or a gap. The site never fetches an emoji at build time: one without its
Twemoji stops the build naming it.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from scripts.keiko.designdoc import edit, source, writer  # noqa: E402
from scripts.keiko.designdoc.assets import (  # noqa: E402
    MissingEmoji,
    emoji_in,
    twemoji,
)
from scripts.keiko.designdoc.page import (  # noqa: E402
    KIT,
    PAGE,
    PLAY,
    build,
    inputs,
    pages,
)
from scripts.keiko.designdoc.render import TEXT, component_text  # noqa: E402
from scripts.keiko.designdoc.site import strip_svg  # noqa: E402
from scripts.keiko.designdoc.stories import changes  # noqa: E402
from scripts.keiko.designdoc.stories import name as story_name  # noqa: E402
from scripts.keiko.designdoc.writer import rewritten  # noqa: E402
from scripts.keiko.yamldoc import DOCS, current, main, write  # noqa: E402
from scripts.keiko.yamldoc.files import read_file  # noqa: E402
from scripts.keiko.yamldoc.schema import read_schema  # noqa: E402

from app.core.design import COMMENTS, Styles  # noqa: E402
from app.core.utils import ml  # noqa: E402

pytestmark = pytest.mark.unit

KIT_CODE = Path(ROOT) / "scripts" / "keiko" / "templates" / "designdoc" / "kit.js"
LIMITS = {PAGE: 10_000, KIT: 3_200_000, PLAY: 600_000}
SELECTS = (3, 5, 6, 7, 8)
OPTIONS = re.compile(
    r'^Options: .* in `docs/(?P<file>[^`]+)`, "(?P<model>[^"]+)"\.$', re.M
)


def _catalog_copy(tmp_path: Path) -> edit.Editor:
    shutil.copytree(source.CATALOG, tmp_path / "design")
    (tmp_path / "docs").mkdir()
    runner = edit.Fixed(source.stories())
    return edit.Editor(
        folder=tmp_path / "design", runner=runner, docs=tmp_path / "docs"
    )


def _in_page_words(path: Path) -> dict:
    """The catalog file at `path` as the page and its editor name its keys."""
    read = source.validated(path, source.read(path))
    if path.name == "tokens.yml":
        return source.page_tokens(read)
    return source.page_component(read)


def _rows(path: Path) -> dict:
    return _in_page_words(path)["rows"]


def test_the_design_page_and_its_text_are_current():
    for name, content in pages().items():
        assert current(DOCS / name, content), f"docs/{name} is stale: run make docs"


def test_two_builds_write_the_same_bytes():
    first, second = build(), build()

    assert first.html == second.html
    assert first.texts == second.texts
    assert first.files == second.files


def test_the_page_and_its_data_keep_to_their_size():
    built = build()
    sizes = {PAGE: len(built.html.encode("utf-8"))}
    sizes |= {path: len(text.encode("utf-8")) for path, text in built.files.items()}

    assert set(sizes) == set(LIMITS)
    assert all(sizes[path] < limit for path, limit in LIMITS.items()), sizes


def test_every_golden_screen_is_drawn_in_both_locales_and_named_in_both():
    kit = build().kit
    names = kit["tables"]["name"]
    places = {}
    for screen in kit["screens"]:
        place = (screen["command"], screen["path"], screen["order"])
        places.setdefault(place, set()).add(screen["locale"])
        assert all(names[screen["name"]].get(locale) for locale in kit["locales"])
        assert kit["payloads"][screen["payload"]]["payload"], screen["id"]

    assert places
    assert all(locales == set(kit["locales"]) for locales in places.values())
    assert {item["id"] for item in kit["screens"]} == {
        story_name(story) for story in source.stories().golden()
    }


def test_a_modal_a_path_opens_is_a_screen_of_its_own():
    kit = build().kit
    events = kit["tables"]["event"]
    modals = [
        item for item in kit["screens"] if events[item["event"]]["kind"] == "modal"
    ]

    assert modals
    for item in modals:
        modal = kit["payloads"][item["payload"]]["payload"]["modal"]
        assert modal["title"] and modal["components"], item["id"]


def _at(payload, place):
    node = payload
    for step in place.split("."):
        node = node[int(step)] if isinstance(node, list) else node[step]
    return node


def test_every_move_jogar_plays_leaves_a_screen_through_a_control_it_draws():
    built = build()
    kit, play = built.kit, built.play
    screens = {item["id"]: item for item in kit["screens"]}

    assert set(play["commands"]) == {item["command"] for item in kit["screens"]}
    for command, books in play["commands"].items():
        for locale, book in books.items():
            paths = {
                item["path"]
                for item in screens.values()
                if (item["command"], item["locale"]) == (command, locale)
            }
            assert set(book["starts"]) == paths
            assert book["moves"]
            for move in book["moves"]:
                shown = screens[book["screens"][move["from"]]["id"]]
                payload = kit["payloads"][shown["payload"]]["payload"]
                control = move["control"]
                assert (shown["command"], shown["locale"]) == (command, locale)
                assert all(item["key"] in book["screens"] for item in move["to"])
                if control["kind"] == "submit":
                    assert "modal" in payload, move
                else:
                    drawn = _at(payload, control["path"])
                    wanted = (2,) if control["kind"] == "button" else SELECTS
                    assert drawn["type"] in wanted, move


def test_the_site_links_only_repository_files_and_the_svg_it_draws():
    """Broke as: the page named each picture it drew (the step strips) by a digest of
    its PNG bytes, and the Pillow wheels pack the same pixels differently (zlib-ng on
    macOS, zlib on Linux), so the page `make docs` wrote on a Mac was stale in CI.

    Guaranteed: the site writes no painted picture; every picture it links is a file
    of the repository or an SVG it draws, so a Mac and CI write the same site."""
    built = build()
    links = re.findall(r'(?:src|href)="([^"]+)"', built.html)
    local = [link for link in links if not link.startswith("https://")]

    assert local
    for link in [*local, *built.kit["images"].values()]:
        if link.startswith("data:"):
            assert link.startswith("data:image/svg+xml;base64,")
            continue
        target = (DOCS / link).resolve()
        assert target.is_file() or link in built.files, link
    assert not any(path.endswith(".png") for path in built.files)


def test_a_step_strip_is_drawn_with_its_steps_done_current_and_next():
    svg = base64.b64decode(strip_svg(2, 4).split(",", 1)[1]).decode()

    assert svg.count("<polyline") == 1
    assert svg.count("<text") == 3
    assert ">2</text>" in svg and ">4</text>" in svg and ">1</text>" not in svg


def test_the_check_refuses_a_stale_design_page_and_a_file_no_build_writes(
    tmp_path, capsys
):
    write(tmp_path)
    assert main(["--check", "--out", str(tmp_path)]) == 0

    (tmp_path / PAGE).write_text("stale", encoding="utf-8")
    gone = [
        tmp_path / "design-system" / "gone.png",
        tmp_path / "design-system" / "components" / "gone.md",
        tmp_path / "yaml-reference" / "gone.md",
    ]
    for path in gone:
        path.write_bytes(b"old")

    assert main(["--check", "--out", str(tmp_path)]) == 1
    said = capsys.readouterr().err
    assert f"{tmp_path / PAGE} is stale: run make docs" in said
    assert all(f"{path} is stale" in said for path in gone)

    write(tmp_path)

    assert not any(path.exists() for path in gone)


@pytest.mark.parametrize("path", source.files(), ids=lambda path: source.shown(path))
def test_writing_back_a_catalog_file_gives_it_byte_for_byte(path):
    text = path.read_text(encoding="utf-8")
    schema = read_schema(source.model_of(path))

    written = rewritten(text, source.read(path), schema, source.shown(path))

    assert written == text
    assert read_file(schema, written, source.shown(path)).problems == []


def test_the_writer_folds_a_long_sentence_and_inlines_a_short_list_of_names():
    """A sentence too long for its line is written folded at 88 columns and a list of
    names that fits one line is written on it, and both read back as they were."""
    sentence = " ".join(["Keiko draws a value the way its data reads best."] * 4)
    document = {
        "docs": {
            "description": sentence,
            "fields": [],
            "colons": "Beside its label.",
            "reviews": [
                {
                    "name": "A",
                    "commands": ["welcome", "roles"],
                    "why": "w",
                    "description": "d",
                }
            ],
            "panel": "As the review.",
        }
    }

    text = writer.written(document, read_schema(Styles), {})

    assert "  description: >-\n" in text
    assert "    commands: [welcome, roles]\n" in text
    assert max(len(line) for line in text.splitlines()) <= 88
    assert yaml.safe_load(text) == document
    assert text.startswith(f"# {COMMENTS['docs']}\ndocs:\n")


@pytest.mark.parametrize(
    "request_, field",
    [
        (
            {"file": "tokens", "path": ["colours", "brand", "hex"], "value": "4f97f9"},
            "keiko.colors.brand.$value",
        ),
        (
            {
                "file": "component:dialog_delete",
                "path": ["rows", "below", 1, "style"],
                "value": "blue",
            },
            "keiko.actions.0.items.1.style",
        ),
        ({"file": "tokens", "path": ["signs", "error"], "value": "x"}, "signs.error"),
    ],
    ids=["colour-not-hex", "unknown-style", "not-editable"],
)
def test_an_edit_the_catalog_refuses_names_its_field_and_writes_nothing(
    tmp_path, request_, field
):
    editor = _catalog_copy(tmp_path)
    before = {path: path.read_bytes() for path in (tmp_path / "design").rglob("*.yml")}

    status, answer = editor.apply({"op": "set", **request_})

    assert status == 400
    assert answer["field"] == field
    assert field in answer["error"]
    assert {path: path.read_bytes() for path in before} == before
    assert not any((tmp_path / "docs").iterdir())


def test_an_accepted_edit_writes_the_canonical_layout_and_rebuilds_the_page(tmp_path):
    editor = _catalog_copy(tmp_path)
    path = tmp_path / "design" / "components" / "dialog_delete.yml"
    names = [button["name"] for button in _rows(path)["below"]]

    status, answer = editor.apply(
        {
            "file": "component:dialog_delete",
            "op": "move",
            "path": ["rows", "below"],
            "from": 1,
            "to": 0,
        }
    )

    assert status == 200
    rows = _rows(path)["below"]
    assert [button["name"] for button in rows] == [names[1], names[0], *names[2:]]
    schema = read_schema(source.model_of(path))
    assert read_file(schema, path.read_text(encoding="utf-8"), "f.yml").problems == []
    assert f"+    - name: {names[0]}" in answer["diff"]
    assert "reviewed commit and a published version" in answer["notice"]
    assert (tmp_path / "docs" / PAGE).exists()


def test_the_tool_serves_the_page_in_edit_mode_and_nothing_outside_it(tmp_path):
    editor = _catalog_copy(tmp_path)

    page = edit.reply(editor, "GET", f"/docs/{PAGE}")
    refused = edit.reply(editor, "POST", "/api/edit", b'{"file": "tokens"}')

    data = edit.reply(editor, "GET", f"/docs/{KIT}")
    code = edit.reply(editor, "GET", "/scripts/keiko/templates/designdoc/app.js")

    assert page.status == 200 and b'data-mode="edit"' in page.data
    assert edit.NOTICE.encode("utf-8") in page.data
    assert data.status == 200 and data.kind == "text/javascript"
    assert data.data.decode("utf-8") == editor.current().files[KIT]
    assert code.status == 200 and code.kind == "text/javascript"
    assert edit.reply(editor, "GET", "/.env").status == 404
    assert edit.reply(editor, "GET", "/docs/../.env").status == 404
    assert edit.reply(editor, "GET", "/app/core/global.yml").status == 404
    assert refused.status == 400


def _rules_with_code_and_emoji():
    page = build().data
    rules = [
        ("tokens", ["rules", index, "says"], rule["says"])
        for index, rule in enumerate(page["foundations"]["rules"])
    ]
    rules += [
        (f"component:{item['id']}", ["rules", index, "says"], rule["says"])
        for item in page["components"]
        for index, rule in enumerate(item["rules"])
    ]
    return [rule for rule in rules if "`" in rule[2] and emoji_in(rule[2])]


def test_a_rule_with_code_and_emoji_goes_through_the_editor_unchanged(tmp_path):
    """The editor starts from the catalog's own text the page carries: saving it
    back, backticks and emoji and all, leaves the file byte for byte."""
    editor = _catalog_copy(tmp_path)
    found = _rules_with_code_and_emoji()
    assert found

    for key, path, says in found[:3]:
        target = editor.file(key)
        before = target.read_bytes()
        assert _in_page_words(target)[path[0]][path[1]][path[2]] == says
        body = json.dumps({"file": key, "op": "set", "path": path, "value": says})

        answer = edit.reply(editor, "POST", "/api/edit", body.encode("utf-8"))

        assert answer.status == 200, answer.data
        assert target.read_bytes() == before
        assert json.loads(answer.data)["diff"] == ""


def test_the_page_carries_the_catalogs_own_words_for_every_editor():
    page = build().data
    for item in page["components"]:
        written = _in_page_words(source.CATALOG / "components" / f"{item['id']}.yml")
        for key in ("summary", "use_for", "in_code"):
            assert item[key] == written[key]
        assert item["do"] == list(written.get("do") or ())
        assert item["dont"] == list(written.get("dont") or ())
        assert [rule["says"] for rule in item["rules"]] == [
            rule["says"] for rule in written.get("rules") or ()
        ]
        assert {variant["name"]: variant["says"] for variant in item["variants"]} == {
            name: variant["says"] for name, variant in written["variants"].items()
        }


@pytest.mark.parametrize(
    "request_",
    [
        {"file": "tokens", "path": ["text", "subtitle"], "value": "h3"},
        {"file": "component:panel", "path": ["accent"], "value": "danger"},
        {"file": "component:panel", "path": ["picture"], "value": None},
        {"file": "component:panel", "path": ["summary"], "value": "A panel."},
        {
            "file": "component:list",
            "path": ["variants", "blocks", "says"],
            "value": "One block per item.",
        },
    ],
    ids=["text-role", "accent", "picture", "summary", "variant-says"],
)
def test_the_editor_writes_what_the_bot_reads_and_the_prose(tmp_path, request_):
    editor = _catalog_copy(tmp_path)

    status, answer = editor.apply({"op": "set", **request_})

    assert status == 200, answer
    assert answer["diff"]


@pytest.mark.parametrize(
    "request_",
    [
        {"file": "component:panel", "path": ["name"], "value": "Painel"},
        {"file": "component:panel", "path": ["drawn_by", 0], "value": "x.py:y"},
        {"file": "tokens", "path": ["pictures", "default", "url"], "value": "x"},
        {"file": "component:list", "path": ["variants", "blocks", "keys"], "value": []},
    ],
    ids=["name", "drawn-by", "picture-url", "variant-keys"],
)
def test_the_editor_refuses_what_neither_the_bot_reads_nor_the_prose_is(
    tmp_path, request_
):
    editor = _catalog_copy(tmp_path)

    status, answer = editor.apply({"op": "set", **request_})

    assert status == 400
    assert "does not edit" in answer["error"]


def test_a_story_that_only_gains_its_components_name_is_named_not_moved():
    drawn = {
        "form": "f",
        "path": "p",
        "locale": "pt-br",
        "state": 1,
        "screen": "s",
        "event": {"kind": "send"},
        "components": [{"type": 10, "content": "oi"}],
        "embeds": [],
        "files": {},
        "copy": [],
        "names": {},
        "component": None,
        "kinds": [],
        "frame": None,
    }
    named = {**drawn, "component": "activation"}
    moved = {**named, "components": [{"type": 10, "content": "olá"}]}
    panel = {**drawn, "screen": "p", "component": "panel"}

    def how(before, after):
        found = changes({"a": before, "b": panel}, {"a": after, "b": panel})
        return [change.how for change in found]

    assert how(drawn, named) == ["named"]
    assert how(drawn, moved) == ["changed"]
    assert how(named, {**named, "component": "notice"}) == ["changed"]


def test_a_story_drawn_differently_is_shown_before_and_after():
    stories = source.stories()
    story = stories.golden()[0]
    moved = {**story, "components": [{"type": 10, "content": "moved"}]}
    after = source.Stories(
        tuple(moved if item is story else item for item in stories.items)
    )

    found = edit.changed(stories, after, source.catalog().tokens).items

    assert [item["story"] for item in found] == [
        f"{story['form']}/{story['path']}.{story['locale']}#{story['state']}"
    ]
    assert found[0]["after"]["payload"]["components"][0]["content"] == "moved"
    assert found[0]["before"]["payload"]["components"] == story["components"]


def test_a_story_about_one_part_of_a_screen_outlines_that_part():
    page = build().data
    messages = next(item for item in page["components"] if item["id"] == "messages")
    outlined = [
        (story["story"], state, locale, place)
        for story in messages["stories"]
        for state in story["states"]
        for locale, place in state["focus"].items()
    ]

    assert outlined
    for story_id, state, locale, (box, start, end) in outlined:
        modes = {ml(f"texts.badges.{mode}", locale) for mode in ("default", "custom")}
        drawn = page["stories"][story_id]["states"][state["state"]]["locales"][locale]
        children = page["payloads"][drawn]["payload"]["components"][box]["components"]
        part = json.dumps(children[start : end + 1], ensure_ascii=False)
        assert all(child.get("type") != 14 for child in children[start : end + 1])
        assert any(mode in part for mode in modes), (story_id, locale)


def test_every_flow_step_is_drawn_by_a_screen_or_a_story_of_its_component():
    page = build().data
    shown = {
        (item["story"], state, component["id"])
        for component in page["components"]
        for item in component["screens"]
        for state in item["states"]
    }

    steps = [step for flow in page["flows"] for step in flow["steps"]]
    assert all(step["story"] is not None or step["why"] for step in steps)
    for step in steps:
        story = page["stories"].get(step["story"]) or {}
        if "variant" in story:
            assert story["component"] == step["component"]
            assert step["state"] < len(story["states"])
        elif step["story"] is not None:
            assert (step["story"], step["state"], step["component"]) in shown


def _outlined(payload, place):
    if len(place) == 1:
        return json.dumps(payload["components"][place[0]], ensure_ascii=False)

    box, start, end = place
    children = payload["components"][box]["components"][start : end + 1]
    return json.dumps(children, ensure_ascii=False)


def test_every_variant_story_outlines_its_part_or_says_why_it_shows_more():
    """A story about one part of a screen another component draws outlines a part
    that shows the words its story names in each locale; a story about the whole
    screen says so only when the screen, its frame or its own message is the
    component's; any other state says why the walk shows it; a story opens on a
    state that shows its component."""
    page = build().data
    said = {
        (record["story"], record["locale"]): record["variant"]
        for record in source.stories().variants()
    }

    for component in page["components"]:
        for item in component["stories"]:
            story = page["stories"][item["story"]]
            abouts = [shown["about"] for shown in item["states"]]
            assert abouts[item["lead"]] != "away" or set(abouts) == {"away"}
            for shown in item["states"]:
                state = story["states"][shown["state"]]
                named = (state["screen"], component["id"], shown["about"])
                if shown["about"] == "part":
                    for locale, drawn in state["locales"].items():
                        needles = said[(state["screen"], locale)]["part"]
                        place = shown["focus"].get(locale)
                        assert needles and place, (*named, locale)
                        text = _outlined(page["payloads"][drawn]["payload"], place)
                        assert all(needle in text for needle in needles), (
                            *named,
                            locale,
                        )
                elif shown["about"] == "screen":
                    assert state["component"] == component["id"], named
                elif shown["about"] == "frame":
                    assert state["frame"] == component["id"], named
                elif shown["about"] in ("message", "modal"):
                    assert not state["component"], named
                else:
                    assert shown["about"] == "away" and shown["why"].strip(), named


def test_a_dialog_opens_on_its_question_not_on_the_panel_it_comes_from():
    page = build().data
    dialog = next(item for item in page["components"] if item["id"] == "dialog_delete")
    first = dialog["stories"][0]
    story = page["stories"][first["story"]]

    assert story["states"][first["lead"]]["component"] == "dialog_delete"
    assert first["states"][0]["about"] == "away"


def test_every_variant_is_listed_under_its_component_as_its_story_or_why_none_shows():
    page = build().data
    stories = page["stories"]

    for component in page["components"]:
        listed = [item["story"] for item in component["stories"]]
        variants = component["variants"]
        assert listed == [item["story"] for item in variants if item["story"]]
        for variant in variants:
            assert bool(variant["story"]) != bool(variant["unshown"]), (
                component["id"],
                variant["name"],
            )
        for name in listed:
            story = stories[name]
            assert (story["component"], story["variant"]) == (
                component["id"],
                name.split(".", 1)[1],
            )
            assert all(
                set(state["locales"]) == set(page["locales"])
                for state in story["states"]
            ), name


def test_the_text_for_agents_is_an_index_and_a_text_per_component_file():
    built = build()
    index = built.texts[TEXT]
    files = (source.CATALOG / "components").glob("*.yml")

    assert set(built.texts) == {TEXT, *(component_text(path.stem) for path in files)}
    for component in built.data["components"]:
        said = built.texts[component_text(component["id"])]
        assert f"`docs/{component_text(component['id'])}`" in index
        assert said.startswith(f"# {component['name']} (`{component['id']}`)\n")
        for rule in component["rules"]:
            assert rule["says"] in said
        for pick in component["picked_by"]:
            assert pick["says"] in said
        for row in component["rows"]:
            assert f"- `{row['name']}`: " in said
        for item in (*component["do"], *component["dont"]):
            assert f"- {item}" in said
        for item in component["drawn_by"]:
            assert f"- `{item}`" in said


def test_a_components_options_point_at_its_model_in_the_yaml_reference_text():
    texts = build().texts
    pointed = [found for said in texts.values() for found in OPTIONS.finditer(said)]

    assert pointed
    assert not any("Options of" in said for said in texts.values())
    for found in pointed:
        reference = (DOCS / found["file"]).read_text(encoding="utf-8")
        assert f"\n## {found['model']}\n" in reference, found.group(0)


def test_the_place_of_a_features_buttons_is_drawn_as_that_place_not_as_a_gap():
    built = build()
    places = [
        button
        for component in built.data["components"]
        for row in component["rows"]
        for button in row["buttons"]
        if button["feature"]
    ]

    assert places
    for button in places:
        assert (button["name"], button["label"], button["style"]) == ("", None, "")
    said = "".join(built.texts.values())
    assert said.count("the place of the feature's own buttons") == len(places)
    assert "`` (" not in said
    assert not any("which has no look" in gap for gap in built.data["gaps"])


def test_an_emoji_without_its_twemoji_stops_the_build_naming_it(tmp_path):
    with pytest.raises(MissingEmoji, match="🦖 \\(1f996.svg\\)"):
        twemoji({"🦖"}, tmp_path)


def test_the_kit_never_fetches_nor_stores():
    script = KIT_CODE.read_text(encoding="utf-8")

    for word in ("fetch(", "XMLHttpRequest", "localStorage", "KeikoPlay"):
        assert word not in script, f"the kit reads {word}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node draws the kit")
def test_the_kit_draws_a_screen_from_its_payload():
    payload = {
        "components": [
            {
                "type": 17,
                "accent_color": 5216249,
                "components": [
                    {"type": 10, "content": "## 🎂 Título"},
                    {"type": 14, "divider": True, "spacing": 1},
                    {
                        "type": 1,
                        "components": [
                            {"type": 2, "style": 4, "label": "Remover"},
                        ],
                    },
                ],
            }
        ]
    }
    program = (
        "const window = { KIT_DATA: {} };\n"
        f"{KIT_CODE.read_text(encoding='utf-8')}\n"
        f"process.stdout.write(window.Kit.html({json.dumps(payload)}, "
        "{ locale: 'pt-br' }));\n"
    )

    html = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, check=True
    ).stdout

    assert (
        '<h2 data-kit-kind="text" data-kit-path="components.0.components.0.content"'
        in html
    )
    assert "Título" in html
    assert 'class="btn s4" data-kit-kind="button"' in html and "Remover" in html
    assert 'data-kit-path="components.0.components.2.components.0"' in html
    assert "--ctr-accent:#4f97f9" in html


def test_every_catalog_file_of_the_page_is_one_the_tool_can_edit():
    given = inputs()
    editor = edit.Editor(runner=edit.Fixed(source.stories()))

    for key, path in given.sources.items():
        if key != "flows":
            assert editor.file(key) == path
