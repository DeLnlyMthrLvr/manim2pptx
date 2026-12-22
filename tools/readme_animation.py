"""The animation at the top of the README: a few presets as their slides look, one after another.

    python tools/readme_animation.py            # writes docs/images/slides.gif

Each preset is recorded exactly as the add-in records it and drawn from the recorded shapes (what the
slides contain), with its slide title where PowerPoint shows it, inside a 16:9 slide frame.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont

from m2p_helper import engine, preview
from m2p_helper.sources import scene_source
from manim2pptx import record_scene

OUT = ROOT / "docs" / "images" / "slides.gif"
WIDTH, FPS = 720, 15
SHOW = [  # preset, values, slide title
    ("linear_map", {}, "Linear maps"),
    ("riemann_sum", {}, "Riemann sums"),
    ("fourier_square_wave", {}, "Fourier series"),
    ("gradient_descent", {}, "Gradient descent"),
]
FONT = next(
    (
        f
        for f in (
            "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        )
        if Path(f).exists()
    ),
    None,
)


def frames_of(pid: str, values: dict, title: str) -> list[Image.Image]:
    import m2p_presets
    from m2p_presets.core import Theme

    th = Theme()  # Dark (3Blue1Brown)
    gen = scene_source(m2p_presets, pid, values)
    cls = engine._load_code(gen["source"], gen["scene"])
    ir = record_scene(cls, fps=FPS, params={**values, "title": title, "_theme": {"name": "dark"}})
    engine.cleanup()
    shots = [preview.render_snapshot(s, ir, WIDTH) for s in preview.timeline(ir, FPS, max_frames=10 * FPS)]
    shots += [shots[-1]] * FPS  # hold the end for a second
    h = shots[0].height
    font = ImageFont.truetype(FONT, int(h * 0.058)) if FONT else ImageFont.load_default()
    out = []
    for im in shots:  # the native title and its rule, where the add-in puts them (manim2pptx/overlay.py)
        im = im.convert("RGB")
        d = ImageDraw.Draw(im)
        k = WIDTH / 13.333  # pixels per inch on a 13.333 in wide slide
        d.text((0.45 * k, 0.8 * k), title, font=font, fill=th.text, anchor="ls")
        d.line([(0.45 * k, 0.98 * k), (1.65 * k, 0.98 * k)], fill=th.accent(1), width=max(2, int(k * 0.03)))
        d.rectangle([0, 0, im.width - 1, im.height - 1], outline="#3a3f47")
        out.append(im)
    return out


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="m2p_readme_"))
    try:
        engine._configure(16 / 9, work)
        frames: list[Image.Image] = []
        for pid, values, title in SHOW:
            print(f"recording {pid}…", flush=True)
            frames += frames_of(pid, values, title)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        # one palette for every frame keeps colours steady and the file small; it is built from frames of
        # every segment, so each one's colours are in it
        sample = frames[:: max(1, len(frames) // 24)]
        mosaic = Image.new("RGB", (WIDTH, sample[0].height * len(sample)))
        for i, f in enumerate(sample):
            mosaic.paste(f, (0, i * f.height))
        pal = mosaic.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
        q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
        q[0].save(OUT, save_all=True, append_images=q[1:], duration=int(1000 / FPS), loop=0, optimize=False)
        if shutil.which("gifsicle"):
            subprocess.run(["gifsicle", "-O3", "--batch", str(OUT)], check=False)
        print(f"{OUT}: {len(frames)} frames, {OUT.stat().st_size / 2**20:.1f} MB")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
