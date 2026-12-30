"""LibreOffice Impress output: moving shapes are where Manim puts them, effects start and end cleanly, and the
file opens in LibreOffice (checked when it is installed)."""

import base64
import io
import math
import re
import shutil
import subprocess
import zipfile

import numpy as np
import pytest
from lxml import etree
from manim import (
    DOWN,
    LEFT,
    PI,
    RED,
    RIGHT,
    UP,
    ApplyMatrix,
    Arrow,
    Circle,
    Create,
    Cube,
    DecimalNumber,
    Dot,
    FadeIn,
    FadeOut,
    LaggedStart,
    MathTex,
    NumberPlane,
    Rotate,
    Scene,
    Square,
    Surface,
    ThreeDScene,
    Transform,
    ValueTracker,
    Write,
    always_redraw,
    linear,
)

from m2p_helper import engine
from manim2pptx import CompileOptions, record_scene
from manim2pptx.compiler import _subsample
from manim2pptx.drawingml import Frame
from manim2pptx.impress import MAX_MOVING, Heading, compile_impress, in_turn, plan, solid_lines
from manim2pptx.motion import extents, visible_alpha
from manim2pptx.odp import NS, flash, move

ANIM = f"{{{NS['anim']}}}"
SMIL = f"{{{NS['smil']}}}"
DRAW = f"{{{NS['draw']}}}"
OFFICE = shutil.which("soffice") or shutil.which("libreoffice")


class Moves(Scene):
    """Everything one shape can follow: a path, a turn, a zoom, a shear, a colour, a fade."""

    def construct(self):
        sq = Square(1.5, color=RED, fill_opacity=0.5).shift(2 * LEFT)
        dot = Dot(color="#33AA55").shift(UP)
        self.add(sq, dot)
        self.play(sq.animate.shift(3 * RIGHT + UP), Rotate(dot, PI, about_point=2 * DOWN))
        self.play(Rotate(sq, 5), dot.animate.scale(3).set_color("#0000FF"))
        self.play(ApplyMatrix([[1, 0.6], [0.2, 1.3]], sq), FadeOut(dot))


class Grid(Scene):
    def construct(self):
        plane = NumberPlane(x_range=[-7, 7], y_range=[-4, 4])
        arrow = Arrow(0 * RIGHT, 2 * RIGHT + UP, buff=0)
        self.play(LaggedStart(*[Create(x) for x in plane.get_family() if x.has_points()]))
        self.add(arrow)
        self.play(ApplyMatrix([[2, 1], [0.5, 1.5]], plane), ApplyMatrix([[2, 1], [0.5, 1.5]], arrow))


class Changes(Scene):
    """Things that change form: they need copies of the frames."""

    def construct(self):
        t = ValueTracker(0)
        number = always_redraw(lambda: DecimalNumber(t.get_value()).to_corner(UP + LEFT))
        blob = Circle(color=RED, fill_opacity=1)
        self.play(FadeIn(number), Create(blob))
        self.play(t.animate(rate_func=linear).set_value(9), Transform(blob, Square(fill_opacity=1).shift(RIGHT)))
        self.play(Write(MathTex("e^{i\\pi}+1=0").to_edge(DOWN)))


class Turning(ThreeDScene):
    def construct(self):
        self.set_camera_orientation(phi=1, theta=0.5)
        self.add(Surface(lambda u, v: np.array([u, v, np.sin(u) * np.cos(v)]), resolution=(14, 14)), Cube(1))
        self.move_camera(theta=1.2, run_time=0.5)


def frames_of(scene, i):
    ir = record_scene(scene, fps=30)
    return ir, solid_lines(_subsample(ir.plays[i].frames, ir.fps, 30), ir.background)


def placed(m, t: float, frame: Frame) -> np.ndarray:
    """Where Impress draws the points of a shape at time t: scaled, sheared and turned about its centre."""

    def at(name, rest):
        return np.interp(t, *m.channels[name]) if name in m.channels else rest

    p = frame.to_emu(np.vstack(m.item.subpaths))
    lo, hi = extents(m.item.subpaths)
    c = frame.to_emu(np.array([lo, hi])).mean(axis=0)
    turn = math.radians(at("rotate", 0.0))
    scale = np.diag([at("width", 1.0), at("height", 1.0)])
    shear = np.array([[1, at("skewX", 0.0)], [0, 1]])
    rot = np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
    return (p - c) @ (rot @ shear @ scale).T + c + [at("x", 0.0) * frame.slide_w, at("y", 0.0) * frame.slide_h]


