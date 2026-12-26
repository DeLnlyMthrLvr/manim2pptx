"""What you added to an animation's slides, kept when the animation is rebuilt.

A rebuild makes new slides and deletes the old ones. Before it does, `keep()` takes the presentation as it is
now and moves everything of yours from the old slides onto the new ones: shapes, text boxes, pictures, tables,
charts, media and ink with their files, the animations you gave them, speaker notes you wrote, titles you
edited on the slide, backgrounds you set, hidden slides, and other add-ins' tags. It works on the files, not
through Office.js, which can't copy most of these.

Which new slide an old one matches is decided from the animation, not from slide numbers, since a changed
value or a new line of code can change how many slides there are. What can't be kept (changes to the drawn
shapes themselves, comments, links to slides elsewhere) is reported, so the side panel can ask first.
"""

from __future__ import annotations

import base64
import binascii
import copy
import difflib
import gzip
import hashlib
import io
import json
import posixpath
import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree
from pptx import Presentation
from pptx.opc.package import Part, _Relationship
from pptx.opc.packuri import PackURI

from manim2pptx import drawn
from manim2pptx.overlay import title_xml
from manim2pptx.writer import NSDECL

from .safe_xml import parse, parse_part

NS = {
    "a": drawn.A,
    "p": drawn.P,
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}
P, A, R = f"{{{NS['p']}}}", f"{{{NS['a']}}}", f"{{{NS['r']}}}"
FOOTER = {"M2P Footer", "M2P Slide Number"}  # the side panel puts these back itself
# parts that belong to the presentation, not to a shape: never copied along with one
NOT_COPIED = {
    "slide",
    "slideLayout",
    "slideMaster",
    "notesSlide",
    "notesMaster",
    "handoutMaster",
    "officeDocument",
    "theme",
}
MAX_COPIED = 1024 * 1024 * 1024  # bytes, unzipped


class DeckChanged(ValueError):
    """The slides are not where the side panel said: the presentation was edited meanwhile."""


# ---------------------------------------------------------------------------------- reading the presentation
@dataclass
class Rel:
    kind: str  # last part of the relationship type: "image", "slide", ...
    type: str
    target: str  # part name, or an address when external
    external: bool


