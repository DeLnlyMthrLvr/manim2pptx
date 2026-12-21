"""Calculus: tangent, secant to tangent, Riemann sums, accumulation, Taylor series, epsilon-delta."""

from __future__ import annotations

import math

import numpy as np
from manim import (
    DOWN,
    RIGHT,
    Create,
    Dot,
    FadeIn,
    FadeOut,
    Line,
    Polygon,
    ReplacementTransform,
    Transform,
    ValueTracker,
    VGroup,
    Write,
    always_redraw,
    linear,
    smooth,
)

from .core import P, auto_range, sample_range
from .functions import Y_FIELDS, _Plot, curve


def deriv(f, x, h=1e-4):
    return (f(x + h) - f(x - h)) / (2 * h)


def integrate(f, a, b, n=2000):
    xs = np.linspace(a, b, n + 1)
    ys = np.asarray(f(xs), dtype=float) * np.ones_like(xs)
    return float(np.trapezoid(ys, xs)) if hasattr(np, "trapezoid") else float(np.trapz(ys, xs))


class TangentLine(_Plot):
    ID, NAME, CATEGORY = "tangent_line", "Tangent line", "Calculus"
    DESCRIPTION = "A tangent line slides along the graph while its slope is read out."
    KEYWORDS = ("derivative", "slope", "tangent")
    SCHEMA = [
        P("f", "expr", "sin(x) + 0.3x", label="f(x)"),
        P("x_range", "range", [-5, 5], label="x range"),
        P("x_from", "number", -3.5, label="Start at x"),
        P("x_to", "number", 3.5, label="End at x"),
        P("length", "number", 3.0, label="Tangent length", min=0.5, max=20, group="Style"),
        P("color", "color", "accent1", group="Style"),
        P("tangent_color", "color", "accent2", group="Style"),
        *Y_FIELDS,
        P("slide_time", "number", 5.0, label="Slide time (s)", min=0.5, max=30, group="Timing"),
    ]

    def build(self):
        f = self.fn("f")
        lo, hi = self.p["x_range"]
        ax = self.make_axes([f], self.p["x_range"])
        g = curve(ax, f, lo, hi, self.c("color"))
        x = ValueTracker(self.p["x_from"])
        L = self.p["length"]
        tc = self.c("tangent_color")

        def tangent():
            x0 = x.get_value()
            m = deriv(f, x0)
            dx = L / 2 / math.sqrt(1 + m * m)
            y0 = float(f(x0))
            return Line(ax.c2p(x0 - dx, y0 - m * dx), ax.c2p(x0 + dx, y0 + m * dx), color=tc, stroke_width=4)

        t = always_redraw(tangent)
        d = always_redraw(lambda: Dot(ax.c2p(x.get_value(), float(f(x.get_value()))), color=tc, radius=0.07))
        slope = ValueTracker(deriv(f, x.get_value()))
        slope.add_updater(lambda m: m.set_value(deriv(f, x.get_value())))
        self.add(slope)
        ro = self.readout(r"f'(x)", slope)
        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(g), run_time=self.rt(1.5))
        self.next_slide()
        self.play(Create(t), FadeIn(d), FadeIn(ro), run_time=self.rt(1))
        self.next_slide()
        self.play(x.animate.set_value(self.p["x_to"]), run_time=self.rt(self.p["slide_time"]), rate_func=smooth)


