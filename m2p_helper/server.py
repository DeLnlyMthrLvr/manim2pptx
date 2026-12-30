"""The local helper: serves the add-in's pages and the JSON API on https://localhost:8765.

Security model (the helper runs code, so it must only obey the add-in, and only run code you agreed to):
  * binds 127.0.0.1 only;
  * the Host header must name this server (defeats DNS rebinding);
  * every /api call needs the per-install key in X-M2P-Token. The key reaches the add-in in its page
    address, from the manifest (a private file); the pages this server serves never contain it, since any
    program or user on this computer can connect. A custom header forces a CORS preflight that this server
    never approves for foreign origins;
  * an Origin header, when present, must be this server or an origin listed in config.json;
  * pages may only be framed by Office hosts, and may not run inline script (Content-Security-Policy);
  * code stored in a presentation runs only once you agreed to it (trust.py).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import importlib.metadata as md
import json
import mimetypes
import os
import re
import secrets
import select
import ssl
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .bridge import Bridge, BridgeError
from .install import describe as install_describe
from .install import info as install_info
from .live import Live, vscode_running
from .palettes import Palettes
from .private import private_dir, write_private
from .sources import preset_source, scene_source
from .trust import TrustStore
from .vscode_ext import ensure_in_background as ensure_vscode_extension

ADDIN_DIR = Path(__file__).resolve().parent / "web"
THUMBS_DIR = Path(__file__).resolve().parent / "thumbs"
ICONS_DIR = Path(__file__).resolve().parent / "icons"
CONF = Path(os.environ.get("M2P_HOME", Path.home() / ".manim2pptx"))
MAX_BODY = 100 * 1024 * 1024
MAX_DECK = 1024 * 1024 * 1024  # a whole presentation, sent as it is and kept on disk while it is read
FRAME_ANCESTORS = (
    "'self' https://*.officeapps.live.com https://*.office.com https://*.office365.com "
    "https://*.sharepoint.com https://*.microsoft.com https://*.cloud.microsoft https://*.office.net"
)
# No inline script or inline event handlers: text from a presentation that slipped into the page as HTML
# could not run. Office.js comes from Microsoft's hosts (and may use eval); everything else is this server's.
OFFICE_SCRIPTS = (
    "https://appsforoffice.microsoft.com https://*.microsoft.com https://*.office.net https://*.officeapps.live.com"
)
PAGE_CSP = (
    f"default-src 'self'; script-src 'self' 'unsafe-eval' {OFFICE_SCRIPTS}; style-src 'self' 'unsafe-inline'; "
    f"img-src 'self' data: blob:; connect-src 'self' {OFFICE_SCRIPTS}; frame-src 'self' {OFFICE_SCRIPTS}; "
    f"object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors {FRAME_ANCESTORS}"
)


def token() -> str:
    """The add-in's key. It reaches the add-in in the page address from the manifest (also private), never
    in a page the helper serves, since anyone on this computer can connect to the helper."""
    private_dir(CONF)
    f = CONF / "token"
    if not f.exists():
        write_private(f, secrets.token_urlsafe(32))
    return f.read_text().strip()


def load_config() -> dict:
    f = CONF / "config.json"
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except (OSError, ValueError):
        return {}


class Helper:
    """Shared state: job manager, catalog, token."""

    def __init__(self, port: int, workers: int, scheme: str):
        import m2p_presets

        from .jobs import JobManager

        self.port, self.scheme = port, scheme
        self.token = token()
        self.config = load_config()
        self.presets = m2p_presets
        m2p_presets.load_user_presets()
        self.jobs = JobManager(workers=workers, cache_dir=CONF / "cache", user_dir=m2p_presets.USER_DIR)
        self.live = Live(CONF / "live")
        self.trust = TrustStore(CONF / "trusted.json")
        self.palettes = Palettes(CONF / "palettes.json")
        self.jobs.on_done = self._trust_output
        self.bridge = Bridge()  # to the extension in LibreOffice Impress
        self.tickets: dict[str, float] = {}  # one-time stand-ins for the key, with the time they expire

        self.install = install_info()  # which copy runs, and whether `git pull` reaches it
        self.origins = {f"{scheme}://localhost:{port}", f"{scheme}://127.0.0.1:{port}"} | set(
            self.config.get("origins", [])
        )
        self.hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        self.started = time.time()

    def _trust_output(self, job) -> None:
        """Code that was allowed to run is stored in its slides with the helper modules it imported, which can
        differ from those sent: trust it as stored too, so updating it later doesn't ask again."""
        spec, res = job.spec, job.result or {}
        if spec.get("kind") == "code" and self.trust.trusted(spec.get("source", ""), spec.get("deps")):
            self.trust.add(spec["source"], res.get("deps") or {})

    def ticket(self) -> str:
        """Opens the panel in a browser once, within a minute. A browser's address is on its command line, where
        other users of this computer can see it, so the key itself doesn't go there."""
        t = secrets.token_urlsafe(24)
        self.tickets[t] = time.time() + 60
        return t

    def redeem(self, ticket: str) -> str | None:
        return self.token if time.time() < self.tickets.pop(ticket, 0) else None

    def catalog(self) -> dict:
        items = self.presets.catalog()
        for d in items:
            d["thumb"] = f"/thumbs/{d['id']}.jpg" if (THUMBS_DIR / f"{d['id']}.jpg").exists() else None
        return {
            "categories": self.presets.CATEGORIES,
            "presets": items,
            "user_errors": dict(self.presets.USER_ERRORS),
            "user_dir": str(self.presets.USER_DIR),
        }


