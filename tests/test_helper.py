"""Helper tests: presets, engine errors, manifest/ribbon consistency, certificates, theme reading."""

import io
import re
import ssl
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import m2p_presets  # noqa: E402
from m2p_helper import engine  # noqa: E402
from m2p_helper.manifest import build_manifest  # noqa: E402

WEB = ROOT / "m2p_helper" / "web"


def _run(spec):
    return engine.run(spec, lambda *a: None)


def test_catalog_is_complete():
    cat = m2p_presets.catalog()
    assert len(cat) >= 36
    assert {p["category"] for p in cat} <= set(m2p_presets.CATEGORIES)
    for p in cat:
        assert p["name"] and p["description"] and p["schema"]


@pytest.mark.parametrize("pid", ["function_plot", "write_equation", "vector_addition"])
def test_preset_compiles_with_metadata(pid):
    from pptx import Presentation

    out = _run(
        {
            "kind": "preset",
            "preset": pid,
            "values": {"title": "T"},
            "theme": {"name": "light"},
            "options": {"preview": "still"},
        }
    )
    assert out["still"].startswith("data:image/png")
    import base64

    prs = Presentation(io.BytesIO(base64.b64decode(out["pptx_b64"])))
    assert len(prs.slides) == out["report"]["slides"] >= 1
    tags = [r.target_part.blob for r in prs.slides[0].part.rels.values() if r.reltype.endswith("/tags")]
    assert any(b"M2P_PRESET" in t and pid.encode() in t for t in tags)


def test_bad_expression_points_at_field():
    with pytest.raises(engine.JobError) as e:
        _run({"kind": "preset", "preset": "function_plot", "values": {"f": "sin(x"}, "options": {"preview": "still"}})
    assert e.value.field == "f"


def test_code_error_names_line():
    src = "from manim import *\nclass S(Scene):\n    def construct(self):\n        self.play(Create(Circl()))\n"
    with pytest.raises(engine.JobError) as e:
        _run({"kind": "code", "source": src, "options": {"preview": "still", "compile": False}})
    assert "line 4" in str(e.value) and "NameError" in str(e.value)


def test_latex_error_is_readable():
    src = (
        "from manim import *\nclass S(Scene):\n    def construct(self):\n        self.add(MathTex(r'\\fracc{1}{2}'))\n"
    )
    with pytest.raises(engine.JobError) as e:
        _run({"kind": "code", "source": src, "options": {"preview": "still", "compile": False}})
    assert "unknown command \\fracc" in str(e.value)


def test_manifest_matches_task_pane_commands():
    cat = m2p_presets.catalog()
    xml = build_manifest("https://localhost:8765", {"categories": m2p_presets.CATEGORIES, "presets": cat})
    from lxml import etree

    root = etree.fromstring(xml.encode())
    defined = {e.get("id") for e in root.iter() if e.get("DefaultValue") is not None and e.get("id")}
    used = {e.get("resid") for e in root.iter() if e.get("resid")}
    assert used <= defined
    assert all(len(r) <= 32 for r in defined)
    for g in root.iter("{http://schemas.microsoft.com/office/taskpaneappversionoverrides}Group"):
        assert len(g.findall("{http://schemas.microsoft.com/office/taskpaneappversionoverrides}Control")) <= 6
    fns = set(re.findall(r"<FunctionName>(\w+)</FunctionName>", xml))
    app = (WEB / "app.js").read_text()
    fixed = set(re.findall(r'assoc\("(\w+)"', app))
    for f in fns:
        assert f in fixed or re.fullmatch(r"cat\d+", f) or (f.startswith("p_") and f[2:] in {p["id"] for p in cat}), f
    for p in cat:
        assert f"p_{p['id']}" in fns


def test_icons_exist_for_manifest():
    xml = build_manifest(
        "https://localhost:8765", {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()}
    )
    for name in set(re.findall(r"/icons/([\w-]+\.png)", xml)):
        assert (ROOT / "m2p_helper" / "icons" / name).exists(), name


def test_certificates(tmp_path):
    from m2p_helper import certs

    p = certs.ensure(tmp_path)
    assert certs.days_left(p["cert"]) > 800
    ctx = ssl.create_default_context(cafile=str(p["ca"]))
    ctx.load_cert_chain(p["cert"], p["key"])  # key matches cert
    ca_before = p["ca"].read_bytes()
    certs.ensure(tmp_path)  # renewing keeps the same authority
    assert p["ca"].read_bytes() == ca_before


