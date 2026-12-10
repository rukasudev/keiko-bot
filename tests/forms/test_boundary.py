"""The lines the form platform never crosses.

`app/forms/` imports `discord` only under `discord/`, the form engine
imports nothing else from `app` except `app.forms`, `app.constants`, the
pure calendar of `app.core.calendar`, the pure command registry of
`app.core.commands`, the `when` grammar of `app.core.conditions`, the design
catalog of `app.core.design`, the text roles of `app.core.markdown`, the leading
emoji of `app.core.emoji`, the facts and the context of `app.core.facts`, the one
text syntax of `app.core.tokens` and the copy loader of `app.core.i18n` (a shared
block's overrides), no module names a command key, no module blocks the event
loop, no comment tells a story, no markdown is written outside the text roles, and
the files that keep code-style rule 30 leave a blank line after a block that returns.
"""

import ast
import os
import re
import unicodedata

import pytest

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETTINGS = os.path.join(ROOT, "app", "forms")
ADAPTER = os.path.join("app", "forms", "discord")
PLATFORM = (os.path.join("app", "forms", "form"),)

IMPORTS_DISCORD = re.compile(r"^\s*(?:from|import)\s+discord\b", re.MULTILINE)
IMPORTS_APP = re.compile(r"^\s*(?:from|import)\s+(app(?:\.[\w.]+)?)\b", re.MULTILINE)
BLOCKING = re.compile(
    r"^\s*(?:from|import)\s+(?:requests|pymongo)\b|\btime\.sleep\(", re.MULTILINE
)
COMMAND_KEY = re.compile(r"\bcommand_key\b")
REFLECTION = re.compile(r"\b(?:hasattr|getattr)\(")
COMMENT_BLOCK = re.compile(r"^[ \t]*#(?!!).*\n(?:[ \t]*#.*\n)+", re.MULTILINE)
DEFINITION = re.compile(r"^(?:def|class) ([A-Za-z_][\w]*)", re.MULTILINE)
SECTION_MARKER = re.compile(r"^[ \t]*#\s*(?:-{3,}|={3,})", re.MULTILINE)
MARKDOWN = re.compile(r"(?:^|\n)(?:> |#{2,3} |-# )")
MANAGER = "app.forms.form.manager"
PLATFORM_READS = (
    "app.forms",
    "app.constants",
    "app.core.calendar",
    "app.core.commands",
    "app.core.conditions",
    "app.core.design",
    "app.core.emoji",
    "app.core.facts",
    "app.core.i18n",
    "app.core.markdown",
    "app.core.tokens",
)
FORM_YAML = os.path.join(SETTINGS, "form", "form_yaml.py")
CALENDAR = os.path.join(ROOT, "app", "core", "calendar.py")
TOKENS = os.path.join(ROOT, "app", "core", "tokens.py")
EMOJI = os.path.join(ROOT, "app", "core", "emoji.py")
REGISTRY = os.path.join(ROOT, "app", "core", "commands.py")
WORDS = {"id"}


def python_files(directory):
    for folder, _subfolders, filenames in os.walk(directory):
        if "__pycache__" in folder:
            continue
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                yield os.path.join(folder, filename)


def _relative(path):
    return os.path.relpath(path, ROOT)


