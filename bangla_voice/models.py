"""Download, verify, convert, import and remove models. The only part of the program that uses the network."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .engines import registry


@dataclass(frozen=True)
class Package:
    repo: str
    revision: str
    license: str
    size_mb: int
    files: tuple = ()      # empty means the whole repository
    exclude: tuple = ()
    convert: tuple = ()    # (env, script, args..., output), paths relative to models/<name>
    remove_after: tuple = ()


PACKAGES = {
    "banglabox": Package("EMTIAZZ/banglabox-bangladeshi-bangla-tts", "b3766b4afae25fed3f6a23d81899d8f5ab3c3da3", "MIT", 3500, exclude=("training/*",), convert=(
        ("chatterbox", "merge_lora.py", ".", "t3_banglabox_merged.safetensors"),
        ("chatterbox", "t3_to_gguf.py", "t3_banglabox_merged.safetensors", "t3-f16.gguf", "f16"),
        ("chatterbox", "t3_to_gguf.py", "t3_banglabox_merged.safetensors", "t3-q8_0.gguf", "q8_0"))),
    "chatterbox888k": Package("EMTIAZZ/bangladeshi-bangla-tts-chatterbox-888k", "37fdafff1d2558c9f70a3a0a4c74bb1b08a00549", "MIT", 2160, convert=(
        ("chatterbox", "t3_to_gguf.py", "t3_bangla_888k.safetensors", "t3-f16.gguf", "f16"),)),
    "omnivoice": Package("k2-fsa/OmniVoice", "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1", "CC-BY-NC-4.0", 3270),
    "indicf5_bd": Package("actorcritic/IndicF5_Bangladeshi", "5b97c408b498c90e3d8bd2284455ddf7dbd9d675", "MIT", 5400, convert=(
        ("f5", "f5_convert.py", "model_40000.pt", "model.safetensors"),), remove_after=("model_40000.pt",)),
    "vocos": Package("charactr/vocos-mel-24khz", "0feb3fdd929bcd6649e0e7c5a688cf7dd012ef21", "MIT", 55),
    "asr": Package("SayedShaun/bengali-whisper-medium-ct2", "32da13b97a574b1265c90cced9c90b440fe4b557", "Apache-2.0", 775),
    "ecapa": Package("speechbrain/spkrec-ecapa-voxceleb", "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286", "Apache-2.0", 90),
}


class ModelError(Exception):
    pass


def _size_mb(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) // 2**20 if path.exists() else 0


def _run(cmd, log: Path, tick, env=None):
    with open(log, "ab") as out:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=paths.ROOT)
        try:
            while p.poll() is None:
                tick()
                time.sleep(1)
        except BaseException:
            p.terminate()
            p.wait()
            raise
    if p.returncode:
        raise ModelError(f"{Path(str(cmd[0])).name} failed. Last output:\n" + log.read_bytes()[-800:].decode(errors="replace"))


def install(name: str, log_dir: Path, progress=lambda f, m: None):
    """Fetch one pinned package (resuming partial files) and run its conversions."""
    pkg, dest = PACKAGES[name], paths.MODELS / name
    if pkg.remove_after and all((dest / next(a for a in reversed(args) if "." in a and a != ".")).is_file() for _, _, *args in pkg.convert):
        return progress(1.0, f"{name} is ready")  # its download was deleted after conversion; do not fetch it again
    log = log_dir / f"install_{name}.log"
    if shutil.disk_usage(paths.ROOT).free / 1e6 < pkg.size_mb * 1.6 - _size_mb(dest):
        raise ModelError(f"Not enough disk space. {name} needs about {pkg.size_mb * 1.6 / 1000:.1f} GB while installing.")
    hf = paths.env_python("tools").with_name("hf.exe" if sys.platform == "win32" else "hf")
    if not hf.exists():
        raise ModelError("The download tool is not installed. Run the setup script first.")
    cmd = [str(hf), "download", pkg.repo, *pkg.files, "--revision", pkg.revision, "--local-dir", str(dest)]
    for x in pkg.exclude:
        cmd += ["--exclude", x]
    env = {**os.environ, "HF_HUB_DISABLE_TELEMETRY": "1"}
    env.pop("HF_HUB_OFFLINE", None)
    _run(cmd, log, lambda: progress(min(0.9, 0.9 * _size_mb(dest) / pkg.size_mb), f"Downloading {name}: {_size_mb(dest)} of {pkg.size_mb} MB"), env)
    for i, (venv, script, *args) in enumerate(pkg.convert):
        out = next(a for a in reversed(args) if "." in a and a != ".")
        if (dest / out).is_file():
            continue
        progress(0.9 + 0.1 * i / len(pkg.convert), f"Preparing {out}")
        resolved = [str(dest / a) if a == "." or "." in a else a for a in args]
        _run([str(paths.env_python(venv)), str(paths.WORKERS / script), *resolved], log, lambda: None)
    for extra in pkg.remove_after:
        (dest / extra).unlink(missing_ok=True)
    progress(1.0, f"{name} is ready")


def install_engine(engine_id, log_dir, progress=lambda f, m: None):
    names = registry.get(engine_id).fetch
    for i, n in enumerate(names):
        install(n, log_dir, lambda f, m, i=i: progress((i + f) / len(names), m))


def remove_engine(engine_id) -> list[str]:
    """Delete an engine's packages unless another installed engine still needs them."""
    needed = {n for e in registry.ENGINES.values() if e.id != engine_id and e.installed for n in e.fetch}
    gone = []
    for n in registry.get(engine_id).fetch:
        if n not in needed and (paths.MODELS / n).is_dir():
            shutil.rmtree(paths.MODELS / n)
            gone.append(n)
    return gone


def import_engine(engine_id, folder) -> list[str]:
    """Copy already downloaded packages (folders named like models/<package>) from another disk."""
    src, done = Path(folder).expanduser(), []
    for n in registry.get(engine_id).fetch:
        here = src / n if (src / n).is_dir() else src if len(registry.get(engine_id).fetch) == 1 else None
        if not here or not here.is_dir():
            raise ModelError(f"{src} does not contain a '{n}' folder.")
        shutil.copytree(here, paths.MODELS / n, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".cache"))
        done.append(n)
    if missing := registry.get(engine_id).missing():
        raise ModelError(f"Copied, but the engine is still incomplete: {missing[0]} is missing.")
    return done


def verify(engine_id) -> dict:
    """Open every weight file's header to catch truncated or corrupted downloads. No network."""
    import json
    import struct
    spec, bad = registry.get(engine_id), []
    for rel in spec.files:
        p = paths.MODELS / rel
        if not p.is_file():
            bad.append(f"{rel}: missing")
        elif p.suffix == ".safetensors":
            with open(p, "rb") as f:
                try:
                    n = struct.unpack("<Q", f.read(8))[0]
                    head = json.loads(f.read(n))
                    end = max(v["data_offsets"][1] for k, v in head.items() if k != "__metadata__")
                    if p.stat().st_size != 8 + n + end:
                        bad.append(f"{rel}: wrong size, the download is incomplete")
                except (struct.error, ValueError, KeyError, OverflowError, MemoryError):
                    bad.append(f"{rel}: corrupted header")
        elif p.suffix == ".gguf" and open(p, "rb").read(4) != b"GGUF":
            bad.append(f"{rel}: not a GGUF file")
        elif p.stat().st_size == 0:
            bad.append(f"{rel}: empty")
    return {"engine": engine_id, "ok": not bad, "problems": bad}