@pytest.mark.parametrize("scene,i", [(Moves, 0), (Moves, 1), (Moves, 2), (Grid, 0), (Grid, 1)])
def test_shapes_follow_manim(scene, i):
    ir, frames = frames_of(scene, i)
    frame = Frame(ir.frame_width, ir.frame_height)
    step = plan(frames, frame)
    assert step.motions and not step.copied and not step.drawn
    px = frame.slide_w / 1920
    checked = 0
    for name, (m, *others) in step.motions.items():
        if others:
            continue  # drawn in parts: a fill and its edges
        for f in frames:
            it, t = f.by_name().get(name), f.t * 1000
            if it is None or max(visible_alpha(it)) < 0.01 or not (m.show_ms or 0) <= t < (m.hide_ms or 1e9):
                continue
            want = frame.to_emu(np.vstack(it.subpaths))
            got = placed(m, t, frame)
            view = (np.abs(want / [frame.slide_w, frame.slide_h] - 0.5) < 0.5).all(axis=1)
            if len(got) == len(want) and len(got) > 4:
                assert np.abs(got - want).max() < 1.2 * px, (name, t)
            elif view.any():  # a line, perhaps cut where it leaves the slide: it lies on Manim's
                a, b = want[0], want[-1]
                n = np.array([a[1] - b[1], b[0] - a[0]]) / max(1.0, np.hypot(*(b - a)))
                assert np.abs((got - a) @ n).max() < 1.5 * px, (name, t)
            checked += 1
    assert checked > len(frames) / 4


def test_lines_are_not_drawn_far_off_the_slide():
    ir, frames = frames_of(Grid, 1)
    frame = Frame(ir.frame_width, ir.frame_height)
    for parts in plan(frames, frame).motions.values():
        for m in parts:
            lo, hi = extents(m.item.subpaths)
            assert (hi - lo).max() < 1.6 * ir.frame_width  # Impress moves a shape as a picture of its box


def effects_of(xml: str) -> list:
    root = etree.fromstring(f"<r {' '.join(f'xmlns:{k}={chr(34)}{v}{chr(34)}' for k, v in NS.items())}>{xml}</r>")
    return list(root)


def test_effects_that_hide_a_shape_start_with_its_visibility():
    """Impress hides a shape at first only if its first effect begins with 'set visible'."""
    row = flash([("a", 100, 200), ("b", 200, 300), ("c", 300, 400)])
    late = move("d", {"x": ([50, 80], [0.0, 0.1])}, 400, show=50, hide=90)
    for _, xml in [*row, late]:
        (effect,) = effects_of(xml)
        assert effect[0].tag == f"{ANIM}set"
        assert effect[0].get(f"{SMIL}attributeName") == "visibility" and effect[0].get(f"{SMIL}to") == "visible"
    # one clock: a row starts together, and so does everything that moves
    assert len({at for at, _ in row}) == 1
    assert late[0] == 0.0 and 'smil:dur="0.460s"' in late[1]  # past the last step, or Impress skips it
    keys = [float(v) for v in re.search(r'keyTimes="([^"]*)"', late[1])[1].split(";")]
    assert keys == sorted(keys) and keys[0] == 0 and keys[-1] == 1


@pytest.fixture(scope="module")
def deck(tmp_path_factory):
    path = tmp_path_factory.mktemp("impress") / "changes.odp"
    rep = compile_impress(
        record_scene(Changes, fps=30),
        CompileOptions(pacing="click"),
        str(path),
        Heading("Title & more", "#112233", "#FF8800", "Calibri"),
        notes="Two\nlines <b>",
        extra_tags={"M2P_KIND": "code", "M2P_VALUES": '{"a": "<\'&\\">"}'},
    )
    return path, rep


def test_file(deck):
    path, rep = deck
    with zipfile.ZipFile(path) as z:
        assert z.namelist()[0] == "mimetype" and z.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert z.read("mimetype") == b"application/vnd.oasis.opendocument.presentation"
        listed = set(re.findall(r'full-path="([^"]+)"', z.read("META-INF/manifest.xml").decode()))
        assert set(z.namelist()) - {"mimetype", "META-INF/manifest.xml"} == listed - {"/"}
        root = etree.fromstring(z.read("content.xml"))
    pages = root.findall(f".//{DRAW}page")
    assert len(pages) == rep.slides == 4  # the start, then one slide per animation
    ids = root.xpath("//@xml:id")
    assert len(ids) == len(set(ids))
    assert set(root.xpath("//@smil:targetElement", namespaces=NS)) <= set(ids)
    names = {e.get(f"{{{NS['style']}}}name") for e in root.iter(f"{{{NS['style']}}}style")}
    assert set(root.xpath("//@draw:style-name | //@presentation:style-name", namespaces=NS)) <= names | {"Manim-notes"}
    for page in pages:
        assert (
            "".join(page.xpath(".//draw:frame[@presentation:class='title']//text()", namespaces=NS)) == "Title & more"
        )
        assert page.xpath("string(presentation:notes//draw:text-box)", namespaces=NS) == "Twolines <b>"
    tags = [
        {k.split("}")[1]: v for k, v in p.items() if "M2P_" in k}
        for p in root.iter(f"{{{NS['style']}}}drawing-page-properties")
    ]
    assert len(tags) == 4 and len({t["M2P_SCENE_UID"] for t in tags}) == 1
    assert tags[0]["M2P_ROLE"] == "start" and [t.get("M2P_PLAY") for t in tags[1:]] == ["0", "1", "2"]
    assert tags[0]["M2P_VALUES"] == '{"a": "<\'&\\">"}'