def _source(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _offenders(pattern, paths):
    return [_relative(path) for path in paths if pattern.search(_source(path))]


def _platform_files():
    return [
        path for path in python_files(SETTINGS) if _relative(path).startswith(PLATFORM)
    ]


def _outside_adapter():
    return [path for path in python_files(SETTINGS) if ADAPTER not in _relative(path)]


def test_only_the_discord_adapter_imports_discord():
    assert _offenders(IMPORTS_DISCORD, _outside_adapter()) == []


def test_the_platform_imports_nothing_internal_but_itself_and_constants():
    offenders = []
    for path in _platform_files():
        for module in IMPORTS_APP.findall(_source(path)):
            if not module.startswith(PLATFORM_READS):
                offenders.append((_relative(path), module))
    assert offenders == []


@pytest.mark.parametrize(
    "path", [CALENDAR, TOKENS, EMOJI], ids=["calendar", "tokens", "emoji"]
)
def test_the_pure_modules_the_platform_reads_import_only_the_standard_library(path):
    source = _source(path)
    assert IMPORTS_APP.findall(source) == []
    assert not IMPORTS_DISCORD.search(source)


def test_the_registry_the_platform_reads_imports_only_the_platform_for_its_types():
    source = _source(REGISTRY)
    assert all(module.startswith("app.forms") for module in IMPORTS_APP.findall(source))
    assert "if TYPE_CHECKING:" in source
    assert not IMPORTS_DISCORD.search(source)


def test_the_platform_never_names_a_command_key():
    assert _offenders(COMMAND_KEY, _platform_files()) == []


def test_the_platform_never_names_the_screen_that_opened_it():
    """A caller's ending or action travels with the open as a value of its own."""
    launchers = re.compile(r"\b(?:setup_dashboard|greeting_button|help_button)\b")
    assert _offenders(launchers, list(python_files(SETTINGS))) == []


def test_nothing_in_the_platform_blocks_the_event_loop():
    assert _offenders(BLOCKING, list(python_files(SETTINGS))) == []


def test_no_reflection_outside_the_adapter():
    assert _offenders(REFLECTION, _outside_adapter()) == []


def test_no_comment_block_longer_than_one_line():
    assert _offenders(COMMENT_BLOCK, list(python_files(SETTINGS))) == []


def _short_names(path):
    with open(path) as handle:
        tree = ast.parse(handle.read())

    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            name = node.id
        elif isinstance(node, ast.arg):
            name = node.arg
        else:
            continue
        if len(name) <= 2 and name not in WORDS and not name.startswith("_"):
            found.add(name)
    return sorted(found)


def test_a_name_says_what_it_holds():
    offenders = {
        _relative(path): _short_names(path)
        for path in python_files(SETTINGS)
        if _short_names(path)
    }
    assert offenders == {}


def test_no_section_markers():
    assert _offenders(SECTION_MARKER, list(python_files(SETTINGS))) == []


KEEPS_A_BLANK_AFTER_RETURN = (
    "app/core/design.py",
    "app/core/markdown.py",
    "app/core/presence.py",
    "app/forms/form/looks.py",
    "app/ui/buttons.py",
    "scripts/keiko/designdoc",
    "scripts/keiko/yamldoc/index.py",
    "tests/behavioral/contracts/test_every_screen_is_made_of_catalog_components.py",
    "tests/behavioral/harness/stories.py",
    "tests/behavioral/stories",
    "tests/core/test_design.py",
    "tests/core/test_markdown.py",
    "tests/forms/test_boundary.py",
    "tests/scripts/test_design_edit.py",
    "tests/scripts/test_design_page.py",
    "tests/scripts/test_design_translations.py",
)
"""The files and folders that keep code-style rule 30, a blank line after a block
that returns, a list that only grows: every module the design system added, and
the files it touched that hold no block written tight."""
BLOCK_HOLDERS = (ast.ExceptHandler, ast.match_case)
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _blocks(node):
    """The blocks of statements a node holds, an `except`'s and a `case`'s
    included."""
    for _name, value in ast.iter_fields(node):
        if not isinstance(value, list) or not value:
            continue

        if isinstance(value[0], ast.stmt):
            yield value
        for item in value:
            if isinstance(item, BLOCK_HOLDERS):
                yield item.body


def _returns(statement):
    """Whether a block of a compound statement ends in a `return`, the block of an
    `elif` included; a definition's return ends its function and is not one."""
    if isinstance(statement, DEFINITIONS):
        return False

    for block in _blocks(statement):
        last = block[-1]
        if isinstance(last, ast.Return):
            return True

        elif_returns = isinstance(statement, ast.If) and block is statement.orelse
        if elif_returns and isinstance(last, ast.If) and _returns(last):
            return True

    return False


def _tight_returns(path):
    """The lines where a block that returns is followed, at the level it returns to,
    by more code with no blank line between them; a `return` that follows is left
    out, as the tree writes a guard before its last return."""
    source = _source(path)
    lines = source.splitlines()
    found = []
    for node in ast.walk(ast.parse(source)):
        for block in _blocks(node):
            for statement, following in zip(block, block[1:]):
                if not _returns(statement) or isinstance(following, ast.Return):
                    continue

                decorators = getattr(following, "decorator_list", [])
                start = min([following.lineno, *(item.lineno for item in decorators)])
                between = lines[statement.end_lineno : start - 1]
                if all(line.strip() for line in between):
                    found.append(statement.end_lineno)
    return sorted(found)


def _kept_rule_30_files():
    for listed in KEEPS_A_BLANK_AFTER_RETURN:
        path = os.path.join(ROOT, listed)
        if os.path.isdir(path):
            yield from python_files(path)
        else:
            yield path


def test_a_block_that_returns_is_followed_by_a_blank_line():
    """Code-style rule 30: the early exit reads as a step of its own."""
    missing = [
        listed
        for listed in KEEPS_A_BLANK_AFTER_RETURN
        if not os.path.exists(os.path.join(ROOT, listed))
    ]
    offenders = {
        _relative(path): _tight_returns(path)
        for path in _kept_rule_30_files()
        if _tight_returns(path)
    }

    assert missing == [], "KEEPS_A_BLANK_AFTER_RETURN names what does not exist"
    assert offenders == {}, "add a blank line after the block that returns"


def test_the_blank_line_check_reads_blocks_not_lines(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text(
        "def pick(value, values):\n"
        "    if not value:\n"
        "        return None\n"
        "    if value > 1:\n"
        "        pass\n"
        "    elif value:\n"
        "        return 1\n"
        "    # the rest\n"
        "    for item in values:\n"
        "        if item:\n"
        "            return item\n"
        "    try:\n"
        "        return values[0]\n"
        "    except IndexError:\n"
        "        pass\n"
        "    def inner():\n"
        "        return value\n"
        "    if inner():\n"
        "        return 2\n"
        "    return 3\n"
    )
    assert _tight_returns(str(sample)) == [3, 7, 15]


def _markdown_lines(path):
    """The lines of the strings a file writes, the pieces of an f-string included,
    that open a quote, a heading or a subtext line; comments and docstrings are
    never read."""
    tree = ast.parse(_source(path))
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, documented)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return sorted(
        {
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and MARKDOWN.search(node.value)
        }
    )


def test_no_markdown_is_written_outside_the_text_roles():
    """A title, a block heading, a value and a secondary line are written by
    `app.core.markdown` in the markdown tokens.yml gives their role, so a role
    changed there changes every screen and every reader of it alike."""
    paths = [
        *python_files(SETTINGS),
        *python_files(os.path.join(ROOT, "app", "ui")),
    ]
    offenders = {
        _relative(path): _markdown_lines(path)
        for path in paths
        if _markdown_lines(path)
    }
    assert offenders == {}


def test_the_markdown_check_reads_strings_not_comments_or_docstrings(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text(
        '"""The `## ` title and a\n> quoted docstring line."""\n'
        "# > a comment\n"
        'KEY = "texts.setup_frame.title"\n'
        "def draw(title, badge):\n"
        '    """A docstring that names `-# ` and `### `."""\n'
        '    heading = "### " + title\n'
        '    return f"{heading}\\n-# {badge}", "a > b"\n'
    )
    assert _markdown_lines(str(sample)) == [7, 8]


def _module_of(path):
    return ".".join(os.path.splitext(_relative(path))[0].split(os.sep))


def _imported_modules(path):
    """Every module a file imports, `from package import name` as `package.name`."""
    package = _module_of(path).rsplit(".", 1)[0].split(".")
    found = set()
    for node in ast.walk(ast.parse(_source(path))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, node.module] if node.module else base)
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


def test_the_form_never_imports_the_manager():
    """The manager decides on its own and opens the form as a child session;
    the form, its actions and its responses know nothing about it."""
    form_files = [
        path
        for path in python_files(os.path.join(SETTINGS, "form"))
        if _module_of(path) != MANAGER
    ]
    offenders = [
        _relative(path)
        for path in form_files
        if any(
            module == MANAGER or module.startswith(f"{MANAGER}.")
            for module in _imported_modules(path)
        )
    ]
    assert offenders == []


def _section_classes():
    """Every card section model of the schema, the union and its base included."""
    tree = ast.parse(_source(FORM_YAML))
    found = {"Section", "SectionBase"}
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    while True:
        more = {
            node.name
            for node in classes
            if any(
                isinstance(base, ast.Name) and base.id in found for base in node.bases
            )
        }
        if more <= found:
            return found

        found |= more


def _names(node):
    """The class names an expression mentions: a name, a tuple, a sum of them."""
    if isinstance(node, ast.Name):
        return {node.id}

    if isinstance(node, ast.Attribute):
        return {node.attr}

    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return set().union(*(_names(element) for element in node.elts))

    if isinstance(node, ast.BinOp):
        return _names(node.left) | _names(node.right)
    return set()


def _is_call_of(node, name):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    )