class Handler(BaseHTTPRequestHandler):
    server_version = f"m2p-helper/{__version__}"
    protocol_version = "HTTP/1.1"
    timeout = 60  # an idle kept-alive connection gives its thread back after a minute
    H: Helper = None  # set by serve()

    def log_message(self, fmt, *args):  # quieter log: method, path, status
        if os.environ.get("M2P_LOG"):
            sys.stderr.write("[m2p] " + fmt % args + "\n")

    # ------------------------------------------------------------------ plumbing
    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self.H.hosts

    def _origin_ok(self) -> bool:
        o = self.headers.get("Origin")
        return o is None or o in self.H.origins

    def _common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        o = self.headers.get("Origin")
        if o and o in self.H.origins:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")

    def _json(self, code: int, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self._common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code: int, msg: str, **extra):
        self._json(code, {"error": msg, **extra})

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("bad Content-Length") from None
        if not 0 <= n <= MAX_BODY:
            raise ValueError("request too large")
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            raise ValueError("the request body is not valid JSON") from None
        if not isinstance(body, dict):
            raise ValueError("the request body must be a JSON object")
        return body

    def _keep(self, job_id: str, q: dict):
        """A finished job's slides with what you added to the old ones (keep.py). The body is the presentation
        itself (.pptx bytes); ?slides= says which slides are the animation's, ?uid= which animation it is."""
        from .keep import DeckChanged, keep

        with tempfile.TemporaryFile() as f:
            left = int(self.headers.get("Content-Length") or 0)
            if not 0 < left <= MAX_DECK:
                raise ValueError("the presentation is too large to read")
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    raise ValueError("the presentation did not arrive completely")
                f.write(chunk)
                left -= len(chunk)
            job = self.H.jobs.get(job_id)
            if job is None or job.state != "done" or not job.result or "pptx_b64" not in job.result:
                return self._err(404, "no slides for this job")
            numbers = [int(n) for n in q.get("slides", [""])[0].split(",") if n.isdigit()]
            try:
                data, report = keep(
                    f, numbers, q.get("uid", [""])[0], base64.b64decode(job.result["pptx_b64"]), self._notes_for
                )
            except DeckChanged as e:
                return self._err(409, str(e))
            except zipfile.BadZipFile:
                raise ValueError("the presentation could not be opened") from None
        report["report"] = job.result.get("report")
        return self._json(200, {"pptx_b64": base64.b64encode(data).decode("ascii"), **report})

    def _notes_for(self, tags: dict) -> str | None:
        """The notes an older version wrote on a preset's slides, to tell them from yours."""
        from .engine import preset_notes

        cls = self.H.presets.REGISTRY.get(tags.get("M2P_PRESET", ""))
        try:
            return preset_notes(cls, json.loads(tags.get("M2P_VALUES", "{}"))) if cls else None
        except (ValueError, AttributeError, TypeError):
            return None

    def _there(self) -> bool:
        """Is the other end still connected? While it waits for an answer it sends nothing, so anything to read
        is the end of the connection."""
        return not select.select([self.connection], [], [], 0)[0]

    def _authorized(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-M2P-Token", ""), self.H.token)

    def _guard(self, api: bool) -> bool:
        if not self._host_ok():
            self._err(421, "wrong host")
            return False
        if not self._origin_ok():
            self._err(403, "origin not allowed")
            return False
        if api and not self._authorized():
            self._err(401, "missing or wrong key: open the add-in from PowerPoint's Manim tab, or with m2p open")
            return False
        return True

    # ------------------------------------------------------------------ verbs
    def do_OPTIONS(self):
        if not self._host_ok() or not self._origin_ok():
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self._common_headers()
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-M2P-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        p = url.path
        if p.startswith("/api/"):
            if not self._guard(True):
                return None
            try:
                return self._api_get(p, parse_qs(url.query))
            except Exception as e:  # noqa: BLE001
                return self._err(500, f"{type(e).__name__}: {e}")
        if not self._guard(False):
            return None
        if p in ("/", "/studio"):
            self.send_response(302)
            self.send_header("Location", "/addin/taskpane.html?studio=1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if p.startswith("/thumbs/"):
            return self._static(THUMBS_DIR, p[len("/thumbs/") :])
        if p.startswith("/icons/"):
            return self._static(ICONS_DIR, p[len("/icons/") :])
        if p.startswith("/addin/"):
            return self._static(ADDIN_DIR, p[len("/addin/") :])
        self._err(404, "not found")

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/api/key":  # the one call without the key: it brings a ticket instead
            if not self._guard(False):
                return None
            try:
                key = self.H.redeem(str(self._body().get("ticket", "")))
            except ValueError as e:
                return self._err(400, str(e))
            return self._json(200, {"key": key}) if key else self._err(401, "this ticket was used or has expired")
        if not p.startswith("/api/") or not self._guard(True):
            if not p.startswith("/api/"):
                self._err(404, "not found")
            return None
        try:
            m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/keep", p)
            if m:
                return self._keep(m.group(1), parse_qs(urlparse(self.path).query))
            body = self._body()
            return self._api_post(p, body)
        except ValueError as e:
            return self._err(400, str(e))
        except Exception as e:  # noqa: BLE001
            return self._err(500, f"{type(e).__name__}: {e}")

    def do_DELETE(self):
        p = urlparse(self.path).path
        if not self._guard(True):
            return None
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})", p)
        if not m:
            return self._err(404, "not found")
        return self._json(200, {"cancelled": self.H.jobs.cancel(m.group(1))})

    # ------------------------------------------------------------------ static files
    def _static(self, base: Path, rel: str):
        rel = rel.split("?")[0]
        target = (base / rel).resolve()
        if base.resolve() not in target.parents or not target.is_file():
            return self._err(404, "not found")
        data = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".html":
            cmds = json.dumps({"presets": sorted(self.H.presets.REGISTRY), "categories": self.H.presets.CATEGORIES})
            cmds = cmds.replace("<", "\\u003c")  # inside a <script type="application/json"> block
            data = (
                data.decode("utf-8")
                .replace("%%M2P_VERSION%%", __version__)
                .replace("%%M2P_COMMANDS%%", cmds)
                .encode("utf-8")
            )
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        self.send_response(200)
        self._common_headers()
        self.send_header("Content-Type", ctype)
        if target.suffix == ".html":
            self.send_header("Content-Security-Policy", PAGE_CSP)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------ API
    def _api_get(self, p: str, q: dict):
        H = self.H
        if p == "/api/health":
            st = H.jobs.status()
            return self._json(
                200,
                {
                    "ok": True,
                    "version": __version__,
                    "install": H.install,
                    # the clone has moved on since this helper started (pulled without `m2p restart`)
                    "behind": _behind(H.install),
                    "manim": _ver("manim"),
                    "python": sys.version.split()[0],
                    "uptime_s": round(time.time() - H.started),
                    "workers": st["workers"],
                    "queued": st["queued"],
                    "ready": any(w["ready"] for w in st["workers"]),
                    # the Manim tab: current, or waiting for PowerPoint to close to show new buttons
                    "ribbon": getattr(H, "ribbon", None) and H.ribbon.status(),
                },
            )
        if p == "/api/palettes":
            return self._json(200, H.palettes.all())
        if p == "/api/presets":
            return self._json(200, H.catalog())
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})", p)
        if m:
            job = H.jobs.get(m.group(1))
            if job is None:
                return self._err(404, "unknown job (the helper may have restarted)")
            return self._json(200, job.public(with_pptx=False))
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/(pptx|odp)", p)
        if m:
            job, key = H.jobs.get(m.group(1)), f"{m.group(2)}_b64"
            if job is None or job.state != "done" or not job.result or key not in job.result:
                return self._err(404, "no slides for this job")
            return self._json(200, {key: job.result[key], "report": job.result.get("report")})
        m = re.fullmatch(r"/api/source/([a-z0-9_]+)", p)
        if m:
            return self._json(200, {"source": preset_source(H.presets, m.group(1))})
        if p == "/api/completions":
            return self._json(200, {"words": completion_words()})
        if p == "/api/live/file":
            try:
                names = [n for n in q.get("deps", [""])[0].split(",") if n]
                folder, f = H.live.resolve(q.get("file", [""])[0])
                state = {**folder.state(f, names), "file": H.live.rel(f)}
                # editor: the file is open in a VS Code tab (None: no extension to say); vscode: VS Code is running
                return self._json(200, {**state, "editor": H.live.editor_open(f), "vscode": vscode_running()})
            except (ValueError, OSError) as e:
                return self._err(404, str(e))
        if p == "/api/impress/events":
            return self._json(200, H.bridge.events(self._there))
        if p == "/api/user-presets":
            d = H.presets.USER_DIR
            files = sorted(x.name for x in d.glob("*.py")) if d.is_dir() else []
            return self._json(200, {"dir": str(d), "files": files, "errors": dict(H.presets.USER_ERRORS)})
        return self._err(404, "not found")

    def _api_post(self, p: str, body: dict):
        H = self.H
        if p == "/api/jobs":
            spec = _clean_spec(body)
            if spec["kind"] == "code":
                if body.get("trust") is True:  # you wrote it, or agreed to run it: remembered
                    H.trust.add(spec["source"], spec["deps"])
                elif not H.trust.trusted(spec["source"], spec["deps"]):
                    return self._err(
                        403,
                        "this code came with the presentation and has not been allowed to run on this computer",
                        untrusted=True,
                    )
            job = H.jobs.submit(spec)
            return self._json(202, job.public())
        if p == "/api/ticket":
            return self._json(200, {"ticket": H.ticket()})
        if p == "/api/impress/call":  # the panel asks Impress for something
            args = body.get("args") if isinstance(body.get("args"), dict) else {}
            try:
                return self._json(200, {"result": H.bridge.call(str(body.get("op", "")), args)})
            except BridgeError as e:
                return self._err(409, str(e))
        if p == "/api/impress/theme":
            from .theme import make_theme

            try:
                got = H.bridge.call("theme", {})
            except BridgeError as e:
                return self._err(409, str(e))
            slide = got.pop("slide")
            return self._json(200, {"theme": make_theme(**got), "slide": slide})
        if p == "/api/impress/next":  # the extension waits for work, and reports it done
            return self._json(200, H.bridge.next(self._there))
        if p == "/api/impress/done":
            H.bridge.done(body.get("id"), body.get("result"), body.get("error"))
            return self._json(200, {})
        if p == "/api/impress/command":  # a choice from its menu
            return self._json(200, {"panel": H.bridge.command(str(body.get("command", ""))), "ticket": H.ticket()})
        if p == "/api/palettes":  # your own palettes, the whole list
            return self._json(200, {"custom": H.palettes.save(body.get("custom"))})
        if p == "/api/trust":  # has this code been allowed to run here? (asks nothing, runs nothing)
            deps = body.get("deps") if isinstance(body.get("deps"), dict) else {}
            return self._json(200, {"trusted": H.trust.trusted(str(body.get("source", "")), deps)})
        if p == "/api/validate":
            cls = H.presets.REGISTRY.get(body.get("preset", ""))
            if cls is None:
                return self._err(404, "unknown preset")
            _, errors = H.presets.validate_all(cls.full_schema(), body.get("values") or {})
            return self._json(200, {"errors": errors})
        if p == "/api/live/open":
            # write the animation's code to the live folder; open it in VS Code at the slide's line
            # in the folder of this presentation only, which is all VS Code is given to open
            name, uid = str(body.get("name") or "animation"), str(body.get("uid") or "x")
            folder = H.live.deck(str(body.get("deck") or ""), str(body.get("deck_title") or ""))
            f = folder.write(name, uid, str(body.get("source", "")))
            deps = body.get("deps") or {}
            dep_report = folder.write_deps({str(k): str(v) for k, v in deps.items()}) if isinstance(deps, dict) else {}
            line = int(body.get("line") or 1)
            running = vscode_running()
            want = body.get("open", True)  # "if-running": follow the slides in VS Code, but never relaunch it
            if want is True and not os.environ.get("M2P_NO_VSCODE_EXT"):
                ensure_vscode_extension(CONF, wait=15)  # once per version; it tells us when the file is closed
            opened = folder.open_in_vscode(f, line) if want is True or (want == "if-running" and running) else False
            state = {**folder.state(f, list(deps)), "file": H.live.rel(f), "opened": opened, "folder": str(folder.root)}
            state.update(dep_report)
            state["vscode"] = True if opened else running
            state["editor"] = H.live.editor_open(f)
            return self._json(200, {**state, "url": f"vscode://file/{f.as_posix()}:{line}"})
        if p == "/api/scene-source":
            try:
                return self._json(200, scene_source(H.presets, body.get("preset", ""), body.get("values") or {}))
            except ValueError as e:
                return self._err(404, str(e))
        if p == "/api/theme":
            from .theme import read_theme

            try:
                data = base64.b64decode(body.get("pptx_b64", ""), validate=True)
            except (binascii.Error, ValueError):
                return self._err(400, "pptx_b64 is not base64")
            try:
                return self._json(200, read_theme(data))
            except Exception as e:  # noqa: BLE001
                return self._err(422, f"could not read the presentation's theme: {e}")
        if p == "/api/user-presets":
            name = str(body.get("name", ""))
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", name):
                return self._err(400, "name: letters, digits and _ only, starting with a letter")
            src = str(body.get("source", ""))
            if "class " not in src or "Preset" not in src:
                return self._err(400, "the code must define a class based on Preset (see the Code view's template)")
            d = H.presets.USER_DIR
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{name}.py").write_text(src, encoding="utf-8")
            H.presets.load_user_presets()
            H.jobs.restart_workers()
            errs = dict(H.presets.USER_ERRORS)
            return self._json(200, {"saved": f"{name}.py", "errors": errs})
        if p == "/api/cancel-group":
            n = 0
            for j in list(H.jobs.jobs.values()):
                if j.group == body.get("group") and j.state in ("queued", "running"):
                    n += H.jobs.cancel(j.id)
            return self._json(200, {"cancelled": n})
        return self._err(404, "not found")


