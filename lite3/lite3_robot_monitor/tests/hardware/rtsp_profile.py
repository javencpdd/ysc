"""Deliberate, bounded read-only media test. Discard all payloads. Log rates only."""

import argparse
import collections
import json
import time
import gi
from lite3_contracts.config import Runtime
from lite3_video.profiles import FrameGate, branch_description, install_gate

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402


def test(profile, seconds):
    Gst.init(None)
    rt = Runtime()
    cfg = rt.load("video")
    url = "rtsp://{}:{}{}".format(rt.device["motion_ip"], cfg["rtsp_port"], cfg["rtsp_path"])
    desc = (
        "rtspsrc name=src protocols=tcp latency=230 ! application/x-rtp,media=video,encoding-name=H264 ! "
        "rtph264depay ! h264parse disable-passthrough=true config-interval=-1 ! video/x-h264,alignment=au,stream-format=byte-stream ! identity name=original "
    )
    if profile == "decoded":
        desc += "! nvv4l2decoder name=decoded disable-dpb=true "
    elif profile != "original":
        target = next(p for p in cfg["profiles"] if p["id"] == profile)
        desc += "! nvv4l2decoder name=decoded disable-dpb=true ! " + branch_description(target) + " "
    pipeline = Gst.parse_launch(desc + "! fakesink sync=false async=false")
    pipeline.get_by_name("src").set_property("location", url)
    if pipeline.get_by_name("limited"):
        install_gate(Gst, pipeline.get_by_name("limited").get_static_pad("sink"), FrameGate(target["fps"]))
    stats = collections.defaultdict(list)
    caps = {}

    def sample(pad, info, name):
        buf = info.get_buffer()
        if buf is not None:
            if name not in caps:
                format_caps = pad.get_current_caps()
                fmt = format_caps.get_structure(0)
                caps[name] = {
                    k: str(
                        fmt.get_string(k)
                        if k == "profile"
                        else fmt.get_int(k)[1]
                        if k != "framerate"
                        else fmt.get_fraction(k)[1:]
                    )
                    for k in ("width", "height", "profile", "framerate")
                }
            stats[name].append(
                (time.monotonic(), buf.get_size(), not buf.has_flags(Gst.BufferFlags.DELTA_UNIT))
            )
        return Gst.PadProbeReturn.OK

    for name in ("original", "decoded", "limited", "scaled", "target"):
        elem = pipeline.get_by_name(name)
        if elem:
            elem.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, sample, name)
    start = time.monotonic()
    try:
        pipeline.set_state(Gst.State.PLAYING)
        bus = pipeline.get_bus()
        end = start + seconds
        while time.monotonic() < end:
            msg = bus.timed_pop_filtered(
                int(0.25 * Gst.SECOND), Gst.MessageType.ERROR | Gst.MessageType.EOS
            )
            if msg:
                if msg.type == Gst.MessageType.ERROR:
                    err, _ = msg.parse_error()
                    raise RuntimeError(f"{msg.src.get_name()} {err.domain} {err.code} {err.message}")
                raise RuntimeError("源提前结束")
    finally:
        pipeline.set_state(Gst.State.NULL)
    for name, values in stats.items():
        dt = values[-1][0] - values[0][0]
        keys = [t for t, size, key in values if key]
        windows = collections.Counter(int(t - start) for t, size, key in values)
        j = peak = 0
        for i, (t, _, _) in enumerate(values):
            while values[j][0] <= t - 10:
                j += 1
            peak = max(peak, i - j + 1)
        print(
            json.dumps(
                dict(
                    track=name,
                    peak10=peak,
                    profile=profile,
                    format=caps[name],
                    frames=len(values),
                    fps=round((len(values) - 1) / dt, 3),
                    first_ms=round(1000 * (values[0][0] - start)),
                    mbps=round(8 * sum(x[1] for x in values[1:]) / dt / 1e6, 3),
                    keys=len(keys),
                    key_seconds=round((keys[-1] - keys[0]) / (len(keys) - 1), 3) if len(keys) > 1 else None,
                    fps_peak=max(windows.values()),
                )
            ),
            flush=True,
        )

    assert stats and (profile in ("original", "decoded") or stats.get("target"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--seconds", type=int, default=15, choices=range(5, 241))
    args = parser.parse_args()
    test(args.profile, args.seconds)
