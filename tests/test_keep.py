"""A rebuild keeps what you added to an animation's slides (m2p_helper/keep.py)."""

import base64
import io
import sys
import zipfile
from pathlib import Path

import pytest
from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from validate import validate  # noqa: E402

from m2p_helper import engine  # noqa: E402
from m2p_helper.keep import NS, DeckChanged, _xml, keep  # noqa: E402
from manim2pptx import drawn  # noqa: E402

P = f"{{{NS['p']}}}"
VALUES = {"title": "Area scale"}


def build(preset="determinant", values=VALUES, theme="light", **options) -> bytes:
    spec = {"kind": "preset", "preset": preset, "values": values, "theme": {"name": theme}, "options": options}
    return base64.b64decode(engine.run(spec, lambda *a: None)["pptx_b64"])


@pytest.fixture(scope="module")
def det():
    return build()


def tags(slide) -> dict:
    part = next(r.target_part for r in slide.part.rels.values() if r.reltype.endswith("/tags"))
    return {t.get("name"): t.get("val") for t in etree.fromstring(part.blob)}


def rebuild(prs, new: bytes, numbers=None, notes_for=None):
    f = io.BytesIO()
    prs.save(f)
    numbers = list(range(len(prs.slides))) if numbers is None else numbers
    data, report = keep(f, numbers, tags(prs.slides[numbers[0]])["M2P_SCENE_UID"], new, notes_for)
    out = Presentation(io.BytesIO(data))
    path = Path(engine.tempfile.mkdtemp()) / "kept.pptx"
    path.write_bytes(data)
    assert validate(str(path))[1] == []
    names = zipfile.ZipFile(path).namelist()
    assert len(names) == len(set(names))
    for s in out.slides:  # every id once per slide, and everything animated exists
        ids = [int(e.get("id")) for e in s._element.iter(f"{P}cNvPr")]
        assert len(ids) == len(set(ids))
        assert {int(t.get("spid")) for t in s._element.iter(f"{P}spTgt")} <= set(ids)
        nodes = [e.get("id") for e in s._element.iter(f"{P}cTn")]
        assert len(nodes) == len(set(nodes))
    return out, report


def note(slide, text, at=(1, 6)):
    box = slide.shapes.add_textbox(Inches(at[0]), Inches(at[1]), Inches(3), Inches(0.5))
    box.text_frame.text = text
    return box


def texts(slide) -> list[str]:
    return [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text]


def picture(color="red") -> io.BytesIO:
    f = io.BytesIO()
    Image.new("RGB", (20, 10), color).save(f, "PNG")
    f.seek(0)
    return f


def test_nothing_added_nothing_changes(det):
    out, report = rebuild(Presentation(io.BytesIO(det)), build(values={**VALUES, "matrix": [1, 2, 0, 1]}))
    assert report == {"kept": {"shapes": 0, "notes": 0, "titles": 0, "other": 0}, "lost": [], "groups": []}
    assert all(not drawn.split(s.shapes._spTree, tags(s))[1] for s in out.slides)


def test_shapes_with_their_files(det):
    prs = Presentation(io.BytesIO(det))
    s = prs.slides[4]
    note(s, "Look here")
    s.shapes.add_picture(picture(), Inches(1), Inches(1))
    s.shapes.add_table(2, 2, Inches(8), Inches(5), Inches(3), Inches(1)).table.cell(0, 0).text = "cell"
    data = CategoryChartData()
    data.categories = ["a", "b"]
    data.add_series("s", (1, 2))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(8), Inches(1), Inches(3), Inches(2), data)
    out, report = rebuild(prs, build(values={**VALUES, "matrix": [1, 2, 0, 1]}))
    n = out.slides[4]
    assert report["kept"]["shapes"] == 4 and report["lost"] == []
    assert "Look here" in texts(n)
    assert next(sh for sh in n.shapes if sh.shape_type == 13).image.size == (20, 10)
    assert next(sh for sh in n.shapes if sh.has_table).table.cell(0, 0).text == "cell"
    chart = next(sh for sh in n.shapes if sh.has_chart).chart
    assert list(chart.plots[0].series[0].values) == [1, 2]
    assert chart.part.chart_workbook.xlsx_part.blob[:2] == b"PK"  # still editable in Excel
    assert all("Look here" not in texts(out.slides[i]) for i in (0, 1, 2, 3, 5, 6))


