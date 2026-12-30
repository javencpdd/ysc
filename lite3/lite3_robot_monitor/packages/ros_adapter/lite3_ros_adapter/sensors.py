"""Pure sensor_msgs and nav_msgs conversion, using radians for both ROS versions."""

import math
from lite3_protocol.decode import AXES, IMU_KEYS

LEGS = ("LF", "RF", "LB", "RB")
PARTS = {
    "_joint": 0,
    "_joint_0": 0,
    "_joint_1": 1,
    "_joint_2": 2,
    "_hip_joint": 0,
    "_hip_x_joint": 0,
    "_hip_y_joint": 1,
    "_thigh_joint": 1,
    "_calf_joint": 2,
    "_knee_joint": 2,
}


def rpy(q):
    norm = math.hypot(q.x, q.y, q.z, q.w)
    if not math.isfinite(norm) or norm < 1e-6:
        raise ValueError("姿态四元数无效")
    x, y, z, w = (v / norm for v in (q.x, q.y, q.z, q.w))
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return roll, pitch, yaw


def imu(msg):
    rates, acc = msg.angular_velocity, msg.linear_acceleration
    return {
        "imu": dict(zip(IMU_KEYS, (*rpy(msg.orientation), rates.x, rates.y, rates.z, acc.x, acc.y, acc.z)))
    }


def odometry(msg):
    pos = msg.pose.pose.position
    v = msg.twist.twist
    return {
        "odometry": {
            "position": dict(zip(AXES, (pos.x, pos.y, rpy(msg.pose.pose.orientation)[2]))),
            "velocity": dict(zip(AXES, (v.linear.x, v.linear.y, v.angular.z))),
        }
    }


def joints(msg):
    indexes = [None] * 12
    if len(msg.name) > 128:
        raise ValueError("关节表过长")
    for i, key in enumerate(msg.name):
        side, part = key[:2].upper(), key[2:].lower()
        if side not in LEGS or part not in PARTS:
            continue
        offset = LEGS.index(side) * 3 + PARTS[part]
        if indexes[offset] is not None:
            raise ValueError("关节名称重复")
        indexes[offset] = i
    if None in indexes:
        raise ValueError("缺少关节，不用零补齐")
    out = {}
    for kind, values in (("joint_angle", msg.position), ("joint_velocity", msg.velocity)):
        if len(values) == len(msg.name):
            out[kind] = [float(values[i]) for i in indexes]
    if not out:
        raise ValueError("无完整的关节数组")
    return out


def header_stamp(msg):
    stamp = getattr(getattr(msg, "header", None), "stamp", None)
    if stamp is None:
        return None
    if hasattr(stamp, "secs"):
        return stamp.secs + stamp.nsecs / 1e9
    return stamp.sec + stamp.nanosec / 1e9
