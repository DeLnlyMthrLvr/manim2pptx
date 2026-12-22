"""Which copy of manim2pptx is running, and whether `git pull` reaches it.

pip can install a git clone two ways. An editable install (`pip install -e .`) runs the clone's files, so a
`git pull` plus a helper restart is a complete update. A plain `pip install .` copies the files into the
environment: later pulls change the clone but not the copy, and the helper keeps running old code. This
module tells the two apart, so `m2p`, `m2p status` and the side panel can say so, and `m2p restart` can fix it.
"""

from __future__ import annotations

import json
from importlib import metadata
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import __version__

PACKAGE_ROOT = Path(__file__).resolve().parents[1]  # the folder holding m2p_helper/ (the clone, when editable)


def parse_direct_url(text: str | None) -> tuple[bool, Path | None]:
    """(editable, source folder) from pip's direct_url.json; (False, None) when not installed from a folder."""
    if not text:
        return False, None
    try:
        d = json.loads(text)
    except ValueError:
        return False, None
    url = urlparse(d.get("url", ""))
    if url.scheme != "file":
        return False, None
    path = unquote(url.path)
    if len(path) > 2 and path[0] == "/" and path[2] == ":":  # file:///C:/... on Windows
        path = path[1:]
    return bool((d.get("dir_info") or {}).get("editable")), Path(path)


def git_commit(repo: Path) -> str | None:
    """The checked-out commit of a clone, read from .git directly (no git needed)."""
    git = repo / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        f = git / ref
        if f.exists():
            return f.read_text().strip()[:7]
        for line in (git / "packed-refs").read_text().splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7]
    except OSError:
        return None
    return None


def info() -> dict:
    """How this copy is installed: version, editable or frozen, the clone it came from, its commit."""
    try:
        text = metadata.distribution("manim2pptx").read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        text = None
    editable, source = parse_direct_url(text)
    running_from_clone = (PACKAGE_ROOT / ".git").exists()  # editable install, or run straight from a checkout
    repo = PACKAGE_ROOT if running_from_clone else (source if source and (source / ".git").exists() else None)
    frozen = not running_from_clone and repo is not None  # a copy of a clone: pulls won't reach it
    return {
        "version": __version__,
        "editable": editable or running_from_clone,
        "frozen": frozen,
        "source": str(repo) if repo else None,
        "commit": git_commit(repo) if repo and not frozen else None,  # a frozen copy is older than the clone
        "location": str(PACKAGE_ROOT),
    }


def describe(i: dict | None = None) -> str:
    i = i or info()
    s = f"manim2pptx {i['version']}"
    if i["commit"]:
        s += f" (git {i['commit']})"
    if i["frozen"]:
        s += f", a frozen copy of {i['source']}"
    elif i["editable"] and i["source"]:
        s += f", running from {i['source']}"
    return s


FROZEN_WARNING = (
    "This m2p is a frozen copy of your clone at {source}: `git pull` does not reach it, so it keeps running "
    "old code. Run `m2p restart` once to switch to an editable install."
)
