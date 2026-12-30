"""What keeps the helper safe: the key, which code may run, what a presentation's data can reach."""

import base64
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from m2p_helper import engine, server  # noqa: E402
from m2p_helper.trust import TrustStore, fingerprint  # noqa: E402

PORT = 8794
BASE = f"http://localhost:{PORT}"
CODE = "from manim import *\nclass A(Scene):\n    def construct(self):\n        self.play(FadeIn(Dot()))\n"


@pytest.fixture(scope="module")
def helper():
    ready = threading.Event()
    threading.Thread(
        target=server.serve, kwargs={"port": PORT, "workers": 1, "http": True, "ready_event": ready}, daemon=True
    ).start()
    assert ready.wait(60)
    yield server.token()
    server.Handler.H.jobs.shutdown()


def call(method, path, body=None, key=None, headers=None):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=body if body is None or isinstance(body, bytes) else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **({"X-M2P-Token": key} if key else {}), **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def wait(key, job_id):
    for _ in range(600):
        job = json.loads(call("GET", f"/api/jobs/{job_id}", key=key)[1])
        if job["state"] not in ("queued", "running"):
            return job
        time.sleep(0.2)
    return job


def test_pages_never_contain_the_key(helper):
    status, body, headers = call("GET", "/addin/taskpane.html")
    assert status == 200 and helper.encode() not in body and b"%%M2P" not in body
    csp = headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert call("GET", "/manifest.xml")[0] == 404  # it would hold the key
    assert call("GET", "/api/health")[0] == 401 and call("GET", "/api/health", key=helper)[0] == 200


def test_helper_files_are_private(helper):
    home = Path(os.environ["M2P_HOME"])
    if os.name != "nt":
        assert home.stat().st_mode & 0o077 == 0
        assert (home / "token").stat().st_mode & 0o077 == 0


def test_manifest_carries_the_key():
    from m2p_helper.manifest import build_manifest

    xml = build_manifest("https://localhost:8765", {"categories": [], "presets": []}, key="abc123")
    assert "taskpane.html?k=abc123" in xml


def test_a_ticket_is_the_key_once(helper):
    """A browser's address shows on its command line, so it carries a ticket, not the key."""
    assert call("POST", "/api/ticket", {})[0] == 401  # only who has the key can make one
    ticket = json.loads(call("POST", "/api/ticket", {}, key=helper)[1])["ticket"]
    assert ticket != helper
    foreign = call("POST", "/api/key", {"ticket": ticket}, headers={"Origin": "https://evil.example"})
    assert foreign[0] == 403
    assert json.loads(call("POST", "/api/key", {"ticket": ticket})[1]) == {"key": helper}
    assert call("POST", "/api/key", {"ticket": ticket})[0] == 401
    late = server.Handler.H.ticket()
    server.Handler.H.tickets[late] = 0
    assert call("POST", "/api/key", {"ticket": late})[0] == 401
    assert call("POST", "/api/impress/call", {"op": "deck"})[0] == 401


def test_code_runs_only_once_allowed(helper):
    spec = {"kind": "code", "source": CODE.replace("Dot()", "Dot(color=RED)"), "options": {"preview": "none"}}
    status, body, _ = call("POST", "/api/jobs", spec, key=helper)
    assert status == 403 and json.loads(body)["untrusted"] is True  # e.g. code from someone's presentation
    assert json.loads(call("POST", "/api/trust", {"source": spec["source"]}, key=helper)[1]) == {"trusted": False}
    status, body, _ = call("POST", "/api/jobs", {**spec, "trust": True}, key=helper)  # you agreed
    assert status == 202
    job = wait(helper, json.loads(body)["id"])
    assert job["state"] == "done", job
    assert json.loads(call("POST", "/api/trust", {"source": spec["source"]}, key=helper)[1]) == {"trusted": True}
    status, body, _ = call("POST", "/api/jobs", spec, key=helper)
    assert status == 202  # remembered: no need to ask again
    wait(helper, json.loads(body)["id"])
    other = {**spec, "deps": {"helpers": "import os"}}  # the same code with different helper modules is new code
    assert call("POST", "/api/jobs", other, key=helper)[0] == 403
    preset = {"kind": "preset", "preset": "function_plot", "values": {}, "options": {"preview": "none"}}
    status, body, _ = call("POST", "/api/jobs", preset, key=helper)
    assert status == 202  # presets are this program's own code
    wait(helper, json.loads(body)["id"])


