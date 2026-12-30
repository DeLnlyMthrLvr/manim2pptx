"""Compile a recorded SceneIR into native PowerPoint slides.

Strategies per animation (``Play``):
  morph     one keyframe slide per play, PowerPoint Morph interpolates (light, smooth)
  flipbook  exact Manim frames as native vector shapes, shown/hidden by PowerPoint's
            own timing engine on one slide (exact fidelity, no video)
  auto      morph when Morph can reproduce the motion, flipbook otherwise
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from xml.sax.saxutils import escape

import numpy as np
from manim.utils.rate_functions import smooth as _smooth_rf

from .drawingml import SLIDE_W, Frame, item_geometry, res_for_extent, shape_xml
from .recorder import Play, SceneIR, Snapshot
from .writer import DeckWriter, flipbook_timing_xml, transition_xml

VERSION = "0.1.0-prototype"
CULL_PX2 = 0.5  # objects covering less than this at 1080p are recorded but not written
SIMPLIFY_PX = 0.35  # max deviation (px at 1080p) when merging cubics in flipbook frames


def _drawn(it) -> bool:
    return getattr(it, "coverage", 1e9) >= CULL_PX2


DRAW_ANIMS = {
    "Create",
    "Uncreate",
    "Write",
    "Unwrite",
    "DrawBorderThenFill",
    "ShowPassingFlash",
    "ShowIncreasingSubsets",
    "ShowSubmobjectsOneByOne",
    "AddTextLetterByLetter",
    "RemoveTextLetterByLetter",
    "AddTextWordByWord",
    "SpiralIn",
    "Circumscribe",
    "ShowPassingFlashWithThinningStrokeWidth",
    "Wiggle",
    "ApplyWave",
    "Homotopy",
    "SmoothedVectorizedHomotopy",
    "ComplexHomotopy",
    "PhaseFlow",
    "MoveAlongPath",
    "Rotating",
    "Broadcast",
    "Blink",
}
MORPH_SAFE_RATE_FUNCS = {"smooth"}


@dataclass
class CompileOptions:
    mode: str = "auto"  # morph | flipbook | auto
    pacing: str = "click"  # click (every play on click) | auto (timed, like a video)
    densify: int = 1  # morph sub-keyframes per play
    flip_fps: float = 30.0  # flipbook frame rate (<= recording fps)
    lin_tol: float = 0.012  # scene units (~1.6 px at 1080p): max deviation from linear
    shims: bool = True  # insert alignment slides when point layouts change
    max_flip_shapes: int = 6000  # weight budget per flipbook play before trying densified Morph
    max_densify: int = 24
    densify_tol: float = 0.03  # scene units (~4 px at 1080p) allowed between Morph keyframes
    offstage: bool = False  # EXPERIMENTAL: park flipbook in-between frames off-slide in Normal view
    slide_width_emu: int = SLIDE_W  # target deck's slide width (height follows the frame's aspect)


@dataclass
class Report:
    slides: int = 0
    shapes: int = 0
    timing_events: int = 0
    plays: list = field(default_factory=list)


# ----------------------------------------------------------------------------- analysis
def _flat(item) -> np.ndarray:
    return np.vstack(item.subpaths)


def _norm_key(item, frame: Frame) -> bytes:
    """Geometry key invariant to translation/scale (what Morph sees as 'same shape')."""
    return item_geometry(item, frame)[4].encode()


def choose_strategy(play: Play, frame: Frame, opts: CompileOptions) -> tuple[str, list[str]]:
    if opts.mode in ("morph", "flipbook"):
        return opts.mode, [f"forced by mode={opts.mode}"]
    frames = play.frames
    if len(frames) < 2:
        return "morph", ["static"]
    reasons = []
    draw = sorted(set(play.animations) & DRAW_ANIMS)
    if draw:
        reasons.append(f"drawing-style animation {draw} has no Morph equivalent")
    bad_rf = sorted({r for r in play.rate_funcs if r not in MORPH_SAFE_RATE_FUNCS})
    if bad_rf:
        reasons.append(f"rate function(s) {bad_rf} differ from Morph easing")
    first, last = frames[0].by_name(), frames[-1].by_name()
    ends = set(first) | set(last)
    mid_only = set()
    for f in frames[1:-1]:
        mid_only |= set(f.by_name()) - ends
    if mid_only:
        reasons.append(f"{len(mid_only)} objects exist only mid-animation (always_redraw/updaters)")
    # per-object linearity test on the real sampled trajectories
    worst, worst_name = 0.0, None
    for name in set(first) & set(last):
        a, b = first[name], last[name]
        pa, pb = _flat(a), _flat(b)
        if pa.shape != pb.shape:
            if _norm_key(a, frame) != _norm_key(b, frame):
                reasons.append(f"{name}: point layout changes ({pa.shape[0]}->{pb.shape[0]})")
            continue
        d = (pb - pa).ravel()
        dd = float(d @ d)
        if dd < 1e-10:
            continue
        for f in frames[1:-1]:
            it = f.by_name().get(name)
            if it is None:
                continue
            pk = _flat(it)
            if pk.shape != pa.shape:
                worst, worst_name = 1e9, name
                break
            p = float(np.clip(((pk - pa).ravel() @ d) / dd, 0, 1))
            r = float(np.max(np.linalg.norm(pk - (pa + p * (pb - pa)), axis=1)))
            if r > worst:
                worst, worst_name = r, name
        holes = sum(a.closed) - 1
        if holes > 1 and _norm_key(a, frame) != _norm_key(b, frame):
            reasons.append(f"{name}: shape with {holes} holes changes geometry (Morph limit)")
    if worst > opts.lin_tol:
        reasons.append(f"non-linear motion (max deviation {worst:.3f} units on {worst_name})")
    # timing coherence: Morph moves every object on one clock; LaggedStart & co. do not
    spread = _progress_spread(frames)
    if spread > 0.15:
        reasons.append(
            f"objects move on staggered clocks (progress spread {spread:.2f}); Morph would move them in lockstep"
        )
    return ("flipbook", reasons) if reasons else ("morph", ["linear interpolation reproduces Manim"])


def max_linear_deviation(frames: list[Snapshot]) -> float | None:
    """Worst distance between the real trajectory and a straight-line (Morph-like)
    interpolation of the endpoints. None if the object set or point layout changes."""
    first, last = frames[0].by_name(), frames[-1].by_name()
    if set(first) != set(last):
        return None
    worst = 0.0
    for f in frames[1:-1]:
        b = f.by_name()
        if set(b) != set(first):
            return None
        for name, a in first.items():
            pa, pb, pk = _flat(a), _flat(last[name]), _flat(b[name])
            if not (pa.shape == pb.shape == pk.shape):
                return None
            d = (pb - pa).ravel()
            dd = float(d @ d)
            if dd < 1e-10:
                r = float(np.max(np.linalg.norm(pk - pa, axis=1)))
            else:
                p = float(np.clip(((pk - pa).ravel() @ d) / dd, 0, 1))
                r = float(np.max(np.linalg.norm(pk - (pa + p * (pb - pa)), axis=1)))
            worst = max(worst, r)
    return worst


def _progress_spread(frames: list[Snapshot]) -> float:
    """Max difference in normalised progress between moving objects (0 = one shared clock)."""
    first, last = frames[0].by_name(), frames[-1].by_name()
    prog = []
    for name in set(first) & set(last):
        pa, pb = _flat(first[name]), _flat(last[name])
        if pa.shape != pb.shape:
            continue
        d = (pb - pa).ravel()
        dd = float(d @ d)
        if dd < 1e-6:
            continue
        seq = []
        for f in frames:
            it = f.by_name().get(name)
            if it is None or _flat(it).shape != pa.shape:
                seq = None
                break
            seq.append(float(np.clip(((_flat(it) - pa).ravel() @ d) / dd, 0, 1)))
        if seq:
            prog.append(seq)
    if len(prog) < 2:
        return 0.0
    P = np.array(prog)
    return float(np.max(P.max(axis=0) - P.min(axis=0)))


def plan_densify(frames: list[Snapshot], opts: CompileOptions) -> int | None:
    """Smallest number of Morph sub-keyframes reproducing the motion within densify_tol."""
    n = len(frames)
    for nk in range(2, opts.max_densify + 1):
        cuts = [int(round(k * (n - 1) / nk)) for k in range(nk + 1)]
        ok = True
        for a, b in zip(cuts, cuts[1:]):
            dev = max_linear_deviation(frames[a : b + 1])
            if dev is None or dev > opts.densify_tol or _progress_spread(frames[a : b + 1]) > 0.15:
                ok = False
                break
        if ok:
            return nk
    return None


def _same(a: Snapshot, b: Snapshot) -> bool:
    if [i.name for i in a.items] != [i.name for i in b.items]:
        return False
    return all(x.geom_key() == y.geom_key() and x.style_key() == y.style_key() for x, y in zip(a.items, b.items))


# ----------------------------------------------------------------------------- incremental drawing
def _curves(pts: np.ndarray) -> np.ndarray:
    """Manim CE stores each cubic as its own group of 4 points (anchor, h1, h2, anchor)."""
    return pts[: len(pts) // 4 * 4].reshape(-1, 4, 2)


def _split(c: np.ndarray, a: float, b: float) -> np.ndarray:
    """Cubic Bézier c (4,2) restricted to parameter interval [a, b] (de Casteljau)."""

    def cut_right(c, t):  # keep [t, 1]
        p01, p12, p23 = c[0] + t * (c[1] - c[0]), c[1] + t * (c[2] - c[1]), c[2] + t * (c[3] - c[2])
        p012, p123 = p01 + t * (p12 - p01), p12 + t * (p23 - p12)
        p0123 = p012 + t * (p123 - p012)
        return np.array([p0123, p123, p23, c[3]])

    def cut_left(c, t):  # keep [0, t]
        p01, p12, p23 = c[0] + t * (c[1] - c[0]), c[1] + t * (c[2] - c[1]), c[2] + t * (c[3] - c[2])
        p012, p123 = p01 + t * (p12 - p01), p12 + t * (p23 - p12)
        p0123 = p012 + t * (p123 - p012)
        return np.array([c[0], p01, p012, p0123])

    if b <= 0 or a >= 1 or b <= a:
        return np.empty((0, 2))
    c = cut_left(c, b)
    return cut_right(c, a / b) if a > 0 else c


def _bez(c, t):
    s = 1 - t
    return (
        (s**3)[:, None] * c[0]
        + (3 * s * s * t)[:, None] * c[1]
        + (3 * s * t * t)[:, None] * c[2]
        + (t**3)[:, None] * c[3]
    )


def _draw_progress(final_pts: np.ndarray, pts: np.ndarray, tol: float = 1e-6) -> float | None:
    """If ``pts`` is Manim's pointwise_become_partial(final, 0, a), return a; else None.

    The snapshot may have dropped the collapsed tail, so ``pts`` can be a prefix: full curves
    identical to the final path's first curves, then one partial curve.
    """
    if len(pts) < 4 or len(pts) > len(final_pts) or len(pts) % 4 or len(final_pts) % 4:
        return None
    F, P = _curves(final_pts), _curves(pts)
    n = len(F)
    if len(P) == 1 and np.allclose(P[0], P[0][0], atol=1e-7):
        return 0.0  # nothing drawn yet
    m = 0
    while m < len(P) and np.allclose(P[m], F[m], atol=tol):
        m += 1
    if m == len(P):
        return m / n
    if m != len(P) - 1:  # only the last curve may be partial
        return None
    last = P[m]
    if not np.allclose(last[0], F[m][0], atol=1e-5):
        return None
    ts = np.linspace(0, 1, 401)
    d = np.linalg.norm(_bez(F[m], ts) - last[3], axis=1)
    if d.min() > 1e-3:
        return None
    return (m + float(ts[int(np.argmin(d))])) / n


def _sub_paths_multi(subpaths: list, a0: float, a1: float) -> list:
    """Piece [a0, a1] of Manim's partial progress over the concatenation of several subpaths
    (progress is uniform per cubic), returned as separate subpaths so no false joins appear."""
    counts = [len(sp) // 4 for sp in subpaths]
    n = sum(counts)
    out, c0 = [], 0
    for sp, cn in zip(subpaths, counts):
        if cn == 0:
            continue
        lo, hi = c0 / n, (c0 + cn) / n
        a, b = max(a0, lo), min(a1, hi)
        if b > a:
            piece = _sub_path(sp, (a - lo) / (hi - lo), (b - lo) / (hi - lo))
            if len(piece) >= 4:
                out.append(piece)
        c0 += cn
    return out


def _sub_path(final_pts: np.ndarray, a0: float, a1: float) -> np.ndarray:
    F = _curves(final_pts)
    n = len(F)
    out = []
    for i in range(n):
        lo, hi = i / n, (i + 1) / n
        a, b = max(a0, lo), min(a1, hi)
        if b <= a:
            continue
        out.append(_split(F[i], (a - lo) * n, (b - lo) * n))
    return np.vstack(out) if out else np.empty((0, 2))


# ----------------------------------------------------------------------------- slides
TIMER_MARGIN_MS = 100  # effects may start a moment after the slide's timer does


@dataclass
class SlideSpec:
    shapes: str
    arrive: str = "cut"  # cut | morph
    arrive_ms: int = 0
    leave: str = "click"  # click | auto
    leave_ms: int = 0  # how long it stays once its animation is over
    timing: str = ""
    play_ms: int = 0  # how long the effects in `timing` take
    tags: dict = field(default_factory=dict)
    n_shapes: int = 0
    n_events: int = 0

    @property
    def advance_ms(self) -> int | None:
        """The slide's "After" timer. PowerPoint counts it from the moment the slide appears (after a Morph into
        it), and since November 2026 no longer waits for the slide's effects: the timer has to cover them."""
        if self.leave != "auto":
            return None
        return self.leave_ms + (self.play_ms + TIMER_MARGIN_MS if self.timing else 0)


