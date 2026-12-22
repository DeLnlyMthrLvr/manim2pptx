"""Ribbon and app icons, drawn with cairo at every size Office asks for (16, 32, 64, 80 px).

python -m m2p_helper.icons        # writes m2p_helper/icons/<name>-<size>.png
"""

from __future__ import annotations

import math
from pathlib import Path

import cairo

OUT = Path(__file__).parent / "icons"
SIZES = (16, 20, 24, 32, 40, 48, 64, 80)
INK = (0.27, 0.27, 0.27)
ACCENT = (0.16, 0.47, 0.86)


def _stroke(c, w=1.6, rgb=INK):
    c.set_source_rgb(*rgb)
    c.set_line_width(w)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.stroke()


def _axes(c):
    c.move_to(4, 3)
    c.line_to(4, 28)
    c.line_to(29, 28)
    _stroke(c, 1.4)


def app(c):
    c.set_source_rgb(0.09, 0.10, 0.12)
    r = 6
    c.new_sub_path()
    for cx, cy, a in ((26, 6, -90), (26, 26, 0), (6, 26, 90), (6, 6, 180)):
        c.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    c.close_path()
    c.fill()
    c.move_to(19.5, 7)
    c.curve_to(17, 5.5, 15.5, 8, 15.5, 11)
    c.line_to(15.5, 21)
    c.curve_to(15.5, 24, 14, 26.5, 11.5, 25)
    _stroke(c, 2.2, (0.35, 0.75, 0.95))


def gallery(c):
    for x, y in ((4, 4), (17, 4), (4, 17), (17, 17)):
        c.rectangle(x, y, 11, 11)
    _stroke(c, 1.6)
    c.rectangle(17, 4, 11, 11)
    c.set_source_rgb(*ACCENT)
    c.fill()


def functions(c):
    _axes(c)
    c.move_to(5, 18)
    for i in range(1, 25):
        x = 5 + i
        c.line_to(x, 16 - 8 * math.sin(i / 24 * 2 * math.pi))
    _stroke(c, 2, ACCENT)


def calculus(c):
    _axes(c)
    c.move_to(8, 28)
    for x in range(8, 26):
        c.line_to(x, 22 - 12 * ((x - 4) / 24) ** 2)
    c.line_to(25, 28)
    c.close_path()
    c.set_source_rgba(*ACCENT, 0.45)
    c.fill_preserve()
    _stroke(c, 1.2, ACCENT)


def linalg(c):
    for (x, y), rgb in (((27, 18), ACCENT), ((12, 5), (0.85, 0.35, 0.25))):
        c.move_to(5, 27)
        c.line_to(x, y)
        _stroke(c, 2, rgb)
        a = math.atan2(y - 27, x - 5)
        c.move_to(x, y)
        c.line_to(x - 6 * math.cos(a - 0.45), y - 6 * math.sin(a - 0.45))
        c.line_to(x - 6 * math.cos(a + 0.45), y - 6 * math.sin(a + 0.45))
        c.close_path()
        c.set_source_rgb(*rgb)
        c.fill()


def probability(c):
    c.move_to(3, 28)
    c.line_to(29, 28)
    _stroke(c, 1.4)
    c.move_to(3, 27)
    for i in range(0, 53):
        x = 3 + i / 2
        c.line_to(x, 27 - 21 * math.exp(-(((x - 16) / 5) ** 2) / 2))
    c.line_to(29, 28)
    c.line_to(3, 28)
    c.close_path()
    c.set_source_rgba(*ACCENT, 0.35)
    c.fill_preserve()
    _stroke(c, 1.6, ACCENT)


def signals(c):
    c.move_to(3, 16)
    c.line_to(29, 16)
    _stroke(c, 1, (0.6, 0.6, 0.6))
    pts = [(3, 22), (3, 9), (10, 9), (10, 22), (16, 22), (16, 9), (23, 9), (23, 22), (29, 22)]
    c.move_to(*pts[0])
    for p in pts[1:]:
        c.line_to(*p)
    _stroke(c, 2, ACCENT)


