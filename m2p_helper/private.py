"""Files only you can read: the helper's folder, its token, keys and manifest (which holds the add-in's key).

On macOS and Linux a home folder is often readable by other users of the computer, so the helper's folder
is made private (0700) and secret files are created private from the start (never written readable and
locked afterwards). Windows keeps a user's profile private already.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path


def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        with contextlib.suppress(OSError):
            path.chmod(0o700)
    return path


def write_private(path: Path, data: bytes | str) -> Path:
    """Write a file readable by its owner only, replacing it in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    if os.name != "nt":
        os.chmod(tmp, 0o600)  # in case the file existed with wider permissions
    os.replace(tmp, path)
    return path
