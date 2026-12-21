"""Linear algebra in the plane: vectors, linear maps, eigenvectors, determinants, change of basis."""

from __future__ import annotations

import numpy as np
from manim import (
    DOWN,
    LEFT,
    RIGHT,
    UP,
    ApplyMatrix,
    Arrow,
    Create,
    DashedLine,
    FadeIn,
    GrowArrow,
    Line,
    NumberPlane,
    Polygon,
    ReplacementTransform,
    Transform,
    VGroup,
    smooth,
)

from .core import P, Preset


class _Plane(Preset):
    """A numbered plane fitted to the content area, with helpers in plane coordinates."""

    EXTENT = 4.5

    def plane(self, extent: float | None = None, faded: bool = False):
        e = extent or self.EXTENT
        x0, x1, y0, y1 = self.content_box()
        h = y1 - y0
        unit = h / (2 * e)
        half_w = (x1 - x0) / 2 / unit
        pl = NumberPlane(
            x_range=[-np.ceil(half_w), np.ceil(half_w), 1],
            y_range=[-np.ceil(e), np.ceil(e), 1],
            x_length=2 * np.ceil(half_w) * unit,
            y_length=2 * np.ceil(e) * unit,
            background_line_style={
                "stroke_color": self.theme.grid if faded else self.theme.accent(0),
                "stroke_width": 1.5,
                "stroke_opacity": 0.35 if not faded else 0.8,
            },
            axis_config={"stroke_color": self.theme.muted, "stroke_width": 2},
        )
        pl.move_to([(x0 + x1) / 2, (y0 + y1) / 2, 0])
        self.unit = unit
        self.o = pl.c2p(0, 0)
        return pl

    def P2(self, v):
        return self.o + np.array([v[0], v[1], 0.0]) * self.unit

    def arrow(self, v, color, start=(0, 0), width=6):
        return Arrow(
            self.P2(start),
            self.P2(np.add(start, v)),
            buff=0,
            color=color,
            stroke_width=width,
            max_tip_length_to_length_ratio=0.18,
            max_stroke_width_to_length_ratio=10,
        )

    def corner_label(self, mob, where="UL"):
        x0, x1, y0, y1 = self.content_box()
        x = x0 + 0.3 + mob.width / 2 if where == "UL" else x1 - 0.3 - mob.width / 2
        mob.move_to([x, y1 - 0.2 - mob.height / 2, 0])
        mob.set_z_index(5)
        return mob

    def matrix_tex(self, m, prefix="A"):
        return self.tex(r"%s=\begin{bmatrix}%s & %s\\ %s & %s\end{bmatrix}" % (prefix, *(_g(x) for x in m)), 36)


def _g(x):
    return f"{x:g}"


def _m(vals):
    return np.array([[vals[0], vals[1]], [vals[2], vals[3]]], dtype=float)


MATRIX = P(
    "matrix", "numbers", [1, 1, 0, 1], label="Matrix [a b; c d]", length=4, help="Four numbers, row by row: a b c d"
)


