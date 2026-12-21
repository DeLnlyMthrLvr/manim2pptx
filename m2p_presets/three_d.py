"""3D: surfaces z = f(x, y), parametric surfaces, space curves, and contour maps."""

from __future__ import annotations

import numpy as np
from manim import (
    DEGREES,
    DOWN,
    OUT,
    Create,
    FadeIn,
    ManimColor,
    Surface,
    ThreeDAxes,
    ThreeDScene,
    VGroup,
    VMobject,
    interpolate_color,
    linear,
    smooth,
)

from .core import P, Preset, auto_range, compile_expr


class Preset3D(Preset, ThreeDScene):
    """3D presets: camera angles and an optional orbit are shared fields."""

    FPS = 15  # every frame re-projects hundreds of faces; Morph keyframes need no more
    VIEW = [
        P("elevation", "number", 65.0, label="Camera elevation (°)", min=0, max=90, group="Camera"),
        P("azimuth", "number", -45.0, label="Camera azimuth (°)", min=-360, max=360, group="Camera"),
        P(
            "orbit",
            "number",
            60.0,
            label="Orbit by (°)",
            min=-360,
            max=360,
            help="0 for no camera move",
            group="Camera",
        ),
        P("orbit_time", "number", 4.0, label="Orbit time (s)", min=0.5, max=30, group="Timing"),
    ]

    def scale_colors(self, n=3):
        return [self.theme.accent(0), self.theme.accent(3), self.theme.accent(1)][:n]

    def start_camera(self):
        self.set_camera_orientation(phi=self.p["elevation"] * DEGREES, theta=self.p["azimuth"] * DEGREES)

    def orbit(self):
        if self.p["orbit"]:
            self.next_slide()
            self.move_camera(
                theta=(self.p["azimuth"] + self.p["orbit"]) * DEGREES,
                run_time=self.rt(self.p["orbit_time"]),
                rate_func=smooth,
            )


def _color_by(mob, values, colors):
    """Colour each face of a Surface by a scalar (0..1) through a list of colours."""
    cs = [ManimColor(c) for c in colors]
    for face, v in zip(mob, values):
        v = float(np.clip(v, 0, 1)) * (len(cs) - 1)
        i = min(int(v), len(cs) - 2)
        face.set_fill(interpolate_color(cs[i], cs[i + 1], v - i))


class SurfacePlot(Preset3D):
    ID, NAME, CATEGORY = "surface_plot", "Surface plot", "3D"
    DESCRIPTION = "z = f(x, y) coloured by height, drawn on 3D axes, then the camera orbits around it."
    KEYWORDS = ("3d", "surface", "multivariable", "z = f(x,y)")
    SCHEMA = [
        P("f", "expr", "sin(x) cos(y)", label="z = f(x, y)", vars=("x", "y")),
        P("x_range", "range", [-3, 3], label="x range"),
        P("y_range", "range", [-3, 3], label="y range"),
        P(
            "resolution",
            "int",
            20,
            label="Mesh resolution",
            min=6,
            max=48,
            help="Higher is smoother and heavier",
            group="Advanced",
        ),
        P("wireframe", "bool", True, label="Show mesh lines", group="Style"),
        *Preset3D.VIEW,
    ]

    def build(self):
        f = self.fn("f", "x", "y")
        (xa, xb), (ya, yb) = self.p["x_range"], self.p["y_range"]
        gx, gy = np.meshgrid(np.linspace(xa, xb, 60), np.linspace(ya, yb, 60))
        zs = np.asarray(f(gx, gy), float) * np.ones_like(gx)
        zs = zs[np.isfinite(zs)]
        za, zb = (float(zs.min()), float(zs.max())) if len(zs) else (-1.0, 1.0)
        if zb - za < 1e-9:
            za, zb = za - 1, zb + 1
        axes = ThreeDAxes(
            x_range=auto_range(xa, xb, 6),
            y_range=auto_range(ya, yb, 6),
            z_range=auto_range(za, zb, 4),
            x_length=6.5,
            y_length=6.5,
            z_length=3.6,
            axis_config={"color": self.theme.muted},
        )
        r = self.p["resolution"]
        surf = Surface(
            lambda u, v: axes.c2p(u, v, float(np.clip(f(u, v), za, zb))),
            u_range=[xa, xb],
            v_range=[ya, yb],
            resolution=(r, r),
        )
        mids = [(float(np.clip(f(*_face_uv(face, axes)), za, zb)) - za) / (zb - za) for face in surf]
        surf.set_style(
            fill_opacity=0.92,
            stroke_width=0.6 if self.p["wireframe"] else 0,
            stroke_color=self.theme.background,
            stroke_opacity=0.5,
        )
        _color_by(surf, mids, self.scale_colors())
        self.start_camera()
        if self.has_title:
            VGroup(axes, surf).shift(DOWN * 0.4 + OUT * 0)
        self.play(Create(axes), run_time=self.rt(1))
        self.next_slide()
        self.play(Create(surf), run_time=self.rt(2), rate_func=linear)
        self.orbit()


