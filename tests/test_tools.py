import json
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from bangla_voice import benchmark, cli, models, paths, srt
from bangla_voice.engines import registry

ROOT = Path(__file__).resolve().parent.parent


def test_srt():
    cues = srt.parse("\ufeff1\r\n00:00:01,500 --> 00:00:03,000\r\n<i>আসসালামু</i>\r\nআলাইকুম।\r\n\r\n2\r\n00:01:00.5 --> 00:01:02.000\r\nধন্যবাদ।\r\n")
    assert cues == [(1.5, 3.0, "আসসালামু আলাইকুম।"), (60.5, 62.0, "ধন্যবাদ।")]
    for bad in ("", "just text", "1\n00:00:05,000 --> 00:00:01,000\nx"):
        with pytest.raises(ValueError):
            srt.parse(bad)


def test_srt_lines_start_on_time(studio, voice):
    j = studio.run(studio.submit(voice["id"], "", cues=srt.parse("1\n00:00:01,000 --> 00:00:02,000\nএক।\n\n2\n00:00:09,000 --> 00:00:10,000\nদুই।"), engine="fake"))
    assert j["status"] == "done", j["error"]
    assert j["duration"] > 9


def test_cli(studio, voice, recording, tmp_path, capsys):
    run = lambda *a: cli.main(["--data", str(studio.dir), *a])
    assert run("voice-add", "নতুন", str(recording)) == 1
    assert run("voice-add", "নতুন", str(recording), "--i-have-permission") == 0
    assert run("voice-delete", "নতুন") == 1 and run("voice-delete", "নতুন", "--yes") == 0
    assert run("normalize", "২৫০ টাকা") == 0
    assert "দুইশ পঞ্চাশ টাকা" in capsys.readouterr().out
    lines = tmp_path / "lines.txt"
    lines.write_text("প্রথম লাইন।\n\nদ্বিতীয় লাইন।\n", encoding="utf-8")
    sys_engine = ["--voice", "রহিম"]
    studio.db.set_setting("engine", "fake")
    assert run("tts", "আমি ভালো আছি।", *sys_engine, "-o", str(tmp_path / "a.mp3")) == 0
    assert (tmp_path / "a.mp3").is_file()
    assert run("batch", str(lines), "--outdir", str(tmp_path / "out"), *sys_engine) == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["001.wav", "002.wav"]
    assert run("tts", "FAIL", "--voice", "নেই") == 1


def test_verify_finds_truncated_and_missing_weights(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "MODELS", tmp_path)
    e = registry.get("omnivoice")
    rel = next(f for f in e.files if f.endswith(".safetensors"))
    p = tmp_path / rel
    p.parent.mkdir(parents=True)
    head = json.dumps({"w": {"dtype": "F32", "shape": [4], "data_offsets": [0, 16]}}).encode()
    p.write_bytes(struct.pack("<Q", len(head)) + head + b"\0" * 16)
    assert not any(x.startswith(rel) for x in models.verify(e.id)["problems"])
    p.write_bytes(p.read_bytes()[:-4])
    r = models.verify(e.id)
    assert not r["ok"] and any("incomplete" in x for x in r["problems"])


def test_remove_keeps_files_another_engine_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "MODELS", tmp_path)
    monkeypatch.setattr(type(registry.get("banglabox")), "installed", property(lambda self: True))
    for n in {n for e in registry.ENGINES.values() for n in e.fetch}:
        (tmp_path / n).mkdir()
    models.remove_engine("chatterbox888k")
    assert (tmp_path / "banglabox").is_dir() and not (tmp_path / "chatterbox888k").exists()


def test_benchmark_measures_and_rates(studio, voice, monkeypatch):
    monkeypatch.setattr(type(studio), "analysis_ready", property(lambda self: False))
    r = benchmark.run(studio, voice["id"], ["fake"], ["greeting", "prose"])
    assert len(r["samples"]) == 2 and all(s["valid"] for s in r["samples"])
    assert "naturalness" not in json.dumps(r["engines"])  # never invented by the program
    full = benchmark.load(studio, r["id"])
    assert full["ratings"] == {}
    benchmark.rate(studio, r["samples"][0]["path"], "greeting", "fake", {k: 5 for k in benchmark.WEIGHTS})
    assert benchmark.load(studio, r["id"])["ratings"]["fake"]["weighted"] == 100
    with pytest.raises(ValueError):
        benchmark.rate(studio, "x", "greeting", "fake", {"identity": 0})