class _Alloc:
    def __init__(self):
        self.n = 1

    def __call__(self):
        self.n += 1
        return self.n


def res_map(frames: list[Snapshot], frame: Frame) -> dict[str, tuple[int, tuple[float, float, float, float]]]:
    """One box and one path grid per object for the whole scene: the box holds everywhere the object goes,
    the grid is ~1/16 px of that box. Every shape of the object that Morph may pair (keyframes, shims, a
    flipbook's closing states) then has the same position, size and grid, and only the points of its path
    move. PowerPoint morphs a freeform point by point that way; when the box changes it stretches a picture
    of the old shape into the new box instead, and a line whose box is flat in one direction (a grid line
    turning under a shear) is smeared into a wide, blurry band."""
    lo: dict[str, np.ndarray] = {}
    hi: dict[str, np.ndarray] = {}
    for f in frames:
        for it in f.items:
            if not len(it.subpaths):
                continue
            allp = frame.to_emu(np.vstack(it.subpaths))
            a, b = allp.min(axis=0), allp.max(axis=0)
            lo[it.name] = np.minimum(lo[it.name], a) if it.name in lo else a
            hi[it.name] = np.maximum(hi[it.name], b) if it.name in hi else b
    out = {}
    for k in lo:
        ext = float(np.max(hi[k] - lo[k])) / frame.slide_w * 1920.0
        out[k] = (res_for_extent(ext), (float(lo[k][0]), float(lo[k][1]), float(hi[k][0]), float(hi[k][1])))
    return out


