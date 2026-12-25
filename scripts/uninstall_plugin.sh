#!/usr/bin/env bash
# Remove the bangla-voice plugin and its marketplace from Claude Code. Voices and audio are not touched.
set -u
claude=${CLAUDE_BIN:-$(command -v claude || true)}
[ -n "$claude" ] || { echo "Claude Code's 'claude' command was not found. Set CLAUDE_BIN to its path." >&2; exit 1; }
"$claude" plugin uninstall bangla-voice@bangla-voice-local
"$claude" plugin marketplace remove bangla-voice-local
