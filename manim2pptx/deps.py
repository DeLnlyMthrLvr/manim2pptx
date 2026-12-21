"""Local helper modules a scene imports, so they can travel with the slides.

A scene often imports shared code from a file next to it (`from talk import *`). Only the scene's own source
used to be stored in the deck, so re-rendering it anywhere else failed. ``local_dependencies`` finds such
files: every module the code imports that exists as ``<name>.py`` in one of the given folders, recursively.
Installed packages (manim, numpy, ...) are never included: they are found on sys.path, not in these folders.
"""

from __future__ import annotations

import ast
import os
import sys
from contextlib import contextmanager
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


# ---- data files a scene reads (pictures, arrays): captured while it records -----------------------------
MAX_FILE_BYTES = 12 * 1024 * 1024  # per animation; above this, files are left out (with a warning)
_reads: list | None = None
_hooked = False


def _audit(event, args):
    if _reads is None or event != "open" or not args:
        return
    path = args[0]
    mode = args[1] if len(args) > 1 else None
    flags = args[2] if len(args) > 2 else 0
    if isinstance(path, int):
        return
    writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
        mode is None and isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR)
    )
    if not writing:
        _reads.append(os.fsdecode(path))


@contextmanager
def capture_reads():
    """Collect the paths of files opened for reading inside the block."""
    global _reads, _hooked
    if not _hooked:
        sys.addaudithook(_audit)
        _hooked = True
    prev, _reads = _reads, []
    try:
        yield _reads
    finally:
        _reads = prev


def collect_files(paths: list[str], folders: list, exclude: list = ()) -> tuple[dict[str, bytes], list[str]]:
    """{path relative to its folder: bytes} for the files read from `folders` (not .py, not under `exclude`)."""
    roots = [Path(f).resolve() for f in folders if f and Path(f).exists()]
    skip = [Path(e).resolve() for e in exclude if e]
    files: dict[str, bytes] = {}
    left_out: list[str] = []
    total = 0
    for p in dict.fromkeys(paths):
        try:
            rp = Path(p).resolve()
        except OSError:
            continue
        if not rp.is_file() or rp.suffix in (".py", ".pyc") or any(s == rp or s in rp.parents for s in skip):
            continue
        root = next((r for r in roots if r in rp.parents), None)
        if root is None:
            continue
        rel = rp.relative_to(root).as_posix()
        if rel in files or "__pycache__" in rel:
            continue
        size = rp.stat().st_size
        if total + size > MAX_FILE_BYTES:
            left_out.append(rel)
            continue
        files[rel] = rp.read_bytes()
        total += size
    return files, left_out
