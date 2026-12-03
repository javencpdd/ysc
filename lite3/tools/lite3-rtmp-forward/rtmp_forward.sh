#!/usr/bin/env bash
# Relay the existing H.264 RTSP stream without opening the camera device.
set -uo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 2
source "$script_dir/rtmp-target.sh" || exit 2

source_url=${SOURCE_URL:-rtsp://127.0.0.1:8554/test}
target_url=${RTMP_TARGET_URL:-}
retry_seconds=${RETRY_SECONDS:-5}
max_connect_failures=${MAX_CONNECT_FAILURES:-3}
probe_timeout=${PROBE_TIMEOUT:-5}

if ! upstream=$(rtmp_target_endpoint "$target_url"); then
    echo "Set RTMP_TARGET_URL to rtmp://IPv4[:port]/app/stream in the deployment config." >&2
    exit 2
fi
for value in "$retry_seconds" "$max_connect_failures" "$probe_timeout"; do
    if [[ ! $value =~ ^[1-9][0-9]{0,4}$ ]]; then
        echo "Retry interval, failure limit and connection timeout must be positive integers." >&2
        exit 2
    fi
done
for dependency in gst-launch-1.0 python3 timeout; do
    if ! command -v "$dependency" >/dev/null; then
        printf 'Missing dependency: %s\n' "$dependency" >&2
        exit 2
    fi
done

log() { printf '%s [rtmp-forward] %s\n' "$(date '+%F %T')" "$*"; }
probe_tcp() {
    timeout "$probe_timeout" python3 - "${upstream%:*}" "${upstream##*:}" "$probe_timeout" <<'PY'
import socket
import sys

try:
    with socket.create_connection((sys.argv[1], int(sys.argv[2])), int(sys.argv[3])):
        pass
except OSError:
    sys.exit(1)
PY
}

failures=0
while true; do
    if ! probe_tcp; then
        ((failures += 1))
        log "TCP probe failed for $upstream ($failures/$max_connect_failures)."
        if (( failures >= max_connect_failures )); then
            log "Upstream is unreachable; exit so systemd can retry after its configured delay."
            exit 3
        fi
    else
        failures=0
        log "Starting H.264 relay to $upstream."
        # The journal reports the TCP endpoint and exit status without printing stream URLs.
        gst-launch-1.0 -q -e \
            rtspsrc location="$source_url" protocols=tcp latency=200 ! rtph264depay ! \
            h264parse config-interval=-1 ! flvmux streamable=true ! \
            rtmpsink location="$target_url live=1" 2>&1 |
            sed -u -E 's#(rtmps?|rtsps?)://[^[:space:]"<>]+#<stream-url>#g'
        status=${PIPESTATUS[0]}
        log "GStreamer exited with status $status. Retrying in $retry_seconds seconds."
    fi
    sleep "$retry_seconds"
done
