"""Calibration scenes: answer the open questions about Morph in real PowerPoint."""

from manim import *

config.background_color = "#0F1117"


def _ruler():
    ticks = VGroup(*[Line(UP * 0.15, DOWN * 0.15, color=GREY_B).move_to([x, -1, 0]) for x in np.linspace(-5, 5, 11)])
    return VGroup(Line([-5, -1, 0], [5, -1, 0], color=GREY_B), ticks)


class EasingProbe(Scene):
    """Dot crosses 10 equal intervals in 2 s with Manim's default 'smooth' rate function."""

    def construct(self):
        self.add(_ruler())
        d = Dot([-5, 0, 0], radius=0.15, color=YELLOW)
        self.add(d)
        self.play(d.animate.move_to([5, 0, 0]), run_time=2)


class LinearProbe(Scene):
    """Same motion with rate_func=linear: auto mode must NOT use plain Morph here."""

    def construct(self):
        self.add(_ruler())
        d = Dot([-5, 0, 0], radius=0.15, color=ORANGE)
        self.add(d)
        self.play(d.animate.move_to([5, 0, 0]), run_time=2, rate_func=linear)


class ChainProbe(Scene):
    """Quarter turn of a square (non-linear) so auto mode densifies; watch for stutter."""

    def construct(self):
        s = Square(2.5, color=TEAL, fill_opacity=0.6)
        self.add(s)
        self.play(Rotate(s, PI / 2), run_time=2)
