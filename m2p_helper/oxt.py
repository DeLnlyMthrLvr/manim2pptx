"""The extension for LibreOffice Impress: builds manim2pptx.oxt (its menu and impress/manim.py) and installs
it with LibreOffice's own tool. Like the PowerPoint manifest, it is made on this computer, because it holds the
helper's address, key and certificate."""

from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from . import __version__
from .icons import CATEGORY_ICON
from .preset_icons import ICONS as PRESET_ICONS

ID = "org.manim2pptx.impress"
FILE = "manim2pptx.oxt"  # LibreOffice knows the extension by its file name too
HERE = Path(__file__).parent
CONTEXT = "com.sun.star.presentation.PresentationDocument"
# label, command, icon
COMMANDS = {
    "live": ("Live code", "showSlide", "live"),
    "gallery": ("Gallery", "showGallery", "gallery"),
    "code": ("From code", "showCode", "code"),
    "edit": ("Edit selected", "editSelected", "edit"),
    "rerender": ("Re-render", "rerenderSelected", "rerender"),
    "deck": ("Animations in deck", "showDeck", "deck"),
    "theme": ("Match deck theme", "matchTheme", "theme"),
    "rerender_all": ("Re-render all", "rerenderAll", "rerender_all"),
    "settings": ("Settings", "showSettings", "settings"),
}
MENU = ("live", None, "gallery", "*subjects", "code", None, "edit", "rerender", "deck", None, "theme", "rerender_all", None, "settings")  # fmt: skip


def _prop(name: str, value: str, kind: str = "xs:string") -> str:
    text = escape(value)
    if name == "Title":
        text = f'<value xml:lang="en-US">{text}</value>'
    else:
        text = f"<value>{text}</value>"
    return f'<prop oor:name="{name}" oor:type="{kind}">{text}</prop>'


def _node(name: str, inner: str) -> str:
    return f'<node oor:name={quoteattr(name)} oor:op="replace">{inner}</node>'


# How the menu reaches manim.py. Normally it is a UNO component. To install one, LibreOffice starts a second
# program, `uno`, which it signs so that macOS (27 at least) kills it when the install comes from a terminal:
# "Launch Constraint Violation" in the crash report, "couldn't connect to pipe" for you. A script needs no second
# program, but on Ubuntu it needs a package that few have. So: a script on a Mac only.
AS_SCRIPT = platform.system() == "Darwin"
MANIFEST = {
    False: ("application/vnd.sun.star.uno-component;type=Python", "manim.py"),
    True: ("application/vnd.sun.star.framework-script", "menu"),
}


def _root() -> bool:
    """As root LibreOffice installs extensions for every user, or not at all."""
    return getattr(os, "geteuid", lambda: 1)() == 0


def command_url(command: str) -> str:
    if AS_SCRIPT:
        place = "share" if _root() else "user"
        return f"vnd.sun.star.script:{FILE}|menu|menu.py$run({command})?language=Python&location={place}:uno_packages"
    return f"service:org.manim2pptx.Commands?{command}"


def _command(command: str) -> str:
    return _prop("URL", command_url(command))


def addons(catalog: dict) -> tuple[str, set[str]]:
    """(Addons.xcu: the menu, the icons it uses)."""
    icons: set[str] = set()

    def entry(n: int, label: str, command: str, icon: str) -> str:
        icons.add(icon)
        image = _prop("ImageIdentifier", f"%origin%/icons/{icon}")
        return _node(f"m{n:03d}", _prop("Title", label) + _command(command) + _prop("Target", "_self") + image)

    def separator(n: int) -> str:
        return _node(f"m{n:03d}", _prop("URL", "private:separator"))

    def subjects(start: int) -> list[str]:
        out = []
        for i, cat in enumerate(catalog["categories"]):
            mine = sorted((p for p in catalog["presets"] if p["category"] == cat), key=lambda p: p["name"])
            if not mine:
                continue
            ico = CATEGORY_ICON.get(cat, "gallery")
            own = [f"p_{p['id']}" if f"p_{p['id']}" in PRESET_ICONS else ico for p in mine]
            items = [entry(k, p["name"], f"p_{p['id']}", o) for k, (p, o) in enumerate(zip(mine, own, strict=True))]
            items += [separator(900), entry(901, "Browse all in the gallery", f"cat{i}", "gallery")]
            sub = f'<node oor:name="Submenu">{"".join(items)}</node>'
            out.append(_node(f"m{start + i:03d}", _prop("Title", cat) + _prop("Target", "_self") + sub))
        return out

    menu = []
    for n, key in enumerate(MENU):
        n = n * 20
        if key is None:
            menu.append(separator(n))
        elif key == "*subjects":
            menu += subjects(n)
        else:
            menu.append(entry(n, *COMMANDS[key]))
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<oor:component-data xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" oor:name="Addons" oor:package="org.openoffice.Office">'
        '<node oor:name="AddonUI"><node oor:name="OfficeMenuBar">'
        + _node(
            "org.manim2pptx.menu",
            _prop("Title", "Manim")
            + _prop("Target", "_self")
            + _prop("Context", CONTEXT)
            + f'<node oor:name="Submenu">{"".join(menu)}</node>',
        )
        + "</node></node></oor:component-data>"
    )
    return xml, icons