def test_links_and_connectors(det):
    prs = Presentation(io.BytesIO(det))
    own = prs.slides.add_slide(prs.slide_layouts[6])  # a slide of yours after the animation
    s = prs.slides[3]
    web, near, far = note(s, "web"), note(s, "near"), note(s, "far")
    web.text_frame.paragraphs[0].runs[0].hyperlink.address = "https://example.org/a?b=1&c=2"
    near.click_action.target_slide = prs.slides[6]
    far.click_action.target_slide = own
    line = s.shapes.add_connector(1, 0, 0, 10, 10)
    line.begin_connect(web, 0)
    glued = etree.SubElement(line._element.find(".//p:cNvCxnSpPr", NS), f"{{{NS['a']}}}endCxn", id="5", idx="0")
    name5 = dict(map(drawn.shape_id, drawn.shapes(s.shapes._spTree)))[5]
    out, report = rebuild(prs, build(), numbers=list(range(7)))
    n = out.slides[3]
    by = {sh.text_frame.text: sh for sh in n.shapes if sh.has_text_frame}
    assert by["web"].text_frame.paragraphs[0].runs[0].hyperlink.address == "https://example.org/a?b=1&c=2"
    assert by["near"].click_action.target_slide.slide_id == out.slides[6].slide_id
    assert by["far"].click_action.target_slide is None  # that slide isn't part of the rebuilt file
    assert report["lost"] == [{"slide": 4, "what": "links to other slides"}]
    c = next(e for e in n._element.iter(f"{P}cNvCxnSpPr") if e.find("a:stCxn", NS) is not None)
    assert int(c.find("a:stCxn", NS).get("id")) == by["web"].shape_id
    end = int(c.find("a:endCxn", NS).get("id"))
    assert dict(map(drawn.shape_id, drawn.shapes(n.shapes._spTree)))[end] == name5 and glued is not None


CLICK = (
    '<p:par><p:cTn id="{0}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst><p:par>'
    '<p:cTn id="{1}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>{3}</p:childTnLst></p:cTn>'
    "</p:par></p:childTnLst></p:cTn></p:par>"
)
APPEAR = (
    '<p:par><p:cTn id="{0}" presetID="1" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" nodeType="{3}">'
    '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst><p:set><p:cBhvr><p:cTn id="{1}" dur="1" fill="hold">'
    '<p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn><p:tgtEl><p:spTgt spid="{2}"/></p:tgtEl><p:attrNameLst>'
    '<p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
    "</p:childTnLst></p:cTn></p:par>"
)


def test_animations_on_your_shapes(det):
    prs = Presentation(io.BytesIO(det))
    s = prs.slides[1]  # a slide with the drawing's own timeline
    later, along = note(s, "on click"), note(s, "with the drawing")
    main = next(c for c in s._element.iter(f"{P}cTn") if c.get("nodeType") == "mainSeq")
    top = max(int(c.get("id")) for c in s._element.iter(f"{P}cTn"))
    effect = APPEAR.format(top + 3, top + 4, later.shape_id, "clickEffect")
    main.find("p:childTnLst", NS).append(_xml(CLICK.replace("{3}", effect), top + 1, top + 2))
    main.find("p:childTnLst/p:par/p:cTn/p:childTnLst/p:par/p:cTn/p:childTnLst", NS).append(
        _xml(APPEAR, top + 5, top + 6, along.shape_id, "withEffect")
    )
    builds = s._element.find("p:timing/p:bldLst", NS)
    for sh in (later, along):
        etree.SubElement(builds, f"{P}bldP", spid=str(sh.shape_id), grpId="0")
    out, _ = rebuild(prs, build(values={**VALUES, "matrix": [1, 2, 0, 1]}))
    n = out.slides[1]
    ids = {sh.text_frame.text: str(sh.shape_id) for sh in n.shapes if sh.has_text_frame}
    main = next(c for c in n._element.iter(f"{P}cTn") if c.get("nodeType") == "mainSeq")
    steps = main.findall("p:childTnLst/p:par", NS)
    assert len(steps) == 2  # the drawing plays with the slide, then one click for yours
    assert [t.get("spid") for t in steps[1].iter(f"{P}spTgt")] == [ids["on click"]]
    assert ids["with the drawing"] in [t.get("spid") for t in steps[0].iter(f"{P}spTgt")]
    built = [b.get("spid") for b in n._element.iter(f"{P}bldP")]
    assert ids["on click"] in built and ids["with the drawing"] in built


