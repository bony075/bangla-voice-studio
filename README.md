# Bangla Voice Studio

Clone a voice from a short recording and have it read Bangla text in Bangladeshi Bangla. Everything
runs on your own computer: no account, no paid API, no upload of your recordings, and no internet
connection after the models are downloaded.

Three ways to use it:

- **Studio window**: opens on Voice Cloning, with Voice Library, History and Settings beside it. Batch, SRT to Speech, Audio Editor, Quality Benchmark and other pages are under "More tools".
- **Command line**: `./studio.sh tts "আমি ভালো আছি।" --voice "My voice" -o hello.mp3`
- **Claude Code plugin** `bangla-voice`: `/bangla-voice:clone`, `/bangla-voice:tts` and eight more skills, backed by a local MCP server.

The studio and the command line work without Claude Code. Claude Code itself needs an internet connection and an account.

## What to expect

| | |
|---|---|
| Recommended engine | **BanglaBox** (Chatterbox adapted to Bangladeshi Bangla, MIT license) |
| Text heard correctly by a speech recogniser | 99.8% (female) and 99.1% (male) of letters on two test voices (see [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md)) |
| Speed on a 4-core laptop CPU | under 3 seconds of work per second of speech in the default mode (a 1-minute script takes about 3 minutes); Balanced about 6, Maximum Quality longer |
| Memory | about 4 GB while generating |
| GPU | not needed. Setup detects an NVIDIA card (4 GB or more) and installs support for it. The card then makes the sound while the processor works on the text of the next sentences, if that is measured to be faster. This has not been run on a real card yet; if the card fails, the processor takes over |

These figures are automatic measurements. Nobody has listened to the results and scored naturalness or accent yet, so this project makes no claim of ElevenLabs-level quality. The Quality Benchmark page lets you do that listening yourself.

## Set up (Linux)

You need Python 3.10 or newer, FFmpeg (`sudo apt install ffmpeg`) and about 15 GB of free disk space.

```bash
scripts/setup.sh            # programs + BanglaBox, all that voice cloning needs; asks before downloading 3.5 GB
./studio.sh                 # opens the studio window
./studio.sh doctor          # checks hardware, engines and FFmpeg
```

Options: `scripts/setup.sh --engines banglabox omnivoice indicf5 checker`, `--cpu` (ignore an NVIDIA card), `--no-models`, `--yes`, `--shortcut` (adds a menu entry).
Everything is installed inside this folder (`envs/`, `models/`). Your voices and audio are kept in `~/.local/share/bangla-voice-studio`
(set `BANGLA_VOICE_DATA` to use another folder).

## Windows

Double-click **`Start-Windows.cmd`**. The first time, it asks, then installs Python 3.12 and FFmpeg through winget if they are missing, sets up the programs and the BanglaBox model (about 3.5 GB) and puts a "Bangla Voice Studio" icon on the desktop. After that, the same file or the icon opens the studio. If you unpack a newer version into another folder, it takes the models from the old one, so they are not downloaded again.

To update, close the studio and its black window, unpack the new ZIP over the old folder (replace the files) and start the same file again; it fetches only what changed.

The setup finished on one real Windows computer. An earlier version then waited for ever while loading the voice engine. This is fixed, and real speech was made with the Windows programs running under Wine on Linux, but **a complete generation on real Windows has not been confirmed yet**. The processor needs AVX2 for full speed (most since 2013 have it); without it the studio works, only slower. If Windows says it protected your PC, choose More info, then Run anyway.

Windows has its own lock files (`engines/*.win.lock`): the same versions plus the Windows-only `colorama` and `pywin32`, and llama-cpp-python 0.3.36 instead of 0.3.38, whose Windows build runs only on processors with AVX-512.

## Clone a voice

1. Record 6 to 15 seconds of one person speaking Bangla in a quiet room (WAV, MP3, FLAC or M4A, or use the microphone button).
2. On **Voice Cloning**, drop the file, give the voice a name, and tick the box that confirms you own the voice or have the speaker's explicit permission. Without it, no voice is saved.
3. The studio rates the recording (noise, echo, clipping, length) and says what to fix. The original file is never changed.
4. Type Bangla text and press **Generate speech**.

**Automatic** (the default) picks **Fast** or **Balanced** from the measured speed of your computer. Both make each sentence once; Balanced spends about twice the work on rendering. **Maximum Quality** has a speech recogniser listen to every sentence and generates it again, up to three times, when it hears a mistake, then keeps the best take; it is several times slower and needs the speech checker (`scripts/setup.sh --engines banglabox checker`).

The first generation measures your computer for about 15 seconds: how many threads, how many sentences at once, and whether the processor, the graphics card or both together are fastest. The result is kept until the hardware changes; Settings has a button to measure again. Finished sentences can be played while the rest is being made.

Speed depends most on free memory: with less than about 4 GB free, the computer swaps and generation can become ten times slower. Close browser tabs before long jobs.

Numbers, dates, money, percentages, common abbreviations and many English words are written out in Bangla before speaking. Press **See how it will be read** to check, and add names to the pronunciation dictionary in Settings.

## Command line

```text
./studio.sh voices                                   list voices
./studio.sh voice-add "My voice" me.wav --i-have-permission
./studio.sh tts -f script.txt --voice "My voice" -o script.mp3
./studio.sh batch lines.txt --outdir out --voice "My voice"
./studio.sh srt video.srt --voice "My voice" -o voiceover.wav
./studio.sh jobs | resume JOB | export JOB file.flac
./studio.sh models list | install ENGINE | verify ENGINE | import ENGINE FOLDER | remove ENGINE
./studio.sh benchmark --voice "My voice" --engines banglabox omnivoice
```

Ctrl+C stops a long generation. Finished sentences are kept; `resume` continues from there.

## Claude Code plugin

```bash
claude plugin marketplace add /path/to/this/folder/plugin
claude plugin install bangla-voice@bangla-voice-local
```

Then restart Claude Code and try `/bangla-voice:doctor`. Skills: `clone`, `tts`, `voices`, `generate`, `benchmark`, `batch`, `quality`, `export`, `doctor`, `studio`.
The MCP server returns only status and local file paths. Audio and recordings never pass through Claude. It asks you before creating a voice profile and will not create one without your confirmation.
Run `scripts/setup.sh` first; the plugin finds the studio through `~/.local/share/bangla-voice-studio/install.json`. See [plugin/bangla-voice/README.md](plugin/bangla-voice/README.md).

## Engines

| Engine | License | Status |
|---|---|---|
| BanglaBox | MIT | Recommended. Default. |
| Bangla Chatterbox 888k | MIT | Installed for comparison only; more than half of its speech was misheard |
| OmniVoice | weights CC-BY-NC-4.0 (no commercial use) | Works, as accurate as BanglaBox, but 30 to 100 seconds of work per second of speech on a CPU |
| IndicF5 Bangladeshi | MIT model card, but its base model is gated; commercial use unclear | Works, similar accuracy, 30 to 75 seconds of work per second of speech |

All engines run in separate processes, each with its own Python environment and pinned versions (`engines/*.lock`), at pinned model revisions.

## Responsible use

Only clone your own voice or a voice whose owner has explicitly agreed. Audio from the Chatterbox-family engines carries Resemble AI's inaudible Perth watermark, and exported files are tagged "AI-generated speech". Tell listeners when a voice is synthetic.

## More

[TROUBLESHOOTING.md](TROUBLESHOOTING.md) · [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) · [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) · [TEST_REPORT.md](TEST_REPORT.md) · [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
