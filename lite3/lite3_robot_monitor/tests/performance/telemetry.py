#!/usr/bin/env python3
"""On-site performance checks via one authenticated TLS client. No values or credentials logged.

Run with python3 -m tests.performance.telemetry from the source root. Requires the installed
build ID and the public certificate from that installation. Uses only the console's supported
source and status-publisher switches. All control requests are reads.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import math
import ssl
import threading
import time

from websockets.sync.client import connect

from tests.hardware.console_check import (
    ACCESS,
    ORIGIN,
    Console,
    check,
    check_control,
    log,
    main_data,
    supplements,
    wait,
)


def percentile(samples, q=0.95):
    return round(sorted(samples)[max(0, math.ceil(len(samples) * q) - 1)], 3) if samples else None


class Receiver:
    def __init__(self, source, supplemental):
        self.source = source
        self.status = supplemental
        self.instance = None
        self.seq = self.count = self.missing = self.wrong = 0
        self.age = []
        self.times = []

    def frame(self, data, arrived, record=True):
        instance = (data["instance_id"], data["source_epoch"])
        if self.instance is None:
            self.instance = instance
        check(instance == self.instance and data["seq"] > self.seq, "代次变化或收到旧帧")
        self.seq = data["seq"]
        if not record:
            return
        self.times.append(arrived)
        self.count += 1
        if not main_data(data, self.source):
            self.missing += 1
        if not supplements(data, self.status):
            self.wrong += 1
        if data["source"]["age_ms"] is not None:
            self.age.append(data["source"]["age_ms"])

    def listen(self, ws, mark, duration, done):
        while not done.is_set():
            message = ws.recv(timeout=3)
            now = time.monotonic()
            if mark and now >= mark[0] + duration:
                return
            self.frame(json.loads(message), now, bool(mark) and now >= mark[0])

    def report(self):
        gaps = [1000 * (b - a) for a, b in zip(self.times, self.times[1:])]
        return dict(
            frames=self.count,
            missing=self.missing,
            incomplete=self.wrong,
            interval_p95_ms=percentile(gaps),
            max_gap_ms=max(gaps, default=0),
            age_p95_ms=percentile(self.age),
        )


def open_channel(app):
    # Use the cookie jar of this test's own login, for this exact origin only.
    request = app.api.build_request("GET", "snapshot")
    return connect(
        ORIGIN.replace("https:", "wss:") + "/ws/v2/state",
        origin=ORIGIN,
        ssl=ssl.create_default_context(cafile=str(ACCESS / "tls.crt")),
        additional_headers={"Cookie": request.headers["cookie"]},
        close_timeout=2,
        open_timeout=5,
        max_size=262144,
    )


def point(app, viewers, receivers, source):
    data = app.read("diagnostics")
    g = data["gateway"]
    capture = data["services"]["capture"].get("metrics", {})
    check(g["viewers"] == viewers, "观看人数发生变化")
    check(capture.get("receivers") == receivers, "按需采集数量不符")
    check(data["source"]["active"] == source, "生效来源变化")
    check(not data["services"]["video"]["metrics"].get("inputs"), "基线期间出现视频输入")
    check(all(q["depth"] <= 1 for q in g["queues"]), "队列发生积压")
    return dict(
        gateway=g,
        topics={k: v["topics"] for k, v in data["inputs"].items()},
        capture=capture,
        publishers=data["services"]["publishd"]["metrics"],
        bridges={k: v["state"] for k, v in data["services"].items() if k.endswith("-bridge")},
    )


def prepare(app, case):
    if case == "fallback":
        log("ready_for_bridge_stop")
        wait(lambda: app.active("sniff", True, "ros2"), "未自动回退", 80)
    elif case == "sniff":
        app.set_preferred("sniff")
    elif case in ("ros2", "dual"):
        versions = ("ros1", "ros2") if case == "dual" else ("ros2",)
        for version in versions:
            app.switch(version, True)

        def ready():
            current = app.read("publishers")
            for version in versions:
                check(current[version]["state"] != "error", current[version]["detail"])
            return all(current[v]["state"] == "running" and current[v]["sent"] >= 5 for v in versions)

        wait(ready, "发布未就绪", 45)
    source = "sniff" if case in ("sniff", "fallback") else "ros2"
    wait(lambda: app.active(source, case != "idle"), "测量前主数据或状态不完整")
    wait(lambda: app.feeds(int(case != "idle")), "测量前采集数量不符")
    return source


def measure(app, case, viewers, warm, seconds):
    source = prepare(app, case)
    count = int(case != "idle")
    reports = []
    mark = []
    done = threading.Event()
    with ExitStack() as sockets, ThreadPoolExecutor(max_workers=max(1, viewers)) as pool:
        try:
            channels = [sockets.enter_context(open_channel(app)) for _ in range(viewers)]
            readers = [Receiver(source, bool(count)) for _ in channels]
            futures = [
                pool.submit(reader.listen, ws, mark, seconds, done) for reader, ws in zip(readers, channels)
            ]
            log("warm", case=case, clients=viewers, seconds=warm)
            time.sleep(warm)
            after = point(app, viewers, count, source)
            before = after["gateway"]
            log("begin", case=case, viewers=viewers, source=source, **after)
            mark.append(time.monotonic())
            while True:
                remaining = seconds - (time.monotonic() - mark[0])
                if remaining <= 0:
                    break
                time.sleep(min(10, remaining))
                for task in futures:
                    if task.done():
                        task.result()
                after = point(app, viewers, count, source)
                if case in ("ros2", "dual"):
                    workers = after["publishers"]["workers"]
                    check(workers["ros2"] == "running", "ROS2 发布中断")
                    check(case != "dual" or workers["ros1"] == "running", "ROS1 发布中断")
                log("point", elapsed=round(time.monotonic() - mark[0], 3), **after)
            dt = time.monotonic() - mark[0]
            for task in futures:
                task.result(timeout=4)
            reports = [reader.report() for reader in readers]
        finally:
            done.set()
    gateway = after["gateway"]
    errors = {k: gateway[k] - before[k] for k in ("replaced", "write_timeouts", "read_errors")}
    hz = (gateway["frames"] - before["frames"]) / max(1, viewers) / dt
    log(
        "end",
        case=case,
        viewers=viewers,
        seconds=round(dt, 3),
        refresh_hz=round(hz, 3),
        gateway=gateway,
        errors=errors,
        clients=reports,
    )
    check(not any(errors.values()), "推送异常或覆盖")
    if viewers:
        check(9.5 <= hz <= 10.5, "稳态推送频率超出区间")
        check(gateway["p95_age_ms"] <= 250, "稳态遥测延迟超限")
        check(
            all(
                9.5 <= x["frames"] / seconds <= 10.5 and x["missing"] == 0 and x["incomplete"] == 0
                for x in reports
            ),
            "客户端收到不完整状态或频率偏离",
        )
    else:
        check(not hz, "无人订阅时仍在推送")
    check_control(app.read("control/status"))
    if case == "fallback":
        log("ready_for_bridge_start")
        wait(lambda: app.active("ros2", False, "ros2"), "恢复后未回切到 ROS2", 90)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=["idle", "ros2", "dual", "sniff", "fallback"])
    parser.add_argument("--build", required=True)
    parser.add_argument("--clients", type=int, choices=(0, 1, 4), default=1)
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args()
    check(10 <= args.seconds <= 300 and 3 <= args.warm <= 60, "超出测试时间范围")
    app = Console(args.build)
    app.login()
    try:
        app.idle()
        try:
            measure(app, args.case, args.clients, args.warm, args.seconds)
        finally:
            app.restore()
    finally:
        app.close()
    log("pass", case=args.case, build=args.build, viewers=args.clients)


if __name__ == "__main__":
    main()
