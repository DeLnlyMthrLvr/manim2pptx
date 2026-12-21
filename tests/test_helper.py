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

    from m2p_helper.live import LiveFolder

    live = LiveFolder(tmp_path / "live")
    f = live.write("Unit circle", "abc123xyz", "print(1)\n")
    assert f.name == "unit_circle_abc123xy.py" and f.read_text() == "print(1)\n"
    st = live.state(f)
    assert st["source"] == "print(1)\n" and st["mtime"] > 0
    settings = json.loads((tmp_path / "live/.vscode/settings.json").read_text())
    assert settings["python.defaultInterpreterPath"] == sys.executable
    assert (tmp_path / "live/CLAUDE.md").exists()
    (tmp_path / "live/.vscode/settings.json").write_text('{"python.defaultInterpreterPath": "/mine"}')
    live.ensure()  # never overwrites your own settings
    assert "/mine" in (tmp_path / "live/.vscode/settings.json").read_text()
    for bad in ("../x.py", "/etc/passwd", "notes.txt"):
        with pytest.raises(ValueError):
            live.resolve(bad)
    assert live.resolve(f.name) == f.resolve()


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