def _section_dispatches(path, sections):
    """The lines that pick behaviour by a section's class: isinstance, type(), match."""
    tree = ast.parse(_source(path))
    named = set(sections)
    for node in tree.body:
        if isinstance(node, ast.Assign) and _names(node.value) & sections:
            named |= {
                target.id for target in node.targets if isinstance(target, ast.Name)
            }

    found = []
    for node in ast.walk(tree):
        if _is_call_of(node, "isinstance") and len(node.args) == 2:
            if _names(node.args[1]) & named:
                found.append(node.lineno)
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            typed = any(_is_call_of(side, "type") for side in sides)
            if typed and set().union(*(_names(side) for side in sides)) & named:
                found.append(node.lineno)
        elif isinstance(node, ast.MatchClass) and _names(node.cls) & named:
            found.append(node.lineno)
    return found


def test_no_card_section_is_dispatched_by_its_class():
    """A section type contributes through its `SectionKind` and the accessors
    of its model; 45 `isinstance` checks on section classes used to pick it."""
    sections = _section_classes()
    offenders = {
        _relative(path): _section_dispatches(path, sections)
        for path in python_files(SETTINGS)
        if _section_dispatches(path, sections)
    }
    assert offenders == {}


def test_the_checks_see_what_a_regular_expression_would_miss(tmp_path):
    """Parenthesized imports, a manager among other names, `type(x) is`, aliases."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from app.forms.form import (\n    conditions,\n    manager,\n)\n"
        "WITH_MODE = (TitleContentSection, FileUploadSection)\n"
        "def pick(section):\n"
        "    if type(section) is ValueSelectSection:\n"
        "        return 1\n"
        "    return isinstance(section, WITH_MODE + (ModalInputSection,))\n"
    )
    assert MANAGER in _imported_modules(str(sample))
    assert _section_dispatches(str(sample), _section_classes()) == [7, 9]


def _response_helper_files():
    return python_files(os.path.join(ROOT, "app", "forms", "form", "responses"))


def _service_files():
    paths = []
    for part in ("core", "commands", "ui", "integrations"):
        paths += [
            path
            for path in python_files(os.path.join(ROOT, "app", part))
            if not path.endswith("_test.py")
        ]
    return paths


def _public_names(paths):
    found = set()
    for path in paths:
        tree = ast.parse(_source(path))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(node.name)
            elif isinstance(node, ast.Assign):
                found.update(
                    target.id for target in node.targets if isinstance(target, ast.Name)
                )
    return {name for name in found if not name.startswith("_")}


def test_the_services_never_redefine_a_name_the_responses_package_owns():
    """Broke as: the services layer kept its own parse_link and its own
    calendar beside the platform's, and the two had already drifted while both
    were live.

    This compares names, not bodies: a copy under a different name still
    passes. It is the cheap half of "one owner per helper"; the expensive
    half is reading the diff.
    """
    duplicated = _public_names(_response_helper_files()) & _public_names(
        _service_files()
    )
    assert sorted(duplicated) == []


UI = os.path.join(ROOT, "app", "ui")
COMMANDS = os.path.join(ROOT, "app", "commands")
BUTTON_STYLE_NAMES = {"primary", "secondary", "success", "danger"}
COLOUR_HEX = re.compile(r"\b0x[0-9A-Fa-f]{6}\b|[\"']#?[0-9A-Fa-f]{6}[\"']")
NAMED_COLOUR = re.compile(r"\bColou?r\.(?!from_)[a-z_]+\(")
SHORTCODE = re.compile(r"^:[\w-]+:$")
KEPT_LOOKS = {
    "app/ui/pagination.py": (
        "PaginationView.first_page_button",
        "PaginationView.last_page_button",
        "PaginationView.next_button",
        "PaginationView.prev_button",
    ),
}
"""The buttons whose look stays in code, by file, a list that only shrinks: the page
arrows are labelled by symbols no button of app/languages/buttons.yml holds, so no
token can carry their look (records.yml says so in `in_code`)."""
KEPT_OPERATOR_LOOKS = {
    "app/commands/admin/log_inspection.py": (
        "LogInspectionView.__init__",
        "LogInspectionView._get_offline_guild_info_embed",
        "LogInspectionView.get_guild_info_embed",
        "LogInspectionView.get_user_info_embed",
        "UserInspectionView._get_embed",
    ),
    "app/commands/admin/subscriptions.py": (
        "generate_guilds_by_twitch_subscription_view",
        "generate_reminders_by_streamer_view",
    ),
    "app/commands/report/service.py": ("_status_refused", "set_status", "team_ticket"),
}
"""The screens only Keiko's team sees, on its admin server and in English, whose
colours and button looks stay discord.py's own in code, by file and definition, a
list that only shrinks: they read no copy file and no component of app/design draws
them."""


def _drawing_files():
    return [*python_files(SETTINGS), *python_files(UI), *python_files(COMMANDS)]


def _kept(path):
    relative = _relative(path)
    return (*KEPT_LOOKS.get(relative, ()), *KEPT_OPERATOR_LOOKS.get(relative, ()))


def _terminal(node):
    if isinstance(node, ast.Subscript):
        return _terminal(node.value)

    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_super_init(node):
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "__init__"
        and isinstance(node.func.value, ast.Call)
        and _terminal(node.func.value.func) == "super"
    )


def _is_emoji(text):
    return bool(SHORTCODE.match(text)) or any(
        unicodedata.category(character) == "So" for character in text
    )


def _look_literals(call):
    """The style and emoji literals a button call writes: a style's name, a
    discord.py style other than `link` (a link's look is Discord's), an emoji."""
    found = []
    for value in [*call.args, *(keyword.value for keyword in call.keywords)]:
        for node in ast.walk(value):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in BUTTON_STYLE_NAMES or _is_emoji(node.value):
                    found.append(node.value)
            elif isinstance(node, ast.Attribute):
                owner = _terminal(node.value)
                if owner == "ButtonStyle" and node.attr != "link":
                    found.append(f"ButtonStyle.{node.attr}")
                elif owner == "Emojis":
                    found.append(f"Emojis.{node.attr}")
    return found


def _button_calls(path):
    """Every button a file builds, by the definition it is built in: a call of a
    `...Button`, the `discord.ui.button` decorator, and a Button subclass's own
    `super().__init__`."""

    def visit(node, scope, in_button):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                bases = {_terminal(base) for base in child.bases}
                subclass = any(base.endswith("Button") for base in bases)
                yield from visit(child, [*scope, child.name], subclass)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                named = [*scope, child.name]
                for decorator in child.decorator_list:
                    if isinstance(decorator, ast.Call):
                        if _terminal(decorator.func) == "button":
                            yield ".".join(named), decorator
                yield from visit(child, named, in_button)
            else:
                if isinstance(child, ast.Call):
                    if _terminal(child.func).endswith("Button") or (
                        in_button and _is_super_init(child)
                    ):
                        yield ".".join(scope), child
                yield from visit(child, scope, in_button)

    yield from visit(ast.parse(_source(path)), [], False)


def test_a_button_reads_its_look_from_the_design_catalog():
    """A button's colour and emoji live in app/design (a row of its component or
    its button's token) or, for a command's own button, beside its label in
    `ui.buttons.<name>` of its copy.yml, read through looks.button_row,
    app.core.design or app.ui.buttons.button_look, and turned into discord.py's
    style by app.ui.buttons.button_style alone."""
    offenders = {}
    for path in _drawing_files():
        kept = _kept(path)
        for scope, call in _button_calls(path):
            literals = _look_literals(call)
            if literals and scope not in kept:
                offenders.setdefault(_relative(path), []).append(
                    (scope, call.lineno, literals)
                )
    assert offenders == {}


def _written_looks(path):
    """The definitions of a file that write a button's look or a colour."""
    buttons = {scope for scope, call in _button_calls(path) if _look_literals(call)}
    return buttons | {scope for scope, _line in _colour_literals(path)}


