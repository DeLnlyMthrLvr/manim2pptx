"""One compile, start to finish: preset or user code -> recorded scene -> .pptx (+ previews).

Runs inside a worker process (see jobs.py). Everything here is synchronous and single-threaded,
because Manim's configuration is global."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENGINE_VERSION = __version__
DEFAULT_SLIDE = (12192000, 6858000)  # 16:9 widescreen, EMU


class JobError(Exception):
    """A failure to report to the user as is (bad parameter, scene error)."""

    def __init__(self, msg: str, *, field: str | None = None, detail: str = ""):
        super().__init__(msg)
        self.field, self.detail = field, detail


def _configure(aspect: float, work: Path):
    from manim import config

    config.frame_height = 8.0
    config.frame_width = 8.0 * aspect
    config.pixel_height = 1080
    config.pixel_width = int(round(1080 * aspect))
    config.media_dir = str(work / "media")
    config.disable_caching = True
    config.verbosity = "ERROR"
    config.progress_bar = "none"
    config.write_to_movie = False
    _share_tex_cache()


TEX_CACHE = Path(os.environ.get("M2P_HOME", Path.home() / ".manim2pptx")) / "cache" / "tex"
_tex_cache_on = False


def _share_tex_cache():
    """Keep compiled LaTeX between jobs. Each job has its own media folder (Manim deletes its LaTeX
    intermediates there as it goes, so workers can't share one), which used to mean compiling every formula
    again on every Update: a scene that redraws a formula each frame spent most of a minute in LaTeX. Finished
    SVGs now go to a shared cache, keyed by Manim's own hash of the full LaTeX source, written atomically."""
    global _tex_cache_on
    if _tex_cache_on:
        return
    import shutil

    import manim.mobject.text.tex_mobject as tex_mobject
    import manim.utils.tex_file_writing as tfw

    original = tfw.tex_to_svg_file

    def tex_to_svg_file(expression, environment=None, tex_template=None):
        tex_file = tfw.generate_tex_file(expression, environment, tex_template)
        shared = TEX_CACHE / (tex_file.stem + ".svg")
        local = tex_file.with_suffix(".svg")
        if not local.exists() and shared.exists():
            with contextlib.suppress(OSError):
                shutil.copyfile(shared, local)
                os.utime(shared)  # recently used: kept when the cache is trimmed
        svg = original(expression, environment, tex_template)
        if not shared.exists():
            with contextlib.suppress(OSError):
                TEX_CACHE.mkdir(parents=True, exist_ok=True)
                tmp = shared.with_name(f"{shared.stem}.{os.getpid()}.tmp")
                shutil.copyfile(svg, tmp)
                os.replace(tmp, shared)
        return svg

    tfw.tex_to_svg_file = tex_mobject.tex_to_svg_file = tex_to_svg_file
    _tex_cache_on = True


def presets_module():
    import m2p_presets

    return m2p_presets


LIB_DIR = Path(os.environ.get("M2P_HOME", Path.home() / ".manim2pptx")) / "lib"  # shared helper modules
_job_paths: list[str] = []  # folders put on sys.path for the job in progress
_job_temp: list[Path] = []  # temporary folders of the job in progress, deleted after it
_job_env: dict[str, str | None] = {}  # environment variables the job changed, with their old values

# TeX's own file-access rules, for presets: their LaTeX comes from form values, possibly from a presentation
# someone else made, so it may not read or write files outside its working folder or run programs.
# (Pattern filters on the text can be got round; these can't.) Code animations are full Python anyway.
TEX_PARANOID = {"openin_any": "p", "openout_any": "p", "shell_escape": "f"}


def _fresh_imports(folders: list[Path], names) -> None:
    """Workers live on between jobs: forget helper modules imported before, so edits to them take effect."""
    roots = [str(f.resolve()) for f in folders if f.exists()]
    for name, mod in list(sys.modules.items()):
        file = getattr(mod, "__file__", None) or ""
        if name in names or any(file.startswith(r) for r in roots):
            del sys.modules[name]


def _write_files(d: Path, files: dict) -> None:
    """Data files stored with the slides ({relative path: base64}), back in place next to the code."""
    for rel, b64 in (files or {}).items():
        target = (d / rel).resolve()
        if d.resolve() not in target.parents:  # no ../ or absolute paths out of the folder
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(b64))