def _ver(pkg):
    try:
        return md.version(pkg)
    except md.PackageNotFoundError:
        return None


def _clean_spec(body: dict) -> dict:
    """Only the fields the engine reads, with sizes bounded."""
    kind = body.get("kind", "preset")
    if kind not in ("preset", "code"):
        raise ValueError("kind must be preset or code")
    spec = {
        "kind": kind,
        "values": body.get("values") or {},
        "theme": body.get("theme") or {},
        "options": body.get("options") or {},
        "group": str(body["group"])[:100] if body.get("group") else None,
    }
    for k in ("values", "theme", "options"):
        if not isinstance(spec[k], dict):
            raise ValueError(f"{k} must be an object")
    if kind == "preset":
        spec["preset"] = str(body.get("preset", ""))
    else:
        src = str(body.get("source", ""))
        if len(src) > 500_000:
            raise ValueError("code too long")
        spec["source"], spec["scene"] = src, body.get("scene") or None
        deps = body.get("deps") or {}
        if not isinstance(deps, dict) or sum(len(str(v)) for v in deps.values()) > 2_000_000:
            raise ValueError("deps must be a few helper modules: {name: source}")
        spec["deps"] = {str(k): str(v) for k, v in deps.items()}
        files = body.get("files") or {}
        if not isinstance(files, dict) or sum(len(str(v)) for v in files.values()) > 40_000_000:
            raise ValueError("files must be {relative path: base64}, at most about 30 MB")
        spec["files"] = {str(k): str(v) for k, v in files.items()}
    opts = spec["options"]
    allowed = {
        "pacing",
        "mode",
        "slide_w",
        "slide_h",
        "fps",
        "preview",
        "compile",
        "preview_width",
        "anim_width",
        "app",
    }
    spec["options"] = {k: v for k, v in opts.items() if k in allowed}
    if spec["options"].get("pacing") not in (None, "click", "auto", "markers"):
        raise ValueError("pacing must be click, auto or markers")
    if spec["options"].get("preview") not in (None, "none", "still", "animation"):
        raise ValueError("preview must be none, still or animation")
    if spec["options"].get("mode") not in (None, "auto", "morph", "flipbook"):
        raise ValueError("mode must be auto, morph or flipbook")
    if spec["options"].get("app") not in (None, "powerpoint", "impress"):
        raise ValueError("app must be powerpoint or impress")
    for k, lo, hi in (("fps", 1, 60), ("preview_width", 64, 2400), ("anim_width", 64, 1600)):
        v = spec["options"].get(k)
        if v is not None and not (isinstance(v, (int, float)) and lo <= v <= hi):
            raise ValueError(f"{k} must be a number from {lo} to {hi}")
    if body.get("no_cache"):
        spec["no_cache"] = True
    if body.get("tex_strict"):  # a preset's own code, edited: its LaTeX keeps the presets' file rules
        spec["tex_strict"] = True
    return spec


