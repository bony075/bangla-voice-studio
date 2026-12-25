#!/usr/bin/env bash
# Remove environments and models. Voices and generated audio are kept unless --with-my-voices is given.
set -eu
cd "$(dirname "$(readlink -f "$0")")/.."
[ -d bangla_voice ] && [ -d engines ] || { echo "Not a Bangla Voice Studio folder." >&2; exit 1; }
lib="${BANGLA_VOICE_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/bangla-voice-studio}"
echo "This deletes: $PWD/envs, $PWD/models"
[ "${1:-}" = "--with-my-voices" ] && echo "and ALL saved voices and audio in: $lib"
read -rp "Type yes to continue: " ok
[ "$ok" = yes ] || exit 1
rm -rf envs models
rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/applications/bangla-voice-studio.desktop"
if [ "${1:-}" = "--with-my-voices" ]; then
  [ -f "$lib/install.json" ] && rm -rf "$lib" || echo "$lib does not look like a studio library; left alone." >&2
else
  rm -f "$lib/install.json"
fi
echo "Done."