def _face_uv(face, axes):
    c = face.get_center()
    x, y, _ = axes.p2c(c)
    return x, y


_SURFACES = {
    "torus": (
        lambda u, v: np.array([(2 + 0.7 * np.cos(v)) * np.cos(u), (2 + 0.7 * np.cos(v)) * np.sin(u), 0.7 * np.sin(v)]),
        [0, 2 * np.pi],
        [0, 2 * np.pi],
    ),
    "sphere": (
        lambda u, v: 2 * np.array([np.cos(u) * np.sin(v), np.sin(u) * np.sin(v), np.cos(v)]),
        [0, 2 * np.pi],
        [0.001, np.pi - 0.001],
    ),
    "mobius": (
        lambda u, v: np.array(
            [(2 + v * np.cos(u / 2)) * np.cos(u), (2 + v * np.cos(u / 2)) * np.sin(u), v * np.sin(u / 2)]
        ),
        [0, 2 * np.pi],
        [-0.7, 0.7],
    ),
    "saddle": (lambda u, v: np.array([u, v, 0.35 * (u**2 - v**2)]), [-2.2, 2.2], [-2.2, 2.2]),
    "helicoid": (lambda u, v: np.array([v * np.cos(u), v * np.sin(u), 0.35 * u]), [0, 4 * np.pi], [-2, 2]),
}


class ParametricSurface(Preset3D):
    ID, NAME, CATEGORY = "parametric_surface", "Parametric surface", "3D"
    DESCRIPTION = "A torus, sphere, Möbius strip, saddle, helicoid or your own (x, y, z)(u, v), with a camera orbit."
    KEYWORDS = ("torus", "sphere", "mobius", "parametrisation")
    SCHEMA = [
        P(
            "shape",
            "choice",
            "torus",
            options=[
                ["torus", "Torus"],
                ["sphere", "Sphere"],
                ["mobius", "Möbius strip"],
                ["saddle", "Saddle"],
                ["helicoid", "Helicoid"],
                ["custom", "Custom"],
            ],
        ),
        P("x", "expr", "(2 + cos(v)) cos(u)", label="x(u, v)", vars=("u", "v"), group="Custom"),
        P("y", "expr", "(2 + cos(v)) sin(u)", label="y(u, v)", vars=("u", "v"), group="Custom"),
        P("z", "expr", "sin(v)", label="z(u, v)", vars=("u", "v"), group="Custom"),
        P("u_range", "range", [0, 6.2832], label="u range", group="Custom"),
        P("v_range", "range", [0, 6.2832], label="v range", group="Custom"),
        P("resolution", "int", 24, label="Mesh resolution", min=6, max=48, group="Advanced"),
        *Preset3D.VIEW,
    ]

    def build(self):
        if self.p["shape"] == "custom":
            fx, fy, fz = (compile_expr(self.p[k], ("u", "v")) for k in "xyz")
            fn = lambda u, v: np.array([fx(u, v), fy(u, v), fz(u, v)], dtype=float)
            ur, vr = self.p["u_range"], self.p["v_range"]
        else:
            fn, ur, vr = _SURFACES[self.p["shape"]]
        us, vs = np.meshgrid(np.linspace(*ur, 40), np.linspace(*vr, 40))
        pts = np.array([fn(u, v) for u, v in zip(us.ravel(), vs.ravel())])
        span = np.abs(pts).max() or 1.0
        k = 2.8 / span
        r = self.p["resolution"]
        surf = Surface(lambda u, v: fn(u, v) * k, u_range=ur, v_range=vr, resolution=(r, r))
        zs = np.array([face.get_center()[2] for face in surf])
        _color_by(surf, (zs - zs.min()) / max(1e-9, np.ptp(zs)), self.scale_colors())
        surf.set_style(fill_opacity=0.9, stroke_width=0.5, stroke_color=self.theme.background, stroke_opacity=0.5)
        axes = ThreeDAxes(
            x_range=[-3.5, 3.5, 1],
            y_range=[-3.5, 3.5, 1],
            z_range=[-3, 3, 1],
            x_length=7,
            y_length=7,
            z_length=6,
            axis_config={"color": self.theme.muted, "stroke_opacity": 0.5},
        )
        self.start_camera()
        self.play(Create(axes), run_time=self.rt(1))
        self.next_slide()
        self.play(Create(surf), run_time=self.rt(2.5), rate_func=linear)
        self.orbit()


