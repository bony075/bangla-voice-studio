"""Engine worker protocol: newline-delimited JSON over stdin/stdout.

Each engine runs in its own virtual environment as a child process, so dependency
conflicts and native crashes never reach the application. This file may only use the
standard library, numpy and soundfile, because it is imported from every engine env.

Request : {"id": str, "op": "load"|"synthesize"|"cancel"|"ping"|"shutdown", ...}
Response: {"id": str, "event": "progress"|"result"|"error"|"cancelled", ...}
"""
from __future__ import annotations

import faulthandler
import json
import os
import queue
import sys
import threading
import time
import traceback


QUIET_S = 60  # after this long without news, the log is told where every thread stands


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
        faulthandler.dump_traceback_later(QUIET_S)
        self._emit({"id": self.id, "event": "progress", "stage": stage, "done": done, "total": total})


class Ahead:
    """Does the next piece of work in a second thread while the first one is busy with something else.

    Its result is used only if exactly that work is asked for next. Whatever went wrong here happens again there,
    where it is reported, so nothing has to be handled twice.
    """

    def __init__(self):
        self._thread = None

    def start(self, key, work):
        """`work(progress)` has to call progress(fraction) often; that is also where it is stopped."""
        self.stop()
        self._key, self._at, self._made, self._end = key, 0.0, None, threading.Event()

        def run():
            try:
                self._made = [work(self._progress)]
            except Cancelled:
                pass
            except Exception:
                traceback.print_exc()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def _progress(self, fraction):
        if self._end.is_set():
            raise Cancelled()
        self._at = fraction

    def stop(self):
        if self._thread:
            self._end.set()
            self._thread.join()
            self._thread = None

    def do(self, key, work, progress, check=lambda: None):
        """What `work` gives: the result made ahead if there is one, or else it is done now. `check` may raise to give up waiting."""
        if self._thread and self._key == key:
            said = None
            while self._thread.is_alive():
                check()
                if self._at != said:  # repeating old news would hide a hanging engine from the studio
                    said = self._at
                    progress(said)
                self._thread.join(0.2)
            self._thread = None
            if self._made:
                return self._made[0]
        self.stop()
        return work(progress)


def peak_rss_mb():
    """Most memory this process has used, in MB. The standard library has no portable call for it."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                                                   "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            c = Counters()
            c.cb = ctypes.sizeof(Counters)
            if not k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return None
            return round(c.PeakWorkingSetSize / 2**20)
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # kilobytes on Linux, bytes on macOS
        return round(peak / 2**20 if sys.platform == "darwin" else peak / 1024)
    except Exception:  # a missing number must never fail a finished generation
        return None


def private_pipes():
    """Keep the two protocol pipes for the protocol only: (requests, replies).

    Everything else in this process, and every program it starts, gets an empty standard input, and
    what it prints goes to stderr. On Windows this is what makes loading a model possible at all: while one
    thread waits for the next request, every other use of that pipe waits too, and libraries do look at
    standard input when they are loaded (the Fortran runtime inside scipy, for one). They waited for ever.
    """
    requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)
    os.close(empty)
    os.dup2(2, 1)
    if os.name == "nt":  # libraries ask Windows for these handles, not Python
        import ctypes
        import msvcrt
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32")
        k32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
        for number, fd in ((-10, 0), (-11, 1)):
            k32.SetStdHandle(number & 0xFFFFFFFF, msvcrt.get_osfhandle(fd))
    sys.stdin, sys.stdout = open(0, encoding="utf-8", closefd=False), sys.stderr
    return requests, replies


def full_speed():
    """Windows 11 may move a program without a visible window to the slow, power-saving cores. Ask it not to do that to this one."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        state = (wintypes.ULONG * 3)(1, 1, 0)  # PROCESS_POWER_THROTTLING_STATE: version 1, control execution speed, throttling off
        k32.SetProcessInformation(k32.GetCurrentProcess(), 4, state, ctypes.sizeof(state))  # 4 = ProcessPowerThrottling
    except (AttributeError, OSError):
        pass  # Windows versions without it do not throttle this way


def serve(engine):
    """Run `engine` (load(params, job) and synthesize(request, job)) until shutdown or EOF."""
    requests, replies = private_pipes()
    faulthandler.enable()  # a crash inside a library leaves its place in the log
    full_speed()
    lock = threading.Lock()

    def emit(msg):
        with lock:
            replies.write(json.dumps(msg, ensure_ascii=False) + "\n")
            replies.flush()

    jobs, pending = {}, queue.Queue()

    def reader():
        for line in requests:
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
        for job in list(jobs.values()):  # the studio is gone: do not keep computing for nobody
            job.cancel()
        pending.put((None, None))

    threading.Thread(target=reader, daemon=True).start()

    while True:
        req, job = pending.get()
        if req is None or req.get("op") == "shutdown":
            sys.stderr.flush()
            os._exit(0)  # a normal exit would wait for the reader, which waits for the next request
        started = time.monotonic()
        faulthandler.dump_traceback_later(QUIET_S)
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
            out["peak_rss_mb"] = peak_rss_mb()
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
            faulthandler.cancel_dump_traceback_later()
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
