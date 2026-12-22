"""One small picture per preset, for the ribbon's menus (32 px canvas, drawn by icons.render at each size).

Each shows what the animation is about at a glance, in the ribbon's style: grey ink, a blue accent, and an
orange second colour where two things must be told apart. Your own presets use their subject's icon.
"""

from __future__ import annotations

import math

from .icons import ACCENT, INK, _axes, _stroke

ORANGE = (0.93, 0.50, 0.13)
GREEN = (0.20, 0.62, 0.32)
RED = (0.85, 0.25, 0.25)
LIGHT = (0.70, 0.70, 0.70)


def _fill(c, rgb, alpha=1.0):
    c.set_source_rgba(*rgb, alpha)
    c.fill()


def _curve(c, f, x0=5.0, x1=29.0, n=40):
    """Screen-space curve y = f(x), x from x0 to x1."""
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        (c.move_to if i == 0 else c.line_to)(x, f(x))


def _arrow(c, x0, y0, x1, y1, rgb=INK, w=1.7, head=4.0):
    c.move_to(x0, y0)
    c.line_to(x1, y1)
    _stroke(c, w, rgb)
    a = math.atan2(y1 - y0, x1 - x0)
    c.move_to(x1, y1)
    c.line_to(x1 - head * math.cos(a - 0.45), y1 - head * math.sin(a - 0.45))
    c.line_to(x1 - head * math.cos(a + 0.45), y1 - head * math.sin(a + 0.45))
    c.close_path()
    _fill(c, rgb)


def _dot(c, x, y, r=2.0, rgb=INK):
    c.arc(x, y, r, 0, 2 * math.pi)
    _fill(c, rgb)


def _bell(x, mid=17.0, width=4.5, top=7.0, base=27.0):
    return base - (base - top) * math.exp(-(((x - mid) / width) ** 2))


# ---------------------------------------------------------------- functions


def compare_functions(c):
    _axes(c)
    _curve(c, lambda x: 16 - 8 * math.sin((x - 5) / 3.8))
    _stroke(c, 1.8, ACCENT)
    _curve(c, lambda x: 16 - 9 * ((x - 17) / 12) ** 3)
    _stroke(c, 1.8, ORANGE)


def function_plot(c):
    _axes(c)
    _curve(c, lambda x: 16 - 10 * ((x - 17) / 12) ** 3 + 4 * (x - 17) / 12)
    _stroke(c, 2.0, ACCENT)


def function_transform(c):
    _axes(c)
    c.set_dash([2, 2])
    _curve(c, lambda x: 7 + 0.09 * (x - 12) ** 2, 5, 19)
    _stroke(c, 1.4, LIGHT)
    c.set_dash([])
    _curve(c, lambda x: 12 + 0.2 * (x - 21) ** 2, 15.5, 27)
    _stroke(c, 2.0, ACCENT)
    _arrow(c, 12, 19, 19, 21, ORANGE, 1.5, 3.2)


def parameter_sweep(c):
    _axes(c)
    for amp, alpha in ((4, 0.35), (7, 0.6), (10, 1.0)):
        _curve(c, lambda x, a=amp: 17 - a * math.sin((x - 5) / 3.0))
        c.set_source_rgba(*ACCENT, alpha)
        c.set_line_width(1.6)
        c.stroke()
    c.move_to(12, 3.5)
    c.line_to(28, 3.5)
    _stroke(c, 1.3)
    _dot(c, 24, 3.5, 2.2, ORANGE)


# ---------------------------------------------------------------- calculus


def area_accumulation(c):
    _axes(c)
    f = lambda x: 14 - 5 * math.sin((x - 5) / 4)  # noqa: E731
    _curve(c, f, 5, 19)
    c.line_to(19, 28)
    c.line_to(5, 28)
    c.close_path()
    _fill(c, ACCENT, 0.35)
    _curve(c, f)
    _stroke(c, 1.8, ACCENT)
    c.move_to(19, f(19))
    c.line_to(19, 28)
    _stroke(c, 1.5, ORANGE)
    _arrow(c, 20, 23, 27, 23, ORANGE, 1.5, 3.2)


