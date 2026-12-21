"""Metadata round-trip: read M2P tags back out of a .pptx (as the add-in does via
PowerPoint.Tag), recover source + params, edit a param, recompile, confirm the change."""

import base64
import gzip
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def read_tags(pptx):
    z = zipfile.ZipFile(pptx)
    slides = sorted(
        (n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
        key=lambda n: int(re.findall(r"\d+", n)[0]),
    )
    out = []
    for n in slides:
        rels = etree.fromstring(z.read(n.replace("slides/", "slides/_rels/") + ".rels"))
        sld = etree.fromstring(z.read(n))
        tags = {}
        for t in sld.iter(f"{{{P}}}tags"):
            rid = t.get(f"{{{R}}}id")
            tgt = [r.get("Target") for r in rels if r.get("Id") == rid][0]
            part = "ppt/" + tgt.replace("../", "")
            for tag in etree.fromstring(z.read(part)).iter(f"{{{P}}}tag"):
                tags[tag.get("name")] = tag.get("val")
        out.append(tags)
    return out


if __name__ == "__main__":
    src_pptx, scene_param, new_value = sys.argv[1], sys.argv[2], sys.argv[3]
    tags = read_tags(src_pptx)
    uids = {t.get("M2P_SCENE_UID") for t in tags}
    first = tags[0]
    source = gzip.decompress(base64.b64decode(first["M2P_SOURCE_GZ_B64"])).decode()
    params = json.loads(first["M2P_PARAMS"])
    print(f"slides={len(tags)} scene={first['M2P_SCENE']} uid(s)={uids} roles={[t.get('M2P_ROLE') for t in tags]}")
    print(f"recovered source: {len(source)} chars, params={params}")
    params[scene_param] = json.loads(new_value)
    work = Path(tempfile.mkdtemp())
    (work / "scene.py").write_text(source)
    cmd = [
        sys.executable,
        "-W",
        "ignore",
        "-m",
        "manim2pptx",
        str(work / "scene.py"),
        first["M2P_SCENE"],
        "-o",
        str(work / "out.pptx"),
    ]
    cmd += [a for k, v in params.items() for a in ("--param", f"{k}={json.dumps(v)}")]
    subprocess.run(cmd, check=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
    new = read_tags(work / "out.pptx")
    print(
        "re-rendered params:",
        json.loads(new[0]["M2P_PARAMS"]),
        "hash changed:",
        new[0]["M2P_HASH"] != first["M2P_HASH"],
    )