def build(out: Path, url: str, key: str, ca: str, catalog: dict) -> Path:
    """Write the .oxt. It holds the helper's key, so only you can read it."""
    from .private import write_private

    xcu, icons = addons(catalog)
    version = __version__.split("+")[0]
    description = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<description xmlns="http://openoffice.org/extensions/description/2006" '
        'xmlns:d="http://openoffice.org/extensions/description/2006" xmlns:l="http://libreoffice.org/extensions/description/2011" xmlns:xlink="http://www.w3.org/1999/xlink">'
        f'<identifier value="{ID}"/><version value="{version}"/><display-name><name lang="en">Manim</name></display-name>'
        '<publisher><name lang="en" xlink:href="https://github.com/DeLnlyMthrLvr/manim2pptx">manim2pptx</name></publisher>'
        '<dependencies><l:LibreOffice-minimal-version value="7.4" d:name="LibreOffice 7.4"/></dependencies></description>'
    )
    kind, code = MANIFEST[AS_SCRIPT]
    files = {
        "META-INF/manifest.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest xmlns:manifest="http://openoffice.org/2001/manifest">'
            f'<manifest:file-entry manifest:media-type="{kind}" manifest:full-path="{code}"/><manifest:file-entry '
            'manifest:media-type="application/vnd.sun.star.configuration-data" manifest:full-path="Addons.xcu"/>'
            "</manifest:manifest>"
        ),
        "description.xml": description,
        "Addons.xcu": xcu,
        "manim.py": (HERE / "impress" / "manim.py").read_text(encoding="utf-8"),
        "menu/menu.py": (HERE / "impress" / "menu.py").read_text(encoding="utf-8"),
        "config.json": json.dumps({"url": url, "key": key, "ca": ca, "version": version}),
    }
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            # without dates, the same content is the same file, and an unchanged extension stays as it is
            z.writestr(zipfile.ZipInfo(name), text, zipfile.ZIP_DEFLATED)
        for icon in sorted(icons):  # LibreOffice adds _16 and _26 for small and large icons
            for size, suffix in ((16, "16"), (32, "26")):
                z.writestr(
                    zipfile.ZipInfo(f"icons/{icon}_{suffix}.png"), (HERE / "icons" / f"{icon}-{size}.png").read_bytes()
                )
    return write_private(out, data.getvalue())


def unopkg() -> str | None:
    """LibreOffice's tool for installing extensions; None if LibreOffice isn't here."""
    system = platform.system()
    if system == "Darwin":
        places = [
            Path(r) / "LibreOffice.app/Contents/MacOS/unopkg" for r in ("/Applications", Path.home() / "Applications")
        ]
    elif system == "Windows":
        roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)")]
        places = [Path(r) / "LibreOffice/program/unopkg.com" for r in roots if r]
    else:
        places = []
    return next((str(p) for p in places if p.exists()), None) or shutil.which("unopkg")


def running() -> bool:
    """Is LibreOffice open? Its extensions can only be replaced while it is closed."""
    try:
        if platform.system() == "Windows":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq soffice.bin", "/NH"], capture_output=True, text=True)
            return "soffice.bin" in out.stdout.lower()
        name = "soffice" if platform.system() == "Darwin" else "soffice.bin"
        return subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0
    except OSError:
        return False


def clean_env() -> dict[str, str]:
    """This program's environment without what belongs to its own Python (conda, pyenv, a virtual environment).
    On Linux, LibreOffice uses the system's Python, and finds that one's folder through the python3 on the PATH: with
    another Python 3.12 first there, it picked the wrong one and crashed."""
    ours = ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX")
    env = {k: v for k, v in os.environ.items() if k not in ours}
    if platform.system() == "Linux":
        env["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    return env


def _run(tool: str, *args: str) -> subprocess.CompletedProcess:
    profile = os.environ.get("M2P_LO_PROFILE")  # the tests use a LibreOffice profile of their own
    where = [f"-env:UserInstallation={Path(profile).as_uri()}"] if profile else []
    if _root():
        args = (args[0], "--shared", *args[1:])
    return subprocess.run([tool, *args, *where], capture_output=True, text=True, timeout=300, env=clean_env())


def installed(tool: str) -> str | None:
    """The version LibreOffice has; None if none."""
    r = _run(tool, "list", ID)
    m = re.search(r"Version: (\S+)", r.stdout)
    return m.group(1) if r.returncode == 0 and m else None


def install(oxt: Path, tool: str) -> str:
    """Install or replace it; returns what went wrong, "" if nothing did."""
    r = _run(tool, "add", "--force", "--suppress-license", str(oxt))
    return "" if r.returncode == 0 else (r.stderr or r.stdout).strip()


def remove(tool: str):
    _run(tool, "remove", ID)
