# Test report

27 December 2026. Ubuntu 24.04, Python 3.12.3, Intel i5-8365U, 16 GB RAM, no NVIDIA GPU, Claude Code 2.1.353.

**Everything listed under "Passed" was run on this computer.** Speech quality by ear, the owner's own voice, NVIDIA GPUs, real Windows and macOS have not been tested.

## Automated tests: 110 passed

Run with `envs/app/bin/python -m pytest tests`. They take under a minute and need no models: a stand-in engine that produces tones, not speech, exercises the application around the model.

| File | Tests | Covers |
|---|---|---|
| `test_text.py` | 34 | Numbers, dates, money, abbreviations, English words, sentence splitting |
| `test_audio.py` | 13 | Recording analysis, trimming, noise reduction, joining, export |
| `test_studio.py` | 36 | Consent, voices, generation, cancel and resume, crashes, engines that hang, falling back to safer settings, the queue, retry rule, subtitles, bad input |
| `test_server.py` | 5 | The studio window's local server |
| `test_tools.py` | 22 | Setup (graphics card choice, reuse of models), sampling maths, working ahead, command line, model checks, benchmark, MCP server over stdio, plugin files |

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

## Passed with a pretend graphics card

There is no NVIDIA card in this computer. Instead, the real model ran with tensors that claim to be on a card, are computed on the processor, and refuse to be mixed with processor tensors, as on a real card. This finds data in the wrong place. It says nothing about speed, or about faults of a real card or its driver.

| Test | Result |
|---|---|
| Sound on the card, text of the next sentences on the processor at the same time | No mixed data in 26,796 operations; the audio is identical to that of the processor alone |
| Both models on the card | No mixed data in 233,854 operations |
| Measuring and choosing the fastest way | Worked |
| Card fails during a generation | The processor finished it, with identical audio |
| Cancel while the next sentences are being prepared | Both threads stopped |
| The same with the Windows programs under Wine | Identical audio, and the same behaviour on failure and cancelling |

## Passed with the Windows programs, under Wine 9 on Linux

Windows Python 3.12, the exact packages of `engines/*.win.lock`, the real BanglaBox model and the studio's own server and queue. Wine is not Windows: it shows how these programs behave together, not that every Windows computer works.

| Test | Result |
|---|---|
| The version from 26 December | Reproduced the fault seen on a real Windows computer: after 55 s both jobs were still "queued", with the engine stuck while loading scipy |
| The fixed version | Both jobs finished: 6.8 s of audio in 30 s (Fast) and 6.6 s in 33 s (Balanced). The speech recogniser heard every letter correctly; voice similarity 0.75 and 0.78 |
| The old fault put back on purpose, with a 20 s limit instead of 120 s | Noticed, engine closed, error shown, queue still working |
| The final version, including the measuring step | 6.8 s of audio in 24 to 28 s (Fast) |
| An old Visual C++ runtime (14.16) in the system folder | llama.cpp crashed before the fix and works after it |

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

- On Windows, the engine waited for ever while loading: a thread was reading its input pipe, and there every other use of that pipe has to wait. Libraries look at standard input when they are loaded. The pipe is now private to that thread.
- The Windows build of llama-cpp-python 0.3.38 contains AVX-512 instructions, which most processors do not have. Windows now uses 0.3.36.
- An unexpected answer from `nvidia-smi` ended the queue, and nothing was generated any more.
- With an NVIDIA card, both models always ran on it, one after the other. The studio now measures whether processor and card together are faster, which is likely with a strong processor and a small card.
- A crash of the engine during a generation ended it. It now continues by itself with safer settings: without the graphics card first, then without the faster libraries.
- A waiting generation only said "Waiting for its turn". It now says what it waits for, and a running one shows the time left.

Earlier:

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
| A real NVIDIA GPU | None in this computer. The code was run with a pretend one (above) |
| Generation on real Windows, and macOS | No such computer available here. The Windows programs were tested under Wine (above) |
