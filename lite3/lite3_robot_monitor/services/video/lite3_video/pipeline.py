"""One RTSP connection and hardware decoder. Allocation is deferred until signaling."""

import logging
import time

from lite3_contracts.errors import Problem, require
from .handoff import Handoff
from .stats import Rate

logger = logging.getLogger(__name__)


class Disabled:
    available = False

    def __init__(self, reason="未启用视频预览"):
        self.reason = reason

    def describe(self):
        return dict(inputs=0, branches={}, peers=0)

    async def poll(self):
        pass

    async def close(self):
        pass


class Pipeline:
    available = True
    reason = ""

    def __init__(self, rt, cfg, gst):
        from .branch import Branch
        from .webrtc import Peer

        self.Branch, self.Peer = Branch, Peer
        self.cfg, self.gst, self.Gst = cfg, gst, gst.Gst
        self.url = "rtsp://{}:{}{}".format(rt.device["motion_ip"], cfg["rtsp_port"], cfg["rtsp_path"])
        self.profiles = {p["id"]: p for p in cfg["profiles"]}
        self.graph = self.tee = None
        self.branches = {}
        self.peers = {}
        self.error_text = None
        self.input = Rate()
        self.count = 0
        self.stopped_ms = 0

    def _input(self, pad, info):
        buffer = info.get_buffer()
        if buffer:
            self.input.frame(buffer.get_size())
        return self.Gst.PadProbeReturn.OK

    def _new(self):
        self.graph = self.Gst.parse_launch(
            "rtspsrc name=source latency=230 protocols=tcp tcp-timeout=4000000 teardown-timeout=100000000 ! "
            "application/x-rtp,media=video,encoding-name=H264 ! rtph264depay ! "
            "h264parse disable-passthrough=true config-interval=-1 ! "
            "video/x-h264,alignment=au,stream-format=byte-stream ! identity name=original ! "
            "nvv4l2decoder name=decoder disable-dpb=true num-extra-surfaces=4 ! tee name=decoded allow-not-linked=true "
            "! fakesink sync=false async=false enable-last-sample=false"
        )
        self.graph.get_by_name("source").set_property("location", self.url)
        self.tee = self.graph.get_by_name("decoded")
        self.input = Rate()
        self.input_pad = self.graph.get_by_name("original").get_static_pad("src")
        self.input_id = self.input_pad.add_probe(self.Gst.PadProbeType.BUFFER, self._input)
        self.error_text = None

    def _branch(self, profile, viewer=None):
        if profile in self.branches:
            if viewer:
                self.branches[profile].add(*viewer)
            return self.branches[profile]
        require(len(self.branches) < self.cfg["max_branches"], "budget", "编码档位已满", 409)
        new = self.graph is None
        if new:
            self._new()
        branch = self.Branch(self.profiles[profile])
        if viewer:
            branch.add(*viewer)
        branch.attach(self.graph, self.tee)
        self.branches[profile] = branch
        if new:
            self.count += 1
            if self.graph.set_state(self.Gst.State.PLAYING) == self.Gst.StateChangeReturn.FAILURE:
                raise RuntimeError("视频源未就绪")
        return branch

    def _reap(self, keep_input=False):
        for key, branch in list(self.branches.items()):
            if not branch.peers:
                branch.detach(self.graph, self.tee)
                del self.branches[key]
        if not keep_input and not self.branches and self.graph is not None:
            self.graph.set_state(self.Gst.State.NULL)
            self.input_pad.remove_probe(self.input_id)
            self.input_pad = None
            self.graph = self.tee = None
            self.error_text = None

    async def offer(self, sid, profile):
        require(sid not in self.peers, "duplicate", "媒体连接已经建立", 409)
        try:
            branch = self._branch(profile)
            peer = self.Peer(self.cfg)
            route = Handoff(profile, peer)
            branch.add(sid, route)
            self.peers[sid] = (profile, route)
            return await peer.offer()
        except Exception as exc:
            await self.release(sid)
            if isinstance(exc, Problem):
                raise
            logger.warning("视频初始化未成功，异常类型 %s", type(exc).__name__)
            raise Problem("media", "未能建立预览，请检查相机或编码器", 503) from exc

    async def answer(self, sid, sdp):
        require(sid in self.peers, "closed", "观看连接已结束", 409)
        await self.peers[sid][1].peer.answer(sdp)

    async def prepare_change(self, sid, profile):
        require(sid in self.peers, "closed", "观看连接已结束", 409)
        old, route = self.peers[sid]
        if old == profile:
            return
        saturated = profile not in self.branches and len(self.branches) >= self.cfg["max_branches"]
        if saturated:
            # A sole viewer can exchange an encoder in place. Never displace
            # another viewer or temporarily exceed the hardware budget.
            require(len(self.branches[old].peers) == 1, "budget", "编码档位已满", 409)
            self.branches[old].remove(sid)
            self._reap(keep_input=True)
        route.select(profile)
        try:
            self._branch(profile, (sid, route))
            if not await route.wait(profile):
                raise RuntimeError("新档位关键帧超时")
        except Exception as exc:
            route.select(None)
            if profile in self.branches:
                self.branches[profile].remove(sid)
            if saturated:
                await self.release(sid)
                raise Problem("switch", "新档位未能启动，已停止本次观看", 503) from exc
            self._reap()
            raise Problem("profile", "新档位未就绪，继续使用当前档位", 409) from exc
        self.peers[sid] = (profile, route)
        if not saturated:
            self.branches[old].remove(sid)
            self._reap()

    async def release(self, sid):
        start = time.monotonic()
        attached = self.peers.pop(sid, None)
        if attached:
            for branch in self.branches.values():
                branch.remove(sid)
            attached[1].peer.close()
        self._reap()
        self.stopped_ms = round((time.monotonic() - start) * 1000)

    def error(self, sid):
        if sid in self.peers:
            return self.error_text or self.peers[sid][1].peer.last_error
        return None

    async def poll(self):
        if self.graph and self.gst.error_on_bus(self.graph):
            self.error_text = "视频源或硬件编码异常"
        for _, route in self.peers.values():
            route.peer.poll()

    def describe(self):
        return dict(
            inputs=int(self.graph is not None),
            peers=len(self.peers),
            source_starts=self.count,
            branches={k: b.describe() for k, b in self.branches.items()},
            source=self.input.describe() if self.graph else None,
            last_release_ms=self.stopped_ms,
            error=self.error_text,
        )

    def metrics(self, sid):
        if sid in self.peers:
            key, route = self.peers[sid]
            return dict(
                peer=route.peer.describe(),
                branch=self.branches[key].describe(),
                inputs=int(self.graph is not None),
            )
        return {}

    async def close(self):
        for sid in list(self.peers):
            await self.release(sid)
        self._reap()
