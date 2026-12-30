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


def do_menu(ctx, desktop, command):
    ctx.ServiceManager.createInstanceWithContext("org.manim2pptx.Commands", ctx).trigger(command)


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


def do_remove(ctx, desktop, n):
    slides = desktop.CurrentComponent.DrawPages
    slides.remove(slides.getByIndex(int(n)))


def do_duplicate(ctx, desktop, n):
    """Duplicate a slide, as from the slide list's menu: the copy lands right after it."""
    doc = desktop.CurrentComponent
    doc.duplicate(doc.DrawPages.getByIndex(int(n)))


def do_write(ctx, desktop, n, text):
    """Put a text box on a slide, as you would."""
    doc = desktop.CurrentComponent
    box = doc.createInstance("com.sun.star.drawing.TextShape")
    box.Position, box.Size = Point(2000, 2000), Size(8000, 1500)
    doc.DrawPages.getByIndex(int(n)).add(box)
    box.setString(text)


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
