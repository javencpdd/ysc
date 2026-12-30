#!/usr/bin/env python3
"""Validate 30 s warmup + 180 s trials and join both device counters with the WebRTC stats."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean

from counters import measurement, rows

PROFILES = {
    "closed": (),
    "idle": (),
    "original": (),
    "p15": (15,),
    "p5": (5,),
    "p10": (10,),
    "p20": (20,),
    "p30": (30,),
    "idle2": (),
    "two": (15, 15),
    "mixed": (15, 10),
    "idle4": (),
    "four": (15,) * 4,
    "mixed4": (5, 15, 5, 15),
    "hd4": (30,) * 4,
}
IDLE = {1: "idle", 2: "idle2", 4: "idle4"}
COUNTERS = (
    "h103_eth0_tx_mbps",
    "h103_eth0_rx_mbps",
    "h120_eth1_tx_mbps",
    "h120_p2p0_tx_mbps",
    "h103_video_cpu_pct",
    "h103_video_rss_mib",
    "gateway_p95_age_ms",
)


def check(truth, message):
    if not truth:
        raise ValueError(message)


def trials(path):
    active = {}
    for event in rows(path):
        key = (event.get("name"), event.get("i"))
        op = event["event"]
        if op == "prepare":
            active[key] = {"points": []}
        if key not in active:
            continue
        if op == "point":
            active[key]["points"].append(event)
        else:
            active[key][op] = event
        if op == "accepted":
            yield active.pop(key)


def summarize(test, hosts):
    end = test["end"]
    start = test["begin"]
    name = end["name"]
    limits = PROFILES[name]
    expected = {"p" + str(i) for i in limits}
    count = max(len(limits), {"idle2": 2, "idle4": 4}.get(name, 1))
    t0, t1 = end["ts"], end["at"]
    dt = end["dt"]
    check(test["accepted"]["seconds"] == 180 and test["accepted"]["warm"] == 30, "采样周期不匹配")
    check(dt >= 179.9 and dt <= 184 and t0 - test["warm"]["at"] >= 29900, "采样时间不准确")
    check(len(test["points"]) == 18 and end["source"] == "ros2", "采样点缺失或来源变化")
    check(not end["violated"] and not end["errors"] and not end["timeouts"], "视频帧率越界或遥测异常")
    check(not end["overwrites"] and 9.5 <= end["refresh"] <= 10.5, "网关丢帧或推送频率偏离 10 Hz")
    check(count == end["count"], "浏览器数量不符")
    v0, v1 = start["video"], end["video"]
    samples = [start, *test["points"], end]
    for sample in samples:
        v = sample["video"]
        check(v["inputs"] == v["workers"] == int(bool(limits)), "采集或进程数不符")
        check(v["peers"] == v["viewers"] == len(limits) and set(v["branches"]) == expected, "未按档共享")
        check(
            v["source_starts"] == v0["source_starts"] and v["worker_failures"] == v0["worker_failures"],
            "拉流重启或进程失败",
        )
        for fps in set(limits):
            branch = v["branches"]["p" + str(fps)]
            check(
                branch["viewers"] == limits.count(fps) and branch["peak10"] <= 10 * fps + 1,
                "分支帧率或人数超限",
            )
        check(
            sample["gateway"]["viewers"] == count and sample["gateway"]["p95_age_ms"] <= 250, "遥测帧龄超限"
        )
    stop = test["stopped"]
    check(not limits or max(stop["after_ms"], stop["release_ms"]) <= 3000, "媒体未及时关闭")
    check(len(end["avg"]) == len(end["first"]) == len(limits) + int(name == "original"), "观看样本数量不符")
    result = {
        "name": name,
        "i": end["i"],
        "start_ms": t0,
        "seconds": dt,
        "windows": count,
        "inputs": v1["inputs"],
        "encoders": len(expected),
        "receivers": len(end["avg"]),
        "release_ms": stop["release_ms"] if limits else None,
        "idle_confirm_ms": stop["after_ms"],
        "first_max_ms": max(end["first"], default=None),
        "viewer_total_mbps": sum(v["mbps"] for v in end["avg"]),
        "viewer_packet_loss": sum(v["lost"] for v in end["avg"]),
        "viewer_dropped": sum(v["dropped"] for v in end["avg"]),
        "gateway_hz": end["refresh"],
        "gateway_p95_age_ms": end["gateway"]["p95_age_ms"],
        "gateway_p95_encode_ms": end["gateway"]["p95_encode_ms"],
        "gateway_p95_send_ms": end["gateway"]["p95_send_ms"],
        "gateway_max_rolling_p95_ms": max(item["gateway"]["p95_age_ms"] for item in samples),
        "gateway_max_queue": max(q["depth"] for s in samples for q in s["gateway"]["queues"]),
        "timeouts": end["timeouts"],
        "overwrites": end["overwrites"],
        "errors": end["errors"],
    }
    for i, item in enumerate(end["avg"]):
        who = "viewer" + str(i + 1) + "_"
        result[who + "first_ms"] = end["first"][i]
        for k in ("fps", "mbps", "lost", "dropped", "frames", "width", "height"):
            result[who + k] = item[k]
        check(item["visible"] and item["frames"] > 0 and item["mbps"] > 0, "无有效解码样本")
        if limits:
            check(
                (item["width"], item["height"]) == ((640, 360) if limits[i] <= 15 else (1280, 720)),
                "分辨率不符",
            )
    for key in (["source"] + sorted(expected)) if limits else []:
        a, b = [v[key] if key == "source" else v["branches"][key] for v in (v0, v1)]
        result[key + "_peak10"] = b["peak10"]
        result[key + "_fps"] = (b["frames"] - a["frames"]) / dt
        result[key + "_mbps"] = (b["bytes"] - a["bytes"]) * 8 / 1e6 / dt
        result[key + "_drops"] = b.get("gate_drops", 0) - a.get("gate_drops", 0)
        if key != "source":
            check(
                b["frames"] - a["frames"] <= v1["source"]["frames"] - v0["source"]["frames"] + 3,
                "编码器多发帧",
            )
    for label, points in hosts.items():
        result.update(measurement(points, t0, t1, label))
    check(result["h103_video_children_max"] == int(bool(limits)), "媒体子进程数量不符")
    return result


def normalize(records):
    for k, item in records.items():
        base = records.get((IDLE[item["windows"]], k[1]))
        if not base:
            continue
        for counter in COUNTERS:
            item[counter + "_delta"] = item[counter] - base[counter]
        if item["inputs"]:
            check(item["gateway_p95_age_ms_delta"] <= 20, f"{k} 相对同人数空闲 P95 增幅超过 20ms")
    for i in range(3):
        preview, full = records.get(("p15", i)), records.get(("original", i))
        if preview and full:
            saving = 100 * (1 - preview["viewer_total_mbps"] / full["viewer_total_mbps"])
            check(saving > 0, "默认档未降低接收带宽")
            preview["saving_vs_original_pct"] = saving


def write_csv(file, items):
    fields = list(dict.fromkeys(k for row in items for k in row))
    with file.open("w", encoding="utf-8-sig", newline="") as stream:
        out = csv.DictWriter(stream, fields)
        out.writeheader()
        for item in items:
            out.writerow({k: round(v, 4) if type(v) is float else v for k, v in item.items()})


def aggregate(items):
    keys = list(dict.fromkeys(k for x in items for k in x if k not in ("i", "start_ms", "name")))
    result = {"name": items[0]["name"], "trials": len(items)}
    for key in keys:
        group = [x[key] for x in items if x.get(key) is not None]
        if group:
            result[key] = mean(group)
    for key in (
        "first_max_ms",
        "gateway_p95_age_ms",
        "gateway_p95_age_ms_delta",
        "release_ms",
        "idle_confirm_ms",
    ):
        result["worst_" + key] = max((x[key] for x in items if x.get(key) is not None), default=None)
    return result


def run(folders, output, partial):
    records, hashes = {}, {}
    for folder in folders:
        sources = [folder / name for name in ["lab.jsonl", "host103.jsonl", "host120.jsonl"]]
        hosts = {"h103": list(rows(sources[1])), "h120": list(rows(sources[2]))}
        for test in trials(sources[0]):
            key = test["accepted"]["name"], test["accepted"]["i"]
            try:
                check(key not in records, "同轮重复采样")
                records[key] = summarize(test, hosts)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{folder.name} {key}: {exc}") from exc
        hashes.update({str(file): hashlib.sha256(file.read_bytes()).hexdigest() for file in sources})
    missing = sorted({(name, i) for name in PROFILES for i in range(3)} - set(records))
    check(records and (partial or not missing), f"缺少 {len(missing)} 场")
    normalize(records)
    summaries = []
    for name in PROFILES:
        group = [row for (scenario, _), row in records.items() if name == scenario]
        if group:
            summaries.append(aggregate(group))
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "trials.csv", list(records.values()))
    write_csv(output / "summary.csv", summaries)
    info = dict(complete=not missing, accepted=len(records), missing=missing, sha256=hashes)
    (output / "coverage.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"覆盖 {len(records)} / {len(PROFILES) * 3}，其余 {len(missing)}")
    print("场景  次数  接收总 Mbps   视频 CPU %   RSS MiB   P95 ms   P95 增量 ms")
    for row in summaries:
        names = (
            "viewer_total_mbps",
            "h103_video_cpu_pct",
            "h103_video_rss_mib",
            "gateway_p95_age_ms",
            "gateway_p95_age_ms_delta",
        )
        print(
            row["name"].ljust(9),
            row["trials"],
            *(f"{row[key]:10.3f}" if row.get(key) is not None else "         —" for key in names),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--partial", action="store_true", help="Allow a subset for in-progress review")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.folders, args.output, args.partial)
