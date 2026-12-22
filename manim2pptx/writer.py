"""Low-level .pptx writer: slides, native shapes, Morph transitions, timing trees, tags."""

from __future__ import annotations

from xml.sax.saxutils import quoteattr

from lxml import etree
from pptx import Presentation
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Emu

from .drawingml import SLIDE_W, background_xml

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
NSDECL = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
RT_TAGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags"
CT_TAGS = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"
P159 = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _frag(xml: str):
    return list(etree.fromstring(f"<root {NSDECL}>{xml}</root>"))


def transition_xml(kind: str, dur_ms: int = 0, adv_after_ms: int | None = None, adv_click: bool = True) -> str:
    """kind: 'morph' | 'cut'. adv_after_ms=None -> no timed auto-advance."""
    adv = ""
    if adv_after_ms is not None:
        adv += f' advTm="{int(adv_after_ms)}"'
    if not adv_click:
        adv += ' advClick="0"'
    if kind == "morph":
        dur = max(1, int(round(dur_ms)))
        return (
            f'<mc:AlternateContent xmlns:mc="{MC}">'
            f'<mc:Choice xmlns:p159="{P159}" xmlns:p14="{P14}" Requires="p159">'
            f'<p:transition spd="slow" p14:dur="{dur}"{adv}><p159:morph option="byObject"/></p:transition>'
            f'</mc:Choice><mc:Fallback><p:transition spd="slow"{adv}><p:fade/></p:transition>'
            f"</mc:Fallback></mc:AlternateContent>"
        )
    return f"<p:transition{adv}/>" if adv else ""


