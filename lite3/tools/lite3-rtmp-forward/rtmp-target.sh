#!/usr/bin/env bash
# Both services use the same numeric TCP endpoint.

rtmp_ipv4_endpoint() {
    local endpoint=$1 ip port octet
    local -a octets
    [[ $endpoint =~ ^(([0-9]{1,3}\.){3}[0-9]{1,3}):([1-9][0-9]{0,4})$ ]] || return 1
    ip=${BASH_REMATCH[1]} port=${BASH_REMATCH[3]}
    (( port <= 65535 )) || return 1
    IFS=. read -r -a octets <<< "$ip"
    for octet in "${octets[@]}"; do
        [[ $octet =~ ^(0|[1-9][0-9]{0,2})$ ]] && (( octet <= 255 )) || return 1
    done
    printf '%s:%s\n' "$ip" "$port"
}

rtmp_target_endpoint() {
    local url=$1 authority
    [[ $url =~ ^rtmp://([^/[:space:]]+)/[^[:space:]]+$ ]] || return 1
    authority=${BASH_REMATCH[1]}
    [[ $authority == *:* ]] || authority+=:1935
    rtmp_ipv4_endpoint "$authority"
}

rtmp_online_mode() {
    local mode
    IFS= read -r mode 2>/dev/null < "${LITE3_WIFI_MODE_FILE:-/var/lib/lite3-wifi/mode}" &&
        [[ $mode == online ]]
}

rtmp_probe_tcp() {
    local endpoint=$1 probe_timeout=${PROBE_TIMEOUT:-5}
    [[ $probe_timeout =~ ^[1-9][0-9]{0,4}$ ]] || return 1
    timeout "$probe_timeout" python3 - "${endpoint%:*}" "${endpoint##*:}" "$probe_timeout" <<'PY'
import socket
import sys

try:
    with socket.create_connection((sys.argv[1], int(sys.argv[2])), int(sys.argv[3])):
        pass
except OSError:
    sys.exit(1)
PY
}
