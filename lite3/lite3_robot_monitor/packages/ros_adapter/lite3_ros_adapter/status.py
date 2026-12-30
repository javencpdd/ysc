"""Strict legacy JSON and native RobotStatus conversions, with original acquisition time."""

import json
import math

from lite3_contracts.config import object_unique, reject
from lite3_contracts.envelope import epoch, finite
from lite3_protocol.status import STATUS_KEYS, status_fields

NESTED = {"velocity_body": ("x", "y", "yaw"), "ultrasound": ("forward", "backward")}


def legacy(status, stamp):
    return json.dumps(
        dict(timestamp=stamp, **status_fields(status)),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def from_legacy(raw, now_ns, wall, ttl):
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("无效的补充状态")
    try:
        obj = json.loads(raw, object_pairs_hook=object_unique, parse_constant=reject)
    except RecursionError as exc:
        raise ValueError("补充状态嵌套太深") from exc
    if not isinstance(obj, dict) or set(obj) != set(STATUS_KEYS) | {"timestamp"}:
        raise ValueError("旧版 JSON 字段不完整或含额外字段")
    stamp = obj["timestamp"]
    if not finite(stamp) or not 0 <= wall - stamp < ttl:
        raise ValueError("时间戳不能验证为同机新鲜样本")
    return {"status": status_fields(obj)}, now_ns - int((wall - stamp) * 1e9), stamp


def to_native(cls, frame):
    msg = cls()
    for name in ("robot_id", "producer_epoch", "seq", "source_stamp", "received_mono_ns"):
        setattr(msg, name, frame[name])
    for name, value in status_fields(frame["payload"]["status"]).items():
        if name in NESTED:
            for part in NESTED[name]:
                setattr(msg, name + "_" + part, float(value[part]))
        else:
            setattr(msg, name, float(value) if name == "battery" else value)
    return msg


def from_native(msg, robot, now_ns, ttl):
    if (
        msg.robot_id != robot
        or not epoch(msg.producer_epoch)
        or type(msg.seq) is not int
        or not 0 < msg.seq < 2**63
        or not finite(msg.source_stamp)
        or msg.source_stamp <= 0
        or type(msg.received_mono_ns) is not int
        or not 0 <= now_ns - msg.received_mono_ns < ttl * 1e9
    ):
        raise ValueError("原生状态的设备、代次或时间戳无效")
    obj = {}
    for name in STATUS_KEYS:
        if name in NESTED:
            obj[name] = {part: getattr(msg, name + "_" + part) for part in NESTED[name]}
        else:
            obj[name] = getattr(msg, name)
    return (
        {"status": status_fields(obj), "upstream": {"epoch": msg.producer_epoch, "seq": msg.seq}},
        msg.received_mono_ns,
        msg.source_stamp,
    )


def battery_message(cls, status, stamp, version):
    msg = cls()
    seconds = int(stamp)
    nanos = int((stamp - seconds) * 1e9)
    if version == "ros1":
        msg.header.stamp.secs, msg.header.stamp.nsecs = seconds, nanos
    else:
        msg.header.stamp.sec, msg.header.stamp.nanosec = seconds, nanos
    msg.percentage = float(status["battery"]) / 100
    msg.present = True
    msg.voltage = msg.temperature = msg.current = math.nan
    msg.charge = msg.capacity = msg.design_capacity = math.nan
    # The device protocol explicitly reserves is_charging as a placeholder.
    # Preserve the raw bit on both status topics, never infer charging from it.
    msg.power_supply_status = cls.POWER_SUPPLY_STATUS_UNKNOWN
    return msg
