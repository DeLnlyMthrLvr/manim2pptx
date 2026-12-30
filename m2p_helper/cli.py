"""`m2p`: install, run and inspect the manim2pptx helper.

m2p setup        certificate + trust, PowerPoint add-in, Impress menu, start at login (asks before each step)
m2p serve        run the helper in the foreground (what the login item runs)
m2p status       is it running, is it trusted, is the add-in registered
m2p restart      get the latest code if there is any, restart the helper, refresh the ribbon if it changed
                 (`m2p update` is the same command)
m2p manifest     write the add-in manifest (for Upload My Add-in, or a shared catalog)
m2p open         open the studio (the add-in UI in a browser, downloads .pptx files)
m2p uninstall    undo everything setup did
m2p repair       store helper files and data in an older deck (m2p repair deck.pptx --from folder)
m2p thumbs       rebuild the gallery thumbnails
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import ssl
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import __version__

CONF = Path(os.environ.get("M2P_HOME", Path.home() / ".manim2pptx"))
CERTS = CONF / "certs"
MANIFEST = CONF / "manifest.xml"
EXTENSION = CONF / "manim2pptx.oxt"  # for LibreOffice Impress
STATE = CONF / "setup.json"
DEFAULT_PORT = 8765
ADDIN_ID = "6f1d2a5e-3b7c-4c5e-9a3e-2f8b1c0d4e77"
CA_NAME = "manim2pptx local CA"
OS = {"Windows": "windows", "Darwin": "mac"}.get(platform.system(), "linux")


# ----------------------------------------------------------------------------------------------- helpers
def say(msg=""):
    print(msg, flush=True)


def ask(question: str, yes: bool) -> bool:
    if yes:
        say(f"{question} yes (--yes)")
        return True
    try:
        return input(f"{question} [Y/n] ").strip().lower() in ("", "y", "yes")
    except EOFError:
        return False


def run(cmd: list[str], check=True, **kw) -> subprocess.CompletedProcess:
    say("  $ " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=check, **kw)


def state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def save_state(**kw):
    CONF.mkdir(parents=True, exist_ok=True)
    s = state()
    s.update(kw)
    STATE.write_text(json.dumps(s, indent=2))


def base_url(port: int) -> str:
    return f"https://localhost:{port}"


def python_cmd(windowless=False) -> list[str]:
    exe = Path(sys.executable)
    if windowless and OS == "windows" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"
    return [str(exe), "-m", "m2p_helper", "serve"]


# ----------------------------------------------------------------------------------------------- steps
def write_manifest(port: int, out: Path = MANIFEST) -> Path:
    import m2p_presets

    from .manifest import build_manifest
    from .private import write_private

    catalog = {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()}
    xml = build_manifest(base_url(port), catalog, key=_token())
    return write_private(out, xml)  # it holds the add-in's key


def update_impress(port: int, wait: bool) -> bool:
    """Bring the Manim menu in LibreOffice Impress up to date, if it changed. LibreOffice must be closed for
    that: with `wait` (a terminal), wait until it is."""
    import hashlib

    import m2p_presets

    from . import oxt

    tool = oxt.unopkg()
    if tool is None:
        return False
    catalog = {"categories": m2p_presets.CATEGORIES, "presets": m2p_presets.catalog()}
    ca = _read(CERTS / "ca.pem").decode()
    made = hashlib.sha256(_read(oxt.build(EXTENSION, base_url(port), _token(), ca, catalog))).hexdigest()
    if state().get("impress") == made and oxt.installed(tool):
        return True
    if oxt.running():
        text = "The Manim menu for LibreOffice changed. Close LibreOffice"
        if not (wait and _wait_until_closed(oxt.running, text, "LibreOffice")):
            say("The Manim menu in LibreOffice is updated the next time you run 'm2p restart' with LibreOffice closed.")
            return False
    problem = oxt.install(EXTENSION, tool)
    if problem:
        say(f"LibreOffice could not install the Manim menu: {problem.splitlines()[0]}")
        if OS == "linux" and "manim.py" in problem:
            say("LibreOffice may lack its Python support: install python3-uno (Ubuntu, Debian), then 'm2p restart'.")
        return False
    save_state(impress=made)
    say("LibreOffice Impress has the current Manim menu.")
    return True


def _wait_until_closed(running, text: str, app: str) -> bool:
    import time

    say(f"{text}. Ctrl+C to skip.")
    try:
        deadline = time.time() + 15 * 60
        while running() and time.time() < deadline:
            time.sleep(1)
    except KeyboardInterrupt:
        say("\nSkipped.")
        return False
    if running():
        say(f"{app} is still open: close it and run 'm2p restart' again.")
        return False
    time.sleep(1.5)  # let it finish writing its files
    return True


def trust_ca(ca: Path) -> bool:
    if OS == "windows":
        # current-user root store: Windows shows its own confirmation dialog
        return run(["certutil", "-user", "-addstore", "Root", ca], check=False).returncode == 0
    if OS == "mac":
        say("macOS asks for your password to add the certificate to the System keychain.")
        return (
            run(
                [
                    "sudo",
                    "security",
                    "add-trusted-cert",
                    "-d",
                    "-r",
                    "trustRoot",
                    "-k",
                    "/Library/Keychains/System.keychain",
                    ca,
                ],
                check=False,
            ).returncode
            == 0
        )
    ok = False
    if Path("/usr/local/share/ca-certificates").exists() and shutil.which("update-ca-certificates"):  # Debian, Ubuntu
        ok = (
            run(["sudo", "cp", ca, "/usr/local/share/ca-certificates/manim2pptx.crt"], check=False).returncode == 0
            and run(["sudo", "update-ca-certificates"], check=False).returncode == 0
        )
    if not ok and shutil.which("trust"):  # Arch, Fedora
        ok = run(["sudo", "trust", "anchor", "--store", ca], check=False).returncode == 0
    if not ok:
        say("  ! could not add it to the system store")
    nss = Path.home() / ".pki" / "nssdb"  # Chrome / Chromium keep their own store
    if shutil.which("certutil"):
        nss.mkdir(parents=True, exist_ok=True)
        if not any(nss.iterdir()):
            run(["certutil", "-d", f"sql:{nss}", "-N", "--empty-password"], check=False)
        run(["certutil", "-d", f"sql:{nss}", "-D", "-n", CA_NAME], check=False, capture_output=True)
        if (
            run(["certutil", "-d", f"sql:{nss}", "-A", "-t", "C,,", "-n", CA_NAME, "-i", ca], check=False).returncode
            == 0
        ):
            say("  added to Chrome/Chromium's certificate store")
    else:
        say(
            "  For Chrome/Chromium, also install the NSS tools (certutil) and run setup again, or import "
            f"{ca} under Settings > Privacy and security > Manage certificates > Authorities."
        )
    say("  Firefox keeps its own store: import the CA there by hand if you use PowerPoint on the web in Firefox.")
    return ok


def untrust_ca(ca: Path):
    if OS == "windows":
        run(["certutil", "-user", "-delstore", "Root", CA_NAME], check=False)
    elif OS == "mac":
        run(
            ["sudo", "security", "delete-certificate", "-c", CA_NAME, "/Library/Keychains/System.keychain"], check=False
        )
    else:
        if shutil.which("trust"):
            run(["sudo", "trust", "anchor", "--remove", ca], check=False)
        if Path("/usr/local/share/ca-certificates/manim2pptx.crt").exists():
            run(["sudo", "rm", "/usr/local/share/ca-certificates/manim2pptx.crt"], check=False)
            run(["sudo", "update-ca-certificates", "--fresh"], check=False)
        nss = Path.home() / ".pki" / "nssdb"
        if shutil.which("certutil") and nss.exists():
            run(["certutil", "-d", f"sql:{nss}", "-D", "-n", CA_NAME], check=False)


MAC_WEF = Path.home() / "Library/Containers/com.microsoft.Powerpoint/Data/Documents/wef"


def register_addin(manifest: Path) -> str | None:
    if OS == "windows":
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Office\16.0\WEF\Developer") as k:
            winreg.SetValueEx(k, ADDIN_ID, 0, winreg.REG_SZ, str(manifest))
        return "registered for PowerPoint on Windows (restart PowerPoint)"
    if OS == "mac":
        MAC_WEF.mkdir(parents=True, exist_ok=True)
        shutil.copy(manifest, MAC_WEF / "manim2pptx.manifest.xml")
        return (
            "registered for PowerPoint on Mac. Restart PowerPoint, open a presentation, then choose "
            "Home > Add-ins > Manim once; the Manim tab appears after that"
        )
    return None


def unregister_addin():
    if OS == "windows":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Office\16.0\WEF\Developer", 0, winreg.KEY_SET_VALUE
            ) as k:
                winreg.DeleteValue(k, ADDIN_ID)
        except OSError:
            pass
    elif OS == "mac":
        (MAC_WEF / "manim2pptx.manifest.xml").unlink(missing_ok=True)


def autostart_paths() -> Path:
    if OS == "windows":
        return Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\Startup\manim2pptx helper.vbs"
    if OS == "mac":
        return Path.home() / "Library/LaunchAgents/com.manim2pptx.helper.plist"
    return Path.home() / ".config/systemd/user/manim2pptx.service"


def launch_agent(cmd: list[str]) -> bytes:
    """The macOS login item, written by plistlib so any path (spaces, &, <) is stored correctly."""
    import plistlib

    return plistlib.dumps(
        {
            "Label": "com.manim2pptx.helper",
            "ProgramArguments": list(cmd),
            "RunAtLoad": True,
            "KeepAlive": True,
            "EnvironmentVariables": {"PATH": "/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
            "StandardErrorPath": str(CONF / "helper.log"),
        }
    )


def systemd_command(cmd: list[str]) -> str:
    """ExecStart= with each argument quoted the way systemd reads it (paths may contain spaces)."""

    def q(arg: str) -> str:
        return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'

    return " ".join(q(c) for c in cmd)


def install_autostart() -> bool:
    p = autostart_paths()
    p.parent.mkdir(parents=True, exist_ok=True)
    cmd = python_cmd(windowless=True)
    if OS == "windows":
        line = " ".join(f'""{c}""' for c in cmd)
        p.write_text(f'CreateObject("WScript.Shell").Run "{line}", 0, False\n')
        run(["wscript", p], check=False)
        return True
    if OS == "mac":
        p.write_bytes(launch_agent(cmd))
        run(["launchctl", "unload", p], check=False, capture_output=True)
        return run(["launchctl", "load", "-w", p], check=False).returncode == 0
    p.write_text(f"""[Unit]
