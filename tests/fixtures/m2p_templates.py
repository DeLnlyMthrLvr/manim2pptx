"""Ribbon templates: parameterised Manim scenes. Every PARAMS entry becomes a form field
in the add-in and is stored in the slide tags, so the plot can be edited later.

PARAM_SPEC (optional) gives the add-in UI hints: label, kind (expr|number|color|range|bool|choice).
"""

from manim import *

_SAFE = {
    k: getattr(np, k)
    for k in (
        "sin",
        "cos",
        "tan",
        "arcsin",
        "arccos",
        "arctan",
        "sinh",
        "cosh",
        "tanh",
        "exp",
        "log",
        "log2",
        "log10",
        "sqrt",
        "abs",
        "sign",
        "floor",
        "ceil",
        "pi",
        "e",
        "heaviside",
    )
}


def expr_fn(expr: str, *vars_: str):
    """Compile a math expression string like 'a*sin(x)' into a numpy function."""
    code = compile(expr, "<expr>", "eval")
    for n in code.co_names:
        if n not in _SAFE and n not in vars_:
            raise ValueError(f"name '{n}' not allowed in expression")
    return lambda *vals: eval(code, {"__builtins__": {}}, dict(_SAFE, **dict(zip(vars_, vals))))


def _theme(scene, p):
    if p.get("theme", "dark") == "light":
        scene.camera.background_color = WHITE
        return BLACK
    scene.camera.background_color = p.get("background", "#0F1117")
    return WHITE


def _axes(p, fg):
    return Axes(
        x_range=p["x_range"],
        y_range=p["y_range"],
        x_length=p.get("x_length", 9),
        y_length=p.get("y_length", 5.5),
        tips=True,
        axis_config={"include_numbers": p.get("numbers", True), "font_size": 24, "color": fg},
    )


class FunctionPlot(Scene):
    """Axes, then f is drawn left to right, then its label is written."""

    PARAMS = {
        "f": "x**3/6 - x",
        "x_range": [-4, 4, 1],
        "y_range": [-4, 4, 1],
        "color": "#58C4DD",
        "label": r"f(x)=\tfrac{x^3}{6}-x",
        "theme": "dark",
        "draw_time": 2.0,
    }
    PARAM_SPEC = {
        "f": {"kind": "expr", "vars": ["x"]},
        "color": {"kind": "color"},
        "theme": {"kind": "choice", "options": ["dark", "light"]},
    }

    def construct(self):
        p = self.PARAMS
        fg = _theme(self, p)
        ax = _axes(p, fg)
        f = expr_fn(p["f"], "x")
        g = ax.plot(f, color=p["color"], stroke_width=5, use_smoothing=True)
        lbl = MathTex(p["label"], color=fg).to_corner(UL)
        self.add(ax)
        self.play(Create(g), run_time=p["draw_time"], rate_func=smooth)
        self.play(Write(lbl))


class ParameterSweep(Scene):
    """f(x; a) redrawn live while a slides from a0 to a1, with a readout."""

    PARAMS = {
        "f": "sin(a*x)/a",
        "a0": 1.0,
        "a1": 3.0,
        "x_range": [-6, 6, 1],
        "y_range": [-1.5, 1.5, 0.5],
        "color": "#FC6255",
        "theme": "dark",
        "sweep_time": 3.0,
    }
    PARAM_SPEC = {"f": {"kind": "expr", "vars": ["x", "a"]}, "color": {"kind": "color"}}

    def construct(self):
        p = self.PARAMS
        fg = _theme(self, p)
        ax = _axes(dict(p, numbers=False), fg)
        f = expr_fn(p["f"], "x", "a")
        a = ValueTracker(p["a0"])
        g = always_redraw(lambda: ax.plot(lambda x: f(x, a.get_value()), color=p["color"], stroke_width=5))
        readout = always_redraw(lambda: MathTex(f"a = {a.get_value():.2f}", color=fg).to_corner(UR))
        self.add(ax, g, readout)
        self.play(a.animate.set_value(p["a1"]), run_time=p["sweep_time"], rate_func=smooth)


