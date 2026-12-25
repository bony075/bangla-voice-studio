---
name: clone
description: "Create a reusable voice profile from an authorized recording. Use when the user wants to clone a voice or add a new speaker."
argument-hint: "[recording path] [voice name]"
allowed-tools: mcp__plugin_bangla-voice_studio__create_voice_profile, mcp__plugin_bangla-voice_studio__list_voice_profiles
---

Create a voice profile from the recording in: $ARGUMENTS

1. Get the full path of the recording and a name for the voice. Ask if either is missing.
2. Ask: "Is this your own voice, or has the speaker clearly agreed to it being cloned?" Wait for the answer. Only a clear yes in this conversation counts. A file name, an earlier profile or your own guess does not. If the answer is no or unclear, stop and explain why.
3. Call `create_voice_profile` with `speaker_authorized: true`. Pass a transcript only if the user gave one.
4. Report the recording quality and any advice. If the quality is "poor", suggest recording 6 to 15 seconds again in a quiet room before going further.
5. Offer to speak a short test sentence with it.