def epsilon_delta(c):
    c.rectangle(4, 12, 25, 8)
    _fill(c, ORANGE, 0.28)
    c.rectangle(13, 3, 8, 25)
    _fill(c, ACCENT, 0.25)
    _axes(c)
    _curve(c, lambda x: 16 - 0.9 * (x - 17) - 0.02 * (x - 17) ** 3, 6, 28)
    _stroke(c, 1.8, INK)
    _dot(c, 17, 16, 1.9, RED)


def riemann_sum(c):
    _axes(c)
    f = lambda x: 22 - 13 * math.sin((x - 4) / 8)  # noqa: E731
    for i in range(6):
        x = 6 + i * 3.8
        c.rectangle(x, f(x + 1.9), 3.8, 28 - f(x + 1.9))
    c.set_source_rgba(*ACCENT, 0.35)
    c.fill_preserve()
    _stroke(c, 0.9, ACCENT)
    _curve(c, f, 5, 29)
    _stroke(c, 1.8, INK)


def secant_to_tangent(c):
    f = lambda x: 7 + 0.075 * (x - 18) ** 2  # noqa: E731
    _curve(c, f, 3, 29)
    _stroke(c, 1.8)
    x0, x1 = 9, 24
    s = (f(x1) - f(x0)) / (x1 - x0)
    c.move_to(3, f(x0) + s * (3 - x0))
    c.line_to(29, f(x0) + s * (29 - x0))
    _stroke(c, 1.4, LIGHT)
    d = 0.15 * (x0 - 18)
    c.move_to(3.5, f(x0) + d * (3.5 - x0))
    c.line_to(17, f(x0) + d * (17 - x0))
    _stroke(c, 2.0, ACCENT)
    _dot(c, x0, f(x0), 2.3, ORANGE)
    _dot(c, x1, f(x1), 2.0, LIGHT)


def tangent_line(c):
    f = lambda x: 18 - 8 * math.sin((x - 3) / 4.2)  # noqa: E731
    _curve(c, f, 3, 29)
    _stroke(c, 1.8)
    x0 = 12.0
    d = -8 / 4.2 * math.cos((x0 - 3) / 4.2)
    c.move_to(4, f(x0) + d * (4 - x0))
    c.line_to(20, f(x0) + d * (20 - x0))
    _stroke(c, 2.0, ACCENT)
    _dot(c, x0, f(x0), 2.3, ORANGE)


def taylor_series(c):
    _axes(c)
    s = lambda x: 16 - 8 * math.sin((x - 16) / 4)  # noqa: E731
    _curve(c, s, 5, 29)
    _stroke(c, 1.6, LIGHT)
    p = lambda x: 16 - 8 * ((x - 16) / 4 - ((x - 16) / 4) ** 3 / 6)  # noqa: E731
    _curve(c, p, 8.5, 23.5)
    _stroke(c, 1.9, ACCENT)
    _dot(c, 16, 16, 1.9, ORANGE)


# ---------------------------------------------------------------- linear algebra


def _grid(c, m, rgb, w=1.0, alpha=1.0, n=2, step=5.0, cx=16.0, cy=17.0):
    """Lines of the grid image under the 2x2 matrix m (screen y up = negative)."""

    def pt(u, v):
        return cx + step * (m[0][0] * u + m[0][1] * v), cy - step * (m[1][0] * u + m[1][1] * v)

    for k in range(-n, n + 1):
        c.move_to(*pt(k, -n))
        c.line_to(*pt(k, n))
        c.move_to(*pt(-n, k))
        c.line_to(*pt(n, k))
    c.set_source_rgba(*rgb, alpha)
    c.set_line_width(w)
    c.stroke()
    return pt


def change_of_basis(c):
    _grid(c, ((1, 0), (0, 1)), LIGHT, 0.9, n=2, step=6.0, cx=16, cy=16)
    pt = _grid(c, ((1, 0.35), (0.35, 1)), ACCENT, 1.1, 0.8, n=1, step=8.0, cx=16, cy=16)
    _arrow(c, 16, 16, *pt(1, 1), ORANGE, 2.0, 4.0)


