"""Preset framework.

A preset is a Manim scene with a declared, typed schema. The schema is what the add-in turns into a
form, what the helper validates against, and what gets stored on the slides so the animation can be
edited later. Presets never read raw user input: ``self.p`` holds values already coerced and
range-checked, and math expressions go through a whitelist evaluator.

    class FunctionPlot(Preset):
        ID, NAME, CATEGORY = "function_plot", "Function plot", "Functions"
        SCHEMA = [P("f", "expr", "x**3/6 - x", label="f(x)"), P("x_min", "number", -4, max=0)]
        def build(self): ...
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
from manim import DOWN, RIGHT, Axes, MathTex, Scene, Tex, VGroup, config

CATEGORIES = [
    "Functions",
    "Calculus",
    "Linear algebra",
    "Probability and statistics",
    "Signals",
    "3D",
    "Machine learning",
    "Equations and diagrams",
]
KINDS = {"expr", "number", "int", "color", "choice", "bool", "text", "latex", "range", "numbers"}
REGISTRY: dict[str, type] = {}


class ParamError(ValueError):
    """A value that does not fit its schema; the message is shown to the user next to the field."""

    def __init__(self, name: str, msg: str):
        super().__init__(f"{name}: {msg}")
        self.param, self.msg = name, msg


# --------------------------------------------------------------------------- safe math expressions
_FUNCS = {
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
        "arctan2",
        "maximum",
        "minimum",
    )
}
_FUNCS.update(
    {
        "ln": np.log,
        "asin": np.arcsin,
        "acos": np.arccos,
        "atan": np.arctan,
        "pi": np.pi,
        "e": np.e,
        "heaviside": lambda x: np.heaviside(x, 0.5),
        "step": lambda x: np.heaviside(x, 0.5),
        "sigmoid": lambda x: 1 / (1 + np.exp(-x)),
        "relu": lambda x: np.maximum(x, 0),
    }
)
_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.FloorDiv,
    ast.USub,
    ast.UAdd,
    ast.Compare,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.IfExp,
    ast.BoolOp,
    ast.And,
    ast.Or,
)


def normalise_expr(src: str) -> str:
    """Accept common maths spellings: ^ for powers, 2x and 2(x+1) for products."""
    s = src.strip().replace("^", "**").replace("\u2212", "-").replace("\u00b7", "*").replace("\u00d7", "*")
    # 2x, 3(x+1), 2pi -- but keep scientific notation such as 1e-3 and 2E5 intact
    s = re.sub(r"(?<![A-Za-z_\d.])(\d+\.?\d*)\s*(?![eE][+-]?\d)(?=[A-Za-z_(])", r"\1*", s)
    s = re.sub(r"\)\s*(?=[A-Za-z_\d(])", ")*", s)  # (x+1)(x-1), (x)2
    # x y, 0.5 x y: a space between two operands is a product (but 'sin x' stays a call error)
    s = re.sub(
        r"([A-Za-z_]\w*|\d+\.?\d*)\s+(?=[A-Za-z_\d(])",
        lambda m: m.group(1) + (" " if m.group(1) in _FUNCS and callable(_FUNCS[m.group(1)]) else "*"),
        s,
    )
    return s


def compile_expr(src: str, variables: tuple[str, ...]):
    """Whitelisted expression -> vectorised numpy function of ``variables``."""
    s = normalise_expr(str(src))
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"cannot read '{src}' ({e.msg})") from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"'{src}': {type(node).__name__} is not allowed in an expression")
        if isinstance(node, ast.Name) and node.id not in _FUNCS and node.id not in variables:
            allowed = ", ".join(variables)
            raise ValueError(f"unknown name '{node.id}' (variables: {allowed})")
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _FUNCS):
            raise ValueError(f"'{src}': only maths functions can be called")
        if isinstance(node, ast.Constant) and (
            isinstance(node.value, bool) or not isinstance(node.value, (int, float))
        ):
            raise ValueError(f"'{src}': only numbers are allowed as constants")
    for node in ast.walk(tree):  # floats, not Python's exact integers: 9^9^9 overflows at once, not after hours
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            node.value = float(node.value)
    if len(s) > 500:
        raise ValueError(f"'{src[:40]}…': too long for an expression")
    code = compile(tree, "<expr>", "eval")

    def fn(*vals):
        with np.errstate(all="ignore"):
            return eval(code, {"__builtins__": {}}, dict(_FUNCS, **dict(zip(variables, vals))))

    # probe once so obvious mistakes surface as a form error, not a failed compile
    try:
        fn(*([0.37] * len(variables)))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"'{src}' cannot be evaluated: {e}") from None
    return fn


# --------------------------------------------------------------------------- parameters
@dataclass
class P:
    """One preset parameter: kind, default, constraints and how the form shows it."""

    name: str
    kind: str
    default: Any
    label: str = ""
    help: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: list | None = None  # choice: ["a", "b"] or [["value", "Label"], ...]
    vars: tuple = ("x",)  # expr: allowed variables
    group: str = "Basic"  # Basic | Advanced | Style | Timing
    length: int | None = None  # numbers: exact count
    optional: bool = False  # numbers/expr: may be left empty

    def __post_init__(self):
        assert self.kind in KINDS, self.kind
        if not self.label:
            self.label = self.name.replace("_", " ").capitalize()

    def to_json(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if v is not None}
        d["vars"] = list(self.vars)
        if self.kind != "expr":
            d.pop("vars")
        return d

    def coerce(self, v):
        n = self.name
        empty = v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, tuple)) and not v)
        if empty and self.optional:
            return [] if self.kind == "numbers" else ""
        if v is None or (isinstance(v, str) and not v.strip() and self.kind not in ("text", "latex")):
            return self.default
        try:
            if self.kind == "number":
                v = float(v)
                if not math.isfinite(v):
                    raise ParamError(n, "must be a finite number")
            elif self.kind == "int":
                if isinstance(v, str):
                    v = float(v)
                if float(v) != int(float(v)):
                    raise ParamError(n, "must be a whole number")
                v = int(v)
            elif self.kind == "bool":
                v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            elif self.kind == "color":
                v = str(v).strip()
                if not re.fullmatch(r"#?[0-9A-Fa-f]{6}", v) and not v.startswith("accent"):
                    raise ParamError(n, "must be a colour like #58C4DD or accent1..accent6")
                if not v.startswith("accent") and not v.startswith("#"):
                    v = "#" + v
            elif self.kind == "choice":
                vals = [o[0] if isinstance(o, (list, tuple)) else o for o in (self.options or [])]
                if v not in vals:
                    raise ParamError(n, f"must be one of {', '.join(map(str, vals))}")
            elif self.kind == "expr":
                v = str(v)
                try:
                    compile_expr(v, tuple(self.vars))
                except ValueError as e:
                    raise ParamError(n, str(e)) from None
            elif self.kind in ("text", "latex"):
                v = str(v)
                if len(v) > 2000:
                    raise ParamError(n, "is too long")
                if self.kind == "latex" and re.search(r"\\(input|include|write|openout|immediate|read|csname)\b", v):
                    raise ParamError(n, "uses a LaTeX command that is not allowed")
            elif self.kind == "range":
                v = [float(x) for x in (v if isinstance(v, (list, tuple)) else str(v).replace(";", ",").split(","))]
                if len(v) != 2 or not v[0] < v[1]:
                    raise ParamError(n, "must be two numbers, smallest first")
            elif self.kind == "numbers":
                v = [
                    float(x)
                    for x in (
                        v
                        if isinstance(v, (list, tuple))
                        else re.split(r"[,;\s]+", str(v).strip())
                        if str(v).strip()
                        else []
                    )
                ]
                if self.length and len(v) != self.length:
                    raise ParamError(n, f"needs exactly {self.length} numbers")
                if not v:
                    raise ParamError(n, "needs at least one number")
        except ParamError:
            raise
        except (TypeError, ValueError):
            raise ParamError(n, f"cannot read '{v}' as {self.kind}") from None
        if self.kind in ("number", "int"):
            if self.min is not None and v < self.min:
                raise ParamError(n, f"must be at least {self.min:g}")
            if self.max is not None and v > self.max:
                raise ParamError(n, f"must be at most {self.max:g}")
        return v


def validate(schema: list[P], values: dict) -> dict:
    """Defaults merged with coerced user values. Raises ParamError for the first bad field.
    Keys that start with '_' (theme, options) pass through untouched; unknown keys are dropped."""
    out = {}
    for p in schema:
        out[p.name] = p.coerce(values.get(p.name))
    for k, v in values.items():
        if k.startswith("_"):
            out[k] = v
    return out


def validate_all(schema: list[P], values: dict) -> tuple[dict, dict]:
    """Like validate, but collects every field error: (values, {name: message})."""
    out, errors = {}, {}
    for p in schema:
        try:
            out[p.name] = p.coerce(values.get(p.name))
        except ParamError as e:
            errors[p.name] = e.msg
            out[p.name] = p.default
    for k, v in values.items():
        if k.startswith("_"):
            out[k] = v
    return out, errors


# --------------------------------------------------------------------------- theme
def _is_hex(v) -> bool:
    return isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v) is not None


# Built-in palettes: background, text, muted (secondary text), grid, and six accents in order of use.
PALETTES: dict[str, dict] = {
    "dark": {
        "label": "Dark (3Blue1Brown)",
        "background": "#0F1117",
        "text": "#ECEFF4",
        "muted": "#8A8F98",
        "grid": "#2A2F3A",
        "accents": ["#58C4DD", "#F4D35E", "#FC6255", "#83C167", "#F2A65A", "#9A72AC"],
    },
    "light": {
        "label": "Light",
        "background": "#FFFFFF",
        "text": "#1F2328",
        "muted": "#6B7280",
        "grid": "#E5E7EB",
        "accents": ["#1F77B4", "#D62728", "#2CA02C", "#FF7F0E", "#9467BD", "#8C564B"],
    },
    "chalk": {
        "label": "Chalkboard",
        "background": "#1E3A2F",
        "text": "#F1F5EE",
        "muted": "#A9BCB0",
        "grid": "#2F5244",
        "accents": ["#FFE08A", "#8FD3FF", "#FF9B8F", "#B8F2A0", "#F5B971", "#D7B8FF"],
    },
    "paper": {
        "label": "Paper",
        "background": "#FBF7EF",
        "text": "#2B2622",
        "muted": "#7A7066",
        "grid": "#E7DFD2",
        "accents": ["#2F5D8A", "#B5452B", "#4F7A3A", "#C78A1C", "#6B4C8A", "#2C7C7A"],
    },
    "nord": {
        "label": "Nord",
        "background": "#2E3440",
        "text": "#ECEFF4",
        "muted": "#9AA3B2",
        "grid": "#3B4252",
        "accents": ["#88C0D0", "#EBCB8B", "#BF616A", "#A3BE8C", "#D08770", "#B48EAD"],
    },
    "solarized": {
        "label": "Solarized light",
        "background": "#FDF6E3",
        "text": "#073642",
        "muted": "#657B83",
        "grid": "#EEE8D5",
        "accents": ["#268BD2", "#DC322F", "#859900", "#B58900", "#6C71C4", "#2AA198"],
    },
    "colorblind": {
        "label": "Colour-blind safe (light)",
        "background": "#FFFFFF",
        "text": "#1A1A1A",
        "muted": "#666666",
        "grid": "#E6E6E6",
        "accents": ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"],
    },
    "contrast": {
        "label": "High contrast",
        "background": "#000000",
        "text": "#FFFFFF",
        "muted": "#C8C8C8",
        "grid": "#3A3A3A",
        "accents": ["#00D7FF", "#FFE600", "#FF5A5A", "#5CFF7A", "#FFA53D", "#D59BFF"],
    },
}


@dataclass
class Theme:
    """Colours and font a preset draws with. ``from_pptx`` in the helper fills it from a deck."""

    name: str = "dark"
    background: str = "#0F1117"
    text: str = "#ECEFF4"
    muted: str = "#8A8F98"
    grid: str = "#2A2F3A"
    accents: list = field(default_factory=lambda: ["#58C4DD", "#F4D35E", "#FC6255", "#83C167", "#F2A65A", "#9A72AC"])
    font: str = "Calibri"  # native slide titles; Manim's own text uses LaTeX
    title_font: str = "Calibri"

    @classmethod
    def preset(cls, name: str) -> Theme:
        """A built-in palette by id (see PALETTES); unknown ids give the default, Dark (3Blue1Brown)."""
        p = PALETTES.get(name) or PALETTES["dark"]
        return cls(
            name=name if name in PALETTES else "dark",
            **{k: (list(v) if k == "accents" else v) for k, v in p.items() if k != "label"},
        )

    @classmethod
    def from_dict(cls, d: dict | None) -> Theme:
        """From a theme stored in slides or sent by the add-in: a palette id, possibly with its colours (custom
        palettes and presentation themes carry them all). Anything that isn't a #RRGGBB colour is ignored,
        since slide tags can come from anyone."""
        if not d:
            return cls()
        base = cls.preset(d.get("name", "dark"))
        if isinstance(d.get("name"), str) and d["name"]:
            base.name = d["name"][:60]
        for k in ("background", "text", "muted", "grid"):
            if _is_hex(d.get(k)):
                setattr(base, k, d[k])
        for k in ("font", "title_font"):
            if isinstance(d.get(k), str) and d[k].strip():
                setattr(base, k, d[k].strip()[:80])
        accents = [a for a in d.get("accents", []) if _is_hex(a)] if isinstance(d.get("accents"), list) else []
        if len(accents) >= 3:
            base.accents = accents[:6]
            while len(base.accents) < 6:
                base.accents.append(base.accents[len(base.accents) % 3])
        return base

    def accent(self, i: int) -> str:
        return self.accents[i % len(self.accents)]

    def color(self, v: str) -> str:
        """Resolve a colour parameter: '#RRGGBB' or 'accent1'..'accent6'."""
        if isinstance(v, str) and v.startswith("accent"):
            try:
                return self.accent(int(v[6:]) - 1)
            except ValueError:
                return self.accent(0)
        return v


# --------------------------------------------------------------------------- base scene
SHARED = [
    P("title", "text", "", label="Slide title", help="Native, editable title on every slide", group="Slide"),
    P(
        "speed",
        "number",
        1.0,
        label="Speed",
        min=0.25,
        max=4,
        step=0.25,
        help="Multiplies every animation's pace",
        group="Slide",
    ),
]


class Preset(Scene):
    """Base class: declare ID/NAME/CATEGORY/SCHEMA, implement build()."""

    ID: str = ""
    NAME: str = ""
    CATEGORY: str = "Functions"
    DESCRIPTION: str = ""
    KEYWORDS: tuple = ()
    SCHEMA: list = []
    PARAMS: dict = {}
    NOTES: str = ""  # speaker notes; {param} placeholders are filled in

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if "ID" in cls.__dict__ and cls.ID:  # only classes that declare their own ID register
            prev = REGISTRY.get(cls.ID)
            if prev is not None and (prev.__module__, prev.__qualname__) != (cls.__module__, cls.__qualname__):
                raise ValueError(f"duplicate preset id {cls.ID}: {prev.__qualname__} and {cls.__qualname__}")
            REGISTRY[cls.ID] = cls
            assert cls.CATEGORY in CATEGORIES, cls.CATEGORY

    # Manim lifecycle -----------------------------------------------------------------------
    def setup(self):
        raw = dict(self.PARAMS or {})
        self.p = validate(self.full_schema(), raw)
        self.theme = Theme.from_dict(raw.get("_theme"))
        self.speed = float(self.p.get("speed", 1.0) or 1.0)
        self.has_title = bool(str(self.p.get("title", "")).strip())
        self.camera.background_color = self.theme.background

    def construct(self):
        self.build()

    def build(self):  # pragma: no cover - abstract
        raise NotImplementedError

    def next_slide(self):
        """Click point when compiled with 'markers' pacing (overridden by the recorder)."""

    # schema --------------------------------------------------------------------------------
    @classmethod
    def full_schema(cls) -> list[P]:
        names = {p.name for p in cls.SCHEMA}
        return list(cls.SCHEMA) + [p for p in SHARED if p.name not in names]

    @classmethod
    def describe(cls) -> dict:
        return {
            "id": cls.ID,
            "name": cls.NAME,
            "category": cls.CATEGORY,
            "description": cls.DESCRIPTION,
            "keywords": list(cls.KEYWORDS),
            "schema": [p.to_json() for p in cls.full_schema()],
        }

    # helpers for preset authors ---------------------------------------------------------------
    @property
    def fg(self):
        return self.theme.text

    def c(self, key_or_value: str) -> str:
        """Colour from a parameter name or value (accentN resolved through the theme)."""
        v = self.p.get(key_or_value, key_or_value)
        return self.theme.color(v)

    def rt(self, seconds: float) -> float:
        return max(0.05, float(seconds) / self.speed)

    def tex(self, s: str, size: float = 36, color: str | None = None):
        return MathTex(s, font_size=size, color=color or self.fg)

    def text(self, s: str, size: float = 30, color: str | None = None):
        """Plain words, typeset by LaTeX so they match the maths."""
        safe = re.sub(r"([#$%&_{}])", r"\\\1", s)
        return Tex(safe, font_size=size, color=color or self.fg)

    def content_box(self, margin: float = 0.45):
        """(xmin, xmax, ymin, ymax) of the area free for content (below the native title)."""
        fw, fh = config.frame_width, config.frame_height
        top = fh / 2 - (1.35 if self.has_title else margin)
        return -fw / 2 + margin, fw / 2 - margin, -fh / 2 + margin, top

    def fit(self, mob, *, max_scale: float = 1.0, align: str = "center"):
        """Scale mob down (never up past max_scale) to fit the content area, and centre it there."""
        x0, x1, y0, y1 = self.content_box()
        w, h = max(mob.width, 1e-6), max(mob.height, 1e-6)
        s = min((x1 - x0) / w, (y1 - y0) / h, max_scale)
        if s != 1:
            mob.scale(s)
        target = np.array([(x0 + x1) / 2, (y0 + y1) / 2, 0])
        if align == "top":
            target[1] = y1 - mob.height / 2
        mob.move_to(target)
        return mob

    def axes(
        self,
        x_range,
        y_range,
        *,
        x_length=None,
        y_length=None,
        numbers=True,
        tips=True,
        grid=False,
    ):
        """Themed axes sized to the content area."""
        x0, x1, y0, y1 = self.content_box()
        xl = x_length or (x1 - x0) * 0.9
        yl = y_length or (y1 - y0) * 0.82
        ax = Axes(
            x_range=list(x_range),
            y_range=list(y_range),
            x_length=xl,
            y_length=yl,
            tips=tips,
            axis_config={
                "color": self.theme.muted,
                "include_numbers": numbers,
                "font_size": 22,
                "decimal_number_config": {"color": self.theme.muted, "num_decimal_places": _dp(x_range)},
            },
            y_axis_config={"decimal_number_config": {"color": self.theme.muted, "num_decimal_places": _dp(y_range)}},
        )
        ax.move_to([(x0 + x1) / 2, (y0 + y1) / 2 - 0.1, 0])
        if grid:  # grid lines drawn by hand: lighter than a NumberPlane
            lines = VGroup()
            from manim import Line

            for x in np.arange(x_range[0], x_range[1] + 1e-9, x_range[2]):
                lines.add(Line(ax.c2p(x, y_range[0]), ax.c2p(x, y_range[1]), color=self.theme.grid, stroke_width=1))
            for y in np.arange(y_range[0], y_range[1] + 1e-9, y_range[2]):
                lines.add(Line(ax.c2p(x_range[0], y), ax.c2p(x_range[1], y), color=self.theme.grid, stroke_width=1))
            ax.grid_lines = lines
        return ax

    def readout(
        self,
        label: str,
        tracker,
        *,
        decimals: int = 2,
        size: float = 38,
        color: str | None = None,
        corner: str = "UR",
        y_shift: float = 0.0,
    ):
        """'label = value' that follows a ValueTracker. Digits come from Manim's cached glyphs, so a
        changing value costs no LaTeX run per frame."""
        from manim import DecimalNumber

        col = color or self.fg
        lab = self.tex(label + "=", size, col)
        num = DecimalNumber(tracker.get_value(), num_decimal_places=decimals, font_size=size, color=col)
        grp = VGroup(lab, num)
        x0, x1, y0, y1 = self.content_box()

        def place(g):
            num.set_value(tracker.get_value())
            num.next_to(lab, RIGHT, buff=0.15)
            num.align_to(lab, DOWN)
            w = lab.width + 0.15 + num.width
            if corner == "UR":
                lab.move_to([x1 - 0.2 - w + lab.width / 2, y1 - 0.35 - y_shift, 0])
            elif corner == "UL":
                lab.move_to([x0 + 0.2 + lab.width / 2, y1 - 0.35 - y_shift, 0])
            num.next_to(lab, RIGHT, buff=0.15)

        place(grp)
        grp.add_updater(place)
        return grp

    def fn(self, name: str, *variables: str):
        """Compiled expression parameter."""
        return compile_expr(self.p[name], variables or ("x",))


def _dp(rng) -> int:
    step = abs(float(rng[2])) if len(rng) > 2 else 1.0
    if step >= 1 and float(step).is_integer():
        return 0
    return min(3, max(1, int(math.ceil(-math.log10(step))) if step < 1 else 1))


def nice_step(span: float, target: int = 6) -> float:
    """1/2/5 x 10^k tick step giving about ``target`` ticks over ``span``."""
    if span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def auto_range(lo: float, hi: float, target: int = 6) -> list:
    st = nice_step(hi - lo, target)
    return [math.floor(lo / st) * st, math.ceil(hi / st) * st, st]


def sample_range(f, lo: float, hi: float, n: int = 400, pad: float = 0.12) -> list:
    """y range covering f on [lo, hi] (robust to poles: 2nd-98th percentile)."""
    xs = np.linspace(lo, hi, n)
    with np.errstate(all="ignore"):
        ys = np.asarray(f(xs), dtype=float) * np.ones_like(xs)
    ys = ys[np.isfinite(ys)]
    if not len(ys):
        return [-1, 1, 0.5]
    a, b = np.percentile(ys, 1), np.percentile(ys, 99)
    if b - a < 1e-9:
        a, b = a - 1, b + 1
    m = (b - a) * pad
    lo, hi = a - m, b + m
    if 0 < lo < 0.35 * (hi - lo):  # keep the x axis in view when the curve sits just above it
        lo = 0.0
    if -0.35 * (hi - lo) < hi < 0:
        hi = 0.0
    return auto_range(lo, hi, 8)
