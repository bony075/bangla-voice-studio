---
name: benchmark
description: "Compare installed Bangla voice engines on the same voice with measured results."
argument-hint: "[voice] [quick|full]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_models, mcp__plugin_bangla-voice_studio__list_voice_profiles, mcp__plugin_bangla-voice_studio__compare_models, mcp__plugin_bangla-voice_studio__benchmark_voice_quality, mcp__plugin_bangla-voice_studio__get_benchmark_status
---

Compare engines for: $ARGUMENTS

1. Choose the voice with `list_voice_profiles` and check with `list_models` which engines are installed.
2. Use `compare_models` for a quick check on one sentence. Use `benchmark_voice_quality` for all sentences only if the user wants the full run; warn that it can take hours on a CPU.
3. Follow it with `get_benchmark_status`.
4. Report the numbers exactly as returned. `cer` is the share of characters a speech recogniser heard differently, and `similarity` is a voice-fingerprint comparison, not a percentage. Neither measures naturalness or accent.
5. Ask the user to listen to the sample files, or to score them in the studio's Quality Benchmark page. Do not name a winner on naturalness yourself: you cannot hear the audio.
