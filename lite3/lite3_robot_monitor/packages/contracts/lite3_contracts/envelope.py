"""Bounded wire format. Payloads can only populate fields of the configured topic."""

import math
import re

from lite3_protocol.decode import AXES, IMU_KEYS
from lite3_protocol.status import STATUS_KEYS, status_fields
from .errors import Problem, require
from .snapshot import INPUTS, PRIMARY

KEYS = {
    "schema_version",
    "robot_id",
    "producer_id",
    "producer_epoch",
    "seq",
    "topic",
    "received_mono_ns",
    "source_stamp",
    "payload",
}
EPOCH = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
UDP_TOPICS = {"0x0901": "robot", "0x0902": "joint_angle", "0x0903": "joint_velocity"}


def sample(robot, producer, epoch, seq, topic, received_ns, source_stamp, payload):
    return dict(
        schema_version=2,
        robot_id=robot,
        producer_id=producer,
        producer_epoch=epoch,
        seq=seq,
        topic=topic,
        received_mono_ns=received_ns,
        source_stamp=source_stamp,
        payload=payload,
    )


def finite(value):
    return type(value) in (float, int) and -1e20 <= value <= 1e20 and math.isfinite(value)


def epoch(value):
    return isinstance(value, str) and EPOCH.fullmatch(value) is not None


def _numbers(obj, names):
    return isinstance(obj, dict) and obj.keys() == set(names) and all(map(finite, obj.values()))


def _check(condition):
    require(condition, "payload", "主题和有效载荷不符")


def validate_group(kind, payload):
    _check(isinstance(payload, dict))
    keys = set(payload)
    if kind == "joints":
        _check(keys and keys <= {"joint_angle", "joint_velocity"})
    elif kind == "robot":
        _check(keys == {"imu", "odometry", "status"})
    elif kind == "native":
        _check(keys == {"status", "upstream"})
        up = payload["upstream"]
        _check(
            isinstance(up, dict)
            and set(up) == {"epoch", "seq"}
            and epoch(up["epoch"])
            and type(up["seq"]) is int
            and 0 < up["seq"] < 2**63
        )
    else:
        _check(kind in (*PRIMARY, "status") and keys == {kind})
    if "imu" in keys:
        _check(_numbers(payload["imu"], IMU_KEYS))
    if "odometry" in keys:
        odom = payload["odometry"]
        _check(
            isinstance(odom, dict)
            and set(odom) == {"position", "velocity"}
            and all(_numbers(vector, AXES) for vector in odom.values())
        )
    for name in ("joint_angle", "joint_velocity"):
        if name in keys:
            joints = payload[name]
            _check(isinstance(joints, list) and len(joints) == 12 and all(map(finite, joints)))
    if "status" in keys:
        value = payload["status"]
        _check(isinstance(value, dict) and set(value) == set(STATUS_KEYS))
        try:
            status_fields(value)
        except ValueError as exc:
            raise Problem("status", "补充状态不符合契约") from exc
    return payload


def validate(message, robot, producer, topics, now_ns):
    require(
        isinstance(message, dict)
        and message.keys() == KEYS
        and type(message["schema_version"]) is int
        and message["schema_version"] == 2
        and message["robot_id"] == robot
        and producer in INPUTS
        and message["producer_id"] == producer
        and epoch(message["producer_epoch"]),
        "identity",
        "生产者或设备不匹配",
    )
    require(
        type(message["seq"]) is int
        and 0 < message["seq"] < 2**63
        and type(message["received_mono_ns"]) is int
        and 0 < message["received_mono_ns"] <= now_ns,
        "time",
        "无效的采样序号或时间",
    )
    stamp = message["source_stamp"]
    require(stamp is None or (finite(stamp) and stamp >= 0), "stamp", "源时间无效")
    topic = message["topic"]
    require(isinstance(topic, str) and topic in topics, "topic", "未登记的话题")
    kind = topics[topic]
    if kind in ("native", "status"):
        require(stamp is not None and stamp > 0, "stamp", "缺少原采样时间")
    validate_group(kind, message["payload"])
    return kind