def test_every_engine_has_a_pinned_source():
    for p in models.PACKAGES.values():
        assert len(p.revision) == 40 and p.license
    for e in registry.ENGINES.values():
        assert set(e.fetch) <= set(models.PACKAGES)


# ---- MCP and plugin ------------------------------------------------------------------------
TOOLS = {"list_models", "list_voice_profiles", "create_voice_profile", "generate_speech", "generate_batch", "compare_models", "benchmark_voice_quality",
         "get_generation_status", "cancel_generation", "export_audio", "diagnose_system", "launch_studio"}
SKILLS = {"clone", "tts", "voices", "generate", "benchmark", "batch", "quality", "export", "doctor", "studio"}


def test_mcp_over_stdio(tmp_path, recording):
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    env = {**os.environ, "BANGLA_VOICE_DATA": str(tmp_path / "data"), "BANGLA_VOICE_ROOT": str(ROOT)}

    async def go():
        async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ROOT / "plugin/bangla-voice/scripts/start_mcp.py")], env=env)) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = {t.name for t in (await s.list_tools()).tools}
            assert TOOLS <= names and not any(x in n for n in names for x in ("shell", "exec", "command"))

            async def call(name, /, **a):
                x = await s.call_tool(name, a)
                return x.is_error, x.content[0].text if x.content else ""

            assert (await call("create_voice_profile", name="a", recording_paths=[str(recording)], speaker_authorized=False))[0]
            assert (await call("create_voice_profile", name="a", recording_paths=["/etc/passwd"], speaker_authorized=True))[0]
            assert (await call("create_voice_profile", name="a", recording_paths=["relative.wav"], speaker_authorized=True))[0]
            bad, out = await call("create_voice_profile", name="a", recording_paths=[str(recording)], speaker_authorized=True, transcript="গোপন কথা")
            assert not bad, out
            bad, out = await call("list_voice_profiles")
            assert not bad and '"a"' in out and "গোপন" not in out and "has_transcript" in out
            assert (await call("delete_voice_profile", voice="a", confirm=False))[0]
            assert (await call("get_generation_status", job_id="../x"))[0]
            assert (await call("generate_speech", voice="a", text="x", engine="; rm -rf"))[0]
            assert (await call("generate_speech", voice="a", text="আমি", controls={"nonsense": 1}))[0]
            for dst in ("/etc/x.wav", str(Path.home() / ".ssh/x.wav"), "x.wav", str(tmp_path / "data/x.sh")):
                bad, out = await call("export_audio", job_id="0" * 12, destination=dst)
                assert bad and "No generation" not in out, out
    anyio.run(go)


def test_plugin_files():
    p = ROOT / "plugin/bangla-voice"
    assert json.loads((p / ".claude-plugin/plugin.json").read_text())["name"] == "bangla-voice"
    assert {d.name for d in (p / "skills").iterdir()} == SKILLS
    for d in (p / "skills").iterdir():
        text = (d / "SKILL.md").read_text(encoding="utf-8")
        for tool in __import__("re").findall(r"mcp__plugin_bangla-voice_studio__(\w+)", text):
            assert f"def {tool}(" in (ROOT / "bangla_voice/mcp_server.py").read_text(), tool


def test_plugin_without_the_studio_explains_itself(tmp_path):
    script = tmp_path / "a/b/c/start_mcp.py"
    script.parent.mkdir(parents=True)
    script.write_text((ROOT / "plugin/bangla-voice/scripts/start_mcp.py").read_text())
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
    assert r.returncode and "setup.sh" in r.stderr and not r.stdout


