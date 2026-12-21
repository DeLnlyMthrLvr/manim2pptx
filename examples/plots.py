"""Demo scenes for manim2pptx, focused on function plots (undergrad-course style)."""

from manim import *

config.background_color = "#0F1117"


class StaticPlot(Scene):
    """Fidelity baseline: no animation."""

    PARAMS = {"a": 1.0}

    def construct(self):
        a = self.PARAMS["a"]
        ax = Axes(
            x_range=[-3, 3, 1],
            y_range=[-1, 9, 2],
            x_length=8,
            y_length=5,
            axis_config={"include_numbers": True, "font_size": 24},
        ).shift(DOWN * 0.3)
        g = ax.plot(lambda x: a * x**2, color=BLUE, stroke_width=5)
        area = ax.get_area(g, x_range=[-1, 2], color=[BLUE_E, TEAL], opacity=0.5)
        eq = MathTex(r"f(x)=a\,x^2", r"\quad a=" + f"{a:g}").to_corner(UL)
        dot = Dot(ax.c2p(2, 4 * a), color=YELLOW)
        lbl = MathTex(r"\int_{-1}^{2} f(x)\,dx = 3a", font_size=36).next_to(area, RIGHT, buff=0.6).shift(UP * 0.5)
        self.add(ax, area, g, eq, dot, lbl)


class PlotStory(Scene):
    """A typical lecture beat: draw axes, draw f, vary a parameter, transform to g."""

    PARAMS = {"a_start": 1.0, "a_end": 0.25, "color": "#58C4DD"}

    def construct(self):
        p = self.PARAMS
        ax = Axes(
            x_range=[-3, 3, 1],
            y_range=[-1, 9, 2],
            x_length=8,
            y_length=5,
            axis_config={"include_numbers": True, "font_size": 24},
        ).shift(DOWN * 0.3)
        a = ValueTracker(p["a_start"])
        graph = always_redraw(lambda: ax.plot(lambda x: a.get_value() * x**2, color=p["color"], stroke_width=5))
        title = MathTex(r"f(x) = a\,x^2").to_corner(UL)
        a_lbl = always_redraw(
            lambda: MathTex(f"a = {a.get_value():.2f}", font_size=36).next_to(title, DOWN, aligned_edge=LEFT)
        )
        self.play(Create(ax), run_time=1.5)  # drawing -> flipbook
        self.play(Create(graph), Write(title), run_time=1.5)  # drawing -> flipbook
        self.add(a_lbl)
        self.play(a.animate.set_value(p["a_end"]), run_time=2)  # updater-driven -> flipbook
        g2 = ax.plot(lambda x: 4 * np.exp(-(x**2)), color=YELLOW, stroke_width=5)
        t2 = MathTex(r"g(x) = 4e^{-x^2}").to_corner(UL)
        graph.clear_updaters()
        a_lbl.clear_updaters()
        self.play(
            Transform(graph, g2), TransformMatchingTex(title, t2), FadeOut(a_lbl), run_time=1.5
        )  # point morph -> Morph?
        self.play(
            ax.animate.shift(LEFT * 2).scale(0.8), graph.animate.shift(LEFT * 2).scale(0.8), run_time=1
        )  # affine -> Morph


class TangentLine(Scene):
    """Moving point + tangent driven by a ValueTracker (classic derivative beat)."""

    def construct(self):
        ax = Axes(
            x_range=[-0.5, 6.5, 1],
            y_range=[-1.5, 1.5, 0.5],
            x_length=10,
            y_length=4.5,
            axis_config={"include_numbers": False},
        )
        f = lambda x: np.sin(x)
        g = ax.plot(f, color=BLUE, stroke_width=5)
        x = ValueTracker(0.5)
        dot = always_redraw(lambda: Dot(ax.c2p(x.get_value(), f(x.get_value())), color=YELLOW))
        tan = always_redraw(
            lambda: ax.get_secant_slope_group(
                x.get_value(), g, dx=1e-3, secant_line_length=3, secant_line_color=ORANGE
            ).submobjects[-1]
        )
        self.add(ax, g)
        self.play(FadeIn(dot), FadeIn(tan))
        self.play(x.animate.set_value(5.8), run_time=3, rate_func=linear)


class Riemann(Scene):
    """Riemann sums refining: rectangles transform (Morph-friendly)."""

    def construct(self):
        ax = Axes(x_range=[0, 4, 1], y_range=[0, 5, 1], x_length=7, y_length=4.5)
        g = ax.plot(lambda x: 0.3 * x**2 + 0.5, color=BLUE, stroke_width=5)
        rects = ax.get_riemann_rectangles(
            g, x_range=[0, 4], dx=1, color=(TEAL, BLUE_E), fill_opacity=0.7, stroke_width=1
        )
        self.add(ax, g)
        self.play(FadeIn(rects))
        for dx in [0.5, 0.25, 0.125]:
            new = ax.get_riemann_rectangles(
                g, x_range=[0, 4], dx=dx, color=(TEAL, BLUE_E), fill_opacity=0.7, stroke_width=1
            )
            self.play(Transform(rects, new), run_time=1)


class Surface3D(ThreeDScene):
    """In-depth plot: shaded surface + camera orbit."""

    def construct(self):
        axes = ThreeDAxes(x_range=[-3, 3], y_range=[-3, 3], z_range=[-1.5, 1.5], x_length=6, y_length=6, z_length=3)
        surf = Surface(
            lambda u, v: axes.c2p(u, v, np.sin(u) * np.cos(v)), u_range=[-3, 3], v_range=[-3, 3], resolution=(18, 18)
        )
        surf.set_fill_by_value(axes=axes, colorscale=[(BLUE_E, -1), (TEAL, 0), (YELLOW, 1)], axis=2)
        surf.set_style(fill_opacity=0.9, stroke_width=0.5, stroke_color=WHITE)
        self.set_camera_orientation(phi=65 * DEGREES, theta=-45 * DEGREES)
        self.add(axes, surf)
        self.move_camera(theta=30 * DEGREES, run_time=3)
