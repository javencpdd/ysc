"""Forward 120 kernel records and health samples to 103 over the wired link."""

import errno
import json
import os
import selectors
import socket
import time
from datetime import datetime, timezone
from pathlib import Path


SOURCE = "192.168.1.120"
DESTINATION = ("192.168.1.103", 16666)
SAMPLE_INTERVAL = 10


def read_value(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def health(boot_id):
    temperature = read_value("/sys/class/thermal/thermal_zone0/temp")
    meminfo = read_value("/proc/meminfo") or ""
    available = next(
        (int(line.split()[1]) for line in meminfo.splitlines() if line.startswith("MemAvailable:")),
        None,
    )
    return {
        "boot_id": boot_id,
        "uptime_s": round(time.clock_gettime(time.CLOCK_BOOTTIME), 1),
        "mem_available_kib": available,
        "load_1m": os.getloadavg()[0],
        "soc_temp_mc": int(temperature) if temperature is not None else None,
        "eth1_carrier": read_value("/sys/class/net/eth1/carrier"),
        "p2p0_operstate": read_value("/sys/class/net/p2p0/operstate"),
    }


def send(sock, kind, **fields):
    packet = {
        "kind": kind,
        "time_120": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        **fields,
    }
    try:
        sock.sendto(json.dumps(packet).encode("ascii"), DESTINATION)
    except OSError as error:
        if error.errno not in {
            errno.EAGAIN, errno.ENOBUFS, errno.ENETUNREACH, errno.ENETDOWN,
            errno.EHOSTUNREACH, errno.EADDRNOTAVAIL,
        }:
            raise


def main():
    boot_id = read_value("/proc/sys/kernel/random/boot_id")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock, selectors.DefaultSelector() as ready:
        sock.bind((SOURCE, 0))
        sock.setblocking(False)
        kmsg = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)
        try:
            os.lseek(kmsg, 0, os.SEEK_END)
            ready.register(kmsg, selectors.EVENT_READ)
            next_sample = time.monotonic()
            while True:
                now = time.monotonic()
                if now >= next_sample:
                    send(sock, "health", **health(boot_id))
                    next_sample = now + SAMPLE_INTERVAL
                if not ready.select(max(0, next_sample - time.monotonic())):
                    continue
                try:
                    record = os.read(kmsg, 16384).decode("utf-8", errors="replace")
                except BlockingIOError:
                    continue
                except OSError as error:
                    if error.errno != errno.EPIPE:
                        raise
                    record = "Kernel ring buffer overrun. Some records were lost."
                send(sock, "kernel", boot_id=boot_id, record=record.rstrip("\n"))
        finally:
            os.close(kmsg)


if __name__ == "__main__":
    main()
