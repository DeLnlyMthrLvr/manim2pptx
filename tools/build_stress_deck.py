"""Stress deck: hard Manim techniques, each with a caption saying what to watch."""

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

spec = importlib.util.spec_from_file_location("stress", ROOT / "examples/stress.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
W, G, Y = "FFFFFF", "A0A4AE", "FFD54F"
CASES = [
    (
        "S1  Equation rewriting",
        S.S01_EquationRewrite,
        "TransformMatchingTex through a derivation of the quadratic formula. Matching glyphs should glide to their new places; others fade. Watch for glyphs jumping or flickering at the start of each step.",
    ),
    (
        "S2  Camera zoom and pan",
        S.S02_CameraZoom,
        "MovingCamera zooms into the dot, pans right, then restores. Lines get thicker when zoomed (as in Manim). Watch the pan and restore for drift.",
    ),
    (
        "S3  Raster image",
        S.S03_ImageHeatmap,
        "An ImageMobject heatmap as a native picture, then it moves and shrinks via Morph. Check it is sharp and moves smoothly.",
    ),
    (
        "S4  Fourier epicycles",
        S.S04_Epicycles,
        "Seven rotating vectors drawing a path over 6 s, all updater-driven (exact frames, ~750 timed effects). Watch for judder or dropped frames.",
    ),
    (
        "S5  Complex warp z -> z^2/2",
        S.S05_ComplexWarp,
        "Whole plane warped. Manim interpolates points in straight lines here, so Morph reproduces it. Lines should bend smoothly into parabolas.",
    ),
    (
        "S6  300 staggered dots",
        S.S06_LaggedMany,
        "LaggedStart: dots pop in one after another (exact frames, 5,400 shapes), then glide into a grid (Morph). The pop-in must NOT happen all at once.",
    ),
    (
        "S7  Exotic rate functions",
        S.S07_ExoticRates,
        "Indicate, Circumscribe, Wiggle, Flash, there-and-back, ApplyWave: one click each, all exact frames.",
    ),
    (
        "S8  Holes, dashes, gradients",
        S.S08_ShapesWithHoles,
        "Shapes with several holes rotate (exact frames), dashed circle spins, multicolour wave. Then the ring morphs into a square. Check the holes stay holes.",
    ),
    (
        "S9  3D torus, fixed title, orbit",
        S.S09_ThreeDFixedText,
        "Ambient camera rotation for 3 s as densified Morph (5 keyframes). Title stays fixed. Watch for faces popping and stutter between keyframes. Heaviest test: the small 3D arrow alone is 1,077 faces.",
    ),
    (
        "S10 Long scene: bubble sort",
        S.S10_LongSort,
        "15 plays, arc swaps (exact frames), one click each. Check every click advances exactly one swap.",
    ),
    (
        "S11 Text and code",
        S.S11_TextAndCode,
        "Pango text written letter by letter, then a syntax-highlighted code block fades in.",
    ),
    (
        "S12 Degenerate edge cases",
        S.S12_DegenerateEdges,
        "Zero-length line, off-screen circle flying in, a circle scaled 30x off the slide, an invisible square becoming visible. Should play without errors or stray shapes.",
    ),
]
deck, results = None, []
for title, cls, what in CASES:
    ir = record_scene(cls, fps=30)
    if deck is None:
        deck = DeckWriter(Frame(ir.frame_width, ir.frame_height).slide_h, ir.background)
        deck.add_slide(
            text_slide_xml(
                [
                    ("manim2pptx stress deck", 40, W),
                    (f"prototype {VERSION}", 20, G),
                    ("12 harder techniques. Present from the start; click to advance.", 18, G),
                    ("For each: plays correctly? smooth? anything missing or misplaced?", 18, Y),
                ],
                deck.prs.slide_height,
            )
        )
    deck.add_slide(text_slide_xml([(title, 34, W), (what, 20, G)], deck.prs.slide_height))
    rep = compile_scene(ir, CompileOptions(), deck=deck)
    results.append(
        {
            "test": title,
            "slides": rep.slides,
            "shapes": rep.shapes,
            "strategies": "".join(p["strategy"][0] for p in rep.plays),
        }
    )
deck.set_presentation_tags({"M2P_VERSION": VERSION, "M2P_SCENES": json.dumps(deck.scenes)})
(ROOT / "out").mkdir(exist_ok=True)
deck.save(ROOT / "out" / "m2p_stress_deck.pptx")
print(json.dumps(results, indent=0))
