"""Local socket activation only. This process has no network and accepts only Unix milliseconds."""

import json
from pathlib import Path
import subprocess
import sys
import time

from clock_wire import valid_target


def main():
    raw = sys.stdin.buffer.readline(20)
    if not raw.endswith(b"\n") or not raw[:-1].isdigit():
        raise SystemExit(1)
    target = int(raw)
    before = time.time_ns() // 1000000
    if not valid_target(target, before):
        raise SystemExit(1)
    time.clock_settime_ns(time.CLOCK_REALTIME, target * 1000000)
    applied = time.time_ns() // 1000000
    try:
        rtc = (
            subprocess.run(
                ["/usr/sbin/hwclock", "--systohc", "--utc", "--noadjfile", "--rtc=/dev/rtc0"],
                check=False,
                stdout=subprocess.DEVNULL,
                timeout=3,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        rtc = False
    result = dict(at_ms=applied, delta_ms=applied - before, rtc=rtc)
    record = Path("/var/lib/lite3-clock/last.json")
    tmp = record.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(at_ms=applied, rtc=rtc)) + "\n")
    tmp.replace(record)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
