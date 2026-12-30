"""Synthetic UDP -> shared capture -> state -> live HTTP and WebSocket -> field expiry."""

import asyncio
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time

import httpx
import uvicorn
import websockets

from lite3_capture.broker import Broker
from lite3_contracts.config import Runtime
from lite3_gateway.app import create_app
from lite3_gateway.auth import account
from lite3_state.service import State
from tools.simulate.loopback_receiver import LoopbackReceiver
from tools.simulate.telemetry import send_samples
from tools.inspect.control_packets import summarize


async def until(ws, check, seconds=6):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        snapshot = json.loads(await asyncio.wait_for(ws.recv(), 2))
        if snapshot.get("fields") and check(snapshot["fields"]):
            return snapshot
    raise AssertionError("未收到符合条件的快照")


async def exercise(folder, listener):
    (folder / "state.json").write_text('{"preferred":"sniff"}')
    rt = Runtime(settings=folder, run=folder / "run", data=folder / "data", production=False)
    pair = LoopbackReceiver()
    broker = Broker(rt, rt.load("capture"), pair)
    state = State(rt)
    stop, drain = asyncio.Event(), asyncio.Event()
    app = create_app(rt, {"sim": account("simulation-only", "ops")})
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="error"))
    jobs = [
        asyncio.create_task(job)
        for job in (
            broker.run(stop),
            state.run(stop),
            send_samples(pair, drain),
            server.serve(sockets=[listener]),
        )
    ]
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.02)
        assert server.started
        addr = "127.0.0.1:" + str(listener.getsockname()[1])
        base = "http://" + addr
        headers = {"Origin": base, "X-Lite3-Tab": "smoke-test"}
        async with httpx.AsyncClient(
            base_url=base + "/api/v2/", headers=headers, trust_env=False
        ) as client:
            login = await client.post("auth/login", json=dict(name="sim", password="simulation-only"))
            assert login.status_code == 200
            async with websockets.connect(
                "ws://" + addr + "/ws/v2/state",
                origin=base,
                extra_headers={"Cookie": "lite3_monitor=" + client.cookies["lite3_monitor"]},
            ) as ws:
                fresh = await until(
                    ws,
                    lambda f: all(
                        f[k]["quality"] == "fresh"
                        for k in ("imu", "joint_angle", "joint_velocity", "battery")
                    ),
                )
                assert fresh["source"]["active"] == "sniff"
                assert len(fresh["fields"]["joint_angle"]["value"]) == 12
                assert fresh["fields"]["battery"]["value"] == 63
                assert fresh["fields"]["basic_state"]["value"] == "力控状态"
                assert pair.stream.getsockname()[0] == pair.producer.getpeername()[0] == "127.0.0.1"
                assert broker.stats.opens == 1
                response = await client.get("snapshot")
                assert response.json()["fields"]["battery"]["topic"] == "0x0901"
                assert (await client.get("diagnostics/raw")).json()["rows"]
                drain.set()
                partial = await until(ws, lambda f: f["imu"]["quality"] == "stale")
                assert partial["fields"]["battery"]["quality"] == "fresh"
                expired = await until(ws, lambda f: f["battery"]["quality"] == "stale")
                assert all(item["value"] is None for item in expired["fields"].values())
                assert not (await client.get("health")).json()["ready"]
                assert expired["source_epoch"] == fresh["source_epoch"]
    finally:
        drain.set()
        server.should_exit = True
        stop.set()
        await asyncio.wait_for(asyncio.gather(*jobs), 5)
    assert pair.stream is pair.producer is None and not broker.running


def test_end_to_end_and_expiry():
    with TemporaryDirectory(prefix="lite3-") as folder, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        asyncio.run(exercise(Path(folder), listener))


def test_audit_summary_omits_payload():
    example = [dict(id=1, action="simulated", result="fixture", packets=["aabb", "aabb", "ccee"])]
    assert list(summarize(example)) == [
        dict(id=1, action="simulated", result="fixture", packets=3, bytes=6, distinct=2, name=None)
    ]