class Deck:
    """The presentation, read part by part (it may be large, and only the animation's slides matter)."""

    def __init__(self, file):
        self.z = zipfile.ZipFile(file)
        self.names = set(self.z.namelist())
        types = parse_part(self.z, "[Content_Types].xml")
        self.defaults = {e.get("Extension", "").lower(): e.get("ContentType") for e in types if e.get("Extension")}
        self.overrides = {e.get("PartName", "").lstrip("/"): e.get("ContentType") for e in types if e.get("PartName")}
        self._rels: dict[str, dict[str, Rel]] = {}
        self.copied = 0
        pres = parse_part(self.z, "ppt/presentation.xml")
        rels = self.rels("ppt/presentation.xml")
        self.slides = [rels[s.get(f"{R}id")].target for s in pres.iter(f"{P}sldId")]
        self.width = int(pres.find("p:sldSz", NS).get("cx"))

    def rels(self, part: str) -> dict[str, Rel]:
        if part not in self._rels:
            folder, name = posixpath.split(part)
            path, out = f"{folder}/_rels/{name}.rels", {}
            for e in parse_part(self.z, path) if path in self.names else ():
                t, ext = e.get("Target") or "", e.get("TargetMode") == "External"
                full = (
                    t if ext else t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(folder, t))
                )
                out[e.get("Id")] = Rel(e.get("Type", "").rsplit("/", 1)[-1], e.get("Type", ""), full, ext)
            self._rels[part] = out
        return self._rels[part]

    def related(self, part: str, kind: str) -> str | None:
        return next((r.target for r in self.rels(part).values() if r.kind == kind and r.target in self.names), None)

    def xml(self, part: str):
        return parse_part(self.z, part)

    def data(self, part: str) -> bytes:
        self.copied += self.z.getinfo(part).file_size
        if self.copied > MAX_COPIED:
            raise ValueError("what you added to these slides is too large to carry over")
        return self.z.read(part)

    def content_type(self, part: str) -> str:
        return (
            self.overrides.get(part) or self.defaults.get(part.rsplit(".", 1)[-1].lower()) or "application/octet-stream"
        )

    def tags(self, part: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for r in self.rels(part).values():
            if r.kind == "tags" and r.target in self.names:
                out.update({t.get("name", "").upper(): t.get("val", "") for t in self.xml(r.target).iter(f"{P}tag")})
        return out


@dataclass
class Slide:
    """One slide of the animation, old or new, with what decides which slides match."""

    root: object
    tags: dict
    number: int = 0  # its place in the presentation, from 1
    part: str = ""  # old slides: the part's name
    slide: object = None  # new slides: the python-pptx slide
    step: int = 0  # which animation step (play) it belongs to, as an index into the list of steps
    at: float = 1.0  # how far into that step the slide is: 0 its start, 1 its end
    drawn: list = field(default_factory=list)
    added: list = field(default_factory=list)
    layers: dict = field(default_factory=dict)  # new slides: your last shape above each drawn one, "" for the back

    @property
    def tree(self):
        return self.root.find("p:cSld/p:spTree", NS)


def _progress(tags: dict) -> float:
    if tags.get("M2P_ROLE") == "shim":
        return 0.0
    m = re.fullmatch(r"(\d+)/(\d+)", tags.get("M2P_SUB", ""))
    return int(m[1]) / int(m[2]) if m and int(m[2]) else 1.0


def _code_lines(tags: dict) -> list[str]:
    """The code of a code animation, to recognise a step by its line of code."""
    try:
        return gzip.decompress(base64.b64decode(tags.get("M2P_SOURCE_GZ_B64", ""))).decode("utf-8").splitlines()
    except (binascii.Error, OSError, EOFError, UnicodeDecodeError):
        return []


def _steps(slides: list[Slide]) -> list[str]:
    """Number each slide's step and return one key per step: its line of code, or its animations."""
    keys, last, lines = [], None, _code_lines(slides[0].tags)
    for s in slides:
        play = s.tags.get("M2P_PLAY", "-1")
        if play != last or not keys:
            n = int(s.tags["M2P_LINE"]) if s.tags.get("M2P_LINE", "").isdigit() else 0
            line = lines[n - 1].strip() if 0 < n <= len(lines) else f"line {n}" if n else ""
            keys.append("start" if play == "-1" else line or s.tags.get("M2P_ANIMS", ""))
            last = play
        s.step, s.at = len(keys) - 1, _progress(s.tags)
    return keys


def match(old: list[Slide], new: list[Slide]) -> list[int]:
    """For each old slide, the index of the new slide that shows the same moment."""
    ko, kn = _steps(old), _steps(new)
    to: dict[int, int] = {}
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, ko, kn, autojunk=False).get_opcodes():
        for i in range(a0, a1):
            if op == "delete" or b1 == b0:
                to[i] = max(b0 - 1, 0)  # the step is gone: its things go to the end of the step before
            elif a1 - a0 == b1 - b0:
                to[i] = b0 + i - a0
            else:  # rewritten: spread over as many steps as there are now, ends to ends
                to[i] = b0 + round((i - a0) * (b1 - b0 - 1) / max(1, a1 - a0 - 1)) if a1 - a0 > 1 else b1 - 1
    out, floor = [], 0
    for s in old:
        inside = [k for k, n in enumerate(new) if n.step == to[s.step]] or [len(new) - 1]
        gone = ko[s.step] != kn[to[s.step]] and s.step != to[s.step]
        k = inside[-1] if gone else min(inside, key=lambda k: (abs(new[k].at - s.at), -k))
        floor = max(floor, k)  # never backwards
        out.append(floor)
    return out


