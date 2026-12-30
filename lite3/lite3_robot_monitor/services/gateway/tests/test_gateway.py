import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from lite3_contracts.config import Runtime
from lite3_gateway.app import create_app
from lite3_gateway.auth import account
from lite3_gateway.clients import Services
from lite3_gateway.routes import control
from lite3_gateway.ws.snapshot_writer import Hub

ORIGIN = {"Origin": "http://localhost", "X-Lite3-Tab": "test-tab-one"}
PASS = "offline-sample-only"


def create(tmp_path):
    rt = Runtime(settings=tmp_path, run=tmp_path)
    clients = Services(rt)
    for key, service in vars(clients).items():
        if hasattr(service, "call"):
            service.call = AsyncMock(return_value={"ok": True})
    clients.snapshots.call.return_value = dict(source={"age_ms": 1, "quality": "ready"}, mono_ns=1, seq=4)
    users = {role: account(PASS, role) for role in ("viewer", "ops", "operator")}
    app = create_app(rt, users, clients)
    return app, clients


def login(c, role):
    res = c.post("/api/v2/auth/login", json={"name": role, "password": PASS}, headers=ORIGIN)
    assert res.status_code == 200 and res.json()["role"] == role
    assert "HttpOnly" in res.headers["set-cookie"] and "SameSite=strict" in res.headers["set-cookie"]


def test_origin_session_and_ws(tmp_path):
    app, services = create(tmp_path)
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/api/v2/live").json()["alive"]
        assert client.get("/api/v2/health").status_code == 401
        assert client.post("/api/v2/auth/login", json={}).status_code == 403
        assert (
            client.post(
                "/api/v2/auth/login", headers=ORIGIN, json={"name": "ops", "password": "bad"}
            ).status_code
            == 401
        )
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            "ws://localhost/ws/v2/state", headers=ORIGIN
        ):
            pass
        login(client, "viewer")
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            "ws://localhost/ws/v2/state", headers={"Origin": "http://other"}
        ):
            pass
        with client.websocket_connect("ws://localhost/ws/v2/state", headers=ORIGIN) as ws:
            assert ws.receive_json()["seq"] == 4
        assert client.post("/api/v2/auth/logout", headers=ORIGIN).status_code == 200
        assert client.get("/api/v2/snapshot").status_code == 401
        assert services.stop.call.call_args.args == ("disconnect",)


@pytest.mark.parametrize("password", ["x", "口令" * 80])
def test_login_password_lengths(tmp_path, password):
    app, _ = create(tmp_path)
    app.state.sessions.accounts["example"] = account(password, "admin")
    with TestClient(app, base_url="http://localhost", headers=ORIGIN) as client:
        endpoint = "/api/v2/auth/login"
        assert client.post(endpoint, json={"name": "example", "password": ""}).status_code == 422
        result = client.post(endpoint, json={"name": "example", "password": password})
        assert result.status_code == 200 and result.json()["role"] == "admin"


@pytest.mark.parametrize(
    "role,settings,motion", [("viewer", False, False), ("operator", False, True), ("ops", True, False)]
)
def test_roles(tmp_path, role, settings, motion):
    app, services = create(tmp_path)
    with TestClient(app, base_url="http://localhost", headers=ORIGIN) as c:
        login(c, role)
        assert c.get("/api/v2/snapshot").status_code == 200
        assert c.get("/api/v2/publishers").status_code == 200
        assert (
            c.put("/api/v2/sources/preference", json={"preferred": "sniff", "revision": "1"}).status_code
            == 200
        ) == settings
        assert (
            c.put("/api/v2/publishers/ros1", json={"enabled": True, "revision": "1"}).status_code == 200
        ) == settings
        assert (c.get("/api/v2/diagnostics").status_code == 200) == settings
        for action in ("acquire", "heartbeat", "initialize", "home", "stand", "sit", "enable_drive"):
            assert (
                c.post(f"/api/v2/control/{action}", json={"confirm": True}).status_code == 200
            ) == motion
        assert (c.post("/api/v2/control/estop", json={}).status_code == 200) == (motion or settings)
        assert c.post("/api/v2/control/raw", json={}).status_code == 422
        loopback = c.post("/api/v2/control/udp-loopback", json={"packet": "A0"})
        if motion:
            assert loopback.status_code == 200
            assert loopback.json() == {"packet": "a0", "bytes": 1}
        else:
            assert loopback.status_code == 403
        assert c.post("/api/v2/control/velocity", json={"actor": {"role": "admin"}}).status_code == 422
        assert (
            c.put("/api/v2/publishers/ros2", json={"enabled": "false", "revision": "1"}).status_code == 422
        )
        assert (
            c.post(
                "/api/v2/video/sessions",
                json={
                    "camera_id": "a",
                    "profile_id": "p15",
                    "request_id": "test-request",
                    "url": "unwanted",
                },
            ).status_code
            == 422
        )
        assert c.get("/api/v2/snapshot", headers={"Host": "unapproved.local"}).status_code == 400
        for op in ("NaN", "1e500"):
            assert (
                c.post(
                    "/api/v2/control/velocity",
                    content='{"velocity":[' + op + ",0,0]}",
                    headers={"Content-Type": "application/json"},
                ).status_code
                == 400
            )
        assert services.admin.call.await_count == int(settings)