Description=manim2pptx helper (local server for the PowerPoint add-in)

[Service]
ExecStart={systemd_command(cmd)}
Restart=on-failure

[Install]
WantedBy=default.target
""")
    run(["systemctl", "--user", "daemon-reload"], check=False)
    return run(["systemctl", "--user", "enable", "--now", "manim2pptx.service"], check=False).returncode == 0


def remove_autostart():
    p = autostart_paths()
    if OS == "mac" and p.exists():
        run(["launchctl", "unload", "-w", p], check=False)
    if OS == "linux" and p.exists():
        run(["systemctl", "--user", "disable", "--now", "manim2pptx.service"], check=False)
    p.unlink(missing_ok=True)


def ping(port: int) -> dict | None:
    return call_helper(port, "/api/health")


def call_helper(port: int, path: str, body: dict | None = None) -> dict | None:
    """The running helper's answer; None if it isn't running."""
    ctx = ssl.create_default_context()
    ca = CERTS / "ca.pem"
    if ca.exists():
        ctx.load_verify_locations(ca)
    for url, c in ((f"https://localhost:{port}{path}", ctx), (f"http://localhost:{port}{path}", None)):
        try:
            headers = {"X-M2P-Token": _token(), "Origin": url.rsplit("/api", 1)[0], "Content-Type": "application/json"}
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=3, context=c) as r:
                return json.loads(r.read())
        except Exception:  # noqa: BLE001
            continue
    return None


def _token() -> str:
    from .server import token

    return token()


def check_toolchain() -> list[str]:
    """Things the renderer needs that pip cannot install."""
    problems = []
    if not shutil.which("latex"):
        problems.append(
            "LaTeX is missing: labels and equations need it (MiKTeX on Windows, MacTeX/BasicTeX on Mac, "
            "texlive on Linux)."
        )
    if not shutil.which("dvisvgm"):
        problems.append("dvisvgm is missing (it ships with TeX Live / MiKTeX).")
    return problems


# ----------------------------------------------------------------------------------------------- commands
def cmd_setup(a):
    from . import certs, oxt

    say(f"manim2pptx helper {__version__} setup ({OS}). Settings and certificates live in {CONF}.\n")
    for p in check_toolchain():
        say("! " + p)
    say(
        "\n1. Certificate. Office only loads add-ins over https, so the helper needs a certificate your\n"
        "   computer trusts. This creates a private authority that can only sign for localhost."
    )
    (CONF / "lib").mkdir(parents=True, exist_ok=True)  # shared helper modules (talk.py & co) for code scenes
    paths = certs.ensure(CERTS)
    say(f"   created {paths['cert']} (valid {certs.days_left(paths['cert'])} days)")
    if ask("   Trust it now?", a.yes):
        ok = trust_ca(paths["ca"])
        save_state(trusted=ok)
        say("   trusted" if ok else "   could not add it automatically; see the message above")
    port = a.port
    manifest = write_manifest(port)
    save_state(port=port)
    say(f"\n2. Add-in. Manifest written to {manifest}")
    if OS in ("windows", "mac") and ask("   Register the Manim tab in PowerPoint for this user?", a.yes):
        say("   " + (register_addin(manifest) or ""))
        save_state(registered=True)
        from . import ribbon

        ribbon.refresh(manifest, CONF, say=lambda m: say("   " + m))  # a tab from an older install would linger
    say("   PowerPoint on the web: Home > Add-ins > More Settings > Upload My Add-in, then pick the manifest above.")
    if oxt.unopkg() and ask("\n   LibreOffice is installed. Add the Manim menu to Impress?", a.yes):
        update_impress(port, wait=not a.yes and sys.stdin.isatty())
    say("\n3. Start at login, so Manim works whenever PowerPoint or Impress is open.")
    if ask("   Start the helper automatically at login (and now)?", a.yes):
        ok = install_autostart()
        save_state(autostart=True)
        say("   done" if ok else "   could not register it; you can run 'm2p serve' by hand")
    say("\n4. VS Code (optional). A small extension tells the Live code tab when you stop editing a slide there.")
    from . import vscode_ext

    vscode_ext.install(CONF, say=lambda m: say("   " + m))
    say(
        "\nAll set. Open PowerPoint and look for the Manim tab, or Impress and its Manim menu. 'm2p status' checks everything; "
        "'m2p uninstall' undoes it."
    )


def cmd_serve(a):
    from .server import serve

    serve(port=a.port, workers=a.workers, http=a.http)


def _restart_helper() -> bool:
    """Restart the background helper (its login item), so it runs the code on disk."""
    if OS == "mac" and autostart_paths().exists():
        r = run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/com.manim2pptx.helper"], check=False)
    elif OS == "linux" and autostart_paths().exists():
        r = run(["systemctl", "--user", "restart", "manim2pptx.service"], check=False)
    else:
        say("No login item to restart. On Windows, sign out and in again, or stop the helper and run 'm2p serve'.")
        return False
    if r.returncode != 0:
        say("Could not restart the helper (see above).")
    return r.returncode == 0


def _commit(h: dict) -> str:
    c = (h.get("install") or {}).get("commit")
    return f" (git {c})" if c else ""


def _read(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


def _pull(repo: str) -> bool | None:
    """Fast-forward the clone to the latest code. True if new code came, False if it was current, None if it
    couldn't (no git, no network, local changes, a branch without upstream): then the code on disk is used."""
    from .install import git_commit

    if not shutil.which("git"):
        say("git is not installed, so the latest code can't be fetched: using the code on disk.")
        return None
    before = git_commit(Path(repo))
    r = subprocess.run(["git", "-C", repo, "pull", "--ff-only", "--quiet"], capture_output=True, text=True)
    if r.returncode != 0:
        why = (r.stderr or r.stdout).strip().splitlines()
        say(f"Could not get the latest code ({why[0] if why else 'git pull failed'}): using the code on disk.")
        return None
    return git_commit(Path(repo)) != before


