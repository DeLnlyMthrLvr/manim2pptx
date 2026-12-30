"""The Manim extension for LibreOffice Impress. It runs inside LibreOffice, with its own Python: standard
library and UNO only.

The menu's commands open the side panel, which is the same page as in PowerPoint, in a window of its own. The
panel asks the helper for something ("insert these slides", "which slide is in view?"), the helper passes it on
to this extension (bridge.py), and it is done here, on LibreOffice's main thread (Slides)."""

import base64
import contextlib
import json
import os
import platform
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import uno
import unohelper
from com.sun.star.awt import XCallback
from com.sun.star.beans import PropertyValue
from com.sun.star.task import XJobExecutor

NAME = "org.manim2pptx.Commands"
NS = "https://github.com/DeLnlyMthrLvr/manim2pptx"
HEAVY = ("M2P_SOURCE_GZ_B64", "M2P_DEPS_GZ_B64", "M2P_FILES_GZ_B64")  # megabytes: read for one animation only
IMPRESS = "com.sun.star.presentation.PresentationDocument"
EMU = 360  # per 1/100 mm, LibreOffice's unit


# ------------------------------------------------------------------------------------------ the helper
class Helper:
    """Calls to the helper on this computer. Its address, key and certificate come with the extension."""

    def __init__(self):
        self.conf = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))
        handlers = [urllib.request.ProxyHandler({})]  # never through a proxy
        if self.conf["url"].startswith("https:"):
            handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cadata=self.conf["ca"])))
        self.open = urllib.request.build_opener(*handlers).open

    def __call__(self, method, path, body=None, timeout=15):
        req = urllib.request.Request(
            self.conf["url"] + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-M2P-Token": self.conf["key"], "Content-Type": "application/json"},
        )
        with self.open(req, timeout=timeout) as r:
            return json.loads(r.read())


# ------------------------------------------------------------------------------------------ the presentation
def prop(name, value):
    p = PropertyValue()
    p.Name, p.Value = name, value
    return p


def drawing(page):
    """Name, place, size and text of every shape: how a slide looked when it was made, to tell what is yours."""
    out = []
    for i in range(page.Count):
        s = page.getByIndex(i)
        text = s.getString() if s.ShapeType.endswith(("TitleTextShape", "TextShape")) else ""
        out.append((s.Name, s.Position.X, s.Position.Y, s.Size.Width, s.Size.Height, text))
    return out


def like(a, b):
    """The same shape, give or take the rounding of a saved file."""
    return a[0] == b[0] and a[5] == b[5] and all(abs(x - y) <= 3 for x, y in zip(a[1:5], b[1:5]))


def main_view(controller):
    """The view in the middle of the window: ImpressView, SlideSorter, ..."""
    anywhere = uno.Enum("com.sun.star.drawing.framework.AnchorBindingMode", "INDIRECT")
    for r in controller.getConfigurationController().getCurrentConfiguration().getResources(None, "", anywhere):
        if "/view/" in r.ResourceURL and r.Anchor.ResourceURL.endswith("CenterPane"):
            return r.ResourceURL.split("/")[-1]
    return ""


def carriers(shapes, most=20):
    """The first shapes that can hold attributes, with those (pictures and groups can't, but a group's parts can)."""
    for i in range(min(shapes.Count, most)):
        s = shapes.getByIndex(i)
        if s.PropertySetInfo.hasPropertyByName("UserDefinedAttributes"):
            yield s, s.UserDefinedAttributes
        elif hasattr(s, "Count"):
            yield from carriers(s, 1)


def notes(page):
    sheet = page.getNotesPage()
    for i in range(sheet.Count):
        s = sheet.getByIndex(i)
        if s.ShapeType == "com.sun.star.presentation.NotesShape" and not s.IsEmptyPresentationObject:
            return s.getString()
    return ""


