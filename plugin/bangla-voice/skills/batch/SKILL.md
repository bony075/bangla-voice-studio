---
name: batch
description: "Generate many separate Bangla audio files at once from a list or a text file."
argument-hint: "[file path or lines]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_voice_profiles, mcp__plugin_bangla-voice_studio__generate_batch, mcp__plugin_bangla-voice_studio__get_generation_status, mcp__plugin_bangla-voice_studio__export_audio
---

Make one audio file per item from: $ARGUMENTS

1. If given a file, read it. One non-empty line is one item unless the user says otherwise. Confirm the number of items and the voice.
2. Call `generate_batch`, then follow the batch id with `get_generation_status`.
3. List finished files with their paths, and any failed item with its error.
4. Export to MP3 or another folder with `export_audio` only if asked.
