import dataclasses
import threading
import time
from pathlib import Path

import pytest
import soundfile as sf

from bangla_voice import quality
from bangla_voice.engines import registry
from bangla_voice.studio import Studio, StudioError

TEXT = "আজকে আমরা একটি গুরুত্বপূর্ণ বিষয় নিয়ে বিস্তারিত আলোচনা করব। আগামীকাল সকাল দশটায় আমাদের নতুন অনুষ্ঠান শুরু হবে। সবাইকে অনেক ধন্যবাদ জানাই।"


def submit(s, v, text=TEXT, **k):
    return s.submit(v["id"], text, engine="fake", **k)


def test_consent_is_required(studio, recording):
    for c in (False, None, "yes", 1):
        with pytest.raises(StudioError, match="Confirm"):
            studio.create_voice("x", [recording], consent=c)
    assert studio.voices() == []


def test_voice_survives_restart(studio, voice, tmp_path):
    again = Studio(tmp_path / "data")
    v = again.voice("রহিম")
    assert v["id"] == voice["id"] and Path(v["clips"][0]["prepared"]).is_file() and Path(v["clips"][0]["original"]).is_file()
    again.close()


def test_generate_export_and_reuse(studio, voice, tmp_path):
    j = studio.run(submit(studio, voice))
    assert j["status"] == "done", j["error"]
    x, sr = sf.read(j["output"])
    assert len(j["chunks"]) > 1 and len(x) / sr > sum(c["duration"] for c in j["chunks"]) * 0.9
    r = studio.export(j["id"], tmp_path / "a.mp3")
    assert Path(r["path"]).stat().st_size > 1000
    with pytest.raises(StudioError, match="already exists"):
        studio.export(j["id"], tmp_path / "a.mp3")


def test_cancel_then_resume_keeps_finished_parts(studio, voice):
    jid = submit(studio, voice, "প্রথম বাক্যটি এখানে লেখা আছে এবং এটি যথেষ্ট লম্বা একটি বাক্য হিসেবে গণ্য হবে। আরেকটি বাক্য প্রথমটির সঙ্গে একসাথে তৈরি হবে কারণ দুটি একসাথে হয়। SLOW দ্বিতীয় বাক্যটি একটু সময় নিয়ে তৈরি হবে কারণ এটি ধীরগতির বাক্য।", already_spoken=True)
    t = threading.Thread(target=studio.run, args=(jid,))
    t.start()
    while studio.job(jid)["chunks"][0]["status"] != "done":
        time.sleep(0.05)
    studio.cancel(jid)
    t.join(10)
    j = studio.job(jid)
    assert j["status"] == "cancelled" and j["chunks"][0]["status"] == "done"
    first = j["chunks"][0]["path"], Path(j["chunks"][0]["path"]).stat().st_mtime_ns
    studio.resume(jid)
    j = studio.run(jid)
    assert j["status"] == "done" and (j["chunks"][0]["path"], Path(j["chunks"][0]["path"]).stat().st_mtime_ns) == first


def test_queue_cancel_before_start(studio, voice):
    jid = submit(studio, voice)
    studio.cancel(jid)
    assert studio.job(jid)["status"] == "cancelled"


@pytest.mark.parametrize("word, message", [("FAIL", "rejected"), ("CRASH", "stopped unexpectedly"), ("NAN", "invalid")])
def test_engine_failures_are_reported_and_recovered(studio, voice, word, message):
    j = studio.run(submit(studio, voice, f"এখানে {word} শব্দটি আছে।", already_spoken=True))
    assert j["status"] == "failed" and message in j["error"] and not j["output"]
    assert studio.run(submit(studio, voice, "এবার ঠিকভাবে কাজ করবে।"))["status"] == "done"


def test_regenerate_one_part(studio, voice):
    j = studio.run(submit(studio, voice))
    others = [c["path"] for c in j["chunks"][1:]]
    studio.regenerate(j["id"], 0, seed=99)
    k = studio.run(j["id"])
    assert k["chunks"][0]["seed"] == 99 and [c["path"] for c in k["chunks"][1:]] == others


def test_dead_process_leaves_resumable_job(studio, voice, tmp_path):
    jid = submit(studio, voice)
    studio.db.touch("jobs", jid, status="running", owner="999999:1")
    again = Studio(tmp_path / "data")
    assert again.job(jid)["status"] == "interrupted"
    again.resume(jid)
    assert again.run(jid)["status"] == "done"
    again.close()


