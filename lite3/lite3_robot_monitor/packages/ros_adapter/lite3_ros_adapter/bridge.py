"""ROS-facing worker for one distribution. The parent owns health and IPC."""

from functools import partial
import os
import signal
import sys
import time
import uuid

from lite3_contracts.config import Runtime
from lite3_contracts.topics import subscriptions
from .sampler import Sampler
from .streams import Events


def message_types(native):
    from sensor_msgs.msg import Imu, JointState
    from nav_msgs.msg import Odometry
    from std_msgs.msg import String

    types = dict(imu=Imu, odometry=Odometry, joints=JointState, status=String)
    if native:
        from lite3_msgs.msg import RobotStatus

        types["native"] = RobotStatus
    return types


def ros1_loop(node_name, sampler, types, flush, interval):
    import rospy

    rospy.init_node(node_name, disable_signals=True)
    subs = [
        rospy.Subscriber(topic, types[kind], partial(sampler.receive, topic), queue_size=1)
        for topic, kind in sampler.topics.items()
    ]
    try:
        while not rospy.is_shutdown():
            next_tick = time.monotonic() + interval
            flush()
            time.sleep(max(0.001, next_tick - time.monotonic()))
    finally:
        for sub in subs:
            sub.unregister()
        rospy.signal_shutdown("monitor exit")


def ros2_loop(node_name, sampler, types, flush, interval):
    import rclpy
    from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
    from rclpy.executors import SingleThreadedExecutor

    rclpy.init(args=[])
    node = rclpy.create_node(node_name)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    qos = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST, reliability=ReliabilityPolicy.BEST_EFFORT)
    try:
        for topic, kind in sampler.topics.items():
            node.create_subscription(types[kind], topic, partial(sampler.receive, topic), qos)
        while rclpy.ok():
            start = time.monotonic()
            # DDS holds a single most recent item per subscription. Avoid spinning
            # on the full-rate IMU when the console only needs ten snapshots/s.
            for _ in range(len(sampler.topics) + 1):
                executor.spin_once(timeout_sec=0.0)
            flush()
            time.sleep(max(0.001, interval - (time.monotonic() - start)))
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def run_bridge(version):
    events = Events()
    runtime = Runtime()
    settings = runtime.load("publishers")
    started = time.monotonic_ns()
    topics = subscriptions(runtime.device, settings, version)
    sampler = Sampler(runtime.robot, version, uuid.uuid4().hex, topics, runtime.load("state")["status_ttl"])
    node_name = "lite3_" + version + "_bridge_" + runtime.robot.replace("-", "_")
    next_report = 0

    def flush():
        nonlocal next_report
        packets = sampler.flush()
        now = time.monotonic()
        if packets or now >= next_report:
            metrics = None
            if now >= next_report:
                metrics = sampler.metrics()
                metrics.update(
                    ros=os.environ.get("ROS_DISTRO"),
                    mixed="rospy" in sys.modules and "rclpy" in sys.modules,
                )
                next_report = now + 1
            events.send("batch", samples=packets, started_ns=started, metrics=metrics)

    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        loop = ros1_loop if version == "ros1" else ros2_loop
        loop(node_name, sampler, message_types("native" in topics.values()), flush, 1 / settings["rate_hz"])
    except (KeyboardInterrupt, BrokenPipeError):
        return
