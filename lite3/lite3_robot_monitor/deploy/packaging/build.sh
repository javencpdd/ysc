#!/bin/bash
# Offline release build. Prepare the pinned dependencies and native ROS runtime first.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../../tools/dev/env.sh"
cd "$LITE3_ROOT"
build=${1:?version id required}
if [[ ! "$build" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{1,63}$ || -e "out/release/$build" || -e "out/release/$build.tar.gz" ]]; then
    echo "版本号不合法或已存在" >&2
    exit 2
fi
test -f out/ros/runtime-arm64.tgz || { echo '请先构建并导出两版 ROS 运行时' >&2; exit 2; }
python3 -B -m deploy.packaging.fetch --offline
python3 -B tools/dev/verify_generated.py
python3 -B tools/dev/verify_layout.py
python3 -B tools/generate/ros_messages.py
tools/dev/test.sh -q
(cd apps/web && npm test && npm run build)
python3 -B deploy/packaging/build_wheels.py
python3 -B -m deploy.packaging.build "$build"
(cd out/release && sha256sum -c "$build.tar.gz.sha256")
python3 -B -m tools.dev.verify_bundle "$build"
