"""Signals: sums of sinusoids, Fourier series, sampling and aliasing, convolution."""

from __future__ import annotations

import numpy as np
from manim import (
    Axes,
    Create,
    Dot,
    FadeIn,
    Line,
    ReplacementTransform,
    Transform,
    ValueTracker,
    VGroup,
    always_redraw,
    linear,
)

from .core import P, Preset
from .functions import curve


def _stack_axes(self, rows, xr, yrs, gap=0.25, left=2.6):
    """``rows`` axes stacked vertically inside the content area, sharing an x range, with a
    ``left``-wide column kept free for row labels (see _row_label)."""
    x0, x1, y0, y1 = self.content_box()
    h = (y1 - y0 - gap * (rows - 1)) / rows
    out = []
    for i in range(rows):
        yr = yrs[i] if isinstance(yrs[0], (list, tuple)) else yrs
        ax = Axes(
            x_range=xr,
            y_range=yr,
            x_length=(x1 - x0 - left) * 0.97,
            y_length=h * 0.86,
            tips=False,
            axis_config={"color": self.theme.muted, "include_numbers": False, "stroke_width": 1.5},
        )
        ax.move_to([(x0 + left + x1) / 2, y1 - h / 2 - i * (h + gap), 0])
        ax.remove(ax.y_axis)
        ax.row_mid = y1 - h / 2 - i * (h + gap)
        ax.col_left = x0
        out.append(ax)
    return out


def _row_label(self, ax, s, color, size=26):
    m = self.tex(s, size, color)
    m.move_to([ax.col_left + 0.15 + m.width / 2, ax.row_mid, 0])
    return m


