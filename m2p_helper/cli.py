"""`m2p`: install, run and inspect the manim2pptx helper.

m2p setup        certificate + trust, add-in registration, start at login (asks before each step)
m2p serve        run the helper in the foreground (what the login item runs)
m2p status       is it running, is it trusted, is the add-in registered
m2p update       pull the latest code, make sure it is what runs, restart the helper and refresh the ribbon
m2p restart      restart the background helper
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
    ctx = ssl.create_default_context()
    ca = CERTS / "ca.pem"
    if ca.exists():
        ctx.load_verify_locations(ca)
    for url, c in ((f"https://localhost:{port}/api/health", ctx), (f"http://localhost:{port}/api/health", None)):
        try:
            req = urllib.request.Request(url, headers={"X-M2P-Token": _token(), "Origin": url.rsplit("/api", 1)[0]})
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
    from . import certs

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
    say("\n3. Start at login, so the Manim tab works whenever PowerPoint is open.")
    if ask("   Start the helper automatically at login (and now)?", a.yes):
        ok = install_autostart()
        save_state(autostart=True)
        say("   done" if ok else "   could not register it; you can run 'm2p serve' by hand")
    say("\n4. VS Code (optional). A small extension tells the Live code tab when you stop editing a slide there.")
    from . import vscode_ext

    vscode_ext.install(CONF, say=lambda m: say("   " + m))
    say(
        "\nAll set. Open PowerPoint and look for the Manim tab. 'm2p status' checks everything; "
        "'m2p uninstall' undoes it."
    )


def cmd_serve(a):
    from .server import serve

    serve(port=a.port, workers=a.workers, http=a.http)


def cmd_restart(a):
    """Restart the background helper, e.g. after `git pull`, so it runs the new code."""
    if OS == "mac" and autostart_paths().exists():
        r = run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/com.manim2pptx.helper"], check=False)
    elif OS == "linux" and autostart_paths().exists():
        r = run(["systemctl", "--user", "restart", "manim2pptx.service"], check=False)
    else:
        say("No login item to restart. On Windows, sign out and in again, or stop the helper and run 'm2p serve'.")
        return
    say(
        "Restarted. 'm2p status' shows the version it runs."
        if r.returncode == 0
        else "Could not restart it (see above)."
    )


def _commit(h: dict) -> str:
    c = (h.get("install") or {}).get("commit")
    return f" (git {c})" if c else ""


def cmd_update(a):
    """Bring the running copy up to date: pull, (re)install editable if needed, refresh the ribbon, restart."""
    from . import install

    i = install.info()
    repo = i["source"]
    if not repo:
        say("This m2p was not installed from a git clone, so there is nothing to pull. Clone the repository and run")
        say("`pip install -e .` in it, then `m2p setup`.")
        return
    say(f"Updating {repo}")
    if shutil.which("git"):
        if run(["git", "-C", repo, "pull", "--ff-only"], check=False).returncode != 0:
            say(
                "git pull did not go through (local changes, or another branch checked out?). Fix that, then run again."
            )
            return
    else:
        say("git is not installed here: pull the latest code yourself, then run `m2p update` again.")
    if i["frozen"] or not i["editable"]:
        say("Switching to an editable install, so future pulls take effect on their own:")
        if run([sys.executable, "-m", "pip", "install", "-e", repo], check=False).returncode != 0:
            say("pip could not install it (see above).")
            return
        for leftover in ("build", "manim2pptx.egg-info"):  # output of the old copy-install, never used again
            shutil.rmtree(Path(repo) / leftover, ignore_errors=True)
        # this process still has the old copy loaded: finish (ribbon, restart) in a fresh one, on the new code
        return sys.exit(
            subprocess.run([sys.executable, "-m", "m2p_helper", "update", "--port", str(a.port)]).returncode
        )
    s = state()
    port = s.get("port", a.port)
    manifest = write_manifest(port)  # new presets or ribbon buttons
    ribbon_ok = True
    if s.get("registered") and OS in ("windows", "mac"):
        from . import ribbon

        register_addin(manifest)
        ribbon_ok = ribbon.refresh(manifest, CONF, say=say)  # PowerPoint caches the old tab
    from . import vscode_ext

    vscode_ext.install(CONF, say=say)  # the VS Code extension shares the helper's version
    cmd_restart(a)
    out = subprocess.run([sys.executable, "-m", "m2p_helper", "--version"], capture_output=True, text=True)
    say("Now running: " + (out.stdout.strip() or "unknown"))
    if ribbon_ok:
        say("Quit PowerPoint completely and reopen it to load the new side panel and ribbon.")


def _vscode_ext_row() -> str:
    from . import vscode_ext

    v = vscode_ext.installed_version(CONF)
    if v is None:
        return "not installed ('m2p setup' installs it; so does the first Edit in VS Code)"
    return f"{v}" + ("" if v == __version__.split("+")[0] else " (old: 'm2p update' refreshes it)")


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
    from . import certs

    s = state()
    port = s.get("port", a.port)
    h = ping(port)
    left = certs.days_left(CERTS / "localhost.pem")
    from . import install

    i = install.info()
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
        rows.append(("warning", "the running helper is not this code: run `m2p restart` (or `m2p update`)"))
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

    webbrowser.open(f"{base_url(state().get('port', a.port))}/addin/taskpane.html?studio=1&k={_token()}")


def cmd_uninstall(a):
    if not ask("Remove the login item, the add-in registration and the trusted certificate?", a.yes):
        return
    remove_autostart()
    unregister_addin()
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
        ("update", cmd_update, "pull the latest code, make sure it runs, restart the helper"),
        ("restart", cmd_restart, "restart the background helper"),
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
    if i["frozen"] and a.cmd != "update":
        print("! " + install.FROZEN_WARNING.format(source=i["source"]) + "\n", file=sys.stderr)
    a.fn(a)


if __name__ == "__main__":
    main()
