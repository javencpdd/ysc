"""Summarize read-only Linux counters between locally timestamped browser markers."""

import json
from pathlib import Path
from statistics import mean


def rows(filename):
    with Path(filename).open() as stream:
        for line in stream:
            if line.startswith("{"):
                yield json.loads(line)


def measurement(window, start, end, label):
    points = [point for point in window if start <= point["at"] <= end]
    if len(points) < 2:
        raise ValueError(f"{label} 采样点不足")
    a, b = points[0], points[-1]
    dt = (b["mono_ns"] - a["mono_ns"]) / 1e9
    if dt < 0.92 * (end - start) / 1000 or dt <= 0:
        raise ValueError(f"{label} 设备单调时间覆盖不足")
    gap = max(right["at"] - left["at"] for left, right in zip(points, points[1:]))
    if gap > 10000:
        raise ValueError(f"{label} 缺少连续计数 {gap}ms")
    cpu = 100 * (1 - (b["cpu_idle"] - a["cpu_idle"]) / (b["cpu_total"] - a["cpu_total"]))
    result = {
        "samples": len(points),
        "seconds": dt,
        "max_gap_ms": gap,
        "system_cpu_pct": cpu,
        "min_available_mib": min(p["memory"]["MemAvailable"] for p in points) / 2**20,
        "max_used_mib": max((p["memory"]["MemTotal"] - p["memory"]["MemAvailable"]) for p in points)
        / 2**20,
    }
    for zone in a["thermal"]:
        if zone.startswith("PMIC"):
            continue
        values = [p["thermal"].get(zone) for p in points if p["thermal"].get(zone) is not None]
        if values:
            result[zone + "_max_c"] = max(values) / 1000
    for dev in a["net"]:
        for key in a["net"][dev]:
            diff = b["net"][dev][key] - a["net"][dev][key]
            if diff < 0:
                raise ValueError(f"{label} {dev} 网络计数器已重置")
            if key.endswith("_bytes"):
                result[dev + "_" + key[:-6] + "_mbps"] = diff * 8 / 1e6 / dt
            else:
                result[dev + "_" + key] = diff
    for proc, before in a["processes"].items():
        values = [p["processes"].get(proc) for p in points]
        if not before or any(not v or v["start"] != before["start"] for v in values):
            raise ValueError(f"{label} {proc} 进程退出或更换")
        result[proc + "_cpu_pct"] = (values[-1]["tree_ticks"] - before["tree_ticks"]) / dt / a["hz"] * 100
        rss = [v["tree_rss"] / 2**20 for v in values]
        result[proc + "_rss_mib"] = mean(rss)
        result[proc + "_max_rss_mib"] = max(rss)
        result[proc + "_children_max"] = max(len(v["children"]) for v in values)
    for dev, old in a["devices"].items():
        if not any(s in dev for s in ("dec", "enc", ".vic")):
            continue
        new = b["devices"].get(dev, {})
        if old.get("active_ms") is not None and new.get("active_ms") is not None:
            # runtime_active_time tracks power state, NOT codec utilization.
            result[dev + "_runtime_s"] = (new["active_ms"] - old["active_ms"]) / 1000
        samples = [p["devices"].get(dev, {}).get("load") for p in points]
        if all(v is not None for v in samples):
            result[dev + "_load_raw_max"] = max(samples)
    return {label + "_" + k: v for k, v in result.items()}
