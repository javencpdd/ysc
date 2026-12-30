"""Canonical groups and SI units for every snapshot, independent of producer."""

from lite3_protocol.status import FLAGS, STATE_KEYS, STATUS_KEYS

PRIMARY = ("imu", "odometry", "joint_angle", "joint_velocity")
FIELDS = PRIMARY + STATUS_KEYS
UNITS = {
    "imu": "rad,rad/s,m/s²",
    "odometry": "m,rad,m/s,rad/s",
    "joint_angle": "rad",
    "joint_velocity": "rad/s",
    "battery": "%",
    "ultrasound": "m",
    "velocity_body": "m/s,rad/s",
    **dict.fromkeys(FLAGS, "bool"),
    **dict.fromkeys(STATE_KEYS, "text"),
}
MODES = ("auto", "ros2", "ros1", "sniff")
INPUTS = MODES[1:]
NS = 1_000_000_000
