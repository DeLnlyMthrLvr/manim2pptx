"""Native PowerPoint elements laid over every slide of a compiled scene: a slide title (real,
editable text that Morph keeps still between slides), an optional small label and an accent rule.

Positions scale with the slide, so the same call works for 16:9 and 4:3 decks."""

from __future__ import annotations

from .drawingml import Frame, text_box_xml

EMU_IN = 914400


def _hex(c: str) -> str:
    c = c.strip().lstrip("#")
    return c.upper() if len(c) == 6 else "FFFFFF"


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
    """XML for the title text box, the label and the rule. Ids sit far above the compiler's."""
    if not title and not label:
        return ""
    k = frame.slide_w / (13.333 * EMU_IN)  # 1.0 for 16:9 widescreen, 0.75 for 4:3
    left = int(0.45 * EMU_IN * k)
    width = frame.slide_w - 2 * left
    xml = ""
    if title:
        xml += text_box_xml(
            2_000_001,
            "!!m2p_title",
            left,
            int(0.28 * EMU_IN * k),
            int(width * 0.8),
            int(0.62 * EMU_IN * k),
            [(title, size_pt * (0.85 + 0.15 * k), _hex(color), True, font)],
            anchor="b",
        )
        y = int(0.98 * EMU_IN * k)
        xml += (
            f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="2000003" name="!!m2p_rule"/><p:cNvCxnSpPr/><p:nvPr/>'
            f'</p:nvCxnSpPr><p:spPr><a:xfrm><a:off x="{left}" y="{y}"/><a:ext cx="{int(1.2 * EMU_IN * k)}" '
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
