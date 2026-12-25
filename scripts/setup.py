"""Set up Bangla Voice Studio inside this folder. Needs Python 3.10+ and, for audio, FFmpeg. Standard library only.

Nothing is installed system-wide: every environment and model stays under this folder, and your
voices go to the library folder shown at the end.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIN = sys.platform == "win32"
INDEXES = ["https://download.pytorch.org/whl/cpu", "https://abetlen.github.io/llama-cpp-python/whl/cpu"]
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


def make_env(name):
    print(f"\n[{name}]")
    if name == "tools":
        if not py(name).exists():
            run(sys.executable, "-m", "venv", ROOT / "envs/tools")
        run(py(name), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", lock("tools"))
        return
    uv = py("tools").with_name("uv.exe" if WIN else "uv")
    if not py(name).exists():
        run(uv, "venv", "-q", "--python", "3.12", ROOT / "envs" / name)
    extra = [x for i in INDEXES for x in ("--extra-index-url", i)] if name != "app" else []
    # unsafe-best-match: the CPU builds live on PyTorch's own index; every version is pinned in the lock file.
    run(uv, "pip", "sync", "-q", "--python", py(name), "--index-strategy", "unsafe-best-match", *extra, lock(name))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--engines", nargs="*", choices=list(MODELS), default=["banglabox", "checker"], help="what to install (default: banglabox checker)")
    p.add_argument("--no-models", action="store_true", help="set up the programs but download no models")
    p.add_argument("--yes", "-y", action="store_true", help="do not ask before downloading models")
    p.add_argument("--shortcut", action="store_true", help="add the studio to your applications menu (Linux)")
    a = p.parse_args()
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is needed.")
    if not shutil.which("ffmpeg"):
        print("FFmpeg is missing. Install it yourself, then run this again:\n  " + ("winget install Gyan.FFmpeg" if WIN else "sudo apt install ffmpeg"))
        return 1
    try:
        for e in ["tools", "app", *dict.fromkeys(ENV_OF[m] for m in a.engines)]:
            make_env(e)
    except subprocess.CalledProcessError as e:
        sys.exit(f"\nSetup stopped: {Path(str(e.cmd[0])).name} failed (see above). Running setup again continues from here.")

    probe = "from bangla_voice import paths; print(paths.data_dir())"
    data = Path(subprocess.run([str(py("app")), "-c", probe], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip())
    data.mkdir(parents=True, exist_ok=True)
    (data / "install.json").write_text(json.dumps({"root": str(ROOT)}), encoding="utf-8")

    if not a.no_models:
        print(f"\nModels to download: {', '.join(a.engines)}. BanglaBox is about 3.5 GB and needs 9 GB of disk with its converted files; the checker is 0.9 GB.")
        if a.yes or input("Download now? [y/N] ").strip().lower() in ("y", "yes"):
            for m in a.engines:
                if subprocess.run([str(py("app")), "-m", "bangla_voice", "models", "install", m], cwd=ROOT).returncode:
                    sys.exit(f"\n{m} was not installed. Run setup again to continue the download.")
                print(f"{m} is ready")
    if a.shortcut and sys.platform.startswith("linux"):
        d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
        d.mkdir(parents=True, exist_ok=True)
        (d / "bangla-voice-studio.desktop").write_text(
            f'[Desktop Entry]\nType=Application\nName=Bangla Voice Studio\nExec="{ROOT / "studio.sh"}"\nIcon={ROOT / "bangla_voice/ui/icon.svg"}\nCategories=AudioVideo;Audio;\n', encoding="utf-8")
    print(f"\nDone. Start the studio with {'studio.cmd' if WIN else './studio.sh'}\nYour voices and audio will be kept in {data}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
