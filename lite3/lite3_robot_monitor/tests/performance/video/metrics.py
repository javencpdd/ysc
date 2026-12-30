"""Bounded Linux performance sampling. Emit counters only, never capture payloads.

Run in a pipe on either board with --seconds and --interface. Use --stamp on
the laptop end to align timelines without relying on wall clocks on the robot.
"""

import argparse
import glob
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def read(path, cast=int):
    try:
        return cast(Path(path).read_text().strip())
    except (ValueError, OSError):
        return None


def process(pid, children=()):
    try:
        values = Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()
        members = []
        for child in children:
            info = process(child)
            if info:
                members.append(info)
        return dict(
            ticks=int(values[11]) + int(values[12]),
            rss=int(values[21]) * os.sysconf("SC_PAGE_SIZE"),
            start=int(values[19]),
            threads=int(values[17]),
            children=members,
            tree_ticks=int(values[11])
            + int(values[12])
            + int(values[13])
            + int(values[14])
            + sum(ch["ticks"] for ch in members),
            tree_rss=int(values[21]) * os.sysconf("SC_PAGE_SIZE") + sum(ch["rss"] for ch in members),
        )
    except (OSError, IndexError, ValueError):
        return None


def sample(interfaces, processes):
    # Jetson's kernel may omit /proc/<pid>/task/<tid>/children. Collect only
    # numeric parent relations, discarding everything outside this test set.
    children = {pid: [] for pid in processes.values() if pid > 1}
    pairs = subprocess.check_output(["ps", "-e", "-o", "pid=,ppid="], text=True)
    for pair in pairs.splitlines():
        child, parent = map(int, pair.split())
        if parent in children:
            children[parent].append(child)
    devices = sorted(glob.glob("/sys/class/devfreq/*"))
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, amount = line.split(":", 1)
        if name in ("MemTotal", "MemAvailable", "SwapFree"):
            memory[name] = int(amount.split()[0]) * 1024
    cpu = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    network = {}
    for dev in interfaces:
        folder = Path("/sys/class/net", dev, "statistics")
        network[dev] = {
            key: read(folder / key) for key in ("rx_bytes", "tx_bytes", "rx_dropped", "tx_dropped")
        }
    chips = {}
    for device in devices:
        dev = Path(device)
        chips[dev.name] = dict(
            active_ms=read(dev / "device/power/runtime_active_time"),
            load=read(dev / "device/load"),
            frequency=read(dev / "cur_freq"),
        )
    for device in glob.glob("/sys/bus/platform/devices/*.rkvdec-core") + glob.glob(
        "/sys/bus/platform/devices/*.rkvenc-core"
    ):
        dev = Path(device)
        chips[dev.name] = dict(
            active_ms=read(dev / "power/runtime_active_time"),
            status=read(dev / "power/runtime_status", str),
        )
    temps = {
        read(zone + "/type", str): read(zone + "/temp")
        for zone in glob.glob("/sys/class/thermal/thermal_zone*")
    }
    return dict(
        mono_ns=time.monotonic_ns(),
        hz=os.sysconf("SC_CLK_TCK"),
        cpu_total=sum(cpu),
        cpu_idle=sum(cpu[3:5]),
        memory=memory,
        thermal=temps,
        devices=chips,
        net=network,
        processes={name: process(pid, children.get(pid, ())) for name, pid in processes.items()},
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stamp", action="store_true")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--interface", action="append", default=[])
    parser.add_argument("--process", action="append", default=[], help="name=pid")
    args = parser.parse_args()
    if args.stamp:
        for line in sys.stdin:
            if line.startswith("{"):
                print(
                    json.dumps(dict(json.loads(line), at=round(time.time() * 1000)), separators=(",", ":")),
                    flush=True,
                )
        return
    if not 1 <= args.seconds <= 14400 or not 1.0 <= args.interval <= 30:
        parser.error("duration or interval outside test budget")
    procs = {name: int(pid) for name, pid in (item.split("=") for item in args.process)}
    start = time.monotonic()
    for step in range(int(args.seconds / args.interval) + 1):
        time.sleep(max(0, start + step * args.interval - time.monotonic()))
        print(json.dumps(sample(args.interface, procs), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
