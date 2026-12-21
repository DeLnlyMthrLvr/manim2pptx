"""Machine learning: gradient descent on a loss landscape, k-means, a logistic-regression boundary."""

from __future__ import annotations

import numpy as np
from manim import (
    DOWN,
    RIGHT,
    Axes,
    Create,
    Dot,
    FadeIn,
    Line,
    ManimColor,
    ReplacementTransform,
    Transform,
    ValueTracker,
    VGroup,
    VMobject,
    always_redraw,
    interpolate_color,
    linear,
)

from .core import P, Preset, compile_expr
from .three_d import contour_paths

_LOSSES = {
    "bowl": "x^2 + 3 y^2",
    "rosenbrock": "(1 - x)^2 + 5 (y - x^2)^2",
    "saddle": "x^2 - y^2 + 0.1 y^4",
    "two_minima": "(x^2 - 1)^2 + y^2 + 0.3 x",
}


def _square_axes(self, xr, yr, numbers=True):
    x0, x1, y0, y1 = self.content_box()
    s = min((x1 - x0) * 0.82 / (xr[1] - xr[0]), (y1 - y0) * 0.86 / (yr[1] - yr[0]))
    ax = Axes(
        x_range=[xr[0], xr[1], (xr[1] - xr[0]) / 4],
        y_range=[yr[0], yr[1], (yr[1] - yr[0]) / 4],
        x_length=s * (xr[1] - xr[0]),
        y_length=s * (yr[1] - yr[0]),
        tips=False,
        axis_config={"color": self.theme.muted, "include_numbers": False, "stroke_opacity": 0.6},
    )
    ax.move_to([(x0 + x1) / 2 - 0.6, (y0 + y1) / 2 - 0.1, 0])
    return ax


