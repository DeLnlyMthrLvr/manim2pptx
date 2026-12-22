"""Serialize IR Items into native PresentationML/DrawingML shape XML (custGeom freeforms)."""

from __future__ import annotations

import math
from xml.sax.saxutils import quoteattr

import numpy as np

SLIDE_W = 12192000  # 16:9, 13.333 in
SLIDE_H = 6858000
PATH_RES = 100000  # normalized path coordinate space per bounding box

CAP = {"AUTO": "flat", "BUTT": "flat", "ROUND": "rnd", "SQUARE": "sq"}
JOIN = {
    "AUTO": '<a:miter lim="800000"/>',
    "MITER": '<a:miter lim="800000"/>',
    "ROUND": "<a:round/>",
    "BEVEL": "<a:bevel/>",
}


class Frame:
    """Maps Manim scene units to EMU."""

    def __init__(self, frame_width: float, frame_height: float, slide_w: int = SLIDE_W):
        self.fw, self.fh = frame_width, frame_height
        self.slide_w = int(slide_w)
        self.s = self.slide_w / frame_width
        self.slide_h = int(round(frame_height * self.s))

    def to_emu(self, xy: np.ndarray) -> np.ndarray:
        out = np.empty_like(xy)
        out[:, 0] = (xy[:, 0] + self.fw / 2) * self.s
        out[:, 1] = (self.fh / 2 - xy[:, 1]) * self.s
        return out


def _hex(rgba) -> str:
    r, g, b = (max(0, min(255, int(round(c * 255)))) for c in rgba[:3])
    return f"{r:02X}{g:02X}{b:02X}"


def _clr(rgba) -> str:
    a = max(0.0, min(1.0, float(rgba[3])))
    if a >= 0.9995:
        return f'<a:srgbClr val="{_hex(rgba)}"/>'
    return f'<a:srgbClr val="{_hex(rgba)}"><a:alpha val="{int(round(a * 100000))}"/></a:srgbClr>'


def _paint(rgbas: np.ndarray, grad_angle: float | None) -> str:
    if len(rgbas) == 0 or float(np.max(rgbas[:, 3])) <= 1e-4:
        return "<a:noFill/>"
    if len(rgbas) > 1 and len({_clr(c) for c in rgbas}) == 1:
        rgbas = rgbas[:1]  # equal stops: a solid colour, lossless
    if len(rgbas) == 1 or grad_angle is None:
        return f"<a:solidFill>{_clr(rgbas[0])}</a:solidFill>"
    stops = "".join(
        f'<a:gs pos="{int(round(100000 * i / (len(rgbas) - 1)))}">{_clr(c)}</a:gs>' for i, c in enumerate(rgbas)
    )
    ang = int(round((grad_angle % 360) * 60000))
    return f'<a:gradFill rotWithShape="1"><a:gsLst>{stops}</a:gsLst><a:lin ang="{ang}" scaled="0"/></a:gradFill>'


def res_for_extent(px: float) -> int:
    """Path grid for a shape spanning ``px`` pixels at 1080p: ~1/16 px, power of two."""
    return int(min(PATH_RES, max(256, 2 ** math.ceil(math.log2(max(1.0, px * 16))))))


# ----------------------------------------------------------------------------- curve simplification
_TS = np.array([0.0, 0.25, 0.5, 0.75])


def _bez_eval(c: np.ndarray, t: np.ndarray) -> np.ndarray:
    t = t[:, None]
    mt = 1 - t
    return mt**3 * c[0] + 3 * mt * mt * t * c[1] + 3 * mt * t * t * c[2] + t**3 * c[3]


def _unit(v):
    n = float(np.hypot(*v))
    return v / n if n > 1e-9 else None


