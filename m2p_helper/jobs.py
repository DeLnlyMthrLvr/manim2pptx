"""Job manager: a pool of warm worker processes, jobs with progress, cancellation and a cache.

Each worker imports Manim and the presets once (3-5 s) and then serves jobs, so a click costs only
the compile itself. Manim keeps global state, so a worker is recycled after RECYCLE jobs, and a
cancelled job simply kills its worker and starts a fresh one."""

from __future__ import annotations

import contextlib
import json
import multiprocessing as mp
import os
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from multiprocessing.connection import wait
from pathlib import Path

RECYCLE = 25
STALL_S = 300  # a job with no progress for this long is stuck (an endless loop in the code?)
MAX_JOB_S = 3600  # and no job runs longer than this, progress or not
KEEP_JOBS = 200
CACHE_MB = 400
SLIDES = ("pptx_b64", "odp_b64")  # where a result holds its slides
TEX_CACHE_MB = 200


def _trim(folder: Path, pattern: str, limit_mb: int) -> None:
    """Delete the least recently used files until the folder is under the limit."""
    try:
        files = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        while files and total > limit_mb * 1024 * 1024:
            total -= files[0].stat().st_size
            files.pop(0).unlink(missing_ok=True)
    except OSError:
        pass


def _worker_main(conn, user_dir: str):
    """Worker process: import once, then run jobs sent over ``conn``."""
    os.environ.setdefault("PYTHONWARNINGS", "ignore")
    import warnings

    warnings.filterwarnings("ignore")
    from m2p_helper import engine

    try:
        import m2p_presets

        m2p_presets.load_user_presets(Path(user_dir))
    except Exception:  # noqa: BLE001
        pass
    try:
        conn.send(("ready", None, None))
    except OSError:
        return
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):  # the helper stopped (closed or reset): nothing more to do
            return
        if msg is None:
            return
        job_id, spec = msg

        def progress(stage, frac=None, _id=job_id):
            with contextlib.suppress(Exception):  # the manager may already be gone
                conn.send(("progress", _id, {"stage": stage, "progress": frac}))

        try:
            reply = ("done", job_id, engine.run(spec, progress))
        except engine.JobError as e:
            info = {"message": str(e), "field": e.field, "detail": e.detail, "errors": getattr(e, "errors", None)}
            reply = ("error", job_id, info)
        except Exception as e:  # noqa: BLE001
            info = {"message": f"internal error: {type(e).__name__}: {e}", "detail": traceback.format_exc(limit=8)}
            reply = ("error", job_id, info)
        try:
            conn.send(reply)
        except OSError:  # the helper stopped while this job ran
            return


class _Worker:
    def __init__(self, ctx, user_dir):
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=_worker_main, args=(child, str(user_dir)), daemon=True)
        self.proc.start()
        child.close()
        self.ready = False
        self.job: str | None = None
        self.served = 0
        self.started = time.time()

    def kill(self):
        with contextlib.suppress(Exception):
            self.proc.kill()
        with contextlib.suppress(Exception):
            self.proc.join(timeout=2)  # reaped, not left as a zombie
        with contextlib.suppress(Exception):
            self.conn.close()


class Job:
    def __init__(self, spec: dict, key: str):
        self.id = uuid.uuid4().hex[:12]
        self.spec, self.key = spec, key
        self.state = "queued"  # queued | running | done | error | cancelled
        self.stage, self.progress = "queued", 0.0
        self.result: dict | None = None
        self.error: dict | None = None
        self.created = time.time()
        self.started = self.finished = None
        self.heard = 0.0  # when the worker last reported progress
        self.cached = False
        self.group = spec.get("group")  # e.g. "preview:<pane>" -- a newer job supersedes older queued ones

    def public(self, with_pptx=False) -> dict:
        d = {
            "id": self.id,
            "state": self.state,
            "stage": self.stage,
            "progress": self.progress,
            "cached": self.cached,
            "elapsed_s": round((self.finished or time.time()) - (self.started or self.created), 2),
        }
        if self.error:
            d["error"] = {k: v for k, v in self.error.items() if k != "detail" or v}
        if self.result:
            d["result"] = {k: v for k, v in self.result.items() if with_pptx or k not in SLIDES}
            d["result"]["has_pptx"] = "pptx_b64" in self.result
        return d


