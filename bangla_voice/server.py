"""Local web server behind the studio window. Standard library only.

It listens on 127.0.0.1 and every request needs this session's secret cookie and a local Host
header, so other websites and other machines cannot reach your voices.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil

from . import audio, benchmark, models, srt
from .db import new_id
from .engines import registry
from .engines.client import EngineError, JobCancelled
from .studio import CONSENT, MAX_FILE_MB, PAUSES, Studio, StudioError

UI = Path(__file__).parent / "ui"
ROUTES = []


def route(method, pattern):
    def wrap(fn):
        ROUTES.append((method, re.compile(f"^{pattern}$"), fn))
        return fn
    return wrap


class App:
    def __init__(self, data_dir=None, preload=False):
        self.studio = Studio(data_dir)
        self.studio.preload = preload
        self.studio.start_queue()
        self.token = secrets.token_urlsafe(24)
        self.tasks: dict[str, dict] = {}
        base = self.studio.dir / "uploads"
        base.mkdir(exist_ok=True)
        for old in base.iterdir():  # left over from windows that are closed; other open windows keep theirs
            if not (old.name.isdigit() and psutil.pid_exists(int(old.name))):
                shutil.rmtree(old, ignore_errors=True)
        self.uploads = base / str(os.getpid())
        self.uploads.mkdir(exist_ok=True)

    def task(self, kind, fn) -> dict:
        """Run something slow in a thread; the page polls it."""
        if any(t["kind"] == kind and t["status"] == "running" for t in self.tasks.values()):
            raise StudioError("This is already running.")
        tid = new_id()
        t = self.tasks[tid] = {"id": tid, "kind": kind, "status": "running", "progress": 0.0, "message": "", "result": None, "error": None, "stop": False}

        def progress(f, m=None, *_):
            if t["stop"]:
                raise JobCancelled()
            if isinstance(f, (int, float)):
                t["progress"] = round(float(f), 3)
            t["message"] = m if isinstance(m, str) else t["message"]

        def run():
            try:
                t["result"], t["status"] = fn(progress), "done"
            except JobCancelled:
                t["status"] = "cancelled"
            except Exception as e:
                if not isinstance(e, (StudioError, EngineError, audio.AudioError, models.ModelError, ValueError, OSError)):
                    traceback.print_exc()
                t["error"], t["status"] = str(e), "failed"
        threading.Thread(target=run, daemon=True).start()
        return {"task": tid}

    def upload(self, uid) -> Path:
        hits = list((self.uploads / uid).iterdir()) if re.fullmatch(r"[0-9a-f]{12}", uid or "") and (self.uploads / uid).is_dir() else []
        if not hits:
            raise StudioError("The uploaded file is no longer available. Add it again.")
        return hits[0]

    def inside(self, p) -> Path:
        """Only files of this library can be read through the server."""
        q = Path(p).resolve()
        if not q.is_relative_to(self.studio.dir.resolve()) or q.suffix.lower() not in audio.READABLE or not q.is_file():
            raise StudioError("That file is not part of this library.")
        return q


def _engine(e):
    return {"id": e.id, "name": e.name, "summary": e.summary, "license": e.license, "commercial_use": e.commercial_use, "source": e.source, "revision": e.revision,
            "installed": e.installed, "missing": e.missing(), "sample_rate": e.sample_rate, "needs_transcript": e.needs_transcript, "multi_reference": e.multi_reference,
            "max_reference_s": e.max_reference_s, "watermark": e.watermark, "ram_mb": e.ram_mb, "download_mb": e.download_mb, "notes": e.notes,
            "params": [vars(p) for p in e.params]}


@route("GET", "/api/state")
def _(app, b):
    s = app.studio
    return {"voices": s.voices(), "engines": [_engine(e) for e in registry.ENGINES.values()], "engine": s.default_engine(), "modes": registry.MODES, "default_mode": s.default_mode(), "tuning": s.tuning(),
            "pauses": PAUSES, "consent": CONSENT, "theme": s.db.setting("theme", "dark"), "checker": s.analysis_ready, "data_dir": str(s.dir),
            "criteria": benchmark.RATED, "weights": benchmark.WEIGHTS, "sentences": benchmark.SENTENCES}


@route("GET", "/api/diagnose")
def _(app, b):
    return app.studio.diagnose()


@route("POST", "/api/settings")
def _(app, b):
    if "engine" in b:
        registry.get(b["engine"])
        app.studio.db.set_setting("engine", b["engine"])
    if b.get("measure_again"):
        app.studio.release_engine(forget=True)
    if b.get("theme") in ("dark", "light"):
        app.studio.db.set_setting("theme", b["theme"])


@route("POST", "/api/inspect")
def _(app, b):
    p = app.upload(b["upload"])
    x, sr = audio.load(p)
    return {"analysis": audio.analyze(x, sr).to_dict(), "peaks": audio.peaks(p), "path": str(p), "info": audio.probe(p)}


@route("POST", "/api/voices")
def _(app, b):
    return app.studio.create_voice(b.get("name", ""), [app.upload(u) for u in b.get("uploads", [])], consent=b.get("consent"), transcript=b.get("transcript", ""),
                                   trim=b.get("trim", True), normalize_level=b.get("normalize", True), noise_reduction=b.get("noise_reduction", False),
                                   start=b.get("start"), end=b.get("end"))


@route("PATCH", r"/api/voices/(\w+)")
def _(app, b, vid):
    return app.studio.update_voice(vid, name=b.get("name"), transcript=b.get("transcript"), notes=b.get("notes"), options=b.get("options"))


@route("DELETE", r"/api/voices/(\w+)")
def _(app, b, vid):
    app.studio.delete_voice(vid)


@route("POST", r"/api/voices/(\w+)/clips")
def _(app, b, vid):
    return app.studio.add_clip(vid, app.upload(b["upload"]))


@route("POST", r"/api/voices/(\w+)/transcribe")
def _(app, b, vid):
    return app.task(f"transcribe {vid}", lambda p: app.studio.transcribe_voice(vid, lambda *_: p(0.5, "Listening to the recording")))


@route("GET", r"/api/tasks/(\w+)")
def _(app, b, tid):
    if tid not in app.tasks:
        raise StudioError("Unknown task.")
    return app.tasks[tid]


@route("POST", r"/api/tasks/(\w+)/cancel")
def _(app, b, tid):
    if tid in app.tasks:
        app.tasks[tid]["stop"] = True


@route("POST", "/api/preview")
def _(app, b):
    return app.studio.preview_text(b.get("text", ""), bool(b.get("banglish")))


def _submit(app, b, text, **extra):
    return app.studio.submit(b.get("voice", ""), text, engine=b.get("engine"), mode=b.get("mode") or registry.AUTO, params=b.get("params"), seed=b.get("seed"), pauses=b.get("pauses"),
                             banglish=bool(b.get("banglish")), already_spoken=bool(b.get("already_spoken")), **extra)


@route("POST", "/api/generate")
def _(app, b):
    return {"job": _submit(app, b, b.get("text", ""), title=b.get("title"), once=True)}


@route("POST", "/api/batch")
def _(app, b):
    lines = [x.strip() for x in b.get("lines", []) if x.strip()]
    if not lines:
        raise StudioError("Enter at least one line.")
    batch = new_id()
    return {"batch": batch, "jobs": [_submit(app, b, x, batch=batch) for x in lines]}


@route("POST", "/api/srt")
def _(app, b):
    return {"job": _submit(app, b, "", cues=srt.parse(b.get("srt", "")), title=b.get("title") or "Subtitles")}


@route("GET", "/api/jobs")
def _(app, b):
    return [{k: j[k] for k in ("id", "title", "voice_id", "voice_name", "engine", "mode", "status", "stage", "progress", "error", "output", "duration", "elapsed", "batch", "created")} for j in app.studio.jobs()]


@route("GET", r"/api/jobs/(\w+)")
def _(app, b, jid):
    j = app.studio.job(jid)
    return {**j, "waiting": app.studio.waiting_for(j)}


@route("DELETE", r"/api/jobs/(\w+)")
def _(app, b, jid):
    app.studio.delete_job(jid)


@route("POST", r"/api/jobs/(\w+)/(cancel|resume)")
def _(app, b, jid, what):
    getattr(app.studio, what)(jid)


@route("POST", r"/api/jobs/(\w+)/regenerate")
def _(app, b, jid):
    app.studio.regenerate(jid, int(b["position"]), text=b.get("text"))


@route("POST", r"/api/jobs/(\w+)/pauses")
def _(app, b, jid):
    app.studio.assemble(jid, b.get("pauses"))
    return app.studio.job(jid)


@route("POST", r"/api/jobs/(\w+)/export")
def _(app, b, jid):
    fmt = b.get("format", "wav")
    opts = {"bitrate_kbps": int(b.get("bitrate", 192))} if fmt == "mp3" else {}
    if b.get("sample_rate"):
        opts["sample_rate"] = int(b["sample_rate"])
        if opts["sample_rate"] not in (16000, 22050, 24000, 44100, 48000):
            raise StudioError("Choose a sample rate from the list.")
    return app.studio.export(jid, fmt=fmt, normalize=bool(b.get("normalize")), trim=bool(b.get("trim")), **opts)


@route("POST", "/api/edit")
def _(app, b):
    src = app.upload(b["upload"]) if b.get("upload") else app.inside(b.get("path", ""))
    folder = app.studio.dir / "exports" / "edits"
    folder.mkdir(parents=True, exist_ok=True)
    keys = ("start", "end", "gain_db", "fade_in", "fade_out", "speed")
    return audio.edit(src, folder / f"edit_{new_id()}.wav", normalize=bool(b.get("normalize")), trim=bool(b.get("trim")), **{k: float(b[k]) for k in keys if b.get(k) is not None})


@route("GET", "/api/peaks")
def _(app, b):
    return audio.peaks(app.inside(b.get("path", "")))


@route("GET", "/api/dictionary")
def _(app, b):
    return app.studio.dictionary()


@route("POST", "/api/dictionary")
def _(app, b):
    app.studio.set_word(b.get("term", ""), b.get("spoken", ""))


@route("POST", "/api/dictionary/delete")
def _(app, b):
    app.studio.delete_word(b.get("term", ""))


@route("POST", r"/api/models/(\w+)/install")
def _(app, b, eid):
    logs = app.studio.dir / "logs"
    if eid == "checker":
        return app.task("install checker", lambda p: [models.install(n, logs, p) for n in ("asr", "ecapa")] and None)
    registry.get(eid)
    return app.task(f"install {eid}", lambda p: models.install_engine(eid, logs, p))


@route("POST", r"/api/models/(\w+)/(verify|remove)")
def _(app, b, eid, what):
    registry.get(eid)
    if what == "verify":
        return models.verify(eid)
    with app.studio._engines():
        app.studio._unload()
        return {"removed": models.remove_engine(eid)}


@route("GET", "/api/benchmarks")
def _(app, b):
    return benchmark.list_all(app.studio)


@route("GET", r"/api/benchmarks/([\d-]+)")
def _(app, b, bid):
    return benchmark.load(app.studio, bid)


@route("POST", "/api/benchmarks")
def _(app, b):
    v = app.studio.voice(b.get("voice", ""))
    return app.task("benchmark", lambda p: benchmark.run(app.studio, v["id"], b.get("engines"), b.get("sentences"), on_progress=p)["id"])


@route("POST", "/api/ratings")
def _(app, b):
    benchmark.rate(app.studio, str(app.inside(b["path"])), b["sentence"], b["engine"], b["scores"])


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: App

    def log_message(self, *a):
        pass

    def _reply(self, code, body=b"", kind="application/json", **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; img-src 'self' data:; frame-ancestors 'none'")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj):
        self._reply(code, json.dumps(obj, ensure_ascii=False).encode(), Cache_Control="no-store")

    def _allowed(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        cookies = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        return (host in ("127.0.0.1", "localhost") and (not origin or origin == f"http://{self.headers.get('Host')}")
                and secrets.compare_digest(cookies.get(f"bvs{self.server.server_port}", ""), self.app.token))

    def _handle(self):
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path == "/open" and secrets.compare_digest(query.get("key", ""), self.app.token):
            return self._reply(303, Location="/", Set_Cookie=f"bvs{self.server.server_port}={self.app.token}; HttpOnly; SameSite=Strict; Path=/")
        if not self._allowed():
            self.close_connection = True
            return self._reply(403, "Open the studio from its launcher.".encode(), "text/plain; charset=utf-8")
        if self.command == "PUT" and url.path == "/api/upload":
            return self._upload(query.get("name", ""))
        if self.command in ("GET", "HEAD") and url.path == "/media":
            return self._media(self.app.inside(query.get("path", "")), query.get("name"))
        if self.command in ("GET", "HEAD") and not url.path.startswith("/api/"):
            return self._static(url.path)
        body = query
        if self.command != "GET":
            n = int(self.headers.get("Content-Length") or 0)
            if n > 20 * 2**20:
                raise StudioError("That request is too large.")
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
        for method, pattern, fn in ROUTES:
            if method == self.command and (m := pattern.match(url.path)):
                return self._json(200, fn(self.app, body, *m.groups()))
        self._json(404, {"error": "Not found"})

    def _dispatch(self):
        try:
            self._handle()
        except (StudioError, audio.AudioError, EngineError, models.ModelError, ValueError, KeyError, TypeError) as e:
            self._json(400, {"error": f"Missing {e}" if isinstance(e, KeyError) else str(e)})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            traceback.print_exc()
            self._json(500, {"error": f"Unexpected problem: {e}"})

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _dispatch

    def _static(self, path):
        p = (UI / (path.lstrip("/") or "index.html")).resolve()
        if not p.is_relative_to(UI) or not p.is_file():
            return self._json(404, {"error": "Not found"})
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}.get(p.suffix, "application/octet-stream")
        self._reply(200, p.read_bytes(), kind + "; charset=utf-8", Cache_Control="no-cache")

    def _upload(self, name):
        name = Path(name.replace("\\", "/")).name or "recording"
        n = int(self.headers.get("Content-Length") or 0)
        if Path(name).suffix.lower() not in audio.READABLE or not 0 < n <= MAX_FILE_MB * 2**20:
            self.close_connection = True
            raise StudioError(f"Use a WAV, MP3, FLAC or M4A file up to {MAX_FILE_MB} MB.")
        uid = new_id()
        (self.app.uploads / uid).mkdir()
        with open(self.app.uploads / uid / name, "wb") as f:
            while n:
                part = self.rfile.read(min(n, 1 << 20))
                if not part:
                    raise StudioError("The upload was interrupted.")
                f.write(part)
                n -= len(part)
        self._json(200, {"upload": uid, "name": name})

    def _media(self, p, name):
        size, start, end, code = p.stat().st_size, 0, p.stat().st_size - 1, 200
        head = {"Accept_Ranges": "bytes", "Cache_Control": "no-store"}
        if m := re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or ""):
            if m[1]:
                start, end = int(m[1]), min(int(m[2] or end), end)
            elif m[2]:
                start = max(0, size - int(m[2]))
            if start > end:
                return self._reply(416, Content_Range=f"bytes */{size}")
            code, head["Content_Range"] = 206, f"bytes {start}-{end}/{size}"
        if name:
            head["Content_Disposition"] = "attachment; filename*=UTF-8''" + urllib.parse.quote(Path(name).name)
        with open(p, "rb") as f:
            f.seek(start)
            data = f.read(end - start + 1)
        # Sent after closing the file: a browser can take minutes to fetch it all, and Windows would not let it be replaced meanwhile.
        self._reply(code, data, mimetypes.guess_type(p.name)[0] or "application/octet-stream", **head)


def make_server(data_dir=None, port=0, preload=False) -> ThreadingHTTPServer:
    app = App(data_dir, preload)
    srv = ThreadingHTTPServer(("127.0.0.1", port), type("H", (Handler,), {"app": app}))
    srv.daemon_threads = True
    srv.app = app
    srv.url = f"http://127.0.0.1:{srv.server_port}/open?key={app.token}"
    return srv


def open_window(url):
    """Use a browser's app window when there is one, so the studio looks like a desktop program."""
    for b in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser", "chrome.exe", "msedge.exe"):
        if exe := shutil.which(b):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1360,900"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            exe = Path(base or ".") / "Microsoft/Edge/Application/msedge.exe"
            if exe.is_file():
                subprocess.Popen([str(exe), f"--app={url}"])
                return
    webbrowser.open(url)


def serve(data_dir=None, port=0, window=True) -> int:
    srv = make_server(data_dir, port, preload=True)
    print(f"Bangla Voice Studio is running. Open {srv.url}\nPress Ctrl+C to stop.", flush=True)
    if window:
        open_window(srv.url)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.app.studio.close()
        srv.server_close()
    return 0