def test_animation_on_a_slide_the_build_does_not_animate(det):
    prs = Presentation(io.BytesIO(det))
    s = prs.slides[6]
    box = note(s, "last")
    assert s._element.find("p:timing", NS) is None
    effect = APPEAR.format(5, 6, box.shape_id, "clickEffect")
    s._element.append(
        _xml(
            '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
            '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
            + CLICK.format(3, 4, 0, effect)
            + "</p:childTnLst></p:cTn></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>"
        )
    )
    n = rebuild(prs, build())[0].slides[6]
    ids = {sh.text_frame.text: str(sh.shape_id) for sh in n.shapes if sh.has_text_frame}
    assert [t.get("spid") for t in n._element.iter(f"{P}spTgt")] == [ids["last"]]


def test_titles_are_real_and_edits_stay(det):
    prs = Presentation(io.BytesIO(det))
    assert all(s.shapes.title is not None and s.shapes.title.text_frame.text == "Area scale" for s in prs.slides)
    prs.slides[0].shapes.title.text_frame.paragraphs[0].runs[0].text = "What a determinant is"
    prs.slides[2].shapes.title.left += 500_000
    # same title in the form, another palette: your words, the new colours
    out, report = rebuild(prs, build(theme="dark"))
    assert out.slides[0].shapes.title.text_frame.text == "What a determinant is"
    run = out.slides[0].shapes.title.text_frame.paragraphs[0].runs[0]
    assert str(run.font.color.rgb) == "ECEFF4"
    assert out.slides[1].shapes.title.text_frame.text == "Area scale"
    assert out.slides[2].shapes.title.left == prs.slides[2].shapes.title.left
    assert report["kept"]["titles"] == 2
    # a title changed in the form wins
    out, _ = rebuild(prs, build(values={"title": "New"}))
    assert {s.shapes.title.text_frame.text for s in out.slides} == {"New"}


def test_a_resized_presentation(det):
    """PowerPoint scales what is on the slides when their size changes: that isn't an edit of yours."""
    prs = Presentation(io.BytesIO(det))
    prs.slide_width = prs.slide_width * 3 // 4
    for s in prs.slides:
        t = s.shapes.title
        t.left, t.width = t.left * 3 // 4, t.width * 3 // 4
        t.text_frame.paragraphs[0].runs[0].font.size = Pt(21)
    prs.slides[1].shapes.title.text_frame.paragraphs[0].runs[0].text = "Mine"
    out, report = rebuild(prs, build(slide_w=9_144_000))
    assert report["kept"]["titles"] == 1 and report["lost"] == []
    assert [s.shapes.title.text_frame.text for s in out.slides][:3] == ["Area scale", "Mine", "Area scale"]


def test_notes_you_wrote(det):
    prs = Presentation(io.BytesIO(det))
    prs.slides[1].notes_slide.notes_text_frame.text = "Pause here.\nAsk for questions."
    prs.slides[2].notes_slide.notes_text_frame.text = ""  # cleared
    out, report = rebuild(prs, build(values={**VALUES, "matrix": [1, 2, 0, 1]}))
    said = [s.notes_slide.notes_text_frame.text for s in out.slides]
    assert said[1] == "Pause here.\nAsk for questions." and said[2] == ""
    assert said[0] == said[3] != "" and report["kept"]["notes"] == 2