def test_read_theme_default_template():
    from pptx import Presentation

    from m2p_helper.theme import read_theme

    buf = io.BytesIO()
    Presentation().save(buf)
    t = read_theme(buf.getvalue())
    assert t["slide"] == {"w": 9144000, "h": 6858000}
    assert t["theme"]["background"].upper() == "#FFFFFF" and len(t["theme"]["accents"]) == 6


def test_every_preset_turns_into_code():
    from m2p_helper.sources import preset_source, scene_source

    for pid, cls in m2p_presets.REGISTRY.items():
        values = {p.name: p.default for p in cls.full_schema()}
        compile(scene_source(m2p_presets, pid, values)["source"], pid, "exec")
        compile(preset_source(m2p_presets, pid), pid, "exec")


def test_scene_code_renders_with_its_values():
    from m2p_helper.sources import scene_source

    # compare_functions imports relatively inside build(): the code must still run on its own
    r = scene_source(m2p_presets, "compare_functions", {"title": "Slide title", "speed": 2})
    assert "'speed': 2.0" in r["source"]  # typed by the schema, not as JSON left it
    out = _run({"kind": "code", "source": r["source"], "scene": r["scene"], "options": {"preview": "still"}})
    assert out["values"]["title"] == "Slide title"
    assert out["report"]["slides"] >= 1


def test_slides_point_at_their_code_line():
    import base64

    from pptx import Presentation

    from m2p_helper.sources import scene_source

    out = _run(
        {"kind": "preset", "preset": "riemann_sum", "values": {"counts": [2, 6]}, "options": {"preview": "none"}}
    )
    source = scene_source(m2p_presets, "riemann_sum", out["values"])["source"].splitlines()
    prs = Presentation(io.BytesIO(base64.b64decode(out["pptx_b64"])))
    lines = []
    for slide in prs.slides:
        for r in slide.part.rels.values():
            if r.reltype.endswith("/tags"):
                m = re.search(rb'name="M2P_LINE" val="(\d+)"', r.target_part.blob)
                if m:
                    lines.append(int(m.group(1)))
    assert lines, "no slide carries M2P_LINE"
    assert all("self.play(" in source[n - 1] for n in lines)  # the panel's code and the slides agree


def test_live_folder(tmp_path):
    import json

    from m2p_helper.live import Live

    live = Live(tmp_path / "live")
    talk = live.deck("abc123", "Thesis talk")
    f = talk.write("Unit circle", "abc123xyz", "print(1)\n")
    assert f == tmp_path / "live/thesis_talk_abc123/unit_circle_abc123xy.py" and f.read_text() == "print(1)\n"
    assert live.deck("abc123", "Renamed talk").root == talk.root  # found by its id
    assert live.deck("zzz999", "Other talk").root != talk.root  # each presentation has its own folder
    st = talk.state(f)
    assert st["source"] == "print(1)\n" and st["mtime"] > 0
    ws = talk.root / ".vscode/settings.json"
    assert json.loads(ws.read_text())["python.defaultInterpreterPath"] == sys.executable
    assert (talk.root / "CLAUDE.md").exists()
    ws.write_text('{"python.defaultInterpreterPath": "/mine"}')
    talk.ensure()  # never overwrites your own settings
    assert "/mine" in ws.read_text()
    (tmp_path / "live/loose.py").write_text("x")
    for bad in ("../x.py", "/etc/passwd", "thesis_talk_abc123/notes.txt", "loose.py", ".open/x.py", "a/b/c.py"):
        with pytest.raises(ValueError):
            live.resolve(bad)
    folder, p = live.resolve("thesis_talk_abc123/" + f.name)
    assert p == f.resolve() and folder.root == f.parent and live.rel(f) == "thesis_talk_abc123/" + f.name


def test_install_detection():
    from m2p_helper import install

    assert install.parse_direct_url(None) == (False, None)
    assert install.parse_direct_url('{"url": "https://example.com/x.whl"}') == (False, None)
    frozen = '{"dir_info": {}, "url": "file:///Users/me/manim2pptx"}'
    assert install.parse_direct_url(frozen) == (False, Path("/Users/me/manim2pptx"))
    editable = '{"dir_info": {"editable": true}, "url": "file:///Users/me/manim2pptx"}'
    assert install.parse_direct_url(editable) == (True, Path("/Users/me/manim2pptx"))
    win = '{"dir_info": {}, "url": "file:///C:/Users/me/manim2pptx"}'
    assert str(install.parse_direct_url(win)[1]).replace("\\", "/") == "C:/Users/me/manim2pptx"
    i = install.info()  # the tests run straight from the checkout: never "frozen"
    assert i["version"] and not i["frozen"]
    assert i["version"] in install.describe(i)


