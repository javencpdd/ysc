"""Latest-only callback slots shared by rospy threads and the rclpy timer."""

from collections import Counter
from threading import Lock
import time

from lite3_contracts.envelope import sample, validate_group
from lite3_contracts.errors import Problem
from . import sensors
from .status import from_legacy, from_native


class Sampler:
    def __init__(self, robot, version, epoch, topics, status_ttl):
        self.robot, self.version, self.epoch = robot, version, epoch
        self.topics = topics
        self.status_ttl = status_ttl
        self.lock = Lock()
        self.pending = {}
        self.counters = Counter()
        self.skipped = Counter()
        self.invalid = Counter()
        self.sequence = Counter()

    def receive(self, topic, msg):
        wall, when = time.time(), time.monotonic_ns()
        with self.lock:
            self.counters[topic] += 1
            if topic in self.pending:
                self.skipped[topic] += 1
            self.pending[topic] = (when, wall, msg)

    def flush(self):
        with self.lock:
            pending, self.pending = self.pending, {}
        batch = []
        for topic, (when, wall, msg) in pending.items():
            try:
                kind = self.topics[topic]
                if kind == "status":
                    data, when, stamp = from_legacy(msg.data, when, wall, self.status_ttl)
                elif kind == "native":
                    data, when, stamp = from_native(msg, self.robot, when, self.status_ttl)
                else:
                    data = getattr(sensors, kind)(msg)
                    stamp = sensors.header_stamp(msg)
                validate_group(kind, data)
                self.sequence[topic] += 1
                batch.append(
                    sample(
                        self.robot, self.version, self.epoch, self.sequence[topic], topic, when, stamp, data
                    )
                )
            except (Problem, AttributeError, TypeError, ValueError, OverflowError):
                self.invalid[topic] += 1
        return batch

    def metrics(self):
        with self.lock:
            return dict(
                samples=dict(self.counters), replaced=dict(self.skipped), invalid=dict(self.invalid)
            )