def _open_powerpoint():
    try:
        if OS == "mac":
            subprocess.Popen(["open", "-a", "Microsoft PowerPoint"])  # noqa: S607
        elif OS == "windows":
            subprocess.Popen(["cmd", "/c", "start", "", "powerpnt"])  # noqa: S607
    except OSError:
        pass


def _refresh_ribbon(manifest: Path, wait: bool):
    """If the Manim tab changed, clear PowerPoint's add-in cache so it shows the new one. That needs PowerPoint
    closed: with `wait` (a terminal), wait for you to quit it, refresh, and open it again. A terminal also has
    the permission macOS asks for, which the background helper may lack."""
    from . import ribbon

    if OS not in ("mac", "windows") or not ribbon.changed(manifest, CONF):
        return
    was_open = bool(ribbon.powerpoint_running())
    if was_open:
        if not wait:
            say("The Manim tab changed: quit PowerPoint and reopen it, and the helper refreshes it in between.")
            return
        text = "The Manim tab changed. Quit PowerPoint (Cmd+Q on a Mac); it reopens with the new tab"
        if not _wait_until_closed(ribbon.powerpoint_running, text, "PowerPoint"):
            return  # the helper refreshes the tab when PowerPoint closes
    if ribbon.refresh(manifest, CONF, say=say) and was_open:
        _open_powerpoint()


