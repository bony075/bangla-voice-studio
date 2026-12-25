"""Where things live. Program files stay in the project; user data goes to the platform's data directory."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("BANGLA_VOICE_ROOT") or Path(__file__).resolve().parent.parent)
MODELS = Path(os.environ.get("BANGLA_VOICE_MODELS") or ROOT / "models")
ENVS = ROOT / "envs"
WORKERS = ROOT / "engines"


def data_dir() -> Path:
    if custom := os.environ.get("BANGLA_VOICE_DATA"):
        base = Path(custom)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "BanglaVoiceStudio"
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support/BanglaVoiceStudio"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "bangla-voice-studio"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base


def env_python(name: str) -> Path:
    return ENVS / name / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
