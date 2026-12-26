# Known limitations

Honest list of what this project does not do, or has not proven yet.

## Quality

- **No listening test has been done.** The benchmark measures words heard by a speech recogniser, a voice-fingerprint similarity, speed and memory. Naturalness, accent, emotion and "sounds like the person" have no score until someone listens; the Quality Benchmark page collects those ratings. No claim of ElevenLabs-level quality is made.
- Benchmarks so far use two reference voices published with BanglaBox, not the owner's own voice. That may favour BanglaBox. Results on other voices, microphones and accents can differ.
- The speech recogniser used to check output (a Bengali Whisper model) makes its own mistakes, so the error rate is an estimate.
- Some recordings make BanglaBox stumble on the first word of a sentence. One of the two test voices did this often. Maximum Quality mode retries up to three times, but an error can remain; the part is then marked for listening. A new recording may solve it.
- Voice similarity numbers (0 to 1) are not percentages, and 0.7 does not mean "70% the same person".
- The Bangla Chatterbox 888k engine performed badly here (about half the text misheard). It was checked that this is not caused by this app's faster backend or tokenizer. It is kept only for comparison.
- Expressiveness, guidance and similar controls are the models' own controls. Speed and volume in the Audio Editor are plain audio processing. There are no emotion presets because none of the engines offers them as a real control.
- Text normalisation covers numbers, dates, times, money, percentages, ordinals, phone numbers, common abbreviations and about 200 English words. Other English words are read as the model guesses; add them to the dictionary.

## Speed and hardware

- Developed and tested on an Intel i5-8365U laptop (4 cores, 16 GB RAM, no NVIDIA GPU). BanglaBox needs about 3 seconds of computing per second of speech there in Fast mode and about 6 in Balanced; OmniVoice and IndicF5 need 30 to 100 seconds.
- NVIDIA support (CUDA) has never been run on a real card. The package set was resolved for Windows and Linux, and the code was run with a pretend card, which finds data in the wrong place but says nothing about speed or about faults of real cards. If a card fails, the processor takes over. AMD and Intel graphics are not used.
- A thin laptop slows down when hot: this one drops from 3.7 to about 2.1 GHz within seconds, so the same job can take 30% more or less time.
- Fast mode renders with fewer steps and a 5-second reference. Automatic measurements show almost no difference (see BENCHMARK_REPORT.md), but nobody has compared it by ear.
- About 4 GB of free memory is needed while generating. With less, the system swaps and generation becomes very slow.

## Platforms and packaging

- Linux (Ubuntu 24.04, Python 3.12) is tested throughout. On a real Windows computer, only the setup and the window are known to work. Generation with the Windows programs was tested under Wine on Linux, which behaves like Windows in many ways but is not Windows. macOS has no scripts. No installer packages (.deb, .msi, .dmg) are made yet.
- On processors without AVX2 the text model runs in PyTorch, which is several times slower.
- The studio window is a local web page shown in a Chrome or Edge app window, or a normal browser tab.

## Models not included

- **XTTS v2** and the original **ai4bharat/IndicF5** require accepting licence terms on Hugging Face with an account, so they cannot be installed without the user doing that.
- **ZONOS3-Mini** (Apache-2.0, a fast CPU engine with Bengali) was not built: building it needs the Rust toolchain installer and a 1.2 GB download, which were not approved during development.
- Larger models (Higgs Audio, Maya, Orpheus-class, full Zonos) need a GPU to be usable.

## Other

- Generated speech from Chatterbox-family engines carries the Perth watermark. OmniVoice and IndicF5 have no watermark; exported files are still tagged as AI-generated in their metadata, which is easy to strip.
- Consent is a confirmation that the user gives; the program cannot verify it.
- Claude Code itself needs internet and an account. The plugin was checked with Claude Code 2.1.353.
