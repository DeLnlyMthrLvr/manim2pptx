"""The VS Code companion extension (m2p_helper/vscode): packaged here as a .vsix and installed with `code`.

It reports which live files are open in VS Code's tabs, so the Live code tab can hide a slide's code while
you edit it there and bring it back when you close the file or VS Code (see extension.js). Setup and update
install it; so does the first "Edit in VS Code" if it is missing or older than this helper.
"""

from __future__ import annotations

import json
import subprocess
import threading
import zipfile
from pathlib import Path

from . import __version__

SRC = Path(__file__).parent / "vscode"
EXT_ID = "manim2pptx.manim2pptx-live"

_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" \
xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""
_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\
<Default Extension=".json" ContentType="application/json" />\
<Default Extension=".js" ContentType="application/javascript" />\
<Default Extension=".vsixmanifest" ContentType="text/xml" /></Types>
"""


def _package() -> dict:
    pkg = json.loads((SRC / "package.json").read_text(encoding="utf-8"))
    pkg["version"] = __version__.split("+")[0]  # one version for everything
    return pkg


def build_vsix(dest: Path) -> Path:
    """Write the extension as a .vsix (a zip in the layout `code --install-extension` reads)."""
    from xml.sax.saxutils import escape

    pkg = _package()
    manifest = _MANIFEST.format(
        name=pkg["name"],
        version=pkg["version"],
        publisher=pkg["publisher"],
        display=escape(pkg["displayName"]),
        description=escape(pkg["description"]),
        engine=pkg["engines"]["vscode"],
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("extension.vsixmanifest", manifest)
        z.writestr("extension/package.json", json.dumps(pkg, indent=2))
        z.writestr("extension/extension.js", (SRC / "extension.js").read_text(encoding="utf-8"))
    return dest


def _marker(home: Path) -> Path:
    return home / "vscode-extension.txt"


def installed_version(home: Path) -> str | None:
    try:
        return _marker(home).read_text().strip() or None
    except OSError:
        return None


def install(home: Path, cli: str | None = None, say=lambda m: None) -> bool:
    """Install (or update) the extension in VS Code. False if VS Code or its `code` command isn't found."""
    from .live import vscode_cli

    cli = cli or vscode_cli()
    if not cli:
        say("VS Code not found: the Live code tab will use a simpler check for when you stop editing there.")
        return False
    vsix = build_vsix(home / "vscode" / f"manim2pptx-live-{_package()['version']}.vsix")
    try:
        r = subprocess.run(  # noqa: S603
            [cli, "--install-extension", str(vsix), "--force"], capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.SubprocessError) as e:
        say(f"Could not install the VS Code extension: {e}")
        return False
    if r.returncode != 0:
        say(f"Could not install the VS Code extension: {(r.stderr or r.stdout).strip()[:300]}")
        return False
    _marker(home).write_text(_package()["version"])
    say(f"VS Code extension installed ({EXT_ID} {_package()['version']}).")
    return True


_lock = threading.Lock()


def ensure_in_background(home: Path, wait: float = 0) -> None:
    """Install the extension once per version, in the background; `wait` seconds for it to finish first
    (so VS Code, about to open, starts with it)."""
    if installed_version(home) == _package()["version"] or not _lock.acquire(blocking=False):
        return

    def run():
        try:
            install(home)
        finally:
            _lock.release()

    t = threading.Thread(target=run, name="m2p-vscode-ext", daemon=True)
    t.start()
    if wait:
        t.join(wait)