def _load_code(source: str, scene: str | None, deps: dict | None = None, files: dict | None = None, extra=()):
    """Import user code from a temp file (so inspect can find its source) and pick the scene.

    `deps`: helper modules stored with the slides ({name: source}), `files`: data files they read
    ({relative path: base64}); both are written next to the code so imports and reads work.
    `extra`: more folders to find helpers and data in (m2p repair)."""
    from manim import Scene

    d = Path(tempfile.mkdtemp(prefix="m2p_code_"))
    _job_temp.append(d)
    for dep, text in (deps or {}).items():
        if re.fullmatch(r"[A-Za-z_]\w*", dep):
            (d / f"{dep}.py").write_text(str(text), encoding="utf-8")
    _write_files(d, files)
    folders = [d, *[Path(x) for x in extra], LIB_DIR]
    _fresh_imports(folders, set(deps or {}))
    for f in reversed(folders):
        sys.path.insert(0, str(f))
        _job_paths.append(str(f))
    name = "m2p_user_" + hashlib.sha1(source.encode()).hexdigest()[:10]
    f = d / f"{name}.py"
    f.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except ModuleNotFoundError as e:
        raise JobError(_missing_module(e), detail=traceback.format_exc(limit=4)) from e
    except Exception as e:  # noqa: BLE001
        raise JobError(f"the code does not run: {type(e).__name__}: {e}", detail=traceback.format_exc(limit=4)) from e
    scenes = [v for v in vars(mod).values() if isinstance(v, type) and issubclass(v, Scene) and v.__module__ == name]
    if scene:
        cls = getattr(mod, scene, None)
        if cls is None:
            raise JobError(f"no scene called {scene} in the code (found: {', '.join(c.__name__ for c in scenes)})")
        cls._m2p_folders = folders
        return cls
    if len(scenes) != 1:
        raise JobError(
            "the code must define exactly one Scene, or name the one to use"
            f" (found {len(scenes)}: {', '.join(c.__name__ for c in scenes)})"
        )
    scenes[0]._m2p_folders = folders
    return scenes[0]


def _missing_module(e: ModuleNotFoundError) -> str:
    name = (e.name or "").split(".")[0] or "a module"
    return (
        f"the code imports '{name}', which is not installed and not stored with these slides (they were made before "
        f"manim2pptx 0.3.1). Store it in the deck once: close the deck and run `m2p repair <deck.pptx> --from "
        f"<folder with {name}.py>`. Or put {name}.py in {LIB_DIR}."
    )


def run(spec: dict, progress=lambda stage, frac=None: None) -> dict:
    """Run one job; whatever it puts on sys.path is taken off again afterwards."""
    try:
        return _run(spec, progress)
    finally:
        cleanup()


def cleanup() -> None:
    """Leave nothing behind: no folders on sys.path, no helper modules, no temporary files, no changed
    environment (each job's code, helpers and data files used to stay in the temp folder for good)."""
    _fresh_imports([Path(p) for p in _job_paths], ())
    while _job_paths:
        p = _job_paths.pop()
        if p in sys.path:
            sys.path.remove(p)
    while _job_temp:
        shutil.rmtree(_job_temp.pop(), ignore_errors=True)
    for k, old in _job_env.items():
        if old is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = old
    _job_env.clear()


def _set_env(values: dict) -> None:
    for k, v in values.items():
        _job_env.setdefault(k, os.environ.get(k))
        os.environ[k] = v


