"""Functions: plot, compare, parameter sweep, transformations."""

from __future__ import annotations

import numpy as np
from manim import (
    DOWN,
    LEFT,
    RIGHT,
    Create,
    FadeIn,
    Line,
    ReplacementTransform,
    ValueTracker,
    VGroup,
    VMobject,
    Write,
    always_redraw,
    smooth,
)

from .core import P, Preset, auto_range, sample_range


def curve(ax, f, lo, hi, color, width=5, n=600, y_range=None, connect=False):
    """Graph of f on [lo, hi] as one VMobject per continuous run: breaks at poles, NaNs and where the
    curve leaves the plotted y range, instead of drawing near-vertical spikes."""
    yr = y_range or ax.y_range
    ylo, yhi = yr[0], yr[1]
    span = yhi - ylo
    xs = np.linspace(lo, hi, n)
    with np.errstate(all="ignore"):
        ys = np.asarray(f(xs), dtype=float) * np.ones_like(xs)
    ok = np.isfinite(ys) & (ys > ylo - 0.01 * span) & (ys < yhi + 0.01 * span)
    # keep one point past each exit so the curve reaches the frame edge instead of stopping short
    ok_ext = ok.copy()
    ok_ext[1:] |= ok[:-1] & np.isfinite(ys[1:])
    ok_ext[:-1] |= ok[1:] & np.isfinite(ys[:-1])
    ok = ok_ext
    jump = np.zeros_like(ok)
    if not connect:  # break at poles; signals with real steps pass connect=True
        jump[1:] = np.abs(np.diff(ys)) > 0.5 * span
    out = VGroup()
    run = []
    for i in range(n):
        if ok[i] and not jump[i]:
            run.append(i)
        else:
            if len(run) > 1:
                out.add(_seg(ax, xs[run], ys[run], color, width, ylo, yhi))
            run = [i] if ok[i] else []
    if len(run) > 1:
        out.add(_seg(ax, xs[run], ys[run], color, width, ylo, yhi))
    return out


def _seg(ax, xs, ys, color, width, ylo, yhi):
    xs, ys = _clip_to_band(xs, ys, ylo, yhi)
    pts = [ax.c2p(x, y) for x, y in zip(xs, ys)]
    m = VMobject(color=color, stroke_width=width)
    steps = np.abs(np.diff(ys)) > 0.08 * max(1e-9, yhi - ylo)
    if steps.any():  # sharp corners (steps): straight segments, no smoothing overshoot
        m.set_points_as_corners(pts)
    else:
        m.set_points_smoothly(pts)
    return m


def _clip_to_band(xs, ys, ylo, yhi):
    """Replace the outside end points of a run by the exact crossing of the band edge."""
    xs, ys = np.array(xs, float), np.array(ys, float)
    for i in (0, -1):
        j = 1 if i == 0 else -2
        if len(xs) > 1 and not (ylo <= ys[i] <= yhi) and ylo <= ys[j] <= yhi:
            edge = yhi if ys[i] > yhi else ylo
            t = (edge - ys[j]) / (ys[i] - ys[j])
            xs[i], ys[i] = xs[j] + t * (xs[i] - xs[j]), edge
    return xs, np.clip(ys, ylo, yhi)


class _Plot(Preset):
    """Shared axes logic: x range from the form, y range automatic unless given."""

    def make_axes(self, fns, x_rng, *, numbers=True):
        lo, hi = x_rng
        if self.p.get("y_auto", True):
            yrs = [sample_range(f, lo, hi) for f in fns]
            y_rng = auto_range(min(r[0] for r in yrs), max(r[1] for r in yrs))
        else:
            y_rng = auto_range(*self.p["y_range"])
        x_axis = auto_range(lo, hi, 8)
        x_axis[0], x_axis[1] = lo, hi
        ax = self.axes(x_axis, y_rng, numbers=numbers, grid=self.p.get("grid", False))
        return ax


Y_FIELDS = [
    P("y_auto", "bool", True, label="Automatic y range", group="Advanced"),
    P("y_range", "range", [-4, 4], label="y range", group="Advanced"),
    P("grid", "bool", False, label="Grid lines", group="Style"),
]


