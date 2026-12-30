"""Validate producer, generation, ordering and freshness before changing any field."""

from collections import Counter, deque

from lite3_contracts.envelope import validate
from lite3_contracts.errors import Problem, require
from lite3_contracts.snapshot import PRIMARY
from .freshness import Reading, TopicStats, age_ms, ttl_ns


class Candidate:
    def __init__(self, robot, name, topics, settings):
        self.robot = robot
        self.name = name
        self.topics = topics
        self.settings = settings
        self.epoch = None
        self.started = 0
        self.invalid = Counter()
        self.restarts = 0
        self._reset()

    def _reset(self):
        self.last_main = None
        self.readings = {}
        self.missing = set()
        self.stats = {topic: TopicStats() for topic in self.topics}
        self.recovery = 0
        self.upstream = None
        self.retired = deque(maxlen=16)
        self.last_status_stamp = 0

    def discard(self):
        self.readings.clear()
        self.last_main = None
        self.recovery = 0
        self.missing.clear()

    def fresh(self, now):
        return self.last_main is not None and 0 <= now - self.last_main < ttl_ns("imu", self.settings)

    def accept(self, message, started, now):
        kind = validate(message, self.robot, self.name, self.topics, now)
        epoch, seq, topic = message["producer_epoch"], message["seq"], message["topic"]
        when, payload = message["received_mono_ns"], message["payload"]
        stamp = message["source_stamp"]
        is_main = any(k in payload for k in PRIMARY)
        ttl = ttl_ns("imu" if is_main else "status", self.settings)
        require(now - when < ttl, "stale", "样本已过期")
        require(
            type(started) is int and 0 < started <= now and (not is_main or started <= when),
            "boot",
            "生产进程时间不符",
        )
        if self.epoch != epoch:
            require(started > self.started, "retired", "旧代次样本")
            self.restarts += int(self.epoch is not None)
            self._reset()
            self.epoch, self.started = epoch, started
        require(started == self.started, "generation", "代次与启动时间不符")
        stat = self.stats[topic]
        require(seq > stat.seq and (not stat.times or when > stat.times[-1]), "order", "重复或乱序样本")
        if kind == "status":
            # Legacy JSON has no sample sequence. Never refresh one twice, even across a wall clock jump.
            require(stamp > self.last_status_stamp, "duplicate", "补充时间戳未增加")
            self.last_status_stamp = stamp
        if kind == "native":
            up = payload["upstream"]
            require(up["epoch"] not in self.retired, "retired", "原生状态已换代")
            if self.upstream:
                if up["epoch"] == self.upstream["epoch"]:
                    require(up["seq"] > self.upstream["seq"], "duplicate", "原生状态序号未增加")
                else:
                    self.retired.append(self.upstream["epoch"])
            self.upstream = up
        stat.add(message, now)
        if kind == "joints":
            for name in ("joint_angle", "joint_velocity"):
                if name not in payload:
                    self.readings.pop(name, None)
                    self.missing.add(name)
        for key in PRIMARY + ("status",):
            if key not in payload:
                continue
            self.missing.discard(key)
            if self.name == "sniff":
                origin = "udp_" + topic
            elif key == "status":
                origin = "udp_0x0901" if kind == "native" else "inferred_0x0901"
            else:
                origin = "ros"
            self.readings[key] = Reading(payload[key], when, topic, origin, stamp, seq)
        return is_main, when

    def batch(self, messages, started, now):
        require(
            isinstance(messages, list) and 1 <= len(messages) <= len(self.topics), "size", "样本批次无效"
        )
        before = self.epoch
        updates = 0
        for message in messages:
            try:
                main, when = self.accept(message, started, now)
                if main:
                    updates = max(when, updates)
            except Problem as exc:
                self.invalid[exc.code] += 1
        # One primary cycle supplies at most one recovery vote, even with four topics.
        if updates and (self.last_main is None or updates > self.last_main):
            self.recovery = self.recovery + 1 if self.fresh(now) else 1
            self.last_main = updates
        return before is not None and before != self.epoch

    def describe(self, now, detail=False):
        data = dict(
            fresh=self.fresh(now),
            age_ms=age_ms(now, self.last_main),
            recovery=min(self.recovery, self.settings["recovery_frames"]) if self.fresh(now) else 0,
            restarts=self.restarts,
            invalid=dict(self.invalid),
        )
        if detail:
            data.update(
                epoch=self.epoch,
                topics={k: v.describe(now) for k, v in self.stats.items()},
                upstream=self.upstream,
            )
        return data
