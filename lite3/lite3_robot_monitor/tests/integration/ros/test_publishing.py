"""R02/R03: no gateway lifetime attached to independent publishers or shared acquisition."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

import pytest

from lite3_capture.broker import Broker
from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_gateway.clients import Services
from lite3_publishd.supervisor import Supervisor
from tools.simulate.loopback_receiver import LoopbackReceiver
from tools.simulate.telemetry import send_samples


async def eventually(predicate):
    for _ in range(100):
        if predicate():
            return
        await asyncio.sleep(0.03)
    raise AssertionError("目标状态未达成")


async def synthetic(worker):
    # Persist until supervisor cancellation, consume at the real configured cadence.
    worker.state = "running"
    worker.ready = True
    try:
        while True:
            await worker.changed.wait()
            worker.changed.clear()
            item, worker.latest = worker.latest, None
            assert set(item["payload"]) == {"status"}
            assert item["topic"] == "0x0901"
            worker.last_ns = item["received_mono_ns"]
            worker.sent += 1
    finally:
        worker.ready = False


def test_gateway_restart_dual_publish_and_shared_acquisition():
    async def run(path):
        path = Path(path)
        rt = Runtime(settings=path, run=path)
        pair = LoopbackReceiver()
        broker = Broker(rt, rt.load("capture"), pair)
        supervisor = Supervisor(rt)
        one, two = [supervisor.workers[v] for v in ("ros1", "ros2")]

        async def first():
            await synthetic(one)

        async def second():
            await synthetic(two)

        one.run, two.run = AsyncMock(side_effect=first), AsyncMock(side_effect=second)
        shutdown = asyncio.Event()
        tasks = [
            asyncio.create_task(f)
            for f in (broker.run(shutdown), supervisor.run(shutdown), send_samples(pair, shutdown))
        ]
        gateway = Services(rt)
        actor = dict(name="owner", role="ops", session="a", tab="b")

        async def toggle(w, enabled):
            return await gateway.publish.call(
                "set", actor=actor, version=w.version, enabled=enabled, revision=w.revision
            )

        try:
            await eventually(lambda: rt.socket("publishd", "admin").exists())
            assert not one.enabled and not two.enabled and not broker.running
            await asyncio.gather(toggle(one, True), toggle(two, True), toggle(two, True))
            await eventually(lambda: min(one.sent, two.sent) >= 2)
            assert one.run.await_count == two.run.await_count == 1
            assert broker.stats.opens == 1 and set(broker.demands) == {"status"}
            before = two.sent
            gateway.close()
            await eventually(lambda: two.sent >= before + 2)
            gateway = Services(rt)
            active = await gateway.publish_read.call("status", actor=actor)
            assert all(w["enabled"] for w in active.values())
            with pytest.raises(Problem):
                await gateway.publish.call(
                    "set",
                    actor=dict(actor, role="viewer"),
                    version="ros2",
                    enabled=False,
                    revision=two.revision,
                )
            await toggle(one, False)
            assert not one.ready and two.ready
            before = two.sent
            await eventually(lambda: two.sent > before)
            await toggle(two, False)
            await eventually(lambda: not broker.running)
            assert broker.stats.opens == 1
            await toggle(two, True)
            await eventually(lambda: broker.running)
        finally:
            gateway.close()
            shutdown.set()
            await asyncio.gather(*tasks)
        assert not one.ready and not two.ready and not broker.running
        fresh = Supervisor(rt)
        assert fresh.describe()["metrics"]["workers"] == {"ros1": "off", "ros2": "off"}

    with TemporaryDirectory(prefix="publish-") as temp:
        asyncio.run(run(temp))
