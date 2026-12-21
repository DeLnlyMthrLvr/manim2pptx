"""Check a flipbook slide mid-animation against Manim's own video frame.

1. Read the slide's timing tree, simulate what PowerPoint shows at time t
   (shapes whose first effect is an entrance start hidden; Appear/Disappear at delays).
2. Strip everything not visible, render the slide with LibreOffice.
3. Extract the MP4 frame at the corresponding scene time with ffmpeg, compare.
"""

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
from lxml import etree
from PIL import Image

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"p": P}


def visible_ids(sld, t_ms):
    events = []
    for par in sld.iter(f"{{{P}}}par"):
        ctn = par.find("p:cTn", NS)
        if ctn is None or ctn.get("presetClass") not in ("entr", "exit"):
            continue
        delay = int(ctn.find("p:stCondLst/p:cond", NS).get("delay"))
        spid = par.find(".//p:spTgt", NS).get("spid")
        events.append((delay, ctn.get("presetClass"), spid))
    first = {}
    for _d, c, s in sorted(events):
        first.setdefault(s, c)
    vis = {s: (c != "entr") for s, c in first.items()}
    for d, c, s in sorted(events, key=lambda e: (e[0], e[1] == "exit")):
        if d <= t_ms:
            vis[s] = c == "entr"
    return vis


A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _ease(p, accel, decel):
    """PowerPoint's time acceleration: constant acceleration over the first `accel` fraction,
    constant deceleration over the last `decel` fraction, linear in between."""
    if accel + decel <= 0:
        return p
    a, d = accel, decel
    vmax = 2.0 / (2.0 - a - d)
    if p < a:
        return 0.5 * vmax * p * p / a
    if p <= 1 - d:
        return 0.5 * vmax * a + vmax * (p - a)
    q = 1 - p
    return 1 - 0.5 * vmax * q * q / d