def _run(spec: dict, progress=lambda stage, frac=None: None) -> dict:
    """spec:
        kind: "preset" | "code"
        preset: id                 (preset)        source, scene (code)
        values: {...}              parameter values
        theme: {...}               Theme fields (optional)
        options: {pacing, mode, slide_w, slide_h, fps, preview: none|still|animation, compile: bool,
                      app: powerpoint|impress}
    returns {"pptx_b64" or "odp_b64" (Impress)?, "report", "still"?, "animation"?, "values", "lines", "timings"}"""
    from manim2pptx import CompileOptions, compile_scene, record_scene
    from manim2pptx.drawingml import Frame
    from manim2pptx.overlay import title_overlay

    t0 = time.time()
    opts = dict(spec.get("options") or {})
    sw, sh = int(opts.get("slide_w") or DEFAULT_SLIDE[0]), int(opts.get("slide_h") or DEFAULT_SLIDE[1])
    if not (1_000_000 <= sw <= 51_206_400 and 1_000_000 <= sh <= 51_206_400):
        raise JobError("slide size out of range")
    work = Path(tempfile.mkdtemp(prefix="m2p_job_"))
    _job_temp.append(work)
    _configure(sw / sh, work)
    theme = dict(spec.get("theme") or {})
    values = dict(spec.get("values") or {})
    preview = opts.get("preview", "none")
    do_compile = bool(opts.get("compile", True))
    fps_given = opts.get("fps")

    progress("preparing", 0.02)
    if spec.get("kind", "preset") == "preset" or spec.get("tex_strict"):  # a preset, or its code from Live code
        from manim import config

        tex_dir = Path(config.get_dir("tex_dir")).resolve()
        tex_dir.mkdir(parents=True, exist_ok=True)
        _set_env({**TEX_PARANOID, "TEXMFOUTPUT": str(tex_dir)})  # absolute paths: only Manim's own folder
    if spec.get("kind", "preset") == "preset":
        pm = presets_module()
        cls = pm.REGISTRY.get(spec.get("preset", ""))
        if cls is None:
            raise JobError(f"unknown preset '{spec.get('preset')}'")
        checked, errors = pm.validate_all(cls.full_schema(), values)
        if errors:
            k = next(iter(errors))
            e = JobError(f"{_label(cls, k)}: {errors[k]}", field=k)
            e.errors = errors
            raise e
        values = checked
        pacing = opts.get("pacing") or "markers"
        name = cls.NAME
        # record through the preset's generated code, so the line numbers stored on each slide match the
        # code the add-in's Live code tab shows (the code is deterministic for given values)
        from .sources import scene_source

        gen = scene_source(pm, cls.ID, values)
        cls = _load_code(gen["source"], gen["scene"])
        notes = preset_notes(cls, values)
    else:
        cls = _load_code(spec.get("source", ""), spec.get("scene") or None, spec.get("deps"), spec.get("files"))
        # values baked into the code (a preset turned into code) count like form values: title, tags
        values = {**dict(getattr(cls, "PARAMS", None) or {}), **values}
        pacing = opts.get("pacing") or "click"
        name = getattr(cls, "NAME", "") or cls.__name__
        notes = (cls.__doc__ or "").strip()
    params = dict(values, _theme=theme)
    # frame rate by purpose: the slides need smooth motion, a still preview only the end state
    if fps_given:
        fps = float(fps_given)
    elif do_compile:
        fps = float(getattr(cls, "FPS", 30))
    else:
        fps = 10.0 if preview == "animation" else 2.0

    progress("recording", 0.1)
    try:
        folders = getattr(cls, "_m2p_folders", []) if spec.get("kind") == "code" else []
        # progress keeps moving on long scenes (the job manager stops a job only when it goes quiet)
        ir = record_scene(
            cls,
            fps=fps,
            params=params,
            dep_folders=folders,
            on_play=lambda n: progress(f"recording:{n}", 0.1 + 0.5 * (1 - 0.93**n)),
        )
    except JobError:
        raise
    except ValueError as e:
        if type(e).__name__ == "ParamError":
            raise JobError(
                f"{_label(cls, e.param)}: {e.msg}" if hasattr(cls, "full_schema") else str(e), field=e.param
            ) from None
        raise _recording_error(e, spec.get("kind", "preset")) from e
    except Exception as e:  # noqa: BLE001
        raise _recording_error(e, spec.get("kind", "preset")) from e
    t_rec = time.time()
    out: dict = {"values": {k: v for k, v in values.items() if not k.startswith("_")}, "warnings": list(ir.warnings)}
    out["lines"] = [p.line for p in ir.plays]
    out["deps"] = dict(
        ir.deps
    )  # helper modules stored with the slides (so the helper can trust what it stored)  # play index -> line of code that called it (Live code, old slides)

    from m2p_presets.core import Theme

    th = Theme.from_dict(theme)
    title = str(values.get("title", "") or "").strip()
    if preview in ("still", "animation"):
        from . import preview as pv

        shown = pv.Title(title, th.text, th.accent(1), th.title_font, sw) if title else None

        progress("preview", 0.6)
        out["still"] = pv.data_url("image/png", pv.still_png(ir, int(opts.get("preview_width", 640)), shown))
        if preview == "animation":
            out["animation"] = pv.data_url("image/webp", pv.animation_webp(ir, int(opts.get("anim_width", 480)), shown))
    t_prev = time.time()

    if do_compile:
        progress("compiling", 0.75)
        copts = CompileOptions(mode=opts.get("mode", "auto"), pacing=pacing, slide_width_emu=sw)
        extra = {
            "M2P_KIND": spec.get("kind", "preset"),
            "M2P_NAME": name,
            "M2P_THEME": json.dumps(theme),
            "M2P_ENGINE": ENGINE_VERSION,
        }
        if spec.get("kind", "preset") == "preset":
            extra.update({"M2P_PRESET": spec["preset"], "M2P_VALUES": json.dumps(out["values"], sort_keys=True)})
        else:
            extra.update({"M2P_VALUES": json.dumps(out["values"], sort_keys=True)})
        kept = {
            "notes": notes,
            "auto_start": True,
            "extra_tags": extra,
            "embed_source": spec.get("kind") == "code",
            "on_play": lambda i, n: progress(f"compiling:{i + 1}/{n}", 0.75 + 0.2 * i / max(1, n)),
        }
        if opts.get("app") == "impress":
            from manim2pptx.impress import Heading, compile_impress

            made, key = work / "out.odp", "odp_b64"
            heading = Heading(title, th.text, th.accent(1), th.title_font) if title else None
            rep = compile_impress(ir, copts, str(made), heading, **kept)
        else:
            made, key = work / "out.pptx", "pptx_b64"
            frame = Frame(ir.frame_width, ir.frame_height, sw)
            look = {"color": th.text, "muted": th.muted, "accent": th.accent(1), "font": th.title_font}
            overlay = title_overlay(frame, title, **look) if title else ""
            rep = compile_scene(ir, copts, str(made), overlay_xml=overlay, **kept)
        out[key] = base64.b64encode(made.read_bytes()).decode("ascii")
        out["report"] = {
            "slides": rep.slides,
            "shapes": rep.shapes,
            "plays": len(rep.plays),
            "strategies": [p["strategy"] for p in rep.plays],
            "warnings": list(ir.warnings),
            "bytes": made.stat().st_size,
        }
    out["timings"] = {
        "record_s": round(t_rec - t0, 2),
        "preview_s": round(t_prev - t_rec, 2),
        "total_s": round(time.time() - t0, 2),
    }
    progress("done", 1.0)
    return out


