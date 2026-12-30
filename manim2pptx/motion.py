"""How one object moves during an animation, as values Impress can animate on a single shape: position, size,
rotation, skew, opacity and colour, sampled from Manim's own frames.

Any motion that keeps parallel lines parallel fits, whatever path or rate it follows: shifts, zooms,
rotations, a grid under a linear map, a line being drawn. What changes form does not (a curve becoming
another curve); ``follow`` then returns None and the compiler shows copies of the frames instead."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .drawingml import Frame

FIT_PX = 0.75  # how far a point may be from where Manim puts it, in pixels at 1080p
STROKE_PX = 1.5  # how much thicker or thinner an outline may get while its shape is stretched
SWAP_PX = 0.25  # from this difference on, the exact final shape replaces the moved one at the end
GROW = 1.3  # a shape that grows more than this is drawn at its largest size, or it would look blurred
GROW_LINE = 3.0  # the same for a straight line, which only gets longer
MAX_EDGES = 12  # outlines with more straight edges than this are not taken apart
CHANNEL_PX = 0.15  # values that change the picture less than this are left out


@dataclass
class Motion:
    item: object  # the shape as it is drawn; every value below is relative to it
    channels: dict[str, tuple[list[float], list]] = field(default_factory=dict)  # name -> (times in ms, values)
    show_ms: int | None = None  # appears then (None: there from the start)
    hide_ms: int | None = None  # disappears then (None: stays)
    first: object | None = None  # an exact copy to show until show_ms
    last: object | None = None  # an exact copy to show from hide_ms on

    @property
    def passing(self) -> bool:
        """Only there for a while, without moving."""
        there = self.show_ms is not None and self.hide_ms is not None
        return there and not self.channels and self.first is None and self.last is None


def extents(subpaths: list) -> tuple[np.ndarray, np.ndarray]:
    """The box around Manim's cubics themselves, not around their control points."""
    lo, hi = np.full(2, np.inf), np.full(2, -np.inf)
    for sp in subpaths:
        n = len(sp) // 4 * 4
        c = sp[:n].reshape(-1, 4, 2)
        a, b, d = (
            -c[:, 0] + 3 * c[:, 1] - 3 * c[:, 2] + c[:, 3],
            2 * (c[:, 0] - 2 * c[:, 1] + c[:, 2]),
            c[:, 1] - c[:, 0],
        )
        cand = [c[:, 0], c[:, 3]]
        with np.errstate(all="ignore"):  # turning points: 3a t² + 3b t + 3d = 0 (b holds 2·b)
            disc = np.sqrt(np.maximum(b * b - 4 * a * d, 0))
            roots = [(-b + disc) / (2 * a), (-b - disc) / (2 * a), -d / b]
        for t in roots:
            t = np.where(np.isfinite(t) & (t > 0) & (t < 1), t, 0.0)
            s = 1 - t
            cand.append(s**3 * c[:, 0] + 3 * s * s * t * c[:, 1] + 3 * s * t * t * c[:, 2] + t**3 * c[:, 3])
        for p in cand:
            lo, hi = np.minimum(lo, p.min(axis=0)), np.maximum(hi, p.max(axis=0))
    return lo, hi


def visible_alpha(it) -> tuple[float, float]:
    """(fill, outline) opacity; 0 when there is none."""
    if getattr(it, "image_key", ""):
        return float(it.alpha), 0.0
    fill = float(np.max(it.fill[:, 3])) if len(it.fill) else 0.0
    stroke = float(np.max(it.stroke[:, 3])) if len(it.stroke) and it.stroke_width > 0 else 0.0
    return fill, stroke


def _rgb(rgbas) -> tuple | None:
    return tuple(np.round(rgbas[0, :3], 3)) if len(rgbas) else None


