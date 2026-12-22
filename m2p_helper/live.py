"""The live folder: animations as .py files that VS Code edits, so saving a file re-renders its slides.

Each presentation has its own folder inside it (live/<title>_<id>/), and VS Code opens only that folder, so
what you can edit there is the code of the presentation you are working on. The add-in writes an
animation's code to it and asks the helper to open it in VS Code at the line of the slide in view. It then
watches the file: when you save in VS Code, the add-in reads the new code and updates the slides. Each folder
is a ready VS Code workspace: the helper's Python is set as the interpreter (so manim and the presets
autocomplete), and a CLAUDE.md tells Claude what the files are.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

CLAUDE_MD = """# Manim animations from a PowerPoint deck

Each `.py` file here is one animation in one PowerPoint presentation, linked by the manim2pptx add-in.
Saving a file re-renders that animation's slides in PowerPoint (when "Update on save" is on).

- One Manim `Scene` class per file. Keep the class name and the imports.
- Classes built from presets subclass `m2p_presets.core.Preset`: `PARAMS` holds the values, `build()` is
  the animation. Helpers: `self.theme` (colours), `self.c(name)`, `self.rt(seconds)` (speed),
  `self.content_box()`, `self.axes(...)`, `self.tex(...)`, `self.fn(name)` for maths fields.
