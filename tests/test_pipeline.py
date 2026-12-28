"""Regression tests: every demo/template compiles, validates against ECMA-376 XSDs,
carries complete metadata, and picks the expected strategy."""

import importlib.util
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
warnings.filterwarnings("ignore")
from roundtrip import read_tags  # noqa: E402
from validate import validate  # noqa: E402

from manim2pptx import CompileOptions, compile_scene, record_scene  # noqa: E402


def load(rel):
    spec = importlib.util.spec_from_file_location(rel.replace("/", "_"), ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


EX = load("examples/plots.py")
CAL = load("examples/calibration.py")
TPL = load("tests/fixtures/m2p_templates.py")

EXPECT = {  # scene -> expected strategy per play in auto mode
    (EX, "StaticPlot"): [],
    (EX, "Riemann"): ["flipbook"] + ["morph"] * 3,  # FadeIn -> native fades on one slide
    (EX, "TangentLine"): ["flipbook", "flipbook"],
    (EX, "PlotStory"): ["flipbook", "flipbook", "flipbook", "morph", "morph"],
    (CAL, "EasingProbe"): ["morph"],
    (CAL, "LinearProbe"): ["flipbook"],
    (CAL, "ChainProbe"): ["flipbook"],
    (TPL, "LinearMap"): ["morph"],
    (TPL, "FunctionPlot"): ["flipbook", "flipbook"],
    (TPL, "ParametricCurve"): ["flipbook"],
    (TPL, "FourierSquareWave"): ["flipbook", "morph", "morph", "morph", "morph"],
    (TPL, "NormalProbability"): ["flipbook", "flipbook"],
    (TPL, "VectorField2D"): ["flipbook"],
}


@pytest.mark.parametrize("mod,scene", list(EXPECT), ids=[s for _, s in EXPECT])
def test_compile_validate_metadata(mod, scene, tmp_path):
    out = tmp_path / f"{scene}.pptx"
    ir = record_scene(getattr(mod, scene), fps=30)
    rep = compile_scene(ir, CompileOptions(), str(out))
    assert [p["strategy"] for p in rep.plays] == EXPECT[(mod, scene)]
    _, errors = validate(str(out))
    assert errors == []
    tags = read_tags(str(out))
    assert len(tags) == rep.slides
    assert len({t["M2P_SCENE_UID"] for t in tags}) == 1
    assert "M2P_SOURCE_GZ_B64" in tags[0] and "M2P_PARAMS" in tags[0]
    assert morph_grid_changes(out) == []
    assert cut_short(out) == []


def cut_short(path) -> list[str]:
    """Slides that move on by themselves before their own effects are over. PowerPoint used to wait for the
    effects whatever the timer said; version 2611 leaves when the timer runs out (issue #19)."""
    from pptx import Presentation

    P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    out = []

    def delay(node):
        cond = node.find(f"{P}stCondLst/{P}cond")
        return int(cond.get("delay")) if cond is not None and (cond.get("delay") or "").isdigit() else 0

    for i, slide in enumerate(Presentation(str(path)).slides, 1):
        ends = [
            delay(effect) + delay(node) + int(node.get("dur"))
            for effect in slide._element.iter(f"{P}cTn")
            if effect.get("presetID")
            for node in effect.iter(f"{P}cTn")
            if (node.get("dur") or "").isdigit()
        ]
        for t in slide._element.iter(f"{P}transition"):
            if ends and t.get("advTm") is not None and int(t.get("advTm")) < max(ends):
                out.append(f"slide {i}: moves on after {t.get('advTm')} ms, animated for {max(ends)} ms")
    return out


def test_slides_that_follow_by_themselves_play_in_full(tmp_path):
    from manim import RIGHT, Circle, FadeIn, Rotate, Scene, Square, ValueTracker, Write, always_redraw, linear
    from pptx import Presentation

    class Chain(Scene):
        def construct(self):
            t = ValueTracker(0)
            self.add(always_redraw(lambda: Square(1 + t.get_value()).rotate(t.get_value())))
            self.next_slide()
            self.play(t.animate.set_value(2), run_time=2, rate_func=linear)
            self.play(FadeIn(Circle()))
            self.wait(3)
            c = Circle(color="#ff0000")
            self.play(Write(c))
            self.play(Rotate(c, 1), run_time=2)
            self.play(c.animate.shift(RIGHT))

    def timers(pacing):
        out = tmp_path / f"{pacing}.pptx"
        compile_scene(record_scene(Chain, fps=30), CompileOptions(pacing=pacing), str(out))
        assert cut_short(out) == []
        found = []
        for s in Presentation(str(out)).slides:
            t = next((e for e in s._element.iter() if str(e.tag).endswith("}transition")), None)
            found.append(None if t is None or t.get("advTm") is None else int(t.get("advTm")))
        return found

    assert 2000 <= timers("markers")[1] <= 2200  # the growing square: as long as its animation, and no pause
    paced = timers("auto")
    assert 4000 <= paced[2] <= 4200  # the fade takes 1 s, then the 3 s wait
    assert None not in paced[:-1]
    assert timers("click")[1] is not None  # markers in the scene: plays without one follow by themselves


def morph_grid_changes(path) -> list[str]:
    """Shapes that a Morph pairs (same name on both slides) but whose box or path grid differ. PowerPoint
    morphs a freeform point by point only when both stay the same; otherwise it stretches a picture of the
    old shape into the new box, which smears a flat box (a grid line turning) into a wide, blurry band."""
    import re
    import zipfile

    z = zipfile.ZipFile(path)
    n = len([f for f in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", f)])

    def geometry(i):
        x = z.read(f"ppt/slides/slide{i}.xml").decode()
        out = {}
        for sp in re.findall(r"<p:sp>.*?</p:sp>", x, re.S):
            g = re.search(r'<a:path w="(\d+)"', sp)
            if g:
                box = re.search(r'<a:off x="(-?\d+)" y="(-?\d+)"/><a:ext cx="(\d+)" cy="(\d+)"', sp).groups()
                out[re.search(r'name="([^"]+)"', sp).group(1)] = (g.group(1), box)
        return out, "p159:morph" in x

    bad = []
    for i in range(2, n + 1):
        after, morph = geometry(i)
        if morph:
            before, _ = geometry(i - 1)
            bad += [
                f"slide {i}: {nm} {before[nm]} -> {after[nm]}"
                for nm in before.keys() & after.keys()
                if before[nm] != after[nm]
            ]
    return bad


def test_weight_budget_switches_heavy_3d_to_densified_morph(tmp_path):
    ir = record_scene(EX.Surface3D, fps=30)
    rep = compile_scene(ir, CompileOptions(), str(tmp_path / "s.pptx"))
    assert rep.plays[0]["strategy"] == "morph"
    assert (tmp_path / "s.pptx").stat().st_size < 1_000_000


def test_params_override_reaches_scene(tmp_path):
    ir = record_scene(EX.StaticPlot, params={"a": 0.5})
    assert ir.params["a"] == 0.5


def test_incremental_drawing_is_exact_and_light(tmp_path):
    import numpy as np

    from manim2pptx.compiler import _curves, _draw_progress, _sub_path

    ir = record_scene(TPL.ParametricCurve, fps=30)
    play = ir.plays[0]
    name = max(play.frames[-1].items, key=lambda it: it.n_points()).name
    fin = play.frames[-1].by_name()[name].subpaths[0]
    prog = [_draw_progress(fin, f.by_name()[name].subpaths[0]) if name in f.by_name() else 0.0 for f in play.frames]
    assert None not in prog and prog[0] == 0.0 and abs(prog[-1] - 1) < 1e-9
    assert all(b >= a for a, b in zip(prog, prog[1:]))
    # pieces from 0 to a reproduce the partial curve's end point
    k = len(play.frames) // 2
    piece = _curves(_sub_path(fin, 0, prog[k]))
    end = _curves(play.frames[k].by_name()[name].subpaths[0])[-1][3]
    assert np.linalg.norm(piece[-1][3] - end) < 1e-3
    compile_scene(ir, CompileOptions(), str(tmp_path / "p.pptx"))
    assert (tmp_path / "p.pptx").stat().st_size < 150_000  # was ~520 KB before incremental drawing


STRESS = load("examples/stress.py")


def test_moving_camera_zoom_is_applied(tmp_path):
    ir = record_scene(STRESS.S02_CameraZoom, fps=10)
    start, zoomed = ir.plays[0].frames[0], ir.plays[0].frames[-1]

    def span(s):
        import numpy as np

        p = np.vstack([np.vstack(it.subpaths) for it in s.items])
        return float(p[:, 0].max() - p[:, 0].min())

    assert span(zoomed) > 2.5 * span(start) * 0.9  # zoom 0.35 -> content ~2.9x wider


def test_image_mobject_becomes_native_picture(tmp_path):
    import zipfile

    out = tmp_path / "img.pptx"
    ir = record_scene(STRESS.S03_ImageHeatmap, fps=10)
    assert ir.images and not ir.warnings
    compile_scene(ir, CompileOptions(), str(out))
    z = zipfile.ZipFile(out)
    assert any(n.startswith("ppt/media/") for n in z.namelist())
    assert b"<p:pic>" in z.read("ppt/slides/slide1.xml")
    assert validate(str(out))[1] == []


def test_staggered_timing_is_not_morphed(tmp_path):
    ir = record_scene(STRESS.S06_LaggedMany, fps=30)
    rep = compile_scene(ir, CompileOptions(), str(tmp_path / "l.pptx"))
    assert rep.plays[0]["strategy"] == "flipbook"
    assert any("staggered" in r for r in rep.plays[0]["reasons"])


def test_curve_simplification_stays_subpixel():
    import numpy as np
    from manim import Axes
    from scipy.spatial import cKDTree

    from manim2pptx.drawingml import _bez_eval, simplify_subpath

    ax = Axes(x_range=[0, 0.35, 0.05], y_range=[-1.1, 1.1, 1], x_length=11.5, y_length=3.8)
    px = 14.2222 / 1920
    dense = lambda q: np.vstack([_bez_eval(c, np.linspace(0, 1, 800)) for c in q.reshape(-1, 4, 2)])
    for df in (500, 10000, 20000):
        chi = lambda u, df=df: np.pi * df * 0.0197 * u**2 - 0.5 * np.pi * 2.7e7 * 0.0197**3 * u**4
        p = ax.plot(lambda u, chi=chi: np.sin(chi(u)), x_range=[0, 0.35, 0.0015]).points[:, :2] / px
        s = simplify_subpath(p.copy(), 0.35)
        assert len(s) < len(p)
        a, b = dense(p), dense(s)
        err = max(cKDTree(b).query(a[::5])[0].max(), cKDTree(a).query(b[::5])[0].max())
        assert err < 0.5, f"df={df}: {err:.3f} px"


def test_write_and_fades_compile_to_native_effects(tmp_path):
    from manim import RIGHT, UP, FadeIn, MathTex, Scene, Square, Write

    class WriteFade(Scene):
        def construct(self):
            eq = MathTex(r"e^{i\pi}+1=0").shift(UP)
            sq = Square().shift(RIGHT * 3)
            self.play(Write(eq), FadeIn(sq, shift=UP * 0.5, scale=0.8), run_time=1.5)

    out = tmp_path / "wf.pptx"
    rep = compile_scene(record_scene(WriteFade, fps=30), CompileOptions(), out)
    assert validate(str(out))[1] == []
    import zipfile

    z = zipfile.ZipFile(out)
    x = "".join(z.read(n).decode() for n in z.namelist() if n.startswith("ppt/slides/slide"))
    assert x.count('filter="fade"') >= 3  # glyph fills, outlines and the square
    assert "ppt_w*0.8" in x and "<p:animMotion" in x  # zoom + slide of FadeIn(shift, scale)
    assert rep.plays[0]["strategy"] == "flipbook"


def test_source_is_embedded_for_modules_loaded_from_file(tmp_path):
    # importlib-loaded modules are not in sys.modules: inspect.getmodule() fails on their classes
    src = tmp_path / "unreg_scene.py"
    src.write_text(
        "from manim import *\nclass Unreg(Scene):\n    def construct(self):\n        self.play(FadeIn(Square()))\n"
    )
    spec = importlib.util.spec_from_file_location("unreg_scene_mod", src)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ir = record_scene(m.Unreg, fps=30)
    assert "class Unreg(Scene)" in ir.source and not ir.warnings
