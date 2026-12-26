"""Command line. Works without the desktop app, Claude Code or a network connection."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import benchmark, models, srt
from .audio import AudioError
from .engines import registry
from .studio import CONSENT, Studio, StudioError


def _bar(fraction, stage):
    if sys.stderr.isatty():
        print(f"\r{fraction * 100:5.1f}%  {stage[:70]:<70}", end="", file=sys.stderr, flush=True)


def _text(a):
    if a.file:
        return Path(a.file).read_text(encoding="utf-8-sig")
    return a.text or sys.stdin.read()


def _params(pairs):
    out = {}
    for p in pairs or []:
        k, sep, v = p.partition("=")
        if not sep:
            raise StudioError(f"Write settings as name=value, not '{p}'.")
        out[k] = float(v)
    return out


def _finish(s, a, jid):
    j = s.run(jid, _bar)
    print(file=sys.stderr)
    if j["status"] != "done":
        raise StudioError(j["error"] or f"Generation {j['status']}.")
    if a.out:
        j["output"] = s.export(jid, a.out, overwrite=a.overwrite, **({"bitrate_kbps": a.bitrate} if a.out.lower().endswith(".mp3") else {}))["path"]
    print(j["output"])


def main(argv=None):
    p = argparse.ArgumentParser(prog="bangla-voice", description="Local Bangla voice cloning and text to speech.")
    p.add_argument("--data", help="use another library folder")
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, help_, *args):
        c = sub.add_parser(name, help=help_)
        for names, kw in args:
            c.add_argument(*names, **kw)
        return c

    gen = [(("--voice",), dict(required=True)), (("--engine",), dict(choices=list(registry.ENGINES))), (("--mode",), dict(choices=[registry.AUTO, *registry.MODES], default=registry.AUTO)),
           (("--seed",), dict(type=int)), (("--set",), dict(action="append", metavar="NAME=VALUE", dest="params")), (("--out", "-o"), {}),
           (("--overwrite",), dict(action="store_true")), (("--bitrate",), dict(type=int, default=192)), (("--banglish",), dict(action="store_true"))]
    cmd("doctor", "check hardware, engines and tools", (("--json",), dict(action="store_true")))
    cmd("voices", "list saved voices")
    cmd("voice-add", "create a voice from recordings", (("name",), {}), (("files",), dict(nargs="+")), (("--transcript",), dict(default="")),
        (("--i-have-permission",), dict(action="store_true", help=CONSENT)), (("--denoise",), dict(action="store_true")),
        (("--start",), dict(type=float)), (("--end",), dict(type=float)))
    cmd("voice-delete", "delete a voice and its recordings", (("voice",), {}), (("--yes",), dict(action="store_true")))
    cmd("transcribe", "write down what the reference says", (("voice",), {}))
    cmd("normalize", "show how text will be read", (("text",), dict(nargs="?")), (("--file", "-f"), {}), (("--banglish",), dict(action="store_true")))
    cmd("tts", "speak text with a saved voice", (("text",), dict(nargs="?")), (("--file", "-f"), {}), *gen)
    cmd("batch", "one audio file per line of a text file", (("file",), {}), (("--outdir",), dict(required=True)), (("--format",), dict(choices=["wav", "mp3", "flac"], default="wav")), *gen)
    cmd("srt", "speak a subtitle file on its own timing", (("file",), {}), *gen)
    cmd("jobs", "list generations")
    cmd("resume", "continue an unfinished generation", (("job",), {}), (("--out", "-o"), {}), (("--overwrite",), dict(action="store_true")), (("--bitrate",), dict(type=int, default=192)))
    cmd("export", "export a finished generation", (("job",), {}), (("out",), {}), (("--bitrate",), dict(type=int, default=192)), (("--overwrite",), dict(action="store_true")))
    cmd("models", "list, install, verify, import or remove engines", (("action",), dict(nargs="?", default="list", choices=["list", "install", "verify", "import", "remove"])),
        (("engine",), dict(nargs="?", choices=[*registry.ENGINES, "checker"])), (("folder",), dict(nargs="?")))
    cmd("benchmark", "compare engines on one voice", (("--voice",), dict(required=True)), (("--engines",), dict(nargs="+")), (("--sentences",), dict(nargs="+", choices=list(benchmark.SENTENCES))),
        (("--seeds",), dict(type=int, nargs="+", default=[1])))
    cmd("studio", "open the desktop studio", (("--port",), dict(type=int, default=0)), (("--no-window",), dict(action="store_true")))
    cmd("mcp", "run the MCP server on stdio (for Claude Code)")
    a = p.parse_args(argv)

    if a.cmd == "studio":
        from .server import serve
        return serve(a.data, a.port, not a.no_window)
    if a.cmd == "mcp":
        from .mcp_server import main as mcp
        return mcp()
    s = Studio(a.data)
    try:
        return _dispatch(s, a)
    except (StudioError, AudioError, models.ModelError, ValueError, OSError) as e:
        print(f"\nerror: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Finished parts are saved; use 'resume' to continue.", file=sys.stderr)
        return 130
    finally:
        s.close()


def _dispatch(s, a):
    if a.cmd == "doctor":
        d = s.diagnose()
        if a.json:
            print(json.dumps(d, ensure_ascii=False, indent=1))
        else:
            print(f"System   {d['os']} ({d['arch']}), Python {d['python']}\nCPU      {d['cpu']['name']}, {d['cpu']['cores']} cores, {' '.join(d['cpu']['features'])}")
            print(f"RAM      {d['ram_mb']['available']} MB free of {d['ram_mb']['total']} MB\nDisk     {d['disk_free_gb']} GB free\nFFmpeg   {d['ffmpeg'] or 'missing'}")
            print("GPU      " + ("; ".join(g["name"] + (" (CUDA)" if g["cuda"] else " (not usable for these models)") for g in d["gpus"]) or "none"))
            for e in d["engines"]:
                print(f"Engine   {e['name']}: " + ("installed" if e["installed"] else f"not installed ({e['missing'][0]})") + ("" if e["enough_ram_now"] else ", low on free RAM right now"))
            if t := d["tuning"]:
                where = "" if t["device"] == "cpu" else "everything on the graphics card, " if t.get("text_on") == "card" else "text on the processor and sound on the graphics card, "
                print(f"Tuned    {where}{t['batch']} sentences at once, {t.get('text_threads', '?')}/{t['audio_threads']} threads" + (", compatibility mode" if t.get("safer", 0) > 1 else "") + f"; default mode: {d['default_mode']}")
                if t["device"] == "cpu" and any(g["cuda"] for g in d["gpus"]):
                    print("         The graphics card is not used: " + (t.get("card_problem") or ("the voice engine crashed with it" if t.get("safer") else "the processor was faster")))
            print("Checker  " + ("installed" if d["quality_checker"] else "not installed"))
            for x in d["problems"]:
                print("PROBLEM  " + x)
            for x in d["advice"]:
                print("Advice   " + x)
        return 1 if d["problems"] else 0
    if a.cmd == "voices":
        for v in s.voices():
            print(f"{v['id']}  {v['name']}  [{v['analysis'].get('verdict', '?')}, {v['analysis'].get('duration_s', '?')} s, {len(v['clips'])} clip(s)]")
    elif a.cmd == "voice-add":
        v = s.create_voice(a.name, a.files, consent=a.i_have_permission, transcript=a.transcript, noise_reduction=a.denoise, start=a.start, end=a.end)
        print(f"{v['id']}  {v['name']}: recording is {v['analysis']['verdict']}")
        for _, m in v["analysis"]["issues"]:
            print("  - " + m)
    elif a.cmd == "voice-delete":
        v = s.voice(a.voice)
        if not a.yes:
            raise StudioError(f"This deletes '{v['name']}' and its recordings for good. Add --yes to confirm.")
        s.delete_voice(v["id"])
    elif a.cmd == "transcribe":
        print(s.transcribe_voice(a.voice, lambda *_: None))
    elif a.cmd == "normalize":
        r = s.preview_text(_text(a), a.banglish)
        print(r["text"])
        for w in r["warnings"]:
            print("note: " + w, file=sys.stderr)
    elif a.cmd == "tts":
        _finish(s, a, s.submit(a.voice, _text(a), engine=a.engine, mode=a.mode, params=_params(a.params), seed=a.seed, banglish=a.banglish))
    elif a.cmd == "srt":
        cues = srt.parse(Path(a.file).read_text(encoding="utf-8-sig"))
        _finish(s, a, s.submit(a.voice, "", cues=cues, engine=a.engine, mode=a.mode, params=_params(a.params), seed=a.seed, title=Path(a.file).stem, banglish=a.banglish))
    elif a.cmd == "batch":
        out, failed = Path(a.outdir), 0
        for i, line in enumerate((x.strip() for x in Path(a.file).read_text(encoding="utf-8-sig").splitlines() if x.strip()), 1):
            a.out = str(out / f"{i:03d}.{a.format}")
            try:
                _finish(s, a, s.submit(a.voice, line, engine=a.engine, mode=a.mode, params=_params(a.params), seed=a.seed, banglish=a.banglish))
            except StudioError as e:
                failed += 1
                print(f"line {i}: {e}", file=sys.stderr)
        return 1 if failed else 0
    elif a.cmd == "jobs":
        for j in s.jobs(50):
            print(f"{j['id']}  {j['status']:<11} {j['duration'] or 0:6.1f}s  {j['engine']:<14} {j['voice_name']}: {j['title']}")
    elif a.cmd == "resume":
        s.resume(a.job)
        _finish(s, a, a.job)
    elif a.cmd == "export":
        print(s.export(a.job, a.out, overwrite=a.overwrite, **({"bitrate_kbps": a.bitrate} if a.out.lower().endswith(".mp3") else {}))["path"])
    elif a.cmd == "models":
        logs = s.dir / "logs"
        if a.action == "list":
            for e in registry.ENGINES.values():
                print(f"{e.id:<15} {'installed' if e.installed else 'not installed':<14} {e.license:<40} {e.download_mb} MB download")
        elif not a.engine:
            raise StudioError("Name an engine.")
        elif a.action == "install" and a.engine == "checker":
            for n in ("asr", "ecapa"):
                models.install(n, logs, _bar)
        elif a.action == "install":
            models.install_engine(a.engine, logs, _bar)
        elif a.action == "verify":
            r = models.verify(a.engine)
            print("ok" if r["ok"] else "\n".join(r["problems"]))
            return 0 if r["ok"] else 1
        elif a.action == "import":
            if not a.folder:
                raise StudioError("Name the folder to import from.")
            print("imported " + ", ".join(models.import_engine(a.engine, a.folder)))
        else:
            print("removed " + (", ".join(models.remove_engine(a.engine)) or "nothing"))
    elif a.cmd == "benchmark":
        r = benchmark.run(s, a.voice, a.engines, a.sentences, seeds=a.seeds, on_progress=_bar)
        print(file=sys.stderr)
        for i, e in r["engines"].items():
            print(f"{i:<15} " + (f"error: {e['error']}" if e["error"] else f"CER {e.get('cer')}  similarity {e.get('similarity')}  {e.get('seconds_per_audio_second')} s per second of audio"))
        print(str(s.dir / "benchmarks" / r["id"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