def _geo(grid, name):
    g = (grid or {}).get(name)
    return {"res": g[0], "box": g[1]} if g else {}


def _static_slide(snap: Snapshot, frame: Frame, morph_names: bool, res: dict | None = None) -> SlideSpec:
    alloc = _Alloc()
    xml = []
    for it in snap.items:
        if not _drawn(it):
            continue
        nm = ("!!" if morph_names else "") + it.name
        s, _ = shape_xml(it, frame, alloc, nm, descr=it.label, **_geo(res, it.name))
        xml.append(s)
    return SlideSpec("".join(xml), n_shapes=len(snap.items))


def _group_xml(children_xml: str, bbox, gid: int, name: str, dx: int = 0) -> str:
    """Group with identity child transform; dx shifts the whole group (off-stage parking)."""
    x0, y0, x1, y1 = bbox
    cx, cy = max(1, x1 - x0), max(1, y1 - y0)
    return (
        f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="{gid}" name="{name}"/><p:cNvGrpSpPr/><p:nvPr/>'
        f'</p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="{x0 + dx}" y="{y0}"/><a:ext cx="{cx}" cy="{cy}"/>'
        f'<a:chOff x="{x0}" y="{y0}"/><a:chExt cx="{cx}" cy="{cy}"/></a:xfrm></p:grpSpPr>'
        f"{children_xml}</p:grpSp>"
    )