def determinant(c):
    c.rectangle(6, 16, 10, 10)
    _stroke(c, 1.3, LIGHT)
    c.move_to(6, 26)
    c.line_to(20, 22)
    c.line_to(27, 9)
    c.line_to(13, 13)
    c.close_path()
    c.set_source_rgba(*ACCENT, 0.35)
    c.fill_preserve()
    _stroke(c, 1.7, ACCENT)
    _arrow(c, 6, 26, 20, 22, GREEN, 1.8, 3.4)
    _arrow(c, 6, 26, 13, 13, RED, 1.8, 3.4)


def eigenvectors(c):
    c.set_dash([2.2, 2])
    c.move_to(3, 29)
    c.line_to(29, 3)
    c.move_to(3, 22)
    c.line_to(29, 10)
    _stroke(c, 1.1, LIGHT)
    c.set_dash([])
    _arrow(c, 16, 16, 25, 7, ACCENT, 2.0, 4.0)
    _arrow(c, 16, 16, 24.5, 12.1, ORANGE, 2.0, 4.0)
    _arrow(c, 16, 16, 9, 6, INK, 1.4, 3.2)


def linear_map(c):
    _grid(c, ((1, 0.6), (0, 1)), ACCENT, 1.0, 0.7, n=2, step=4.2, cx=13.5, cy=18)
    _arrow(c, 13.5, 18, 17.7, 18, GREEN, 2.0, 3.4)
    _arrow(c, 13.5, 18, 16, 13.8, RED, 2.0, 3.4)


def vector_addition(c):
    c.set_dash([1.8, 1.8])
    c.move_to(18, 22)
    c.line_to(26, 8)
    c.move_to(12, 12)
    c.line_to(26, 8)
    _stroke(c, 1.0, LIGHT)
    c.set_dash([])
    _arrow(c, 5, 26, 18, 22, ACCENT, 2.0, 3.8)
    _arrow(c, 5, 26, 12, 12, ORANGE, 2.0, 3.8)
    _arrow(c, 5, 26, 25, 9, INK, 2.0, 3.8)


# ---------------------------------------------------------------- probability


def bayes_update(c):
    _axes(c)
    _curve(c, lambda x: _bell(x, 15, 9, 20, 28), 5, 29)
    _stroke(c, 1.5, LIGHT)
    _curve(c, lambda x: _bell(x, 20, 2.6, 5, 28), 5, 29, 60)
    _stroke(c, 2.0, ACCENT)


def central_limit(c):
    _axes(c)
    for i, h in enumerate((3, 8, 15, 19, 15, 8, 3)):
        c.rectangle(6 + i * 3.2, 28 - h, 3.2, h)
    c.set_source_rgba(*ACCENT, 0.4)
    c.fill_preserve()
    _stroke(c, 0.8, ACCENT)
    _curve(c, lambda x: _bell(x, 17.2, 4.6, 7.5, 28), 5, 29, 50)
    _stroke(c, 1.8, ORANGE)


def confidence_intervals(c):
    c.move_to(16, 3)
    c.line_to(16, 29)
    _stroke(c, 1.2, ORANGE)
    for y, mid, half, hit in (
        (6, 14, 6, True),
        (11, 18, 5, True),
        (16, 23.5, 4.5, False),
        (21, 15, 5.5, True),
        (26, 12, 6, True),
    ):
        rgb = ACCENT if hit else RED
        c.move_to(mid - half, y)
        c.line_to(mid + half, y)
        _stroke(c, 1.6, rgb)
        _dot(c, mid, y, 1.6, rgb)


def linear_regression(c):
    _axes(c)
    pts = ((8, 22), (11, 24), (13, 18), (17, 17), (20, 12), (23, 14), (26, 8))
    line = lambda x: 28.5 - 0.75 * x  # noqa: E731
    for x, y in pts:
        c.move_to(x, y)
        c.line_to(x, line(x))
    _stroke(c, 0.9, ORANGE)
    c.move_to(5, line(5))
    c.line_to(29, line(29))
    _stroke(c, 1.8, ACCENT)
    for x, y in pts:
        _dot(c, x, y, 1.6)