# ---------------------------------------------------------------------------------- copying between files
class Copier:
    """Copies elements with everything they point to: pictures, media, charts and their workbooks, ink..."""

    def __init__(self, deck: Deck, package, slide_parts: dict[str, Part]):
        self.deck, self.package, self.slide_parts = deck, package, slide_parts
        self.parts: dict[str, Part] = {}
        self.taken = {str(p.partname) for p in package.iter_parts()}

    def _name(self, part: str) -> PackURI:
        folder, name = posixpath.split(part)
        stem, _, ext = name.rpartition(".")
        stem, n = re.sub(r"\d+$", "", stem) or "part", 1
        while f"/{folder}/{stem}{n}.{ext}" in self.taken:
            n += 1
        self.taken.add(f"/{folder}/{stem}{n}.{ext}")
        return PackURI(f"/{folder}/{stem}{n}.{ext}")

    def part(self, name: str) -> Part:
        if name not in self.parts:
            p = Part(self._name(name), self.deck.content_type(name), self.package, self.deck.data(name))
            self.parts[name] = p  # before its own relationships: some point back
            for rid, r in self.deck.rels(name).items():
                if r.external:
                    p.rels._rels[rid] = _Relationship(p.partname.baseURI, rid, r.type, "External", r.target)
                elif r.kind not in NOT_COPIED and r.target in self.deck.names:
                    p.rels._rels[rid] = _Relationship(p.partname.baseURI, rid, r.type, "Internal", self.part(r.target))
        return self.parts[name]

    def relate(self, rid: str, source: str, target: Part) -> str | None:
        """The id, on `target`, of what `rid` means on the old part; None if it can't be kept."""
        r = self.deck.rels(source).get(rid)
        if r is None:
            return None
        if r.external:
            return target.relate_to(r.target, r.type, is_external=True)
        if r.kind == "slide":  # a link to a slide: only to one of the animation's own, which is in the new file
            return target.relate_to(self.slide_parts[r.target], r.type) if r.target in self.slide_parts else None
        if r.kind in NOT_COPIED or r.target not in self.deck.names:
            return None
        return target.relate_to(self.part(r.target), r.type)

    def element(self, el, source: str, target: Part) -> tuple[object, int]:
        """A copy of `el` that works on `target`, and how many links had to go."""
        el, lost = copy.deepcopy(el), 0
        for e in list(el.iter()):
            if not isinstance(e.tag, str):
                continue
            for k in [k for k in e.attrib if k.startswith(R)]:
                rid = e.get(k)
                if not rid:
                    continue  # a link that is an action only ("next slide")
                new = self.relate(rid, source, target)
                if new:
                    e.set(k, new)
                    if k == f"{R}dm":
                        self._smartart(rid, source, target)
                elif etree.QName(e).localname.startswith("hlink") and e.getparent() is not None:
                    e.getparent().remove(e)
                    lost += 1
                    break
                else:
                    del e.attrib[k]
        return el, lost

    def _smartart(self, rid: str, source: str, target: Part):
        """SmartArt data names its drawing by the slide's relationship id, inside the data itself."""
        p = self.part(self.deck.rels(source)[rid].target)
        for old in set(re.findall(rb'relId="([^"]+)"', p.blob)):
            new = self.relate(old.decode(), source, target)
            if new:
                p._blob = p._blob.replace(b'relId="' + old + b'"', b'relId="' + new.encode() + b'"')


def _signature(el, deck: Deck, part: str) -> str:
    """The same for a thing you put on several slides (a logo, a callout), whatever PowerPoint numbered it."""
    el = copy.deepcopy(el)
    rels = deck.rels(part)
    for e in list(el.iter()):
        if not isinstance(e.tag, str):
            continue
        name = etree.QName(e).localname
        if name == "extLst" and e.getparent() is not None:
            e.getparent().remove(e)
        elif name == "cNvPr":
            e.attrib.pop("id", None)
            e.attrib.pop("name", None)
        for k in [k for k in e.attrib if k.startswith(R)]:
            r = rels.get(e.get(k))
            e.set(k, r.target if r else "")
        for k in ("dirty", "err", "lang", "altLang"):
            e.attrib.pop(k, None)
    return hashlib.sha1(etree.tostring(el, method="c14n", exclusive=True), usedforsecurity=False).hexdigest()


def _ids(el) -> list:
    return [e for e in el.iter() if isinstance(e.tag, str) and etree.QName(e).localname == "cNvPr"]


# ---------------------------------------------------------------------------------- animations you added
def _targets(el) -> set[int]:
    return {int(t.get("spid")) for t in el.iter(f"{P}spTgt") if (t.get("spid") or "").isdigit()}