def _phases(frames: list[Snapshot]):
    """Per object: (b, s) = last frame of its unchanged opening state and first frame of its
    unchanged closing state. Frames b < k < s are 'active' (state changing). Objects absent at
    the start get b = -1; absent at the end get s = n. Returns (phases, keys, by, active_cost)."""
    n = len(frames)
    by = [f.by_name() for f in frames]
    keys = [{nm: (it.geom_key(), it.style_key()) for nm, it in b.items()} for b in by]
    names = set().union(*[set(b) for b in by])
    ph = {}
    for nm in names:
        b = -1
        if nm in keys[0]:
            b = 0
            while b + 1 < n and keys[b + 1].get(nm) == keys[0][nm]:
                b += 1
        s = n
        if nm in keys[-1]:
            s = n - 1
            while s - 1 >= 0 and keys[s - 1].get(nm) == keys[-1][nm]:
                s -= 1
        ph[nm] = (b, s)
    cost = sum(1 for nm, (b, s) in ph.items() for k in range(b + 1, min(s, n)) if nm in by[k])
    cost += len(names)
    return ph, keys, by, cost


def find_progressive(by: list[dict], ph: dict) -> dict[str, list[float]]:
    """Stroke-only objects being drawn (Create & co): how much of the path each frame shows, per object."""
    n, final_by = len(by), by[-1]
    progressive: dict[str, list[float]] = {}
    for nm, fin in final_by.items():
        b, s = ph[nm]
        if (
            b == n - 1
            or getattr(fin, "image_key", "")
            or len(fin.subpaths) != 1
            or float(np.max(fin.fill[:, 3])) > 1e-4
        ):
            continue
        prog = []
        for k in range(n):
            it = by[k].get(nm)
            if it is None:
                prog.append(0.0)
                continue
            if it.style_key() != fin.style_key() or len(it.subpaths) != 1:
                prog = None
                break
            a = _draw_progress(fin.subpaths[0], it.subpaths[0])
            if a is None:
                prog = None
                break
            prog.append(a)
        if prog and all(y >= x - 1e-9 for x, y in zip(prog, prog[1:])) and prog[-1] > 0.999:
            progressive[nm] = prog
    return progressive


def find_written(by: list[dict], ph: dict, t_ms: list[int], progressive: dict) -> dict[str, dict]:
    """Write / DrawBorderThenFill: the outline is drawn, then the fill ramps in while the outline thins.
    Emitted as outline pieces + one full outline (native fade out) + the final shape (native fade in)
    instead of whole outlines per frame."""
    n, final_by = len(by), by[-1]
    written: dict[str, dict] = {}
    for nm, fin in final_by.items():
        b, s = ph[nm]
        if (
            nm in progressive
            or b == n - 1
            or getattr(fin, "image_key", "")
            or not len(fin.fill)
            or float(np.max(fin.fill[:, 3])) <= 1e-4
        ):
            continue
        F = np.vstack(fin.subpaths)
        frgb = np.round(fin.fill[:, :3], 3).tobytes()
        prog, km, out_it, fas, ok = [], None, None, [], True
        for k in range(n):
            it = by[k].get(nm)
            if it is None:
                if km is not None:
                    ok = False
                    break
                prog.append(0.0)
                fas.append(0.0)
                continue
            P = np.vstack(it.subpaths)
            full = P.shape == F.shape and np.allclose(P, F, atol=1e-6)
            fa = float(np.max(it.fill[:, 3])) if len(it.fill) else 0.0
            if km is None and not full:
                a = _draw_progress(F, P)
                if (
                    a is None
                    or fa > 1e-3
                    or it.stroke_width <= 0
                    or (out_it is not None and it.style_key() != out_it.style_key())
                ):
                    ok = False
                    break
                out_it = it
                prog.append(a)
                fas.append(0.0)
                continue
            if km is None:
                km = k
            if not full or (len(it.fill) and np.round(it.fill[:, :3], 3).tobytes() != frgb):
                ok = False
                break
            prog.append(1.0)
            fas.append(fa)
        if not ok or km is None or out_it is None or km == 0:
            continue
        if not all(y >= x - 1e-9 for x, y in zip(prog, prog[1:])) or not all(
            y >= x - 1e-3 for x, y in zip(fas, fas[1:])
        ):
            continue
        amax = fas[-1]
        k0 = max(i for i in range(n) if fas[i] <= 1e-3)
        k1 = min(i for i in range(k0 + 1, n) if fas[i] >= amax - 1e-3) if k0 < n - 1 else n - 1
        if k1 <= k0:
            continue
        tt = (np.array(t_ms[k0 : k1 + 1]) - t_ms[k0]) / max(1, t_ms[k1] - t_ms[k0])
        ramp = np.array(fas[k0 : k1 + 1]) / amax
        lin = float(np.abs(ramp - tt).mean())
        sm = float(np.abs(ramp - np.array([_smooth_rf(x) for x in tt])).mean())
        written[nm] = {"prog": prog, "km": km, "out": out_it, "k0": k0, "k1": k1, "smooth": sm < lin}
    return written


