"""Compile a recorded SceneIR into slides for LibreOffice Impress (.odp).

Impress has no Morph, but its effects can follow any list of values. So every animation becomes one slide on
which each moving object is a single shape that follows Manim's own frames (motion.py): position, size,
rotation, skew, opacity and colour. Only objects that change form are shown as copies of the frames, and
lines being drawn as the pieces that are added. Where that would be too much for Impress (a surface turning in
space), the frames in between are pictures; the animation still starts and ends as shapes."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from itertools import groupby

import numpy as np

from .compiler import (
    SIMPLIFY_PX,
    CompileOptions,
    Report,
    _drawn,
    _phases,
    _sub_path,
    _sub_paths_multi,
    _subsample,
    add_scene_tags,
    find_progressive,
    find_written,
    play_tags,
    starts_by,
)
from .drawingml import Frame
from .motion import Motion, extents, follow, grown
from .odp import ImpressWriter, appear, disappear, flash, move
from .paint import paint
from .recorder import SceneIR, Snapshot

MAX_COPIES = 900  # copies of changing shapes per slide before the frame rate goes down
MIN_FPS = 10.0  # below this, or
MAX_MOVING = 120  # with more shapes than this coming, going or moving, the frames in between are shown as pictures
PICTURE_W = 1920  # how many pixels wide a slide is on them
READY = 40.0  # copies made ready together, in slides' worth of picture: 330 MB at 1080p


@dataclass
class Heading:
    """What stands above the animation on every slide."""

    title: str
    color: str = "#ECEFF4"
    accent: str = "#F4D35E"
    font: str = "Calibri"


@dataclass
class _Step:
    """How one animation is drawn on its slide."""

    motions: dict[str, list[Motion]]  # an object may be drawn in parts
    drawn: dict[str, list[float]]  # progressive drawing: share of the path per frame
    written: dict[str, dict]
    copied: list[str]  # objects shown as copies of the frames
    pictures: bool = False  # the copies are pictures


def layers(frames: list[Snapshot]) -> list[str]:
    """Every object of the animation, back to front: the last frame's order, with objects that are gone by then
    where they were."""
    order = [it.name for it in frames[-1].items]
    known = set(order)
    for f in reversed(frames[:-1]):
        at = -1
        for it in f.items:
            if it.name in known:
                at = order.index(it.name)
            else:
                at += 1
                order.insert(at, it.name)
                known.add(it.name)
    return order


def solid_lines(frames: list[Snapshot], background) -> list[Snapshot]:
    """See-through lines with only the background (and such lines) behind them, in the solid colour they show;
    one that fades keeps fading. Impress is slow at drawing transparent lines, and a grid is drawn again
    whenever something above it moves."""
    bg = np.array(background[:3], dtype=float)
    names, high = set(), set()  # high: something other than lines is (or may be) behind it
    for f in frames:
        above = False
        for it in f.items:
            above = above or bool(getattr(it, "image_key", "")) or _strongest(it.fill) > 1e-4
            names.add(it.name)
            if above or (it.bg_stroke_width > 0 and _strongest(it.bg_stroke) > 1e-4):
                high.add(it.name)
    low = names - high
    top: dict[str, float] = {}
    for f in frames:
        for it in f.items:
            if it.name in low:
                top[it.name] = max(top.get(it.name, 0.0), _strongest(it.stroke))
    out = []
    for f in frames:
        items = []
        for it in f.items:
            a = top.get(it.name, 0.0)
            if 1e-3 < a < 0.999:
                rgb = it.stroke[:, :3] * a + bg * (1 - a)
                it = replace(it, stroke=np.hstack([rgb, it.stroke[:, 3:] / a]))
            items.append(it)
        out.append(replace(f, items=items))
    return out


def _strongest(rgbas) -> float:
    return float(np.max(rgbas[:, 3])) if len(rgbas) else 0.0


def plan(frames: list[Snapshot], frame: Frame) -> _Step:
    by = [f.by_name() for f in frames]
    t_ms = [round(f.t * 1000) for f in frames]
    ph = _phases(frames)[0]
    n = len(frames)
    changing = [nm for nm, (b, _) in ph.items() if b != n - 1]
    motions = {}
    for nm in changing:
        m = follow([b.get(nm) for b in by], t_ms, frame)
        if m is not None:
            motions[nm] = m
    drawn = {k: v for k, v in find_progressive(by, ph).items() if k not in motions}
    for nm in changing:
        if nm not in motions and nm not in drawn:
            share = grown([b.get(nm) for b in by], frame)
            if share is not None:
                drawn[nm] = share
    written = find_written(by, ph, t_ms, {**motions, **drawn})
    done = {*motions, *drawn, *written}
    return _Step(motions, drawn, written, [nm for nm in changing if nm not in done and _ever_seen(nm, by)])


def as_pictures(frames: list[Snapshot]) -> _Step:
    """Everything that changes as one picture per frame; it starts and ends as shapes."""
    by = [f.by_name() for f in frames]
    ph = _phases(frames)[0]
    order = [nm for nm in layers(frames) if _ever_seen(nm, by)]
    changing = [i for i, nm in enumerate(order) if ph[nm][0] != len(frames) - 1]
    return _Step({}, {}, {}, order[changing[0] : changing[-1] + 1], pictures=True)


def _ever_seen(nm: str, by: list[dict]) -> bool:
    return any(nm in b and _drawn(b[nm]) for b in by)


def _copies(step: _Step, frames: list[Snapshot], ph: dict) -> int:
    by = [f.by_name() for f in frames]
    return sum(1 for nm in step.copied for k in range(ph[nm][0] + 1, min(ph[nm][1], len(frames))) if nm in by[k])


def animated_slide(w: ImpressWriter, frames: list[Snapshot], step: _Step):
    """(shapes XML, effects) of one animation."""
    n = len(frames)
    by = [f.by_name() for f in frames]
    t_ms = [round(f.t * 1000) for f in frames]
    end = t_ms[-1]
    ph = _phases(frames)[0]
    last = by[-1]
    xml: list[str] = []
    effects: list = []

    def put(it, name, show=None, hide=None, simplify=0.0):
        sx, ids = w.shape(it, name, simplify, animated=show is not None or hide is not None)
        xml.append(sx)
        for i in ids:
            if show is not None:
                effects.append(appear(i, show))
            if hide is not None:
                effects.append(disappear(i, hide))

    # copies of the frames are grouped, one group per frame and per run of neighbouring layers
    order = layers(frames)
    copied = set(step.copied)
    run: list[str] = []

    def flush():
        made = []
        for k in range(n):
            now = [(nm, by[k][nm]) for nm in run if ph[nm][0] < k < ph[nm][1] and nm in by[k] and _drawn(by[k][nm])]
            if now:
                copies = [w.shape(it, f"{nm}@{k}", SIMPLIFY_PX, animated=False)[0] for nm, it in now]
                g, sid = w.group(copies, f"m2p frame {k} ({t_ms[k]} ms)")
                xml.append(g)
                size = _size([it for _, it in now], w.frame)
                made.append((sid, t_ms[k], t_ms[k + 1] if k + 1 < n else end, size))
        effects.extend(in_turn(made))
        for nm in run:  # where each of them comes to rest
            s = ph[nm][1]
            if s < n and _drawn(last[nm]):
                put(last[nm], nm, show=t_ms[s])
        run.clear()

    # neighbours that are there for a while without moving, such as the digits of a running number
    guests: list[tuple[int, int, object, str]] = []

    def seat():
        made = []
        for (t0, t1), same in groupby(guests, key=lambda g: g[:2]):
            same = list(same)
            child = [w.shape(it, nm, animated=False)[0] for _, _, it, nm in same]
            g, sid = w.group(child, f"m2p {t0} to {t1} ms")
            xml.append(g)
            made.append((sid, t0, t1, _size([it for _, _, it, _ in same], w.frame)))
        effects.extend(in_turn(sorted(made, key=lambda m: m[1])))
        guests.clear()

    if step.pictures:
        a, b = order.index(step.copied[0]), order.index(step.copied[-1]) + 1
        xml += [w.shape(last[nm], nm, animated=False)[0] for nm in order[:a] if nm in last and _drawn(last[nm])]
        _pictures(w, order[a:b], frames, t_ms, xml, effects)
        order = order[b:]

    for nm in order:
        parts = step.motions.get(nm, ())
        if len(parts) == 1 and parts[0].passing:
            if run:
                flush()
            guests.append((parts[0].show_ms, parts[0].hide_ms, parts[0].item, nm))
            continue
        if guests:
            seat()
        b, s = ph[nm]
        if nm in copied:
            if b >= 0 and _drawn(by[0][nm]):
                put(by[0][nm], f"{nm}@open", hide=t_ms[b + 1])
            run.append(nm)
            continue
        if run:
            flush()
        if b == n - 1:
            if _drawn(by[0][nm]):
                put(by[0][nm], nm)
        elif nm in step.motions:
            alone = len(parts) == 1 and parts[0].last is None
            for m in parts:
                if m.first is not None and _drawn(m.first):
                    put(m.first, f"{nm}@open", hide=m.show_ms)
                sx, ids = w.shape(m.item, nm if alone else f"{nm}@move")
                xml.append(sx)
                for i in ids:
                    if m.channels or m.show_ms is not None or m.hide_ms is not None:
                        effects.append(move(i, m.channels, end, m.show_ms, m.hide_ms))
                if m.last is not None and _drawn(m.last):
                    put(m.last, nm, show=m.hide_ms)
        elif nm in step.drawn:
            prog, fin = step.drawn[nm], last[nm]
            pieces = []
            if prog[0] > 1e-6:
                sp = _sub_path(fin.subpaths[0], 0.0, prog[0])
                put(replace(fin, subpaths=[sp], closed=[False]), f"{nm}+0", hide=end, simplify=SIMPLIFY_PX)
            for k in range(1, n):
                sp = _sub_path(fin.subpaths[0], prog[k - 1], prog[k]) if prog[k] - prog[k - 1] > 1e-6 else ()
                if len(sp) >= 4:
                    pieces.append((k, replace(fin, subpaths=[sp], closed=[False])))
            for k, piece in pieces:
                put(piece, f"{nm}+{k}", show=t_ms[k], hide=end, simplify=SIMPLIFY_PX)
            put(fin, nm, show=end)
        elif nm in step.written:
            _written(w, nm, step.written[nm], last[nm], t_ms, put, xml, effects)
    if run:
        flush()
    if guests:
        seat()
    return "".join(xml), effects


def _pictures(w: ImpressWriter, names: list[str], frames: list[Snapshot], t_ms: list[int], xml: list, effects: list):
    """The named objects as shapes at the start and at the end, and as one picture per frame in between."""
    end, made = t_ms[-1], []
    for k, f in enumerate(frames):
        now = f.by_name()
        there = [(nm, now[nm]) for nm in names if nm in now and _drawn(now[nm])]
        if not there:
            continue
        if 0 < k < len(frames) - 1:
            items = [it for _, it in there]
            g, sid = w.picture(*paint(items, w.frame, PICTURE_W), f"m2p frame {k} ({t_ms[k]} ms)")
            made.append((sid, t_ms[k], t_ms[k + 1], _size(items, w.frame)))
        else:
            tail = "@open" if k == 0 else ""
            g, sid = w.group([w.shape(it, nm + tail, animated=False)[0] for nm, it in there], f"m2p animated{tail}")
            effects.append(disappear(sid, t_ms[1]) if k == 0 else appear(sid, end))
        xml.append(g)
    effects.extend(in_turn(made))


def in_turn(made: list[tuple[str, float, float, float]]) -> list:
    """Effects that show groups one after another: (id, from, to, size), in the order they appear. Making them
    ready takes Impress a moment, so that is done for as many as possible at once."""
    out, row, total = [], [], 0.0
    for i, (sid, t0, t1, size) in enumerate(made):
        row.append((sid, t0, t1))
        total += size
        if i + 1 == len(made) or total + made[i + 1][3] > READY:
            out.extend(flash(row))
            row, total = [], 0.0
    return out


def _size(items: list, frame: Frame) -> float:
    """The box around the items, as a share of the slide."""
    boxes = [extents(it.subpaths) for it in items]
    lo, hi = np.min([b[0] for b in boxes], axis=0), np.max([b[1] for b in boxes], axis=0)
    return float(np.prod(hi - lo)) / (frame.fw * frame.fh)


def _written(w, nm, how, fin, t_ms, put, xml, effects):
    """Write & co: pieces of outline, then the whole outline fades while the filled shape fades in."""
    out, prog, km, k0, k1 = how["out"], how["prog"], how["km"], how["k0"], how["k1"]
    for k in range(1, km):
        if prog[k] - prog[k - 1] < 1e-6:
            continue
        sps = _sub_paths_multi(fin.subpaths, prog[k - 1], prog[k])
        if sps:
            put(replace(out, subpaths=sps, closed=[False] * len(sps)), f"{nm}+{k}", t_ms[k], t_ms[km], SIMPLIFY_PX)
    ramp = _ramp(t_ms[k0], t_ms[k1], how["smooth"])
    sx, ids = w.shape(replace(out, subpaths=fin.subpaths, closed=list(fin.closed)), f"{nm}@outline", SIMPLIFY_PX)
    xml.append(sx)
    t1 = max(t_ms[k1], t_ms[km] + 20)
    fade = _ramp(t_ms[km], t1, how["smooth"])
    for i in ids:
        effects.append(move(i, {"opacity": (fade[0], [1 - v for v in fade[1]])}, t_ms[-1], t_ms[km], t1))
    if _drawn(fin):
        sx, ids = w.shape(fin, nm)
        xml.append(sx)
        for i in ids:
            effects.append(move(i, {"opacity": ramp}, t_ms[-1], t_ms[k0]))


def _ramp(t0: float, t1: float, smooth: bool) -> tuple[list[float], list[float]]:
    from manim.utils.rate_functions import smooth as ease

    t1 = max(t1, t0 + 20)
    if not smooth:
        return [t0, t1], [0.0, 1.0]
    ks = np.linspace(0, 1, 9)
    return [float(t0 + k * (t1 - t0)) for k in ks], [float(ease(k)) for k in ks]


def compile_impress(
    ir: SceneIR,
    opts: CompileOptions,
    out_path: str,
    heading: Heading | None = None,
    notes: str = "",
    auto_start: bool = False,
    extra_tags: dict | None = None,
    embed_source: bool = True,
    on_play=None,
) -> Report:
    """Like compiler.compile_scene, for Impress. ``opts.mode`` and ``opts.densify`` have no meaning here."""
    frame = Frame(ir.frame_width, ir.frame_height, opts.slide_width_emu)
    w = ImpressWriter(frame, ir.background, heading)
    rep = Report()
    start = solid_lines([ir.initial], ir.background)[0]
    first = "".join(w.shape(it, it.name, animated=False)[0] for it in start.items if _drawn(it))
    slides = [{"xml": first, "effects": [], "leave": None, "tags": {"M2P_ROLE": "start"}}]
    pause = 0.0

    for play in ir.plays:
        if on_play:
            on_play(play.index, len(ir.plays))
        if play.kind == "wait" and len(play.frames) <= 1:
            pause += play.run_time * 1000 if opts.pacing == "auto" else 0
            continue
        lead = "auto" if auto_start and not rep.plays else starts_by(play, ir, opts)
        fps = opts.flip_fps
        exact = solid_lines(play.frames, ir.background)
        frames = _subsample(exact, ir.fps, fps)
        step = plan(frames, frame)
        reasons = []
        copies = _copies(step, frames, _phases(frames)[0])
        moving = sum(1 for parts in step.motions.values() for m in parts if not m.passing)
        photos = any(getattr(it, "image_key", "") for f in frames for it in f.items)  # paint() draws shapes only
        if not photos and (moving > MAX_MOVING or copies * MIN_FPS / fps > MAX_COPIES):
            step = as_pictures(frames)
            reasons.append(f"{len(step.copied)} objects change at once: shown as pictures while they do")
        else:
            if copies > MAX_COPIES:
                fps = max(MIN_FPS, fps * MAX_COPIES / copies)
                frames = _subsample(exact, ir.fps, fps)
                step = plan(frames, frame)
                copies = _copies(step, frames, _phases(frames)[0])
            if copies:
                reasons.append(
                    f"{len(step.copied)} objects change form: {copies} copies at {fps:.0f} frames per second"
                )
        xml, effects = animated_slide(w, frames, step)
        slides[-1]["leave"] = pause if lead == "auto" else None
        pause = 0.0
        slides.append({"xml": xml, "effects": effects, "leave": None, "tags": {**play_tags(play), "M2P_ROLE": "play"}})
        rep.plays.append(
            {
                "index": play.index,
                "animations": play.animations,
                "run_time": play.run_time,
                "strategy": "pictures" if step.pictures else "copies" if copies else "effects",
                "reasons": reasons,
                "moving": len(step.motions),
                "copies": 0 if step.pictures else copies,
                "slides": len(slides),
            }
        )
    if pause:
        slides[-1]["leave"] = pause

    add_scene_tags([s["tags"] for s in slides], ir, opts, uuid.uuid4().hex[:12], extra_tags, embed_source)
    for s in slides:
        w.add_slide(s["xml"], s["effects"], s["leave"], s["tags"], notes)
        rep.shapes += s["xml"].count("<draw:path") + s["xml"].count("<draw:frame")
        rep.timing_events += len(s["effects"])
    rep.slides = len(slides)
    w.save(out_path, {**ir.images, **w.drawn})
    return rep
