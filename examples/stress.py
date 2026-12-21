"""Stress scenes: techniques likely to break manim2pptx."""

from manim import *

config.background_color = "#0F1117"


class S01_EquationRewrite(Scene):
    """TransformMatchingTex chain: algebra steps where glyphs move, appear and vanish."""

    def construct(self):
        steps = [
            MathTex("a", "x^2", "+", "b", "x", "+", "c", "=", "0"),
            MathTex("x^2", "+", r"\frac{b}{a}", "x", "+", r"\frac{c}{a}", "=", "0"),
            MathTex(r"\left(x+\frac{b}{2a}\right)^2", "=", r"\frac{b^2-4ac}{4a^2}"),
            MathTex("x", "=", r"\frac{-b\pm\sqrt{b^2-4ac}}{2a}"),
        ]
        for s in steps:
            s.scale(1.3)
        self.add(steps[0])
        for a, b in zip(steps, steps[1:]):
            self.play(TransformMatchingTex(a, b), run_time=1.5)
        box = SurroundingRectangle(steps[-1], color=YELLOW, buff=0.25)
        self.play(Create(box))


class S02_CameraZoom(MovingCameraScene):
    """MovingCamera: zoom into a detail of a plot and pan along it."""

    def construct(self):
        ax = Axes(x_range=[0, 10, 1], y_range=[-1.5, 1.5, 0.5], x_length=12, y_length=5)
        g = ax.plot(lambda x: np.sin(3 * x) * np.exp(-0.2 * x), color=BLUE, stroke_width=4)
        dot = Dot(ax.c2p(2, np.sin(6) * np.exp(-0.4)), color=YELLOW)
        self.add(ax, g, dot)
        self.camera.frame.save_state()
        self.play(self.camera.frame.animate.scale(0.35).move_to(dot), run_time=2)
        self.play(self.camera.frame.animate.shift(RIGHT * 2), run_time=2)
        self.play(Restore(self.camera.frame), run_time=1.5)


class S03_ImageHeatmap(Scene):
    """Raster content: an ImageMobject heatmap beside vector axes."""

    def construct(self):
        xs = np.linspace(-3, 3, 120)
        X, Y = np.meshgrid(xs, xs)
        Z = np.sin(X) * np.cos(Y)
        rgb = (np.stack([0.5 + 0.5 * Z, 0.3 + 0.2 * Z, 0.6 - 0.4 * Z], -1) * 255).astype(np.uint8)
        img = ImageMobject(rgb).set_height(5).shift(LEFT * 2)
        img.set_resampling_algorithm(RESAMPLING_ALGORITHMS["nearest"])
        lbl = MathTex(r"z=\sin x\cos y").next_to(img, RIGHT, buff=1)
        self.add(img)
        self.play(FadeIn(lbl, shift=LEFT))
        self.play(img.animate.shift(LEFT * 1.5).scale(0.8))


class S04_Epicycles(Scene):
    """3b1b classic: Fourier epicycles (rotating vectors + traced path), updater driven."""

    def construct(self):
        coefs = [(1, 1.6), (-1, 0.7), (3, 0.45), (-3, 0.3), (5, 0.2), (-5, 0.15), (7, 0.1)]
        t = ValueTracker(0)

        def chain():
            g = VGroup()
            p = ORIGIN
            for k, r in coefs:
                q = p + r * np.array([np.cos(k * t.get_value()), np.sin(k * t.get_value()), 0])
                g.add(Circle(radius=r, stroke_width=1, stroke_opacity=0.4, color=BLUE_B).move_to(p))
                g.add(Line(p, q, stroke_width=2, color=WHITE))
                p = q
            g.add(Dot(p, radius=0.05, color=YELLOW))
            return g

        arms = always_redraw(chain)
        tip = lambda: arms[-1].get_center()
        trace = TracedPath(tip, stroke_color=YELLOW, stroke_width=3)
        self.add(arms, trace)
        self.play(t.animate.set_value(TAU), run_time=6, rate_func=linear)


class S05_ComplexWarp(Scene):
    """Non-linear map of a whole plane: z -> z^2 (many lines, heavy)."""

    def construct(self):
        plane = ComplexPlane(x_range=[-3, 3], y_range=[-2, 2]).add_coordinates()
        plane.prepare_for_nonlinear_transform()
        self.add(plane)
        self.play(plane.animate.apply_complex_function(lambda z: z**2 / 2), run_time=3)


class S06_LaggedMany(Scene):
    """300 dots with LaggedStart (many objects, staggered timing)."""

    def construct(self):
        rng = np.random.default_rng(1)
        dots = VGroup(
            *[
                Dot(np.array([x, y, 0]), radius=0.04, color=interpolate_color(BLUE, YELLOW, rng.random()))
                for x, y in zip(rng.uniform(-6.5, 6.5, 300), rng.uniform(-3.5, 3.5, 300))
            ]
        )
        self.play(LaggedStart(*[GrowFromCenter(d) for d in dots], lag_ratio=0.01), run_time=2)
        self.play(dots.animate.arrange_in_grid(15, 20, buff=0.25), run_time=2)


