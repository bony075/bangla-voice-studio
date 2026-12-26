import dataclasses
import threading
import time
from pathlib import Path

import pytest
import soundfile as sf

from bangla_voice import hardware, quality
from bangla_voice.engines import client, registry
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
    made = [k for k in calls if "items" in k]
    assert [len(k["items"]) for k in made] == [2, 1, 2, 1]
    assert made[0]["next"] == made[1]["items"] and made[1]["next"] == []  # so an engine with a graphics card can work ahead
    # A faster computer gets Balanced; other hardware is measured again.
    t = studio.tuning()
    studio.db.set_setting("tuning", {**t, "decoder_ms": 100})
    assert studio.default_mode() == "balanced"
    studio.db.set_setting("tuning", {**t, "computer": "another one"})
    assert studio.tuning() is None


# ---- nothing may leave a generation waiting for ever ----------------------------------------
def finish(studio, jid, seconds=15):
    end = time.time() + seconds
    while (j := studio.job(jid))["status"] in ("queued", "running"):
        assert time.time() < end, f"still {j['status']}: {j['stage'] or studio.waiting_for(j)}"
        time.sleep(0.05)
    return j


def test_worker_keeps_the_request_pipe_to_itself(tmp_path, studio):
    """On Windows, a library or child program that touches the pipe another thread is reading waits for ever."""
    w = client.Worker("app", registry.ENGINES["fake"].worker, tmp_path / "w.log")
    r = w.call("load", params={})
    assert r["stdin_is_the_pipe"] is False and r["read"] == "" and r["child_read"] == "0"
    t = time.time()
    w.close()
    assert w.proc.returncode == 0 and time.time() - t < 3  # it ended by itself, although its reader was still waiting


def test_engine_that_hangs_is_closed_and_reported(studio, voice, monkeypatch):
    monkeypatch.setattr(client, "STUCK_S", 2)
    j = studio.run(submit(studio, voice, "HANG", already_spoken=True))
    assert j["status"] == "failed" and "stopped responding" in j["error"]
    assert studio.run(submit(studio, voice, "এবার ঠিকভাবে কাজ করবে।"))["status"] == "done"


def test_cancel_works_while_the_engine_is_silent(studio, voice):
    studio.start_queue()
    jid = submit(studio, voice, "HANG", already_spoken=True)
    while studio.job(jid)["elapsed"] is None or studio.job(jid)["elapsed"] < 2:  # the clock moves although the engine says nothing
        time.sleep(0.05)
    studio.cancel(jid)
    assert finish(studio, jid, 5)["status"] == "cancelled"


def test_queue_survives_anything_that_goes_wrong_before_it(studio, voice, monkeypatch):
    monkeypatch.setattr(studio, "_warm_up", lambda: int("NVIDIA-SMI has failed"))
    studio.start_queue()
    assert finish(studio, submit(studio, voice))["status"] == "done"


@pytest.mark.parametrize("line, card", [
    ("NVIDIA GeForce RTX 3060, 12288, 546.17", ("NVIDIA GeForce RTX 3060", 12288)), ("NVIDIA GeForce MX150, [N/A], 512.15", ("NVIDIA GeForce MX150", None)),
    ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the latest NVIDIA driver is installed and running.", None),
    ("No devices were found", None), ("", None)])
def test_any_answer_of_nvidia_smi_is_understood(monkeypatch, line, card):
    monkeypatch.setattr(hardware, "_out", lambda *cmd: line if cmd[0] == "nvidia-smi" else "")
    assert [(g["name"], g["vram_mb"]) for g in hardware.gpus()] == ([card] if card else [])


def test_waiting_generation_says_what_it_waits_for(studio, voice, monkeypatch):
    monkeypatch.setattr(studio, "_warming", "loading voice decoder")
    a = submit(studio, voice, "SLOW প্রথম কাজটি একটু সময় নেবে।", already_spoken=True, title="প্রথম")
    assert studio.waiting_for(studio.job(a)) == "Getting the voice engine ready: loading voice decoder"
    monkeypatch.setattr(studio, "_warming", None)
    studio.start_queue()
    while studio.job(a)["status"] == "queued":
        time.sleep(0.02)
    b, c = submit(studio, voice), submit(studio, voice, "আরেকটি লেখা।")
    assert "“প্রথম”" in studio.waiting_for(studio.job(b)) and studio.waiting_for(studio.job(c)).endswith("and 1 more")
    assert studio.waiting_for(studio.job(a)) == ""
    studio.cancel(a)
    assert finish(studio, b)["status"] == finish(studio, c)["status"] == "done"