def find_fades(by: list[dict], ph: dict, t_ms: list[int], frame: Frame, taken: dict) -> dict[str, dict]:
    """Objects whose only change is a fade in or out (optionally sliding in a straight line or zooming): one
    shape + a native effect instead of per-frame copies. ``taken``: objects already handled another way."""
    n, final_by = len(by), by[-1]
    native: dict[str, dict] = {}

    def _alpha(it):
        a = 0.0
        if len(it.fill):
            a = max(a, float(np.max(it.fill[:, 3])))
        if len(it.stroke) and it.stroke_width > 0:
            a = max(a, float(np.max(it.stroke[:, 3])))
        return a

    def _rgb(it):
        return (
            np.round(it.fill[:, :3], 3).tobytes(),
            np.round(it.stroke[:, :3], 3).tobytes(),
            round(it.stroke_width, 5),
        )

    for nm in set().union(*[set(b) for b in by]):
        if nm in taken:
            continue
        b, s = ph[nm]
        pres = [k for k in range(n) if nm in by[k]]
        if not pres or pres != list(range(pres[0], pres[-1] + 1)):
            continue
        its = [by[k][nm] for k in pres]
        if any(_rgb(x) != _rgb(its[0]) or getattr(x, "image_key", "") != getattr(its[0], "image_key", "") for x in its):
            continue
        geos = [item_geometry(x, frame) for x in its]
        # same normalised path; size may change only by a uniform factor (FadeIn(scale=...))
        if any(g[4] != geos[0][4] for g in geos):
            continue
        ext = np.array([[g[2], g[3]] for g in geos], dtype=float)
        sc = ext / ext[-1 if nm in final_by else 0]
        if np.abs(sc[:, 0] - sc[:, 1]).max() > 0.004 * max(1.0, 2e5 / max(1.0, ext.min())):
            continue
        scl = sc.mean(axis=1)
        al = np.array([float(getattr(x, "alpha", 1.0)) if getattr(x, "image_key", "") else _alpha(x) for x in its])
        amax = float(al.max())
        if amax <= 1e-4:
            continue
        rel = al / amax
        entering = nm in final_by and (pres[0] > 0 or rel[0] < 0.02) and rel[-1] > 0.98
        leaving = nm not in final_by or (rel[-1] < 0.02 and rel[0] > 0.98)
        leaving = leaving and pres[0] == 0 and rel[0] > 0.98
        if entering == leaving:
            continue
        # the transition window, exactly: last fully invisible frame -> first frame at full
        # opacity and final position (entering), or the mirror image (leaving)
        offs = np.array([[g[0] + g[2] / 2, g[1] + g[3] / 2] for g in geos], dtype=float)
        m = len(rel)
        if entering:
            k0 = max([i for i in range(m) if rel[i] <= 1e-3] or [0])
            settled = [
                i
                for i in range(m)
                if all(
                    rel[j] >= 0.999 and np.abs(offs[j] - offs[-1]).max() <= 2 and abs(scl[j] - scl[-1]) < 1e-3
                    for j in range(i, m)
                )
            ]
            k1 = min(settled) if settled else m - 1
            if k1 <= k0 or not np.all(np.diff(rel[k0 : k1 + 1]) >= -1e-3):
                continue
        else:
            steady = [
                i
                for i in range(m)
                if all(
                    rel[j] >= 0.999 and np.abs(offs[j] - offs[0]).max() <= 2 and abs(scl[j] - scl[0]) < 1e-3
                    for j in range(0, i + 1)
                )
            ]
            k0 = max(steady) if steady else 0
            gone = [i for i in range(m) if rel[i] <= 1e-3 and i > k0]
            k1 = min(gone) if gone else m - 1
            if k1 <= k0 or not np.all(np.diff(rel[k0 : k1 + 1]) <= 1e-3):
                continue
        # position must move along a straight line inside the window
        d = offs[k1] - offs[k0]
        dd = float(d @ d)
        if dd > 4:
            pr = np.clip(((offs[k0 : k1 + 1] - offs[k0]) @ d) / dd, 0, 1)
            dev = np.linalg.norm(offs[k0 : k1 + 1] - (offs[k0] + pr[:, None] * d), axis=1).max()
            if dev > 3000:  # ~0.5 px
                continue
        ka, kb = pres[0] + k0, pres[0] + k1
        t0, t1 = t_ms[ka], t_ms[kb]
        if t1 - t0 < 20:
            continue
        # easing: compare the opacity ramp to linear vs Manim's smooth
        tt = (np.array([t_ms[pres[0] + i] for i in range(k0, k1 + 1)]) - t0) / max(1, t1 - t0)
        ramp = rel[k0 : k1 + 1] if entering else 1 - rel[k0 : k1 + 1]
        lin_err = float(np.abs(ramp - tt).mean())
        sm_err = float(np.abs(ramp - np.array([_smooth_rf(x) for x in tt])).mean())
        if min(lin_err, sm_err) > 0.08:
            continue
        ref = its[-1] if entering else its[0]
        path = ""
        if dd > 4:
            sx, sy = d[0] / frame.slide_w, d[1] / frame.slide_h
            path = f"M {-sx:.5f} {-sy:.5f} L 0 0 E" if entering else f"M 0 0 L {sx:.5f} {sy:.5f} E"
        s_from = float(scl[k0] / scl[k1]) if entering else float(scl[k1] / scl[k0])
        if not np.all(np.isfinite([s_from])) or s_from <= 0.01:
            continue
        native[nm] = {
            "kind": "fadein" if entering else "fadeout",
            "t": t0,
            "dur": t1 - t0,
            "smooth": sm_err < lin_err,
            "path": path,
            "item": ref,
            "scale": 1.0 if abs(s_from - 1) < 2e-3 else s_from,
        }
    return native


