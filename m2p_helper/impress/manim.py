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
from com.sun.star.awt import Point, Size, XCallback
from com.sun.star.beans import PropertyValue
from com.sun.star.frame import XStatusListener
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


# Impress adds a number to these names on slides that are pasted, copied or brought back by Undo
FOOTER, NUMBER, TITLE = "M2P Footer", "M2P Slide Number", "m2p_title"


def shapes(page):
    return [s for s in (page.getByIndex(i) for i in range(page.Count)) if not s.Name.startswith((FOOTER, NUMBER))]


def look(s):
    """Name, place, size and text of a shape."""
    text = s.getString() if s.ShapeType.endswith(("TitleTextShape", "TextShape")) else ""
    return (s.Name, s.Position.X, s.Position.Y, s.Size.Width, s.Size.Height, text)


def drawing(page):
    """How a slide's shapes looked when it was made, to tell later what is yours."""
    return [look(s) for s in shapes(page)]


def like(a, b):
    """The same shape in the same place, give or take the rounding of a saved file."""
    return a[0] == b[0] and all(abs(x - y) <= 3 for x, y in zip(a[1:5], b[1:5]))


class Ticked(unohelper.Base, XStatusListener):
    """Hears whether a menu command is ticked."""

    now = False

    def statusChanged(self, event):
        self.now = event.State is True

    def disposing(self, _):
        pass


def ticked(ctx, controller, command):
    """Whether a menu command is ticked in a window, as those that choose the view are."""
    transformer = ctx.ServiceManager.createInstanceWithContext("com.sun.star.util.URLTransformer", ctx)
    _, url = transformer.parseStrict(uno.createUnoStruct("com.sun.star.util.URL", Complete=command))
    dispatch, answer = controller.Frame.queryDispatch(url, "_self", 0), Ticked()
    if dispatch is not None:
        dispatch.addStatusListener(answer, url)  # answers at once, and again at every change
        dispatch.removeStatusListener(answer, url)
    return answer.now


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


def children(node):
    out = []
    if hasattr(node, "createEnumeration"):
        e = node.createEnumeration()
        while e.hasMoreElements():
            out.append(e.nextElement())
    return out


def nodes(node):
    return 1 + sum(nodes(n) for n in children(node))


def target(node):
    t = getattr(node, "Target", None)
    return getattr(t, "Shape", t)  # a paragraph's effect names the paragraph and its shape


def moves(node, those):
    """Does this effect belong to one of the shapes?"""
    return target(node) in those or any(moves(n, those) for n in children(node))


def retarget(node, pairs):
    """Point a copied effect at the copied shapes: pairs = [(old, new)]."""
    for old, new in pairs:
        if target(node) == old:
            t = node.Target
            if hasattr(t, "Shape"):
                t.Shape = new
                node.Target = t
            else:
                node.Target = new
    for n in children(node):
        retarget(n, pairs)


def sequence(page):
    """The slide's main sequence of effects: its children are the clicks."""
    return next(iter(children(page.AnimationNode)), None)


def animated(page):
    """How many effect nodes a slide has. (Its empty containers don't count: Impress adds those by itself.)"""
    return sum(nodes(click) for click in children(sequence(page)))


def background(page):
    b = page.Background
    return f"{b.FillStyle.value} {b.FillColor}" if b is not None else ""


