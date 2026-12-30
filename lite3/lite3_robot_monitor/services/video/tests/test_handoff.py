"""Exercise switching and teardown without opening a camera, codec or network socket."""

import asyncio
from dataclasses import asdict
from unittest.mock import AsyncMock, Mock

import pytest

from lite3_contracts.auth import Actor
from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_video.handoff import Handoff
from lite3_video.pipeline import Pipeline
from lite3_video.service import VideoService

A = Actor("local", "viewer", "session-one", "tab-1")
B = Actor("other", "ops", "session-two", "tab-2")


class Branch:
    def __init__(self, config):
        self.key = config["id"]
        self.peers = {}
        self.attached = False

    def attach(self, graph, tee):
        self.attached = True
        if self.key == "broken":
            raise RuntimeError("encoder error")
        for route in self.peers.values():
            route.frame(self.key, "first delta", False)
            route.frame(self.key, "new key", True)

    def detach(self, graph, tee):
        assert not self.peers
        self.attached = False

    def add(self, sid, route):
        self.peers[sid] = route

    def remove(self, sid):
        self.peers.pop(sid, None)


def pipeline(budget, second=False):
    obj = Pipeline.__new__(Pipeline)
    obj.cfg = {"max_branches": budget}
    obj.profiles = {key: {"id": key} for key in ("p15", "p10", "p5", "broken")}
    obj.Branch = Branch
    obj.graph, obj.tee, obj.Gst, obj.input_pad = Mock(), Mock(), Mock(), Mock()
    obj.input_id = 1
    obj.branches = {}
    obj.peers = {}
    for name in ["one", "two"] if second else ["one"]:
        route = Handoff("p15", Mock(frame=Mock(return_value=True)))
        obj.peers[name] = "p15", route
        obj._branch("p15", (name, route))
    return obj


def test_keyframe_handoff_and_timeout():
    async def test():
        peer = Mock(frame=Mock(side_effect=[True, False, True, True, True]))
        route = Handoff("p10", peer)
        route.select("p5")
        route.frame("p10", "old", False)
        route.frame("p5", "new delta", False)
        route.frame("p5", "busy", True)
        assert route.current == "p10"
        route.frame("p10", "old again", False)
        route.frame("p5", "new key", True)
        route.frame("p10", "retired", True)
        route.frame("p5", "next delta", False)
        assert await route.wait("p5", 0)
        assert [call.args[0] for call in peer.frame.call_args_list] == [
            "old",
            "busy",
            "old again",
            "new key",
            "next delta",
        ]
        route.select("p15")
        assert not await route.wait("p15", 0)
        route.frame("p15", "late key", True)
        assert route.current == "p5" and peer.frame.call_count == 5

    asyncio.run(test())


@pytest.mark.parametrize("budget,shared", [(1, False), (2, False), (2, True)])
def test_switch_preserves_connection_and_only_reaps_unused_branches(budget, shared):
    async def test():
        obj = pipeline(budget, shared)
        graph = obj.graph
        route = obj.peers["one"][1]
        original = obj.branches["p15"]
        route.peer.frame.reset_mock()
        await obj.prepare_change("one", "p10")
        assert obj.peers["one"] == ("p10", route)
        route.peer.frame.assert_called_once_with("new key")
        route.peer.close.assert_not_called()
        assert obj.graph is graph and original.attached == shared and len(obj.branches) <= budget
        if shared:
            assert list(original.peers) == ["two"]
            # Switch to an already-running profile. A single IDR is sufficient.
            task = asyncio.create_task(obj.prepare_change("one", "p15"))
            await asyncio.sleep(0)
            route.frame("p15", "shared delta", False)
            assert not task.done()
            route.frame("p15", "shared key", True)
            await task
            assert list(obj.branches) == ["p15"] and len(original.peers) == 2
            await obj.release("two")
        await obj.close()
        route.peer.close.assert_called_once()
        assert obj.graph is None and not obj.branches

    asyncio.run(test())


