"""The static contracts of the command tree, read from the syntax tree of `app/`.

Imports. A command folder imports the shared layers and never another command. The
shared layers never import a command; the registry alone reads the list, inside a
function. The form engine imports `discord` only in its adapter, and the data layer
imports nothing of the app but itself and the constants. Every import counts, lazy ones
and `import_module("...")` included; co-located `*_test.py` files are tests, not layers.
A place that may still cross a line is listed in EXCEPTIONS with its reason, and a
listed place that no longer crosses it fails as stale.

Names (code-style rule 22). A module of the generic layers holds no command key, no
constant that holds one, no feature word in a name or a string literal, and no import
of a command's module; the places that still do are listed in NAMING_EXCEPTIONS until
the design-pattern pull request moves them, and a listed place that no longer matches
fails as stale. Comments and docstrings are prose and do not count. A command key is
every key the registry declares except the platform words help, setup, report and
support, which also name the form's help aside, its setup mode, a listener step and
the API's route to the support server (their modules are refused as imports). A
feature word is matched inside snake case, camel case and hyphenated text alike;
`greeting_sent` is the server's own record that Keiko greeted it, not the greeting.

Layout (code-style rules 1, 13, 19, 20, 30, 32 and 33). Every file of `app`, `scripts`
and `tests` keeps a blank line after a block that returns, has no section marker, no
comment block longer than one line and no one- or two-letter name; a test module
defines a helper or fixture above the first test that uses it, and a module of `app`
or `scripts` defines a private helper below its first caller. The rules read each
file's syntax tree through `scripts/keiko/style/rules.py`, the same code `make fix`
applies. A function above the complexity limit carries `# noqa: C901` and is listed in
KEPT_COMPLEX, a list that only shrinks. The applied migrations are outside every
layout rule: the runner hashes their bytes, so their sha256 is pinned here.
"""

import ast
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from app.constants import Commands
from app.core import analytics
from app.core.commands import commands
from scripts.keiko.style import rules
from scripts.keiko.style.rules import Misplaced

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMANDS = "app/commands"
SHARED_LAYERS = ("app/core", "app/forms", "app/ui", "app/integrations", "app/data")
FORMS = "app/forms"
FORMS_ADAPTER = "app/forms/discord"
DATA = "app/data"
NOT_MOVED = (
    "app/commands does not exist yet: the import contracts start with the move "
    "into the new tree"
)
moved = pytest.mark.skipif(
    not os.path.isdir(os.path.join(ROOT, COMMANDS)), reason=NOT_MOVED
)

COMMAND_READS: dict[str, str] = {
    "app": "the package root: the running bot and the clients create_app builds",
    "app.core": "the shared modules and the registry",
    "app.forms": "the form engine and its Discord adapter",
    "app.ui": "the generic Discord views and components",
    "app.integrations": "the clients of the outside world",
    "app.data": "the repositories",
    "app.constants": "the shared limits and tunables",
    "app.config": "the settings read from the environment",
    "app.logger": "the log calls",
    "app.bot": "the DiscordBot a cog receives",
    "app.decorators": "keiko_command and the permission checks of a slash command",
    "app.translator": "locale_str, the translated name of a slash command",
    "app.types": "the Cog and Group bases",
    "app.exceptions": "the errors a service raises and the error handler reads",
}
DATA_READS = ("app.data", "app.constants")
LAZY_READS: dict[tuple[str, str], str] = {
    ("app/core/commands.py", "app.commands"): (
        "the registry reads the ordered list when first asked, so a command can "
        "import core"
    ),
}
EXCEPTIONS: dict[tuple[str, str], str] = {}


@dataclass(frozen=True)
class Import:
    """One module a file imports, and whether it is imported inside a function."""

    path: str
    line: int
    module: str
    lazy: bool


def _python_files(root: str, layer: str) -> Iterator[str]:
    for folder, subfolders, filenames in os.walk(os.path.join(root, layer)):
        subfolders[:] = sorted(name for name in subfolders if name != "__pycache__")
        for filename in sorted(filenames):
            if filename.endswith(".py") and not filename.endswith("_test.py"):
                full = os.path.join(folder, filename)
                yield os.path.relpath(full, root).replace(os.sep, "/")


def _is_module(root: str, dotted: str) -> bool:
    base = os.path.join(root, *dotted.split("."))
    return os.path.isfile(f"{base}.py") or os.path.isfile(
        os.path.join(base, "__init__.py")
    )


