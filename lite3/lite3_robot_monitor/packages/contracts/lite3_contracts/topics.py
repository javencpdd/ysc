"""One topic map shared by the bridge, converter and state service."""

from lite3_protocol.status import STATE_KEYS


def outputs(device, version):
    prefix = device[version + "_prefix"]
    return {k: prefix + "/" + k for k in ("status", "battery_state", *STATE_KEYS, "robot_status")}


def subscriptions(device, publishers, version):
    output = outputs(device, version)
    topics = publishers["topics"]
    status = "robot_status" if publishers["status_input"] == "native" else "status"
    if len(set(topics.values())) != 3 or set(topics.values()) & set(output.values()):
        raise ValueError("主话题不能重复或覆盖补充话题")
    return {
        topics["imu"]: "imu",
        topics["odom"]: "odometry",
        topics["joints"]: "joints",
        output[status]: "native" if status == "robot_status" else "status",
    }
