"""Paint recorded objects into a transparent picture, the way Manim's own renderer does."""

from __future__ import annotations

import io
import math

import cairo
import numpy as np
from PIL import Image

from .drawingml import Frame
from .motion import extents

JOIN = {"ROUND": cairo.LINE_JOIN_ROUND, "BEVEL": cairo.LINE_JOIN_BEVEL}
CAP = {"ROUND": cairo.LINE_CAP_ROUND, "SQUARE": cairo.LINE_CAP_SQUARE}


def paint(items: list, frame: Frame, slide_px: int) -> tuple[bytes, np.ndarray, np.ndarray]:
    """(PNG, lower left corner, upper right corner) of the items, back to front; corners in scene units."""
    scale = slide_px / frame.fw
    boxes = [(*extents(it.subpaths), max(it.stroke_width, it.bg_stroke_width)) for it in items]
    lo = np.min([a - m for a, _, m in boxes], axis=0)
    hi = np.max([b + m for _, b, m in boxes], axis=0)
    half = np.array([frame.fw, frame.fh]) / 2
    lo, hi = np.clip(lo, -half, half), np.clip(hi, -half, half)
    w, h = (max(1, math.ceil(v * scale)) for v in hi - lo)
    hi = lo + np.array([w, h]) / scale  # whole pixels
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    ctx = cairo.Context(surface)
    ctx.scale(scale, -scale)
    ctx.translate(-lo[0], -hi[1])
    ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
    for it in items:
        ctx.new_path()
        for sp, closed in zip(it.subpaths, it.closed, strict=True):
            ctx.move_to(*sp[0])
            for i in range(0, len(sp) - 3, 4):
                ctx.curve_to(*sp[i + 1], *sp[i + 2], *sp[i + 3])
            if closed:
                ctx.close_path()
        ctx.set_line_join(JOIN.get(it.join, cairo.LINE_JOIN_MITER))
        ctx.set_line_cap(CAP.get(it.cap, cairo.LINE_CAP_BUTT))
        for rgbas, width in ((it.bg_stroke, it.bg_stroke_width), (it.fill, None), (it.stroke, it.stroke_width)):
            if not len(rgbas) or float(np.max(rgbas[:, 3])) <= 1e-4 or width == 0:
                continue
            ctx.set_source(_source(rgbas, it.grad))
            if width is None:
                ctx.fill_preserve()
            else:
                ctx.set_line_width(width)
                ctx.stroke_preserve()
    surface.flush()
    img = Image.frombuffer("RGBa", (w, h), surface.get_data(), "raw", "BGRa", surface.get_stride())
    out = io.BytesIO()
    img.convert("RGBA").quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(out, "PNG")
    return out.getvalue(), lo, hi


def _source(rgbas: np.ndarray, grad) -> cairo.Pattern:
    if len(rgbas) == 1 or grad is None:
        return cairo.SolidPattern(*map(float, rgbas[0]))
    pattern = cairo.LinearGradient(*map(float, grad[0][:2]), *map(float, grad[1][:2]))
    for i, c in enumerate(rgbas):
        pattern.add_color_stop_rgba(i / (len(rgbas) - 1), *map(float, c))
    return pattern
