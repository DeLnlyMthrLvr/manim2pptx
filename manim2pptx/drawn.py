"""Telling the shapes this compiler drew from the ones you added to a slide.

PowerPoint keeps a shape's id, name, box and colours exactly as written when slides are inserted and saved
(checked against decks saved by PowerPoint for Mac), so a slide can carry small tags: the ids of the
shapes drawn on it, and marks of how they looked and moved. A rebuild uses them to carry your own shapes over
and to notice what you changed about the drawn ones."""

from __future__ import annotations

import hashlib
import re

from lxml import etree

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
TITLE = "!!m2p_title"

# every name the compiler and the overlay give a shape
OWN_NAME = re.compile(
    r"!!m2p_(title|rule|label|section)|!!m\d+(_bg)?|m\d+@(open|outline|fade|\d+)|m2p (frame|write|draw) \d+ \(\d+ ms\)"
)


def shape_id(el) -> tuple[int, str]:
    """(id, name) of a shape, group, picture, connector, or a choice of them (mc:AlternateContent)."""
    for c in el.iter():
        if isinstance(c.tag, str) and etree.QName(c).localname == "cNvPr":
            return int(c.get("id") or 0), c.get("name") or ""
    return 0, ""


def shapes(sptree) -> list:
    """The shapes directly on a slide (without the tree's own properties and extensions)."""
    skip = {f"{{{P}}}nvGrpSpPr", f"{{{P}}}grpSpPr", f"{{{P}}}extLst"}
    return [el for el in sptree if isinstance(el.tag, str) and el.tag not in skip]


def _look(el) -> str:
    """What you can change about a drawn shape: place, size, turn, colours and line widths, inside groups too."""
    out = []
    for c in el.iter(f"{{{P}}}cNvPr", f"{{{A}}}off", f"{{{A}}}ext", f"{{{A}}}xfrm", f"{{{A}}}srgbClr", f"{{{A}}}ln"):
        n = etree.QName(c).localname
        if n == "ext" and c.get("cx") is None:
            continue  # an extension element, not a size
        keys = {"cNvPr": ("id",), "off": ("x", "y"), "ext": ("cx", "cy"), "xfrm": ("rot", "flipH", "flipV")}
        out.append(n + ",".join(c.get(k) or "" for k in keys.get(n, ("val", "w"))))
    return ";".join(out)


def fingerprint(own: list) -> str:
    """Changes when a drawn shape is moved, resized, recoloured or deleted. The title is left out: it is
    yours to edit, and a rebuild keeps what you wrote."""
    parts = sorted((shape_id(el), _look(el)) for el in own if shape_id(el)[1] != TITLE)
    return _mark(parts)


def _mark(what) -> str:
    return hashlib.sha1(repr(what).encode(), usedforsecurity=False).hexdigest()[:12]


def transition(slide):
    """A slide's transition: the element itself, or the choice of them (mc:AlternateContent) around it."""
    return next((el for el in slide if el.tag == f"{{{P}}}transition" or _find(el, "transition") is not None), None)


def _find(el, name: str):
    """The first `name` element in a choice of them; other elements hold none."""
    choice = isinstance(el.tag, str) and etree.QName(el).localname == "AlternateContent"
    return next(el.iter(f"{{{P}}}{name}"), None) if choice else None


def transition_mark(slide) -> str:
    """Which transition, how long, and what brings the next slide."""
    el = transition(slide)
    if el is None:
        return _mark(None)
    t = el if el.tag == f"{{{P}}}transition" else _find(el, "transition")
    kind = [(etree.QName(c).localname, sorted(c.items())) for c in t if isinstance(c.tag, str)]
    return _mark((sorted(t.items()), kind))


def effects_mark(slide, ids: set[int]) -> str:
    """The effects on the shapes with these ids: which, when they start and how long they take."""
    out = []
    for c in slide.iter(f"{{{P}}}cTn"):
        if c.get("presetID"):
            on = sorted({t.get("spid") for t in c.iter(f"{{{P}}}spTgt") if int(t.get("spid") or 0) in ids})
            delays = [d.get("delay") for d in c.iterfind(f"{{{P}}}stCondLst/{{{P}}}cond")]
            if on:
                out.append((c.get("presetID"), c.get("presetClass"), delays, on, [x.get("dur") for x in c.iter(c.tag)]))
    return _mark(out)


def text_mark(text: str) -> str:
    """A short mark of a text (speaker notes), to see later whether it was edited; spacing doesn't count."""
    return _mark(" ".join(text.split()))


def ranges(ids) -> str:
    """[2, 3, 4, 9] -> "2-4,9"."""
    out, ids = [], sorted(set(ids))
    for i in ids:
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def in_ranges(text: str) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\d{1,9})(?:-(\d{1,9}))?", part)
        if m:
            a, b = int(m[1]), int(m[2] or m[1])
            out.update(range(a, min(b, a + 100_000) + 1))
    return out


def tags_for(slide) -> dict[str, str]:
    """The marks of a freshly compiled slide."""
    own = shapes(next(slide.iter(f"{{{P}}}spTree")))
    ids = {shape_id(el)[0] for el in own}
    return {
        "M2P_IDS": ranges(ids),
        "M2P_DRAWN": fingerprint(own),
        "M2P_EFFECTS": effects_mark(slide, ids),
        "M2P_TRANSITION": transition_mark(slide),
    }


def split(sptree, tags: dict) -> tuple[list, list]:
    """(drawn, added): the shapes on a slide that the compiler drew, and the rest. Slides made before 1.1 have
    no id list; there the names decide, and a second shape with the name of a drawn one is a copy you made."""
    ids = in_ranges(tags["M2P_IDS"]) if tags.get("M2P_IDS") else None
    drawn, added, seen = [], [], set()
    for el in shapes(sptree):
        i, name = shape_id(el)
        own = bool(OWN_NAME.fullmatch(name)) and (
            i in ids if ids is not None else not (name in seen and name[:2] == "!!")
        )
        seen.add(name)
        (drawn if own else added).append(el)
    return drawn, added