def _flipbook_slide(frames: list[Snapshot], frame: Frame, offstage: bool = False, res: dict | None = None) -> SlideSpec:
    """Exact-fidelity animation as native shapes.

    Each object has up to three parts: its opening state (one shape, visible from the start,
    hidden when it starts changing), its changing frames (inside ONE group per frame shared
    by all objects changing at that frame), and its closing state (one shape named !!<id>,
    revealed when it settles, so Morph can pick it up on the next slide). Stroke-only paths
    being drawn emit just the new piece of curve per frame.
    """
    alloc = _Alloc()
    n = len(frames)
    ph, keys, by, _cost = _phases(frames)
    t_ms = [int(round(f.t * 1000)) for f in frames]
    xml, events, n_shapes = [], [], 0
    group_ids: set[int] = set()
    final_by = by[-1]

    progressive = find_progressive(by, ph)
    written = find_written(by, ph, t_ms, progressive)
    native = find_fades(by, ph, t_ms, frame, {**progressive, **written})

    # z-order: final frame order, then objects that vanished (behind)
    order, seen = [], set()
    for f in [frames[-1]] + frames:
        for it in f.items:
            if it.name not in seen:
                seen.add(it.name)
                order.append(it.name)
    in_final = {it.name for it in frames[-1].items}
    order = [x for x in order if x not in in_final] + [x for x in order if x in in_final]

    def emit(it, name, descr="", adaptive=False, own_box=False):
        nonlocal n_shapes
        geo = (
            item_geometry(it, frame, adaptive=adaptive, simplify_px=SIMPLIFY_PX if adaptive else 0.0)
            if adaptive
            else None
        )
        sx, sid = shape_xml(
            it, frame, alloc, name, descr=descr, geometry=geo, **({} if geo or own_box else _geo(res, it.name))
        )
        n_shapes += 1
        return sx, sid, geo

    # 1) opening states (behind everything that changes)
    for nm in order:
        b, s = ph[nm]
        if b < 0 or nm in progressive or nm in native or nm in written or not _drawn(by[0][nm]):
            continue
        if b == n - 1:  # never changes: plain static shape
            sx, _, _ = emit(by[0][nm], f"!!{nm}", by[0][nm].label)
            xml.append(sx)
            continue
        sx, sid, _ = emit(by[0][nm], f"{nm}@open")
        xml.append(sx)
        events.append((sid, t_ms[b + 1], "hide"))

    # 2) changing frames: one group per frame with every object changing at that frame
    for k in range(1, n):
        child, bb = [], [10**12, 10**12, -(10**12), -(10**12)]
        for nm in order:
            b, s = ph[nm]
            if (
                nm in progressive
                or nm in native
                or nm in written
                or not (b < k < s)
                or nm not in by[k]
                or not _drawn(by[k][nm])
            ):
                continue
            sx, _, geo = emit(by[k][nm], f"{nm}@{k}", adaptive=True)
            child.append(sx)
            bb = [min(bb[0], geo[0]), min(bb[1], geo[1]), max(bb[2], geo[0] + geo[2]), max(bb[3], geo[1] + geo[3])]
        if not child:
            continue
        gid = alloc()
        group_ids.add(gid)
        park = offstage
        xml.append(
            _group_xml("".join(child), bb, gid, f"m2p frame {k} ({t_ms[k]} ms)", dx=frame.slide_w if park else 0)
        )
        events.append((gid, t_ms[k], "snapin" if park else "show"))
        if k + 1 < n:
            events.append((gid, t_ms[k + 1], "hide"))
        else:
            events.append((gid, t_ms[k], "hide_after"))

    # 3) progressive drawing pieces: persistent group per frame, hidden at the final reveal
    piece_groups = []
    if progressive:
        from dataclasses import replace as _dc_replace

        for kk in range(1, n):
            child, bb = [], [10**12, 10**12, -(10**12), -(10**12)]
            for nm, prog in progressive.items():
                a0, a1 = prog[kk - 1], prog[kk]
                if a1 - a0 < 1e-6:
                    continue
                fin = final_by[nm]
                sp = _sub_path(fin.subpaths[0], a0, a1)
                if len(sp) < 4:
                    continue
                piece = _dc_replace(fin, subpaths=[sp], closed=[False])
                sx, _, geo = emit(piece, f"{nm}+{kk}", adaptive=True)
                child.append(sx)
                bb = [min(bb[0], geo[0]), min(bb[1], geo[1]), max(bb[2], geo[0] + geo[2]), max(bb[3], geo[1] + geo[3])]
            if child:
                gid = alloc()
                group_ids.add(gid)
                xml.append(_group_xml("".join(child), bb, gid, f"m2p draw {kk} ({t_ms[kk]} ms)"))
                events.append((gid, t_ms[kk], "show"))
                piece_groups.append(gid)
    for gid in piece_groups:
        events.append((gid, t_ms[n - 1], "hide"))

    # 3b) written objects
    if written:
        from dataclasses import replace as _dc_replace

        wgroups: dict[tuple, tuple] = {}
        for nm in order:
            w = written.get(nm)
            if w is None:
                continue
            fin, out_it, prog, km = final_by[nm], w["out"], w["prog"], w["km"]
            for kk in range(1, km):
                a0, a1 = prog[kk - 1], prog[kk]
                if a1 - a0 < 1e-6:
                    continue
                sps = _sub_paths_multi(fin.subpaths, a0, a1)
                if not sps:
                    continue
                piece = _dc_replace(out_it, subpaths=sps, closed=[False] * len(sps))
                sx, _, geo = emit(piece, f"{nm}+{kk}", adaptive=True)
                ch, bb = wgroups.get((kk, km), ([], [10**12, 10**12, -(10**12), -(10**12)]))
                ch.append(sx)
                bb = [min(bb[0], geo[0]), min(bb[1], geo[1]), max(bb[2], geo[0] + geo[2]), max(bb[3], geo[1] + geo[3])]
                wgroups[(kk, km)] = (ch, bb)
        for (kk, km), (ch, bb) in sorted(wgroups.items()):
            gid = alloc()
            group_ids.add(gid)
            xml.append(_group_xml("".join(ch), bb, gid, f"m2p write {kk} ({t_ms[kk]} ms)"))
            events.append((gid, t_ms[kk], "show"))
            events.append((gid, t_ms[km], "hide"))
        for nm in order:
            w = written.get(nm)
            if w is None:
                continue
            fin, out_it, km, k0, k1 = final_by[nm], w["out"], w["km"], w["k0"], w["k1"]
            # full outline: appears when the drawing completes, fades while the fill comes in
            outline = _dc_replace(out_it, subpaths=fin.subpaths, closed=list(fin.closed))
            sx, sid, _ = emit(outline, f"{nm}@outline", adaptive=True)
            xml.append(sx)
            t_end = max(t_ms[k1], t_ms[km] + 20)
            events.append((sid, t_ms[km], "show"))
            events.append((sid, t_ms[km], "fadeout", {"dur": t_end - t_ms[km], "smooth": w["smooth"], "path": ""}))
            if _drawn(fin):
                sx, sid, _ = emit(fin, f"!!{nm}", fin.label)
                xml.append(sx)
                events.append(
                    (sid, t_ms[k0], "fadein", {"dur": max(20, t_ms[k1] - t_ms[k0]), "smooth": w["smooth"], "path": ""})
                )

    # 4) closing states, revealed as each object settles
    # native fades (z-order: emitted at their place among the closing states)
    for nm in order:
        nv = native.get(nm)
        if nv is None or not _drawn(nv["item"]):
            continue
        it = nv["item"]
        # a zoom scales about the shape's own centre, so it keeps its own box
        own = nv["scale"] != 1.0
        sx, sid, _ = emit(it, f"!!{nm}" if nv["kind"] == "fadein" else f"{nm}@fade", it.label, own_box=own)
        xml.append(sx)
        events.append((sid, nv["t"], nv["kind"], nv))
    for nm in order:
        if nm not in in_final or nm in native or nm in written:
            continue
        b, s = ph[nm]
        if b == n - 1 and nm not in progressive:
            continue  # static, already emitted
        it = final_by[nm]
        if not _drawn(it):
            continue
        sx, sid, _ = emit(it, f"!!{nm}", it.label)
        xml.append(sx)
        t_show = t_ms[n - 1] if nm in progressive else t_ms[s]
        if t_show > 0:
            events.append((sid, t_show, "show"))

    # a group shown on the last frame is not needed: the closing states take over
    events = [e for e in events if e[2] != "hide_after"]
    timing = flipbook_timing_xml(events, auto_start=True, group_ids=group_ids)
    play_ms = max([t_ms[n - 1]] + [e[1] + (e[3]["dur"] if len(e) > 3 else 0) for e in events])
    return SlideSpec("".join(xml), timing=timing, play_ms=play_ms, n_shapes=n_shapes, n_events=len(events))


