"""Set up Bangla Voice Studio inside this folder. Needs Python 3.10+ and, for audio, FFmpeg. Standard library only.

Nothing is installed system-wide: every environment and model stays under this folder, and your
voices go to the library folder shown at the end.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIN = sys.platform == "win32"
TORCH = "https://download.pytorch.org/whl/"
LLAMA = "https://abetlen.github.io/llama-cpp-python/whl/cpu"
READY = ROOT / "envs/.ready"
MODELS = {"banglabox": ["banglabox"], "chatterbox888k": ["chatterbox888k"], "omnivoice": ["omnivoice"], "indicf5": ["indicf5"], "checker": ["checker"]}
ENV_OF = {"banglabox": "chatterbox", "chatterbox888k": "chatterbox", "omnivoice": "omnivoice", "indicf5": "f5", "checker": "analysis"}


def py(env):
    return ROOT / "envs" / env / ("Scripts/python.exe" if WIN else "bin/python")


def run(*cmd, **kw):
    print("  " + " ".join(str(c) for c in cmd)[:160], flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def lock(name):
    # Windows needs a few extra packages (colorama, pywin32), so it has its own lock files with the same versions.
    return ROOT / f"engines/{name}{'.win' if WIN else ''}.lock"


def nvidia():
    """The PyTorch build for this computer's NVIDIA card, as (version, index), or None to use the processor."""
    exe = shutil.which("nvidia-smi") or shutil.which("nvidia-smi", path=r"C:\Windows\System32;C:\Program Files\NVIDIA Corporation\NVSMI")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=compute_cap,memory.total,driver_version", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return torch_build(out)


def torch_build(smi):
    """Pick from nvidia-smi's "compute capability, memory in MB, driver" lines. The first card is the one PyTorch uses."""
    try:
        cap, memory, driver = (float(re.match(r"\s*(\d+(?:\.\d+)?)", x)[1]) for x in smi.splitlines()[0].split(","))
    except (IndexError, ValueError, TypeError):
        return None
    if memory < 3800 or cap < 5 or driver < (528 if WIN else 525):
        return None  # too little memory or too old: the processor is the safe choice
    return ("2.7.1", "cu128") if cap >= 12 else ("2.6.0", "cu126")


def add_gpu(name, build):
    """Replace the processor build of PyTorch. Keeps it only if the card really computes; returns whether it does."""
    version, cuda = build
    print("NVIDIA graphics card found. Installing PyTorch for it (about 3 GB)...")
    wanted = ROOT / f"envs/{name}-gpu.txt"
    text = re.sub(r"(?m)^(torch|torchaudio)==\S+", lambda m: f"{m[1]}=={version}+{cuda}", lock(name).read_text(encoding="utf-8"))
    wanted.write_text(text if version == "2.6.0" else re.sub(r"(?m)^sympy==\S+", "sympy", text), encoding="utf-8")
    uv = py("tools").with_name("uv.exe" if WIN else "uv")
    test = "import torch; x = torch.ones(1, 4, 64, device='cuda'); print(torch.nn.Conv1d(4, 4, 3).cuda()(x).sum().item(), torch.cuda.get_device_name())"
    try:
        run(uv, "pip", "install", "-q", "--python", py(name), "--index-strategy", "unsafe-best-match", "--extra-index-url", TORCH + cuda, "--extra-index-url", LLAMA, "-r", wanted)
        run(py(name), "-c", test)
        return True
    except subprocess.CalledProcessError:
        print("The graphics card cannot be used here. Going back to the processor build.")
        return False


def stamp(engines, build):
    """Identifies what is installed, so an update of this folder sets up again exactly when it has to."""
    names = ["tools", "app", *dict.fromkeys(ENV_OF[m] for m in engines)]
    digest = hashlib.sha256(b"".join(lock(n).read_bytes() for n in names)).hexdigest()[:16]
    return {"locks": digest, "engines": engines, "gpu": build and list(build)}


def reuse_models(old):
    """After an update was unpacked into a new folder: take the models from the old one instead of downloading them again."""
    for src in (Path(old) / "models").glob("*"):
        dst = ROOT / "models" / src.name
        if src.is_dir() and not dst.exists():
            print(f"Using {src.name} from {old}")

            def place(a, b):
                try:
                    os.link(a, b)  # same disk: no copy and no extra space
                except OSError:
                    shutil.copy2(a, b)
            part = dst.with_name(dst.name + ".part")
            shutil.rmtree(part, ignore_errors=True)
            shutil.copytree(src, part, copy_function=place)
            part.rename(dst)