_WORDS: list | None = None


def completion_words() -> list:
    """Names the code editor completes: Manim's public API and the presets' helpers (computed once)."""
    global _WORDS
    if _WORDS is None:
        import manim

        from m2p_presets.core import Preset

        words = [
            {
                "label": n,
                "type": "class" if isinstance(getattr(manim, n), type) else "constant" if n.isupper() else "function",
            }
            for n in dir(manim)
            if not n.startswith("_")
        ]
        mine = [
            n for n in vars(Preset) if not n.startswith("_") and not n.isupper() and n not in ("construct", "setup")
        ]
        words += [
            {"label": n, "type": "method", "detail": "preset helper"} for n in sorted(set(mine) | {"p", "theme", "fg"})
        ]
        _WORDS = words
    return _WORDS


def make_ssl_context(cert: Path, key: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(key))
    return ctx


def _trim_log(f: Path, limit: int = 5 * 2**20, keep: int = 2**20) -> None:
    """The macOS login item appends errors to helper.log forever: past `limit`, keep the last `keep` bytes
    in helper.log.1 and empty the log (truncated in place: launchd holds it open)."""
    try:
        if f.stat().st_size <= limit:
            return
        with open(f, "rb") as src:
            src.seek(-keep, os.SEEK_END)
            write_private(f.with_name(f.name + ".1"), src.read())
        os.truncate(f, 0)
    except OSError:
        pass


