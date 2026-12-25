"""Find the installed Bangla Voice Studio and hand over to its MCP server. Standard library only."""
import json
import os
import subprocess
import sys
from pathlib import Path


def locations():
    if os.environ.get("BANGLA_VOICE_ROOT"):
        yield Path(os.environ["BANGLA_VOICE_ROOT"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "BanglaVoiceStudio"
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support/BanglaVoiceStudio"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "bangla-voice-studio"
    try:
        yield Path(json.loads((base / "install.json").read_text(encoding="utf-8"))["root"])
    except (OSError, ValueError, KeyError):
        pass
    yield Path(__file__).resolve().parents[3]  # running from the source folder


for root in locations():
    python = root / "envs/app" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if python.is_file() and (root / "bangla_voice/mcp_server.py").is_file():
        env = {**os.environ, "BANGLA_VOICE_ROOT": str(root), "PYTHONPATH": str(root)}
        args = [str(python), "-m", "bangla_voice", "mcp"]
        if sys.platform == "win32":
            sys.exit(subprocess.call(args, env=env))
        os.execve(str(python), args, env)
sys.exit("Bangla Voice Studio is not installed on this computer. Run scripts/setup.sh in its folder first.")
