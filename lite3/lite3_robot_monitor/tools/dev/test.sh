#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
cd "$LITE3_ROOT"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
exec python3 -B -m pytest "$@"