class VectorAddition(_Plane):
    ID, NAME, CATEGORY = "vector_addition", "Vector addition", "Linear algebra"
    DESCRIPTION = "u and v from the origin, v slides to the tip of u, and u+v closes the parallelogram."
    KEYWORDS = ("vectors", "sum", "parallelogram", "tip to tail")
    SCHEMA = [
        P("u", "numbers", [3, 1], label="u", length=2),
        P("v", "numbers", [1, 2], label="v", length=2),
        P("parallelogram", "bool", True, label="Show the parallelogram"),
        P("u_color", "color", "accent1", group="Style"),
        P("v_color", "color", "accent2", group="Style"),
        P("sum_color", "color", "accent4", group="Style"),
        P("step_time", "number", 1.2, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        u, v = self.p["u"], self.p["v"]
        s = np.add(u, v)
        self.EXTENT = max(3.0, np.abs([*u, *v, *s]).max() + 1)
        pl = self.plane(faded=True)
        uc, vc, sc = self.c("u_color"), self.c("v_color"), self.c("sum_color")
        au, av = self.arrow(u, uc), self.arrow(v, vc)
        lu = self.tex(r"\vec u", 38, uc).next_to(au.get_center(), DOWN + RIGHT, buff=0.1)
        lv = self.tex(r"\vec v", 38, vc).next_to(av.get_center(), LEFT, buff=0.15)
        T = self.rt(self.p["step_time"])
        self.play(Create(pl), run_time=self.rt(1))
        self.play(GrowArrow(au), FadeIn(lu), run_time=T)
        self.play(GrowArrow(av), FadeIn(lv), run_time=T)
        self.next_slide()
        av2 = self.arrow(v, vc, start=u)
        self.play(Transform(av, av2), lv.animate.next_to(av2.get_center(), LEFT, buff=0.15), run_time=T)
        self.next_slide()
        asum = self.arrow(s, sc, width=7)
        ls = self.tex(r"\vec u+\vec v", 38, sc).next_to(asum.get_end(), UP + RIGHT, buff=0.1)
        anims = [GrowArrow(asum), FadeIn(ls)]
        if self.p["parallelogram"]:
            poly = Polygon(
                self.P2((0, 0)), self.P2(u), self.P2(s), self.P2(v), stroke_width=0, fill_color=sc, fill_opacity=0.15
            )
            ghost = VGroup(
                DashedLine(self.P2((0, 0)), self.P2(v), color=vc, stroke_width=3),
                DashedLine(self.P2(v), self.P2(s), color=uc, stroke_width=3),
            )
            anims += [FadeIn(poly), Create(ghost)]
        self.play(*anims, run_time=T)
        eq = self.tex(
            r"\vec u+\vec v=\begin{bmatrix}%s\\%s\end{bmatrix}+\begin{bmatrix}%s\\%s\end{bmatrix}"
            r"=\begin{bmatrix}%s\\%s\end{bmatrix}" % (*map(_g, u), *map(_g, v), *map(_g, s)),
            34,
        )
        self.corner_label(eq)
        self.next_slide()
        self.play(FadeIn(eq), run_time=T)


class LinearMap(_Plane):
    ID, NAME, CATEGORY = "linear_map", "Linear map on a grid", "Linear algebra"
    DESCRIPTION = "The whole grid and the basis vectors move under a 2×2 matrix, 3Blue1Brown style."
    KEYWORDS = ("matrix", "linear transformation", "basis vectors", "shear", "rotation")
    SCHEMA = [
        MATRIX,
        P("show_matrix", "bool", True, label="Show the matrix"),
        P("vector", "numbers", [], label="Extra vector (optional)", help="Two numbers, or leave empty", optional=True),
        P("transform_time", "number", 3.0, label="Transform time (s)", min=0.5, max=20, group="Timing"),
    ]

    def build(self):
        A = _m(self.p["matrix"])
        corners = A @ np.array([[1, 1, -1, -1], [1, -1, 1, -1]])
        self.EXTENT = max(3.0, min(8.0, np.abs(corners).max() * 1.6))
        pl = self.plane()
        bg = self.plane(faded=True)
        i_hat = self.arrow((1, 0), self.theme.accent(2), width=7)
        j_hat = self.arrow((0, 1), self.theme.accent(3), width=7)
        mobs = VGroup(pl, i_hat, j_hat)
        extra = None
        if len(self.p["vector"]) == 2:
            extra = self.arrow(self.p["vector"], self.theme.accent(1), width=6)
            mobs.add(extra)
        self.add(bg)
        self.play(Create(pl), run_time=self.rt(1.2))
        self.play(GrowArrow(i_hat), GrowArrow(j_hat), *([GrowArrow(extra)] if extra else []), run_time=self.rt(1))
        if self.p["show_matrix"]:
            mt = self.corner_label(self.matrix_tex(self.p["matrix"]))
            mt.set_background_stroke(color=self.theme.background, width=8)
            self.play(FadeIn(mt), run_time=self.rt(0.8))
        self.next_slide()
        self.play(
            ApplyMatrix(A, mobs, about_point=self.o), run_time=self.rt(self.p["transform_time"]), rate_func=smooth
        )


class Eigenvectors(_Plane):
    ID, NAME, CATEGORY = "eigenvectors", "Eigenvectors", "Linear algebra"
    DESCRIPTION = "Vectors on the eigen-directions stay on their line under the matrix; others are knocked off it."
    KEYWORDS = ("eigenvalue", "eigenvector", "invariant direction", "span")
    SCHEMA = [
        P("matrix", "numbers", [3, 1, 0, 2], label="Matrix [a b; c d]", length=4),
        P("others", "int", 6, label="Other vectors", min=0, max=16),
        P("transform_time", "number", 3.0, label="Transform time (s)", min=0.5, max=20, group="Timing"),
    ]

    def build(self):
        A = _m(self.p["matrix"])
        w, V = np.linalg.eig(A)
        real = np.all(np.abs(np.imag(w)) < 1e-9)
        self.EXTENT = max(3.0, min(8.0, np.abs(A).sum(axis=1).max() * 1.4))
        pl = self.plane()
        bg = self.plane(faded=True)
        self.add(bg)
        self.play(Create(pl), run_time=self.rt(1))
        movers = VGroup(pl)
        lines = VGroup()
        if real:
            for k in range(2):
                d = np.real(V[:, k]) / np.linalg.norm(np.real(V[:, k]))
                col = self.theme.accent(1 + k)
                lines.add(Line(self.P2(-d * 20), self.P2(d * 20), color=col, stroke_width=3, stroke_opacity=0.7))
                movers.add(self.arrow(d * 1.0, col, width=7))
        rng = np.random.default_rng(7)
        for _ in range(self.p["others"]):
            ang = rng.uniform(0, 2 * np.pi)
            movers.add(self.arrow((np.cos(ang) * 1.4, np.sin(ang) * 1.4), self.theme.muted, width=4))
        info = self.tex(
            r"\lambda_1=%.3g,\ \lambda_2=%.3g" % tuple(np.real(w))
            if real
            else r"\lambda=%.3g\pm%.3gi\ \text{(no real eigenvectors)}" % (np.real(w[0]), abs(np.imag(w[0]))),
            34,
        )
        self.corner_label(info, "UR")
        mt = self.corner_label(self.matrix_tex(self.p["matrix"]))
        self.play(Create(lines), *[GrowArrow(a) for a in movers[1:]], FadeIn(mt), FadeIn(info), run_time=self.rt(1.5))
        self.next_slide()
        self.play(
            ApplyMatrix(A, movers, about_point=self.o), run_time=self.rt(self.p["transform_time"]), rate_func=smooth
        )


class Determinant(_Plane):
    ID, NAME, CATEGORY = "determinant", "Determinant as area", "Linear algebra"
    DESCRIPTION = "The unit square becomes a parallelogram whose signed area is the determinant."
    KEYWORDS = ("determinant", "area", "orientation")
    SCHEMA = [
        P("matrix", "numbers", [2, 1, 0.5, 1.5], label="Matrix [a b; c d]", length=4),
        P("square_color", "color", "accent2", group="Style"),
        P("transform_time", "number", 3.0, label="Transform time (s)", min=0.5, max=20, group="Timing"),
    ]

    def build(self):
        A = _m(self.p["matrix"])
        det = float(np.linalg.det(A))
        corners = A @ np.array([[0, 1, 1, 0], [0, 0, 1, 1]])
        self.EXTENT = max(2.5, min(8.0, np.abs(corners).max() * 1.5))
        pl = self.plane()
        bg = self.plane(faded=True)
        sq = Polygon(
            self.P2((0, 0)),
            self.P2((1, 0)),
            self.P2((1, 1)),
            self.P2((0, 1)),
            color=self.c("square_color"),
            fill_opacity=0.45,
            stroke_width=3,
        )
        i_hat = self.arrow((1, 0), self.theme.accent(2), width=7)
        j_hat = self.arrow((0, 1), self.theme.accent(3), width=7)
        before = self.corner_label(self.tex(r"\text{area}=1", 38))
        after = self.corner_label(
            self.tex(r"\det A=%s" % f"{det:.3g}" + (r"\ \ (\text{flipped})" if det < 0 else ""), 38)
        )
        mt = self.corner_label(self.matrix_tex(self.p["matrix"]), "UR")
        self.add(bg)
        self.play(Create(pl), run_time=self.rt(1))
        self.play(FadeIn(sq), GrowArrow(i_hat), GrowArrow(j_hat), FadeIn(before), FadeIn(mt), run_time=self.rt(1.2))
        self.next_slide()
        self.play(
            ApplyMatrix(A, VGroup(pl, sq, i_hat, j_hat), about_point=self.o),
            run_time=self.rt(self.p["transform_time"]),
            rate_func=smooth,
        )
        self.play(ReplacementTransform(before, after), run_time=self.rt(0.8))


class ChangeOfBasis(_Plane):
    ID, NAME, CATEGORY = "change_of_basis", "Change of basis", "Linear algebra"
    DESCRIPTION = "The same vector read in two coordinate systems: the standard grid and the grid of b₁, b₂."
    KEYWORDS = ("basis", "coordinates", "change of coordinates")
    SCHEMA = [
        P("b1", "numbers", [2, 1], label="b₁", length=2),
        P("b2", "numbers", [-1, 1], label="b₂", length=2),
        P("coords", "numbers", [1, 2], label="Coordinates in the new basis", length=2),
        P("step_time", "number", 1.4, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        b1, b2, c = np.array(self.p["b1"]), np.array(self.p["b2"]), np.array(self.p["coords"])
        B = np.column_stack([b1, b2])
        if abs(np.linalg.det(B)) < 1e-9:
            from .core import ParamError

            raise ParamError("b2", "b₁ and b₂ must not be parallel")
        v = B @ c
        self.EXTENT = max(3.0, min(8.0, np.abs([*v, *b1, *b2, *(c[0] * b1)]).max() + 1))
        pl = self.plane(faded=True)
        T = self.rt(self.p["step_time"])
        grid = VGroup()
        for k in range(-8, 9):
            grid.add(
                Line(
                    self.P2(k * b1 - 12 * b2),
                    self.P2(k * b1 + 12 * b2),
                    color=self.theme.accent(0),
                    stroke_width=1.5,
                    stroke_opacity=0.5,
                )
            )
            grid.add(
                Line(
                    self.P2(k * b2 - 12 * b1),
                    self.P2(k * b2 + 12 * b1),
                    color=self.theme.accent(0),
                    stroke_width=1.5,
                    stroke_opacity=0.5,
                )
            )
        x0, x1, y0, y1 = self.content_box()
        from manim import Rectangle

        clip = Rectangle(width=x1 - x0, height=y1 - y0).move_to([(x0 + x1) / 2, (y0 + y1) / 2, 0])
        grid = VGroup(*[ln for ln in grid if _inside(ln, clip)])
        ab1, ab2 = self.arrow(b1, self.theme.accent(2), width=7), self.arrow(b2, self.theme.accent(3), width=7)
        s1 = self.arrow(c[0] * b1, self.theme.accent(2), width=5)
        s2 = self.arrow(c[1] * b2, self.theme.accent(3), start=c[0] * b1, width=5)
        av = self.arrow(v, self.theme.accent(1), width=7)
        std = self.corner_label(
            self.tex(r"\vec v=\begin{bmatrix}%s\\%s\end{bmatrix}_{\text{std}}" % (_g(v[0]), _g(v[1])), 36), "UR"
        )
        new = self.corner_label(
            self.tex(r"\vec v=%s\,\vec b_1%s\,\vec b_2" % (_g(c[0]), ("+" if c[1] >= 0 else "") + _g(c[1])), 36)
        )
        self.play(Create(pl), run_time=self.rt(1))
        self.play(GrowArrow(av), FadeIn(std), run_time=T)
        self.next_slide()
        self.play(Create(grid), GrowArrow(ab1), GrowArrow(ab2), run_time=self.rt(1.5))
        self.next_slide()
        self.play(GrowArrow(s1), run_time=T)
        self.play(GrowArrow(s2), FadeIn(new), run_time=T)


def _inside(line, rect):
    a, b = line.get_start(), line.get_end()
    x0, x1 = rect.get_left()[0], rect.get_right()[0]
    y0, y1 = rect.get_bottom()[1], rect.get_top()[1]
    # Liang-Barsky clip of the segment to the rectangle; keep only the visible part
    d = b - a
    t0, t1 = 0.0, 1.0
    for p, q in ((-d[0], a[0] - x0), (d[0], x1 - a[0]), (-d[1], a[1] - y0), (d[1], y1 - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
    if t0 >= t1:
        return False
    line.put_start_and_end_on(a + t0 * d, a + t1 * d)
    return True
