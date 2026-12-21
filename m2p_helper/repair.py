"""Make an older deck's code animations self-contained (`m2p repair`).

Decks made before 0.3.1 store each code animation's own source but not the helper modules it imports or
the files it reads, so they only re-render where those files are. Repair re-runs each animation's stored
code with the given folders available, records what it imports and reads, and stores that in the deck's
tags. The slides themselves are not changed.
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _unpack(val: str | None, default):
    try:
        return json.loads(gzip.decompress(base64.b64decode(val))) if val else default
    except (ValueError, OSError):
        return default


def repair(deck: Path, folders: list[Path], out: Path, say=print, files: bool = True) -> dict:
    """`files=False` stores helper modules only, leaving data files (pictures) out: a lighter deck that
    re-renders where those files are."""
    from manim2pptx.compiler import support_tags
    from manim2pptx.recorder import record_scene

    from . import engine

    zin = zipfile.ZipFile(deck)
    parts = sorted(n for n in zin.namelist() if re.fullmatch(r"ppt/tags/tag\d+\.xml", n))
    new_parts: dict[str, bytes] = {}
    report = {"repaired": 0, "unchanged": 0, "failed": 0}
    engine._configure(16 / 9, Path(tempfile.mkdtemp(prefix="m2p_repair_")))
    for name in parts:
        root = etree.fromstring(zin.read(name))
        tags = {t.get("name"): t for t in root.iter(f"{{{P_NS}}}tag")}
        src_el = tags.get("M2P_SOURCE_GZ_B64")
        if src_el is None or not src_el.get("val"):
            continue
        source = gzip.decompress(base64.b64decode(src_el.get("val"))).decode("utf-8")
        scene = tags["M2P_SCENE"].get("val") if "M2P_SCENE" in tags else None
        label = scene or name
        deps = _unpack(tags["M2P_DEPS_GZ_B64"].get("val") if "M2P_DEPS_GZ_B64" in tags else None, {})
        had_files = _unpack(tags["M2P_FILES_GZ_B64"].get("val") if "M2P_FILES_GZ_B64" in tags else None, {})
        params = json.loads(tags["M2P_PARAMS"].get("val") or "{}") if "M2P_PARAMS" in tags else {}
        try:
            cls = engine._load_code(source, scene, deps, had_files, extra=folders)
            ir = record_scene(cls, fps=2, params=params, dep_folders=cls._m2p_folders)
        except Exception as e:  # noqa: BLE001
            report["failed"] += 1
            say(f"  ! {label}: {getattr(e, 'args', [e])[0]}".splitlines()[0][:200])
            continue
        finally:
            engine.cleanup()
        new = support_tags(ir.deps, ir.files if files else {})
        if all(k in tags and tags[k].get("val") == v for k, v in new.items()):
            report["unchanged"] += 1
            continue
        for k, v in new.items():
            el = tags.get(k)
            if el is None:
                el = etree.SubElement(root, f"{{{P_NS}}}tag", name=k)
            el.set("val", v)
        new_parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        report["repaired"] += 1
        what = [f"{d}.py" for d in ir.deps] + (list(ir.files) if files else [])
        say(f"  ✓ {label}: stored {', '.join(what)}")
    tmp = out.with_suffix(".tmp.pptx")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, new_parts.get(item.filename, zin.read(item.filename)))
    zin.close()
    tmp.replace(out)
    return report
