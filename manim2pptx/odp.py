"""Low-level .odp writer for LibreOffice Impress: slides, shapes, titles, notes, timed effects and metadata."""

from __future__ import annotations

import hashlib
import math
import zipfile
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from .drawingml import SLIDE_W, Frame, simplify_subpath
from .motion import extents
from .overlay import rule_place, title_place, title_points

M2P_NS = "https://github.com/DeLnlyMthrLvr/manim2pptx"
NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "presentation": "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0",
    "svg": "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "smil": "urn:oasis:names:tc:opendocument:xmlns:smil-compatible:1.0",
    "anim": "urn:oasis:names:tc:opendocument:xmlns:animation:1.0",
    "xlink": "http://www.w3.org/1999/xlink",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
    "loext": "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0",
    "m2p": M2P_NS,
}
NSDECL = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
MIME = "application/vnd.oasis.opendocument.presentation"
UNIT = 36  # EMU per path unit: 1/1000 mm
CAP = {"AUTO": "butt", "BUTT": "butt", "ROUND": "round", "SQUARE": "square"}
JOIN = {"AUTO": "miter", "MITER": "miter", "ROUND": "round", "BEVEL": "bevel"}


def cm(emu: float) -> str:
    return f"{emu / 360000:.4f}cm"


def _hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, round(float(c) * 255))):02x}" for c in rgb[:3])


def _attrs(d: dict) -> str:
    return "".join(f" {k}={quoteattr(str(v))}" for k, v in d.items() if v is not None)


# ----------------------------------------------------------------------------- effects
def _seconds(ms: float) -> str:
    return f"{ms / 1000:.3f}s"


def _set(target: str, visible: bool) -> str:
    return (
        f'<anim:set smil:begin="0s" smil:dur="0.001s" smil:fill="hold" smil:targetElement="{target}" '
        f'smil:attributeName="visibility" smil:to="{"visible" if visible else "hidden"}"/>'
    )


def _effect(begin_ms: float, kind: str, body: str, preset: str = "", fill: str = "hold") -> str:
    p = f' presentation:preset-id="{preset}"' if preset else ""
    return (
        f'<anim:par smil:begin="{_seconds(begin_ms)}" smil:fill="{fill}" presentation:node-type="with-previous" '
        f'presentation:preset-class="{kind}"{p}>{body}</anim:par>'
    )


def appear(target: str, at_ms: float) -> tuple[float, str]:
    return at_ms, _effect(at_ms, "entrance", _set(target, True), "ooo-entrance-appear")


def disappear(target: str, at_ms: float) -> tuple[float, str]:
    return at_ms, _effect(at_ms, "exit", _set(target, False), "ooo-exit-disappear")


LEAD_MS = 160  # copies are made ready this long before the first of them is shown
TAIL_MS = 60  # effects go on this long after the last step: Impress skips a step at the very end, and then
# stands still for a moment while it loads the next slide
ENDS = 12  # copies whose effects end together
EDGE_MS = 40  # and are visible this long before and after their turn, see-through


def flash(copies: list[tuple[str, float, float]]) -> list[tuple[float, str]]:
    """Show shapes one after another, each only from t0 to t1: (id, t0, t1). They share one clock: every one's
    opacity jumps from 0 to 1 and back. All are made ready, hidden, when the row starts; making them one by one
    takes Impress too long to keep up. Separate appear and disappear effects run late or in the wrong order when Impress falls behind, and a copy
    would blink or stay."""
    a = max(0.0, copies[0][1] - LEAD_MS)
    end = max(t1 for _, _, t1 in copies) - a
    out = []
    for i, (target, t0, t1) in enumerate(copies):
        on, off = max(0.0, t0 - a - EDGE_MS), min(t1 - a + (0 if t1 - a >= end else EDGE_MS), end)
        # their effects end a few at a time: one per frame costs frames, and for all at once Impress stands still
        together = copies[i - i % ENDS : i - i % ENDS + ENDS]
        dur = min(end, max(t for _, _, t in together) - a + EDGE_MS) + TAIL_MS
        e = 0.01 / dur
        u, v = (t0 - a) / dur, (t1 - a) / dur
        # Impress forgets an opacity that stays the same whenever another shape comes or goes: never quite still
        keys = [(0.0, 0), (u - e, 0.001), (u, 1)] if u > e else [(0.0, 1)]
        keys += [(v - e, 0.999), (v, 0.001), (1.0, 0)] if v < 1 - e else [(1.0, 0.999)]
        # Impress hides a shape at first only if its first effect begins with the visibility
        body = (
            f'<anim:set smil:begin="{_seconds(on)}" smil:dur="{_seconds(off - on)}" smil:fill="remove" smil:targetElement="{target}" '
            f'smil:attributeName="visibility" smil:to="visible"/>'
            f'<anim:animate smil:begin="0s" smil:dur="{_seconds(dur)}" smil:fill="remove" smil:targetElement="{target}" '
            f'smil:attributeName="opacity" smil:values="{";".join(str(k[1]) for k in keys)}" '
            f'smil:keyTimes="{";".join(f"{k[0]:.6f}" for k in keys)}" smil:calcMode="linear"/>'
        )
        out.append((a, _effect(a, "entrance", body, "ooo-entrance-appear", fill="remove")))
    return out


