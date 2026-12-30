"""Independent ROS consumer and synthetic sensor source. Isolated test graphs only."""

from functools import partial
import json
import math
import os
from pathlib import Path
import sys
import time

from lite3_msgs.msg import RobotStatus
from sensor_msgs.msg import Imu, JointState, BatteryState
from nav_msgs.msg import Odometry
from std_msgs.msg import Int32, String

version = os.environ["ROS_VERSION"]
work = Path(os.environ["LITE3_CONFIG_DIR"])
expected = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/telemetry/v1-decoded.json").read_text()
)["0x0901"]["status"]
assert (work / "isolated").is_file()
assert not ("rospy" in sys.modules and "rclpy" in sys.modules)
if version == "1":
    assert os.environ["ROS_IP"] == "127.0.0.1"
    from rosmaster.master import Master
    import rospy

    master = Master(port=0)
    master.start()
    assert master.uri.startswith(("http://localhost:", "http://127.0.0.1:")) and ":11311" not in master.uri
    os.environ["ROS_MASTER_URI"] = master.uri
    rospy.init_node("lite3_validation", disable_signals=True)

    def subscriber(topic, cls, callback):
        return rospy.Subscriber(topic, cls, callback, queue_size=1)

    def publisher(topic, cls):
        return rospy.Publisher(topic, cls, queue_size=1)

    (work / "ros1.env").write_text("ROS_IP=127.0.0.1\nROS_MASTER_URI=" + master.uri + "\n")
else:
    assert os.environ["ROS_LOCALHOST_ONLY"] == "1" and os.environ["ROS_DOMAIN_ID"] == "63"
    import rclpy

    rclpy.init(args=[])
    node = rclpy.create_node("lite3_validation")

    def subscriber(topic, cls, callback):
        return node.create_subscription(cls, topic, callback, 1)

    def publisher(topic, cls):
        return node.create_publisher(cls, topic, 1)


seen = {}


def receive(key, value):
    seen[key] = value


keys = ("basic_state", "gait_state", "motion_state", "policy_state")
types = {
    "status": String,
    "battery_state": BatteryState,
    "robot_status": RobotStatus,
    **dict.fromkeys(keys, Int32),
}
subs = [subscriber("/lite3/" + k, cls, partial(receive, k)) for k, cls in types.items()]
sensors = [
    publisher("/imu/data", Imu),
    publisher("/leg_odom2", Odometry),
    publisher("/joint_states", JointState),
]
imu = Imu()
imu.orientation.x = imu.orientation.w = math.sqrt(0.5)
imu.linear_acceleration.z = 9.81
odom = Odometry()
odom.pose.pose.orientation.w = 1.0
odom.pose.pose.position.x = 1.75
joint = JointState()
joint.name = [
    leg + suffix for leg in ("LF", "RF", "LB", "RB") for suffix in ("_Joint", "_Joint_1", "_Joint_2")
]
joint.position = [float(v) / 10 for v in range(12)]
joint.velocity = []
ready = work / ("ready" + version)
done = work / ("pass" + version)
ready.touch()
try:
    for _ in range(1800):
        if (work / "stop").exists():
            break
        if not (work / ("disconnect" + version)).exists():
            for pub, msg in zip(sensors, (imu, odom, joint)):
                pub.publish(msg)
        if version == "2":
            for j in range(10):
                rclpy.spin_once(node, timeout_sec=0)
        if not done.exists() and len(seen) == 7:
            data = json.loads(seen["status"].data)
            assert abs(time.time() - data.pop("timestamp")) < 3 and data == expected
            assert all(seen[k].data == expected[k + "_code"] for k in keys)
            assert abs(seen["battery_state"].percentage - 0.63) < 1e-5 and math.isnan(
                seen["battery_state"].voltage
            )
            assert seen["battery_state"].power_supply_status == BatteryState.POWER_SUPPLY_STATUS_UNKNOWN
            native = seen["robot_status"]
            assert native.robot_id == "lite3-01" and native.seq > 0 and native.producer_epoch
            assert (
                native.source_stamp > 0
                and 0 < time.monotonic_ns() - native.received_mono_ns < 3_000_000_000
            )
            for key, value in expected.items():
                if isinstance(value, dict):
                    assert all(getattr(native, key + "_" + k) == v for k, v in value.items())
                else:
                    assert getattr(native, key) == value
            assert ("rospy" if version == "2" else "rclpy") not in sys.modules
            done.touch()
            print("ROS" + version, "seven independent topics passed", flush=True)
        time.sleep(0.055)
finally:
    if version == "1":
        rospy.signal_shutdown("done")
        master.stop()
    else:
        node.destroy_node()
        rclpy.shutdown()
