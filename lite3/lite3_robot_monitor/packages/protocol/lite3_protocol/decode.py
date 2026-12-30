"""Decode the three vendor telemetry messages, with no IO or clock changes."""

import math
import struct

from .codes import (
    BASIC_STATE_MAP,
    GAIT_STATE_MAP,
    POLICY_STATE_MAP,
    MOTION_STATE_MAP,
    MSG_JOINT_ANGLE,
    MSG_JOINT_VELOCITY,
    MSG_ROBOT_STATE,
)
from .status import FLAGS, status_fields

_HEADER = struct.Struct("<3I")
_ROBOT = struct.Struct("<iiiI18dIB3xIidi4B2d")
_JOINTS = struct.Struct("<12d")
SIZES = {MSG_ROBOT_STATE: _ROBOT.size, MSG_JOINT_ANGLE: _JOINTS.size, MSG_JOINT_VELOCITY: _JOINTS.size}
IMU_KEYS = ("roll", "pitch", "yaw", "roll_vel", "pitch_vel", "yaw_vel", "x_acc", "y_acc", "z_acc")
AXES = ("x", "y", "yaw")


def header(packet):
    if len(packet) < _HEADER.size:
        raise ValueError("truncated")
    code, size, kind = _HEADER.unpack_from(packet)
    if code not in SIZES:
        raise ValueError("unknown")
    if size != SIZES[code] or len(packet) != _HEADER.size + size or kind != 1:
        raise ValueError("length_or_type")
    return code


def decode(packet):
    code = header(packet)
    if code != MSG_ROBOT_STATE:
        angles = _JOINTS.unpack_from(packet, _HEADER.size)
        if any(not math.isfinite(x) or abs(x) > 1e20 for x in angles):
            raise ValueError("joint_invalid")
        return {"joint_angle" if code == MSG_JOINT_ANGLE else "joint_velocity": list(angles)}
    values = _ROBOT.unpack_from(packet, _HEADER.size)
    if any(not math.isfinite(x) or abs(x) > 1e20 for x in values):
        raise ValueError("state_invalid")
    basic, gait, policy, _ = values[:4]
    touch, charging, error, motion, battery, task = values[22:28]
    status = dict(
        task_state=task,
        error_state=error,
        touch_down_and_stair_trot=touch,
        battery=battery * 100 if battery <= 1 else battery,
        is_charging=bool(charging),
        velocity_body=dict(zip(AXES, values[19:22])),
        ultrasound=dict(zip(("forward", "backward"), values[32:34])),
        **dict(zip(FLAGS[1:], map(bool, values[28:32]))),
    )
    for key, number, names in (
        ("basic_state", basic, BASIC_STATE_MAP),
        ("gait_state", gait, GAIT_STATE_MAP),
        ("policy_state", policy, POLICY_STATE_MAP),
        ("motion_state", motion, MOTION_STATE_MAP),
    ):
        status[key] = names.get(number, f"未知({number})")
        status[key + "_code"] = number

    # Vendor RPY is in degrees, world position yaw is already in radians.
    imu = dict(zip(IMU_KEYS, [*map(math.radians, values[4:7]), *values[7:13]]))
    odometry = dict(position=dict(zip(AXES, values[13:16])), velocity=dict(zip(AXES, values[16:19])))
    return dict(imu=imu, odometry=odometry, status=status_fields(status))