def test_bad_requests_are_refused(helper):
    def post(body, headers=None):
        return call("POST", "/api/jobs", body, key=helper, headers=headers)[0]

    assert post([1, 2]) == 400
    assert post({"kind": "preset", "preset": "function_plot", "options": {"fps": 100000}}) == 400
    assert post({"kind": "preset", "preset": "function_plot", "options": {"preview_width": 10**9}}) == 400
    assert post({"kind": "preset", "preset": "function_plot", "values": "x"}) == 400
    assert call("GET", "/api/health", key=helper, headers={"Origin": "https://evil.example"})[0] == 403
    assert call("GET", "/api/health", key=helper, headers={"Host": "evil.example:8794"})[0] == 421


def test_keep_takes_only_this_presentation(helper, monkeypatch):
    """The slides of the deck go to the helper to carry over what you added (keep.py)."""
    spec = {"kind": "preset", "preset": "unit_circle", "values": {"title": "T"}}
    job = wait(helper, json.loads(call("POST", "/api/jobs", spec, key=helper)[1])["id"])
    assert job["state"] == "done", job
    deck = base64.b64decode(json.loads(call("GET", f"/api/jobs/{job['id']}/pptx", key=helper)[1])["pptx_b64"])
    uid = re.search(
        r'M2P_SCENE_UID" val="(\w+)"', zipfile.ZipFile(io.BytesIO(deck)).read("ppt/tags/tag1.xml").decode()
    )[1]
    where = f"/api/jobs/{job['id']}/keep?slides=0,1&uid="
    assert call("POST", where + uid, deck)[0] == 401
    status, body, _ = call("POST", where + uid, deck, key=helper)
    got = json.loads(body)
    assert status == 200 and got["lost"] == [] and got["kept"]["shapes"] == 0 and got["report"]["slides"] > 0
    assert call("POST", where + "another", deck, key=helper)[0] == 409  # the slides moved: look again
    assert call("POST", f"/api/jobs/{'0' * 12}/keep?slides=0&uid={uid}", deck, key=helper)[0] == 404
    assert call("POST", where + uid, b"not a presentation", key=helper)[0] == 400
    monkeypatch.setattr(server, "MAX_DECK", 10)
    assert call("POST", where + uid, b"x" * 11, key=helper)[0] == 400


def test_trust_store_persists_and_is_private(tmp_path):
    t = TrustStore(tmp_path / "trusted.json")
    t.add("print(1)", {"h": "x = 1"})
    again = TrustStore(tmp_path / "trusted.json")
    assert again.trusted("print(1)", {"h": "x = 1"}) and not again.trusted("print(1)")
    assert fingerprint("a", {"b": "c"}) != fingerprint("a", {"b": "d"})
    if os.name != "nt":
        assert (tmp_path / "trusted.json").stat().st_mode & 0o077 == 0


def test_jobs_leave_no_temporary_files():
    import glob

    before = set(glob.glob("/tmp/m2p_job_*")) | set(glob.glob("/tmp/m2p_code_*"))
    engine.run(
        {"kind": "code", "source": CODE, "files": {"data/x.txt": base64.b64encode(b"hi").decode()}}, lambda *a: None
    )
    engine.run(
        {"kind": "preset", "preset": "function_plot", "values": {}, "options": {"preview": "none"}}, lambda *a: None
    )
    after = set(glob.glob("/tmp/m2p_job_*")) | set(glob.glob("/tmp/m2p_code_*"))
    assert after <= before