class Slides:
    """What the panel can ask for. Slides go by an id of their own, valid while the presentation is open."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.make = lambda service: ctx.ServiceManager.createInstanceWithContext(service, ctx)
        self.desktop = self.make("com.sun.star.frame.Desktop")
        self.doc = None
        self.ids = {}  # page -> id
        self.count = 0
        self.checked = set()  # pages looked at by restore()

    # -- the presentation in front (or the last one that was)
    def attach(self):
        found = []
        c = self.desktop.getCurrentComponent()
        if c is not None and hasattr(c, "supportsService") and c.supportsService(IMPRESS):
            found.append(c)
        parts = self.desktop.getComponents().createEnumeration()
        while parts.hasMoreElements():
            d = parts.nextElement()
            if hasattr(d, "supportsService") and d.supportsService(IMPRESS) and d.CurrentController is not None:
                found.append(d)
        if self.doc is not None and self.doc in found[1:] and found[0] != c:
            return
        if not found:
            raise RuntimeError("Open a presentation in Impress first.")
        if found[0] != self.doc:
            self.doc, self.ids, self.checked = found[0], {}, set()

    def pages(self):
        p = self.doc.DrawPages
        return [p.getByIndex(i) for i in range(p.Count)]

    def id(self, page):
        if page not in self.ids:
            self.count += 1
            self.ids[page] = f"s{self.count}"
        return self.ids[page]

    def page(self, sid):
        for p in self.pages():
            if self.ids.get(p) == sid:
                return p
        raise RuntimeError("That slide is no longer in the presentation.")

    # -- tags: attributes of the page, saved with the presentation
    def tags(self, page, heavy=False):
        attrs = page.UserDefinedAttributes
        names = [n for n in attrs.getElementNames() if n.split(":")[-1].startswith("M2P_")]
        return {k: attrs.getByName(n).Value for n in names for k in [n.split(":")[-1]] if (k in HEAVY) == heavy}

    def tag(self, page, values):
        """Set (or with None, remove) tags."""
        attrs = page.UserDefinedAttributes
        for k, v in values.items():
            name = "m2p:" + k
            if attrs.hasByName(name):
                attrs.removeByName(name)
            if v is not None:
                a = uno.createUnoStruct("com.sun.star.xml.AttributeData")
                a.Namespace, a.Type, a.Value = NS, "CDATA", str(v)
                attrs.insertByName(name, a)
        page.UserDefinedAttributes = attrs

    def spare(self, page, values):
        """Duplicated and copied slides lose their tags, but their shapes keep theirs: a copy goes there."""
        for shape, attrs in carriers(page):
            had = attrs.hasByName("m2p:M2P_TAGS")
            if had:
                attrs.removeByName("m2p:M2P_TAGS")
            if values:
                a = uno.createUnoStruct("com.sun.star.xml.AttributeData")
                a.Namespace, a.Type, a.Value = NS, "CDATA", json.dumps(values)
                attrs.insertByName("m2p:M2P_TAGS", a)
            if had or values:
                shape.UserDefinedAttributes = attrs
                return

    def restore(self, page):
        if page in self.checked:
            return
        self.checked.add(page)
        if self.tags(page):
            return
        for _, attrs in carriers(page):
            if attrs.hasByName("m2p:M2P_TAGS"):
                return self.tag(page, json.loads(attrs.getByName("m2p:M2P_TAGS").Value))

    # -- what the panel asks for (op_...)
    def op_deck(self):
        """Every slide with its small tags, and the ones selected."""
        pages = self.pages()
        for p in pages:
            self.restore(p)
        return {
            "doc": self.doc.RuntimeUID,
            "slides": [{"id": self.id(p), "tags": self.tags(p)} for p in pages],
            "selected": [self.id(p) for p in self.selected()],
            "presenting": bool(self.doc.Presentation.isRunning()),
        }

    def op_heavy(self, id):  # noqa: A002
        return self.tags(self.page(id), heavy=True)

    def op_set_tags(self, entries):
        for e in entries:
            self.tag(self.page(e["id"]), {e["key"]: e["value"]})

    def op_remove_tags(self):
        n = 0
        for p in self.pages():
            names = [*self.tags(p), *self.tags(p, heavy=True)]
            self.tag(p, dict.fromkeys(names))
            if names:
                self.spare(p, None)
            n += len(names)
        return n

    def op_info(self):
        url = self.doc.getURL()
        p = self.doc.DrawPages.getByIndex(0)
        return {
            "title": Path(uno.fileUrlToSystemPath(url)).stem if url.startswith("file:") else "",
            "slide": {"w": p.Width * EMU, "h": p.Height * EMU},
            "settings": self.settings(),
        }

    def settings(self):
        props = self.doc.DocumentProperties.UserDefinedProperties
        names = [q.Name for q in props.PropertySetInfo.Properties if q.Name.startswith("m2p.")]
        return {n: json.loads(props.getPropertyValue(n)) for n in names}

    def op_set_setting(self, key, value):
        props = self.doc.DocumentProperties.UserDefinedProperties
        text = json.dumps(value)
        if props.PropertySetInfo.hasPropertyByName(key):
            props.setPropertyValue(key, text)
        else:
            props.addProperty(key, 128, text)  # REMOVABLE

    def op_theme(self):
        """The colours, fonts and size new animations can match, from the first slide's master."""
        page = self.doc.DrawPages.getByIndex(0)
        master = page.MasterPage
        styles = self.doc.StyleFamilies.getByName(master.Name)
        title, body = styles.getByName("title"), styles.getByName("outline1")
        bg = master.Background
        solid = bg is not None and bg.FillStyle.value == "SOLID"
        accents = []
        with contextlib.suppress(Exception):  # from LibreOffice 7.6: two backgrounds, two texts, six accents, ...
            accents = [f"{c & 0xFFFFFF:06X}" for c in master.Theme.getColorSet()[4:10]]
        return {
            "background": f"{bg.FillColor & 0xFFFFFF:06X}" if solid else "FFFFFF",
            "text": None if body.CharColor < 0 else f"{body.CharColor:06X}",  # below 0: automatic
            "accents": accents,
            "font": body.CharFontName,
            "title_font": title.CharFontName,
            "slide": {"w": page.Width * EMU, "h": page.Height * EMU},
        }

    def selected(self):
        c = self.doc.CurrentController
        try:
            got = c.getSelection()  # slides picked in the slide sorter or the slide list
            if got is not None and hasattr(got, "getByIndex"):
                pages = self.pages()
                got = [got.getByIndex(i) for i in range(got.getCount())]
                got = [p for p in pages if p in got]
                if got:
                    return got
        except Exception:  # noqa: BLE001
            pass
        page = c.getCurrentPage()
        return [page] if page is not None and page in self.pages() else []

    def op_select(self, ids):
        self.doc.CurrentController.setCurrentPage(self.page(ids[0]))

    def op_delete(self, ids):
        going = [self.page(i) for i in ids]
        if len(going) == self.doc.DrawPages.Count:  # a presentation always has a slide
            self.doc.DrawPages.insertNewByIndex(self.doc.DrawPages.Count)
        for p in going:
            self.ids.pop(p, None)
            self.doc.DrawPages.remove(p)

    def op_additions(self, ids):
        """What of yours is on an animation's slides and would be lost with them."""
        lost = []
        for sid in ids:
            page = self.page(sid)
            tags, number = self.tags(page), self.pages().index(page) + 1
            if "M2P_DRAWN" not in tags:
                continue
            was = [tuple(x) for x in json.loads(tags["M2P_DRAWN"])]
            now = drawing(page)
            left = list(was)
            changed = extra = 0
            for shape in now:
                same = next((w for w in left if like(shape, w)), None)
                if same is not None:
                    left.remove(same)
                elif any(shape[0] == w[0] for w in left):
                    changed += 1
                else:
                    extra += 1
            if extra:
                lost.append({"slide": number, "what": "shapes, text or pictures you added"})
            if changed or len(now) - extra < len(was):
                lost.append({"slide": number, "what": "drawn shapes you changed or deleted"})
            if notes(page) != tags.get("M2P_NOTES", ""):
                lost.append({"slide": number, "what": "your notes"})
        return {"kept": {"shapes": 0, "titles": 0, "notes": 0, "other": 0}, "lost": lost, "groups": []}

    def op_insert(self, job, after=None):
        """Put a finished job's slides after a slide (or the selection, but never inside an animation).
        Returns the new slides' ids."""
        pages = self.pages()
        at = self.page(after) if after else (self.selected() or [pages[-1]])[-1]
        i = pages.index(at)
        if not after:
            uid = self.tags(at).get("M2P_SCENE_UID")
            while uid and i + 1 < len(pages) and self.tags(pages[i + 1]).get("M2P_SCENE_UID") == uid:
                i += 1
        new = self.paste(base64.b64decode(helper("GET", f"/api/jobs/{job}/odp", timeout=180)["odp_b64"]), pages[i])
        self.doc.CurrentController.setCurrentPage(new[0])
        return [self.id(p) for p in new]

    def paste(self, odp, after):
        """Slides are copied through the clipboard: it is LibreOffice's only way that brings their effects. It
        leaves the tags behind, so those are written afterwards; your clipboard is put back."""
        dispatch = self.make("com.sun.star.frame.DispatchHelper").executeDispatch
        toolkit = self.make("com.sun.star.awt.Toolkit")

        def until(ready, seconds=10):  # views open, and slides arrive, once LibreOffice gets round to it
            end = time.time() + seconds
            while not ready() and time.time() < end:
                toolkit.processEventsToIdle()
                time.sleep(0.02)

        def sorter(controller):  # the slide sorter, where whole slides are copied and pasted
            dispatch(controller.Frame, ".uno:DiaMode", "", 0, ())
            until(lambda: main_view(controller) == "SlideSorter")
            toolkit.processEventsToIdle()

        clipboard = self.make("com.sun.star.datatransfer.clipboard.SystemClipboard")
        yours = clipboard.getContents()
        fd, name = tempfile.mkstemp(".odp", "m2p-")
        with os.fdopen(fd, "wb") as f:
            f.write(odp)
        source = None
        before = self.pages()
        control = self.doc.CurrentController
        try:
            source = self.desktop.loadComponentFromURL(
                uno.systemPathToFileUrl(name), "_blank", 0, (prop("Hidden", True), prop("ReadOnly", False))
            )
            made = source.DrawPages
            first = made.getByIndex(0)
            if (first.Width, first.Height) != (after.Width, after.Height):  # Impress would ask about scaling
                raise RuntimeError("The slide size changed meanwhile. Please try again.")
            sorter(source.CurrentController)
            for command in (".uno:SelectAll", ".uno:Copy"):
                dispatch(source.CurrentController.Frame, command, "", 0, ())
            control.setCurrentPage(after)
            sorter(control)
            dispatch(control.Frame, ".uno:Paste", "", 0, ())
            until(lambda: self.doc.DrawPages.Count >= len(before) + made.Count)
            dispatch(control.Frame, ".uno:NormalMultiPaneGUI", "", 0, ())
            new = [p for p in self.pages() if p not in before]
            if len(new) != made.Count:
                for p in new:
                    self.doc.DrawPages.remove(p)
                raise RuntimeError("Impress did not take the slides.")
            for i, page in enumerate(new):
                old = made.getByIndex(i)
                drawn = json.dumps(drawing(page), separators=(",", ":"))
                tags = {**self.tags(old), **self.tags(old, heavy=True), "M2P_DRAWN": drawn, "M2P_NOTES": notes(page)}
                self.tag(page, tags)
                tags.pop("M2P_FILES_GZ_B64", None)  # pictures and data are too large to keep twice
                self.spare(page, tags)
            return new
        finally:
            if source is not None:
                source.close(True)
            if yours is not None:
                with contextlib.suppress(Exception):
                    clipboard.setContents(yours, None)
            os.unlink(name)


