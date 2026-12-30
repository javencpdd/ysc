#!/usr/bin/env bash
# A loopback-only lab with synthetic packets and a no-network control transport.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../../tools/dev/env.sh"
cd "$LITE3_ROOT"
export LAB_PORT="${LAB_PORT:-18772}"
mkdir -p out/reports/browser
log=out/reports/browser/simulator.log
test -f out/web/index.html || (cd apps/web && npm run build)
python3 -B -u tools/simulate/console.py --port "$LAB_PORT" --mock-control >"$log" 2>&1 &
simulator=$!
trap 'kill -TERM "$simulator" 2>/dev/null || :; wait "$simulator" || :' EXIT
for _ in {1..100}; do
    if ! kill -0 "$simulator" 2>/dev/null; then
        cat "$log" >&2
        exit 1
    fi
    if grep -q "Uvicorn running on http://127.0.0.1:$LAB_PORT " "$log"; then
        python3 -B tests/contracts/http_lab.py
        node tests/browser/console.mjs | tee out/reports/browser/console.log
        exit 0
    fi
    sleep 0.1
done
cat "$log" >&2
exit 1
