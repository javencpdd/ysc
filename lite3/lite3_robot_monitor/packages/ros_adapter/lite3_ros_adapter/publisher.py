"""Write the legacy six topics and the optional native message from one verified sample."""

from contextlib import contextmanager
import signal
import sys
import time

from lite3_contracts.config import Runtime
from lite3_contracts.envelope import validate
from lite3_contracts.errors import Problem
from lite3_contracts.topics import outputs
from lite3_ipc.framing import decode, MAX_BYTES
from lite3_protocol.status import STATE_KEYS
from .status import battery_message, legacy, to_native
from .streams import Events


@contextmanager
def publisher_node(version, name, topics):
    if version == "ros1":
        import rospy

        rospy.init_node(name, disable_signals=True)
        try:
            active = {topic for topic, _ in rospy.get_published_topics()}
            if active.intersection(topics):
                raise Problem("duplicate", "已有同名状态话题发布者")
            yield lambda cls, topic: rospy.Publisher(topic, cls, queue_size=1)
        finally:
            rospy.signal_shutdown("monitor exit")
    else:
        import rclpy

        rclpy.init(args=[])
        node = rclpy.create_node(name)
        try:
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                rclpy.spin_once(node, timeout_sec=0.1)
            if any(node.count_publishers(topic) > 0 for topic in topics):
                raise Problem("duplicate", "已有同名状态话题发布者")
            yield lambda cls, topic: node.create_publisher(cls, topic, 1)
        finally:
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()


def publish_stream(factory, version, rt, topics, stream, events):
    from sensor_msgs.msg import BatteryState
    from std_msgs.msg import Int32, String

    types = {"battery_state": BatteryState, "status": String, **dict.fromkeys(STATE_KEYS, Int32)}
    if "robot_status" in topics:
        from lite3_msgs.msg import RobotStatus

        types["robot_status"] = RobotStatus
    pubs = {key: factory(types[key], topic) for key, topic in topics.items()}
    ttl = rt.load("state")["status_ttl"]
    events.send("ready", topics=topics, mixed="rclpy" in sys.modules and "rospy" in sys.modules)
    last = 0
    while True:
        line = stream.readline(MAX_BYTES + 1)
        if not line:
            return
        try:
            entry = decode(line)
            if entry == {"ping": True}:
                events.send("pong")
                continue
            now = time.monotonic_ns()
            validate(entry, rt.robot, "sniff", {"0x0901": "status"}, now)
            when = entry["received_mono_ns"]
            if when <= last or now - when >= ttl * 1e9:
                raise ValueError("过期或重复")
            stamp = entry["source_stamp"]
            status = entry["payload"]["status"]
            messages = {
                "battery_state": battery_message(BatteryState, status, stamp, version),
                "status": String(data=legacy(status, stamp)),
            }
            for key in STATE_KEYS:
                messages[key] = Int32(data=status[key + "_code"])
            if "robot_status" in pubs:
                messages["robot_status"] = to_native(types["robot_status"], entry)
            last = when
        except (Problem, ValueError, TypeError, OverflowError):
            events.send("dropped")
            continue
        for key, publisher in pubs.items():
            publisher.publish(messages[key])
        events.send("sent", seq=entry["seq"], epoch=entry["producer_epoch"])


def run_publisher(version):
    events = Events()
    rt = Runtime()
    topics = outputs(rt.device, version)
    if not rt.load("publishers")["native"]:
        topics.pop("robot_status")
    name = "lite3_" + version + "_status_" + rt.robot.replace("-", "_")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with publisher_node(version, name, topics.values()) as factory:
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            publish_stream(factory, version, rt, topics, sys.stdin.buffer, events)
    except Problem as exc:
        events.send("error", code=exc.code, detail=exc.detail)
    except (KeyboardInterrupt, BrokenPipeError):
        return
