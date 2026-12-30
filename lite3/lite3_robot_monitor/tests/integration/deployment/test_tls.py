"""Check the operator's actual HTTPS, redirect and WSS flow using only a local test certificate."""

import asyncio
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory

import httpx
import pytest

from deploy.host.provision import generate_tls
from lite3_capture.broker import Broker
from lite3_contracts.config import Runtime
from lite3_control.audit import Audit
from lite3_control.authority import Authority
from lite3_control.interlock import Interlock
from lite3_control.service import Service
from lite3_gateway.__main__ import create_server
from lite3_gateway.app import create_app
from lite3_gateway.auth import account
from lite3_publishd.supervisor import Supervisor
from lite3_state.service import State
from lite3_video.pipeline import Disabled
from lite3_video.service import VideoService
from tests.hardware import console_check
from tests.performance import telemetry
from tools.simulate.console import NoNetwork, Synthetic, sensors


def read_site(base, plain):
    with httpx.Client(trust_env=False, follow_redirects=False) as bookmarks:
        for path in ("/", "/monitor", "/console", "/diagnostics", "/video", "/control", "/api/v2/live"):
            reply = bookmarks.get(plain + path)
            assert reply.status_code == 307
            assert reply.headers["location"] == base + ("/" if path.startswith("/api/") else path)
            assert reply.content == b""
        reply = bookmarks.head(plain + "/")
        assert reply.status_code == 307 and reply.headers["location"] == base + "/"
        with pytest.raises(httpx.TransportError):
            bookmarks.get(plain, headers={"Host": "unlisted.test"})
        with pytest.raises(httpx.TransportError):
            bookmarks.post(plain + "/api/v2/auth/login")
    app = console_check.Console("dev")
    app.login()
    try:
        app.idle()
        assert app.api.get(base + "/control").text == "<body>Lite3 test shell</body>"
        assert app.api.build_request("GET", plain).headers.get("cookie") is None
        with telemetry.open_channel(app) as channel:
            reader = telemetry.Receiver("ros2", False)
            for i in range(5):
                reader.frame(json.loads(channel.recv(timeout=2)), i / 10)
            assert reader.count == 5 and reader.missing == reader.wrong == 0
        app.set_preferred("sniff")
        console_check.wait(lambda: app.active("sniff", True, "sniff"), "没有新鲜的旁路状态", 5)
        app.restore()
    finally:
        app.close()


async def exercise(folder, listener, redirect_port, monkeypatch):
    port = listener.getsockname()[1]
    base = "https://127.0.0.1:" + str(port)
    for module in (console_check, telemetry):
        monkeypatch.setattr(module, "ACCESS", folder)
        monkeypatch.setattr(module, "ORIGIN", base)
    (folder / "gateway.json").write_text(
        json.dumps(
            dict(
                port=port,
                host="127.0.0.1",
                allowed_hosts=["127.0.0.1", "localhost"],
                tls=True,
                redirect_port=redirect_port,
            )
        )
    )
    (folder / "state.json").write_text('{"preferred":"ros2"}')
    (folder / "video.json").write_text('{"enabled":true}')
    (folder / "登录信息.txt").write_text("账号 ops\n口令 simulation-only\n")
    generate_tls(folder, folder)
    rt = Runtime(settings=folder, run=folder / "r", data=folder / "data", production=False)
    state = State(rt)
    lock = Interlock(folder / "test-lock.json", rt.robot)
    lock.store(True)
    control = Authority(rt.load("control"), NoNetwork(), lock, Audit(folder / "audit.db"))
    engine = Disabled()
    engine.available = True  # The test exercises idle metrics only. No camera or media connection.
    stop = asyncio.Event()
    services = [
        state,
        Broker(rt, rt.load("capture"), Synthetic()),
        Supervisor(rt),
        Service(rt, control),
        VideoService(rt, engine),
    ]
    web = folder / "web"
    web.mkdir()
    (web / "index.html").write_text("<body>Lite3 test shell</body>")
    app = create_app(rt, {"ops": account("simulation-only", "ops")}, web=web, redirect=True)
    server = create_server(app)
    jobs = [asyncio.create_task(s.run(stop)) for s in services]
    source = asyncio.create_task(sensors(state, "ros2"))
    api = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        for _ in range(150):
            if server.started and all(
                v["state"] != "offline"
                for k, v in state.registry.describe(state.clock()).items()
                if k != "ros1-bridge"
            ):
                break
            await asyncio.sleep(0.03)
        assert server.started
        await asyncio.get_running_loop().run_in_executor(
            None, read_site, base, "http://127.0.0.1:" + str(redirect_port)
        )
        assert control.sent == 0
    finally:
        server.should_exit = True
        await api
        source.cancel()
        await asyncio.gather(source, return_exceptions=True)
        stop.set()
        await asyncio.gather(*jobs)


@pytest.mark.parametrize("same_port", [False, True], ids=["separate-ports", "shared-port"])
def test_device_certificate_redirect_and_push(monkeypatch, same_port):
    with TemporaryDirectory(dir="/tmp") as folder, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        redirect_port = listener.getsockname()[1]
        if not same_port:
            with socket.socket() as second:
                second.bind(("127.0.0.1", 0))
                redirect_port = second.getsockname()[1]
        asyncio.run(exercise(Path(folder), listener, redirect_port, monkeypatch))