def test_when_the_number_of_slides_changes():
    few = Presentation(io.BytesIO(build("riemann_sum", {"title": "R", "counts": [4, 8]})))
    more = build("riemann_sum", {"title": "R", "counts": [4, 8, 16, 32]})
    n_few, n_more = len(few.slides), len(Presentation(io.BytesIO(more)).slides)
    assert n_more > n_few
    for s in few.slides:
        s.shapes.add_picture(picture("blue"), 0, 0)  # a logo on every slide
    note(few.slides[1], "axes")
    note(few.slides[n_few - 1], "end")
    out, report = rebuild(few, more)
    logos = [sum(sh.shape_type == 13 for sh in s.shapes) for s in out.slides]
    assert logos == [1] * n_more  # also on the new slides, once each
    assert [i for i, s in enumerate(out.slides) if "axes" in texts(s)] == [1]
    assert sum("end" in texts(s) for s in out.slides) == 1
    assert report["kept"]["shapes"] == n_few + 2
    assert sum(n.startswith("ppt/media/") for n in zipfile.ZipFile(_bytes(out)).namelist()) == 1  # stored once
    # and back: nothing is lost when there are fewer slides
    back, _ = rebuild(out, build("riemann_sum", {"title": "R", "counts": [4, 8]}))
    assert [sum(sh.shape_type == 13 for sh in s.shapes) for s in back.slides] == [1] * n_few
    assert sum("axes" in texts(s) for s in back.slides) == sum("end" in texts(s) for s in back.slides) == 1


def _bytes(prs) -> io.BytesIO:
    f = io.BytesIO()
    prs.save(f)
    return f


def test_code_that_gains_a_step():
    code = "from manim import *\nclass S(Scene):\n    def construct(self):\n        a = Square()\n{}        self.play(FadeOut(a))\n"
    one = "        self.play(Create(a))\n"
    two = one + "        self.play(a.animate.shift(RIGHT))\n        self.play(Rotate(a, 1))\n"

    def compiled(body):
        spec = {"kind": "code", "source": code.format(body), "scene": "S", "values": {}, "theme": {}, "options": {}}
        return base64.b64decode(engine.run(spec, lambda *a: None)["pptx_b64"])

    prs = Presentation(io.BytesIO(compiled(one)))
    for s in prs.slides:
        note(s, "on " + tags(s).get("M2P_ANIMS", "start"))
    out, _ = rebuild(prs, compiled(two))
    for s in out.slides:  # each note is on the step it was written for
        for t in texts(s):
            assert t == "on " + tags(s).get("M2P_ANIMS", "start")
    assert sum(len(texts(s)) for s in out.slides) == len(prs.slides)


def test_your_slide_in_the_middle_stays_there(det):
    prs = Presentation(io.BytesIO(det))
    note(prs.slides.add_slide(prs.slide_layouts[6]), "mine")
    order = prs.part._element.sldIdLst
    order.insert(4, order[7])
    out, report = rebuild(prs, det, numbers=[0, 1, 2, 3, 5, 6, 7])
    ids = [f"{s.slide_id}#" for s in out.slides]
    assert report["groups"] == [{"after": 3, "slides": ids[:4]}, {"after": 6, "slides": ids[4:]}]


def test_layers_background_hidden_and_other_addins(det):
    prs = Presentation(io.BytesIO(det))
    s = prs.slides[4]
    back = note(s, "behind")
    s.shapes._spTree.insert(2, back._element)
    s._element.set("show", "0")
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = engine_rgb("FFF2CC")
    part = next(r.target_part for r in s.part.rels.values() if r.reltype.endswith("/tags"))
    root = etree.fromstring(part.blob)
    etree.SubElement(root, f"{P}tag", name="OTHER_ADDIN", val="x")
    part._blob = etree.tostring(root)
    out, report = rebuild(prs, det)
    n = out.slides[4]
    assert drawn.shape_id(drawn.shapes(n.shapes._spTree)[0])[1] == back.name
    assert n._element.get("show") == "0" and str(n.background.fill.fore_color.rgb) == "FFF2CC"
    assert tags(n)["OTHER_ADDIN"] == "x" and report["lost"] == []


