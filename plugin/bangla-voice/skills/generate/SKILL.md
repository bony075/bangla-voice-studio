---
name: generate
description: "Generate long-form Bangla speech such as an audiobook, script or article from text or a file, with progress, cancel and resume."
argument-hint: "[file path or text]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_voice_profiles, mcp__plugin_bangla-voice_studio__list_models, mcp__plugin_bangla-voice_studio__preview_bangla_text, mcp__plugin_bangla-voice_studio__generate_speech, mcp__plugin_bangla-voice_studio__get_generation_status, mcp__plugin_bangla-voice_studio__resume_generation
---

Generate speech for: $ARGUMENTS

1. If this is a text file path, read the file and use its content unchanged.
2. Choose the voice as in `/bangla-voice:tts`, and an engine from `list_models` only if the user asked for one.
3. Call `preview_bangla_text` and show warnings worth fixing. Do not rewrite the user's script.
4. Call `generate_speech` with a short title, then check `get_generation_status` now and then.
5. If the job failed or was interrupted, report the actual error and offer `resume_generation`; finished parts are kept.
6. When done, give the audio path and length, and say that it is AI-generated.
