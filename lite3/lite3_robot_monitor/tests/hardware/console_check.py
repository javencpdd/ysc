#!/usr/bin/env python3
"""Opt-in acceptance on the installed console. No real control writes or vendor operations."""

import argparse
import json
from pathlib import Path
import re
import ssl
import time

import httpx

from lite3_protocol.status import STATUS_KEYS

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://192.168.1.103:8443"
ACCESS = ROOT / "out/access/lite3-01"
VERSIONS = ("ros1", "ros2")
OFF = {"ros1": "off", "ros2": "off"}


def check(value, note):
    if not value:
        raise RuntimeError(note)


def log(event, **fields):
    print(json.dumps(dict(event=event, at=round(time.time(), 3), **fields), ensure_ascii=False), flush=True)


def wait(test, message, timeout=20):
    deadline = time.monotonic() + timeout
    while True:
        value = test()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError(message)
        time.sleep(0.15)


def supplements(snapshot, available):
    fields = [snapshot["fields"][key] for key in STATUS_KEYS]
    if not available:
        return all(f["quality"] != "fresh" and f["value"] is None for f in fields)
    source = snapshot["source"]["active"]
    return (
        len(fields) == 19
        and len({f["sample_seq"] for f in fields}) == 1
        and all(
            f["quality"] == "fresh"
            and f["value"] is not None
            and f["via"] == source
            and f["age_ms"] < f["ttl_ms"]
            and (source == "sniff" or f["topic"] == "/lite3/robot_status")
            for f in fields
        )
    )


def main_data(snapshot, source):
    fields = snapshot["fields"]
    return (
        snapshot["source"]["active"] == source
        and fields["imu"]["quality"] == "fresh"
        and fields["joint_angle"]["quality"] == "fresh"
        and len(fields["joint_angle"]["value"]) == 12
    )


def check_control(data):
    check(data["commissioned"] is False and not data["held"] and not data["armed"], "控制状态不符")
    check(data["locked"] and data["interlock_valid"], "控制锁未确认")
    check(data["sent"] == data["failed"] == 0, "控制计数不符")


