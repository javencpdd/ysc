import asyncio
from lite3_contracts.auth import Actor
from lite3_contracts.errors import require
from lite3_ipc.runtime import Health, serve
from lite3_ipc.server import Server
from .worker import Worker
from .input import Input


class Supervisor:
    def __init__(self, rt):
        cfg = rt.load("publishers")
        self.workers = {v: Worker(rt, cfg, v) for v in ("ros1", "ros2")}
        self.input = Input(rt, cfg, self.workers)
        self.health = Health(rt, "publishd")
        self.server = Server(rt, "publishd", "admin", self.handle, ["gateway"])

    def status(self):
        return {v: w.status() for v, w in self.workers.items()}

    def describe(self):
        active = any(worker.enabled for worker in self.workers.values())
        error = self.input.error or next(
            (w.detail for w in self.workers.values() if w.state == "error"), None
        )
        return dict(
            state="error" if error else "active" if active else "idle",
            detail=error or ("已按需启动" if active else "两路已关闭"),
            metrics=dict(
                feeding=self.input.active,
                invalid=self.input.invalid,
                workers={k: v["state"] for k, v in self.status().items()},
            ),
        )

    async def handle(self, op, body, peer):
        actor = Actor.parse(body.get("actor"))
        if op == "status":
            return self.status()
        actor.allow("ops")
        version = body.get("version")
        require(op == "set" and version in ("ros1", "ros2"), "version", "必须指定 ROS 版本")
        return await self.workers[version].set(body.get("enabled"), body.get("revision"))

    async def close(self):
        await asyncio.gather(*(w.close() for w in self.workers.values()))

    async def run(self, stopping=None):
        await serve(
            [self.server], [self.input.run, lambda: self.health.report(self.describe)], self.close, stopping
        )
