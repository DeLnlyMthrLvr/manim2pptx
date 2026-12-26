"""Fast previews drawn straight from the recorded scene (no PowerPoint, no video encoder).

A Snapshot is the same data the compiler turns into DrawingML, so what the preview shows is what
the slides will show. Rendering one 640x360 frame takes a few milliseconds with Cairo."""

from __future__ import annotations

import base64
import io
from typing import NamedTuple

import cairo
import numpy as np
from PIL import Image

from manim2pptx.overlay import rule_place, title_place, title_points


def _rgba(c):
    return float(c[0]), float(c[1]), float(c[2]), float(c[3])


def _path(ctx, item):
    for sp, closed in zip(item.subpaths, item.closed):
        n = len(sp) // 4
        if n == 0:
            continue
        q = sp[: n * 4].reshape(n, 4, 2)
        ctx.move_to(*q[0, 0])
        for k in range(n):
            if k and np.abs(q[k, 0] - q[k - 1, 3]).max() > 1e-6:
                ctx.move_to(*q[k, 0])
            ctx.curve_to(*q[k, 1], *q[k, 2], *q[k, 3])
        if closed:
            ctx.close_path()


def _source(ctx, item, colors, grad):
    if len(colors) > 1 and grad is not None:
        (x0, y0), (x1, y1) = grad
        g = cairo.LinearGradient(x0, y0, x1, y1)
        for i, c in enumerate(colors):
            g.add_color_stop_rgba(i / (len(colors) - 1), *_rgba(c))
        ctx.set_source(g)
    else:
        ctx.set_source_rgba(*_rgba(colors[0]))


class Title(NamedTuple):
    """The slide's title, as the preview draws it (overlay.py puts the real one on the slides)."""

    text: str
    color: str
    accent: str
    font: str
    slide_w: int

    def draw(self, ctx, width: int):
        k = width / self.slide_w  # pixels per EMU
        x, y, w, h = (v * k for v in title_place(self.slide_w))
        size = title_points(self.slide_w) * 12700 * k
        ctx.identity_matrix()
        ctx.select_font_face(self.font, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(size)
        long = ctx.text_extents(self.text).x_advance
        if long > w:  # PowerPoint shrinks a title that doesn't fit
            ctx.set_font_size(size * w / long)
        ctx.set_source_rgb(*_rgb(self.color))
        ctx.move_to(x, y + h - ctx.font_extents()[1])
        ctx.show_text(self.text)
        _, ry, rw = rule_place(self.slide_w)
        ctx.set_source_rgb(*_rgb(self.accent))
        ctx.rectangle(x, ry * k - 28575 * k / 2, rw * k, 28575 * k)
        ctx.fill()


def _rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))


def render_snapshot(snap, ir, width: int = 640, title: Title | None = None) -> Image.Image:
    """RGB image of one snapshot."""
    fw, fh = ir.frame_width, ir.frame_height
    height = int(round(width * fh / fw))
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surf)
    ctx.set_source_rgba(*_rgba(ir.background[:3] + (1.0,)))
    ctx.paint()
    s = width / fw
    ctx.translate(width / 2, height / 2)
    ctx.scale(s, -s)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for it in snap.items:
        key = getattr(it, "image_key", "")
        if key:
            _image(ctx, it, ir, s)
            continue
        if not it.subpaths:
            continue
        if it.bg_stroke_width > 0 and len(it.bg_stroke) and it.bg_stroke[:, 3].max() > 0:
            ctx.new_path()
            _path(ctx, it)
            _source(ctx, it, it.bg_stroke, it.grad)
            ctx.set_line_width(it.bg_stroke_width)
            ctx.stroke()
        if len(it.fill) and it.fill[:, 3].max() > 0:
            ctx.new_path()
            _path(ctx, it)
            _source(ctx, it, it.fill, it.grad)
            ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
            ctx.fill()
        if it.stroke_width > 0 and len(it.stroke) and it.stroke[:, 3].max() > 0:
            ctx.new_path()
            _path(ctx, it)
            _source(ctx, it, it.stroke, it.grad)
            ctx.set_line_width(it.stroke_width)
            ctx.stroke()
    if title:
        title.draw(ctx, width)
    surf.flush()
    buf = np.frombuffer(surf.get_data(), np.uint8).reshape(height, surf.get_stride() // 4, 4)[:, :width]
    return Image.fromarray(buf[:, :, [2, 1, 0]].copy(), "RGB")


_IMG_CACHE: dict = {}


def _image(ctx, it, ir, s):
    data = ir.images.get(it.image_key)
    if data is None:
        return
    pil = _IMG_CACHE.get(it.image_key)
    if pil is None:
        pil = Image.open(io.BytesIO(data)).convert("RGBA")
        _IMG_CACHE.clear() if len(_IMG_CACHE) > 32 else None
        _IMG_CACHE[it.image_key] = pil
    corners = it.subpaths[0][::4][:4] if len(it.subpaths[0]) >= 16 else it.subpaths[0][:4]
    xs, ys = corners[:, 0], corners[:, 1]
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    arr = np.asarray(pil, dtype=np.uint8).copy()
    arr[:, :, :3] = arr[:, :, [2, 1, 0]]
    a = arr[:, :, 3:4].astype(np.float32) / 255
    arr[:, :, :3] = (arr[:, :, :3] * a).astype(np.uint8)  # cairo wants premultiplied BGRA
    h, w = arr.shape[:2]
    img = cairo.ImageSurface.create_for_data(memoryview(np.ascontiguousarray(arr)), cairo.FORMAT_ARGB32, w, h)
    ctx.save()
    ctx.translate(x0, y1)
    ctx.scale((x1 - x0) / w, -(y1 - y0) / h)
    ctx.set_source_surface(img, 0, 0)
    ctx.paint_with_alpha(float(getattr(it, "alpha", 1.0)))
    ctx.restore()


def timeline(ir, fps: float = 12.0, max_frames: int = 240):
    """Snapshots sampled at ``fps`` across every play: the animation as the audience sees it."""
    out = [ir.initial]
    for play in ir.plays:
        fr = play.frames
        n = max(1, int(round(play.run_time * fps)))
        idx = np.linspace(0, len(fr) - 1, min(len(fr), n + 1)).round().astype(int)
        out.extend(fr[i] for i in idx)
        out.append(play.post)
    if len(out) > max_frames:
        idx = np.linspace(0, len(out) - 1, max_frames).round().astype(int)
        out = [out[i] for i in idx]
    return out


def still_png(ir, width: int = 640, title: Title | None = None) -> bytes:
    snap = ir.plays[-1].post if ir.plays else ir.initial
    bio = io.BytesIO()
    render_snapshot(snap, ir, width, title).save(bio, "PNG")
    return bio.getvalue()


def animation_webp(ir, width: int = 480, title: Title | None = None, fps: float = 12.0, max_frames: int = 240) -> bytes:
    """Animated WebP (falls back to GIF if this Pillow cannot write animated WebP)."""
    frames = [render_snapshot(s, ir, width, title) for s in timeline(ir, fps, max_frames)]
    frames += [frames[-1]] * int(fps)  # hold the end for a second
    bio = io.BytesIO()
    try:
        frames[0].save(
            bio, "WEBP", save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0, quality=70, method=4
        )
        return bio.getvalue()
    except Exception:  # noqa: BLE001
        bio = io.BytesIO()
        frames[0].save(bio, "GIF", save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0)
        return bio.getvalue()


def data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
