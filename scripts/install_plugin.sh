#!/usr/bin/env bash
# Add this folder's plugin marketplace to Claude Code and install the bangla-voice plugin.
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
claude=${CLAUDE_BIN:-$(command -v claude || true)}
[ -n "$claude" ] || { echo "Claude Code's 'claude' command was not found. Set CLAUDE_BIN to its path." >&2; exit 1; }
[ -x envs/app/bin/python ] || echo "Note: run scripts/setup.sh too, or the plugin's tools will not start." >&2
"$claude" plugin marketplace add "$PWD/plugin"
"$claude" plugin install bangla-voice@bangla-voice-local
echo "Installed. Restart Claude Code, then try /bangla-voice:doctor"