def test_full_budget_never_evicts_another_viewer_and_new_failure_keeps_old_stream():
    async def test():
        obj = pipeline(1, True)
        with pytest.raises(Problem, match="已满"):
            await obj.prepare_change("one", "p10")
        assert len(obj.branches["p15"].peers) == 2
        obj.cfg["max_branches"] = 2
        with pytest.raises(Problem, match="继续使用"):
            await obj.prepare_change("one", "broken")
        assert len(obj.branches["p15"].peers) == 2
        obj.peers["one"][1].peer.close.assert_not_called()
        await obj.close()
        obj = pipeline(1)
        with pytest.raises(Problem, match="已停止"):
            await obj.prepare_change("one", "broken")
        assert not obj.peers and not obj.branches and obj.graph is None

    asyncio.run(test())


def service(tmp_path):
    (tmp_path / "video.json").write_text('{"enabled":true,"max_branches":2}')
    engine = Mock(
        available=True,
        reason="",
        error=Mock(return_value=None),
        metrics=Mock(return_value={}),
        release=AsyncMock(),
        offer=AsyncMock(return_value="sdp"),
        answer=AsyncMock(),
        close=AsyncMock(),
    )
    rt = Runtime(settings=tmp_path, run=tmp_path)
    return VideoService(rt, engine)


async def open_session(app, actor):
    return (
        await app.handle(
            "create",
            dict(
                actor=asdict(actor),
                camera_id="front",
                profile_id="p15",
                request_id="simulation-" + actor.name,
            ),
            "gateway",
        )
    )["sid"]


def test_concurrent_signal_stop_and_logout_cleanup(tmp_path):
    async def test():
        app = service(tmp_path)
        sid = await open_session(app, A)
        body = dict(actor=asdict(A), sid=sid, revision=1)
        block = asyncio.Event()
        entered = asyncio.Event()

        async def wait_binding(key, address):
            entered.set()
            await block.wait()
            app.discovery.allowed[key] = ("127.0.0.1", float("inf"))

        app.discovery.open = wait_binding
        task = asyncio.create_task(app.handle("start", body, "gateway"))
        await entered.wait()
        with pytest.raises(Problem, match="协商"):
            await app.handle("change", dict(body, profile_id="p5"), "gateway")
        await app.handle("disconnect", body, "gateway")
        block.set()
        with pytest.raises(Problem, match="已结束"):
            await task
        assert not app.views.active and not app.discovery.allowed
        assert await app.handle("stop", body, "gateway") == {"ok": True}
        app.engine.release.assert_awaited_once_with(sid)

    asyncio.run(test())


def test_slow_change_does_not_block_another_renewal_or_restore_expired_view(tmp_path):
    async def test():
        app = service(tmp_path)
        now = [0]
        app.views.clock = lambda: now[0]
        sid = await open_session(app, A)
        other = await open_session(app, B)
        app.views.active[sid].state = "playing"
        entered = asyncio.Event()
        release = asyncio.Event()

        async def delay(key, profile):
            entered.set()
            await release.wait()

        app.engine.prepare_change = delay
        body = dict(actor=asdict(A), sid=sid, revision=1, profile_id="p5")
        task = asyncio.create_task(app.handle("change", body, "gateway"))
        await entered.wait()
        now[0] += 7_000_000_000
        request = app.handle("renew", dict(actor=asdict(B), sid=other), "gateway")
        result = await asyncio.wait_for(request, 0.25)
        assert result["expires_ms"] == 12000
        release.set()
        changed = await task
        assert changed["state"] == "playing" and changed["profile_id"] == "p5" and changed["revision"] == 2
        now[0] += 12_000_000_000
        with pytest.raises(Problem, match="已失效"):
            await app.handle("renew", body, "gateway")
        await app.views.expire()
        assert not app.views.active
        await app.views.close()

    asyncio.run(test())
