"""Example user preset: copy into ~/.manim2pptx/presets/ and it appears in the gallery under Functions."""

import numpy as np
from manim import Circle, Dot, Line, ValueTracker, always_redraw, linear

from m2p_presets.core import P, Preset


class Pendulum(Preset):
    ID, NAME, CATEGORY = "pendulum", "Pendulum", "Functions"
    DESCRIPTION = "A pendulum swinging with the given amplitude and period."
    KEYWORDS = ("oscillation", "physics", "harmonic")
    SCHEMA = [
        P("amplitude", "number", 30.0, label="Amplitude (degrees)", min=5, max=80),
        P("swings", "int", 2, label="Swings", min=1, max=6),
        P("color", "color", "accent1", group="Style"),
    ]

    def build(self):
        x0, x1, y0, y1 = self.content_box()
        pivot = np.array([(x0 + x1) / 2, y1 - 0.3, 0])
        L = (y1 - y0) - 1.2
        th = ValueTracker(0.0)
        a = np.radians(self.p["amplitude"])
        bob_at = lambda: (
            pivot + L * np.array([np.sin(a * np.sin(th.get_value())), -np.cos(a * np.sin(th.get_value())), 0])
        )
        rod = always_redraw(lambda: Line(pivot, bob_at(), color=self.fg, stroke_width=3))
        bob = always_redraw(lambda: Circle(radius=0.25, color=self.c("color"), fill_opacity=1).move_to(bob_at()))
        self.add(Dot(pivot, color=self.fg), rod, bob)
        self.play(th.animate.set_value(2 * np.pi * self.p["swings"]), run_time=2.0 * self.p["swings"], rate_func=linear)
