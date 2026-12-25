---
name: voices
description: "List, inspect or delete saved voice profiles."
argument-hint: "[delete NAME]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_voice_profiles
---

Request: $ARGUMENTS

Call `list_voice_profiles` and show each voice's name, recording quality and advice in a short list.

If the user asked to delete one, name it, say that its recordings are deleted for good, and wait for a clear yes before calling `delete_voice_profile` with `confirm: true`.
