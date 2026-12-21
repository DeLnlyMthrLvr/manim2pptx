"""Record a Manim CE scene into a renderer-independent intermediate representation (IR).

No video is encoded. We subclass the user's Scene, replace ``play`` with our own loop
that drives Manim's own animation machinery (compile -> begin -> update_to_time -> finish)
and, at a fixed sample rate, snapshot every visible VMobject *as Manim's camera sees it*
(points after ``transform_points_pre_display``, colours after ``get_fill_rgbas``), so 3D
projection and shading from ThreeDCamera come for free.
"""

from __future__ import annotations

import hashlib
import inspect
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from manim import RESAMPLING_ALGORITHMS, MovingCamera, Scene, VMobject, Wait, config
from manim.animation.transform import ReplacementTransform
from manim.mobject.types.image_mobject import AbstractImageMobject

from .deps import MAX_FILE_BYTES, capture_reads, collect_files, local_dependencies


# --------------------------------------------------------------------------- IR types
@dataclass
class Item:
    """One drawable leaf VMobject at one instant, in Manim scene units (y up)."""

    name: str  # stable identity across the scene (m1, m2, ...)
    subpaths: list  # list of (n,2) float arrays: anchor,h1,h2,anchor,h1,h2,anchor...
    closed: list  # bool per subpath
    fill: np.ndarray  # (k,4) rgba, k>1 means linear gradient
    stroke: np.ndarray  # (k,4)
    stroke_width: float  # scene units
    bg_stroke: np.ndarray
    bg_stroke_width: float
    grad: tuple | None  # (start_xy, end_xy) for gradients
    cap: str
    join: str
    label: str = ""  # class name / tex string, for alt text
    coverage: float = 1e9  # visible px^2 at 1080p (fill area + stroke area)

    def geom_key(self) -> bytes:
        h = hashlib.blake2b(digest_size=12)
        for sp in self.subpaths:
            h.update(np.round(sp, 4).tobytes())
        return h.digest()

    def n_points(self) -> int:
        return int(sum(len(s) for s in self.subpaths))

    def style_key(self) -> bytes:
        h = hashlib.blake2b(digest_size=12)
        for a in (self.fill, self.stroke, self.bg_stroke):
            h.update(np.round(a, 3).tobytes())
        h.update(np.round([self.stroke_width, self.bg_stroke_width], 4).tobytes())
        return h.digest()


@dataclass
class ImageItem(Item):
    """Raster ImageMobject: subpaths holds its 4 corners as a rectangle (for motion tests)."""

    image_key: str = ""  # hash of the base RGBA image (opacity removed)
    alpha: float = 1.0  # global opacity applied by PowerPoint (alphaModFix)
    smooth: bool = True  # False for nearest-neighbour resampling

    def geom_key(self) -> bytes:
        return super().geom_key() + self.image_key.encode()

    def style_key(self) -> bytes:
        return self.image_key.encode() + np.round([self.alpha], 3).tobytes()


@dataclass
class Snapshot:
    t: float
    items: list[Item]

    def by_name(self) -> dict[str, Item]:
        return {it.name: it for it in self.items}


@dataclass
class Play:
    index: int
    kind: str  # "play" or "wait"
    run_time: float
    animations: list[str]  # class names
    rate_funcs: list[str]
    frames: list[Snapshot]  # frames[0] = after begin (aligned), frames[-1] = alpha=1 pre-cleanup
    post: Snapshot  # after finish + clean_up_from_scene
    aliases: dict[str, str] = field(default_factory=dict)  # new_name -> old_name (ReplacementTransform)
    click_before: bool = True  # a click starts this play (Manim Slides next_slide() markers)
    line: int = 0  # line in the scene's source file that called play()/wait(); 0 if unknown


@dataclass
class SceneIR:
    scene_name: str
    frame_width: float
    frame_height: float
    background: tuple
    fps: float
    initial: Snapshot
    plays: list[Play]
    warnings: list[str]
    source: str
    params: dict
    uses_markers: bool = False
    images: dict = field(default_factory=dict)  # image_key -> PNG bytes
    deps: dict = field(default_factory=dict)  # helper modules the source imports: name -> source
    files: dict = field(default_factory=dict)  # data files it read from its folders: relative path -> bytes


