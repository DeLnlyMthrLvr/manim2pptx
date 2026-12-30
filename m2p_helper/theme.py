"""Read a presentation's look (theme colours, fonts, background, slide size) from its .pptx,
and turn it into the Theme the presets draw with."""

from __future__ import annotations

import io
import posixpath
import zipfile

from .safe_xml import parse_part

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
SYS = {"windowText": "000000", "window": "FFFFFF"}


def _rels(z, part):
    d, f = posixpath.split(part)
    rp = posixpath.join(d, "_rels", f + ".rels")
    if rp not in z.namelist():
        return {}
    x = parse_part(z, rp)
    return {
        r.get("Id"): (r.get("Type").rsplit("/", 1)[-1], posixpath.normpath(posixpath.join(d, r.get("Target"))))
        for r in x.findall("rel:Relationship", NS)
    }


def _hex(el):
    if el is None:
        return None
    c = el.find("a:srgbClr", NS)
    if c is not None:
        return c.get("val").upper()
    c = el.find("a:sysClr", NS)
    if c is not None:
        return (c.get("lastClr") or SYS.get(c.get("val"), "000000")).upper()
    return None


def _mix(a: str, b: str, t: float) -> str:
    ca = [int(a[i : i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i : i + 2], 16) for i in (0, 2, 4)]
    return "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def _lum(h: str) -> float:
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ok(fg: str, bg: str) -> bool:
    return abs(_lum(fg) - _lum(bg)) > 0.25


def read_theme(pptx: bytes) -> dict:
    """{"theme": {...}, "slide": {"w": emu, "h": emu}} for the deck's first slide master."""
    z = zipfile.ZipFile(io.BytesIO(pptx))
    pres = parse_part(z, "ppt/presentation.xml")
    sz = pres.find("p:sldSz", NS)
    slide = {"w": int(sz.get("cx")), "h": int(sz.get("cy"))} if sz is not None else {"w": 12192000, "h": 6858000}
    prels = _rels(z, "ppt/presentation.xml")
    master = next((t for k, t in prels.values() if k == "slideMaster"), "ppt/slideMasters/slideMaster1.xml")
    mrels = _rels(z, master)
    theme_part = next((t for k, t in mrels.values() if k == "theme"), "ppt/theme/theme1.xml")
    th = parse_part(z, theme_part)
    scheme = {}
    cs = th.find(".//a:clrScheme", NS)
    for name in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"):
        scheme[name] = _hex(cs.find(f"a:{name}", NS)) if cs is not None else None
    scheme = {k: v or {"dk1": "000000", "lt1": "FFFFFF"}.get(k, "888888") for k, v in scheme.items()}
    major = th.find(".//a:majorFont/a:latin", NS)
    minor = th.find(".//a:minorFont/a:latin", NS)
    m = parse_part(z, master)
    cmap_el = m.find("p:clrMap", NS)
    cmap = dict(cmap_el.attrib) if cmap_el is not None else {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}

    def resolve(scheme_name):
        key = cmap.get(scheme_name, scheme_name)
        return scheme.get(key, scheme.get(scheme_name))

    bg = None
    bgel = m.find("p:cSld/p:bg", NS)
    if bgel is not None:
        pr = bgel.find("p:bgPr", NS)
        ref = bgel.find("p:bgRef", NS)
        src = pr.find("a:solidFill", NS) if pr is not None else ref
        if src is not None:
            sc = src.find("a:schemeClr", NS)
            bg = resolve(sc.get("val")) if sc is not None else _hex(src)
    bg = bg or resolve("bg1") or "FFFFFF"
    font = (minor.get("typeface") if minor is not None else "") or "Calibri"
    title_font = (major.get("typeface") if major is not None else "") or font
    if font.startswith("+"):
        font = "Calibri"
    if title_font.startswith("+"):
        title_font = font
    theme = make_theme(bg, resolve("tx1"), [scheme[f"accent{i}"] for i in range(1, 7)], font, title_font)
    return {"theme": theme, "slide": slide}


ACCENTS = ("18A303", "0369A3", "A33E03", "8E03A3", "C99C00", "C9211E")  # LibreOffice's, when a deck has none


def make_theme(background: str, text: str | None, accents: list[str], font: str, title_font: str) -> dict:
    """A look for animations from a presentation's colours (RRGGBB) and fonts, readable on its background."""
    bg = background
    text = text or ("000000" if _lum(bg) > 0.5 else "FFFFFF")
    if not _contrast_ok(text, bg):
        text = "1F2328" if _lum(bg) > 0.5 else "ECEFF4"
    # an accent too close to the background is unreadable as a line
    lines = [a if _contrast_ok(a, bg) else _mix(a, text, 0.45) for a in (accents or ACCENTS)]
    return {
        "name": "deck",
        "background": "#" + bg,
        "text": "#" + text,
        "muted": "#" + _mix(text, bg, 0.45),
        "grid": "#" + _mix(text, bg, 0.85),
        "accents": ["#" + a for a in lines],
        "font": font,
        "title_font": title_font,
    }