class RiemannSum(Scene):
    """Left Riemann sums refining towards the integral."""

    PARAMS = {
        "f": "0.3*x**2 + 0.5",
        "x_range": [0, 4, 1],
        "y_range": [0, 5, 1],
        "a": 0.0,
        "b": 4.0,
        "steps": [1, 0.5, 0.25, 0.125],
        "theme": "dark",
    }
    PARAM_SPEC = {"f": {"kind": "expr", "vars": ["x"]}}

    def construct(self):
        p = self.PARAMS
        fg = _theme(self, p)
        ax = _axes(p, fg)
        g = ax.plot(expr_fn(p["f"], "x"), color=BLUE, stroke_width=5)
        mk = lambda dx: ax.get_riemann_rectangles(
            g, x_range=[p["a"], p["b"]], dx=dx, color=(TEAL, BLUE_E), fill_opacity=0.7, stroke_width=1
        )
        rects = mk(p["steps"][0])
        self.add(ax, g)
        self.play(FadeIn(rects))
        for dx in p["steps"][1:]:
            self.next_slide()
            self.play(Transform(rects, mk(dx)))


class LinearMap(Scene):
    """3b1b classic: the plane is transformed by a 2x2 matrix."""

    PARAMS = {"matrix": [[1, 1], [0, 1]], "theme": "dark", "run_time": 3.0}

    def construct(self):
        p = self.PARAMS
        _theme(self, p)
        plane = NumberPlane(x_range=[-8, 8], y_range=[-5, 5], background_line_style={"stroke_opacity": 0.5})
        i_hat = Vector([1, 0], color=GREEN)
        j_hat = Vector([0, 1], color=RED)
        m = (
            MathTex(
                r"\begin{bmatrix}%g & %g\\ %g & %g\end{bmatrix}"
                % (p["matrix"][0][0], p["matrix"][0][1], p["matrix"][1][0], p["matrix"][1][1])
            )
            .to_corner(UL)
            .add_background_rectangle()
        )
        self.add(plane, i_hat, j_hat, m)
        plane.prepare_for_nonlinear_transform()
        self.play(ApplyMatrix(p["matrix"], VGroup(plane, i_hat, j_hat)), run_time=p["run_time"])


class SurfacePlot(ThreeDScene):
    """z = f(x, y) surface coloured by height, optional camera orbit."""

    PARAMS = {
        "f": "sin(x)*cos(y)",
        "range": 3.0,
        "resolution": 18,
        "orbit_degrees": 60.0,
        "orbit_time": 3.0,
        "theme": "dark",
    }
    PARAM_SPEC = {"f": {"kind": "expr", "vars": ["x", "y"]}}

    def construct(self):
        p = self.PARAMS
        _theme(self, p)
        r = p["range"]
        f = expr_fn(p["f"], "x", "y")
        axes = ThreeDAxes(x_range=[-r, r], y_range=[-r, r], z_range=[-1.5, 1.5], x_length=6, y_length=6, z_length=3)
        surf = Surface(
            lambda u, v: axes.c2p(u, v, f(u, v)),
            u_range=[-r, r],
            v_range=[-r, r],
            resolution=(p["resolution"], p["resolution"]),
        )
        surf.set_fill_by_value(axes=axes, colorscale=[(BLUE_E, -1), (TEAL, 0), (YELLOW, 1)], axis=2)
        surf.set_style(fill_opacity=0.9, stroke_width=0.5, stroke_color=WHITE)
        self.set_camera_orientation(phi=65 * DEGREES, theta=-45 * DEGREES)
        self.add(axes, surf)
        if p["orbit_degrees"]:
            self.move_camera(theta=(-45 + p["orbit_degrees"]) * DEGREES, run_time=p["orbit_time"])


class VectorField2D(Scene):
    """Arrow field of F(x, y) = (P, Q), then a particle follows a flow line."""

    PARAMS = {"P": "-y", "Q": "x", "start": [2.0, 0.0], "flow_time": 3.0, "theme": "dark"}
    PARAM_SPEC = {"P": {"kind": "expr", "vars": ["x", "y"]}, "Q": {"kind": "expr", "vars": ["x", "y"]}}

    def construct(self):
        p = self.PARAMS
        _theme(self, p)
        P, Q = expr_fn(p["P"], "x", "y"), expr_fn(p["Q"], "x", "y")
        f = lambda pos: np.array([P(pos[0], pos[1]), Q(pos[0], pos[1]), 0.0])
        field = ArrowVectorField(f, x_range=[-6, 6, 1], y_range=[-3.5, 3.5, 1], length_func=lambda n: 0.45 * sigmoid(n))
        self.add(field)
        dot = Dot(np.array(p["start"] + [0.0]), color=YELLOW)
        trail = TracedPath(dot.get_center, stroke_color=YELLOW, stroke_width=3)
        self.add(trail, dot)
        dot.add_updater(lambda d, dt: d.shift(f(d.get_center()) * dt))
        self.wait(p["flow_time"])
        dot.clear_updaters()