def _fit_run(cs: np.ndarray, tol: float):
    """One cubic replacing the cubics cs (k,4,2), keeping end points and end tangents
    (Schneider's least-squares step on chord-length parameters). None if error > tol."""
    p0, p3 = cs[0, 0], cs[-1, 3]
    t0 = _unit(cs[0, 1] - p0) if _unit(cs[0, 1] - p0) is not None else _unit(cs[0, 2] - p0)
    t1 = _unit(cs[-1, 2] - p3) if _unit(cs[-1, 2] - p3) is not None else _unit(cs[-1, 1] - p3)
    if t0 is None or t1 is None:
        return None
    pts = np.vstack([_bez_eval(c, _TS) for c in cs] + [p3[None]])
    seg = np.hypot(*np.diff(pts, axis=0).T)
    L = float(seg.sum())
    if L < 1e-9:
        return None
    u = np.concatenate([[0], np.cumsum(seg)]) / L
    b0, b1, b2, b3 = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u**3
    A1, A2 = b1[:, None] * t0, b2[:, None] * t1
    tmp = pts - (b0 + b1)[:, None] * p0 - (b2 + b3)[:, None] * p3
    C = np.array([[np.sum(A1 * A1), np.sum(A1 * A2)], [np.sum(A1 * A2), np.sum(A2 * A2)]])
    X = np.array([np.sum(A1 * tmp), np.sum(A2 * tmp)])
    det = C[0, 0] * C[1, 1] - C[0, 1] ** 2
    chord = float(np.hypot(*(p3 - p0)))
    if abs(det) > 1e-12:
        a1 = (X[0] * C[1, 1] - X[1] * C[0, 1]) / det
        a2 = (C[0, 0] * X[1] - C[0, 1] * X[0]) / det
    else:
        a1 = a2 = chord / 3
    if a1 < 1e-6 * L or a2 < 1e-6 * L:
        a1 = a2 = chord / 3
    c = np.array([p0, p0 + a1 * t0, p3 + a2 * t1, p3])
    err = float(np.max(np.hypot(*(_bez_eval(c, u) - pts).T)))
    return c if err <= tol else None


def simplify_subpath(sp: np.ndarray, tol: float) -> np.ndarray:
    """Merge runs of consecutive cubics that one cubic reproduces within tol (same units)."""
    n = len(sp) // 4
    if n < 3:
        return sp
    cs = sp[: n * 4].reshape(n, 4, 2)
    out, i = [], 0
    while i < n:
        best, bj = cs[i], i
        step, j = 1, i + 1
        # grow the run geometrically, then bisect back to the longest run that fits
        lo, hi = i, None
        while True:
            j = min(n - 1, lo + step) if hi is None else (lo + hi) // 2
            if hi is not None and j <= lo:
                break
            c = _fit_run(cs[i : j + 1], tol)
            if c is not None:
                best, bj, lo = c, j, j
                if hi is None:
                    if j == n - 1:
                        break
                    step *= 2
            else:
                hi = j
            if hi is not None and hi - lo <= 1:
                break
        out.append(best)
        i = bj + 1
    return np.vstack(out).reshape(-1, 2)


def item_geometry(
    item, frame: Frame, adaptive: bool = False, res: int | None = None, simplify_px: float = 0.0, box=None
):
    """Return (off_x, off_y, cx, cy, path_xml) with path normalized to the bounding box.

    adaptive=True picks a coarser path grid for small shapes (~1/16 px at 1080p), used for
    flipbook in-between frames where Morph-stable path data does not matter.
    """
    emu = [frame.to_emu(sp) for sp in item.subpaths]
    if simplify_px > 0:
        tol = simplify_px * frame.slide_w / 1920.0
        emu = [simplify_subpath(sp, tol) for sp in emu]
    if box is None:
        allp = np.vstack(emu)
        mn, mx = allp.min(axis=0), allp.max(axis=0)
    else:  # a fixed box in EMU (x0, y0, x1, y1), shared by every keyframe of the object: see compiler.res_map
        mn, mx = np.array(box[:2], dtype=float), np.array(box[2:], dtype=float)
    ext = np.maximum(mx - mn, 1.0)
    if res is None:
        res = res_for_extent(float(max(ext)) / frame.slide_w * 1920.0) if adaptive else PATH_RES
    parts = []
    for sp, closed in zip(emu, item.closed):
        q = np.rint((sp - mn) / ext * res).astype(np.int64)
        seg = [f'<a:moveTo><a:pt x="{q[0, 0]}" y="{q[0, 1]}"/></a:moveTo>']
        for i in range(0, len(q) - 3, 4):
            seg.append(
                "<a:cubicBezTo>"
                f'<a:pt x="{q[i + 1, 0]}" y="{q[i + 1, 1]}"/>'
                f'<a:pt x="{q[i + 2, 0]}" y="{q[i + 2, 1]}"/>'
                f'<a:pt x="{q[i + 3, 0]}" y="{q[i + 3, 1]}"/></a:cubicBezTo>'
            )
        if closed:
            seg.append("<a:close/>")
        parts.append("".join(seg))
    path = f'<a:path w="{res}" h="{res}">{"".join(parts)}</a:path>'
    return int(round(mn[0])), int(round(mn[1])), int(round(ext[0])), int(round(ext[1])), path


