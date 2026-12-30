"""Local asynchronous state owner. No dependency on a ROS runtime or media libraries."""

import asyncio
from collections import deque
import time
import uuid

from lite3_contracts.auth import Actor
from lite3_contracts.envelope import UDP_TOPICS
from lite3_contracts.errors import Problem, require
from lite3_contracts.topics import subscriptions
from lite3_ipc.client import Client
from lite3_ipc.runtime import serve
from lite3_ipc.server import Server
from .health import Registry, SERVICES
from .inputs import Candidate
from .raw_history import History
from .router import Router
from .snapshot import snapshot


class State:
    def __init__(self, runtime, clock=time.monotonic_ns):
        self.runtime = runtime
        self.clock = clock
        self.settings = runtime.load("state")
        publishers = runtime.load("publishers")
        self.robot = runtime.robot
        self.instance = uuid.uuid4().hex
        self.seq = 0
        self.candidates = {
            ver: Candidate(self.robot, ver, subscriptions(runtime.device, publishers, ver), self.settings)
            for ver in ("ros1", "ros2")
        }
        self.candidates["sniff"] = Candidate(self.robot, "sniff", UDP_TOPICS, self.settings)
        self.raw = History(self.settings["raw_history"])
        self.router = Router(self.settings, self.candidates, clock(), self.instance)
        self.registry = Registry()
        self.capture = Client(runtime, "capture", "feed", timeout=0.35)
        self.events = deque(maxlen=100)
        self.event_seq = 0
        self.capture_error = None
        self.servers = [
            Server(runtime, "state", name, handler, callers)
            for name, handler, callers in (
                ("ingest", self.ingest, ["ros1-bridge", "ros2-bridge"]),
                ("read", self.read, ["gateway", "control"]),
                ("admin", self.admin, ["gateway"]),
                ("health", self.health, SERVICES),
            )
        ]

    def event(self, previous, now, actor="system"):
        if previous != self.router.source_epoch:
            self.raw.clear()
            self.event_seq += 1
            self.events.append(
                dict(
                    id=self.event_seq,
                    at_ns=now,
                    actor=actor,
                    source=self.router.active,
                    reason=self.router.reason,
                    epoch=self.router.source_epoch,
                )
            )

    def update(self, now):
        previous = self.router.source_epoch
        self.router.decide(now)
        self.event(previous, now)

    def feed(self, version, data, now):
        before = self.router.source_epoch
        candidate = self.candidates[version]
        restarted = candidate.batch(data.get("samples"), data.get("started_ns"), now)
        if restarted and self.router.active == version:
            self.router.switch(version, "数据生产进程已重启", restart=True)
        self.router.decide(now)
        self.event(before, now)
        if version == "sniff" and self.router.active == "sniff":
            for row in data.get("raw", [])[:3]:
                self.raw.record(row)

    async def ingest(self, op, body, peer):
        ver = body.get("version")
        require(
            ver in ("ros1", "ros2") and peer in ("local", ver + "-bridge"), "version", "桥版本不符", 403
        )
        require(op == "ingest", "op", "不支持的操作")
        self.feed(ver, body, self.clock())
        return True

    async def health(self, op, body, peer):
        require(op == "heartbeat", "op", "不支持的操作")
        return self.registry.report(peer, body, self.clock())

    async def read(self, op, body, peer):
        if peer == "control":
            require(op == "snapshot", "op", "控制服务只可读取遥测快照", 403)
        now = self.clock()
        self.update(now)
        if op == "snapshot":
            self.seq += 1
            return snapshot(self.robot, self.instance, self.seq, self.router, now)
        if op == "sources":
            return self.router.describe(now)
        if op == "health":
            active = self.candidates.get(self.router.active)
            return dict(
                services=self.registry.describe(now),
                ready=bool(active and active.fresh(now)),
                active=self.router.active,
                instance=self.instance,
                capture_error=self.capture_error,
            )
        Actor.parse(body.get("actor")).allow("ops")
        if op == "diagnostics":
            return dict(
                inputs={k: v.describe(now, True) for k, v in self.candidates.items()},
                services=self.registry.describe(now),
                source=self.router.describe(now),
                events=[dict(row, age_ms=(now - row["at_ns"]) // 1000000) for row in reversed(self.events)],
                event_gap=self.event_seq - len(self.events),
                capture_error=self.capture_error,
            )
        if op == "raw":
            return self.raw.describe(now)
        raise Problem("op", "不支持的读取操作")

    async def admin(self, op, body, peer):
        actor = Actor.parse(body.get("actor"))
        actor.allow("ops")
        if op == "preference":
            now = self.clock()
            previous = self.router.source_epoch
            self.router.preference(body.get("preferred"), body.get("revision"), now)
            self.event(previous, now, actor.name)
            return self.router.describe(now)
        if op == "clear":
            self.raw.clear()
            return True
        raise Problem("op", "不支持的管理操作")

    async def consume(self):
        subscribed = False
        cursor = {}
        period = 1 / self.settings["push_hz"]
        try:
            while True:
                then = self.clock()
                self.update(then)
                epoch = self.router.source_epoch
                if self.router.active == "sniff":
                    subscribed = True
                    try:
                        reply = await self.capture.call("latest", mode="full", cursor=cursor)
                        if self.router.source_epoch == epoch and reply["samples"]:
                            self.feed("sniff", reply, self.clock())
                            cursor = reply["cursor"]
                        self.capture_error = reply.get("error")
                    except Problem as exc:
                        self.capture_error = exc.detail
                elif subscribed:
                    try:
                        await self.capture.call("release", mode="full")
                    except Problem:
                        pass
                    self.capture.close()
                    subscribed, cursor, self.capture_error = False, {}, None
                await asyncio.sleep(max(0.005, period - (self.clock() - then) / 1e9))
        finally:
            self.capture.close()

    async def run(self, stopping=None):
        await serve(self.servers, [self.consume], stopping=stopping)