class Yours:
    """What you added to or changed on one of an animation's slides."""

    def __init__(self, page, tags):
        self.page = page
        self.shapes = []  # (shape, is it behind the drawing?)
        self.title = self.notes = None  # new text
        self.steps, self.effects = [], []  # clicks of your own; effects among the animation's
        self.look = []  # settings of the slide
        self.lost = []
        if "M2P_DRAWN" not in tags:
            return
        left = [tuple(x) for x in json.loads(tags["M2P_DRAWN"])]
        total = len(left)
        same = changed = 0
        for s in shapes(page):
            now = look(s)
            was = next((w for w in left if like(now, w)), None) or next((w for w in left if w[0] == now[0]), None)
            if was is None:
                self.shapes.append((s, same + changed == 0))
                continue
            left.remove(was)
            if not like(now, was) or (now[5] != was[5] and not now[0].startswith(TITLE)):
                changed += 1
            else:
                same += 1
                if now[5] != was[5]:
                    self.title = (was[5], now[5])
        if changed or same < total:
            self.lost.append("changes to the drawn shapes")
        if notes(page) != tags.get("M2P_NOTES", ""):
            self.notes = notes(page)
        if not page.Visible:
            self.look.append("Visible")
        if page.TransitionType:
            self.look += [
                "TransitionType",
                "TransitionSubtype",
                "TransitionDirection",
                "TransitionDuration",
                "TransitionFadeColor",
            ]
        if background(page) != tags.get("M2P_BG", background(page)):
            self.look.append("Background")
        if page.createAnnotationEnumeration().hasMoreElements():
            self.lost.append("comments")
        mine = [s for s, _ in self.shapes]
        extra = 0
        for click in children(sequence(page)):
            effects = [e for inner in children(click) for e in children(inner)]
            own = [e for e in effects if moves(e, mine)]
            if own and len(own) == len(effects):
                self.steps.append(click)
                extra += nodes(click)
            else:
                self.effects += own
                extra += sum(nodes(e) for e in own)
        if animated(page) - extra != int(tags.get("M2P_EFFECTS", animated(page) - extra)):
            self.lost.append("changes to the animation's effects")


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
        self.footer = None  # its settings, as last drawn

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
            self.doc, self.ids, self.checked, self.footer = found[0], {}, set(), None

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

    def yours(self, ids):
        return [Yours(p, self.tags(p)) for p in map(self.page, ids)]

    def op_additions(self, ids):
        """What you added to an animation's slides, and what of it can't be kept."""
        pages, found = self.pages(), self.yours(ids)
        lost = [{"slide": pages.index(y.page) + 1, "what": what} for y in found for what in y.lost]
        places = [pages.index(y.page) for y in found]
        between = [n for n in range(min(places), max(places)) if n not in places]
        lost += [
            {"slide": n + 1, "what": "the place of your slide between its steps: it goes before them"} for n in between
        ]
        kept = {
            "shapes": sum(len(y.shapes) for y in found),
            "titles": sum(y.title is not None for y in found),
            "notes": sum(y.notes is not None for y in found),
            "other": sum(bool(y.look) for y in found),
        }
        return {"kept": kept, "lost": lost, "groups": []}

    def op_replace(self, job, ids, keep=0):
        """Put a finished job's slides in place of an animation's, with what you added. One step to undo."""
        undo = self.doc.UndoManager
        undo.enterUndoContext("Update animation")
        new = []
        try:
            old = self.yours(ids)
            new = self.paste(self.slides_of(job), old[-1].page)
            try:
                for y in old:
                    self.carry(y, new[self.counterpart(y.page, [o.page for o in old], new)])
            except Exception:
                for p in new:
                    self.doc.DrawPages.remove(p)
                raise
            self.op_delete(ids)
            self.doc.CurrentController.setCurrentPage(new[min(keep, len(new) - 1)])
            return [self.id(p) for p in new]
        finally:
            undo.leaveUndoContext()

    def counterpart(self, page, old, new):
        """Which new slide continues an old one: the same place, or if the animation has more or fewer slides now,
        the same line of code, or else the nearest."""
        at = old.index(page)
        if len(old) == len(new) or at == 0:
            return min(at, len(new) - 1)
        line = self.tags(page).get("M2P_LINE")
        lines = [self.tags(p).get("M2P_LINE") for p in new]
        return lines.index(line) if line and line in lines else min(at, len(new) - 1)

    def carry(self, y, page):
        """Bring what is yours to a new slide."""
        for name in y.look:
            setattr(page, name, getattr(y.page, name))
        if y.notes is not None:
            sheet = page.getNotesPage()
            for i in range(sheet.Count):
                if sheet.getByIndex(i).ShapeType == "com.sun.star.presentation.NotesShape":
                    sheet.getByIndex(i).setString(y.notes)
        if y.title is not None:
            for s in shapes(page):
                if s.Name.startswith(TITLE) and s.getString() == y.title[0]:  # one changed in the form wins
                    s.setString(y.title[1])
        if not y.shapes:
            return
        control = self.doc.CurrentController
        dispatch = self.make("com.sun.star.frame.DispatchHelper").executeDispatch
        clipboard = self.make("com.sun.star.datatransfer.clipboard.SystemClipboard")
        saved = clipboard.getContents()
        control.setCurrentPage(y.page)
        picked = self.make("com.sun.star.drawing.ShapeCollection")
        for s, _ in y.shapes:
            picked.add(s)
        control.select(picked)
        dispatch(control.Frame, ".uno:Copy", "", 0, ())
        before = page.Count
        control.setCurrentPage(page)
        self.until(lambda: control.getCurrentPage() == page)
        dispatch(control.Frame, ".uno:Paste", "", 0, ())
        self.until(lambda: page.Count >= before + len(y.shapes))
        with contextlib.suppress(Exception):
            clipboard.setContents(saved, None)
        came = [page.getByIndex(i) for i in range(before, page.Count)]
        if len(came) != len(y.shapes):
            raise RuntimeError("Impress did not take over the shapes you added.")
        pairs = [(s, new) for (s, _), new in zip(y.shapes, came)]
        for old, new in pairs:
            new.Name, new.Position, new.Size = old.Name, old.Position, old.Size
        for depth, ((_, behind), new) in enumerate(zip(y.shapes, came)):
            if behind:
                new.ZOrder = depth
        clicks = sequence(page)
        for effect in y.effects:
            copy = effect.createClone()
            retarget(copy, pairs)
            first = next(iter(children(clicks)), None)
            children(first)[-1].appendChild(copy)
        for click in y.steps:
            copy = click.createClone()
            retarget(copy, pairs)
            clicks.appendChild(copy)

    def op_footer(self, text, numbers, skip_first, font, colours, plain):
        """Keep the footer and slide numbers up to date, as the PowerPoint side does (ppt.js, syncFooter). Returns how
        many boxes changed. After new settings that is a step to undo; after new slides it belongs to the step that
        brought them, so that one Undo takes back both."""
        todo = list(self.footer_changes(text, numbers, skip_first, font, colours, plain))
        same, self.footer = self.footer == (text, numbers, skip_first), (text, numbers, skip_first)
        if not todo:  # opening a step would already forget what Redo can bring back
            return 0
        undo = self.doc.UndoManager
        if same and undo.isUndoPossible():
            undo.enterHiddenUndoContext()
        else:
            undo.enterUndoContext("Footer")
        try:
            for page, box, name, words, look in todo:
                if not words:
                    page.remove(box)
                    continue
                if box is None:
                    box = self.doc.createInstance("com.sun.star.drawing.TextShape")
                    page.add(box)
                    box.Name = name
                self.write_footer(box, words, **look)
        finally:
            undo.leaveUndoContext()
        return len(todo)

    def footer_changes(self, text, numbers, skip_first, font, colours, plain):
        """(slide, its box or None, name, text or "" to remove the box, look); an animation's slides share a number."""
        pages, n, last = self.pages(), 0, None
        w, h = pages[0].Width, pages[0].Height
        size = max(9, min(14, round(h / 100 * 72 / 25.4 * 0.022)))
        margin, tall = w * 0.025, size * 2 * 25.4 / 72 * 100
        top = h - margin * 0.6 - tall
        for i, page in enumerate(pages):
            uid = self.tags(page).get("M2P_SCENE_UID")
            n += not uid or uid != last
            last = uid
            show = not (skip_first and i == 0)
            colour = int(colours.get(uid, plain).lstrip("#"), 16)
            for name, words, x, width, side in (
                (FOOTER, text if show else "", margin, w * 0.7, "LEFT"),
                (NUMBER, str(n) if show and numbers else "", w - margin - w * 0.1, w * 0.1, "RIGHT"),
            ):
                have = [s for s in (page.getByIndex(k) for k in range(page.Count)) if s.Name.startswith(name)]
                for s in have[1:] if words else have:
                    yield page, s, name, "", None
                s = have[0] if have else None
                if words and not (
                    s and (s.getString(), s.CharColor, s.CharFontName) == (words, colour, font or s.CharFontName)
                ):
                    place = (round(x), round(top), round(width), round(tall))
                    yield (
                        page,
                        s,
                        name,
                        words,
                        {"place": place, "side": side, "size": size, "colour": colour, "font": font},
                    )

    def write_footer(self, box, words, place, side, size, colour, font):
        x, y, w, h = place
        box.setString(words)
        box.TextAutoGrowHeight = box.TextAutoGrowWidth = box.TextWordWrap = False
        box.TextVerticalAdjust = uno.Enum("com.sun.star.drawing.TextVerticalAdjust", "CENTER")
        box.ParaAdjust = uno.Enum("com.sun.star.style.ParagraphAdjust", side)
        box.CharHeight, box.CharColor = size, colour
        if font:
            box.CharFontName = font
        box.Size, box.Position = Size(w, h), Point(x, y)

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
        new = self.paste(self.slides_of(job), pages[i])
        self.doc.CurrentController.setCurrentPage(new[0])
        return [self.id(p) for p in new]

    def slides_of(self, job):
        return base64.b64decode(helper("GET", f"/api/jobs/{job}/odp", timeout=180)["odp_b64"])

    def until(self, ready, seconds=10):
        """Views open, and slides arrive, once LibreOffice gets round to it."""
        toolkit = self.make("com.sun.star.awt.Toolkit")
        end = time.time() + seconds
        while not ready() and time.time() < end:
            toolkit.processEventsToIdle()
            time.sleep(0.02)
        toolkit.processEventsToIdle()

    def paste(self, odp, after):
        """Slides are copied through the clipboard: it is LibreOffice's only way that brings their effects. It
        leaves the tags behind, so those are written afterwards; your clipboard is put back."""
        dispatch = self.make("com.sun.star.frame.DispatchHelper").executeDispatch

        def view(controller, command):
            dispatch(controller.Frame, command, "", 0, ())
            self.until(lambda: ticked(self.ctx, controller, command))

        sorter = ".uno:DiaMode"  # where whole slides are copied and pasted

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
            view(source.CurrentController, sorter)
            for command in (".uno:SelectAll", ".uno:Copy"):
                dispatch(source.CurrentController.Frame, command, "", 0, ())
            control.setCurrentPage(after)
            view(control, sorter)
            dispatch(control.Frame, ".uno:Paste", "", 0, ())
            self.until(lambda: self.doc.DrawPages.Count >= len(before) + made.Count)
            view(control, ".uno:NormalMultiPaneGUI")
            new = [p for p in self.pages() if p not in before]
            if len(new) != made.Count:
                for p in new:
                    self.doc.DrawPages.remove(p)
                raise RuntimeError("Impress did not take the slides.")
            for i, page in enumerate(new):
                old = made.getByIndex(i)
                drawn = json.dumps(drawing(page), separators=(",", ":"))
                tags = {**self.tags(old), **self.tags(old, heavy=True), "M2P_DRAWN": drawn, "M2P_NOTES": notes(page)}
                tags |= {"M2P_EFFECTS": str(animated(page)), "M2P_BG": background(page)}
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
