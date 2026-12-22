"""Colour palettes for the Look menus: the built-in ones (m2p_presets.core.PALETTES) and your own, which are
kept in ~/.manim2pptx/palettes.json. An animation stores its full colours in its slides, so it re-renders the
same on a computer that doesn't have your palette."""

from __future__ import annotations

import json
import re
from pathlib import Path

HEX = re.compile(r"#[0-9A-Fa-f]{6}")
FIELDS = ("background", "text", "muted", "grid")
MAX_CUSTOM = 50

# Fonts for native slide titles and the footer, ones that come with Microsoft 365 on Windows and Mac (PowerPoint
# substitutes a font it doesn't have). Maths and labels are typeset by LaTeX in its own font.
FONTS = [
    "Aptos",
    "Calibri",
    "Cambria",
    "Arial",
    "Georgia",
    "Times New Roman",
    "Verdana",
    "Trebuchet MS",
    "Tahoma",
    "Garamond",
    "Century Gothic",
    "Gill Sans MT",
    "Franklin Gothic Medium",
    "Consolas",
    "Courier New",
]


def builtin() -> list[dict]:
    from m2p_presets.core import PALETTES

    return [{"id": k, **v, "accents": list(v["accents"])} for k, v in PALETTES.items()]


def clean(p: dict, i: int) -> dict:
    """A custom palette as sent by the add-in, checked; raises ValueError naming the problem."""
    if not isinstance(p, dict):
        raise ValueError("a palette must be an object")
    label = str(p.get("label", "")).strip()[:60] or f"My palette {i + 1}"
    pid = str(p.get("id", "")).strip()
    if not re.fullmatch(r"custom-[a-z0-9]{1,24}", pid):
        raise ValueError(f"palette '{label}': bad id")
    out = {"id": pid, "label": label}
    for k in FIELDS:
        if not HEX.fullmatch(str(p.get(k, ""))):
            raise ValueError(f"palette '{label}': {k} must be a colour like #1A2B3C")
        out[k] = p[k].upper()
    acc = p.get("accents")
    if not isinstance(acc, list) or len(acc) != 6 or not all(HEX.fullmatch(str(a)) for a in acc):
        raise ValueError(f"palette '{label}': it needs six accent colours")
    out["accents"] = [a.upper() for a in acc]
    return out


class Palettes:
    def __init__(self, path: Path):
        self.path = path

    def custom(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text())
            return [clean(p, i) for i, p in enumerate(data.get("custom", []))][:MAX_CUSTOM]
        except (OSError, ValueError, AttributeError):
            return []

    def save(self, items: list) -> list[dict]:
        if not isinstance(items, list) or len(items) > MAX_CUSTOM:
            raise ValueError(f"up to {MAX_CUSTOM} palettes")
        cleaned = [clean(p, i) for i, p in enumerate(items)]
        if len({p["id"] for p in cleaned}) != len(cleaned):
            raise ValueError("two palettes have the same id")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"custom": cleaned}, indent=1))
        tmp.replace(self.path)
        return cleaned

    def all(self) -> dict:
        return {"builtin": builtin(), "custom": self.custom(), "fonts": FONTS}
