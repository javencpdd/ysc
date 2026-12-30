import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from aioice import stun
from lite3_contracts.auth import Actor
from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem
from lite3_video.discovery import Binding
from lite3_video.profiles import FrameGate
from lite3_video.sessions import Sessions

OWNER = Actor("a", "viewer", "cookie", "first")
OTHER = replace(OWNER, tab="second")


def engine():
    return Mock(
        available=True,
        reason="",
        metrics=Mock(return_value={}),
        release=AsyncMock(),
        prepare_change=AsyncMock(),
        offer=AsyncMock(return_value="sdp"),
        answer=AsyncMock(),
        close=AsyncMock(),
    )


def test_budget_idempotence_isolation_and_timeout(tmp_path):
    async def check():
        cfg = dict(Runtime(settings=tmp_path).load("video"), enabled=True, max_viewers=2, max_branches=1)
        now = [1]
        video = engine()
        svc = Sessions(cfg, video, lambda: now[0])
        assert svc.capabilities()["viewers"] == 0 and not video.offer.called
        data = svc.create(OWNER, "front", "p15", "request-one")
        assert svc.create(OWNER, "front", "p15", "request-one") == data
        sid = data["sid"]
        with pytest.raises(Problem):
            svc.get(OTHER, sid)
        view = svc.get(OWNER, sid)
        assert (await svc.signal(view, "start", {"revision": 1}))["sdp"] == "sdp"
        with pytest.raises(Problem):
            await svc.signal(view, "answer", {"revision": 1, "sdp": "bad metadata"})
        await svc.signal(
            view, "answer", {"revision": 1, "sdp": "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"}
        )
        assert video.answer.call_count == 1 and view.state == "playing"
        second = svc.create(OTHER, "front", "p15", "request-two")
        with pytest.raises(Problem, match="上限"):
            svc.create(OWNER, "front", "p15", "request-three")
        with pytest.raises(Problem, match="编码上限"):
            await svc.change(view, "p10", 1)
        assert view.profile == "p15" and view.revision == 1 and not video.prepare_change.called
        await svc.remove(svc.get(OTHER, second["sid"]))
        await svc.change(view, "p10", 1)
        assert view.profile == "p10" and view.revision == 2
        with pytest.raises(Problem):
            await svc.signal(view, "start", {"revision": 1})
        now[0] += 12_000_000_001
        await svc.expire()
        assert not svc.active and video.release.call_count == 2
        with pytest.raises(Problem):
            svc.create(OWNER, "front", "p15", "request-one")
        await svc.close()

    asyncio.run(check())


@pytest.mark.parametrize("fps", [5, 10, 15, 20, 30])
def test_limiter_never_duplicates_or_overshoots(fps):
    gate = FrameGate(fps)
    tick = 0
    kept = []
    for i in range(3500):
        tick += (19 + (i * 3) % 33) * 1_000_000
        if gate.accept(i, tick):
            kept.append(tick)
        assert not gate.accept(i, tick)
    assert max(sum(t - 10**10 < u <= t for u in kept) for t in kept) <= fps * 10 + 1
    assert not gate.accept(3499 if kept[-1] == tick else gate.pts, tick + 10**9)


def test_discovery_bound_to_authorized_source():
    binding = Binding({"sid": ("192.0.2.2", float("inf"))})
    binding.connection_made(Mock())
    msg = stun.Message(stun.Method.BINDING, stun.Class.REQUEST)
    addr = ("192.0.2.2", 46000)
    binding.datagram_received(bytes(msg), ("192.0.2.55", 46000))
    assert not binding.transport.sendto.called
    binding.datagram_received(bytes(msg), addr)
    packet, target = binding.transport.sendto.call_args.args
    assert target == addr and stun.parse_message(packet).attributes["XOR-MAPPED-ADDRESS"] == addr
    binding.allowed.clear()
    binding.datagram_received(bytes(msg), addr)
    assert binding.transport.sendto.call_count == 1


def test_jitter_after_hardware_encoder_never_exceeds_rate(monkeypatch):
    from lite3_video.stats import Rate

    now = [0]
    monkeypatch.setattr("lite3_video.stats.time.monotonic_ns", lambda: now[0])

    class Event:
        def wait(self, seconds):
            now[0] += round(seconds * 1e9)
            return False

        def is_set(self):
            return False

    output = Rate()
    done = Event()
    for i in range(500):
        now[0] = max(now[0], i * 66500000 + (0 if i % 7 else 43000000))
        assert output.wait_output(15, done)
        output.frame(150)
    assert output.paced > 0
    assert output.peak10 == 150 and output.total == 500
