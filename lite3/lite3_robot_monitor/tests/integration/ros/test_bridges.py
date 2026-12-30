"""Check ROS discovery, process handshakes and recovery without either ROS installation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_ipc.framing import encode
from lite3_ros_adapter.bridge_service import Bridge
from lite3_ros_adapter.environment import command, options


@pytest.mark.parametrize("have1,have2", [(False, False), (True, False), (False, True), (True, True)])
def test_installations_and_argument_isolation(tmp_path, monkeypatch, have1, have2):
    rt = Runtime(settings=tmp_path)
    cfg = rt.load("publishers")
    monkeypatch.delenv("LITE3_ROS_DIR", raising=False)
    monkeypatch.setenv("ROS_DOMAIN_ID", "97")
    monkeypatch.setenv("ROS_MASTER_URI", "inherited")
    monkeypatch.setenv("ROS_DISTRO", "unexpected")
    (tmp_path / "ros1.env").write_text("ROS_MASTER_URI=http://127.0.0.1:11312\nROS_IP=127.0.0.1\n")
    (tmp_path / "ros2.env").write_text("ROS_DOMAIN_ID=67\nROS_LOCALHOST_ONLY=1\n")
    a, b = options(rt, "ros1"), options(rt, "ros2")
    assert a["ROS_MASTER_URI"].endswith(":11312") and "ROS_DOMAIN_ID" not in a
    assert b["ROS_DOMAIN_ID"] == "67" and "ROS_MASTER_URI" not in b
    assert not any("ROS_DISTRO" in env for env in (a, b))
    for version, present in (("ros1", have1), ("ros2", have2)):
        setup = tmp_path / (version + "setup.bash")
        cfg["setup"][version] = str(setup)
        if present:
            setup.touch()
        for task in ["bridge", "publisher"]:
            if present:
                argv = command(rt, cfg, version, task)
                assert argv[-1].endswith("/" + task + ".py") and argv[-3] == version[-1]
                assert version in argv[-1] and argv[-4] == str(setup)
            else:
                with pytest.raises(Problem) as failure:
                    command(rt, cfg, version, task)
                assert failure.value.code == "not_installed"


def test_foxy_cross_user_transport(tmp_path, monkeypatch):
    rt = SimpleNamespace(root=tmp_path, config=tmp_path, production=True)
    key = "FASTRTPS_DEFAULT_PROFILES_FILE"
    monkeypatch.setenv(key, "/tmp/other-profile")
    assert key not in options(rt, "ros1")
    with pytest.raises(Problem, match="缺少 ROS2 传输配置"):
        options(rt, "ros2")
    profile = tmp_path / "defaults/fastdds-udp.xml"
    profile.parent.mkdir()
    profile.touch()
    assert options(rt, "ros2")[key] == str(profile)
    for override in ("ROS_LOCALHOST_ONLY=1", "RMW_IMPLEMENTATION=rmw_cyclonedds_cpp"):
        (tmp_path / "ros2.env").write_text(override)
        assert key not in options(rt, "ros2")


def test_waiting_master_is_distinct_from_missing_producers(tmp_path, monkeypatch):
    async def check():
        rt = Runtime(settings=tmp_path, run=tmp_path)
        svc = Bridge(rt, "ros1")
        monkeypatch.setattr("lite3_ros_adapter.bridge_service.command", lambda *args: [])
        monkeypatch.setattr("lite3_ros_adapter.bridge_service.master", AsyncMock(return_value=None))
        task = asyncio.create_task(svc.supervise())
        await asyncio.sleep(0)
        assert svc.status()["state"] == "waiting_master"
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        stream = asyncio.StreamReader()
        waiting = dict(event="batch", samples=[], started_ns=1, metrics={"ros": "foxy", "mixed": False})
        stream.feed_data(encode(waiting))
        second = Bridge(rt, "ros2")
        job = asyncio.create_task(second.listen(SimpleNamespace(stdout=stream), {}, None, 1))
        try:
            await asyncio.sleep(0.02)
            assert second.status()["state"] == "waiting_data"
            for seq in (1, 2):
                stream.feed_data(
                    encode(
                        dict(
                            waiting,
                            metrics=None,
                            samples=[dict(producer_id="ros2", seq=seq, payload={"imu": {}})],
                        )
                    )
                )
            await asyncio.sleep(0.02)
            assert second.status()["state"] == "ready" and second.latest["samples"][0]["seq"] == 2
            assert second.overwritten == 1
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    asyncio.run(check())


@pytest.mark.parametrize(
    "metrics", [None, {"ros": "noetic", "mixed": False}, {"ros": "foxy", "mixed": True}]
)
def test_unidentified_or_mixed_child_never_reaches_ingest(tmp_path, metrics):
    async def check():
        reader = asyncio.StreamReader()
        reader.feed_data(encode(dict(event="batch", samples=[], started_ns=1, metrics=metrics)))
        svc = Bridge(Runtime(settings=tmp_path), "ros2")
        with pytest.raises(Problem) as result:
            await svc.listen(SimpleNamespace(stdout=reader), {}, None, 1)
        assert result.value.code == "environment" and svc.latest is None

    asyncio.run(check())


def test_master_change_requests_fresh_registration(tmp_path, monkeypatch):
    async def check():
        reader = asyncio.StreamReader()
        reader.feed_data(
            encode(dict(event="batch", samples=[], started_ns=1, metrics={"ros": "noetic", "mixed": False}))
        )
        svc = Bridge(Runtime(settings=tmp_path), "ros1")
        monkeypatch.setattr("lite3_ros_adapter.bridge_service.master", AsyncMock(return_value=8))
        with pytest.raises(Problem) as result:
            await svc.listen(SimpleNamespace(stdout=reader), {}, 7, 1)
        assert result.value.code == "waiting_master"

    asyncio.run(check())
