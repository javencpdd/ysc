import asyncio
import json
from pathlib import Path
import socket
import struct
from unittest.mock import Mock

import pytest

from lite3_capture.broker import Broker
from lite3_capture.frame_filter import business_data
from lite3_capture.sample_clock import sample_clock, STAMP, TIMESTAMP_NS
from lite3_contracts.config import Runtime
from lite3_contracts.errors import Problem

ROOT = Path(__file__).resolve().parents[3]
PACKETS = {
    k: bytes.fromhex(v)
    for k, v in json.loads((ROOT / "tests/fixtures/telemetry/samples.json").read_text()).items()
}


def test_shared_read_only_and_bounded_queue(tmp_path):
    rt = Runtime(settings=tmp_path, run=tmp_path / "run")
    device = Mock()
    now = [100 * 10**9]
    broker = Broker(rt, rt.load("capture"), device, lambda: now[0])

    def request(mode, peer, op="latest", cursor=None):
        return asyncio.run(broker.handle(op, {"mode": mode, "cursor": cursor or {}}, peer))

    with pytest.raises(Problem):
        request("full", "publishd")
    with pytest.raises(Problem):
        request("full", "control")
    with pytest.raises(Problem):
        request("control", "state")
    request("status", "publishd")
    for packet in PACKETS.values():
        broker.offer(packet, now[0], 123.0)
    broker.flush()
    first = request("status", "publishd")
    assert len(first["samples"]) == 1
    assert set(first["samples"][0]["payload"]) == {"status"}
    assert first["raw"] == []
    assert not request("status", "publishd", cursor=first["cursor"])["samples"]
    control = request("control", "control")
    assert control["samples"] == first["samples"] and control["raw"] == []
    request("control", "control", "release")
    assert broker.running and list(broker.demands) == ["status"]
    request("full", "state")
    for _ in range(512):
        for packet in PACKETS.values():
            broker.offer(packet, now[0], 123.0)
    for packet in (bytes(24), PACKETS["0x0901"][:-1], b""):
        broker.offer(packet, now[0], 123.0)
    assert len(broker.pending) == 3
    assert broker.stats.replaced["0x0902"] == 511 and sum(broker.stats.bad.values()) == 3
    broker.flush()
    assert len(request("full", "state")["raw"]) == 3
    request("full", "state", "release")
    assert set(broker.latest) == {"0x0901"}
    assert device.open.call_count == 1 and not device.close.called
    now[0] += 610_000_000
    broker.reconcile()
    assert device.close.call_count == 1 and not broker.latest and not broker.demands
    device.open.side_effect = OSError("unavailable")
    assert request("full", "state")["error"] and not broker.running


def test_only_motion_telemetry_and_original_time():
    src = socket.inet_aton("192.0.2.20")
    other = socket.inet_aton("192.0.2.30")
    payload = PACKETS["0x0901"]
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(payload), 1, 0x4000, 50, 17, 0, src, other)
    udp = struct.pack("!HHHH", 45678, 43897, 8 + len(payload), 0)
    packet = ip + udp + payload
    assert business_data(packet, src) == payload
    for wrong in (
        packet[:-1],
        packet + b"\x00",
        ip[:9] + b"\x06" + ip[10:] + udp + payload,
        ip[:6] + b"\x20" + ip[7:] + udp + payload,
        ip + bytes(8) + payload,
    ):
        assert business_data(wrong, src) is None
    assert business_data(packet, other) is None
    record = [(socket.SOL_SOCKET, TIMESTAMP_NS, STAMP.pack(42, 1200))]
    assert sample_clock(record, lambda: 42_000_001_300, lambda: 2000) == (1900, 42.0000012)
    assert sample_clock(record, lambda: 45_000_000_000, lambda: 2000) is None