def three_d(c):
    f = [(5, 11), (19, 11), (19, 27), (5, 27)]
    b = [(x + 8, y - 7) for x, y in f]
    for q in (f, b):
        c.move_to(*q[0])
        for p in q[1:]:
            c.line_to(*p)
        c.close_path()
    for p, q in zip(f, b):
        c.move_to(*p)
        c.line_to(*q)
    _stroke(c, 1.5)
    c.move_to(*f[0])
    c.line_to(*f[1])
    c.line_to(*f[2])
    c.line_to(*f[3])
    c.close_path()
    c.set_source_rgba(*ACCENT, 0.35)
    c.fill()


def ml(c):
    for x, y in ((6, 24), (9, 19), (12, 22), (15, 15), (18, 17), (21, 11), (25, 9), (27, 6)):
        c.arc(x, y, 1.9, 0, 2 * math.pi)
        c.set_source_rgb(*INK)
        c.fill()
    c.move_to(4, 27)
    c.line_to(29, 5)
    _stroke(c, 1.8, ACCENT)


def equations(c):
    c.move_to(9, 6)
    c.line_to(23, 6)
    c.line_to(23, 9)
    c.move_to(23, 6)
    c.line_to(9, 6)
    c.line_to(17, 16)
    c.line_to(9, 26)
    c.line_to(23, 26)
    c.line_to(23, 23)
    _stroke(c, 2.2, INK)


def code(c):
    c.move_to(11, 8)
    c.line_to(4, 16)
    c.line_to(11, 24)
    c.move_to(21, 8)
    c.line_to(28, 16)
    c.line_to(21, 24)
    _stroke(c, 2.2)
    c.move_to(18, 6)
    c.line_to(14, 26)
    _stroke(c, 2, ACCENT)


def live(c):
    """A slide with code on it, and a dot: this slide's code, live."""
    c.rectangle(3.5, 6.5, 25, 18)
    _stroke(c, 1.6)
    c.move_to(12, 11)
    c.line_to(8.5, 15.5)
    c.line_to(12, 20)
    c.move_to(20, 11)
    c.line_to(23.5, 15.5)
    c.line_to(20, 20)
    _stroke(c, 1.9, ACCENT)
    c.move_to(11, 28)
    c.line_to(21, 28)
    _stroke(c, 1.6)
    c.arc(26, 7, 3.6, 0, 2 * math.pi)
    c.set_source_rgb(0.85, 0.25, 0.25)
    c.fill()


def edit(c):
    c.move_to(7, 25)
    c.line_to(9, 19)
    c.line_to(22, 6)
    c.line_to(26, 10)
    c.line_to(13, 23)
    c.close_path()
    _stroke(c, 1.8)
    c.move_to(19, 9)
    c.line_to(23, 13)
    _stroke(c, 1.5, ACCENT)
    c.move_to(5, 28)
    c.line_to(27, 28)
    _stroke(c, 1.4, ACCENT)


def _circ_arrow(c, rgb=INK):
    c.arc(16, 16, 10, math.radians(-50), math.radians(215))
    _stroke(c, 2.2, rgb)
    a = math.radians(225)
    px, py = 16 + 10 * math.cos(a), 16 + 10 * math.sin(a)
    tx, ty = -math.sin(a), math.cos(a)  # direction of travel
    nx, ny = math.cos(a), math.sin(a)  # outward
    c.move_to(px + 4 * tx, py + 4 * ty)
    c.line_to(px - 2 * tx + 4.5 * nx, py - 2 * ty + 4.5 * ny)
    c.line_to(px - 2 * tx - 4.5 * nx, py - 2 * ty - 4.5 * ny)
    c.close_path()
    c.set_source_rgb(*rgb)
    c.fill()


def rerender(c):
    _circ_arrow(c)
    c.arc(16, 16, 3.2, 0, 2 * math.pi)
    c.set_source_rgb(*ACCENT)
    c.fill()


