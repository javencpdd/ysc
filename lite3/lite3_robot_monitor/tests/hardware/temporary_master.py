#!/usr/bin/env python3
"""A test-only ROS1 master. Localhost and an ephemeral port, no messages or device writes."""

import argparse
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from rosmaster.master import Master


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    if os.environ.get("ROS_IP") != "127.0.0.1" or os.environ.get("ROS_HOSTNAME"):
        raise SystemExit("只允许回环环境")
    args.work.mkdir(mode=0o700, exist_ok=False)
    master = Master(port=0)
    master.start()
    try:
        address = urlsplit(master.uri)
        if address.hostname not in ("127.0.0.1", "localhost") or address.port in (0, 11311, None):
            raise RuntimeError("Master 未监听回环临时端口")
        profile = args.work / "ros1.env"
        profile.write_text("ROS_IP=127.0.0.1\nROS_MASTER_URI=" + master.uri + "\n")
        print(json.dumps(dict(master=master.uri, status="ready")), flush=True)
        deadline = time.monotonic() + 900
        while not (args.work / "stop").exists() and time.monotonic() < deadline:
            time.sleep(0.2)
    finally:
        master.stop()


if __name__ == "__main__":
    main()
