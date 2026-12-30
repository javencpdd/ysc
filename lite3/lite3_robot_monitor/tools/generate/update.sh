#!/usr/bin/env bash
# Refresh the checked-in contracts and stage ROS sources. Does not compile for ARM64.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../dev/env.sh"
cd "$LITE3_ROOT"
python3 -B tools/generate/schemas.py
python3 -B tools/generate/openapi.py
python3 -B tools/generate/ros_messages.py
(cd apps/web && npm run types)
python3 -B tools/dev/verify_generated.py