def cmd_restart(a):
    """The one command after an update: get the latest code if there is any, reinstall only if needed, then
    restart the helper and refresh whatever changed (add-in manifest, ribbon, VS Code extension)."""
    from . import install

    i = install.info()
    repo = i["source"]
    if repo and not a.no_pull:
        pyproject = Path(repo) / "pyproject.toml"
        deps_before = _read(pyproject)
        new = _pull(repo)
        if new:
            say(f"Got the latest code: {install.describe()}.")
        reinstall = i["frozen"] or not i["editable"] or (new and _read(pyproject) != deps_before)
        if reinstall:
            say("Installing it (editable, so later updates take effect on their own):")
            if run([sys.executable, "-m", "pip", "install", "-q", "-e", repo], check=False).returncode != 0:
                say("pip could not install it (see above).")
                return
            for leftover in ("build", "manim2pptx.egg-info"):  # output of an old copy-install, never used again
                shutil.rmtree(Path(repo) / leftover, ignore_errors=True)
        if new or reinstall:  # this process has the old code loaded: finish on the new code
            cmd = [sys.executable, "-m", "m2p_helper", "restart", "--no-pull", "--port", str(a.port)]
            return sys.exit(subprocess.run(cmd).returncode)
    s = state()
    port = s.get("port", a.port)
    manifest = write_manifest(port)  # new presets or ribbon buttons
    if s.get("registered") and OS in ("windows", "mac"):
        register_addin(manifest)
    from . import vscode_ext

    if vscode_ext.installed_version(CONF) not in (None, __version__.split("+")[0]):
        vscode_ext.install(CONF, say=say)  # it shares the helper's version
    if _restart_helper():
        out = subprocess.run([sys.executable, "-m", "m2p_helper", "--version"], capture_output=True, text=True)
        say("Helper restarted: " + (out.stdout.strip() or "running"))
    if s.get("registered"):
        _refresh_ribbon(manifest, wait=sys.stdin.isatty())
    from . import oxt

    terminal = sys.stdin.isatty()
    if "impress" not in s and terminal and oxt.unopkg():  # asked once, in installations from before 1.3
        if ask("LibreOffice is installed. Add the Manim menu to Impress?", False):
            s["impress"] = True
        else:
            save_state(impress=False)
    if s.get("impress"):
        update_impress(port, wait=terminal)