def _dynamic_module(node: ast.Call) -> str:
    name = node.func.attr if isinstance(node.func, ast.Attribute) else ""
    if isinstance(node.func, ast.Name):
        name = node.func.id
    if name != "import_module" or not node.args:
        return ""

    argument = node.args[0]
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return argument.value

    if isinstance(argument, ast.JoinedStr) and argument.values:
        head = argument.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            return head.value.rstrip(".")
    return ""


def _modules(node: ast.AST, path: str, root: str) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    if isinstance(node, ast.Call):
        return [module for module in [_dynamic_module(node)] if module]

    if not isinstance(node, ast.ImportFrom):
        return []

    package = path[: -len(".py")].split("/")[:-1]
    base = package[: len(package) - node.level + 1] if node.level else []
    module = ".".join([*base, node.module] if node.module else base)
    submodules = [f"{module}.{alias.name}" for alias in node.names]
    return [module, *(name for name in submodules if _is_module(root, name))]


def imports(path: str, root: str = ROOT) -> list[Import]:
    """Every module `path` imports, with its line and whether it is lazy."""
    with open(os.path.join(root, path), encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    found: list[Import] = []

    def visit(node: ast.AST, lazy: bool) -> None:
        for child in ast.iter_child_nodes(node):
            for module in _modules(child, path, root):
                found.append(Import(path, child.lineno, module, lazy))
            inner = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            visit(child, lazy or inner)

    visit(tree, False)
    return found


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def _command_of(path: str) -> str:
    parts = path.split("/")
    return parts[2] if len(parts) > 3 and path.startswith(f"{COMMANDS}/") else ""


def command_crossings(root: str = ROOT) -> list[Import]:
    """Imports of a command folder that reach another command or an unlisted module."""
    found = []
    for path in _python_files(root, COMMANDS):
        own = _command_of(path)
        if not own:
            continue
        for found_import in imports(path, root):
            module = found_import.module
            if _within(module, "app.commands"):
                allowed = _within(module, f"app.commands.{own}")
            elif _within(module, "app"):
                allowed = module == "app" or any(
                    _within(module, read) for read in COMMAND_READS if read != "app"
                )
            else:
                allowed = True
            if not allowed:
                found.append(found_import)
    return found


def shared_crossings(root: str = ROOT) -> list[Import]:
    """Imports of a shared layer that reach `app.commands`, the lazy registry aside."""
    found = []
    for layer in SHARED_LAYERS:
        for path in _python_files(root, layer):
            for found_import in imports(path, root):
                if not _within(found_import.module, "app.commands"):
                    continue
                lazy_read = (path, found_import.module) in LAZY_READS
                if not (lazy_read and found_import.lazy):
                    found.append(found_import)
    return found


def discord_crossings(root: str = ROOT) -> list[Import]:
    """Imports of `discord` in the form engine outside its adapter."""
    return [
        found_import
        for path in _python_files(root, FORMS)
        if not path.startswith(f"{FORMS_ADAPTER}/")
        for found_import in imports(path, root)
        if _within(found_import.module, "discord")
    ]


def data_crossings(root: str = ROOT) -> list[Import]:
    """Imports of the data layer that reach the app outside itself and the constants."""
    return [
        found_import
        for path in _python_files(root, DATA)
        for found_import in imports(path, root)
        if _within(found_import.module, "app")
        and not any(_within(found_import.module, read) for read in DATA_READS)
    ]


def _unlisted(crossings: list[Import]) -> list[str]:
    return [
        f"{found.path}:{found.line} {found.module}"
        for found in crossings
        if (found.path, found.module) not in EXCEPTIONS
    ]


def _every_crossing(root: str = ROOT) -> list[Import]:
    return [
        *command_crossings(root),
        *shared_crossings(root),
        *discord_crossings(root),
        *data_crossings(root),
    ]


@moved
def test_every_layer_the_contracts_name_exists():
    layers = (COMMANDS, *SHARED_LAYERS, FORMS_ADAPTER)
    missing = [
        layer for layer in layers if not os.path.isdir(os.path.join(ROOT, layer))
    ]
    assert missing == [], "a layer moved: point the contracts at its new path"


@moved
def test_a_command_imports_the_shared_layers_and_never_another_command():
    unlisted = _unlisted(command_crossings())
    assert unlisted == [], "\n".join(
        [
            "a command reads core, forms, ui, integrations, data and COMMAND_READS; "
            "what two commands share moves to a shared layer",
            *unlisted,
        ]
    )


@moved
def test_the_shared_layers_never_import_a_command():
    unlisted = _unlisted(shared_crossings())
    assert unlisted == [], "\n".join(
        [
            "a shared layer takes the command as a value from the registry "
            "(app.core.commands), never by import",
            *unlisted,
        ]
    )


@moved
def test_the_form_engine_imports_discord_only_in_its_adapter():
    unlisted = _unlisted(discord_crossings())
    assert unlisted == [], "\n".join(
        [f"only {FORMS_ADAPTER} imports discord", *unlisted]
    )


def test_the_data_layer_imports_only_itself_and_the_constants():
    unlisted = _unlisted(data_crossings())
    assert unlisted == [], "\n".join(
        ["app/data imports only app.data and app.constants", *unlisted]
    )


def test_every_exception_still_matches():
    crossing = {(found.path, found.module) for found in _every_crossing()}
    stale = sorted(
        f"{path} {module} ({reason})"
        for (path, module), reason in EXCEPTIONS.items()
        if (path, module) not in crossing
    )
    assert stale == [], "\n".join(
        ["these no longer cross a line: drop them from EXCEPTIONS", *stale]
    )


def test_the_scan_sees_each_contract(tmp_path):
    """Relative, lazy and dynamic imports; the lazy registry read is the one allowed."""
    files = {
        "app/commands/__init__.py": "from app.commands.birthdays import COMMAND\n",
        "app/commands/birthdays/__init__.py": "from . import service\n",
        "app/commands/birthdays/service.py": (
            "from app.core import cache\n"
            "from app import bot\n"
            "from app.services import setup\n"
            "def welcome():\n"
            "    from app.commands.welcome import service\n"
        ),
        "app/commands/welcome/__init__.py": "",
        "app/commands/welcome/service.py": (
            "from importlib import import_module\n"
            'import_module(f"app.commands.{name}.feature")\n'
        ),
        "app/core/commands.py": (
            "def listed():\n"
            "    from app.commands import COMMANDS\n"
            "    return COMMANDS\n"
        ),
        "app/core/trace.py": "from app.commands import COMMANDS\n",
        "app/forms/engine.py": "import discord\n",
        "app/forms/discord/adapter.py": "from discord import ui\n",
        "app/forms/discord_text.py": "",
        "app/data/guild.py": (
            "from app.data import collection\nfrom app import logger\n"
        ),
        "app/data/collection.py": "",
        "app/logger.py": "",
    }
    for path, source in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(source)
    root = str(tmp_path)

    def seen(crossings):
        return [(found.path, found.line, found.module) for found in crossings]

    assert seen(command_crossings(root)) == [
        ("app/commands/birthdays/service.py", 3, "app.services"),
        ("app/commands/birthdays/service.py", 5, "app.commands.welcome"),
        ("app/commands/birthdays/service.py", 5, "app.commands.welcome.service"),
        ("app/commands/welcome/service.py", 2, "app.commands"),
    ]
    assert seen(shared_crossings(root)) == [("app/core/trace.py", 1, "app.commands")]
    assert seen(discord_crossings(root)) == [("app/forms/engine.py", 1, "discord")]
    assert seen(data_crossings(root)) == [
        ("app/data/guild.py", 2, "app"),
        ("app/data/guild.py", 2, "app.logger"),
    ]


GENERIC_LAYERS = (
    "app/data/analytics",
    "app/data/events",
    "app/data/guild",
    "app/data/keiko",
    "app/data/traces",
    "app/data/util.py",
    "app/core",
    "app/ui",
    "app/forms/form",
    "app/forms/discord",
    "app/forms/features/__init__.py",
    "app/forms/features/feature.py",
    "app/forms/features/subscriptions.py",
    "app/integrations/reminders/webhook.py",
    "app/integrations/http.py",
    "app/migrations/runner.py",
    "app/migrations/helpers.py",
    "app/migrations/__main__.py",
)
PLATFORM_WORDS = frozenset({"help", "setup", "report", "support"})
COMMAND_KEYS = frozenset(command.key for command in commands()) - PLATFORM_WORDS
KEY_CONSTANTS = frozenset(
    {
        name
        for name, value in vars(Commands).items()
        if isinstance(value, str) and value in COMMAND_KEYS
    }
)
FEATURE_WORDS = (
    "birthday",
    "twitch",
    "streamer",
    "youtube",
    "stream_elements",
    "welcome",
    "block_links",
    "blocked_link",
    "default_roles",
    "greeting",
    "inspection",
)
COMMAND_MODULE = re.compile(r"app\.commands\.\w+")
CAMEL_HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
SEPARATOR = re.compile(r"[\s\-]+")
KEY_PARTS = re.compile(r"[.:/]")
EVENT_NAMES = frozenset(analytics.events_catalog())
NOT_A_FEATURE = re.compile(r"greeting_sent")
RULE = (
    "rule 22: take the feature key as a parameter, or move this to the command's module"
)
DESIGN_PATTERN_PR = "design-pattern PR"

Finding = tuple[str, int, str]


def _listed(path: str, *tokens: str) -> dict[tuple[str, str], str]:
    return {(path, token): DESIGN_PATTERN_PR for token in tokens}


NAMING_EXCEPTIONS: dict[tuple[str, str], str] = {}


def _generic_files() -> Iterator[str]:
    for layer in GENERIC_LAYERS:
        path = os.path.join(ROOT, layer)
        if os.path.isfile(path):
            yield layer
            continue
        for folder, _subfolders, filenames in os.walk(path):
            for filename in sorted(filenames):
                if filename.endswith(".py") and not filename.endswith("_test.py"):
                    full = os.path.join(folder, filename)
                    yield os.path.relpath(full, ROOT).replace(os.sep, "/")


def _docstrings(tree: ast.AST) -> set[int]:
    owners = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, owners) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _key_in(text: str) -> str:
    if text in EVENT_NAMES:
        return ""
    return next((part for part in KEY_PARTS.split(text) if part in COMMAND_KEYS), "")