- `self.next_slide()` marks a click: each block between two of them is one step of the slides.
- Plain Manim works too: any `Scene` with `construct()`.
- PowerPoint shows vector shapes, so keep animations to what Manim draws; no external files or videos.
"""


OPEN_DIR = ".open"  # where the VS Code extension says which live files are open (see m2p_helper/vscode)
BEAT_STALE_S = 7  # heartbeats come every 2 s


def _slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return s[:40] or "animation"


class LiveFolder:
    """One presentation's folder."""

    def __init__(self, root: Path):
        self.root = root

    def ensure(self):
        """Create the folder as a VS Code workspace (idempotent; never overwrites your settings)."""
        vs = self.root / ".vscode"
        vs.mkdir(parents=True, exist_ok=True)
        settings = vs / "settings.json"
        try:
            data = json.loads(settings.read_text()) if settings.exists() else {}
        except ValueError:
            data = None  # a settings file with comments: leave it alone
        if data is not None:
            before = dict(data)
            data.setdefault("python.defaultInterpreterPath", sys.executable)
            data.setdefault("files.exclude", {}).setdefault(OPEN_DIR, True)  # the extension's bookkeeping
            if data != before:
                settings.write_text(json.dumps(data, indent=2) + "\n")
        md = self.root / "CLAUDE.md"
        if not md.exists():
            md.write_text(CLAUDE_MD)

    def file_for(self, name: str, uid: str) -> Path:
        return self.root / f"{_slug(name)}_{re.sub(r'[^A-Za-z0-9]', '', uid)[:8]}.py"

    def write(self, name: str, uid: str, source: str) -> Path:
        self.ensure()
        p = self.file_for(name, uid)
        if not p.exists() or p.read_text(encoding="utf-8") != source:
            p.write_text(source, encoding="utf-8")
        return p

    def write_deps(self, deps: dict) -> dict:
        """Helper modules next to the animations. A helper already there is kept as it is: it may hold your edits."""
        self.ensure()
        out = {"written": [], "kept": []}
        for name, text in (deps or {}).items():
            if not re.fullmatch(r"[A-Za-z_]\w*", name):
                continue
            f = self.root / f"{name}.py"
            if f.exists() and f.read_text(encoding="utf-8") != text:
                out["kept"].append(name)
            elif not f.exists():
                f.write_text(text, encoding="utf-8")
                out["written"].append(name)
        return out

    def state(self, p: Path, deps: list | None = None) -> dict:
        """The file and the helper modules it uses, as they are now; mtime is the newest of them all."""
        st = {"file": p.name, "path": str(p), "mtime": p.stat().st_mtime_ns, "source": p.read_text(encoding="utf-8")}
        st["deps"] = {}
        for name in deps or []:
            f = self.root / f"{name}.py"
            if re.fullmatch(r"[A-Za-z_]\w*", name) and f.exists():
                st["deps"][name] = f.read_text(encoding="utf-8")
                st["mtime"] = max(st["mtime"], f.stat().st_mtime_ns)
        return st

    def open_in_vscode(self, p: Path, line: int = 1) -> bool:
        """Open the folder and the file at `line` in VS Code. False if VS Code can't be found."""
        code = vscode_cli()
        if not code:
            return False
        try:
            subprocess.Popen(  # noqa: S603  (fixed program, paths inside the live folder)
                [code, str(self.root), "--goto", f"{p}:{max(1, int(line))}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError:
            return False


class Live:
    """The live folder: one folder per presentation, and the VS Code extension's reports of open files."""

    def __init__(self, root: Path):
        self.root = root

    def deck(self, deck_id: str, title: str = "") -> LiveFolder:
        """The folder of the presentation with this id (kept in the presentation), made the first time. Found
        by its id, so renaming the presentation keeps its folder."""
        did = re.sub(r"[^a-z0-9]", "", str(deck_id).lower())[:16] or "unsaved"
        found = sorted(d for d in self.root.glob(f"*_{did}") if d.is_dir()) if self.root.is_dir() else []
        return LiveFolder(found[0] if found else self.root / f"{_slug(title or 'presentation')}_{did}")

    def resolve(self, rel: str) -> tuple[LiveFolder, Path]:
        """A presentation's file from its path in the live folder ("deck_ab12/scene_cd34.py"); anything else,
        such as a file outside the live folder or in a hidden folder, is refused."""
        root = self.root.resolve()
        p = (self.root / rel).resolve()
        if p.suffix != ".py" or p.parent.parent != root or p.parent.name.startswith("."):
            raise ValueError("not a file of the live folder")
        return LiveFolder(p.parent), p

    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root.resolve()).as_posix()

    def editor_open(self, p: Path) -> bool | None:
        """Is this live file open in a VS Code tab? From the companion extension's heartbeats (one file per
        window, rewritten every 2 s). None when the extension has never run, so the add-in can't know."""
        d = self.root / OPEN_DIR
        if not d.is_dir():
            return None
        names = {self.rel(p), p.name}  # extensions before 0.9 report bare file names
        now, found = time.time(), False
        for f in d.glob("*.json"):
            try:
                age = now - f.stat().st_mtime
                if age > BEAT_STALE_S:  # that window closed or VS Code quit (or crashed)
                    if age > 3600:
                        f.unlink(missing_ok=True)
                    continue
                found = found or bool(names & set(json.loads(f.read_text(encoding="utf-8")).get("open", [])))
            except (OSError, ValueError):
                continue
        return found


_running_cache: tuple[float, bool | None] = (0.0, None)


def vscode_running() -> bool | None:
    """Is VS Code open? None when this computer can't tell (no pgrep/tasklist). Cached for 2 seconds."""
    global _running_cache
    import time

    if os.environ.get("M2P_VSCODE_FLAG"):  # tests: VS Code counts as open while this file exists
        return Path(os.environ["M2P_VSCODE_FLAG"]).exists()
    if time.time() - _running_cache[0] < 2:
        return _running_cache[1]
    if platform.system() == "Windows":
        cmd = ["tasklist", "/FI", "IMAGENAME eq Code.exe", "/NH"]
        check = lambda out: "code.exe" in out.lower()  # noqa: E731
    else:
        names = (
            "Visual Studio Code|VSCodium|Code - Insiders"
            if platform.system() == "Darwin"
            else "(^|/)(code|codium)( |$)|/code/code"
        )
        cmd = ["pgrep", "-f", names]
        check = lambda out: bool(out.strip())  # noqa: E731
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout  # noqa: S603
        result = check(out)
    except (OSError, subprocess.SubprocessError):
        result = None
    _running_cache = (time.time(), result)
    return result


def vscode_cli() -> str | None:
    """The `code` command, also where installers put it without adding it to PATH."""
    for name in ("code", "code-insiders", "codium"):
        found = shutil.which(name)
        if found:
            return found
    candidates = []
    if platform.system() == "Darwin":
        candidates.append("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code")
        candidates.append(str(Path.home() / "Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"))
    elif platform.system() == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates.append(str(Path(local) / "Programs/Microsoft VS Code/bin/code.cmd"))
        candidates.append(r"C:\Program Files\Microsoft VS Code\bin\code.cmd")
    return next((c for c in candidates if Path(c).exists()), None)
