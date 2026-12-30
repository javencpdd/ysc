"""Hardware preview settings. Decoded NVMM buffers are selected before scale/encode."""

import time


class FrameGate:
    """At most one original frame per real-time slot. Never duplicate a stalled source."""

    def __init__(self, fps):
        self.fps = fps
        self.last_slot = -1
        self.pts = None
        self.dropped = 0

    def accept(self, pts, now=None):
        slot = (time.monotonic_ns() if now is None else now) * self.fps // 1_000_000_000
        if slot <= self.last_slot or (pts is not None and pts == self.pts):
            self.dropped += 1
            return False
        self.pts = pts
        self.last_slot = slot
        return True


def branch_description(profile):
    # On the NX the decoder exposes framerate=0/1. capssetter updates only the
    # downstream rate metadata. FrameGate on its sink performs the actual drop.
    return (
        'capssetter name=limited caps="video/x-raw(memory:NVMM),framerate={fps}/1" ! '
        "nvvidconv name=scaled ! "
        "video/x-raw(memory:NVMM),format=NV12,width={width},height={height},framerate={fps}/1 ! "
        "nvv4l2h264enc name=encoder profile=0 bitrate={bitrate} control-rate=1 insert-sps-pps=true "
        "num-B-Frames=0 iframeinterval={fps} idrinterval={fps} preset-level=1 ! "
        "h264parse config-interval=-1 ! video/x-h264,alignment=au,stream-format=byte-stream ! "
        "identity name=target"
    ).format(**profile)


def install_gate(gst, pad, gate):
    def limit(_, info):
        buffer = info.get_buffer()
        pts = buffer.pts if buffer and buffer.pts != gst.CLOCK_TIME_NONE else None
        return gst.PadProbeReturn.OK if gate.accept(pts) else gst.PadProbeReturn.DROP

    return pad.add_probe(gst.PadProbeType.BUFFER, limit)
