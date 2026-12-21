"""Probability and statistics: normal areas, CLT, regression, Bayes, confidence intervals.
Random data come from a seeded generator, so the same values always give the same slides."""

from __future__ import annotations

import math

import numpy as np
from manim import (
    DOWN,
    RIGHT,
    UP,
    Axes,
    Create,
    DashedLine,
    Dot,
    FadeIn,
    Line,
    Rectangle,
    ReplacementTransform,
    Transform,
    ValueTracker,
    VGroup,
    always_redraw,
    smooth,
)

from .core import P, Preset, auto_range, nice_step


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def norm_pdf(x, mu=0.0, s=1.0):
    return np.exp(-0.5 * ((x - mu) / s) ** 2) / (s * np.sqrt(2 * np.pi))


def _ax(self, xr, yr, numbers=True, y_numbers=True):
    """Axes for data plots. A y axis without numbers (densities) is left out: it would only cut the
    shape in two where x = 0."""
    from .core import _dp

    x0, x1, y0, y1 = self.content_box()
    ax = Axes(
        x_range=xr,
        y_range=yr,
        x_length=(x1 - x0) * 0.86,
        y_length=(y1 - y0) * 0.72,
        tips=False,
        axis_config={"color": self.theme.muted, "font_size": 22, "include_numbers": numbers},
        x_axis_config={"decimal_number_config": {"num_decimal_places": _dp(xr), "color": self.theme.muted}},
        y_axis_config={
            "include_numbers": y_numbers,
            "decimal_number_config": {"num_decimal_places": _dp(yr), "color": self.theme.muted},
        },
    )
    ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.35, 0])
    if not y_numbers:
        ax.remove(ax.y_axis)
    return ax


def _corner(self, mob, where="UR"):
    x0, x1, y0, y1 = self.content_box()
    x = x1 - 0.3 - mob.width / 2 if where == "UR" else x0 + 0.3 + mob.width / 2
    return mob.move_to([x, y1 - 0.15 - mob.height / 2, 0])