def test_work_done_ahead_is_used_only_when_it_is_asked_for():
    sys.path.insert(0, str(ROOT / "engines"))
    from worker_sdk import Ahead, Cancelled
    done, news, ahead, others = [], [], Ahead(), threading.active_count()

    def work(name, steps=3):
        def run(progress):
            for i in range(steps):
                progress(i / steps)
                time.sleep(0.02)
            done.append((name, threading.current_thread() is threading.main_thread()))
            if name == "bad" and len(done) == 1:
                raise RuntimeError("only the first time")
            return name.upper()
        return run

    ahead.start(["a"], work("a"))
    assert ahead.do(["a"], work("a"), news.append) == "A" and done == [("a", False)] and news  # made in the second thread, once
    done.clear()
    ahead.start(["b"], work("b", 5000))  # not what is asked for next: it is stopped at once
    at = time.time()
    assert ahead.do(["c"], work("c"), news.append) == "C" and done == [("c", True)] and time.time() - at < 5
    done.clear()
    ahead.start(["bad"], work("bad"))  # a failure ahead happens again where it is reported, or not at all
    assert ahead.do(["bad"], work("bad"), news.append) == "BAD" and done == [("bad", False), ("bad", True)]

    news.clear()
    ahead.start(["e"], lambda progress: time.sleep(1) or "E")  # nothing new, so nothing is said
    assert ahead.do(["e"], None, news.append) == "E" and news == [0.0]

    def cancel():
        raise Cancelled()
    ahead.start(["d"], work("d", 5000))
    with pytest.raises(Cancelled):
        ahead.do(["d"], work("d"), news.append, cancel)
    ahead.stop()
    assert threading.active_count() == others


def test_worker_sdk_runs_without_unix_only_modules():
    """Windows has no 'resource' module: the worker library must still load and report memory or nothing."""
    code = ("import builtins, sys; real = builtins.__import__\n"
            "def imp(n, *a, **k):\n"
            "    if n == 'resource': raise ModuleNotFoundError(n)\n"
            "    return real(n, *a, **k)\n"
            "builtins.__import__ = imp; sys.path.insert(0, 'engines'); import worker_sdk; print(worker_sdk.peak_rss_mb())")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and r.stdout.strip() == "None", r.stderr
    sys.path.insert(0, str(ROOT / "engines"))
    import worker_sdk
    assert worker_sdk.peak_rss_mb() > 10


def test_windows_llama_build_runs_without_avx512():
    """Other published versions stop at once on most processors (see engines/chatterbox.in). Disassemble ggml-cpu.dll before changing this."""
    assert "\nllama-cpp-python==0.3.36\n" in (ROOT / "engines/chatterbox.win.lock").read_text()


def load_setup():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bvs_setup", ROOT / "scripts/setup.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("line,build", [
    ("8.6, 12288, 546.17", ("2.6.0", "cu126")), ("12.0, 16303, 572.60", ("2.7.1", "cu128")), ("8.6, 2048, 546.17", None),
    ("8.6, 12288, 470.223.02", None), ("3.5, 4096, 560.1", None), ("[N/A], 8192, 550.1", None), ("", None)])
def test_graphics_card_build(line, build):
    assert load_setup().torch_build(line) == build


def test_new_copy_takes_models_from_the_old_one(tmp_path, monkeypatch):
    m, old = load_setup(), tmp_path / "old"
    (old / "models/banglabox/sub").mkdir(parents=True)
    (old / "models/banglabox/sub/a.bin").write_bytes(b"weights")
    monkeypatch.setattr(m, "ROOT", tmp_path / "new")
    (tmp_path / "new/models").mkdir(parents=True)
    m.reuse_models(old)
    assert (tmp_path / "new/models/banglabox/sub/a.bin").read_bytes() == b"weights" and (old / "models/banglabox/sub/a.bin").exists()
    assert [p.name for p in (tmp_path / "new/models").iterdir()] == ["banglabox"]


def test_sampler_matches_the_reference_maths():
    import numpy as np
    sys.path.insert(0, str(ROOT / "engines"))
    from sampling import next_token
    rng, opts = np.random.default_rng(0), dict(cfg_weight=0.5, repetition_penalty=1.5, temperature=0.5, min_p=0.05)
    logits, seen = rng.normal(0, 3, (2, 50)).astype(np.float32), {3, 7}
    x = logits[0] + 0.5 * (logits[0] - logits[1])
    for t in seen:
        x[t] = x[t] * 1.5 if x[t] < 0 else x[t] / 1.5
    p = np.exp(x / 0.5) / np.exp(x / 0.5).sum()
    p[p < 0.05 * p.max()] = 0
    p /= p.sum()
    got = np.bincount([next_token(logits, seen, rng, **opts) for _ in range(20000)], minlength=50) / 20000
    assert np.abs(got - p).max() < 0.015 and not got[p == 0].any()