class S07_ExoticRates(Scene):
    """Indicate, Circumscribe, Wiggle, Flash, there_and_back, ApplyWave."""

    def construct(self):
        eq = MathTex(r"e^{i\pi}+1=0").scale(2)
        sq = Square(1.5, color=TEAL, fill_opacity=0.5).shift(LEFT * 4)
        ci = Circle(0.8, color=RED, fill_opacity=0.5).shift(RIGHT * 4)
        self.add(eq, sq, ci)
        self.play(Indicate(eq))
        self.play(Circumscribe(eq, color=YELLOW))
        self.play(Wiggle(sq))
        self.play(Flash(ci, color=YELLOW, flash_radius=1.2))
        self.play(ci.animate(rate_func=there_and_back).shift(UP * 2))
        self.play(ApplyWave(eq))


class S08_ShapesWithHoles(Scene):
    """Boolean ops (holes), dashed lines, gradients along strokes, sheen."""

    def construct(self):
        ring = Difference(Circle(1.5), Circle(0.8), color=BLUE, fill_opacity=0.8).shift(LEFT * 4)
        cheese = Difference(
            Square(2.5),
            Union(Circle(0.4).shift(UL * 0.6), Circle(0.3).shift(DR * 0.6), Circle(0.25).shift(UR * 0.7)),
            color=YELLOW,
            fill_opacity=0.9,
        )
        dashed = DashedVMobject(Circle(1.4), num_dashes=30).shift(RIGHT * 4)
        wave = FunctionGraph(lambda x: 0.5 * np.sin(2 * x), x_range=[-6, 6]).shift(DOWN * 2.8)
        wave.set_color([RED, YELLOW, GREEN, BLUE])
        self.add(ring, cheese, dashed, wave)
        self.play(Rotate(cheese, PI / 3), ring.animate.scale(0.6), Rotate(dashed, PI), run_time=2)
        self.play(Transform(ring, Square(1.6, color=GREEN, fill_opacity=0.8).move_to(ring)), run_time=1.5)


class S09_ThreeDFixedText(ThreeDScene):
    """3D parametric surface, 3D arrows, fixed-in-frame label, ambient rotation."""

    def construct(self):
        axes = ThreeDAxes(x_range=[-3, 3], y_range=[-3, 3], z_range=[-2, 2], x_length=6, y_length=6, z_length=4)
        torus = Surface(
            lambda u, v: np.array(
                [(2 + 0.6 * np.cos(v)) * np.cos(u), (2 + 0.6 * np.cos(v)) * np.sin(u), 0.6 * np.sin(v)]
            ),
            u_range=[0, TAU],
            v_range=[0, TAU],
            resolution=(24, 12),
        )
        torus.set_fill_by_checkerboard(TEAL, BLUE_E, opacity=0.9)
        arrow = Arrow3D(ORIGIN, [0, 0, 2], color=YELLOW)
        title = MathTex(r"T^2 = S^1\times S^1").to_corner(UL)
        self.set_camera_orientation(phi=70 * DEGREES, theta=30 * DEGREES)
        self.add_fixed_in_frame_mobjects(title)
        self.add(axes, torus, arrow)
        self.begin_ambient_camera_rotation(rate=0.4)
        self.wait(3)
        self.stop_ambient_camera_rotation()


class S10_LongSort(Scene):
    """Long scene: bubble sort of 8 bars, 20+ plays with arc swaps."""

    def construct(self):
        vals = [5, 2, 8, 1, 7, 3, 6, 4]
        bars = (
            VGroup(*[Rectangle(width=0.8, height=v * 0.5, fill_opacity=0.8, color=BLUE) for v in vals])
            .arrange(RIGHT, buff=0.2, aligned_edge=DOWN)
            .shift(DOWN)
        )
        self.add(bars)
        order = list(range(len(vals)))
        n = 0
        for i in range(len(vals)):
            for j in range(len(vals) - 1 - i):
                a, b = order[j], order[j + 1]
                if vals[a] > vals[b]:
                    self.play(Swap(bars[a], bars[b]), run_time=0.5)
                    order[j], order[j + 1] = b, a
                    n += 1
        self.play(*[bars[k].animate.set_color(GREEN) for k in range(len(vals))])


class S11_TextAndCode(Scene):
    """Pango text (non-LaTeX), a code block, AddTextLetterByLetter."""

    def construct(self):
        t = Text("Gradient descent", font_size=56, gradient=(BLUE, GREEN)).to_edge(UP)
        code = Code(
            code_string="def step(x, lr):\n    return x - lr * grad(x)\n\nfor _ in range(100):\n    x = step(x, 0.1)",
            language="python",
            background="window",
        ).scale(0.8)
        self.play(AddTextLetterByLetter(t), run_time=1.5)
        self.play(FadeIn(code, shift=UP))


class S12_DegenerateEdges(Scene):
    """Edge cases: zero-length line, objects off-screen, tiny and huge scales, opacity 0."""

    def construct(self):
        z = Line(ORIGIN, ORIGIN + 1e-9 * RIGHT)
        off = Circle(1).shift(RIGHT * 20)
        tiny = Dot(radius=0.002).shift(UP)
        ghost = Square(2, fill_opacity=0, stroke_opacity=0)
        big = Circle(0.5, color=RED)
        self.add(z, off, tiny, ghost, big)
        self.play(big.animate.scale(30), off.animate.move_to(ORIGIN), run_time=2)
        self.play(FadeOut(big), ghost.animate.set_stroke(opacity=1), run_time=1)
