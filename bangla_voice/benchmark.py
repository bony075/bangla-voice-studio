"""Reproducible comparison of engines on the same voice and the same held-out sentences.

Automatic numbers cover what a machine can measure (words heard, voice similarity, defects, speed).
Naturalness, accent and emotion have no automatic score here: they stay empty until someone listens.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, quality
from .engines import registry
from .engines.client import EngineError
from .text.normalize import normalize

SENTENCES = {
    "greeting": "আসসালামু আলাইকুম। সবাইকে স্বাগতম।",
    "prose": "বাংলাদেশের প্রাকৃতিক সৌন্দর্য পৃথিবীর মানুষকে মুগ্ধ করে।",
    "formal": "আজকে আমরা একটি গুরুত্বপূর্ণ বিষয় নিয়ে বিস্তারিত আলোচনা করব।",
    "emotion": "আমি কখনো ভাবিনি যে ঘটনাটি এত সুন্দর হতে পারে!",
    "mixed": "আমাদের নতুন AI Software বাংলা ভাষায় Voice Cloning করতে সক্ষম।",
    "numbers": "১৬ ডিসেম্বর ১৯৭১ সালে দেশ স্বাধীন হয়, আর এখন টিকিটের দাম ২৫০ টাকা।",
    "conjuncts": "ক্ষুদ্র ব্যবসায়ীদের স্বার্থরক্ষায় রাষ্ট্রীয় প্রতিষ্ঠানগুলোর দৃষ্টিভঙ্গি স্পষ্ট হওয়া উচিত।",
    "question": "আপনি কি আগামীকাল সকালে আমাদের সঙ্গে চট্টগ্রাম যাবেন?",
    "long": "গ্রামের মেঠো পথ ধরে হাঁটতে হাঁটতে রহিম চাচা বললেন, এই যে নদীটা দেখছ, ছোটবেলায় আমরা এখানে সাঁতার কাটতাম, মাছ ধরতাম, আর সন্ধ্যা হলে মায়ের ডাকে দৌড়ে বাড়ি ফিরতাম।",
}
# Weights from the project brief. They are priorities, not a scientific scale.
WEIGHTS = {"identity": 30, "naturalness": 25, "pronunciation": 25, "style": 10, "clarity": 5, "consistency": 5}
RATED = {"identity": "Sounds like the same person", "naturalness": "Sounds human", "pronunciation": "Bangladeshi pronunciation",
         "style": "Keeps the speaking style and emotion", "clarity": "Clean audio", "consistency": "Steady from start to end"}


def defects(path) -> dict:
    """Objective signal problems in one file."""
    x, sr = sf.read(path, dtype="float32")
    a = audio.analyze(x, sr)
    jumps = np.abs(np.diff(x))
    return {"duration_s": a.duration_s, "clipped_pct": a.clipped_pct, "noise_floor_db": a.noise_floor_db, "longest_pause_s": a.longest_pause_s,
            "bandwidth_hz": a.bandwidth_hz, "valid": bool(np.isfinite(x).all() and x.size), "max_jump": round(float(jumps.max()), 3)}


def run(studio, voice_key, engines=None, sentences=None, *, seeds=(1,), mode="max", on_progress=None) -> dict:
    """Generate every sentence once per seed with every engine (single takes, no retries), then measure them."""
    v = studio.voice(voice_key)
    engines = [registry.get(e) for e in (engines or [e.id for e in registry.ENGINES.values() if e.installed])]
    items = {k: SENTENCES[k] for k in (sentences or SENTENCES)}
    bid = time.strftime("%Y%m%d-%H%M%S")
    folder = studio.dir / "benchmarks" / bid
    folder.mkdir(parents=True)
    ref = v["clips"][0]
    shutil.copy2(ref["prepared"], folder / "reference.wav")
    report = {"id": bid, "created": time.strftime("%Y-%m-%d %H:%M"), "voice": v["name"], "voice_id": v["id"], "mode": mode, "reference": str(folder / "reference.wav"),
              "reference_analysis": ref["analysis"], "sentences": {}, "engines": {}, "samples": []}
    say = on_progress or (lambda *_: None)
    total, n = len(engines) * len(items) * len(seeds), 0

    def save():
        (folder / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    if any(e.needs_transcript for e in engines) and not ref["transcript"]:
        say(0, "transcribing the reference")
        studio.transcribe_voice(v["id"])
        v = studio.voice(v["id"])
    with studio._engines():
        for e in engines:
            info = {"name": e.name, "license": e.license, "revision": e.revision, "load_s": None, "error": None}
            report["engines"][e.id] = info
            try:
                w = studio._get_tts(e, mode, None)
            except Exception as ex:
                info["error"] = str(ex)
                n += len(items) * len(seeds)
                continue
            for key, text in items.items():
                spoken = normalize(text).text
                report["sentences"][key] = {"written": text, "spoken": spoken}
                for seed in seeds:
                    say(n / total * 0.8, f"{e.name}: {key}")
                    n += 1
                    out = folder / f"{key}__{e.id}__{seed}.wav"
                    s = {"sentence": key, "engine": e.id, "seed": seed, "path": str(out)}
                    try:
                        r = w.call("synthesize", text=spoken, references=studio._references(v, e), reference_text=v["clips"][0]["transcript"],
                                   params=e.params_for(mode), seed=seed, out_path=str(out))
                        s.update(seconds=r["elapsed_s"], peak_rss_mb=r["peak_rss_mb"], truncated=bool(r.get("truncated")), **defects(out))
                    except EngineError as ex:
                        s["error"] = str(ex)
                        if not w.alive:
                            w = studio._get_tts(e, mode, None)
                    report["samples"].append(s)
                    save()
            studio._unload(analysis=False)
        done = [s for s in report["samples"] if "error" not in s]
        if studio.analysis_ready and done:
            a = studio._get_analysis()
            sims = a.call("synthesize", task="similarity", reference=report["reference"], paths=[s["path"] for s in done])["similarity"]
            for i, (s, sim) in enumerate(zip(done, sims)):
                say(0.8 + 0.2 * i / len(done), "listening to the results")
                heard = a.call("synthesize", task="transcribe", path=s["path"])["text"]
                s.update(similarity=sim, heard=heard, cer=quality.cer(report["sentences"][s["sentence"]]["spoken"], heard))
                save()
    for e in engines:
        rows = [s for s in report["samples"] if s["engine"] == e.id and "cer" in s]
        if rows:
            mean = lambda k: round(float(np.mean([r[k] for r in rows])), 4)
            report["engines"][e.id].update(cer=mean("cer"), worst_cer=max(r["cer"] for r in rows), similarity=mean("similarity"), samples=len(rows),
                                           truncated=sum(r["truncated"] for r in rows), seconds_per_audio_second=round(sum(r["seconds"] for r in rows) / sum(r["duration_s"] for r in rows), 1),
                                           peak_rss_mb=max((r["peak_rss_mb"] for r in rows if r.get("peak_rss_mb")), default=None))
    save()
    say(1.0, "done")
    return report


def load(studio, bid) -> dict:
    p = studio.dir / "benchmarks" / Path(bid).name / "results.json"
    if not p.is_file():
        raise ValueError("No such benchmark.")
    r = json.loads(p.read_text(encoding="utf-8"))
    r["ratings"] = summarize_ratings(studio, r)
    return r


def list_all(studio) -> list:
    out = []
    for p in sorted((studio.dir / "benchmarks").glob("*/results.json"), reverse=True):
        r = json.loads(p.read_text(encoding="utf-8"))
        out.append({k: r[k] for k in ("id", "created", "voice", "engines")})
    return out


def rate(studio, path, sentence, engine, scores: dict):
    """Store one listener's 1-5 scores for one sample."""
    clean = {k: int(v) for k, v in scores.items() if k in WEIGHTS and 1 <= int(v) <= 5}
    if not clean:
        raise ValueError("Give at least one score from 1 to 5.")
    from .db import new_id
    studio.db.insert("ratings", id=new_id(), created=time.time(), sentence=sentence, engine=engine, path=path, scores=clean)


def summarize_ratings(studio, report) -> dict:
    """Weighted listening score per engine, out of 100. Only complete when all criteria were rated."""
    out = {}
    folder = str(Path(report["reference"]).parent)
    for e in report["engines"]:
        rows = [r for r in studio.db.all("SELECT * FROM ratings WHERE engine=?", e) if str(Path(r["path"]).parent) == folder]
        means = {k: round(float(np.mean([r["scores"][k] for r in rows if k in r["scores"]])), 2) for k in WEIGHTS if any(k in r["scores"] for r in rows)}
        if means:
            out[e] = {"listens": len(rows), "means": means,
                      "weighted": round(sum(WEIGHTS[k] * (means[k] - 1) / 4 for k in WEIGHTS), 1) if len(means) == len(WEIGHTS) else None}
    return out