def test_udp_loopback_packet_validation(tmp_path):
    app, services = create(tmp_path)
    app.state.sessions.accounts["admin"] = account(PASS, "admin")
    with TestClient(app, base_url="http://localhost", headers=ORIGIN) as client:
        path = "/api/v2/control/udp-loopback"
        assert client.post(path, json={"packet": "00"}).status_code == 401
        login(client, "admin")
        assert (
            client.post(path, json={"packet": "00"}, headers={"Origin": "http://other"}).status_code == 403
        )
        packet = "BADC" * 512
        reply = client.post(path, json={"packet": packet})
        assert reply.status_code == 200
        assert reply.json() == {"packet": packet.lower(), "bytes": 1024}
        for invalid in (
            {"packet": ""},
            {"packet": "0"},
            {"packet": "abcd\n"},
            {"packet": "0x00"},
            {"packet": "ff 00"},
            {"packet": "zz"},
            {"packet": "00" * 1025},
            {"packet": 42},
            {"packet": "00", "host": "127.0.0.1"},
            {"packet": "00", "port": 1234},
        ):
            reply = client.post(path, json=invalid)
            assert reply.status_code == 422
            assert reply.json()["error"]["code"] == "validation"
        services.control.call.assert_not_awaited()
        services.control_info.call.assert_not_awaited()
        services.stop.call.assert_not_awaited()


def test_udp_loopback_transport_errors(tmp_path, monkeypatch):
    app, _ = create(tmp_path)
    echo = AsyncMock()
    monkeypatch.setattr(control, "_echo_local_udp", echo)
    with TestClient(app, base_url="http://localhost", headers=ORIGIN) as client:
        login(client, "operator")
        path = "/api/v2/control/udp-loopback"
        for error, status, code in (
            (asyncio.TimeoutError, 504, "udp_loopback_timeout"),
            (OSError, 503, "udp_loopback_failed"),
            (None, 503, "udp_loopback_mismatch"),
        ):
            echo.side_effect = error
            echo.return_value = b"\x11"
            result = client.post(path, json={"packet": "00"})
            assert result.status_code == status
            assert result.json()["error"]["code"] == code


def test_slow_ws_isolation():
    async def run():
        seq = 0

        async def call(_):
            nonlocal seq
            seq += 1
            return {"seq": seq, "mono_ns": 1, "source": {"quality": "waiting", "age_ms": None}}

        hub = Hub(SimpleNamespace(call=call), 100, 0.05)
        fast = [AsyncMock() for _ in range(3)]

        async def blocked(text):
            await asyncio.sleep(5)

        jobs = [asyncio.create_task(hub.run())]
        for ws in fast + [SimpleNamespace(send_text=blocked)]:
            jobs.append(asyncio.create_task(hub.write(ws, lambda: True)))
        try:
            await asyncio.wait_for(jobs[-1], 1)
            assert hub.replaced >= 4 and hub.timeouts == 2
            assert all(x.send_text.await_count >= 7 for x in fast)
            assert len(hub.connections) == 3
            assert all(x.slot.qsize() <= 1 for x in hub.connections)
        finally:
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

    asyncio.run(run())