def _subsample(frames: list[Snapshot], rec_fps: float, fps: float) -> list[Snapshot]:
    step = max(1, int(round(rec_fps / fps)))
    idx = list(range(0, len(frames), step))
    if idx[-1] != len(frames) - 1:
        idx.append(len(frames) - 1)
    return [frames[i] for i in idx]


def text_slide_xml(lines: list[tuple[str, int, str]], slide_h: int) -> str:
    """Simple caption slide: lines of (text, size_pt, hex color)."""
    paras = "".join(
        f'<a:p><a:r><a:rPr lang="en-US" sz="{sz * 100}" dirty="0"><a:solidFill><a:srgbClr val="{col}"/>'
        f'</a:solidFill><a:latin typeface="Segoe UI"/></a:rPr><a:t>{escape(t)}</a:t></a:r></a:p>'
        for t, sz, col in lines
    )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Caption"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="609600" y="457200"/><a:ext cx="10972800" cy="{slide_h - 914400}"/>'
        f'</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" anchor="ctr"/><a:lstStyle/>{paras}</p:txBody></p:sp>'
    )


def support_tags(deps: dict, files: dict) -> dict:
    """Tags carrying what a code scene needs besides its own source: helper modules and data files it read."""
    tags = {}
    if deps:
        tags["M2P_DEPS_GZ_B64"] = base64.b64encode(gzip.compress(json.dumps(deps).encode(), mtime=0)).decode("ascii")
    if files:
        enc = {k: base64.b64encode(v).decode("ascii") for k, v in files.items()}
        tags["M2P_FILES_GZ_B64"] = base64.b64encode(gzip.compress(json.dumps(enc).encode(), mtime=0)).decode("ascii")
    return tags


def starts_by(play: Play, ir: SceneIR, opts: CompileOptions) -> str:
    """What starts an animation: "click", or "auto" when it follows the one before by itself."""
    if opts.pacing == "markers" or (opts.pacing == "click" and ir.uses_markers):
        return "click" if play.click_before else "auto"
    return "click" if opts.pacing == "click" else "auto"


def play_tags(play: Play) -> dict[str, str]:
    """The tags of the slides one animation makes."""
    tags = {"M2P_PLAY": str(play.index), "M2P_ANIMS": ",".join(play.animations)}
    if play.line:
        tags["M2P_LINE"] = str(play.line)  # lets the add-in show the code behind this slide
    return tags


def add_scene_tags(slides: list[dict], ir: SceneIR, opts: CompileOptions, uid: str, extra: dict | None, source: bool):
    """Complete the slides' tags: which scene they belong to and, on the first slide, all it takes to edit the
    animation again from the presentation alone."""
    src_blob = base64.b64encode(gzip.compress((ir.source if source else "").encode("utf-8"))).decode("ascii")
    digest = hashlib.sha256((ir.source + json.dumps(ir.params, sort_keys=True, default=str)).encode()).hexdigest()[:16]
    for i, tags in enumerate(slides):
        own = dict(tags)
        tags.clear()
        tags.update({"M2P_SCENE_UID": uid, "M2P_SCENE": ir.scene_name, **own, "M2P_INDEX": str(i)})
    slides[0].update(
        {
            "M2P_SOURCE_GZ_B64": src_blob,
            **(support_tags(ir.deps, ir.files) if source else {}),
            "M2P_PARAMS": json.dumps(
                {k: v for k, v in ir.params.items() if not k.startswith("_")}, sort_keys=True, default=str
            ),
            "M2P_OPTIONS": json.dumps(asdict(opts), sort_keys=True),
            "M2P_HASH": digest,
            "M2P_VERSION": VERSION,
            "M2P_SLIDE_COUNT": str(len(slides)),
            **{k.upper(): str(v) for k, v in (extra or {}).items()},
        }
    )


