"""The LibreOffice side of the helper: the connection to the extension, the extension file, and keeping it
installed. (test_impress.mjs runs all of it with a real LibreOffice.)"""

import threading
import time
import zipfile

import pytest
from lxml import etree

import m2p_presets
from m2p_helper import cli, oxt
from m2p_helper.bridge import Bridge, BridgeError
from m2p_helper.icons import CATEGORY_ICON
from m2p_helper.theme import make_theme

CATALOG = {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()}


def extension(bridge, answers):
    """A stand-in for LibreOffice: answers as many requests as there are answers."""

    def work():
        for answer in answers:
            job = bridge.next(timeout=5)
            result, error = answer(job)
            bridge.done(job["id"], result, error)

    threading.Thread(target=work, daemon=True).start()
    for _ in range(100):
        if bridge.extension.open:
            return
        time.sleep(0.01)


def test_requests_reach_impress_and_come_back():
    b = Bridge()
    with pytest.raises(BridgeError, match="not connected"):
        b.call("deck", {})
    extension(b, [lambda j: ([j["op"], j["args"]], None), lambda j: (None, "No such slide.")])
    assert b.call("delete", {"ids": ["s1"]}) == ["delete", {"ids": ["s1"]}]
    with pytest.raises(BridgeError, match="No such slide"):
        b.call("select", {})


def test_a_closed_window_gets_nothing():
    """A connection whose other end is gone must not take what is meant for the next one."""
    b = Bridge()
    alive = [True]
    got = []
    dead = threading.Thread(target=lambda: got.append(b.events(lambda: alive[0], timeout=20)), daemon=True)
    dead.start()
    time.sleep(0.1)
    assert b.panel.open
    alive[0] = False
    assert not b.panel.open
    assert b.command("p_determinant") is False  # so the menu opens a new panel, which finds the command waiting
    dead.join(3)
    assert got == [{}] and b.events(timeout=1) == {"command": "p_determinant"}


def test_extension_file(tmp_path, monkeypatch):
    monkeypatch.setattr(oxt, "AS_SCRIPT", False)
    made = oxt.build(tmp_path / "a.oxt", "https://localhost:8765", "secret", "CA", CATALOG)
    again = oxt.build(tmp_path / "b.oxt", "https://localhost:8765", "secret", "CA", CATALOG)
    assert made.read_bytes() == again.read_bytes()  # so an unchanged extension isn't installed again
    assert made.stat().st_mode & 0o77 == 0  # it holds the helper's key
    with zipfile.ZipFile(made) as z:
        names = set(z.namelist())
        menu = etree.fromstring(z.read("Addons.xcu"))
        etree.fromstring(z.read("description.xml"))
        compile(z.read("manim.py"), "manim.py", "exec")
    urls = menu.xpath("//prop[@*='URL']/value/text()")
    commands = {u.split("?")[1] for u in urls if u.startswith("service:")}
    assert {f"p_{p['id']}" for p in CATALOG["presets"]} <= commands
    assert {"showGallery", "showSlide", "showCode", "showDeck", "editSelected", "rerenderAll"} <= commands
    for icon in menu.xpath("//prop[@*='ImageIdentifier']/value/text()"):
        assert {f"{icon.replace('%origin%/', '')}_{size}.png" for size in (16, 26)} <= names
    assert len(CATEGORY_ICON) >= len(CATALOG["categories"])


def test_on_a_mac_the_menu_is_a_script(tmp_path, monkeypatch):
    """There the program that LibreOffice starts to install a component may never answer."""
    monkeypatch.setattr(oxt, "AS_SCRIPT", True)
    with zipfile.ZipFile(oxt.build(tmp_path / oxt.FILE, "http://localhost:1", "k", "", CATALOG)) as z:
        manifest = z.read("META-INF/manifest.xml").decode()
        assert "uno-component" not in manifest and 'full-path="menu"' in manifest
        assert "menu/menu.py" in z.namelist() and b"service:" not in z.read("Addons.xcu")
    assert oxt.command_url("cat0").startswith(f"vnd.sun.star.script:{oxt.FILE}|menu|menu.py$run(cat0)?")
    assert cli.EXTENSION.name == oxt.FILE  # LibreOffice finds the script by it


def test_libreoffice_gets_the_system_python(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    monkeypatch.setenv("PATH", "/home/me/conda/bin:/usr/bin")
    monkeypatch.setattr(oxt.platform, "system", lambda: "Linux")
    env = oxt.clean_env()
    assert "PYTHONPATH" not in env and "conda" not in env["PATH"] and "/usr/bin" in env["PATH"]


@pytest.fixture
def office(monkeypatch, tmp_path):
    """LibreOffice as update_impress sees it."""
    seen = {"installs": 0, "open": False, "version": None}

    def install(path, tool):
        seen["installs"] += 1
        seen["version"] = "1"
        return ""

    for name, fn in {
        "unopkg": lambda: "unopkg",
        "installed": lambda tool: seen["version"],
        "running": lambda: seen["open"],
        "install": install,
    }.items():
        monkeypatch.setattr(oxt, name, fn)
    for name in ("CONF", "STATE", "EXTENSION", "CERTS"):
        monkeypatch.setattr(cli, name, tmp_path / {"CONF": "", "STATE": "s.json", "EXTENSION": "x.oxt"}.get(name, name))
    return seen


def test_menu_is_installed_only_when_it_changed(office, monkeypatch, capsys):
    assert cli.update_impress(8765, wait=False) and office["installs"] == 1
    assert cli.update_impress(8765, wait=False) and office["installs"] == 1
    office["open"] = True
    assert cli.update_impress(9999, wait=False) is False and office["installs"] == 1  # changed, but it is open
    assert "with LibreOffice closed" in capsys.readouterr().out
    threading.Timer(0.5, lambda: office.update(open=False)).start()
    assert cli.update_impress(9999, wait=True) and office["installs"] == 2  # waited until it was closed
    monkeypatch.setattr(oxt, "unopkg", lambda: None)
    assert cli.update_impress(1, wait=False) is False


def test_look_is_readable():
    dark = make_theme("102030", None, [], "A", "B")
    assert dark["text"] == "#FFFFFF" and len(dark["accents"]) == 6
    same = make_theme("FFFFFF", "FFFFFF", ["FEFEFE"], "A", "B")
    assert same["text"] == "#1F2328" and same["accents"] != ["#FEFEFE"]