def _main(root):
    """(root node's children, main sequence's node) of a slide's timing."""
    top = root.find("p:timing/p:tnLst/p:par/p:cTn", NS)
    if top is None:
        return None, None
    main = next((c for c in top.iterfind("p:childTnLst/p:seq/p:cTn", NS) if c.get("nodeType") == "mainSeq"), None)
    return top, main


_SEQ = (
    '<p:seq concurrent="1" nextAc="seek"><p:cTn id="{0}" dur="indefinite" nodeType="mainSeq"><p:childTnLst/></p:cTn>'
    '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
    '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst></p:seq>'
)
# a group that starts with the slide, for effects that ran together with the drawing and have none to join now
_WITH_SLIDE = (
    '<p:par><p:cTn id="{0}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/><p:cond evt="onBegin" delay="0">'
    '<p:tn val="{2}"/></p:cond></p:stCondLst><p:childTnLst><p:par><p:cTn id="{1}" fill="hold"><p:stCondLst>'
    '<p:cond delay="0"/></p:stCondLst><p:childTnLst/></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
)


def _xml(text: str, *args):
    return etree.fromstring(f"<x {NSDECL}>{text.format(*args)}</x>")[0]


def carry_timing(old_root, new_root, ids: dict[int, int]):
    """Move the effects on your shapes (`ids`: old shape id -> new) into the new slide's timeline: your click
    steps follow the drawing's, and effects that ran with the drawing still do."""
    old_top, old_main = _main(old_root)
    if old_top is None or not ids:
        return
    mine = set(ids)
    steps, joined, others = [], [], []
    for child in old_top.find("p:childTnLst", NS):
        c = child.find("p:cTn", NS)
        if c is not None and c is old_main:
            for step in old_main.find("p:childTnLst", NS) if old_main.find("p:childTnLst", NS) is not None else ():
                t = _targets(step)
                if t and t <= mine:
                    steps.append(step)
                elif t & mine:
                    joined += [
                        e.getparent()
                        for e in step.iter(f"{P}cTn")
                        if e.get("presetClass") and _targets(e) and _targets(e) <= mine
                    ]
        elif (
            _targets(child) and _targets(child) <= mine
        ):  # sound and video players, effects started by a click on a shape
            others.append(child)
    if not (steps or joined or others):
        return

    timing = new_root.find("p:timing", NS)
    if timing is None:
        timing = _xml(
            '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst/>'
            "</p:cTn></p:par></p:tnLst></p:timing>"
        )
        ext = new_root.find("p:extLst", NS)
        new_root.append(timing) if ext is None else ext.addprevious(timing)
    used = [int(c.get("id")) for c in timing.iter(f"{P}cTn") if (c.get("id") or "").isdigit()]
    counter = iter(range(max(used, default=0) + 1, 10**9))
    top, main = _main(new_root)
    if main is None and (steps or joined):
        top.find("p:childTnLst", NS).insert(0, _xml(_SEQ, next(counter)))
        top, main = _main(new_root)
    nodes = {old_top.get("id"): top.get("id")}
    if main is not None and old_main is not None:
        nodes[old_main.get("id")] = main.get("id")

    def moved(el):
        el = copy.deepcopy(el)
        for c in el.iter(f"{P}cTn"):
            nodes[c.get("id")] = str(next(counter))
            c.set("id", nodes[c.get("id")])
        for t in el.iter(f"{P}spTgt"):
            if (t.get("spid") or "").isdigit() and int(t.get("spid")) in ids:
                t.set("spid", str(ids[int(t.get("spid"))]))
        return el

    fresh = []
    if joined:
        first = main.find("p:childTnLst/p:par", NS)
        if first is None:
            first = _xml(_WITH_SLIDE, next(counter), next(counter), main.get("id"))
            main.find("p:childTnLst", NS).append(first)
        inner = first.find("p:cTn/p:childTnLst/p:par/p:cTn/p:childTnLst", NS)
        for e in joined:
            fresh.append(moved(e))
            inner.append(fresh[-1])
            if fresh[-1].find("p:cTn", NS).get("nodeType") == "clickEffect":
                fresh[-1].find("p:cTn", NS).set("nodeType", "withEffect")
    for e in steps:
        fresh.append(moved(e))
        main.find("p:childTnLst", NS).append(fresh[-1])
    for e in others:
        fresh.append(moved(e))
        top.find("p:childTnLst", NS).append(fresh[-1])
    for el in fresh:  # "after that effect" conditions point at nodes by id
        for t in el.iter(f"{P}tn"):
            t.set("val", nodes.get(t.get("val"), t.get("val")))

    builds = [
        b
        for b in old_root.iterfind("p:timing/p:bldLst/*", NS)
        if (b.get("spid") or "0").isdigit() and int(b.get("spid") or 0) in ids
    ]
    if builds:
        lst = timing.find("p:bldLst", NS)
        if lst is None:
            lst = etree.Element(f"{P}bldLst")
            timing.find("p:tnLst", NS).addnext(lst)
        for b in builds:
            b = copy.deepcopy(b)
            b.set("spid", str(ids[int(b.get("spid"))]))
            lst.append(b)


