from manim import *

config.background_color = "#0F1117"


class SurfaceStatic(ThreeDScene):
    def construct(self):
        axes = ThreeDAxes(x_range=[-3, 3], y_range=[-3, 3], z_range=[-1.5, 1.5], x_length=6, y_length=6, z_length=3)
        surf = Surface(
            lambda u, v: axes.c2p(u, v, np.sin(u) * np.cos(v)), u_range=[-3, 3], v_range=[-3, 3], resolution=(18, 18)
        )
        surf.set_fill_by_value(axes=axes, colorscale=[(BLUE_E, -1), (TEAL, 0), (YELLOW, 1)], axis=2)
        surf.set_style(fill_opacity=0.9, stroke_width=0.5, stroke_color=WHITE)
        self.set_camera_orientation(phi=65 * DEGREES, theta=-45 * DEGREES)
        self.add(axes, surf)
