"""Build one deck with every test case + caption slides, for checking in real PowerPoint."""

import importlib.util
import json
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")
from manim2pptx.compiler import VERSION, CompileOptions, compile_scene, text_slide_xml
from manim2pptx.drawingml import Frame
from manim2pptx.recorder import record_scene
from manim2pptx.writer import DeckWriter


def load(path):
    spec = importlib.util.spec_from_file_location(path.replace("/", "_"), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ex = load(ROOT / "examples/plots.py")
cal = load(ROOT / "examples/calibration.py")
tpl = load(ROOT / "tests/fixtures/m2p_templates.py")

W, G, Y = "FFFFFF", "A0A4AE", "FFD54F"
CASES = [
    (
        "T1  Static plot (fidelity)",
        ex.StaticPlot,
        "auto",
        "Compare with Manim: curve, gradient area, LaTeX. Click to continue.",
    ),
    (
        "T2  Easing probe: Morph, smooth",
        cal.EasingProbe,
        "morph",
        "Watch the yellow dot: does it ease in and out (slow-fast-slow) like Manim's smooth? Note: yes / no / constant speed.",
    ),
    (
        "T3  Linear probe: auto mode",
        cal.LinearProbe,
        "auto",
        "Orange dot should move at CONSTANT speed (auto mode chose exact frames). Note any jerkiness.",
    ),
    (
        "T4  Chained Morph probe (densified)",
        cal.ChainProbe,
        "morph",
        "Square rotates 90 deg via several chained Morph slides. Note: smooth / stutters between steps.",
    ),
    (
        "T5  Lecture beat: draw, sweep, transform",
        ex.PlotStory,
        "auto",
        "Axes draw, curve draws, a sweeps live, curve morphs into a Gaussian, everything slides left. One click per step.",
    ),
    (
        "T6  Tangent line",
        ex.TangentLine,
        "auto",
        "Dot and tangent ride the sine curve at constant speed (exact frames).",
    ),
    (
        "T7  Riemann sums (Morph)",
        ex.Riemann,
        "auto",
        "Rectangles refine on each click. Note any flicker at the start of each step.",
    ),
    (
        "T8  Linear map (Morph)",
        tpl.LinearMap,
        "auto",
        "3b1b-style shear of the plane. Grid lines should glide, not cross-fade.",
    ),
    (
        "T9  3D surface orbit (densified Morph)",
        ex.Surface3D,
        "auto",
        "Camera orbits the surface. Note smoothness and any popping of faces (depth order).",
    ),
    (
        "T12 Curve drawing (incremental pieces)",
        tpl.ParametricCurve,
        "auto",
        "A Lissajous curve is drawn at constant speed. Look for visible seams or gaps between pieces while it draws, and a clean curve at the end.",
    ),
    (
        "T13 Fourier partial sums",
        tpl.FourierSquareWave,
        "auto",
        "Square wave builds up term by term, one click each; curve and formula morph.",
    ),
    (
        "T10 EXPERIMENTAL off-stage frames",
        tpl.ParameterSweep,
        "auto-offstage",
        "Same as an exact-frames slide, but in Normal view the frames sit OFF the slide to the right. In the show: must look identical to a normal sweep (no offset, no flashes).",
    ),
    (
        "T11 Exact frames reference (same sweep)",
        tpl.ParameterSweep,
        "auto",
        "Reference for T10: frames stacked on the slide in Normal view. Compare playback with T10.",
    ),
]

results = []
deck = None
for title, cls, mode, what in CASES:
    opts = CompileOptions(mode=mode)
    if cls is cal.ChainProbe:
        opts = CompileOptions(mode="morph", densify=8)
    if mode == "auto-offstage":
        opts = CompileOptions(mode="auto", offstage=True)
    ir = record_scene(cls, fps=30)
    if deck is None:
        deck = DeckWriter(Frame(ir.frame_width, ir.frame_height).slide_h, ir.background)
        deck.add_slide(
            text_slide_xml(
                [
                    ("manim2pptx test deck", 40, W),
                    (f"prototype {VERSION}", 20, G),
                    (
                        "Present from the start. Each test: a caption slide, then the animation (click to advance).",
                        18,
                        G,
                    ),
                    ("Please note for each test: plays correctly? smooth? any repair prompt on open?", 18, Y),
                ],
                deck.prs.slide_height,
            )
        )
    deck.add_slide(text_slide_xml([(title, 34, W), (what, 20, G)], deck.prs.slide_height))
    rep = compile_scene(ir, opts, deck=deck)
    results.append({"test": title, "slides": rep.slides, "strategies": [p["strategy"] for p in rep.plays]})
deck.set_presentation_tags({"M2P_VERSION": VERSION, "M2P_SCENES": json.dumps(deck.scenes)})
(ROOT / "out").mkdir(exist_ok=True)
deck.save(ROOT / "out" / "m2p_test_deck.pptx")
print(json.dumps(results, indent=1))
