"""Which code may run: code you wrote here, or code from a presentation you agreed to run.

A code animation stores its Python in the slides, so a presentation from someone else carries code that
would run on your computer, with your permissions, the moment it re-renders. The helper therefore runs a
code job only if its code is trusted: the add-in asks you first, and code you wrote in the Code view or
agreed to run is remembered here, by fingerprint (SHA-256 of the code and the helper modules it imports),
so asking happens once per animation, not on every update. Presets need no trust: their values are checked
and their code is part of this program.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

MAX_ENTRIES = 20_000  # the oldest fingerprints go first


def fingerprint(source: str, deps: dict | None = None) -> str:
    h = hashlib.sha256()
    h.update(str(source).encode("utf-8"))
    for name in sorted(deps or {}):  # helper modules run too
        h.update(b"\0" + str(name).encode("utf-8") + b"\0" + str(deps[name]).encode("utf-8"))
    return h.hexdigest()


class TrustStore:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.items: list[str] = [str(x) for x in json.loads(path.read_text())["trusted"]]
        except (OSError, ValueError, KeyError, TypeError):
            self.items = []
        self.set = set(self.items)

    def trusted(self, source: str, deps: dict | None = None) -> bool:
        return fingerprint(source, deps) in self.set

    def add(self, source: str, deps: dict | None = None) -> None:
        fp = fingerprint(source, deps)
        with self.lock:
            if fp in self.set:
                return
            self.items.append(fp)
            self.set.add(fp)
            if len(self.items) > MAX_ENTRIES:
                for old in self.items[: len(self.items) - MAX_ENTRIES]:
                    self.set.discard(old)
                self.items = self.items[-MAX_ENTRIES:]
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"trusted": self.items}, f)
        os.replace(tmp, self.path)
