---
name: doctor
description: "Diagnose Bangla Voice Studio: hardware, memory, engines, FFmpeg and setup problems."
allowed-tools: mcp__plugin_bangla-voice_studio__diagnose_system, mcp__plugin_bangla-voice_studio__list_models
---

Call `diagnose_system`. Lead with anything under `problems` and how to fix it, then `advice`, then one line on the computer and the installed engines. If everything is fine, say so in one sentence.

If the tools are missing, the studio is not set up: tell the user to run `scripts/setup.sh` in the Bangla Voice Studio folder, then restart Claude Code.
