#!/usr/bin/env bash
# Inspect the configured IPv4 RTMP upstream and restart the selected relay on sustained failure.
set -euo pipefail

if (( $# < 1 || $# > 2 )); then
  echo "Usage: rtmp-conn-guard.sh relay.service [upstream_ipv4:port]" >&2
  exit 2
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/rtmp-target.sh"
SERVICE=$1
STATE_DIR=${STATE_DIR:-/var/lib/rtmp-conn-guard}
LOG_FILE=${LOG_FILE:-/var/log/rtmp-conn-guard.log}
CWND_ZOMBIE=${CWND_ZOMBIE:-3}
SENDQ_MIN=${SENDQ_MIN:-65536}
RETRANS_MAX=${RETRANS_MAX:-20}
BAD_LIMIT=${BAD_LIMIT:-3}
COOLDOWN=${COOLDOWN:-300}

if [[ ! $SERVICE =~ ^[[:alnum:]_][[:alnum:]_.-]*\.service$ ]]; then
  echo "Expected a systemd service name." >&2
  exit 2
fi
for value in "$CWND_ZOMBIE" "$SENDQ_MIN" "$RETRANS_MAX" "$BAD_LIMIT" "$COOLDOWN"; do
  [[ $value =~ ^[1-9][0-9]{0,8}$ ]] || exit 2
done

umask 077
mkdir -p -- "$STATE_DIR"
bad_file="$STATE_DIR/${SERVICE//./_}.badcount"
cooldown_file="$STATE_DIR/${SERVICE//./_}.cooldown"

read_counter() {
  local counter=0
  if [[ -r $1 ]]; then read -r counter < "$1" || true; fi
  if [[ $counter =~ ^(0|[1-9][0-9]{0,11})$ ]]; then
    printf '%s\n' "$counter"
  else
    printf '0\n'
  fi
}

now=$(date +%s)
state=$(systemctl show -p ActiveState --value "$SERVICE")
if ! rtmp_online_mode; then
  printf '0\n' > "$bad_file"
  case "$state" in
    active|activating|reloading) systemctl stop --no-block "$SERVICE" ;;
  esac
  exit 0
fi

if (( $# == 2 )); then
  UPSTREAM=$(rtmp_ipv4_endpoint "$2") || exit 2
elif ! UPSTREAM=$(rtmp_target_endpoint "${RTMP_TARGET_URL:-}"); then
  echo "Set RTMP_TARGET_URL in the relay configuration or specify the IPv4 endpoint." >&2
  exit 2
fi

# An offline or unreachable relay should remain idle. A skipped/failed
# activation is retried only when external TCP has become reachable.
case "$state" in
  inactive|failed)
    printf '0\n' > "$bad_file"
    if [[ $state == failed && $(systemctl show -p ExecMainStatus --value "$SERVICE") == 2 ]]; then
      exit 0
    fi
    if systemctl is-enabled --quiet "$SERVICE" && rtmp_probe_tcp "$UPSTREAM"; then
      systemctl start --no-block "$SERVICE"
    fi
    exit 0
    ;;
  active) ;;
  *) exit 0 ;;
esac

last=$(read_counter "$cooldown_file")
if (( now - last < COOLDOWN )); then exit 0; fi

# ss can write TCP stats on a continuation line. Compare the exact peer field.
if ! sockets=$(ss -H -4 -tni); then
  echo "Could not inspect RTMP connections via ss." >&2
  exit 1
fi
records=$(awk -v peer="$UPSTREAM" '
  /^[[:space:]]/ { if (record != "") record = record " " $0; next }
  { if (record != "") print record; record = "" }
  $1 == "ESTAB" && $5 == peer { record = $0 }
  END { if (record != "") print record }
' <<< "$sockets")

bad=0
if [[ -z $records ]]; then
  bad=1
else
  while IFS= read -r record; do
    read -r _ _ sendq _ <<< "$record"
    if [[ $record =~ cwnd:([0-9]+) ]] &&
       (( 10#${BASH_REMATCH[1]} <= CWND_ZOMBIE && 10#$sendq > SENDQ_MIN )); then
      bad=1
    fi
    if [[ $record =~ retrans:([0-9]+) ]] && (( 10#${BASH_REMATCH[1]} >= RETRANS_MAX )); then
      bad=1
    fi
  done <<< "$records"
fi

if (( ! bad )); then
  printf '0\n' > "$bad_file"
  exit 0
fi

count=$(read_counter "$bad_file")
((count+=1))
printf '%s\n' "$count" > "$bad_file"
printf '%s [conn-guard] suspicious %s upstream (%s/%s)\n' \
  "$(date '+%F %T')" "$SERVICE" "$count" "$BAD_LIMIT" >> "$LOG_FILE"
if (( count >= BAD_LIMIT )); then
  printf '%s [conn-guard] restarting %s\n' "$(date '+%F %T')" "$SERVICE" >> "$LOG_FILE"
  # Apply the cooldown even if systemctl fails to reduce restart churn.
  printf '%s\n' "$now" > "$cooldown_file"
  printf '0\n' > "$bad_file"
  systemctl restart "$SERVICE" >> "$LOG_FILE" 2>&1
fi
