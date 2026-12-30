"""Monitor a single ROS child. A late master or missing installation is diagnosable."""

import asyncio
import logging
import sys
import time

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_contracts.snapshot import PRIMARY
from lite3_ipc.framing import decode
from lite3_ipc.client import Client
from lite3_ipc.runtime import Health, run, serve
from .environment import DISTROS, command, launch, master, options, terminate

logger = logging.getLogger(__name__)


class Bridge:
    def __init__(self, rt, version):
        self.rt, self.version = rt, version
        self.health = Health(rt, version + "-bridge")
        self.ingest = Client(rt, "state", "ingest", timeout=0.25)
        self.state, self.detail = "starting", "正在准备 ROS 环境"
        self.metrics = {}
        self.lost = 0
        self.latest = None
        self.overwritten = 0
        self.forward_event = asyncio.Event()

    def status(self):
        return dict(
            state=self.state,
            detail=self.detail,
            metrics=dict(self.metrics, lost=self.lost, overwritten=self.overwritten),
        )

    async def forward(self):
        try:
            while True:
                await self.forward_event.wait()
                self.forward_event.clear()
                batch, self.latest = self.latest, None
                if batch:
                    try:
                        await self.ingest.call(
                            "ingest",
                            version=self.version,
                            samples=batch["samples"],
                            started_ns=batch["started_ns"],
                        )
                    except Problem:
                        self.lost += 1
        finally:
            self.ingest.close()

    async def listen(self, process, env, master_id, timeout):
        last_check = 0
        last_primary = 0
        identified = False
        while True:
            line = await asyncio.wait_for(process.stdout.readline(), timeout)
            if not line:
                raise Problem("offline", "桥进程退出，正在重试", 503)
            batch = decode(line)
            samples = batch.get("samples")
            metrics = batch.get("metrics")
            if (
                batch.get("event") != "batch"
                or not isinstance(samples, list)
                or len(samples) > 4
                or type(batch.get("started_ns")) is not int
                or any(
                    not isinstance(item, dict)
                    or not isinstance(item.get("payload"), dict)
                    or item.get("producer_id") != self.version
                    for item in samples
                )
            ):
                raise Problem("format", "桥回执无效")
            if metrics is not None:
                if (
                    not isinstance(metrics, dict)
                    or metrics.get("mixed") is not False
                    or metrics.get("ros") != DISTROS[self.version]
                ):
                    raise Problem("environment", "ROS 桥运行环境与版本不一致")
                identified = True
                self.metrics = metrics
            if not identified:
                raise Problem("environment", "ROS 桥缺少环境报告")
            timeout = 4
            now = time.monotonic()
            if samples:
                if any(any(k in msg["payload"] for k in PRIMARY) for msg in samples):
                    last_primary = now
                self.overwritten += int(self.latest is not None)
                self.latest = batch
                self.forward_event.set()
            if now - last_primary < 2 and last_primary:
                self.state, self.detail = "ready", "主话题已连接"
            else:
                self.state, self.detail = "waiting_data", "已连接，等待主话题"
            if self.version == "ros1" and now - last_check > 3:
                last_check = now
                if await master(env) != master_id:
                    raise Problem("waiting_master", "ROS1 Master 变更，等待重连")

    async def supervise(self):
        while True:
            proc = None
            try:
                setup = self.rt.load("publishers")
                argv = command(self.rt, setup, self.version, "bridge")
                env = options(self.rt, self.version)
                pid = await master(env)
                if self.version == "ros1" and not pid:
                    raise Problem("waiting_master", "未连接 ROS1 Master")
                self.state, self.detail = "starting", "正在加载 " + self.version.upper()
                proc = await launch(argv, env)
                await self.listen(proc, env, pid, setup["startup_seconds"])
            except Problem as exc:
                self.state, self.detail = exc.code, exc.detail
            except (asyncio.TimeoutError, ValueError, OSError):
                self.state, self.detail = "error", "启动或主循环超时，正在重试"
            finally:
                self.latest = None
                self.metrics = {}
                await terminate(proc)
            await asyncio.sleep(2.5)

    async def run(self, stopping=None):
        await serve(
            [], [lambda: self.health.report(self.status), self.forward, self.supervise], stopping=stopping
        )


async def main():
    version = sys.argv[1]
    if version not in ("ros1", "ros2"):
        raise ValueError("需要指定 ros1 或 ros2")
    await Bridge(Runtime(), version).run()


if __name__ == "__main__":
    run(main)
