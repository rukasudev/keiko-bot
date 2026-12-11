"""The bot's entry point loads before the app exists.

Broke as: `app.core.images` imported `app.core.cache` at module level, and `cache` binds
`redis_client` from `app`, which only `create_app()` defines; the entry point imports
`images` before it creates the app, so `python __main__.py` stopped with `ImportError:
cannot import name 'redis_client' from 'app'` while every test, which builds the app
first, passed (step 52 round 8, found starting the local bot). Shared behaviour: the
import order of the entry point. Guaranteed: the imports at the top of `__main__.py` run
in a fresh interpreter, in their order, before any app is created.
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _entrypoint_imports() -> str:
    tree = ast.parse((ROOT / "__main__.py").read_text(encoding="utf-8"))
    imports = [
        node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    return "\n".join(ast.unparse(node) for node in imports)


def test_the_entrypoint_imports_load_before_the_app_is_created():
    source = _entrypoint_imports()
    environment = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT)}

    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert "from app.core import i18n, images" in source
    assert result.returncode == 0, result.stderr[-2000:]