class Console:
    def __init__(self, build):
        self.build = build
        self.api = httpx.Client(
            base_url=ORIGIN + "/api/v2",
            headers={"Origin": ORIGIN, "X-Lite3-Tab": "maintenance-acceptance"},
            verify=ssl.create_default_context(cafile=str(ACCESS / "tls.crt")),
            timeout=5,
            trust_env=False,
            follow_redirects=False,
        )

    def login(self):
        live = self.read("live")
        check(live["robot_id"] == "lite3-01" and live["build"] == self.build, "站点或构建不符")
        password = re.search(r"账号 ops\r?\n口令 (\S+)", (ACCESS / "登录信息.txt").read_text()).group(1)
        reply = self.api.post("auth/login", json={"name": "ops", "password": password})
        check(reply.status_code == 200 and reply.json()["role"] == "ops", "运维登录失败")
        check_control(self.read("control/status"))

    def close(self):
        try:
            self.api.post("auth/logout").raise_for_status()
        finally:
            self.api.close()

    def read(self, endpoint):
        return self.api.get(endpoint).raise_for_status().json()

    def set_preferred(self, mode):
        source = self.read("sources")
        if source["preferred"] != mode:
            result = self.api.put(
                "sources/preference", json=dict(preferred=mode, revision=source["revision"])
            )
            result.raise_for_status()

    def switch(self, version, enabled):
        check(version in VERSIONS, "无效的版本")
        prior = self.read("publishers")[version]
        if prior["enabled"] != enabled or (not enabled and prior["state"] != "off"):
            self.api.put(
                "publishers/" + version, json=dict(enabled=enabled, revision=prior["revision"])
            ).raise_for_status()

    def active(self, version, supplemental, mode=None):
        snap = self.read("snapshot")
        if mode and snap["source"]["preferred"] != mode:
            return None
        if main_data(snap, version) and supplements(snap, supplemental):
            return snap
        return None

    def feeds(self, count):
        data = self.read("health")["services"]
        return data["capture"].get("metrics", {}).get("receivers") == count

    def idle(self):
        pubs = self.read("publishers")
        check({k: v["state"] for k, v in pubs.items()} == OFF, "双发布器未关闭")
        check(all(not p["enabled"] and not p["pid"] for p in pubs.values()), "发布器有残留")
        snap = wait(lambda: self.active("ros2", False, "ros2"), "主数据或补充字段未恢复")
        wait(lambda: self.feeds(0), "采集未释放")
        service = self.read("health")["services"]
        check(service["video"]["state"] == "idle", "视频未空闲")
        metrics = service["video"]["metrics"]
        check(not any(metrics.get(k, 0) for k in ("peers", "inputs", "viewers", "workers")), "视频有残留")
        check_control(self.read("control/status"))
        log(
            "idle",
            build=self.build,
            publishers=OFF,
            source="ros2",
            joint_count=12,
            velocity=snap["fields"]["joint_velocity"]["quality"],
            ros1=service["ros1-bridge"]["state"],
            control_sent=0,
            control_locked=True,
            receivers=0,
            media=0,
        )

    def restore(self):
        errors = []
        for version in VERSIONS:
            try:
                self.switch(version, False)
            except Exception as exc:
                errors.append(exc)
        self.set_preferred("ros2")
        if errors:
            raise errors[0]
        self.idle()

    def sources(self):
        for mode in ("auto", "ros1", "sniff", "ros2"):
            self.set_preferred(mode)
            active = "sniff" if mode == "sniff" else "ros2"
            snap = wait(lambda: self.active(active, active == "sniff", mode), "来源未稳定 " + mode)
            if mode == "sniff":
                wait(lambda: self.feeds(1), "没有按需旁路")
                time.sleep(1)
                check(self.active("sniff", True, mode), "手动选源被覆盖")
            check({k: v["state"] for k, v in self.read("publishers").items()} == OFF, "选源影响发布器")
            log(
                "source",
                preferred=mode,
                active=active,
                epoch=snap["source_epoch"],
                status_fields=19 if active == "sniff" else 0,
            )

    def fallback(self):
        initial = self.read("snapshot")
        log("ready_for_bridge_stop", epoch=initial["source_epoch"])
        sniff = wait(lambda: self.active("sniff", True, "ros2"), "双断未回退", 65)
        check(sniff["source_epoch"] > initial["source_epoch"], "未变更代次")
        wait(lambda: self.feeds(1), "回退时没有旁路")
        log("fallback", source="sniff", epoch=sniff["source_epoch"])
        restored = wait(lambda: self.active("ros2", False, "ros2"), "未回到优先来源", 75)
        check(restored["source_epoch"] > sniff["source_epoch"], "恢复未变更代次")
        log("recovered", source="ros2", epoch=restored["source_epoch"])

    def watch_restart(self, before):
        def lost_session():
            try:
                return self.api.get("auth/session").status_code == 401
            except httpx.TransportError:
                return False

        log("ready_for_gateway_restart")
        wait(lost_session, "未观察到网关重启", 90)
        self.login()
        wait(lambda: self.active("ros2", True), "重启网关后补充状态中断")
        after = self.read("publishers")["ros2"]
        check(after["pid"] == before["pid"] and after["sent"] > before["sent"], "外部发布未连续运行")
        log("gateway_recovered", same_worker=True, more_messages=after["sent"] - before["sent"])
        log("ready_for_publishd_restart")

        def stopped():
            try:
                pub = self.read("publishers")
                return all(s["state"] == "off" and not s["pid"] for s in pub.values())
            except httpx.HTTPError:
                return False

        wait(stopped, "未观察到发布服务恢复默认关闭", 90)
        wait(lambda: self.active("ros2", False), "重启后未清除状态", 4)
        log("publishd_recovered", publishers=OFF)

    def publish(self, case, hold):
        versions = VERSIONS if case == "dual" else ("ros2",)
        for version in versions:
            self.switch(version, True)

        def running():
            pub = self.read("publishers")
            for version in versions:
                p = pub[version]
                check(p["state"] != "error", version + " 发布失败 " + p["detail"])
                if p["state"] != "running" or p["sent"] < 5 or not p["pid"]:
                    return None
                check(len(p["topics"]) == 7, version + " 话题数错误")
            return pub

        before = wait(running, "发布器未开始", 40)
        wait(lambda: self.active("ros2", True), "19 个字段未就绪")
        wait(lambda: self.feeds(1), "采集实例不唯一")
        log("publishing", versions=versions, topics=7, status_fields=19, receivers=1)
        if case == "restart":
            self.watch_restart(before["ros2"])
            return
        started = time.monotonic()
        while time.monotonic() - started < hold:
            time.sleep(0.75)
            check(self.active("ros2", True) and self.feeds(1), "状态或采集流中断")
            data = running()
            check(data and all(data[v]["pid"] == before[v]["pid"] for v in versions), "发布进程意外重启")
        if case == "dual":
            self.switch("ros1", False)
            time.sleep(1)
            check(self.active("ros2", True), "关闭 ROS1 时影响了 ROS2")
            check(running_ros2(self.read("publishers"), before["ros2"]), "ROS2 进程变化")
            log("independent_stop")
        stop = time.monotonic()
        self.switch("ros2", False)
        wait(lambda: self.active("ros2", False), "状态未过期", 3.3)
        log("expired", elapsed_ms=round((time.monotonic() - stop) * 1000), fields=19)


def running_ros2(pubs, old):
    return (
        pubs["ros1"]["state"] == "off"
        and pubs["ros2"]["pid"] == old["pid"]
        and pubs["ros2"]["sent"] > old["sent"]
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "case", choices=("idle", "sources", "fallback", "ros2", "dual", "restart", "restore")
    )
    parser.add_argument("--build", required=True)
    parser.add_argument("--hold", type=int, default=30)
    args = parser.parse_args()
    check(2 <= args.hold <= 600, "无效的测试窗口")
    app = Console(args.build)
    app.login()
    try:
        if args.case == "restore":
            app.restore()
            return
        app.idle()
        if args.case == "idle":
            return
        try:
            if args.case == "sources":
                app.sources()
            elif args.case == "fallback":
                app.fallback()
            else:
                app.publish(args.case, args.hold)
        finally:
            app.restore()
    finally:
        app.close()


if __name__ == "__main__":
    main()
