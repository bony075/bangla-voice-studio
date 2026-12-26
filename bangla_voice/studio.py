"""The application core. The desktop app, CLI and MCP server are all thin layers over Studio."""
from __future__ import annotations

import contextlib
import os
import random
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

from . import audio, hardware, paths, quality
from .db import Database, new_id
from .engines import registry
from .engines.client import EngineError, JobCancelled, Worker
from .text.chunk import split
from .text.normalize import normalize

CONSENT = "I own this voice, or the speaker has explicitly allowed me to clone it."
PAUSES = {"clause": 0.12, "sentence": 0.35, "paragraph": 0.7, "end": 0.0}
MAX_FILE_MB = 500
SLOW_DECODER_MS = 200  # one guided decoder pass over 6 s of audio; above this, Balanced takes about as long as the speech itself, or longer
ANALYSIS_FILES = ("asr/model.bin", "ecapa/embedding_model.ckpt")
# Ways to run an engine that can speak several sentences at once, fastest first: as measured; without the graphics card; and with
# PyTorch alone, which is slowest but runs everywhere. After a crash or hang, the next one is used.
SAFER = ({}, {"device": "cpu"}, {"device": "cpu", "gguf_path": None})
TUNED = ("device", "text_on", "text_threads", "audio_threads")  # measured settings that the engine is loaded with


class StudioError(Exception):
    """A problem worded for the user."""


@contextlib.contextmanager
def _engine_lock(path: Path, waiting):
    """Only one process may hold an engine in memory. Released by the OS if the process dies."""
    f = open(path, "a+b")
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                waiting()
                time.sleep(0.5)
        yield
    finally:
        f.close()


