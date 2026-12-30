"""Serialize once and keep just the latest unsent snapshot for each viewer."""

import asyncio
from collections import deque
import json
import time

from lite3_contracts.errors import Problem


def percentile(samples):
    return round(sorted(samples)[min(len(samples) - 1, int(0.95 * len(samples)))], 3) if samples else None


class Viewer:
    def __init__(self):
        self.slot = asyncio.Queue(maxsize=1)
        self.replaced = 0
        self.frames = 0

    def push(self, item):
        if self.slot.full():
            self.slot.get_nowait()
            self.replaced += 1
        self.slot.put_nowait(item)


class Hub:
    def __init__(self, client, hz, timeout):
        self.client = client
        self.interval = 1 / hz
        self.timeout = timeout
        self.connections = set()
        self.needed = None
        self.frames = self.replaced = self.timeouts = self.errors = 0
        self.serial = deque(maxlen=600)
        self.latency = deque(maxlen=1800)
        self.sent = deque(maxlen=600)
        self.periods = deque(maxlen=120)

    def metrics(self):
        hz = (len(self.periods) - 1) / (self.periods[-1] - self.periods[0]) if len(self.periods) > 1 else 0
        return dict(
            viewers=len(self.connections),
            frames=self.frames,
            replaced=self.replaced,
            write_timeouts=self.timeouts,
            read_errors=self.errors,
            hz=round(hz, 2),
            p95_encode_ms=percentile(self.serial),
            p95_send_ms=percentile(self.sent),
            p95_age_ms=percentile(self.latency),
            queues=[
                dict(depth=v.slot.qsize(), replaced=v.replaced, frames=v.frames) for v in self.connections
            ],
        )

    async def run(self):
        self.needed = asyncio.Event()
        while True:
            if not self.connections:
                self.periods.clear()
                self.needed.clear()
                await self.needed.wait()
            started = time.monotonic()
            try:
                snapshot = await self.client.call("snapshot")
                before = time.monotonic()
                text = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                self.serial.append((time.monotonic() - before) * 1000)
                self.periods.append(started)
                age = snapshot["source"]["age_ms"]
                received = (
                    (snapshot["mono_ns"] - age * 1000000)
                    if age is not None and snapshot["source"]["quality"] in ("ready", "partial")
                    else None
                )
            except Problem:
                self.errors += 1
                text = '{"error":"state_unavailable"}'
                received = None
            for viewer in self.connections:
                self.replaced += int(viewer.slot.full())
                viewer.push((text, received))
            await asyncio.sleep(max(0.005, self.interval - (time.monotonic() - started)))

    async def write(self, ws, alive):
        viewer = Viewer()
        self.connections.add(viewer)
        if self.needed:
            self.needed.set()
        failures = 0
        try:
            while alive():
                text, received = await viewer.slot.get()
                begin = time.monotonic_ns()
                try:
                    await asyncio.wait_for(ws.send_text(text), self.timeout)
                    failures = 0
                    viewer.frames += 1
                    self.frames += 1
                    now = time.monotonic_ns()
                    self.sent.append((now - begin) / 1e6)
                    if received is not None:
                        self.latency.append((now - received) / 1e6)
                except asyncio.TimeoutError:
                    self.timeouts += 1
                    failures += 1
                    if failures >= 2:
                        return
        finally:
            self.connections.discard(viewer)
