"""Equations and diagrams: writing, step-by-step derivations, unit circle, number line, process flow."""

from __future__ import annotations

import numpy as np
from manim import (
    DOWN,
    LEFT,
    PI,
    RIGHT,
    UP,
    Arc,
    Arrow,
    Circle,
    Create,
    DashedLine,
    Dot,
    FadeIn,
    GrowArrow,
    Line,
    MathTex,
    NumberLine,
    RoundedRectangle,
    SurroundingRectangle,
    TransformMatchingShapes,
    ValueTracker,
    VGroup,
    Write,
    always_redraw,
    linear,
)

from .core import P, ParamError, Preset


def _lines(text: str) -> list[str]:
    parts = [s.strip() for s in text.replace("\r", "").replace(";;", "\n").split("\n")]
    return [s for s in parts if s]


class WriteEquation(Preset):
    ID, NAME, CATEGORY = "write_equation", "Write equation", "Equations and diagrams"
    DESCRIPTION = "An equation is written stroke by stroke, then a part of it can be boxed and annotated."
    KEYWORDS = ("latex", "formula", "handwriting", "highlight")
    SCHEMA = [
        P("latex", "latex", r"e^{i\pi} + 1 = 0", label="Equation (LaTeX)"),
        P("size", "number", 72, label="Size (pt)", min=12, max=160),
        P("highlight", "latex", "", label="Part to box (LaTeX, optional)", help="Must appear in the equation exactly"),
        P("note", "text", "", label="Note under the box (optional)"),
        P("color", "color", "#FFFFFF", label="Colour", group="Style", help="#FFFFFF follows the theme's text colour"),
        P("box_color", "color", "accent2", group="Style"),
        P("write_time", "number", 2.0, label="Writing time (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        col = self.fg if self.p["color"].upper() == "#FFFFFF" else self.c("color")
        hl = self.p["highlight"].strip()
        src = self.p["latex"]
        if hl and hl in src:
            i = src.index(hl)
            parts = [s for s in (src[:i], hl, src[i + len(hl) :]) if s.strip()]
            eq = MathTex(*parts, font_size=self.p["size"], color=col)
            target = eq[parts.index(hl)]
        else:
            if hl:
                raise ParamError("highlight", "must be copied exactly from the equation")
            eq = MathTex(src, font_size=self.p["size"], color=col)
            target = None
        self.fit(eq, max_scale=1.0)
        self.play(Write(eq), run_time=self.rt(self.p["write_time"]))
        if target is not None:
            box = SurroundingRectangle(target, color=self.c("box_color"), buff=0.12, corner_radius=0.08, stroke_width=4)
            self.next_slide()
            anims = [Create(box)]
            if self.p["note"].strip():
                note = self.text(self.p["note"], 34, self.c("box_color")).next_to(box, DOWN, buff=0.3)
                anims.append(FadeIn(note, shift=UP * 0.2))
            self.play(*anims, run_time=self.rt(1))


class Derivation(Preset):
    ID, NAME, CATEGORY = "derivation", "Step-by-step derivation", "Equations and diagrams"
    DESCRIPTION = "Each line of a derivation morphs into the next, matching shared symbols, one click per step."
    KEYWORDS = ("algebra", "proof", "steps", "transform", "simplify")
    SCHEMA = [
        P(
            "steps",
            "text",
            "(a+b)^2\n(a+b)(a+b)\na^2 + ab + ba + b^2\na^2 + 2ab + b^2",
            label="Steps (LaTeX, one per line)",
            help="One equation per line",
        ),
        P("layout", "choice", "replace", options=[["replace", "Replace in place"], ["stack", "Stack downwards"]]),
        P("prefix", "latex", "", label="Left-hand side (optional)", help="e.g. (a+b)^2 = written once on the left"),
        P("size", "number", 56, label="Size (pt)", min=12, max=140),
        P("step_time", "number", 1.4, label="Time per step (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        steps = _lines(self.p["steps"])
        if not steps:
            raise ParamError("steps", "needs at least one line")
        if len(steps) > 12:
            raise ParamError("steps", "has more than 12 lines")
        size = self.p["size"]
        pre = self.p["prefix"].strip()
        mk = lambda s: MathTex(
            (pre + " = " if pre and not s.lstrip().startswith("=") else pre) + s if pre else s,
            font_size=size,
            color=self.fg,
        )
        T = self.rt(self.p["step_time"])
        if self.p["layout"] == "stack":
            eqs = VGroup(*[mk(s) for s in steps]).arrange(DOWN, buff=0.35, aligned_edge=LEFT)
            self.fit(eqs, max_scale=1.0, align="top")
            self.play(Write(eqs[0]), run_time=T)
            for a, b in zip(eqs[:-1], eqs[1:]):
                self.next_slide()
                self.play(TransformMatchingShapes(a.copy(), b), a.animate.set_opacity(0.55), run_time=T)
            return
        cur = mk(steps[0])
        self.fit(cur, max_scale=1.0)
        self.play(Write(cur), run_time=T)
        for s in steps[1:]:
            nxt = mk(s)
            self.fit(nxt, max_scale=1.0)
            self.next_slide()
            self.play(TransformMatchingShapes(cur, nxt), run_time=T)
            cur = nxt


class UnitCircle(Preset):
    ID, NAME, CATEGORY = "unit_circle", "Unit circle", "Equations and diagrams"
    DESCRIPTION = "A point travels the unit circle; its cosine and sine are projected and traced as waves."
    KEYWORDS = ("trigonometry", "sine", "cosine", "radians", "angle")
    SCHEMA = [
        P("turns", "number", 1.0, label="Turns", min=0.1, max=5),
        P("waves", "bool", True, label="Trace sin and cos graphs"),
        P("cos_color", "color", "accent1", group="Style"),
        P("sin_color", "color", "accent3", group="Style"),
        P("turn_time", "number", 6.0, label="Time per turn (s)", min=1, max=30, group="Timing"),
    ]

    def build(self):
        from manim import Axes

        x0, x1, y0, y1 = self.content_box()
        R = min(1.9, (y1 - y0) / 2 - 0.4)
        c = (
            np.array([x0 + R + 0.6, (y0 + y1) / 2, 0])
            if self.p["waves"]
            else np.array([(x0 + x1) / 2, (y0 + y1) / 2, 0])
        )
        circ = Circle(radius=R, color=self.theme.muted, stroke_width=3).move_to(c)
        axes_c = VGroup(
            Line(c + LEFT * (R + 0.3), c + RIGHT * (R + 0.3), color=self.theme.muted, stroke_width=2),
            Line(c + DOWN * (R + 0.3), c + UP * (R + 0.3), color=self.theme.muted, stroke_width=2),
        )
        th = ValueTracker(0.0)
        cc, sc = self.c("cos_color"), self.c("sin_color")
        P_ = lambda: c + R * np.array([np.cos(th.get_value()), np.sin(th.get_value()), 0])
        radius = always_redraw(lambda: Line(c, P_(), color=self.fg, stroke_width=4))
        cosl = always_redraw(lambda: Line(c, c + RIGHT * R * np.cos(th.get_value()), color=cc, stroke_width=6))
        sinl = always_redraw(lambda: Line(c + RIGHT * R * np.cos(th.get_value()), P_(), color=sc, stroke_width=6))
        dot = always_redraw(lambda: Dot(P_(), color=self.fg, radius=0.08))
        arc = always_redraw(
            lambda: Arc(
                radius=0.45,
                angle=max(1e-3, th.get_value() % (2 * PI)),
                arc_center=c,
                color=self.theme.accent(1),
                stroke_width=3,
            )
        )
        self.play(Create(axes_c), Create(circ), run_time=self.rt(1))
        mobs = [radius, cosl, sinl, dot, arc]
        turns = self.p["turns"]
        if self.p["waves"]:
            L = 2 * PI * turns
            wx0 = c[0] + R + 0.9
            ax = Axes(
                x_range=[0, L, PI / 2],
                y_range=[-1.2, 1.2, 1],
                x_length=x1 - wx0 - 0.2,
                y_length=2 * R * 1.2,
                tips=False,
                axis_config={"color": self.theme.muted, "include_numbers": False},
            )
            ax.move_to([wx0 + (x1 - wx0 - 0.2) / 2, c[1], 0])
            sin_tr = always_redraw(
                lambda: ax.plot(np.sin, x_range=[0, max(0.01, th.get_value())], color=sc, stroke_width=4)
            )
            cos_tr = always_redraw(
                lambda: ax.plot(np.cos, x_range=[0, max(0.01, th.get_value())], color=cc, stroke_width=4)
            )
            link = always_redraw(
                lambda: DashedLine(
                    P_(), ax.c2p(th.get_value(), np.sin(th.get_value())), color=sc, stroke_width=2, stroke_opacity=0.6
                )
            )
            leg = VGroup(self.tex(r"\cos\theta", 32, cc), self.tex(r"\sin\theta", 32, sc)).arrange(RIGHT, buff=0.5)
            leg.move_to([x1 - 0.3 - leg.width / 2, y1 - 0.3, 0])
            self.play(Create(ax), FadeIn(leg), run_time=self.rt(0.8))
            mobs += [sin_tr, cos_tr, link]
        self.add(*mobs)
        self.next_slide()
        self.play(th.animate.set_value(2 * PI * turns), run_time=self.rt(self.p["turn_time"] * turns), rate_func=linear)


class NumberLinePreset(Preset):
    ID, NAME, CATEGORY = "number_line", "Number line", "Equations and diagrams"
    DESCRIPTION = "A number line with labelled points and shaded intervals revealed one at a time."
    KEYWORDS = ("interval", "inequality", "real line", "points")
    SCHEMA = [
        P("x_range", "range", [-5, 5], label="Range"),
        P("step", "number", 1.0, label="Tick step", min=1e-6),
        P("points", "text", r"-2: a; 3.5: b", label="Points (value: LaTeX label; ...)", help="e.g. 1: x_0; 2.5: \\pi"),
        P("intervals", "text", "[-2, 3.5)", label="Intervals", help="e.g. [-2, 3.5) ; (4, inf)"),
        P("color", "color", "accent2", group="Style"),
        P("step_time", "number", 1.0, label="Time per item (s)", min=0.3, max=10, group="Timing"),
    ]

    def build(self):
        lo, hi = self.p["x_range"]
        x0, x1, y0, y1 = self.content_box()
        nl = NumberLine(
            x_range=[lo, hi, self.p["step"]],
            length=(x1 - x0) * 0.9,
            include_numbers=True,
            font_size=30,
            color=self.theme.muted,
            include_tip=True,
            decimal_number_config={
                "color": self.theme.muted,
                "num_decimal_places": 0 if float(self.p["step"]).is_integer() else 1,
            },
        )
        nl.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.3, 0])
        col = self.c("color")
        T = self.rt(self.p["step_time"])
        self.play(Create(nl), run_time=self.rt(1))
        for item in [s.strip() for s in self.p["intervals"].split(";") if s.strip()]:
            a, b, ca, cb = _interval(item, lo, hi)
            band = Line(nl.n2p(a), nl.n2p(b), color=col, stroke_width=10)
            ends = VGroup()
            for v, closed, inf in ((a, ca, a <= lo), (b, cb, b >= hi)):
                if not inf:
                    d = Dot(nl.n2p(v), radius=0.11, color=col)
                    if not closed:
                        d.set_fill(self.theme.background, 1).set_stroke(col, 4)
                    ends.add(d)
            self.next_slide()
            self.play(Create(band), FadeIn(ends), run_time=T)
        for item in [s.strip() for s in self.p["points"].split(";") if s.strip()]:
            if ":" in item:
                v, lab = item.split(":", 1)
            else:
                v, lab = item, item
            try:
                v = float(v)
            except ValueError:
                raise ParamError("points", f"'{item}' should look like 2.5: x_0") from None
            d = Dot(nl.n2p(v), radius=0.09, color=self.fg)
            t = self.tex(lab.strip(), 40).next_to(d, UP, buff=0.35)
            self.next_slide()
            self.play(FadeIn(d, scale=1.5), FadeIn(t, shift=DOWN * 0.2), run_time=T)


def _interval(s: str, lo: float, hi: float):
    s = s.replace(" ", "")
    if len(s) < 5 or s[0] not in "[(" or s[-1] not in "])" or "," not in s:
        raise ParamError("intervals", f"'{s}' should look like [a, b) or (a, inf)")
    a, b = s[1:-1].split(",", 1)
    conv = lambda t, d: d if t.lower() in ("inf", "+inf", "-inf", "oo", "-oo", "∞", "-∞") else float(t)
    try:
        av, bv = conv(a, lo), conv(b, hi)
    except ValueError:
        raise ParamError("intervals", f"'{s}' has a bound that is not a number") from None
    return max(av, lo), min(bv, hi), s[0] == "[", s[-1] == "]"


class ProcessFlow(Preset):
    ID, NAME, CATEGORY = "process_flow", "Process flow", "Equations and diagrams"
    DESCRIPTION = "Boxes connected by arrows appear step by step; one step can be highlighted at the end."
    KEYWORDS = ("pipeline", "flowchart", "steps", "diagram", "workflow")
    SCHEMA = [
        P("steps", "text", "Data\nModel\nLoss\nGradient\nUpdate", label="Steps (one per line)"),
        P("direction", "choice", "right", options=[["right", "Left to right"], ["down", "Top to bottom"]]),
        P("loop", "bool", False, label="Arrow from the last step back to the first"),
        P("highlight", "int", 0, label="Highlight step (0 = none)", min=0, max=12),
        P("box_color", "color", "accent1", group="Style"),
        P("highlight_color", "color", "accent2", group="Style"),
        P("step_time", "number", 0.7, label="Time per step (s)", min=0.2, max=10, group="Timing"),
    ]

    def build(self):
        names = _lines(self.p["steps"])
        if not 1 <= len(names) <= 12:
            raise ParamError("steps", "needs between 1 and 12 lines")
        bc = self.c("box_color")
        boxes = VGroup()
        for n in names:
            t = self.text(n, 30)
            r = RoundedRectangle(
                corner_radius=0.15, width=max(1.8, t.width + 0.6), height=t.height + 0.6, color=bc, stroke_width=3
            ).set_fill(bc, 0.12)
            boxes.add(VGroup(r, t.move_to(r)))
        horiz = self.p["direction"] == "right"
        boxes.arrange(RIGHT if horiz else DOWN, buff=0.7)
        self.fit(boxes, max_scale=1.0)
        arrows = VGroup(
            *[
                Arrow(
                    a.get_right() if horiz else a.get_bottom(),
                    b.get_left() if horiz else b.get_top(),
                    buff=0.08,
                    color=self.theme.muted,
                    stroke_width=4,
                    max_tip_length_to_length_ratio=0.3,
                )
                for a, b in zip(boxes[:-1], boxes[1:])
            ]
        )
        T = self.rt(self.p["step_time"])
        self.play(FadeIn(boxes[0], shift=(RIGHT if horiz else DOWN) * 0.3), run_time=T)
        for a, b in zip(arrows, boxes[1:]):
            self.play(GrowArrow(a), FadeIn(b, shift=(RIGHT if horiz else DOWN) * 0.3), run_time=T)
        if self.p["loop"] and len(boxes) > 1:
            from manim import CurvedArrow

            st = boxes[-1].get_bottom() if horiz else boxes[-1].get_right()
            en = boxes[0].get_bottom() if horiz else boxes[0].get_right()
            back = CurvedArrow(
                st + (DOWN if horiz else RIGHT) * 0.1,
                en + (DOWN if horiz else RIGHT) * 0.1,
                angle=-PI / 3 if horiz else PI / 3,
                color=self.theme.muted,
                stroke_width=4,
            )
            self.next_slide()
            self.play(Create(back), run_time=T)
        k = self.p["highlight"]
        if 1 <= k <= len(boxes):
            hc = self.c("highlight_color")
            self.next_slide()
            self.play(
                boxes[k - 1][0].animate.set_stroke(hc, 6).set_fill(hc, 0.25),
                *[b.animate.set_opacity(0.4) for i, b in enumerate(boxes) if i != k - 1],
                run_time=T,
            )
