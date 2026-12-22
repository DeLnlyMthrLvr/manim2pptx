"""Making PowerPoint show the current Manim tab.

PowerPoint keeps its own copy of an add-in's manifest (the ribbon: tabs, buttons, icons) in an add-in cache,
so after an update with new or changed buttons it can go on showing the old tab. Microsoft's advice is to
clear that cache completely, not to delete single files from it
(https://learn.microsoft.com/office/dev/add-ins/testing/clear-cache). This does that for PowerPoint, with
PowerPoint closed, and only when the ribbon changed. On a Mac, clearing also removes the manifests of other
add-ins you sideloaded into PowerPoint, so those are put back afterwards.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import threading
import time
from pathlib import Path

OS = {"Darwin": "mac", "Windows": "windows"}.get(platform.system(), "linux")
CONTAINERS = Path.home() / "Library/Containers"
MAC_WEF = CONTAINERS / "com.microsoft.Powerpoint/Data/Documents/wef"  # where sideloaded manifests go
OURS = "manim2pptx.manifest.xml"


def powerpoint_running() -> bool | None:
    try:
        if OS == "mac":
            return subprocess.run(["pgrep", "-x", "Microsoft PowerPoint"], capture_output=True).returncode == 0
        if OS == "windows":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq POWERPNT.EXE", "/NH"], capture_output=True, text=True
            ).stdout
            return "powerpnt.exe" in out.lower()
    except OSError:
        return None
    return False


def cache_dirs() -> list[Path]:
    """PowerPoint's add-in caches, as Microsoft lists them for this system (only those that exist)."""
    if OS == "windows":
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        dirs = [
            local / "Microsoft/Office/16.0/Wef",
            local / "Packages/Microsoft.Win32WebViewHost_cw5n1h2txyewy/AC/#!123/INetCache",
        ]
    elif OS == "mac":
        osf = CONTAINERS / "com.Microsoft.OsfWebHost/Data"
        pp = CONTAINERS / "com.microsoft.Powerpoint/Data"
        dirs = (
            [osf, MAC_WEF]
            if osf.is_dir()
            else [
                MAC_WEF,
                pp / "Library/Caches",
                pp / "Library/Application Support/Microsoft/Office/16.0/Wef",
                CONTAINERS / "com.microsoft.Office365ServiceV2/Data/Caches/com.microsoft.Office365ServiceV2",
                CONTAINERS / "com.microsoft.Office365ServiceV2/Data/Library/Caches/com.microsoft.Office365ServiceV2",
            ]
        )
    else:
        return []
    return [d for d in dirs if d.is_dir()]


def _empty(d: Path) -> list[str]:
    """Empty a folder; returns what could not be removed."""
    failed = []

    def note(_fn, path, _exc):
        failed.append(str(path))

    try:
        items = list(d.iterdir())
    except OSError:
        return [str(d)]
    for item in items:
        try:
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item, onerror=note)
            else:
                item.unlink(missing_ok=True)
        except OSError:
            failed.append(str(item))
    return failed


def clear_cache(manifest: Path) -> tuple[list[Path], list[str]]:
    """Empty PowerPoint's add-in caches (PowerPoint must be closed), then sideload the manifests again.
    Returns the folders cleared and anything that could not be removed."""
    others = {}
    if OS == "mac" and MAC_WEF.is_dir():  # other add-ins sideloaded into PowerPoint: kept
        others = {f.name: f.read_bytes() for f in MAC_WEF.glob("*.xml") if f.name != OURS}
    cleared, failed = cache_dirs(), []
    for d in cleared:
        failed += _empty(d)
    if OS == "mac":
        MAC_WEF.mkdir(parents=True, exist_ok=True)
        for name, data in others.items():
            (MAC_WEF / name).write_bytes(data)
        shutil.copy(manifest, MAC_WEF / OURS)
    return cleared, failed


def _stamp(home: Path) -> Path:
    return home / "ribbon-shown.xml"  # the manifest PowerPoint was last made to load


def changed(manifest: Path, home: Path) -> bool:
    try:
        return _stamp(home).read_bytes() != manifest.read_bytes()
    except OSError:
        return True


def refresh(manifest: Path, home: Path, say=print, force: bool = False) -> bool:
    """Show the current Manim tab: clear the cache if the ribbon changed (or `force`). False if PowerPoint
    must be closed first."""
    if OS not in ("mac", "windows"):
        return True
    if not force and not changed(manifest, home):
        return True
    if powerpoint_running():
        say("The Manim tab has changed. Quit PowerPoint completely (on a Mac: Cmd+Q), then run: m2p restart")
        return False
    cleared, failed = clear_cache(manifest)
    if failed:
        say(
            f"Could not clear {len(failed)} items of PowerPoint's add-in cache (first: {failed[0]}). macOS may "
            "have asked whether Terminal may access other apps' data: allow it (or give Terminal Full Disk "
            "Access in System Settings > Privacy & Security), then run: m2p ribbon"
        )
        return False
    shutil.copy(manifest, _stamp(home))
    say(
        "Cleared PowerPoint's add-in cache, so it loads the current Manim tab"
        + (f" ({len(cleared)} folders)." if cleared else ".")
    )
    if OS == "mac":
        say("Open PowerPoint and a presentation; if the Manim tab isn't there, choose Home > Add-ins > Manim once.")
    return True


class Watch:
    """In the running helper: when the ribbon changed (after an update) PowerPoint shows its cached tab until
    its cache is cleared, which needs PowerPoint closed. This waits for that and refreshes then, so quitting
    PowerPoint and reopening it is all it takes. `state`: current, waiting (for PowerPoint to close), failed."""

    def __init__(self, manifest: Path, home: Path, registered):
        self.manifest, self.home, self.registered = manifest, home, registered
        self.state, self.message = "current", ""

    def start(self) -> Watch:
        if OS in ("mac", "windows"):
            threading.Thread(target=self._run, name="m2p-ribbon", daemon=True).start()
        return self

    def status(self) -> dict:
        """For the side panel: a failure stops counting once the tab is current (`m2p restart` refreshed it
        from a terminal, which macOS allows where the helper isn't)."""
        if self.state != "current" and self.manifest.exists() and not changed(self.manifest, self.home):
            self.state, self.message = "current", ""
        return {"state": self.state, "message": self.message}

    def check(self) -> bool:
        """One look; True when nothing is left to do."""
        if not self.registered() or not self.manifest.exists() or not changed(self.manifest, self.home):
            self.state = "current"
            return False
        if powerpoint_running():
            self.state = "waiting"
            return False
        lines = []
        ok = refresh(self.manifest, self.home, say=lines.append)
        self.state, self.message = ("current", "") if ok else ("failed", " ".join(lines))
        return not ok

    def _run(self):
        while True:
            try:
                if self.check():
                    return  # failed: `m2p ribbon` from a terminal, where macOS can ask for access
            except Exception as e:  # noqa: BLE001
                self.state, self.message = "failed", str(e)
                return
            time.sleep(4)