class SumOfSinusoids(Preset):
    ID, NAME, CATEGORY = "sum_of_sinusoids", "Sum of sinusoids", "Signals"
    DESCRIPTION = "Each sine component is drawn on its own row, then they add up into the signal below."
    KEYWORDS = ("superposition", "harmonics", "frequency", "waveform")
    SCHEMA = [
        P("amplitudes", "numbers", [1, 0.5, 0.3], label="Amplitudes"),
        P("frequencies", "numbers", [1, 3, 5], label="Frequencies (Hz)"),
        P("phases", "numbers", [0, 0, 0], label="Phases (degrees)", optional=True),
        P("duration", "number", 2.0, label="Time shown (s)", min=0.1),
        P("step_time", "number", 1.0, label="Time per component (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        A, F = self.p["amplitudes"], self.p["frequencies"]
        n = min(len(A), len(F), 5)
        ph = (list(self.p["phases"]) + [0] * n)[:n]
        T = self.p["duration"]
        comps = [lambda t, a=A[i], f=F[i], p=ph[i]: a * np.sin(2 * np.pi * f * t + np.radians(p)) for i in range(n)]
        total = lambda t: sum(c(t) for c in comps)
        amax = max(abs(a) for a in A[:n])
        tot_max = float(np.abs(total(np.linspace(0, T, 2000))).max())
        axs = _stack_axes(
            self,
            n + 1,
            [0, T, T / 4],
            [[-amax * 1.1, amax * 1.1, amax]] * n + [[-tot_max * 1.1, tot_max * 1.1, tot_max]],
        )

        def tag(ax, s, col):
            return _row_label(self, ax, s, col, 24)

        self.play(*[Create(ax) for ax in axs], run_time=self.rt(1))
        waves = []
        for i, ax in enumerate(axs[:-1]):
            w = curve(ax, comps[i], 0, T, self.theme.accent(i), width=3.5, n=max(300, int(F[i] * T * 40)))
            waves.append(w)
            lab = tag(
                ax,
                r"%s\sin(2\pi\cdot%s\,t%s)" % (f"{A[i]:g}", f"{F[i]:g}", "" if not ph[i] else r"%+g^\circ" % ph[i]),
                self.theme.accent(i),
            )
            self.play(Create(w), FadeIn(lab), run_time=self.rt(self.p["step_time"]))
        self.next_slide()
        s = curve(axs[-1], total, 0, T, self.fg, width=4.5, n=max(400, int(max(F[:n]) * T * 40)))
        copies = VGroup(*[w.copy() for w in waves])
        self.play(*[Transform(c, s.copy()) for c in copies], run_time=self.rt(1.5))
        self.remove(*copies)
        self.add(s)
        self.play(FadeIn(tag(axs[-1], r"\text{sum}", self.fg)), run_time=self.rt(0.5))


class FourierSquareWave(Preset):
    ID, NAME, CATEGORY = "fourier_square_wave", "Fourier square wave", "Signals"
    DESCRIPTION = (
        "Partial Fourier sums with more and more odd harmonics close in on a square wave (Gibbs overshoot included)."
    )
    KEYWORDS = ("fourier series", "harmonics", "gibbs", "partial sums")
    SCHEMA = [
        P(
            "wave",
            "choice",
            "square",
            options=[["square", "Square"], ["sawtooth", "Sawtooth"], ["triangle", "Triangle"]],
        ),
        P("terms", "numbers", [1, 2, 3, 5, 10, 25], label="Number of terms"),
        P("periods", "number", 2.0, label="Periods shown", min=0.5, max=8),
        P("color", "color", "accent1", group="Style"),
        P("target_color", "color", "accent2", group="Style"),
        P("step_time", "number", 1.0, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        w = self.p["wave"]
        L = self.p["periods"] * 2 * np.pi
        if w == "square":
            target = lambda x: np.sign(np.sin(x))
            term = lambda k, x: 4 / np.pi * np.sin((2 * k - 1) * x) / (2 * k - 1)
        elif w == "sawtooth":
            target = lambda x: ((x + np.pi) % (2 * np.pi) - np.pi) / np.pi
            term = lambda k, x: 2 / np.pi * (-1) ** (k + 1) * np.sin(k * x) / k
        else:
            target = lambda x: 2 / np.pi * np.arcsin(np.sin(x))
            term = lambda k, x: 8 / np.pi**2 * (-1) ** (k - 1) * np.sin((2 * k - 1) * x) / (2 * k - 1) ** 2
        x0, x1, y0, y1 = self.content_box()
        ax = Axes(
            x_range=[0, L, np.pi],
            y_range=[-1.5, 1.5, 0.5],
            x_length=(x1 - x0) * 0.9,
            y_length=(y1 - y0) * 0.75,
            tips=False,
            axis_config={"color": self.theme.muted, "include_numbers": False},
        )
        ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.3, 0])
        tg = VGroup(
            *[
                Line(
                    ax.c2p(a, target(a + 1e-6)),
                    ax.c2p(b, target(a + 1e-6)),
                    color=self.c("target_color"),
                    stroke_width=2.5,
                    stroke_opacity=0.7,
                )
                for a, b in _pieces(target, 0, L)
            ]
        )
        self.play(Create(ax), run_time=self.rt(1))
        self.play(Create(tg), run_time=self.rt(1))
        cur = lab = None
        for n in sorted({max(1, int(t)) for t in self.p["terms"]})[:10]:
            fn = lambda x, n=n: sum(term(k, x) for k in range(1, n + 1))
            g = curve(ax, fn, 0, L, self.c("color"), width=4, n=int(400 + 40 * n * self.p["periods"]))
            l2 = self.tex(r"%d\ \text{term%s}" % (n, "" if n == 1 else "s"), 36)
            l2.move_to([x1 - 0.3 - l2.width / 2, y1 - 0.3, 0])
            self.next_slide()
            if cur is None:
                self.play(Create(g), FadeIn(l2), run_time=self.rt(self.p["step_time"]))
            else:
                self.play(
                    ReplacementTransform(cur, g), ReplacementTransform(lab, l2), run_time=self.rt(self.p["step_time"])
                )
            cur, lab = g, l2


def _pieces(f, a, b, n=4000):
    """Flat runs of a piecewise-constant-looking function, for drawing its target as clean segments."""
    xs = np.linspace(a, b, n)
    ys = np.asarray(f(xs))
    out, start = [], xs[0]
    for i in range(1, n):
        if abs(ys[i] - ys[i - 1]) > 0.5:
            out.append((start, xs[i - 1]))
            start = xs[i]
    out.append((start, xs[-1]))
    if len(out) > 40:  # not piecewise constant: draw it as short chords instead
        return [(xs[i], xs[i + 1]) for i in range(0, n - 1, 25)]
    return out


class SamplingAliasing(Preset):
    ID, NAME, CATEGORY = "sampling_aliasing", "Sampling and aliasing", "Signals"
    DESCRIPTION = "A sine is sampled; below the Nyquist rate the samples trace a slower alias wave."
    KEYWORDS = ("nyquist", "alias", "sample rate", "undersampling")
    SCHEMA = [
        P("signal_hz", "number", 9.0, label="Signal frequency (Hz)", min=0.1),
        P("sample_hz", "number", 10.0, label="Sampling rate (Hz)", min=0.2),
        P("duration", "number", 1.0, label="Time shown (s)", min=0.1, max=10),
        P("color", "color", "accent1", group="Style"),
        P("sample_color", "color", "accent2", group="Style"),
        P("alias_color", "color", "accent3", group="Style"),
        P("step_time", "number", 1.5, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        from manim import LaggedStart

        f, fs, T = self.p["signal_hz"], self.p["sample_hz"], self.p["duration"]
        x0, x1, y0, y1 = self.content_box()
        ax = Axes(
            x_range=[0, T, T / 4],
            y_range=[-1.3, 1.3, 1],
            x_length=(x1 - x0) * 0.9,
            y_length=(y1 - y0) * 0.7,
            tips=False,
            axis_config={"color": self.theme.muted, "include_numbers": False},
        )
        ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.3, 0])
        sig = lambda t: np.sin(2 * np.pi * f * t)
        alias_f = abs(f - fs * round(f / fs))
        g = curve(ax, sig, 0, T, self.c("color"), width=3, n=int(max(400, f * T * 60)))
        ts = np.arange(0, T + 1e-9, 1 / fs)
        sc = self.c("sample_color")
        stems = VGroup(
            *[
                VGroup(
                    Line(ax.c2p(t, 0), ax.c2p(t, sig(t)), color=sc, stroke_width=2.5),
                    Dot(ax.c2p(t, sig(t)), radius=0.07, color=sc),
                )
                for t in ts
            ]
        )
        sgn = np.sign(np.sin(2 * np.pi * (f - fs * round(f / fs)) * 0.25 / max(alias_f, 1e-9))) or 1
        al = curve(ax, lambda t: sgn * np.sin(2 * np.pi * alias_f * t), 0, T, self.c("alias_color"), width=4)
        info = self.tex(r"f=%s\ \text{Hz},\ f_s=%s\ \text{Hz}" % (f"{f:g}", f"{fs:g}"), 34)
        info.move_to([x0 + 0.3 + info.width / 2, y1 - 0.3, 0])
        verdict = (
            r"f_s>2f:\ \text{samples recover the signal}"
            if fs > 2 * f
            else r"f_s<2f:\ \text{alias at}\ %s\ \text{Hz}" % f"{alias_f:.3g}"
        )
        vt = self.tex(verdict, 34, self.c("alias_color") if fs <= 2 * f else self.c("color"))
        vt.move_to([x1 - 0.3 - vt.width / 2, y1 - 0.3, 0])
        self.play(Create(ax), FadeIn(info), run_time=self.rt(1))
        self.play(Create(g), run_time=self.rt(self.p["step_time"]))
        self.next_slide()
        self.play(LaggedStart(*[FadeIn(s) for s in stems], lag_ratio=0.1), run_time=self.rt(self.p["step_time"]))
        self.next_slide()
        self.play(g.animate.set_stroke(opacity=0.3), run_time=self.rt(0.6))
        if fs <= 2 * f:
            self.play(Create(al), FadeIn(vt), run_time=self.rt(self.p["step_time"]))
        else:
            self.play(FadeIn(vt), run_time=self.rt(0.8))


_KERNELS = {
    "box": lambda t: ((np.asarray(t) >= -0.5) & (np.asarray(t) <= 0.5)).astype(float),
    "triangle": lambda t: np.clip(1 - np.abs(t), 0, None),
    "gaussian": lambda t: np.exp(-(t**2) / (2 * 0.3**2)),
    "exponential": lambda t: np.where(t >= 0, np.exp(-2 * t), 0.0),
}


class Convolution(Preset):
    ID, NAME, CATEGORY = "convolution", "Convolution", "Signals"
    DESCRIPTION = "g is flipped and slid across f; the overlap's area traces out (f∗g)(t) underneath."
    KEYWORDS = ("convolve", "kernel", "filter", "sliding")
    SCHEMA = [
        P("f", "choice", "box", label="f", options=[[k, k.capitalize()] for k in _KERNELS]),
        P("g", "choice", "exponential", label="g", options=[[k, k.capitalize()] for k in _KERNELS]),
        P("t_range", "range", [-2, 3], label="t range"),
        P("f_color", "color", "accent1", group="Style"),
        P("g_color", "color", "accent2", group="Style"),
        P("out_color", "color", "accent4", group="Style"),
        P("slide_time", "number", 5.0, label="Slide time (s)", min=0.5, max=30, group="Timing"),
    ]

    def build(self):
        f, g = _KERNELS[self.p["f"]], _KERNELS[self.p["g"]]
        lo, hi = self.p["t_range"]
        ts = np.linspace(lo - 3, hi + 3, 3001)
        dt = ts[1] - ts[0]
        conv = np.convolve(f(ts), g(ts), mode="same") * dt
        h = lambda t: np.interp(t, ts, conv)
        top, bot = _stack_axes(self, 2, [lo, hi, 1], [[0, 1.2, 0.5], [0, max(conv.max() * 1.2, 0.1), 0.5]])
        from manim import Polygon

        fg = curve(top, f, lo, hi, self.c("f_color"), width=4, n=800, connect=True)
        t = ValueTracker(lo)
        gc, oc = self.c("g_color"), self.c("out_color")
        flipped = always_redraw(
            lambda: curve(top, lambda s: g(t.get_value() - s), lo, hi, gc, width=4, n=400, connect=True)
        )
        ss = np.linspace(lo, hi, 240)

        def overlap():
            prod = f(ss) * g(t.get_value() - ss)
            pts = [top.c2p(lo, 0)] + [top.c2p(x, y) for x, y in zip(ss, prod)] + [top.c2p(hi, 0)]
            return Polygon(*pts, stroke_width=0, fill_color=oc, fill_opacity=0.5)

        overlap = always_redraw(overlap)
        out = always_redraw(lambda: curve(bot, h, lo, max(lo + 0.02, t.get_value()), oc, width=4, n=200, connect=True))
        marker = always_redraw(
            lambda: Line(top.c2p(t.get_value(), 0), top.c2p(t.get_value(), 1.2), color=self.theme.muted, stroke_width=2)
        )
        l1 = _row_label(self, top, r"f(\tau),\ g(t-\tau)", self.fg, 28)
        l2 = _row_label(self, bot, r"(f*g)(t)", oc, 28)
        self.play(Create(top), Create(bot), FadeIn(l1), FadeIn(l2), run_time=self.rt(1))
        self.play(Create(fg), run_time=self.rt(1))
        self.next_slide()
        self.play(Create(flipped), FadeIn(marker), run_time=self.rt(1))
        self.add(overlap, out)
        self.next_slide()
        self.play(t.animate.set_value(hi), run_time=self.rt(self.p["slide_time"]), rate_func=linear)
