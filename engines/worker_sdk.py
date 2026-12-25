"""Engine worker protocol: newline-delimited JSON over stdin/stdout.

Each engine runs in its own virtual environment as a child process, so dependency
conflicts and native crashes never reach the application. This file may only use the
standard library, numpy and soundfile, because it is imported from every engine env.

Request : {"id": str, "op": "load"|"synthesize"|"cancel"|"ping"|"shutdown", ...}
Response: {"id": str, "event": "progress"|"result"|"error"|"cancelled", ...}
"""
from __future__ import annotations

import json
import os
import queue
import resource
import sys
import threading
import time
import traceback


class Cancelled(Exception):
    """Raised inside an engine when the current job has been cancelled."""


class Job:
    """Handle given to an engine so it can report progress and notice cancellation."""

    def __init__(self, job_id, emit):
        self.id = job_id
        self._emit = emit
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def progress(self, stage, done=None, total=None):
        self.check()
        self._emit({"id": self.id, "event": "progress", "stage": stage, "done": done, "total": total})


def _protect_stdout():
    """Keep fd 1 for the protocol only; send everything libraries print to stderr."""
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return proto


def serve(engine):
    """Run `engine` (load(params, job) and synthesize(request, job)) until shutdown or EOF."""
    proto = _protect_stdout()
    lock = threading.Lock()

    def emit(msg):
        with lock:
            proto.write(json.dumps(msg, ensure_ascii=False) + "\n")
            proto.flush()

    jobs, pending = {}, queue.Queue()

    def reader():
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except ValueError:
                emit({"id": None, "event": "error", "kind": "protocol", "message": "invalid JSON request"})
                continue
            if req.get("op") == "cancel":
                job = jobs.get(req.get("target"))
                if job:
                    job.cancel()
                continue
            job = Job(req.get("id"), emit)
            jobs[job.id] = job
            pending.put((req, job))
        pending.put((None, None))

    threading.Thread(target=reader, daemon=True).start()

    while True:
        req, job = pending.get()
        if req is None or req.get("op") == "shutdown":
            return
        started = time.monotonic()
        try:
            job.check()
            if req["op"] == "ping":
                out = {"pid": os.getpid()}
            elif req["op"] == "load":
                out = engine.load(req.get("params") or {}, job) or {}
            elif req["op"] == "synthesize":
                out = engine.synthesize(req, job)
            else:
                raise ValueError(f"unknown op {req['op']!r}")
            out["elapsed_s"] = round(time.monotonic() - started, 3)
            out["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
            emit({"id": job.id, "event": "result", **out})
        except Cancelled:
            emit({"id": job.id, "event": "cancelled"})
        except MemoryError:
            emit({"id": job.id, "event": "error", "kind": "out_of_memory", "message": "Not enough memory for this model."})
        except Exception as exc:  # reported to the app with its cause, never swallowed
            traceback.print_exc()
            kind = "out_of_memory" if "out of memory" in str(exc).lower() else type(exc).__name__
            emit({"id": job.id, "event": "error", "kind": kind, "message": str(exc) or type(exc).__name__})
        finally:
            jobs.pop(job.id, None)


def write_wav(path, samples, sample_rate):
    """Write float32 WAV after checking the model really produced usable audio."""
    import numpy as np
    import soundfile as sf

    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    if x.size == 0:
        raise RuntimeError("the model returned no audio")
    if not np.isfinite(x).all():
        raise RuntimeError("the model returned invalid (NaN/Inf) samples")
    sf.write(path, x, sample_rate, subtype="FLOAT")
    return {"path": path, "sample_rate": sample_rate, "duration_s": round(x.size / sample_rate, 3)}
