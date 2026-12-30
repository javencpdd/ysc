"""One cancellable ROS publisher. No queued replay, and at most one outstanding write."""

import asyncio
import time
import uuid

from lite3_contracts.errors import Problem, require
from lite3_contracts.topics import outputs
from lite3_ipc.framing import encode, decode
from lite3_ros_adapter.environment import launch, master, terminate
from .environment import publisher_command


class Worker:
    def __init__(self, rt, config, version, spawn=launch, stop=terminate, check=master):
        self.rt, self.cfg, self.version = rt, config, version
        self.spawn, self.stop, self.check = spawn, stop, check
        self.enabled = False
        self.ready = False
        self.task = self.process = self.latest = None
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()
        self.revision = uuid.uuid4().hex
        self.state, self.detail = "off", "未启用"
        self.sent = self.replaced = self.dropped = self.failures = 0
        self.last_ns = None
        self.ttl_ms = int(rt.load("state")["status_ttl"] * 1000)
        self.topics = outputs(rt.device, version)
        if not config["native"]:
            self.topics.pop("robot_status")

    def status(self):
        age = (time.monotonic_ns() - self.last_ns) // 1_000_000 if self.last_ns else None
        waiting = self.ready and (age is None or age >= self.ttl_ms)
        return dict(
            version=self.version,
            enabled=self.enabled,
            revision=self.revision,
            state="waiting_data" if waiting else self.state,
            detail="等待新鲜的综合状态" if waiting else self.detail,
            pid=self.process.pid if self.process else None,
            topics=self.topics,
            sent=self.sent,
            replaced=self.replaced,
            dropped=self.dropped,
            failures=self.failures,
            age_ms=age,
        )

    async def set(self, enabled, revision):
        require(type(enabled) is bool, "enabled", "开关需要布尔值")
        async with self.lock:
            if self.enabled == enabled and not (not enabled and self.state == "error"):
                return self.status()
            require(revision == self.revision, "conflict", "发布器状态已变化，请刷新", 409)
            self.revision = uuid.uuid4().hex
            if not enabled:
                await self.close()
            else:
                if self.task:
                    await self.task
                self.enabled = True
                self.state, self.detail = "starting", "正在准备 ROS 环境"
                self.last_ns = None
                self.task = asyncio.create_task(self.run())
            return self.status()

    def offer(self, frame):
        if self.ready:
            self.replaced += int(self.latest is not None)
            self.latest = frame
            self.changed.set()

    async def reply(self, timeout):
        line = await asyncio.wait_for(self.process.stdout.readline(), timeout)
        if not line:
            raise Problem("eof", "发布进程已退出")
        data = decode(line)
        if data.get("event") == "error":
            if data.get("code") == "duplicate":
                raise Problem("duplicate", "同一 ROS 图已有状态发布者")
            raise Problem("error", "发布进程报告异常")
        return data

    async def send(self, frame):
        self.process.stdin.write(encode(frame or {"ping": True}))
        await asyncio.wait_for(self.process.stdin.drain(), 0.5)
        result = await self.reply(1.5)
        event = result.get("event")
        if not frame:
            require(event == "pong", "ack", "发布进程心跳异常")
        elif event == "dropped":
            self.dropped += 1
        else:
            require(
                event == "sent"
                and result.get("seq") == frame["seq"]
                and result.get("epoch") == frame["producer_epoch"],
                "ack",
                "发布样本回执不匹配",
            )
            self.sent += 1
            self.last_ns = frame["received_mono_ns"]

    async def run(self):
        failure = None
        try:
            argv, env = publisher_command(self.rt, self.cfg, self.version)
            master_id = await self.check(env)
            while self.version == "ros1" and master_id is None:
                self.state, self.detail = "waiting_master", "正在等待 ROS1 Master"
                await asyncio.sleep(2)
                master_id = await self.check(env)
            self.state, self.detail = "starting", "正在注册话题"
            spawning = asyncio.create_task(self.spawn(argv, env))
            try:
                self.process = await asyncio.shield(spawning)
            except asyncio.CancelledError:
                self.process = await spawning
                raise
            reply = await self.reply(self.cfg["startup_seconds"])
            if not self.enabled:
                return
            require(
                reply.get("event") == "ready"
                and reply.get("topics") == self.topics
                and reply.get("mixed") is False,
                "handshake",
                "发布进程就绪回执不匹配",
            )
            self.state, self.detail = "running", "正在发布"
            self.ready = True
            checked = time.monotonic()
            # Python 3.8 wait_for can return an already-completed inner result
            # on the same tick as cancellation. The switch is authoritative.
            while self.enabled:
                try:
                    await asyncio.wait_for(self.changed.wait(), 1.0)
                except asyncio.TimeoutError:
                    pass
                if not self.enabled:
                    break
                self.changed.clear()
                frame, self.latest = self.latest, None
                await self.send(frame)
                if self.enabled and self.version == "ros1" and time.monotonic() - checked > 3:
                    checked = time.monotonic()
                    if await self.check(env) != master_id:
                        raise Problem("master", "ROS1 Master 已断开，请恢复后重开")
        except Problem as exc:
            failure = exc.detail
        except (OSError, ValueError, asyncio.TimeoutError, RuntimeError):
            failure = "发布进程启动超时或通信异常，请检查该版本环境"
        finally:
            self.ready = False
            self.changed.clear()
            self.latest = None
            await self.stop(self.process)
            self.process = None
            if failure:
                self.state, self.detail = "error", failure
                self.failures += 1
                self.enabled = False
                self.revision = uuid.uuid4().hex

    async def close(self):
        self.enabled = False
        self.ready = False
        self.latest = None
        self.changed.set()
        if self.task:
            if not self.task.done():
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        if self.process:
            await self.stop(self.process)
            self.process = None
        self.changed.clear()
        self.state, self.detail = "off", "未启用"
