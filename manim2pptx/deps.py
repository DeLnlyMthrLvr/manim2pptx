"""Local helper modules a scene imports, so they can travel with the slides.

A scene often imports shared code from a file next to it (`from talk import *`). Only the scene's own source
used to be stored in the deck, so re-rendering it anywhere else failed. ``local_dependencies`` finds such
files: every module the code imports that exists as ``<name>.py`` in one of the given folders, recursively.
Installed packages (manim, numpy, ...) are never included: they are found on sys.path, not in these folders.
"""

from __future__ import annotations

import ast
from pathlib import Path

MAX_BYTES = 512 * 1024  # a helper file larger than this is probably not a helper; leave it out


def imported_names(source: str) -> list[str]:
    """Top-level module names of the absolute imports in `source` (anywhere: module level or inside functions)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module.split(".")[0])
    return list(dict.fromkeys(names))


def local_dependencies(source: str, folders: list[Path | str]) -> dict[str, str]:
    """{module name: source} for the helper files `source` imports, found in `folders` (first match wins)."""
    folders = [Path(f) for f in folders if f]
    found: dict[str, str] = {}
    queue = imported_names(source)
    while queue:
        name = queue.pop(0)
        if name in found:
            continue
        for folder in folders:
            f = folder / f"{name}.py"
            if f.is_file() and f.stat().st_size <= MAX_BYTES:
                text = f.read_text(encoding="utf-8")
                found[name] = text
                queue += [n for n in imported_names(text) if n not in found]
                break
    return found
