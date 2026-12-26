---
name: tts
description: "Speak Bangla text in a saved voice. Use when the user gives text to read aloud or asks for a voiceover."
argument-hint: "[text]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_voice_profiles, mcp__plugin_bangla-voice_studio__preview_bangla_text, mcp__plugin_bangla-voice_studio__generate_speech, mcp__plugin_bangla-voice_studio__get_generation_status
---

Speak this text: $ARGUMENTS

1. Pick the voice with `list_voice_profiles`. If there is exactly one, use it. If there are several and the user named none, ask. If there are none, point to `/bangla-voice:clone`.
2. Use the user's text as written. If it has numbers, abbreviations or English words, call `preview_bangla_text` and mention any warning that changes how a word is read.
3. Call `generate_speech` in the default `auto` mode, which picks `fast` or `balanced` for this computer. Use `max` only when the user asks for the best quality (it checks every part and is several times slower).
4. Poll `get_generation_status` with `wait_seconds: 45`. Generation on a CPU takes many times longer than the audio itself; tell the user it is running rather than going silent.
5. Give the local audio path, say that the voice is AI-generated, and name any part listed under `parts_to_listen_to`.