@pytest.mark.parametrize("size", [0.1, 9.0])  # all made ready at once; four at a time
def test_copies_take_turns(size):
    """One copy after another, exactly one at any moment."""
    n = 30
    effects = in_turn([(f"c{k}", k * 33, (k + 1) * 33, size) for k in range(n)])
    assert len(effects) == n and (len({at for at, _ in effects}) == 1) == (size < 1)
    spans = []
    for at, xml in effects:
        (effect,) = effects_of(xml)
        seen, fade = effect
        ms = lambda x, name: float(x.get(f"{SMIL}{name}")[:-1]) * 1000  # noqa: E731
        on = at + ms(seen, "begin")
        ts = [at + float(k) * ms(fade, "dur") for k in fade.get(f"{SMIL}keyTimes").split(";")]
        spans.append((on, on + ms(seen, "dur"), ts, [float(v) for v in fade.get(f"{SMIL}values").split(";")]))
        assert ts[-1] > on + ms(seen, "dur")  # hidden before the opacity is released
    for t in range(1, n * 33 - 1, 2):
        shown = [k for k, (a, b, ts, vs) in enumerate(spans) if a <= t < b and np.interp(t, ts, vs) > 0.5]
        assert shown == [t // 33] or t % 33 == 0, t


def test_a_stretched_outline_ends_as_the_exact_shape():
    """At rest Impress draws an outline as thick as its shape is stretched, so the real one takes over."""
    ir, frames = frames_of(Grid, 1)
    step = plan(frames, Frame(ir.frame_width, ir.frame_height))
    for name, parts in step.motions.items():
        m = parts[-1]
        rest = [m.channels[c][1][-1] - (c != "skewX") for c in ("width", "height", "skewX") if c in m.channels]
        if any(abs(x) > 0.01 for x in rest) and visible_alpha(m.item)[1] > 0.01:
            assert m.last is frames[-1].by_name()[name] and all(x.hide_ms == round(frames[-1].t * 1000) for x in parts)


def test_heavy_steps_become_pictures(tmp_path):
    path = tmp_path / "turning.odp"
    rep = compile_impress(record_scene(Turning, fps=30), CompileOptions(), str(path))
    assert [p["strategy"] for p in rep.plays] == ["pictures"] and rep.plays[0]["copies"] == 0
    assert MAX_MOVING < 14 * 14
    from PIL import Image

    with zipfile.ZipFile(path) as z:
        content = z.read("content.xml").decode()
        pics = [n for n in z.namelist() if n.startswith("Pictures/")]
        assert 10 < len(pics) < 20 and all(n in content for n in pics)
        img = Image.open(io.BytesIO(z.read(pics[0]))).convert("RGBA")
    assert img.getpixel((0, 0))[3] == 0 and img.getextrema()[3][1] == 255  # only the objects, on nothing
    first, last = (
        re.search(rf'<draw:g draw:name="m2p animated{t}".*?</draw:g>', content, re.S)[0] for t in ("@open", "")
    )
    assert first.count("<draw:path") >= 196 and last.count("<draw:path") >= 196  # shapes at the start and the end


def test_helper_makes_impress_slides():
    spec = {"kind": "preset", "preset": "determinant", "values": {"title": "T"}, "options": {"app": "impress"}}
    out = engine.run(spec, lambda *a: None)
    assert "pptx_b64" not in out
    content = zipfile.ZipFile(io.BytesIO(base64.b64decode(out["odp_b64"]))).read("content.xml").decode()
    assert content.count("<draw:page ") == out["report"]["slides"] and 'M2P_PRESET="determinant"' in content


@pytest.mark.skipif(not OFFICE, reason="LibreOffice is not installed")
def test_opens_and_saves_in_libreoffice(deck, tmp_path):
    """LibreOffice reads the file, and what the slides carry is still there after saving it."""
    path, _ = deck
    profile = f"-env:UserInstallation=file://{tmp_path}/profile"
    cmd = [OFFICE, profile, "--headless", "--convert-to", "odp", "--outdir", str(tmp_path), str(path)]
    subprocess.run(cmd, check=True, timeout=240, capture_output=True)
    a, b = (etree.fromstring(zipfile.ZipFile(p).read("content.xml")) for p in (path, tmp_path / path.name))
    for what in (
        "count(//draw:page)",
        "count(//draw:page/draw:frame[@presentation:class='title'])",
        "count(//anim:animate[@smil:attributeName='opacity'])",
        "count(//anim:set[@smil:to='visible'])",
        "count(//draw:g)",
    ):
        assert a.xpath(what, namespaces=NS) == b.xpath(what, namespaces=NS), what
    for key in ("M2P_SCENE_UID", "M2P_VALUES", "M2P_SOURCE_GZ_B64"):
        assert sorted(a.xpath(f"//@m2p:{key}", namespaces=NS)) == sorted(b.xpath(f"//@m2p:{key}", namespaces=NS)), key