# ------------------------------------------------------------------------------------------ the connection
class OnMain(unohelper.Base, XCallback):
    """Runs a function on LibreOffice's main thread and waits for it."""

    def __init__(self, fn):
        self.fn, self.result, self.error, self.ready = fn, None, None, threading.Event()

    def notify(self, _):
        try:
            self.result = self.fn()
        except Exception as e:  # noqa: BLE001
            self.error = getattr(e, "Message", "") or str(e) or type(e).__name__
            traceback.print_exc()
        self.ready.set()


class Connection:
    """Waits for the panel's requests, which the helper passes on, and answers them."""

    def __init__(self, ctx):
        self.ctx, self.slides, self.thread = ctx, Slides(ctx), None

    def start(self):
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self.work, daemon=True, name="manim2pptx")
            self.thread.start()

    def work(self):
        quiet = 0
        while True:
            try:
                job = helper("POST", "/api/impress/next", {}, timeout=40)
                quiet = 0
            except Exception:  # noqa: BLE001  (the helper restarts, or the computer sleeps)
                quiet += 1
                time.sleep(min(5, quiet))
                continue
            if job.get("op"):
                self.answer(job)

    def answer(self, job):
        def do():
            self.slides.attach()
            return getattr(self.slides, "op_" + job["op"])(**job.get("args", {}))

        call = OnMain(do)
        main = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", self.ctx)
        main.addCallback(call, None)
        call.ready.wait(170)
        out = {
            "id": job["id"],
            "result": call.result,
            "error": call.error if call.ready.is_set() else "Impress is busy.",
        }
        for _ in range(3):
            try:
                helper("POST", "/api/impress/done", out)
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)


