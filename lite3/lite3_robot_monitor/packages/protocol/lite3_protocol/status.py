"""Lite3 0x0901 补充状态的字段白名单和两套 ROS 共用的话题契约。"""

import math

from .codes import BASIC_STATE_MAP, GAIT_STATE_MAP, MOTION_STATE_MAP, POLICY_STATE_MAP

_STATE_NAMES = {
    "basic_state": BASIC_STATE_MAP,
    "gait_state": GAIT_STATE_MAP,
    "policy_state": POLICY_STATE_MAP,
    "motion_state": MOTION_STATE_MAP,
}
STATE_KEYS = tuple(_STATE_NAMES)
FLAGS = (
    "is_charging",
    "is_robot_need_move",
    "zero_position_flag",
    "is_after_first_start",
    "is_voice_ctrl_enable",
)


def _finite(value, field):
    if type(value) in (int, float):
        try:
            if math.isfinite(value) and abs(value) <= 1e20:
                return value
        except OverflowError:
            pass
    raise ValueError(f"{field} 必须为有限数值")


def _int32(payload, key, unsigned=False):
    value = payload.get(key)
    lower = 0 if unsigned else -(1 << 31)
    if type(value) is not int or not lower <= value < lower + (1 << 32):
        raise ValueError(f"{key} 不是有效的 32 位整数")
    return value


def status_fields(payload: dict) -> dict:
    """从解析结果或补充帧重建 19 项状态，绝不转发原字典或覆盖主遥测。"""
    if not isinstance(payload, dict):
        raise ValueError("Lite3 状态必须是对象")
    battery = _finite(payload.get("battery"), "battery")
    if not 0 <= battery <= 100:
        raise ValueError("battery 必须在 0..100 之间")
    result = {
        "battery": battery,
        "task_state": _int32(payload, "task_state"),
        "error_state": _int32(payload, "error_state", unsigned=True),
        "touch_down_and_stair_trot": _int32(payload, "touch_down_and_stair_trot", unsigned=True),
    }
    for key, labels in _STATE_NAMES.items():
        code = _int32(payload, key + "_code")
        expected = labels.get(code, f"未知({code})")
        if payload.get(key) != expected:
            raise ValueError(f"{key} 与状态码不匹配")
        result[key] = expected
        result[key + "_code"] = code
    for key in FLAGS:
        if type(payload.get(key)) is not bool:
            raise ValueError(f"{key} 必须是布尔值")
        result[key] = payload[key]
    # 设备可用负数标记超声波缺测，保留原值。速度与距离都不能携带额外字段。
    for key, fields in (("velocity_body", ("x", "y", "yaw")), ("ultrasound", ("forward", "backward"))):
        values = payload.get(key)
        if not isinstance(values, dict) or set(values) != set(fields):
            raise ValueError(f"{key} 字段不完整或含多余字段")
        result[key] = {k: _finite(values[k], key + "." + k) for k in fields}
    return result


STATUS_KEYS = tuple(
    (
        "battery",
        "task_state",
        "error_state",
        "touch_down_and_stair_trot",
        *(part for name in STATE_KEYS for part in (name, name + "_code")),
        *FLAGS,
        "velocity_body",
        "ultrasound",
    )
)