def _vscode_ext_row() -> str:
    from . import vscode_ext

    v = vscode_ext.installed_version(CONF)
    if v is None:
        return "not installed ('m2p setup' installs it; so does the first Edit in VS Code)"
    return f"{v}" + ("" if v == __version__.split("+")[0] else " (old: 'm2p restart' refreshes it)")


def cmd_ribbon(a):
    """Make PowerPoint show the current Manim tab (new buttons after an update)."""
    from . import ribbon

    if OS not in ("windows", "mac"):
        say("On Linux, PowerPoint runs on the web: remove the add-in and upload the manifest again.")
        return
    port = state().get("port", a.port)
    manifest = write_manifest(port)
    register_addin(manifest)
    save_state(registered=True)
    ribbon.refresh(manifest, CONF, say=say, force=True)


def cmd_status(a):
    from . import certs, oxt

    s = state()
    port = s.get("port", a.port)
    h = ping(port)
    left = certs.days_left(CERTS / "localhost.pem")
    from . import install

    i = install.info()
    tool = oxt.unopkg()
    menu = oxt.installed(tool) if tool else None
    rows = [
        ("code", install.describe(i)),
        (
            "helper",
            f"running {h['version']}{_commit(h)} (manim {h['manim']}, {len(h['workers'])} workers)"
            if h
            else "not running",
        ),
        ("url", base_url(port)),
        ("certificate", f"{left} days left" if left is not None else "missing: run 'm2p setup'"),
        ("trusted", {True: "yes", False: "no"}.get(s.get("trusted"), "unknown")),
        (
            "add-in",
            "registered"
            if s.get("registered")
            else ("upload the manifest (web)" if OS == "linux" else "not registered"),
        ),
        ("impress menu", f"installed ({menu})" if menu else "not installed" if tool else "no LibreOffice here"),
        ("start at login", "yes" if autostart_paths().exists() else "no"),
        ("manifest", str(MANIFEST) if MANIFEST.exists() else "missing"),
        ("library", f"{CONF / 'lib'} (helper modules your code imports)"),
        ("vscode extension", _vscode_ext_row()),
    ]
    for p in check_toolchain():
        rows.append(("warning", p))
    if i["frozen"]:
        rows.append(("warning", install.FROZEN_WARNING.format(source=i["source"])))
    running = (h or {}).get("install", {})
    if h and (running.get("commit") != i["commit"] or h["version"] != i["version"]):
        rows.append(("warning", "the running helper is not this code: run `m2p restart`"))
    w = max(len(k) for k, _ in rows)
    for k, v in rows:
        say(f"{k:<{w}}  {v}")
    if left is not None and left < 30:
        say("The certificate expires soon: run 'm2p setup' again to renew it.")