def test_one_version_everywhere():
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+

    from m2p_helper import __version__, engine

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "version" in project.get("dynamic", []) and "version" not in project  # read from m2p_helper
    assert __version__ == engine.ENGINE_VERSION


SCENE_WITH_HELPER = """from manim import *
from helperx import big_dot


class UsesHelper(Scene):
    def construct(self):
        self.play(FadeIn(big_dot()))
"""
HELPER = "from manim import Dot\n\n\ndef big_dot():\n    return Dot(radius=0.5)\n"


def _tag(pptx_b64, name):
    import base64

    from pptx import Presentation

    prs = Presentation(io.BytesIO(base64.b64decode(pptx_b64)))
    for r in prs.slides[0].part.rels.values():
        if r.reltype.endswith("/tags"):
            m = re.search(rf'name="{name}" val="([^"]*)"'.encode(), r.target_part.blob)
            if m:
                return m.group(1).decode()
    return None


def test_local_helper_modules_travel_with_the_slides(tmp_path):
    import base64
    import gzip
    import json

    from manim2pptx.deps import local_dependencies

    (tmp_path / "helperx.py").write_text(HELPER)
    (tmp_path / "scene.py").write_text(SCENE_WITH_HELPER)
    assert local_dependencies(SCENE_WITH_HELPER, [tmp_path]) == {"helperx": HELPER}
    assert local_dependencies("import numpy\nfrom manim import *", [tmp_path]) == {}  # installed: never stored

    # compiled with the helper next to it: the helper is stored in the deck
    sys.path.insert(0, str(tmp_path))
    try:
        out = _run(
            {"kind": "code", "source": SCENE_WITH_HELPER, "deps": {"helperx": HELPER}, "options": {"preview": "none"}}
        )
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("helperx", None)
    stored = json.loads(gzip.decompress(base64.b64decode(_tag(out["pptx_b64"], "M2P_DEPS_GZ_B64"))))
    assert stored == {"helperx": HELPER}

    # re-rendered elsewhere from what the slides hold: works without the file on disk
    again = _run(
        {"kind": "code", "source": SCENE_WITH_HELPER, "deps": stored, "options": {"preview": "still", "compile": False}}
    )
    assert again["still"]

    # without it, the error says what is missing and where to put it
    with pytest.raises(engine.JobError) as e:
        _run({"kind": "code", "source": SCENE_WITH_HELPER, "options": {"preview": "still", "compile": False}})
    assert "imports 'helperx'" in str(e.value) and str(engine.LIB_DIR) in str(e.value)


