"""CLI: python -m manim2pptx scene.py SceneName -o out.pptx [--mode auto|morph|flipbook]

An output name ending in .odp makes slides for LibreOffice Impress."""

import argparse
import importlib.util
import json
import sys
import time
import warnings

warnings.filterwarnings("ignore")


def load_scene(path, name):
    spec = importlib.util.spec_from_file_location("m2p_user_scene", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["m2p_user_scene"] = mod
    spec.loader.exec_module(mod)
    return getattr(mod, name)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="manim2pptx")
    ap.add_argument("file")
    ap.add_argument("scene")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--mode", default="auto", choices=["auto", "morph", "flipbook"])
    ap.add_argument("--pacing", default="click", choices=["click", "auto", "markers"])
    ap.add_argument("--densify", type=int, default=1)
    ap.add_argument("--fps", type=float, default=30.0, help="recording fps")
    ap.add_argument("--flip-fps", type=float, default=30.0)
    ap.add_argument("--param", action="append", default=[], help="key=json_value")
    ap.add_argument("--report", help="write JSON report here")
    a = ap.parse_args(argv)
    from manim2pptx import CompileOptions, compile_scene, record_scene

    params = {}
    for kv in a.param:
        k, v = kv.split("=", 1)
        try:
            params[k] = json.loads(v)
        except json.JSONDecodeError:
            params[k] = v
    cls = load_scene(a.file, a.scene)
    t0 = time.time()
    ir = record_scene(cls, fps=a.fps, params=params)
    t1 = time.time()
    opts = CompileOptions(mode=a.mode, pacing=a.pacing, densify=a.densify, flip_fps=a.flip_fps)
    if a.out.lower().endswith(".odp"):
        from manim2pptx.impress import compile_impress as compile_scene
    rep = compile_scene(ir, opts, a.out)
    t2 = time.time()
    out = {
        "scene": a.scene,
        "record_s": round(t1 - t0, 2),
        "compile_s": round(t2 - t1, 2),
        "slides": rep.slides,
        "shapes": rep.shapes,
        "timing_events": rep.timing_events,
        "warnings": ir.warnings,
        "plays": rep.plays,
    }
    print(json.dumps(out, indent=1))
    if a.report:
        with open(a.report, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