def engine_rgb(h):
    from pptx.dml.color import RGBColor

    return RGBColor.from_string(h)


def test_what_cannot_be_kept_is_reported(det):
    prs = Presentation(io.BytesIO(det))
    shape = next(sh for sh in prs.slides[3].shapes if sh.name.startswith("!!m") and sh.name != drawn.TITLE)
    shape.left += 100_000
    prs.slides[5].shapes._spTree.remove(prs.slides[5].shapes[3]._element)
    _, report = rebuild(prs, det)
    assert report["lost"] == [{"slide": n, "what": "changes to the drawn shapes"} for n in (4, 6)]


def test_transitions_and_effects_you_changed(det):
    prs = Presentation(io.BytesIO(det))
    for i in (0, 6):  # a pause on the first slide; no transition on the last
        t = drawn.transition(prs.slides[i]._element)
        t.getparent().replace(t, _xml('<p:transition advTm="2500"/>')) if i == 0 else t.getparent().remove(t)
    effect = next(c for c in prs.slides[1]._element.iter(f"{P}cTn") if c.get("presetID"))
    effect.find("p:stCondLst/p:cond", NS).set("delay", "700")
    out, report = rebuild(prs, det)
    assert drawn.transition(out.slides[0]._element).get("advTm") == "2500"
    assert drawn.transition(out.slides[6]._element) is None and drawn.transition(out.slides[3]._element) is not None
    assert report["kept"]["other"] == 2
    assert report["lost"] == [{"slide": 2, "what": "changes to the drawn shapes' effects"}]


def test_media_you_added(det):
    prs = Presentation(io.BytesIO(det))
    prs.slides[4].shapes.add_movie(io.BytesIO(b"film"), 0, 0, 10, 10, picture(), "video/mp4")
    out, report = rebuild(prs, det)
    assert report["kept"]["shapes"] == 1 and report["lost"] == []
    z = zipfile.ZipFile(_bytes(out))
    assert [z.read(n) for n in z.namelist() if n.endswith(".mp4")] == [b"film"]
    assert len(list(out.slides[4]._element.iter(f"{P}video"))) == 1  # its play settings


def test_a_drawn_shape_you_copied_is_yours(det):
    import copy

    prs = Presentation(io.BytesIO(det))
    tree = prs.slides[3].shapes._spTree
    twin = copy.deepcopy(drawn.shapes(tree)[2])
    twin.find(".//p:cNvPr", NS).set("id", "900")
    tree.append(twin)
    out, report = rebuild(prs, det)
    assert report["kept"]["shapes"] == 1 and report["lost"] == []
    assert len(drawn.shapes(out.slides[3].shapes._spTree)) == len(drawn.shapes(tree))


def test_decks_made_before_1_1(det):
    """No marks on the slides: names tell your shapes apart, and the preset tells your notes apart."""
    prs = Presentation(io.BytesIO(det))
    for s in prs.slides:
        part = next(r.target_part for r in s.part.rels.values() if r.reltype.endswith("/tags"))
        root = etree.fromstring(part.blob)
        for t in list(root):
            if t.get("name") in ("M2P_IDS", "M2P_DRAWN", "M2P_EFFECTS", "M2P_TRANSITION", "M2P_NOTES", "M2P_BG"):
                root.remove(t)
        part._blob = etree.tostring(root)
        s.notes_slide.notes_text_frame.text = "All rewritten by me."
    note(prs.slides[2], "old deck")
    out, report = rebuild(prs, det, notes_for=lambda t: "The generated text.")
    assert "old deck" in texts(out.slides[2]) and report["kept"]["shapes"] == 1 and report["lost"] == []
    assert {s.notes_slide.notes_text_frame.text for s in out.slides} == {"All rewritten by me."}


def test_a_presentation_that_moved_on(det):
    f = _bytes(Presentation(io.BytesIO(det)))
    for numbers, uid in (([0, 99], "x"), ([0], "someone-else"), ([], "x")):
        with pytest.raises(DeckChanged):
            keep(f, numbers, uid, det)
