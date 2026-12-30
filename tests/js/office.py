"""A real LibreOffice for test_impress.mjs: `python3 office.py <port> <what> [arguments]`, one action per call."""

import json
import os
import sys
import time

import uno
from com.sun.star.awt import Point, Size
from com.sun.star.beans import PropertyValue


def main(port, what, *args):
    local = uno.getComponentContext()
    resolve = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local).resolve
    for _ in range(120):
        try:
            ctx = resolve(f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext")
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
    print(json.dumps(globals()[f"do_{what}"](ctx, desktop, *args)))


def pages(doc):
    return [doc.DrawPages.getByIndex(i) for i in range(doc.DrawPages.Count)]


def do_open(ctx, desktop, url):
    desktop.loadComponentFromURL(url, "_blank", 0, ())


def do_menu(ctx, desktop, url):
    frame = desktop.CurrentComponent.CurrentController.Frame
    ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx).executeDispatch(
        frame, url, "_self", 0, ()
    )


def effects(page):
    n, todo = 0, [page.AnimationNode]
    while todo:
        node = todo.pop()
        n += 1
        if hasattr(node, "createEnumeration"):
            e = node.createEnumeration()
            while e.hasMoreElements():
                todo.append(e.nextElement())
    return n


def do_state(ctx, desktop):
    doc = desktop.CurrentComponent
    view = doc.CurrentController
    return {
        "slides": [
            {
                "shapes": p.Count,
                "effects": effects(p),
                "texts": [
                    s.getString()
                    for s in (p.getByIndex(i) for i in range(p.Count))
                    if s.ShapeType.endswith("TextShape")
                ],
                "tags": sum(1 for n in p.UserDefinedAttributes.getElementNames() if "M2P_" in n),
            }
            for p in pages(doc)
        ],
        "at": pages(doc).index(view.getCurrentPage()),
        "documents": sum(1 for _ in _each(desktop.getComponents())),
        "clipboard": _clipboard(ctx),
    }


def _each(parts):
    e = parts.createEnumeration()
    while e.hasMoreElements():
        yield e.nextElement()


def _clipboard(ctx):
    got = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.datatransfer.clipboard.SystemClipboard", ctx
    ).getContents()
    return [f.MimeType for f in got.getTransferDataFlavors()] if got else []


def do_go(ctx, desktop, n):
    doc = desktop.CurrentComponent
    doc.CurrentController.setCurrentPage(doc.DrawPages.getByIndex(int(n)))


def do_duplicate(ctx, desktop, n):
    """Duplicate a slide, as from the slide list's menu: the copy lands right after it."""
    doc = desktop.CurrentComponent
    doc.duplicate(doc.DrawPages.getByIndex(int(n)))


def do_write(ctx, desktop, n, text, y=2000, behind="", click=""):
    """Put a text box on a slide, as you would: behind everything, or with an effect of its own on a click."""
    doc = desktop.CurrentComponent
    page = doc.DrawPages.getByIndex(int(n))
    box = doc.createInstance("com.sun.star.drawing.TextShape")
    box.Position, box.Size = Point(2000, int(y)), Size(8000, 1500)
    page.add(box)
    box.setString(text)
    if behind:
        box.ZOrder = 0
    if click:

        def make(kind):
            return ctx.ServiceManager.createInstanceWithContext(f"com.sun.star.animations.{kind}", ctx)

        def value(name, v):
            return uno.createUnoStruct("com.sun.star.beans.NamedValue", name, v)

        step, inner, effect, show = (make(k) for k in ("ParallelTimeContainer",) * 3 + ("AnimateSet",))
        step.Begin = uno.Enum("com.sun.star.animations.Timing", "INDEFINITE")
        inner.Begin = effect.Begin = show.Begin = 0.0
        step.Fill = inner.Fill = effect.Fill = show.Fill = 3
        effect.UserData = (value("node-type", 1), value("preset-class", 1), value("preset-id", "ooo-entrance-appear"))
        show.Target, show.AttributeName, show.To, show.Duration = box, "Visibility", True, 0.001
        effect.appendChild(show)
        inner.appendChild(effect)
        step.appendChild(inner)
        next(_each(page.AnimationNode)).appendChild(step)


def _shape(page, name):
    return next(s for s in (page.getByIndex(i) for i in range(page.Count)) if s.Name.startswith(name))


def do_note(ctx, desktop, n, text):
    sheet = desktop.CurrentComponent.DrawPages.getByIndex(int(n)).getNotesPage()
    for i in range(sheet.Count):
        if sheet.getByIndex(i).ShapeType.endswith("NotesShape"):
            sheet.getByIndex(i).setString(text)


def do_retitle(ctx, desktop, n, text):
    _shape(desktop.CurrentComponent.DrawPages.getByIndex(int(n)), "m2p_title").setString(text)


def do_hide(ctx, desktop, n):
    desktop.CurrentComponent.DrawPages.getByIndex(int(n)).Visible = False


def do_move(ctx, desktop, n):
    """Move the first drawn shape of a slide."""
    page = desktop.CurrentComponent.DrawPages.getByIndex(int(n))
    s = next(
        s for s in (page.getByIndex(i) for i in range(page.Count)) if s.Name.startswith("m") and s.Name[1:].isdigit()
    )
    s.Position = Point(s.Position.X + 500, s.Position.Y)


def do_remove(ctx, desktop, n):
    slides = desktop.CurrentComponent.DrawPages
    slides.remove(slides.getByIndex(int(n)))


def do_undo(ctx, desktop):
    desktop.CurrentComponent.UndoManager.undo()


def do_redo(ctx, desktop):
    desktop.CurrentComponent.UndoManager.redo()


def do_look(ctx, desktop, n):
    """Everything on one slide that isn't a drawing."""
    page = desktop.CurrentComponent.DrawPages.getByIndex(int(n))
    sheet = page.getNotesPage()
    found = [page.getByIndex(i) for i in range(page.Count)]
    return {
        "texts": {
            s.getString(): [s.Name, s.Position.X, s.Position.Y, s.ZOrder]
            for s in found
            if s.ShapeType.endswith("TextShape")
        },
        "steps": [
            any(_aims(c, s) for s in found if s.ShapeType.endswith("TextShape"))
            for c in _each(next(_each(page.AnimationNode)))
        ]
        if page.AnimationNode.hasElements()
        else [],
        "notes": "".join(
            s.getString()
            for s in (sheet.getByIndex(i) for i in range(sheet.Count))
            if s.ShapeType.endswith("NotesShape")
        ),
        "visible": page.Visible,
        "count": page.Count,
    }


def _aims(node, shape):
    return getattr(node, "Target", None) == shape or (
        hasattr(node, "createEnumeration") and any(_aims(n, shape) for n in _each(node))
    )


def do_save(ctx, desktop, url, reopen=""):
    doc = desktop.CurrentComponent
    doc.storeAsURL(url, ())
    if reopen:
        doc.close(True)
        p = PropertyValue()
        p.Name, p.Value = "ReadOnly", False
        desktop.loadComponentFromURL(url, "_blank", 0, (p,))


main(*sys.argv[1:])
sys.stdout.flush()
os._exit(0)  # without this, LibreOffice's Python bridge sometimes crashes while it closes
