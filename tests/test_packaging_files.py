"""Guard: every local module the player imports must be packaged into the AppImage.

The AppImage copies an explicit list of ``.py`` files (packaging/build_player.sh).
It is easy to add a new module, have it imported transitively, pass every test,
and still ship an AppImage that crashes with ModuleNotFoundError because the file
was never copied. This test closes the local-import graph from the player entry
point and checks each module appears in that list.
"""

import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PROJECT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = PROJECT / "packaging" / "build_player.sh"

# Root-level modules that are their own program, not part of the player bundle.
NOT_IN_PLAYER = {"app"}  # app.py is the Flask converter front end, packaged separately.


def _local_modules() -> set[str]:
    return {path.stem for path in PROJECT.glob("*.py")}


def _packaged_modules() -> set[str]:
    text = BUILD_SCRIPT.read_text(encoding="utf-8")
    match = re.search(r'cp "\$ROOT"/\{([^}]+)\}\.py "\$APP/"', text)
    assert match, "could not find the .py copy list in build_player.sh"
    return {name.strip() for name in match.group(1).split(",")}


def _imports_of(module: str, local: set[str]) -> set[str]:
    source = (PROJECT / f"{module}.py").read_text(encoding="utf-8")
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names & local


def _player_closure() -> set[str]:
    local = _local_modules()
    seen: set[str] = set()
    stack = ["player"]
    while stack:
        module = stack.pop()
        if module in seen:
            continue
        seen.add(module)
        stack.extend(_imports_of(module, local) - seen)
    return seen


def test_every_player_module_is_packaged_in_the_appimage():
    missing = sorted(_player_closure() - _packaged_modules() - NOT_IN_PLAYER)
    assert missing == [], f"modules imported by the player but not copied into the AppImage: {missing}"