def normal_probability(c):
    _axes(c)
    f = lambda x: _bell(x, 17, 5, 7, 28)  # noqa: E731
    _curve(c, f, 13, 22)
    c.line_to(22, 28)
    c.line_to(13, 28)
    c.close_path()
    _fill(c, ACCENT, 0.4)
    _curve(c, f, 5, 29, 50)
    _stroke(c, 1.8, ACCENT)


# ---------------------------------------------------------------- signals


def convolution(c):
    c.move_to(3, 14)
    c.line_to(29, 14)
    c.move_to(3, 28)
    c.line_to(29, 28)
    _stroke(c, 1.0, LIGHT)
    c.move_to(15, 14)
    c.line_to(15, 7)
    c.line_to(18, 9.1)
    c.line_to(18, 14)
    c.close_path()
    _fill(c, ORANGE, 0.4)  # the overlap
    c.move_to(6, 14)
    c.line_to(6, 7)
    c.line_to(18, 7)
    c.line_to(18, 14)
    _stroke(c, 1.7, ACCENT)
    c.move_to(15, 14)
    c.line_to(15, 7)
    c.line_to(25, 14)
    _stroke(c, 1.7, ORANGE)
    _curve(c, lambda x: 28 - 8 * math.exp(-(((x - 13) / 5) ** 2)), 3, 17)
    _stroke(c, 1.8, INK)


def fourier_square_wave(c):
    c.move_to(3, 22)
    for x0 in (3, 16):
        c.line_to(x0, 9)
        c.line_to(x0 + 6.5, 9)
        c.line_to(x0 + 6.5, 22)
        c.line_to(x0 + 13, 22)
    _stroke(c, 1.2, LIGHT)
    w = 2 * math.pi / 13
    _curve(c, lambda x: 15.5 - 7 * 4 / math.pi * sum(math.sin(k * w * (x - 3)) / k for k in (1, 3, 5)), 3, 29, 80)
    _stroke(c, 1.8, ACCENT)


def sampling_aliasing(c):
    fast = lambda x: 16 - 9 * math.sin((x - 3) * 1.25)  # noqa: E731
    _curve(c, fast, 3, 29, 80)
    _stroke(c, 1.1, LIGHT)
    xs = [3 + i * 5.6 for i in range(5)]
    slow = lambda x: 16 - 9 * math.sin((x - 3) * (1.25 - 2 * math.pi / 5.6))  # noqa: E731
    _curve(c, slow, 3, 29, 60)
    _stroke(c, 1.8, ORANGE)
    for x in xs:
        _dot(c, x, fast(x), 2.0, ACCENT)


def sum_of_sinusoids(c):
    _curve(c, lambda x: 6 - 3 * math.sin((x - 3) / 2.2), 3, 29)
    _stroke(c, 1.4, ACCENT)
    _curve(c, lambda x: 14 - 2.5 * math.sin((x - 3) / 0.9), 3, 29, 60)
    _stroke(c, 1.4, ORANGE)
    c.move_to(3, 19.5)
    c.line_to(29, 19.5)
    _stroke(c, 0.9, LIGHT)
    _curve(c, lambda x: 25 - 3 * math.sin((x - 3) / 2.2) - 2.5 * math.sin((x - 3) / 0.9), 3, 29, 80)
    _stroke(c, 1.8, INK)


# ---------------------------------------------------------------- 3D


def _axes3d(c):
    c.move_to(9, 22)
    c.line_to(9, 4)
    c.move_to(9, 22)
    c.line_to(29, 22)
    c.move_to(9, 22)
    c.line_to(3, 29)
    _stroke(c, 1.2)


def curve_3d(c):
    _axes3d(c)
    for i in range(61):
        t = i / 60 * 4 * math.pi
        x, y = 18 + 7 * math.cos(t), 20 - 1.2 * t - 3 * math.sin(t)
        (c.move_to if i == 0 else c.line_to)(x, y)
    _stroke(c, 1.8, ACCENT)
    _dot(c, 25, 20 - 1.2 * 4 * math.pi, 2.0, ORANGE)