def _feature_word(text: str) -> str:
    plain = SEPARATOR.sub("_", CAMEL_HUMP.sub("_", text)).lower()
    plain = NOT_A_FEATURE.sub("", plain)
    return next((word for word in FEATURE_WORDS if word in plain), "")


def _imported_modules(node: ast.AST, path: str, root: str) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    if not isinstance(node, ast.ImportFrom):
        return []

    package = path[: -len(".py")].split("/")[:-1]
    base = package[: len(package) - node.level + 1] if node.level else []
    module = ".".join([*base, node.module] if node.module else base)
    submodules = [f"{module}.{alias.name}" for alias in node.names]
    return [module, *(name for name in submodules if _is_module(root, name))]


def _command_modules(node: ast.AST, path: str, root: str) -> list[str]:
    found = []
    for module in _imported_modules(node, path, root):
        match = COMMAND_MODULE.match(module)
        if match and match.group(0) not in found:
            found.append(match.group(0))
    return found


def _token(node: ast.AST, docstrings: set[int]) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if id(node) in docstrings:
            return ""
        return _key_in(node.value) or _feature_word(node.value)

    if isinstance(node, ast.Attribute):
        return node.attr if node.attr in KEY_CONSTANTS else _feature_word(node.attr)

    if isinstance(node, ast.Name):
        return node.id if node.id in KEY_CONSTANTS else _feature_word(node.id)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return _feature_word(node.name)

    if isinstance(node, ast.arg):
        return _feature_word(node.arg)

    if isinstance(node, ast.keyword) and node.arg:
        return _feature_word(node.arg)
    return ""