def _thin(ts: list, vs: np.ndarray, tol: float) -> tuple[list, np.ndarray]:
    """Leave out the samples a straight line between its neighbours reproduces within tol (Douglas-Peucker)."""
    vs = vs.reshape(len(ts), -1)
    t = np.array(ts, dtype=float)
    keep = {0, len(ts) - 1}
    todo = [(0, len(ts) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        k = (t[a + 1 : b] - t[a]) / max(1e-9, t[b] - t[a])
        off = np.abs(vs[a + 1 : b] - (vs[a] + k[:, None] * (vs[b] - vs[a]))).max(axis=1)
        m = int(off.argmax())
        if off[m] > tol:
            keep.add(a + 1 + m)
            todo += [(a, a + 1 + m), (a + 1 + m, b)]
    idx = sorted(keep)
    return [ts[i] for i in idx], vs[idx]


def _direction(p: np.ndarray, tol: float) -> np.ndarray | None:
    """The unit direction of points on one straight line (from the first towards the last); None if they aren't."""
    q = p - p.mean(axis=0)
    _, sv, vt = np.linalg.svd(q, full_matrices=False)
    if sv[1] / math.sqrt(len(p)) > tol:
        return None
    d = vt[0] if (p[-1] - p[0]) @ vt[0] >= 0 else -vt[0]
    return d


def _linear_parts(pts: list[np.ndarray], ref: np.ndarray, centre: np.ndarray, tol: float, thick=None):
    """Per frame (2x2 matrix, new centre) taking the reference points to the frame's; None if one doesn't fit.
    ``thick``: per frame, how thick the outline is compared with the reference's."""
    out = []
    u = _direction(ref, tol / 4)
    if u is not None:  # a straight line: turn it and change its length, but never its thickness
        along = (ref - centre) @ u
        perp, v = np.array([-u[1], u[0]]), u
        for p, wide in zip(pts, thick or [1.0] * len(pts), strict=True):
            d = _direction(p, tol)
            if d is None:
                return None
            size = float(np.abs(p - p.mean(axis=0)).max())
            if size > tol / 10:
                v = d
            fit = np.polyfit(along, (p - p.mean(axis=0)) @ v, 1)
            if fit[0] < 0:  # drawn from its other end
                v, fit = -v, -fit
            c = p.mean(axis=0) + fit[1] * v
            if np.abs(c + np.outer(fit[0] * along, v) - p).max() > tol:
                return None
            w = np.array([-v[1], v[0]])
            out.append((fit[0] * np.outer(v, u) + wide * np.outer(w, perp), c))
        return out
    q = np.c_[ref - centre, np.ones(len(ref))]
    inv = np.linalg.pinv(q)
    for p in pts:
        m = inv @ p
        if np.abs(q @ m - p).max() > tol:
            return None
        out.append((m[:2].T, m[2]))
    return out


def follow(items: list, t_ms: list[int], frame: Frame) -> list[Motion] | None:
    """The motion of one object given its item in every frame (None where it is absent): one shape, or its
    fill and its edges apart where stretching the whole would spoil the outline."""
    items = _in_view(items, frame)
    whole = _follow(items, t_ms, frame)
    if whole is not None:
        return [whole]
    seen = [it for it in items if it is not None]
    if not seen or getattr(seen[0], "image_key", "") or any(i.stroke_width <= 0 or not len(i.stroke) for i in seen):
        return None
    if len({tuple(len(s) for s in i.subpaths) for i in seen}) != 1:
        return None
    edges = [(s, e) for s, sp in enumerate(seen[0].subpaths) for e in range(0, len(sp) - 3, 4)]
    if len(edges) > MAX_EDGES:
        return None
    parts = []
    if any(visible_alpha(i)[0] > 1e-3 for i in seen):
        parts.append(_follow([it and replace(it, stroke_width=0.0) for it in items], t_ms, frame))
    for s, e in edges:
        # round ends close the corners between the edges
        parts.append(_follow([it and _edge(it, s, e) for it in items], t_ms, frame))
        if parts[-1] is None:
            return None
    if any(m is None for m in parts):
        return None
    if items[0] is not None:
        still = 0
        while still + 1 < len(items) and items[still + 1] is not None and _identical(items[still + 1], items[0]):
            still += 1
        for m in parts:
            m.first, m.show_ms = None, t_ms[still]
        parts[0].first = items[0]
    for m in parts:
        m.last = None
    if items[-1] is not None:
        for m in parts:
            m.hide_ms = t_ms[-1]
        parts[-1].last = items[-1]
    return parts


def _in_view(items: list, frame: Frame) -> list:
    """Straight lines without the part that is never on the slide. Impress moves a shape as a picture of its
    whole box, so a grid that reaches far beyond the slide would be slow for nothing."""
    seen = [it for it in items if it is not None]
    if any(getattr(it, "image_key", "") or len(it.subpaths) != 1 or visible_alpha(it)[0] > 1e-3 for it in seen):
        return items
    pts = [it.subpaths[0] for it in seen]
    tol = FIT_PX * frame.slide_w / 1920.0 / frame.s / 4
    ref = max(pts, key=lambda p: np.abs(p[-1] - p[0]).max(), default=None)
    if ref is None or any(len(p) != len(ref) for p in pts) or _direction(ref, tol) is None:
        return items
    way = ref[-1] - ref[0]
    if way @ way < tol * tol:
        return items
    along = (ref - ref[0]) @ way / (way @ way)  # 0 at one end of the line, 1 at the other
    lo, hi, ends = 1.0, 0.0, []
    for p, it in zip(pts, seen, strict=True):
        fit = np.polyfit(along, p, 1)
        if np.abs(np.outer(along, fit[0]) + fit[1] - p).max() > tol:
            return items
        ends.append(fit)
        margin = 0.02 * frame.fw + it.stroke_width
        a, b = 0.0, 1.0
        for c, half in ((0, frame.fw / 2 + margin), (1, frame.fh / 2 + margin)):
            if abs(fit[0][c]) < 1e-9:
                if abs(fit[1][c]) > half:
                    a, b = 1.0, 0.0
                continue
            cut = sorted(((-half - fit[1][c]) / fit[0][c], (half - fit[1][c]) / fit[0][c]))
            a, b = max(a, cut[0]), min(b, cut[1])
        if a < b:
            lo, hi = min(lo, a), max(hi, b)
    if hi - lo > 0.95 or hi <= lo:
        return items
    at = np.linspace(lo, hi, 4)[:, None]
    cut = iter([replace(it, subpaths=[at * f[0] + f[1]]) for it, f in zip(seen, ends, strict=True)])
    return [it and next(cut) for it in items]


def _edge(it, s: int, e: int):
    none = np.empty((0, 4))
    return replace(
        it, subpaths=[it.subpaths[s][e : e + 4]], closed=[False], fill=none, cap="ROUND", bg_stroke_width=0.0
    )


def _follow(items: list, t_ms: list[int], frame: Frame) -> Motion | None:
    """The motion of one object as a single shape."""
    n = len(items)
    px = frame.slide_w / 1920.0
    alphas = [visible_alpha(it) if it is not None else (0.0, 0.0) for it in items]
    seen = [k for k in range(n) if max(alphas[k]) > 1e-3 and extents_ok(items[k])]
    if not seen:
        return None
    a, b = seen[0], seen[-1]
    its = items[a : b + 1]
    for k in range(1, len(its)):  # comes and goes: invisible in between, where it was last
        if a + k not in seen:
            its[k], alphas[a + k] = its[k - 1], (0.0, 0.0)
    ts = t_ms[a : b + 1]
    one = its[0]
    key = getattr(one, "image_key", "")
    if any(getattr(i, "image_key", "") != key or len(i.subpaths) != len(one.subpaths) for i in its):
        return None
    if any(len(x) != len(y) for i in its for x, y in zip(i.subpaths, one.subpaths, strict=True)):
        return None
    pts = [frame.to_emu(np.vstack(i.subpaths)) for i in its]

    # which frame the shape is drawn as: the first, unless it grows a lot or starts as (nearly) nothing
    size = np.array([math.hypot(*(p.max(axis=0) - p.min(axis=0))) for p in pts])
    area = np.array([float(np.prod(np.maximum(p.max(axis=0) - p.min(axis=0), px))) for p in pts])
    peak = max(max(x) for x in alphas[a : b + 1])
    strong = [k for k in range(len(its)) if max(alphas[a + k]) > 0.98 * peak]
    r = 0 if a == 0 and 0 in strong else strong[-1] if area[strong[-1]] <= 3 * area[strong[0]] else strong[0]
    line = all(_direction(p, FIT_PX * px / 4) is not None for p in pts)
    if size[r] * (GROW_LINE if line else GROW) < size.max():
        r = int(size.argmax())
    ref = its[r]
    lo, hi = extents(ref.subpaths)
    box = frame.to_emu(np.array([lo, hi]))
    centre, half = box.mean(axis=0), np.maximum(np.abs(box[1] - box[0]) / 2, px)
    thick = [i.stroke_width / ref.stroke_width for i in its] if line and ref.stroke_width > 0 else None
    parts = _linear_parts(pts, pts[r], centre, FIT_PX * px, thick)
    if parts is None:
        return None

    # opacity: fill and outline must fade together
    top = [max(x[c] for x in alphas[a : b + 1]) for c in (0, 1)]
    rel = []
    for f, s in alphas[a : b + 1]:
        shares = [v / m for v, m in zip((f, s), top, strict=True) if m > 1e-3]
        if max(shares) - min(shares) > 0.03:
            return None
        rel.append(max(shares))
    if not key and any(len(i.fill) != len(ref.fill) or len(i.stroke) != len(ref.stroke) for i in its):
        return None
    look = ref
    if not key and max(top) > 0:  # drawn at its strongest; the opacity is animated
        look = replace(ref, fill=_strength(ref.fill, top[0]), stroke=_strength(ref.stroke, top[1]))
    elif key:
        look = replace(ref, alpha=top[0])

    # position, size, rotation and skew: matrix = rotation x skew x scale
    rows, turn, lean, stretch = [], 0.0, 0.0, 0.0
    for (m, c), it in zip(parts, its, strict=True):
        sx = math.hypot(m[0, 0], m[1, 0])
        if sx > 1e-6:
            th = math.atan2(m[1, 0], m[0, 0])
            turn += (th - turn + math.pi) % (2 * math.pi) - math.pi
        cos, sin = math.cos(turn), math.sin(turn)
        sy = -sin * m[0, 1] + cos * m[1, 1]
        if sy < -1e-6:
            return None  # mirrored: no effect does that
        if sy > 1e-4:
            lean = (cos * m[0, 1] + sin * m[1, 1]) / sy
        rows.append([(c[0] - centre[0]) / frame.slide_w, (c[1] - centre[1]) / frame.slide_h, sx, sy, turn, lean])
        if top[1] > 1e-3:
            sv = np.linalg.svd(m, compute_uv=False)
            wide = frame.s / px
            off = max(abs(it.stroke_width - ref.stroke_width * k) for k in sv) * wide
            if min(sv) < 0.02:  # collapsing to a line or a point: nothing to see
                off = 0.0
            if line:
                off = 0.0
            stretch = max(stretch, off)
            if off > STROKE_PX:
                return None
    v = np.array(rows)
    reach = float(np.hypot(*half))
    tol = CHANNEL_PX * px
    motion = Motion(look)
    for name, col, rest, eps in (
        ("x", 0, 0.0, tol / frame.slide_w),
        ("y", 1, 0.0, tol / frame.slide_h),
        ("width", 2, 1.0, tol / half[0]),
        ("height", 3, 1.0, tol / half[1]),
        ("rotate", 4, 0.0, tol / reach),
        ("skewX", 5, 0.0, tol / half[1]),
    ):
        if np.abs(v[:, col] - rest).max() > eps:
            times, vals = _thin(ts, v[:, col], eps / 2)
            motion.channels[name] = (times, (np.degrees(vals) if name == "rotate" else vals).ravel().tolist())
    if min(rel) < 0.995:
        times, vals = _thin(ts, np.array(rel), 0.004)
        motion.channels["opacity"] = (times, vals.ravel().tolist())
    for name, of, on in (("fill-color", "fill", top[0]), ("stroke-color", "stroke", top[1])):
        if key or on <= 1e-3:
            continue
        cols = [getattr(i, of) for i in its]
        if all(np.allclose(c[:, :3], cols[0][:, :3], atol=2e-3) for c in cols):
            continue
        if any(len(c) != 1 for c in cols):
            return None  # Impress animates one colour, not a gradient
        times, vals = _thin(ts, np.array([_rgb(c) for c in cols]), 0.006)
        motion.channels[name] = (times, [tuple(x) for x in vals])

    # exact copies where the moving shape is not quite what Manim shows
    same_start = r == 0 and all(np.array_equal(getattr(look, k), getattr(its[0], k)) for k in ("fill", "stroke"))
    if a > 0:
        motion.show_ms = t_ms[a]
    elif not (same_start or (key and rel[0] > 0.995 and r == 0)):
        still = 0
        while still + 1 < len(its) and _identical(its[still + 1], its[0]):
            still += 1
        motion.first, motion.show_ms = its[0], ts[still]
    if b < n - 1:
        motion.hide_ms = t_ms[b + 1]
    elif top[1] > 1e-3 and (stretch > SWAP_PX or np.abs(v[-1, [2, 3, 5]] - [1, 1, 0]).max() > 0.01):
        # at rest Impress draws the outline anew, as thick as the shape is stretched
        motion.last, motion.hide_ms = items[-1], t_ms[-1]
    return motion


def _identical(x, y) -> bool:
    return x.geom_key() == y.geom_key() and x.style_key() == y.style_key()


def _strength(rgbas: np.ndarray, top: float) -> np.ndarray:
    """The same colours, with the strongest one at opacity ``top``."""
    if not len(rgbas) or float(np.max(rgbas[:, 3])) <= 1e-6:
        return rgbas
    out = rgbas.copy()
    out[:, 3] = np.clip(out[:, 3] * top / float(np.max(rgbas[:, 3])), 0, 1)
    return out


def grown(items: list, frame: Frame) -> list[float] | None:
    """An outline that only gets longer, redrawn in full in every frame (always_redraw, ParametricFunction): how
    much of the last frame's path each frame shows, as compiler._sub_path counts it. None if it isn't one."""
    last = items[-1]
    if last is None or getattr(last, "image_key", "") or len(last.subpaths) != 1 or visible_alpha(last)[0] > 1e-3:
        return None
    if any(i is not None and (len(i.subpaths) != 1 or i.style_key() != last.style_key()) for i in items):
        return None
    tol = FIT_PX * frame.slide_w / 1920.0 / frame.s
    path, along, share = _measured(last.subpaths[0])
    if along[-1] < 1e-6:
        return None
    out = []
    for it in items:
        if it is None:
            out.append(0.0)
            continue
        p, at, _ = _measured(it.subpaths[0])
        size = min(float(at[-1]), float(along[-1]))
        ls = np.linspace(0, size, 24)
        off = [np.interp(ls, at, p[:, c]) - np.interp(ls, along, path[:, c]) for c in (0, 1)]
        if at[-1] > along[-1] + tol or np.hypot(*off).max() > tol:
            return None
        out.append(float(np.interp(size, along, share)))
    out[-1] = 1.0
    return out if all(y >= x - 1e-6 for x, y in zip(out, out[1:], strict=False)) and out[0] < 1 else None


def _measured(sp: np.ndarray, steps: int = 12) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points along the path, length up to each, share of the path's cubics up to each)."""
    c = sp[: len(sp) // 4 * 4].reshape(-1, 4, 2)
    t = np.linspace(0, 1, steps + 1)[None, :, None]
    s = 1 - t
    p = s**3 * c[:, None, 0] + 3 * s * s * t * c[:, None, 1] + 3 * s * t * t * c[:, None, 2] + t**3 * c[:, None, 3]
    share = (np.arange(len(c))[:, None] + np.linspace(0, 1, steps + 1)[None]) / len(c)
    p, share = p.reshape(-1, 2), share.ravel()
    return p, np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))]), share


def extents_ok(it) -> bool:
    """False for an object that has shrunk to a point."""
    p = np.vstack(it.subpaths)
    return bool(len(p)) and float((p.max(axis=0) - p.min(axis=0)).max()) > 1e-5