def contour_lines(c):
    for r, alpha in ((12, 0.25), (8.5, 0.5), (5, 0.8), (2, 1.0)):
        c.save()
        c.translate(16, 16)
        c.scale(1.0, 0.72)
        c.arc(0, 0, r, 0, 2 * math.pi)
        c.restore()
        c.set_source_rgba(*ACCENT, alpha)
        c.set_line_width(1.6)
        c.stroke()


def parametric_surface(c):  # a torus
    c.save()
    c.translate(16, 16)
    c.scale(1.0, 0.6)
    c.arc(0, 0, 13, 0, 2 * math.pi)
    c.restore()
    c.set_source_rgba(*ACCENT, 0.3)
    c.fill_preserve()
    _stroke(c, 1.8, ACCENT)
    c.move_to(9, 14.5)
    c.curve_to(13, 18.5, 19, 18.5, 23, 14.5)
    _stroke(c, 1.7, INK)
    c.move_to(11, 16.5)
    c.curve_to(14, 13.8, 18, 13.8, 21, 16.5)
    _stroke(c, 1.7, INK)


def surface_plot(c):
    _axes3d(c)

    def pt(u, v):  # u, v in [0, 1]
        h = 9 * math.exp(-((u - 0.5) ** 2 + (v - 0.5) ** 2) / 0.07)
        return 12 + 16 * u - 7 * v, 19 + 7 * v - 3 * u - h

    for k in range(4):
        a = k / 3
        for i in range(25):
            (c.move_to if i == 0 else c.line_to)(*pt(a, i / 24))
        for i in range(25):
            (c.move_to if i == 0 else c.line_to)(*pt(i / 24, a))
    _stroke(c, 1.3, ACCENT)


# ---------------------------------------------------------------- machine learning


def decision_boundary(c):
    c.move_to(4, 27)
    c.line_to(28, 5)
    c.line_to(28, 27)
    c.close_path()
    _fill(c, ORANGE, 0.15)
    c.move_to(4, 27)
    c.line_to(28, 5)
    _stroke(c, 1.8, INK)
    for x, y in ((6, 8), (11, 6), (8, 14), (14, 11), (5, 20)):
        _dot(c, x, y, 2.0, ACCENT)
    for x, y in ((18, 25), (24, 20), (26, 13), (21, 17), (12, 26)):
        _dot(c, x, y, 2.0, ORANGE)


def gradient_descent(c):
    for r in (13, 9, 5):
        c.save()
        c.translate(18, 18)
        c.scale(1.0, 0.65)
        c.arc(0, 0, r, 0, 2 * math.pi)
        c.restore()
        _stroke(c, 1.0, LIGHT)
    path = ((5, 9), (12, 14), (14, 19.5), (17, 17), (18, 18))
    for i, (x, y) in enumerate(path):
        (c.move_to if i == 0 else c.line_to)(x, y)
    _stroke(c, 1.5, ORANGE)
    for x, y in path[:-1]:
        _dot(c, x, y, 1.7, ORANGE)
    _dot(c, 18, 18, 2.2, ACCENT)


def kmeans(c):
    clusters = (
        (ACCENT, (9, 9), ((6, 7), (11, 6), (8, 12), (12, 10))),
        (ORANGE, (23, 10), ((21, 7), (26, 9), (22, 13), (25, 13))),
        (GREEN, (14, 23), ((11, 24), (15, 20), (17, 25), (12, 27))),
    )
    for rgb, (cx, cy), pts in clusters:
        for x, y in pts:
            _dot(c, x, y, 1.6, rgb)
        c.move_to(cx - 2.6, cy - 2.6)
        c.line_to(cx + 2.6, cy + 2.6)
        c.move_to(cx + 2.6, cy - 2.6)
        c.line_to(cx - 2.6, cy + 2.6)
        _stroke(c, 2.0, INK)


# ---------------------------------------------------------------- equations and diagrams


