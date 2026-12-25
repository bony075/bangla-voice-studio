---
name: quality
description: "Find out why generated Bangla speech or a cloned voice sounds wrong and improve it."
argument-hint: "[job id or voice]"
allowed-tools: mcp__plugin_bangla-voice_studio__list_voice_profiles, mcp__plugin_bangla-voice_studio__get_generation_status, mcp__plugin_bangla-voice_studio__list_models, mcp__plugin_bangla-voice_studio__preview_bangla_text, mcp__plugin_bangla-voice_studio__generate_speech
---

Improve the quality of: $ARGUMENTS

Work from the cause, in this order:

1. Recording: `list_voice_profiles` shows its quality and advice. Noise, echo, music or under 6 seconds of speech limits every engine. A better recording helps more than any setting.
2. Reading: use `preview_bangla_text` for mispronounced words. Names and English words may need an entry in the pronunciation dictionary (studio, Settings).
3. Parts: `get_generation_status` lists parts where the checker heard something else. One part can be redone in the studio.
4. Settings: use `max` mode, a different seed, or a small change to a control from `list_models`. Change one thing at a time.
5. Engine: suggest `/bangla-voice:benchmark` to compare on this voice.

You cannot hear the audio. Ask the user what they hear and do not claim an improvement they have not confirmed.
