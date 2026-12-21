"""Ready-made, parameterised Manim animations for the manim2pptx add-in."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path

from .core import CATEGORIES, REGISTRY, SHARED, P, ParamError, Preset, Theme, compile_expr, validate, validate_all

__all__ = [
    "CATEGORIES",
    "REGISTRY",
    "SHARED",
    "P",
    "ParamError",
    "Preset",
    "Theme",
    "compile_expr",
    "validate",
    "validate_all",
    "catalog",
    "load_user_presets",
]

_BUILTIN = ["functions", "calculus", "linalg", "probability", "signals", "three_d", "ml", "equations"]
for _m in _BUILTIN:
    try:
        importlib.import_module(f"{__name__}.{_m}")
    except ModuleNotFoundError as e:  # a category not written yet
        if e.name != f"{__name__}.{_m}":
            raise

USER_DIR = Path(os.environ.get("M2P_HOME", Path.home() / ".manim2pptx")) / "presets"
USER_ERRORS: dict[str, str] = {}


def load_user_presets(folder: Path = USER_DIR) -> list[str]:
    """Import every *.py in the user's preset folder; errors are kept, not raised."""
    loaded = []
    USER_ERRORS.clear()
    if not folder.is_dir():
        return loaded
    for f in sorted(folder.glob("*.py")):
        name = f"m2p_user_preset_{f.stem}"
        try:
            spec = importlib.util.spec_from_file_location(name, f)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            loaded.append(f.stem)
        except Exception as e:  # noqa: BLE001
            USER_ERRORS[f.name] = f"{type(e).__name__}: {e}"
    return loaded


def catalog() -> list[dict]:
    """Every preset's description and schema, ordered by category then name."""
    order = {c: i for i, c in enumerate(CATEGORIES)}
    items = [cls.describe() | {"user": cls.__module__.startswith("m2p_user_preset_")} for cls in REGISTRY.values()]
    return sorted(items, key=lambda d: (order.get(d["category"], 99), d["name"]))