def number_line(c):
    c.move_to(3, 18)
    c.line_to(29, 18)
    _stroke(c, 1.5)
    for x in range(5, 29, 5):
        c.move_to(x, 15.5)
        c.line_to(x, 20.5)
    _stroke(c, 1.1)
    c.move_to(10, 18)
    c.line_to(20, 18)
    _stroke(c, 3.2, ACCENT)
    _dot(c, 10, 18, 2.4, ACCENT)
    c.arc(20, 18, 2.2, 0, 2 * math.pi)
    c.set_source_rgb(1, 1, 1)
    c.fill_preserve()
    _stroke(c, 1.5, ACCENT)
    _dot(c, 25, 18, 2.0, ORANGE)


def process_flow(c):
    for x, rgb in ((2.5, INK), (12.5, ACCENT), (22.5, INK)):
        c.rectangle(x, 12, 7, 8)
        _stroke(c, 1.5, rgb)
    c.rectangle(12.5, 12, 7, 8)
    _fill(c, ACCENT, 0.3)
    _arrow(c, 9.5, 16, 12.3, 16, INK, 1.3, 2.5)
    _arrow(c, 19.5, 16, 22.3, 16, INK, 1.3, 2.5)


def derivation(c):
    for y, w, rgb in ((7, 22, INK), (25, 15, ACCENT)):
        c.move_to(5, y)
        c.line_to(5 + w * 0.4, y)
        c.move_to(5 + w * 0.55, y)
        c.line_to(5 + w, y)
        _stroke(c, 2.6, rgb)
    _arrow(c, 16, 11, 16, 20.5, ORANGE, 1.6, 3.6)


def unit_circle(c):
    c.move_to(2, 16)
    c.line_to(30, 16)
    c.move_to(16, 2)
    c.line_to(16, 30)
    _stroke(c, 1.0, LIGHT)
    c.arc(16, 16, 11, 0, 2 * math.pi)
    _stroke(c, 1.6)
    a = math.radians(50)
    x, y = 16 + 11 * math.cos(a), 16 - 11 * math.sin(a)
    c.move_to(16, 16)
    c.line_to(x, y)
    _stroke(c, 1.6)
    c.move_to(x, y)
    c.line_to(x, 16)
    _stroke(c, 1.8, ORANGE)
    c.move_to(16, 16)
    c.line_to(x, 16)
    _stroke(c, 1.8, ACCENT)
    _dot(c, x, y, 2.2, ACCENT)


def write_equation(c):
    c.move_to(4, 14)
    c.curve_to(6, 9, 9, 9, 9, 13)
    c.curve_to(9, 17, 5, 19, 4, 18)
    c.curve_to(7, 16, 10, 17, 12, 18)
    _stroke(c, 1.8)
    c.move_to(14.5, 12)
    c.line_to(19.5, 12)
    c.move_to(14.5, 16)
    c.line_to(19.5, 16)
    _stroke(c, 1.6)
    c.move_to(22, 9)
    c.line_to(25, 18)
    c.line_to(28, 9)
    _stroke(c, 1.8)
    c.rectangle(20.5, 6.5, 9.5, 14)
    _stroke(c, 1.5, ACCENT)
    c.move_to(4, 25)
    c.line_to(18, 25)
    _stroke(c, 1.5, ORANGE)
    c.move_to(17, 27.5)
    c.line_to(22, 21.5)
    _stroke(c, 1.5, ORANGE)


ICONS = {
    f"p_{f.__name__}": f
    for f in (
        compare_functions,
        function_plot,
        function_transform,
        parameter_sweep,
        area_accumulation,
        epsilon_delta,
        riemann_sum,
        secant_to_tangent,
        tangent_line,
        taylor_series,
        change_of_basis,
        determinant,
        eigenvectors,
        linear_map,
        vector_addition,
        bayes_update,
        central_limit,
        confidence_intervals,
        linear_regression,
        normal_probability,
        convolution,
        fourier_square_wave,
        sampling_aliasing,
        sum_of_sinusoids,
        curve_3d,
        contour_lines,
        parametric_surface,
        surface_plot,
        decision_boundary,
        gradient_descent,
        kmeans,
        number_line,
        process_flow,
        derivation,
        unit_circle,
        write_equation,
    )
}