def scan(path: str, root: str = ROOT) -> list[Finding]:
    """Every command key, key constant, feature word and command import in `path`."""
    with open(os.path.join(root, path), encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    docstrings = _docstrings(tree)
    found = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        modules = _command_modules(node, path, root)
        found += [(path, line, module) for module in modules]
        token = _token(node, docstrings)
        if token:
            found.append((path, line, token))
    return sorted(set(found))


@functools.lru_cache(maxsize=None)
def findings() -> tuple[Finding, ...]:
    """What the generic layers name today, file by file."""
    return tuple(finding for path in _generic_files() for finding in scan(path))


def test_every_generic_layer_exists():
    missing = [
        layer
        for layer in GENERIC_LAYERS
        if not os.path.exists(os.path.join(ROOT, layer))
    ]
    assert missing == [], "a generic layer moved: point GENERIC_LAYERS at its new path"


def test_the_generic_layers_never_name_a_command():
    unlisted = [
        f"{path}:{line} {token}"
        for path, line, token in findings()
        if (path, token) not in NAMING_EXCEPTIONS
    ]
    assert unlisted == [], "\n".join([RULE, *unlisted])


def test_every_naming_exception_still_matches():
    found = {(path, token) for path, _line, token in findings()}
    stale = sorted(
        f"{path} {token} (listed for the {pull_request})"
        for (path, token), pull_request in NAMING_EXCEPTIONS.items()
        if (path, token) not in found
    )
    assert stale == [], "\n".join(
        ["the design-pattern PR moved these: drop them from NAMING_EXCEPTIONS", *stale]
    )


def test_the_scan_reads_names_literals_constants_and_imports(tmp_path, monkeypatch):
    """Camel case, a hyphen, a key constant, a key inside a dotted string, a lazy
    import; never prose, a name or an analytics event's name."""
    monkeypatch.setitem(globals(), "KEY_CONSTANTS", frozenset({"GREET_KEY"}))
    for package in ("core", "commands/help", "forms/features"):
        (tmp_path / "app" / package).mkdir(parents=True)
    (tmp_path / "app" / "commands" / "help" / "service.py").write_text("")
    (tmp_path / "app" / "forms" / "features" / "__init__.py").write_text("")
    (tmp_path / "app" / "core" / "sample.py").write_text(
        '"""Sends the birthday."""\n'
        "from app.commands.help import service\n"
        "from app.forms.features import feature_keys\n"
        "class DefaultRolesView:\n"
        "    def pick(self):\n"
        "        # a twitch comment\n"
        "        from app.commands.setup.service import open_setup\n"
        "        key = Commands.GREET_KEY\n"
        '        return ["block-links", "translate", key, feature_keys]\n'
        '        rule = {"key": "reaction_roles.facts.menu", "event": "config.changed"}\n'
    )
    found = scan("app/core/sample.py", str(tmp_path))

    assert [(line, token) for _path, line, token in found] == [
        (2, "app.commands.help"),
        (4, "default_roles"),
        (7, "app.commands.setup"),
        (8, "GREET_KEY"),
        (9, "block_links"),
        (9, "translate"),
        (10, "reaction_roles"),
    ]


STYLE_FIX = "run `make fix`, which writes the blank lines and moves the definitions"
APPLIED_MIGRATIONS: dict[str, str] = {
    "app/migrations/data/0001_bot_defaults.py": "4eddd407ac6a1c908f32ee5b69b69b60cfded2b7f609694240fea6df1cef1f37",
    "app/migrations/data/0002_server_settings.py": "d1ecb34c316095084cc7bfdb7cb11119f9bbecf18c2b45514c736cccbe1bdce8",
    "app/migrations/data/0003_cogs_and_keiko.py": "5c6d44e69a6a92dca5980cf8a5f5c506891b7b2879eb0e80f6957889dd3d7ec7",
    "app/migrations/data/0004_members_and_schedules.py": "b40f37477563b19cec47fabee8c2bcf9efe52a9fb677ae086c865abd056bfd6a",
    "app/migrations/data/0005_subscriptions_and_messages.py": "b9d477ab1e16b159216d664e99b71c824931465c9f1e509895a113f4afb30ca9",
    "app/migrations/data/0006_events.py": "1fe053a726f305b79385ff608016e82b16ba15de675fbee60785dc8fd82e03c2",
    "app/migrations/data/0007_analytics.py": "22f9c1b5493004ae5b7bcd952e01a89f1f97cf23214b227b5264109f04315df5",
    "app/migrations/data/0008_notice_mentions.py": "ccfb4ed6e61af601728d44971b78be4bf912767f8c0ee3289ed4686afd74a759",
    "app/migrations/data/0009_role_ladder.py": "6b7b5a8ff08bfec2f582639ffb0501ef2953e10365fa1a272ab595efb6c68514",
    "app/migrations/data/0010_notice_messages_mode.py": "672418aee3ea2f11f766a06f2c6660796ed90a85fbb686c32ce658e53980a6a8",
    "app/migrations/data/0011_welcome_messages_mode.py": "ae9a0420bf1ad0a46a3af33941b967385d44bdf94717827d2fc86a6cbce33a5e",
    "app/migrations/data/0012_reaction_roles_reply.py": "424b17817e4ca7c57ac089d6c3d7c59873eb0e96db4c2f202559ca2f43bf5d8b",
    "app/migrations/data/0013_birthdays_self_registration.py": "1785b26d376911a8ba5cb6b231b7d147d907beef416176f9252cbf875be340e1",
    "app/migrations/data/0014_role_ladder_accumulate.py": "611eeef48de51f656b997b93a95e0e0e0e94d1c25d413c5349085085cb5ef70b",
    "app/migrations/data/0015_block_links_websites_as_code.py": "0da98b09b479b4e3377c4d51990f545b2296c40cbd37e498d6d399e90b4c71c6",
    "app/migrations/data/0016_server_settings_managers_and_invite.py": "1ff6741a04c94e3dcf75fc7235af159602599292e1eb13d3c29d75625808003d",
    "app/migrations/data/0017_server_settings_without_invite.py": "825b944734bed6775985d2069472470d59e4c5c1a4b1dd5e95732e0977a34efa",
    "app/migrations/data/0018_presence_rotates.py": "b528929dedae1915f24f7fdaf42abb9c3799b489caea9fe1fef021f8f716fb5d",
    "app/migrations/schema/0001_baseline.py": "cf1121f2d233faf6ca431f1e17903708992c540428d4142a74a4cb52cbe00770",
    "app/migrations/schema/0002_guild_and_keiko.py": "a4c7dcce70b17337aad43a471f271a024631a82709d05f341267a797dab89730",
    "app/migrations/schema/0003_members_and_schedules.py": "5f31d547174852ff04be1c177d42b6c385e5fa039eed9e870c426f3d43036ec5",
    "app/migrations/schema/0004_subscriptions_and_messages.py": "2d7b195ce6c0082f1777678f016412d9ffb956d2e2c266824e4653d581d6ea9b",
    "app/migrations/schema/0005_events.py": "59944c84f09b56099d56ce01a0299a5e88ca681fb8a619a3c58484018f6cea6a",
    "app/migrations/schema/0006_analytics_and_traces.py": "e55d56422bb100d38f1a6145c4d9cb6c4877e7944f26ac744274c0e07aceba7e",
    "app/migrations/schema/0007_youtube_lives.py": "80a09df0b196796f4366cd9011f52fb5ed6795cdd00993f9822b733c559ef970",
    "app/migrations/schema/0008_kick_lives.py": "6968fc2b3ebebe7bc32a73159d5e8285bc43f2feb4c97180ea3a4bcc87366da2",
    "app/migrations/schema/0009_levels.py": "81c61efc58a52160dbddbc4f6dcfbb58573c01d482c902c751e1f077134ec8ce",
}
KEPT_COMPLEX = frozenset(
    {
        "app/core/analytics_reports.py::setup_sessions",
        "app/core/feature_health.py::feature_problems",
        "app/integrations/youtube/webhook.py::youtube_webhook",
        "app/logger.py::add_fields",
        "tests/behavioral/contracts/test_components_v2_limits.py::"
        "test_every_modal_input_label_fits_discord",
        "tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py::"
        "test_every_framed_screen_the_panel_opens_has_its_subtitle_and_the_report_line",
        "tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py::"
        "test_the_panel_draws_its_operations_as_an_actions_category",
        "tests/behavioral/harness/golden.py::build_book",
        "tests/behavioral/harness/locators.py::find_button",
        "tests/behavioral/harness/normalizer.py::normalize_item",
        "tests/behavioral/harness/transcript.py::format_event",
        "tests/mocks/database.py::_apply_update",
        "tests/mocks/database.py::_evaluated",
    }
)
TOO_COMPLEX = re.compile(r"`(\w+)` is too complex")
NOQA_COMPLEX = re.compile(r"#\s*noqa:[^#]*\bC901\b")


@functools.lru_cache(maxsize=None)
def _layout_sources() -> tuple[tuple[str, str], ...]:
    found = []
    for path in rules.python_files(ROOT, *rules.AREAS):
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            found.append((path, handle.read()))
    return tuple(found)


def _layout_offenders(rule, keep=lambda path: True) -> dict[str, list]:
    found = {}
    for path, source in _layout_sources():
        items = rule(source) if keep(path) else []
        if items:
            found[path] = items
    return found


def test_a_block_that_returns_is_followed_by_a_blank_line():
    """Code-style rule 30: the early exit reads as a step of its own."""
    assert _layout_offenders(rules.tight_returns) == {}, STYLE_FIX


def test_the_blank_line_check_reads_blocks_not_lines():
    sample = (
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
    assert rules.tight_returns(sample) == [3, 7, 15]


def test_no_section_markers():
    """Code-style rule 20: a file that needs headings to be read holds two contexts."""
    assert _layout_offenders(rules.section_markers) == {}, STYLE_FIX


def test_the_marker_check_reads_comments_never_strings():
    """A dash at the end of a comment marks a section too; text in a string never does."""
    sample = (
        "# stories -----\n"
        "VALUE = 1\n"
        "# ====\n"
        "# Fixtures\n"
        "# ====\n"
        'TEXT = """\n'
        "# ---- a line of a string\n"
        '"""\n'
        "# a sentence -- with a dash\n"
        "    # ------------------------ codec\n"
    )
    assert rules.section_markers(sample) == [1, 3, 4, 5, 10]


def test_no_comment_block_longer_than_one_line():
    """Code-style rule 1: a fact the code cannot say takes one line, the rest goes to docs/."""
    assert _layout_offenders(rules.comment_blocks) == {}


def test_a_name_says_what_it_holds():
    """Code-style rule 19: no one- or two-letter name, the real words of WORDS aside."""
    assert _layout_offenders(rules.short_names) == {}


def test_the_name_check_reads_every_name_a_file_binds():
    """A variable, a parameter, an `except` name, an import alias, a function, a
    class and a `match` capture; an attribute and an imported module never."""
    sample = (
        "import os\n"
        "from json import loads as ld\n"
        "def go(xs):\n"
        "    try:\n"
        "        pass\n"
        "    except OSError as e:\n"
        "        pass\n"
        "    match xs:\n"
        "        case {'key': kv, **rs}:\n"
        "            pass\n"
        "        case [*rt]:\n"
        "            pass\n"
        "    os.sep = id\n"
        "class Ab:\n"
        "    ml = 1\n"
    )
    assert rules.short_names(sample) == ["Ab", "e", "go", "kv", "ld", "rs", "rt", "xs"]


def test_a_test_reads_after_the_helpers_it_uses():
    """Code-style rule 32: a test module reads top-down, each test below what it uses."""
    found = _layout_offenders(rules.helpers_below_tests, rules.is_test_module)
    assert found == {}, STYLE_FIX


def test_the_test_layout_check_reads_uses_never_positions_alone():
    """A fixture is used through a parameter, a test class counts as its tests, and a name
    a test binds is its own."""
    sample = (
        "import pytest\n"
        "def test_reads_the_helper(server):\n"
        "    assert _helper() == server\n"
        "def test_binds_its_own_channel():\n"
        "    Channel = object\n"
        "    return Channel\n"
        '@pytest.fixture(name="server")\n'
        "def _server_fixture():\n"
        "    return 1\n"
        "def _helper():\n"
        "    return 1\n"
        "class Channel:\n"
        "    pass\n"
        "def test_reads_the_channel():\n"
        "    assert Channel\n"
        "class TestGrouped:\n"
        "    def test_asks_for_it(self, late):\n"
        "        assert late\n"
        "@pytest.fixture\n"
        "def late():\n"
        "    return 1\n"
    )
    assert rules.helpers_below_tests(sample) == [
        Misplaced("_server_fixture", "test_reads_the_helper"),
        Misplaced("_helper", "test_reads_the_helper"),
        Misplaced("late", "TestGrouped"),
    ]


def test_a_module_reads_from_its_callers_down_to_their_helpers():
    """Code-style rule 33: a module is read from its entry points down to their helpers."""
    found = _layout_offenders(rules.helpers_above_callers, rules.is_module)
    assert found == {}, STYLE_FIX


def test_the_reading_order_check_spares_import_time_helpers_and_cycles():
    """A decorator runs at import, and two helpers calling each other count no order."""
    sample = (
        "def _early():\n"
        "    return 1\n"
        "def _decorate(function):\n"
        "    return function\n"
        "def _ping(count):\n"
        "    return _pong(count - 1) if count else 0\n"
        "def _pong(count):\n"
        "    return _ping(count)\n"
        "@_decorate\n"
        "def run():\n"
        "    return _early() + _ping(2)\n"
    )
    assert rules.helpers_above_callers(sample) == [
        Misplaced("_early", "run"),
        Misplaced("_ping", "run"),
    ]


def _marked_complex() -> set[str]:
    found = set()
    for path, source in _layout_sources():
        lines = source.splitlines()
        for node in ast.walk(ast.parse(source)):
            is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            if is_function and NOQA_COMPLEX.search(lines[node.lineno - 1]):
                found.add(f"{path}::{node.name}")
    return found


def _over_the_limit() -> set[str]:
    command = [sys.executable, "-m", "ruff", "check", "--select", "C901"]
    command += ["--ignore-noqa", "--output-format", "json", *rules.AREAS]
    ran = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    return {
        f"{os.path.relpath(found['filename'], ROOT)}::"
        f"{TOO_COMPLEX.search(found['message']).group(1)}"
        for found in json.loads(ran.stdout)
    }


def test_the_complex_functions_only_shrink():
    """Code-style rule 13: no function passes complexity 10 except KEPT_COMPLEX, whose
    entries each still pass it and carry `# noqa: C901`."""
    assert _marked_complex() == KEPT_COMPLEX, (
        "only a KEPT_COMPLEX function has the noqa"
    )
    assert _over_the_limit() == KEPT_COMPLEX, (
        "a new function above 10 is split; a listed one under it leaves KEPT_COMPLEX"
    )


def _sha256(path: str) -> str:
    with open(os.path.join(ROOT, path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def test_no_applied_migration_changed():
    """Code-style rule 9: the runner refuses an applied file whose bytes moved, so
    every layout rule and `make fix` leave exactly these files alone."""
    migrations = [
        path
        for folder in ("app/migrations/schema", "app/migrations/data")
        for path in _python_files(ROOT, folder)
    ]
    changed = sorted(
        path for path, digest in APPLIED_MIGRATIONS.items() if _sha256(path) != digest
    )
    frozen = {path for path in migrations if rules.is_frozen(path)}

    assert changed == [], "an applied migration never changes: write a new one"
    assert frozen == set(APPLIED_MIGRATIONS)


OPERATOR_SURFACES = (
    "app/commands/admin",
    "app/logger.py",
    "app/core/journey.py",
    "app/core/log_cards.py",
    "app/core/logs_archive.py",
)
"""The operator surfaces of the writing-style skill, read whole: the /admin screens
and the log channels' modules."""
OPERATOR_PARTS = {
    "app/commands/report/service.py": (
        "team_ticket",
        "set_status",
        "QuestionModal",
        "team_answer",
    ),
}
"""The operator definitions of a module whose rest a member reads: the ticket /report
posts in the reports channel and the labels around it."""
MIDDLE_DOT = "·"


def _operator_nodes() -> Iterator[tuple[str, ast.AST]]:
    for surface in OPERATOR_SURFACES:
        paths = (
            [surface] if surface.endswith(".py") else list(_python_files(ROOT, surface))
        )
        for path in paths:
            yield path, ast.parse(_source_of(path))
    for path, names in OPERATOR_PARTS.items():
        for node in ast.walk(ast.parse(_source_of(path))):
            named = isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            )
            if named and node.name in names:
                yield path, node


def _source_of(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


def test_no_operator_text_has_a_middle_dot():
    """The writing-style skill's operator section: no middle dot anywhere, a fact is
    one line or a short sentence; the operator modules' strings never write one, nor
    does a server's History on /admin, whose lines the shared /setup history once
    drew."""
    from datetime import datetime, timezone

    from app.commands.admin.service import history_fields
    from app.core.cogs import LIFECYCLE_ANALYTICS_EVENTS

    found = sorted(
        f"{path}:{node.lineno}"
        for path, tree in _operator_nodes()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and MIDDLE_DOT in node.value
    )
    history = history_fields(
        records=[
            {
                "type": kind,
                "cog": "block_links",
                "ts": datetime(2026, 12, 2, 4, 24, tzinfo=timezone.utc),
                "actor": actor,
                "props": {},
            }
            for kind in LIFECYCLE_ANALYTICS_EVENTS.values()
            for actor in ({"kind": "user", "id": "313"}, {"kind": "bot", "id": None})
        ]
    )

    assert found == [], "write each fact on a line, or as a short sentence"
    assert MIDDLE_DOT not in json.dumps(history, ensure_ascii=False)