# --------------------------------------------------------------------------- recorder
def _rate_func_name(anim) -> str:
    rf = getattr(anim, "rate_func", None)
    return getattr(rf, "__name__", str(rf))


def _leaf_animations(anim):
    """Flatten AnimationGroup-like containers (their own rate_func is usually linear)."""
    kids = getattr(anim, "animations", None)
    if kids:
        out = []
        for k in kids:
            out.extend(_leaf_animations(k))
        return out
    return [anim]


def _source_file(cls) -> str | None:
    try:
        return inspect.getsourcefile(cls)
    except (TypeError, OSError):
        return None


def _caller_line(source_file: str | None) -> int:
    """Line of the innermost frame in the scene's own file (self.play, or self.wait via Manim's play)."""
    if not source_file:
        return 0
    f = sys._getframe(2)
    while f is not None:
        if f.f_code.co_filename == source_file:
            return f.f_lineno
        f = f.f_back
    return 0


def make_recording_class(scene_cls: type[Scene], fps: float):
    """Return a subclass of ``scene_cls`` whose play() records instead of rendering."""
    source_file = _source_file(scene_cls)

    class Recorder(scene_cls):  # type: ignore[misc, valid-type]
        _m2p_fps = fps

        def _m2p_init(self):
            self._m2p_names: dict[int, str] = {}
            self._m2p_keep: list = []  # keep refs alive so id() stays unique
            self._m2p_counter = 0
            self._m2p_plays: list[Play] = []
            self._m2p_warnings: list[str] = []
            self._m2p_initial: Snapshot | None = None
            self._m2p_marker = True  # first play starts on click
            self._m2p_uses_markers = False
            self._m2p_images: dict[str, bytes] = {}
            self._m2p_img_cache: dict[str, tuple] = {}

        # ---- Manim Slides compatibility: self.next_slide() marks a click point
        def next_slide(self, *args, **kwargs):
            self._m2p_marker = True
            self._m2p_uses_markers = True

        # ---- identity
        def _m2p_name(self, mob) -> str:
            k = id(mob)
            if k not in self._m2p_names:
                self._m2p_counter += 1
                self._m2p_names[k] = f"m{self._m2p_counter}"
                self._m2p_keep.append(mob)
            return self._m2p_names[k]

        # ---- snapshot of what the camera would draw right now
        def _m2p_snapshot(self, t: float) -> Snapshot:
            cam = self.camera
            if hasattr(cam, "reset_rotation_matrix"):  # ThreeDCamera caches its rotation
                cam.reset_rotation_matrix()
            mobs = cam.get_mobjects_to_display(self.mobjects)
            # nearest ancestor's tex/text string -> alt text for every glyph leaf
            labels: dict[int, str] = {}

            def walk(m, inherited):
                own = getattr(m, "tex_string", None) or getattr(m, "text", None)
                lab = own if isinstance(own, str) and own.strip() else inherited
                if lab:
                    labels.setdefault(id(m), lab)
                for sm in m.submobjects:
                    walk(sm, lab)

            for top in self.mobjects:
                walk(top, None)
            items: list[Item] = []
            # MovingCamera: map the camera frame onto the slide (zoom/pan); Cairo strokes
            # are in frame units, so they scale with the zoom too
            vx = vy = 1.0
            vc = np.zeros(2)
            if isinstance(cam, MovingCamera) and not hasattr(cam, "reset_rotation_matrix"):
                vx = config.frame_width / float(cam.frame_width)
                vy = config.frame_height / float(cam.frame_height)
                vc = np.array(cam.frame_center[:2], dtype=float)

            def view(p2):
                out = np.array(p2, dtype=float)
                out[:, 0] = (out[:, 0] - vc[0]) * vx
                out[:, 1] = (out[:, 1] - vc[1]) * vy
                return out

            for mob in mobs:
                if isinstance(mob, AbstractImageMobject):
                    it = self._m2p_image_item(mob, cam, view)
                    if it is not None:
                        items.append(it)
                    continue
                if not isinstance(mob, VMobject) or len(mob.points) == 0:
                    continue
                pts = cam.transform_points_pre_display(mob, mob.points)
                pts = np.column_stack([view(pts[:, :2]), pts[:, 2:]]) if pts.shape[1] > 2 else view(pts)
                splits = mob.get_subpath_split_indices_from_points(pts, n_dims=2)
                subpaths, closed = [], []
                for s, e in splits:
                    s, e = int(s), int(e)
                    if e - s < 4:
                        continue
                    sp = np.array(pts[s:e, :2], dtype=float)
                    subpaths.append(sp)
                    closed.append(bool(mob.consider_points_equals_2d(pts[s], pts[e - 1])))
                if not subpaths:
                    continue
                fill = np.array(cam.get_fill_rgbas(mob), dtype=float).reshape(-1, 4)
                stroke = np.array(cam.get_stroke_rgbas(mob), dtype=float).reshape(-1, 4)
                bg = np.array(cam.get_stroke_rgbas(mob, background=True), dtype=float).reshape(-1, 4)
                sw = float(mob.get_stroke_width()) * cam.cairo_line_width_multiple * vx
                bgw = float(mob.get_stroke_width(background=True)) * cam.cairo_line_width_multiple * vx
                grad = None
                if len(fill) > 1 or len(stroke) > 1:
                    a, b = mob.get_gradient_start_and_end_points()
                    a, b = view(cam.transform_points_pre_display(mob, np.array([a, b]))[:, :2])
                    grad = (tuple(a), tuple(b))
                label = labels.get(id(mob), "")
                # cull sub-pixel slivers (dense 3D meshes): coverage = fill area + stroke area at 1080p
                pxs = 1920.0 / config.frame_width
                cov = 0.0
                for sp in subpaths:
                    a = sp[::4] * pxs
                    if float(np.max(fill[:, 3])) > 1e-4:
                        cov += 0.5 * abs(
                            float(np.dot(a[:, 0], np.roll(a[:, 1], 1)) - np.dot(a[:, 1], np.roll(a[:, 0], 1)))
                        )
                    if sw > 0 and float(np.max(stroke[:, 3])) > 1e-4:
                        per = float(np.sum(np.linalg.norm(np.diff(sp[::2], axis=0), axis=1))) * pxs
                        cov += per * sw * pxs * float(np.max(stroke[:, 3]))
                items.append(
                    Item(
                        coverage=cov,
                        **{
                            "name": self._m2p_name(mob),
                            "subpaths": subpaths,
                            "closed": closed,
                            "fill": fill,
                            "stroke": stroke,
                            "stroke_width": sw,
                            "bg_stroke": bg,
                            "bg_stroke_width": bgw,
                            "grad": grad,
                            "cap": str(getattr(mob, "cap_style", "AUTO")).split(".")[-1].upper(),
                            "join": str(getattr(mob, "joint_type", "AUTO")).split(".")[-1].upper(),
                            "label": str(label)[:200],
                        },
                    )
                )
            return Snapshot(t=t, items=items)

        def _m2p_image_item(self, mob, cam, view):
            import io

            from PIL import Image

            arr = np.asarray(mob.get_pixel_array())
            if arr.ndim != 3 or arr.size == 0:
                return None
            base = arr.copy()
            orig = getattr(mob, "orig_alpha_pixel_array", None)
            alpha = 1.0
            if orig is not None and orig.shape == base.shape[:2]:
                o = orig.astype(float)
                cur = base[:, :, 3].astype(float)
                alpha = float(cur.sum() / o.sum()) if o.sum() > 0 else 1.0
                base[:, :, 3] = orig
            c = view(np.array(mob.points)[:, :2])  # UL, UR, DL, DR
            nearest = getattr(mob, "resampling_algorithm", None) == RESAMPLING_ALGORITHMS["nearest"]
            # store at ~1.3x its on-screen size at 1080p (power-of-two buckets, so a moving or
            # scaling image does not produce a new file per frame); JPEG when fully opaque
            disp = max(abs(c[1, 0] - c[0, 0]), abs(c[0, 1] - c[2, 1])) * 1920.0 / config.frame_width
            target = int(2 ** math.ceil(math.log2(max(16.0, disp * 1.3))))
            h0, w0 = base.shape[:2]
            if max(h0, w0) > target:
                s = target / max(h0, w0)
                img = Image.fromarray(base.astype(np.uint8), "RGBA").resize(
                    (max(1, round(w0 * s)), max(1, round(h0 * s))), Image.NEAREST if nearest else Image.LANCZOS
                )
                base = np.asarray(img)
            opaque = bool((base[:, :, 3] == 255).all())
            # Manim interpolates pixel arrays in float and truncates to uint8, so an image being
            # faded drifts by 1 level per frame; reuse the previous picture of this object if
            # nothing moved by more than 2 levels (otherwise every frame would be a new file)
            nm = self._m2p_name(mob)
            prev = self._m2p_img_cache.get(nm)
            if (
                prev is not None
                and prev[0].shape == base.shape
                and int(np.abs(prev[0].astype(np.int16) - base.astype(np.int16)).max()) <= 2
            ):
                base, key = prev
            else:
                key = hashlib.blake2b(base.tobytes() + str(base.shape).encode(), digest_size=10).hexdigest()
                self._m2p_img_cache[nm] = (base, key)
            if key not in self._m2p_images:
                bio = io.BytesIO()
                if opaque and not nearest:
                    Image.fromarray(base[:, :, :3].astype(np.uint8), "RGB").save(bio, "JPEG", quality=88)
                else:
                    Image.fromarray(base.astype(np.uint8), "RGBA").save(bio, "PNG")
                self._m2p_images[key] = bio.getvalue()
            if abs(c[0, 1] - c[1, 1]) > 1e-6 or abs(c[0, 0] - c[2, 0]) > 1e-6:
                w = "Rotated/skewed images are exported by their bounding box."
                if w not in self._m2p_warnings:
                    self._m2p_warnings.append(w)
            rect = np.array(
                [c[0], c[0], c[1], c[1], c[1], c[1], c[3], c[3], c[3], c[3], c[2], c[2], c[2], c[2], c[0], c[0]]
            )
            z = np.zeros((1, 4))
            return ImageItem(
                name=self._m2p_name(mob),
                subpaths=[rect],
                closed=[True],
                fill=z,
                stroke=z,
                stroke_width=0.0,
                bg_stroke=z,
                bg_stroke_width=0.0,
                grad=None,
                cap="AUTO",
                join="AUTO",
                label="image",
                image_key=key,
                alpha=max(0.0, min(1.0, alpha)),
                smooth=not nearest,
            )

        # ---- the replacement play loop
        def play(self, *args, subcaption=None, subcaption_duration=None, subcaption_offset=0, **kwargs):
            if self._m2p_initial is None:
                self._m2p_initial = self._m2p_snapshot(0.0)
            idx = len(self._m2p_plays)
            line = _caller_line(source_file)
            res = self.compile_animation_data(*args, **kwargs)
            anims = self.animations or []
            leaves = [l for a in anims for l in _leaf_animations(a)]
            names = [type(a).__name__ for a in anims] + [type(l).__name__ for l in leaves if l not in anims]
            rfs = [_rate_func_name(l) for l in leaves]
            is_wait = len(anims) == 1 and isinstance(anims[0], Wait)
            if res is None:
                # static wait: nothing changes, record as a pause point
                snap = self._m2p_snapshot(0.0)
                self._m2p_plays.append(Play(idx, "wait", float(self.duration), names, rfs, [snap], snap, line=line))
                self._m2p_played()
                return
            self.begin_animations()
            run_time = float(self.duration)
            # replacement-transform aliasing: target leaves inherit source leaf names
            aliases: dict[str, str] = {}
            for a in anims:
                if isinstance(a, ReplacementTransform):
                    src = list(a.mobject.family_members_with_points())
                    tgt = list(a.target_mobject.family_members_with_points())
                    for s_m, t_m in zip(src, tgt):
                        aliases[self._m2p_name(t_m)] = self._m2p_name(s_m)
            n = max(2, int(math.ceil(run_time * self._m2p_fps)) + 1)
            frames = []
            for i in range(n):
                t = run_time * i / (n - 1)
                self.update_to_time(t)
                frames.append(self._m2p_snapshot(t))
            for a in anims:
                a.finish()
                a.clean_up_from_scene(self)
            self.update_mobjects(0)
            post = self._m2p_snapshot(run_time)
            self._m2p_plays.append(
                Play(
                    idx,
                    "wait" if is_wait else "play",
                    run_time,
                    names,
                    rfs,
                    frames,
                    post,
                    aliases,
                    click_before=self._m2p_marker,
                    line=line,
                )
            )
            self._m2p_marker = False
            self._m2p_played()

        def _m2p_played(self):
            cb = getattr(self, "_m2p_on_play", None)
            if cb:
                cb(len(self._m2p_plays))

    Recorder.__name__ = scene_cls.__name__
    Recorder.__qualname__ = scene_cls.__qualname__
    return Recorder


