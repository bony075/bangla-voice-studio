# Development status

Updated 2026-12-21.

## Done and working

| Area | State |
|---|---|
| Engines | BanglaBox (default), Bangla Chatterbox 888k, OmniVoice and IndicF5 Bangladeshi run with real local inference in separate processes |
| CPU speed-up | The Chatterbox text model runs in llama.cpp (F16 GGUF), numerically matching PyTorch; PyTorch fallback kept. Several sentences run at once, the reference prompt is read once, and the decoder uses fewer passes; settings are measured per computer |
| Voice profiles | Create from WAV/MP3/FLAC/M4A or microphone, multiple clips, trimming, noise reduction, transcript, quality rating, edit, delete. Consent required. Originals never changed |
| Text | Bangla normalisation with preview and warnings, pronunciation dictionary, Banglish option |
| Long text | Sentence chunks, progress, cancel, resume after a crash or power cut, redo one part, adjust pauses |
| Maximum Quality mode | Speech recogniser checks each part; weak parts are redone up to 3 times and the best take is kept |
| Batch, SRT | One file per line; subtitles spoken at their own times |
| Export | WAV, MP3, FLAC with an AI-generated tag |
| Studio window | 12 pages, dark and light, narrow screens |
| Command line | All features except the studio's audio editor |
| Claude Code plugin | 10 skills, 16 MCP tools, install and uninstall scripts |
| Model manager | Pinned downloads, resume, verify, import from folder, remove, disk-space check |
| Benchmark | Same sentences and voice for every engine, automatic measures, blind listening scores |

## Not done

| Item | Why |
|---|---|
| Listening test and final model choice by ear | Needs a person. The Quality Benchmark page is ready for it |
| Test with the owner's own voice | Waiting for a recording |
| NVIDIA GPU path | No GPU on the development computer |
| Windows and macOS | `Start-Windows.cmd` and Windows lock files are written and the packages checked, but never run on Windows; nothing for macOS |
| Installer packages (.deb, .msi, .dmg) | Planned after the above is validated |
| ZONOS3-Mini engine | Building it was not approved (needs a Rust installer and a 1.2 GB download) |
| XTTS v2, original IndicF5 | Need licence acceptance on Hugging Face |

## Ideas for next versions

- Run a generation on a real NVIDIA card and on Windows.
- Try ZONOS3-Mini, which may run near real time on this CPU.