class Curve3D(Preset3D):
    ID, NAME, CATEGORY = "curve_3d", "3D curve", "3D"
    DESCRIPTION = "A space curve r(t) is traced by a moving point, then the camera orbits around it."
    KEYWORDS = ("helix", "space curve", "parametric curve", "trajectory")
    SCHEMA = [
        P("x", "expr", "cos(t)", label="x(t)", vars=("t",)),
        P("y", "expr", "sin(t)", label="y(t)", vars=("t",)),
        P("z", "expr", "t/6", label="z(t)", vars=("t",)),
        P("t_range", "range", [0, 18.85], label="t range"),
        P("color", "color", "accent2", group="Style"),
        P("trace_time", "number", 4.0, label="Tracing time (s)", min=0.5, max=30, group="Timing"),
        *Preset3D.VIEW,
    ]

    def build(self):
        from manim import ParametricFunction

        fx, fy, fz = (compile_expr(self.p[k], ("t",)) for k in "xyz")
        ta, tb = self.p["t_range"]
        ts = np.linspace(ta, tb, 400)
        pts = np.array([[fx(t), fy(t), fz(t)] for t in ts], dtype=float)
        c = (pts.max(0) + pts.min(0)) / 2
        k = 2.8 / max(1e-9, np.abs(pts - c).max())
        axes = ThreeDAxes(
            x_range=[-3.5, 3.5, 1],
            y_range=[-3.5, 3.5, 1],
            z_range=[-3, 3, 1],
            x_length=7,
            y_length=7,
            z_length=6,
            axis_config={"color": self.theme.muted, "stroke_opacity": 0.5},
        )
        crv = ParametricFunction(
            lambda t: (np.array([fx(t), fy(t), fz(t)], float) - c) * k,
            t_range=[ta, tb],
            color=self.c("color"),
            stroke_width=5,
        )
        self.start_camera()
        self.play(Create(axes), run_time=self.rt(1))
        self.next_slide()
        self.play(Create(crv), run_time=self.rt(self.p["trace_time"]), rate_func=linear)
        self.orbit()


def contour_paths(f, xr, yr, levels, n=160):
    """Contour lines of f as lists of (x, y) polylines, one list per level (contourpy)."""
    import contourpy

    xs, ys = np.linspace(*xr, n), np.linspace(*yr, n)
    X, Y = np.meshgrid(xs, ys)
    Z = np.asarray(f(X, Y), float) * np.ones_like(X)
    gen = contourpy.contour_generator(X, Y, np.where(np.isfinite(Z), Z, np.nan))
    return [gen.lines(lv) for lv in levels], Z


