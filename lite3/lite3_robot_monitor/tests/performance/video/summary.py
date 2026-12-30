"""Render the V01 comparison next to its CSV data. No hardware or network access."""

import argparse
import csv
import json
from pathlib import Path

LABELS = {
    "closed": "实时监控，无视频",
    "idle": "只打开视频页",
    "original": "直接看 120 原流",
    "p5": "5 FPS",
    "p10": "10 FPS",
    "p15": "15 FPS（默认）",
    "p20": "20 FPS",
    "p30": "30 FPS",
    "idle2": "2 窗口空闲",
    "two": "2 × 15 FPS",
    "mixed": "15 + 10 FPS",
    "idle4": "4 窗口空闲",
    "four": "4 × 15 FPS",
    "mixed4": "2 × 5 + 2 × 15 FPS",
    "hd4": "4 × 30 FPS",
}


def table(folder, file):
    with (folder / file).open(encoding="utf-8-sig", newline="") as stream:
        return [
            {k: v if k == "name" else float(v) if v else None for k, v in row.items()}
            for row in csv.DictReader(stream)
        ]


def fmt(x, digits=2):
    return "—" if x is None else f"{x:.{digits}f}"


def render(folder):
    coverage = json.loads((folder / "coverage.json").read_text())
    summaries = {r["name"]: r for r in table(folder, "summary.csv")}
    trials = table(folder, "trials.csv")
    if len(trials) != coverage["accepted"] or sum(r["trials"] for r in summaries.values()) != len(trials):
        raise ValueError("汇总与逐轮记录不符")
    output = ["# V01 视频性能与链路负载", ""]
    complete = coverage["complete"]
    if complete:
        if set(summaries) != set(LABELS) or any(r["trials"] != 3 for r in summaries.values()):
            raise ValueError("完整报告必须覆盖 15 个场景各 3 次")
        output.append(
            "已验收 45 段稳态窗口。每段预热 30 秒，采样 180 秒。数值取各场次均值，最差值单独列出。"
        )
    else:
        output.append(f"采样中，已完成 {len(trials)} / 45 段。以下为阶段数据，仅供核查。")
    output += [
        "",
        "现场使用同一台工作站上的多个 Chrome 窗口。103 同时运行旧监控和独立测试服务。"
        "原流对照直接从 120 播放，预览由 103 按需拉流、硬件转码后发送。全程只保存计数器和耗时。",
        "",
    ]
    if "original" in summaries and "p15" in summaries:
        direct, preview = summaries["original"], summaries["p15"]
        saving = 100 * (1 - preview["viewer_total_mbps"] / direct["viewer_total_mbps"])
        output += [
            f"单窗口默认档平均接收 **{fmt(preview['viewer_total_mbps'])} Mbps**，"
            f"直接原流为 **{fmt(direct['viewer_total_mbps'])} Mbps**，接收负载减少 **{saving:.1f}%**。"
            f"默认档每 10 分钟约接收 {preview['viewer_total_mbps'] * 75:.1f} MB 视频有效载荷。",
            "",
            f"103 视频进程树平均占用一个逻辑核的 {preview['h103_video_cpu_pct']:.1f}%，"
            f"RSS 为 {preview['h103_video_rss_mib']:.1f} MiB。"
            "降低档位主要节省浏览器端下行带宽。有人观看时 103 仍需接收原流和转码。"
            "若目标是完全释放本项目的媒体资源，请关闭最后一个观看会话。",
            "",
        ]
    output += [
        "## 预览效果与设备负载",
        "",
        "| 场景 | 次数 | 各端解码 FPS | 接收合计 Mbps | 拉流 / 编码 | 103 视频 CPU % | RSS MiB | 最慢首帧 s |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for name, label in LABELS.items():
        if name not in summaries:
            continue
        s = summaries[name]
        fps = " / ".join(fmt(s.get(f"viewer{i}_fps"), 1) for i in range(1, int(s["receivers"]) + 1))
        first = s.get("worst_first_max_ms")
        output.append(
            f"| {label} | {s['trials']:.0f} | {fps or '—'} | {s['viewer_total_mbps']:.3f} | "
            f"{s['inputs']:.0f} / {s['encoders']:.0f} | {s['h103_video_cpu_pct']:.1f} | "
            f"{s['h103_video_rss_mib']:.1f} | {fmt(first / 1000 if first else None)} |"
        )
    output += [
        "",
        "解码 FPS 取浏览器 framesDecoded 差分，接收速率取 bytesReceived 差分。"
        "每端数据仅统计视频有效载荷，不含传输开销。帧率是上限，源帧不足不补帧。"
        "CPU 按单个逻辑核 100% 计，RSS 合并父进程和工作进程，可能重复计算共享页。",
        "",
        "## 链路与遥测",
        "",
        "| 场景 | 120 内网发出增量 Mbps | 103 网口发出增量 Mbps | 120 热点发出增量 Mbps | 推送 Hz | 最差 P95 ms | 同轮最大增幅 ms |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, label in LABELS.items():
        if name not in summaries:
            continue
        s = summaries[name]
        output.append(
            f"| {label} | {fmt(s.get('h120_eth1_tx_mbps_delta'), 3)} | {fmt(s.get('h103_eth0_tx_mbps_delta'), 3)} | "
            f"{fmt(s.get('h120_p2p0_tx_mbps_delta'), 3)} | {s['gateway_hz']:.2f} | "
            f"{s['worst_gateway_p95_age_ms']:.2f} | {fmt(s.get('worst_gateway_p95_age_ms_delta'))} |"
        )
    output += [
        "",
        "网卡增量相对同一轮、同窗口数的空闲样本，包含视频之外的其他网络活动及传输开销。"
        "小幅负数可来自背景流量波动。看预览时，103 发往浏览器的媒体还要经 120 热点转发。"
        "因此各段分别列出，不可相加作为浏览器接收量。",
        "",
        "遥测 P95 从 103 收到最新主样本到网关完成发送，采用设备同一单调时钟。"
        "表中最差值取各段末尾滚动 P95 的最大值。该指标不包含浏览器渲染和相机采集延迟。",
        "",
        "## 复核依据",
        "",
    ]
    video = [r for r in trials if r["inputs"]]
    if video:
        output.append(f"- 主动关闭后媒体进程最长释放时间为 {max(r['release_ms'] for r in video):.0f} ms。")
        peaks = []
        for fps in (5, 10, 15, 20, 30):
            counts = [r[f"p{fps}_peak10"] for r in video if r.get(f"p{fps}_peak10") is not None]
            if counts:
                peaks.append(f"{fps} FPS 档 {max(counts):.0f} 帧")
        output.append("- 发送侧任意 10 秒窗口的最大编码帧数为" + "、".join(peaks) + "。")
    output += [
        "- 设备 CPU、内存、温度、编解码单元通电时间、丢包和队列统计见逐轮记录。"
        "硬件通电时间只能表明单元活跃情况，不能代表利用率。",
        "- [逐轮记录](trials.csv) · [场景统计](summary.csv) · [覆盖与原始数据校验值](coverage.json)",
        "",
    ]
    return "\n".join(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    (args.folder / "summary.md").write_text(render(args.folder), encoding="utf-8")