def test_library_folder(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    monkeypatch.setattr(engine, "LIB_DIR", lib)
    spec = {"kind": "code", "source": SCENE_WITH_HELPER, "options": {"preview": "none"}}
    (lib / "helperx.py").write_text(HELPER)
    k1 = engine.cache_key(spec)
    out = _run(spec)
    assert _tag(out["pptx_b64"], "M2P_DEPS_GZ_B64")  # the library helper is stored with the slides too
    (lib / "helperx.py").write_text(HELPER.replace("0.5", "0.6"))
    assert engine.cache_key(spec) != k1  # editing a library helper is a new render, not a cache hit


def test_missing_picture_is_named():
    src = 'from manim import *\n\n\nclass Pic(Scene):\n    def construct(self):\n        self.add(ImageMobject("/no/such/figure.png"))\n'
    with pytest.raises(engine.JobError) as e:
        _run({"kind": "code", "source": src, "options": {"preview": "still", "compile": False}})
    assert "figure.png" in str(e.value)


PIC_HELPER = """import os

from manim import ImageMobject

HERE = os.path.dirname(os.path.abspath(__file__))


def picture():
    return ImageMobject(os.path.join(HERE, "figs", "dot.png")).set_height(2)
"""
PIC_SCENE = """from manim import *
from pichelper import picture


class ShowsPicture(Scene):
    def construct(self):
        self.play(FadeIn(picture()))
"""


def _tags_of(pptx: Path) -> dict:
    import zipfile

    from lxml import etree

    z = zipfile.ZipFile(pptx)
    out = {}
    for n in z.namelist():
        if re.fullmatch(r"ppt/tags/tag\d+\.xml", n):
            for t in etree.fromstring(z.read(n)).iter(
                "{http://schemas.openxmlformats.org/presentationml/2006/main}tag"
            ):
                out[t.get("name")] = t.get("val")
    return out


def test_data_files_travel_and_old_decks_repair(tmp_path, monkeypatch):
    import base64
    import gzip
    import json
    import zipfile

    from PIL import Image

    from m2p_helper.repair import repair

    src = tmp_path / "src"
    (src / "figs").mkdir(parents=True)
    Image.new("RGB", (8, 8), (200, 40, 40)).save(src / "figs/dot.png")
    (src / "pichelper.py").write_text(PIC_HELPER)
    monkeypatch.setattr(engine, "LIB_DIR", src)  # first render: the helper and its picture come from a folder
    out = _run({"kind": "code", "source": PIC_SCENE, "options": {"preview": "none"}})
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(base64.b64decode(out["pptx_b64"]))
    tags = _tags_of(deck)
    files = json.loads(gzip.decompress(base64.b64decode(tags["M2P_FILES_GZ_B64"])))
    deps = json.loads(gzip.decompress(base64.b64decode(tags["M2P_DEPS_GZ_B64"])))
    assert list(files) == ["figs/dot.png"] and list(deps) == ["pichelper"]

    # the folder is gone: the deck alone re-renders
    monkeypatch.setattr(engine, "LIB_DIR", tmp_path / "empty")
    again = _run(
        {
            "kind": "code",
            "source": PIC_SCENE,
            "deps": deps,
            "files": files,
            "options": {"preview": "still", "compile": False},
        }
    )
    assert again["still"]

    # an old deck lacks both; repair restores them from a folder
    old = tmp_path / "old.pptx"
    with zipfile.ZipFile(deck) as zin, zipfile.ZipFile(old, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if re.fullmatch(r"ppt/tags/tag\d+\.xml", item.filename):
                data = re.sub(rb'<p:tag name="M2P_(DEPS|FILES)_GZ_B64" val="[^"]*"/>', b"", data)
            zout.writestr(item, data)
    assert "M2P_DEPS_GZ_B64" not in _tags_of(old)
    report = repair(old, [src], tmp_path / "fixed.pptx", say=lambda *a: None)
    assert report["repaired"] == 1 and report["failed"] == 0
    fixed = _tags_of(tmp_path / "fixed.pptx")
    assert fixed["M2P_DEPS_GZ_B64"] == tags["M2P_DEPS_GZ_B64"] and fixed["M2P_FILES_GZ_B64"] == tags["M2P_FILES_GZ_B64"]
    light = repair(old, [src], tmp_path / "light.pptx", say=lambda *a: None, files=False)
    assert light["repaired"] == 1 and "M2P_FILES_GZ_B64" not in _tags_of(tmp_path / "light.pptx")


def _tag_parts(pptx: Path) -> list[dict]:
    import zipfile

    from lxml import etree

    z = zipfile.ZipFile(pptx)
    ns = "{http://schemas.openxmlformats.org/presentationml/2006/main}tag"
    return [
        {t.get("name"): t.get("val") for t in etree.fromstring(z.read(n)).iter(ns)}
        for n in sorted(z.namelist())
        if re.fullmatch(r"ppt/tags/tag\d+\.xml", n)
    ]


@pytest.mark.parametrize("kind", ["code", "preset"])
def test_repair_adds_each_slides_line(tmp_path, kind):
    """Decks made before 0.3.0 have no M2P_LINE, so Live code showed the whole file; repair puts it back."""
    import base64
    import zipfile

    from m2p_helper.repair import repair

    spec = (
        {"kind": "code", "source": LINES_SCENE, "options": {"preview": "none"}}
        if kind == "code"
        else {"kind": "preset", "preset": "riemann_sum", "values": {}, "options": {"preview": "none"}}
    )
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(base64.b64decode(_run(spec)["pptx_b64"]))
    want = [(p.get("M2P_PLAY"), p.get("M2P_LINE")) for p in _tag_parts(deck)]
    assert any(line for _, line in want)
    old = tmp_path / "old.pptx"
    with zipfile.ZipFile(deck) as zin, zipfile.ZipFile(old, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, re.sub(rb'<p:tag name="M2P_LINE" val="[^"]*"/>', b"", zin.read(item.filename)))
    assert not any(p.get("M2P_LINE") for p in _tag_parts(old))
    report = repair(old, [], tmp_path / "fixed.pptx", say=lambda *a: None)
    assert report == {"repaired": 1, "unchanged": 0, "failed": 0, "skipped": 0}
    assert [(p.get("M2P_PLAY"), p.get("M2P_LINE")) for p in _tag_parts(tmp_path / "fixed.pptx")] == want
    again = repair(tmp_path / "fixed.pptx", [], tmp_path / "again.pptx", say=lambda *a: None)
    assert again["unchanged"] == 1 and again["repaired"] == 0


LINES_SCENE = """from manim import *


class TwoSteps(Scene):
    def construct(self):
        d = Dot()
        self.play(FadeIn(d))
        self.next_slide()
        self.play(d.animate.shift(RIGHT))
"""


def test_jobs_report_lines_and_progress():
    seen = []
    out = engine.run(
        {"kind": "code", "source": LINES_SCENE, "options": {"preview": "none"}}, lambda s, f=None: seen.append(s)
    )
    assert out["lines"][:1] == [7] and 9 in out["lines"]
    assert "recording:1" in seen and any(s.startswith("compiling:") for s in seen)


def test_helper_keeps_answering_with_an_idle_connection(tmp_path):
    """One connection that opens and never speaks must not freeze the helper (it did the TLS handshake
    inside accept(), on the one thread that serves everyone)."""
    import contextlib
    import socket
    import ssl
    import threading
    import time
    import urllib.error
    import urllib.request

    from m2p_helper import certs, server

    paths = certs.ensure(tmp_path / "certs")
    port = 8791
    ready = threading.Event()
    threading.Thread(
        target=server.serve,
        kwargs={"port": port, "workers": 1, "cert": paths["cert"], "key": paths["key"], "ready_event": ready},
        daemon=True,
    ).start()
    assert ready.wait(30)
    ctx = ssl.create_default_context(cafile=str(paths["ca"]))

    def ask() -> float:
        t = time.time()
        with contextlib.suppress(urllib.error.HTTPError):  # no token: still an answer
            urllib.request.urlopen(f"https://localhost:{port}/api/health", context=ctx, timeout=5).read()
        return time.time() - t

    assert ask() < 3
    idle = socket.create_connection(("127.0.0.1", port))
    try:
        time.sleep(0.3)
        assert ask() < 3
    finally:
        idle.close()
        server.Handler.H.jobs.shutdown()


def test_vscode_extension_package(tmp_path):
    import json
    import zipfile

    from lxml import etree

    from m2p_helper import __version__
    from m2p_helper.vscode_ext import build_vsix

    z = zipfile.ZipFile(build_vsix(tmp_path / "ext.vsix"))
    assert sorted(z.namelist()) == sorted(
        ["[Content_Types].xml", "extension.vsixmanifest", "extension/package.json", "extension/extension.js"]
    )
    pkg = json.loads(z.read("extension/package.json"))
    ident = etree.fromstring(z.read("extension.vsixmanifest")).find(".//{*}Identity")
    assert pkg["version"] == ident.get("Version") == __version__.split("+")[0]
    assert (ident.get("Publisher"), ident.get("Id")) == (pkg["publisher"], pkg["name"])


def test_editor_open_from_extension_heartbeats(tmp_path):
    import json
    import os
    import time

    from m2p_helper.live import Live

    live = Live(tmp_path / "live")
    d = live.deck("d1", "Talk")
    d.ensure()
    a, c = d.root / "a.py", d.root / "c.py"
    assert live.editor_open(a) is None  # no extension: can't tell
    beats = tmp_path / "live" / ".open"
    beats.mkdir()
    assert live.editor_open(a) is False  # extension, no VS Code window
    (beats / "1.json").write_text(json.dumps({"t": 0, "open": ["talk_d1/a.py"]}))
    (beats / "2.json").write_text(json.dumps({"t": 0, "open": ["other_d2/c.py"]}))
    assert live.editor_open(a) is True and live.editor_open(c) is False  # same name, another presentation
    old = time.time() - 30
    os.utime(beats / "1.json", (old, old))  # that window closed (or VS Code quit) without saying so
    assert live.editor_open(a) is False


def test_ribbon_refresh_clears_cache_and_keeps_other_addins(tmp_path, monkeypatch):
    from m2p_helper import ribbon

    cont = tmp_path / "Containers"
    wef = cont / "com.microsoft.Powerpoint/Data/Documents/wef"
    cache = cont / "com.microsoft.Powerpoint/Data/Library/Application Support/Microsoft/Office/16.0/Wef"
    for d in (wef, cache / "abc"):
        d.mkdir(parents=True)
    (wef / "someone_else.xml").write_text("<OfficeApp/>")
    (wef / ribbon.OURS).write_text("old tab")
    (cache / "abc" / "manifest.cached").write_text("old tab")
    monkeypatch.setattr(ribbon, "OS", "mac")
    monkeypatch.setattr(ribbon, "CONTAINERS", cont)
    monkeypatch.setattr(ribbon, "MAC_WEF", wef)
    manifest = tmp_path / "manifest.xml"
    manifest.write_text("new tab")
    home = tmp_path / "home"
    home.mkdir()
    said = []

    monkeypatch.setattr(ribbon, "powerpoint_running", lambda: True)
    assert ribbon.refresh(manifest, home, say=said.append) is False  # never while PowerPoint is open
    assert (cache / "abc").exists() and "Quit PowerPoint" in said[-1]

    monkeypatch.setattr(ribbon, "powerpoint_running", lambda: False)
    assert ribbon.refresh(manifest, home, say=said.append) is True
    assert not any(cache.iterdir())
    assert (wef / "someone_else.xml").read_text() == "<OfficeApp/>" and (wef / ribbon.OURS).read_text() == "new tab"
    (cache / "x").mkdir()
    assert ribbon.refresh(manifest, home, say=said.append) and (cache / "x").exists()  # unchanged: left alone


def test_ribbon_watch_waits_for_powerpoint_to_close(tmp_path, monkeypatch):
    """After an update, the helper refreshes the tab by itself once PowerPoint is closed."""
    from m2p_helper import ribbon

    cont = tmp_path / "Containers"
    wef = cont / "com.microsoft.Powerpoint/Data/Documents/wef"
    wef.mkdir(parents=True)
    monkeypatch.setattr(ribbon, "OS", "mac")
    monkeypatch.setattr(ribbon, "CONTAINERS", cont)
    monkeypatch.setattr(ribbon, "MAC_WEF", wef)
    manifest = tmp_path / "manifest.xml"
    manifest.write_text("new tab")
    running = [True]
    monkeypatch.setattr(ribbon, "powerpoint_running", lambda: running[0])
    w = ribbon.Watch(manifest, tmp_path, lambda: True)
    assert w.check() is False and w.state == "waiting"
    running[0] = False
    w.check()
    assert w.state == "current" and (wef / ribbon.OURS).read_text() == "new tab"
    assert not ribbon.changed(manifest, tmp_path)
    assert ribbon.Watch(manifest, tmp_path, lambda: False).check() is False  # never registered: nothing to do


def test_every_preset_has_its_own_menu_icon():
    import m2p_presets
    from m2p_helper.icons import MENU_SIZES, OUT
    from m2p_helper.preset_icons import ICONS

    ids = {p["id"] for p in m2p_presets.catalog() if not p.get("user")}
    assert {f"p_{i}" for i in ids} <= set(ICONS)
    for name in ICONS:
        for n in MENU_SIZES:
            assert (OUT / f"{name}-{n}.png").exists(), f"{name}-{n}.png: run python -m m2p_helper.icons"


def test_helper_knows_when_the_clone_moved_on(tmp_path):
    from m2p_helper.server import _behind

    git = tmp_path / ".git"
    (git / "refs/heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs/heads/main").write_text("aaaaaaa1111\n")
    inst = {"source": str(tmp_path), "commit": "aaaaaaa"}
    assert _behind(inst) is False
    (git / "refs/heads/main").write_text("bbbbbbb2222\n")  # git pull, helper not restarted
    assert _behind(inst) is True
    assert _behind({"source": None, "commit": None}) is False  # not a clone: nothing to compare


def test_menu_items_are_menu_sized_on_mac():
    # PowerPoint for Mac draws a menu item's 80 px picture at one point per pixel: menu items get a 32 px,
    # 144 dpi picture there (16 pt), ribbon buttons keep their 80 px one
    import io
    import re

    from lxml import etree
    from PIL import Image

    from m2p_helper.icons import render_menu
    from m2p_helper.manifest import build_manifest

    xml = build_manifest(
        "https://localhost:8765", {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()}
    )
    root = etree.fromstring(xml.encode())
    urls = {i.get("id"): i.get("DefaultValue") for i in root.iter("{*}Image") if i.get("DefaultValue")}
    big = lambda el: urls[el.find("{*}Icon/{*}Image[@size='80']").get("resid")]  # noqa: E731
    items = list(root.iter("{*}Item"))
    buttons = [
        el for el in root.iter("{*}Control") if el.get("{http://www.w3.org/2001/XMLSchema-instance}type") == "Button"
    ]
    assert items and all(big(el).endswith("-menu.png") for el in items)
    assert buttons and all(re.search(r"-80\.png$", big(el)) for el in buttons)
    img = Image.open(io.BytesIO(render_menu("functions")))
    assert img.size == (32, 32) and round(img.info["dpi"][0]) == 144


def test_restart_pulls_new_code_only_when_there_is_some(tmp_path):
    import subprocess

    from m2p_helper import cli

    def git(*a, cwd):
        subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)

    origin, clone = tmp_path / "origin", tmp_path / "clone"
    origin.mkdir()
    git("init", "-q", "-b", "main", cwd=origin)
    git("-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "one", cwd=origin)
    git("clone", "-q", str(origin), str(clone), cwd=tmp_path)
    assert cli._pull(str(clone)) is False  # already current
    git("-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "two", cwd=origin)
    assert cli._pull(str(clone)) is True  # new code came
    git("checkout", "-q", "-b", "mine", cwd=clone)  # a branch with no upstream: carry on with the code on disk
    assert cli._pull(str(clone)) is None


def test_restart_waits_for_powerpoint_then_refreshes_the_ribbon(tmp_path, monkeypatch):
    from m2p_helper import cli, ribbon

    monkeypatch.setattr(cli, "OS", "mac")
    monkeypatch.setattr(ribbon, "changed", lambda m, h: True)
    running = iter([True, True, True, False, False])
    monkeypatch.setattr(ribbon, "powerpoint_running", lambda: next(running))
    done, said = [], []
    monkeypatch.setattr(ribbon, "refresh", lambda m, h, say=print, force=False: done.append("refresh") or True)
    monkeypatch.setattr(cli, "_open_powerpoint", lambda: done.append("open"))
    monkeypatch.setattr(cli, "say", said.append)
    monkeypatch.setattr("time.sleep", lambda s: None)
    cli._refresh_ribbon(tmp_path / "manifest.xml", wait=True)
    assert done == ["refresh", "open"] and "Quit PowerPoint" in said[0]  # refreshed once it closed, then reopened

    done.clear()
    monkeypatch.setattr(ribbon, "powerpoint_running", lambda: True)
    cli._refresh_ribbon(tmp_path / "manifest.xml", wait=False)  # no terminal to wait in: leave it to the helper
    assert done == [] and "helper refreshes it" in said[-1]


def test_determinant_morphs_point_by_point(tmp_path):
    # the square, the arrows and the grid used to change box (and path grid) between the slides Morph pairs,
    # so PowerPoint stretched pictures of them (blurry zoom) instead of morphing them into the parallelogram
    import base64

    from test_pipeline import cut_short, morph_grid_changes

    out = _run(
        {
            "kind": "preset",
            "preset": "determinant",
            "values": {},
            "theme": {"name": "dark"},
            "options": {"preview": "none"},
        }
    )
    deck = tmp_path / "det.pptx"
    deck.write_bytes(base64.b64decode(out["pptx_b64"]))
    assert morph_grid_changes(deck) == []
    assert cut_short(deck) == []


def test_ribbon_failure_clears_once_the_tab_is_current(tmp_path):
    # the helper may fail to refresh the tab (macOS blocks it); `m2p restart` then does it from a terminal,
    # and the side panel must stop reporting the old failure
    from m2p_helper import ribbon

    manifest = tmp_path / "manifest.xml"
    manifest.write_text("<new/>")
    w = ribbon.Watch(manifest, tmp_path, lambda: True)
    w.state, w.message = "failed", "Operation not permitted"
    assert w.status()["state"] == "failed"  # still the old tab
    (tmp_path / "ribbon-shown.xml").write_text("<new/>")  # refreshed from a terminal
    assert w.status() == {"state": "current", "message": ""}