class FunctionPlot(_Plot):
    ID, NAME, CATEGORY = "function_plot", "Function plot", "Functions"
    DESCRIPTION = "Axes appear, the graph is drawn left to right, then its label is written."
    KEYWORDS = ("graph", "plot", "curve")
    SCHEMA = [
        P("f", "expr", "x^3/6 - x", label="f(x)", help="Use x; ^ for powers, e.g. sin(2x) + x^2/4"),
        P("x_range", "range", [-4, 4], label="x range"),
        P("label", "latex", r"f(x)=\tfrac{x^3}{6}-x", label="Label (LaTeX)", help="Leave empty for none"),
        P("color", "color", "accent1", group="Style"),
        *Y_FIELDS,
        P("draw_time", "number", 2.0, label="Drawing time (s)", min=0.3, max=10, group="Timing"),
    ]
    NOTES = "Plot of f(x) = {f} on [{x_range}]."

    def build(self):
        f = self.fn("f")
        ax = self.make_axes([f], self.p["x_range"])
        g = curve(ax, f, *self.p["x_range"], self.c("color"))
        if getattr(ax, "grid_lines", None):
            self.add(ax.grid_lines)
        self.play(Create(ax), run_time=self.rt(1.0))
        self.next_slide()
        self.play(Create(g), run_time=self.rt(self.p["draw_time"]), rate_func=smooth)
        if self.p["label"].strip():
            lbl = self.tex(self.p["label"], 40, self.c("color"))
            x0, x1, y0, y1 = self.content_box()
            lbl.move_to([x1 - lbl.width / 2 - 0.2, y1 - lbl.height / 2 - 0.1, 0])
            self.play(Write(lbl), run_time=self.rt(1.0))