def move(
    target: str,
    channels: dict[str, tuple[list[float], list]],
    end: float,
    show: float | None = None,
    hide: float | None = None,
) -> tuple[float, str]:
    """One effect that follows the given values: name -> (times in ms, values). x, y, width and height are
    relative to where and how large the shape is drawn (shares of the slide, and factors). ``show``, ``hide``:
    when the shape comes and goes. It always runs from the start of the slide to its ``end``: effects that start
    together share one clock, others may lag behind."""
    end = max(1.0, end, *(ts[-1] for ts, _ in channels.values())) + (TAIL_MS if hide is not None else 0)
    body = ""
    if show is not None:
        dur = f'smil:dur="{_seconds(max(1.0, hide - show))}" smil:fill="remove"' if hide is not None else HOLD
        body += _cue(target, show, dur, True)
    elif hide is not None:
        body += _cue(target, hide, HOLD, False)
    for name, (ts, vs) in channels.items():
        ts, vs = list(ts), list(vs)
        if ts[0] > 0:
            ts, vs = [0.0, *ts], [vs[0], *vs]
        if ts[-1] < end:
            ts, vs = [*ts, end], [*vs, vs[-1]]
        if name in ("x", "y"):
            vals = [f"{name}{v:+.6f}" for v in vs]
        elif name in ("width", "height"):
            vals = [f"{name}*{max(v, 0):.5f}" for v in vs]
        elif name.endswith("color"):
            vals = [_hex(v) for v in vs]
        else:
            vals = [f"{v:.5g}" for v in vs]
        tag = "animateColor" if name.endswith("color") else "animate"
        times = ";".join(f"{t / end:.5g}" for t in ts)
        body += (
            f'<anim:{tag} smil:begin="0s" smil:dur="{_seconds(end)}" smil:fill="hold" smil:targetElement="{target}" '
            f'smil:attributeName="{name}" smil:values="{";".join(vals)}" smil:keyTimes="{times}" smil:calcMode="linear"/>'
        )
    if show is not None:
        return 0.0, _effect(0.0, "entrance", body, "ooo-entrance-appear")
    return 0.0, _effect(0.0, "emphasis", body)


HOLD = 'smil:dur="0.001s" smil:fill="hold"'


def _cue(target: str, at_ms: float, dur: str, seen: bool) -> str:
    return (
        f'<anim:set smil:begin="{_seconds(at_ms)}" {dur} smil:targetElement="{target}" '
        f'smil:attributeName="visibility" smil:to="{"visible" if seen else "hidden"}"/>'
    )


def timeline(effects: list[tuple[float, str]]) -> str:
    """All effects of a slide in one step that starts with the slide."""
    if not effects:
        return ""
    body = "".join(x for _, x in sorted(effects, key=lambda e: e[0]))
    return (
        '<anim:par smil:dur="indefinite" smil:restart="never" presentation:node-type="timing-root">'
        '<anim:seq smil:dur="indefinite" presentation:node-type="main-sequence">'
        '<anim:par smil:begin="0s" smil:fill="hold"><anim:par smil:begin="0s" smil:fill="hold">'
        f"{body}</anim:par></anim:par></anim:seq></anim:par>"
    )


