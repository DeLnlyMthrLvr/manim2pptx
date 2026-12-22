"""Bring an older deck up to date (`m2p repair`), without changing its slides.

Decks made before 0.3.1 store each code animation's own source but not the helper modules it imports or
the files it reads, so they only re-render where those files are; decks made before 0.3.0 also lack the
line of code behind each slide, so Live code can't show per-slide code. Repair re-runs each animation
(quickly, at 2 frames a second) with the given folders available, and stores in the deck's tags:
the helpers and files a code animation used, and on every slide the line of the play() that made it.
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

from .safe_xml import parse_part

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
TAG = f"{{{P_NS}}}tag"


def _unpack(val: str | None, default):
    try:
        return json.loads(gzip.decompress(base64.b64decode(val))) if val else default
    except (ValueError, OSError):
        return default


def _set(root, tags: dict, key: str, value: str) -> bool:
    """Set one tag in a tag part; True if it changed."""
    el = tags.get(key)
    if el is not None and el.get("val") == value:
        return False
    if el is None:
        el = tags[key] = etree.SubElement(root, TAG, name=key)
    el.set("val", value)
    return True


def _record(engine, meta: dict, folders: list[Path]):
    """Run one animation at 2 fps; returns its IR (code: the stored code, preset: its generated code)."""
    import m2p_presets
    from manim2pptx.recorder import record_scene

    from .sources import scene_source

    val = lambda k: meta[k].get("val") if k in meta else None  # noqa: E731
    source = val("M2P_SOURCE_GZ_B64")
    if not _is_preset(meta):
        code = gzip.decompress(base64.b64decode(source)).decode("utf-8")
        cls = engine._load_code(
            code, val("M2P_SCENE"), _unpack(val("M2P_DEPS_GZ_B64"), {}), _unpack(val("M2P_FILES_GZ_B64"), {}), folders
        )
        return record_scene(cls, fps=2, params=json.loads(val("M2P_PARAMS") or "{}"), dep_folders=cls._m2p_folders)
    gen = scene_source(m2p_presets, val("M2P_PRESET"), json.loads(val("M2P_VALUES") or "{}"))
    engine._set_env(engine.TEX_PARANOID)  # preset values: LaTeX may not read files (cleanup() restores)
    cls = engine._load_code(gen["source"], gen["scene"])
    return record_scene(cls, fps=2, params={"_theme": json.loads(val("M2P_THEME") or "{}")}, dep_folders=[])


def _is_preset(tags: dict) -> bool:
    kind = tags["M2P_KIND"].get("val") if "M2P_KIND" in tags else None
    return "M2P_PRESET" in tags and kind != "code"


def repair(deck: Path, folders: list[Path], out: Path, say=print, files: bool = True, trust=None) -> dict:
    """`files=False` stores helper modules only, leaving data files (pictures) out: a lighter deck that
    re-renders where those files are. Repairing runs each code animation's code (the caller asks first);
    `trust` (a TrustStore) then remembers that code as allowed, so the add-in doesn't ask again."""
    from manim2pptx.compiler import support_tags

    from . import engine

    zin = zipfile.ZipFile(deck)
    names = [n for n in zin.namelist() if re.fullmatch(r"ppt/tags/tag\d+\.xml", n)]
    parts = {}  # tag part -> (root, {name: element})
    animations: dict[str, list[str]] = {}
    for n in names:
        root = parse_part(zin, n)
        tags = {t.get("name"): t for t in root.iter(TAG)}
        parts[n] = (root, tags)
        if "M2P_SCENE_UID" in tags:
            animations.setdefault(tags["M2P_SCENE_UID"].get("val"), []).append(n)
    work = Path(tempfile.mkdtemp(prefix="m2p_repair_"))
    engine._configure(16 / 9, work)
    try:
        return _repair(zin, parts, animations, folders, out, say, files, trust, engine, support_tags)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _repair(zin, parts, animations, folders, out, say, files, trust, engine, support_tags) -> dict:
    changed: set[str] = set()
    report = {"repaired": 0, "unchanged": 0, "failed": 0, "skipped": 0}

    def is_meta(n):  # the slide holding the animation's code (a code animation) or its values (a preset)
        t = parts[n][1]
        return _is_preset(t) or bool(t["M2P_SOURCE_GZ_B64"].get("val") if "M2P_SOURCE_GZ_B64" in t else None)

    for group in animations.values():
        meta_name = next((n for n in group if is_meta(n)), None)
        if meta_name is None:
            report["skipped"] += 1
            continue
        root, meta = parts[meta_name]
        label = next((meta[k].get("val") for k in ("M2P_SCENE", "M2P_NAME", "M2P_PRESET") if k in meta), meta_name)
        try:
            ir = _record(engine, meta, folders)
            if trust is not None and not _is_preset(meta):
                code = gzip.decompress(base64.b64decode(meta["M2P_SOURCE_GZ_B64"].get("val"))).decode("utf-8")
                deps = _unpack(meta["M2P_DEPS_GZ_B64"].get("val") if "M2P_DEPS_GZ_B64" in meta else None, {})
                trust.add(code, deps)  # as stored before repair: what the add-in will send
                trust.add(code, ir.deps)  # and with the helpers repair stores
        except Exception as e:  # noqa: BLE001
            report["failed"] += 1
            say(f"  ! {label}: {str(getattr(e, 'args', [e])[0]).splitlines()[0][:200]}")
            continue
        finally:
            engine.cleanup()
        before = len(changed)
        stored = []
        if not _is_preset(meta):  # code: helpers and data files travel with it
            for k, v in support_tags(ir.deps, ir.files if files else {}).items():
                if _set(root, meta, k, v):
                    changed.add(meta_name)
            stored = [f"{d}.py" for d in ir.deps] + (list(ir.files) if files else [])
        lines = 0
        for n in group:  # every slide: the line of the play() that made it
            r, tags = parts[n]
            play = tags["M2P_PLAY"].get("val") if "M2P_PLAY" in tags else None
            if play is None or not play.isdigit() or int(play) >= len(ir.plays) or not ir.plays[int(play)].line:
                continue
            if _set(r, tags, "M2P_LINE", str(ir.plays[int(play)].line)):
                changed.add(n)
                lines += 1
        if len(changed) == before:
            report["unchanged"] += 1
            continue
        report["repaired"] += 1
        what = (["stored " + ", ".join(stored)] if stored else []) + ([f"lines on {lines} slides"] if lines else [])
        say(f"  ✓ {label}: {'; '.join(what) or 'updated'}")
    tmp = out.with_suffix(".tmp.pptx")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename in changed:
                data = etree.tostring(parts[item.filename][0], xml_declaration=True, encoding="UTF-8", standalone=True)
            else:
                data = zin.read(item.filename)
            zout.writestr(item, data)
    zin.close()
    tmp.replace(out)
    return report
