"""R01/T03: exercise the two independent IPC producers and manual preference revisions."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.envelope import sample
from lite3_contracts.errors import Problem
from lite3_ipc.client import Client
from lite3_protocol.decode import decode
from lite3_state.service import State
from tools.simulate.telemetry import PACKETS


def test_shared_preference_and_late_producers():
    async def exercise(path):
        path = Path(path)
        rt = Runtime(settings=path, run=path)
        now = [30_000_000_000]
        state = State(rt, lambda: now[0])
        done = asyncio.Event()
        rob = decode(PACKETS["0x0901"])
        state_job = asyncio.create_task(state.run(done))
        a = Client(rt, "state", "admin")
        b = Client(rt, "state", "read")
        providers = {k: Client(rt, "state", "ingest") for k in ("ros1", "ros2")}
        actor = dict(name="test", role="ops", session="op", tab="first")
        seq = 0

        async def emit(version):
            nonlocal seq
            seq += 1
            now[0] += 100_000_000
            data = sample(
                rt.robot, version, "epoch" + version, seq, "/imu/data", now[0], 1.0, {"imu": rob["imu"]}
            )
            await providers[version].call("ingest", version=version, started_ns=1, samples=[data])

        async def select(mode):
            current = await b.call("sources")
            return await a.call("preference", actor=actor, preferred=mode, revision=current["revision"])

        async def active():
            return (await b.call("snapshot"))["source"]["active"]

        try:
            for _ in range(120):
                if a and rt.socket("state", "admin").exists():
                    break
                await asyncio.sleep(0.01)
            await emit("ros2")
            old = await b.call("sources")
            choice = await select("ros1")
            assert (
                choice["preferred"] == "ros1" and choice["active"] == "ros2" and "ROS1" in choice["reason"]
            )
            with pytest.raises(Problem, match="刷新"):
                await a.call(
                    "preference",
                    actor=dict(actor, tab="second"),
                    preferred="sniff",
                    revision=old["revision"],
                )
            for _ in range(3):
                await emit("ros1")
            assert await active() == "ros1"
            now[0] += 11_000_000_000
            await emit("ros2")
            assert await active() == "ros2"
            now[0] += 11_000_000_000
            assert await active() == "sniff"
            for _ in range(3):
                await emit("ros2")
            assert await active() == "ros2"
            await select("sniff")
            for _ in range(4):
                await emit("ros1")
            assert await active() == "sniff"
            await select("auto")
            assert await active() == "ros2"
            assert len((await b.call("diagnostics", actor=actor))["events"]) >= 5
        finally:
            for c in (a, b, *providers.values()):
                c.close()
            done.set()
            await state_job

    with TemporaryDirectory(prefix="switch-") as folder:
        asyncio.run(exercise(folder))