def test_preset_latex_cannot_read_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("XSECRETX")
    label = "\\text{\\makeatletter\\@input{%s}}" % secret.as_posix()
    import contextlib

    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.suppress(engine.JobError):
        engine.run({"kind": "preset", "preset": "function_plot", "values": {"label": label}}, lambda *a: None)
    assert "XSECRETX" not in log.getvalue()
    tex = Path(os.environ["M2P_HOME"]) / "cache" / "tex"
    assert not any("XSECRETX" in f.read_text(errors="ignore") for f in tex.glob("*.svg"))
    assert "openin_any" not in os.environ  # restored after the job


def test_expressions_cannot_freeze_the_helper():
    from m2p_presets.core import compile_expr

    t = time.time()
    for e in ("9^9^9", "10**10**10", "2^(2^200)"):
        with pytest.raises(ValueError):
            compile_expr(e, ("x",))
    assert time.time() - t < 1


def test_presentation_xml_cannot_pull_in_files(tmp_path):
    from m2p_helper.theme import read_theme

    secret = tmp_path / "s.txt"
    secret.write_text("XSECRETX")
    pres = (
        '<?xml version="1.0"?><!DOCTYPE p [<!ENTITY s SYSTEM "file://%s">]>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">&s;</p:presentation>'
    ) % secret.as_posix()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ppt/presentation.xml", pres)
    try:
        out = json.dumps(read_theme(buf.getvalue()))
    except Exception as e:
        out = str(e)
    assert "XSECRETX" not in out


def test_login_items_survive_unusual_paths():
    import plistlib

    from m2p_helper import cli

    cmd = ["/Users/Tom & Jerry/<venv>/bin/python", "-m", "m2p_helper", "serve"]
    assert plistlib.loads(cli.launch_agent(cmd))["ProgramArguments"] == cmd
    line = cli.systemd_command(["/home/a b/py", "-m", "x%y"])
    assert line == '"/home/a b/py" "-m" "x%%y"'


def test_shutdown_leaves_no_worker_processes(tmp_path):
    """Stopping the helper (m2p restart, update) must not leave workers running: the dispatch loop used to
    start replacements for the workers shutdown had just killed."""
    import multiprocessing as mp

    from m2p_helper.jobs import JobManager

    others = set(mp.active_children())  # e.g. the module's helper, which keeps running
    jm = JobManager(workers=2, cache_dir=tmp_path / "cache", user_dir=tmp_path / "presets")
    for _ in range(100):
        if all(w.ready for w in jm.workers):
            break
        time.sleep(0.2)
    jm.shutdown()
    time.sleep(1.0)
    assert [p for p in mp.active_children() if p.is_alive() and p not in others] == []


def test_palettes_are_checked_and_saved(helper):
    status, body, _ = call("GET", "/api/palettes", key=helper)
    data = json.loads(body)
    assert status == 200 and {p["id"] for p in data["builtin"]} >= {"dark", "light", "chalk", "colorblind"}
    mine = {
        "id": "custom-abc",
        "label": "Uni",
        "background": "#ffffff",
        "text": "#000000",
        "muted": "#777777",
        "grid": "#eeeeee",
        "accents": ["#112233"] * 6,
    }
    status, body, _ = call("POST", "/api/palettes", {"custom": [mine]}, key=helper)
    assert status == 200 and json.loads(body)["custom"][0]["background"] == "#FFFFFF"
    bad = {**mine, "text": "red; } @import"}
    status, _, _ = call("POST", "/api/palettes", {"custom": [bad]}, key=helper)
    assert status == 400
    status, body, _ = call("GET", "/api/palettes", key=helper)
    assert [p["label"] for p in json.loads(body)["custom"]] == ["Uni"]
    assert call("GET", "/api/palettes")[0] == 401


def test_slide_themes_keep_only_colours():
    from m2p_presets.core import Theme

    t = Theme.from_dict({"name": "custom-x", "background": "#010203", "text": "url(x)", "accents": ["#111111"] * 2})
    assert (
        t.background == "#010203" and t.text == Theme.preset("dark").text and t.accents == Theme.preset("dark").accents
    )
    assert Theme.from_dict({"name": "nord"}).background == "#2E3440"
