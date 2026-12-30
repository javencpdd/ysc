#!/usr/bin/env python3
"""Independent consumer on the Jetson. Subscribes only. Prints counts, never the raw payload."""

import argparse
from collections import defaultdict, deque
import json
import math
import os
import sys
import time

from lite3_msgs.msg import RobotStatus
from sensor_msgs.msg import BatteryState
from std_msgs.msg import Int32, String

KEYS = ("basic_state", "gait_state", "motion_state", "policy_state")
TYPES = {
    "status": String,
    "battery_state": BatteryState,
    "robot_status": RobotStatus,
    **dict.fromkeys(KEYS, Int32),
}
DISTRO = os.environ["ROS_DISTRO"]
ROBOT = "lite3-01"


def check(value, note):
    if not value:
        raise AssertionError(note)


def validate(seen):
    if any(len(seen[key]) < 5 for key in TYPES):
        return None
    raw_frames = {}
    for msg in tuple(seen["status"]):
        data = json.loads(msg.data)
        raw_frames[data.pop("timestamp")] = data
    batteries = {}
    for battery in tuple(seen["battery_state"]):
        stamp = battery.header.stamp
        if DISTRO == "noetic":
            ns = stamp.secs * 10**9 + stamp.nsecs
        else:
            ns = stamp.sec * 10**9 + stamp.nanosec
        batteries[ns] = battery
    codes = {key: {m.data for m in tuple(seen[key])} for key in KEYS}
    native = tuple(seen["robot_status"])
    matched = []
    for msg in native:
        stamp = msg.source_stamp
        data = raw_frames.get(stamp)
        battery = batteries.get(int(stamp) * 10**9 + int((stamp - int(stamp)) * 10**9))
        if data is None or battery is None:
            continue
        check(msg.robot_id == ROBOT and msg.seq > 0 and msg.producer_epoch, "错误的发布身份")
        check(len(data) == 19, "JSON 未返回 19 个补充字段")
        for key, value in data.items():
            if isinstance(value, dict):
                check(all(getattr(msg, key + "_" + k) == v for k, v in value.items()), key)
            else:
                check(getattr(msg, key) == value, key)
        check(0 <= msg.battery <= 100 and abs(battery.percentage * 100 - msg.battery) < 1e-4, "电量")
        check(math.isnan(battery.voltage), "未采集的电压必须为 NaN")
        check(battery.power_supply_status == BatteryState.POWER_SUPPLY_STATUS_UNKNOWN, "充电预留位")
        if all(data[key + "_code"] in codes[key] for key in KEYS):
            matched.append(msg)
    if len(matched) < 4:
        return None
    age_ms = (time.monotonic_ns() - matched[-1].received_mono_ns) / 1e6
    check(0 <= age_ms < 3000, "订阅到过期的综合状态")
    check(abs(time.time() - matched[-1].source_stamp) < 3, "同机采集时间已过期")
    check(
        all(a.producer_epoch == b.producer_epoch and b.seq > a.seq for a, b in zip(matched, matched[1:])),
        "代次或序号发生异常",
    )
    check(("rospy" if DISTRO == "foxy" else "rclpy") not in sys.modules, "两个环境混用")
    return dict(
        event="pass",
        distro=DISTRO,
        topics=7,
        fields=19,
        matched=len(matched),
        newest_ms=round(age_ms, 2),
        counts={k: len(seen[k]) for k in TYPES},
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version", choices=["ros1", "ros2"])
    args = parser.parse_args()
    check(DISTRO == {"ros1": "noetic", "ros2": "foxy"}[args.version], "环境不匹配")
    seen = defaultdict(lambda: deque(maxlen=40))
    if DISTRO == "noetic":
        import rospy

        rospy.init_node("lite3_monitor_acceptance", anonymous=True, disable_signals=True)
        subs = [
            rospy.Subscriber("/lite3/" + key, cls, seen[key].append, queue_size=8)
            for key, cls in TYPES.items()
        ]

        def step():
            time.sleep(0.05)

        def counts():
            return [sub.get_num_connections() for sub in subs]

        def close():
            rospy.signal_shutdown("done")

    else:
        import rclpy

        rclpy.init(args=[])
        node = rclpy.create_node("lite3_monitor_acceptance_" + str(os.getpid()))
        for key, cls in TYPES.items():
            node.create_subscription(cls, "/lite3/" + key, seen[key].append, 8)

        def step():
            rclpy.spin_once(node, timeout_sec=0.06)

        def counts():
            return [node.count_publishers("/lite3/" + k) for k in TYPES]

        def close():
            node.destroy_node()
            rclpy.shutdown()

    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            step()
            result = validate(seen)
            if result:
                publishers = counts()
                check(publishers == [1] * 7, "存在重复发布者或发现异常 " + str(publishers))
                print(json.dumps(dict(result, producers=publishers)), flush=True)
                return
        raise RuntimeError("未匹配到完整状态 " + str({k: len(seen[k]) for k in TYPES}))
    finally:
        close()


if __name__ == "__main__":
    main()
