"""One NVMM hardware encoder per active preset and one bounded fan-out of compressed data."""

import threading
from .gst import Gst
from .profiles import FrameGate, branch_description, install_gate
from .stats import Rate


class Branch:
    def __init__(self, profile):
        self.profile = profile
        self.rate = Rate()
        self.closed = threading.Event()
        self.gate = FrameGate(profile["fps"])
        self.peers = {}
        self.consumers = ()
        self.pad = None
        desc = (
            "queue max-size-buffers=2 max-size-time=0 max-size-bytes=0 leaky=downstream ! "
            + branch_description(profile)
            + " ! appsink name=out emit-signals=true sync=false async=false max-buffers=1 drop=true enable-last-sample=false"
        )
        self.bin = Gst.parse_bin_from_description(desc, True)
        self.sink = self.bin.get_by_name("out")
        self.handler = self.sink.connect("new-sample", self._sample)
        self.input_pad = self.bin.get_by_name("limited").get_static_pad("sink")
        self.gate_id = install_gate(Gst, self.input_pad, self.gate)

    def _sample(self, element):
        sample = element.emit("pull-sample")
        if sample and self.rate.wait_output(self.profile["fps"], self.closed):
            frame = sample.get_buffer()
            self.rate.frame(frame.get_size())
            is_key = not frame.has_flags(Gst.BufferFlags.DELTA_UNIT)
            for peer in self.consumers:
                peer.frame(self.profile["id"], frame, is_key)
        return Gst.FlowReturn.OK

    def attach(self, pipeline, tee):
        pipeline.add(self.bin)
        # A running decoder must never see a pad connected to a NULL branch.
        if not self.bin.sync_state_with_parent():
            self.detach(pipeline, tee)
            raise RuntimeError("编码分支启动失败")
        self.pad = tee.get_request_pad("src_%u")
        if not self.pad or self.pad.link(self.bin.get_static_pad("sink")) != Gst.PadLinkReturn.OK:
            self.detach(pipeline, tee)
            raise RuntimeError("编码分支连接失败")

    def detach(self, pipeline, tee):
        self.closed.set()
        if self.pad:
            dep = self.bin.get_static_pad("sink")
            if self.pad.is_linked():
                self.pad.unlink(dep)
            tee.release_request_pad(self.pad)
        self.bin.set_state(Gst.State.NULL)
        self.input_pad.remove_probe(self.gate_id)
        self.sink.disconnect(self.handler)
        pipeline.remove(self.bin)
        self.pad = None

    def add(self, sid, peer):
        self.peers[sid] = peer
        self.consumers = tuple(self.peers.values())

    def remove(self, sid):
        self.peers.pop(sid, None)
        self.consumers = tuple(self.peers.values())

    def describe(self):
        return dict(self.rate.describe(), gate_drops=self.gate.dropped, viewers=len(self.peers))