class ParametricCurve(Scene):
    """A parametric curve traced by a moving point, e.g. a Lissajous figure."""

    PARAMS = {
        "x": "3*sin(3*t)",
        "y": "3*sin(2*t)",
        "t_max": 6.2832,
        "color": "#83C167",
        "draw_time": 3.0,
        "theme": "dark",
    }
    PARAM_SPEC = {
        "x": {"kind": "expr", "vars": ["t"]},
        "y": {"kind": "expr", "vars": ["t"]},
        "color": {"kind": "color"},
    }

    def construct(self):
        p = self.PARAMS
        _theme(self, p)
        X, Y = expr_fn(p["x"], "t"), expr_fn(p["y"], "t")
        plane = NumberPlane(x_range=[-7, 7], y_range=[-4, 4], background_line_style={"stroke_opacity": 0.3})
        curve = ParametricFunction(
            lambda t: np.array([X(t), Y(t), 0]), t_range=[0, p["t_max"]], color=p["color"], stroke_width=5
        )
        self.add(plane)
        self.play(Create(curve), run_time=p["draw_time"], rate_func=linear)


class FourierSquareWave(Scene):
    """Partial sums of a square wave's Fourier series, one more term per click."""

    PARAMS = {"terms": [1, 3, 5, 9, 15], "theme": "dark"}

    def construct(self):
        p = self.PARAMS
        fg = _theme(self, p)
        ax = Axes(
            x_range=[-PI, PI, PI / 2], y_range=[-1.5, 1.5, 0.5], x_length=10, y_length=5, axis_config={"color": fg}
        )
        target = ax.plot(
            lambda x: np.sign(np.sin(x)) or 0.0, color=GREY_B, stroke_width=2, discontinuities=[0], use_smoothing=False
        )
        partial = lambda n: ax.plot(
            lambda x: sum(4 / (PI * k) * np.sin(k * x) for k in range(1, n + 1, 2)), color=YELLOW, stroke_width=4
        )
        lbl = lambda n: MathTex(
            r"S_{%d}(x)=\sum_{k\ \mathrm{odd}}^{%d}\frac{4}{\pi k}\sin kx" % (n, n), color=fg, font_size=36
        ).to_corner(UL)
        curve, label = partial(p["terms"][0]), lbl(p["terms"][0])
        self.add(ax, target)
        self.play(Create(curve), Write(label))
        for n in p["terms"][1:]:
            self.next_slide()
            self.play(Transform(curve, partial(n)), Transform(label, lbl(n)))


class NormalProbability(Scene):
    """Normal density with the area P(a < X < b) shaded and labelled."""

    PARAMS = {"mu": 0.0, "sigma": 1.0, "a": -1.0, "b": 1.0, "theme": "dark"}

    def construct(self):
        p = self.PARAMS
        fg = _theme(self, p)
        mu, s = p["mu"], p["sigma"]
        pdf = lambda x: np.exp(-((x - mu) ** 2) / (2 * s * s)) / (s * np.sqrt(2 * PI))
        ax = Axes(
            x_range=[mu - 4 * s, mu + 4 * s, s],
            y_range=[0, 1.2 * pdf(mu), 0.1],
            x_length=10,
            y_length=4.5,
            axis_config={"color": fg},
        )
        g = ax.plot(pdf, color=BLUE, stroke_width=5)
        from math import erf, sqrt

        prob = 0.5 * (erf((p["b"] - mu) / (s * sqrt(2))) - erf((p["a"] - mu) / (s * sqrt(2))))
        area = ax.get_area(g, x_range=[p["a"], p["b"]], color=[BLUE_E, TEAL], opacity=0.6)
        lbl = MathTex(r"P(%g < X < %g) = %.3f" % (p["a"], p["b"], prob), color=fg).to_corner(UL)
        self.add(ax)
        self.play(Create(g))
        self.next_slide()
        self.play(FadeIn(area), Write(lbl))


TEMPLATES = [
    "FunctionPlot",
    "ParameterSweep",
    "RiemannSum",
    "LinearMap",
    "SurfacePlot",
    "VectorField2D",
    "ParametricCurve",
    "FourierSquareWave",
    "NormalProbability",
]
