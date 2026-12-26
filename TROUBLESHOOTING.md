# Troubleshooting

Start with `./studio.sh doctor`. It checks memory, disk, FFmpeg, the microphone and every engine, and prints what to do.
Logs are in the library folder (`~/.local/share/bangla-voice-studio/logs/`, on Windows `%LOCALAPPDATA%\BanglaVoiceStudio\logs\`): one file per engine (for example `banglabox.log`), installs (`install_*.log`) and the studio (`studio.log`).

## Setup

| Problem | Fix |
|---|---|
| `FFmpeg is missing` | `sudo apt install ffmpeg`, then run setup again |
| A download stops halfway | Run `scripts/setup.sh` again; downloads resume where they stopped |
| `Not enough disk space` | BanglaBox needs about 9 GB while installing. Free space or remove an engine in Model Manager |
| `Run scripts/setup.sh first` | The environments are missing; run setup |
| A model fails `models verify` | `./studio.sh models remove ENGINE`, then `./studio.sh models install ENGINE` |
| No internet on this computer | Copy the `models/<name>` folders from another computer and run `./studio.sh models import ENGINE /path/to/folder` |

## Generation

| Problem | Fix |
|---|---|
| Very slow, or the computer freezes | The engine needs about 4 GB of free memory. Close browser tabs and other large programs. `doctor` shows free memory. If other programs were busy during the first generation, press "Measure speed again" in Settings |
| `The engine ran out of memory` / `stopped unexpectedly` | Same as above. Generation can be resumed; finished sentences are kept |
| `Getting the voice engine ready` for a long time | The first start on a computer can take a minute or two. An engine that does nothing at all for two minutes is closed, and the page says so |
| `The voice engine stopped responding` | Press Resume. If it happens again, the end of `banglabox.log` shows where it stopped |
| Settings says the graphics card is "not used" | The reason stands behind it. "Support for it is not installed": run setup again, with a current NVIDIA driver. "The processor was faster": nothing is wrong. Anything else is the card's own error message; the processor does the work instead. "Measure speed again" tries the card once more |
| Settings says "compatibility mode" | The fast library crashed or hung here, so PyTorch does all the work, more slowly. "Measure speed again" tries the fast one once more |
| Words missing or mispronounced | Use Maximum Quality. Check **See how it will be read**. Add the word to the pronunciation dictionary. Try another seed |
| The voice does not sound like the person | Use 6 to 15 seconds of clean speech without music, echo or other voices. Add a second clip of the same person. Recording quality matters more than any setting |
| Long pauses or cut-off endings | Regenerate that sentence in the job view; adjust pauses there |
| `This engine needs the words spoken in the reference` | OmniVoice and IndicF5 need a transcript. Press **Write it down for me** in Voice Library, or type it |
| `another Bangla Voice Studio window is using the voice engine` | Only one window (or Claude Code) can hold the model in memory. The job starts when the other one finishes or is closed; on Windows, close its black window |

## Studio window

| Problem | Fix |
|---|---|
| "Open the studio from its launcher" | The page needs the session key from the launcher. Start `./studio.sh` again |
| No window opens | Open the address printed in the terminal in any browser on this computer |
| The microphone does not work | Allow microphone access in the browser; check `doctor` |

## Claude Code plugin

| Problem | Fix |
|---|---|
| `Bangla Voice Studio is not installed on this computer` | Run `scripts/setup.sh` (it writes `install.json` in the library folder that the plugin reads), or set `BANGLA_VOICE_ROOT` |
| Skills exist but tools are missing | Restart Claude Code. Check `/mcp` for the `plugin:bangla-voice:studio` server and its error |
| Claude Code cannot be reached | Claude Code needs internet and an account. The studio and `./studio.sh` keep working offline |
