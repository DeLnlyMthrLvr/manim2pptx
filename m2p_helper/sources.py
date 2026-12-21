"""Presets as editable Manim source code.

``preset_source`` gives a template for the Code view (a renamed copy you can save as your own preset).
``scene_source`` gives the code of one animation already in a deck: the preset's class with the values it
was made with baked in as ``PARAMS``, so the Slide view can show it, and re-render it, as ordinary code.
"""

from __future__ import annotations

import contextlib
import inspect
import re
import sys

_HEADER = re.compile(r'^(\s+)ID, NAME, CATEGORY = "([^"]+)", "([^"]+)", "([^"]+)"\n', re.M)


def _private_imports(cls) -> str:
    """`from module import _a, _b` for the module's private names the class uses (star imports skip them)."""
    mod = sys.modules[cls.__module__]
    used = set(re.findall(r"(?<![\w.])(_[A-Za-z]\w*)", inspect.getsource(cls)))
    used |= {b.__name__ for b in cls.__bases__ if b.__name__.startswith("_")}
    names = sorted(n for n in used if not n.startswith("__") and n in vars(mod))
    return f"from {cls.__module__} import {', '.join(names)}\n" if names else ""


def _absolute(cls, body: str) -> str:
    """Relative imports inside the class (`from .core import x`) made absolute, so the code runs on its own."""
    package = cls.__module__.rsplit(".", 1)[0]
    return re.sub(r"\bfrom \.(\w*)", lambda m: f"from {package}" + (f".{m[1]}" if m[1] else ""), body)


def _imports(cls) -> str:
    return f"from {cls.__module__} import *  # noqa: F403\n" + _private_imports(cls)


def preset_source(presets, pid: str) -> str:
    """A starting point for the Code view: the preset as a renamed copy you can save as your own."""
    cls = presets.REGISTRY.get(pid)
    if cls is None:
        raise ValueError("unknown preset")
    body = _absolute(cls, inspect.getsource(cls))
    name = cls.__name__
    header = (
        f"# Starting point: the '{cls.NAME}' preset. Edit build(), keep SCHEMA in step with what you use.\n"
        "# Save as a preset (Code view > Save as preset) and it appears in the gallery.\n"
        + _imports(cls)
        + "from m2p_presets.core import P, ParamError, Preset\n\n\n"
    )
    body = re.sub(rf"^class {name}\(", f"class My{name}(", body, count=1, flags=re.M)
    body = _HEADER.sub(lambda m: f'{m[1]}ID, NAME, CATEGORY = "my_{m[2]}", "My {m[3]}", "{m[4]}"\n', body, count=1)
    return header + body


def scene_source(presets, pid: str, values: dict) -> dict:
    """One animation's code: the preset class, unregistered, with ``values`` baked in as PARAMS."""
    cls = presets.REGISTRY.get(pid)
    if cls is None:
        raise ValueError(f"preset '{pid}' is not installed")
    body = _absolute(cls, inspect.getsource(cls))
    schema = cls.full_schema()
    with contextlib.suppress(ValueError):  # typed as the form types them: JSON turns 1.0 into 1
        values = presets.validate(schema, values)
    keep = {p.name for p in schema}
    rows = "".join(f"        {k!r}: {v!r},\n" for k, v in values.items() if k in keep)

    def header(m):
        ind = m[1]
        return (
            f'{ind}NAME, CATEGORY = "{m[3]}", "{m[4]}"\n'
            f"{ind}# The values it was made with. Edit them or build() below.\n"
            f"{ind}PARAMS = {{\n{rows}{ind}}}\n"
        )

    body, n = _HEADER.subn(header, body, count=1)
    if not n:
        raise ValueError(f"cannot turn preset '{pid}' into code")
    source = (
        f'"""{cls.NAME}, as Manim code.\n\n'
        "Edit anything, then Update slides\n"
        "(Ctrl+Enter) to re-render them in place.\n"
        '"""\n\n' + _imports(cls) + "from m2p_presets.core import P, ParamError, Preset\n\n\n" + body
    )
    return {"source": source, "scene": cls.__name__}
