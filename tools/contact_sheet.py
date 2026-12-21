"""Contact sheet of a manim2pptx deck as an audience would see it after each click.

For every slide, the state at the END of its timeline is simulated (Appear/Disappear and native
Fade/zoom/motion effects resolved, like tools/verify_flipbook.py), the result is rendered with
LibreOffice in one pass, and the pages are tiled into JPEG sheets.

    python contact_sheet.py deck.pptx out_prefix [--every-last]   (--every-last: only each scene's last slide)
"""

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
from verify_flipbook import NS, _apply_fade, fade_states, visible_ids

BIG = 10**9


def settled(sld, cx, cy):
    vis = visible_ids(sld, BIG)
    fades = fade_states(sld, BIG, cx, cy)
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
            else:
                _apply_fade(el, op, dx, dy, zm)
            continue
        if vis.get(sid) is False:
            tree.remove(el)
    t = sld.find("p:timing", NS)
    if t is not None:
        sld.remove(t)
    tr = sld.find("p:transition", NS)
    if tr is not None:
        sld.remove(tr)
    return sld


def main():
    src, prefix = sys.argv[1], sys.argv[2]
    z = zipfile.ZipFile(src)
    pres = etree.fromstring(z.read("ppt/presentation.xml"))
    sz = pres.find("p:sldSz", NS)
    cx, cy = int(sz.get("cx")), int(sz.get("cy"))
    names = sorted(
        [n for n in z.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")],
        key=lambda n: int(n[16:-4]),
    )
    tmp = Path(tempfile.mkdtemp())
    out = tmp / "settled.pptx"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in z.infolist():
            data = z.read(i.filename)
            if i.filename in names:
                data = etree.tostring(
                    settled(etree.fromstring(data), cx, cy), xml_declaration=True, encoding="UTF-8", standalone=True
                )
            zo.writestr(i, data)
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(out)],
        capture_output=True,
        timeout=1800,
    )
    subprocess.run(["pdftoppm", "-jpeg", "-r", "40", str(tmp / "settled.pdf"), str(tmp / "p")], check=True)
    pages = sorted(tmp.glob("p-*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
    per, cols = 24, 4
    for s in range(0, len(pages), per):
        chunk = pages[s : s + per]
        ims = [Image.open(p).convert("RGB") for p in chunk]
        w, h = ims[0].size
        rows = (len(ims) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * (w + 6), rows * (h + 22)), "white")
        d = ImageDraw.Draw(sheet)
        for k, im in enumerate(ims):
            x, y = (k % cols) * (w + 6), (k // cols) * (h + 22)
            sheet.paste(im, (x, y + 20))
            d.text((x + 3, y + 3), f"slide {s + k + 1}", fill="black")
        path = f"{prefix}_{s // per + 1}.jpg"
        sheet.save(path, quality=82)
        print(path, len(chunk))


if __name__ == "__main__":
    main()
