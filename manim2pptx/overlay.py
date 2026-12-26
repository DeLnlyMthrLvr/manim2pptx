"""Native PowerPoint elements laid over every slide of a compiled scene: the slide's title (a real title
placeholder, so outline view, the slide list and screen readers know it; Morph keeps it still between
slides), an optional small label and an accent rule.

Positions scale with the slide, so the same call works for 16:9 and 4:3 decks."""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from .drawingml import Frame, text_box_xml
from .drawn import TITLE

EMU_IN = 914400


def _hex(c: str) -> str:
    c = c.strip().lstrip("#")
    return c.upper() if len(c) == 6 else "FFFFFF"


def title_place(slide_w: int) -> tuple[int, int, int, int]:
    """Where titles go, in EMU: (x, y, width, height)."""
    k = slide_w / (13.333 * EMU_IN)  # 1.0 for 16:9 widescreen, 0.75 for 4:3
    left = int(0.45 * EMU_IN * k)
    return left, int(0.28 * EMU_IN * k), int((slide_w - 2 * left) * 0.8), int(0.62 * EMU_IN * k)


def title_points(slide_w: int, size_pt: float = 28) -> float:
    """A title's font size: a little smaller on narrower slides."""
    return size_pt * (0.85 + 0.15 * slide_w / (13.333 * EMU_IN))


def rule_place(slide_w: int) -> tuple[int, int, int]:
    """The accent line under the title, in EMU: (x, y, width)."""
    k = slide_w / (13.333 * EMU_IN)
    return int(0.45 * EMU_IN * k), int(0.98 * EMU_IN * k), int(1.2 * EMU_IN * k)


def _title_style(slide_w: int, color: str, font: str, size_pt: float) -> tuple[str, str]:
    """(run attributes, run contents) of a title's text."""
    fill = f'<a:solidFill><a:srgbClr val="{_hex(color)}"/></a:solidFill><a:latin typeface={quoteattr(font)}/>'
    return f'sz="{int(title_points(slide_w, size_pt) * 100)}" b="1"', fill


def title_layout_xml(slide_w: int, color: str, font: str, size_pt: float = 28) -> tuple[str, str]:
    """(spPr, txBody) for the title of the slide layout, so Reset Slide and a cleared title keep the look."""
    x, y, cx, cy = title_place(slide_w)
    attrs, fill = _title_style(slide_w, color, font, size_pt)
    return (
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm></p:spPr>',
        f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="b"><a:normAutofit/></a:bodyPr>'
        f'<a:lstStyle><a:lvl1pPr algn="l"><a:defRPr {attrs}>{fill}</a:defRPr></a:lvl1pPr></a:lstStyle>'
        f'<a:p><a:r><a:rPr lang="en-US"/><a:t>Click to edit Master title style</a:t></a:r></a:p></p:txBody>',
    )


def title_xml(slide_w: int, title: str, *, color: str, font: str, size_pt: float = 28) -> str:
    """The title itself: a title placeholder with its place and look written out, so it stays the same
    whatever master the presentation has."""
    x, y, cx, cy = title_place(slide_w)
    attrs, fill = _title_style(slide_w, color, font, size_pt)
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2000001" name={quoteattr(TITLE)}/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="b"><a:normAutofit/></a:bodyPr>'
        f'<a:lstStyle><a:lvl1pPr algn="l"><a:defRPr {attrs}>{fill}</a:defRPr></a:lvl1pPr></a:lstStyle>'
        f'<a:p><a:pPr algn="l"/><a:r><a:rPr lang="en-US" {attrs} dirty="0">{fill}</a:rPr>'
        f"<a:t>{escape(title)}</a:t></a:r></a:p></p:txBody></p:sp>"
    )


def title_overlay(
    frame: Frame,
    title: str,
    *,
    label: str = "",
    color: str = "#ECEFF4",
    muted: str = "#8A8F98",
    accent: str = "#F4D35E",
    font: str = "Calibri",
    size_pt: float = 28,
) -> str:
    """XML for the title, the label and the rule. Ids sit far above the compiler's."""
    if not title and not label:
        return ""
    k = frame.slide_w / (13.333 * EMU_IN)  # 1.0 for 16:9 widescreen, 0.75 for 4:3
    left = int(0.45 * EMU_IN * k)
    width = frame.slide_w - 2 * left
    xml = ""
    if title:
        xml += title_xml(frame.slide_w, title, color=color, font=font, size_pt=size_pt)
        x, y, cx = rule_place(frame.slide_w)
        xml += (
            f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="2000003" name="!!m2p_rule"/><p:cNvCxnSpPr/><p:nvPr/>'
            f'</p:nvCxnSpPr><p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" '
            f'cy="0"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="28575"><a:solidFill>'
            f'<a:srgbClr val="{_hex(accent)}"/></a:solidFill></a:ln></p:spPr></p:cxnSp>'
        )
    if label:
        xml += text_box_xml(
            2_000_002,
            "!!m2p_label",
            left + int(width * 0.8),
            int(0.32 * EMU_IN * k),
            int(width * 0.2),
            int(0.4 * EMU_IN * k),
            [(label, 14, _hex(muted), False, font)],
            anchor="b",
            align="r",
        )
    return xml