class SecantToTangent(_Plot):
    ID, NAME, CATEGORY = "secant_to_tangent", "Secant to tangent", "Calculus"
    DESCRIPTION = "The secant through x and x+h turns into the tangent as h shrinks to zero."
    KEYWORDS = ("limit", "difference quotient", "derivative definition")
    SCHEMA = [
        P("f", "expr", "0.25x^2 + 0.5", label="f(x)"),
        P("x_range", "range", [-1, 5], label="x range"),
        P("x0", "number", 1.5, label="Point x"),
        P("h_start", "number", 2.5, label="Starting h", min=0.05),
        P("color", "color", "accent1", group="Style"),
        P("secant_color", "color", "accent3", group="Style"),
        *Y_FIELDS,
        P("shrink_time", "number", 4.0, label="Shrink time (s)", min=0.5, max=30, group="Timing"),
    ]

    def build(self):
        f = self.fn("f")
        lo, hi = self.p["x_range"]
        x0, h0 = self.p["x0"], self.p["h_start"]
        ax = self.make_axes([f], self.p["x_range"])
        g = curve(ax, f, lo, hi, self.c("color"))
        h = ValueTracker(h0)
        sc = self.c("secant_color")
        y0 = float(f(x0))

        def secant():
            hh = max(h.get_value(), 1e-4)
            m = (float(f(x0 + hh)) - y0) / hh
            return Line(ax.c2p(lo, y0 + m * (lo - x0)), ax.c2p(hi, y0 + m * (hi - x0)), color=sc, stroke_width=4)

        s = always_redraw(secant)
        p0 = Dot(ax.c2p(x0, y0), color=sc, radius=0.07)
        p1 = always_redraw(lambda: Dot(ax.c2p(x0 + h.get_value(), float(f(x0 + h.get_value()))), color=sc, radius=0.07))
        rh = self.readout("h", h, corner="UL")
        eq = self.tex(r"\frac{f(x+h)-f(x)}{h}\;\to\;f'(x)", 38)
        _, x_1, _, y_1 = self.content_box()
        eq.move_to([x_1 - eq.width / 2 - 0.2, y_1 - 0.5, 0])
        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(g), FadeIn(p0), run_time=self.rt(1.2))
        self.next_slide()
        self.play(Create(s), FadeIn(p1), FadeIn(rh), Write(eq), run_time=self.rt(1.2))
        self.next_slide()
        self.play(h.animate.set_value(0.001), run_time=self.rt(self.p["shrink_time"]), rate_func=smooth)


