"""Runs an engine worker in its own environment and talks to it over pipes."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import uuid
from pathlib import Path

import psutil

from .. import paths

STUCK_S = 120  # an engine that does nothing at all for this long will never answer


class EngineError(Exception):
    def __init__(self, message, kind="error"):
        super().__init__(message)
        self.kind = kind


class JobCancelled(Exception):
    pass


class Worker:
    """One worker process. Jobs run one at a time; cancel() may be called from any thread.

    An engine can crash, run out of memory or hang inside a library. None of that may leave a caller waiting for ever.
    """

    def __init__(self, env: str, script: str, log_path: Path):
        python = paths.env_python(env)
        if not python.exists():
            raise EngineError(f"The '{env}' environment is not installed. Run: scripts/setup.sh", "environment_missing")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path = log_path
        self._log = open(log_path, "ab" if not log_path.exists() or log_path.stat().st_size < 5_000_000 else "wb")
        # Offline switches: an engine must never reach the network during generation.
        environ = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                   "PYTHONPATH": str(paths.WORKERS), "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "TOKENIZERS_PARALLELISM": "false"}
        environ.pop("PYTHONHOME", None)
        self.proc = subprocess.Popen([str(python), str(paths.WORKERS / script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self._log, env=environ, cwd=str(paths.ROOT), text=True, encoding="utf-8", errors="replace")
        try:  # Linux: if memory runs out, the engine is stopped (its job can be resumed) and not the user's other programs
            Path(f"/proc/{self.proc.pid}/oom_score_adj").write_text("800")
        except OSError:
            pass
        self._write_lock, self._job_lock = threading.Lock(), threading.Lock()
        self._current: str | None = None
        self._lines: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self._lines.put(line)
        finally:
            self._lines.put(None)

    @property
    def alive(self):
        return self.proc.poll() is None

    def _send(self, msg):
        with self._write_lock:
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, ValueError, OSError):
                raise self._died() from None

    def _died(self):
        try:
            code = self.proc.wait(timeout=5)  # its output can end a moment before the exit code is known
        except subprocess.TimeoutExpired:
            code = None
        if code in (-9, 137):
            return EngineError("The engine was stopped by the system, most likely because memory ran out. Close other programs and try again.", "out_of_memory")
        return EngineError(f"The engine stopped unexpectedly (exit code {code}).\n{self._tail()}", "worker_died")

    def _tail(self):
        return self.log_path.read_bytes()[-1500:].decode(errors="replace").strip() if self.log_path.exists() else ""

    def _work(self):
        """What the worker has done so far: processor seconds, megabytes read, thousands of memory pages touched."""
        try:
            p = psutil.Process(self.proc.pid)
            cpu = p.cpu_times()
            io = p.io_counters() if hasattr(p, "io_counters") else None
            return cpu.user + cpu.system, io.read_bytes >> 20 if io else 0, getattr(p.memory_info(), "num_page_faults", 0) >> 10
        except psutil.Error:
            return None

    def call(self, op, on_progress=None, **fields) -> dict:
        with self._job_lock:
            job_id = uuid.uuid4().hex
            self._current = job_id
            news, still, work = ("starting the voice engine" if op == "load" else "working", None, None), 0, None
            try:
                self._send({"id": job_id, "op": op, **fields})
                while True:
                    try:
                        line = self._lines.get(timeout=1)
                    except queue.Empty:
                        # Repeating the last news keeps the clock moving and lets the caller cancel while the engine is busy.
                        if on_progress:
                            on_progress(*news)
                        still, now = still + 1, self._work()  # seconds awake: a computer that slept has no stuck engine
                        if not work or not now or now[0] - work[0] > 0.2 + 0.02 * still or now[1:] != work[1:]:
                            still, work = 0, now
                        if still >= STUCK_S:
                            self.proc.kill()
                            self.proc.wait()
                            raise EngineError(f"The voice engine stopped responding ({news[0]}) and was closed. Try again. If it keeps happening, "
                                              f"the end of this file tells where it stands: {self.log_path}\n{self._tail()}", "stuck")
                        continue
                    if line is None:
                        self._lines.put(None)  # for the next caller
                        raise self._died()
                    work = None
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if msg.get("id") != job_id:
                        continue
                    ev = msg["event"]
                    if ev == "progress":
                        news = msg["stage"], msg.get("done"), msg.get("total")
                        if on_progress:
                            on_progress(*news)
                    elif ev == "result":
                        return msg
                    elif ev == "cancelled":
                        raise JobCancelled()
                    elif ev == "error":
                        raise EngineError(msg["message"], msg.get("kind", "error"))
            except BaseException as e:
                if not isinstance(e, EngineError) and self.alive:
                    # The caller gave up (usually a cancel raised from on_progress). Late replies
                    # carry this job's id, so the next call skips them and the model stays loaded.
                    self._send({"op": "cancel", "target": job_id})
                raise
            finally:
                self._current = None

    def cancel(self):
        if (job := self._current) and self.alive:
            self._send({"op": "cancel", "target": job})

    def close(self):
        if self.alive:
            try:
                self._send({"op": "shutdown"})
                self.proc.wait(5)
            except (EngineError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
        self._reader.join(5)  # closing a pipe that is being read would wait on Windows
        for s in (self.proc.stdin, self.proc.stdout, self._log):
            try:
                s.close()
            except OSError:
                pass
