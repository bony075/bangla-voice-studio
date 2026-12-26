# bangla-voice plugin for Claude Code

Local Bangla (Bangladeshi Bengali) voice cloning and text to speech inside Claude Code. The plugin is a thin layer: it starts the MCP server of a Bangla Voice Studio installed on the same computer. All speech is generated on that computer.

## Install

1. Set up the studio first: `scripts/setup.sh` in the Bangla Voice Studio folder.
2. In a terminal:

   ```bash
   claude plugin marketplace add /path/to/bangla-voice-studio/plugin
   claude plugin install bangla-voice@bangla-voice-local
   ```

3. Restart Claude Code. `/bangla-voice:doctor` checks that everything is in place.

`scripts/install_plugin.sh` and `scripts/uninstall_plugin.sh` in the studio folder run the same commands.

## Skills

| Skill | Does |
|---|---|
| `/bangla-voice:clone [file] [name]` | Create a voice profile. Asks you to confirm that you own the voice or have permission |
| `/bangla-voice:tts [text]` | Speak text in a saved voice |
| `/bangla-voice:voices` | List or delete voices |
| `/bangla-voice:generate [file]` | Long scripts with progress, cancel and resume |
| `/bangla-voice:batch [file]` | One audio file per line |
| `/bangla-voice:benchmark` | Compare engines on your voice |
| `/bangla-voice:quality` | Find out why something sounds wrong |
| `/bangla-voice:export` | WAV, MP3 or FLAC |
| `/bangla-voice:doctor` | Hardware and setup check |
| `/bangla-voice:studio` | Open the studio window |

## MCP tools

`list_models`, `list_voice_profiles`, `create_voice_profile`, `delete_voice_profile`, `preview_bangla_text`, `generate_speech`, `generate_batch`, `get_generation_status`, `cancel_generation`, `resume_generation`, `export_audio`, `compare_models`, `benchmark_voice_quality`, `get_benchmark_status`, `diagnose_system`, `launch_studio`.

They accept only validated arguments (ids, absolute paths to audio files, export paths inside your home folder) and return status and local file paths. There is no tool that runs commands. Recordings, voice fingerprints and audio are never sent to Claude.

## Troubleshooting

- **"Bangla Voice Studio is not installed on this computer"**: run `scripts/setup.sh`, or set `BANGLA_VOICE_ROOT` to the studio folder.
- **Tools missing in Claude Code**: run `claude plugin list` and `/mcp`; restart Claude Code after installing.
- **Generation is slow**: on a CPU it takes about 3 seconds per second of speech in the default mode. Use `get_generation_status` with `wait_seconds` to follow it.

Claude Code needs an internet connection and an account; the studio itself does not.