# ---------------------------------------------------------------------------------- titles and notes
def _text(el) -> str:
    return "\n".join("".join(t.text or "" for t in p.iter(f"{A}t")) for p in el.iter(f"{A}p")) if el is not None else ""


def _run_look(r) -> tuple:
    pr = r.find("a:rPr", NS)
    if pr is None:
        return ()
    fill = pr.find("a:solidFill/*", NS)
    font = pr.find("a:latin", NS)
    flags = tuple(pr.get(k) if pr.get(k) not in ("0", "none", None) else "" for k in ("sz", "b", "i", "u"))
    return (*flags, None if fill is None else fill.get("val"), None if font is None else font.get("typeface"))


def carry_title(old_title, new_title, expected, resized: bool, copier: Copier, source: str, target: Part) -> bool:
    """Your edits to a title on the slide: its words, their formatting, its place. `expected` is the title as
    the old build made it. Words that still had the build's look take the new one. When the slides were
    resized, PowerPoint changed the title's size and place itself, so those say nothing."""
    changed = False

    def look_of(r):
        return _run_look(r)[resized:]  # the size comes first

    looks = {look_of(r) for r in expected.iter(f"{A}r")}
    if _text(old_title) != _text(expected) or any(look_of(r) not in looks for r in old_title.iter(f"{A}r")):
        body, look = new_title.find("p:txBody", NS), new_title.find(".//a:rPr", NS)
        for p in body.findall("a:p", NS):
            body.remove(p)
        for p in old_title.find("p:txBody", NS).findall("a:p", NS):
            p, _ = copier.element(p, source, target)
            for r in p.iter(f"{A}r"):
                if look_of(r) in looks:
                    link = r.find("a:rPr/a:hlinkClick", NS)
                    r.replace(r.find("a:rPr", NS), copy.deepcopy(look))
                    if link is not None:
                        r.find("a:rPr", NS).append(link)
            body.append(p)
        changed = True
    x, want = old_title.find("p:spPr/a:xfrm", NS), expected.find("p:spPr/a:xfrm", NS)
    if not resized and x is not None and [dict(e.attrib) for e in x.iter()] != [dict(e.attrib) for e in want.iter()]:
        spot = new_title.find("p:spPr/a:xfrm", NS)
        spot.getparent().replace(spot, copy.deepcopy(x))
        changed = True
    return changed


def _notes_body(root):
    for sp in root.iter(f"{P}sp"):
        ph = sp.find("p:nvSpPr/p:nvPr/p:ph", NS)
        if ph is not None and ph.get("type") == "body":
            return sp.find("p:txBody", NS)
    return None