class RiemannSum(_Plot):
    ID, NAME, CATEGORY = "riemann_sum", "Riemann sum", "Calculus"
    DESCRIPTION = "Rectangles under the curve refine step by step while the sum approaches the integral."
    KEYWORDS = ("integral", "area", "rectangles", "approximation")
    SCHEMA = [
        P("f", "expr", "0.3x^2 + 0.5", label="f(x)"),
        P("x_range", "range", [0, 4], label="x range"),
        P("interval", "range", [0.5, 3.5], label="Integrate from, to"),
        P("counts", "numbers", [4, 8, 16, 32], label="Rectangle counts", help="e.g. 4 8 16 32"),
        P("rule", "choice", "left", options=[["left", "Left"], ["right", "Right"], ["mid", "Midpoint"]]),
        P("color", "color", "accent1", group="Style"),
        P("fill_color", "color", "accent4", group="Style"),
        *Y_FIELDS,
        P("step_time", "number", 1.5, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        f = self.fn("f")
        lo, hi = self.p["x_range"]
        a, b = self.p["interval"]
        ax = self.make_axes([f], self.p["x_range"])
        g = curve(ax, f, lo, hi, self.c("color"))
        fc = self.c("fill_color")
        off = {"left": 0.0, "right": 1.0, "mid": 0.5}[self.p["rule"]]
        exact = integrate(f, a, b)
        counts = [max(1, int(n)) for n in self.p["counts"]][:8]

        def rects(n):
            dx = (b - a) / n
            grp = VGroup()
            total = 0.0
            for i in range(n):
                xi = a + i * dx
                h = float(f(xi + off * dx))
                total += h * dx
                grp.add(
                    Polygon(
                        ax.c2p(xi, 0),
                        ax.c2p(xi + dx, 0),
                        ax.c2p(xi + dx, h),
                        ax.c2p(xi, h),
                        stroke_color=fc,
                        stroke_width=1.5,
                        fill_color=fc,
                        fill_opacity=0.45,
                    )
                )
            return grp, total

        x0, x1, y0, y1 = self.content_box()

        def label(n, total):
            m = self.tex(r"n=%d:\quad S_n=%.4f" % (n, total), 36)
            return m.move_to([x0 + 0.3 + m.width / 2, y1 - 0.35, 0])

        target = self.tex(r"\int_{%g}^{%g} f(x)\,dx = %.4f" % (a, b, exact), 36, self.theme.muted)
        target.move_to([x1 - 0.3 - target.width / 2, y1 - 0.35, 0])
        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(g), FadeIn(target), run_time=self.rt(1.2))
        r, tot = rects(counts[0])
        lab = label(counts[0], tot)
        self.next_slide()
        self.play(FadeIn(r), FadeIn(lab), run_time=self.rt(self.p["step_time"]))
        for n in counts[1:]:
            self.next_slide()
            r2, tot = rects(n)
            lab2 = label(n, tot)
            self.play(
                ReplacementTransform(r, r2), ReplacementTransform(lab, lab2), run_time=self.rt(self.p["step_time"])
            )
            r, lab = r2, lab2


class AreaAccumulation(_Plot):
    ID, NAME, CATEGORY = "area_accumulation", "Area accumulation", "Calculus"
    DESCRIPTION = "The area under f from a to x grows as x moves, and traces out the integral function F(x)."
    KEYWORDS = ("antiderivative", "fundamental theorem", "integral function")
    SCHEMA = [
        P("f", "expr", "cos(x) + 0.5", label="f(x)"),
        P("x_range", "range", [0, 6], label="x range"),
        P("a", "number", 0.0, label="Start a"),
        P("color", "color", "accent1", group="Style"),
        P("area_color", "color", "accent4", group="Style"),
        P("F_color", "color", "accent2", label="F colour", group="Style"),
        P("sweep_time", "number", 5.0, label="Sweep time (s)", min=0.5, max=30, group="Timing"),
    ]

    def build(self):
        from manim import Axes

        f = self.fn("f")
        lo, hi = self.p["x_range"]
        a = min(max(self.p["a"], lo), hi)
        xs = np.linspace(a, hi, 2001)
        ys = np.asarray(f(xs), dtype=float) * np.ones_like(xs)
        Fs = np.concatenate([[0.0], np.cumsum((ys[1:] + ys[:-1]) / 2 * np.diff(xs))])
        F = lambda x: np.interp(x, xs, Fs)
        x0, x1, y0, y1 = self.content_box()
        h = (y1 - y0 - 0.5) / 2
        yr_f = sample_range(f, lo, hi)
        yr_F = auto_range(min(0.0, Fs.min()), max(0.0, Fs.max()) * 1.1 + 1e-6, 5)
        xr = auto_range(lo, hi, 8)
        xr[0], xr[1] = lo, hi
        mk = lambda yr: Axes(
            x_range=xr,
            y_range=yr,
            x_length=(x1 - x0) * 0.85,
            y_length=h * 0.85,
            tips=False,
            axis_config={"color": self.theme.muted, "include_numbers": True, "font_size": 20},
        )
        top, bot = mk(yr_f), mk(yr_F)
        top.move_to([(x0 + x1) / 2 + 0.2, y1 - h / 2 - 0.1, 0])
        bot.move_to([(x0 + x1) / 2 + 0.2, y0 + h / 2, 0])
        lt = self.tex("f(x)", 32, self.c("color"))
        lt.move_to(top.c2p(lo, yr_f[1]) + RIGHT * (0.35 + lt.width / 2) + DOWN * 0.1)
        lb = self.tex(r"F(x)=\int_{%g}^{x} f(t)\,dt" % a, 32, self.c("F_color"))
        lb.move_to(bot.c2p(lo, yr_F[1]) + RIGHT * (0.35 + lb.width / 2) + DOWN * 0.15)
        g = curve(top, f, lo, hi, self.c("color"))
        x = ValueTracker(a + 1e-3)
        ac = self.c("area_color")
        area = always_redraw(
            lambda: top.get_area(
                top.plot(f, x_range=[a, max(a + 1e-3, x.get_value())]),
                x_range=[a, max(a + 1e-3, x.get_value())],
                color=ac,
                opacity=0.5,
            )
        )
        Fc = self.c("F_color")
        Fg = always_redraw(lambda: curve(bot, F, a, max(a + 0.02, x.get_value()), Fc, n=120))
        dot = always_redraw(lambda: Dot(bot.c2p(x.get_value(), F(x.get_value())), color=Fc, radius=0.06))
        self.play(Create(top), Create(bot), FadeIn(lt), FadeIn(lb), run_time=self.rt(1.2))
        self.play(Create(g), run_time=self.rt(1.2))
        self.next_slide()
        self.add(area, Fg, dot)
        self.play(x.animate.set_value(hi), run_time=self.rt(self.p["sweep_time"]), rate_func=linear)


_TAYLOR = {
    "sin": (np.sin, r"\sin x", lambda k, c: [np.sin, np.cos, lambda x: -np.sin(x), lambda x: -np.cos(x)][k % 4](c)),
    "cos": (np.cos, r"\cos x", lambda k, c: [np.cos, lambda x: -np.sin(x), lambda x: -np.cos(x), np.sin][k % 4](c)),
    "exp": (np.exp, r"e^x", lambda k, c: np.exp(c)),
    "log1p": (
        lambda x: np.log1p(x),
        r"\ln(1+x)",
        lambda k, c: np.log1p(c) if k == 0 else (-1) ** (k - 1) * math.factorial(k - 1) / (1 + c) ** k,
    ),
    "geom": (lambda x: 1 / (1 - x), r"\frac{1}{1-x}", lambda k, c: math.factorial(k) / (1 - c) ** (k + 1)),
}


class TaylorSeries(_Plot):
    ID, NAME, CATEGORY = "taylor_series", "Taylor series", "Calculus"
    DESCRIPTION = "Taylor polynomials of increasing degree hug the function around the expansion point."
    KEYWORDS = ("series", "polynomial approximation", "maclaurin")
    SCHEMA = [
        P(
            "func",
            "choice",
            "sin",
            label="Function",
            options=[["sin", "sin x"], ["cos", "cos x"], ["exp", "e^x"], ["log1p", "ln(1+x)"], ["geom", "1/(1-x)"]],
        ),
        P("center", "number", 0.0, label="Expand around"),
        P("degrees", "numbers", [1, 3, 5, 7, 9], label="Degrees", help="e.g. 1 3 5 7 9"),
        P("x_range", "range", [-7, 7], label="x range"),
        P("color", "color", "accent1", group="Style"),
        P("poly_color", "color", "accent3", group="Style"),
        P("y_auto", "bool", True, label="Automatic y range", group="Advanced"),
        P("y_range", "range", [-3, 3], label="y range", group="Advanced"),
        P("step_time", "number", 1.2, label="Time per degree (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        f, name, dk = _TAYLOR[self.p["func"]]
        c = self.p["center"]
        lo, hi = self.p["x_range"]
        if self.p["func"] in ("log1p",) and lo <= -1:
            lo = -0.99
        if self.p["y_auto"]:
            r = sample_range(f, lo, hi)
            self.p["y_auto"] = False
            self.p["y_range"] = [max(r[0], -4), min(r[1], 4)] if self.p["func"] in ("sin", "cos") else [r[0], r[1]]
        ax = self.make_axes([f], [lo, hi])
        g = curve(ax, f, lo, hi, self.c("color"))
        degs = sorted({max(0, int(d)) for d in self.p["degrees"]})[:10]
        coef = [dk(k, c) / math.factorial(k) for k in range(max(degs) + 1)]
        poly = lambda n: lambda x: sum(coef[k] * (x - c) ** k for k in range(n + 1))
        pc = self.c("poly_color")
        x0, x1, y0, y1 = self.content_box()
        title = self.tex(name, 40, self.c("color"))
        title.move_to([x0 + 0.3 + title.width / 2, y1 - 0.35, 0])
        cdot = Dot(ax.c2p(c, float(f(c))), color=pc, radius=0.07)
        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(g), FadeIn(title), FadeIn(cdot), run_time=self.rt(1.2))
        cur = lab = None
        for n in degs:
            nxt = curve(ax, poly(n), lo, hi, pc, width=4)
            lab2 = self.tex(r"T_{%d}(x)" % n, 40, pc)
            lab2.move_to([x1 - 0.3 - lab2.width / 2, y1 - 0.35, 0])
            self.next_slide()
            if cur is None:
                self.play(Create(nxt), FadeIn(lab2), run_time=self.rt(self.p["step_time"]))
            else:
                self.play(
                    FadeOut(cur), FadeIn(nxt), ReplacementTransform(lab, lab2), run_time=self.rt(self.p["step_time"])
                )
            cur, lab = nxt, lab2


class EpsilonDelta(_Plot):
    ID, NAME, CATEGORY = "epsilon_delta", "Epsilon-delta limit", "Calculus"
    DESCRIPTION = "For each tolerance ε around L, a δ-window around a keeps the graph inside the band."
    KEYWORDS = ("limit", "continuity", "epsilon", "delta")
    SCHEMA = [
        P("f", "expr", "0.5x^2 + 1", label="f(x)"),
        P("a", "number", 1.5, label="Point a"),
        P("x_range", "range", [-0.5, 3], label="x range"),
        P("epsilons", "numbers", [0.8, 0.4, 0.15], label="Tolerances ε"),
        P("color", "color", "accent1", group="Style"),
        P("eps_color", "color", "accent2", group="Style"),
        P("delta_color", "color", "accent4", group="Style"),
        *Y_FIELDS,
        P("step_time", "number", 1.4, label="Time per ε (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        from manim import Rectangle

        f = self.fn("f")
        a = self.p["a"]
        lo, hi = self.p["x_range"]
        L = float(f(a))
        ax = self.make_axes([f], self.p["x_range"])
        g = curve(ax, f, lo, hi, self.c("color"))
        ec, dc = self.c("eps_color"), self.c("delta_color")
        pt = Dot(ax.c2p(a, L), color=self.fg, radius=0.07)

        def delta_for(eps):
            d = hi - lo
            for _ in range(60):
                xs = np.linspace(a - d, a + d, 401)
                if np.all(np.abs(np.asarray(f(xs), float) - L) < eps):
                    return d
                d *= 0.85
            return d

        def bands(eps):
            d = delta_for(eps)
            yb = Rectangle(
                width=abs(ax.c2p(hi, 0)[0] - ax.c2p(lo, 0)[0]),
                height=abs(ax.c2p(0, L + eps)[1] - ax.c2p(0, L - eps)[1]),
                stroke_width=0,
                fill_color=ec,
                fill_opacity=0.18,
            ).move_to(ax.c2p((lo + hi) / 2, L))
            xb = Rectangle(
                width=abs(ax.c2p(a + d, 0)[0] - ax.c2p(a - d, 0)[0]),
                height=abs(ax.c2p(0, ax.y_range[1])[1] - ax.c2p(0, ax.y_range[0])[1]),
                stroke_width=0,
                fill_color=dc,
                fill_opacity=0.18,
            ).move_to(ax.c2p(a, (ax.y_range[0] + ax.y_range[1]) / 2))
            x0, x1, y0, y1 = self.content_box()
            lab = self.tex(r"\varepsilon=%g\;\Rightarrow\;\delta\approx%.3g" % (eps, d), 36)
            lab.move_to([x1 - 0.3 - lab.width / 2, y1 - 0.35, 0])
            return VGroup(yb, xb), lab

        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(g), FadeIn(pt), run_time=self.rt(1.2))
        cur = None
        for eps in self.p["epsilons"][:6]:
            b, lab = bands(abs(eps))
            self.next_slide()
            if cur is None:
                self.play(FadeIn(b), FadeIn(lab), run_time=self.rt(self.p["step_time"]))
            else:
                self.play(
                    Transform(cur[0], b), ReplacementTransform(cur[1], lab), run_time=self.rt(self.p["step_time"])
                )
                b = cur[0]
            cur = (b, lab)
