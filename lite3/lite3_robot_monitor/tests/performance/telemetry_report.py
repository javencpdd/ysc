"""Summarize verified live telemetry windows alongside 103 process counters."""

import argparse
import csv
from pathlib import Path

from tests.performance.video.counters import measurement, rows


def summarize(path, counters):
    events = list(rows(path))
    if not events or events[-1]["event"] != "pass":
        raise ValueError(f"{path} 缺少通过标记")
    result = events[-1]
    (begin,) = [e for e in events if e["event"] == "begin"]
    (end,) = [e for e in events if e["event"] == "end"]
    viewers = end["viewers"]
    if any((e["case"], e["viewers"]) != (result["case"], result["viewers"]) for e in (begin, end)):
        raise ValueError(f"{path} 前后场景不符")
    if len(end["clients"]) != viewers or any(end["errors"].values()):
        raise ValueError(f"{path} 连接数或错误数不符")
    # The end record is emitted after WS shutdown. Use the measured steady duration.
    start = int(begin["at"] * 1000)
    stop = start + round(end["seconds"] * 1000)
    source = begin["source"]
    host = [p for p in counters if start <= p["at"] <= stop]
    if result["case"] == "fallback":
        # The bridges are deliberately stopped, so their previous PIDs are out of scope.
        host = [
            dict(p, processes={k: v for k, v in p["processes"].items() if not k.endswith("-bridge")})
            for p in host
        ]
    devices = measurement(host, start, stop, "h103")
    clients = end["clients"]
    gateway = end["gateway"]
    return dict(
        build=result["build"],
        case=result["case"],
        source=source,
        viewers=viewers,
        seconds=end["seconds"],
        hz=end["refresh_hz"],
        frames=sum(c["frames"] for c in clients),
        incomplete=sum(c["missing"] + c["incomplete"] for c in clients),
        worst_interval_p95_ms=max((c["interval_p95_ms"] for c in clients), default=None),
        max_gap_ms=max((c["max_gap_ms"] for c in clients), default=None),
        **{k: gateway[k] if viewers else None for k in ("p95_age_ms", "p95_send_ms", "p95_encode_ms")},
        **end["errors"],
        **{k: round(v, 3) for k, v in devices.items()},
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", type=Path, required=True, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("logs", nargs="+", type=Path)
    args = parser.parse_args()
    counters = sorted((p for path in args.host for p in rows(path)), key=lambda p: p["at"])
    data = [summarize(path, counters) for path in args.logs]
    if len({r["build"] for r in data}) != 1:
        raise ValueError("不可混合不同版本的采样窗口")
    with args.output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in data for k in r)))
        writer.writeheader()
        writer.writerows(data)
    for r in data:
        print(r["case"], r["viewers"], r["frames"], r["hz"], r["p95_age_ms"], r["worst_interval_p95_ms"])


if __name__ == "__main__":
    main()