# ----------------------------------------------------------------------------- the presentation
class ImpressWriter:
    """Collects slides and writes the .odp. ``heading``: the title, label and rule on every slide (Heading)."""

    def __init__(self, frame: Frame, background, heading=None):
        self.frame, self.bg, self.heading = frame, _hex(background), heading
        self.styles: dict[tuple, str] = {}
        self.gradients: dict[str, str] = {}
        self.pages: list[str] = []
        self.images: dict[str, bytes] = {}
        self.drawn: dict[str, bytes] = {}  # pictures made for this presentation
        self.n_ids = 0
        dark = sum(c * w for c, w in zip(background[:3], (0.3, 0.59, 0.11), strict=False)) < 0.5
        self.ink = "#ffffff" if dark else "#000000"

    # -- styles, each written once
    def _style(self, family: str, props: str, extra: str = "", parent: str = "standard") -> str:
        key = (family, props, extra, parent)
        if key not in self.styles:
            self.styles[key] = (
                f"{ {'graphic': 'gr', 'drawing-page': 'dp', 'presentation': 'pr'}[family] }{len(self.styles) + 1}"
            )
        return self.styles[key]

    def _gradient(self, item, rgbas) -> tuple[str, str | None]:
        """(name of the colour gradient, name of the opacity gradient or None)."""
        a, b = self.frame.to_emu(np.array([item.grad[0], item.grad[1]], dtype=float))
        # ODF angles run anticlockwise from "bottom to top"; the shape's own box sets the length
        ang = (math.degrees(math.atan2(-(b[1] - a[1]), b[0] - a[0])) - 90) % 360
        n = len(rgbas) - 1
        stops = "".join(
            f'<loext:gradient-stop svg:offset="{i / n:.4f}" loext:color-type="rgb" loext:color-value="{_hex(c)}"/>'
            for i, c in enumerate(rgbas)
        )
        body = (
            f'draw:style="linear" draw:start-color="{_hex(rgbas[0])}" draw:end-color="{_hex(rgbas[-1])}" '
            f'draw:start-intensity="100%" draw:end-intensity="100%" draw:angle="{ang:.1f}deg" draw:border="0%">{stops}</draw:gradient>'
        )
        name = self.gradients.setdefault(body, f"gradient{len(self.gradients) + 1}")
        if float(np.ptp(rgbas[:, 3])) < 0.004:
            return name, None
        stops = "".join(
            f'<loext:opacity-stop svg:offset="{i / n:.4f}" svg:stop-opacity="{c[3]:.4f}"/>' for i, c in enumerate(rgbas)
        )
        body = (
            f'draw:style="linear" draw:start="{rgbas[0][3] * 100:.0f}%" draw:end="{rgbas[-1][3] * 100:.0f}%" '
            f'draw:angle="{ang:.1f}deg" draw:border="0%">{stops}</draw:opacity>'
        )
        return name, self.gradients.setdefault(body, f"opacity{len(self.gradients) + 1}")

    def _fill(self, item) -> str:
        f = item.fill
        if not len(f) or float(np.max(f[:, 3])) <= 1e-4:
            return 'draw:fill="none"'
        if len(f) > 1 and item.grad is not None and float(np.ptp(f, axis=0).max()) > 2e-3:
            name, op = self._gradient(item, f)
            seen = f' draw:opacity-name="{op}"' if op else _percent("draw:opacity", f[0][3])
            return f'draw:fill="gradient" draw:fill-gradient-name="{name}"{seen}'
        return f'draw:fill="solid" draw:fill-color="{_hex(f[0])}"{_percent("draw:opacity", f[0][3])}'

    def _line(self, item, rgbas, width: float) -> str:
        if width <= 0 or not len(rgbas) or float(np.max(rgbas[:, 3])) <= 1e-4:
            return 'draw:stroke="none"'
        c = rgbas.mean(axis=0) if len(rgbas) > 1 else rgbas[0]  # Impress has no gradient outlines
        return (
            f'draw:stroke="solid" svg:stroke-width="{cm(width * self.frame.s)}" svg:stroke-color="{_hex(c)}"'
            f'{_percent("svg:stroke-opacity", c[3])} draw:stroke-linejoin="{JOIN.get(item.join, "miter")}" '
            f'svg:stroke-linecap="{CAP.get(item.cap, "butt")}"'
        )

    # -- shapes
    def new_id(self) -> str:
        self.n_ids += 1
        return f"m2p{self.n_ids}"

    def shape(self, item, name: str, simplify_px: float = 0.0, animated: bool = True) -> tuple[str, list[str]]:
        """One object as (XML, ids): a path, with its background outline as a second one behind it if it has one."""
        lo, hi = extents(item.subpaths)
        box = self.frame.to_emu(np.array([lo, hi]))
        x0, y0 = box.min(axis=0)
        w, h = np.maximum(np.abs(box[1] - box[0]), 360.0)  # Impress measures in 1/100 mm
        place = {"svg:x": cm(x0), "svg:y": cm(y0), "svg:width": cm(w), "svg:height": cm(h)}
        alt = f"<svg:title>{escape(item.label)}</svg:title>" if item.label and not name.count("@") else ""

        def ident():
            sid = self.new_id() if animated else ""
            return sid, {"xml:id": sid, "draw:id": sid} if sid else {}

        if getattr(item, "image_key", ""):
            self.images.setdefault(item.image_key, b"")
            style = self._style(
                "graphic", f'draw:stroke="none" draw:fill="none"{_percent("draw:image-opacity", item.alpha)}'
            )
            sid, ids = ident()
            return (
                f"<draw:frame{_attrs({'draw:name': name, 'draw:style-name': style, 'draw:layer': 'layout', **ids, **place})}>"
                f'<draw:image xlink:href="Pictures/{item.image_key}.png" xlink:type="simple" xlink:show="embed" '
                f'xlink:actuate="onLoad"/>{alt}</draw:frame>'
            ), [sid]
        d = []
        tol = simplify_px * self.frame.slide_w / 1920.0
        for sp, closed in zip(item.subpaths, item.closed, strict=True):
            e = self.frame.to_emu(sp)
            if tol:
                e = simplify_subpath(e, tol)
            q = np.rint((e - (x0, y0)) / UNIT).astype(np.int64)
            seg = [f"M{q[0, 0]} {q[0, 1]}"]
            for i in range(0, len(q) - 3, 4):
                seg.append(
                    f"C{q[i + 1, 0]} {q[i + 1, 1]} {q[i + 2, 0]} {q[i + 2, 1]} {q[i + 3, 0]} {q[i + 3, 1]}"
                    if not _straight(q[i : i + 4])
                    else f"L{q[i + 3, 0]} {q[i + 3, 1]}"
                )
            d.append("".join(seg) + ("Z" if closed else ""))
        view = f"0 0 {max(10, round(w / UNIT))} {max(10, round(h / UNIT))}"
        out, all_ids = [], []

        def path(nm, props):
            sid, ids = ident()
            a = {
                "draw:name": nm,
                "draw:style-name": self._style("graphic", props),
                "draw:layer": "layout",
                **ids,
                **place,
            }
            out.append(f"<draw:path{_attrs({**a, 'svg:viewBox': view, 'svg:d': ''.join(d)})}>{alt}</draw:path>")
            all_ids.append(sid)

        if item.bg_stroke_width > 0 and len(item.bg_stroke) and float(np.max(item.bg_stroke[:, 3])) > 1e-4:
            path(name + "_bg", f'draw:fill="none" {self._line(item, item.bg_stroke, item.bg_stroke_width)}')
        path(name, f"{self._fill(item)} {self._line(item, item.stroke, item.stroke_width)}")
        return "".join(out), all_ids

    def group(self, children: list[str], name: str) -> tuple[str, str]:
        sid = self.new_id()
        return f'<draw:g draw:name={quoteattr(name)} xml:id="{sid}" draw:id="{sid}">{"".join(children)}</draw:g>', sid

    def picture(self, png: bytes, lo, hi, name: str) -> tuple[str, str]:
        """A picture between two corners in scene units, as (XML, id)."""
        key = f"frame-{hashlib.sha256(png).hexdigest()[:16]}"
        self.images[key] = self.drawn[key] = png
        sid = self.new_id()
        (x0, y1), (x1, y0) = self.frame.to_emu(np.array([lo, hi], dtype=float))
        style = self._style("graphic", 'draw:stroke="none" draw:fill="none"')
        a = {"draw:name": name, "draw:style-name": style, "draw:layer": "layout", "xml:id": sid, "draw:id": sid}
        a |= {"svg:x": cm(x0), "svg:y": cm(y0), "svg:width": cm(x1 - x0), "svg:height": cm(y1 - y0)}
        return (
            f'<draw:frame{_attrs(a)}><draw:image xlink:href="Pictures/{key}.png" xlink:type="simple" '
            'xlink:show="embed" xlink:actuate="onLoad"/></draw:frame>'
        ), sid

    # -- slides
    def add_slide(self, shapes: str, effects=(), advance_ms: float | None = None, tags=None, notes: str = ""):
        """``advance_ms``: how long to stay once the effects are over (None: until a click)."""
        timer = (
            f' presentation:transition-type="automatic" presentation:duration="PT{advance_ms / 1000:.3f}S"'
            if advance_ms is not None
            else ""
        )
        own = "".join(f" m2p:{k}={quoteattr(v)}" for k, v in (tags or {}).items())
        page = self._style(
            "drawing-page",
            f'draw:fill="solid" draw:fill-color="{self.bg}" presentation:background-visible="true" '
            'presentation:background-objects-visible="true" presentation:display-footer="false" '
            f'presentation:display-page-number="false" presentation:display-date-time="false"{timer}{own}',
            parent="",
        )
        heading = self._heading() if self.heading else ""
        self.pages.append(
            f'<draw:page draw:name="page{len(self.pages) + 1}" draw:style-name="{page}" '
            f'draw:master-page-name="Manim">{shapes}{heading}{timeline(list(effects))}{self._notes(notes)}</draw:page>'
        )

    def _heading(self) -> str:
        h, w = self.heading, self.frame.slide_w
        out = ""
        text = 'fo:padding="0cm" draw:auto-grow-height="false" draw:auto-grow-width="false" fo:wrap-option="wrap"'
        if h.title:
            x, y, cx, cy = title_place(w)
            pr = self._style(
                "presentation",
                f'{text} draw:fill="none" draw:stroke="none" draw:textarea-vertical-align="bottom" '
                'draw:fit-to-size="shrink-to-fit" style:shrink-to-fit="true"',
                _text(h.color, h.font, title_points(w), bold=True),
                "Manim-title",
            )
            out += (
                f'<draw:frame draw:name="m2p_title" presentation:style-name="{pr}" draw:layer="layout" svg:x="{cm(x)}" '
                f'svg:y="{cm(y)}" svg:width="{cm(cx)}" svg:height="{cm(cy)}" presentation:class="title" '
                f'presentation:user-transformed="true"><draw:text-box><text:p>{escape(h.title)}</text:p></draw:text-box></draw:frame>'
            )
            x, y, cx = rule_place(w)
            line = self._style(
                "graphic", f'draw:stroke="solid" svg:stroke-width="{cm(28575)}" svg:stroke-color="{_css(h.accent)}"'
            )
            out += (
                f'<draw:line draw:name="m2p_rule" draw:style-name="{line}" draw:layer="layout" svg:x1="{cm(x)}" '
                f'svg:y1="{cm(y)}" svg:x2="{cm(x + cx)}" svg:y2="{cm(y)}"/>'
            )
        return out

    def _notes(self, notes: str) -> str:
        if not notes:
            return ""
        paras = "".join(f"<text:p>{escape(p)}</text:p>" for p in notes.split("\n"))
        return (
            '<presentation:notes><draw:page-thumbnail draw:layer="layout" svg:width="14cm" svg:height="7.875cm" '
            'svg:x="3.5cm" svg:y="2cm" presentation:class="page"/><draw:frame presentation:style-name="Manim-notes" '
            'draw:layer="layout" svg:width="17cm" svg:height="13cm" svg:x="2cm" svg:y="12cm" presentation:class="notes">'
            f"<draw:text-box>{paras}</draw:text-box></draw:frame></presentation:notes>"
        )

    def save(self, path: str, images: dict[str, bytes] | None = None, title: str = ""):
        styles = "".join(
            f'<style:style style:name="{name}" style:family="{family}"'
            + (f' style:parent-style-name="{parent}"' if parent else "")
            + f"><style:{'drawing-page' if family == 'drawing-page' else 'graphic'}-properties {props}/>{extra}</style:style>"
            for (family, props, extra, parent), name in self.styles.items()
        )
        content = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NSDECL} office:version="1.3">'
            f"<office:automatic-styles>{styles}</office:automatic-styles><office:body><office:presentation>"
            f"{''.join(self.pages)}</office:presentation></office:body></office:document-content>"
        )
        meta = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-meta {NSDECL} office:version="1.3"><office:meta>'
            f"<meta:generator>manim2pptx</meta:generator></office:meta></office:document-meta>"
        )
        files = [("content.xml", content), ("styles.xml", self._styles_xml()), ("meta.xml", meta)]
        pics = [k for k in self.images if images and k in images]
        entries = "".join(
            f'<manifest:file-entry manifest:full-path="{n}" manifest:media-type="{m}"/>'
            for n, m in [("/", MIME)]
            + [(n, "text/xml") for n, _ in files]
            + [(f"Pictures/{k}.png", "image/png") for k in pics]
        )
        manifest = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest manifest:version="1.3" '
            f'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">{entries}</manifest:manifest>'
        )
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIME)  # first and uncompressed: how the format is recognised
            for name, xml in files:
                z.writestr(name, xml)
            for k in pics:
                z.writestr(f"Pictures/{k}.png", images[k])
            z.writestr("META-INF/manifest.xml", manifest)

    def _styles_xml(self) -> str:
        w, h = self.frame.slide_w, self.frame.slide_h
        defs = "".join(
            f'<draw:{"gradient" if name.startswith("gradient") else "opacity"} draw:name="{name}" {body}'
            for body, name in self.gradients.items()
        )
        x, y, cx, cy = title_place(w)
        font = self.heading.font if self.heading else "Calibri"
        color = self.heading.color if self.heading else self.ink
        return (
            f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {NSDECL} office:version="1.3"><office:styles>{defs}'
            '<style:style style:name="standard" style:family="graphic"><style:graphic-properties draw:stroke="none" '
            'draw:fill="none"/></style:style><style:style style:name="Manim-title" style:family="presentation">'
            '<style:graphic-properties draw:stroke="none" draw:fill="none" draw:textarea-vertical-align="bottom" '
            f'fo:padding="0cm"/>{_text(color, font, title_points(w), bold=True)}</style:style>'
            '<style:style style:name="Manim-notes" style:family="presentation"><style:graphic-properties '
            f'draw:stroke="none" draw:fill="none"/>{_text("#000000", "Liberation Sans", 14)}</style:style></office:styles>'
            '<office:automatic-styles><style:page-layout style:name="PM1"><style:page-layout-properties fo:margin="0cm" '
            f'fo:page-width="{cm(w)}" fo:page-height="{cm(h)}" style:print-orientation="landscape"/></style:page-layout>'
            '<style:page-layout style:name="PM2"><style:page-layout-properties fo:margin="0cm" fo:page-width="21cm" '
            'fo:page-height="29.7cm" style:print-orientation="portrait"/></style:page-layout>'
            '<style:style style:name="Mdp1" style:family="drawing-page"><style:drawing-page-properties draw:fill="solid" '
            f'draw:fill-color="{self.bg}"/></style:style></office:automatic-styles><office:master-styles>'
            '<draw:layer-set><draw:layer draw:name="layout"/><draw:layer draw:name="background"/>'
            '<draw:layer draw:name="backgroundobjects"/><draw:layer draw:name="controls"/><draw:layer '
            'draw:name="measurelines"/></draw:layer-set><style:master-page style:name="Manim" '
            'style:page-layout-name="PM1" draw:style-name="Mdp1"><draw:frame presentation:style-name="Manim-title" '
            f'draw:layer="backgroundobjects" svg:x="{cm(x)}" svg:y="{cm(y)}" svg:width="{cm(cx)}" svg:height="{cm(cy)}" '
            'presentation:class="title" presentation:placeholder="true"><draw:text-box/></draw:frame>'
            '<presentation:notes style:page-layout-name="PM2"/></style:master-page></office:master-styles></office:document-styles>'
        )


