#!/usr/bin/env bash
# Linux setup. Options: scripts/setup.sh --help
exec python3 "$(dirname "$(readlink -f "$0")")/setup.py" "$@"