def preset_notes(cls, values: dict) -> str:
    """The speaker notes written on a preset's slides."""
    notes = cls.NOTES or cls.DESCRIPTION
    with contextlib.suppress(KeyError, IndexError, ValueError):
        notes = notes.format(**{k: _fmt(v) for k, v in values.items()})
    return notes


def _label(cls, name):
    for p in cls.full_schema():
        if p.name == name:
            return p.label
    return name


def _fmt(v):
    if isinstance(v, list):
        return ", ".join(f"{x:g}" if isinstance(x, (int, float)) else str(x) for x in v)
    if isinstance(v, float):
        return f"{v:g}"
    return v


def cache_key(spec: dict) -> str:
    """Same inputs -> same output: preset/code, values, theme, slide size, options, engine version."""
    import manim2pptx

    fields = {
        k: spec.get(k)
        for k in ("kind", "preset", "source", "scene", "values", "theme", "options", "deps", "tex_strict")
    }
    fields["files"] = hashlib.sha256(json.dumps(spec.get("files") or {}, sort_keys=True).encode()).hexdigest()
    if spec.get("kind") == "code":  # helper files in the library count too: editing one must not hit the cache
        from manim2pptx.deps import local_dependencies

        fields["lib"] = local_dependencies(spec.get("source", ""), [LIB_DIR])
    blob = json.dumps(fields, sort_keys=True, default=str)
    return hashlib.sha256(
        (
            blob + ENGINE_VERSION + manim2pptx.__version__
            if hasattr(manim2pptx, "__version__")
            else blob + ENGINE_VERSION
        ).encode()
    ).hexdigest()[:24]


def _latex_problem(text: str) -> str | None:
    """Pull the first LaTeX error ('! ...' plus the offending line) out of manim's log file."""
    m = re.search(r"log file: (\S+\.log)", text)
    if not m or not os.path.exists(m.group(1)):
        return None
    lines = Path(m.group(1)).read_text(encoding="utf-8", errors="replace").splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("! "):
            if "Undefined control sequence" in ln and i + 1 < len(lines):
                cs = re.findall(r"\\[A-Za-z@]+", lines[i + 1])
                if cs:
                    return f"unknown command {cs[-1]}"
            ctx = next((l.strip() for l in lines[i + 1 : i + 8] if re.match(r"l\.\d+", l)), "")
            return ln[2:].strip() + (f" (near: {ctx.split(' ', 1)[-1]})" if ctx else "")
    return None


def _recording_error(e: Exception, kind: str) -> JobError:
    """A readable message for a failure inside construct(): LaTeX problem, or the user's line number."""
    tb = traceback.format_exc(limit=8)
    if isinstance(e, ModuleNotFoundError):
        return JobError(_missing_module(e), detail=tb)
    if isinstance(e, OSError) and getattr(e, "filename", None):
        return JobError(
            f"the code reads a file that is not on this computer: {e.filename}. Pictures and data files are not "
            f"stored with the slides: put the file there, or in {LIB_DIR} and point the code at it.",
            detail=tb,
        )
    text = str(e).strip()
    msg = text.splitlines()[-1] if text else type(e).__name__
    if "latex" in text.lower() or "latex" in type(e).__name__.lower():
        why = _latex_problem(text)
        msg = "LaTeX could not typeset a label" + (f": {why}" if why else "; check the LaTeX fields")
        return JobError(msg, detail=tb)
    if kind == "code":
        line = None
        for fr in traceback.extract_tb(e.__traceback__):
            if os.path.basename(fr.filename).startswith("m2p_user_"):
                line = fr.lineno
        if line:
            msg = f"line {line}: {type(e).__name__}: {msg}"
        else:
            msg = f"{type(e).__name__}: {msg}"
    return JobError(f"the animation failed while recording: {msg}", detail=tb)