def _scene_source(scene_cls) -> str:
    """Source of the file defining the scene (embedded so the add-in can re-render it).

    inspect.getmodule() fails for modules loaded with importlib.util.module_from_spec and not
    registered in sys.modules, so fall back to the file the class's own code was compiled from."""
    try:
        mod = inspect.getmodule(scene_cls)
        if mod is not None:
            return inspect.getsource(mod)
    except (OSError, TypeError):
        pass
    for attr in ("construct", "__init__"):
        fn = scene_cls.__dict__.get(attr)
        code = getattr(fn, "__code__", None)
        if code is not None:
            try:
                with open(code.co_filename, encoding="utf-8") as fh:
                    return fh.read()
            except OSError:
                pass
    return ""


def record_scene(
    scene_cls: type[Scene],
    fps: float = 30.0,
    params: dict | None = None,
    dep_folders: list | None = None,
    on_play=None,
) -> SceneIR:
    """Run ``scene_cls.construct`` in recording mode and return its IR.

    ``dep_folders``: where to look for local helper modules the scene imports (default: the scene's own
    folder); they are stored with the slides so the scene re-renders anywhere. ``on_play(n)``: called
    after each recorded play (progress for long scenes)."""
    params = dict(params or {})
    rec_cls = make_recording_class(scene_cls, fps)
    if params:
        base = dict(getattr(scene_cls, "PARAMS", {}) or {})
        base.update(params)
        rec_cls.PARAMS = base
    config.write_to_movie = False
    config.save_last_frame = False
    if dep_folders is None:
        f = _source_file(scene_cls)
        dep_folders = [Path(f).parent] if f else []
    scene = rec_cls(skip_animations=True)
    scene._m2p_init()
    scene._m2p_on_play = on_play
    with capture_reads() as reads:  # data files the scene reads from its folders travel with the slides
        scene.setup()
        scene.construct()
        scene.tear_down()
    initial = scene._m2p_initial or scene._m2p_snapshot(0.0)
    if not scene._m2p_plays:
        # scene with only self.add(): one static keyframe
        snap = scene._m2p_snapshot(0.0)
        scene._m2p_plays.append(Play(0, "wait", 0.0, [], [], [snap], snap))
        initial = snap
    source = _scene_source(scene_cls)
    deps = local_dependencies(source, dep_folders) if source else {}
    files, left_out = collect_files(reads, dep_folders, exclude=[config.media_dir])
    if left_out:
        scene._m2p_warnings.append(
            f"files too large to store with the slides (over {MAX_FILE_BYTES // 2**20} MB in all): {', '.join(left_out)}"
        )
    if not source:
        scene._m2p_warnings.append(
            "scene source could not be captured: the slides will not be re-editable "
            "from the add-in (is the scene defined in a file?)"
        )
    from manim import ManimColor

    try:  # scenes may set camera.background_color to a str, a ManimColor or a tuple
        bg_rgba = tuple(float(c) for c in ManimColor(scene.camera.background_color).to_rgba())
    except Exception:  # noqa: BLE001
        bg_rgba = tuple(float(c) for c in ManimColor(config.background_color).to_rgba())
    return SceneIR(
        scene_name=scene_cls.__name__,
        frame_width=float(config.frame_width),
        frame_height=float(config.frame_height),
        background=bg_rgba,
        fps=fps,
        initial=initial,
        plays=scene._m2p_plays,
        warnings=scene._m2p_warnings,
        source=source,
        params=dict(getattr(rec_cls, "PARAMS", {}) or {}),
        uses_markers=scene._m2p_uses_markers,
        images=scene._m2p_images,
        deps=deps,
        files=files,
    )