class JobManager:
    def __init__(self, workers: int = 2, cache_dir: Path | None = None, user_dir: Path | None = None):
        self.ctx = mp.get_context("spawn")
        self.user_dir = user_dir or (Path.home() / ".manim2pptx" / "presets")
        self.cache_dir = cache_dir or (Path.home() / ".manim2pptx" / "cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.on_done = None  # called with each finished job (outside the lock)
        _trim(self.cache_dir / "tex", "*.svg", TEX_CACHE_MB)  # compiled LaTeX kept between jobs (engine.py)
        self.n = max(1, workers)
        self.lock = threading.RLock()
        self.workers: list[_Worker] = []
        self.queue: list[Job] = []
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.mem_cache: OrderedDict[str, dict] = OrderedDict()
        self._stop = False
        for _ in range(self.n):
            self.workers.append(_Worker(self.ctx, self.user_dir))
        self.thread = threading.Thread(target=self._loop, name="m2p-dispatch", daemon=True)
        self.thread.start()

    # ------------------------------------------------------------------ public API
    def submit(self, spec: dict) -> Job:
        from .engine import cache_key

        key = cache_key(spec)
        job = Job(spec, key)
        hit = self._cache_get(key)
        with self.lock:
            self.jobs[job.id] = job
            while len(self.jobs) > KEEP_JOBS:
                self.jobs.popitem(last=False)
            if hit is not None and not spec.get("no_cache"):
                job.state, job.stage, job.progress, job.cached = "done", "done", 1.0, True
                job.result, job.started = hit, time.time()
                job.finished = job.started
                return job
            if job.group:  # drop superseded queued jobs of the same group
                for old in [j for j in self.queue if j.group == job.group]:
                    self.queue.remove(old)
                    old.state, old.stage = "cancelled", "superseded"
            self.queue.append(job)
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or job.state not in ("queued", "running"):
                return False
            if job in self.queue:
                self.queue.remove(job)
            else:
                for i, w in enumerate(self.workers):
                    if w.job == job_id:
                        w.kill()
                        self.workers[i] = _Worker(self.ctx, self.user_dir)
            job.state, job.stage, job.finished = "cancelled", "cancelled", time.time()
            return True

    def status(self) -> dict:
        with self.lock:
            return {
                "workers": [
                    {"ready": w.ready, "busy": bool(w.job), "served": w.served, "alive": w.proc.is_alive()}
                    for w in self.workers
                ],
                "queued": len(self.queue),
                "cache_entries": len(self.mem_cache),
            }

    def restart_workers(self):
        """Pick up new user presets: replace idle workers now, busy ones when they finish."""
        with self.lock:
            for i, w in enumerate(self.workers):
                if not w.job:
                    w.kill()
                    self.workers[i] = _Worker(self.ctx, self.user_dir)
                else:
                    w.served = RECYCLE

    def shutdown(self):
        """Stop for good: no job runs and no worker is started again (the dispatch loop used to replace the
        workers this kills, leaving orphan processes behind)."""
        with self.lock:
            self._stop = True
            for w in self.workers:
                w.kill()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=5)
        for w in self.workers:
            w.kill()

    # ------------------------------------------------------------------ dispatch loop
    def _loop(self):
        while not self._stop:
            with self.lock:
                conns = {w.conn: w for w in self.workers if not w.conn.closed}
                self._assign()
                self._reap()
            ready = wait(list(conns), timeout=0.2) if conns else (time.sleep(0.2) or [])
            for c in ready:
                w = conns[c]
                try:
                    kind, job_id, payload = c.recv()
                except (EOFError, OSError):
                    self._replace(w, "the worker stopped unexpectedly")
                    continue
                self._handle(w, kind, job_id, payload)

    def _assign(self):
        for w in self.workers:
            if w.ready and not w.job and self.queue:
                job = self.queue.pop(0)
                w.job = job.id
                job.state, job.stage, job.started = "running", "starting", time.time()
                job.heard = job.started
                try:
                    w.conn.send((job.id, job.spec))
                except Exception:  # noqa: BLE001
                    self._replace(w, "could not reach the worker")

    def _reap(self):
        for w in list(self.workers):
            if not w.proc.is_alive():
                self._replace(w, "the worker crashed (out of memory?)")
            elif w.job:
                job = self.jobs.get(w.job)
                now = time.time()
                if job and job.started and now - job.heard > STALL_S:
                    self._replace(
                        w,
                        f"the animation made no progress for {STALL_S // 60} minutes (at: {job.stage}) and was "
                        "stopped; check the code for a loop that never ends",
                    )
                elif job and job.started and now - job.started > MAX_JOB_S:
                    self._replace(w, f"the job ran for over {MAX_JOB_S // 60} minutes and was stopped")

    def _replace(self, w: _Worker, why: str):
        with self.lock:
            if self._stop:  # shutting down: a worker that stops is not replaced
                w.kill()
                return
            if w.job and w.job in self.jobs:
                j = self.jobs[w.job]
                if j.state == "running":
                    j.state, j.stage, j.finished = "error", "error", time.time()
                    j.error = {"message": why}
            w.kill()
            if w in self.workers:
                self.workers[self.workers.index(w)] = _Worker(self.ctx, self.user_dir)

    def _handle(self, w: _Worker, kind: str, job_id, payload):
        with self.lock:
            if kind == "ready":
                w.ready = True
                return
            job = self.jobs.get(job_id)
            if kind == "progress":
                if job and job.state == "running":
                    job.heard = time.time()
                    job.stage = payload.get("stage", job.stage)
                    if payload.get("progress") is not None:
                        job.progress = float(payload["progress"])
                return
            store = False
            if job and job.state == "running":
                job.finished = time.time()
                if kind == "done":
                    job.state, job.stage, job.progress, job.result = "done", "done", 1.0, payload
                    store = True
                else:
                    job.state, job.stage, job.error = "error", "error", payload
            w.job = None
            w.served += 1
            if w.served >= RECYCLE:
                self._replace(w, "")
        if store:  # writing to disk can take a moment: not while holding the lock that every poll needs
            self._cache_put(job.key, payload)
            if self.on_done:
                with contextlib.suppress(Exception):
                    self.on_done(job)

    # ------------------------------------------------------------------ cache
    def _cache_get(self, key: str) -> dict | None:
        with self.lock:
            if key in self.mem_cache:
                self.mem_cache.move_to_end(key)
                return self.mem_cache[key]
        f = self.cache_dir / f"{key}.json"
        if f.exists():
            try:
                d = json.loads(f.read_text())
                os.utime(f)
                with self.lock:
                    self.mem_cache[key] = d
                return d
            except Exception:  # noqa: BLE001
                return None
        return None

    def _cache_put(self, key: str, result: dict):
        with self.lock:
            self.mem_cache[key] = result
            while len(self.mem_cache) > 40:
                self.mem_cache.popitem(last=False)
        if not any(k in result for k in SLIDES):  # previews stay in memory only
            return
        try:
            (self.cache_dir / f"{key}.json").write_text(json.dumps(result))
        except OSError:
            return
        _trim(self.cache_dir, "*.json", CACHE_MB)