def _registered() -> bool:
    try:
        return bool(json.loads((CONF / "setup.json").read_text()).get("registered"))
    except (OSError, ValueError):
        return False


def _behind(inst: dict) -> bool:
    from .install import git_commit

    if not inst.get("source") or not inst.get("commit"):
        return False
    now = git_commit(Path(inst["source"]))
    return bool(now) and now != inst["commit"]


class _Server(ThreadingHTTPServer):
    """Each connection's TLS handshake happens in that connection's own thread, with a time limit.

    Wrapping the listening socket instead does the handshake inside accept(), on the one thread that
    serves everyone: a single connection that opens but never speaks (browsers open spare ones) then
    freezes the whole helper, and every other request times out."""

    daemon_threads = True
    tls: ssl.SSLContext | None = None

    def finish_request(self, request, client_address):
        if self.tls is None:
            return super().finish_request(request, client_address)
        request.settimeout(10)
        try:
            conn = self.tls.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError):
            with contextlib.suppress(OSError):
                request.close()
            return
        try:
            super().finish_request(conn, client_address)
        finally:
            with contextlib.suppress(OSError):
                conn.close()

    def handle_error(self, request, client_address):  # a client that went away is not news
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            super().handle_error(request, client_address)


def serve(
    port: int = 8765,
    workers: int = 2,
    http: bool = False,
    cert: Path | None = None,
    key: Path | None = None,
    ready_event: threading.Event | None = None,
):
    scheme = "http" if http else "https"
    _trim_log(CONF / "helper.log")
    Handler.H = Helper(port, workers, scheme)
    from . import ribbon

    Handler.H.ribbon = ribbon.Watch(CONF / "manifest.xml", CONF, _registered).start()
    httpd = _Server(("127.0.0.1", port), Handler)
    if not http:
        cert = cert or CONF / "certs" / "localhost.pem"
        key = key or CONF / "certs" / "localhost-key.pem"
        if not cert.exists():
            raise SystemExit(f"no certificate at {cert}: run 'm2p setup' first (or start with --http for testing)")
        httpd.tls = make_ssl_context(cert, key)
    print(
        f"{install_describe()} on {scheme}://localhost:{port}  (studio: {scheme}://localhost:{port}/studio)",
        flush=True,
    )
    if ready_event:
        ready_event.set()
    try:
        httpd.serve_forever(poll_interval=0.25)
    finally:
        Handler.H.jobs.shutdown()
