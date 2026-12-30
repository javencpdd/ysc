"""Exercise the real gateway and time protocol over loopback. Never set a system clock."""

import asyncio
import io
import json
import os
from pathlib import Path
import sys
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest

from deploy import site
from deploy.clock import prepare
from deploy.host.manifest import FORBIDDEN
from deploy.host.provision import CONFIG
from lite3_contracts import clock_wire
from lite3_contracts.auth import Actor
from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_gateway import clock
from lite3_gateway.app import create_app
from lite3_gateway.auth import COOKIE


@pytest.fixture
def kit(monkeypatch):
    # The offline installer places this one portable module beside the scripts.
    monkeypatch.setitem(sys.modules, "clock_wire", clock_wire)
    from deploy.clock import apply_time, install, server

    return SimpleNamespace(apply_time=apply_time, install=install, server=server)


def test_profile(tmp_path):
    options = SimpleNamespace(
        robot="lite3-test",
        master="10.14.2.29",
        monitor="10.14.2.43",
        interface="enp2s0",
        hostname="lite-demo",
        source="auto",
        video=False,
        ros_domain_id=12,
        ros_master_uri="http://10.14.2.29:11311",
    )
    profile = site.create(options, tmp_path)
    assert {p.name for p in profile.iterdir()} == {*CONFIG, "accounts.json"}
    assert not any(p.stat().st_mode & 0o077 for p in profile.iterdir())
    rt = Runtime(settings=profile, production=True)
    assert rt.robot == options.robot and rt.device["motion_ip"] == options.master
    assert rt.load("gateway")["allowed_hosts"] == [options.monitor, "127.0.0.1", "localhost", "lite-demo"]
    assert rt.load("capture")["interface"] == "enp2s0"
    assert rt.load("video")["ice_address"] == options.monitor and not rt.load("video")["enabled"]
    assert rt.load("state")["preferred"] == "auto" and not rt.load("control")["commissioned"]
    assert (profile / "ros2.env").read_text().strip() == "ROS_DOMAIN_ID=12"
    with pytest.raises(FileExistsError):
        site.create(options, tmp_path)
    assert (tmp_path / "access" / options.robot / "登录信息.txt").is_file()


def test_kit(kit):
    a, b = "192.168.1.120", "192.168.1.103"
    assert kit.install.SHA256 == prepare.SHA256 and "clock.key" in FORBIDDEN
    assert f"bindaddress {a}\nallow {b}/32\n" in kit.install.chrony_config(a, b)
    assert f"NTP=\nNTP={a}\n" in kit.install.follower_config(a)
    for values in (("../x", a, b), ("ok", a, a), ("ok", "127.0.0.1", b)):
        with pytest.raises(ValueError):
            prepare.config(*values)


def test_write_receipt_without_setting_time(kit, monkeypatch, tmp_path, capsys):
    target = clock.ms()
    calls = []
    mod = kit.apply_time
    times = iter([target - 2000, target])
    monkeypatch.setattr(
        mod,
        "time",
        SimpleNamespace(
            time_ns=lambda: next(times) * 1000000,
            CLOCK_REALTIME=0,
            clock_settime_ns=lambda which, ns: calls.append((which, ns)),
        ),
    )
    monkeypatch.setattr(
        mod,
        "subprocess",
        SimpleNamespace(
            DEVNULL=None, TimeoutExpired=TimeoutError, run=lambda *a, **kw: SimpleNamespace(returncode=1)
        ),
    )
    monkeypatch.setattr(mod, "Path", lambda name: tmp_path / Path(name).name)
    monkeypatch.setattr(
        mod, "sys", SimpleNamespace(stdin=SimpleNamespace(buffer=io.BytesIO(f"{target}\n".encode())))
    )
    mod.main()
    assert calls == [(0, target * 1000000)]
    assert json.loads(capsys.readouterr().out) == dict(at_ms=target, delta_ms=2000, rtc=False)
    assert json.loads((tmp_path / "last.json").read_text()) == dict(at_ms=target, rtc=False)


