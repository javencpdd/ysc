"""Cross-distribution Jetson smoke test. No hardware access, production graph or robot output."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import time

from lite3_capture.broker import Broker
from lite3_contracts.config import Runtime
from lite3_ipc.client import Client
from lite3_publishd.supervisor import Supervisor
from lite3_ros_adapter.environment import command, options, terminate
from lite3_ros_adapter.bridge_service import Bridge
from lite3_state.service import State

HERE = Path(__file__).resolve().parent
PACKETS = list(
    map(bytes.fromhex, json.loads((HERE.parent / "fixtures/telemetry/samples.json").read_text()).values())
)
ACTOR = dict(name="test", role="ops", session="a", tab="b")


class Synthetic:
    def open(self):
        pass

    def close(self):
        pass

    def drain(self, broker):
        for packet in PACKETS:
            broker.offer(packet, time.monotonic_ns(), time.time())

    def drops(self):
        return 0


async def peer(rt, v):
    cfg = rt.load("publishers")
    argv = command(rt, cfg, v, "publisher")
    argv[-1] = str(HERE / "ros_peer.py")
    return await asyncio.create_subprocess_exec(*argv, env=options(rt, v), start_new_session=True)


async def wait(predicate, note, limit=40):
    end = time.monotonic() + limit
    while not predicate():
        if time.monotonic() > end:
            raise RuntimeError("timeout " + note)
        await asyncio.sleep(0.1)
    print("PASS", note, flush=True)


async def check(tmp):
    tmp = Path(tmp)
    os.environ.update(LITE3_PRODUCTION="0", LITE3_CONFIG_DIR=str(tmp), LITE3_RUN_DIR=str(tmp / "r"))
    (tmp / "isolated").touch()
    (tmp / "publishers.json").write_text('{"native":true,"status_input":"native","startup_seconds":30}')
    (tmp / "state.json").write_text('{"startup_seconds":30,"stale_seconds":1.0}')
    (tmp / "ros1.env").write_text("ROS_IP=127.0.0.1\nROS_MASTER_URI=http://127.0.0.1:1\n")
    (tmp / "ros2.env").write_text("ROS_LOCALHOST_ONLY=1\nROS_DOMAIN_ID=63\n")
    rt = Runtime()
    state = State(rt)
    broker = Broker(rt, rt.load("capture"), Synthetic())
    supervisor = Supervisor(rt)
    stopping = asyncio.Event()
    read = Client(rt, "state", "read")
    admin = Client(rt, "state", "admin")
    pub = Client(rt, "publishd", "admin", timeout=4)
    versions = ("ros1", "ros2")
    peers, tasks = [], []
    bridges = [Bridge(rt, v) for v in versions]

    async def enable(v, want):
        current = await pub.call("status", actor=ACTOR)
        return await pub.call("set", version=v, enabled=want, revision=current[v]["revision"], actor=ACTOR)

    try:
        for v in versions:
            peers.append(await peer(rt, v))
        await wait(lambda: all((tmp / ("ready" + v[-1])).exists() for v in versions), "isolated peers")
        for svc in (state, broker, supervisor, *bridges):
            tasks.append(asyncio.create_task(svc.run(stopping)))
        await wait(
            lambda: all(state.candidates[v].fresh(time.monotonic_ns()) for v in versions), "dual bridge"
        )
        assert not any(w.enabled for w in supervisor.workers.values())
        assert not broker.running
        for v in versions:
            source = await read.call("sources")
            await admin.call("preference", actor=ACTOR, preferred=v, revision=source["revision"])
            snap = await read.call("snapshot")
            assert snap["source"]["active"] == v
            fields = snap["fields"]
            assert abs(fields["imu"]["value"]["roll"] - 1.57079632679) < 1e-5
            assert fields["odometry"]["value"]["position"]["x"] == 1.75
            assert len(fields["joint_angle"]["value"]) == 12
            assert fields["joint_velocity"]["quality"] == "unavailable"
            assert fields["battery"]["value"] is None
            await enable(v, True)
            await enable(v, True)
        await wait(
            lambda: all((tmp / ("pass" + v[-1])).exists() for v in versions),
            "all native and V1 subscribers",
        )
        await wait(
            lambda: all(state.candidates[v].upstream for v in versions), "native status upstream identity"
        )
        assert broker.stats.opens == 1 and broker.running and set(broker.demands) == {"status"}
        pub.close()
        await asyncio.sleep(1.1)
        statuses = await pub.call("status", actor=ACTOR)
        print(json.dumps(statuses, ensure_ascii=False), flush=True)
        assert all(w["sent"] >= 4 for w in statuses.values())
        await enable("ros2", False)
        await asyncio.sleep(3.2)
        assert (await read.call("snapshot"))["fields"]["battery"]["quality"] == "stale"
        assert supervisor.workers["ros1"].ready and not supervisor.workers["ros2"].enabled
        (tmp / "disconnect2").touch()
        await wait(
            lambda: state.router.active == "ros1", "ROS2 disconnect despite active ROS1 publisher", 6
        )
        assert (await read.call("snapshot"))["fields"]["battery"]["value"] == 63
        (tmp / "disconnect1").touch()
        await wait(
            lambda: state.router.active == "sniff" and set(broker.demands) == {"status", "full"},
            "dual fallback",
            6,
        )
        assert broker.stats.opens == 1
        (tmp / "disconnect2").unlink()
        await wait(lambda: state.router.active == "ros2", "preferred recovery", 6)
        await enable("ros1", False)
        await wait(lambda: not broker.running, "all off and feed released", 4)
        assert all(not w.enabled and w.process is None for w in supervisor.workers.values())
        assert all(not b.metrics.get("mixed", True) for b in bridges)
        print("ISOLATED_ROS_PASS", flush=True)
    except BaseException:
        print(
            "diagnostics",
            [(b.state, b.detail, b.metrics) for b in bridges],
            supervisor.status(),
            flush=True,
        )
        print(
            "inputs",
            {k: v.describe(time.monotonic_ns(), True) for k, v in state.candidates.items()},
            flush=True,
        )
        raise
    finally:
        read.close()
        admin.close()
        pub.close()
        stopping.set()
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    print("job exit", result)
        (tmp / "stop").touch()
        for process in peers:
            try:
                await asyncio.wait_for(process.wait(), 4)
            except asyncio.TimeoutError:
                await terminate(process)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="lite3-ros-") as temp:
        asyncio.run(check(temp))