def compile_scene(
    ir: SceneIR,
    opts: CompileOptions,
    out_path: str | None = None,
    deck: DeckWriter | None = None,
    overlay_xml: str = "",
    notes: str = "",
    auto_start: bool = False,
    extra_tags: dict | None = None,
    embed_source: bool = True,
    on_play=None,
) -> Report:
    """overlay_xml: native shapes (titles etc.) drawn on top of every slide of the scene;
    give them ids >= 2_000_000 and !!-names so Morph keeps them still.
    notes: speaker notes on every slide of the scene. auto_start: the first animation starts
    as soon as the scene's first slide appears (no extra click). on_play(i, n): called before each play."""
    frame = Frame(ir.frame_width, ir.frame_height, opts.slide_width_emu)
    uid = uuid.uuid4().hex[:12]
    specs: list[SlideSpec] = []
    rep = Report()

    # one grid per object for the whole scene: Morph pairs shapes across plays, not just within one
    grid = res_map([ir.initial] + [f for p in ir.plays for f in p.frames], frame)
    first = _static_slide(ir.initial, frame, morph_names=True, res=grid)
    first.tags = {"M2P_ROLE": "start"}
    specs.append(first)
    current = ir.initial

    for play in ir.plays:
        if on_play:
            on_play(play.index, len(ir.plays))
        if play.kind == "wait" and len(play.frames) <= 1:
            if opts.pacing == "auto":
                specs[-1].leave, specs[-1].leave_ms = "auto", specs[-1].leave_ms + int(play.run_time * 1000)
            continue
        strategy, reasons = choose_strategy(play, frame, opts)
        densify = max(1, opts.densify)
        flip_fps = opts.flip_fps
        if strategy == "morph" and opts.mode == "auto" and len(play.frames) > 1:
            # A Morph play costs two full keyframe slides. If every changing object compiles to a
            # native PowerPoint effect (fade, zoom, motion path, Write, progressive drawing),
            # one slide with no per-frame copies reproduces it more exactly and more cheaply.
            probe = _flipbook_slide(_subsample(play.frames, ir.fps, flip_fps), frame, offstage=opts.offstage, res=grid)
            if 'name="m2p frame ' not in probe.shapes:
                strategy = "flipbook"
                reasons = reasons + ["every change maps to a native effect: one slide, no per-frame copies"]
        if strategy == "flipbook" and opts.mode == "auto":
            fr = _subsample(play.frames, ir.fps, flip_fps)
            cost = _phases(fr)[3]
            if cost > opts.max_flip_shapes:
                nk = plan_densify(play.frames, opts) if not (set(play.animations) & DRAW_ANIMS) else None
                if nk is not None and nk * len(play.frames[-1].items) < cost:
                    strategy, densify = "morph", nk
                    reasons.append(
                        f"flipbook would need {cost} shapes; densified Morph x{nk} "
                        f"stays within {opts.densify_tol} units"
                    )
                else:
                    while (
                        flip_fps > 12 and _phases(_subsample(play.frames, ir.fps, flip_fps))[3] > opts.max_flip_shapes
                    ):
                        flip_fps = max(12, flip_fps / 1.5)
                    reasons.append(f"weight budget: flipbook fps reduced to {flip_fps:.0f}")
        rep.plays.append(
            {
                "index": play.index,
                "animations": play.animations,
                "run_time": play.run_time,
                "strategy": strategy,
                "reasons": reasons,
            }
        )
        lead = "auto" if auto_start and not rep.plays[:-1] else starts_by(play, ir, opts)
        start = play.frames[0]
        base_tags = play_tags(play)
        if strategy == "morph":
            if opts.shims and not _same(current, start):
                shim = _static_slide(start, frame, morph_names=True, res=grid)
                shim.tags = dict(base_tags, M2P_ROLE="shim")
                specs[-1].leave = lead
                shim.leave, shim.leave_ms = "auto", 0
                specs.append(shim)
            else:
                specs[-1].leave = lead
            nk = densify
            n = len(play.frames)
            for k in range(1, nk + 1):
                snap = play.frames[int(round(k * (n - 1) / nk))]
                key = _static_slide(snap, frame, morph_names=True, res=grid)
                key.arrive, key.arrive_ms = "morph", int(round(play.run_time * 1000 / nk))
                key.tags = dict(base_tags, M2P_ROLE="keyframe", M2P_SUB=f"{k}/{nk}")
                if k < nk:
                    key.leave, key.leave_ms = "auto", 0
                specs.append(key)
            current = play.frames[-1]
        else:
            frames = _subsample(play.frames, ir.fps, flip_fps)
            fb = _flipbook_slide(frames, frame, offstage=opts.offstage, res=grid)
            fb.tags = dict(base_tags, M2P_ROLE="flipbook", M2P_FRAMES=str(len(frames)))
            specs[-1].leave = lead
            specs.append(fb)
            current = play.frames[-1]
        rep.plays[-1]["slides"] = len(specs)

    add_scene_tags([s.tags for s in specs], ir, opts, uid, extra_tags, embed_source)

    own_deck = deck is None
    if own_deck:
        deck = DeckWriter(frame.slide_h, ir.background, frame.slide_w)
    for s in specs:
        trans = transition_xml(s.arrive, s.arrive_ms, s.advance_ms, adv_click=(s.leave == "click"))
        deck.add_slide(
            s.shapes + overlay_xml, transition=trans, timing=s.timing, tags=s.tags, images=ir.images, notes=notes
        )
        rep.shapes += s.n_shapes
        rep.timing_events += s.n_events
    name = specs[0].tags.get("M2P_NAME") or ir.scene_name
    deck.scenes = getattr(deck, "scenes", []) + [
        {"uid": uid, "scene": ir.scene_name, "name": name, "slides": len(specs)}
    ]
    rep.slides = len(specs)
    if own_deck:
        deck.set_presentation_tags({"M2P_VERSION": VERSION, "M2P_SCENES": json.dumps(deck.scenes)})
        deck.save(out_path)
    return rep
