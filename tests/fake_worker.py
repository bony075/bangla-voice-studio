"""Stand-in engine for testing the application around a model. Produces tones, never speech."""
import os
import stat
import subprocess
import sys
import time

import numpy as np

from worker_sdk import serve, write_wav


class Fake:
    def load(self, p, job):
        self.device = p.get("device", "card")
        if p.get("fast_library") == "crashes" and self.device != "cpu":
            os._exit(3)
        child = subprocess.run([sys.executable, "-c", "import sys; print(len(sys.stdin.read()))"], capture_output=True, text=True, timeout=20)
        return {"device": "cpu", "sample_rate": 24000, "stdin_is_the_pipe": stat.S_ISFIFO(os.fstat(0).st_mode), "read": sys.stdin.read(), "child_read": child.stdout.strip()}

    def synthesize(self, req, job):
        if req.get("task") == "tune":
            return {"device": self.device, "text_on": "cpu", "batch": 2, "text_threads": 1, "audio_threads": 1, "decoder_ms": 900}
        if "items" in req:
            return {"items": [self.one(i, job) for i in req["items"]]}
        return self.one(req, job)

    def one(self, req, job):
        if "CRASH" in req["text"] or "CARD" in req["text"] and self.device != "cpu":
            os._exit(3)
        if "HANG" in req["text"]:
            time.sleep(3600)
        if "FAIL" in req["text"]:
            raise RuntimeError("the model rejected this text")
        if "NAN" in req["text"]:
            return write_wav(req["out_path"], np.full(100, np.nan), 24000)
        steps = 200 if "SLOW" in req["text"] else 3
        for i in range(steps):
            job.progress("speaking", i, steps)
            time.sleep(0.02)
        print("library noise on stdout", file=sys.stdout)
        t = np.arange(int(24000 * (0.4 + 0.02 * len(req["text"])))) / 24000
        return {**write_wav(req["out_path"], 0.2 * np.sin(2 * np.pi * (150 + req["seed"] % 100) * t), 24000), "truncated": False}


serve(Fake())
