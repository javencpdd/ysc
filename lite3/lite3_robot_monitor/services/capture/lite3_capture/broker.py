"""Coalesce by message code. The publishers and control share a single receiver."""

import asyncio
import time
from collections import Counter

from lite3_contracts.envelope import sample
from lite3_contracts.errors import require
from lite3_ipc.runtime import Health, serve
from lite3_ipc.server import Server
from lite3_protocol.decode import decode, header
from .diagnostics import Diagnostics

STATUS = "0x0901"
PEERS = {"status": "publishd", "control": "control", "full": "state"}


class Broker:
    def __init__(self, runtime, settings, receiver, clock=time.monotonic_ns):
        self.settings, self.clock, self.receiver = settings, clock, receiver
        self.robot = runtime.robot
        self.health = Health(runtime, "capture")
        self.stats = Diagnostics()
        self.server = Server(runtime, "capture", "feed", self.handle, PEERS.values())
        self.ttl = int(settings["demand_ttl"] * 1e9)
        self.demands = {}
        self.pending, self.latest = {}, {}
        self.sequence = Counter()
        self.error = None
        self.running = False
        self.next_open = 0
        self.next_flush = 0

    def offer(self, data, when, wall):
        try:
            code = f"0x{header(data):04X}"
        except ValueError as exc:
            self.stats.bad[str(exc)] += 1
            return
        self.stats.count[code] += 1
        if "full" not in self.demands and code != STATUS:
            return
        if code in self.pending:
            self.stats.replaced[code] += 1
        self.pending[code] = data, when, wall

    def flush(self):
        for code, (raw, when, wall) in self.pending.items():
            try:
                value = decode(raw)
            except ValueError:
                self.stats.bad[code] += 1
                continue
            self.sequence[code] += 1
            frame = sample(
                self.robot, "sniff", self.health.epoch, self.sequence[code], code, when, wall, value
            )
            if code == STATUS:
                self.stats.record_status(when, self.clock())
            self.latest[code] = frame, raw
            self.stats.published[code] += 1
        self.pending.clear()

    def reply(self, mode, previous):
        samples, raw = [], []
        cursor = {"epoch": self.health.epoch}
        same = previous.get("epoch") == self.health.epoch
        for code, (frame, packet) in self.latest.items():
            if mode != "full" and code != STATUS:
                continue
            cursor[code] = frame["seq"]
            if same and previous.get(code) == frame["seq"]:
                continue
            if mode != "full":
                samples.append(dict(frame, payload={"status": frame["payload"]["status"]}))
            else:
                samples.append(frame)
                if self.settings["include_raw"]:
                    raw.append(
                        dict(code=code, seq=frame["seq"], when=frame["received_mono_ns"], data=packet.hex())
                    )
        return dict(
            started_ns=self.health.started, cursor=cursor, samples=samples, raw=raw, error=self.error
        )

    def shutdown(self):
        self.receiver.close()
        self.running = False
        self.pending.clear()
        self.latest.clear()
        self.stats.last_status = None
        self.next_flush = 0

    def reconcile(self):
        now = self.clock()
        self.demands = {m: t for m, t in self.demands.items() if t > now}
        if not self.demands:
            if self.running:
                self.shutdown()
            self.error = None
            return
        if "full" not in self.demands:
            for code in ("0x0902", "0x0903"):
                self.pending.pop(code, None)
                self.latest.pop(code, None)
        if not self.running and now >= self.next_open:
            try:
                self.receiver.open()
                self.running = True
                self.stats.opens += 1
                self.error = None
            except OSError:
                self.error = "接收器未就绪，请检查业务网卡和采集权限"
                self.next_open = now + 2_000_000_000

    async def handle(self, op, body, peer):
        mode = body.get("mode")
        require(
            isinstance(mode, str) and mode in PEERS and peer in ("local", PEERS[mode]),
            "scope",
            "订阅范围不符",
            403,
        )
        if op == "release":
            self.demands.pop(mode, None)
            self.reconcile()
            return True
        cursor = body.get("cursor", {})
        require(op == "latest" and isinstance(cursor, dict), "op", "无效订阅")
        self.demands[mode] = self.clock() + self.ttl
        self.reconcile()
        return self.reply(mode, cursor)

    def status(self):
        if self.running:
            try:
                self.stats.kernel_drops += self.receiver.drops()
            except OSError:
                pass
        state = "error" if self.error else "active" if self.running else "idle"
        return dict(
            state=state,
            detail=self.error or ("正在接收遥测" if self.running else "暂无采集需求"),
            metrics=dict(self.stats.describe(), modes=list(self.demands), receivers=int(self.running)),
        )

    def drain_once(self):
        # Queue servicing is independent of the configured decode/publication limit.
        full = self.receiver.drain(self)
        now = self.clock()
        if self.pending and now >= self.next_flush:
            self.flush()
            self.next_flush = now + int(1e9 / self.settings["rate_hz"])
        if full:
            return 0  # yield to IPC, then resume draining immediately
        return min(0.01, max(0.001, (self.next_flush - now) / 1e9)) if self.pending else 0.01

    async def pump(self):
        while True:
            self.reconcile()
            delay = 0.08
            if self.running:
                try:
                    delay = self.drain_once()
                except OSError:
                    self.shutdown()
                    self.error = "采集通道中断，等待重试"
                    self.next_open = self.clock() + 1_000_000_000
            await asyncio.sleep(delay)

    async def close(self):
        self.shutdown()

    async def run(self, stopping=None):
        await serve(
            [self.server], [self.pump, lambda: self.health.report(self.status)], self.close, stopping
        )
