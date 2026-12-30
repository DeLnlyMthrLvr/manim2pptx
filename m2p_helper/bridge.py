"""Between the panel and the Impress extension. In PowerPoint the panel calls Office.js; LibreOffice has nothing
like it, so the panel's requests go through the helper to the extension inside LibreOffice, which waits for them.

    panel      call(op, args)         -> the extension's answer
    extension  next()                 <- a request, and later done(id, result)
    menu       command(name)          -> the panel's events()"""

from __future__ import annotations

import contextlib
import itertools
import queue
import threading
import time

WAIT = 25  # seconds a waiting connection is held before it asks again
GONE = 6  # seconds without a waiting connection after which the other side counts as closed


class BridgeError(Exception):
    pass


class _Line:
    """One side that waits for messages."""

    def __init__(self):
        self.messages = queue.Queue()
        self.waiting: dict[int, object] = {}  # the connections being held, each with its "still there?"
        self.last = 0.0
        self.ids = itertools.count()

    @property
    def open(self) -> bool:
        return any(there() for there in list(self.waiting.values())) or time.time() - self.last < GONE

    def next(self, timeout: float, there) -> dict | None:
        """The next message; None after a while without one. ``there()`` tells whether the other side still
        listens: a window that was closed must not swallow what is meant for the next one."""
        me, until = next(self.ids), time.time() + timeout
        self.waiting[me] = there
        try:
            while there() and time.time() < until:
                with contextlib.suppress(queue.Empty):
                    message = self.messages.get(timeout=0.5)
                    if there():
                        self.last = time.time()
                        return message
                    self.messages.put(message)
            if there():
                self.last = time.time()
            return None
        finally:
            del self.waiting[me]


class Bridge:
    def __init__(self):
        self.extension, self.panel = _Line(), _Line()
        self.ids = itertools.count(1)
        self.calls: dict[int, dict] = {}

    def call(self, op: str, args: dict, timeout: float = 180) -> object:
        if not (self.extension.open or self.calls):  # with calls under way it is busy, not gone
            raise BridgeError("Impress is not connected: choose something from its Manim menu.")
        job = {"id": next(self.ids), "op": op, "args": args}
        self.calls[job["id"]] = answer = {"ready": threading.Event()}
        self.extension.messages.put(job)
        try:
            if not answer["ready"].wait(timeout):
                raise BridgeError("Impress did not answer in time.")
        finally:
            self.calls.pop(job["id"], None)
        if answer.get("error"):
            raise BridgeError(str(answer["error"]))
        return answer.get("result")

    def next(self, there=lambda: True, timeout: float = WAIT) -> dict:
        """The next request for the extension; {} when there is none for a while."""
        while True:
            job = self.extension.next(timeout, there)
            if job is None or job["id"] in self.calls:  # nobody waits for the others any more
                return job or {}

    def done(self, job_id: int, result: object, error: str | None):
        answer = self.calls.get(job_id)
        if answer:
            answer.update(result=result, error=error)
            answer["ready"].set()

    def command(self, name: str) -> bool:
        """A choice from the menu. False if no panel is open; one that opens soon gets it then."""
        was_open = self.panel.open
        self.panel.messages.put({"command": name, "at": time.time()})
        return was_open

    def events(self, there=lambda: True, timeout: float = WAIT) -> dict:
        """The next choice from the menu, for the panel; {} when there is none for a while."""
        while True:
            e = self.panel.next(timeout, there)
            if e is None or time.time() - e["at"] < 60:
                return {"command": e["command"]} if e else {}