def make_env(name, build=None):
    print(f"\n[{name}]")
    if name == "tools":
        if not py(name).exists():
            run(sys.executable, "-m", "venv", ROOT / "envs/tools")
        run(py(name), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", lock("tools"))
        return
    uv = py("tools").with_name("uv.exe" if WIN else "uv")
    if not py(name).exists():
        run(uv, "venv", "-q", "--python", "3.12", ROOT / "envs" / name)
    extra = [x for i in (TORCH + "cpu", LLAMA) for x in ("--extra-index-url", i)] if name != "app" else []
    # unsafe-best-match: the CPU builds live on PyTorch's own index; every version is pinned in the lock file.
    run(uv, "pip", "sync", "-q", "--python", py(name), "--index-strategy", "unsafe-best-match", *extra, lock(name))
    if name == "chatterbox" and build and not add_gpu(name, build):
        run(uv, "pip", "sync", "-q", "--python", py(name), "--index-strategy", "unsafe-best-match", *extra, lock(name))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--engines", nargs="*", choices=list(MODELS), 
                   help="what to install (default: what was installed before, or banglabox, which is all voice cloning needs; checker adds automatic checking for Maximum Quality)")
    p.add_argument("--no-models", action="store_true", help="set up the programs but download no models")
    p.add_argument("--yes", "-y", action="store_true", help="do not ask before downloading models")
    p.add_argument("--shortcut", action="store_true", help="add the studio to your applications menu (Linux)")
    p.add_argument("--cpu", action="store_true", help="do not use an NVIDIA graphics card")
    p.add_argument("--check", action="store_true", help="only tell, through the exit code, whether this folder is already set up")
    a = p.parse_args()
    try:
        before = json.loads(READY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    if a.check:
        return 0 if before and before.get("locks") == stamp(before["engines"], None)["locks"] else 1
    a.engines = a.engines or before.get("engines") or ["banglabox"] + (["checker"] if py("analysis").exists() else [])
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed.")
    if not shutil.which("ffmpeg"):
        print("FFmpeg is missing. Install it yourself, then run this again:\n  " + ("winget install Gyan.FFmpeg" if WIN else "sudo apt install ffmpeg"))
        return 1
    build = None if a.cpu else nvidia()
    try:
        for e in ["tools", "app", *dict.fromkeys(ENV_OF[m] for m in a.engines)]:
            make_env(e, build)
    except subprocess.CalledProcessError as e:
        sys.exit(f"\nSetup stopped: {Path(str(e.cmd[0])).name} failed (see above). Running setup again continues from here.")

    probe = "from bangla_voice import paths; print(paths.data_dir())"
    data = Path(subprocess.run([str(py("app")), "-c", probe], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip())
    data.mkdir(parents=True, exist_ok=True)
    if not a.no_models:
        try:
            old = json.loads((data / "install.json").read_text(encoding="utf-8"))["root"]
            if Path(old) != ROOT:
                reuse_models(old)
        except (OSError, ValueError, KeyError) as e:
            if not isinstance(e, FileNotFoundError):
                print(f"The models of the earlier copy could not be reused: {e}")
    (data / "install.json").write_text(json.dumps({"root": str(ROOT)}), encoding="utf-8")

    if not a.no_models:
        print(f"\nModels to download: {', '.join(a.engines)}. BanglaBox is about 3.5 GB and needs 9 GB of disk with its converted files; the checker is 0.9 GB. What is already here is kept.")
        if not a.yes and input("Download now? [y/N] ").strip().lower() not in ("y", "yes"):
            a.no_models = True
        else:
            for m in a.engines:
                if subprocess.run([str(py("app")), "-m", "bangla_voice", "models", "install", m], cwd=ROOT).returncode:
                    sys.exit(f"\n{m} was not installed. Run setup again to continue the download.")
                print(f"{m} is ready")
    if a.shortcut and sys.platform.startswith("linux"):
        d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
        d.mkdir(parents=True, exist_ok=True)
        (d / "bangla-voice-studio.desktop").write_text(
            f'[Desktop Entry]\nType=Application\nName=Bangla Voice Studio\nExec="{ROOT / "studio.sh"}"\nIcon={ROOT / "bangla_voice/ui/icon.svg"}\nCategories=AudioVideo;Audio;\n', encoding="utf-8")
    if not a.no_models:
        READY.write_text(json.dumps(stamp(a.engines, build)), encoding="utf-8")
    print(f"\nDone. Start the studio with {'studio.cmd' if WIN else './studio.sh'}\nYour voices and audio will be kept in {data}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
