"""MCP server (stdio) for Claude Code. A thin, validated layer over Studio: no shell access, no file contents, no uploads.

Tools return ids, status and local file paths only. Audio and voice data never pass through the protocol.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from . import audio, benchmark, paths, quality
from .db import new_id
from .engines import registry
from .engines.client import EngineError
from .studio import Studio, StudioError

server = MCPServer("bangla-voice", instructions=(
    "Local Bangla (Bangladeshi Bengali) voice cloning and text to speech. Everything runs on this computer. Generation is slow on a CPU: start it, then poll "
    "get_generation_status. Create a voice profile only after the user has said, in this conversation, that it is their own voice or that the speaker gave permission. "
    "Generated audio is synthetic; say so when handing it over."))
_studio: Studio | None = None
_lock = threading.Lock()
_benchmarks: dict[str, dict] = {}

Voice = Annotated[str, Field(min_length=1, max_length=100, description="Voice id or exact name from list_voice_profiles")]
Engine = Annotated[str | None, Field(pattern=r"^[a-z0-9_]{1,40}$", description="Engine id from list_models. Leave empty for the user's default")]
Mode = Annotated[Literal["auto", "max", "balanced", "fast"], Field(description="auto (default) picks balanced or fast from the measured speed of this computer; both make each part once. max also checks every part and redoes weak ones, several times slower")]
Job = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$", description="Generation id")]


def studio() -> Studio:
    global _studio
    with _lock:
        if _studio is None:
            _studio = Studio()
            _studio.start_queue()
        return _studio


def tool(fn):
    """Register a tool and turn expected failures into plain tool errors."""
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        try:
            return fn(*a, **k)
        except (StudioError, EngineError, audio.AudioError, ValueError, OSError) as e:
            raise ToolError(str(e)) from None
    return server.tool()(run)


def _recording(p: str) -> Path:
    q = Path(p).expanduser()
    if not q.is_absolute():
        raise ToolError("Give the full path of the recording.")
    q = q.resolve()
    if q.suffix.lower() not in audio.READABLE or not q.is_file():
        raise ToolError(f"Not a readable audio file: {p}")
    return q


def _destination(p: str, overwrite: bool) -> Path:
    q = Path(p).expanduser()
    if not q.is_absolute():
        raise ToolError("Give the full path for the exported file.")
    q = q.resolve()
    if q.suffix.lower() not in (".wav", ".mp3", ".flac"):
        raise ToolError("The exported file must end in .wav, .mp3 or .flac.")
    allowed = [Path.home().resolve(), studio().dir.resolve()]
    if not any(q.is_relative_to(a) for a in allowed) or any(part.startswith(".") for part in q.relative_to(next(a for a in allowed if q.is_relative_to(a))).parts) and not q.is_relative_to(allowed[1]):
        raise ToolError("Export to a normal folder inside your home folder.")
    if q.exists() and not overwrite:
        raise ToolError(f"{q} already exists. Choose another name or set overwrite.")
    if not q.parent.is_dir():
        raise ToolError(f"The folder {q.parent} does not exist.")
    return q


def _brief(j) -> dict:
    out = {"job_id": j["id"], "title": j["title"], "status": j["status"], "progress_percent": round(100 * j["progress"]), "stage": j["stage"] or studio().waiting_for(j), "voice": j["voice_name"], "engine": j["engine"],
           "mode": j["mode"], "elapsed_seconds": round(j["elapsed"] or 0), "audio_path": j["output"], "audio_seconds": j["duration"], "error": j["error"], "ai_generated": True}
    if "chunks" in j:
        out["parts_done"] = f"{sum(c['status'] == 'done' for c in j['chunks'])} of {len(j['chunks'])}"
        out["parts_to_listen_to"] = [c["position"] + 1 for c in j["chunks"] if c["status"] == "done" and c["metrics"].get("cer", 0) > quality.CER_LISTEN]
    return {k: v for k, v in out.items() if v not in (None, "", [])}


@tool
def list_models() -> list[dict]:
    """List voice engines with their license, memory needs, controls and whether they are installed."""
    d = studio().default_engine()
    return [{"id": e.id, "name": e.name, "summary": e.summary, "installed": e.installed, "default": e.id == d, "license": e.license, "commercial_use": e.commercial_use, "ram_mb": e.ram_mb,
             "watermark": e.watermark, "controls": {p.key: {"default": p.default, "min": p.low, "max": p.high, "meaning": p.help} for p in e.params}} for e in registry.ENGINES.values()]


@tool
def list_voice_profiles() -> list[dict]:
    """List saved voices with their recording quality. What was said in a recording stays on this computer."""
    return [{"id": v["id"], "name": v["name"], "clips": len(v["clips"]), "recording_quality": v["analysis"].get("verdict"), "advice": [m for _, m in v["analysis"].get("issues", [])],
             "has_transcript": bool(v["clips"][0]["transcript"])} for v in studio().voices()]


@tool
def create_voice_profile(
    name: Annotated[str, Field(min_length=1, max_length=80)],
    recording_paths: Annotated[list[str], Field(min_length=1, max_length=10, description="Full paths of recordings of ONE speaker (WAV, MP3, FLAC, M4A). 6-15 seconds of clean speech is best")],
    speaker_authorized: Annotated[bool, Field(description="True only if the user explicitly confirmed, in their own words, that this is their voice or the speaker permitted cloning. Never assume it")],
    transcript: Annotated[str, Field(max_length=5000, description="Exactly what is said in the first recording, if known")] = "",
    reduce_noise: bool = False,
) -> dict:
    """Create a reusable voice from recordings on this computer. The originals are copied and never changed."""
    if speaker_authorized is not True:
        raise ToolError("Ask the user whether this is their own voice or the speaker gave permission. Without a clear yes, no profile is created.")
    v = studio().create_voice(name, [_recording(p) for p in recording_paths], consent=True, transcript=transcript, noise_reduction=reduce_noise)
    return {"voice_id": v["id"], "name": v["name"], "recording_quality": v["analysis"]["verdict"], "speech_seconds": v["analysis"]["speech_s"], "advice": [m for _, m in v["analysis"]["issues"]]}


@tool
def delete_voice_profile(voice: Voice, confirm: Annotated[bool, Field(description="True only after the user confirmed deleting this voice and its recordings")]) -> dict:
    """Permanently delete a voice and its stored recordings."""
    if confirm is not True:
        raise ToolError("Ask the user to confirm first. Deleting a voice cannot be undone.")
    v = studio().voice(voice)
    studio().delete_voice(v["id"])
    return {"deleted": v["name"]}


@tool
def preview_bangla_text(text: Annotated[str, Field(min_length=1, max_length=200_000)], banglish: bool = False) -> dict:
    """Show how text will be read: numbers, dates, money, abbreviations and English words written out in Bangla."""
    r = studio().preview_text(text, banglish)
    return {"spoken_text": r["text"], "changes": r["changes"][:100], "warnings": r["warnings"][:50]}


@tool
def generate_speech(
    voice: Voice, text: Annotated[str, Field(min_length=1, max_length=2_000_000, description="Bangla text of any length")], engine: Engine = None, mode: Mode = registry.AUTO,
    title: Annotated[str, Field(max_length=100)] = "", seed: Annotated[int | None, Field(ge=1, lt=2**31)] = None, banglish: bool = False,
    controls: Annotated[dict[str, float] | None, Field(description="Engine controls from list_models")] = None,
) -> dict:
    """Start speaking text in a saved voice. Returns at once with a job id; follow it with get_generation_status."""
    s = studio()
    return _brief(s.job(s.submit(voice, text, engine=engine, mode=mode, title=title or None, seed=seed, banglish=banglish, params=controls)))


@tool
def generate_batch(voice: Voice, texts: Annotated[list[Annotated[str, Field(min_length=1, max_length=100_000)]], Field(min_length=1, max_length=500)], engine: Engine = None, mode: Mode = registry.AUTO, banglish: bool = False) -> dict:
    """Queue several texts, one audio file each. They are generated one after another."""
    s, batch = studio(), new_id()
    return {"batch_id": batch, "job_ids": [s.submit(voice, t, engine=engine, mode=mode, banglish=banglish, batch=batch) for t in texts]}


@tool
def get_generation_status(job_id: Annotated[str, Field(pattern=r"^[0-9a-f]{12}$", description="A job id or batch id")], wait_seconds: Annotated[int, Field(ge=0, le=45, description="Wait up to this long for it to finish")] = 0) -> dict:
    """Progress and result of a generation or a batch."""
    s, end = studio(), time.monotonic() + wait_seconds
    while True:
        batch = s.jobs(batch=job_id)
        jobs = batch or [s.job(job_id)]
        if all(j["status"] not in ("queued", "running") for j in jobs) or time.monotonic() >= end:
            return {"batch_id": job_id, "finished": sum(j["status"] == "done" for j in jobs), "total": len(jobs), "jobs": [_brief(j) for j in jobs]} if batch else _brief(jobs[0])
        time.sleep(0.5)


@tool
def cancel_generation(job_id: Job) -> dict:
    """Stop a generation. Finished parts are kept and it can be resumed later."""
    studio().cancel(job_id)
    return _brief(studio().job(job_id))


@tool
def resume_generation(job_id: Job) -> dict:
    """Continue a cancelled, failed or interrupted generation from its last finished part."""
    studio().resume(job_id)
    return _brief(studio().job(job_id))


@tool
def export_audio(
    job_id: Job, format: Literal["wav", "mp3", "flac"] = "wav", destination: Annotated[str | None, Field(max_length=1000, description="Full file path. Leave empty for the library's exports folder")] = None,
    mp3_bitrate: Literal[96, 128, 160, 192, 256, 320] = 192, even_volume: bool = False, overwrite: bool = False,
) -> dict:
    """Save a finished generation as WAV, MP3 or FLAC, tagged as AI-generated."""
    dst = _destination(destination, overwrite) if destination else None
    if dst and dst.suffix.lower() != f".{format}":
        raise ToolError(f"The file name must end in .{format}.")
    return studio().export(job_id, dst, fmt=format, overwrite=overwrite, normalize=even_volume, **({"bitrate_kbps": mp3_bitrate} if format == "mp3" else {}))


def _bench(voice, engines, sentences) -> dict:
    if any(b["status"] == "running" for b in _benchmarks.values()):
        raise ToolError("A benchmark is already running.")
    s = studio()
    v = s.voice(voice)
    for e in engines or []:
        if not registry.get(e).installed:
            raise ToolError(f"{registry.get(e).name} is not installed.")
    bid = new_id()
    b = _benchmarks[bid] = {"status": "running", "progress": 0.0, "stage": "", "stop": False}

    def progress(f, m=""):
        if b["stop"]:
            raise StudioError("Stopped.")
        b.update(progress=f, stage=m)

    def run():
        try:
            r = benchmark.run(s, v["id"], engines, sentences, on_progress=progress)
            b.update(status="done", folder=str(s.dir / "benchmarks" / r["id"]), engines=r["engines"], samples=[{k: x.get(k) for k in ("engine", "sentence", "path", "cer", "similarity", "error")} for x in r["samples"]])
        except Exception as e:
            b.update(status="failed", error=str(e))
    threading.Thread(target=run, daemon=True).start()
    return {"benchmark_id": bid, "status": "running", "note": "Follow it with get_benchmark_status."}


@tool
def compare_models(voice: Voice, engines: Annotated[list[str] | None, Field(max_length=10)] = None, sentence: Annotated[str, Field(pattern="^[a-z]+$")] = "prose") -> dict:
    """Have several engines read one test sentence in the same voice, for a quick listen side by side."""
    if sentence not in benchmark.SENTENCES:
        raise ToolError("Choose one of: " + ", ".join(benchmark.SENTENCES))
    return _bench(voice, engines, [sentence])


@tool
def benchmark_voice_quality(voice: Voice, engines: Annotated[list[str] | None, Field(max_length=10)] = None) -> dict:
    """Run the full test set on each engine and measure words heard, voice similarity, speed and memory. Can take hours on a CPU."""
    return _bench(voice, engines, None)


@tool
def get_benchmark_status(benchmark_id: Job, wait_seconds: Annotated[int, Field(ge=0, le=45)] = 0) -> dict:
    """Progress and measured results. These numbers do not judge naturalness or accent; that needs a listener."""
    b, end = _benchmarks.get(benchmark_id), time.monotonic() + wait_seconds
    if not b:
        raise ToolError("Unknown benchmark. Results of earlier ones are in the studio's Quality Benchmark page.")
    while b["status"] == "running" and time.monotonic() < end:
        time.sleep(0.5)
    return {k: v for k, v in b.items() if k != "stop"}


@tool
def diagnose_system() -> dict:
    """Check hardware, free memory, engines, FFmpeg and the microphone, with advice."""
    return studio().diagnose()


@tool
def launch_studio() -> dict:
    """Open the standalone studio window on this computer."""
    log = studio().dir / "logs" / "studio.log"
    with open(log, "wb") as out:
        p = subprocess.Popen([sys.executable, "-m", "bangla_voice", "studio"], cwd=paths.ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                             **({"creationflags": 0x08000200} if os.name == "nt" else {"start_new_session": True}))  # own group, no console window
    for _ in range(40):
        if b"is running" in log.read_bytes():
            return {"opened": True}  # the address holds a session key, so it is not repeated here
        if p.poll() is not None:
            break
        time.sleep(0.25)
    raise ToolError("The studio did not start. See " + str(log))


def main() -> int:
    # Libraries must not write to stdout: it carries the protocol.
    try:
        server.run(transport="stdio")
    finally:
        if _studio:
            _studio.close()
    return 0
