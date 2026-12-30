"""Jetson-specific dependency boundary. Import only when media is explicitly enabled."""

import ctypes
import logging
import gi

for namespace in ("Gst", "GstWebRTC", "GstSdp"):
    gi.require_version(namespace, "1.0")
gi.require_version("Nice", "0.1")
from gi.repository import Gst, GstWebRTC, GstSdp, Nice  # noqa: E402,F401

REQUIRED = (
    "rtspsrc",
    "rtph264depay",
    "h264parse",
    "nvv4l2decoder",
    "capssetter",
    "nvvidconv",
    "nvv4l2h264enc",
    "rtph264pay",
    "webrtcbin",
    "nicesrc",
    "nicesink",
    "appsrc",
    "appsink",
    "dtlssrtpenc",
    "srtpenc",
)


def init():
    # The focal libnice typelib resolves exported functions through the
    # process loader; GStreamer alone opens the plugin with local visibility.
    ctypes.CDLL("libnice.so.10", mode=ctypes.RTLD_GLOBAL)
    Gst.init(None)
    missing = [name for name in REQUIRED if Gst.ElementFactory.find(name) is None]
    if missing:
        logging.warning("缺少视频组件 %s", ", ".join(missing))
    return not missing


def error_on_bus(pipeline):
    if not pipeline:
        return False
    bus = pipeline.get_bus()
    # Drain informational events too. Messages can retain a stopped media graph.
    return bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS) is not None
