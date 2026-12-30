"""The menu's commands on a Mac: vnd.sun.star.script:manim2pptx.oxt|menu|menu.py$run(<command>). See oxt.py."""

import importlib.util
import sys
from pathlib import Path

import uno


def run(*args):
    extension = sys.modules.get("m2p_impress")
    if extension is None:  # LibreOffice may load this file more than once, but there must be one connection
        path = Path(uno.fileUrlToSystemPath(__file__)).parents[1] / "manim.py"
        spec = importlib.util.spec_from_file_location("m2p_impress", path)
        extension = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(extension)
        sys.modules["m2p_impress"] = extension
    extension.Commands(uno.getComponentContext()).trigger(args[-1])


g_exportedScripts = ()  # not a macro to pick from a list