def rerender_all(c):
    _circ_arrow(c, ACCENT)


def deck(c):
    for i in range(3):
        x, y = 4 + 3 * i, 5 + 4 * i
        c.rectangle(x, y, 20, 14)
        c.set_source_rgb(1, 1, 1)
        c.fill_preserve()
        _stroke(c, 1.5, INK if i == 2 else (0.55, 0.55, 0.55))
    c.move_to(14, 27)
    c.line_to(18, 23.5)
    c.line_to(21, 26)
    c.line_to(25, 21)
    _stroke(c, 1.6, ACCENT)


def theme(c):
    c.arc(16, 16, 12, 0, 2 * math.pi)
    _stroke(c, 1.6)
    for (x, y), rgb in (
        ((11, 11), (0.85, 0.35, 0.25)),
        ((18, 9), (0.95, 0.7, 0.2)),
        ((23, 15), (0.3, 0.7, 0.35)),
        ((11, 19), ACCENT),
    ):
        c.arc(x, y, 2.6, 0, 2 * math.pi)
        c.set_source_rgb(*rgb)
        c.fill()


def settings(c):
    n = 8
    c.new_path()
    for i in range(2 * n):
        r = 12 if i % 2 == 0 else 9
        for j in (0, 1):
            a = (i + j) * math.pi / n - math.pi / (2 * n)
            (c.move_to if i == 0 and j == 0 else c.line_to)(16 + r * math.cos(a), 16 + r * math.sin(a))
    c.close_path()
    _stroke(c, 1.6)
    c.arc(16, 16, 4, 0, 2 * math.pi)
    _stroke(c, 1.6, ACCENT)


ICONS = {
    f.__name__: f
    for f in (
        app,
        gallery,
        functions,
        calculus,
        linalg,
        probability,
        signals,
        three_d,
        ml,
        equations,
        code,
        live,
        edit,
        rerender,
        rerender_all,
        deck,
        theme,
        settings,
    )
}
CATEGORY_ICON = {
    "Functions": "functions",
    "Calculus": "calculus",
    "Linear algebra": "linalg",
    "Probability and statistics": "probability",
    "Signals": "signals",
    "3D": "three_d",
    "Machine learning": "ml",
    "Equations and diagrams": "equations",
}


def render(name: str, size: int) -> bytes:
    import io

    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(s)
    c.set_antialias(cairo.ANTIALIAS_BEST)
    c.scale(size / 32, size / 32)
    if size <= 20:  # thicker lines read better at 16 px
        c.translate(16, 16)
        c.scale(1.04, 1.04)
        c.translate(-16, -16)
    (ICONS.get(name) or preset_icons()[name])(c)
    buf = io.BytesIO()
    s.write_to_png(buf)
    return buf.getvalue()


MENU_SIZES = (16, 32, 80)  # what Office asks for on menu items (more sizes don't change how menus look)


def render_menu(name: str) -> bytes:
    """A menu item's picture for the 80 px slot. PowerPoint for Mac draws menu items with that slot's picture at
    one point per pixel, so an 80 px icon made every item 80 points tall. This one is 32 px marked as 144 dpi:
    16 points, like the Mac's own menus, and sharp on Retina screens. Windows menus use the 16 and 32 px slots."""
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(render(name, 32)))
    out = io.BytesIO()
    img.save(out, "PNG", dpi=(144, 144))
    return out.getvalue()


def preset_icons() -> dict:
    from .preset_icons import ICONS as P

    return P


def build(out: Path = OUT) -> int:
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for name in [*ICONS, *preset_icons()]:
        for size in SIZES if name in ICONS else MENU_SIZES:
            (out / f"{name}-{size}.png").write_bytes(render(name, size))
            n += 1
        (out / f"{name}-menu.png").write_bytes(render_menu(name))
        n += 1
    return n


if __name__ == "__main__":
    print(build(), "icons written to", OUT)
