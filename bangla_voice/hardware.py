"""Read-only system inspection. Never changes drivers, packages or settings."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import psutil

from . import paths
from .engines.registry import ENGINES

HEADROOM_MB = 400


def available_mb() -> int:
    return psutil.virtual_memory().available // 2**20


def _out(*cmd):
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=15).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _cpu_name():
    if Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return " ".join(winreg.QueryValueEx(k, "ProcessorNameString")[0].split())
        except OSError:
            pass
    return platform.processor() or platform.machine()


def _cpu_features():
    if Path("/proc/cpuinfo").exists():
        flags = set(Path("/proc/cpuinfo").read_text().split("flags", 1)[-1].split("\n", 1)[0].split())
        return [f for f in ("avx2", "fma", "f16c", "avx512f", "avx512_vnni", "avx512_bf16", "amx_bf16") if f in flags]
    return []


def gpus():
    found = []
    q = _out("nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits")
    for line in q.splitlines():
        part = [x.strip() for x in line.split(",")]
        if len(part) == 3:  # anything else is a message, such as "NVIDIA-SMI has failed because..."
            found.append({"name": part[0], "vram_mb": int(part[1]) if part[1].isdigit() else None, "driver": part[2], "cuda": True})
    if not found and shutil.which("lspci"):
        for line in _out("lspci").splitlines():
            if any(k in line for k in ("VGA", "3D controller", "Display controller")):
                found.append({"name": line.split(": ", 1)[-1], "vram_mb": None, "driver": None, "cuda": False})
    return found


_fingerprint = None


def fingerprint() -> str:
    """Changes when the processor, memory, graphics card or engine software does, so old measurements are not reused."""
    global _fingerprint
    if _fingerprint is None:
        cards = ",".join(g["name"] for g in gpus() if g["cuda"])
        env = paths.env_python("chatterbox").parent.parent
        software = sorted({p.name.removesuffix(".dist-info") for lib in ("Lib", "lib/python3*") for name in ("torch", "llama_cpp_python") for p in env.glob(f"{lib}/site-packages/{name}-*.dist-info")})
        _fingerprint = f"{_cpu_name()}|{psutil.cpu_count(False)}/{psutil.cpu_count()}|{round(psutil.virtual_memory().total / 2**30)} GB|{cards}|{' '.join(software)}"
    return _fingerprint


def diagnose() -> dict:
    vm, sw, disk = psutil.virtual_memory(), psutil.swap_memory(), shutil.disk_usage(paths.ROOT)
    info = {
        "os": f"{platform.system()} {platform.release()}", "arch": platform.machine(), "python": sys.version.split()[0],
        "cpu": {"name": _cpu_name(), "cores": psutil.cpu_count(False), "threads": psutil.cpu_count(), "features": _cpu_features()},
        "ram_mb": {"total": vm.total // 2**20, "available": vm.available // 2**20, "swap_free": sw.free // 2**20},
        "gpus": gpus(), "disk_free_gb": round(disk.free / 1e9, 1),
        "ffmpeg": (_out("ffmpeg", "-version").splitlines() or [""])[0], "microphone": bool(_out("arecord", "-l")) if os.name == "posix" else None,
        "engines": [], "problems": [], "advice": [],
    }
    for e in ENGINES.values():
        missing = e.missing()
        info["engines"].append({"id": e.id, "name": e.name, "installed": not missing, "missing": missing, "ram_mb": e.ram_mb,
                                "enough_ram_now": info["ram_mb"]["available"] >= e.ram_mb - HEADROOM_MB})
    if not info["ffmpeg"]:
        info["problems"].append("FFmpeg is missing. MP3/M4A import and MP3 export will not work.")
    if not any(g["cuda"] for g in info["gpus"]):
        info["advice"].append("No NVIDIA GPU: speech is generated on the CPU. Quality is the same as on a GPU, only slower.")
    need = min((e.ram_mb for e in ENGINES.values() if e.installed), default=0)
    if need and info["ram_mb"]["available"] < need:
        info["advice"].append(f"Only {info['ram_mb']['available']} MB of RAM is free and the smallest engine needs about {need} MB. "
                              "Closing browser tabs and editors will speed generation up a lot.")
    if info["disk_free_gb"] < 5:
        info["problems"].append("Less than 5 GB of disk space is free.")
    if not any(e["installed"] for e in info["engines"]):
        info["problems"].append("No voice engine is installed yet. Run scripts/setup.sh.")
    return info
