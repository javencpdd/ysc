"""A separate, bounded RTP sender per viewer. Raw frames never leave NVMM."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time

from lite3_contracts.errors import Problem, require
from .gst import Gst, GstWebRTC, GstSdp, error_on_bus
from .stats import Rate

logger = logging.getLogger(__name__)


class Peer:
    def __init__(self, config):
        self.settings = config
        self.loop = asyncio.get_running_loop()
        self.candidates = []
        self.ice_configured = False
        self.ice_seen = 0
        self.closed = False
        self.rate = Rate()
        self.last_error = None
        self.skipped = 0
        self.wait_key = True
        self.pipeline = Gst.parse_launch(
            "appsrc name=encoded is-live=true do-timestamp=true format=time block=false max-bytes=360000 "
            'caps="video/x-h264,alignment=au,stream-format=byte-stream" ! '
            "rtph264pay name=pay pt=96 mtu=1150 config-interval=-1 ! "
            "application/x-rtp,media=video,encoding-name=H264,clock-rate=90000,payload=96,packetization-mode=(string)1 ! "
            "webrtcbin name=rtc bundle-policy=max-bundle"
        )
        self.source = self.pipeline.get_by_name("encoded")
        self.rtc = self.pipeline.get_by_name("rtc")
        self.on_ice = self.rtc.connect("on-ice-candidate", self._candidate)
        self.on_child = self.rtc.connect("deep-element-added", self._bind_ice)
        self.pay = self.pipeline.get_by_name("pay")
        self.pay.set_property("ssrc", secrets.randbelow(2**31 - 2) + 1)
        transceiver = self.rtc.emit("get-transceiver", 0)
        if transceiver and transceiver.find_property("direction"):
            transceiver.set_property("direction", GstWebRTC.WebRTCRTPTransceiverDirection.SENDONLY)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.close()
            raise Problem("media", "无法启动 WebRTC 连接", 503)

    def _bind_ice(self, root, child, element):
        # Jetson's 1.16 webrtcbin exposes the libnice agent through nicesrc and nicesink.
        factory = element.get_factory()
        if self.ice_configured or not factory or factory.get_name() not in ("nicesrc", "nicesink"):
            return
        agent = element.get_property("agent")
        stream = element.get_property("stream")
        component = element.get_property("component")
        if not agent or not stream or not component:
            return
        # Focal creates RTCP before RTP. Both components need the port range
        # before gathering, and multiplexed WebRTC uses the RTP candidate.
        for channel in (1, 2):
            agent.set_port_range(
                stream, channel, self.settings["ice_min_port"], self.settings["ice_max_port"]
            )
        self.ice_configured = True

    def _candidate(self, element, index, value):
        self.ice_seen += 1
        parts = value.split()
        if (
            len(parts) < 8
            or parts[1] != "1"
            or parts[2].lower() != "udp"
            or parts[4] != self.settings["ice_address"]
        ):
            return
        if self.settings["ice_min_port"] <= int(parts[5]) <= self.settings["ice_max_port"]:
            self.candidates.append(value)

    def frame(self, buffer):
        if self.closed:
            return False
        if self.source.get_property("current-level-bytes") > 360000:
            self.skipped += 1
            self.wait_key = True
            return False
        if self.wait_key and buffer.has_flags(Gst.BufferFlags.DELTA_UNIT):
            return False
        self.wait_key = False
        # Deep-copy one compressed access unit, never the full decoded image.
        # Each connection has its own running clock and RTP sequence space.
        data = buffer.copy_deep()
        data.pts = Gst.CLOCK_TIME_NONE
        data.dts = Gst.CLOCK_TIME_NONE
        sent = self.source.emit("push-buffer", data)
        if sent == Gst.FlowReturn.OK:
            self.rate.frame(buffer.get_size())
            return True
        elif not self.closed:
            self.last_error = "媒体发送已中断"
        return False

    async def _promise(self, op, value):
        complete = self.loop.create_future()

        def finish(result):
            if not complete.done():
                complete.set_result(result)

        def notify(promise, *args):
            result = True
            if op == "create-offer":
                reply = promise.get_reply()
                offer = reply.get_value("offer") if reply else None
                result = offer.copy() if offer else None
            self.loop.call_soon_threadsafe(finish, result)

        promise = Gst.Promise.new_with_change_func(notify, None)
        self.rtc.emit(op, value, promise)
        try:
            return await asyncio.wait_for(complete, 1.0)
        except asyncio.TimeoutError:
            promise.interrupt()
            raise

    async def offer(self):
        # The RTP caps filter already specifies the codec and payload. Negotiate
        # while the RTSP source waits for the next decodable access unit.
        require(not self.closed, "closed", "会话已经结束", 409)
        offer = await self._promise("create-offer", None)
        require(offer, "offer", "视频无法生成会话描述", 503)
        await self._promise("set-local-description", offer)
        deadline = time.monotonic() + 0.65
        while not self.candidates and time.monotonic() < deadline and not self.closed:
            await asyncio.sleep(0.012)
        if not self.candidates:
            logger.warning(
                "未生成允许的本地 ICE 地址，端口就绪 %s，总候选 %d", self.ice_configured, self.ice_seen
            )
            raise Problem("ice", "无法生成局域网媒体地址", 503)
        text = offer.sdp.as_text().rstrip() + "\r\n"
        return (
            text
            + "".join("a=" + item + "\r\n" for item in set(self.candidates))
            + "a=end-of-candidates\r\n"
        )

    async def answer(self, text):
        require(not self.closed, "closed", "会话已经结束", 409)
        _, message = GstSdp.SDPMessage.new()
        result = GstSdp.sdp_message_parse_buffer(text.encode(), message)
        require(
            result == GstSdp.SDPResult.OK
            and message.medias_len() == 1
            and message.get_media(0).get_media() == "video"
            and message.get_media(0).get_port() != 0,
            "answer",
            "浏览器没有接受视频格式",
        )
        answer = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, message)
        await self._promise("set-remote-description", answer)
        offered = [line[2:] for line in text.splitlines() if line.startswith("a=candidate:")]
        # Focal also expects trickled candidates for a non-trickle browser answer.
        for line in offered:
            self.rtc.emit("add-ice-candidate", 0, line)

    def poll(self):
        if not self.closed and error_on_bus(self.pipeline):
            self.last_error = "浏览器媒体连接异常"

    def describe(self):
        return dict(
            self.rate.describe(),
            skipped=self.skipped,
            connected=self.rtc.get_property("ice-connection-state").value_nick
            in ("connected", "completed"),
        )

    def close(self):
        if not self.closed:
            self.closed = True
            self.pipeline.set_state(Gst.State.NULL)
            self.rtc.disconnect(self.on_ice)
            self.rtc.disconnect(self.on_child)
