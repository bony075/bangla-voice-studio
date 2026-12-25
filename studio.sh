#!/usr/bin/env bash
# Open the studio window. Any arguments go to the command line instead, e.g. ./studio.sh doctor
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ -x envs/app/bin/python ] || { echo "Run scripts/setup.sh first." >&2; exit 1; }
export PYTHONPATH=$PWD
exec envs/app/bin/python -m bangla_voice "${@:-studio}"