class ContourLines(Preset):
    ID, NAME, CATEGORY = "contour_lines", "Contour lines", "3D"
    DESCRIPTION = (
        "Level sets of f(x, y) appear from low to high, like a topographic map, with an optional gradient field."
    )
    KEYWORDS = ("level sets", "isolines", "topographic", "gradient")
    SCHEMA = [
        P("f", "expr", "x^2 + 2 y^2 - 0.5 x y", label="f(x, y)", vars=("x", "y")),
        P("x_range", "range", [-3, 3], label="x range"),
        P("y_range", "range", [-2, 2], label="y range"),
        P("levels", "int", 10, label="Number of levels", min=2, max=30),
        P("gradient", "bool", True, label="Show gradient arrows"),
        P("draw_time", "number", 2.5, label="Drawing time (s)", min=0.3, max=20, group="Timing"),
    ]

    def build(self):
        from manim import Arrow, Axes, GrowArrow, LaggedStart

        f = self.fn("f", "x", "y")
        xr, yr = self.p["x_range"], self.p["y_range"]
        x0, x1, y0, y1 = self.content_box()
        sx = (x1 - x0) * 0.86 / (xr[1] - xr[0])
        sy = (y1 - y0) * 0.86 / (yr[1] - yr[0])
        s = min(sx, sy)
        ax = Axes(
            x_range=auto_range(*xr, 6),
            y_range=auto_range(*yr, 6),
            x_length=s * (auto_range(*xr, 6)[1] - auto_range(*xr, 6)[0]),
            y_length=s * (auto_range(*yr, 6)[1] - auto_range(*yr, 6)[0]),
            tips=False,
            axis_config={"color": self.theme.muted, "include_numbers": True, "font_size": 20},
        )
        ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.1, 0])
        _, Z = contour_paths(f, xr, yr, [0])
        zf = Z[np.isfinite(Z)]
        lv = np.quantile(zf, np.linspace(0.03, 0.97, self.p["levels"]))
        lines, _ = contour_paths(f, xr, yr, lv)
        cols = [self.theme.accent(0), self.theme.accent(3), self.theme.accent(1)]
        groups = VGroup()
        for i, segs in enumerate(lines):
            t = i / max(1, len(lines) - 1) * 2
            j = min(int(t), 1)
            col = interpolate_color(ManimColor(cols[j]), ManimColor(cols[j + 1]), t - j)
            g = VGroup()
            for seg in segs:
                if len(seg) < 2:
                    continue
                m = VMobject(stroke_color=col, stroke_width=3)
                m.set_points_as_corners([ax.c2p(x, y) for x, y in seg[:: max(1, len(seg) // 120)]] + [ax.c2p(*seg[-1])])
                g.add(m)
            groups.add(g)
        self.play(Create(ax), run_time=self.rt(1))
        self.next_slide()
        self.play(LaggedStart(*[Create(g) for g in groups], lag_ratio=0.4), run_time=self.rt(self.p["draw_time"]))
        if self.p["gradient"]:
            arrows = VGroup()
            step = min((xr[1] - xr[0]) / 8, (yr[1] - yr[0]) / 6)
            for gx in np.linspace(*xr, 9)[1:-1]:
                for gy in np.linspace(*yr, 7)[1:-1]:
                    h = 1e-4
                    v = np.array(
                        [(f(gx + h, gy) - f(gx - h, gy)) / (2 * h), (f(gx, gy + h) - f(gx, gy - h)) / (2 * h)], float
                    )
                    nv = np.linalg.norm(v)
                    if not np.isfinite(nv) or nv < 1e-9:
                        continue
                    d = v / nv * 0.6 * step
                    arrows.add(
                        Arrow(
                            ax.c2p(gx, gy),
                            ax.c2p(gx + d[0], gy + d[1]),
                            buff=0,
                            color=self.theme.muted,
                            stroke_width=3,
                            max_tip_length_to_length_ratio=0.35,
                        )
                    )
            lab = self.tex(r"\nabla f", 36, self.theme.muted)
            lab.move_to([x1 - 0.3 - lab.width / 2, y1 - 0.3, 0])
            self.next_slide()
            self.play(LaggedStart(*[GrowArrow(a) for a in arrows], lag_ratio=0.03), FadeIn(lab), run_time=self.rt(1.5))