def flipbook_timing_xml(events: list[tuple[int, int, str]], auto_start: bool, group_ids: set[int] | None = None) -> str:
    """events: (shape_id, t_ms, 'show'|'hide'). All effects live in ONE click group.

    Each event is an Appear (entr) or Disappear (exit) effect, 'With Previous',
    delayed by t_ms from the start of the group. If auto_start, the group starts
    by itself when the slide appears (onBegin of the main sequence).
    """
    if not events:
        return ""
    nid = [4]

    def new_id():
        nid[0] += 1
        return nid[0]

    effects = []
    bld = {}
    for ev in sorted(events, key=lambda e: (e[1], e[2] == "hide")):
        spid, t_ms, kind = ev[0], ev[1], ev[2]
        if kind in ("fadein", "fadeout"):
            opt = ev[3]
            dur = max(1, int(opt["dur"]))
            ease = ' accel="50000" decel="50000"' if opt.get("smooth") else ""
            entr = kind == "fadein"
            grp = 0 if entr else 1
            bld[(spid, grp)] = True
            c1, c2, c3 = new_id(), new_id(), new_id()
            vis = (
                f'<p:set><p:cBhvr><p:cTn id="{c2}" dur="1" fill="hold"><p:stCondLst><p:cond delay="'
                f'{0 if entr else dur - 1}"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl>'
                f"<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr>"
                f'<p:to><p:strVal val="{"visible" if entr else "hidden"}"/></p:to></p:set>'
            )
            fade = (
                f'<p:animEffect transition="{"in" if entr else "out"}" filter="fade"><p:cBhvr>'
                f'<p:cTn id="{c3}" dur="{dur}"{ease}/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
            )
            motion = ""
            if opt.get("path"):
                c4 = new_id()
                motion = (
                    f'<p:animMotion origin="layout" path="{opt["path"]}" pathEditMode="relative" ptsTypes="">'
                    f'<p:cBhvr><p:cTn id="{c4}" dur="{dur}"{ease} fill="hold"/><p:tgtEl><p:spTgt spid="{spid}"/>'
                    f"</p:tgtEl><p:attrNameLst><p:attrName>ppt_x</p:attrName><p:attrName>ppt_y</p:attrName>"
                    f"</p:attrNameLst></p:cBhvr></p:animMotion>"
                )
            zoom = ""
            s_ = float(opt.get("scale", 1.0))
            if abs(s_ - 1.0) > 1e-3:
                for attr in ("ppt_w", "ppt_h"):
                    cz = new_id()
                    a_, b_ = (f"#{attr}*{s_:.4f}", f"#{attr}") if entr else (f"#{attr}", f"#{attr}*{s_:.4f}")
                    zoom += (
                        f'<p:anim calcmode="lin" valueType="num"><p:cBhvr><p:cTn id="{cz}" dur="{dur}"{ease} '
                        f'fill="hold"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>'
                        f'{attr}</p:attrName></p:attrNameLst></p:cBhvr><p:tavLst><p:tav tm="0"><p:val>'
                        f'<p:strVal val="{a_}"/></p:val></p:tav><p:tav tm="100000"><p:val><p:strVal val="{b_}"/>'
                        f"</p:val></p:tav></p:tavLst></p:anim>"
                    )
            body = (vis + fade + zoom + motion) if entr else (fade + zoom + motion + vis)
            effects.append(
                f'<p:par><p:cTn id="{c1}" presetID="10" presetClass="{"entr" if entr else "exit"}" presetSubtype="0" '
                f'fill="hold" grpId="{grp}" nodeType="withEffect"><p:stCondLst><p:cond delay="{int(t_ms)}"/>'
                f"</p:stCondLst><p:childTnLst>{body}</p:childTnLst></p:cTn></p:par>"
            )
            continue
        cls, grp, vis = ("exit", 1, "hidden") if kind == "hide" else ("entr", 0, "visible")
        bld[(spid, grp)] = True
        c1, c2 = new_id(), new_id()
        if kind == "snapin":
            c3 = new_id()
            # Fly-In-style entrance whose start and end are both one slide width to the left:
            # the shape lives off-stage (pasteboard) in Normal view and snaps into place.
            effects.append(
                f'<p:par><p:cTn id="{c1}" presetID="2" presetClass="entr" presetSubtype="8" '
                f'fill="hold" grpId="{grp}" nodeType="withEffect"><p:stCondLst>'
                f'<p:cond delay="{int(t_ms)}"/></p:stCondLst><p:childTnLst><p:set><p:cBhvr>'
                f'<p:cTn id="{c2}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
                f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility'
                f'</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
                f'<p:anim calcmode="lin" valueType="num"><p:cBhvr additive="base"><p:cTn id="{c3}" dur="1" '
                f'fill="hold"/><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>ppt_x'
                f'</p:attrName></p:attrNameLst></p:cBhvr><p:tavLst><p:tav tm="0"><p:val><p:strVal val="#ppt_x-1"/>'
                f'</p:val></p:tav><p:tav tm="100000"><p:val><p:strVal val="#ppt_x-1"/></p:val></p:tav></p:tavLst>'
                f"</p:anim></p:childTnLst></p:cTn></p:par>"
            )
            continue
        effects.append(
            f'<p:par><p:cTn id="{c1}" presetID="1" presetClass="{cls}" presetSubtype="0" '
            f'fill="hold" grpId="{grp}" nodeType="withEffect"><p:stCondLst>'
            f'<p:cond delay="{int(t_ms)}"/></p:stCondLst><p:childTnLst><p:set><p:cBhvr>'
            f'<p:cTn id="{c2}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility'
            f'</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="{vis}"/></p:to></p:set>'
            f"</p:childTnLst></p:cTn></p:par>"
        )
    g_outer, g_inner = 3, 4
    start = (
        '<p:cond delay="indefinite"/><p:cond evt="onBegin" delay="0"><p:tn val="2"/></p:cond>'
        if auto_start
        else '<p:cond delay="indefinite"/>'
    )
    group_ids = group_ids or set()
    # PowerPoint writes build entries for autoshapes only (not for groups/pictures)
    bld_xml = "".join(f'<p:bldP spid="{s}" grpId="{g}" animBg="1"/>' for (s, g) in bld if s not in group_ids)
    return (
        '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        '<p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'<p:childTnLst><p:par><p:cTn id="{g_outer}" fill="hold"><p:stCondLst>{start}</p:stCondLst>'
        f'<p:childTnLst><p:par><p:cTn id="{g_inner}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
        f"<p:childTnLst>{''.join(effects)}</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>"
        '</p:childTnLst></p:cTn><p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl>'
        '</p:cond></p:prevCondLst><p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl>'
        "</p:cond></p:nextCondLst></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>"
        + (f"<p:bldLst>{bld_xml}</p:bldLst>" if bld_xml else "")
        + "</p:timing>"
    )