class NormalProbability(Preset):
    ID, NAME, CATEGORY = "normal_probability", "Normal probability", "Probability and statistics"
    DESCRIPTION = "The bell curve is drawn, then the area between a and b fills in with its probability."
    KEYWORDS = ("gaussian", "z score", "area under curve", "distribution")
    SCHEMA = [
        P("mu", "number", 0.0, label="Mean μ"),
        P("sigma", "number", 1.0, label="Std deviation σ", min=1e-6),
        P("interval", "range", [-1, 1], label="Shade from, to"),
        P("sd_marks", "bool", True, label="Mark ±1σ, ±2σ"),
        P("color", "color", "accent1", group="Style"),
        P("area_color", "color", "accent2", group="Style"),
        P("fill_time", "number", 1.5, label="Fill time (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        mu, s = self.p["mu"], self.p["sigma"]
        a, b = self.p["interval"]
        lo, hi = mu - 4 * s, mu + 4 * s
        top = norm_pdf(mu, mu, s) * 1.15
        ax = _ax(self, [lo, hi, s], [0, top, nice_step(top, 4)], y_numbers=False)
        g = ax.plot(lambda x: norm_pdf(x, mu, s), x_range=[lo, hi], color=self.c("color"), stroke_width=5)
        aa, bb = max(a, lo), min(b, hi)
        area = ax.get_area(g, x_range=[aa, bb], color=self.c("area_color"), opacity=0.55)
        p = phi((b - mu) / s) - phi((a - mu) / s)
        lab = _corner(self, self.tex(r"P(%s\le X\le %s)=%.4f" % (f"{a:g}", f"{b:g}", p), 38))
        sub = self.tex(r"X\sim\mathcal N(%s,\,%s^2)" % (f"{mu:g}", f"{s:g}"), 32, self.theme.muted)
        _corner(self, sub, "UL")
        self.play(Create(ax), FadeIn(sub), run_time=self.rt(1))
        self.play(Create(g), run_time=self.rt(1.5))
        if self.p["sd_marks"]:
            marks = VGroup(
                *[
                    DashedLine(
                        ax.c2p(mu + k * s, 0),
                        ax.c2p(mu + k * s, norm_pdf(mu + k * s, mu, s)),
                        color=self.theme.muted,
                        stroke_width=2,
                    )
                    for k in (-2, -1, 1, 2)
                ]
            )
            self.play(Create(marks), run_time=self.rt(0.8))
        self.next_slide()
        self.play(FadeIn(area), FadeIn(lab), run_time=self.rt(self.p["fill_time"]))


_DISTS = {
    "uniform": (lambda r, n: r.uniform(0, 1, n), 0.5, math.sqrt(1 / 12)),
    "exponential": (lambda r, n: r.exponential(1.0, n), 1.0, 1.0),
    "bernoulli": (lambda r, n: (r.uniform(0, 1, n) < 0.3).astype(float), 0.3, math.sqrt(0.21)),
    "dice": (lambda r, n: r.integers(1, 7, n).astype(float), 3.5, math.sqrt(35 / 12)),
}


class CentralLimit(Preset):
    ID, NAME, CATEGORY = "central_limit", "Central limit theorem", "Probability and statistics"
    DESCRIPTION = "A histogram of sample means fills up batch by batch and settles onto the normal curve."
    KEYWORDS = ("CLT", "sample mean", "histogram", "sampling distribution")
    SCHEMA = [
        P(
            "dist",
            "choice",
            "exponential",
            label="Population",
            options=[
                ["uniform", "Uniform(0,1)"],
                ["exponential", "Exponential(1)"],
                ["bernoulli", "Bernoulli(0.3)"],
                ["dice", "Fair die"],
            ],
        ),
        P("n", "int", 10, label="Sample size n", min=1, max=500),
        P("batches", "numbers", [20, 100, 500, 2000], label="Means drawn (cumulative)"),
        P("bins", "int", 30, label="Bins", min=5, max=80, group="Advanced"),
        P("seed", "int", 1, label="Random seed", group="Advanced"),
        P("bar_color", "color", "accent1", group="Style"),
        P("curve_color", "color", "accent2", group="Style"),
        P("step_time", "number", 1.2, label="Time per batch (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        draw, m, sd = _DISTS[self.p["dist"]]
        n = self.p["n"]
        se = sd / math.sqrt(n)
        rng = np.random.default_rng(self.p["seed"])
        total = int(max(self.p["batches"]))
        means = draw(rng, total * n).reshape(total, n).mean(axis=1)
        lo, hi = m - 4 * se, m + 4 * se
        edges = np.linspace(lo, hi, self.p["bins"] + 1)
        w = edges[1] - edges[0]
        top = norm_pdf(m, m, se) * 1.35
        ax = _ax(self, [lo, hi, nice_step(hi - lo, 6)], [0, top, nice_step(top, 4)], y_numbers=False)
        bc = self.c("bar_color")

        def hist(k):
            cnt, _ = np.histogram(means[:k], bins=edges)
            dens = cnt / max(1, k) / w
            return VGroup(
                *[
                    Rectangle(
                        width=abs(ax.c2p(w, 0)[0] - ax.c2p(0, 0)[0]) * 0.92,
                        height=max(1e-3, abs(ax.c2p(0, d)[1] - ax.c2p(0, 0)[1])),
                        stroke_width=0,
                        fill_color=bc,
                        fill_opacity=0.75,
                    ).move_to(ax.c2p(e + w / 2, 0), aligned_edge=DOWN)
                    for e, d in zip(edges[:-1], dens)
                ]
            )

        lab0 = _corner(self, self.text(f"{self.p['dist'].capitalize()} population, n = {n}", 30), "UL")
        self.play(Create(ax), FadeIn(lab0), run_time=self.rt(1))
        cur = curlab = None
        for k in [int(b) for b in self.p["batches"]][:8]:
            h = hist(k)
            lab = _corner(self, self.tex(r"%d\ \text{sample means}" % k, 34))
            self.next_slide()
            if cur is None:
                self.play(FadeIn(h), FadeIn(lab), run_time=self.rt(self.p["step_time"]))
            else:
                self.play(Transform(cur, h), ReplacementTransform(curlab, lab), run_time=self.rt(self.p["step_time"]))
                h = cur
            cur, curlab = h, lab
        g = ax.plot(lambda x: norm_pdf(x, m, se), x_range=[lo, hi], color=self.c("curve_color"), stroke_width=5)
        note = self.tex(
            r"\mathcal N\!\left(%s,\ \tfrac{%s^2}{%d}\right)" % (f"{m:g}", f"{sd:.3g}", n), 34, self.c("curve_color")
        ).next_to(ax.c2p(m + 1.6 * se, norm_pdf(m + 1.6 * se, m, se)), UR, buff=0.15)
        self.next_slide()
        self.play(Create(g), FadeIn(note), run_time=self.rt(1.5))


from manim import UR  # noqa: E402


class LinearRegression(Preset):
    ID, NAME, CATEGORY = "linear_regression", "Linear regression", "Probability and statistics"
    DESCRIPTION = "Scattered data, a first guess line, then the least-squares line with its residuals."
    KEYWORDS = ("least squares", "fit", "residuals", "scatter plot")
    SCHEMA = [
        P("slope", "number", 0.8, label="True slope"),
        P("intercept", "number", 1.0, label="True intercept"),
        P("noise", "number", 0.8, label="Noise (std)", min=0),
        P("points", "int", 25, label="Points", min=3, max=200),
        P("x_range", "range", [0, 10], label="x range"),
        P("residuals", "bool", True, label="Show residuals"),
        P("seed", "int", 3, label="Random seed", group="Advanced"),
        P("point_color", "color", "accent1", group="Style"),
        P("line_color", "color", "accent2", group="Style"),
        P("fit_time", "number", 2.0, label="Fit time (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        rng = np.random.default_rng(self.p["seed"])
        lo, hi = self.p["x_range"]
        xs = np.sort(rng.uniform(lo, hi, self.p["points"]))
        ys = self.p["slope"] * xs + self.p["intercept"] + rng.normal(0, self.p["noise"], len(xs))
        b1, b0 = np.polyfit(xs, ys, 1)
        r2 = 1 - np.sum((ys - (b0 + b1 * xs)) ** 2) / max(1e-12, np.sum((ys - ys.mean()) ** 2))
        yr = auto_range(min(ys.min(), 0), ys.max() * 1.1, 6)
        ax = _ax(self, auto_range(lo, hi, 8), yr)
        dots = VGroup(*[Dot(ax.c2p(x, y), radius=0.06, color=self.c("point_color")) for x, y in zip(xs, ys)])
        lc = self.c("line_color")
        k, c0 = ValueTracker(0.0), ValueTracker(float(ys.mean()))
        line = always_redraw(
            lambda: Line(
                ax.c2p(lo, c0.get_value() + k.get_value() * lo),
                ax.c2p(hi, c0.get_value() + k.get_value() * hi),
                color=lc,
                stroke_width=5,
            )
        )
        res = always_redraw(
            lambda: VGroup(
                *[
                    Line(
                        ax.c2p(x, y),
                        ax.c2p(x, c0.get_value() + k.get_value() * x),
                        color=self.theme.accent(2),
                        stroke_width=2,
                        stroke_opacity=0.8,
                    )
                    for x, y in zip(xs, ys)
                ]
            )
        )
        eq = _corner(self, self.tex(r"\hat y=%.3g+%.3g\,x,\quad R^2=%.2f" % (b0, b1, r2), 36))
        self.play(Create(ax), run_time=self.rt(1))
        self.play(FadeIn(dots, lag_ratio=0.05), run_time=self.rt(1.2))
        self.next_slide()
        self.play(Create(line), run_time=self.rt(0.8))
        if self.p["residuals"]:
            self.add(res)
        self.next_slide()
        self.play(
            k.animate.set_value(b1), c0.animate.set_value(b0), run_time=self.rt(self.p["fit_time"]), rate_func=smooth
        )
        self.play(FadeIn(eq), run_time=self.rt(0.8))


def beta_pdf(x, a, b):
    lg = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    with np.errstate(all="ignore"):
        return np.exp(lg + (a - 1) * np.log(np.clip(x, 1e-9, 1)) + (b - 1) * np.log(np.clip(1 - x, 1e-9, 1)))


class BayesUpdate(Preset):
    ID, NAME, CATEGORY = "bayes_update", "Bayes update", "Probability and statistics"
    DESCRIPTION = "A Beta prior for a success probability sharpens into the posterior as observations arrive."
    KEYWORDS = ("bayesian", "prior", "posterior", "beta binomial")
    SCHEMA = [
        P("prior_a", "number", 2.0, label="Prior α", min=0.05),
        P("prior_b", "number", 2.0, label="Prior β", min=0.05),
        P("observations", "text", "1 0 1 1 0 1 1 1 0 1", label="Observations (1 = success, 0 = failure)"),
        P("steps", "int", 4, label="Update in steps", min=1, max=12),
        P("color", "color", "accent1", group="Style"),
        P("prior_color", "color", "accent2", group="Style"),
        P("step_time", "number", 1.2, label="Time per update (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        obs = [
            1 if t.strip() in ("1", "H", "h", "y", "Y") else 0
            for t in self.p["observations"].replace(",", " ").split()
            if t.strip()
        ]
        if not obs:
            from .core import ParamError

            raise ParamError("observations", "needs at least one 0 or 1")
        a0, b0 = self.p["prior_a"], self.p["prior_b"]
        cuts = sorted({round(len(obs) * (i + 1) / self.p["steps"]) for i in range(self.p["steps"])})
        states = [(a0 + sum(obs[:c]), b0 + c - sum(obs[:c]), c) for c in cuts]
        xs = np.linspace(0.001, 0.999, 400)
        top = max(beta_pdf(xs, a, b).max() for a, b, _ in [(a0, b0, 0)] + states) * 1.15
        ax = _ax(self, [0, 1, 0.1], [0, top, nice_step(top, 4)], y_numbers=False)
        prior = ax.plot(
            lambda x: beta_pdf(x, a0, b0), x_range=[0.001, 0.999], color=self.c("prior_color"), stroke_width=4
        )
        lab = _corner(
            self, self.tex(r"\text{Beta}(%s,%s)\ \text{prior}" % (f"{a0:g}", f"{b0:g}"), 36, self.c("prior_color"))
        )
        xl = self.tex(r"\theta", 32, self.theme.muted).next_to(ax.x_axis, RIGHT, buff=0.1)
        self.play(Create(ax), FadeIn(xl), run_time=self.rt(1))
        self.play(Create(prior), FadeIn(lab), run_time=self.rt(1.2))
        cur = prior.copy()
        cur.set_color(self.c("color"))
        first = True
        for a, b, c in states:
            post = ax.plot(
                lambda x, a=a, b=b: beta_pdf(x, a, b), x_range=[0.001, 0.999], color=self.c("color"), stroke_width=5
            )
            l2 = _corner(
                self,
                self.tex(
                    r"%d\ \text{obs.},\ %d\ \text{successes}:\ \text{Beta}(%s,%s)"
                    % (c, sum(obs[:c]), f"{a:g}", f"{b:g}"),
                    34,
                ),
            )
            self.next_slide()
            if first:
                self.play(
                    ReplacementTransform(cur, post),
                    ReplacementTransform(lab, l2),
                    prior.animate.set_stroke(opacity=0.4),
                    run_time=self.rt(self.p["step_time"]),
                )
                first = False
            else:
                self.play(
                    ReplacementTransform(cur, post),
                    ReplacementTransform(lab, l2),
                    run_time=self.rt(self.p["step_time"]),
                )
            cur, lab = post, l2


class ConfidenceIntervals(Preset):
    ID, NAME, CATEGORY = "confidence_intervals", "Confidence intervals", "Probability and statistics"
    DESCRIPTION = "Repeated samples give intervals around their means; about the stated share covers the true mean."
    KEYWORDS = ("coverage", "interval estimate", "repeated sampling")
    SCHEMA = [
        P("mu", "number", 10.0, label="True mean μ"),
        P("sigma", "number", 2.0, label="Population σ", min=1e-6),
        P("n", "int", 15, label="Sample size n", min=2, max=1000),
        P(
            "level",
            "choice",
            "0.95",
            label="Confidence level",
            options=[["0.9", "90%"], ["0.95", "95%"], ["0.99", "99%"]],
        ),
        P("count", "int", 30, label="Intervals", min=5, max=60),
        P("seed", "int", 5, label="Random seed", group="Advanced"),
        P("hit_color", "color", "accent1", group="Style"),
        P("miss_color", "color", "accent3", group="Style"),
        P("draw_time", "number", 3.0, label="Drawing time (s)", min=0.5, max=20, group="Timing"),
    ]

    def build(self):
        from manim import LaggedStart

        mu, s, n = self.p["mu"], self.p["sigma"], self.p["n"]
        z = {"0.9": 1.6449, "0.95": 1.96, "0.99": 2.5758}[self.p["level"]]
        rng = np.random.default_rng(self.p["seed"])
        means = rng.normal(mu, s, (self.p["count"], n)).mean(axis=1)
        half = z * s / math.sqrt(n)
        x0, x1, y0, y1 = self.content_box()
        span = 4.2 * s / math.sqrt(n)
        ax = Axes(
            x_range=auto_range(mu - span, mu + span, 6),
            y_range=[0, self.p["count"] + 1, 5],
            x_length=(x1 - x0) * 0.8,
            y_length=(y1 - y0) * 0.78,
            tips=False,
            axis_config={"color": self.theme.muted, "font_size": 22},
            x_axis_config={"include_numbers": True},
            y_axis_config={"include_ticks": False, "stroke_opacity": 0},
        )
        ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.3, 0])
        truth = DashedLine(ax.c2p(mu, 0), ax.c2p(mu, self.p["count"] + 1), color=self.fg, stroke_width=2)
        tl = self.tex(r"\mu=%s" % f"{mu:g}", 32).next_to(truth, UP, buff=0.1)
        bars, hits = VGroup(), 0
        for i, m in enumerate(means):
            ok = abs(m - mu) <= half
            hits += ok
            col = self.c("hit_color") if ok else self.c("miss_color")
            bars.add(
                VGroup(
                    Line(ax.c2p(m - half, i + 1), ax.c2p(m + half, i + 1), color=col, stroke_width=4),
                    Dot(ax.c2p(m, i + 1), radius=0.045, color=col),
                )
            )
        lab = _corner(self, self.tex(r"%d\ \text{of}\ %d\ \text{intervals cover}\ \mu" % (hits, len(means)), 34))
        sub = _corner(self, self.tex(r"\bar x\pm %.3g\,\tfrac{\sigma}{\sqrt{n}}" % z, 34, self.theme.muted), "UL")
        self.play(Create(ax), Create(truth), FadeIn(tl), FadeIn(sub), run_time=self.rt(1))
        self.next_slide()
        self.play(LaggedStart(*[FadeIn(b) for b in bars], lag_ratio=0.15), run_time=self.rt(self.p["draw_time"]))
        self.play(FadeIn(lab), run_time=self.rt(0.8))