def test_clock_application(kit, monkeypatch, tmp_path):
    service = kit.server
    writes = []

    def simulate(epoch):
        writes.append(epoch)
        return dict(at_ms=epoch, rtc=True)

    monkeypatch.setattr(service, "apply", simulate)
    directory = tmp_path / "lab"
    directory.mkdir()
    ip = "127.0.0.1"
    (directory / "device.json").write_text(json.dumps(dict(robot_id="lab", motion_ip=ip)))
    (directory / "gateway.json").write_text('{"tls":true}')
    key = os.urandom(32)
    (directory / "clock.key").write_bytes(key)
    app = create_app(Runtime(settings=directory, production=True), accounts={})
    instance = app.state.clock
    monkeypatch.setattr(clock, "local_sync", lambda: (ip, clock.ms()))
    state = dict(commissioned=False, armed=False, held=False, interlock_valid=True, locked=True)

    async def control(op, actor):
        assert op == "status"
        return state

    monkeypatch.setattr(app.state.services.control_info, "call", control)

    async def exercise():
        origin = "https://127.0.0.1"
        headers = {"Origin": origin, "X-Lite3-Tab": "clock-test"}
        base = origin + "/api/v2/clock"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers=headers) as c:
            assert (await c.get(base)).status_code == 401
            body = dict(epoch_ms=clock.ms(), ticket="0" * 32, confirmed=True)

            async def submit(**override):
                return await c.post(base + "/sync", json={**body, **override})

            for name in ["viewer", "operator", "ops"]:
                cookie, _ = app.state.sessions.create(name, name, False)
                c.cookies.set(COOKIE, cookie)
                result = (await c.get(base)).raise_for_status().json()
                assert result["synchronized"] and result["paired"]
                if name != "ops":
                    assert result["ticket"] is None and (await submit()).status_code == 403
            body["ticket"] = result["ticket"]
            assert (await submit(confirmed=False)).status_code == 403
            for field in state:
                state[field] = not state[field]
                assert (await submit()).json()["error"]["code"] == "clock_control"
                state[field] = not state[field]
            assert (await submit(epoch_ms=True)).status_code == 422
            assert (await submit(epoch_ms=clock.ms() + 32 * 86400000)).status_code == 422
            assert not writes
            body["ticket"] = (await c.get(base)).json()["ticket"]
            c.headers["X-Lite3-Tab"] = "different-tab"
            assert (await submit()).status_code == 409
            c.headers.update(headers)
            assert (await submit()).raise_for_status().json() == dict(
                applied_ms=body["epoch_ms"], rtc_written=True
            )
            assert (await submit()).status_code == 409
            value = (await c.get(base)).json()
            assert value["last_manual_ms"] == body["epoch_ms"] and value["rtc_written"]
            assert (await submit(ticket=value["ticket"])).json()["error"]["code"] == "clock_change"
            assert writes == [body["epoch_ms"]]

    with service.ClockServer((ip, 0), service.Request) as server:
        monkeypatch.setattr(clock, "PORT", server.server_address[1])
        server.allowed, server.robot, server.key = ip, "lab", key
        server.state = {"info": None, "last_change": float("-inf")}
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            asyncio.run(exercise())
            (directory / "clock.key").write_bytes(os.urandom(32))
            assert instance.sample()["paired"] is False
        finally:
            server.shutdown()
            thread.join()


def test_stale_source_and_expiry(tmp_path, monkeypatch):
    instance = clock.Clock(Runtime(settings=tmp_path, production=False))
    assert not instance.sample()["paired"]
    instance.key = tmp_path / "clock.key"
    instance.key.write_bytes(os.urandom(32))
    monkeypatch.setattr(instance, "exchange", lambda: dict(ms=clock.ms(), last=None))
    monkeypatch.setattr(clock, "local_sync", lambda: (instance.master, clock.ms() - 120000))
    assert not instance.sample()["synchronized"]
    actor = Actor("ops", "ops", "session", "tab")

    async def run():
        monkeypatch.setattr(clock, "local_sync", lambda: ("192.168.100.7", clock.ms()))
        assert (await instance.status(actor))["ticket"] is None
        instance.tickets[("session", "tab")] = (0, "0" * 32, clock.ms())
        with pytest.raises(Problem, match="预览已失效"):
            await instance.set(actor, "0" * 32, clock.ms())

    asyncio.run(run())


def test_fresh_monitor_bootstrap_and_restore(kit, monkeypatch, tmp_path):
    mod = kit.install
    config = prepare.config("lite3-sim", "10.0.0.120", "10.0.0.103")
    station = tmp_path / config["robot_id"]
    key = os.urandom(32)
    drop = tmp_path / "test.conf"
    calls = []
    monkeypatch.setattr(mod, "DROP", drop)
    monkeypatch.setattr(mod, "Path", lambda name: tmp_path)
    monkeypatch.setattr(mod, "system", lambda *cmd: calls.append(cmd))
    monkeypatch.setattr(mod, "atomic", lambda path, data, *meta: path.write_bytes(data))
    monkeypatch.setattr(mod, "paired_time", lambda *args: mod.time.time())
    reply = SimpleNamespace(stratum=10, leap=3, tx_time=mod.time.time())
    ntp = SimpleNamespace(request=lambda *args, **kwargs: reply)
    monkeypatch.setitem(sys.modules, "ntplib", SimpleNamespace(NTPClient=lambda: ntp))

    def read(args, **kwargs):
        return "ServerAddress=" + config["motion_ip"] if args[1] == "show-timesync" else "yes"

    monkeypatch.setattr(mod, "subprocess", SimpleNamespace(check_output=read))
    with pytest.raises(SystemExit, match="NTP"):
        mod.install_monitor(config, key, bootstrap=True)
    assert not drop.exists() and not calls
    reply.leap = 0
    mod.install_monitor(config, key, bootstrap=True)
    assert config["motion_ip"] in drop.read_text() and not station.exists()
    with pytest.raises(SystemExit, match="已有安装"):
        mod.install_monitor(config, key, bootstrap=True)
    station.mkdir()
    (station / "device.json").write_text(json.dumps(config))
    mod.install_monitor(config, key)
    assert (station / "clock.key").read_bytes() == key
    with pytest.raises(SystemExit, match="已有其他配对密钥"):
        mod.install_monitor(config, os.urandom(32))
    drop.write_text("previous")

    def failure(*args, **kwargs):
        raise OSError("simulated timedatectl failure")

    monkeypatch.setattr(mod.subprocess, "check_output", failure)
    with pytest.raises(OSError, match="timedatectl"):
        mod.install_monitor(config, key)
    assert drop.read_text() == "previous"
    assert calls[-1] == ("restart", "systemd-timesyncd.service")