def _contours(self, ax, f, xr, yr, levels=12, width=2.0):
    _, Z = contour_paths(f, xr, yr, [0])
    zf = Z[np.isfinite(Z)]
    lv = np.quantile(zf, np.linspace(0.02, 0.9, levels) ** 2)
    lines, _ = contour_paths(f, xr, yr, lv)
    out = VGroup()
    a, b = ManimColor(self.theme.accent(0)), ManimColor(self.theme.muted)
    for i, segs in enumerate(lines):
        col = interpolate_color(a, b, i / max(1, len(lines) - 1))
        for seg in segs:
            if len(seg) > 1:
                m = VMobject(stroke_color=col, stroke_width=width, stroke_opacity=0.8)
                m.set_points_as_corners([ax.c2p(x, y) for x, y in seg[:: max(1, len(seg) // 100)]] + [ax.c2p(*seg[-1])])
                out.add(m)
    return out


class GradientDescent(Preset):
    ID, NAME, CATEGORY = "gradient_descent", "Gradient descent", "Machine learning"
    DESCRIPTION = "Steps of gradient descent walk downhill across the loss contours; the loss is read out at each step."
    KEYWORDS = ("optimisation", "learning rate", "loss landscape", "SGD", "momentum")
    SCHEMA = [
        P(
            "loss",
            "choice",
            "bowl",
            label="Loss",
            options=[
                ["bowl", "Elongated bowl"],
                ["rosenbrock", "Rosenbrock"],
                ["saddle", "Saddle"],
                ["two_minima", "Two minima"],
                ["custom", "Custom"],
            ],
        ),
        P("custom", "expr", "x^2 + 3 y^2", label="Custom L(x, y)", vars=("x", "y"), group="Custom"),
        P("x_range", "range", [-2.5, 2.5], label="x range"),
        P("y_range", "range", [-1.6, 1.6], label="y range"),
        P("start", "numbers", [-2.2, 1.2], label="Start point", length=2),
        P("lr", "number", 0.3, label="Learning rate", min=1e-5, max=10),
        P("momentum", "number", 0.0, label="Momentum", min=0, max=0.99),
        P("steps", "int", 30, label="Steps", min=1, max=300),
        P("path_color", "color", "accent2", group="Style"),
        P("walk_time", "number", 5.0, label="Walking time (s)", min=0.5, max=30, group="Timing"),
    ]

    def build(self):
        expr = self.p["custom"] if self.p["loss"] == "custom" else _LOSSES[self.p["loss"]]
        f = compile_expr(expr, ("x", "y"))
        xr, yr = self.p["x_range"], self.p["y_range"]
        ax = _square_axes(self, xr, yr)
        cont = _contours(self, ax, f, xr, yr)
        h = 1e-5
        grad = lambda x, y: np.array(
            [(f(x + h, y) - f(x - h, y)) / (2 * h), (f(x, y + h) - f(x, y - h)) / (2 * h)], float
        )
        p = np.array(self.p["start"], float)
        v = np.zeros(2)
        path = [p.copy()]
        for _ in range(self.p["steps"]):
            v = self.p["momentum"] * v - self.p["lr"] * grad(*p)
            p = p + v
            if not np.all(np.isfinite(p)) or np.abs(p).max() > 1e6:
                break
            path.append(p.copy())
        path = np.array(path)
        inside = (path[:, 0] >= xr[0]) & (path[:, 0] <= xr[1]) & (path[:, 1] >= yr[0]) & (path[:, 1] <= yr[1])
        if not inside.all():  # diverged out of view: stop the walk at the edge
            path = path[: max(2, int(np.argmin(inside)))]
        pc = self.c("path_color")
        k = ValueTracker(0)
        trail = always_redraw(lambda: _poly(ax, path[: max(2, int(k.get_value()) + 1)], pc))
        dot = always_redraw(lambda: Dot(ax.c2p(*path[min(len(path) - 1, int(k.get_value()))]), color=pc, radius=0.08))
        loss = ValueTracker(float(f(*path[0])))
        loss.add_updater(lambda m: m.set_value(float(f(*path[min(len(path) - 1, int(k.get_value()))]))))
        self.add(loss)
        x0, x1, y0, y1 = self.content_box()
        name = self.tex(expr.replace("**", "^").replace("*", r"\,"), 30, self.theme.muted)
        name.move_to([x1 - 0.2 - name.width / 2, y1 - 0.35, 0])
        ro = self.readout("L", loss, decimals=4, corner="UR", y_shift=0.75)
        info = self.tex(
            r"\eta=%s%s"
            % (f"{self.p['lr']:g}", r",\ \beta=%s" % f"{self.p['momentum']:g}" if self.p["momentum"] else ""),
            30,
        )
        info.move_to([x1 - 0.2 - info.width / 2, y1 - 1.6, 0])
        self.play(Create(ax), FadeIn(name), run_time=self.rt(1))
        self.play(Create(cont), run_time=self.rt(1.5))
        self.next_slide()
        self.play(FadeIn(dot), FadeIn(ro), FadeIn(info), run_time=self.rt(0.6))
        self.add(trail)
        self.next_slide()
        self.play(k.animate.set_value(len(path) - 1), run_time=self.rt(self.p["walk_time"]), rate_func=linear)


def _poly(ax, pts, color):
    m = VMobject(stroke_color=color, stroke_width=4)
    m.set_points_as_corners([ax.c2p(x, y) for x, y in pts])
    return m


def _blobs(rng, k, n, spread):
    centres = rng.uniform(-3, 3, (k, 2))
    return np.vstack([c + rng.normal(0, spread, (n, 2)) for c in centres])


class KMeans(Preset):
    ID, NAME, CATEGORY = "kmeans", "k-means", "Machine learning"
    DESCRIPTION = "Points are assigned to the nearest centroid, centroids move to their cluster means, and repeat."
    KEYWORDS = ("clustering", "centroids", "unsupervised", "Lloyd")
    SCHEMA = [
        P("k", "int", 3, label="Clusters k", min=2, max=6),
        P("points", "int", 40, label="Points per blob", min=5, max=200),
        P("spread", "number", 0.8, label="Blob spread", min=0.05, max=5),
        P("iterations", "int", 5, label="Iterations", min=1, max=15),
        P("seed", "int", 4, label="Random seed", group="Advanced"),
        P("step_time", "number", 1.0, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        rng = np.random.default_rng(self.p["seed"])
        k = self.p["k"]
        X = _blobs(rng, k, self.p["points"], self.p["spread"])
        lo, hi = X.min(0) - 0.6, X.max(0) + 0.6
        ax = _square_axes(self, [lo[0], hi[0]], [lo[1], hi[1]])
        ax.shift(RIGHT * 0.6)
        C = X[rng.choice(len(X), k, replace=False)].copy()
        cols = [self.theme.accent(i) for i in range(k)]
        dots = VGroup(*[Dot(ax.c2p(*x), radius=0.055, color=self.theme.muted) for x in X])
        cents = VGroup(*[_cross(ax.c2p(*c), cols[i]) for i, c in enumerate(C)])
        T = self.rt(self.p["step_time"])
        x0, x1, y0, y1 = self.content_box()
        self.play(FadeIn(dots, lag_ratio=0.01), run_time=self.rt(1))
        self.next_slide()
        self.play(FadeIn(cents), run_time=T)
        lab = None
        for it in range(self.p["iterations"]):
            lab2 = self.tex(r"\text{iteration } %d" % (it + 1), 32)
            lab2.move_to([x1 - 0.3 - lab2.width / 2, y1 - 0.3, 0])
            assign = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(-1), axis=1)
            self.next_slide()
            anims = [d.animate.set_color(cols[a]) for d, a in zip(dots, assign)]
            anims.append(FadeIn(lab2) if lab is None else ReplacementTransform(lab, lab2))
            self.play(*anims, run_time=T)
            lab = lab2
            newC = np.array([X[assign == j].mean(0) if np.any(assign == j) else C[j] for j in range(k)])
            if np.allclose(newC, C):
                done = self.tex(r"\text{converged}", 32, self.theme.accent(3))
                done.next_to(lab, DOWN, buff=0.15)
                self.play(FadeIn(done), run_time=T)
                break
            self.play(*[c.animate.move_to(ax.c2p(*nc)) for c, nc in zip(cents, newC)], run_time=T)
            C = newC


def _cross(p, color):
    from manim import VGroup as VG

    s = 0.14
    return VG(
        Line(p + np.array([-s, -s, 0]), p + np.array([s, s, 0]), color=color, stroke_width=6),
        Line(p + np.array([-s, s, 0]), p + np.array([s, -s, 0]), color=color, stroke_width=6),
    )


class DecisionBoundary(Preset):
    ID, NAME, CATEGORY = "decision_boundary", "Decision boundary", "Machine learning"
    DESCRIPTION = "Logistic regression trains on two classes; its boundary line rotates into place as accuracy rises."
    KEYWORDS = ("classification", "logistic regression", "perceptron", "linear classifier")
    SCHEMA = [
        P("points", "int", 40, label="Points per class", min=5, max=200),
        P("separation", "number", 2.5, label="Class separation", min=0, max=10),
        P("epochs", "numbers", [0, 2, 5, 20, 200], label="Show after epochs"),
        P("lr", "number", 0.5, label="Learning rate", min=1e-4, max=10),
        P("seed", "int", 2, label="Random seed", group="Advanced"),
        P("step_time", "number", 1.2, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        rng = np.random.default_rng(self.p["seed"])
        n, d = self.p["points"], self.p["separation"]
        A = rng.normal([-d / 2, -d / 4], 1.0, (n, 2))
        B = rng.normal([d / 2, d / 4], 1.0, (n, 2))
        X = np.vstack([A, B])
        y = np.r_[np.zeros(n), np.ones(n)]
        lo, hi = X.min(0) - 0.8, X.max(0) + 0.8
        ax = _square_axes(self, [lo[0], hi[0]], [lo[1], hi[1]])
        ca, cb = self.theme.accent(0), self.theme.accent(2)
        dots = VGroup(*[Dot(ax.c2p(*x), radius=0.06, color=ca if t == 0 else cb) for x, t in zip(X, y)])
        w = np.array([0.0, 1.0])
        b = 0.0
        epochs = sorted({max(0, int(e)) for e in self.p["epochs"]})[:8]
        states, e_done = {}, 0
        for target in epochs:
            for _ in range(target - e_done):
                p = 1 / (1 + np.exp(-(X @ w + b)))
                w -= self.p["lr"] * X.T @ (p - y) / len(y)
                b -= self.p["lr"] * float(np.mean(p - y))
            e_done = target
            acc = float(np.mean(((X @ w + b) > 0) == (y == 1)))
            states[target] = (w.copy(), b, acc)
        x0, x1, y0, y1 = self.content_box()

        def boundary(wv, bv):
            (xa, xb), (ya, yb) = (lo[0], hi[0]), (lo[1], hi[1])
            if abs(wv[1]) > 1e-9:
                xs = np.array([xa, xb])
                ys = -(wv[0] * xs + bv) / wv[1]
            else:
                xs = np.full(2, -bv / max(1e-9, wv[0]))
                ys = np.array([ya, yb])
            m = Line(ax.c2p(xs[0], ys[0]), ax.c2p(xs[1], ys[1]), color=self.fg, stroke_width=5)
            from manim import Rectangle

            from .linalg import _inside

            rect = Rectangle(width=ax.x_length, height=ax.y_length).move_to(ax.get_center())
            if not _inside(m, rect):
                m = Line(ax.c2p(xa, ya), ax.c2p(xa, ya + 1e-3), stroke_width=0)
            return m

        def label(e, acc):
            m = self.tex(r"\text{epoch } %d:\ \ %.0f\%%\ \text{correct}" % (e, acc * 100), 32)
            return m.move_to([x1 - 0.3 - m.width / 2, y1 - 0.3, 0])

        self.play(FadeIn(dots, lag_ratio=0.01), run_time=self.rt(1))
        line = lab = None
        for e in epochs:
            wv, bv, acc = states[e]
            l2, lab2 = boundary(wv, bv), label(e, acc)
            self.next_slide()
            if line is None:
                self.play(Create(l2), FadeIn(lab2), run_time=self.rt(self.p["step_time"]))
            else:
                self.play(Transform(line, l2), ReplacementTransform(lab, lab2), run_time=self.rt(self.p["step_time"]))
                l2 = line
            line, lab = l2, lab2
