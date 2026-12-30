"""Bounded fanout drops deltas only for a saturated peer, then resumes at a keyframe."""

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

from lite3_video.handoff import Handoff
from lite3_video.stats import Rate


class Source:
    def __init__(self):
        self.bytes = 0
        self.written = []

    def get_property(self, name):
        assert name == "current-level-bytes"
        return self.bytes

    def emit(self, name, data):
        assert name == "push-buffer"
        self.written.append(data)
        return "sent"


class Frame:
    def __init__(self, number, delta):
        self.number, self.delta = number, delta

    def has_flags(self, name):
        assert name == "delta"
        return self.delta

    def get_size(self):
        return 8000

    def copy_deep(self):
        return SimpleNamespace(number=self.number, pts=10, dts=20)


def media_class(monkeypatch):
    gst = SimpleNamespace(
        CLOCK_TIME_NONE=-1,
        BufferFlags=SimpleNamespace(DELTA_UNIT="delta"),
        FlowReturn=SimpleNamespace(OK="sent"),
    )
    monkeypatch.setitem(
        sys.modules,
        "lite3_video.gst",
        SimpleNamespace(Gst=gst, GstWebRTC=None, GstSdp=None, error_on_bus=None),
    )
    path = Path(__file__).resolve().parents[1] / "lite3_video/webrtc.py"
    spec = importlib.util.spec_from_file_location("lite3_video.congestion_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Peer


def test_backpressure_on_only_one_viewer(monkeypatch):
    factory = media_class(monkeypatch)

    def receiver():
        peer = factory.__new__(factory)
        peer.source = Source()
        peer.closed = False
        peer.wait_key = True
        peer.skipped = 0
        peer.rate = Rate()
        return Handoff("p15", peer)

    fast, slow = receiver(), receiver()
    for i in range(46):
        # A stalled consumer has over its byte budget; recovery starts between keyframes.
        slow.peer.source.bytes = 400000 if 3 <= i <= 19 else 0
        frame = Frame(i, i % 15 != 0)
        for view in (slow, fast):
            view.frame("p15", frame, not frame.delta)
    assert fast.peer.skipped == 0 and slow.peer.skipped == 17
    assert [f.number for f in fast.peer.source.written] == list(range(46))
    assert [f.number for f in slow.peer.source.written] == [0, 1, 2, *range(30, 46)]
    assert all(f.pts == f.dts == -1 for f in fast.peer.source.written)
    assert fast.peer.source.written[0] is not slow.peer.source.written[0]