def _json(text: str | None) -> dict:
    try:
        v = json.loads(text or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


# ---------------------------------------------------------------------------------- the whole thing
def _placeholder_box(deck: Deck, part: str, ph):
    """Where a placeholder of yours sits when only its layout or master says so."""
    layout = deck.related(part, "slideLayout")
    for p in (layout, layout and deck.related(layout, "slideMaster")):
        for sp in deck.xml(p).iter(f"{P}sp") if p else ():
            q = sp.find("p:nvSpPr/p:nvPr/p:ph", NS)
            same = q is not None and (q.get("idx"), q.get("type")) == (ph.get("idx"), ph.get("type"))
            if same or (q is not None and ph.get("type") and q.get("type") == ph.get("type")):
                x = sp.find("p:spPr/a:xfrm", NS)
                if x is not None:
                    return x
    return None


def _plain(el, deck: Deck, part: str, has_title: bool):
    """Placeholders you added need a layout that knows them; the new slides have a title-only one. Theirs is
    written out, so they stay where they were. None for an empty one ("Click to add text")."""
    ph = el.find("p:nvSpPr/p:nvPr/p:ph", NS)
    if ph is None or ph.get("type") in ("dt", "ftr", "sldNum"):
        return el
    if not _text(el).strip() and el.find("p:spPr/a:blipFill", NS) is None:
        return None
    el = copy.deepcopy(el)
    ph, spr = el.find("p:nvSpPr/p:nvPr/p:ph", NS), el.find("p:spPr", NS)
    box = _placeholder_box(deck, part, ph)
    if spr.find("a:xfrm", NS) is None and box is not None:
        spr.insert(0, copy.deepcopy(box))
    if spr.find("a:prstGeom", NS) is None and spr.find("a:custGeom", NS) is None and spr.find("a:xfrm", NS) is not None:
        spr.find("a:xfrm", NS).addnext(
            etree.fromstring(f'<a:prstGeom xmlns:a="{NS["a"]}" prst="rect"><a:avLst/></a:prstGeom>')
        )
    if has_title or ph.get("type") not in ("title", "ctrTitle"):
        ph.getparent().remove(ph)
    return el


def keep(deck_file, numbers: list[int], uid: str, new_pptx: bytes, notes_for=None) -> tuple[bytes, dict]:
    """Put what you added to the slides `numbers` (from 0, in deck order) of the presentation onto the slides of
    `new_pptx`. Returns the new file and a report:
      kept: {"shapes", "notes", "titles", "other"}: how many of each;
      lost: [{"slide": number from 1, "what": text}]: what a rebuild can't keep;
      groups: [{"after": index into numbers, "slides": ids}] when slides of yours sit between the animation's:
              which of the new slides go after which old one, so yours stay where they are.
    `notes_for(tags)` gives the notes the old build wrote, for slides made before 1.1."""
    deck = Deck(deck_file)
    if not numbers or any(not 0 <= n < len(deck.slides) for n in numbers):
        raise DeckChanged("the presentation changed while the slides were being built")
    old = []
    for n in sorted(numbers):
        part = deck.slides[n]
        s = Slide(root=deck.xml(part), tags=deck.tags(part), number=n + 1, part=part)
        if s.tags.get("M2P_SCENE_UID") != uid:
            raise DeckChanged("the presentation changed while the slides were being built")
        s.drawn, s.added = drawn.split(s.tree, s.tags)
        old.append(s)
    prs = Presentation(io.BytesIO(new_pptx))
    new = []
    for i, sl in enumerate(prs.slides):
        tags = {}
        for r in sl.part.rels.values():
            if r.reltype.endswith("/tags"):
                tags = {t.get("name"): t.get("val") for t in parse(r.target_part.blob).iter(f"{P}tag")}
        new.append(Slide(root=sl._element, tags=tags, number=i + 1, slide=sl))
    to = match(old, new)
    copier = Copier(deck, prs.part.package, {s.part: new[k].slide.part for s, k in zip(old, to, strict=True)})

    first, meta = old[0].tags, new[0].tags
    old_values, new_values = _json(first.get("M2P_VALUES") or first.get("M2P_PARAMS")), _json(meta.get("M2P_VALUES"))
    old_theme = _json(first.get("M2P_THEME"))
    kept, lost = {"shapes": 0, "notes": 0, "titles": 0, "other": 0}, []
    resized = _json(first.get("M2P_OPTIONS")).get("slide_width_emu") not in (None, deck.width)

    def reach(i: int, sig: str, sigs: list[set]) -> list[int]:
        """The new slides a thing on old slide i goes to: its match, and, when the next (or, at the ends, the
        neighbouring) old slide has the same thing, every new slide in between, so it never blinks off."""
        more = i + 1 < len(old) and sig in sigs[i + 1]
        before = i > 0 and sig in sigs[i - 1]
        a, b = to[i], to[i + 1] if more else to[i] + 1
        if more and b == a:
            return []  # the next slide brings it to the same place
        if i == 0 and more:
            a = 0
        if i == len(old) - 1 and before:
            b = len(new)
        return list(range(a, max(b, a + 1)))

    # -- shapes, with their files and animations
    sigs = [{_signature(el, deck, s.part) for el in s.added} for s in old]
    for i, s in enumerate(old):
        links, homes = 0, {}
        for el in s.added:
            if drawn.shape_id(el)[1] in FOOTER:
                continue
            for k in reach(i, _signature(el, deck, s.part), sigs):
                n = new[k]
                has_title = any(drawn.shape_id(e)[1] == drawn.TITLE for e in n.tree)
                mine = _plain(el, deck, s.part, has_title)
                if mine is None:
                    continue
                moved, gone = copier.element(mine, s.part, n.slide.part)
                links += gone if k == to[i] else 0
                ids = homes.setdefault(k, {})
                nxt = max([int(e.get("id") or 0) for e in _ids(n.tree) if int(e.get("id") or 0) < 2_000_000], default=1)
                for e in _ids(moved):
                    was = int(e.get("id") or 0)
                    if was not in ids:
                        nxt += 1
                        ids[was] = nxt
                    e.set("id", str(ids[was]))
                _place(moved, el, s, n)
                kept["shapes"] += k == to[i]
        for k, ids in homes.items():
            _reconnect(new[k], s, ids)
            if k == to[i]:
                carry_timing(s.root, new[k].root, ids)
        if links:
            lost.append({"slide": s.number, "what": "links to other slides"})

    # -- titles edited on the slide (a title changed in the form wins)
    title = str(old_values.get("title") or "").strip()
    if title and title == str(new_values.get("title") or "").strip():
        from m2p_presets.core import Theme

        th = Theme.from_dict(old_theme)
        built = etree.fromstring(f"<x {NSDECL}>{title_xml(deck.width, title, color=th.text, font=th.title_font)}</x>")[
            0
        ]
        for s, k in zip(old, to, strict=True):
            a = next((e for e in s.drawn if drawn.shape_id(e)[1] == drawn.TITLE), None)
            b = next((e for e in new[k].tree if drawn.shape_id(e)[1] == drawn.TITLE), None)
            if a is not None and b is not None:
                kept["titles"] += carry_title(a, b, built, resized, copier, s.part, new[k].slide.part)

    # -- speaker notes you wrote or cleared
    texts, bodies = [], []
    for s in old:
        part = deck.related(s.part, "notesSlide")
        body = _notes_body(deck.xml(part)) if part else None
        bodies.append((part, body))
        texts.append(_text(body))
    wrote = None if first.get("M2P_NOTES") or not notes_for else notes_for(first)
    marks = [s.tags.get("M2P_NOTES") or (drawn.text_mark(wrote) if wrote is not None else "") for s in old]
    if not any(marks):  # an old deck whose notes can't be told apart: the text most slides share is the build's
        marks = [drawn.text_mark(max(texts, key=texts.count))] * len(old)
    yours = [drawn.text_mark(t) != m for t, m in zip(texts, marks, strict=True)]
    written: dict[int, list[str]] = {}
    notes_sigs = [{t} if y else set() for t, y in zip(texts, yours, strict=True)]
    for i in range(len(old)):
        for k in reach(i, texts[i], notes_sigs) if yours[i] else ():
            frame = new[k].slide.notes_slide.notes_text_frame._txBody
            if k not in written:
                written[k] = []
                for p in frame.findall("a:p", NS):
                    frame.remove(p)
            if texts[i] not in written[k] and bodies[i][1] is not None:
                written[k].append(texts[i])
                for p in bodies[i][1].findall("a:p", NS):
                    frame.append(copier.element(p, bodies[i][0], new[k].slide.notes_slide.part)[0])
            if frame.find("a:p", NS) is None:
                frame.append(etree.fromstring(f'<a:p xmlns:a="{NS["a"]}"/>'))
        kept["notes"] += yours[i]

    # -- the slide itself: background, hidden, other add-ins' tags; and what can't be kept
    for s, k in zip(old, to, strict=True):
        n = new[k]
        bg = s.root.find("p:cSld/p:bg", NS)
        if s.tags.get("M2P_BG") and bg is not None:
            fill = bg.find("p:bgPr/a:solidFill/a:srgbClr", NS)
            if fill is None or fill.get("val") != s.tags["M2P_BG"]:
                moved, _ = copier.element(bg, s.part, n.slide.part)
                n.root.find("p:cSld", NS).replace(n.root.find("p:cSld/p:bg", NS), moved)
                kept["other"] += 1
        if s.root.get("show") == "0" and n.root.get("show") != "0":
            n.root.set("show", "0")
            kept["other"] += 1
        if s.tags.get("M2P_TRANSITION") not in (None, drawn.transition_mark(s.root)):
            mine, theirs = drawn.transition(s.root), drawn.transition(n.root)
            if theirs is not None:
                n.root.remove(theirs)
            if mine is not None:
                n.root.find("p:clrMapOvr", NS).addnext(copier.element(mine, s.part, n.slide.part)[0])
            kept["other"] += 1
        _other_tags(s, n)
        if s.tags.get("M2P_DRAWN") and not resized and drawn.fingerprint(s.drawn) != s.tags["M2P_DRAWN"]:
            lost.append({"slide": s.number, "what": "changes to the drawn shapes"})
        elif s.tags.get("M2P_EFFECTS"):  # (deleting a drawn shape takes its effects along: said once)
            ids = drawn.in_ranges(s.tags.get("M2P_IDS", ""))
            if drawn.effects_mark(s.root, ids) != s.tags["M2P_EFFECTS"]:
                lost.append({"slide": s.number, "what": "changes to the drawn shapes' effects"})
        if any(r.kind == "comments" for r in deck.rels(s.part).values()):
            lost.append({"slide": s.number, "what": "comments"})

    ids = [f"{sid.get('id')}#" for sid in prs.part._element.iter(f"{P}sldId")]
    groups, start = [], 0
    for i, s in enumerate(old):
        gap = i + 1 < len(old) and old[i + 1].number != s.number + 1
        end = len(new) if i + 1 == len(old) else to[i] + 1 if gap else start
        if end > start:
            groups.append({"after": i, "slides": ids[start:end]})
            start = end
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue(), {"kept": kept, "lost": lost, "groups": groups if len(groups) > 1 else []}


def _place(moved, el, s: Slide, n: Slide):
    """Keep the order of layers: behind the drawing, in front of it, or just above the shape it was above."""
    order = drawn.shapes(s.tree)
    own = [e for e in order if e in s.drawn]
    below = next((e for e in reversed(order[: order.index(el)]) if e in s.drawn), None)
    name = "" if below is None else drawn.shape_id(below)[1]
    spot = n.layers.get(name)
    if spot is None and below is None:  # sent to the back
        spot = n.tree.find("p:grpSpPr", NS)
    elif spot is None and below is not own[-1] and name.startswith("!!"):
        spot = next((e for e in n.tree if drawn.shape_id(e)[1] == name), None)
    if spot is not None:
        spot.addnext(moved)
        n.layers[name] = moved
        return
    ext = n.tree.find("p:extLst", NS)
    n.tree.append(moved) if ext is None else ext.addprevious(moved)


def _reconnect(n: Slide, s: Slide, ids: dict[int, int]):
    """Connectors glued to shapes: to yours by their new ids, to drawn ones by name."""
    names = dict(map(drawn.shape_id, s.drawn))
    here = {name: i for i, name in map(drawn.shape_id, drawn.shapes(n.tree))}
    fresh = set(ids.values())
    for c in n.tree.iter(f"{P}cNvCxnSpPr"):
        own = c.getparent().find("p:cNvPr", NS)
        if int(own.get("id") or 0) not in fresh:
            continue
        for end in list(c.iterfind("a:stCxn", NS)) + list(c.iterfind("a:endCxn", NS)):
            was = int(end.get("id") or 0)
            now = ids.get(was) or here.get(names.get(was, ""))
            end.set("id", str(now)) if now else c.remove(end)


def _other_tags(s: Slide, n: Slide):
    extra = {k: v for k, v in s.tags.items() if not k.startswith("M2P_") and k not in n.tags}
    if not extra:
        return
    for r in n.slide.part.rels.values():
        if r.reltype.endswith("/tags"):
            root = parse(r.target_part.blob)
            for k, v in extra.items():
                etree.SubElement(root, f"{P}tag", name=k, val=v)
            r.target_part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            n.tags.update(extra)
            return