class DeckWriter:
    def __init__(self, slide_h_emu: int, background_rgba, slide_w_emu: int = SLIDE_W):
        self.prs = Presentation()
        self.prs.slide_width = Emu(slide_w_emu)
        self.prs.slide_height = Emu(slide_h_emu)
        self.layout = self.prs.slide_layouts[6]  # blank
        self.bg = background_rgba

    # -- tags (custom metadata readable/writable from Office.js PowerPointApi 1.3)
    def _tags_part(self, tags: dict[str, str]) -> Part:
        body = "".join(f"<p:tag name={quoteattr(k.upper())} val={quoteattr(v)}/>" for k, v in tags.items())
        xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:tagLst {NSDECL}>{body}</p:tagLst>'
        pkg = self.prs.part.package
        name = pkg.next_partname("/ppt/tags/tag%d.xml")
        return Part(PackURI(str(name)), CT_TAGS, pkg, xml.encode("utf-8"))

    def set_presentation_tags(self, tags: dict[str, str]):
        part = self._tags_part(tags)
        rid = self.prs.part.relate_to(part, RT_TAGS)
        root = self.prs.part._element
        cdl = etree.SubElement(root, f"{{{NS['p']}}}custDataLst")
        t = etree.SubElement(cdl, f"{{{NS['p']}}}tags")
        t.set(f"{{{NS['r']}}}id", rid)
        # schema order: custDataLst must precede defaultTextStyle / extLst
        anchor = root.find("p:defaultTextStyle", NS)
        if anchor is None:
            anchor = root.find("p:extLst", NS)
        if anchor is not None:
            anchor.addprevious(cdl)

    def add_slide(
        self,
        shapes_xml: str,
        transition: str = "",
        timing: str = "",
        tags: dict[str, str] | None = None,
        hidden: bool = False,
        images: dict[str, bytes] | None = None,
        notes: str = "",
    ):
        slide = self.prs.slides.add_slide(self.layout)
        if images and "M2PIMG_" in shapes_xml:
            import io
            import re as _re

            for key in set(_re.findall(r"M2PIMG_([0-9a-f]+)", shapes_xml)):
                _, rid = slide.part.get_or_add_image_part(io.BytesIO(images[key]))
                shapes_xml = shapes_xml.replace(f"M2PIMG_{key}", rid)
        sld = slide._element
        csld = sld.find("p:cSld", NS)
        for el in _frag(background_xml(self.bg)):
            csld.insert(0, el)
        sptree = csld.find("p:spTree", NS)
        for el in _frag(shapes_xml):
            sptree.append(el)
        if tags:
            rid = slide.part.relate_to(self._tags_part(tags), RT_TAGS)
            cdl = etree.fromstring(f'<p:custDataLst {NSDECL}><p:tags r:id="{rid}"/></p:custDataLst>')
            sptree.addnext(cdl)
        clr = sld.find("p:clrMapOvr", NS)
        tail = clr
        if transition:
            for el in _frag(transition):
                tail.addnext(el)
                tail = el
        if timing:
            for el in _frag(timing):
                tail.addnext(el)
                tail = el
        if hidden:
            sld.set("show", "0")
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
        return slide

    def add_sections(self, scenes: list[dict]):
        """One section per animation in the slide sorter, named after it: [{"name", "slides"}] in deck order."""
        import uuid

        ids = [s.slide_id for s in self.prs.slides]
        body, i = [], 0
        for sc in scenes:
            n = int(sc["slides"])
            if n <= 0 or i + n > len(ids):
                return  # slides that aren't the animations' (a caller's own): leave the deck without sections
            sld = "".join(f'<p14:sldId id="{sid}"/>' for sid in ids[i : i + n])
            guid = "{" + str(uuid.uuid4()).upper() + "}"
            body.append(
                f"<p14:section name={quoteattr(str(sc['name'])[:120])} id={quoteattr(guid)}><p14:sldIdLst>{sld}</p14:sldIdLst></p14:section>"
            )
            i += n
        if i != len(ids):
            return
        root = self.prs.part._element
        ext_lst = root.find("p:extLst", NS)
        if ext_lst is None:
            ext_lst = etree.SubElement(root, f"{{{NS['p']}}}extLst")  # last child, as the schema wants
        ext = etree.fromstring(
            f'<p:ext {NSDECL} xmlns:p14="{P14}" uri="{{521415D9-36F7-43E2-AB2F-B90AF26B5E84}}">'
            f"<p14:sectionLst>{''.join(body)}</p14:sectionLst></p:ext>"
        )
        ext_lst.append(ext)

    def save(self, path: str):
        scenes = getattr(self, "scenes", None)
        if scenes and all(sc.get("name") for sc in scenes):
            self.add_sections(scenes)
        self.prs.save(path)
