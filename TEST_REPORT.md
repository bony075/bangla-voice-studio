# Test report

21 December 2026. Ubuntu 24.04, Python 3.12.3, Intel i5-8365U, 16 GB RAM, no NVIDIA GPU, Claude Code 2.1.353.

**Everything listed under "Passed" was run on this computer.** Speech quality by ear, the owner's own voice, NVIDIA GPUs, Windows and macOS have not been tested.

## Automated tests: 92 passed

Run with `envs/app/bin/python -m pytest tests`. They take under a minute and need no models: a stand-in engine that produces tones, not speech, exercises the application around the model.

| File | Tests | Covers |
|---|---|---|
| `test_text.py` | 34 | Numbers, dates, money, abbreviations, English words, sentence splitting |
| `test_audio.py` | 13 | Recording analysis, trimming, noise reduction, joining, export |
| `test_studio.py` | 20 | Consent, voices, generation, cancel and resume, crashes, retry rule, subtitles, bad input |
| `test_server.py` | 5 | The studio window's local server |
| `test_tools.py` | 20 | Setup (graphics card choice, reuse of models), sampling maths, command line, model checks, benchmark, MCP server over stdio, plugin files |

## Passed with the real models

| Test | Result |
|---|---|
| Real speech from all four engines | Worked; figures in [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) |
| Generation with the network cut off (`unshare -rn`) | 6.0 s of audio in 87 s, including loading and checking |
| Cancel a 9-sentence script | Stopped in 6.4 s; the finished part was kept |
| Force-quit (`kill -9`) during generation | Shown as interrupted when reopened; no helper process stayed behind |
| Resume after both | Finished; parts already checked were not made again |
| Long script, Maximum Quality | 31.3 s of audio in 432 s; 7 of 9 sentences heard perfectly |
| Voice made from two clips | One sentence, heard perfectly |
| Export to WAV, FLAC and MP3 | Correct length and "AI-generated speech" tag in all three |
| Setup in a clean copy of the project, without models | Finished; doctor correctly listed the missing models |
| Studio window | All 12 pages viewed in dark, some also in light and narrow layouts; no console errors |

## Passed with Claude Code

| Test | Result |
|---|---|
| `claude plugin validate --strict` | No errors or warnings |
| Install and uninstall, in a throwaway configuration | Both worked |
| `/bangla-voice:doctor` in a real session | Server connected, correct report |
| `/bangla-voice:tts` in a real session | Real speech made through the plugin: 2.7 s of audio in 37 s |
| Unsafe requests to the MCP server | Refused: no consent, unknown voice or engine, bad ids, relative or system paths, export to a hidden folder |
| Privacy | Transcripts of recordings are not returned to Claude |

The other eight skills were checked for valid files and tool names, but not each run in a live session.

## Problems found and fixed in the last round

- Maximum Quality accepted sentences with up to 12% of letters wrong. It now retries above 2% and makes up to four takes.
- The plugin returned the transcript of the reference recording to Claude. It no longer does.
- Reinstalling IndicF5 would have downloaded 5.4 GB again after conversion.
- The memory figures shown for each engine were lower than measured.

## Not tested

| Item | Why |
|---|---|
| Naturalness, accent, likeness by ear | Needs a person |
| The owner's own voice | No recording yet |
| Model downloads through the finished installer, from zero | The models here were downloaded during development |
| NVIDIA GPU | None in this computer |
| Windows (`Start-Windows.cmd`, `setup.ps1`) and macOS | No such computer available. For Windows, every pinned package version was confirmed to exist (dry-run install for Windows, Python 3.12, of all six environments) |
