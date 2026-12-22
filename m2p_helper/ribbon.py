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


def _empty(d: Path) -> None:
    for item in d.iterdir():
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def clear_cache(manifest: Path) -> list[Path]:
    """Empty PowerPoint's add-in caches (PowerPoint must be closed), then sideload the manifests again."""
    others = {}
    if OS == "mac" and MAC_WEF.is_dir():  # other add-ins sideloaded into PowerPoint: kept
        others = {f.name: f.read_bytes() for f in MAC_WEF.glob("*.xml") if f.name != OURS}
    cleared = cache_dirs()
    for d in cleared:
        _empty(d)
    if OS == "mac":
        MAC_WEF.mkdir(parents=True, exist_ok=True)
        for name, data in others.items():
            (MAC_WEF / name).write_bytes(data)
        shutil.copy(manifest, MAC_WEF / OURS)
    return cleared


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
        say("The Manim tab has changed. Quit PowerPoint completely (on a Mac: Cmd+Q), then run: m2p ribbon")
        return False
    cleared = clear_cache(manifest)
    shutil.copy(manifest, _stamp(home))
    say(
        "Cleared PowerPoint's add-in cache, so it loads the current Manim tab"
        + (f" ({len(cleared)} folders)." if cleared else ".")
    )
    if OS == "mac":
        say("Open PowerPoint and a presentation; if the Manim tab isn't there, choose Home > Add-ins > Manim once.")
    return True
