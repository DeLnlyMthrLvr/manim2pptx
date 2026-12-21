"""Validate a .pptx's PresentationML parts against ECMA-376 / ISO 29500-4 (transitional) XSDs.

Markup Compatibility: mc:AlternateContent is resolved to its Fallback (what a strict
consumer would read); the Choice branch is separately checked for well-formedness.
"""

import re
import sys
import zipfile
from pathlib import Path

from lxml import etree

XSD_DIR = Path(__file__).resolve().parents[1] / "tests/schemas/ISO-IEC-29500-4"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_schema = None


def schema():
    global _schema
    if _schema is None:
        _schema = etree.XMLSchema(etree.parse(str(XSD_DIR / "pml.xsd")))
    return _schema


def resolve_mce(root):
    for ac in list(root.iter(f"{{{MC}}}AlternateContent")):
        fb = ac.find(f"{{{MC}}}Fallback")
        parent = ac.getparent()
        idx = parent.index(ac)
        parent.remove(ac)
        if fb is not None:
            for i, ch in enumerate(list(fb)):
                parent.insert(idx + i, ch)
    for k in list(root.attrib):
        if k.startswith(f"{{{MC}}}"):
            del root.attrib[k]
    return root


def validate(path):
    errors = []
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if re.match(r"ppt/(slides/slide\d+|presentation|tags/tag\d+)\.xml$", n)]
        for n in sorted(names):
            root = etree.fromstring(z.read(n))
            resolve_mce(root)
            s = schema()
            if not s.validate(root):
                for e in s.error_log:
                    errors.append(f"{n}:{e.line}: {e.message}")
    return names, errors


if __name__ == "__main__":
    for p in sys.argv[1:]:
        names, errs = validate(p)
        print(f"{p}: {len(names)} parts checked, {len(errs)} schema errors")
        for e in errs[:15]:
            print("   ", e[:300])
