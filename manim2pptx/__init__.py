"""manim2pptx: compile Manim CE scenes into native, re-editable PowerPoint slides."""

from .compiler import CompileOptions, compile_scene
from .recorder import record_scene

__all__ = ["record_scene", "compile_scene", "CompileOptions"]