class CompareFunctions(_Plot):
    ID, NAME, CATEGORY = "compare_functions", "Compare functions", "Functions"
    DESCRIPTION = "Two or three functions drawn one after another on shared axes, each with its legend entry."
    KEYWORDS = ("overlay", "legend", "several")
    SCHEMA = [
        P("f", "expr", "sin(x)", label="f(x)"),
        P("g", "expr", "x - x^3/6", label="g(x)"),
        P("h", "text", "x - x^3/6 + x^5/120", label="h(x) (optional)", help="Leave empty for two functions"),
        P("x_range", "range", [-6, 6], label="x range"),
        P("labels", "text", r"\sin x; T_3(x); T_5(x)", label="Legend (LaTeX, separated by ;)"),
        *Y_FIELDS,
        P("draw_time", "number", 1.5, label="Drawing time each (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        from .core import compile_expr

        exprs = [self.p["f"], self.p["g"]] + ([self.p["h"]] if self.p["h"].strip() else [])
        fns = [compile_expr(e, ("x",)) for e in exprs]
        if not self.p["y_auto"]:
            pass
        else:  # compare on the first function's scale so a diverging approximation does not flatten it
            self.p["y_auto"] = False
            r = sample_range(fns[0], *self.p["x_range"])
            self.p["y_range"] = [r[0] * 1.6, r[1] * 1.6]
        ax = self.make_axes(fns, self.p["x_range"])
        labels = [s.strip() for s in self.p["labels"].split(";")]
        legend = VGroup()
        self.play(Create(ax), run_time=self.rt(1.0))
        for i, f in enumerate(fns):
            col = self.theme.accent(i)
            g = curve(ax, f, *self.p["x_range"], col)
            entry = VGroup(
                Line(ORIGIN_L, ORIGIN_L + RIGHT * 0.5, color=col, stroke_width=5),
                self.tex(labels[i] if i < len(labels) and labels[i] else f"f_{i + 1}(x)", 32, col),
            ).arrange(RIGHT, buff=0.15)
            legend.add(entry)
            legend.arrange(DOWN, aligned_edge=LEFT, buff=0.15)
            x0, x1, y0, y1 = self.content_box()
            legend.move_to([x1 - legend.width / 2 - 0.2, y1 - legend.height / 2 - 0.1, 0])
            self.next_slide()
            self.play(Create(g), FadeIn(entry), run_time=self.rt(self.p["draw_time"]))


ORIGIN_L = np.array([0.0, 0.0, 0.0])


class ParameterSweep(_Plot):
    ID, NAME, CATEGORY = "parameter_sweep", "Parameter sweep", "Functions"
    DESCRIPTION = "f(x; a) redrawn live while the parameter a slides between two values, with a readout."
    KEYWORDS = ("slider", "family", "animate parameter")
    SCHEMA = [
        P("f", "expr", "sin(a*x)/a", label="f(x; a)", vars=("x", "a"), help="Use x and the parameter a"),
        P("a_from", "number", 1.0, label="a from"),
        P("a_to", "number", 3.0, label="a to"),
        P("x_range", "range", [-6, 6], label="x range"),
        P("readout", "latex", "a", label="Parameter name (LaTeX)"),
        P("color", "color", "accent3", group="Style"),
        *Y_FIELDS,
        P("sweep_time", "number", 3.0, label="Sweep time (s)", min=0.5, max=20, group="Timing"),
        P("back", "bool", False, label="Sweep back afterwards", group="Timing"),
    ]

    def build(self):
        f = self.fn("f", "x", "a")
        a0, a1 = self.p["a_from"], self.p["a_to"]
        lo, hi = self.p["x_range"]
        if self.p["y_auto"]:
            rs = [sample_range(lambda x, a=a: f(x, a), lo, hi) for a in np.linspace(a0, a1, 5)]
            self.p["y_auto"] = False
            self.p["y_range"] = [min(r[0] for r in rs), max(r[1] for r in rs)]
        ax = self.make_axes([lambda x: f(x, a0)], self.p["x_range"])
        a = ValueTracker(a0)
        col = self.c("color")
        g = always_redraw(lambda: curve(ax, lambda x: f(x, a.get_value()), lo, hi, col, n=300))
        x0, x1, y0, y1 = self.content_box()
        readout = self.readout(self.p["readout"] or "a", a)
        self.play(Create(ax), run_time=self.rt(1.0))
        self.play(Create(g), FadeIn(readout), run_time=self.rt(1.2))
        self.next_slide()
        self.play(a.animate.set_value(a1), run_time=self.rt(self.p["sweep_time"]), rate_func=smooth)
        if self.p["back"]:
            self.next_slide()
            self.play(a.animate.set_value(a0), run_time=self.rt(self.p["sweep_time"]), rate_func=smooth)


class FunctionTransform(_Plot):
    ID, NAME, CATEGORY = "function_transform", "Function transformations", "Functions"
    DESCRIPTION = "Builds a·f(b(x−h))+k from f one change at a time: stretch, compress, shift right, shift up."
    KEYWORDS = ("shift", "stretch", "translate", "scale")
    SCHEMA = [
        P("f", "expr", "x^2", label="Base f(x)"),
        P("a", "number", 0.5, label="Vertical stretch a"),
        P("b", "number", 2.0, label="Horizontal factor b"),
        P("h", "number", 1.0, label="Shift right h"),
        P("k", "number", -1.0, label="Shift up k"),
        P("x_range", "range", [-3, 3], label="x range"),
        *Y_FIELDS,
        P("step_time", "number", 1.5, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        f = self.fn("f")
        lo, hi = self.p["x_range"]
        A, B, H, K = (self.p[k] for k in "abhk")
        g = lambda x, a, b, h, k: a * f(b * (x - h)) + k
        if self.p["y_auto"]:
            rs = [
                sample_range(lambda x, s=s: g(x, *s), lo, hi)
                for s in [(1, 1, 0, 0), (A, 1, 0, 0), (A, B, 0, 0), (A, B, H, 0), (A, B, H, K)]
            ]
            self.p["y_auto"] = False
            self.p["y_range"] = [min(r[0] for r in rs), max(r[1] for r in rs)]
        ax = self.make_axes([f], self.p["x_range"])
        base = curve(ax, f, lo, hi, self.theme.muted, width=3)
        st = [ValueTracker(v) for v in (1.0, 1.0, 0.0, 0.0)]
        col = self.theme.accent(0)
        live = always_redraw(lambda: curve(ax, lambda x: g(x, *(t.get_value() for t in st)), lo, hi, col, n=300))
        x0, x1, y0, y1 = self.content_box()

        def eq(s):
            m = self.tex(s, 38)
            m.move_to([x1 - m.width / 2 - 0.2, y1 - 0.35, 0])
            return m

        steps = [
            (0, A, r"y=%s\,f(x)" % _n(A)),
            (1, B, r"y=%s\,f(%s x)" % (_n(A), _n(B))),
            (2, H, r"y=%s\,f(%s(x-%s))" % (_n(A), _n(B), _n(H))),
            (3, K, r"y=%s\,f(%s(x-%s))%s" % (_n(A), _n(B), _n(H), _signed(K))),
        ]
        cur = eq("y=f(x)")
        self.play(Create(ax), run_time=self.rt(1.0))
        self.play(Create(base), FadeIn(cur), run_time=self.rt(1.2))
        self.add(live)
        for i, v, s in steps:
            self.next_slide()
            nxt = eq(s)
            self.play(st[i].animate.set_value(v), ReplacementTransform(cur, nxt), run_time=self.rt(self.p["step_time"]))
            cur = nxt


def _n(v: float) -> str:
    return f"{v:g}"


def _signed(v: float) -> str:
    return f"+{v:g}" if v >= 0 else f"{v:g}"