def cmd_manifest(a):
    out = write_manifest(a.port, Path(a.out) if a.out else MANIFEST)
    say(f"wrote {out}")


def cmd_open(a):
    import webbrowser

    port = state().get("port", a.port)
    got = call_helper(port, "/api/ticket", {})
    if got is None:
        say("The helper is not running: start it with 'm2p restart' (or 'm2p serve', which shows what is wrong).")
        return
    webbrowser.open(f"{base_url(port)}/addin/taskpane.html?studio=1&t={got['ticket']}")


def cmd_uninstall(a):
    if not ask("Remove the login item, the add-in registration and the trusted certificate?", a.yes):
        return
    from . import oxt

    remove_autostart()
    unregister_addin()
    if state().get("impress") and oxt.unopkg():
        oxt.remove(oxt.unopkg())
    if (CERTS / "ca.pem").exists():
        untrust_ca(CERTS / "ca.pem")
    if ask(f"Also delete {CONF} (certificates, settings, your saved presets)?", False):
        shutil.rmtree(CONF, ignore_errors=True)
    say("Removed. 'pip uninstall manim2pptx' removes the program itself.")


def cmd_repair(a):
    """Store helper modules and data files in an older deck, so its code animations re-render anywhere."""
    from .repair import repair

    deck = Path(a.deck).expanduser()
    out = Path(a.out).expanduser() if a.out else deck
    folders = [Path(f).expanduser() for f in (a.from_ or [])] or [deck.parent]
    if not ask(
        f"Repairing runs the Python code stored in {deck.name}'s code animations, with your permissions. "
        "Do that only for a presentation you or someone you trust made. Continue?",
        a.yes,
    ):
        return
    say(f"Repairing {deck.name}: looking for helpers and files in {', '.join(map(str, folders))} and {CONF / 'lib'}")
    before = deck.stat().st_size
    from .trust import TrustStore

    r = repair(deck, folders, out, say=say, files=not a.no_files, trust=TrustStore(CONF / "trusted.json"))
    after = out.stat().st_size
    say(
        f"{r['repaired']} animations repaired, {r['unchanged']} already complete, {r['failed']} failed. Saved {out}:"
        f" {before / 2**20:.1f} MB -> {after / 2**20:.1f} MB."
    )
    if r["failed"]:
        say("For the failed ones, point --from at the folder holding the files they import or read.")


