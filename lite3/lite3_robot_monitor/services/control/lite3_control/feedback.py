"""A local telemetry gate. Data freshness does not attest physical stopping."""

import asyncio

from lite3_contracts.envelope import validate
from lite3_contracts.errors import Problem
from lite3_ipc.client import Client

FRESH_NS = 500_000_000
SITTING, PREPARING_TO_STAND, RISING, STANDING, SITTING_DOWN = 1, 4, 5, 6, 7
LOSS_PROTECTION, ADJUSTING_POSTURE, HOMING, GREETING, UNINITIALIZED = 8, 9, 17, 20, 98
LEASE_STATES = (UNINITIALIZED, SITTING, STANDING, LOSS_PROTECTION, ADJUSTING_POSTURE)
POSTURE_FIELDS = {"basic_state_code", "gait_state_code", "motion_state_code"}
STATUS_TOPIC = {"0x0901": "status"}
REQUIRED_FIELDS = {
    "imu": "IMU",
    "joint_angle": "关节角度",
    "basic_state_code": "机器人姿态",
    "gait_state_code": "步态",
    "motion_state_code": "动作状态",
}


class Feedback:
    def __init__(self, robot):
        self.robot = robot
        self.snapshot = None
        self.last_merge = self.last_udp_read = self.last_snapshot_read = 0
        self.max_udp_age_ms = self.capture_errors = 0
        self.epoch = None
        self.deadline = 0
        self.gait = None
        self.gait_received = 0
        self.stationary = False
        self.pose = None
        self.motion = None
        self.pose_received = 0
        self.udp_posture = None
        self.posture_source = None
        self.problem = "未收到运动遥测"
        self.oldest = "运动遥测"

    def _direct_status(self, now):
        frame = self.udp_posture
        if frame is None:
            return None
        try:
            validate(frame, self.robot, "sniff", STATUS_TOPIC, now)
        except Problem:
            return None
        received = frame["received_mono_ns"]
        if now - received < FRESH_NS:
            return received, frame["payload"]["status"]
        return None

    def receive_posture(self, frame, now):
        self.udp_posture = frame
        direct = self._direct_status(now)
        if direct is None:
            return
        received, _ = direct
        self.last_udp_read = now
        self.max_udp_age_ms = max(self.max_udp_age_ms, (now - received) // 1_000_000)
        if self.snapshot is not None:
            self._merge(self.snapshot, now)

    def timing(self, now):
        def age(stamp):
            return (now - stamp) // 1_000_000 if stamp else None

        return dict(pose_age_ms=age(self.pose_received), last_merge_ms=age(self.last_merge),
                    last_udp_read_ms=age(self.last_udp_read), last_snapshot_read_ms=age(self.last_snapshot_read),
                    max_udp_age_ms=self.max_udp_age_ms, capture_errors=self.capture_errors)

    def update(self, snapshot, now):
        self.snapshot = snapshot
        self.last_snapshot_read = now
        self._merge(snapshot, now)

    def _merge(self, snapshot, now):
        # Reuse original timestamps. A new pose must never refresh IMU or joints.
        self.last_merge = now
        self.deadline = 0
        self.gait = None
        self.gait_received = 0
        self.stationary = False
        self.pose = None
        self.motion = None
        self.pose_received = 0
        self.posture_source = None
        self.problem = "主遥测快照无效或已过期"
        try:
            sample = snapshot["mono_ns"]
            epoch = snapshot["instance_id"], snapshot["source_epoch"]
            source = snapshot["source"]["active"]
            if (
                snapshot["robot_id"] != self.robot
                or source not in ("ros1", "ros2", "sniff")
                or type(sample) is not int
                or not 0 <= now - sample < FRESH_NS
                or not isinstance(epoch[0], str)
                or type(epoch[1]) is not int
            ):
                return
            fields = snapshot["fields"]
            direct = self._direct_status(now)
            values, arrivals = {}, {}
            oldest = sample
            oldest_label = "主遥测快照"
            for name, label in REQUIRED_FIELDS.items():
                if direct and name in POSTURE_FIELDS:
                    arrived, status = direct
                    values[name] = status[name]
                else:
                    reading = fields[name]
                    age = reading["age_ms"]
                    if reading["quality"] != "fresh" or type(age) is not int or not 0 <= age < 500:
                        self.problem = label + "没有新样本"
                        return
                    # A rounded snapshot age conservatively bounds the original arrival time.
                    arrived = sample - (age + 1) * 1_000_000
                    values[name] = reading["value"]
                arrivals[name] = arrived
                if arrived < oldest:
                    oldest, oldest_label = arrived, label
            if (
                len(values["joint_angle"]) != 12
                or values["imu"] is None
                or type(values["basic_state_code"]) is not int
                or type(values["gait_state_code"]) is not int
                or values["motion_state_code"] not in (0, 1, 2, 4, 11)
            ):
                self.problem = "运动遥测数据不完整或动作状态异常"
                return
        except (KeyError, TypeError, ValueError):
            return
        self.epoch = epoch
        self.deadline = oldest + FRESH_NS
        self.gait = values["gait_state_code"]
        self.gait_received = arrivals["gait_state_code"]
        self.motion = values["motion_state_code"]
        self.stationary = self.motion == 0
        self.pose = values["basic_state_code"]
        self.pose_received = arrivals["basic_state_code"]
        self.posture_source = "udp" if direct else source
        self.problem = ""
        self.oldest = oldest_label

    def fresh(self, now):
        return now < self.deadline

    def stale_reason(self):
        return self.problem or self.oldest + "超过有效期"

    def ready(self, now):
        return self.fresh(now) and self.pose == STANDING and self.motion in (0, 1)

    def can_acquire(self, now):
        return self.fresh(now) and self.stationary and self.pose in LEASE_STATES

    async def poll(self, runtime, clock):
        source = Client(runtime, "state", "read", timeout=0.15)
        try:
            while True:
                try:
                    self.update(await source.call("snapshot"), clock())
                except Problem:
                    self.snapshot = None
                    self.deadline = 0
                    self.problem = "状态服务未返回快照"
                await asyncio.sleep(0.1)
        finally:
            source.close()

    async def poll_posture(self, runtime, clock):
        cursor = {}
        capture = Client(runtime, "capture", "feed", timeout=0.15)
        try:
            while True:
                try:
                    result = await capture.call("latest", mode="control", cursor=cursor)
                    cursor = result["cursor"]
                    if result["samples"]:
                        self.receive_posture(result["samples"][0], clock())
                except Problem:
                    # A temporary IPC delay cannot extend the original packet timestamp.
                    self.capture_errors += 1
                await asyncio.sleep(0.04)
        finally:
            self.udp_posture = None
            try:
                await capture.call("release", mode="control")
            except Problem:
                pass
            finally:
                capture.close()
