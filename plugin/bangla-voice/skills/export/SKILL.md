---
name: export
description: "Export generated Bangla speech to WAV, MP3 or FLAC."
argument-hint: "[job id] [format] [destination]"
allowed-tools: mcp__plugin_bangla-voice_studio__export_audio, mcp__plugin_bangla-voice_studio__get_generation_status
---

Export: $ARGUMENTS

Call `export_audio`. Use the most recent job in this conversation if none is named, and WAV unless another format is asked for. Set `overwrite` only after the user agrees to replace an existing file. Report the saved path. The file is tagged as AI-generated; leave that tag in place.
