#!/usr/bin/env python3
"""Measure IPC lease timing alongside the video matrix with a private in-memory motor sink.

This program has no external destination or credentials. Its IPC paths, lock and audit DB
live in a new temporary directory. A process-local audit hook allows only Unix sockets.
"""

import argparse
import asyncio
import json
import math
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import time

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_control.audit import Audit
from lite3_control.authority import Authority
from lite3_control.interlock import Interlock
from lite3_control.protocol import HEARTBEAT, velocity_packets
from lite3_control.service import Service
from lite3_control.velocity import ZERO
from lite3_ipc.client import Client


def local_only(event, args):
    if event == "socket.__new__" and args[1] != socket.AF_UNIX:
        raise PermissionError("这个测试仅允许临时 Unix 套接字")


def check(value, message):
    if not value:
        raise AssertionError(message)


def p95(values):
    return round(sorted(values)[math.ceil(len(values) * 0.95) - 1], 3)


class MemoryOutput:
    def __init__(self):
        self.zero = set(velocity_packets(ZERO))
        self.beats = []
        self.nonzero = 0

    def close(self):
        pass

    def send(self, packet):
        if packet == HEARTBEAT:
            self.beats.append(time.monotonic())
        elif packet not in self.zero:
            self.nonzero += 1


async def exercise(directory, seconds):
    root = Path(os.environ["LITE3_ROOT"]).resolve()
    (directory / "device.json").write_text('{"robot_id":"lab-only"}')
    rt = Runtime(root=root, settings=directory, run=directory / "r", data=directory, production=False)
    conf = rt.load("control")
    check(not conf["commissioned"] and rt.robot == "lab-only", "必须使用默认未投运配置")
    wire = MemoryOutput()
    lock = Interlock(directory / "test.json", rt.robot)
    lock.store(False)
    controller = Authority(dict(conf, commissioned=True), wire, lock, Audit(directory / "audit.db"))
    service = Service(rt, controller)
    channel = Client(rt, "control", "command", timeout=1.5)
    actor = dict(name="memory-only", role="operator", session="simulation", tab="lab")
    generation, sequence = None, 0

    async def call(action, **body):
        nonlocal sequence
        sequence += 1
        if action not in ("status", "acquire"):
            body.update(issued_ns=time.monotonic_ns(), seq=sequence)
            body.setdefault("generation", generation)
        return await channel.call(action, actor=actor, command=body)

    stop = asyncio.Event()
    server = asyncio.create_task(service.run(stop))
    try:
        for _ in range(100):
            if server.done():
                server.result()
            if service.server.listener is not None:
                break
            await asyncio.sleep(0.02)
        generation = (await call("acquire", confirm=True))["generation"]
        await call("arm", confirm=True)
        await call("velocity", velocity=[0.1, 0.0, 0.0])
        check(wire.nonzero, "未观察到模拟目标")
        start = prior = time.monotonic()
        intervals, rpc = [], []
        next_report = 10
        while time.monotonic() - start < seconds:
            await asyncio.sleep(0.5)
            request = time.monotonic()
            state = await call("renew")
            now = time.monotonic()
            check(state["armed"] and state["owned"], "模拟租约意外丢失")
            check(tuple(state["velocity"]) == ZERO, "模拟速度没有按期清零")
            intervals.append((now - prior) * 1000)
            rpc.append((now - request) * 1000)
            prior = now
            elapsed = now - start
            if elapsed >= next_report:
                print(
                    json.dumps(
                        dict(
                            event="point",
                            seconds=round(elapsed, 3),
                            renewals=len(rpc),
                            p95_ms=p95(intervals),
                            max_ms=round(max(intervals), 3),
                            rpc_p95_ms=p95(rpc),
                        )
                    ),
                    flush=True,
                )
                next_report += 10
        active_beats = list(wire.beats)
        check(len(active_beats) >= 2, "心跳记录不足")
        gaps = [(b - a) * 1000 for a, b in zip(active_beats, active_beats[1:])]
        check(max(intervals) < conf["lease_seconds"] * 1000, "模拟租约超限")
        await call("velocity", velocity=[0.1, 0.0, 0.0])
        deadline = controller.lease.expires
        await asyncio.sleep(conf["lease_seconds"] + 0.15)
        check(controller.lease is None and controller.velocity == ZERO, "看门狗未撤销过期租约")
        check(not wire.beats or wire.beats[-1] <= deadline / 1e9, "过期后仍有模拟心跳")
        before = wire.nonzero
        old = generation
        generation = (await call("acquire", confirm=True))["generation"]
        check(old != generation, "代次复用")
        try:
            await call("renew", generation=old)
        except Problem as exc:
            check(exc.code == "lease_owner", "意外的失效原因 " + exc.code)
        else:
            raise AssertionError("旧代次意外续租")
        state = await call("arm", confirm=True)
        await asyncio.sleep(conf["heartbeat_seconds"] * 1.3)
        await call("release")
        check(tuple(state["velocity"]) == ZERO and wire.nonzero == before, "旧速度被重播")
        check(controller.failed == 0 and controller.audit_ok, "模拟输出或审计异常")
        print(
            json.dumps(
                dict(
                    event="pass",
                    transport="in_memory",
                    socket_family="AF_UNIX",
                    renewals=len(rpc),
                    renew_p95_ms=p95(intervals),
                    renew_max_ms=round(max(intervals), 3),
                    rpc_p95_ms=p95(rpc),
                    beats=len(active_beats),
                    heartbeat_p95_ms=p95(gaps),
                    heartbeat_max_ms=round(max(gaps), 3),
                    unexpected_expirations=0,
                    deliberate_expiration=True,
                    replayed=0,
                )
            ),
            flush=True,
        )
    finally:
        channel.close()
        stop.set()
        await server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", required=True, type=int)
    args = parser.parse_args()
    check(1 <= args.seconds <= 7200, "时间需在 1 到 7200 秒范围内")
    sys.addaudithook(local_only)
    with TemporaryDirectory(prefix="lite3-lease-", dir="/tmp") as work:
        asyncio.run(exercise(Path(work), args.seconds))