class Studio:
    def __init__(self, data_dir: Path | None = None):
        self.dir = Path(data_dir) if data_dir else paths.data_dir()
        for sub in ("voices", "jobs", "exports", "logs"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self.db = Database(self.dir / "library.db")
        self.owner = f"{os.getpid()}:{int(psutil.Process().create_time())}"
        self._tts: Worker | None = None
        self._tts_key = None
        self._analysis: Worker | None = None
        self._use = threading.RLock()
        self._active: Worker | None = None
        self.preload = False  # the studio window turns this on
        self._warming: str | None = None  # what the engine is doing while it is loaded ahead of the first generation
        self._safer = 0  # the place in SAFER to start from, after a crash or hang
        self._wake, self._stop, self._thread = threading.Event(), threading.Event(), None
        self._recover()

    # ---- lifecycle -------------------------------------------------------------------------
    def _recover(self):
        """Jobs left running by a process that no longer exists become resumable."""
        for j in self.db.all("SELECT id, owner FROM jobs WHERE status IN ('running','queued')"):
            if not self._owner_alive(j["owner"]):
                self.db.touch("jobs", j["id"], status="interrupted", stage="", error="The program closed before this finished. Press Resume to continue.")

    @staticmethod
    def _owner_alive(owner):
        try:
            pid, born = (int(x) for x in owner.split(":"))
            return int(psutil.Process(pid).create_time()) == born
        except (AttributeError, ValueError, psutil.Error):
            return False

    def close(self):
        self._stop.set()
        self._wake.set()
        for w in (self._active,):
            if w:
                w.cancel()
        if self._thread:
            self._thread.join(15)
        self._unload()

    def _unload(self, tts=True, analysis=True):
        if tts and self._tts:
            self._tts.close()
            self._tts = self._tts_key = None
        if analysis and self._analysis:
            self._analysis.close()
            self._analysis = None

    def release_engine(self, forget=False):
        """Close the loaded engine, so the next generation starts fresh. With `forget`, this computer is measured again."""
        if not self._use.acquire(blocking=False):
            raise StudioError("Wait for the running generation to finish first.")
        try:
            self._unload()
            if forget:
                self._safer = 0
                self.db.set_setting("tuning", None)
        finally:
            self._use.release()

    # ---- workers ---------------------------------------------------------------------------
    @property
    def analysis_ready(self):
        return paths.env_python("analysis").exists() and all((paths.MODELS / f).is_file() for f in ANALYSIS_FILES)

    def tuning(self) -> dict | None:
        """What was measured on this computer, or None if it was not measured or its hardware changed."""
        t = self.db.setting("tuning")
        return t if t and t.get("computer") == hardware.fingerprint() else None

    def default_mode(self) -> str:
        """As good as this computer can do without a long wait."""
        t = self.tuning()
        return "balanced" if t and t["decoder_ms"] < SLOW_DECODER_MS else "fast"

    def _get_tts(self, spec, mode, on_progress) -> Worker:
        params, tuned = spec.resolve(mode), self.tuning() if spec.batches else None
        key = (spec.id, tuple(sorted(params.items())))
        if self._tts and self._tts.alive and self._tts_key == key:
            return self._tts
        self._unload(tts=True, analysis=hardware.available_mb() < spec.ram_mb + 1500)
        if missing := spec.missing():
            raise StudioError(f"{spec.name} is not installed (missing {missing[0]}). Open Model Manager to install it.")
        if tuned:
            self._safer = max(self._safer, tuned.get("safer", 0))
            params.update({k: tuned[k] for k in TUNED if k in tuned})
        while True:
            w = self._active = Worker(spec.env, spec.worker, self.dir / "logs" / f"{spec.id}.log")
            try:
                w.call("load", on_progress, params={**params, **(SAFER[self._safer] if spec.batches else {})})
                if spec.batches and not tuned:
                    self._tune(w, on_progress)
                break
            except BaseException as e:
                w.close()
                if not self._step_down(spec, e):
                    raise
        self._tts, self._tts_key = w, key
        return w

    def _step_down(self, spec, e) -> bool:
        """After the engine crashed or hung: whether there is a safer way to run it. If so, that is used from now on."""
        if not spec.batches or getattr(e, "kind", "") not in ("worker_died", "stuck"):
            return False
        card = any(g["cuda"] for g in hardware.gpus())
        safer = [n for n in range(self._safer + 1, len(SAFER)) if n != 1 or card]
        self._safer = safer[0] if safer else 0  # if even the safest way fails, the way it is run is not the reason
        if safer:
            print(f"Starting the voice engine again with {SAFER[self._safer]}, because: {e}", file=sys.stderr, flush=True)
        return bool(safer)

    def _tune(self, worker, on_progress):
        try:
            r = worker.call("synthesize", on_progress, task="tune", cores=psutil.cpu_count(False), memory_mb=psutil.virtual_memory().total >> 20)
        except EngineError as e:
            if not worker.alive or e.kind == "out_of_memory":
                raise
            return  # measuring only makes it faster; the standard settings still work
        keep = (*TUNED, "batch", "decoder_ms", "step_ms", "card_problem")
        self.db.set_setting("tuning", {"computer": hardware.fingerprint(), "safer": self._safer, **{k: r[k] for k in keep if k in r}})

    def _get_analysis(self, on_progress=None) -> Worker:
        if not self.analysis_ready:
            raise StudioError("The speech checker is not installed. Run scripts/setup.sh --engines checker.")
        if not (self._analysis and self._analysis.alive):
            self._unload(tts=hardware.available_mb() < 2000, analysis=True)
            w = Worker("analysis", "analysis_worker.py", self.dir / "logs" / "analysis.log")
            try:
                w.call("load", on_progress, params={"asr_dir": str(paths.MODELS / "asr"), "ecapa_dir": str(paths.MODELS / "ecapa")})
            except BaseException:
                w.close()
                raise
            self._analysis = w
        self._active = self._analysis
        return self._analysis

    @contextlib.contextmanager
    def _engines(self, waiting=lambda: None):
        with self._use, _engine_lock(self.dir / "engine.lock", waiting):
            try:
                yield
            finally:
                self._active = None

    # ---- voices ----------------------------------------------------------------------------
    def voices(self):
        out = self.db.all("SELECT * FROM voices ORDER BY updated DESC")
        for v in out:
            v["clips"] = self.db.all("SELECT * FROM clips WHERE voice_id=? ORDER BY position", v["id"])
        return out

    def voice(self, key: str) -> dict:
        """Find a voice by id, or by name when the name is unique."""
        v = self.db.one("SELECT * FROM voices WHERE id=?", key)
        if not v:
            named = self.db.all("SELECT * FROM voices WHERE name=? COLLATE NOCASE", key)
            if len(named) > 1:
                raise StudioError(f"{len(named)} voices are called '{key}'. Use the voice id.")
            v = named[0] if named else None
        if not v:
            raise StudioError(f"No voice called '{key}'.")
        v["clips"] = self.db.all("SELECT * FROM clips WHERE voice_id=? ORDER BY position", v["id"])
        return v

    def create_voice(self, name: str, files: list, *, consent: bool, transcript="", notes="", trim=True, normalize_level=True,
                     noise_reduction=False, start=None, end=None) -> dict:
        if consent is not True:
            raise StudioError("Confirm that this is your voice or that the speaker has explicitly allowed cloning.")
        name = " ".join(name.split())[:80]
        if not name:
            raise StudioError("Give the voice a name.")
        if not files:
            raise StudioError("Add at least one recording.")
        options = {"trim": bool(trim), "normalize": bool(normalize_level), "noise_reduction": bool(noise_reduction), "start": start, "end": end}
        vid, now = new_id(), time.time()
        folder = self.dir / "voices" / vid
        folder.mkdir()
        try:
            clips = [self._prepare_clip(folder, Path(f), i, transcript if i == 0 else "", options) for i, f in enumerate(files)]
        except (audio.AudioError, OSError) as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise StudioError(str(e)) from e
        self.db.insert("voices", id=vid, name=name, transcript=transcript.strip(), notes=notes, consent_at=now, consent_text=CONSENT,
                       options=options, analysis=clips[0]["analysis"], created=now, updated=now)
        for c in clips:
            self.db.insert("clips", voice_id=vid, **c)
        return self.voice(vid)

    def _prepare_clip(self, folder, src, i, transcript, options):
        if not src.is_file():
            raise audio.AudioError(f"File not found: {src}")
        if src.suffix.lower() not in audio.READABLE:
            raise audio.AudioError(f"Unsupported audio format '{src.suffix}'. Use WAV, MP3, FLAC or M4A.")
        if src.stat().st_size > MAX_FILE_MB * 2**20:
            raise audio.AudioError(f"{src.name} is larger than {MAX_FILE_MB} MB.")
        cid = new_id()
        original = folder / f"original_{cid}{src.suffix.lower()}"
        shutil.copy2(src, original)  # the untouched recording is always kept
        return {"id": cid, "position": i, "original": str(original), "source_name": src.name, **self._derive(folder, cid, original, transcript, options)}

    def _derive(self, folder, cid, original, transcript, options):
        """Prepare a working copy of at most 15 s. A transcript is kept only if it still matches the audio."""
        prepared = folder / f"prepared_{cid}.wav"
        a = audio.prepare_reference(original, prepared, start=options["start"], end=options["end"], trim=options["trim"],
                                    normalize=options["normalize"], noise_reduction=options["noise_reduction"], max_s=15)
        whole = audio.probe(original)["duration_s"]
        used = (options["end"] or whole) - (options["start"] or 0)
        cut = used > 15 and a.duration_s > 14 or used - a.duration_s > 0.45 * used
        return {"prepared": str(prepared), "analysis": a.to_dict(), "transcript": "" if cut else transcript.strip()}

    def update_voice(self, key, *, name=None, transcript=None, notes=None, options=None) -> dict:
        v = self.voice(key)
        f = {}
        if name is not None:
            if not name.strip():
                raise StudioError("Give the voice a name.")
            f["name"] = " ".join(name.split())[:80]
        if notes is not None:
            f["notes"] = notes
        if options is not None:
            bad = set(options) - set(v["options"])
            if bad:
                raise StudioError(f"Unknown option: {', '.join(bad)}")
            f["options"] = {**v["options"], **options}
            for c in v["clips"]:
                d = self._derive(Path(c["prepared"]).parent, c["id"], Path(c["original"]), c["transcript"], f["options"])
                self.db.update("clips", {"id": c["id"]}, **d)
                if c["position"] == 0:
                    f["analysis"] = d["analysis"]
        if transcript is not None:
            f["transcript"] = transcript.strip()
            self.db.update("clips", {"id": v["clips"][0]["id"]}, transcript=transcript.strip())
        self.db.touch("voices", v["id"], **f)
        return self.voice(v["id"])

    def add_clip(self, key, file) -> dict:
        v = self.voice(key)
        try:
            c = self._prepare_clip(self.dir / "voices" / v["id"], Path(file), len(v["clips"]), "", {**v["options"], "start": None, "end": None})
        except audio.AudioError as e:
            raise StudioError(str(e)) from e
        self.db.insert("clips", voice_id=v["id"], **c)
        self.db.touch("voices", v["id"])
        return self.voice(v["id"])

    def delete_voice(self, key):
        v = self.voice(key)
        if self.db.one("SELECT 1 AS x FROM jobs WHERE voice_id=? AND status IN ('queued','running')", v["id"]):
            raise StudioError("This voice is being used by a running job. Cancel the job first.")
        self.db.run("DELETE FROM voices WHERE id=?", v["id"])
        shutil.rmtree(self.dir / "voices" / v["id"], ignore_errors=True)

    def transcribe_voice(self, key, on_progress=None) -> str:
        """Write down what is said in the prepared reference. The user should check it."""
        v = self.voice(key)
        clip = v["clips"][0]
        with self._engines():
            text = self._get_analysis(on_progress).call("synthesize", on_progress, task="transcribe", path=clip["prepared"])["text"]
            speakers = self._analysis.call("synthesize", task="speakers", path=clip["prepared"])["min_window_similarity"]
        a = {**clip["analysis"], "speaker_consistency": speakers}
        if speakers is not None and speakers < 0.15 and not any("speaker" in m for _, m in a["issues"]):
            a["issues"] = a["issues"] + [["usable", "Parts of this recording sound like different speakers or contain music. Use one voice only."]]
        self.db.update("clips", {"id": clip["id"]}, transcript=text, analysis=a)
        self.db.touch("voices", v["id"], transcript=text, analysis=a)
        return text

    # ---- text ------------------------------------------------------------------------------
    def dictionary(self) -> dict:
        return {r["term"]: r["spoken"] for r in self.db.all("SELECT * FROM dictionary ORDER BY term")}

    def set_word(self, term, spoken):
        if not term.strip() or not spoken.strip():
            raise StudioError("Enter both the written word and how it should be spoken.")
        self.db.run("INSERT INTO dictionary VALUES(?,?) ON CONFLICT(term) DO UPDATE SET spoken=excluded.spoken", term.strip(), spoken.strip())

    def delete_word(self, term):
        self.db.run("DELETE FROM dictionary WHERE term=?", term)

    def preview_text(self, text, banglish=False) -> dict:
        r = normalize(text, self.dictionary(), banglish=banglish)
        return {"text": r.text, "changes": r.changes, "warnings": r.warnings}

    # ---- generation ------------------------------------------------------------------------
    def default_engine(self) -> str:
        chosen = self.db.setting("engine")
        if chosen in registry.ENGINES and registry.ENGINES[chosen].installed:
            return chosen
        return next((e.id for e in registry.ENGINES.values() if e.installed), next(iter(registry.ENGINES)))

    def submit(self, voice, text, *, engine=None, mode=registry.AUTO, params=None, seed=None, pauses=None, title=None, already_spoken=False,
               banglish=False, cues=None, batch=None, once=False) -> str:
        """Save a generation job. Nothing is generated until run() or the queue picks it up.

        With `once`, asking for the same thing while it is still being made gives the job that is making it."""
        v = self.voice(voice)
        spec = registry.get(engine or self.default_engine())
        mode = self.default_mode() if mode == registry.AUTO else mode
        if mode not in registry.MODES:
            raise StudioError(f"Unknown mode '{mode}'. Use max, balanced or fast.")
        if not spec.installed:
            raise StudioError(f"{spec.name} is not installed: missing {spec.missing()[0]}.")
        try:
            spec.params_for(mode, params)
        except ValueError as e:
            raise StudioError(str(e)) from e
        pauses = {**PAUSES, **{k: min(5.0, max(0.0, float(x))) for k, x in (pauses or {}).items() if k in PAUSES}}
        rows = []
        if cues:
            spoken_all = []
            for start, end, line in cues:
                spoken = line if already_spoken else self.preview_text(line, banglish)["text"]
                spoken_all.append(spoken)
                pieces = split(spoken.replace("\n", " "), spec.max_chars)
                for k, c in enumerate(pieces):
                    rows.append({"text": c.text, "pause": c.pause, "start": start if k == 0 else None, "slot": end - start if k == 0 else None})
            text, spoken_text = "\n".join(c[2] for c in cues), "\n".join(spoken_all)
        else:
            spoken_text = text.strip() if already_spoken else self.preview_text(text or "", banglish)["text"]
            rows = [{"text": c.text, "pause": c.pause, "start": None, "slot": None} for c in split(spoken_text, spec.max_chars)]
        rows = [r for r in rows if re.search(r"\w", r["text"])]
        if not rows:
            raise StudioError("Enter some text to speak.")
        if once:
            for j in self.db.all("SELECT id, settings FROM jobs WHERE status IN ('queued','running') AND cancel=0 AND owner=? AND voice_id=? AND engine=? AND mode=? AND spoken_text=?",
                                 self.owner, v["id"], spec.id, mode, spoken_text):
                if j["settings"]["params"] == (params or {}) and j["settings"]["pauses"] == pauses and seed in (None, j["settings"]["seed"]):
                    return j["id"]
        jid, now = new_id(), time.time()
        (self.dir / "jobs" / jid).mkdir()
        self.db.insert("jobs", id=jid, title=(title or " ".join(text.split())[:60]).strip() or "Untitled", voice_id=v["id"], voice_name=v["name"], engine=spec.id,
                       mode=mode, source_text=text, spoken_text=spoken_text, batch=batch, status="queued", owner=self.owner, created=now, updated=now,
                       settings={"params": params or {}, "seed": int(seed) if seed is not None else random.randrange(1, 2**31), "pauses": pauses})
        for i, r in enumerate(rows):
            self.db.insert("chunks", job_id=jid, position=i, **r)
        self._wake.set()
        return jid

    def job(self, jid, chunks=True) -> dict:
        j = self.db.one("SELECT * FROM jobs WHERE id=?", jid)
        if not j:
            raise StudioError(f"No generation with id '{jid}'.")
        if chunks:
            j["chunks"] = self.db.all("SELECT * FROM chunks WHERE job_id=? ORDER BY position", jid)
        return j

    def jobs(self, limit=200, batch=None):
        if batch:
            return self.db.all("SELECT * FROM jobs WHERE batch=? ORDER BY created", batch)
        return self.db.all("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", int(limit))

    def waiting_for(self, j) -> str:
        """Why a queued generation has not started yet, for the user."""
        if j["status"] != "queued":
            return ""
        if self._warming and j["owner"] == self.owner:
            return f"Getting the voice engine ready: {self._warming}"
        now = self.db.one("SELECT title, progress FROM jobs WHERE status='running' AND owner=? LIMIT 1", j["owner"])
        if not now:
            return "Starting"
        more = self.db.one("SELECT COUNT(*) AS n FROM jobs WHERE status='queued' AND owner=? AND created<?", j["owner"], j["created"])["n"]
        return f"Waiting for “{now['title'][:40]}” ({round(100 * now['progress'])}% done)" + (f" and {more} more" if more else "")

    def cancel(self, jid):
        j = self.job(jid, chunks=False)
        if j["status"] == "queued":
            self.db.touch("jobs", jid, status="cancelled", stage="")
        elif j["status"] == "running":
            self.db.touch("jobs", jid, cancel=1, stage="cancelling")

    def resume(self, jid):
        j = self.job(jid)
        if j["status"] in ("running", "queued"):
            return
        if j["status"] == "done" and all(c["status"] == "done" for c in j["chunks"]):
            return
        self.db.touch("jobs", jid, status="queued", cancel=0, error=None, owner=self.owner)
        self._wake.set()

    def regenerate(self, jid, position, seed=None, text=None):
        """Redo one chunk with a new take, then rebuild the joined audio."""
        j = self.job(jid)
        if j["status"] in ("running", "queued"):
            raise StudioError("Wait for this job to finish first.")
        if not 0 <= position < len(j["chunks"]):
            raise StudioError("There is no such part.")
        f = {"status": "pending", "seed": int(seed) if seed is not None else random.randrange(1, 2**31), "metrics": {}}
        if text is not None and text.strip():
            f["text"] = text.strip()
        self.db.update("chunks", {"job_id": jid, "position": position}, **f)
        self.db.touch("jobs", jid, status="queued", cancel=0, error=None, owner=self.owner)
        self._wake.set()

    def delete_job(self, jid):
        if self.job(jid, chunks=False)["status"] == "running":
            raise StudioError("Cancel this job before deleting it.")
        self.db.run("DELETE FROM jobs WHERE id=?", jid)
        shutil.rmtree(self.dir / "jobs" / jid, ignore_errors=True)

    def run(self, jid, on_progress=None) -> dict:
        """Run one job to completion in this thread. Finished parts are kept, so it can resume after any failure."""
        started = time.monotonic()
        j = self.job(jid, chunks=False)
        before = j["elapsed"] or 0
        self.db.touch("jobs", jid, status="running", stage="starting", error=None, owner=self.owner)
        last = [0.0]

        def report(fraction, stage):
            now = time.monotonic()
            if now - last[0] < 0.4 and fraction < 1:
                return
            last[0] = now
            self.db.touch("jobs", jid, progress=round(min(fraction, 1.0), 4), stage=stage, heartbeat=time.time(), elapsed=before + now - started)
            if self._stop.is_set() or self.db.one("SELECT cancel FROM jobs WHERE id=?", jid)["cancel"]:
                raise JobCancelled()
            if on_progress:
                on_progress(fraction, stage)

        try:
            with self._engines(lambda: report(0, "waiting: another Bangla Voice Studio window is using the voice engine")):
                self._generate(jid, report)
            self.assemble(jid)
            self.db.touch("jobs", jid, status="done", stage="", progress=1.0, elapsed=before + time.monotonic() - started)
        except JobCancelled:
            self.db.touch("jobs", jid, status="interrupted" if self._stop.is_set() else "cancelled", stage="", cancel=0)
        except (EngineError, StudioError, audio.AudioError, OSError) as e:
            if isinstance(e, EngineError) and e.kind in ("out_of_memory", "worker_died", "stuck"):
                self._unload()
            self.db.touch("jobs", jid, status="failed", stage="", error=str(e))
        except Exception as e:
            self.db.touch("jobs", jid, status="failed", stage="", error=f"Unexpected problem: {e}")
            raise
        finally:
            # The checker holds about 1.5 GB. Keeping it next to the engine makes a computer short of memory swap.
            self._unload(tts=False, analysis=True)
        return self.job(jid)

    def _references(self, v, spec):
        refs = [c["prepared"] for c in v["clips"]]
        return refs if spec.multi_reference else refs[:1]

    def _generate(self, jid, report):
        j = self.job(jid)
        spec, v = registry.get(j["engine"]), self.voice(j["voice_id"])
        preset = spec.presets.get(j["mode"], {})
        params = {**spec.params_for(j["mode"], j["settings"]["params"])}
        folder = self.dir / "jobs" / jid
        if spec.needs_transcript and not v["clips"][0]["transcript"]:
            report(0, "transcribing the reference")
            self.transcribe_voice(v["id"])
            v = self.voice(v["id"])
        refs, n = self._references(v, spec), len(j["chunks"])
        verify = bool(preset.get("verify")) and self.analysis_ready
        takes = preset.get("takes", 1) if verify else 1
        pending = [c for c in j["chunks"] if c["status"] != "done"]
        todo = [c for c in pending if c["status"] == "pending"]

        for attempt in range(takes):
            def wanted(c):
                seed = (c["seed"] if c["seed"] and not attempt else j["settings"]["seed"] + c["position"] * 1009 + attempt * 100_003) % 2**31
                return {"text": c["text"], "seed": seed, "out_path": str(folder / f"part_{c['position']:04d}_t{attempt}_{seed}.wav")}

            worker, k = None, 0
            while k < len(todo):
                size, first = 1, todo[k]["position"]

                def tick(stage, done=None, total=None):
                    inner = min(done / total, 1) * size if done is not None and total else 0
                    frac = (n - len(pending) + k + inner) / n * (0.9 if verify else 1.0) if attempt == 0 else 0.92
                    label = f"part {first + 1}" + (f"-{todo[k + size - 1]['position'] + 1}" if size > 1 else "") + f" of {n}"
                    report(frac, f"{stage} ({label}{f', take {attempt + 1}' if attempt else ''})")

                worker = worker or self._get_tts(spec, j["mode"], tick)
                self._active = worker
                size = min((self.tuning() or {}).get("batch", 1) if spec.batches else 1, len(todo) - k)
                group, after = todo[k:k + size], todo[k + size:k + 2 * size]
                items = [wanted(c) for c in group]
                try:  # with a graphics card, the text of the next sentences is spoken while the card renders these
                    r = worker.call("synthesize", tick, references=refs, reference_text=v["clips"][0]["transcript"], params=params,
                                    **({"items": items, "next": [wanted(c) for c in after]} if spec.batches else items[0]))
                except EngineError as e:
                    if not self._step_down(spec, e):
                        raise
                    self._unload(analysis=False)
                    worker = None
                    continue
                for c, item, made in zip(group, items, r["items"] if spec.batches else [r]):
                    m = {"truncated": bool(made.get("truncated")), "seconds": round(r["elapsed_s"] / size, 3), "peak_rss_mb": r["peak_rss_mb"], "unknown_tokens": made.get("unknown_tokens", 0)}
                    c.setdefault("takes", []).append({"seed": item["seed"], "path": item["out_path"], "duration": made["duration_s"], "metrics": m})
                    self._keep(jid, c, "made" if verify else "done")
                k += size
            if not verify:
                return
            # Parts made before an interruption still need checking on the first pass.
            check = todo if attempt else pending
            retry = []
            for k, c in enumerate(check):
                report(0.9 + 0.08 * k / max(1, len(check)), f"checking part {c['position'] + 1} of {n}")
                if not c.get("takes"):
                    c["takes"] = [{"seed": c["seed"], "path": c["path"], "duration": c["duration"], "metrics": c["metrics"]}]
                self._measure(c["takes"][-1], c["text"], refs[0], lambda *_: report(0.95, f"checking part {c['position'] + 1} of {n}"))
                good = quality.acceptable(c["takes"][-1]["metrics"])
                self._keep(jid, c, "done" if good or attempt == takes - 1 else "made")
                if not good:
                    retry.append(c)
            todo = retry
            if not todo:
                return

    def _measure(self, take, text, reference, tick):
        a = self._get_analysis()
        heard = a.call("synthesize", lambda *_: tick(), task="transcribe", path=take["path"])["text"]
        sim = a.call("synthesize", lambda *_: tick(), task="similarity", reference=reference, paths=[take["path"]])["similarity"][0]
        take["metrics"].update(heard=heard, cer=quality.cer(text, heard), similarity=sim)

    def _keep(self, jid, c, status):
        """Store the best take so far and delete the others."""
        best = min(c["takes"], key=lambda t: quality.take_score(t["metrics"]) if "cer" in t["metrics"] else 99)
        old = {t["path"] for t in c["takes"]} - {best["path"]}
        c["takes"] = [t for t in c["takes"] if t["path"] not in old or "cer" not in t["metrics"]]
        self.db.update("chunks", {"job_id": jid, "position": c["position"]}, status=status, seed=best["seed"], path=best["path"],
                       duration=best["duration"], metrics=best["metrics"])
        for t in old - {t["path"] for t in c["takes"]}:
            with contextlib.suppress(PermissionError):  # Windows keeps a file that is being played; it goes when the job is deleted
                Path(t).unlink(missing_ok=True)

    def assemble(self, jid, pauses=None) -> str:
        """Join the finished parts into one WAV."""
        j = self.job(jid)
        if not j["chunks"] or any(c["status"] != "done" for c in j["chunks"]):
            raise StudioError("Some parts are not finished yet.")
        if pauses:
            j["settings"]["pauses"].update({k: min(5.0, max(0.0, float(x))) for k, x in pauses.items() if k in PAUSES})
            self.db.touch("jobs", jid, settings=j["settings"])
        gaps = j["settings"]["pauses"]
        parts, sr = [], None
        for c in j["chunks"]:
            x, r = sf.read(c["path"], dtype="float32")
            if sr and r != sr:
                raise StudioError("Parts have different sample rates.")
            sr = r
            parts.append(x)
        parts = audio.match_levels(parts, sr)
        if any(c["start"] is not None for c in j["chunks"]):
            x = self._assemble_timed(j["chunks"], parts, sr, gaps)
        else:
            x = audio.join(parts, sr, [gaps[c["pause"]] for c in j["chunks"]])
        peak = float(np.abs(x).max())
        if peak > 0.98:
            x = x * (0.98 / peak)
        out = self.dir / "jobs" / jid / "speech.wav"
        tmp = out.with_suffix(".partial.wav")
        sf.write(str(tmp), x, sr, subtype="PCM_24")
        for wait in (0.1, 0.5, 2, None):
            try:
                tmp.replace(out)
                break
            except PermissionError:  # Windows: someone is reading the previous version at this moment
                if wait is None:
                    raise
                time.sleep(wait)
        self.db.touch("jobs", jid, output=str(out), duration=round(len(x) / sr, 2))
        return str(out)

    @staticmethod
    def _assemble_timed(chunks, parts, sr, gaps):
        """Place subtitle lines at their own times. A line that overruns pushes the next one instead of overlapping it."""
        groups = []
        for c, x in zip(chunks, parts):
            if c["start"] is not None or not groups:
                groups.append((c["start"] or 0.0, [], []))
            groups[-1][1].append(x)
            groups[-1][2].append(gaps[c["pause"]])
        out, pos = [], 0
        for start, xs, ps in groups:
            x = audio.join(xs, sr, ps)
            at = max(int(start * sr), pos)
            out += [np.zeros(at - pos, dtype=np.float32), x]
            pos = at + len(x)
        return np.concatenate(out)

    # ---- queue -----------------------------------------------------------------------------
    def start_queue(self):
        if not self._thread:
            self._thread = threading.Thread(target=self._loop, name="generation-queue", daemon=True)
            self._thread.start()

    def _warm_up(self):
        """Load the engine while the user is still typing, if there is plenty of free memory."""
        spec = registry.get(self.default_engine())
        if not self.preload or not spec.installed or hardware.available_mb() < spec.ram_mb + 2000:
            return

        def busy():
            raise JobCancelled()  # another window is generating: do not wait for it

        def news(stage, *_):
            self._warming = stage
            if self._stop.is_set():
                raise JobCancelled()

        try:
            with self._engines(busy):
                self._get_tts(spec, self.default_mode(), news)
        except JobCancelled:
            pass
        finally:
            self._warming = None

    def _loop(self):
        """Runs for as long as the program does. If anything could end it, every later generation would wait for ever."""
        try:
            self._warm_up()
        except Exception as e:  # the first generation tries again and shows the problem to the user
            print(f"The voice engine could not be loaded in advance: {e}", file=sys.stderr, flush=True)
        idle_since = time.monotonic()
        while not self._stop.is_set():
            try:
                j = self.db.one("SELECT id FROM jobs WHERE status='queued' AND owner=? ORDER BY created LIMIT 1", self.owner)
                if j:
                    self.run(j["id"])
                    idle_since = time.monotonic()
                    continue
                if time.monotonic() - idle_since > 600 and (self._tts or self._analysis):
                    with self._use:
                        self._unload()  # give the memory back after ten idle minutes
            except Exception:
                traceback.print_exc()
            self._wake.wait(1.0)
            self._wake.clear()

    # ---- export ----------------------------------------------------------------------------
    def export(self, jid, destination=None, fmt="wav", overwrite=False, **options) -> dict:
        j = self.job(jid, chunks=False)
        if not j["output"] or not Path(j["output"]).is_file():
            raise StudioError("This generation has no finished audio yet.")
        if destination:
            dst = Path(destination).expanduser()
        else:
            stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", j["title"]).strip(" .")[:50] or "speech"
            dst = self.dir / "exports" / f"{stem} [{jid[:6]}].{fmt}"
            overwrite = True
        if dst.exists() and not overwrite:
            raise StudioError(f"{dst} already exists.")
        return audio.export(j["output"], dst, title=j["title"], **options)

    def diagnose(self) -> dict:
        return {**hardware.diagnose(), "quality_checker": self.analysis_ready, "tuning": self.tuning(), "default_mode": self.default_mode(), "data_dir": str(self.dir)}
