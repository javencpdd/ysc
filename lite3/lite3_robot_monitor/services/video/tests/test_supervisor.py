import asyncio
from pathlib import Path
import sys

import pytest

from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_video import supervisor
from lite3_video.supervisor import Supervisor, create_engine


def build(tmp_path):
    rt = Runtime(settings=tmp_path)
    entry = Path(__file__).resolve().parents[3] / "tests/fixtures/video/worker.py"
    return Supervisor(rt.device, rt.load("video"), (sys.executable, "-B", str(entry)))


def test_startup_reports_timeout_separately_from_missing_components(tmp_path, monkeypatch):
    (tmp_path / "video.json").write_text('{"enabled":true}')
    rt = Runtime(settings=tmp_path)
    monkeypatch.setattr(supervisor, "PROBE_TIMEOUT", 0.5)
    for command, reason in (
        ("raise SystemExit(0)", ""),
        ("raise SystemExit(2)", supervisor.MISSING),
        ("raise SystemExit(1)", supervisor.PROBE_FAILED),
        ("import time; time.sleep(60)", supervisor.PROBE_TIMED_OUT),
    ):
        monkeypatch.setattr(supervisor, "COMMAND", (sys.executable, "-c", command))
        engine = asyncio.run(create_engine(rt))
        assert engine.available == (not reason)
        assert engine.reason == reason


def test_no_demand_no_worker_and_shared_camera(tmp_path):
    async def check():
        assert not (await create_engine(Runtime(settings=tmp_path))).available
        service = build(tmp_path)
        try:
            await service.poll()
            assert service.describe()["workers"] == 0
            assert await asyncio.gather(service.offer("A", "p5"), service.offer("B", "p5")) == [
                "test",
                "test",
            ]
            proc = service.proc
            await service.answer("B", "mock")
            assert service.describe()["source_starts"] == 1
            assert service.describe()["workers"] == 1
            assert service.describe()["peers"] == 2
            await service.prepare_change("A", "p15")
            assert service.proc is proc and len(service.describe()["branches"]) == 2
            assert service.metrics("A")["profile"] == "p15"
            await service.release("B")
            assert service.describe()["peers"] == 1 and service.proc is proc
            await service.release("A")
            assert service.proc is None and proc.returncode == 0
            assert service.describe()["workers"] == service.describe()["inputs"] == 0
            await service.offer("C", "p10")
            assert service.describe()["source_starts"] == 2
        finally:
            await service.close()

    asyncio.run(check())


def test_crash_and_missing_camera_invalidate_only_media(tmp_path):
    async def check():
        service = build(tmp_path)
        try:
            with pytest.raises(Problem, match="没有输入"):
                await service.offer("A", "absent")
            assert service.proc is None
            await service.offer("B", "p10")
            service.proc.kill()
            await service.proc.wait()
            await service.poll()
            assert service.proc is None
            assert service.error("B")
            with pytest.raises(Problem, match="会话"):
                await service.answer("B", "mock")
            await service.offer("C", "p10")
            await service.release("B")
            assert service.describe()["peers"] == 1 and not service.error("C")
            assert service.describe()["worker_failures"] == 1
        finally:
            await service.close()

    asyncio.run(check())


def test_stuck_native_plugin_is_reaped(tmp_path):
    async def check():
        service = build(tmp_path)
        try:
            with pytest.raises(Problem, match="超时"):
                await asyncio.wait_for(service.offer("A", "blocked"), 6)
            assert service.proc is None and service.describe()["workers"] == 0
            await service.offer("B", "p10")
            assert service.describe()["peers"] == 1
        finally:
            await service.close()

    asyncio.run(check())