def fade_states(sld, t_ms, slide_w, slide_h):
    """For shapes with native Fade (+ motion) effects: (opacity, dx_emu, dy_emu) at t."""
    out = {}
    effs = []
    for par in sld.iter(f"{{{P}}}par"):
        ctn = par.find("p:cTn", NS)
        if ctn is None or ctn.get("presetClass") not in ("entr", "exit") or ctn.get("presetID") != "10":
            continue
        delay = int(ctn.find("p:stCondLst/p:cond", NS).get("delay"))
        spid = par.find(".//p:spTgt", NS).get("spid")
        ae = par.find(".//p:animEffect/p:cBhvr/p:cTn", NS)
        dur = int(ae.get("dur"))
        acc, dec = int(ae.get("accel", 0)) / 1e5, int(ae.get("decel", 0)) / 1e5
        mo = par.find(".//p:animMotion", NS)
        path = mo.get("path") if mo is not None else ""
        zs = 1.0
        for an in par.iter(f"{{{P}}}anim"):
            if an.find(".//p:attrName", NS).text == "ppt_w":
                vals = [v.get("val") for v in an.iter(f"{{{P}}}strVal")]
                m = [re.search(r"\*([\d.]+)", v) for v in vals]
                zs = float(next(x.group(1) for x in m if x))
        effs.append((delay, ctn.get("presetClass"), spid, dur, acc, dec, path, zs))
    for delay, cls, spid, dur, acc, dec, path, zs in sorted(effs):
        if t_ms < delay:
            continue
        p = min(1.0, (t_ms - delay) / max(1, dur))
        e = _ease(p, acc, dec)
        op = e if cls == "entr" else 1 - e
        dx = dy = 0.0
        if path:
            nums = [float(x) for x in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", path)]
            (x0, y0, x1, y1) = nums[:4]
            dx, dy = (x0 + (x1 - x0) * e) * slide_w, (y0 + (y1 - y0) * e) * slide_h
        z = zs + (1 - zs) * e if cls == "entr" else 1 + (zs - 1) * e
        out[spid] = (op, dx, dy, z)
    return out


def _apply_fade(el, op, dx, dy, z=1.0):
    for clr in el.iter(f"{{{A}}}srgbClr"):
        old = clr.find(f"{{{A}}}alpha")
        base = int(old.get("val")) if old is not None else 100000
        if old is None:
            old = etree.SubElement(clr, f"{{{A}}}alpha")
        old.set("val", str(int(base * op)))
    for blip in el.iter(f"{{{A}}}blip"):
        am = blip.find(f"{{{A}}}alphaModFix")
        base = int(am.get("amt")) if am is not None else 100000
        if am is None:
            am = etree.SubElement(blip, f"{{{A}}}alphaModFix")
        am.set("amt", str(int(base * op)))
    off = el.find(".//a:off", {"a": A})
    ext = el.find(".//a:ext", {"a": A})
    if off is not None and ext is not None and abs(z - 1) > 1e-4:
        cx, cy = int(ext.get("cx")), int(ext.get("cy"))
        off.set("x", str(int(int(off.get("x")) + cx * (1 - z) / 2)))
        off.set("y", str(int(int(off.get("y")) + cy * (1 - z) / 2)))
        ext.set("cx", str(int(cx * z)))
        ext.set("cy", str(int(cy * z)))
    if off is not None and (dx or dy):
        off.set("x", str(int(int(off.get("x")) + dx)))
        off.set("y", str(int(int(off.get("y")) + dy)))


def render_state(pptx, slide_no, t_ms, out_png):
    z = zipfile.ZipFile(pptx)
    name = f"ppt/slides/slide{slide_no}.xml"
    sld = etree.fromstring(z.read(name))
    vis = visible_ids(sld, t_ms)
    pres = etree.fromstring(z.read("ppt/presentation.xml"))
    sz = pres.find("p:sldSz", NS)
    fades = fade_states(sld, t_ms, int(sz.get("cx")), int(sz.get("cy")))
    tree = sld.find("p:cSld/p:spTree", NS)
    for el in list(tree):
        cnv = el.find(".//p:cNvPr", NS)
        if cnv is None:
            continue
        sid = cnv.get("id")
        if sid in fades:
            op, dx, dy, zm = fades[sid]
            if op <= 0.002:
                tree.remove(el)
                continue
            _apply_fade(el, op, dx, dy, zm)
            continue
        if vis.get(sid) is False:
            tree.remove(el)
    t = sld.find("p:timing", NS)
    if t is not None:
        sld.remove(t)
    # write a copy where every slide is this state (LibreOffice renders all; we take this one)
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "state.pptx"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in z.infolist():
            data = z.read(i.filename)
            if i.filename == name:
                data = etree.tostring(sld, xml_declaration=True, encoding="UTF-8", standalone=True)
            zo.writestr(i, data)
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(out)],
        capture_output=True,
        timeout=300,
    )
    subprocess.run(
        [
            "pdftoppm",
            "-png",
            "-r",
            "144",
            "-f",
            str(slide_no),
            "-l",
            str(slide_no),
            str(tmp / "state.pdf"),
            str(tmp / "s"),
        ],
        check=True,
    )
    png = sorted(tmp.glob("s-*.png"))[0]
    Image.open(png).convert("RGB").resize((1920, 1080)).save(out_png)
    return sum(1 for v in vis.values() if v), len(vis)


def video_frame(mp4, t_s, out_png):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t_s:.4f}", "-i", mp4, "-frames:v", "1", out_png], check=True
    )


def compare(a_png, b_png, out_png):
    a = np.asarray(Image.open(a_png).convert("RGB").resize((1920, 1080))).astype(int)
    b = np.asarray(Image.open(b_png).convert("RGB").resize((1920, 1080))).astype(int)
    d = np.abs(a - b).mean(axis=2)
    side = Image.new("RGB", (1920, 2160))
    side.paste(Image.fromarray(a.astype("uint8")), (0, 0))
    side.paste(Image.fromarray(b.astype("uint8")), (0, 1080))
    side.resize((960, 1080)).save(out_png)
    return float(d.mean()), float((d > 40).mean())


if __name__ == "__main__":
    pptx, slide_no, t_play, mp4, t_scene, tag = (
        sys.argv[1],
        int(sys.argv[2]),
        float(sys.argv[3]),
        sys.argv[4],
        float(sys.argv[5]),
        sys.argv[6],
    )
    work = Path(tempfile.mkdtemp())
    out = Path(__file__).resolve().parents[1] / "verify"
    out.mkdir(exist_ok=True)
    nv, nt = render_state(pptx, slide_no, int(round(t_play * 1000)), str(work / "pptx.png"))
    video_frame(mp4, t_scene, str(work / "mp4.png"))
    m, p = compare(str(work / "mp4.png"), str(work / "pptx.png"), str(out / f"{tag}_mid.png"))
    print(f"{tag}: animated shapes visible {nv}/{nt}  mean abs diff {m:.2f}  px>40 {p:.4f}")