def cmd_thumbs(a):
    from .thumbs import build

    build()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="m2p", description="manim2pptx helper")
    from . import install

    ap.add_argument("--version", action="version", version=install.describe())
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, help_ in (
        ("setup", cmd_setup, "install certificate, add-in and login item"),
        ("serve", cmd_serve, "run the helper in the foreground"),
        ("status", cmd_status, "check the installation"),
        ("restart", cmd_restart, "get the latest code, restart the helper, refresh the ribbon if it changed"),
        ("update", cmd_restart, "the same as restart"),
        ("ribbon", cmd_ribbon, "make PowerPoint show the current Manim tab (clears its add-in cache)"),
        ("manifest", cmd_manifest, "write the add-in manifest"),
        ("open", cmd_open, "open the studio in a browser"),
        ("uninstall", cmd_uninstall, "undo setup"),
        ("repair", cmd_repair, "store helper files in an older deck, so its code re-renders anywhere"),
        ("thumbs", cmd_thumbs, "rebuild gallery thumbnails"),
    ):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        p.add_argument("--port", type=int, default=DEFAULT_PORT)
        if name in ("setup", "uninstall", "repair"):
            p.add_argument("--yes", action="store_true", help="answer yes to every question")
        if name in ("restart", "update"):
            p.add_argument("--no-pull", action="store_true", help="use the code on disk, don't fetch")
        if name == "serve":
            p.add_argument("--workers", type=int, default=max(1, min(3, (os.cpu_count() or 2) - 1)))
            p.add_argument("--http", action="store_true", help="plain http, for testing in a browser only")
        if name == "repair":
            p.add_argument("deck", help="the .pptx to repair (close it in PowerPoint first)")
            p.add_argument(
                "--from", dest="from_", action="append", help="folder with the helper files (default: the deck's)"
            )
            p.add_argument("-o", "--out", help="write here instead of over the deck")
            p.add_argument(
                "--no-files",
                action="store_true",
                help="store helper modules only, not the pictures and data they read (lighter deck)",
            )
        if name == "manifest":
            p.add_argument("--out")
    a = ap.parse_args(argv)
    i = install.info()
    if i["frozen"] and a.cmd not in ("update", "restart"):
        print("! " + install.FROZEN_WARNING.format(source=i["source"]) + "\n", file=sys.stderr)
    a.fn(a)


if __name__ == "__main__":
    main()
