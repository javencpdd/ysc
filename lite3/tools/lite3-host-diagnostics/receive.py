"""Record 120 diagnostics and motion feedback availability on 103."""

import json
import logging
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


LISTEN = ("192.168.1.103", 16666)
PEER = "192.168.1.120"
LOG_DIR = Path("/var/log/lite3-120-diagnostics")
SAMPLE_INTERVAL = 5
MIB = 1024 * 1024


def rotating_log(name, size_mib, backups):
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = RotatingFileHandler(
        LOG_DIR / f"{name}.jsonl", maxBytes=size_mib * MIB,
        backupCount=backups, encoding="utf-8",
    )
    logger.addHandler(handler)
    return logger


def age(timestamp):
    return round(time.monotonic() - timestamp, 1) if timestamp is not None else None


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class MotionFeedback:
    def __init__(self, stream):
        self.last_message = None
        self.thread = threading.Thread(target=self.read, args=(stream,), daemon=True)
        self.thread.start()

    def read(self, stream):
        for _ in stream:
            self.last_message = time.monotonic()


def ping_120():
    try:
        result = subprocess.run(
            ["/usr/bin/ping", "-n", "-I", LISTEN[0], "-c", "1", "-W", "1", PEER],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
        )
        return {0: "reply", 1: "timeout"}.get(result.returncode, "error")
    except subprocess.TimeoutExpired:
        return "error"


def main():
    health_log = rotating_log("health", 2, 3)
    kernel_log = rotating_log("kernel", 4, 4)
    journal = subprocess.Popen(
        ["/usr/bin/journalctl", "--unit", "transfer_ros2.service", "--follow",
         "--lines=0", "--output=cat", "--no-pager", "--grep=qnx2ros received:"],
        stdout=subprocess.PIPE,
    )
    motion = MotionFeedback(journal.stdout)
    last_health = None
    last_health_time = None
    next_sample = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(LISTEN)
            while True:
                now = time.monotonic()
                if now >= next_sample:
                    if journal.poll() is not None:
                        raise RuntimeError("transfer_ros2 journal follower exited")
                    ping = ping_120()
                    health_log.info(json.dumps({
                        "time_103": utc_now(),
                        "ping": ping,
                        "motion_log_age_s": age(motion.last_message),
                        "health_age_s": age(last_health_time),
                        "health_120": last_health,
                    }))
                    next_sample = now + SAMPLE_INTERVAL
                sock.settimeout(max(0.001, next_sample - time.monotonic()))
                try:
                    payload, (address, _) = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                if address != PEER:
                    continue
                try:
                    message = json.loads(payload)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(message, dict):
                    continue
                if message.get("kind") == "health":
                    last_health = message
                    last_health_time = time.monotonic()
                elif message.get("kind") == "kernel":
                    kernel_log.info(json.dumps({"time_103": utc_now(), "kernel_120": message}))
    finally:
        if journal.poll() is None:
            journal.terminate()
        journal.wait()


if __name__ == "__main__":
    main()
