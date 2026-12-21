"""Gallery thumbnails: each preset's final frame with its default values (`m2p thumbs`)."""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parent / "thumbs"


def build(ids=None, out: Path = OUT, width: int = 400, theme: dict | None = None) -> dict:
    import m2p_presets

    from . import engine

    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for pid in ids or sorted(m2p_presets.REGISTRY):
        try:
            r = engine.run(
                {
                    "kind": "preset",
                    "preset": pid,
                    "values": {},
                    "theme": theme or {},
                    "options": {"preview": "still", "compile": False, "preview_width": width * 2},
                }
            )
            png = base64.b64decode(r["still"].split(",", 1)[1])
            im = Image.open(io.BytesIO(png)).convert("RGB").resize((width, int(width * 9 / 16)), Image.LANCZOS)
            im.save(out / f"{pid}.jpg", "JPEG", quality=82, optimize=True)
            report[pid] = "ok"
        except Exception as e:  # noqa: BLE001
            report[pid] = f"failed: {e}"
        print(f"{pid}: {report[pid]}", flush=True)
    return report


if __name__ == "__main__":
    build(sys.argv[1:] or None)