def test_the_looks_kept_in_code_still_write_their_look():
    """`KEPT_LOOKS` and `KEPT_OPERATOR_LOOKS` only shrink: an entry whose button or
    colour reads the design catalog now goes."""
    stale = {}
    for kept in (KEPT_LOOKS, KEPT_OPERATOR_LOOKS):
        for name, scopes in kept.items():
            missing = sorted(set(scopes) - _written_looks(os.path.join(ROOT, name)))
            if missing:
                stale[name] = missing
    assert stale == {}


COLOUR = re.compile(f"{COLOUR_HEX.pattern}|{NAMED_COLOUR.pattern}")


def _definitions(tree):
    """Every function and class of a module, by its lines and its dotted name."""

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                named = [*scope, child.name]
                yield child.lineno, child.end_lineno, ".".join(named)
                yield from visit(child, named)

    return list(visit(tree, []))


def _colour_literals(path):
    """Every colour a file writes, a hex or a named discord.py colour, by the
    innermost definition it is written in and its line."""
    source = _source(path)
    definitions = _definitions(ast.parse(source))
    for match in COLOUR.finditer(source):
        line = source.count("\n", 0, match.start()) + 1
        around = [found for found in definitions if found[0] <= line <= found[1]]
        inner = min(around, key=lambda found: found[1] - found[0], default=None)
        yield (inner[2] if inner else ""), line


def test_no_picture_of_keiko_is_written_outside_the_design_catalog():
    """A picture of Keiko is a token of app/design/tokens.yml, read through picture(),
    its address written nowhere in the code of app/."""
    from app.core.design import tokens

    addresses = [shown.value for _name, shown in tokens().keiko.images]
    offenders = [
        _relative(path)
        for path in python_files(os.path.join(ROOT, "app"))
        if any(address in _source(path) for address in addresses)
    ]
    assert offenders == []


def test_no_colour_is_written_outside_the_design_catalog():
    """A colour is a token of app/design/tokens.yml, read through colour(), in the
    platform, app/ui and every command alike."""
    offenders = {}
    for path in _drawing_files():
        kept = KEPT_OPERATOR_LOOKS.get(_relative(path), ())
        for scope, line in _colour_literals(path):
            if scope not in kept:
                offenders.setdefault(_relative(path), []).append((scope, line))
    assert offenders == {}
