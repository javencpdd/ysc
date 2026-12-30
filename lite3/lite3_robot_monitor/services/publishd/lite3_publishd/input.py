"""Demand exactly one restricted feed for all ready publisher children."""

import asyncio
import time

from lite3_contracts.envelope import validate
from lite3_contracts.errors import Problem
from lite3_ipc.client import Client


class Input:
    def __init__(self, rt, config, workers):
        self.robot = rt.robot
        self.ttl = rt.load("state")["status_ttl"] * 1e9
        self.period = 1 / config["rate_hz"]
        self.client = Client(rt, "capture", "feed", timeout=0.4)
        self.workers = workers
        self.error = None
        self.active = False
        self.cursor = {}
        self.invalid = 0

    async def poll(self):
        if not any(child.ready for child in self.workers.values()):
            if self.active:
                await self.release()
            return
        self.active = True
        try:
            result = await self.client.call("latest", mode="status", cursor=self.cursor)
            self.error = result.get("error")
            self.cursor = result["cursor"]
            for frame in result["samples"]:
                now = time.monotonic_ns()
                validate(frame, self.robot, "sniff", {"0x0901": "status"}, now)
                if now - frame["received_mono_ns"] >= self.ttl:
                    self.invalid += 1
                    continue
                for child in self.workers.values():
                    child.offer(frame)
        except Problem as exc:
            self.error = exc.detail
            self.invalid += 1

    async def release(self):
        if self.active:
            try:
                await self.client.call("release", mode="status")
            except Problem:
                pass
        self.active = False
        self.cursor = {}
        self.error = None
        self.client.close()

    async def run(self):
        try:
            while True:
                start = time.monotonic()
                await self.poll()
                await asyncio.sleep(max(0.005, self.period - (time.monotonic() - start)))
        finally:
            await self.release()