def open_panel(url):
    """The panel in a window without browser controls where Chrome, Edge or Chromium can make one, or in a tab."""
    size = "--window-size=460,900"
    system = platform.system()
    if system == "Darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser"):
            if Path(f"/Applications/{app}.app").exists():
                subprocess.Popen(["open", "-na", app, "--args", f"--app={url}", size])
                return
    elif system == "Windows":
        for base in (os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")):
            for exe in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
                if base and Path(base, exe).exists():
                    subprocess.Popen([str(Path(base, exe)), f"--app={url}", size])
                    return
    else:
        clean = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}  # LibreOffice's own libraries
        for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            if shutil.which(exe):
                subprocess.Popen([exe, f"--app={url}", size], env=clean, start_new_session=True)
                return
        if shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", url], env=clean, start_new_session=True)
            return
    webbrowser.open(url)


# ------------------------------------------------------------------------------------------ the menu
class Commands(unohelper.Base, XJobExecutor):
    """The menu calls this: service:org.manim2pptx.Commands?<command>."""

    def __init__(self, ctx):
        self.ctx = ctx

    def trigger(self, command):
        global connection
        try:
            if connection is None:
                connection = Connection(self.ctx)
            connection.start()
            got = helper("POST", "/api/impress/command", {"command": command}, timeout=5)
            if not got["panel"]:
                open_panel(f"{helper.conf['url']}/addin/taskpane.html?impress=1&t={got['ticket']}")
        except (urllib.error.URLError, OSError) as e:
            text = "The Manim helper is not running. Start it from a terminal with: m2p restart"
            if isinstance(e, urllib.error.HTTPError):
                text = "The Manim extension is out of date. In a terminal, run: m2p restart"
            self.say(f"{text}\n\n({getattr(e, 'reason', e)})")

    def say(self, text):
        frame = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", self.ctx).CurrentFrame
        window = frame.ContainerWindow if frame else None
        kind = uno.Enum("com.sun.star.awt.MessageBoxType", "WARNINGBOX")
        toolkit = self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.Toolkit", self.ctx)
        toolkit.createMessageBox(window, kind, 1, "Manim", text).execute()


helper = Helper()
connection = None
g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(Commands, NAME, (NAME,))
