#!/bin/bash
set -euo pipefail
root=$(realpath "${1:?release directory}")
shift
export PYTHONPATH="$root/env/common:$root/env/gateway:$root/env/publishd"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
exec /usr/bin/python3 -B -s "$root/bin/preflight.py" "$@"