def test_pressing_generate_twice_makes_it_once(studio, voice):
    a = submit(studio, voice, once=True)
    assert submit(studio, voice, once=True) == a
    others = [submit(studio, voice, once=True, seed=7), submit(studio, voice, "অন্য লেখা।", once=True), submit(studio, voice, once=True, params={"temperature": 0.7}), submit(studio, voice)]
    assert len({a, *others}) == 5
    studio.cancel(a)
    assert submit(studio, voice, once=True) not in (a, None)


def test_fast_library_that_crashes_here_is_left_out(studio, voice, monkeypatch, tmp_path):
    monkeypatch.setitem(registry.ENGINES, "fake", dataclasses.replace(registry.ENGINES["fake"], load_params={"fast_library": "crashes"}))
    assert studio.run(submit(studio, voice))["status"] == "done" and studio.tuning()["safer"] == 2
    starts, real = [], client.Worker.__init__
    monkeypatch.setattr(client.Worker, "__init__", lambda self, *a: starts.append(1) or real(self, *a))
    again = Studio(tmp_path / "data")
    assert again.run(submit(again, voice))["status"] == "done" and len(starts) == 1  # remembered, so it does not crash first every time
    again.close()


@pytest.fixture
def with_card(monkeypatch):
    monkeypatch.setattr(hardware, "gpus", lambda: [{"name": "Card", "vram_mb": 8192, "driver": "1", "cuda": True}])
    monkeypatch.setattr(hardware, "_fingerprint", None)


def test_card_that_crashes_the_engine_is_left_out_first(studio, voice, monkeypatch, with_card):
    monkeypatch.setitem(registry.ENGINES, "fake", dataclasses.replace(registry.ENGINES["fake"], load_params={"fast_library": "crashes", "gguf_path": "x"}))
    loads, real = [], client.Worker.call
    monkeypatch.setattr(client.Worker, "call", lambda self, op, *a, **k: (op == "load" and loads.append(k["params"])) or real(self, op, *a, **k))
    assert studio.run(submit(studio, voice))["status"] == "done"
    assert [(p.get("device"), p["gguf_path"]) for p in loads] == [(None, "x"), ("cpu", "x")]
    assert studio.tuning()["safer"] == 1 and studio.tuning()["device"] == "cpu"


def test_crash_of_the_card_in_the_middle_does_not_stop_the_job(studio, voice, with_card):
    j = studio.run(submit(studio, voice, "এটি প্রথম বেশ লম্বা একটি বাক্য এখানে। এটি দ্বিতীয় বেশ লম্বা একটি বাক্য এখানে। CARD তৃতীয় বেশ লম্বা একটি বাক্য এখানে।", already_spoken=True))
    assert j["status"] == "done" and [c["status"] for c in j["chunks"]] == ["done"] * 3
    assert studio._safer == 1 and studio.tuning()["safer"] == 0  # only until the program is closed: it may never happen again


def test_text_that_always_crashes_the_engine_fails_and_changes_nothing(studio, voice, with_card):
    j = studio.run(submit(studio, voice, "CRASH", already_spoken=True))
    assert j["status"] == "failed" and "stopped unexpectedly" in j["error"] and studio._safer == 0


def test_measured_settings_are_used_at_the_next_start(studio, voice, monkeypatch):
    studio.db.set_setting("tuning", {"computer": hardware.fingerprint(), "safer": 0, "device": "cuda", "text_on": "cpu", "text_threads": 8, "audio_threads": 12, "batch": 6, "decoder_ms": 70})
    loads, real = [], client.Worker.call
    monkeypatch.setattr(client.Worker, "call", lambda self, op, *a, **k: (op == "load" and loads.append(k["params"])) or real(self, op, *a, **k))
    j = studio.run(submit(studio, voice))
    assert j["status"] == "done" and j["mode"] == "balanced"
    assert len(loads) == 1 and loads[0].items() >= {"device": "cuda", "text_on": "cpu", "text_threads": 8, "audio_threads": 12}.items()