def _percent(attr: str, a: float) -> str:
    a = max(0.0, min(1.0, float(a)))
    return "" if a >= 0.9995 else f' {attr}="{a * 100:.1f}%"'


def _css(c: str) -> str:
    c = c.strip().lstrip("#")
    return "#" + (c.lower() if len(c) == 6 else "ffffff")


def _text(color: str, font: str, size_pt: float, bold: bool = False) -> str:
    f = quoteattr(font)
    return (
        '<style:paragraph-properties fo:text-align="start" fo:margin="0cm"/><style:text-properties '
        f'fo:color="{_css(color)}" fo:font-family={f} fo:font-size="{size_pt:.1f}pt"{" fo:font-weight=" + chr(34) + "bold" + chr(34) if bold else ""}/>'
    )


def _straight(q: np.ndarray) -> bool:
    """True for a cubic that is a straight segment (its control points lie on it, in order)."""
    d = q[3] - q[0]
    n = math.hypot(*d)
    if n < 1:
        return bool(np.abs(q - q[0]).max() <= 1)
    off = np.abs((q[1:3] - q[0]) @ np.array([-d[1], d[0]])) / n
    along = (q[1:3] - q[0]) @ d / n
    return bool(off.max() <= 0.8 and along.min() >= -1 and along.max() <= n + 1)


__all__ = ["ImpressWriter", "SLIDE_W", "appear", "disappear", "flash", "move"]