def test_subtitles_start_on_time(studio, voice):
    j = studio.run(submit(studio, voice, "", cues=[(1.0, 3.0, "প্রথম লাইন।"), (5.0, 7.0, "দ্বিতীয় লাইন।")]))
    x, sr = sf.read(j["output"])
    assert abs(x[: int(0.95 * sr)]).max() < 1e-4 and abs(x[int(5.02 * sr): int(5.3 * sr)]).max() > 0.05 and abs(x[int(4.0 * sr): int(4.9 * sr)]).max() < 1e-4


def test_bad_input(studio, voice):
    for text in ("", "   ", "।।।"):
        with pytest.raises(StudioError, match="Enter some text"):
            submit(studio, voice, text)
    with pytest.raises(StudioError, match="no setting"):
        submit(studio, voice, params={"nonsense": 1})
    with pytest.raises(StudioError, match="between"):
        submit(studio, voice, params={"temperature": 99})
    with pytest.raises(StudioError, match="No voice"):
        studio.submit("nobody", "x", engine="fake")


def test_sql_is_not_injectable(studio, voice):
    with pytest.raises(StudioError):
        studio.voice("x' OR '1'='1")
    studio.update_voice(voice["id"], name="'); DROP TABLE voices;--")
    assert len(studio.voices()) == 1


def test_delete_voice_removes_files(studio, voice):
    folder = Path(voice["clips"][0]["prepared"]).parent
    studio.delete_voice(voice["id"])
    assert not folder.exists() and studio.db.all("SELECT * FROM clips") == []


@pytest.mark.parametrize("scores, kept, made", [((0.0,), 0, 1), ((0.09, 0.3, 0.01), 2, 3), ((0.3, 0.08, 0.2, 0.09), 1, 4)])
def test_maximum_quality_retries_and_keeps_the_best_take(studio, voice, monkeypatch, scores, kept, made):
    spec = registry.ENGINES["fake"]
    monkeypatch.setitem(registry.ENGINES, "fake", dataclasses.replace(spec, presets={"max": {"takes": 4, "verify": True}, "balanced": {}}))
    monkeypatch.setattr(type(studio), "analysis_ready", True)
    seen = []

    def measure(take, text, reference, tick):
        take["metrics"].update(cer=scores[len(seen)], similarity=0.7, heard=text)
        seen.append(take["seed"])

    monkeypatch.setattr(studio, "_measure", measure)
    j = studio.run(studio.submit("রহিম", "আমি ভালো আছি।", engine="fake", mode="max", seed=5))
    c = studio.job(j["id"])["chunks"][0]
    assert len(seen) == made and c["seed"] == seen[kept] and c["metrics"]["cer"] == scores[kept]
    assert [p.name for p in Path(c["path"]).parent.glob("part_*.wav")] == [Path(c["path"]).name]


def test_same_sound_spellings_are_not_errors():
    assert quality.cer("ষোলো ডিসেম্বর উনিশশ একাত্তর", "ষোল ডিসেম্বর উনিশশো একাত্তর") == 0
    assert quality.cer("যদি না যাও", "ওডি না যা") > 0.2


def test_default_mode_is_one_take_without_checking(studio, voice, monkeypatch):
    monkeypatch.setattr(type(studio), "analysis_ready", True)
    monkeypatch.setattr(studio, "_measure", lambda *a: pytest.fail("only Maximum Quality runs the checker"))
    j = studio.run(studio.submit("রহিম", "আমি ভালো আছি।", engine="fake"))
    assert j["mode"] == "fast" and j["status"] == "done"


def test_computer_is_measured_once_and_sentences_are_batched(studio, voice, monkeypatch):
    from bangla_voice.engines.client import Worker
    calls, real = [], Worker.call
    monkeypatch.setattr(Worker, "call", lambda self, op, *a, **k: calls.append(k) or real(self, op, *a, **k))
    text = "একটি বেশ লম্বা বাক্য এখানে লেখা হলো। আরেকটি বেশ লম্বা বাক্য এখানে লেখা হলো। শেষ বেশ লম্বা বাক্য এখানে লেখা হলো।"
    assert studio.tuning() is None and studio.default_mode() == "fast"
    for _ in range(2):
        j = studio.run(studio.submit("রহিম", text, engine="fake"))
        assert j["status"] == "done" and [c["status"] for c in j["chunks"]] == ["done"] * 3
    assert sum(k.get("task") == "tune" for k in calls) == 1
    assert [len(k["items"]) for k in calls if "items" in k] == [2, 1, 2, 1]
    # A faster computer gets Balanced; other hardware is measured again.
    t = studio.tuning()
    studio.db.set_setting("tuning", {**t, "decoder_ms": 100})
    assert studio.default_mode() == "balanced"
    studio.db.set_setting("tuning", {**t, "computer": "another one"})
    assert studio.tuning() is None
