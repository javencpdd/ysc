#!/usr/bin/env bash
# systemd ExecCondition. Exit 1 leaves the relay inactive until the guard retries it.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/rtmp-target.sh"

if ! rtmp_online_mode; then
    echo 'RTMP paused while Lite3 Wi-Fi is outside online mode.'
    exit 1
fi
if ! endpoint=$(rtmp_target_endpoint "${RTMP_TARGET_URL:-}"); then
    echo 'Configure RTMP_TARGET_URL in the site environment file.'
    exit 1
fi
if ! rtmp_probe_tcp "$endpoint"; then
    echo "RTMP waiting for TCP access to $endpoint."
    exit 1
fi