def _grad_angle(item, frame: Frame):
    if item.grad is None:
        return None
    a, b = frame.to_emu(np.array([item.grad[0], item.grad[1]], dtype=float))
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _ln(width_units: float, rgbas: np.ndarray, frame: Frame, cap: str, join: str, ang) -> str:
    if width_units <= 0 or len(rgbas) == 0 or float(np.max(rgbas[:, 3])) <= 1e-4:
        return "<a:ln><a:noFill/></a:ln>"
    w = max(1, int(round(width_units * frame.s)))
    return f'<a:ln w="{w}" cap="{CAP.get(cap, "flat")}">{_paint(rgbas, ang)}{JOIN.get(join, JOIN["AUTO"])}</a:ln>'


def picture_xml(item, frame: Frame, alloc, name: str, geometry=None) -> tuple[str, int]:
    """<p:pic> for an ImageItem; r:embed carries a token the writer swaps for a real rId."""
    off_x, off_y, cx, cy, _ = geometry or item_geometry(item, frame)
    sid = alloc()
    amt = "" if item.alpha >= 0.9995 else f'<a:alphaModFix amt="{int(round(item.alpha * 100000))}"/>'
    return (
        f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name={quoteattr(name)} descr="image"/>'
        f'<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="M2PIMG_{item.image_key}">{amt}</a:blip>'
        f'<a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="{off_x}" y="{off_y}"/>'
        f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
    ), sid


def shape_xml(
    item, frame: Frame, alloc, name: str, descr: str = "", geometry=None, res: int | None = None, box=None
) -> tuple[str, int]:
    """One <p:sp> (plus an optional background-stroke twin). Returns (xml, main_shape_id).

    ``alloc()`` hands out slide-unique shape ids.
    """
    if getattr(item, "image_key", ""):
        return picture_xml(item, frame, alloc, name, geometry)
    off_x, off_y, cx, cy, path = geometry or item_geometry(item, frame, res=res, box=box)
    ang = _grad_angle(item, frame)
    has_fill = float(np.max(item.fill[:, 3])) > 1e-4 if len(item.fill) else False
    fill = _paint(item.fill, ang) if has_fill else "<a:noFill/>"
    ln = _ln(item.stroke_width, item.stroke, frame, item.cap, item.join, ang)
    d = f" descr={quoteattr(descr)}" if descr else ""

    def sp(sid, nm, fill_xml, ln_xml):
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name={quoteattr(nm)}{d}/>'
            f"<p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>"
            f'<a:xfrm><a:off x="{off_x}" y="{off_y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f"<a:custGeom><a:pathLst>{path}</a:pathLst></a:custGeom>"
            f"{fill_xml}{ln_xml}</p:spPr></p:sp>"
        )

    out = []
    if item.bg_stroke_width > 0 and len(item.bg_stroke) and float(np.max(item.bg_stroke[:, 3])) > 1e-4:
        out.append(
            sp(
                alloc(),
                name + "_bg",
                "<a:noFill/>",
                _ln(item.bg_stroke_width, item.bg_stroke, frame, item.cap, item.join, ang),
            )
        )
    sid = alloc()
    out.append(sp(sid, name, fill, ln))
    return "".join(out), sid


def background_xml(rgba) -> str:
    return f"<p:bg><p:bgPr><a:solidFill>{_clr(rgba)}</a:solidFill><a:effectLst/></p:bgPr></p:bg>"


def text_box_xml(
    sid: int, name: str, x: int, y: int, cx: int, cy: int, paragraphs, anchor: str = "t", align: str = "l"
) -> str:
    """Native, editable PowerPoint text box. paragraphs: [(text, size_pt, hex, bold, font)]."""
    from xml.sax.saxutils import escape as _esc

    ps = "".join(
        f'<a:p><a:pPr algn="{align}"/><a:r><a:rPr lang="en-US" sz="{int(sz * 100)}" b="{1 if b else 0}" dirty="0">'
        f'<a:solidFill><a:srgbClr val="{col}"/></a:solidFill><a:latin typeface="{font}"/></a:rPr>'
        f"<a:t>{_esc(t)}</a:t></a:r></a:p>"
        for t, sz, col, b, font in paragraphs
    )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name={quoteattr(name)}/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="{anchor}"/>'
        f"<a:lstStyle/>{ps}</p:txBody></p:sp>"
    )
