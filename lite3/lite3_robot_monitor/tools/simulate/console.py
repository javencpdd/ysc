#!/usr/bin/env python3
"""Local UI lab: synthetic telemetry, in-memory telemetry publishers and no motor transport."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
from pathlib import Path
import tempfile
import time

import uvicorn
from lite3_capture.broker import Broker
from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample
from lite3_control.authority import Authority
from lite3_control.service import Service
from lite3_control.audit import Audit
from lite3_control.interlock import Interlock
from lite3_gateway.app import create_app
from lite3_gateway.auth import account
from lite3_ipc.runtime import Health
from lite3_protocol.decode import decode
from lite3_publishd.supervisor import Supervisor
from lite3_publishd.worker import Worker
from lite3_state.service import State
from lite3_video.pipeline import Disabled
from lite3_video.service import VideoService

ROOT = Path(__file__).resolve().parents[2]
PACKETS = list(
    map(bytes.fromhex, json.loads((ROOT / "tests/fixtures/telemetry/samples.json").read_text()).values())
)
ROBOT = decode(PACKETS[0])


class NoNetwork:
    def close(self):
        pass

    def send(self, data):
        pass


class SimulateSlowViewer:
    """Backpressure only the designated browser in the loopback lab."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] == "websocket"
            and scope["path"] == "/ws/v2/state"
            and dict(scope["headers"]).get(b"user-agent") == b"lite3-lab-slow"
        ):

            async def delayed(message):
                if message["type"] == "websocket.send":
                    await asyncio.sleep(0.48)
                await send(message)

            await self.app(scope, receive, delayed)
        else:
            await self.app(scope, receive, send)


class Synthetic:
    def open(self):
        pass

    def close(self):
        pass

    def drops(self):
        return 0

    def drain(self, broker):
        for packet in PACKETS:
            broker.offer(packet, time.monotonic_ns(), time.time())


class Publisher(Worker):
    def __init__(self, state, version):
        super().__init__(state.runtime, state.runtime.load("publishers"), version)
        self.app = state

    async def run(self):
        self.state, self.detail = "running", "正在发布"
        self.ready = True
        try:
            while True:
                await self.changed.wait()
                self.changed.clear()
                frame, self.latest = self.latest, None
                self.sent += 1
                self.last_ns = frame["received_mono_ns"]
                feed(self.app, self.version, "/lite3/status", frame["payload"], self.sent, self.last_ns)
        finally:
            self.ready = False


def feed(state, v, topic, payload, seq, when):
    item = sample(state.robot, v, v + "offline", seq, topic, when, time.time(), payload)
    state.feed(v, dict(started_ns=1, samples=[item]), time.monotonic_ns())


async def sensors(state, v):
    seq = 0
    health = Health(state.runtime, v + "-bridge")
    while True:
        when = time.monotonic_ns()
        t = when / 1e9
        seq += 1
        data = ROBOT["imu"].copy()
        data.update(
            roll=0.09 * math.sin(2.5 * t),
            pitch=0.04 * math.cos(0.85 * t),
            yaw=0.07 * math.sin(1.25 * t + 0.5),
        )
        feed(state, v, "/imu/data", dict(imu=data), seq, when)
        feed(state, v, "/leg_odom2", dict(odometry=ROBOT["odometry"]), seq, when)
        feed(
            state,
            v,
            "/joint_states",
            {"joint_angle": [0.9 * math.sin(t + i) for i in range(12)]},
            seq,
            when,
        )
        state.registry.report(
            "local",
            dict(
                service=v + "-bridge",
                epoch=health.epoch,
                started_ns=health.started,
                state="ready",
                detail="离线样本",
            ),
            time.monotonic_ns(),
        )
        await asyncio.sleep(0.1)


async def run(args, tmp):
    tmp = Path(tmp)
    (tmp / "gateway.json").write_text(
        json.dumps({"port": args.port, "allowed_hosts": ["localhost", "127.0.0.1"]})
    )
    (tmp / "state.json").write_text('{"preferred":"ros2"}')
    rt = Runtime(root=ROOT, settings=tmp, run=tmp / "s", data=tmp / "d", production=False)
    state = State(rt)
    broker = Broker(rt, rt.load("capture"), Synthetic())
    supervisor = Supervisor(rt)
    for version in ("ros1", "ros2"):
        supervisor.workers[version] = Publisher(state, version)
    lock = Interlock(tmp / "lock.json", rt.robot)
    if args.mock_control:
        lock.store(False)
    authority = Authority(
        dict(rt.load("control"), commissioned=args.mock_control), NoNetwork(), lock, Audit(tmp / "audit.db")
    )
    stopping = asyncio.Event()
    services = [state, broker, supervisor, Service(rt, authority), VideoService(rt, Disabled())]
    accounts = {name: account("simulation-only", name) for name in ("viewer", "ops", "operator")}
    app = create_app(rt, accounts)
    app.add_middleware(SimulateSlowViewer)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)
    )
    tasks = [asyncio.create_task(s.run(stopping)) for s in services]
    inputs = [asyncio.create_task(sensors(state, v)) for v in ("ros1", "ros2")]
    try:
        await server.serve()
    finally:
        for job in inputs:
            job.cancel()
        stopping.set()
        await asyncio.gather(*tasks, *inputs, return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18771)
    parser.add_argument("--mock-control", action="store_true")
    with tempfile.TemporaryDirectory(prefix="lite3-lab-") as temp:
        asyncio.run(run(parser.parse_args(), temp))
